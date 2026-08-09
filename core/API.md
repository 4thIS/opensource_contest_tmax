# core 업로드 API 설계

승인일: 2026-07-14. 결정: parser 계약 import + txt 폴백 / 원본 보관 안 함 / 업로드 2 + 삭제 1 + 조회 7.

## 엔드포인트

| 메서드 | 경로 | 동작 | 응답 |
|---|---|---|---|
| POST | /documents | 신규 업로드 → 파싱 → documents + version(v1) | 201 {document_id, version_id, status} |
| POST | /documents/{id}/versions | 재업로드. 최신 버전과 해시 같으면 스킵 | 200 {skipped: true} / 201 새 버전 |
| DELETE | /documents/{id} | 문서 삭제 → 버전·청크 CASCADE 제거, change_log에 delete 이벤트 기록 | 200 {document_id, filename, deleted_versions} / 404 |
| GET | /documents | 목록 + 최신 버전 상태 | 200 |
| GET | /documents/{id} | 문서 + 버전 이력 | 200 / 404 |
| GET | /documents/{id}/diff?from_version=&to_version= | 두 버전 비교 → 추가·삭제 줄. 미지정 시 최신 vs 직전 | 200 {added, removed, stats, truncated} / 404 / 400 |
| GET | /search?q=&top_k= | 벡터 유사도 검색 (무관 질의는 filter_relevant로 빈 리스트) | 200 {query, results} / 400 |
| GET | /changelog?limit= | 변경 로그 이벤트 조회 (limit 1~100 클램프) | 200 {events} |
| GET | /health | DB 도달성·워커 정체·버전 상태 통계 (임베딩 모델은 건드리지 않음) | 200 ok / 503 unavailable·degraded |
| GET | /demo | 검색 데모 UI (정적 HTML) | 200 text/html |

임베딩은 API 밖 — INSERT → 트리거 → change_log → 워커 (EMBEDDING.md의 단일 경로).

## 파서 어댑터 (core/parsing.py)

- `parser.parse()`(INTERFACES.md 계약)를 try import.
  미구현이면 `.txt` 전용 내장 폴백 — 태경 구현 시 PDF/DOCX/HWP 자동 활성화.
- 업로드 스트림은 임시 파일로 저장해 `parse(file_path)` 호출, 응답 전 삭제 (원본 보관 안 함).

## 검증·에러 (보안규칙 5)

- 파일명에 `..`·`/`·`\` → 400. 확장자 화이트리스트(pdf/docx/hwp/txt) 외 → 415.
- 50MB 초과 → 413.
- 파싱 실패 → 422, version row 미생성 — 실패 버전이 워커로 흘러가
  빈 임베딩 상태로 ready 되는 오염을 차단. 응답에 본문 내용 미포함.
- 없는 document_id → 404.

## 스키마 변경

- `documents.filetype` CHECK에 'txt' 추가 (폴백 파서용).
  멱등 스크립트 특성상 기존 dev DB는 컨테이너 재생성 필요. 테스트는 매번 drop/재생성이라 무영향.

## 테스트 (tests/test_api.py)

TestClient + 실제 DB(미기동 시 skip). 업로드/스킵/새버전/파일명·확장자·크기 검증/404/
목록·이력/워커 연계(process_pending 후 ready) — fake embed 주입.
