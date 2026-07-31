# 외부 라이브러리 목록

새 라이브러리를 추가하면 아래 표에 1줄 기록한다. (대회 규정 제8조⑥: 출처·라이선스 공개 의무)

본 프로젝트 라이선스: **MIT** (루트 `LICENSE`)

## 런타임 의존성

`pyproject.toml`의 `dependencies` 전체. 버전은 `uv.lock` 고정 기준.

| 라이브러리 | 버전 | 라이선스 | 용도 |
|---|---|---|---|
| fastapi | 0.139.0 | MIT | 업로드·검색 HTTP API (core 모듈) |
| uvicorn[standard] | 0.51.0 | BSD-3-Clause | ASGI 서버 (core 모듈) |
| sentence-transformers | 5.6.0 | Apache-2.0 | BGE-M3 임베딩 실행 (core 모듈) |
| psycopg[binary] | 3.3.4 | LGPL-3.0-only | PostgreSQL/OpenSQL 드라이버 (core 모듈) |
| pgvector | 0.5.0 | MIT | 벡터 타입 클라이언트 (core 모듈) |
| mcp | 1.28.1 | MIT | MCP 검색 인터페이스 (core 모듈) |
| pypdf | 6.14.2 | BSD-3-Clause | PDF 텍스트 추출 (parser 모듈) |
| python-docx | 1.2.0 | MIT | DOCX 텍스트 추출 (parser 모듈) |
| olefile | 0.47 | BSD-2-Clause | HWP(OLE 복합 파일) 스트림 읽기 (parser 모듈) |

## 개발 전용 의존성

| 라이브러리 | 버전 | 라이선스 | 용도 |
|---|---|---|---|
| pytest | 9.1.1 | MIT | 테스트 실행 |

## 모델 가중치

라이브러리와 별개로 라이선스가 붙는다. 대회 운영규정 제9조(오픈웨이트 + 로컬 구동)의 적용 대상이다.

| 모델 | 라이선스 | 출처 | 용도 |
|---|---|---|---|
| BAAI/bge-m3 | MIT | [huggingface.co/BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) | 문서·질의 임베딩 (`core/embedding.py` 기본 모델) |

가중치가 공개돼 있고 `sentence-transformers`로 **로컬 구동**한다. 상용 Closed API를 제품 기능으로 호출하지 않는다.

## 라이선스 정합성

본 프로젝트는 **MIT**다. 위 목록 중 **psycopg만 LGPL-3.0**이고 나머지는 전부 허용적(permissive) 라이선스라 MIT와 충돌하지 않는다.

psycopg에 대해:

- 소스를 **개조하지 않고** `import`해서 쓴다. 파이썬 import는 동적 링크에 해당한다.
- LGPL이 요구하는 것은 ① 해당 구성요소가 LGPL임을 **밝히고** ② 사용자가 그 구성요소를 **교체할 수 있게** 두는 것이다. 이 문서가 ①을, 별도 배포 형태 없이 표준 PyPI 의존성으로 두는 것이 ②를 만족한다.
- 따라서 **본 프로젝트 코드는 MIT를 유지**하고, psycopg는 LGPL-3.0으로 남는다. 2차적 저작물 관계가 성립하지 않는다.

## 확인 방법

설치된 패키지 메타데이터에서 직접 확인할 수 있다.

```bash
uv run python -c "import importlib.metadata as m; print(m.metadata('psycopg')['License-Expression'])"
```
