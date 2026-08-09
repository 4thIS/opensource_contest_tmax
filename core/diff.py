"""버전 간 텍스트 비교 (설계: docs/superpowers/specs/2026-08-09-버전-diff-design.md).

라인 단위 diff — 파서 출력이 문단·조문 단위 줄이라 라인 diff가 조문 diff에 근접한다.
"""

import difflib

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
