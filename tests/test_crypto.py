"""core/crypto.py 단위 테스트 — DB 불필요(순수 함수).

예외: ARIA 왕복 테스트 1건만 opencrypto가 설치된 실제 DB가 필요하다.
그 테스트에만 skip 게이트를 걸어 나머지는 DB 없이 계속 통과한다(파일 성격 유지).
"""

import os

import pytest

from core import crypto


def test_default_algo_is_aes256(monkeypatch):
    """기본값은 로컬 pgcrypto에서도 되는 aes256이다."""
    monkeypatch.delenv("DOC_CIPHER_ALGO", raising=False)
    assert crypto.cipher_algo() == "aes256"


def test_algo_from_env(monkeypatch):
    monkeypatch.setenv("DOC_CIPHER_ALGO", "aria256")
    assert crypto.cipher_algo() == "aria256"


def test_algo_is_case_insensitive(monkeypatch):
    monkeypatch.setenv("DOC_CIPHER_ALGO", "ARIA256")
    assert crypto.cipher_algo() == "aria256"


def test_unknown_algo_rejected(monkeypatch):
    """화이트리스트 밖 값은 SQL에 들어가기 전에 막는다 — 인젝션 표면 제거."""
    monkeypatch.setenv("DOC_CIPHER_ALGO", "aes256'; DROP TABLE documents; --")
    with pytest.raises(ValueError, match="지원하지 않는"):
        crypto.cipher_algo()


def test_enc_key_from_env(monkeypatch):
    # 다른 테스트 파일들과 동일한 더미 키(38자) — enc_key()의 최소 길이(32자)를 통과한다.
    monkeypatch.setenv("DOC_ENC_KEY", "test-only-dummy-key-not-for-production")
    assert crypto.enc_key() == "test-only-dummy-key-not-for-production"


def test_missing_enc_key_raises(monkeypatch):
    monkeypatch.delenv("DOC_ENC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DOC_ENC_KEY"):
        crypto.enc_key()


def test_enc_key_single_char_rejected(monkeypatch):
    """리뷰 지적 1 회귀 테스트 — 1글자 키도 통과하던 결함."""
    monkeypatch.setenv("DOC_ENC_KEY", "x")
    with pytest.raises(RuntimeError, match="너무 짧습니다"):
        crypto.enc_key()


def test_enc_key_too_short_error_does_not_leak_key_value(monkeypatch):
    """예외 메시지는 키 값이 아니라 생성 명령 안내만 담아야 한다."""
    secret_short_key = "do-not-leak-this-value"
    monkeypatch.setenv("DOC_ENC_KEY", secret_short_key)
    with pytest.raises(RuntimeError) as exc_info:
        crypto.enc_key()
    message = str(exc_info.value)
    assert secret_short_key not in message
    assert "openssl rand" in message  # 생성 명령 안내


def test_enc_key_minimum_length_boundary(monkeypatch):
    """openssl rand -base64 32 결과(44자)를 만들 수 있는 하한 32자를 기준으로 삼는다."""
    monkeypatch.setenv("DOC_ENC_KEY", "a" * 32)
    assert crypto.enc_key() == "a" * 32

    monkeypatch.setenv("DOC_ENC_KEY", "a" * 31)
    with pytest.raises(RuntimeError, match="너무 짧습니다"):
        crypto.enc_key()


def test_encrypt_sql_contains_algo_and_placeholders(monkeypatch):
    monkeypatch.setenv("DOC_CIPHER_ALGO", "aria256")
    sql = crypto.encrypt_sql()
    assert "pgp_sym_encrypt" in sql
    assert "cipher-algo=aria256" in sql
    assert sql.count("%s") == 2  # 평문 1개 + 키 1개


def test_decrypt_sql_references_column(monkeypatch):
    sql = crypto.decrypt_sql("dv.full_text")
    assert "pgp_sym_decrypt" in sql
    assert "dv.full_text" in sql
    assert sql.count("%s") == 1  # 키만 바인딩


def test_encrypt_sql_contains_s2k_options(monkeypatch):
    """S2K는 SHA-256을 쓰고 반복 횟수를 명시한다 — 기본 SHA-1을 쓰지 않는다.

    반복 횟수를 최대값(65,011,712)으로 올리지 않는다: 32자 이상 무작위 키를 강제하므로
    무차별 대입 위협이 이미 없는데, 최대값은 복호화를 146배 느리게 만든다
    (실측 2057ms vs 14ms). 검색이 청크를 복호화하므로 그 비용이 응답 시간이 된다.
    """
    monkeypatch.setenv("DOC_CIPHER_ALGO", "aes256")
    sql = crypto.encrypt_sql()
    assert "s2k-digest-algo=sha256" in sql
    assert "s2k-count=65536" in sql
    assert "65011712" not in sql, "최대 반복은 성능 대가가 너무 크다"


# --- ARIA 전용 왕복 테스트 (DB 필요, 이 테스트에만 skip 게이트 적용) ---
#
# 나머지 테스트는 DB 없이 통과해야 하므로(파일 docstring 참고), 게이트를
# _opencrypto_available() 안에 가두고 이 테스트 하나에만 skipif를 건다.


def _opencrypto_available() -> bool:
    """opencrypto 확장이 설치된 DB에 접속 가능한지 확인. 실패하면 조용히 False."""
    try:
        import psycopg
    except ImportError:
        return False

    dsn = os.environ.get(
        "TEST_DATABASE_URL", "postgresql://postgres:dev@localhost:5436/opensql_doc"
    )
    try:
        with psycopg.connect(dsn, connect_timeout=2) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*) FROM pg_extension WHERE extname = 'opencrypto'"
                )
                return cur.fetchone()[0] > 0
    except Exception:
        return False


@pytest.mark.skipif(
    not _opencrypto_available(),
    reason="opencrypto 미설치 — ARIA 전용 테스트, 로컬 순정 PostgreSQL(pgcrypto)에서는 skip",
)
def test_aria256_round_trip_and_cipher_id_byte(monkeypatch):
    """리뷰 지적 2 — ARIA 전용 자동 검증이 하나도 없던 결함.

    cipher-algo=aria256으로 암호화한 한글 문자열이 복호화로 복원되는지,
    그리고 저장된 OpenPGP 패킷이 실제로 ARIA를 쓰는지(AES-256과 다른 cipher-algo
    바이트) 확인한다. 패킷 구조(RFC 4880, Symmetric-Key Encrypted Session Key,
    new-format 헤더): byte0-2 = c3 0d 04(고정), byte3 = cipher-algo id.
    실측(2026-07-30, opencrypto 1.0, VM 테스트 DB): aes256 -> 0x09, aria256 -> 0x0d.
    """
    import psycopg

    monkeypatch.setenv("DOC_CIPHER_ALGO", "aria256")
    monkeypatch.setenv("DOC_ENC_KEY", "test-only-dummy-key-not-for-production")

    dsn = os.environ.get(
        "TEST_DATABASE_URL", "postgresql://postgres:dev@localhost:5436/opensql_doc"
    )
    plaintext = "한글 테스트 문자열 - ARIA 왕복 검증"
    key = crypto.enc_key()

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT {crypto.encrypt_sql()}", (plaintext, key))
            ciphertext = bytes(cur.fetchone()[0])

            # decrypt_sql()의 "column" 인자에 고정 리터럴 "%s"를 넘겨 바인딩 파라미터로
            # 쓴다 — 호출부가 고정 리터럴만 넘기라는 계약(모듈 docstring)을 지킨다.
            cur.execute(f"SELECT {crypto.decrypt_sql('%s')}", (ciphertext, key))
            assert cur.fetchone()[0] == plaintext

    assert ciphertext[:3] == b"\xc3\x0d\x04"
    aes256_cipher_id, aria256_cipher_id = 0x09, 0x0D
    assert ciphertext[3] == aria256_cipher_id
    assert ciphertext[3] != aes256_cipher_id
