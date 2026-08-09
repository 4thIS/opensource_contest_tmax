# core MCP 검색 서버 설계

승인일: 2026-07-14. 결정: search + get_document 도구 2개 / stdio transport.

## 구조

```
MCP 클라이언트 (Claude Code/Desktop)
  │ stdio (JSON-RPC)
  ▼
core/mcp_server.py  FastMCP — 도구 2개, 얇은 레이어
  │  질의 → BGE-M3 임베딩(프로세스당 1회 lazy 로딩)
  ▼
core/search.py      검색 로직 — MCP와 분리, 단독 테스트
  │  latest_ready_versions JOIN — 최신 ready 버전 청크만
  ▼
PostgreSQL + pgvector (코사인 거리 ORDER BY)
```

## 도구

- `search_documents(query, top_k=5)` → `[{document_id, filename, version_no,
  chunk_index, content, score}]` — score는 1 - 코사인거리, 내림차순.
  무관 질의는 빈 리스트(절대 하한 SEARCH_MIN_SCORE 기본 0.47 + 1위 대비 80% 컷,
  GET /search와 동일한 filter_relevant 적용)
- `get_document_info(document_id)` → 문서 메타 + 버전 이력 (검색 출처 확인용)

## 외부 입력 방어

- SQL 전부 파라미터 바인딩 (MCP 질의는 외부 입력 — 보안규칙 4)
- top_k는 1~20 클램프, query는 1000자로 절단

## 실행·연동

```bash
DATABASE_URL=... uv run python -m core.mcp_server          # stdio 서버
claude mcp add opensql-doc -e DATABASE_URL=... -- uv run python -m core.mcp_server
```

## 테스트

- search.py: 실제 DB + fake 벡터 — 유사도 정렬 / 최신 ready만 / top_k 클램프 / 문서 조회
- mcp_server: stdio JSON-RPC 스모크 (tools/list, tools/call — 실모델 1회)
