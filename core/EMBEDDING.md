# core 임베딩 파이프라인 설계

승인일: 2026-07-14. 결정: 문단 우선 청킹 / 워커 단일 경로 / fake 주입 + 실모델 1건.

## 데이터 흐름

```
(업로드 API: version INSERT만) → 트리거 → change_log
→ worker.process_pending: full_text → chunk() → embed() → chunks INSERT
→ status: pending → embedding → ready | failed
→ latest_ready_versions 뷰 → MCP 검색
```

신규 업로드와 CDC 재임베딩이 같은 경로 1개를 탄다. 업로드 직후 검색은 폴링 주기(수 초)만큼 늦는다.

## 모듈

### core/chunking.py — 순수 함수

```python
def chunk(text: str, max_len: int = 250, overlap: int = 50) -> list[str]
```

- 빈 줄 기준 문단 분리 → 짧은 문단은 max_len까지 병합
- 긴 문단은 문장 경계에서 분할, 뒤 청크 앞에 이전 꼬리 overlap자 부착
- 문장 하나가 max_len 초과면 강제 분할. 빈 텍스트 → `[]`
- 기본 250자: 회칙류 문서 검색 실험(2026-07-17)에서 800자는 조문 여러 개가 섞여
  질의 유사도가 희석됨 (연회비 질의 1위 점수 0.571→0.693, 정답 조문이 청크 선두로)
- 표준 라이브러리(정규식)만 사용

### core/embedding.py — BGE-M3 래퍼

```python
class Embedder:
    def __init__(self, model_name: str = "BAAI/bge-m3", device: str | None = None)
    def embed(self, texts: list[str]) -> list[list[float]]  # 1024차원, 정규화
```

- device 자동 감지: mps → cuda → cpu
- 모델은 첫 embed 호출 때 lazy 로딩 (임포트만으로 2.3GB 로딩 방지)

### core/worker.py — CDC 폴링 처리

```python
def process_pending(conn, embed, model_name: str, limit: int = 10) -> int
def run_forever(dsn: str, interval: float = 3.0) -> None  # 얇은 루프
```

- `change_log WHERE processed_at IS NULL ORDER BY id FOR UPDATE SKIP LOCKED`
- insert/update: 기존 청크 삭제 → 재청킹·재임베딩 → ready
- delete: 청크는 FK CASCADE로 이미 삭제 — 로그만 완료 표시
- 항목별 실패 격리: 한 버전 실패(status=failed, error 기록)해도 나머지 처리.
  실패한 로그도 processed_at 기록 — 무한 재시도 방지
- embed는 주입(Callable) — 테스트는 fake, 운영은 Embedder().embed

## 테스트 전략

- 청킹: 순수 함수 직접 검증
- 워커: fake embed(결정적 벡터) + 실제 DB — 이벤트별 상태 전이 검증
- 실모델: `RUN_MODEL_TESTS=1`일 때만 1건 (한글 유사 문장 유사도 > 무관 문장,
  1024차원) — 팀원 로컬 2.3GB 강제 다운로드 방지
