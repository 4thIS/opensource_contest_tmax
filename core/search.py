"""pgvector 유사도 검색 (설계: core/MCP.md). MCP 레이어와 분리해 단독 테스트한다."""

import psycopg

from core import crypto

MAX_TOP_K = 20


def search_chunks(
    conn: psycopg.Connection, query_vec: list[float], top_k: int = 5
) -> list[dict]:
    """최신 ready 버전의 청크에서 코사인 유사도 상위 top_k를 반환한다."""
    top_k = max(1, min(int(top_k), MAX_TOP_K))
    vec = "[" + ",".join(map(str, query_vec)) + "]"
    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT d.id, d.filename, lv.version_no, c.chunk_index,
                      {crypto.decrypt_sql("c.content")},
                      1 - (c.embedding <=> %s::vector) AS score
               FROM chunks c
               JOIN latest_ready_versions lv ON c.version_id = lv.id
               JOIN documents d ON d.id = lv.document_id
               ORDER BY c.embedding <=> %s::vector
               LIMIT %s""",
            (crypto.enc_key(), vec, vec, top_k),
        )
        return [
            {
                "document_id": r[0],
                "filename": r[1],
                "version_no": r[2],
                "chunk_index": r[3],
                "content": r[4],
                "score": float(r[5]),
            }
            for r in cur.fetchall()
        ]


def filter_relevant(results: list[dict], ratio: float = 0.8) -> list[dict]:
    """1위 점수 대비 ratio 미만인 꼬리 결과를 잘라낸다 (무관 청크 노출 방지).

    벡터 검색은 항상 top_k개를 채워 반환하므로, 점수 격차가 큰 꼬리는
    질의와 사실상 무관하다. 실측(2026-07-21): 정답 0.693 vs 무관 0.548.
    """
    if not results:
        return []
    cutoff = results[0]["score"] * ratio
    return [r for r in results if r["score"] >= cutoff]


def get_document(conn: psycopg.Connection, document_id: int) -> dict | None:
    """문서 메타 + 버전 이력. 없으면 None."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT filename, filetype FROM documents WHERE id = %s", (document_id,)
        )
        row = cur.fetchone()
        if row is None:
            return None
        cur.execute(
            """SELECT version_no, status, error, created_at FROM document_versions
               WHERE document_id = %s ORDER BY version_no""",
            (document_id,),
        )
        versions = [
            {
                "version_no": r[0],
                "status": r[1],
                "error": r[2],
                "created_at": r[3].isoformat(),
            }
            for r in cur.fetchall()
        ]
    return {
        "document_id": document_id,
        "filename": row[0],
        "filetype": row[1],
        "versions": versions,
    }
