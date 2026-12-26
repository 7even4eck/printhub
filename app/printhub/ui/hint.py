"""Подсказка карточки и файла: ведёт себя как обычная подсказка системы, но идёт за мышкой и показывает строки со значками.

Появляется, когда мышка постояла на карточке DELAY секунд. Уходит вместе с мышкой, по нажатию или сама через HIDE секунд покоя.
"""
import asyncio
import logging
import time

import flet as ft

from .. import previews

log = logging.getLogger("printhub.ui")

DELAY, HIDE = 0.6, 15.0
WIDTH = 250
PICTURE = 200


class CardHint:
    def __init__(self, page, bounds=None):
        """bounds() — размер места, где подсказка живёт; без него — всё окно."""
        self.page = page
        self.bounds = bounds or (lambda: (page.width or 1240, page.height or 860))
        self.card = None               # над какой карточкой мышка
        self.xy = (0, 0)
        self.moved = 0.0
        self.running = False
        self.box = ft.Container(visible=False, left=0, top=0, width=WIDTH, padding=ft.Padding(12, 9, 12, 10), border_radius=6, ignore_interactions=True,
                                shadow=ft.BoxShadow(blur_radius=14, color="#40000000", offset=ft.Offset(0, 3)))

    def style(self, dark: bool):
        """Те же цвета, что у остальных подсказок: светлая на тёмном, тёмная на светлом."""
        self.box.bgcolor = "#F0F2F1" if dark else "#3E4441"
        self.ink, self.soft, self.back = ("#161917", "#59605C", "#DCE1DE") if dark else ("#FFFFFF", "#CBD2CE", "#2B302D")

    def move(self, card, x, y):
        self.xy, self.moved = (x, y), time.time()
        if self.box.visible and self.card is card:
            self._place()
            self._update()
            return
        self.card = card
        if not self.running:
            self.running = True
            self.page.run_task(self._watch)

    def leave(self, card=None):
        """Мышка ушла с карточки (или с любой, если card не указана)."""
        if card is None or card is self.card:
            self.card = None
            if self.box.visible:
                self.box.visible = False
                self._update()

    def refresh(self, card):
        """Пришли свежие данные принтера."""
        if self.box.visible and self.card is card:
            self._fill()
            self._place()
            self._update()

    async def _watch(self):
        try:
            while self.card:
                rest = time.time() - self.moved
                if not self.box.visible and rest >= DELAY:
                    self._fill()
                    self._place()
                    self.box.visible = True
                    self._update()
                    self.card.hint_shown()
                elif self.box.visible and rest >= HIDE:
                    self.leave()
                    break
                await asyncio.sleep(max(0.05, DELAY - rest) if not self.box.visible else 0.5)
        finally:
            self.running = False

    def _fill(self):
        title, note, rows = self.card.hint_rows()
        out = [ft.Text(title, size=14, weight=ft.FontWeight.W_600, color=self.ink, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)]
        if note:
            out.append(ft.Text(note, size=13, color=self.soft, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS))
        for icon, name, value in rows:
            out.append(ft.Row([ft.Container(icon(self.soft), width=20, height=20, alignment=ft.Alignment.CENTER),
                               ft.Text(name, size=13, color=self.soft, expand=True), ft.Text(value, size=13, weight=ft.FontWeight.W_600, color=self.ink)],
                              spacing=8, height=22, vertical_alignment=ft.CrossAxisAlignment.CENTER))
        pic = self.card.hint_picture                     # None — без картинки, "wait" — ещё едет, иначе байты
        if pic:
            out.insert(0, ft.Container(ft.ProgressRing(width=26, height=26, stroke_width=3) if pic == "wait" else
                                       ft.Image(src=pic, width=PICTURE - 12, height=PICTURE - 12, fit=ft.BoxFit.CONTAIN, gapless_playback=True),
                                       width=WIDTH - 24, height=PICTURE, bgcolor=self.back, border_radius=4, alignment=ft.Alignment.CENTER))
        self.box.content = ft.Column(out, spacing=3, tight=True)
        self.high = 19 + 20 * (1 + (len(title) > 27)) + (20 * (1 + (len(note) > 33)) if note else 0) + 25 * len(rows) + (PICTURE + 3 if pic else 0)

    def _place(self):
        """Справа снизу от мышки; у края окна — с другой стороны."""
        (x, y), w, h = self.xy, *self.bounds()
        self.box.left = x + 16 if x + 16 + WIDTH + 6 <= w else max(6, x - 12 - WIDTH)
        self.box.top = y + 20 if y + 20 + self.high + 6 <= h else max(6, y - 12 - self.high)

    def _update(self):
        try:
            self.box.update()
        except Exception:
            pass


class FileHint:
    """Подсказка файла на принтере: картинка модели и полное имя. За картинкой идём, только когда подсказка показалась."""

    def __init__(self, hint, slot, name, size):
        self.hint, self.slot, self.name, self.size = hint, slot, name, size
        self.hint_picture = previews.load(slot.entry.hostname, name, size) or "wait"
        self.note, self.asked = "", False

    def hint_rows(self):
        return self.name, self.note, []

    def hint_shown(self):
        if self.hint_picture == "wait" and not self.asked:
            self.asked = True
            self.hint.page.run_task(self._load)

    async def _load(self):
        async with self.slot.picture_lock:                 # принтер спрашиваем по одному файлу
            if self.hint.card is not self:                 # мышку уже увели
                self.asked = False
                return
            try:
                pic = await self.slot.driver.picture(self.name)
                self.hint_picture, self.note = pic, "" if pic else "Слайсер не вложил картинку в этот файл"
                if pic:
                    previews.save(self.slot.entry.hostname, self.name, self.size, pic)
            except Exception as e:
                log.warning("%s: картинка файла: %s: %s", self.slot.entry.title, type(e).__name__, e)
                self.hint_picture, self.note = None, "Принтер не отдал картинку"
        self.hint.refresh(self)
