"""core/worker.py 테스트 — fake embed 주입 + 실제 DB (미기동 시 skip)."""

import os

import pytest

from core import crypto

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


@pytest.fixture(autouse=True)
def _test_enc_key(monkeypatch):
    """테스트 전용 더미 키 — 실제 운영 키는 .env에만 둔다."""
    monkeypatch.setenv("DOC_ENC_KEY", "test-only-dummy-key-not-for-production")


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
            f"""INSERT INTO document_versions (document_id, version_no, content_hash, full_text)
               VALUES (%s, 1, %s, {crypto.encrypt_sql()}) RETURNING id""",
            (doc_id, f"hash-{filename}", text, crypto.enc_key()),
        )
        ver_id = cur.fetchone()[0]
    c.commit()
    return doc_id, ver_id


def _upload_with_wrong_key(c, text="다른 키로 저장된 문서다.", filename="bad.pdf"):
    """정상 키가 아닌 다른 키로 암호화해 저장 — 복호화 실패(키 불일치)를 재현."""
    with c.cursor() as cur:
        cur.execute(
            "INSERT INTO documents (filename, filetype) VALUES (%s, 'pdf') RETURNING id",
            (filename,),
        )
        doc_id = cur.fetchone()[0]
        cur.execute(
            f"""INSERT INTO document_versions (document_id, version_no, content_hash, full_text)
               VALUES (%s, 1, %s, {crypto.encrypt_sql()}) RETURNING id""",
            (doc_id, f"hash-{filename}", text, "some-other-key-not-the-real-one"),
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
            f"""UPDATE document_versions
               SET full_text = {crypto.encrypt_sql()}, content_hash = 'h2'
               WHERE id = %s""",
            ("새로운 내용이다.", crypto.enc_key(), ver_id),
        )
    conn.commit()
    n = process_pending(conn, fake_embed, model_name="fake-model")

    assert n == 1
    contents = [
        r[0]
        for r in _fetch(
            conn,
            f"SELECT {crypto.decrypt_sql('content')} FROM chunks WHERE version_id = %s",
            (crypto.enc_key(), ver_id),
        )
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


def test_chunk_content_is_encrypted_not_plaintext(conn):
    """청크 본문도 암호화된다 — 청크를 이어 붙이면 사실상 원문이므로."""
    from core.worker import process_pending

    _upload(conn, text="대외비 임원 명단이다.\n\n둘째 문단이다.")
    process_pending(conn, fake_embed, model_name="fake-model")

    rows = _fetch(conn, "SELECT content FROM chunks ORDER BY chunk_index")
    assert rows, "청크가 생성되어야 한다"
    for (stored,) in rows:
        assert isinstance(stored, (bytes, memoryview)), "BYTEA로 저장되어야 한다"
        assert "대외비".encode("utf-8") not in bytes(stored), "평문이 그대로 남아 있다"


def test_chunk_content_round_trips(conn):
    """키가 있으면 청크 원문을 되찾을 수 있다."""
    from core import crypto
    from core.worker import process_pending

    _upload(conn, text="첫 문단이다.\n\n둘째 문단이다.")
    process_pending(conn, fake_embed, model_name="fake-model")

    decrypted = _fetch(
        conn,
        f"SELECT {crypto.decrypt_sql('content')} FROM chunks ORDER BY chunk_index",
        (crypto.enc_key(),),
    )
    joined = " ".join(r[0] for r in decrypted)
    assert "첫 문단이다." in joined
    assert "둘째 문단이다." in joined


def test_embedding_uses_decrypted_text_not_ciphertext(conn):
    """임베딩 입력이 평문이어야 한다 — 암호문을 임베딩하면 검색이 무의미해진다.

    fake_embed는 텍스트 길이를 벡터 첫 성분에 새긴다. 암호문(수천 바이트)을
    임베딩했다면 그 값이 평문 길이와 크게 달라진다.
    """
    from core.worker import process_pending

    text = "짧은 문단이다."
    _upload(conn, text=text)
    process_pending(conn, fake_embed, model_name="fake-model")

    rows = _fetch(conn, "SELECT embedding FROM chunks ORDER BY chunk_index LIMIT 1")
    first_component = float(rows[0][0].strip("[]").split(",")[0])
    assert first_component == float(len(text)), (
        f"임베딩 입력 길이가 {first_component} — 평문 길이 {len(text)}와 다르다"
    )


def test_decrypt_failure_isolated_and_queue_continues(conn):
    """복호화 SELECT가 try 밖에 있으면 키 불일치 예외가 process_pending을 뚫고 나가
    이후 이벤트(정상 문서 포함)가 영원히 처리되지 못한다 — 큐 영구 정지 회귀 테스트.
    """
    from core.worker import process_pending

    _, bad_ver = _upload_with_wrong_key(conn)
    _, ok_ver = _upload(conn, text="정상 문서다.", filename="ok.pdf")

    n = process_pending(conn, fake_embed, model_name="fake-model")  # 예외를 던지면 안 됨

    assert n == 2  # 두 이벤트 모두 로그 처리됨 (무한 재시도 방지)
    [(bad_status, bad_error)] = _fetch(
        conn, "SELECT status, error FROM document_versions WHERE id = %s", (bad_ver,)
    )
    assert bad_status == "failed"
    assert bad_error  # 사유 기록

    [(ok_status,)] = _fetch(
        conn, "SELECT status FROM document_versions WHERE id = %s", (ok_ver,)
    )
    assert ok_status == "ready"  # 뒤 이벤트(정상 문서)가 계속 처리되어야 한다

    assert _fetch(
        conn, "SELECT count(*) FROM change_log WHERE processed_at IS NULL"
    )[0][0] == 0


def test_two_workers_do_not_double_process(conn):
    """워커를 여럿 띄워도 같은 이벤트를 두 번 처리하지 않는다.

    FOR UPDATE SKIP LOCKED로 설계돼 있으나 증명이 없었다. 워커 다중화의 전제라
    실제 두 커넥션으로 확인한다.
    """
    from core.db import get_conn
    from core.worker import process_pending

    _upload(conn, text="문서 하나다.", filename="one.pdf")

    # 두 번째 워커를 흉내내는 별도 커넥션
    with get_conn(DSN) as conn2:
        n1 = process_pending(conn, fake_embed, model_name="w1")
        n2 = process_pending(conn2, fake_embed, model_name="w2")

    assert n1 + n2 == 1, f"이벤트 1건이 총 1회만 처리되어야 한다 (w1={n1}, w2={n2})"
    assert _fetch(
        conn, "SELECT count(*) FROM change_log WHERE processed_at IS NULL"
    )[0][0] == 0
    # 청크가 중복 삽입되지 않았다 (UNIQUE 제약이 아니라 실제 처리 횟수로 확인)
    assert _fetch(conn, "SELECT count(DISTINCT chunk_index) = count(*) FROM chunks")[0][0]


def test_workers_split_the_queue(conn):
    """이벤트가 여러 건이면 두 워커가 나눠 가진다 — 처리량 향상의 근거."""
    from core.db import get_conn
    from core.worker import process_pending

    for i in range(4):
        _upload(conn, text=f"문서 {i}번이다.", filename=f"doc{i}.pdf")

    with get_conn(DSN) as conn2:
        # limit=1로 번갈아 집어 경쟁 상황을 만든다
        picked = []
        for _ in range(4):
            picked.append(process_pending(conn, fake_embed, "w1", limit=1))
            picked.append(process_pending(conn2, fake_embed, "w2", limit=1))

    assert sum(picked) == 4, f"이벤트 4건이 총 4회 처리되어야 한다 (실제 {sum(picked)})"
    assert _fetch(
        conn, "SELECT count(*) FROM change_log WHERE processed_at IS NULL"
    )[0][0] == 0
    assert _fetch(conn, "SELECT count(*) FROM document_versions WHERE status = 'ready'")[0][0] == 4
