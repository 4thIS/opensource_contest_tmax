# core DB 스키마 설계

승인일: 2026-07-14. 결정: 전체 버전 이력 보존 / 트리거 기반 CDC / HNSW 인덱스.

## 테이블

```
documents          논리 문서 1개 (id, filename, filetype, created_at)
document_versions  업로드 1회 = 버전 1개
                   (document_id FK, version_no, content_hash, full_text,
                    page_count, status, embedding_model, error, created_at)
chunks             검색 단위 (version_id FK, chunk_index, content, embedding vector(1024))
change_log         CDC 이벤트 (version_id, op, created_at, processed_at)
```

- 버전 정책: 재업로드 시 `version_no + 1` 새 row. 이전 버전 청크·벡터 보존.
- 새 버전 판정은 API 책임: `document_id` 지정 재업로드 → 새 버전, 미지정 → 새 문서.
- `content_hash`(sha256) 동일하면 재임베딩 스킵.
- `status`: `pending → embedding → ready | failed`.

## CDC 규칙 (무한루프 방지 핵심)

`document_versions` 트리거는 다음만 `change_log`에 기록한다:

- INSERT: 항상 (`op = 'insert'`)
- UPDATE: `content_hash` 또는 `full_text`가 실제로 바뀐 경우만 (`op = 'update'`)
  — 워커가 `status = 'ready'`로 갱신할 때 로그가 또 쌓이면 재임베딩 무한루프가 되므로 제외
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
