"""DB 재접속 로직 테스트 — psycopg.connect를 가로채 DB 없이 검증한다.

시계도 가짜를 주입한다(`_now`): 예산 판정이 실제 시계를 쓰면 대기(`_sleep`)만
건너뛴 테스트가 실제 시간이 지날 때까지 도는 무한루프가 된다. 가짜 시계는
가짜 대기가 부른 만큼만 전진하므로 실시간 소모 없이 예산 로직을 검증한다.
"""

import psycopg
import pytest

from core import db


class _FakeConn:
    """컨텍스트 매니저만 흉내내는 최소 스텁."""

    def __init__(self):
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True
        return False


class _FakeClock:
    """sleep(s)이 호출된 만큼만 now()가 전진하는 가짜 시계 — 실시간 소모 없음."""

    def __init__(self):
        self.slept = []
        self._t = 0.0

    def now(self):
        return self._t

    def sleep(self, seconds):
        self.slept.append(seconds)
        self._t += seconds


def _transient():
    """장애 중 실제로 관측된 예외 (실측: patronictl restart 계측)."""
    return psycopg.OperationalError("could not receive data from server")


def test_connects_on_first_try_without_sleeping(monkeypatch):
    clock = _FakeClock()
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: _FakeConn())

    conn = db.connect_with_retry("postgresql://u@h/d", _sleep=clock.sleep, _now=clock.now)

    assert isinstance(conn, _FakeConn)
    assert clock.slept == [], "첫 시도에 성공하면 대기하지 않는다"


def test_retries_until_success(monkeypatch):
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] < 4:
            raise _transient()
        return _FakeConn()

    clock = _FakeClock()
    monkeypatch.setattr(psycopg, "connect", flaky)

    conn = db.connect_with_retry("postgresql://u@h/d", _sleep=clock.sleep, _now=clock.now)

    assert isinstance(conn, _FakeConn)
    assert calls["n"] == 4
    assert len(clock.slept) == 3, "실패 3번이면 3번 대기한다"


def test_backoff_grows_and_is_capped(monkeypatch):
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: (_ for _ in ()).throw(_transient()))
    clock = _FakeClock()

    with pytest.raises(psycopg.OperationalError):
        db.connect_with_retry(
            "postgresql://u@h/d", max_elapsed=200.0, _sleep=clock.sleep, _now=clock.now
        )

    slept = clock.slept
    assert slept, "재시도 대기가 있어야 한다"
    assert slept == sorted(slept), "대기 시간은 단조 증가한다"
    assert max(slept) <= db.MAX_BACKOFF, f"상한 {db.MAX_BACKOFF}초를 넘지 않는다"
    assert slept[0] <= db.INITIAL_BACKOFF * 2, "첫 대기는 초기값 근처다"


def test_budget_exhaustion_raises_last_error(monkeypatch):
    """무한 재시도 금지 — 예산을 넘기면 포기한다.

    커넥트 단계 예외로는 설정 오타와 일시 장애를 구분할 수 없으므로(실측),
    예산 상한이 유일한 방어선이다. 무한 재시도는 오타를 영원히 숨긴다.
    """
    boom = _transient()
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: (_ for _ in ()).throw(boom))
    clock = _FakeClock()

    with pytest.raises(psycopg.OperationalError) as e:
        db.connect_with_retry(
            "postgresql://u@h/d", max_elapsed=5.0, _sleep=clock.sleep, _now=clock.now
        )

    assert e.value is boom, "마지막 예외를 그대로 올린다"


def test_permanent_looking_error_also_bounded(monkeypatch):
    """비밀번호 오류도 OperationalError/sqlstate=None으로 온다(실측).

    구분이 불가능하므로 예산으로만 막는다 — 이 테스트는 그 사실을 문서화한다.
    """
    monkeypatch.setattr(
        psycopg,
        "connect",
        lambda *a, **k: (_ for _ in ()).throw(psycopg.OperationalError("password authentication failed")),
    )
    clock = _FakeClock()

    with pytest.raises(psycopg.OperationalError):
        db.connect_with_retry(
            "postgresql://u@h/d", max_elapsed=3.0, _sleep=clock.sleep, _now=clock.now
        )


def test_run_forever_reconnects_and_keeps_embedder(monkeypatch):
    """커넥션이 끊기면 다시 붙고, 임베더는 재로딩하지 않는다.

    임베더 재로딩(BGE-M3 약 21초)을 피하는 것이 이 구조의 핵심 이득이다.
    """
    from core import worker

    embedders = []

    class _FakeEmbedder:
        model_name = "fake"

        def __init__(self):
            embedders.append(self)

        def embed(self, texts):
            return [[0.0] * 1024 for _ in texts]

    monkeypatch.setattr("core.embedding.Embedder", _FakeEmbedder)

    conns = []
    monkeypatch.setattr(
        db, "connect_with_retry", lambda *a, **k: conns.append(_FakeConn()) or conns[-1]
    )

    state = {"n": 0}

    def fake_process(conn, embed, model_name, limit=10):
        state["n"] += 1
        if state["n"] == 1:
            raise psycopg.OperationalError("server closed the connection unexpectedly")
        raise KeyboardInterrupt  # 테스트 종료 수단

    monkeypatch.setattr(worker, "process_pending", fake_process)

    with pytest.raises(KeyboardInterrupt):
        worker.run_forever("postgresql://u@h/d", interval=0)

    assert len(conns) == 2, "끊긴 뒤 새 커넥션을 얻어야 한다"
    assert len(embedders) == 1, "임베더는 한 번만 만든다 (재로딩 금지)"


def test_run_forever_gives_up_when_budget_exhausted(monkeypatch):
    """예산 소진은 재접속 루프가 삼키지 않고 밖으로 올려야 한다.

    삼키면 무한 루프가 되어 예산 상한이 무의미해진다.
    """
    from core import worker

    class _FakeEmbedder:
        model_name = "fake"

        def embed(self, texts):
            return []

    monkeypatch.setattr("core.embedding.Embedder", lambda: _FakeEmbedder())

    boom = psycopg.OperationalError("connection refused")
    monkeypatch.setattr(db, "connect_with_retry", lambda *a, **k: (_ for _ in ()).throw(boom))

    with pytest.raises(psycopg.OperationalError) as e:
        worker.run_forever("postgresql://u@h/d", interval=0)
    assert e.value is boom
