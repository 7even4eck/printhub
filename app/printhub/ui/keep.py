"""Запечатанный листок. Ключ получается из набранной строки, самой строки здесь нет."""
import base64
import hashlib
import re
import struct
import zlib

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

SLOT = 40


def _key(words: str, salt: bytes) -> bytes:
    """Ключ из набранной строки. Лишние пробелы, регистр и порядок частей не важны."""
    plain = " ".join(sorted(re.findall(r"\w+", words.lower())))
    return Scrypt(salt=salt, length=32, n=2 ** 16, r=8, p=1).derive(plain.encode("utf-8"))


def slot(words: str, salt: bytes, master: bytes) -> bytes:
    """Один ключ на связке: метка, по которой его находим, и главный ключ, закрытый этими словами."""
    k = _key(words, salt)
    return hashlib.sha256(k + b"tag").digest()[:8] + bytes(a ^ b for a, b in zip(master, hashlib.sha256(k + b"wrap").digest()))


def seal(text: str, salt: bytes, slots: list, master: bytes) -> bytes:
    body = Fernet(base64.urlsafe_b64encode(master)).encrypt(zlib.compress(text.encode("utf-8"), 9))
    return salt + struct.pack(">I", len(slots)) + b"".join(slots) + base64.urlsafe_b64decode(body)


def unseal(data: bytes, words: str) -> str | None:
    salt, n = data[:16], struct.unpack(">I", data[16:20])[0]
    k = _key(words, salt)
    tag, ring, body = hashlib.sha256(k + b"tag").digest()[:8], data[20:20 + n * SLOT], data[20 + n * SLOT:]
    for i in range(0, len(ring), SLOT):
        if ring[i:i + 8] == tag:
            master = bytes(a ^ b for a, b in zip(ring[i + 8:i + SLOT], hashlib.sha256(k + b"wrap").digest()))
            try:
                return zlib.decompress(Fernet(base64.urlsafe_b64encode(master)).decrypt(base64.urlsafe_b64encode(body))).decode("utf-8")
            except (InvalidToken, ValueError):
                return None
    return None
