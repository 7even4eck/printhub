"""Продолжение пасхалки: как её вызвать, как она выходит и как её прогнать. Всё ещё никому не рассказываем."""
import asyncio
import base64
import logging
import math
import random
import time
import zlib

import flet as ft
import flet.canvas as cv

from .. import sound
from ..looks import mix
from . import ember, ember_words as say
from .ember_notes import NOTES
from .logo import heat
from .mascot import SECRET, H, W, Mascot

log = logging.getLogger("printhub.ui")
KNOCKS = 18
COLD, WARM, WHITE = "#16A34A", "#FF5A1E", "#FFE0A0"


class Door:
    def __init__(self, app):
        self.app, self.page = app, app.page
        self.count, self.last, self.busy = 0, 0.0, False
        self.figure = None                    # она в гардеробе
        self.big = None                       # она в полный рост, пока идёт сцена
        self.box = self.logo = None
        self.color = None
        self.dress()

    def dress(self):
        """Надеть то, что выбрано в гардеробе."""
        chosen = self.memory.get("wear") or {}
        ember.WEAR.update({k: bool(chosen.get(k, on)) for k, (_, on) in ember.THINGS.items()})

    # ---------- логотип ----------
    @property
    def memory(self) -> dict:
        return self.app.cfg.settings.ember

    @property
    def open(self) -> bool:
        return bool(self.memory.get("open"))

    @property
    def here(self) -> bool:
        return self.open and self.app.cfg.settings.mascot == SECRET

    def wrap(self, logo):
        """Логотип в шапке: на вид обычный."""
        self.logo, self.color = logo, None
        self.cold = logo.shapes[-2].paint.color
        self.box = ft.Container(logo, on_click=self.knock)
        self.count = 0
        return self.box

    def knock(self, _=None):
        if self.busy:
            return
        now = time.time()
        self.count = self.count + 1 if now - self.last < 60 else 1
        self.last = now
        if self.here:
            if self.count in say.KNOCK:
                self.app.toast(say.KNOCK[self.count])
            if self.count >= KNOCKS:
                self.count = 0
            return
        n = self.count
        if n == 5:
            sound.prepare()
        if n > 5:
            sound.play(f"hum{min(n, KNOCKS)}", self.app.cfg.settings.notify_sound)
        if n == 9 and self.memory.get("calls"):
            self.app.toast(say.WHISPER)
        if n >= KNOCKS:
            self.count, self.busy = 0, True
            self.page.run_task(self._scene)

    def tick(self, now):
        """Из общего цикла анимации: накал сопла, остывание, дрожь."""
        for m in (self.big, self.figure):
            if m:
                m.tick(now)
        if not self.logo:
            return
        shake = 0.0
        if self.here:
            mood = self.app.pet.mood if self.app.pet else "work"
            k = (0.5 + 0.5 * math.sin(now * 2.2)) if self.app.cfg.settings.animations else 0.5
            a, b = {"oops": ("#FFC23D", "#FFF3C4"), "sleep": ("#7A2412", "#B63E12")}.get(mood, ("#F2551A", "#FFA04A"))
            color = mix(a, b, round(k * 6) / 6)
        else:
            if self.count and not self.busy and now - self.last > 2.5:                    # не стучат — остывает
                self.count, self.last = self.count - 1, now - 2.2
            n = KNOCKS if self.busy else self.count
            color = self.cold if n <= 5 else mix(self.cold, WARM, min(1, (n - 5) / 8)) if n <= 13 else mix(WARM, WHITE, (n - 13) / 5)
            shake = 0.012 * (n - 11) / 7 if n >= 12 and not self.busy and self.app.cfg.settings.animations else 0
        if color == self.color and not shake and not self.box.offset:
            return
        self.color = color
        heat(self.logo, color)
        self.box.offset = ft.Offset(random.uniform(-shake, shake), random.uniform(-shake, shake) * 3) if shake else None
        try:
            self.box.update()
        except Exception:
            pass

    # ---------- сцена ----------
    def _threads(self, w, h, share, burst=0.0):
        """Раскалённая нить выбегает из логотипа и дважды оплетает края окна."""
        pts, n = [(150, 60)], 150
        for i in range(int(n * share) + 1):
            s = i / n * 2.0
            side, u = int(s * 4) % 4, (s * 4) % 1
            deep = 16 + 26 * (0.5 + 0.5 * math.sin(i * 0.9)) + (22 if s >= 1 else 0)
            x, y = ((u * w, deep), (w - deep, u * h), (w - u * w, h - deep), (deep, h - u * h))[side]
            pts.append((x, y))
        if burst:                                                                          # порвалась: куски летят прочь
            shapes = []
            for i in range(0, len(pts) - 4, 5):
                dx, dy = pts[i][0] - w / 2, pts[i][1] - h / 2
                d = math.hypot(dx, dy) or 1
                shapes.append(cv.Path([cv.Path.MoveTo(pts[i][0] + dx / d * burst * 260, pts[i][1] + dy / d * burst * 260 + 90 * burst * burst),
                                       *[cv.Path.LineTo(x + dx / d * burst * 260 + 14 * burst * math.sin(j + i), y + dy / d * burst * 260 + 90 * burst * burst) for j, (x, y) in enumerate(pts[i + 1:i + 4])]],
                                      paint=self._ink(3, mix("#FFC23D", "#08070A", burst))))
            return shapes
        path = [cv.Path.MoveTo(*pts[0])] + [cv.Path.LineTo(*q) for q in pts[1:]]
        return [cv.Path(path, paint=self._ink(13, "#59FF6A1E", 8)), cv.Path(path, paint=self._ink(3.2, "#FFB45A")),
                cv.Circle(*pts[-1], 6, paint=ft.Paint(color="#FFF3C4", blur_image=2))]

    @staticmethod
    def _ink(w, color, blur=0):
        p = ft.Paint(color=color, stroke_width=w, style=ft.PaintingStyle.STROKE, stroke_cap=ft.StrokeCap.ROUND, stroke_join=ft.StrokeJoin.ROUND)
        if blur:
            p.blur_image = blur
        return p

    def _fuse(self, width):
        """Горящая нить: сколько времени осталось на ответ."""
        c = cv.Canvas([], width=width, height=22)

        def draw(share):
            x = 6 + (width - 12) * share
            c.shapes = [cv.Line(6, 11, width - 6, 11, paint=self._ink(2, "#3A2A26")), cv.Line(6, 11, x, 11, paint=self._ink(3, "#FF8A3D")),
                        cv.Circle(x, 11, 9, paint=ft.Paint(color="#80FF7A22", blur_image=5)), cv.Circle(x, 11, 4, paint=ft.Paint(color="#FFF3C4"))]
        draw(1)
        return c, draw

    async def _scene(self):
        app, page, st = self.app, self.page, self.app.cfg.settings
        app.hint.leave()
        w, h = app.win
        lively, p = st.animations, app.pal
        loud = st.notify_sound
        dark = ft.Container(left=0, top=0, right=0, bottom=0, bgcolor="#08070A", opacity=0, animate_opacity=500 if lively else None)
        web = cv.Canvas([], left=0, top=0, width=w, height=h)
        middle = ft.Column([], horizontal_alignment=ft.CrossAxisAlignment.CENTER, alignment=ft.MainAxisAlignment.CENTER, spacing=16, tight=True)
        center = ft.Container(middle, left=0, top=0, right=0, bottom=0, alignment=ft.Alignment.CENTER, opacity=0, animate_opacity=500 if lively else None)
        stage = ft.Container(ft.Stack([dark, web, center], expand=True), left=0, top=0, right=0, bottom=0, on_click=lambda e: None)
        ink, soft = "#F6EDE6", "#C9A998"

        def text(value, size, color=ink, bold=True):
            return ft.Text(value, size=size, color=color, text_align=ft.TextAlign.CENTER, font_family=p["font_b"] if bold else p["font"])

        def button(label, on_click, main=False):
            return ft.FilledButton(label, on_click=on_click, height=48, style=ft.ButtonStyle(
                bgcolor="#E8521E" if main else "#241D22", color="#FFFFFF" if main else soft, padding=ft.Padding(26, 0, 26, 0),
                shape=ft.RoundedRectangleBorder(radius=min(12, p["radius"])), text_style=ft.TextStyle(size=17, font_family=p["font_b"])))

        async def fade(control, to, pause=0.5):
            control.opacity = to
            page.update()
            await asyncio.sleep(pause if lively else 0.05)
        try:
            page.overlay.append(stage)
            page.update()
            await asyncio.sleep(0.05)
            await fade(dark, 0.985, 0.9)
            sound.play("crack", loud)
            await asyncio.sleep(0.45 if lively else 0)
            sound.play("weave", loud)
            for i in range(1, 37) if lively else (36,):
                web.shapes = self._threads(w, h, i / 36)
                web.update()
                await asyncio.sleep(0.055 if lively else 0)

            # вопрос и горящая нить; молчание — это «нет»
            answer, done = {"yes": None}, asyncio.Event()

            def reply(value):
                if not done.is_set():
                    answer["yes"] = value
                    done.set()
            fuse, burn = self._fuse(min(420, w - 80))
            calls = int(self.memory.get("calls", 0))
            middle.controls = [text(say.ROOM, 19, soft, False), text(say.ASK_AGAIN if calls else say.ASK, 34),
                               ft.Row([button(say.YES, lambda e: reply(True), True), button(say.NO, lambda e: reply(False))], spacing=14, alignment=ft.MainAxisAlignment.CENTER), fuse]
            await fade(center, 1, 0.3)
            start = time.time()
            while not done.is_set() and time.time() - start < KNOCKS:
                burn(1 - (time.time() - start) / KNOCKS)
                fuse.update()
                await asyncio.sleep(0.12)
            if not answer["yes"]:
                await fade(center, 0, 0.4)
                middle.controls = [text(say.SILENT if answer["yes"] is None else say.YOUNG, 26)]
                await fade(center, 1, 0.1)
                await asyncio.sleep(2.2)
                for i in range(18, -1, -1) if lively else (0,):                            # нити сматываются обратно
                    web.shapes = self._threads(w, h, i / 18) if i else []
                    web.update()
                    await asyncio.sleep(0.03)
                return

            # да: нити рвутся, она печатается слой за слоем
            await fade(center, 0, 0.2)
            sound.play("crack", loud)
            for i in range(1, 13) if lively else ():
                web.shapes = self._threads(w, h, 1, i / 12)
                web.update()
                await asyncio.sleep(0.04)
            web.shapes = []
            sound.play("enter", loud)
            near = max(260, min(680, w - 60, (h - 210) * W / H))
            high = max(360, h - 190)
            width = high * W / ember.TALL
            self.big = big = Mascot(SECRET, p, "#08070A", width, "work", lively, True)
            big.root.left, big.root.bottom = 0, 0
            seen = ft.Container(ft.Stack([big.root], width=width, height=high), left=0, right=0, bottom=0, height=0, clip_behavior=ft.ClipBehavior.HARD_EDGE,
                                alignment=ft.Alignment.BOTTOM_CENTER)
            seen.content = ft.Stack([big.root], clip_behavior=ft.ClipBehavior.HARD_EDGE)
            head = cv.Canvas([cv.Circle(17, 26, 15, paint=ft.Paint(color="#80FF7A22", blur_image=8)), cv.Rect(3, 0, 28, 14, border_radius=4, paint=ft.Paint(color="#F4F1EA")),
                              cv.Path([cv.Path.MoveTo(8, 14), cv.Path.LineTo(26, 14), cv.Path.LineTo(20, 27), cv.Path.LineTo(14, 27), cv.Path.Close()], paint=ft.Paint(color="#FF7A3D"))],
                             width=34, height=34, left=0, top=high)
            rail = ft.Container(bgcolor="#FF9450", height=3, left=0, right=0, top=high, border_radius=2)
            line = text("", 24)
            go = ft.Container(button("…", lambda e: None, True), height=48, opacity=0, animate_opacity=400 if lively else None)
            middle.spacing = 12
            middle.controls = [ft.Stack([seen, rail, head], width=width, height=high), ft.Container(line, height=70, width=min(720, w - 40), alignment=ft.Alignment.CENTER), go]
            await fade(center, 1, 0.1)
            layers = 60
            for i in range(1, layers + 1) if lively else (layers,):
                top = high * (1 - i / layers)
                seen.height, rail.top = high * i / layers, top
                head.top, head.left = top - 28, (width - 34) * (0.5 + 0.42 * math.sin(i * 1.3))
                seen.parent.update() if seen.parent else page.update()
                await asyncio.sleep(0.075)
            rail.visible = head.visible = False
            page.update()
            await asyncio.sleep(1.6 if lively else 0)
            await fade(center, 0, 0.45)
            self.big = big = Mascot(SECRET, p, "#08070A", near, "happy", lively)      # подошла ближе
            middle.controls[0] = big.root
            await fade(center, 1, 0.3)
            away = time.time() - float(self.memory.get("left", 0) or 0)
            words = say.hello(calls + 1, away)
            for i in range(1, len(words) + 1) if lively else (len(words),):
                line.value = words[:i]
                middle.update()
                await asyncio.sleep(0.035)
            entered = asyncio.Event()
            go.content = button("Слушаюсь", lambda e: entered.set(), True)
            await fade(go, 1, 0.1)
            await entered.wait()

            before = st.mascot if st.mascot != SECRET else self.memory.get("before", "sloyonik")
            st.ember = {**self.memory, "open": True, "calls": calls + 1, "before": before, "left": 0}
            st.mascot = SECRET
            app.cfg.save()
        except Exception:
            log.exception("Сцена не доиграла")
        finally:
            self.big, self.busy, self.count = None, False, 0
            dark.opacity = center.opacity = 0
            try:
                page.update()
                await asyncio.sleep(0.45 if lively else 0)
                page.overlay.remove(stage)
            except Exception:
                pass
            app.restyle()

    # ---------- уход ----------
    def farewell(self, on_gone):
        """Второе нажатие на её плитку. Молчание — остаётся."""
        app, p = self.app, self.app.pal
        fuse, burn = self._fuse(280)
        state = {"open": True, "calm": False}
        tall = max(300, min(620, app.win[1] - 250))
        place = ft.Container(width=tall * W / ember.TALL, height=tall)
        words = ft.Text(say.CHOOSE, size=14, color=p["muted"])

        def show():
            self.figure = Mascot(SECRET, p, p["glass_solid"], tall * W / ember.TALL, "work", app.cfg.settings.animations, True)
            place.content = self.figure.root

        def wear(key, on):
            """Переодевание: сразу видно и сразу запоминается. Пока её одевают, она не торопит."""
            app.cfg.settings.ember = {**self.memory, "wear": {**ember.WEAR, key: on}}
            app.cfg.save()
            self.dress()
            state["calm"] = True
            fuse.visible = False
            words.value = say.DRESSED[key][0 if on else 1]
            show()
            app.page.update()
        show()

        def end(gone):
            if not state["open"]:
                return
            state["open"] = False
            self.figure = None
            app.close()
            if gone:
                st = app.cfg.settings
                st.mascot = self.memory.get("before") or "sloyonik"
                st.ember = {**self.memory, "open": False, "left": time.time()}
                app.cfg.save()
                sound.play("crack", st.notify_sound)
                app.restyle()
                on_gone(st.mascot)
                app.toast(say.GONE)
            else:
                app.restyle()
                app.toast(say.STAYED)

        async def wait():
            start = time.time()
            while state["open"] and (state["calm"] or time.time() - start < 15):
                if state["calm"]:
                    await asyncio.sleep(0.3)
                    continue
                burn(1 - (time.time() - start) / 15)
                try:
                    fuse.update()
                except Exception:                              # окно закрыли мимо кнопок: остаётся
                    state["open"] = False
                    return
                await asyncio.sleep(0.12)
            end(False)
        rows = [ft.Switch(label=name, value=ember.WEAR[k], on_change=lambda e, k=k: wear(k, e.control.value)) for k, (name, _) in ember.THINGS.items()]
        side = ft.Column([words, *rows, fuse], spacing=8, width=280, alignment=ft.MainAxisAlignment.CENTER)
        dlg = app._dialog(say.BYE, ft.Row([place, side], spacing=20, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER, scroll=ft.ScrollMode.AUTO),
                          [ft.TextButton(say.GO, on_click=lambda e: end(True)), ft.FilledButton(say.STAY, on_click=lambda e: end(False))])
        dlg.modal = True
        self.page.show_dialog(dlg)
        self.page.run_task(wait)

    # ---------- внутренний мир ----------
    async def confess(self):
        try:
            await self.app.clipboard.set(zlib.decompress(base64.b85decode(NOTES)).decode("utf-8"))
            self.app.toast(say.INSIDE)
        except Exception as e:
            log.warning("Буфер обмена недоступен: %s", e)
