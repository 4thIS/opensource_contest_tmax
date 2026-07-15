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
