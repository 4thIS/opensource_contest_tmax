"""core/worker.py 상시 구동 진입점 테스트 — run_forever를 가로채 DB 없이 검증한다."""

import pytest

from core import worker


@pytest.fixture()
def spy(monkeypatch):
    """run_forever 호출 인자를 기록하고 실제 루프는 돌지 않게 막는다."""
    calls = []
    monkeypatch.setattr(worker, "run_forever", lambda dsn, interval: calls.append((dsn, interval)))
    return calls


def test_dsn_and_default_interval_passed(monkeypatch, spy):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.delenv("WORKER_INTERVAL", raising=False)

    assert worker.main([]) == 0
    assert spy == [("postgresql://u@h/db", 3.0)]


def test_interval_option_overrides_default(monkeypatch, spy):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")

    assert worker.main(["--interval", "0.5"]) == 0
    assert spy[0][1] == 0.5


def test_interval_env_used_when_option_absent(monkeypatch, spy):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.setenv("WORKER_INTERVAL", "7")

    assert worker.main([]) == 0
    assert spy[0][1] == 7.0


def test_missing_dsn_exits_with_error(monkeypatch, spy):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(SystemExit) as e:
        worker.main([])
    assert e.value.code == 2
    assert spy == []  # 루프 진입 전에 막혀야 한다


def test_non_positive_interval_rejected(monkeypatch, spy):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")

    with pytest.raises(SystemExit) as e:
        worker.main(["--interval", "0"])
    assert e.value.code == 2
    assert spy == []


def test_keyboard_interrupt_exits_cleanly(monkeypatch):
    """systemd/launchd가 보내는 정지 시그널로 죽을 때 실패 코드를 남기지 않는다."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")

    def raise_interrupt(dsn, interval):
        raise KeyboardInterrupt

    monkeypatch.setattr(worker, "run_forever", raise_interrupt)

    assert worker.main([]) == 0
