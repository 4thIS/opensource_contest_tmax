"""문서 파서 — parse(file_path) -> ParsedDoc (docs/INTERFACES.md 계약).

parse()는 절대 예외를 밖으로 던지지 않는다. 실패는 error 필드에 사유를 담아 반환한다.
core/parsing.py 가 `from parser import parse` 로 이 함수를 사용한다.
"""

import os
from dataclasses import dataclass

from pypdf import PdfReader


@dataclass
class ParsedDoc:
    text: str          # 추출된 전체 텍스트 ("" 가능)
    filename: str      # 원본 파일명
    filetype: str      # "pdf" | "docx" | "hwp"
    page_count: int    # 알 수 없으면 0
    error: str | None = None  # 실패 시 사유, 성공 시 None


def parse(file_path: str) -> ParsedDoc:
    filename = os.path.basename(file_path)
    ext = os.path.splitext(file_path)[1].lower().lstrip(".")
    if ext == "pdf":
        return _parse_pdf(file_path, filename)
    # ponytail: docx/hwp 는 다음 단계에서 각자 테스트와 함께 추가
    return ParsedDoc("", filename, ext, 0, error=f"지원하지 않는 형식: {ext or '(확장자 없음)'}")


def _parse_pdf(file_path: str, filename: str) -> ParsedDoc:
    try:
        reader = PdfReader(file_path)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        return ParsedDoc(text, filename, "pdf", len(reader.pages))
    except Exception as e:  # 계약상 예외 금지 — 어떤 실패든 error 로 변환 (INTERFACES.md)
        return ParsedDoc("", filename, "pdf", 0, error=f"{type(e).__name__}: {e}")
