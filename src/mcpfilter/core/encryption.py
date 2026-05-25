import base64
import hashlib
import os

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def derive_key(secret: str, salt: bytes = b"mcpfilter_v1") -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        salt,
        iterations=100_000,
        dklen=32,
    )


def encrypt_value(plaintext: str, secret_key: str) -> str:
    key = derive_key(secret_key)
    iv = os.urandom(12)
    cipher = Cipher(algorithms.AES(key), modes.GCM(iv), backend=default_backend())
    encryptor = cipher.encryptor()
    ciphertext = encryptor.update(plaintext.encode("utf-8")) + encryptor.finalize()
    tag = encryptor.tag
    combined = iv + tag + ciphertext
    return base64.b64encode(combined).decode("utf-8")


def decrypt_value(encrypted: str, secret_key: str) -> str:
    key = derive_key(secret_key)
    combined = base64.b64decode(encrypted)
    iv = combined[:12]
    tag = combined[12:28]
    ciphertext = combined[28:]
    cipher = Cipher(algorithms.AES(key), modes.GCM(iv, tag), backend=default_backend())
    decryptor = cipher.decryptor()
    plaintext = decryptor.update(ciphertext) + decryptor.finalize()
    return plaintext.decode("utf-8")


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def generate_api_key(prefix: str = "sk-live") -> str:
    random_bytes = os.urandom(32)
    hex_chars = random_bytes.hex()
    return f"{prefix}-{hex_chars}"


def constant_time_compare(a: str, b: str) -> bool:
    if len(a) != len(b):
        return False
    result = 0
    for x, y in zip(a.encode("utf-8"), b.encode("utf-8"), strict=False):
        result |= x ^ y
    return result == 0
