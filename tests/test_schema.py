"""core 스키마 테스트 — PostgreSQL+pgvector 필요 (미기동 시 skip).

로컬 DB 기동: docker start opensql-dev
최초 생성:   docker run -d --name opensql-dev -e POSTGRES_PASSWORD=dev -p 5436:5432 pgvector/pgvector:pg16
             docker exec opensql-dev psql -U postgres -c "CREATE DATABASE opensql_doc"

전용 DB명(opensql_doc)을 쓰는 이유: DSN이 실수로 다른 Postgres를 가리켜도
해당 DB가 없어 접속 실패 → skip 되므로, 남의 데이터에 DROP TABLE 할 위험이 없다.
"""

import os
from pathlib import Path

import pytest

from core import crypto

psycopg = pytest.importorskip("psycopg")

DSN = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:dev@localhost:5436/opensql_doc"
)


def _db_available() -> bool:
    try:
        with psycopg.connect(DSN, connect_timeout=2):
            return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _db_available(), reason="PostgreSQL 미기동 — opensql-dev 컨테이너 필요"
)


@pytest.fixture(autouse=True)
def _test_enc_key(monkeypatch):
    """테스트 전용 더미 키 — 실제 운영 키는 .env에만 둔다."""
    monkeypatch.setenv("DOC_ENC_KEY", "test-only-dummy-key-not-for-production")


@pytest.fixture()
def conn():
    from core.db import get_conn, init_schema

    with get_conn(DSN) as c:
        with c.cursor() as cur:
            cur.execute("DROP VIEW IF EXISTS latest_ready_versions")
            cur.execute(
                "DROP TABLE IF EXISTS change_log, chunks, document_versions, documents CASCADE"
            )
        c.commit()
        init_schema(c)
        yield c


def _insert_version(c, filename="a.pdf", content_hash="h1", version_no=1, doc_id=None):
    with c.cursor() as cur:
        if doc_id is None:
            cur.execute(
                "INSERT INTO documents (filename, filetype) VALUES (%s, %s) RETURNING id",
                (filename, "pdf"),
            )
            doc_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO document_versions
               (document_id, version_no, content_hash, full_text, status)
               VALUES (%s, %s, %s, %s, 'pending') RETURNING id""",
            (doc_id, version_no, content_hash, "본문".encode("utf-8")),
        )
        ver_id = cur.fetchone()[0]
    c.commit()
    return doc_id, ver_id


def test_init_schema_creates_tables_and_view(conn):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT table_name FROM information_schema.tables
               WHERE table_schema = 'public'"""
        )
        tables = {r[0] for r in cur.fetchall()}
    assert {"documents", "document_versions", "chunks", "change_log"} <= tables

    with conn.cursor() as cur:
        cur.execute("SELECT * FROM latest_ready_versions")  # 뷰 존재 확인


def test_init_schema_is_idempotent(conn):
    from core.db import init_schema

    init_schema(conn)  # 두 번째 적용에서 예외 없어야 함


def test_version_insert_writes_change_log(conn):
    _, ver_id = _insert_version(conn)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT op, processed_at FROM change_log WHERE version_id = %s", (ver_id,)
        )
        rows = cur.fetchall()
    assert rows == [("insert", None)]


def test_status_update_does_not_write_change_log(conn):
    _, ver_id = _insert_version(conn)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE document_versions SET status = 'ready' WHERE id = %s", (ver_id,)
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM change_log WHERE version_id = %s AND op = 'update'",
            (ver_id,),
        )
        assert cur.fetchone()[0] == 0  # status 변경은 재임베딩 대상 아님 (무한루프 방지)


def test_content_update_writes_change_log(conn):
    _, ver_id = _insert_version(conn)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE document_versions SET content_hash = %s, full_text = %s WHERE id = %s",
            ("h2", "수정 본문".encode("utf-8"), ver_id),
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM change_log WHERE version_id = %s AND op = 'update'",
            (ver_id,),
        )
        assert cur.fetchone()[0] == 1


def test_latest_ready_versions_picks_max_version(conn):
    doc_id, v1 = _insert_version(conn, version_no=1)
    _, v2 = _insert_version(conn, doc_id=doc_id, version_no=2, content_hash="h2")
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE document_versions SET status = 'ready' WHERE id IN (%s, %s)",
            (v1, v2),
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM latest_ready_versions WHERE document_id = %s", (doc_id,)
        )
        assert [r[0] for r in cur.fetchall()] == [v2]


def _vec(values: list[float]) -> str:
    return "[" + ",".join(map(str, values)) + "]"


def test_txt_filetype_allowed(conn):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO documents (filename, filetype) VALUES ('a.txt', 'txt') RETURNING id"
        )
        assert cur.fetchone()[0]  # 폴백 파서(txt) 지원 — CHECK 제약에 포함돼야 함
    conn.rollback()


def test_vector_cosine_search(conn):
    _, ver_id = _insert_version(conn)

    e1 = _vec([1.0] + [0.0] * 1023)  # 질의와 같은 방향
    e2 = _vec([0.0, 1.0] + [0.0] * 1022)
    # content는 암호문(BYTEA)이라 넣을 때 암호화하고 꺼낼 때 복호화한다.
    # 벡터 검색 자체는 embedding 컬럼만 보므로 암호화의 영향을 받지 않는다 —
    # 이 테스트가 확인하려는 것이 바로 그 점이다.
    insert_sql = (
        "INSERT INTO chunks (version_id, chunk_index, content, embedding) "
        f"VALUES (%s, %s, {crypto.encrypt_sql()}, %s::vector)"
    )
    with conn.cursor() as cur:
        cur.execute(insert_sql, (ver_id, 0, "청크A", crypto.enc_key(), e1))
        cur.execute(insert_sql, (ver_id, 1, "청크B", crypto.enc_key(), e2))
    conn.commit()

    query = _vec([1.0] + [0.0] * 1023)
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {crypto.decrypt_sql('content')} FROM chunks "
            "ORDER BY embedding <=> %s::vector LIMIT 1",
            (crypto.enc_key(), query),
        )
        assert cur.fetchone()[0] == "청크A"


def test_full_text_is_bytea(conn):
    """암호문을 담아야 하므로 BYTEA다."""
    with conn.cursor() as cur:
        cur.execute(
            """SELECT data_type FROM information_schema.columns
               WHERE table_name = 'document_versions' AND column_name = 'full_text'"""
        )
        assert cur.fetchone()[0] == "bytea"


def test_exactly_one_crypto_extension_installed(conn):
    """opencrypto와 pgcrypto는 같은 함수명을 써서 공존할 수 없다."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM pg_extension WHERE extname IN ('opencrypto', 'pgcrypto')"
        )
        assert cur.fetchone()[0] == 1


def test_pgp_sym_functions_available(conn):
    """어느 확장이 깔렸든 우리가 쓸 함수는 존재해야 한다."""
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_proc WHERE proname = 'pgp_sym_encrypt'")
        assert cur.fetchone()[0] > 0


def test_trigger_ignores_ciphertext_change(conn):
    """암호문은 매번 달라지므로 full_text 변경만으로는 CDC 이벤트가 생기면 안 된다.

    content_hash가 그대로면 내용이 안 바뀐 것 — 재임베딩 대상이 아니다.
    """
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO documents (filename, filetype) VALUES ('t.txt', 'txt') RETURNING id"
        )
        doc_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO document_versions (document_id, version_no, content_hash, full_text)
               VALUES (%s, 1, 'samehash', %s) RETURNING id""",
            (doc_id, b"ciphertext-v1"),
        )
        ver_id = cur.fetchone()[0]
        conn.commit()

        cur.execute("DELETE FROM change_log")  # INSERT 이벤트 제거 — UPDATE만 관찰
        conn.commit()

        # 해시는 같고 암호문만 바뀐 상황 = 재암호화만 일어난 경우
        cur.execute(
            "UPDATE document_versions SET full_text = %s WHERE id = %s",
            (b"ciphertext-v2-different", ver_id),
        )
        conn.commit()

        cur.execute("SELECT count(*) FROM change_log")
        assert cur.fetchone()[0] == 0, "암호문 변경만으로 재임베딩 이벤트가 생기면 안 된다"


def _read_crypto_extension_do_block() -> str:
    """core/schema.sql에서 암호화 확장 조건 설치 DO 블록만 추출한다.

    테스트에 SQL을 복붙하면 스키마가 바뀔 때 테스트가 못 따라가므로,
    실제 실행되는 스키마 파일에서 직접 읽어온다. 이 파일에 "DO $$"로
    시작하는 블록이 정확히 하나뿐이라는 전제에 의존한다 — 두 번째 DO 블록이
    추가되면 이 추출 로직도 같이 손봐야 한다.
    """
    schema_path = Path(__file__).resolve().parent.parent / "core" / "schema.sql"
    text = schema_path.read_text(encoding="utf-8")
    start = text.index("DO $$")
    end = text.index("$$;", start) + len("$$;")
    return text[start:end]


def test_do_block_installs_extension_when_missing(conn):
    """DO 블록의 실제 설치 분기(ELSIF/ELSE)를 검증한다.

    conn 픽스처는 테이블만 DROP하고 확장은 그대로 두므로, 확장이 이미
    설치돼 있으면 DO 블록은 매번 첫 IF의 RETURN으로 스킵된다 — 설치
    로직 자체는 한 번도 실행되지 않고도 다른 테스트들이 통과할 수 있다.
    여기서는 확장을 지운 뒤 DO 블록을 다시 실행해 설치 분기가 실제로
    동작하는지 확인하고, 마지막에 반드시 롤백해 원상 복구한다
    (확장 설치·삭제도 DDL이라 트랜잭션 안에서 롤백 가능하다).
    """
    do_block = _read_crypto_extension_do_block()

    with conn.cursor() as cur:
        cur.execute(
            "SELECT extname FROM pg_extension WHERE extname IN ('opencrypto', 'pgcrypto')"
        )
        row = cur.fetchone()
        assert row is not None, "테스트 DB에 사전 설치된 암호화 확장이 없다"
        installed = row[0]
        assert installed in ("opencrypto", "pgcrypto")  # 식별자로 쓰기 전 안전한 값인지 확인

    # 여기부터 실제로 DB를 변경한다. pytest 픽스처는 테스트 실패 여부와 무관하게
    # 제너레이터가 정상 종료되면 커넥션을 커밋하므로, 아래에서 assert가 실패해도
    # try 없이 두면 확장이 지워진 채로 커밋되어 공용 테스트 DB가 망가진다.
    # 반드시 finally에서 롤백해 원상 복구를 보장한다.
    try:
        with conn.cursor() as cur:
            cur.execute(f"DROP EXTENSION {installed} CASCADE")

            cur.execute(
                "SELECT count(*) FROM pg_extension WHERE extname IN ('opencrypto', 'pgcrypto')"
            )
            assert cur.fetchone()[0] == 0  # 드롭 확인 — 이제 RETURN 가드를 타면 안 됨

            cur.execute(do_block)

            cur.execute(
                "SELECT count(*) FROM pg_extension WHERE extname IN ('opencrypto', 'pgcrypto')"
            )
            assert cur.fetchone()[0] == 1  # 설치 분기가 실제로 확장을 다시 설치했다
    finally:
        conn.rollback()  # 드롭+재설치를 모두 되돌려 다른 테스트·환경에 영향 없게 한다

    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM pg_extension WHERE extname IN ('opencrypto', 'pgcrypto')"
        )
        assert cur.fetchone()[0] == 1  # 롤백 후 원상 복구 확인


def test_chunks_content_is_bytea(conn):
    """청크 본문도 암호문을 담아야 하므로 BYTEA다.

    청크를 이어 붙이면 사실상 원문이라, 여기가 평문이면 full_text 암호화가 무의미해진다.
    """
    with conn.cursor() as cur:
        cur.execute(
            """SELECT data_type FROM information_schema.columns
               WHERE table_name = 'chunks' AND column_name = 'content'"""
        )
        assert cur.fetchone()[0] == "bytea"
