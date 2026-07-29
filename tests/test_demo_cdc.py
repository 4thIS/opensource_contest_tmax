"""scripts/demo_cdc.py 테스트 — fake embed 주입 + 실제 DB (미기동 시 skip)."""

import os

import pytest

psycopg = pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

DSN = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:dev@localhost:5436/opensql_doc"
)


def _db_available() -> bool:
    try:
        with psycopg.connect(DSN, connect_timeout=2):
            return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _db_available(), reason="PostgreSQL 미기동 — opensql-dev 컨테이너 필요"
)


@pytest.fixture(autouse=True)
def _test_enc_key(monkeypatch):
    """테스트 전용 더미 키 — 실제 운영 키는 .env에만 둔다."""
    monkeypatch.setenv("DOC_ENC_KEY", "test-only-dummy-key-not-for-production")


def fake_embed(texts: list[str]) -> list[list[float]]:
    """결정적 fake — 텍스트 길이를 첫 성분에 새긴 벡터."""
    return [[float(len(t))] + [0.0] * 1023 for t in texts]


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


def test_run_demo_search_follows_version_change(conn, tmp_path):
    from scripts.demo_cdc import run_demo

    v1 = tmp_path / "rules_v1.txt"
    v2 = tmp_path / "rules_v2.txt"
    v1.write_text("제12조 연회비는 이만원으로 한다.", encoding="utf-8")
    v2.write_text("제12조 연회비는 오만원으로 한다 (2024 개정).", encoding="utf-8")

    result = run_demo(
        conn, fake_embed, str(v1), str(v2), query="연회비는 얼마인가", pause=False
    )

    assert result["before"], "1차 검색 결과가 비어 있음"
    assert all(r["version_no"] == 1 for r in result["before"])
    assert all(r["version_no"] == 2 for r in result["after"])
    assert "2024 개정" in result["after"][0]["content"]
