"""core/search.py 테스트 — 실제 DB + fake 벡터 (미기동 시 skip)."""

import os

import pytest

from core import crypto

psycopg = pytest.importorskip("psycopg")

DSN = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:dev@localhost:5436/opensql_doc"
)


@pytest.fixture(autouse=True)
def _test_enc_key(monkeypatch):
    """테스트 전용 더미 키 — 실제 운영 키는 .env에만 둔다."""
    monkeypatch.setenv("DOC_ENC_KEY", "test-only-dummy-key-not-for-production")


def _db_available() -> bool:
    try:
        with psycopg.connect(DSN, connect_timeout=2):
            return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _db_available(), reason="PostgreSQL 미기동 — opensql-dev 컨테이너 필요"
)


def _unit(i: int) -> list[float]:
    v = [0.0] * 1024
    v[i] = 1.0
    return v


def _vec(values: list[float]) -> str:
    return "[" + ",".join(map(str, values)) + "]"


@pytest.fixture()
def conn():
    from core.db import get_conn, init_schema

    with get_conn(DSN) as c:
        with c.cursor() as cur:
            cur.execute("DROP VIEW IF EXISTS latest_ready_versions")
            cur.execute(
                "DROP TABLE IF EXISTS change_log, chunks, document_versions, documents CASCADE"
            )
        c.commit()
        init_schema(c)
        yield c


def _make_version(c, filename, version_no=1, status="ready", doc_id=None):
    with c.cursor() as cur:
        if doc_id is None:
            cur.execute(
                "INSERT INTO documents (filename, filetype) VALUES (%s, 'txt') RETURNING id",
                (filename,),
            )
            doc_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO document_versions
               (document_id, version_no, content_hash, status)
               VALUES (%s, %s, %s, %s) RETURNING id""",
            (doc_id, version_no, f"h-{filename}-{version_no}", status),
        )
        ver_id = cur.fetchone()[0]
    c.commit()
    return doc_id, ver_id


def _add_chunk(c, ver_id, idx, content, vec):
    with c.cursor() as cur:
        cur.execute(
            f"""INSERT INTO chunks (version_id, chunk_index, content, embedding)
               VALUES (%s, %s, {crypto.encrypt_sql()}, %s::vector)""",
            (ver_id, idx, content, crypto.enc_key(), _vec(vec)),
        )
    c.commit()


def test_orders_by_similarity(conn):
    from core.search import search_chunks

    _, ver = _make_version(conn, "a.txt")
    _add_chunk(conn, ver, 0, "축0 청크", _unit(0))
    _add_chunk(conn, ver, 1, "축1 청크", _unit(1))

    out = search_chunks(conn, _unit(0), top_k=5)
    assert [r["content"] for r in out] == ["축0 청크", "축1 청크"]
    assert out[0]["score"] == pytest.approx(1.0)
    assert out[0]["score"] > out[1]["score"]
    assert out[0]["filename"] == "a.txt"


def test_searches_only_latest_ready_version(conn):
    from core.search import search_chunks

    doc_id, v1 = _make_version(conn, "a.txt", version_no=1)
    _add_chunk(conn, v1, 0, "구버전 청크", _unit(0))
    _, v2 = _make_version(conn, "a.txt", version_no=2, doc_id=doc_id)
    _add_chunk(conn, v2, 0, "신버전 청크", _unit(0))
    _, pending = _make_version(conn, "b.txt", status="pending")
    _add_chunk(conn, pending, 0, "pending 청크", _unit(0))

    out = search_chunks(conn, _unit(0), top_k=10)
    assert [r["content"] for r in out] == ["신버전 청크"]
    assert out[0]["version_no"] == 2


def test_top_k_clamped(conn):
    from core.search import search_chunks

    _, ver = _make_version(conn, "a.txt")
    for i in range(3):
        _add_chunk(conn, ver, i, f"청크{i}", _unit(i))

    assert len(search_chunks(conn, _unit(0), top_k=2)) == 2
    assert len(search_chunks(conn, _unit(0), top_k=0)) == 1  # 하한 1
    assert len(search_chunks(conn, _unit(0), top_k=9999)) == 3  # 상한 20, 데이터만큼


def test_get_document_detail_and_missing(conn):
    from core.search import get_document

    doc_id, _ = _make_version(conn, "a.txt")
    doc = get_document(conn, doc_id)
    assert doc["filename"] == "a.txt"
    assert [v["version_no"] for v in doc["versions"]] == [1]

    assert get_document(conn, 999999) is None


def test_filter_relevant_drops_far_below_top_score():
    # 데모 실측(2026-07-21): 정답 0.693 vs 무관 0.548 — 상대 컷(top×0.8)으로 노이즈 제거
    from core.search import filter_relevant

    results = [
        {"content": "정답", "score": 0.693},
        {"content": "경계", "score": 0.560},
        {"content": "무관", "score": 0.548},
    ]
    kept = filter_relevant(results)
    assert [r["content"] for r in kept] == ["정답", "경계"]


def test_filter_relevant_keeps_all_when_scores_are_close():
    from core.search import filter_relevant

    results = [{"score": 0.75}, {"score": 0.70}, {"score": 0.62}]
    assert filter_relevant(results) == results


def test_filter_relevant_empty_input():
    from core.search import filter_relevant

    assert filter_relevant([]) == []


def test_search_returns_decrypted_plaintext(conn):
    """검색 결과의 content는 평문 str이어야 한다 — 암호문을 그대로 주면 쓸 수 없다."""
    from core.search import search_chunks

    _, ver_id = _make_version(conn, "scholarship.pdf")
    _add_chunk(conn, ver_id, 0, "장학금 신청 자격은 다음과 같다.", _unit(0))

    results = search_chunks(conn, _unit(0), top_k=1)

    assert results, "결과가 있어야 한다"
    content = results[0]["content"]
    assert isinstance(content, str), f"str이어야 하는데 {type(content).__name__}"
    assert "장학금" in content


# --- 절대 하한 (무관 질의에 그럴듯한 오답을 주지 않는다) ---


def test_min_score_default_is_measured_value(monkeypatch):
    from core.search import DEFAULT_MIN_SCORE, min_score

    monkeypatch.delenv("SEARCH_MIN_SCORE", raising=False)
    assert min_score() == DEFAULT_MIN_SCORE == 0.47


def test_min_score_from_env(monkeypatch):
    from core.search import min_score

    monkeypatch.setenv("SEARCH_MIN_SCORE", "0.6")
    assert min_score() == 0.6


def test_min_score_rejects_garbage(monkeypatch):
    from core.search import min_score

    monkeypatch.setenv("SEARCH_MIN_SCORE", "높게")
    with pytest.raises(ValueError, match="SEARCH_MIN_SCORE"):
        min_score()


def test_filter_drops_everything_below_floor(monkeypatch):
    """무관 질의는 빈 결과를 준다 — 실측된 무관 질의 점수대(0.32~0.47)를 쓴다."""
    from core.search import filter_relevant

    monkeypatch.delenv("SEARCH_MIN_SCORE", raising=False)
    irrelevant = [{"score": 0.4682}, {"score": 0.4260}, {"score": 0.3987}]

    assert filter_relevant(irrelevant) == []


def test_relative_filter_alone_would_have_passed_them(monkeypatch):
    """상대 비율만으로는 못 막는다는 것을 고정한다 — 절대 하한이 필요한 이유."""
    from core.search import filter_relevant

    monkeypatch.delenv("SEARCH_MIN_SCORE", raising=False)
    irrelevant = [{"score": 0.2550}, {"score": 0.2479}]

    # 1위의 97%라 비율(0.8) 검사는 통과한다
    assert irrelevant[1]["score"] >= irrelevant[0]["score"] * 0.8
    # 그래도 절대 하한이 걸러낸다
    assert filter_relevant(irrelevant) == []


def test_relevant_results_survive_floor(monkeypatch):
    """정상 질의는 그대로 통과한다 — 실측된 관련 질의 최저값(0.4841) 포함."""
    from core.search import filter_relevant

    monkeypatch.delenv("SEARCH_MIN_SCORE", raising=False)
    relevant = [{"score": 0.4841}, {"score": 0.4200}]

    kept = filter_relevant(relevant)

    assert len(kept) == 1, "하한 위 1건만 남고 하한 아래는 잘린다"
    assert kept[0]["score"] == 0.4841


def test_ratio_still_applies_above_floor(monkeypatch):
    """하한을 넘긴 것들 사이에서는 상대 비율이 여전히 꼬리를 자른다."""
    from core.search import filter_relevant

    monkeypatch.setenv("SEARCH_MIN_SCORE", "0.1")
    results = [{"score": 0.90}, {"score": 0.75}, {"score": 0.50}]

    kept = filter_relevant(results)

    assert [r["score"] for r in kept] == [0.90, 0.75], "0.50은 1위의 80% 미만"
