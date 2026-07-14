"""core/worker.py 테스트 — fake embed 주입 + 실제 DB (미기동 시 skip)."""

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


pytestmark = pytest.mark.skipif(
    not _db_available(), reason="PostgreSQL 미기동 — opensql-dev 컨테이너 필요"
)


def fake_embed(texts: list[str]) -> list[list[float]]:
    """결정적 fake — 텍스트 길이를 첫 성분에 새긴 단위 아닌 벡터."""
    return [[float(len(t))] + [0.0] * 1023 for t in texts]


def broken_embed(texts):
    raise RuntimeError("모델 죽음")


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


def _upload(c, text="첫 문단이다.\n\n둘째 문단이다.", filename="a.pdf"):
    """업로드 API가 할 일: documents + version INSERT (임베딩은 워커 몫)."""
    with c.cursor() as cur:
        cur.execute(
            "INSERT INTO documents (filename, filetype) VALUES (%s, 'pdf') RETURNING id",
            (filename,),
        )
        doc_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO document_versions (document_id, version_no, content_hash, full_text)
               VALUES (%s, 1, %s, %s) RETURNING id""",
            (doc_id, f"hash-{filename}", text),
        )
        ver_id = cur.fetchone()[0]
    c.commit()
    return doc_id, ver_id


def _fetch(c, sql, params=()):
    with c.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def test_insert_event_embeds_and_marks_ready(conn):
    from core.worker import process_pending

    _, ver_id = _upload(conn)
    n = process_pending(conn, fake_embed, model_name="fake-model")

    assert n == 1
    [(status, model)] = _fetch(
        conn,
        "SELECT status, embedding_model FROM document_versions WHERE id = %s",
        (ver_id,),
    )
    assert status == "ready"
    assert model == "fake-model"
    assert _fetch(conn, "SELECT count(*) FROM chunks WHERE version_id = %s", (ver_id,))[0][0] > 0
    assert _fetch(
        conn, "SELECT count(*) FROM change_log WHERE processed_at IS NULL"
    )[0][0] == 0


def test_no_pending_returns_zero(conn):
    from core.worker import process_pending

    assert process_pending(conn, fake_embed, model_name="fake-model") == 0


def test_content_update_reembeds_and_replaces_chunks(conn):
    from core.worker import process_pending

    _, ver_id = _upload(conn, text="옛날 내용이다.")
    process_pending(conn, fake_embed, model_name="fake-model")

    with conn.cursor() as cur:
        cur.execute(
            "UPDATE document_versions SET full_text = '새로운 내용이다.', content_hash = 'h2' WHERE id = %s",
            (ver_id,),
        )
    conn.commit()
    n = process_pending(conn, fake_embed, model_name="fake-model")

    assert n == 1
    contents = [
        r[0]
        for r in _fetch(conn, "SELECT content FROM chunks WHERE version_id = %s", (ver_id,))
    ]
    assert contents == ["새로운 내용이다."]  # 옛 청크는 교체됨


def test_failed_embed_marks_failed_and_isolates(conn):
    from core.worker import process_pending

    _, v1 = _upload(conn, filename="a.pdf")
    n = process_pending(conn, broken_embed, model_name="fake-model")

    assert n == 1  # 실패해도 로그는 처리됨 (무한 재시도 방지)
    [(status, error)] = _fetch(
        conn, "SELECT status, error FROM document_versions WHERE id = %s", (v1,)
    )
    assert status == "failed"
    assert error  # 사유 기록
    assert _fetch(
        conn, "SELECT count(*) FROM change_log WHERE processed_at IS NULL"
    )[0][0] == 0


def test_failure_does_not_roll_back_earlier_success_in_batch(conn):
    from core.worker import process_pending

    def picky_embed(texts):
        if any("폭탄" in t for t in texts):
            raise RuntimeError("임베딩 실패")
        return fake_embed(texts)

    _, ok_ver = _upload(conn, text="정상 문서다.", filename="ok.pdf")
    _, bad_ver = _upload(conn, text="폭탄 문서다.", filename="bad.pdf")

    n = process_pending(conn, picky_embed, model_name="fake-model")

    assert n == 2
    [(ok_status,)] = _fetch(
        conn, "SELECT status FROM document_versions WHERE id = %s", (ok_ver,)
    )
    [(bad_status,)] = _fetch(
        conn, "SELECT status FROM document_versions WHERE id = %s", (bad_ver,)
    )
    assert ok_status == "ready"  # 뒤 이벤트 실패가 앞 성공을 되돌리면 안 됨
    assert bad_status == "failed"
    assert _fetch(conn, "SELECT count(*) FROM chunks WHERE version_id = %s", (ok_ver,))[0][0] > 0
    assert _fetch(
        conn, "SELECT count(*) FROM change_log WHERE processed_at IS NULL"
    )[0][0] == 0


def test_delete_event_marks_log_processed(conn):
    from core.worker import process_pending

    _, ver_id = _upload(conn)
    process_pending(conn, fake_embed, model_name="fake-model")

    with conn.cursor() as cur:
        cur.execute("DELETE FROM document_versions WHERE id = %s", (ver_id,))
    conn.commit()
    n = process_pending(conn, fake_embed, model_name="fake-model")

    assert n == 1
    assert _fetch(
        conn, "SELECT count(*) FROM change_log WHERE processed_at IS NULL"
    )[0][0] == 0
    # 청크는 FK CASCADE로 이미 삭제
    assert _fetch(conn, "SELECT count(*) FROM chunks")[0][0] == 0


def test_ready_version_visible_in_latest_view(conn):
    from core.worker import process_pending

    doc_id, ver_id = _upload(conn)
    process_pending(conn, fake_embed, model_name="fake-model")

    assert _fetch(
        conn, "SELECT id FROM latest_ready_versions WHERE document_id = %s", (doc_id,)
    ) == [(ver_id,)]
