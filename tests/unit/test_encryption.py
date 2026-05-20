import pytest
from mcpfilter.core.encryption import (
    encrypt_value,
    decrypt_value,
    derive_key,
    hash_api_key,
    generate_api_key,
    constant_time_compare,
)


def test_encrypt_decrypt_roundtrip():
    secret = "test-secret-key"
    plaintext = "my-api-token-123"
    
    encrypted = encrypt_value(plaintext, secret)
    assert encrypted != plaintext
    assert len(encrypted) > len(plaintext)
    
    decrypted = decrypt_value(encrypted, secret)
    assert decrypted == plaintext


def test_encrypt_different_ciphertexts():
    secret = "test-secret-key"
    plaintext = "same-text"
    
    enc1 = encrypt_value(plaintext, secret)
    enc2 = encrypt_value(plaintext, secret)
    
    assert enc1 != enc2


def test_decrypt_wrong_secret_fails():
    secret1 = "secret-one"
    secret2 = "secret-two"
    plaintext = "sensitive-data"
    
    encrypted = encrypt_value(plaintext, secret1)
    
    with pytest.raises(Exception):
        decrypt_value(encrypted, secret2)


def test_derive_key_deterministic():
    secret = "my-secret"
    key1 = derive_key(secret)
    key2 = derive_key(secret)
    assert key1 == key2


def test_derive_key_different_secrets():
    key1 = derive_key("secret1")
    key2 = derive_key("secret2")
    assert key1 != key2


def test_hash_api_key():
    key = "sk-live-abc123"
    hash1 = hash_api_key(key)
    hash2 = hash_api_key(key)
    
    assert hash1 == hash2
    assert len(hash1) == 64


def test_generate_api_key_format_live():
    key = generate_api_key("sk-live")
    assert key.startswith("sk-live-")
    assert len(key) == len("sk-live-") + 64


def test_generate_api_key_format_test():
    key = generate_api_key("sk-test")
    assert key.startswith("sk-test-")
    assert len(key) == len("sk-test-") + 64


def test_generate_api_key_unique():
    key1 = generate_api_key()
    key2 = generate_api_key()
    assert key1 != key2


def test_constant_time_compare_equal():
    assert constant_time_compare("abc123", "abc123") is True


def test_constant_time_compare_not_equal():
    assert constant_time_compare("abc123", "abc124") is False


def test_constant_time_compare_different_lengths():
    assert constant_time_compare("abc", "abcd") is False


def test_constant_time_compare_both_empty():
    assert constant_time_compare("", "") is True