"""버전 간 텍스트 비교 (설계: docs/superpowers/specs/2026-08-09-버전-diff-design.md).

라인 단위 diff — 파서 출력이 문단·조문 단위 줄이라 라인 diff가 조문 diff에 근접한다.
"""

import difflib

import psycopg

from core import crypto

# 문서 전체가 교체되면 diff가 원문 두 벌 크기로 폭주한다.
# MCP 응답이 클라이언트 컨텍스트를 삼키지 않도록 자른다.
MAX_DIFF_LINES = 200


def compute_diff(old_text: str, new_text: str, max_lines: int = MAX_DIFF_LINES) -> dict:
    """두 텍스트의 추가·삭제 줄. 빈 줄은 비교에서 제외한다(파서 출력 노이즈)."""
    old_lines = [ln for ln in old_text.splitlines() if ln.strip()]
    new_lines = [ln for ln in new_text.splitlines() if ln.strip()]
    added: list[str] = []
    removed: list[str] = []
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("delete", "replace"):
            removed.extend(old_lines[i1:i2])
        if tag in ("insert", "replace"):
            added.extend(new_lines[j1:j2])
    return {
        "added": added[:max_lines],
        "removed": removed[:max_lines],
        "stats": {"added": len(added), "removed": len(removed)},
        "truncated": len(added) > max_lines or len(removed) > max_lines,
    }


def _resolve_versions(cur, document_id: int, from_no, to_no) -> tuple[int, int]:
    """미지정 시 최신 버전(to)과 그 직전(from)을 잡는다."""
    cur.execute(
        """SELECT version_no FROM document_versions
           WHERE document_id = %s ORDER BY version_no DESC LIMIT 2""",
        (document_id,),
    )
    latest = [r[0] for r in cur.fetchall()]
    if to_no is None:
        if not latest:
            raise ValueError("버전이 없는 문서다")
        to_no = latest[0]
    if from_no is None:
        cur.execute(
            """SELECT max(version_no) FROM document_versions
               WHERE document_id = %s AND version_no < %s""",
            (document_id, to_no),
        )
        from_no = cur.fetchone()[0]
        if from_no is None:
            raise ValueError("비교할 이전 버전이 없다")
    if from_no == to_no:
        raise ValueError("같은 버전끼리는 비교할 수 없다")
    return from_no, to_no


def diff_versions(
    conn: psycopg.Connection,
    document_id: int,
    from_no: int | None = None,
    to_no: int | None = None,
    max_lines: int = MAX_DIFF_LINES,
) -> dict:
    """두 버전의 본문을 DB 내부에서 복호화해 비교한다.

    status 조건 없음 — diff는 임베딩과 무관하므로 pending 버전도 비교 대상이다.
    오류 계약: 문서·버전 미존재 LookupError, 비교 불가 ValueError (API가 404/400으로 번역).
    """
    with conn.cursor() as cur:
        cur.execute("SELECT filename FROM documents WHERE id = %s", (document_id,))
        row = cur.fetchone()
        if row is None:
            raise LookupError(f"문서 없음: {document_id}")
        filename = row[0]

        from_no, to_no = _resolve_versions(cur, document_id, from_no, to_no)

        cur.execute(
            f"""SELECT version_no, {crypto.decrypt_sql("full_text")}
               FROM document_versions
               WHERE document_id = %s AND version_no = ANY(%s)""",
            (crypto.enc_key(), document_id, [from_no, to_no]),
        )
        texts = {r[0]: r[1] for r in cur.fetchall()}

    for no in (from_no, to_no):
        if no not in texts:
            raise LookupError(f"버전 없음: v{no}")
        if texts[no] is None:
            raise ValueError(f"본문이 없는 버전이다: v{no}")

    return {
        "document_id": document_id,
        "filename": filename,
        "from_version": from_no,
        "to_version": to_no,
        **compute_diff(texts[from_no], texts[to_no], max_lines),
    }
