# 버전 diff 설계 — 개정본에서 무엇이 바뀌었나

작성: 2026-08-09, 준표·Claude 합의 (로드맵 회의, 이슈 #43). 실행: 준표 (core/ 소관).

## 배경·목표

우리 서사의 중심은 CDC다: "개정되면 스스로 갱신된다." 그런데 현재는 갱신 *결과*만
보여주고, **무엇이 바뀌었는지**는 사람이 두 버전을 눈으로 비교해야 한다.
`document_versions`가 이전 버전을 보존하고 있으면서 그 데이터를 쓰는 기능이 없다 —
보존의 존재 이유를 증명하지 못하고 있다.

**목표**: 같은 문서의 두 버전을 비교해 추가·삭제된 내용을 API와 MCP 도구로 노출한다.
"개정에서 뭐가 바뀌었어?"라는 자연어 질문에 MCP 클라이언트가 답할 수 있게 한다.

**하지 않는 것 (범위 제한, 이슈 #43 회의 결정)**:
- 스키마 변경 없음. 임베딩·검색 경로 무접촉 — 기존 실측값(0.25초, 0.47 하한) 유효 유지.
- 시연 영상 대본(#40) 불변. 이 기능은 보고서 '핵심 기능'·README·2차 기능테스트 카드로만 쓴다.
- 렌더링(HTML diff 뷰) 없음. 데모 UI 변경 없음 (YAGNI — 소비자는 MCP 클라이언트다).

## 설계 결정과 근거

### 1. 비교 단위 — 라인 diff (조문 diff의 근사)

파서 출력(`full_text`)은 문단·조문 단위로 줄이 나뉜다. 따라서 표준 라이브러리
`difflib`의 라인 비교만으로 "제12조가 바뀌었다" 수준의 결과가 나온다.
문장 단위·단어 단위 diff는 구현 비용 대비 이득이 없다 (YAGNI).

### 2. 반환 형식 — 구조화 JSON (unified diff 텍스트 아님)

주 소비자가 MCP 클라이언트(LLM)다. unified diff 텍스트는 LLM이 다시 파싱해야 하고
JSON 안에 넣으면 이스케이프로 지저분해진다. `added`/`removed` 줄 목록 + 통계가
요약·재구성에 가장 좋다.

```json
{
  "document_id": 3,
  "filename": "동창회칙.hwp",
  "from_version": 1,
  "to_version": 2,
  "added":   ["제8조 정기총회는 매년 12월 중 개최한다.", "..."],
  "removed": ["제12조 정기총회는 매년 3월 중 개최한다.", "..."],
  "stats":   {"added": 4, "removed": 3},
  "truncated": false
}
```

### 3. 크기 상한 — added/removed 각 200줄

문서 전체가 교체된 경우(사실상 다른 문서) diff가 원문 두 벌 크기로 폭주한다.
MCP 응답이 클라이언트 컨텍스트를 삼키지 않도록 각 목록 200줄에서 자르고
`truncated: true`로 알린다. 200줄이면 규정집 개정의 실사용 범위를 넉넉히 덮는다.

### 4. 버전 선택 — 기본은 "최신 vs 직전", 명시 지정 가능

- 기본값: `to` = 최대 `version_no`, `from` = 그 직전 `version_no`.
- 쿼리 파라미터로 임의 두 버전 지정 가능 (`from_version`, `to_version`).
- **`status` 조건 없음** — diff는 임베딩과 무관하므로 `full_text`만 있으면 비교한다.
  pending 버전도 비교 대상이다. (ready로 제한하면 "업로드 직후 뭐가 바뀌었나"를
  물을 수 없다 — 임베딩 완료를 기다릴 이유가 없는 질문이다.)

### 5. 복호화 — 기존 읽기 경로 재사용

`full_text`는 BYTEA 암호문이다. 검색 경로가 이미 쓰는 `crypto.decrypt_sql()`로
**DB 내부에서** 복호화하며, 키는 앱 환경변수로만 존재한다는 기존 원칙 그대로.
SQL은 전 구간 파라미터 바인딩 (document_id·version_no는 외부 입력이다).

### 6. 모듈 배치 — core/diff.py 신규 (기존 3층 패턴)

`search_chunks`가 api.py와 mcp_server.py 양쪽에서 호출되는 구조와 동일하게,
diff 로직을 `core/diff.py`에 두고 양쪽이 thin wrapper로 호출한다.
api.py(331줄)에 로직을 넣지 않는다 — 이미 충분히 크다.

## 인터페이스

### HTTP API (core/api.py)

```
GET /documents/{document_id}/diff?from_version=1&to_version=2
```

| 상황 | 응답 |
|---|---|
| 정상 | 200, 위 JSON |
| 문서 없음 / 지정 버전 없음 | 404 |
| 버전이 1개뿐 (기본 호출 시) | 400 "비교할 이전 버전이 없다" |
| from_version == to_version | 400 |

### MCP 도구 (core/mcp_server.py)

```python
@mcp.tool()
def get_document_diff(document_id: int,
                      from_version: int | None = None,
                      to_version: int | None = None) -> dict:
    """문서의 두 버전을 비교해 추가·삭제된 내용을 반환한다.
    버전을 지정하지 않으면 최신 버전과 그 직전 버전을 비교한다."""
```

오류는 기존 `get_document_info` 관례대로 `{"error": "..."}` dict로 반환한다
(stdio MCP에서 예외보다 클라이언트 친화적).

### core/diff.py

```python
def diff_versions(conn, document_id: int,
                  from_no: int | None = None,
                  to_no: int | None = None,
                  max_lines: int = 200) -> dict
```

문서·버전 미존재는 `LookupError`, 비교 불가(버전 1개, from==to)는 `ValueError`를
올리고, api.py가 404/400으로, mcp_server.py가 `{"error": ...}`로 번역한다.

## 작업 분할 (파일 3개 규칙)

### PR 1 — `jp/버전-diff`: 로직 + API

- `core/diff.py` (신규): `diff_versions()` + 내부 헬퍼
- `core/api.py`: `GET /documents/{id}/diff` 엔드포인트 (thin)
- `tests/test_diff.py` (신규)

### PR 2 — `jp/버전-diff-mcp`: MCP + 문서

- `core/mcp_server.py`: `get_document_diff` 도구 (thin)
- `tests/test_mcp.py` (신규): 도구 함수를 직접 호출해 정상·오류 dict 반환을 검증
  (MCP 전용 테스트 파일은 아직 없다 — 기존 도구들은 search.py 계층 테스트로 커버되는데,
  이번 도구는 오류→`{"error": ...}` 번역 로직이 있어 그 번역을 검증한다. stdio 기동 불필요)
- `README.md`: API 표·MCP 도구 표·로드맵 체크 갱신

보고서 '핵심 기능 9' 추가는 PR 2 머지 후 태경에게 요청 (이슈 #43 단계 3과 병합).

## 인터페이스 영향

- 모듈 간 계약 변경 없음 — parser/와의 접점 없음, docs/INTERFACES.md 수정 불필요.
- 기존 API·MCP 도구 시그니처 불변. 추가만 있다.

## 테스트 전략

`tests/test_diff.py`, 기존 test_api.py 패턴(TestClient + 실제 DB) 준수:

1. **기본 diff 정확성** — v1 업로드 → v2 업로드(내용 수정) → 기본 호출이
   추가·삭제 줄을 정확히 가른다 (합성 텍스트, demo_cdc의 V1/V2 스타일)
2. **버전 명시 지정** — `from_version=1&to_version=2`가 기본 호출과 동일 결과
3. **버전 1개뿐** → 400
4. **없는 문서 / 없는 버전** → 404
5. **from == to** → 400
6. **truncated** — 201줄 이상 바뀐 합성 문서에서 `truncated: true`·200줄 상한 확인

암호화 경로는 기존 테스트가 aes256(로컬)/aria256(VM)으로 이미 검증하므로
diff 테스트는 알고리즘을 가리지 않는다.

## 완료 조건

- [ ] PR 1: `uv run pytest` 전체 통과 (로컬 aes256 기준 119+ passed)
- [ ] PR 2: MCP 클라이언트(Claude)에서 `get_document_diff` 실호출 확인
- [ ] 코퍼스 26/27 회칙 쌍으로 수동 확인 — "정기총회 3월→12월"이 diff에 나타난다
- [ ] OpenSQL VM(aria256)에서 전체 테스트 재확인
- [ ] README 로드맵 "버전 diff" 체크
