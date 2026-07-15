"""문서 파서 — parse(file_path) -> ParsedDoc (docs/INTERFACES.md 계약).

parse()는 절대 예외를 밖으로 던지지 않는다. 실패는 error 필드에 사유를 담아 반환한다.
core/parsing.py 가 `from parser import parse` 로 이 함수를 사용한다.
"""

import os
from dataclasses import dataclass

from docx import Document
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
    if ext == "docx":
        return _parse_docx(file_path, filename)
    # ponytail: hwp 는 다음 단계에서 테스트와 함께 추가
    return ParsedDoc("", filename, ext, 0, error=f"지원하지 않는 형식: {ext or '(확장자 없음)'}")


def _parse_pdf(file_path: str, filename: str) -> ParsedDoc:
    try:
        reader = PdfReader(file_path)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        return ParsedDoc(text, filename, "pdf", len(reader.pages))
    except Exception as e:  # 계약상 예외 금지 — 어떤 실패든 error 로 변환 (INTERFACES.md)
        return ParsedDoc("", filename, "pdf", 0, error=f"{type(e).__name__}: {e}")


def _parse_docx(file_path: str, filename: str) -> ParsedDoc:
    try:
        document = Document(file_path)
        parts = [p.text for p in document.paragraphs]
        # 사업계획서류 문서는 내용 대부분이 표 안에 있다 — 표 텍스트도 추출.
        # 문단 전체 → 표 전체 순서로 붙는다 (원래 위치 순서는 보존하지 않음, spec 결정 2).
        for table in document.tables:
            for row in table.rows:
                parts.append("\t".join(cell.text for cell in row.cells))
        return ParsedDoc("\n".join(parts), filename, "docx", 0)
    except Exception as e:  # 계약상 예외 금지 — 어떤 실패든 error 로 변환 (INTERFACES.md)
        return ParsedDoc("", filename, "docx", 0, error=f"{type(e).__name__}: {e}")
