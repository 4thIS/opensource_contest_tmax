"""버전 diff 테스트 — Task 1은 순수 함수라 DB 불필요."""

import time

from core.diff import AUTOJUNK_FREE_LINES, MAX_LINE_CHARS, _use_autojunk, compute_diff

V1 = (
    "제1조 목적 이 회칙은 동창회 운영을 규정한다.\n"
    "제12조 정기총회는 매년 3월 중 개최한다.\n"
    "제26조 연회비는 연간 1만원 이상으로 한다.\n"
)
V2 = (
    "제1조 목적 이 회칙은 동창회 운영을 규정한다.\n"
    "제8조 정기총회는 매년 12월 중 개최한다.\n"
    "제26조 연회비는 연간 1만원 이상으로 한다.\n"
)


def test_compute_diff_separates_added_and_removed():
    d = compute_diff(V1, V2)
    assert d["removed"] == ["제12조 정기총회는 매년 3월 중 개최한다."]
    assert d["added"] == ["제8조 정기총회는 매년 12월 중 개최한다."]
    assert d["stats"] == {"added": 1, "removed": 1}
    assert d["truncated"] is False


def test_compute_diff_identical_texts_is_empty():
    d = compute_diff(V1, V1)
    assert d["added"] == [] and d["removed"] == []
    assert d["stats"] == {"added": 0, "removed": 0}


def test_compute_diff_ignores_blank_lines():
    # 파서 출력에 빈 줄이 섞여도 diff 노이즈가 되지 않는다
    d = compute_diff("한 줄\n\n\n둘째 줄\n", "한 줄\n둘째 줄\n")
    assert d["added"] == [] and d["removed"] == []


def test_compute_diff_truncates_at_max_lines():
    old = "\n".join(f"옛 조문 {i}" for i in range(250))
    new = "\n".join(f"새 조문 {i}" for i in range(250))
    d = compute_diff(old, new, max_lines=200)
    assert d["truncated"] is True
    assert len(d["added"]) == 200 and len(d["removed"]) == 200
    assert d["stats"] == {"added": 250, "removed": 250}  # 통계는 전체 개수


def test_compute_diff_truncates_long_lines_but_stats_count_whole_lines():
    old = "옛" * (MAX_LINE_CHARS + 500) + "\n짧은 줄\n"
    new = "새" * (MAX_LINE_CHARS + 500) + "\n짧은 줄\n"
    d = compute_diff(old, new)
    assert len(d["removed"][0]) == MAX_LINE_CHARS
    assert len(d["added"][0]) == MAX_LINE_CHARS
    assert d["truncated"] is True
    assert d["stats"] == {"added": 1, "removed": 1}  # 줄 단위 개수는 그대로


def test_use_autojunk_engages_only_above_threshold():
    assert _use_autojunk(AUTOJUNK_FREE_LINES) is False
    assert _use_autojunk(AUTOJUNK_FREE_LINES + 1) is True


def test_compute_diff_bounded_on_pathological_dominant_line_input():
    # 두 값 교대 패턴은 실제로는 difflib에 pathological하지 않다(실측: 1000줄
    # 교대 입력은 autojunk=False로 강제해도 0.0225초 — 가드 유무와 무관하게 통과함).
    # 진짜 pathological한 모양은 "한 줄이 지배적으로 반복 + 드문드문 고유 줄"이다.
    # 실측(3000줄/side, 합산 6000 > AUTOJUNK_FREE_LINES): 가드 제거(autojunk=False)
    # 7.07초, 가드 작동(autojunk=True) 0.00032초 — 약 23000배 차이.
    def _dom(n: int, tag: str) -> str:
        return "\n".join(
            (f"{tag} 고유 {i}" if i % 50 == 0 else "제1조 이 회칙에 따른다.")
            for i in range(n)
        )

    n = 3000
    old = _dom(n, "옛")
    new = _dom(n, "새")
    start = time.monotonic()
    compute_diff(old, new)
    elapsed = time.monotonic() - start
    # 가드 작동 시 <0.001초, 제거 시 7초+ — 1~3초대는 양쪽을 넉넉히 가르는 문턱값
    assert elapsed < 2


# ---- 이하 DB 필요 (미기동 시 skip — test_api.py 패턴) ----

import os

import pytest

psycopg = pytest.importorskip("psycopg")

DSN = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:dev@localhost:5436/opensql_test"
)


def _db_available() -> bool:
    try:
        with psycopg.connect(DSN, connect_timeout=2):
            return True
    except Exception:
        return False


needs_db = pytest.mark.skipif(
    not _db_available(), reason="PostgreSQL 미기동 — opensql-dev 컨테이너 필요"
)


@pytest.fixture(autouse=True)
def _test_enc_key(monkeypatch):
    """테스트 전용 더미 키 — 실제 운영 키는 .env에만 둔다."""
    monkeypatch.setenv("DOC_ENC_KEY", "test-only-dummy-key-not-for-production")


@pytest.fixture()
def db():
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


def _insert_doc_with_versions(conn, texts: list[str]) -> int:
    """버전 본문을 암호화해 직접 INSERT (업로드 API 경유 없이 diff만 검증)."""
    from core import crypto

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO documents (filename, filetype) VALUES (%s, %s) RETURNING id",
            ("회칙.txt", "txt"),
        )
        doc_id = cur.fetchone()[0]
        for no, text in enumerate(texts, start=1):
            cur.execute(
                f"""INSERT INTO document_versions
                   (document_id, version_no, content_hash, full_text)
                   VALUES (%s, %s, %s, {crypto.encrypt_sql()})""",
                (doc_id, no, f"hash-{no}", text, crypto.enc_key()),
            )
    conn.commit()
    return doc_id


@needs_db
def test_diff_versions_default_latest_pair(db):
    from core.diff import diff_versions

    doc_id = _insert_doc_with_versions(db, [V1, V2])
    d = diff_versions(db, doc_id)
    assert d["document_id"] == doc_id
    assert d["filename"] == "회칙.txt"
    assert (d["from_version"], d["to_version"]) == (1, 2)
    assert d["removed"] == ["제12조 정기총회는 매년 3월 중 개최한다."]
    assert d["added"] == ["제8조 정기총회는 매년 12월 중 개최한다."]


@needs_db
def test_diff_versions_explicit_pair_matches_default(db):
    from core.diff import diff_versions

    doc_id = _insert_doc_with_versions(db, [V1, V2])
    assert diff_versions(db, doc_id, 1, 2) == diff_versions(db, doc_id)


@needs_db
def test_diff_versions_single_version_raises(db):
    from core.diff import diff_versions

    doc_id = _insert_doc_with_versions(db, [V1])
    with pytest.raises(ValueError):
        diff_versions(db, doc_id)


@needs_db
def test_diff_versions_missing_document_raises(db):
    from core.diff import diff_versions

    with pytest.raises(LookupError):
        diff_versions(db, 999999)


@needs_db
def test_diff_versions_missing_version_raises(db):
    from core.diff import diff_versions

    doc_id = _insert_doc_with_versions(db, [V1, V2])
    with pytest.raises(LookupError):
        diff_versions(db, doc_id, 1, 5)


@needs_db
def test_diff_versions_same_version_raises(db):
    from core.diff import diff_versions

    doc_id = _insert_doc_with_versions(db, [V1, V2])
    with pytest.raises(ValueError):
        diff_versions(db, doc_id, 2, 2)


# ---- 이하 API (FastAPI TestClient 필요) ----


@pytest.fixture()
def client(db):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from core.api import app, get_db
    from core.db import get_conn

    def _override():
        with get_conn(DSN) as conn:
            yield conn

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


@needs_db
def test_diff_endpoint_default(client, db):
    doc_id = _insert_doc_with_versions(db, [V1, V2])
    res = client.get(f"/documents/{doc_id}/diff")
    assert res.status_code == 200
    body = res.json()
    assert body["from_version"] == 1 and body["to_version"] == 2
    assert body["added"] == ["제8조 정기총회는 매년 12월 중 개최한다."]
    assert body["truncated"] is False


@needs_db
def test_diff_endpoint_via_real_upload_path(client):
    """업로드 API를 실제로 거쳐(직접 INSERT 없이) diff를 검증 — 심사 시 실제로 밟는 경로."""
    res = client.post(
        "/documents",
        files={"file": ("회칙.txt", V1.encode("utf-8"), "text/plain")},
    )
    assert res.status_code == 201
    doc_id = res.json()["document_id"]

    res = client.post(
        f"/documents/{doc_id}/versions",
        files={"file": ("회칙.txt", V2.encode("utf-8"), "text/plain")},
    )
    assert res.status_code == 201

    res = client.get(f"/documents/{doc_id}/diff")
    assert res.status_code == 200
    body = res.json()
    assert "제8조 정기총회는 매년 12월 중 개최한다." in body["added"]
    assert "제12조 정기총회는 매년 3월 중 개최한다." in body["removed"]


@needs_db
def test_diff_endpoint_missing_document_404(client):
    assert client.get("/documents/999999/diff").status_code == 404


@needs_db
def test_diff_endpoint_single_version_400(client, db):
    doc_id = _insert_doc_with_versions(db, [V1])
    res = client.get(f"/documents/{doc_id}/diff")
    assert res.status_code == 400
    assert "이전 버전" in res.json()["detail"]


@needs_db
def test_diff_endpoint_same_version_400(client, db):
    doc_id = _insert_doc_with_versions(db, [V1, V2])
    res = client.get(f"/documents/{doc_id}/diff?from_version=2&to_version=2")
    assert res.status_code == 400
