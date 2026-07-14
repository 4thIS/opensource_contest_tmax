"""문단 우선 청킹 (설계: core/EMBEDDING.md). 표준 라이브러리만 사용."""

import re

_PARA_SPLIT = re.compile(r"\n\s*\n")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def chunk(text: str, max_len: int = 800, overlap: int = 100) -> list[str]:
    """문단 경계 우선 분할. 긴 문단은 문장 경계에서 쪼개고 overlap자를 이어붙인다."""
    paragraphs = [p.strip() for p in _PARA_SPLIT.split(text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for para in paragraphs:
        merged = f"{buf}\n\n{para}" if buf else para
        if len(merged) <= max_len:
            buf = merged
            continue
        if buf:
            chunks.append(buf)
            buf = ""
        if len(para) <= max_len:
            buf = para
        else:
            chunks.extend(_split_long(para, max_len, overlap))
    if buf:
        chunks.append(buf)
    return chunks


def _split_long(para: str, max_len: int, overlap: int) -> list[str]:
    """max_len을 넘는 문단을 문장 경계에서 분할. 새 청크는 이전 꼬리 overlap자로 시작."""
    chunks: list[str] = []
    cur = ""
    for sent in _SENTENCE_END.split(para):
        if not sent:
            continue
        if len(sent) > max_len:  # 문장 경계 없는 초장문 — 강제 분할
            if cur:
                chunks.append(cur)
                cur = ""
            step = max(1, max_len - overlap)
            for i in range(0, len(sent), step):
                chunks.append(sent[i : i + max_len])
                if i + max_len >= len(sent):
                    break
            continue
        merged = f"{cur} {sent}" if cur else sent
        if len(merged) <= max_len:
            cur = merged
            continue
        chunks.append(cur)
        tail = cur[-overlap:] if overlap else ""
        cur = f"{tail} {sent}" if tail else sent
        if len(cur) > max_len:  # 꼬리가 너무 길면 overlap 포기
            cur = sent
    if cur:
        chunks.append(cur)
    return chunks
