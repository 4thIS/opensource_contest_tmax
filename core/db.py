"""DB 연결과 스키마 적용."""

import os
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
