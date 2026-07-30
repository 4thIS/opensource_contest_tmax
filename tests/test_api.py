"""업로드 API 테스트 — TestClient + 실제 DB (미기동 시 skip)."""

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


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from core.api import app, get_db
    from core.db import get_conn, init_schema

    with get_conn(DSN) as c:
        with c.cursor() as cur:
            cur.execute("DROP VIEW IF EXISTS latest_ready_versions")
            cur.execute(
                "DROP TABLE IF EXISTS change_log, chunks, document_versions, documents CASCADE"
            )
        c.commit()
        init_schema(c)

    def _override():
        with get_conn(DSN) as conn:
            yield conn

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def _upload(client, content=b"first paragraph.\n\nsecond paragraph.", name="doc.txt"):
    return client.post(
        "/documents", files={"file": (name, content, "text/plain")}
    )


def test_upload_txt_creates_pending_version(client):
    res = _upload(client)
    assert res.status_code == 201
    body = res.json()
    assert body["status"] == "pending"
    assert body["version_no"] == 1
    assert body["document_id"] and body["version_id"]

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM change_log WHERE processed_at IS NULL")
        assert cur.fetchone()[0] == 1  # 워커가 집어갈 이벤트가 남는다


def test_same_content_reupload_is_skipped(client):
    doc_id = _upload(client).json()["document_id"]
    res = client.post(
        f"/documents/{doc_id}/versions",
        files={"file": ("doc.txt", b"first paragraph.\n\nsecond paragraph.", "text/plain")},
    )
    assert res.status_code == 200
    assert res.json()["skipped"] is True

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM document_versions")
        assert cur.fetchone()[0] == 1


def test_changed_content_creates_version_2(client):
    doc_id = _upload(client).json()["document_id"]
    res = client.post(
        f"/documents/{doc_id}/versions",
        files={"file": ("doc.txt", b"updated text.", "text/plain")},
    )
    assert res.status_code == 201
    assert res.json()["version_no"] == 2


def test_path_traversal_filename_rejected(client):
    res = _upload(client, name="../evil.txt")
    assert res.status_code == 400


def test_disallowed_extension_rejected(client):
    res = _upload(client, name="malware.exe")
    assert res.status_code == 415


def test_oversized_upload_rejected(client, monkeypatch):
    import core.api

    monkeypatch.setattr(core.api, "MAX_UPLOAD_BYTES", 100)
    res = _upload(client, content=b"x" * 101)
    assert res.status_code == 413


def test_invalid_utf8_txt_returns_422_without_version(client):
    res = _upload(client, content=b"\xff\xfe\xfa invalid utf8")
    assert res.status_code == 422

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM document_versions")
        assert cur.fetchone()[0] == 0  # 실패 버전은 만들지 않는다


def test_unknown_document_returns_404(client):
    res = client.post(
        "/documents/999999/versions",
        files={"file": ("doc.txt", b"text", "text/plain")},
    )
    assert res.status_code == 404
    assert client.get("/documents/999999").status_code == 404


def test_list_and_detail(client):
    a = _upload(client, name="a.txt").json()["document_id"]
    _upload(client, name="b.txt", content=b"other text.")
    client.post(
        f"/documents/{a}/versions", files={"file": ("a.txt", b"v2 text.", "text/plain")}
    )

    docs = client.get("/documents").json()
    assert len(docs) == 2
    assert {d["filename"] for d in docs} == {"a.txt", "b.txt"}

    detail = client.get(f"/documents/{a}").json()
    assert [v["version_no"] for v in detail["versions"]] == [1, 2]
    assert detail["filename"] == "a.txt"


def test_korean_filename_roundtrips_intact(client):
    # 회귀: 한글(+공백) 파일명이 멀티파트 → 저장 → 조회 전 경로에서 안 깨진다.
    name = "청주대 회칙 2024개정.txt"
    res = _upload(client, content="연회비 오만원.".encode(), name=name)
    assert res.status_code == 201
    doc_id = res.json()["document_id"]

    assert {d["filename"] for d in client.get("/documents").json()} == {name}
    assert client.get(f"/documents/{doc_id}").json()["filename"] == name
    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("SELECT filename FROM documents WHERE id = %s", (doc_id,))
        assert cur.fetchone()[0] == name  # DB 왕복까지 바이트 동일


def test_worker_marks_uploaded_document_ready(client):
    from core.worker import process_pending

    doc_id = _upload(client).json()["document_id"]

    def fake_embed(texts):
        return [[1.0] + [0.0] * 1023 for _ in texts]

    with psycopg.connect(DSN) as c:
        n = process_pending(c, fake_embed, model_name="fake-model")
    assert n == 1

    docs = client.get("/documents").json()
    [mine] = [d for d in docs if d["document_id"] == doc_id]
    assert mine["status"] == "ready"


def _fake_embed(texts):
    return [[float(len(t))] + [0.0] * 1023 for t in texts]


def test_search_endpoint_returns_results(client):
    from core.api import app, get_embed
    from core.worker import process_pending

    app.dependency_overrides[get_embed] = lambda: _fake_embed
    _upload(client, b"first paragraph.\n\nsecond paragraph.")
    with psycopg.connect(DSN) as c:
        process_pending(c, _fake_embed, model_name="fake-model")

    res = client.get("/search", params={"q": "first"})

    assert res.status_code == 200
    body = res.json()
    assert body["query"] == "first"
    assert len(body["results"]) >= 1
    assert {"document_id", "filename", "version_no", "content", "score"} <= set(
        body["results"][0]
    )


def test_search_rejects_blank_query(client):
    from core.api import app, get_embed

    app.dependency_overrides[get_embed] = lambda: _fake_embed
    assert client.get("/search", params={"q": "   "}).status_code == 400


def test_changelog_endpoint_lists_events(client):
    _upload(client)

    res = client.get("/changelog")

    assert res.status_code == 200
    events = res.json()["events"]
    assert len(events) >= 1
    assert events[0]["op"] == "insert"
    assert events[0]["processed"] is False
    assert events[0]["filename"] == "doc.txt"


def test_demo_page_served(client):
    res = client.get("/demo")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]


def test_full_text_is_encrypted_not_plaintext(client):
    """DB에 원문이 평문으로 남지 않는다 — 암호화의 직접 증거."""
    plaintext = "대외비 임원 명단과 급여 정보"
    _upload(client, content=plaintext.encode("utf-8"), name="secret.txt")

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("SELECT full_text FROM document_versions ORDER BY id DESC LIMIT 1")
        stored = cur.fetchone()[0]

    assert stored is not None
    assert isinstance(stored, (bytes, memoryview)), "BYTEA로 저장되어야 한다"
    assert plaintext.encode("utf-8") not in bytes(stored), "평문이 그대로 남아 있다"


def test_encrypted_full_text_round_trips(client):
    """키가 있으면 원문을 되찾을 수 있다."""
    from core import crypto

    plaintext = "회칙 제1조 목적"
    _upload(client, content=plaintext.encode("utf-8"), name="rules.txt")

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute(
            f"""SELECT {crypto.decrypt_sql("full_text")} FROM document_versions
                ORDER BY id DESC LIMIT 1""",
            (crypto.enc_key(),),
        )
        assert cur.fetchone()[0] == plaintext


def test_wrong_key_cannot_decrypt(client):
    """키가 틀리면 조용히 깨진 값이 아니라 명시적 에러가 난다."""
    from core import crypto

    _upload(client, content=b"some content", name="x.txt")

    # 예외 클래스·SQLSTATE는 VM에서 실측 확인함:
    #   psycopg.errors.ExternalRoutineInvocationException / 39000 / "Wrong key or corrupt data"
    with psycopg.connect(DSN) as c, c.cursor() as cur:
        with pytest.raises(psycopg.errors.ExternalRoutineInvocationException):
            cur.execute(
                f"""SELECT {crypto.decrypt_sql("full_text")} FROM document_versions
                    ORDER BY id DESC LIMIT 1""",
                ("완전히-다른-키",),
            )
            cur.fetchone()


# --- 삭제 (CRUD의 D) ---


def test_delete_removes_document_and_chunks(client):
    """문서를 지우면 버전·청크가 CASCADE로 함께 지워진다."""
    doc_id = _upload(client).json()["document_id"]

    res = client.delete(f"/documents/{doc_id}")

    assert res.status_code == 200
    body = res.json()
    assert body["document_id"] == doc_id
    assert body["deleted_versions"] == 1

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM documents WHERE id = %s", (doc_id,))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT count(*) FROM document_versions WHERE document_id = %s", (doc_id,))
        assert cur.fetchone()[0] == 0, "버전이 CASCADE로 지워져야 한다"


def test_delete_leaves_cdc_delete_event(client):
    """삭제도 변경 로그에 남는다 — 감사 추적이 끊기면 안 된다.

    change_log에 version_id FK를 걸지 않은 이유가 이것이다(core/SCHEMA.md):
    이미 삭제된 버전 id를 기록으로 남긴다.
    """
    doc_id = _upload(client).json()["document_id"]

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("DELETE FROM change_log")  # 업로드 이벤트 제거 — 삭제만 관찰
        c.commit()

    client.delete(f"/documents/{doc_id}")

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("SELECT op FROM change_log")
        assert [r[0] for r in cur.fetchall()] == ["delete"]


def test_delete_all_versions_of_multi_version_document(client):
    """버전이 여러 개면 전부 지워지고 이벤트도 버전마다 남는다."""
    doc_id = _upload(client).json()["document_id"]
    client.post(
        f"/documents/{doc_id}/versions",
        files={"file": ("v2.txt", b"different content here.", "text/plain")},
    )

    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("DELETE FROM change_log")
        c.commit()

    res = client.delete(f"/documents/{doc_id}")

    assert res.json()["deleted_versions"] == 2
    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM change_log WHERE op = 'delete'")
        assert cur.fetchone()[0] == 2, "버전마다 delete 이벤트가 남는다"


def test_delete_missing_document_returns_404(client):
    assert client.delete("/documents/99999").status_code == 404
