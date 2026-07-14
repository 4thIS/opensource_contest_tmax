"""BGE-M3 로컬 임베더 (설계: core/EMBEDDING.md). 오픈웨이트·로컬 구동 — 대회 규정 제9조."""


class Embedder:
    def __init__(self, model_name: str = "BAAI/bge-m3", device: str | None = None):
        self.model_name = model_name
        self.device = device
        self._model = None

    def _load(self):
        if self._model is None:
            import os

            # HF Xet(CAS) 경로는 미인증 요청에 401을 반환한다 (2026-07 기준).
            # 구형 HTTP 다운로드를 기본값으로 강제하되 환경변수로 덮어쓸 수 있다.
            os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

            import torch
            from sentence_transformers import SentenceTransformer

            device = self.device or (
                "mps"
                if torch.backends.mps.is_available()
                else "cuda"
                if torch.cuda.is_available()
                else "cpu"
            )
            self._model = SentenceTransformer(self.model_name, device=device)
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        """정규화된 1024차원 벡터 — 내적이 곧 코사인 유사도."""
        if not texts:
            return []
        return self._load().encode(texts, normalize_embeddings=True).tolist()
