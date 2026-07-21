"""core/chunking.py 테스트 — 순수 함수라 DB 불필요."""

from core.chunking import chunk


def test_empty_text_returns_empty_list():
    assert chunk("") == []
    assert chunk("   \n\n  ") == []


def test_short_text_single_chunk():
    assert chunk("제1조 목적. 이 규정은 장학금 지급을 정한다.") == [
        "제1조 목적. 이 규정은 장학금 지급을 정한다."
    ]


def test_small_paragraphs_merged_up_to_max_len():
    text = "가나다.\n\n라마바.\n\n사아자."
    out = chunk(text, max_len=20)
    assert len(out) == 1  # 전부 합쳐도 20자 이하 → 한 청크
    assert "가나다" in out[0] and "사아자" in out[0]


def test_paragraph_boundary_respected_when_over_max_len():
    p1 = "첫 문단이다. " * 10  # 79자 — 단독으론 max_len 이내
    p2 = "둘째 문단이다. " * 8  # 71자 — 단독으론 max_len 이내, 합치면 초과
    out = chunk(f"{p1}\n\n{p2}", max_len=80)
    assert len(out) == 2
    assert out[0].strip().startswith("첫 문단")
    assert out[1].lstrip().startswith("둘째 문단") or "둘째 문단" in out[1]


def test_long_paragraph_split_within_max_len():
    text = "이 조항은 매우 중요하다. " * 100  # 문단 하나가 max_len 초과
    out = chunk(text, max_len=200, overlap=30)
    assert len(out) > 1
    assert all(len(c) <= 200 for c in out)


def test_split_chunks_carry_overlap():
    text = "첫째 문장이다. 둘째 문장이다. 셋째 문장이다. 넷째 문장이다."
    out = chunk(text, max_len=25, overlap=10)
    assert len(out) >= 2
    # 뒤 청크는 앞 청크의 꼬리를 물고 시작한다
    assert out[1][:5] in out[0]


def test_no_sentence_lost():
    sentences = [f"제{i}조 조항 내용 {i}번이다." for i in range(1, 31)]
    text = " ".join(sentences)
    out = chunk(text, max_len=100, overlap=20)
    joined = "".join(out)
    for s in sentences:
        assert s.replace(" ", "") in joined.replace(" ", "")


def test_single_sentence_longer_than_max_len_hard_split():
    text = "가" * 500  # 문장 경계 없음
    out = chunk(text, max_len=100, overlap=0)
    assert all(len(c) <= 100 for c in out)
    assert sum(len(c) for c in out) == 500


def test_default_chunk_size_stays_fine_grained():
    # 검색 정밀도 실험(2026-07-17): 800자 기본값은 조문 여러 개가 섞여 점수가 희석됨 → 250자.
    text = "\n\n".join(f"제 {i} 조 조문 내용이다. 규정 문장이 이어진다." for i in range(1, 40))
    out = chunk(text)
    assert all(len(c) <= 250 for c in out)
