"""문서 파서 — parse(file_path) -> ParsedDoc (docs/INTERFACES.md 계약).

parse()는 절대 예외를 밖으로 던지지 않는다. 실패는 error 필드에 사유를 담아 반환한다.
core/parsing.py 가 `from parser import parse` 로 이 함수를 사용한다.
"""

import os
import struct
import zlib
from dataclasses import dataclass

from docx import Document
import olefile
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
    if ext == "hwp":
        return _parse_hwp(file_path, filename)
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


_HWPTAG_PARA_TEXT = 67  # HWPTAG_BEGIN(16) + 51
_HWP_MAX_SECTION_BYTES = 50 * 1024 * 1024  # 압축 해제 폭탄 방어 (50MB 상한과 일치)
# wchar 8칸을 차지하는 인라인·확장 컨트롤 문자 (표·그림·필드 등의 앵커)
_HWP_CTRL_8 = {1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def _decode_hwp_para_text(payload: bytes) -> str:
    units = struct.unpack(f"<{len(payload) // 2}H", payload[: len(payload) // 2 * 2])
    chars = []
    i = 0
    while i < len(units):
        ch = units[i]
        if ch == 9:  # 탭은 8유닛 인라인 컨트롤 [09][데이터6][09] — \t 하나만 남긴다
            chars.append("\t")
            i += 8
            continue
        if ch in _HWP_CTRL_8:
            i += 8  # 컨트롤 문자 + 부가 데이터(7칸) 건너뜀
            continue
        if ch in (10, 13):
            chars.append("\n")
        elif ch >= 32:
            chars.append(chr(ch))
        i += 1
    return "".join(chars)


def _extract_hwp_text(file_path: str) -> str:
    ole = olefile.OleFileIO(file_path)
    try:
        header = ole.openstream("FileHeader").read()
        flags = struct.unpack_from("<I", header, 36)[0]
        if flags & 0x2:
            raise ValueError("암호화된 문서")
        if flags & 0x4:
            raise ValueError("배포용 문서(ViewText) 미지원")
        compressed = bool(flags & 0x1)

        sections = sorted(
            (e for e in ole.listdir() if e[0] == "BodyText"),
            key=lambda e: int(e[1].removeprefix("Section")),
        )
        if not sections:
            raise ValueError("BodyText 스트림 없음")

        paras = []
        for entry in sections:
            data = ole.openstream(entry).read()
            if compressed:
                d = zlib.decompressobj(-15)
                data = d.decompress(data, _HWP_MAX_SECTION_BYTES)
                if d.unconsumed_tail:
                    raise ValueError("섹션 압축 해제 크기 초과")
            pos, end = 0, len(data)
            while pos + 4 <= end:
                (rec,) = struct.unpack_from("<I", data, pos)
                tag = rec & 0x3FF
                size = (rec >> 20) & 0xFFF
                pos += 4
                if size == 0xFFF:  # 확장 크기 레코드
                    (size,) = struct.unpack_from("<I", data, pos)
                    pos += 4
                if tag == _HWPTAG_PARA_TEXT:
                    text = _decode_hwp_para_text(data[pos : pos + size])
                    if text.strip():
                        paras.append(text)
                pos += size
        return "\n".join(paras)
    finally:
        ole.close()


def _parse_hwp(file_path: str, filename: str) -> ParsedDoc:
    try:
        return ParsedDoc(_extract_hwp_text(file_path), filename, "hwp", 0)
    except Exception as e:  # 계약상 예외 금지 — 어떤 실패든 error 로 변환 (INTERFACES.md)
        return ParsedDoc("", filename, "hwp", 0, error=f"{type(e).__name__}: {e}")
