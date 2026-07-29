"""문서 본문 암호화 SQL 조각 생성 (설계: docs/superpowers/specs/2026-07-29-aria-문서암호화-design.md).

암호화는 DB 안에서 일어난다 — 이 모듈은 SQL 표현식 문자열만 만든다(순수 함수).
키는 쿼리 파라미터로만 전달되며 DB에 저장되지 않는다.
"""

import os

# 알고리즘 이름은 값 바인딩이 불가능해 SQL에 문자열로 들어간다.
# 화이트리스트 밖 값을 거부해 인젝션 표면을 없앤다.
#   aes256 : pgcrypto·opencrypto 공통 (로컬 개발 기본값)
#   aria256, seed : opencrypto 전용 — 국산 표준 암호 (OpenSQL 배포)
ALLOWED_ALGOS = frozenset({"aes256", "aria256", "seed"})

DEFAULT_ALGO = "aes256"

# 최소 키 길이. `openssl rand -base64 32`가 44자를 만들어내므로 32를 안전 하한으로 삼는다.
# S2K(아래 _S2K_HARDENING)를 아무리 강화해도 키 자체가 짧으면(예: 1글자) 오프라인
# 사전 대입 공격이 현실적이다 — S2K는 키 스트레칭이지 짧은 키를 안전하게 만들지 않는다.
MIN_KEY_LENGTH = 32

# S2K(문자열→세션키 변환) 강화 옵션. 기본값(SHA-1, 반복 94,208회)은 최신 KDF 기준으로
# 약하다 — DB 유출 시 짧은 키에 대한 오프라인 무차별 대입이 현실적 위협이 된다.
#   s2k-digest-algo=sha256 : 기본 SHA-1보다 강한 해시
#   s2k-count=65011712     : OpenPGP 스펙상 최대 반복 횟수(RFC 4880 3.7.1.3)
# 두 값 모두 고정 리터럴이다 — cipher_algo()와 같은 신뢰 경계: 외부 입력을 절대 섞지 않는다.
# 복호화(decrypt_sql)는 옵션이 필요 없다: S2K 파라미터는 암호문 헤더(패킷)에 실리므로
# 이 옵션 없이 저장된 기존 데이터도 그대로 복호화된다(실측 확인 — 아래 함수 docstring 참고).
_S2K_HARDENING = "s2k-digest-algo=sha256,s2k-count=65011712"


def cipher_algo() -> str:
    """DOC_CIPHER_ALGO를 읽어 검증한다. 미설정 시 로컬에서도 되는 aes256."""
    algo = os.environ.get("DOC_CIPHER_ALGO", DEFAULT_ALGO).strip().lower()
    if algo not in ALLOWED_ALGOS:
        raise ValueError(
            f"지원하지 않는 암호 알고리즘: {algo!r} (가능: {sorted(ALLOWED_ALGOS)})"
        )
    return algo


def enc_key() -> str:
    """DOC_ENC_KEY를 읽는다. 키는 절대 로그·예외 메시지에 담지 않는다.

    최소 길이(MIN_KEY_LENGTH)를 강제한다 — 1글자 키도 통과하던 결함 수정.
    """
    key = os.environ.get("DOC_ENC_KEY")
    if not key:
        raise RuntimeError("DOC_ENC_KEY 환경변수가 필요합니다")
    if len(key) < MIN_KEY_LENGTH:
        raise RuntimeError(
            f"DOC_ENC_KEY가 너무 짧습니다 (최소 {MIN_KEY_LENGTH}자 필요). "
            "강한 키를 생성하려면: `openssl rand -base64 32` 실행 후 "
            "그 출력을 DOC_ENC_KEY로 설정하세요."
        )
    return key


def encrypt_sql(column_placeholder: str = "%s") -> str:
    """평문·키를 바인딩할 암호화 표현식. 파라미터 순서: (평문, 키).

    경고: column_placeholder는 검증 없이 f-string으로 그대로 삽입된다.
    호출부 고정 리터럴("%s" 등)만 전달할 것 — 외부 입력을 절대 넘기지 말 것.
    """
    return (
        f"pgp_sym_encrypt({column_placeholder}, %s, "
        f"'cipher-algo={cipher_algo()},{_S2K_HARDENING}')"
    )


def decrypt_sql(column: str) -> str:
    """저장된 암호문 컬럼의 복호화 표현식. 파라미터: (키,).

    경고: column은 검증 없이 f-string으로 그대로 삽입된다.
    호출부 고정 리터럴(예: "dv.full_text")만 전달할 것 — 외부 입력을 절대 넘기지 말 것.
    """
    return f"pgp_sym_decrypt({column}, %s)"
