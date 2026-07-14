"""core/embedding.py 테스트.

실모델 테스트는 RUN_MODEL_TESTS=1 일 때만 실행 (최초 ~2.3GB 다운로드).
"""

import os

import pytest

from core.embedding import Embedder

run_model_tests = pytest.mark.skipif(
    os.environ.get("RUN_MODEL_TESTS") != "1",
    reason="RUN_MODEL_TESTS=1 설정 시에만 실모델 실행",
)


def test_constructor_does_not_load_model():
    e = Embedder()
    assert e._model is None  # lazy — 임포트·생성만으로 2.3GB 로딩 금지


def test_empty_input_returns_empty_without_loading():
    e = Embedder()
    assert e.embed([]) == []
    assert e._model is None


@run_model_tests
@pytest.mark.slow
def test_bge_m3_korean_similarity():
    e = Embedder()
    vecs = e.embed(
        ["장학금 지급 규정", "장학금 지급 기준에 관한 세칙", "오늘 날씨가 맑다"]
    )
    assert len(vecs) == 3
    assert all(len(v) == 1024 for v in vecs)

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    # 정규화 임베딩이므로 내적 = 코사인 유사도
    assert dot(vecs[0], vecs[1]) > dot(vecs[0], vecs[2])
