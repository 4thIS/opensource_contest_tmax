"""테스트 전역 설정 — 데모 DB와 분리된 전용 테스트 DB를 보장한다.

테스트 픽스처는 테이블을 DROP하므로 데모(opensql_doc)와 같은 DB를 쓰면 시연 데이터가 날아간다.
여기서 TEST_DATABASE_URL 기본값을 opensql_test로 잡고(테스트 모듈 import 전에 실행됨),
그 DB가 없으면 자동 생성한다. DB 서버가 안 떠 있으면 조용히 넘어가 기존 skip 동작을 유지한다.
"""

import os

# 테스트 모듈들이 `os.environ.get("TEST_DATABASE_URL", ...)`로 읽기 전에 기본값을 심는다.
# conftest.py는 테스트 수집 전에 import되므로 여기 setdefault가 각 모듈 기본값보다 먼저 적용된다.
os.environ.setdefault(
    "TEST_DATABASE_URL", "postgresql://postgres:dev@localhost:5436/opensql_test"
)


def _ensure_test_db() -> None:
    """TEST_DATABASE_URL이 가리키는 DB가 없으면 maintenance DB(postgres)에서 생성한다."""
    try:
        import psycopg
        from psycopg import sql
    except ImportError:
        return

    dsn = os.environ["TEST_DATABASE_URL"]
    base, dbname = dsn.rsplit("/", 1)
    admin_dsn = f"{base}/postgres"  # 대상 DB를 만들려면 다른 DB에 붙어야 한다
    try:
        with psycopg.connect(admin_dsn, connect_timeout=2, autocommit=True) as conn:
            exists = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)
            ).fetchone()
            if not exists:
                # DB명은 파라미터 바인딩 불가 — Identifier로 안전하게 인용 (f-string SQL 금지)
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
    except Exception:
        pass  # 서버 미기동 등 — 개별 테스트가 _db_available()로 skip 처리한다


_ensure_test_db()
