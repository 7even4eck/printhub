# -*- coding: utf-8 -*-
"""Просмотр камеры поверх главного окна PrintHub."""
import asyncio
import logging
import time
from datetime import datetime
from pathlib import Path

import flet as ft

from ..camera import camera_kind
from ..player import CameraPlayer, FlvPlayer
from . import theme as T

log = logging.getLogger(__name__)
MUTED = "#A3ADA8"


class CameraView:
    def __init__(self, app, slot):
        entry = slot.entry
        self.app, self.page, self.entry, self.driver = app, app.page, entry, slot.driver
        self.player = None
        self.closed = False
        self.image = ft.RawImage(fit=ft.BoxFit.CONTAIN, left=0, top=0, right=0, bottom=0)
        self.message = ft.Text("Подключаюсь к камере…", color="#F3F4F6", size=15, text_align=ft.TextAlign.CENTER)
        self.message_box = ft.Container(self.message, padding=ft.Padding(20, 14, 20, 14), border_radius=14, bgcolor="#E618201C")
        self.info = ft.Text("", color=MUTED, size=13, expand=True)
        self.window_btn = ft.TextButton("Открыть через браузер", icon=ft.Icons.OPEN_IN_NEW, visible=False,
                                        on_click=lambda _: self.to_browser())
        self.full_btn = ft.IconButton(ft.Icons.FULLSCREEN, icon_color="#F3F4F6", tooltip="На весь экран",
                                      on_click=lambda _: self.toggle_full())
        shot = ft.IconButton(ft.Icons.PHOTO_CAMERA_OUTLINED, icon_color="#F3F4F6", tooltip="Сохранить снимок",
                             visible=app.cfg.settings.camera_snapshots, on_click=lambda _: app._bg(self.snapshot()))
        self.root = ft.Container(expand=True, left=0, top=0, right=0, bottom=0, bgcolor="#0E1512", content=ft.Column([
            ft.Container(ft.Row([
                ft.Icon(ft.Icons.VIDEOCAM, color=T.GREEN_LIGHT, size=20),
                ft.Text(entry.title, color="#F3F4F6", size=17, weight=ft.FontWeight.W_700),
                self.info, self.window_btn, shot, self.full_btn,
                ft.IconButton(ft.Icons.CLOSE, icon_color="#F3F4F6", tooltip="Закрыть камеру", on_click=lambda _: self.close()),
            ], spacing=10), padding=ft.Padding(18, 6, 10, 6), bgcolor="#18201C"),
            ft.Stack([self.image, self.message_box], expand=True, alignment=ft.Alignment.CENTER),
        ], spacing=0))

    def open(self):
        self.page.overlay.append(self.root)
        self.page.update()
        self.app._bg(self.loop())

    async def loop(self):
        try:
            if self.driver.kind == "anycubic":
                loop = asyncio.get_running_loop()
                # перед каждым подключением просим принтер включить видео; вызов идёт из потока плеера
                self.player = FlvPlayer(lambda: asyncio.run_coroutine_threadsafe(self.driver.start_camera(), loop).result(10))
                kind = "webrtc"
            else:
                kind = await asyncio.to_thread(camera_kind, self.entry.ip)
            if self.closed:
                if self.player:
                    self.player.close()
                return
            if kind != "webrtc":
                # старая прошивка (MJPEG) показывается через браузерное окно; или камеры нет совсем
                self.message.value = ("У этой прошивки старый тип камеры. Откройте её через браузер" if kind == "mjpeg" else
                                      "Камера не отвечает. Проверьте, что принтер включён и в нём есть камера")
                self.window_btn.visible = kind == "mjpeg"
                self.root.update()
                return
            self.player = self.player or CameraPlayer(self.app.cameras.relay_url(self.entry))
            shown, t0, n0 = 0, time.time(), 0
            while not self.closed:
                pl = self.player
                frame = pl.rgba
                if frame and frame[0] != shown:
                    shown = frame[0]
                    try:
                        await self.image.render_rgba(frame[1], frame[2], frame[3], premultiplied=True)
                    except TimeoutError:          # окно свёрнуто или занято — покажем следующий кадр
                        log.debug("Кадр не показан вовремя")
                else:
                    await asyncio.sleep(0.01)
                now = time.time()
                if now - t0 >= 1 or (pl.status == "") == self.message_box.visible:
                    fps = (shown - n0) / max(0.001, now - t0)
                    if now - t0 >= 1:
                        t0, n0 = now, shown
                    f = pl.frame
                    self.info.value = f"{f.width}×{f.height} · {round(fps)} кадр/с" if f and not pl.status else ""
                    self.message.value, self.message_box.visible = pl.status or " ", bool(pl.status)
                    self.window_btn.visible = pl.failures >= 2 and self.driver.kind == "creality"
                    if not self.closed:
                        self.root.update()
        except Exception:
            if not self.closed:
                log.exception("Просмотр камеры остановился")
                self.close()
                self.app.toast("Камера закрылась из-за ошибки. Она записана в лог")

    def toggle_full(self):
        w = self.page.window
        w.full_screen = not w.full_screen
        self.full_btn.icon = ft.Icons.FULLSCREEN_EXIT if w.full_screen else ft.Icons.FULLSCREEN
        self.page.update()

    def to_browser(self):
        self.close()
        self.app.cameras.open(self.entry)

    async def snapshot(self):
        f = self.player and self.player.frame
        if f is None:
            self.app.toast("Видео ещё не пошло")
            return
        folder = Path.home() / "Pictures" / "PrintHub"
        path = folder / f"PrintHub_{datetime.now():%Y-%m-%d_%H-%M-%S}.jpg"
        try:
            await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(f.save, str(path))
            self.app.toast(f"Снимок сохранён: {path}")
        except Exception as e:
            log.exception("Снимок не сохранён")
            self.app.toast(f"Снимок не сохранён: {e}")

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.player:
            self.app._bg(asyncio.to_thread(self.player.close))
        if self.page.window.full_screen:
            self.page.window.full_screen = False
        if self.root in self.page.overlay:
            self.page.overlay.remove(self.root)
        self.page.update()
