# core DB 스키마 설계

승인일: 2026-07-14. 결정: 전체 버전 이력 보존 / 트리거 기반 CDC / HNSW 인덱스.
갱신 2026-07-30: 본문 컬럼 암호화 (설계: `../docs/superpowers/specs/2026-07-29-aria-문서암호화-design.md`).

## 테이블

```
documents          논리 문서 1개 (id, filename, filetype, created_at)
document_versions  업로드 1회 = 버전 1개
                   (document_id FK, version_no, content_hash, full_text[암호문],
                    page_count, status, embedding_model, error, created_at)
chunks             검색 단위 (version_id FK, chunk_index, content[암호문], embedding vector(1024))
change_log         CDC 이벤트 (version_id, op, created_at, processed_at)
```

## 암호화 (OpenSQL opencrypto)

`full_text`와 `chunks.content`는 **BYTEA 암호문**이다. 청크를 이어 붙이면 사실상 원문이라
둘 중 하나만 암호화하면 의미가 없다.

- 암·복호화는 DB 안에서 일어난다 — `pgp_sym_encrypt` / `pgp_sym_decrypt`. SQL 조각 생성은
  `core/crypto.py`가 전담한다.
- 키는 `DOC_ENC_KEY` 환경변수에서 읽어 **쿼리 파라미터로만** 전달하고 DB에 저장하지 않는다.
  그래야 DB가 통째로 유출돼도 복호화가 불가능하다.
- 알고리즘은 `DOC_CIPHER_ALGO`로 전환한다: 로컬·CI는 `aes256`(pgcrypto), OpenSQL 배포는
  `aria256`(opencrypto, 국산 표준 암호).
- 확장은 조건 설치한다 — opencrypto 우선, 없으면 pgcrypto. 둘은 같은 함수명을 export해
  **공존할 수 없으므로** 반드시 하나만 설치하며, 동시 실행 경쟁을 막기 위해
  `pg_advisory_xact_lock`으로 직렬화한다.
- **암호화하지 않는 것**: `embedding`(암호화하면 유사도 계산 불가), `content_hash`, `filename`.
  이 한계는 설계 문서에 상세히 적혀 있다 — "내용은 못 읽는다"까지만 주장한다.

- 버전 정책: 재업로드 시 `version_no + 1` 새 row. 이전 버전 청크·벡터 보존.
- 새 버전 판정은 API 책임: `document_id` 지정 재업로드 → 새 버전, 미지정 → 새 문서.
- `content_hash`(sha256) 동일하면 재임베딩 스킵.
- `status`: `pending → embedding → ready | failed`.

## CDC 규칙 (무한루프 방지 핵심)

`document_versions` 트리거는 다음만 `change_log`에 기록한다:

- INSERT: 항상 (`op = 'insert'`)
- UPDATE: **`content_hash`가 실제로 바뀐 경우만** (`op = 'update'`)
  — 워커가 `status = 'ready'`로 갱신할 때 로그가 또 쌓이면 재임베딩 무한루프가 되므로 제외.
  `full_text`는 비교 대상에서 뺐다: 암호문은 같은 내용도 매번 다른 바이트가 되어(salt·IV 자동)
  비교가 항상 참이 되기 때문이다. 평문 SHA-256인 `content_hash`가 내용 변경 감지를 담당하므로
  기능 손실은 없다.
- DELETE: 항상 (`op = 'delete'`, 청크 정리용)

워커 polling: `SELECT ... WHERE processed_at IS NULL ORDER BY id FOR UPDATE SKIP LOCKED`
(동시 워커 안전). 처리 후 `processed_at = now()`.

## 검색 대상

문서별 최신 `ready` 버전의 청크만. `latest_ready_versions` 뷰 사용:

```sql
SELECT DISTINCT ON (document_id) id, document_id, version_no
FROM document_versions WHERE status = 'ready'
ORDER BY document_id, version_no DESC
```

## 인덱스

- `chunks.embedding`: HNSW `vector_cosine_ops` (증분 갱신 가능 — CDC와 궁합)
- OpenSQL의 pgvector가 HNSW 미지원이면 IVFFlat으로 폴백 (schema.sql 주석 참조)

## 파일

- `core/schema.sql` — 멱등 DDL (반복 적용 안전)
- `core/db.py` — `get_conn(dsn)`, `init_schema(conn)`
- `tests/test_schema.py` — 스키마·트리거·벡터 검색 테스트 (DB 미기동 시 skip)
