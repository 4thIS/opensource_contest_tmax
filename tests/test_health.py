"""GET /health 테스트 — DB가 죽은 상황까지 포함해 검증한다."""

import os

import pytest

psycopg = pytest.importorskip("psycopg")

DSN = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:dev@localhost:5436/opensql_doc"
)


def _db_available() -> bool:
    try:
        with psycopg.connect(DSN, connect_timeout=2):
            return True
    except Exception:
        return False


@pytest.fixture()
def client(monkeypatch):
    from fastapi.testclient import TestClient

    from core.api import app

    # /health는 Depends(get_db)를 쓰지 않고 get_conn을 직접 호출한다 —
    # DB가 죽은 상황을 관측해야 하므로 의존성 주입으로 감싸면 안 된다.
    monkeypatch.setenv("DATABASE_URL", DSN)
    with TestClient(app) as tc:
        yield tc


@pytest.mark.skipif(not _db_available(), reason="PostgreSQL 미기동")
def test_health_reports_ok_when_db_reachable(client):
    res = client.get("/health")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["database"]["reachable"] is True
    assert isinstance(body["database"]["latency_ms"], float)
    assert "pending_events" in body["worker"]


@pytest.mark.skipif(not _db_available(), reason="PostgreSQL 미기동")
def test_health_does_not_load_embedding_model(client, monkeypatch):
    """헬스체크가 BGE-M3를 건드리면 모니터링 타임아웃에 걸린다(로딩 약 21초)."""

    def explode():
        raise AssertionError("헬스체크가 임베딩 모델을 로드하려 했다")

    monkeypatch.setattr("core.embedding.Embedder", explode)

    assert client.get("/health").status_code == 200


def test_health_returns_503_when_db_unreachable(client, monkeypatch):
    """DB 불가용은 헬스체크의 핵심 관측 대상 — 500으로 터지지 말고 503으로 알린다."""
    import core.api

    def dead(*a, **k):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(core.api, "get_conn", dead)

    res = client.get("/health")

    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "unavailable"
    assert body["database"]["reachable"] is False
    assert "OperationalError" in body["database"]["error"]


def test_health_error_does_not_leak_connection_string(client, monkeypatch):
    """에러 응답에 DSN·비밀번호가 새면 안 된다."""
    import core.api

    def dead(*a, **k):
        raise psycopg.OperationalError(
            'connection to server at "1.2.3.4" failed: password authentication failed for user "postgres"'
        )

    monkeypatch.setattr(core.api, "get_conn", dead)

    body = client.get("/health").json()

    dumped = str(body)
    assert "password" not in dumped.lower()
    assert "1.2.3.4" not in dumped


@pytest.mark.skipif(not _db_available(), reason="PostgreSQL 미기동")
def test_health_flags_stale_worker(client, monkeypatch):
    """미처리 이벤트가 오래 남아 있으면 워커가 멈춘 것 — DB는 살아 있어도 503."""
    import core.api

    monkeypatch.setattr(core.api, "WORKER_STALE_SECONDS", -1)  # 무엇이든 stale로 판정

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute(
            """INSERT INTO documents (filename, filetype) VALUES ('stale.txt','txt')
               RETURNING id"""
        )
        doc_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO document_versions (document_id, version_no, content_hash)
               VALUES (%s, 1, 'stalehash') RETURNING id""",
            (doc_id,),
        )
        ver_id = cur.fetchone()[0]
        # 트리거가 만든 이 버전의 이벤트는 미처리로 남기고, 과거 처리 기록을 하나 심는다
        cur.execute(
            """INSERT INTO change_log (version_id, op, processed_at)
               VALUES (%s, 'insert', now() - interval '1 hour')""",
            (ver_id,),
        )
        c.commit()

    try:
        res = client.get("/health")
        assert res.status_code == 503
        body = res.json()
        assert body["status"] == "degraded"
        assert body["worker"]["stale"] is True
        assert body["worker"]["pending_events"] >= 1
    finally:
        with psycopg.connect(DSN) as c, c.cursor() as cur:
            cur.execute("DELETE FROM documents WHERE id = %s", (doc_id,))
            c.commit()
