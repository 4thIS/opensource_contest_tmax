"""MCP 서버 — search_documents가 무관 질의를 차단하는지 (GET /search와 동일 계층)."""

import asyncio
from contextlib import nullcontext

import pytest


def _row(score: float, chunk_index: int = 0) -> dict:
    return {
        "document_id": 1,
        "filename": "rules.hwp",
        "version_no": 2,
        "chunk_index": chunk_index,
        "content": "본문",
        "score": score,
    }


@pytest.fixture
def mcp_env(monkeypatch):
    """임베더·DB 없이 search_documents를 부를 수 있게 경계만 대체한다."""
    from core import mcp_server

    monkeypatch.setattr(mcp_server._embedder, "embed", lambda texts: [[0.0] * 4])
    monkeypatch.setattr(mcp_server, "get_conn", lambda: nullcontext(object()))
    return mcp_server


def test_irrelevant_query_returns_empty(mcp_env, monkeypatch):
    # 실측 재현: "주차장 요금은 얼마인가"가 0.399·0.397·0.372로 3건 반환되던 회귀
    low = [_row(0.399, 3), _row(0.397, 12), _row(0.372, 13)]
    monkeypatch.setattr(mcp_env, "search_chunks", lambda conn, vec, k: low)

    assert mcp_env.search_documents("주차장 요금은 얼마인가") == []


def test_relevant_query_passes_filter(mcp_env, monkeypatch):
    kept = [_row(0.720, 3), _row(0.586, 2)]
    monkeypatch.setattr(mcp_env, "search_chunks", lambda conn, vec, k: kept)

    results = mcp_env.search_documents("평생회비를 내지 않은 정회원은")
    assert [r["score"] for r in results] == [0.720, 0.586]


def test_low_tail_is_cut_but_top_kept(mcp_env, monkeypatch):
    # 하한(0.47)은 넘지만 1위 대비 80% 미만인 꼬리는 잘린다
    mixed = [_row(0.700, 1), _row(0.500, 2)]
    monkeypatch.setattr(mcp_env, "search_chunks", lambda conn, vec, k: mixed)

    results = mcp_env.search_documents("정기총회는 언제 개최하는가")
    assert [r["score"] for r in results] == [0.700]


# ---- get_document_diff — 오류를 예외 대신 {"error": ...}로 번역한다 ----


def test_diff_tool_returns_result_on_success(mcp_env, monkeypatch):
    expected = {
        "document_id": 3,
        "filename": "회칙.hwp",
        "from_version": 1,
        "to_version": 2,
        "added": ["제8조 정기총회는 매년 12월 중 개최한다."],
        "removed": ["제12조 정기총회는 매년 3월 중 개최한다."],
        "stats": {"added": 1, "removed": 1},
        "truncated": False,
    }
    monkeypatch.setattr(mcp_env, "diff_versions", lambda *a, **kw: expected)

    assert mcp_env.get_document_diff(3) == expected


def test_diff_tool_passes_version_arguments(mcp_env, monkeypatch):
    seen = {}

    def _spy(conn, document_id, from_no=None, to_no=None):
        seen.update(document_id=document_id, from_no=from_no, to_no=to_no)
        return {"ok": True}

    monkeypatch.setattr(mcp_env, "diff_versions", _spy)

    mcp_env.get_document_diff(7, from_version=2, to_version=5)
    assert seen == {"document_id": 7, "from_no": 2, "to_no": 5}


def test_diff_tool_missing_document_returns_error_dict(mcp_env, monkeypatch):
    def _raise(*a, **kw):
        raise LookupError("문서 없음: 999")

    monkeypatch.setattr(mcp_env, "diff_versions", _raise)

    assert mcp_env.get_document_diff(999) == {"error": "문서 없음: 999"}


def test_diff_tool_uncomparable_returns_error_dict(mcp_env, monkeypatch):
    def _raise(*a, **kw):
        raise ValueError("비교할 이전 버전이 없다")

    monkeypatch.setattr(mcp_env, "diff_versions", _raise)

    assert mcp_env.get_document_diff(1) == {"error": "비교할 이전 버전이 없다"}


# ---- MCP 등록 자체 — FastMCP.tool()은 원본 함수를 그대로 반환하므로 위 테스트들은
# 전부 "평범한 파이썬 함수 호출"일 뿐 tools/list 등록 여부는 검증하지 않는다 ----


def test_tools_are_registered_with_mcp():
    """데코레이터가 빠지면(예: @mcp.tool() 주석 처리) 도구가 tools/list에서
    조용히 사라진다 — 이 테스트만이 그 상황을 잡아낸다.

    mcp_env 픽스처를 쓰지 않는다: Embedder()는 lazy(core/embedding.py의
    _load 참조)라 모듈 임포트만으로는 모델을 로딩하지 않고, 등록 여부는
    DB/임베더 없이도 확인 가능하다. list_tools()는 async라 asyncio.run으로
    돌린다(별도 pytest-asyncio 플러그인 없이).
    """
    from core.mcp_server import mcp

    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    assert names == {"search_documents", "get_document_info", "get_document_diff"}
