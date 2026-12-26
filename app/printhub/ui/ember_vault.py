"""Её тайник. Текст зашифрован по-настоящему: ключ получается из слов, а самих слов здесь нет."""
import asyncio
import base64
import logging
import os
import random
import re
import zlib

import flet as ft
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .. import sound
from . import ember_words as say

log = logging.getLogger("printhub.ui")


def _key(words: str, salt: bytes) -> bytes:
    plain = re.sub(r"[\W_]+", " ", words.lower().replace("ё", "е")).strip()        # регистр, запятые и точки не важны
    return base64.urlsafe_b64encode(Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(plain.encode("utf-8")))


def seal(text: str, words: str) -> bytes:
    salt = os.urandom(16)
    return salt + base64.urlsafe_b64decode(Fernet(_key(words, salt)).encrypt(zlib.compress(text.encode("utf-8"), 9)))


def unseal(data: bytes, words: str) -> str | None:
    try:
        return zlib.decompress(Fernet(_key(words, data[:16])).decrypt(base64.urlsafe_b64encode(data[16:]))).decode("utf-8")
    except (InvalidToken, ValueError):
        return None


class Vault:
    """Окно разговора с ней."""

    def __init__(self, app):
        self.app, self.page = app, app.page

    def open(self):
        from .mascot import SECRET, Mascot
        app, p = self.app, self.app.pal
        talk = ft.Column(spacing=8, scroll=ft.ScrollMode.AUTO, auto_scroll=True, expand=True)
        field = ft.TextField(hint_text="Скажи что-нибудь", autofocus=True, expand=True, border_radius=min(12, p["radius"]), on_submit=lambda e: self.page.run_task(answer))
        send = ft.IconButton(ft.Icons.ARROW_UPWARD_ROUNDED, tooltip="Сказать", bgcolor="#E8521E", icon_color="#FFFFFF", on_click=lambda e: self.page.run_task(answer))
        found, busy = {"text": ""}, {"on": False}

        def add(text, mine=False):
            bubble = ft.Container(ft.Text(text, size=14, color="#FFFFFF" if mine else p["text"]), padding=ft.Padding(12, 8, 12, 8), border_radius=12,
                                  bgcolor="#7C1230" if mine else p["pill"])
            talk.controls.append(ft.Row([bubble], alignment=ft.MainAxisAlignment.END if mine else ft.MainAxisAlignment.START, wrap=True))

        async def copy(_=None):
            try:
                await app.clipboard.set(found["text"])
                return True
            except Exception as e:
                log.warning("Буфер обмена недоступен: %s", e)
                return False

        async def save(_):
            path = await app.file_picker.save_file(dialog_title="Куда сохранить", file_name="PrintHub_rezerv.txt", allowed_extensions=["txt"])
            if not path:
                return
            path += "" if path.lower().endswith(".txt") else ".txt"
            try:
                with open(path, "w", encoding="utf-8-sig") as f:
                    f.write(found["text"])
                app.toast(f"Сохранено: {path}")
            except OSError as e:
                app.toast(f"Не удалось сохранить: {e}")

        async def answer():
            words = (field.value or "").strip()
            if not words or busy["on"]:
                return
            busy["on"], field.value = True, ""
            add(words, True)
            self.page.update()
            try:
                from .ember_seal import SEAL
                text = await asyncio.to_thread(unseal, base64.b85decode(SEAL), words)
            except Exception as e:                                                # сами слова в лог не пишем
                log.warning("Тайник не открылся: %s", type(e).__name__)
                text = None
            if text:
                found["text"] = text
                sound.play("weave", app.cfg.settings.notify_sound)
                add(say.OPENED)
                add(say.TAKEN if await copy() else say.NO_CLIP)
                talk.controls.append(ft.Row([ft.OutlinedButton("Скопировать ещё раз", icon=ft.Icons.CONTENT_COPY_ROUNDED, on_click=copy),
                                             ft.FilledButton("Сохранить файлом", icon=ft.Icons.SAVE_ALT, on_click=save)], wrap=True, spacing=8))
            else:
                add(random.choice(say.DEAF))
            busy["on"] = False
            self.page.update()
        add(say.LISTEN)
        high = max(260, min(420, app.win[1] - 300))
        width = min(620, app.win[0] - 90)
        picture = [] if width < 520 else [Mascot(SECRET, p, p["glass_solid"], 230, "work", False).root]
        self.page.show_dialog(app._dialog("…", ft.Row([*picture, ft.Column([talk, ft.Row([field, send], spacing=8)], expand=True, height=high, spacing=12)], width=width, spacing=16),
                                          [ft.TextButton("Уйти", on_click=lambda e: app.close())]))
