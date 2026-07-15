# DOCX 파서 설계 (이슈 #9)

작성: 2026-07-15, 준표. 실행: 태경 (plan: `../plans/2026-07-15-파서-docx.md`).

## 배경·목표

PR #8로 PDF 추출이 끝났다. 합의한 순서(PDF → DOCX → HWP)의 다음 단계로,
`parse()`가 `.docx`를 처리하게 한다. 코퍼스 DOCX 3개:
`31_biz_plan_startup.docx`, `34_research_plan_sample.docx`, `35_paper_guideline_snu.docx`.

## 설계 결정과 근거

1. **라이브러리 = python-docx (MIT)** — parser/CLAUDE.md 승인 목록에 있음.
   import 이름은 `docx` (`from docx import Document`).
2. **표(table) 텍스트도 추출한다** — `31_biz_plan_startup.docx`(사업계획서 양식)는
   내용 대부분이 표 안에 있다. 문단만 추출하면 텍스트가 거의 빈다.
   문단 전체 → 표 전체 순서로 이어 붙인다(문서 내 원래 위치 순서는 보존하지
   않는다 — 순서 보존은 내부 XML 순회가 필요해 입문 단계에서 제외, 임베딩
   청킹에는 치명적이지 않음).
3. **page_count = 0** — DOCX는 페이지 수가 렌더링 시점에 결정되므로 알 수 없음.
   INTERFACES.md: "알 수 없으면 0".
4. **함수명 `_parse_docx(file_path: str, filename: str) -> ParsedDoc`** —
   기존 `_parse_pdf`와 같은 시그니처 패턴. 예외는 밖으로 던지지 않고
   `error=f"{type(e).__name__}: {e}"`로 변환 (기존 패턴 동일).
5. **결정적 테스트는 합성 DOCX로** — python-docx로 tmp_path에 직접 만든 파일을
   파싱한다. 코퍼스 없이도 CI에서 돌고, 코퍼스 본문 단언 금지(보안규칙 9)도
   지켜진다. 코퍼스 테스트는 기존 패턴대로 skipif/RUN_CORPUS_TESTS 게이트.

## 완료 기준

1. 코퍼스 DOCX 3개 모두 `parse()` 성공 — `error=None`이고 `text` 비어있지 않음
   (스윕 테스트는 PDF와 달리 **엄격**: 3개 전부 성공해야 통과).
2. `uv run pytest tests/test_parser.py -v` 통과 (코퍼스 없는 머신에서는 skip 허용).
3. `docs/THIRD_PARTY.md`에 python-docx 1줄 추가, `uv.lock` 커밋 포함.
4. 브랜치 `tk/파서-docx` → PR, 본문에 `Closes #9`.

## 제약 (보안)

- 문서 안의 매크로·OLE 개체·외부 링크는 실행·추적하지 않는다 — 텍스트만 추출.
- error 메시지에 문서 본문 내용을 넣지 않는다 (파일명·실패 사유만).
- 테스트에서 코퍼스 문서의 실제 내용(이름·연락처 등)을 단언하지 않는다.
