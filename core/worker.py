"""CDC 폴링 워커 (설계: core/EMBEDDING.md).

change_log의 미처리 이벤트를 집어 청킹→임베딩→chunks 반영.
신규 업로드와 재임베딩이 같은 경로를 탄다.
"""

import time
from collections.abc import Callable

import psycopg

from core import crypto
from core.chunking import chunk

EmbedFn = Callable[[list[str]], list[list[float]]]


def _vec(values: list[float]) -> str:
    return "[" + ",".join(map(str, values)) + "]"


def process_pending(
    conn: psycopg.Connection, embed: EmbedFn, model_name: str, limit: int = 10
) -> int:
    """미처리 change_log를 최대 limit건 처리하고 처리 건수를 반환한다.

    버전 하나가 실패해도 나머지는 계속 처리한다(실패 격리).
    실패한 로그에도 processed_at을 찍는다 — 무한 재시도 방지.
    """
    processed = 0
    for _ in range(limit):
        # 이벤트 1건 = 트랜잭션 1개: 락 보유와 커밋 경계가 일치해야
        # 뒤 이벤트 실패가 앞 성공을 되돌리지 않고, 동시 워커와도 안전하다.
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, version_id, op FROM change_log
                   WHERE processed_at IS NULL
                   ORDER BY id LIMIT 1
                   FOR UPDATE SKIP LOCKED"""
            )
            row = cur.fetchone()
        if row is None:
            conn.commit()
            break
        log_id, version_id, op = row
        if op in ("insert", "update"):
            _embed_version(conn, version_id, embed, model_name)
        # delete: 청크는 FK CASCADE로 이미 삭제됨 — 로그만 완료 처리
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE change_log SET processed_at = now() WHERE id = %s", (log_id,)
            )
        conn.commit()
        processed += 1
    return processed


def _embed_version(
    conn: psycopg.Connection, version_id: int, embed: EmbedFn, model_name: str
) -> None:
    try:
        with conn.cursor() as cur:
            # 복호화는 DB 안에서 한다. 키는 파라미터로만 전달된다.
            # 키 불일치·확장 부재 등으로 여기서 예외가 날 수 있어 try 안에 둔다 —
            # 그래야 실패가 이 버전에만 격리되고 뒤 이벤트가 계속 처리된다.
            cur.execute(
                f"""SELECT {crypto.decrypt_sql("full_text")} FROM document_versions
                    WHERE id = %s""",
                (crypto.enc_key(), version_id),
            )
            row = cur.fetchone()
        if row is None:  # 로그 처리 전에 버전이 삭제된 경우 — 실패 아닌 정상 경로
            return

        with conn.cursor() as cur:
            cur.execute(
                "UPDATE document_versions SET status = 'embedding' WHERE id = %s",
                (version_id,),
            )
        texts = chunk(row[0] or "")
        vectors = embed(texts)
        with conn.cursor() as cur:
            cur.execute("DELETE FROM chunks WHERE version_id = %s", (version_id,))
            for i, (text, vec) in enumerate(zip(texts, vectors)):
                cur.execute(
                    f"""INSERT INTO chunks (version_id, chunk_index, content, embedding)
                       VALUES (%s, %s, {crypto.encrypt_sql()}, %s::vector)""",
                    (version_id, i, text, crypto.enc_key(), _vec(vec)),
                )
            cur.execute(
                """UPDATE document_versions
                   SET status = 'ready', embedding_model = %s, error = NULL
                   WHERE id = %s""",
                (model_name, version_id),
            )
    except Exception as e:  # 실패 격리 — 사유만 기록 (본문 내용은 담지 않음)
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE document_versions SET status = 'failed', error = %s WHERE id = %s",
                (f"{type(e).__name__}: {e}"[:500], version_id),
            )


def run_forever(dsn: str, interval: float = 3.0) -> None:
    """폴링 루프. 커넥션이 끊기면 다시 붙고, 임베더는 재사용한다.

    임베더 생성은 루프 밖이다 — BGE-M3 로딩이 비싸므로(약 21초) 재접속마다
    다시 만들면 안 된다. 커넥션 획득만 루프 안으로 들어온다.

    connect_with_retry가 예산을 소진해 던지는 예외는 잡지 않는다. 잡으면
    무한 루프가 되어 예산 상한이 무의미해지고 설정 오류가 숨는다.
    """
    from core.db import connect_with_retry
    from core.embedding import Embedder

    embedder = Embedder()
    while True:
        conn = connect_with_retry(dsn)  # 예산 소진 시 예외 전파 → 프로세스 종료
        try:
            with conn:
                while True:
                    if process_pending(conn, embedder.embed, embedder.model_name) == 0:
                        time.sleep(interval)
        except psycopg.OperationalError:
            # DB 재시작·페일오버로 커넥션이 끊겼다. 다시 붙는다.
            continue


def main(argv: list[str] | None = None) -> int:
    """상시 구동 진입점. `python -m core.worker`로 실행한다."""
    import argparse
    import os

    parser = argparse.ArgumentParser(description="CDC 폴링 임베딩 워커")
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.environ.get("WORKER_INTERVAL", "3.0")),
        help="미처리 이벤트가 없을 때 대기할 초 (기본 3.0)",
    )
    args = parser.parse_args(argv)

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        parser.error("DATABASE_URL 환경변수가 필요합니다")
    if args.interval <= 0:
        parser.error("--interval은 0보다 커야 합니다")

    try:
        run_forever(dsn, args.interval)
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
