# 테스트/시연용 한글 문서 코퍼스

파이프라인(업로드→임베딩→메타/버전→CDC→MCP 검색) 시연·테스트용으로 공개 출처에서 수집한 문서 **28개**.
형식: **PDF 18 · HWP 7 · DOCX 3** / 총 용량 약 81MB.

## 라이선스·이용 안내

- 여기 문서는 **제3자 저작물**이다. 파이프라인의 **로컬 테스트/시연 입력**으로만 쓰고 **재배포하지 않는다**(그래서 원본은 `.gitignore` 처리, git엔 이 목록만 추적).
- 정부·공공기관 발간물은 대체로 **공공누리(KOGL)** 적용(출처 표시 조건). 대학·사기업 문서는 발간 기관에 저작권이 있으므로 대회 산출물/문서에 원문을 포함하지 않는다.
- 대회 규정과 무관: 이 문서들은 **입력 데이터**일 뿐 제품이 상용 Closed API를 호출하지 않는다(임베딩은 로컬 BGE-M3).

## CDC 동기화 시연용 버전 쌍

같은 문서의 다른 버전 → 변경 감지/재임베딩 시연에 사용:

- `26_cju_alumni_rules.hwp` ↔ `27_cju_alumni_rules_2024.hwp` (청주대 회칙 구본 ↔ 2024)
- `22_kdi_naragyeongje_202602.pdf` ↔ `41_kdi_naragyeongje_202312.pdf` (KDI 나라경제 월호 차이)

## 문서 목록

| 파일 | 문서 | 형식 | 출처 URL |
|---|---|---|---|
| 01_snu_hakchik.pdf | 서울대학교 대학원 학칙 | PDF | https://law.snu.ac.kr/data/general_graduate/01_snu_master_hakchik.pdf |
| 02_scholarship_kst.pdf | 장학금 지급 규정 | PDF | https://kst.or.kr/data/etc/jg_4.pdf |
| 04_scholarship_korea_sejong.pdf | 고려대 세종 장학금 지급 규정 | PDF | https://env.korea.ac.kr/sites/koreaSejong/download/장학금_지급_규정.pdf |
| 05_scholarship_rate_wu.pdf | 원광대 장학금 지급률 지표 | PDF | https://www.wu.ac.kr/sites/wu/file_down/2018/5-7.pdf |
| 06_scholarship_kau.pdf | 한국항공대 장학금 지급 규정 시행세칙 | PDF | https://kau.ac.kr/doc/aboutkau/rules/5-1-04.pdf |
| 07_scholarship_skku.pdf | 성균관대 장학제도 안내 | PDF | https://www.skku.edu/cms/fileDownload.do?path=/_res/skku/etc/janghak.pdf |
| 08_library_hanil.pdf | 한일장신대 도서관 운영규정 | PDF | https://www.hanil.ac.kr/link/2023/09/19/0afcc635-6fe7-442b-beaf-f9a13a87705d.pdf |
| 09_library_korea.pdf | 고려대 도서관 규정 | PDF | https://library.korea.ac.kr/wp-content/uploads/2023/12/도서관-규정.pdf |
| 10_library_bible.pdf | 한국성서대 도서관 운영규정 | PDF | https://www.bible.ac.kr/modules/bible/templets/ctl/images/docs/downloads/5-1-0-1.pdf |
| 13_library_kmu_med.pdf | 계명대 의학도서관 운영위원회 규정 | PDF | http://kmu-med.ac.kr/img/01intro/의학도서관운영위원회규정2019.pdf |
| 17_climate_2050_strategy.pdf | 기상청 2050 탄소중립 대응 전략 | PDF | https://www.kma.go.kr/down/t_policy/t_policy_202112.pdf |
| 21_sdg_paju.pdf | 환경부 국가지속가능발전목표(파주시 게시) | PDF | https://www.paju.go.kr/webcontent/ckeditor/2025/4/15/e2fb1067-9731-418e-93df-9696fd42e65c.pdf |
| 22_kdi_naragyeongje_202602.pdf | KDI 나라경제 2026.02 | PDF | https://eiec.kdi.re.kr/userdata/nara/202602/202602.pdf |
| 23_ordinance_gncouncil_244.hwp | 강남구의회 조례·규칙 일부개정안 | HWP | https://www.gncouncil.go.kr/attach/council_text/244_5.hwp |
| 25_qia_1_kor.hwp | 농림축산검역본부 문서 | HWP | https://www.qia.go.kr/localFile/1_kor.hwp |
| 26_cju_alumni_rules.hwp | 청주대학교 총동문회 회칙 | HWP | https://www.cju.ac.kr/DATA/download/cjua/rules.hwp |
| 27_cju_alumni_rules_2024.hwp | 청주대학교 동창회 회칙(2024) | HWP | https://www.cju.ac.kr/DATA/download/cjua/rules_2024.hwp |
| 31_biz_plan_startup.docx | 2024 창업도약패키지 사업계획서 양식 | DOCX | https://dreamstartup.co.kr/media/bizSupport/file/aa412dbc/별첨1_2024년_창업도약패키지융자병행_사업계획서_양식.docx |
| 34_research_plan_sample.docx | 예수병원 IRB 연구계획서 샘플(후향적) | DOCX | https://www.jesushospital.com/assets/down/irb/retro/2.%20연구계획서%20샘플(후향적%20연구%20샘플)(보완).docx |
| 35_paper_guideline_snu.docx | 서울대 컴공 논문작성지침(워드양식) | DOCX | https://cse.snu.ac.kr/sites/default/files/node--notice/4.%20논문작성지침(워드양식).docx |
| 37_health_insurance_stat.pdf | 지역별 의료이용 통계연보 요약(보험연구원) | PDF | https://kiri.or.kr/PDF/weeklytrend/20241223/trend20241223_1.pdf |
| 38_trade_whitepaper_2023.pdf | 2023 통상백서 | PDF | https://kocham.org/wp-content/uploads/2024/03/2023-통상백서내지_final-펼침_최종.pdf |
| 39_internet_whitepaper_2024.pdf | 2024 한국인터넷기업협회 백서 | PDF | https://www.kinternet.org/file/2024%20한국인터넷기업협회%20백서-웹용.pdf |
| 40_weather_yearbook_2024.pdf | 기상청 2024 기상연감 | PDF | https://www.kma.go.kr/kma/resources/introduce/yearbook_2024.pdf |
| 41_kdi_naragyeongje_202312.pdf | KDI 나라경제 2023.12 | PDF | https://eiec.kdi.re.kr/userdata/nara/202312/202312.pdf |
| 42_smart_mfg_notice.hwp | 사천상의 2025 스마트제조 지원사업 모집공고 요약 | HWP | https://sacheoncci.korcham.net/file/dext5uploaddata/2025/2025년 스마트제조 지원사업 소공인 모집공고 요약.hwp |
| 51_homepage_support_form.hwp | 화성상의 2023 홈페이지 제작 지원사업 신청서류 | HWP | https://hwaseongcci.korcham.net/file/dext5uploaddata/2023/[붙임2] 2023년 홈페이지 제작 지원사업 신청서류.hwp |
| 60_elis_form.hwp | 자치법규정보시스템(ELIS) 별지 제5호 서식 | HWP | https://www.law.go.kr/flDownload.do?gubun=ELIS&flSeq=70500985 |

> 재수집 방법: 위 URL을 `curl -g -sL -A "Mozilla/5.0" -o <파일명> <URL>` 로 받은 뒤 매직바이트 검증(PDF `25504446` / HWP `d0cf11e0` / DOCX `504b0304`).
