# HWP 파서 설계 (이슈 #13)

작성: 2026-07-16, 준표. 실행: 태경 (plan: `../plans/2026-07-16-파서-hwp.md`).

## 배경·목표

PR #11로 DOCX가 끝났다. 합의한 순서(PDF → DOCX → HWP)의 마지막 단계로,
`parse()`가 `.hwp`를 처리하게 한다. 코퍼스 HWP 7개:
`23_ordinance_gncouncil_244`, `25_qia_1_kor`, `26_cju_alumni_rules`,
`27_cju_alumni_rules_2024`, `42_smart_mfg_notice`, `51_homepage_support_form`,
`60_elis_form`.

`26↔27`(청주대 회칙 구본↔2024)은 **CDC 시연(PR #12)의 실문서 쌍**이다 —
이 파서가 합류하는 즉시 시연을 합성 txt에서 실제 HWP로 교체할 수 있다.

## 설계 결정과 근거

1. **라이브러리 = olefile (BSD-2-Clause) + 자체 레코드 파싱** —
   parser/CLAUDE.md 승인 목록에 이미 있음. 대안인 pyhwp는 AGPL-3.0이라
   MIT 저장소에 강한 카피레프트 의존성이 생겨 배제. hwpapi류는 Windows 전용이라 배제.
2. **HWP 5.x 구조**: OLE 복합 파일. `FileHeader` 스트림 오프셋 36의 플래그
   (bit0=압축, bit1=암호화, bit2=배포용) → `BodyText/Section{n}` 스트림을
   raw zlib(-15)로 해제 → 4바이트 레코드 헤더(tag 10bit / level 10bit / size 12bit,
   size=0xFFF이면 뒤 4바이트가 확장 크기) → `HWPTAG_PARA_TEXT`(=67) 레코드의
   UTF-16LE가 본문이다.
3. **표 텍스트는 별도 처리 불필요** — DOCX와 달리 셀 문단도 같은 스트림의
   PARA_TEXT 레코드로 나온다. 표 중심 문서(51 신청서)로 확인함.
4. **컨트롤 문자 처리**: wchar 8칸짜리 인라인·확장 컨트롤 집합
   {1..8, 11, 12, 14..18, 21..23}은 8칸 스킵, 9→탭, 10·13→개행, 나머지 <32 무시.
5. **암호화(bit1)·배포용(bit2) 문서는 error 반환** — 복호화·우회를 시도하지 않는다.
6. **압축 해제 상한 50MB** — 압축폭탄 방어. parser/CLAUDE.md의 파일 50MB 상한과 일치.
7. **page_count = 0** — HWP도 페이지 수는 렌더링 시점 결정. INTERFACES.md: "알 수 없으면 0".
8. **결정적 테스트**: 합성 HWP를 만들 MIT 라이브러리가 없으므로
   ① `_decode_hwp_para_text` 유닛 테스트(수제 UTF-16LE 페이로드),
   ② 비-OLE 가짜 `.hwp` → error 계약 테스트로 대체.
   코퍼스 테스트는 기존 skipif/RUN_CORPUS_TESTS 게이트 패턴.
9. **사전 검증 완료 (2026-07-16, 준표)**: plan의 코드 그대로 코퍼스 7건 전원
   추출 성공(본문 텍스트 확인, 26·27은 회칙 조문 포함). 따라서 스윕 기준은
   DOCX와 같은 **엄격 기준 — 7건 전부 성공**.

## 완료 기준

1. 코퍼스 HWP 7개 모두 `parse()` 성공 — `error=None`이고 `text` 비어있지 않음.
2. `uv run pytest tests/test_parser.py -v` 통과 (코퍼스 없는 머신에서는 skip 허용).
3. `docs/THIRD_PARTY.md`에 olefile 1줄 추가, `uv.lock` 커밋 포함.
4. 브랜치 `tk/파서-hwp` → PR, 본문에 `Closes #13`.

## 제약 (보안)

- 문서 안의 매크로·OLE 개체·외부 링크는 실행·추적하지 않는다 — 텍스트만 추출.
- 암호화·배포용 문서의 복호화를 시도하지 않는다.
- error 메시지에 문서 본문 내용을 넣지 않는다 (파일명·실패 사유만).
- 테스트에서 코퍼스 문서의 실제 내용(이름·연락처 등)을 단언하지 않는다.
