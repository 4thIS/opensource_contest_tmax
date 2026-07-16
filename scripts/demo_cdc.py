"""CDC 시연 — 문서가 바뀌면 검색 결과가 자동으로 따라 바뀐다.

사용:
    uv run python scripts/demo_cdc.py                       # 내장 합성 회칙 텍스트로 시연
    uv run python scripts/demo_cdc.py 구본.hwp 개정본.hwp    # 실제 문서 쌍 (HWP 파서 합류 후)
    uv run python scripts/demo_cdc.py --no-pause            # Enter 대기 없이 논스톱

업로드는 FastAPI TestClient로 실제 API 경로를 그대로 태운다 — 서버 기동 불필요.
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo 루트 — 직접 실행 지원

from fastapi.testclient import TestClient

from core.api import app, get_db
from core.db import get_conn, init_schema
from core.search import search_chunks
from core.worker import process_pending

MODEL_NAME = "BAAI/bge-m3"
DEFAULT_DSN = "postgresql://postgres:dev@localhost:5436/opensql_doc"
DEFAULT_QUERY = "연회비는 얼마인가"

# HWP 파서 합류 전 임시 시연용 합성 회칙 (코퍼스 26↔27 쌍으로 교체 예정)
V1_TEXT = """제1조 (명칭) 본회는 총동문회라 한다.

제12조 (회비) 연회비는 이만원으로 한다.

제20조 (총회) 정기총회는 매년 2월에 개최한다."""

V2_TEXT = """제1조 (명칭) 본회는 총동문회라 한다.

제12조 (회비) 연회비는 오만원으로 한다. (2024 개정)

제20조 (총회) 정기총회는 매년 3월에 개최한다. (2024 개정)"""


def _pause(enabled: bool) -> None:
    if enabled:
        input("\n  ⏎ Enter로 다음 단계 진행...")


def _step(no: int, title: str) -> None:
    print(f"\n{'=' * 60}\n[{no}/6] {title}\n{'=' * 60}")


def _show_change_log(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """SELECT id, version_id, op,
                      CASE WHEN processed_at IS NULL THEN '미처리' ELSE '처리됨' END
               FROM change_log ORDER BY id"""
        )
        rows = cur.fetchall()
    print("  change_log:")
    for r in rows:
        print(f"    #{r[0]} version_id={r[1]} op={r[2]} → {r[3]}")


def _show_results(results: list[dict]) -> None:
    for r in results:
        content = r["content"].replace("\n", " ")
        if len(content) > 50:
            content = content[:50] + "…"
        print(
            f"    v{r['version_no']} [{r['score']:.3f}] {r['filename']}"
            f" #{r['chunk_index']}: {content}"
        )


def _upload(client: TestClient, path: str, doc_id: int | None = None) -> dict:
    p = Path(path)
    url = "/documents" if doc_id is None else f"/documents/{doc_id}/versions"
    res = client.post(url, files={"file": (p.name, p.read_bytes())})
    res.raise_for_status()
    return res.json()


def run_demo(
    conn,
    embed,
    v1_path: str,
    v2_path: str,
    query: str,
    top_k: int = 3,
    pause: bool = False,
) -> dict:
    """6단계 CDC 시연을 실행하고 1차/2차 검색 결과를 반환한다."""

    def _override():
        yield conn

    app.dependency_overrides[get_db] = _override
    try:
        with TestClient(app) as client:
            _step(1, f"구버전 업로드 — POST /documents ({Path(v1_path).name})")
            up1 = _upload(client, v1_path)
            print(f"  document_id={up1['document_id']} version_no=1 status=pending")
            _show_change_log(conn)
            _pause(pause)

            _step(2, "CDC 워커 폴링 — 청킹 → 임베딩 → chunks 반영")
            n = process_pending(conn, embed, MODEL_NAME)
            print(f"  처리된 이벤트: {n}건")
            _show_change_log(conn)
            _pause(pause)

            _step(3, f'검색 — "{query}" (MCP search_documents와 동일 경로)')
            before = search_chunks(conn, embed([query])[0], top_k)
            _show_results(before)
            _pause(pause)

            _step(4, f"개정본 업로드 — POST /documents/{up1['document_id']}/versions")
            up2 = _upload(client, v2_path, doc_id=up1["document_id"])
            print(f"  version_no={up2['version_no']} status=pending")
            print("  ↓ DB 트리거가 변경을 자동 기록했다 (CDC 핵심)")
            _show_change_log(conn)
            _pause(pause)

            _step(5, "CDC 워커 재폴링 — 개정본 자동 재임베딩")
            n = process_pending(conn, embed, MODEL_NAME)
            print(f"  처리된 이벤트: {n}건")
            _pause(pause)

            _step(6, f'같은 질의 재검색 — "{query}"')
            after = search_chunks(conn, embed([query])[0], top_k)
            _show_results(after)
            print("\n  ✔ 검색 결과가 개정본(v2) 내용으로 자동 교체됐다.")
    finally:
        app.dependency_overrides.clear()

    return {"before": before, "after": after}


def _reset(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "TRUNCATE documents, document_versions, chunks, change_log"
            " RESTART IDENTITY CASCADE"
        )
    conn.commit()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="CDC 파이프라인 시연")
    ap.add_argument("v1", nargs="?", help="구버전 문서 경로 (생략 시 내장 샘플)")
    ap.add_argument("v2", nargs="?", help="개정본 문서 경로")
    ap.add_argument("--query", default=DEFAULT_QUERY)
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--no-pause", action="store_true", help="Enter 대기 없이 논스톱")
    args = ap.parse_args(argv)
    if (args.v1 is None) != (args.v2 is None):
        ap.error("v1/v2는 함께 주거나 함께 생략한다")

    print("BGE-M3 로딩 중 (최초 실행 시 다운로드)...")
    from core.embedding import Embedder

    embed = Embedder(MODEL_NAME).embed

    dsn = os.environ.get("DATABASE_URL", DEFAULT_DSN)
    with get_conn(dsn) as conn:
        init_schema(conn)
        _reset(conn)

        if args.v1:
            run_demo(conn, embed, args.v1, args.v2, args.query, args.top_k,
                     pause=not args.no_pause)
        else:
            with tempfile.TemporaryDirectory() as td:
                v1 = Path(td) / "alumni_rules.txt"
                v2 = Path(td) / "alumni_rules_2024.txt"
                v1.write_text(V1_TEXT, encoding="utf-8")
                v2.write_text(V2_TEXT, encoding="utf-8")
                run_demo(conn, embed, str(v1), str(v2), args.query, args.top_k,
                         pause=not args.no_pause)


if __name__ == "__main__":
    main()
