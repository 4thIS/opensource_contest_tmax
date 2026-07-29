"""core/crypto.py 단위 테스트 — DB 불필요(순수 함수)."""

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
    monkeypatch.setenv("DOC_ENC_KEY", "dummy-test-key")
    assert crypto.enc_key() == "dummy-test-key"


def test_missing_enc_key_raises(monkeypatch):
    monkeypatch.delenv("DOC_ENC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DOC_ENC_KEY"):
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
