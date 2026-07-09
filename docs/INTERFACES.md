# 모듈 간 계약 (INTERFACES)

모듈 경계를 넘는 함수·타입은 여기에 정의된 것만 사용한다.
바꾸고 싶으면 이 문서 수정을 먼저 제안하고 팀 합의 후 코드에 반영한다.

## parser → core

```python
# parser/__init__.py 가 노출하는 유일한 공개 API
def parse(file_path: str) -> ParsedDoc: ...

@dataclass
class ParsedDoc:
    text: str          # 추출된 전체 텍스트 ("" 가능)
    filename: str      # 원본 파일명
    filetype: str      # "pdf" | "docx" | "hwp"
    page_count: int    # 알 수 없으면 0
    error: str | None  # 실패 시 사유, 성공 시 None
```

규칙:
- parse()는 예외를 던지지 않는다. 실패는 error 필드로 전달한다.
- core는 ParsedDoc의 내부 구현을 모른 채 위 필드만 사용한다.

## core 내부 단계 (준표 담당, 참고용)

```
upload API → parse() → chunk(text) → embed(chunks) → OpenSQL 저장
                                         ↑
                     CDC 변경 감지 시 재임베딩도 같은 embed() 사용
MCP search(query) → embed(query) → pgvector 유사도 검색 → 결과 반환
```

## 변경 이력

- 2026-07-09: 최초 작성 (parse 계약 v1)
