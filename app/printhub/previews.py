"""Картинка модели для файла на принтере.

Слайсер сам кладёт её в G-code (обычно в начало, Cura — в конец). Откуда берём:
  Creality — читаем с принтера только начало и хвост файла, целиком не качаем;
  Anycubic — принтер отдаёт картинку по запросу file/fileDetails;
  файл, который загрузили через PrintHub, — прямо с компьютера, принтер не спрашиваем.
Готовые картинки лежат в папке данных, второй раз за ними на принтер не ходим.
"""
import base64
import binascii
import hashlib
import logging
import os
import re
import zipfile

from .paths import data_dir

log = logging.getLogger("printhub.previews")
HEAD, TAIL = 1_500_000, 700_000         # сколько байт файла смотреть
KEEP = 200                              # сколько картинок хранить
LIMIT = 4_000_000                       # картинка больше этого — точно не картинка

_BLOCK = re.compile(rb";[ \t]*(?:thumbnail|thumbnail_JPG|png|jpg)[ \t]+begin[ \t]+(\d+)[ \t]*[xX*][ \t]*(\d+)[^\n]*\n(.*?);[ \t]*\w+[ \t]+end", re.S)
_CODE = re.compile(rb"\n[GMT]\d")       # началась печать: дальше картинок нет, они будут только в хвосте


def is_picture(b) -> bool:
    return bool(b) and len(b) < LIMIT and (b[:8] == b"\x89PNG\r\n\x1a\n" or b[:3] == b"\xff\xd8\xff")


def from_base64(text) -> bytes | None:
    """Картинка из ответа принтера; None, если там пусто или не картинка."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        b = base64.b64decode(text.split(",", 1)[-1] if text.startswith("data:") else text)
    except (binascii.Error, ValueError):
        return None
    return b if is_picture(b) else None


def find(data: bytes) -> bytes | None:
    """Самая крупная картинка из куска G-code."""
    best = None
    for w, h, body in _BLOCK.findall(data):
        try:
            b = base64.b64decode(re.sub(rb"[;\s]", b"", body))
        except (binascii.Error, ValueError):
            continue
        if is_picture(b) and (best is None or int(w) * int(h) > best[0]):
            best = (int(w) * int(h), b)
    return best[1] if best else None


def enough(data: bytes) -> bool:
    """Начало файла прочитано: пошли команды печати."""
    return bool(_CODE.search(data))


def from_file(path) -> bytes | None:
    """Картинка из файла на компьютере (G-code или 3mf). Не вышло — None: загрузке это не мешает."""
    try:
        return _from_file(path)
    except Exception as e:
        log.warning("Картинка из файла не прочитана: %s: %s", type(e).__name__, e)
        return None


def _from_file(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for n in sorted(z.namelist()):
                if re.fullmatch(r"Metadata/plate_\d+\.png", n) and z.getinfo(n).file_size < LIMIT:
                    b = z.read(n)
                    return b if is_picture(b) else None
        return None
    with open(path, "rb") as f:
        pic = find(f.read(HEAD))
        if not pic:
            f.seek(max(0, os.path.getsize(path) - TAIL))
            pic = find(f.read())
        return pic


# ---------- хранилище ----------
def _path(host: str, name: str, size: int):
    """Размер в ключе: файл с тем же именем, но другой, получит свою картинку."""
    return data_dir() / "previews" / (hashlib.sha1(f"{host}|{name}|{size}".encode()).hexdigest() + ".img")


def load(host, name, size) -> bytes | None:
    try:
        b = _path(host, name, size).read_bytes()
        return b if is_picture(b) else None
    except OSError:
        return None


def save(host, name, size, picture: bytes):
    try:
        p = _path(host, name, size)
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(picture)
        old = sorted(p.parent.glob("*.img"), key=lambda f: f.stat().st_mtime, reverse=True)[KEEP:]
        for f in old:
            f.unlink(missing_ok=True)
    except OSError as e:
        log.warning("Картинка не сохранена: %s", e)
