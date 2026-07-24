# OpenSQL 기반 AI 문서 검색·벡터 데이터 플랫폼

> 2026 오픈소스 개발자대회 — 티맥스티베로 지정과제
> 문서를 업로드하면 AI가 자동으로 읽고(임베딩), 바뀌면 알아서 갱신하고(변경 로그 동기화), 어떤 AI든 표준 규격(MCP)으로 검색해 쓸 수 있는 무중단 문서 관리 플랫폼.

## 무엇을 해결하나

기업이 쌓아 둔 문서는 세 가지 이유로 AI 검색에 잘 붙지 않는다.

1. **형식이 제각각이다.** PDF·DOCX·HWP가 섞여 있고, 특히 HWP는 국내 공공·대학 문서의 사실상 표준인데 파싱 도구가 마땅치 않다.
2. **문서는 계속 개정된다.** 규정집 하나가 매년 바뀌는데 벡터 인덱스를 사람이 손으로 다시 맞춰야 한다면 운영이 불가능하다.
3. **검색 결과를 아무 AI나 쓰지 못한다.** 시스템마다 전용 API를 새로 만들어야 한다.

이 프로젝트는 **업로드부터 검색까지 전 과정을 자동화**하고, 검색 인터페이스를 MCP 표준으로 노출한다. 저장소는 고가용성 DB인 Tmax OpenSQL이며, 로컬 개발은 동일 계열인 PostgreSQL 16 + pgvector로 한다.

## 아키텍처

```mermaid
flowchart TB
    C["사용자 / AI 클라이언트"]
    API["FastAPI 업로드 API<br/>① 업로드 (50MB 상한·확장자 검증)"]
    PARSE["파서<br/>② PDF · DOCX · HWP → 텍스트"]
    PIPE["임베딩 파이프라인<br/>③ 250자 청킹 · BGE-M3 임베딩 (로컬)"]
    DB[("OpenSQL + pgvector<br/>④ 벡터 · 메타데이터 · 버전 저장")]
    MCP["MCP 검색 서버<br/>⑥ 벡터 유사도 검색"]

    C -->|업로드| API
    API --> PARSE
    PARSE --> PIPE
    PIPE --> DB
    DB -.->|"⑤ 변경 로그(CDC) 감지 시 자동 재임베딩"| PIPE
    C -->|"질문 (MCP)"| MCP
    MCP --> DB
```

임베딩은 업로드 응답을 막지 않는다. API는 버전 행을 `pending`으로 넣고 즉시 응답하며, 워커가 변경 로그를 폴링해 임베딩한 뒤 `ready`로 바꾼다.

## 현재 상태

파이프라인 전 구간이 동작한다. OpenSQL 실배포만 라이선스 발급을 기다리는 중이다.

| 기능 | 상태 | 구현 |
|---|---|---|
| 문서 파싱 (PDF · DOCX · HWP) | 완료 | `parser/__init__.py` |
| 업로드 API + 버전 관리 | 완료 | `core/api.py` |
| 청킹 · BGE-M3 임베딩 | 완료 | `core/chunking.py`, `core/embedding.py` |
| 변경 로그(CDC) 자동 재임베딩 | 완료 | `core/schema.sql` 트리거 + `core/worker.py` |
| 벡터 유사도 검색 | 완료 | `core/search.py` |
| MCP 검색 서버 | 완료 | `core/mcp_server.py` |
| 검색 데모 UI | 완료 | `core/static/demo.html` (`/demo`) |
| OpenSQL 실배포 | 대기 | 라이선스 발급 후 |
| 권한 반영 검색 | 미착수 | — |

### 검증 결과

```
uv run pytest
56 passed, 6 skipped
```

스킵 6건은 실모델(`RUN_MODEL_TESTS=1`)과 코퍼스 게이트로, 해당 리소스가 있는 환경에서만 실행된다.

주요 회귀 방지 테스트는 다음과 같다. 모두 실제로 발생했던 문제를 막기 위해 추가됐다.

| 테스트 | 무엇을 보증하나 |
|---|---|
| `test_db_isolation.py` | 테스트가 데모 DB를 건드리지 않음 ([테스트](#테스트) 참고) |
| `test_parser.py` | 한글 파일명 왕복 시 바이트 보존, HWP 탭 컨트롤 처리 |
| `test_search.py` | 무관한 청크가 검색 결과에 섞이지 않음 |
| `test_worker.py` | CDC 이벤트 1건 = 트랜잭션 1건, 실패 격리 |

검색 품질은 상대 컷으로 거른다. 벡터 검색은 항상 `top_k`개를 채워 반환하므로 1위 점수 대비 80% 미만인 꼬리를 잘라낸다. 실측(2026-07-21) 기준 정답 청크 0.693 vs 무관 청크 0.548로 분리된다.

## 기술 스택

| 구성 | 기술 | 비고 |
|---|---|---|
| DB | Tmax OpenSQL (시연) / PostgreSQL 16 + pgvector (로컬 개발) | 고가용성·벡터 검색 |
| 임베딩 모델 | BGE-M3 (`BAAI/bge-m3`, 1024차원) | 오픈웨이트·로컬 구동, 대회 운영규정 제9조 준수 |
| 백엔드 | Python 3.12+ · FastAPI · uv | |
| 문서 파서 | pypdf · python-docx · olefile | PDF · DOCX · HWP |
| 검색 인터페이스 | MCP (Model Context Protocol) Python SDK | Claude 등 MCP 클라이언트 연동 |
| 벡터 인덱스 | HNSW (`vector_cosine_ops`) | OpenSQL이 미지원 시 ivfflat으로 대체 |
| 테스트 | pytest | |

## 시작하기

### 1. 의존성 설치

```bash
git clone https://github.com/4thIS/opensource_contest_tmax.git
cd opensource_contest_tmax
uv sync                      # uv 필요: https://docs.astral.sh/uv/
```

### 2. 로컬 개발 DB 기동

호스트 포트는 **5436**을 쓴다. 5432는 다른 PostgreSQL과 충돌하기 쉽다.

```bash
docker run -d --name opensql-dev \
  -e POSTGRES_PASSWORD=dev -p 5436:5432 \
  pgvector/pgvector:pg16

docker exec opensql-dev psql -U postgres -c "CREATE DATABASE opensql_doc"
```

### 3. 스키마 적용

```bash
export DATABASE_URL="postgresql://postgres:dev@localhost:5436/opensql_doc"
uv run python -c "from core.db import get_conn, init_schema; init_schema(get_conn())"
```

`core/schema.sql`은 멱등이라 반복 적용해도 안전하다.

### 4. 테스트

```bash
uv run pytest
```

Windows 초기 세팅은 [docs/PROMPTS.md](docs/PROMPTS.md) 하단을 참조한다.

## 실행

세 프로세스를 각각 띄운다. 모두 `DATABASE_URL`이 필요하다.

**백엔드 API** — `http://127.0.0.1:8000`

```bash
DATABASE_URL="postgresql://postgres:dev@localhost:5436/opensql_doc" \
  uv run python -m core.api
```

**임베딩 워커** — 변경 로그를 3초 간격으로 폴링한다

```bash
uv run python -c "
from core.worker import run_forever
run_forever('postgresql://postgres:dev@localhost:5436/opensql_doc')
"
```

**MCP 검색 서버** — stdio

```bash
claude mcp add opensql-doc \
  -e DATABASE_URL="postgresql://postgres:dev@localhost:5436/opensql_doc" \
  -- uv run python -m core.mcp_server
```

**CDC 시연 스크립트** — 업로드 → 개정본 반영 → 검색 결과 변화를 6단계로 보여준다

```bash
uv run python scripts/demo_cdc.py                         # 내장 샘플 문서
uv run python scripts/demo_cdc.py 규정.hwp 규정_개정.hwp --no-pause
```

## API

| 메서드 | 경로 | 설명 |
|---|---|---|
| `POST` | `/documents` | 문서 업로드 → 버전 1 생성 (`pending`) |
| `POST` | `/documents/{id}/versions` | 개정본 업로드. 내용 해시가 같으면 건너뜀 |
| `GET` | `/documents` | 문서 목록 + 최신 버전 상태 |
| `GET` | `/documents/{id}` | 문서 메타 + 버전 이력 |
| `GET` | `/search?q=&top_k=` | 벡터 유사도 검색 |
| `GET` | `/changelog?limit=` | 변경 로그 이벤트 |
| `GET` | `/demo` | 검색 데모 UI |

업로드는 50MB 상한, 확장자 화이트리스트(`pdf`·`docx`·`hwp`·`txt`), 경로 조작 문자 차단을 거친다. 원본 파일은 파싱 직후 삭제하며 보관하지 않는다.

### MCP 도구

| 도구 | 설명 |
|---|---|
| `search_documents(query, top_k)` | 자연어 질의로 의미 기반 검색 |
| `get_document_info(document_id)` | 검색 결과 출처 문서의 메타·버전 이력 |

## 테스트

테스트 픽스처는 테이블을 DROP하므로 **데모와 분리된 전용 DB**를 쓴다. `tests/conftest.py`가 `TEST_DATABASE_URL` 기본값을 `opensql_test`로 선점하고, 그 DB가 없으면 자동 생성한다.

| 용도 | DB |
|---|---|
| 시연·개발 | `opensql_doc` |
| 테스트 | `opensql_test` (자동 생성) |

다른 DB를 쓰려면 환경변수로 덮어쓴다. 데모 DB를 가리키면 `test_db_isolation.py`가 실패한다.

```bash
TEST_DATABASE_URL="postgresql://postgres:dev@localhost:5436/other" uv run pytest
```

DB 서버가 떠 있지 않으면 DB 의존 테스트는 자동으로 skip된다.

## OpenSQL 배포

시연 배포 대상은 Tmax OpenSQL이며 로컬 PostgreSQL과 다른 제약이 있다.

- **지원 환경은 x86_64 Linux 전용**이다 (Rocky·RHEL·Oracle·AlmaLinux 8·9, Ubuntu 22.04·24.04). macOS·ARM은 지원 목록에 없어 Apple Silicon 개발 머신에서는 x86_64 리눅스 VM을 거쳐야 한다.
- 통합 인스톨러가 `pgvector`·`pgvectorscale`을 기본 컴포넌트로 포함한다. 현재 스키마를 그대로 이식할 수 있다.
- 감사 로그(`pgaudit`)·암호화(`opencrypto`)·비밀번호 정책(`credcheck`)도 기본 포함이라 기업 환경 요구사항을 DB 기능으로 충족할 수 있다.
- 라이선스는 노드마다 1개가 필요하다. 대회 지급분이 1개이므로 **single 모드**로 구성하며, 이 경우 노드 간 자동 페일오버 시연은 불가능하다.

## 디렉토리 구조

```
core/     임베딩 파이프라인 · DB 스키마 · CDC 동기화 · 검색 API · MCP 서버
parser/   문서(PDF/DOCX/HWP) → 텍스트 추출 모듈
docs/     모듈 계약(INTERFACES) · 프롬프트 가이드(PROMPTS) · 라이선스 목록(THIRD_PARTY)
scripts/  CDC 시연 스크립트
tests/    pytest 테스트
```

모듈 간 계약은 [docs/INTERFACES.md](docs/INTERFACES.md)에 정의한다. `core/` 내부 설계는 `core/SCHEMA.md`, `core/EMBEDDING.md`, `core/API.md`, `core/MCP.md`에 있다.

## 로드맵

- [x] 팀 규칙·모듈 계약·개발 가이드 문서화
- [x] 문서 파서 (parser/) — PDF · DOCX · HWP
- [x] 업로드 API + 자동 임베딩 파이프라인 (core/)
- [x] 메타데이터·버전 스키마 + pgvector 저장
- [x] 변경 로그(CDC) 기반 재임베딩 동기화
- [x] MCP 검색 서버 + 검색 데모 UI
- [x] 테스트 DB 격리 — 데모 데이터 보호
- [ ] OpenSQL 배포 — 라이선스 발급 대기
- [ ] 권한 반영 검색 — 부서·기밀등급별 결과 차등
- [ ] 감사 로그 — pgaudit 연동

## 팀

| 이름 | 담당 |
|---|---|
| 봉준표 | core/ — 임베딩 파이프라인, DB 스키마, CDC 동기화, MCP 서버 |
| 김태경 | parser/ · docs/ — 문서 파서, 테스트 데이터, 검색 품질 QA, 문서화 |

## 라이선스

[MIT](LICENSE). 사용한 외부 라이브러리와 라이선스는 [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md)에 기록한다.
탑재 AI 모델은 오픈웨이트(가중치 공개·로컬 구동) 모델만 사용한다.
