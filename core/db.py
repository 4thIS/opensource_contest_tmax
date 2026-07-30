"""DB 연결과 스키마 적용."""

import os
import random
import time
from pathlib import Path

import psycopg

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def get_conn(dsn: str | None = None) -> psycopg.Connection:
    """접속 문자열은 인자 또는 환경변수 DATABASE_URL에서 읽는다."""
    return psycopg.connect(dsn or os.environ["DATABASE_URL"])


def init_schema(conn: psycopg.Connection) -> None:
    """core/schema.sql 적용. 멱등이라 기동 시마다 호출해도 안전."""
    conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()


# 재접속 파라미터. 실측 근거: patronictl restart 시 DB 불가용 8.7초,
# 3노드 페일오버는 patroni ttl=30 기준 30초대 추정 — 둘 다 90초 예산 안에 든다.
INITIAL_BACKOFF = 0.5
MAX_BACKOFF = 10.0
DEFAULT_MAX_ELAPSED = 90.0
CONNECT_TIMEOUT = 5  # 한 번의 시도가 예산을 잡아먹지 않게 하는 상한(초)


def connect_with_retry(
    dsn: str | None = None,
    max_elapsed: float = DEFAULT_MAX_ELAPSED,
    *,
    _sleep=time.sleep,
    _now=time.monotonic,
) -> psycopg.Connection:
    """DB가 돌아올 때까지 지수 백오프로 재접속한다. 예산을 넘기면 포기한다.

    무한 재시도를 하지 않는 이유: 커넥트 단계에서는 예외 클래스로 일시 장애와
    영구 설정 오류(비밀번호·DB명 오타)를 구분할 수 없다 — 둘 다 OperationalError,
    sqlstate=None으로 온다. 무한 재시도는 오타를 영원히 숨기므로, 예산을 소진하면
    예외를 올려 프로세스 관리자가 문제를 드러내게 한다.

    `_sleep`/`_now`는 테스트 주입 지점이다(밑줄 접두사 = 내부용). 예산 판정(`_now`)과
    대기(`_sleep`)가 같은 시계를 써야 가짜 대기로 테스트가 실제 시간을 소모하지 않는다.
    """
    target = dsn or os.environ["DATABASE_URL"]
    deadline = _now() + max_elapsed
    backoff = INITIAL_BACKOFF
    while True:
        try:
            # connect_timeout 없이는 libpq가 무제한 대기한다 — SYN이 블랙홀되는
            # 노드 장애에서 한 번의 시도가 예산을 임의로 초과해 재시도 자체가
            # 무의미해진다(실측: 20초 넘게 미반환).
            return psycopg.connect(target, connect_timeout=CONNECT_TIMEOUT)
        except psycopg.OperationalError:
            if _now() >= deadline:
                raise
            # 상한은 지터 적용 후 최종 대기시간에만 씌운다 — 기준값 자체를 자르면
            # 상한 도달 후 대기시간이 역전되어 단조 증가가 깨진다.
            # 대가: 상한 도달 후에는 지터가 사라져 대기가 정확히 MAX_BACKOFF로 고정된다.
            _sleep(min(backoff * (0.5 + random.random() * 0.5), MAX_BACKOFF))
            backoff *= 2
