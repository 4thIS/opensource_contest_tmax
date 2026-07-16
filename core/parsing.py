"""parser 모듈 어댑터 (설계: core/API.md).

태경의 parser.parse()가 구현되면 그대로 쓰고, 아직 없으면 txt 폴백으로 동작한다.
"""

from dataclasses import dataclass


@dataclass
class ParsedDoc:
    """INTERFACES.md 계약과 같은 필드 — 폴백용."""

    text: str
    filename: str
    filetype: str
    page_count: int
    error: str | None = None


try:
    from parser import parse as _parse  # INTERFACES.md 계약 (태경 담당)
except ImportError:
    _parse = None


def parse_file(file_path: str, filename: str, filetype: str):
    """ParsedDoc(계약 필드)를 반환. 예외를 던지지 않는다."""
    if filetype == "txt":
        # txt는 parser 계약(pdf/docx/hwp) 밖 — core가 직접 처리 (INTERFACES.md)
        try:
            with open(file_path, encoding="utf-8") as f:
                return ParsedDoc(f.read(), filename, "txt", 0)
        except (OSError, UnicodeDecodeError) as e:
            return ParsedDoc("", filename, "txt", 0, error=type(e).__name__)
    if _parse is not None:
        return _parse(file_path)
    return ParsedDoc(
        "", filename, filetype, 0, error=f"parser 미구현 — txt만 지원 ({filetype} 불가)"
    )
