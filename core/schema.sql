-- core 스키마 (설계: core/SCHEMA.md). 멱등 — 반복 적용 안전.

CREATE EXTENSION IF NOT EXISTS vector;

-- 암호화 확장: opencrypto(OpenSQL, ARIA·SEED 지원)를 우선하고 없으면 pgcrypto(순정 PG).
-- 둘은 같은 함수명을 export해 공존할 수 없다 — 반드시 하나만 설치한다.
DO $$
BEGIN
    -- IF NOT EXISTS만으로는 부족하다: 존재 조회와 CREATE 사이에 원자성이 없어
    -- 두 커넥션이 동시에 이 블록을 실행하면 둘 다 "없음"을 보고 둘 다 생성을
    -- 시도해 UniqueViolation(pg_extension_name_index)이 난다(실측 확인).
    -- advisory lock으로 이 블록 전체를 직렬화해 경쟁을 원천 차단한다.
    PERFORM pg_advisory_xact_lock(hashtext('opensql_crypto_extension'));

    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname IN ('opencrypto', 'pgcrypto')) THEN
        RETURN;  -- 이미 하나 설치됨
    ELSIF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'opencrypto') THEN
        CREATE EXTENSION IF NOT EXISTS opencrypto;
    ELSE
        CREATE EXTENSION IF NOT EXISTS pgcrypto;
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS documents (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    filename   TEXT NOT NULL,
    filetype   TEXT NOT NULL CHECK (filetype IN ('pdf', 'docx', 'hwp', 'txt')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document_versions (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id     BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version_no      INT NOT NULL,
    content_hash    TEXT NOT NULL,
    full_text       BYTEA,
    page_count      INT,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'embedding', 'ready', 'failed')),
    embedding_model TEXT,
    error           TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (document_id, version_no)
);

CREATE TABLE IF NOT EXISTS chunks (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id  BIGINT NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content     BYTEA NOT NULL,
    embedding   VECTOR(1024) NOT NULL,  -- BGE-M3 dense
    UNIQUE (version_id, chunk_index)
);

-- OpenSQL의 pgvector가 HNSW 미지원이면 아래로 교체:
--   CREATE INDEX ... USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
    ON chunks USING hnsw (embedding vector_cosine_ops);

-- version_id에 FK를 걸지 않음: delete 이벤트가 이미 삭제된 버전 id를 기록해야 함
CREATE TABLE IF NOT EXISTS change_log (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id   BIGINT NOT NULL,
    op           TEXT NOT NULL CHECK (op IN ('insert', 'update', 'delete')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS change_log_unprocessed
    ON change_log (id) WHERE processed_at IS NULL;

CREATE OR REPLACE FUNCTION log_version_change() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO change_log (version_id, op) VALUES (NEW.id, 'insert');
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        -- content_hash(평문 SHA-256)만 비교한다. full_text는 암호문이라 같은 내용도
        -- 매번 다른 바이트가 되어 비교가 항상 참이 된다 — 재임베딩 무한루프의 원인.
        IF OLD.content_hash IS DISTINCT FROM NEW.content_hash THEN
            INSERT INTO change_log (version_id, op) VALUES (NEW.id, 'update');
        END IF;
        RETURN NEW;
    ELSE
        INSERT INTO change_log (version_id, op) VALUES (OLD.id, 'delete');
        RETURN OLD;
    END IF;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS document_versions_change ON document_versions;
CREATE TRIGGER document_versions_change
    AFTER INSERT OR UPDATE OR DELETE ON document_versions
    FOR EACH ROW EXECUTE FUNCTION log_version_change();

-- 검색 대상: 문서별 최신 ready 버전
CREATE OR REPLACE VIEW latest_ready_versions AS
SELECT DISTINCT ON (document_id) id, document_id, version_no
FROM document_versions
WHERE status = 'ready'
ORDER BY document_id, version_no DESC;
