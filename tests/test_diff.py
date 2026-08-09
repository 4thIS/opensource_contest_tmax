"""버전 diff 테스트 — Task 1은 순수 함수라 DB 불필요."""

from core.diff import compute_diff

V1 = (
    "제1조 목적 이 회칙은 동창회 운영을 규정한다.\n"
    "제12조 정기총회는 매년 3월 중 개최한다.\n"
    "제26조 연회비는 연간 1만원 이상으로 한다.\n"
)
V2 = (
    "제1조 목적 이 회칙은 동창회 운영을 규정한다.\n"
    "제8조 정기총회는 매년 12월 중 개최한다.\n"
    "제26조 연회비는 연간 1만원 이상으로 한다.\n"
)


def test_compute_diff_separates_added_and_removed():
    d = compute_diff(V1, V2)
    assert d["removed"] == ["제12조 정기총회는 매년 3월 중 개최한다."]
    assert d["added"] == ["제8조 정기총회는 매년 12월 중 개최한다."]
    assert d["stats"] == {"added": 1, "removed": 1}
    assert d["truncated"] is False


def test_compute_diff_identical_texts_is_empty():
    d = compute_diff(V1, V1)
    assert d["added"] == [] and d["removed"] == []
    assert d["stats"] == {"added": 0, "removed": 0}


def test_compute_diff_ignores_blank_lines():
    # 파서 출력에 빈 줄이 섞여도 diff 노이즈가 되지 않는다
    d = compute_diff("한 줄\n\n\n둘째 줄\n", "한 줄\n둘째 줄\n")
    assert d["added"] == [] and d["removed"] == []


def test_compute_diff_truncates_at_max_lines():
    old = "\n".join(f"옛 조문 {i}" for i in range(250))
    new = "\n".join(f"새 조문 {i}" for i in range(250))
    d = compute_diff(old, new, max_lines=200)
    assert d["truncated"] is True
    assert len(d["added"]) == 200 and len(d["removed"]) == 200
    assert d["stats"] == {"added": 250, "removed": 250}  # 통계는 전체 개수
