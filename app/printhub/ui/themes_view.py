"""Раздел настроек «Оформление» (тема, режим, палитра) и окно «Своя палитра» с живой подсказкой, что за что отвечает."""
import colorsys
import logging
import os
import time
from pathlib import Path

import flet as ft
import flet.canvas as cv

from .. import themes
from ..config import PrinterEntry, Settings
from ..creality import PrinterState
from . import theme as T
from .card import GlassCard, PartArt, PrinterCard
from .console_view import ConsoleRow

log = logging.getLogger("printhub.ui.themes")
BLINK = "#FF00C8"      # таким цветом на примере загорается место, которое красит строка


class ThemesView:
    def __init__(self, app):
        self.app, self.page = app, app.page

    # ---------- раздел в настройках ----------
    def section(self) -> ft.Column:
        """Тема, режим и палитра. Применяются сразу, чтобы видеть результат."""
        self.box = ft.Column(spacing=10, tight=True)
        self.dlg = None                 # окно настроек: его цвета меняем вместе с темой
        self.fill()
        return self.box

    def fill(self):
        st, p = self.app.cfg.settings, self.app.pal
        cur = st.palettes.get(st.theme, "main")
        own, bad = themes.own()
        tiles = [self.tile(k, t, cur) for k, t in themes.BUILTIN[st.theme].items()]
        tiles += [self.tile(k, t, cur, mine=True) for k, t in own.items() if t["theme"] == st.theme]

        def seg(values, sel, on):
            return ft.SegmentedButton(selected=[sel], show_selected_icon=False, on_change=lambda e: on(list(e.control.selected)[0]),
                                      segments=[ft.Segment(value=k, label=ft.Text(n, no_wrap=True)) for k, n in values.items()])
        self.box.controls = [
            self.head("Тема"), ft.Row([self.theme_tile(k, n) for k, n in themes.THEMES.items()], wrap=True, spacing=8, run_spacing=8),
            self.head("Режим"), seg(themes.MODES, st.mode, lambda v: self.set(mode=v)),
            self.head("Палитра"), ft.Row(tiles, wrap=True, spacing=8, run_spacing=8),
            ft.Row([ft.OutlinedButton("Своя палитра", icon=ft.Icons.PALETTE_OUTLINED, on_click=lambda e: self.edit()),
                    ft.TextButton("Загрузить из файла", icon=ft.Icons.FILE_OPEN_OUTLINED, on_click=lambda e: self.app._bg(self.load())),
                    *([ft.TextButton("Папка и памятка", icon=ft.Icons.FOLDER_OPEN, on_click=lambda e: os.startfile(str(themes.folder())))]
                      if os.name == "nt" else [])], wrap=True, spacing=6),
            *[ft.Text(f"Не прочиталась {b}", size=13, color=p["bad"]) for b in bad]]

    def theme_tile(self, key, name):
        """Плитка темы: крошечный экран, чтобы было видно, как всё расставлено."""
        st, p = self.app.cfg.settings, self.app.pal
        q, on, W, H = themes.palette(themes.get(key, st.palettes.get(key, "main")), self.app.dark_mode), key == st.theme, 156, 96

        def box(x, y, w, h, c, r=2):
            return cv.Rect(x, y, w, h, border_radius=r, paint=ft.Paint(color=c, style=ft.PaintingStyle.FILL))
        sh = [box(0, 0, W, H, q["ground"], 0)]
        if key == "workshop":
            for i, (x, y) in enumerate(((8, 14), (82, 14), (8, 55), (82, 55))):
                sh += [box(x, y, 66, 34, q["edge"]), box(x + 1, y + 1, 64, 32, q["card"] if i else q["ready"])]
                sh += [box(x + 7, y + 25 - 5 * n, 18, 3, (q["line"] if i else "#FFFFFF") if n < 3 else q["ghost"], 1.5) for n in range(4)]
                sh += [box(x + 34, y + 7, 16, 3, q["text"] if i else "#FFFFFF"), box(x + 34, y + 17, 22, 9, q["text"] if i else "#FFFFFF", 1)]
        elif key == "console":
            sh += [box(108, 10, 48, 86, q["card"], 0), box(0, 9, W, 1, q["text"], 0)]
            for n, k in enumerate((1.0, 0.7, 0.4, 0.85, 0.2)):
                y = 17 + n * 15
                sh += [box(7, y, 20, 3, q["text"]), box(34, y - 1, 16, 5, ("#B3261E", "#17703A")[n] if n < 2 else q["track"]),
                       box(58, y, 42, 2, q["ghost"]), box(58, y - 1, 42 * k, 4, q["line"]), box(7, y + 8, 93, 1, q["grid"], 0)]
            sh += [box(115, 17, 24, 4, q["text"]), box(115, 27, 34, 26, q["ground"])] + [box(124, 48 - 4 * n, 16, 2.6, q["line"], 1) for n in range(4)]
            sh += [box(115, 76, 34, 8, T.GREEN)]
        else:
            sh += T.background(q, W, H)
            for i, x in enumerate((8, 44, 80, 116)):
                w = 32
                sh.append(box(x, 14, w, 74, q["ready"] if i == 0 else T.alpha(q["card"], 0.9), 5))
                ink = "#FFFFFF" if i == 0 else q["text"]
                sh += [box(x + 6, 20, 14, 3, ink), box(x + 6, 70, 18, 9, ink, 1)]
                sh += [box(x + 8, 60 - 5 * n, 16, 3, ("#FFFFFF" if i == 0 else q["line"]) if n < 5 - i or i == 0 else q["ghost"], 1.5) for n in range(6)]
        return ft.Container(ft.Column([ft.Container(cv.Canvas(sh, width=W, height=H), border_radius=4, clip_behavior=ft.ClipBehavior.HARD_EDGE),
                                       ft.Row([ft.Text(name, size=14, font_family=p["font_b"] if on else p["font"], color=p["text"], expand=True),
                                               ft.Icon(ft.Icons.CHECK_ROUNDED, size=18, color=p["ok"], visible=on)], width=W, height=24)], spacing=4),
                            padding=5, border_radius=6, ink=True, on_click=lambda e: self.set(theme=key),
                            border=ft.Border.all(2, p["ok"] if on else "#00000000"))

    def set(self, theme=None, mode=None):
        st = self.app.cfg.settings
        st.theme, st.mode = theme or st.theme, mode or st.mode
        self.apply()

    def apply(self):
        self.app.cfg.save()
        self.app.restyle()
        self.fill()
        if self.dlg:
            self.dlg.bgcolor = self.app.pal["glass_solid"]
            self.dlg.title.color = self.app.pal["text"]
        self.page.update()

    def head(self, text):
        return ft.Text(text, size=16, font_family=self.app.pal["font_b"], color=self.app.pal["text"])

    def tile(self, key, t, cur, mine=False):
        """Плитка: маленькая карточка в цветах палитры."""
        p, q = self.app.pal, themes.palette(t, self.app.dark_mode)
        c = q
        r = min(10, q["radius"])
        bars = ft.Column([ft.Container(width=w, height=4, border_radius=2, bgcolor=col) for w, col in
                          ((16, c["ghost"]), (24, c["ghost"]), (30, c["line"]), (30, c["line"]), (24, c["line"]))],
                         spacing=2, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        mini = ft.Container(ft.Row([bars, ft.Text("61%", size=22 if t["theme"] == "workshop" else 16, font_family=q["font_num"], color=c["text"])], spacing=8,
                                   alignment=ft.MainAxisAlignment.CENTER),
                            bgcolor=T.alpha(c["card"], q["card_alpha"]), border=ft.Border.all(1, c["edge"]), border_radius=r, height=52)
        name = ft.Text(t["name"], size=13, font_family=p["font_b"] if key == cur else p["font"], color=p["text"], no_wrap=True,
                       overflow=ft.TextOverflow.ELLIPSIS, expand=True, tooltip=f"Автор: {t['author']}" if t.get("author") else None)
        foot = [name]
        if mine:
            foot.append(ft.PopupMenuButton(icon=ft.Icons.MORE_VERT, icon_size=18, icon_color=p["muted"], width=28, height=28, padding=0,
                                           tooltip="Изменить, поделиться, удалить", items=[
                ft.PopupMenuItem("Изменить", icon=ft.Icons.EDIT_OUTLINED, on_click=lambda e: self.edit(key)),
                ft.PopupMenuItem("Поделиться файлом", icon=ft.Icons.IOS_SHARE, on_click=lambda e: self.app._bg(self.share(t))),
                ft.PopupMenuItem("Удалить", icon=ft.Icons.DELETE_OUTLINE, on_click=lambda e: self.remove(key, t))]))
        elif key == cur:
            foot.append(ft.Icon(ft.Icons.CHECK_ROUNDED, size=18, color=p["ok"]))
        return ft.Container(ft.Column([ft.Container(mini, bgcolor=c["ground"], padding=7, border_radius=4),
                                       ft.Row(foot, spacing=2, height=28)], spacing=4),
                            width=108, padding=4, border_radius=6, ink=True, on_click=lambda e: self.choose(key),
                            border=ft.Border.all(2, p["ok"] if key == cur else "#00000000"))

    def choose(self, key):
        st = self.app.cfg.settings
        st.palettes[st.theme] = key
        self.apply()

    def remove(self, key, t):
        def yes(_):
            themes.delete(key)
            self.app.close()
            if self.app.cfg.settings.palettes.get(t["theme"]) == key:
                self.choose("main")
            else:
                self.fill()
                self.page.update()
        self.page.show_dialog(self.app._dialog("Удалить палитру?", ft.Text(f"«{t['name']}» исчезнет с этого компьютера. Вернуть её можно будет только из файла.", width=360),
                                               [ft.TextButton("Отмена", on_click=lambda e: self.app.close()), ft.FilledButton("Удалить", on_click=yes)]))

    async def load(self):
        files = await self.app.file_picker.pick_files(dialog_title="Выберите файл палитры", allowed_extensions=["json"])
        if not files:
            return
        try:
            pal = themes.read(files[0].path)
            key = themes.save(pal)
        except (ValueError, OSError) as e:
            self.app.toast(f"Палитра не загружена: {e}")
            return
        self.app.cfg.settings.theme = pal["theme"]
        self.choose(key)

    async def share(self, t):
        path = await self.app.file_picker.save_file(dialog_title="Куда сохранить палитру", file_name=f"{t['name']}.json")
        if not path:
            return
        path = path if path.lower().endswith(".json") else path + ".json"
        try:
            import json
            Path(path).write_text(json.dumps(themes.to_file(t), ensure_ascii=False, indent=2), encoding="utf-8")
            self.app.toast(f"Палитра сохранена: {path}. Отправьте этот файл кому угодно")
        except OSError as e:
            self.app.toast(f"Не получилось сохранить: {e}")

    # ---------- своя палитра ----------
    def edit(self, key=""):
        st = self.app.cfg.settings
        src = themes.get(st.theme, key or st.palettes.get(st.theme, "main"))
        self.key = key
        self.t = {"name": src["name"] if key else "Моя палитра", "author": src.get("author", ""), "theme": src["theme"],
                  "colors": {m: dict(c) for m, c in src["colors"].items()}}
        self.m = "dark" if self.app.dark_mode else "light"      # какой вариант правим сейчас
        self.sel = "line"
        p = self.app.pal
        self.stage = ft.Container(width=430, height=330, border_radius=6, clip_behavior=ft.ClipBehavior.HARD_EDGE)
        self.warn = ft.Text(size=13, color=p["bad"], visible=False)
        self.name = ft.TextField(label="Название", value=self.t["name"], max_length=40, width=210, dense=True)
        self.author = ft.TextField(label="Автор", value=self.t["author"], hint_text="можно не писать", max_length=40, width=210, dense=True)
        self.variant = ft.SegmentedButton(selected=[self.m], show_selected_icon=False, on_change=self.set_variant, segments=[
            ft.Segment(value="dark", label=ft.Text("Тёмный режим", no_wrap=True)), ft.Segment(value="light", label=ft.Text("Светлый режим", no_wrap=True))])
        self.rows = {k: self.row(k, n, w) for k, n, w in themes.COLORS}
        self.sliders = [ft.Slider(min=0, max=m, label=lbl, height=30, on_change=self.slide, expand=True)
                        for m, lbl in ((360, "{value}"), (100, "{value}%"), (100, "{value}%"))]
        self.sel_txt = ft.Text(size=14, font_family=p["font_b"], color=p["text"])
        left = ft.Column([
            self.variant, self.stage, self.warn, self.sel_txt,
            *[ft.Row([ft.Text(n, size=13, width=100, color=p["muted"]), s], spacing=4) for n, s in zip(("Оттенок", "Насыщенность", "Яркость"), self.sliders)],
            ft.Row([self.name, self.author], spacing=10)], spacing=8, width=430)
        right = ft.Column([
            ft.Text("Наведите курсор на строку: это место загорится на примере. Нажмите, чтобы менять ползунками.", size=13, color=p["muted"]),
            *[r["box"] for r in self.rows.values()],
            ft.Text("Не меняется никогда: красный — беда, оранжевый — нагрев, зелёная карточка — можно снимать.",
                    size=13, color=p["muted"])], spacing=4, width=400)
        self.page.show_dialog(self.app._dialog(f"Своя палитра для темы «{themes.THEMES[self.t['theme']]}»", ft.Column([ft.Row([left, right], spacing=24, wrap=True, run_spacing=16,
                                                                            vertical_alignment=ft.CrossAxisAlignment.START)],
                                                                     width=min(860, self.app.win[0] - 90), height=min(640, self.app.win[1] - 190),
                                                                     scroll=ft.ScrollMode.AUTO),
                                               [ft.TextButton("Отмена", on_click=lambda e: self.app.close()),
                                                ft.FilledButton("Сохранить и включить", on_click=self.save)]))
        self.select(self.sel)

    def row(self, key, title, what):
        p = self.app.pal
        sw = ft.Container(width=30, height=30, border_radius=4, border=ft.Border.all(1, p["muted"]), bgcolor=self.c[key])
        hexf = ft.TextField(value=self.c[key], width=104, dense=True, text_size=13, content_padding=ft.Padding(8, 8, 8, 8),
                            on_change=lambda e: self.typed(key, e.control.value), on_focus=lambda e: self.select(key))
        box = ft.Container(ft.Row([sw, ft.Column([ft.Text(title, size=14, font_family=p["font_b"], color=p["text"]),
                                                  ft.Text(what, size=12, color=p["muted"])], spacing=0, expand=True), hexf], spacing=10),
                           padding=ft.Padding(6, 5, 6, 5), border_radius=4, on_click=lambda e: self.select(key),
                           on_hover=lambda e: self.preview(key if e.data is True or str(e.data).lower() == "true" else None))
        return {"box": box, "sw": sw, "hex": hexf, "title": title}

    def preview(self, blink=None, update=True):
        """Пример карточки. blink — ключ цвета, место которого надо подсветить."""
        p = themes.palette(self.t, self.m == "dark")
        if blink:                       # производные цвета не трогаем: загореться должно только само место
            p[blink] = BLINK
        now = time.time()

        def demo(kind, name, view, w, h, **state):
            card = kind(PrinterEntry(hostname="demo", ip="", name=name, place="У окна"), p, lambda c: None, lambda c: None, Settings())
            card.root.on_click = card.root.on_hover = None      # это картинка, а не настоящая карточка
            card.modules = {"camera": True}
            card.set_size(w, h)
            card.apply(PrinterState(online=True, nozzle=220, nozzle_target=220, bed=60, bed_target=60, left_s=9840, file="primer 4.gcode", **state), view, 35, now - 2)
            card.draw(now)
            return card
        printing = dict(progress=0.61, layer=61, total_layers=100)
        if p["style"] == "console":
            row = demo(ConsoleRow, "K1 Max", "print", 430, 84, **printing)
            row.selected = True
            row.paint()
            art = PartArt(p, Settings())
            art.state, art.view, art.t0 = row.state, "print", now - 2
            art.set_size(180, 150)
            art.draw(now)
            side = ft.Container(ft.Row([ft.Container(art.root, bgcolor=p["ground"], border_radius=3),
                                        ft.Column([ft.Text("61%", size=44, font_family=p["font_num"], color=p["text"]), ft.Text("Панель справа", size=14, color=p["muted"])], spacing=0)],
                                       spacing=16), bgcolor=p["card"], padding=12, width=430)
            pic = ft.Column([row.root, demo(ConsoleRow, "Ender", "pause", 430, 62, progress=0.3).root, side], spacing=0)
        else:
            glass = p["style"] == "glass"
            card = demo(GlassCard, "K1 Max", "print", 250, 312, **printing) if glass else demo(PrinterCard, "K1 Max", "print", 390, 270, **printing)
            if blink == "edge":
                card.root.border = ft.Border.all(4, BLINK)              # тонкую рамку иначе не заметить
            pic = ft.Container(card.root, left=90 if glass else 20, top=9 if glass else 30, ignore_interactions=True)
        self.stage.bgcolor = p["ground"]
        self.stage.content = ft.Container(pic, ignore_interactions=True) if p["style"] == "console" else \
            ft.Stack([cv.Canvas(T.background(p, 430, 330), width=430, height=330), pic])
        c = self.c
        faults = [n for k, n in (("text", "главный текст"), ("muted", "тихий текст")) if themes.contrast(c[k], c["card"]) < 4.5]
        self.warn.visible, self.warn.value = bool(faults), f"Плохо читается на карточке: {', '.join(faults)}. Сделайте светлее или темнее"
        if update:
            try:
                self.stage.update()
                self.warn.update()
            except Exception:
                pass

    def select(self, key):
        self.sel = key
        p = self.app.pal
        for k, r in self.rows.items():
            r["box"].bgcolor = p["pill"] if k == key else None
        self.sel_txt.value = f"Меняем: {self.rows[key]['title']}"
        self.to_sliders()
        self.preview(update=False)
        self.page.update()

    def to_sliders(self):
        h, s, v = colorsys.rgb_to_hsv(*(x / 255 for x in themes.rgb(self.c[self.sel])))
        for sl, val in zip(self.sliders, (h * 360, s * 100, v * 100)):
            sl.value = round(val)

    def put(self, key, color):
        self.c[key] = color
        self.rows[key]["sw"].bgcolor = color

    def slide(self, e):
        h, s, v = (sl.value for sl in self.sliders)
        color = "#" + "".join(f"{round(x * 255):02X}" for x in colorsys.hsv_to_rgb(h / 360, s / 100, v / 100))
        self.put(self.sel, color)
        self.rows[self.sel]["hex"].value, self.rows[self.sel]["hex"].border_color = color, None
        self.preview(update=False)
        self.page.update()

    def typed(self, key, value):
        value = "#" + value.strip().lstrip("#")
        ok = bool(themes.HEX.match(value))
        self.rows[key]["hex"].border_color = None if ok else self.app.pal["bad"]
        if ok:
            self.put(key, value.upper())
            self.sel = key
            self.to_sliders()
            self.preview(update=False)
        self.page.update()

    @property
    def c(self) -> dict:
        return self.t["colors"][self.m]

    def set_variant(self, e):
        self.m = list(e.control.selected)[0]
        for k, r in self.rows.items():
            r["sw"].bgcolor, r["hex"].value, r["hex"].border_color = self.c[k], self.c[k], None
        self.select(self.sel)

    def save(self, e):
        self.t["name"] = (self.name.value or "").strip() or "Моя палитра"
        self.t["author"] = (self.author.value or "").strip()
        try:
            key = themes.save(themes.check(themes.to_file(self.t)), self.key)
        except (ValueError, OSError) as ex:
            log.warning("Палитра не сохранена: %s", ex)
            self.app.toast(f"Не получилось сохранить: {ex}")
            return
        self.app.close()
        self.choose(key)
        self.app.toast(f"Палитра «{self.t['name']}» сохранена и включена")
