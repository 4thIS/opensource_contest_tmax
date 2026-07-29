# ARIA 문서 암호화 + pgaudit 감사 설계

작성: 2026-07-29, 준표·Claude 합의. 실행: 준표 (core/ 소관).

## 배경·목표

2026-07-29 OpenSQL single 모드 설치를 마치고 전체 파이프라인이 OpenSQL 위에서 동작하는 것을
확인했다. 그러나 현재 구현은 **순정 PostgreSQL + pgvector로도 100% 재현 가능**하다 —
"왜 OpenSQL이어야 하는가"에 대한 답이 없다.

패키지 전수 분석에서 티맥스 고유 자산 3개를 후보로 추렸고, 회의를 통해 다음과 같이 정리했다.

| 후보 | 순정 PG 재현 가능성 | 채택 |
|---|---|---|
| **opencrypto ARIA/SEED** | **불가** — pgcrypto엔 ARIA·SEED가 없다 | **채택 (주)** |
| **pgaudit** | 가능 (오픈소스 확장) — 단 OpenSQL은 기본 포함·preload | **채택 (부)** |
| o2 `dbms_assert` | OpenSQL 고유이나 우리 코드는 이미 전 구간 파라미터 바인딩 | **제외** |

`dbms_assert`를 제외한 이유: 실제 방어력을 더하지 못하고 "기능을 썼다"는 전시에 그친다.
심사에서 오히려 억지스럽게 보일 위험이 있다 (YAGNI).

**목표**: 업로드 문서의 본문·청크를 국산 표준 암호 ARIA-256으로 DB 내부에 암호화 저장하고,
DB 변경 이력을 pgaudit으로 감사 기록한다. DB 파일이 통째로 유출돼도 문서 내용을 읽을 수 없는
상태를 실증한다.

## 설계 결정과 근거

### 1. 암호화 대상 — full_text + chunks.content 둘 다

문서 내용이 저장되는 위치는 3곳이며, 처리 방침이 각각 다르다.

| 위치 | 방침 | 근거 |
|---|---|---|
| `document_versions.full_text` | **암호화** | 파서 원문 전체. 워커가 재임베딩 시 1회 복호화 — 비용 무시 가능 |
| `chunks.content` | **암호화** | 청크를 이어 붙이면 사실상 원문이다. 여기를 평문으로 두면 full_text 암호화가 무의미해진다 |
| `chunks.embedding` | **평문 유지** | 암호화하면 유사도 계산이 불가능하다(암호문 간 거리는 무의미). 모든 벡터 DB의 공통 제약 |

#### 한계 명시 (문서화 필수 — 과장하지 않는다)

우리가 주장할 수 있는 것은 **"DB가 유출돼도 문서 *내용*을 읽을 수 없다"**까지다.
**"어떤 문서가 있는지 알 수 없다"는 주장은 성립하지 않는다.** 이 구분을 흐리지 않는다.

암호화되지 않는 것과 그로 인해 새는 정보:

| 평문으로 남는 것 | 유출 시 알 수 있는 것 |
|---|---|
| `chunks.embedding` (1024차원 벡터) | 문서의 의미적 위치. **BGE-M3는 오픈웨이트라** 공격자가 동일 가중치를 그대로 확보할 수 있고, 후보 코퍼스를 임베딩해 최근접 매칭하면 문서 식별이 가능하다 — 폐쇄형 모델일 때보다 위협이 크다 |
| `document_versions.content_hash` | 원본 파일 바이트의 **솔트 없는 SHA-256**. 후보 문서를 가진 공격자가 "이 파일이 이 DB에 있다"를 정확히 확인하는 오라클이 된다 |
| `documents.filename` | 문서 제목이 곧 내용 힌트다 (`2024_임원_급여명단.pdf`) |
| `page_count`, 청크 개수, 타임스탬프 | 문서 규모·갱신 시점 |

`embedding`을 암호화하지 않는 것은 선택이 아니라 제약이다 — 암호문 간 거리는 무의미하므로
유사도 검색 자체가 불가능해진다(모든 벡터 DB의 공통 제약).

`content_hash`와 `filename`은 기술적으로 암호화·해시 솔팅이 가능하지만 이번 범위에서는 하지 않는다:
`content_hash`는 중복 업로드 스킵과 CDC 변경 감지에 쓰이고, `filename`은 검색 결과 표시에 쓰인다.
**실운영이라면 해시에 솔트를 주고 파일명도 암호화하는 것이 맞다** — 로드맵에 남긴다.

### 2. 암호화 함수 — `pgp_sym_encrypt` (저수준 `encrypt()` 아님)

```sql
pgp_sym_encrypt(내용, 키, 'cipher-algo=aria256')   -- 저장
pgp_sym_decrypt(암호문, 키)                         -- 조회
```

저수준 `encrypt(data, key, 'aria-cbc')`를 쓰지 않는 이유:

- `encrypt()`는 IV(초기화 벡터)를 우리가 관리해야 한다. IV 없이 쓰면 **같은 평문이 항상 같은
  암호문**이 되어 "이 두 문서는 내용이 같다"가 노출된다 — 실무에서 결함으로 취급된다.
- 제대로 하려면 `encrypt_iv()` + 문서별 랜덤 IV 컬럼 추가가 필요하고, 직접 조립하는 만큼
  실수 여지가 커진다.
- `pgp_sym_encrypt`는 OpenPGP 표준 포맷으로 salt·IV·무결성 검사를 함수가 처리한다. 같은
  평문도 매번 다른 암호문이 되고, 키가 틀리면 조용히 깨진 값을 주는 대신 **명시적 에러**를 낸다.
- 대가는 암호문이 수십 바이트 커지고 연산이 약간 무거워지는 것뿐 — 문서 크기(수십 KB)에서 체감 불가.

### 3. 키 관리 — 앱 환경변수, DB 무저장

- 키는 `DOC_ENC_KEY` 환경변수로 보관한다. 로컬은 `.env`(이미 `.gitignore` 차단),
  상시 구동은 LaunchAgent plist의 `EnvironmentVariables`.
- **DB 안에는 키를 어디에도 저장하지 않는다.** 이것이 "DB가 통째로 유출돼도 복호화 불가"가
  성립하는 근거다. 키를 DB에 두면 암호화 자체가 무의미해진다.
- 외부 KMS는 실무 정석이나 대회 데모에는 과잉이고 로컬 구동 원칙(운영규정 제9조 취지)과도
  어긋난다. "실운영 시 KMS 권장"을 README 로드맵에만 기록한다.
- **대가: 키 분실 = 데이터 복구 불가.** 백업도 소용없다(암호문만 남는다). 데모 환경이라 재시딩으로
  감수하지만, README·`.env.example`에 이 경고를 반드시 적는다.
- **키 강도 요구**: `enc_key()`가 32자 미만을 거부한다. `pgp_sym_encrypt`는 패스프레이즈를 S2K로
  늘려 쓰므로 실제 방어력이 키 품질에 좌우되기 때문이다. 기본 S2K가 SHA-1 94,208회로 약해
  `s2k-digest-algo=sha256`, `s2k-count=65011712`(최대값)로 강화했다. 키는
  `openssl rand -base64 32`로 생성한다.

**검색 성능 참고 (실측)**: 복호화 표현식이 조인·정렬 위에 있어 어느 행이 복호화될지는 플래너가
정한다. 청크 500건에서는 Seq Scan+Sort로 **전부** 복호화(121ms), 2000건 이상에서는 HNSW 인덱스
스캔으로 상위만 복호화(3.3ms). 즉 "상위 top_k만 복호화"는 데이터가 충분히 쌓인 뒤에 성립한다.
보안 영향은 없고(같은 프로세스·같은 키) 실사용 규모에서는 무해하다.

#### 키 유출 방지 통제사항 (필수 — pgaudit과의 충돌 지점)

키는 SQL 파라미터로 DB에 전달되므로, 쿼리를 기록하는 기능을 잘못 켜면 **로그에 키가 평문으로
남는다.** 아래는 선택이 아니라 준수 항목이다.

| 위험 지점 | 통제 | 상태 |
|---|---|---|
| pgaudit `pgaudit.log_parameter` | **off 유지** (기본값 off — 켜지 않는다) | 기본값 준수 |
| `log_statement = all` 류 | 켜지 않는다 | 로컬 확인됨(`none`) |
| `pg_stat_statements` | 쿼리 정규화로 파라미터 값 미저장 | 안전 확인됨 |
| **`auto_explain`** | **켜지 않는다.** 켜면 플랜 텍스트에 키가 평문으로 서버 로그에 남는다 — 실측: `Output: ..., (pgp_sym_decrypt(c.content, 'key-A'::text)), ...` | OpenSQL VM preload 목록 확인 필요 |

일반 statement 로그는 psycopg3의 서버사이드 바인딩 덕에 `$1`로 남아 안전함을 실측 확인했다.
위험한 것은 **플랜 텍스트를 남기는 경로**(`auto_explain`, 수동 `EXPLAIN VERBOSE` 출력 공유)다.

### 4. 알고리즘 전환 — `DOC_CIPHER_ALGO` 환경변수

opencrypto는 OpenSQL에만 있다. 로컬 개발·CI는 순정 PostgreSQL 16(Docker 5436)이고 태경
머신도 마찬가지라, `aria256`을 코드에 고정하면 로컬 테스트가 전부 깨진다 —
"테스트 없는 기능 추가 금지" 규칙과 충돌한다.

opencrypto는 pgcrypto의 포크로 **함수 이름·시그니처가 100% 동일**하고 차이는 지원 알고리즘
목록뿐이다(`aes256`은 양쪽, `aria256`은 opencrypto만). 이를 이용한다.

| 환경 | 확장 | `DOC_CIPHER_ALGO` |
|---|---|---|
| 로컬 개발·CI (PG16 Docker) | pgcrypto | `aes256` (기본값) |
| OpenSQL VM (시연·검증) | opencrypto | `aria256` |

VM 가용성 확인 완료(2026-07-29): `pg_available_extensions`에 `opencrypto 1.0`,
`pgcrypto 1.3` 양쪽 존재. 즉 VM에서는 두 경로 모두 테스트 가능하다.

`schema.sql`의 `CREATE EXTENSION`도 조건 분기한다 — opencrypto가 있으면 그것, 없으면 pgcrypto.

**예상 반론과 대응**: "로컬에선 AES를 쓰지 않느냐"에 대해서는, VM에서 `aria256`으로 **동일
테스트 스위트를 통과시킨 기록**을 증빙으로 제시한다 (완료 조건 2번).

이 결정은 회의에서 "opencrypto 전용 고정"과 비교 검토한 결과다. 전용 고정은 시연·검증 환경이
일치하는 장점이 있으나 ① 로컬 암호화 테스트 불가 ② 개발 루프의 VM 종속 ③ 태경 머신에서 상시
skip 이라는 비용이 있어, 환경변수 전환을 택했다.

### 5. pgaudit 기록 범위 — `WRITE, DDL, ROLE` (선별)

`ALL`이나 `READ` 포함을 택하지 않은 이유: 워커가 3초마다 도는 폴링 SELECT까지 전부 기록되어
**의미 있는 이벤트가 폴링 노이즈에 파묻힌다.** 시연에서 로그 화면을 보여줄 때 치명적이다.

검색 감사가 빠지는 공백은 애플리케이션 레벨이 이미 담당한다 — **2층 감사 구조**로 설명한다.

| 층 | 담당 | 기록 대상 |
|---|---|---|
| DB 레벨 | pgaudit | 문서 INSERT/UPDATE/DELETE, 스키마 변경, 권한 변경 |
| 애플리케이션 레벨 | CDC `change_log` → `/changelog` API | 파이프라인 이벤트(임베딩 처리 상태) |

## 데이터 모델 변경

| 대상 | 현재 | 변경 후 |
|---|---|---|
| `document_versions.full_text` | `TEXT` 평문 | `BYTEA` 암호문 |
| `chunks.content` | `TEXT` 평문 | `BYTEA` 암호문 |
| `chunks.embedding` | `VECTOR(1024)` | 변경 없음 |
| CDC 트리거 `log_version_change()` | `content_hash` 또는 `full_text` 변경 시 기록 | **`content_hash` 비교만** |

트리거 단순화 근거: `pgp_sym_encrypt`는 같은 평문도 매번 다른 암호문을 내므로 `full_text`
비교가 항상 참이 되어 무의미해진다. 내용 변경 감지는 어차피 `content_hash`(평문 SHA-256)가
담당하고 있어 기능 손실이 없다.

기존 데모 데이터는 재시딩한다 (문서 1건·2버전뿐이라 부담 없음).

## 작업 분할

"한 번에 3개 이하 파일 수정" 규칙에 따라 3개 PR로 나눈다.

### PR 1 — 저장 경로 암호화
- `core/schema.sql` — 컬럼 `TEXT`→`BYTEA`, 확장 조건 생성, 트리거 단순화
- `core/api.py` — 업로드 시 `pgp_sym_encrypt`로 저장
- `tests/test_api.py` — 암호화 저장 검증 보강

⚠️ 이 시점에서 워커·검색은 평문을 기대하므로 **파이프라인이 깨진 상태**가 된다.
PR 1·2는 연달아 머지해야 하며, 이 사실을 PR 본문에 명시한다.

### PR 2 — 워커 복호화·재암호화
- `core/worker.py` — `full_text` 복호화 → 임베딩 → 청크 암호화 저장
- `tests/test_worker.py` — 왕복 검증 보강

### PR 3 — 검색 복호화
- `core/search.py` — 검색 결과 복호화 반환
- `tests/test_search.py` — 복호화 반환 검증 보강

### pgaudit 적용 (PR 아님 — VM 설정 작업)
`patronictl edit-config`로 GUC를 적용한다. `postgresql.conf`를 직접 수정하지 않는다 —
Patroni가 관리하는 파일이고, `shared_preload_libraries`를 잘못 덮으면 라이선스 검증
(`opensql_license`)까지 깨져 DB가 기동하지 않는다.

```
pgaudit.log = 'write, ddl, role'
pgaudit.log_parameter = off      # 키 유출 방지 — 절대 켜지 않는다
pgaudit.log_catalog = off        # 노이즈 감소
```

`pgaudit`은 이미 preload 목록에 포함되어 있어 확장 추가 작업은 불필요하다.

#### 적용 결과 (2026-07-30 실측)

```bash
patronictl -c /home/opensql/etc/patroni/patroni.yml edit-config --force \
  -p 'pgaudit.log=write, ddl, role' -p 'pgaudit.log_catalog=off' -p 'pgaudit.log_parameter=off'
```

`postgresql.conf`를 직접 고치지 않았고 `shared_preload_libraries`도 건드리지 않았다. 적용 후
Patroni 클러스터는 정상(`Leader / running`).

**키 유출 통제가 실제로 작동함을 실증했다.** 문서 업로드 시 감사로그에 남는 것:

```
AUDIT: SESSION,20,1,WRITE,INSERT,,,"INSERT INTO chunks (...)
  VALUES ($1, $2, pgp_sym_encrypt($3, $4, 'cipher-algo=aria256'), $5::vector)",<not logged>
```

키는 `$4` 플레이스홀더로만 남고 파라미터는 `<not logged>`다 — 로그 전체를 키 문자열로 검색해
**0건**을 확인했다.

반대로 `pgaudit.log_parameter=on`이면 **키가 평문으로 로그에 남는다**(세션 한정으로 검증 후 즉시
원복). 이 설정을 켜지 말아야 하는 이유가 추측이 아니라 실측으로 확인된 셈이다.

> **운영 주의**: 이 검증을 재현할 때는 반드시 **버리는 키**를 쓸 것. 2026-07-30 검증에서 실제
> 운영 키를 사용해 로그에 노출시키는 실수가 있었고, 로그 스크럽 + 키 교체 + 데모 DB 재시딩으로
> 수습했다. 노출된 키는 폐기가 원칙이다.

`auto_explain`은 OpenSQL VM의 `shared_preload_libraries`에 **없음**을 확인했다(위 통제 표의
미확인 항목 해소). 다만 나중에 누가 추가하면 플랜 텍스트로 키가 샐 수 있으므로 표의 경고는 유지한다.

## 인터페이스 영향

`docs/INTERFACES.md`가 정의하는 계약은 **parser → core 경계**(`parse(file_path) -> ParsedDoc`)
이며, 이번 변경은 core 내부에 한정되므로 **해당 문서 수정이 불필요하다.**

core 내부에서도 외부 관찰 가능한 형태는 유지된다: `search_chunks()`는 계속 `content`를
`str`로 반환한다(복호화가 함수 내부에서 일어남). 즉 REST `/search`·MCP `search_documents`의
응답 스키마가 바뀌지 않아 **클라이언트 영향이 없다.**

`core/SCHEMA.md`·`core/EMBEDDING.md`는 컬럼 타입과 처리 흐름이 바뀌므로 갱신 대상이다
(각 PR에 해당 문서 갱신을 포함시키되, 3파일 상한에 걸리면 마지막에 문서 전용 커밋으로 분리).

## 테스트 전략

- 기존 테스트는 `aes256`/pgcrypto 경로로 **전부 통과 유지** (로컬·CI 게이트 보존)
- 신규 케이스:
  1. **왕복 검증** — 저장한 평문과 복호화 결과가 일치
  2. **평문 부재 검증** — `full_text`·`chunks.content` 컬럼의 원시 바이트에서 원문 문자열이
     검색되지 않음 (암호화가 실제로 일어났다는 직접 증거)
  3. **잘못된 키** — 복호화 시 명시적 에러 발생
- opencrypto 미설치 환경에서는 ARIA 전용 케이스를 skip 처리한다 (기존 DB·코퍼스 게이트와 동일 관례)

## 완료 조건

1. `uv run pytest` 통과 — 로컬(`aes256`/pgcrypto)
2. VM에서 `DOC_CIPHER_ALGO=aria256`로 **동일 스위트 통과** — "로컬은 AES" 반론에 대한 증빙
3. VM 데모 DB 재시딩 후 업로드 → 임베딩 → 검색 종단 동작 (ARIA 경로)
4. **DB 덤프에서 문서 원문 문자열 검색 실패** — 암호화의 직접 증거
5. pgaudit 로그에 업로드 INSERT가 기록되고, **로그 어디에도 암호화 키가 없음** 확인

## 회의 기록 (2026-07-29)

합의 순서: ① 기능 범위 A+B(ARIA+pgaudit), C 제외 → ② 암호화 대상 full_text+content 둘 다,
embedding 한계 명시 → ③ `pgp_sym_encrypt` 방식 → ④ 키는 앱 환경변수 + 통제사항 명문화 →
⑤ `DOC_CIPHER_ALGO` 환경변수 전환 → ⑥ pgaudit 선별 기록 → ⑦ 3PR 분할(전 PR 3파일 이하).
