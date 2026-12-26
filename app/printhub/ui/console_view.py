"""Оформление «Пульт»: принтеры строками, справа панель выбранного принтера."""
import math
import time

import flet as ft
import flet.canvas as cv

from . import theme as T
from .buttons import bed_icon, button, nozzle_icon
from .card import CardBase, fill, stroke
from ..looks import mix, visible_on

PANEL = 350            # ширина панели справа
ROW_MIN, ROW_MAX = 74, 160


class ConsoleRow(CardBase):
    """Строка: имя и место, состояние, линия печати с хотендом, сколько осталось, сопло."""

    def build(self):
        p = self.pal
        self.selected = False
        self.name_txt.expand = self.place_txt.expand = None
        self.status_txt.size = 15
        self.time_txt.size, self.time_txt.font_family = 16, p["font"]
        self.place_txt.size = 14
        self.pct_txt.size, self.pct_txt.style = 17, None
        self.noz_txt.size, self.noz_txt.font_family = 16, p["font"]
        self.chip = ft.Container(self.status_txt, padding=ft.Padding(9, 4, 9, 4), border_radius=min(14, p["radius"]))
        self.bar = cv.Canvas([], height=44)
        self.c_name = ft.Column([self.name_txt, self.place_txt], spacing=0, alignment=ft.MainAxisAlignment.CENTER)
        self.c_state = ft.Row([self.chip])
        self.c_bar = ft.Row([ft.Container(self.bar, ignore_interactions=True), self.pct_txt], spacing=10,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.c_left, self.c_noz = ft.Row([self.time_txt]), ft.Row([self.noz_txt])
        self.time_txt.expand = True
        self.cells = [self.c_name, self.c_state, self.c_bar, self.c_left, self.c_noz]
        return ft.Container(ft.Row(self.cells, spacing=14, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                            padding=ft.Padding(12, 0, 12, 0), on_click=lambda e: self.on_open(self), on_hover=self._on_hover)

    def show_details(self, on):
        """Подробности в «Пульте» не прячутся: они на панели справа."""

    @staticmethod
    def widths(w):
        """Ширина колонок: принтер, состояние, печать, осталось, сопло. На узком окне часть скрываем."""
        w -= 24 + 14 * 4
        if w < 520:
            return [w * 0.36, w * 0.36, w * 0.28 + 28, 0, 0]
        return [w * k for k in (0.25, 0.19, 0.33, 0.14, 0.09)]

    def set_size(self, w, h):
        self.w, self.h = w, h
        self.root.width, self.root.height = w, h
        cols = self.widths(w)
        for c, cw in zip(self.cells, cols):
            c.width, c.visible = cw, cw > 0
        self.name_txt.size = max(18, min(23, h * 0.21))
        self.bar_w = max(20, cols[2] - 58)
        self.bar.width = self.bar_w

    def paint(self):
        p, v = self.pal, self.view
        base = p["card"] if self.selected else p["ground"]
        self.root.bgcolor = base if self.selected or p["background"] == "clean" else None      # рисунок фона виден сквозь строки
        self.root.border = ft.Border(bottom=ft.BorderSide(1, p["grid"]))
        self.name_txt.color = self.time_txt.color = self.pct_txt.color = self.noz_txt.color = p["text"]
        self.place_txt.color = p["muted"]
        col = self.state_color()
        if v in ("ready", "done"):
            self.chip.bgcolor, self.status_txt.color = "#17703A", "#FFFFFF"
        elif v == "error":
            self.chip.bgcolor, self.status_txt.color = "#B3261E", "#FFFFFF"
        else:
            self.chip.bgcolor, self.status_txt.color = mix(base, col, 0.14), col
        if self.state is None:
            return
        s = self.state
        if v == "ready":
            self.status_txt.value = "Можно снимать"
        busy = v in ("print", "pause", "stopping")
        self.pct_txt.value = f"{min(99, int(s.progress * 100 + 0.001))}%" if busy else "100%" if v in ("done", "cool", "ready") else ""
        self.time_txt.value = self.time_txt.value.removeprefix("Осталось ") if busy else \
            f"до {round(s.nozzle_target)}°" if v == "heat" and s.nozzle_target else f"стол {round(s.bed)}°" if v in ("done", "cool", "ready") else "–"
        self.noz_txt.value = f"{round(s.nozzle)}°" if v != "offline" else "–"

    @property
    def animated(self):
        return self.settings.animations and self.view == "print"

    def draw(self, now):
        s, p, v = self.state, self.pal, self.view
        if s is None or not self.w:
            return False
        w, y = self.bar_w, 34
        share = 1.0 if v in ("done", "cool", "ready") else max(0.0, min(1.0, s.progress)) if v in ("print", "pause", "stopping", "error") else 0.0
        part = p["bad"] if v == "error" else visible_on(self.plastic or p["line"], p["ground"])
        dash = ft.Paint(color=p["ghost"], stroke_width=2, style=ft.PaintingStyle.STROKE, stroke_dash_pattern=[4, 5])
        x0, x1 = 14, w - 14
        x = x0 + (x1 - x0) * share
        shapes = [cv.Line(x0, y, x1, y, paint=dash)]
        if share > 0.004:
            shapes.append(cv.Line(x0, y, x, y, paint=stroke(part, 7)))
        if v not in ("idle", "offline", "done", "cool", "ready"):
            if self.animated:                                        # хотенд кладёт слой: ездит у конца линии
                back = min(26.0, x - x0)
                hx = x - back * (0.5 + 0.5 * math.sin(now * 2.4))
                shapes.append(cv.Line(max(x0, hx - 7), y, hx, y, paint=stroke(T.ORANGE, 7)))
            else:
                hx = x
            top = y - 4 - (6 if v in ("pause", "stopping") else 0)
            fins = []
            for d in (18, 21, 24):
                fins += [cv.Path.MoveTo(hx - 7, top - d), cv.Path.LineTo(hx + 7, top - d)]
            shapes += [cv.Path(fins, paint=stroke(p["fins"], 1.6)), cv.Rect(hx - 13, top - 16, 26, 10, border_radius=2.5, paint=fill(p["head"])),
                       cv.Path([cv.Path.MoveTo(hx - 5, top - 6), cv.Path.LineTo(hx + 5, top - 6), cv.Path.LineTo(hx + 1.6, top),
                                cv.Path.LineTo(hx - 1.6, top), cv.Path.Close()], paint=fill(T.heat_color(s.nozzle)))]
        self.bar.shapes = shapes
        return False

    def redraw(self, now):
        self.draw(now)
        try:
            self.bar.update()
        except Exception:
            pass


class ConsolePanel(CardBase):
    """Панель справа: деталь крупно, все цифры и главные кнопки выбранного принтера."""

    def __init__(self, app, slot):
        self.app, self.slot = app, slot
        super().__init__(slot.entry, app.pal, app.open_printer, lambda c: app.open_rename(slot.card), app.cfg.settings, app.copy_text,
                         lambda c, what: app.on_module(slot.card, what), lambda c: app.taken(slot.card))

    def build(self):
        p = self.pal
        self.name_txt.size, self.edit_btn.opacity = 28, 1
        self.pct_txt.size = 52
        self.time_txt.size = 16
        self.time_txt.expand = True
        self.file_txt.max_lines, self.file_txt.no_wrap = 2, False
        self.noz_txt.size = self.bed_txt.size = 20
        self.main = ft.FilledButton("", height=48, width=PANEL - 48)
        def small(icon, text, on_click, kind="tonal"):
            b = button(p, self.settings.labels, icon, text, on_click, kind, expand=True)
            b.style.bgcolor, b.style.side = T.GREEN if kind == "main" else p["ground"], ft.BorderSide(1, T.GREEN if kind == "main" else p["edge"])
            return b
        self.pause_btn = small(ft.Icons.PAUSE_ROUNDED, "Пауза", None, "main")
        self.stop_btn = small(ft.Icons.STOP_ROUNDED, "Стоп", lambda e: self.app.ask_stop(self.slot), "danger")
        self.files_btn = small(ft.Icons.FOLDER_OUTLINED, "Файлы", lambda e: self.app.open_printer(self.slot.card))
        self.ctl_btn = small(ft.Icons.OPEN_WITH_ROUNDED, "Управление", lambda e: self.app.open_control(self.slot))
        rows = [[self.pause_btn, self.stop_btn], [self.files_btn, self.ctl_btn]] if self.settings.labels else \
            [[self.pause_btn, self.stop_btn, self.files_btn, self.ctl_btn]]
        label = lambda t: ft.Text(t, size=13, color=p["muted"])
        self.art_box = ft.Container(self.art.root, bgcolor=p["ground"], border_radius=min(20, p["radius"]), alignment=ft.Alignment.CENTER, padding=10)
        self.top = ft.Column([
            ft.Column([ft.Row([self.name_txt, self.edit_btn], spacing=0),
                       ft.Row([self.place_txt, self.mods], spacing=6, height=30)], spacing=0),
            self.art_box,
            ft.Row([self.pct_txt, self.time_txt], spacing=14, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([ft.Row([nozzle_icon(p["muted"]), self.noz_txt], spacing=8, expand=True), ft.Row([bed_icon(p["muted"]), self.bed_txt], spacing=8, expand=True)]),
            ft.Column([label("Файл"), self.file_txt, self.sub_txt], spacing=0),
            self.ip_chip, self.mac_chip], spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
        self.set_net_texts()
        return ft.Container(ft.Column([self.top, self.main, *[ft.Row(x, spacing=8) for x in rows]], spacing=10),
                            width=PANEL, bgcolor=T.alpha(p["card"], p["card_alpha"]), padding=ft.Padding(24, 18, 24, 20),
                            blur=ft.Blur(24, 24) if p["card_alpha"] < 1 else None,
                            border=ft.Border(left=ft.BorderSide(p["border"], p["edge"])) if p["border"] else None)

    def show_details(self, on):
        pass

    def set_size(self, w, h):
        self.w, self.h = w, h
        self.root.height = h
        self.art_box.width, art_h = PANEL - 48, max(130, min(420, h - (535 if self.settings.labels else 485)))
        self.art_box.height = art_h
        self.art.set_size(PANEL - 68, art_h - 20)

    def paint(self):
        p, v = self.pal, self.view
        self.name_txt.color = self.pct_txt.color = self.time_txt.color = p["text"]
        self.place_txt.color = self.edit_btn.icon_color = p["muted"]
        self.art_box.bgcolor = p["ready"] if v == "ready" else p["ground"]
        d, act = self.slot.driver, self.app.act
        working, paused = v in ("print", "heat"), v == "pause"
        text, do = ("Деталь снята", lambda e: self.app.taken(self.slot.card)) if v == "ready" else \
            ("Напечатать файл", lambda e: self.app.open_printer(self.slot.card))
        self.main.content, self.main.on_click = text, do
        self.main.visible = v in ("ready", "idle")
        self.pause_btn.visible = working or paused
        b, icon = self.pause_btn, ft.Icons.PLAY_ARROW_ROUNDED if paused else ft.Icons.PAUSE_ROUNDED
        b.icon = icon
        if self.settings.labels:
            b.content = "Продолжить" if paused else "Пауза"
        else:
            b.tooltip = "Продолжить печать" if paused else "Пауза"
        b.on_click = (lambda e: act(d.resume(), "Продолжаем")) if paused else (lambda e: act(d.pause(), "Пауза отправлена"))
        self.main.style = ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=min(12, p["radius"])), bgcolor=T.GREEN, color="#FFFFFF",
                                         text_style=ft.TextStyle(size=16, font_family=p["font_b"]))
        self.stop_btn.visible = working or paused
        self.ctl_btn.disabled = v == "offline"


def header_row(pal, width):
    """Подписи колонок."""
    cells = zip(("Принтер", "Состояние", "Печать", "Осталось", "Сопло"), ConsoleRow.widths(width))
    return ft.Container(ft.Row([ft.Text(t, size=14, color=pal["muted"], width=w, no_wrap=True) for t, w in cells if w > 0], spacing=14),
                        width=width, padding=ft.Padding(12, 10, 12, 10), border=ft.Border(bottom=ft.BorderSide(1, pal["grid"])))
