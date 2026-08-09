"""MCP 서버 — search_documents가 무관 질의를 차단하는지 (GET /search와 동일 계층)."""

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
