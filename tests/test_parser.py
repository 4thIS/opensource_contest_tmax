"""parser.parse() 계약 테스트 (docs/INTERFACES.md).

코퍼스 문서의 실제 내용(이름·연락처 등 개인정보 포함 가능)은 단언하지 않는다.
구조만 검증한다 — CLAUDE.md 보안규칙 9.

전체 코퍼스 스윕은 느려서(~65s) RUN_CORPUS_TESTS=1 일 때만 실행한다.
"""

import os
from pathlib import Path

import pytest

from parser import parse

CORPUS = Path(__file__).parent / "fixtures" / "corpus"
SAMPLE_PDF = CORPUS / "01_snu_hakchik.pdf"
SAMPLE_DOCX = CORPUS / "31_biz_plan_startup.docx"
SAMPLE_HWP = CORPUS / "26_cju_alumni_rules.hwp"

run_corpus_tests = pytest.mark.skipif(
    os.environ.get("RUN_CORPUS_TESTS") != "1",
    reason="RUN_CORPUS_TESTS=1 일 때만 전체 코퍼스 스윕(~65s) 실행",
)


@pytest.mark.skipif(not SAMPLE_PDF.exists(), reason="코퍼스 PDF 없음 (로컬 전용, 커밋 안 함)")
def test_parse_pdf_returns_text():
    doc = parse(str(SAMPLE_PDF))

    assert doc.error is None
    assert doc.filetype == "pdf"
    assert doc.filename == "01_snu_hakchik.pdf"
    assert len(doc.text) > 0
    assert doc.page_count > 0


def test_parse_missing_file_sets_error_without_raising():
    # 계약의 핵심: 실패해도 예외를 던지지 않고 error 필드로 알린다.
    # 코퍼스가 없어도 도는 결정적 테스트 (CI용).
    doc = parse("does_not_exist_12345.pdf")

    assert doc.error is not None
    assert doc.text == ""
    assert doc.filetype == "pdf"


@run_corpus_tests
@pytest.mark.slow
def test_all_corpus_pdfs_return_valid_result():
    # 완료 기준: 코퍼스 PDF 18개 전부 예외 없이 텍스트를 뽑거나 error를 채워 반환.
    pdfs = sorted(CORPUS.glob("*.pdf"))
    assert len(pdfs) == 18

    for p in pdfs:
        doc = parse(str(p))  # 예외가 나면 이 줄에서 테스트가 실패한다
        assert doc.filetype == "pdf"
        # 성공이면 텍스트가 있고, 실패면 error가 있다 (둘 다 빈 경우는 없어야 함)
        assert (doc.error is None and len(doc.text) > 0) or doc.error is not None


def test_parse_docx_extracts_paragraph_and_table_text(tmp_path):
    # 코퍼스 없이도 도는 결정적 테스트: python-docx로 직접 만든 파일을 파싱한다.
    # 사업계획서류 DOCX는 내용 대부분이 표 안에 있어 표 추출이 필수다.
    from docx import Document as DocxDocument

    path = tmp_path / "sample.docx"
    d = DocxDocument()
    d.add_paragraph("문단 텍스트")
    table = d.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "셀A"
    table.cell(0, 1).text = "셀B"
    d.save(str(path))

    doc = parse(str(path))

    assert doc.error is None
    assert doc.filetype == "docx"
    assert doc.filename == "sample.docx"
    assert doc.page_count == 0  # DOCX는 페이지 수를 알 수 없음 (INTERFACES.md)
    assert "문단 텍스트" in doc.text
    assert "셀A" in doc.text and "셀B" in doc.text


@pytest.mark.skipif(not SAMPLE_DOCX.exists(), reason="코퍼스 DOCX 없음 (로컬 전용, 커밋 안 함)")
def test_parse_docx_returns_text():
    doc = parse(str(SAMPLE_DOCX))

    assert doc.error is None
    assert doc.filetype == "docx"
    assert doc.filename == "31_biz_plan_startup.docx"
    assert len(doc.text) > 0
    assert doc.page_count == 0


@run_corpus_tests
@pytest.mark.slow
def test_all_corpus_docx_return_valid_result():
    # 완료 기준(이슈 #9): 코퍼스 DOCX 3개 전부 성공해야 한다 — PDF 스윕보다 엄격.
    docx_files = sorted(CORPUS.glob("*.docx"))
    assert len(docx_files) == 3

    for p in docx_files:
        doc = parse(str(p))
        assert doc.filetype == "docx"
        assert doc.error is None, f"{doc.filename} 파싱 실패: {doc.error}"
        assert len(doc.text) > 0, f"{doc.filename} 텍스트가 비어 있음"


def test_decode_hwp_para_text_skips_controls():
    # 결정적 유닛 테스트: "가나" + 문단끝(13) + 확장컨트롤(3, wchar 8칸) + "다"
    from parser import _decode_hwp_para_text

    payload = (
        "가나".encode("utf-16-le")
        + (13).to_bytes(2, "little")
        + (3).to_bytes(2, "little")
        + b"\x00" * 14
        + "다".encode("utf-16-le")
    )
    assert _decode_hwp_para_text(payload) == "가나\n다"


def test_decode_hwp_para_text_tab_is_inline_control():
    # 탭(9)은 8유닛 인라인 컨트롤 [09][데이터 6유닛][09] — 데이터가 글자로 새면 안 된다
    from parser import _decode_hwp_para_text

    payload = (
        "가".encode("utf-16-le")
        + (9).to_bytes(2, "little")
        + (0x0FA0).to_bytes(2, "little") + (0).to_bytes(2, "little")
        + (0x0100).to_bytes(2, "little") + (0).to_bytes(2, "little")
        + (0).to_bytes(2, "little") + (0).to_bytes(2, "little")
        + (9).to_bytes(2, "little")
        + "나".encode("utf-16-le")
    )
    assert _decode_hwp_para_text(payload) == "가\t나"


def test_parse_hwp_rejects_non_hwp_bytes(tmp_path):
    # 결정적 계약 테스트: OLE가 아닌 가짜 .hwp — 예외 대신 error 반환
    path = tmp_path / "fake.hwp"
    path.write_bytes(b"this is not an ole file")

    doc = parse(str(path))

    assert doc.filetype == "hwp"
    assert doc.error is not None
    assert "지원하지 않는" not in doc.error  # hwp 분기가 생겨 파싱을 시도했다는 증거
    assert doc.text == ""


@pytest.mark.skipif(not SAMPLE_HWP.exists(), reason="코퍼스 HWP 없음 (로컬 전용, 커밋 안 함)")
def test_parse_hwp_returns_text():
    doc = parse(str(SAMPLE_HWP))

    assert doc.error is None
    assert doc.filetype == "hwp"
    assert doc.filename == "26_cju_alumni_rules.hwp"
    assert len(doc.text) > 0
    assert doc.page_count == 0
    assert "\u0100" not in doc.text  # 탭 컨트롤 데이터 유출 없음


@run_corpus_tests
@pytest.mark.slow
def test_all_corpus_hwp_return_valid_result():
    # 완료 기준(이슈 #13): 코퍼스 HWP 7개 전부 성공 — 준표가 동일 코드로 사전 검증함(spec 결정 9).
    hwp_files = sorted(CORPUS.glob("*.hwp"))
    assert len(hwp_files) == 7

    for p in hwp_files:
        doc = parse(str(p))
        assert doc.filetype == "hwp"
        assert doc.error is None, f"{doc.filename} 파싱 실패: {doc.error}"
        assert len(doc.text) > 0, f"{doc.filename} 텍스트가 비어 있음"
