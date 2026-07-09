# OpenSQL 기반 AI 문서 검색·벡터 데이터 플랫폼

> 2026 오픈소스 개발자대회 — 티맥스티베로 지정과제
> 문서를 업로드하면 AI가 자동으로 읽고(임베딩), 바뀌면 알아서 갱신하고(변경 로그 동기화), 어떤 AI든 표준 규격(MCP)으로 검색해 쓸 수 있는 무중단 문서 관리 플랫폼.

## 무엇을 해결하나

기존 AI 검색 시스템은 서버 장애에 취약하고, 문서가 갱신될 때마다 벡터 인덱스를 수동으로 맞춰야 했다.
이 프로젝트는 고가용성 DB(Tmax OpenSQL) 위에서 **업로드부터 검색까지 전 과정을 자동화**한다.

## 아키텍처

```
사용자/AI 클라이언트
      │ 업로드                                  │ 질문 (MCP)
      ▼                                        ▼
┌─ FastAPI ─────┐   ┌─ 임베딩 파이프라인 ─┐   ┌─ MCP 검색 서버 ─┐
│ ① 문서 업로드  │ → │ ② 파싱·청킹·임베딩  │   │ ⑤ 벡터 유사도 검색 │
└───────────────┘   │    (BGE-M3, 로컬)   │   └────────┬────────┘
                    └─────────┬──────────┘            │
                              ▼                        │
                    ┌─ OpenSQL + pgvector ────────────┴──┐
                    │ ③ 벡터 + 메타데이터 + 버전 저장       │
                    │ ④ 변경 로그(WAL/CDC) 기반 자동 재임베딩 │
                    └────────────────────────────────────┘
```

## 기술 스택

| 구성 | 기술 | 비고 |
|---|---|---|
| DB | Tmax OpenSQL (시연) / PostgreSQL 16 + pgvector (로컬 개발) | 고가용성·벡터 검색 |
| 임베딩 모델 | BGE-M3 (오픈웨이트, 로컬 구동) | 대회 규정 제9조 준수 |
| 백엔드 | Python 3.12+ · FastAPI · uv | |
| 문서 파서 | pypdf, python-docx 등 (MIT/BSD 계열) | PDF·DOCX·HWP |
| 검색 인터페이스 | MCP (Model Context Protocol) Python SDK | Claude 등 MCP 클라이언트 연동 |
| 테스트 | pytest | |

## 시작하기

```bash
git clone https://github.com/4thIS/opensource_contest_tmax.git
cd opensource_contest_tmax
uv sync                                # 의존성 설치 (uv 필요: https://docs.astral.sh/uv/)
docker run -d --name opensql-dev \
  -e POSTGRES_PASSWORD=dev -p 5432:5432 pgvector/pgvector:pg16   # 로컬 개발용 DB
uv run pytest                          # 테스트
```

Windows 초기 세팅은 [docs/PROMPTS.md](docs/PROMPTS.md) 하단 참조.

## 디렉토리 구조

```
core/     임베딩 파이프라인 · DB 스키마 · CDC 동기화 · MCP 서버
parser/   문서(PDF/DOCX/HWP) → 텍스트 추출 모듈
docs/     문서: 모듈 계약(INTERFACES) · 프롬프트 가이드(PROMPTS) · 라이선스 목록(THIRD_PARTY)
tests/    pytest 테스트
```

모듈 간 계약은 [docs/INTERFACES.md](docs/INTERFACES.md)에 정의한다.

## 로드맵

- [x] 팀 규칙·모듈 계약·개발 가이드 문서화
- [ ] 문서 파서 (parser/) — PDF → DOCX → HWP 순
- [ ] 업로드 API + 자동 임베딩 파이프라인 (core/)
- [ ] 메타데이터·버전 스키마 + pgvector 저장
- [ ] 변경 로그(CDC) 기반 재임베딩 동기화
- [ ] MCP 검색 서버 + Claude 클라이언트 시연
- [ ] OpenSQL 클러스터 배포 · 장애 복구 시연

## 팀

| 이름 | 담당 |
|---|---|
| 봉준표 | core/ — 임베딩 파이프라인, DB 스키마, CDC 동기화, MCP 서버 |
| 김태경 | parser/ · docs/ — 문서 파서, 테스트 데이터, 검색 품질 QA, 문서화 |

## 라이선스

[MIT](LICENSE). 사용한 외부 라이브러리와 라이선스는 [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md)에 기록한다.
탑재 AI 모델은 오픈웨이트(가중치 공개·로컬 구동) 모델만 사용한다.
