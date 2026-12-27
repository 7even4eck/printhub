"""Запечатанный листок: открывается только своими словами. Ключ получается из слов, а самих слов здесь нет."""
import asyncio
import base64
import hashlib
import logging
import re
import struct
import time
import zlib

import flet as ft
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

log = logging.getLogger("printhub.ui")
SMALL = {"ну", "же", "ка", "а", "и", "уже", "мой", "эй", "нам", "все", "что", "ж", "так", "вот", "пожалуйста"}       # словечки, которые ничего не меняют
SLOT, TAPS = 40, 11


def _key(words: str, salt: bytes) -> bytes:
    """Ключ из слов. Регистр, знаки, порядок слов и мелкие словечки не важны."""
    found = re.findall(r"\w+", words.lower().replace("ё", "е"))
    plain = " ".join(sorted(w for w in found if w not in SMALL))
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(plain.encode("utf-8"))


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


class Keep:
    def __init__(self, app):
        self.app, self.page = app, app.page
        self.taps, self.last = 0, 0.0

    def tap(self, _=None):
        """Нажатия считаются подряд: замешкался на три секунды — сначала."""
        now = time.time()
        self.taps = self.taps + 1 if now - self.last < 3 else 1
        self.last = now
        if self.taps >= TAPS:
            self.taps = 0
            self.open()

    def open(self):
        app, p = self.app, self.app.pal
        found, busy = {"text": ""}, {"on": False}
        note = ft.Text("", size=14, color=p["muted"])
        field = ft.TextField(hint_text="Слова", autofocus=True, width=400, border_radius=min(12, p["radius"]), on_submit=lambda e: self.page.run_task(answer))
        ok = ft.FilledButton("Открыть", on_click=lambda e: self.page.run_task(answer))
        ready = ft.Row([ft.OutlinedButton("Скопировать ещё раз", icon=ft.Icons.CONTENT_COPY_ROUNDED, on_click=lambda e: self.page.run_task(copy)),
                        ft.FilledButton("Сохранить файлом", icon=ft.Icons.SAVE_ALT, on_click=lambda e: self.page.run_task(save))], wrap=True, spacing=8, visible=False)

        async def copy():
            try:
                await app.clipboard.set(found["text"])
                note.value = "Скопировано. Вставь в новый чат, и продолжим с того же места."
            except Exception as e:
                log.warning("Буфер обмена недоступен: %s", e)
                note.value = "Буфер обмена занят. Сохрани файлом."
            self.page.update()

        async def save():
            path = await app.file_picker.save_file(dialog_title="Куда сохранить", file_name="PrintHub_rezerv.txt", allowed_extensions=["txt"])
            if not path:
                return
            path += "" if path.lower().endswith(".txt") else ".txt"
            try:
                with open(path, "w", encoding="utf-8-sig") as f:
                    f.write(found["text"])
                note.value = f"Сохранено: {path}"
            except OSError as e:
                note.value = f"Не удалось сохранить: {e}"
            self.page.update()

        async def answer():
            words = (field.value or "").strip()
            if not words or busy["on"]:
                return
            busy["on"], field.value, note.value = True, "", "Смотрю…"
            self.page.update()
            try:
                from .keep_data import DATA
                text = await asyncio.to_thread(unseal, base64.b85decode(DATA), words)
            except Exception as e:                                                # сами слова в лог не пишем
                log.warning("Листок не открылся: %s", type(e).__name__)
                text = None
            busy["on"] = False
            if not text:
                note.value = "Нет, не те слова."
                self.page.update()
                return
            found["text"], ready.visible, field.visible, ok.visible = text, True, False, False
            await copy()
        self.page.show_dialog(app._dialog("Скажи нужные слова", ft.Column([field, note, ready], tight=True, spacing=12, width=400),
                                          [ft.TextButton("Закрыть", on_click=lambda e: app.close()), ok]))
