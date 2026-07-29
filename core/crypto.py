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


def cipher_algo() -> str:
    """DOC_CIPHER_ALGO를 읽어 검증한다. 미설정 시 로컬에서도 되는 aes256."""
    algo = os.environ.get("DOC_CIPHER_ALGO", DEFAULT_ALGO).strip().lower()
    if algo not in ALLOWED_ALGOS:
        raise ValueError(
            f"지원하지 않는 암호 알고리즘: {algo!r} (가능: {sorted(ALLOWED_ALGOS)})"
        )
    return algo


def enc_key() -> str:
    """DOC_ENC_KEY를 읽는다. 키는 절대 로그·예외 메시지에 담지 않는다."""
    key = os.environ.get("DOC_ENC_KEY")
    if not key:
        raise RuntimeError("DOC_ENC_KEY 환경변수가 필요합니다")
    return key


def encrypt_sql(column_placeholder: str = "%s") -> str:
    """평문·키를 바인딩할 암호화 표현식. 파라미터 순서: (평문, 키).

    경고: column_placeholder는 검증 없이 f-string으로 그대로 삽입된다.
    호출부 고정 리터럴("%s" 등)만 전달할 것 — 외부 입력을 절대 넘기지 말 것.
    """
    return f"pgp_sym_encrypt({column_placeholder}, %s, 'cipher-algo={cipher_algo()}')"


def decrypt_sql(column: str) -> str:
    """저장된 암호문 컬럼의 복호화 표현식. 파라미터: (키,).

    경고: column은 검증 없이 f-string으로 그대로 삽입된다.
    호출부 고정 리터럴(예: "dv.full_text")만 전달할 것 — 외부 입력을 절대 넘기지 말 것.
    """
    return f"pgp_sym_decrypt({column}, %s)"
