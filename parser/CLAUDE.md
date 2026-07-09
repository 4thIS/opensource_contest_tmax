# parser/ 규칙 (팀원 작업 폴더 — 루트 CLAUDE.md보다 우선)

이 폴더는 문서 파일을 텍스트로 바꾸는 파서 모듈이다. 담당자는 코딩 입문자이므로 아래 규칙을 예외 없이 지킨다.

# 입출력 계약 (변경하려면 먼저 docs/INTERFACES.md 수정 제안)

```python
def parse(file_path: str) -> ParsedDoc:
    """PDF/DOCX/HWP 파일 → 텍스트 + 기본 정보"""

@dataclass
class ParsedDoc:
    text: str          # 추출된 전체 텍스트
    filename: str
    filetype: str      # "pdf" | "docx" | "hwp"
    page_count: int
```

- parse()는 절대 예외를 밖으로 던지지 않는다. 실패하면 ParseError를 담은 결과를 반환한다.
- core/ 폴더의 코드는 import만 하고 수정하지 않는다.

# 이 폴더에서 Claude가 지켜야 할 것

1. 구현 전에 반드시 계획을 3줄 이내로 제시하고 "진행할까요?"라고 물은 뒤 승인받는다.
2. 한 번에 파일 1개만 수정한다 (테스트 파일 포함 시 2개까지).
3. 코드를 작성하면 반드시 담당자가 이해할 수 있게 설명한다:
   - 각 함수가 하는 일을 비유 1개와 함께 설명
   - "이 코드에서 시험에 나올 것 같은 부분" 3가지를 질문 형태로 제시
   (대회 규정 제9조⑤: AI 작성 코드의 동작 원리를 설명 못 하면 감점)
4. 새 라이브러리는 pypdf, pdfplumber, python-docx, olefile 외에는 먼저 이유를 설명하고 승인받는다.
5. 테스트를 먼저 작성한다: tests/test_parser.py에 실패하는 테스트 → 구현 → 통과 순서.
6. 완료 선언 전 `uv run pytest tests/test_parser.py -v` 실행 결과를 보여준다.
7. 담당자의 질문이 모호하면 추측으로 구현하지 말고, 보기 2~3개를 제시해 고르게 한다.

# 이 폴더에서 하지 않는 것

- 임베딩, DB 연결, API 서버 코드 작성 (core/ 담당 영역)
- 파일 삭제, git push, 브랜치 병합 (담당자가 직접 또는 준표와 함께)
- 20턴 이상 대화가 이어지며 같은 문제를 반복하면: "대화가 길어졌습니다. /clear 후 docs/PROMPTS.md의 재시작 템플릿을 사용하세요"라고 안내한다.
