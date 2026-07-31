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
| psycopg[binary] | 3.3.4 | LGPL-3.0-only | PostgreSQL/OpenSQL 드라이버 (core 모듈) — 번들 바이너리는 아래 참조 |
| pgvector | 0.5.0 | MIT | ⚠️ **현재 미사용 — 선언만 유지** (아래 참조) |
| mcp | 1.28.1 | MIT | MCP 검색 인터페이스 (core 모듈) |
| pypdf | 6.14.2 | BSD-3-Clause | PDF 텍스트 추출 (parser 모듈) |
| python-docx | 1.2.0 | MIT | DOCX 텍스트 추출 (parser 모듈) |
| olefile | 0.47 | BSD-2-Clause | HWP(OLE 복합 파일) 스트림 읽기 (parser 모듈) |

## 직접 사용하는 전이 의존성

`pyproject.toml`에 선언돼 있지 않지만 **우리 코드가 직접 `import`** 하는 것. 전이 의존성 전체를 적지는 않되, 직접 호출하는 것은 출처·라이선스 공개 대상으로 본다.

| 라이브러리 | 버전 | 라이선스 | 용도 |
|---|---|---|---|
| torch | 2.13.0 | Apache-2.0 (일부 구성요소 BSD-2/3-Clause·BSL-1.0·MIT 복합) | 임베딩 디바이스 판별 (`core/embedding.py:18` — MPS/CUDA 가용성 확인) |

`sentence-transformers`가 끌어오는 패키지지만 `core/embedding.py`가 직접 `import torch` 한다.
정확한 라이선스 표현식은 아래 명령으로 확인할 수 있다.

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

### psycopg[binary]가 함께 설치하는 바이너리

`[binary]` extra는 `psycopg-binary` 휠을 설치한다. 이 휠은 컴파일된 C 라이브러리를 **함께 배포**한다.

> **번들 구성은 플랫폼별 휠마다 다르다.** 아래는 3.3.4 휠을 직접 열어 확인한 결과다.
> 개수: **Windows 3 · macOS 10 · Linux 15**. 시연 배포 환경(Rocky Linux 9.7)이 가장 많다.

| 범주 | 라이선스 | 포함 플랫폼 |
|---|---|---|
| libpq | PostgreSQL License | 전 플랫폼 |
| OpenSSL 3 (libssl·libcrypto) | Apache-2.0 | 전 플랫폼 |
| OpenLDAP (libldap·liblber) | OpenLDAP Public License | macOS · Linux |
| MIT Kerberos (libkrb5·libgssapi_krb5·libk5crypto·libkrb5support·libcom_err) | MIT | macOS · Linux |
| Cyrus SASL (libsasl2) | BSD 계열(허용적) | Linux |
| PCRE (libpcre) | BSD-3-Clause | Linux |
| SELinux (libselinux) | Public Domain | Linux |
| libxcrypt (libcrypt) | **LGPL-2.1-or-later** | Linux |
| keyutils (libkeyutils) | **LGPL-2.1-or-later** | Linux |

전부 허용적이거나 **LGPL(동적 링크·개조 없음)**이라, 위 psycopg 항에서 설명한 것과 같은 이유로 본 프로젝트의 MIT 배포에 영향이 없다.

> ⚠️ **주의 — 라이선스 출처가 다르다.**
> 휠에 동봉된 라이선스 파일은 `psycopg_binary-3.3.4.dist-info/licenses/LICENSE.txt` **하나뿐**이고, 그 내용은 psycopg 자신의 **LGPL-3.0-only**다.
> 위 표의 번들 라이브러리 라이선스는 **각 upstream 프로젝트 기준**으로 적은 것이며 휠에서 확인한 값이 아니다.
> 제출·심사 시점에는 실제 배포 환경에서 아래 명령으로 목록을 재확인하는 것이 정확하다.

`psycopg-binary` 패키지 **자체의** 라이선스 선언은 `psycopg`와 같은 **LGPL-3.0-only**다. 번들된 libpq의 PostgreSQL License와는 층위가 다르다.
소스 빌드판(`psycopg[c]`·순정 `psycopg`)으로 바꾸면 이 번들은 없어지고 시스템 libpq를 쓴다.

```bash
# Linux / macOS
find .venv/lib/python*/site-packages -path "*psycopg_binary*" \( -name "*.so*" -o -name "*.dylib" \)

# Windows
ls .venv/Lib/site-packages/psycopg_binary.libs/
```

### pgvector 파이썬 패키지가 미사용인 이유

**DB 확장 `pgvector`와 파이썬 패키지 `pgvector`는 별개다.** 이름이 같아 혼동하기 쉽다.

- DB 확장 pgvector: **사용 중.** 스키마의 `vector` 타입과 `<=>` 연산자가 이것이다.
- 파이썬 패키지 pgvector: **미사용.** 저장소 전체에서 `import pgvector`가 0건이다.

임베딩을 `'[1,2,3]'` 문자열로 만들어 `%s::vector`로 캐스팅해 넘기기 때문에(`core/search.py:49,53`, `core/worker.py:87`) 파이썬 어댑터(`register_vector()`)가 필요 없다.

선언만 남아 있는 상태이므로 `pyproject.toml`에서 제거하는 것이 맞다. 제거 시 이 행도 함께 지운다.

## 확인 방법

설치된 패키지 메타데이터에서 직접 확인할 수 있다.

```bash
# 개별 패키지 라이선스
uv run python -c "import importlib.metadata as m; print(m.metadata('psycopg')['License-Expression'])"
# LGPL-3.0-only

# 위 표 전체 재확인
uv run python -c "
import importlib.metadata as m
pkgs = ['fastapi','uvicorn','sentence-transformers','psycopg','pgvector','mcp',
        'pypdf','python-docx','olefile','torch','pytest']
for p in pkgs:
    md = m.metadata(p)
    print(f'{p:24} {m.version(p):10} {md.get(\"License-Expression\") or md.get(\"License\")}')
"

# psycopg[binary]가 번들하는 바이너리
ls .venv/Lib/site-packages/psycopg_binary.libs/    # Windows
ls .venv/lib/*/site-packages/psycopg_binary.libs/  # macOS/Linux
```
