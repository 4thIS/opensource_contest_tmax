"""pgvector 유사도 검색 (설계: core/MCP.md). MCP 레이어와 분리해 단독 테스트한다."""

import os

import psycopg

from core import crypto

MAX_TOP_K = 20

# 이 점수 미만은 질의와 무관한 것으로 보고 버린다.
#
# 실측 근거(2026-07-30, 회칙 문서 1건·30청크, 질의 30개):
#   문서에 있는 내용을 묻는 질의 15개: 최저 0.4841
#   문서와 무관한 질의 15개("파이썬 리스트 정렬" 등): 최고 0.4682
#   → 0.47~0.48이 완전 분리 구간. 정상 질의 쪽에 여유를 두어 0.47을 택했다.
#
# 절대 하한이 필요한 이유: 상대 비율(filter_relevant)만으로는 무관 질의를 막을 수 없다.
# 무관 질의도 top_k를 채워 반환하고 그 안에서는 점수가 서로 비슷해 비율 검사를 통과한다.
#
# 상대 격차(1위−중앙값)나 z점수로 판별하는 방법도 측정했으나 **분리에 실패했다**
# — 무관 질의가 오히려 더 튀는 경우가 있었다(파이썬 질의 z=3.35 > 정상 질의 z=2.24).
#
# 코퍼스가 바뀌면 분포도 바뀐다. 환경변수로 조정할 수 있게 두었다.
DEFAULT_MIN_SCORE = 0.47


def min_score() -> float:
    """SEARCH_MIN_SCORE 환경변수, 미설정 시 실측 기반 기본값."""
    raw = os.environ.get("SEARCH_MIN_SCORE")
    if raw is None or not raw.strip():
        return DEFAULT_MIN_SCORE
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"SEARCH_MIN_SCORE는 실수여야 합니다: {raw!r}") from None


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
    """무관한 결과를 두 단계로 걸러낸다.

    1) 절대 하한(min_score) — 질의 자체가 문서와 무관하면 전부 버려 빈 결과를 준다.
       "문서에 없는 내용"에 대해 그럴듯한 오답을 주는 것보다 없다고 답하는 게 정직하다.
    2) 상대 비율(ratio) — 1위와 격차가 큰 꼬리를 잘라낸다.

    상대 비율만으로는 1)을 대체할 수 없다: 무관 질의도 top_k를 채워 반환하고
    그 안에서는 점수가 서로 비슷해 비율 검사를 통과한다(실측: "김철수 연락처"가
    0.2550/0.2479로 97% 비율을 만족해 2건이 반환됐다).
    """
    if not results:
        return []
    floor = min_score()
    kept = [r for r in results if r["score"] >= floor]
    if not kept:
        return []
    cutoff = kept[0]["score"] * ratio
    return [r for r in kept if r["score"] >= cutoff]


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
