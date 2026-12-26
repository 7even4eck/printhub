"""Внешний вид в настройках (тема, оформление, палитра) и два редактора: своё оформление и своя палитра."""
import colorsys
import json
import logging
import os
import time
from pathlib import Path

import flet as ft
import flet.canvas as cv

from .. import looks
from ..config import PrinterEntry, Settings
from ..creality import PrinterState
from ..paths import real
from . import theme as T
from .card import GlassCard, PartArt, PrinterCard
from .console_view import ConsoleRow

log = logging.getLogger("printhub.ui.look")
BLINK = "#FF00C8"      # таким цветом на примере загорается место, которое красит строка


class LookView:
    def __init__(self, app):
        self.app, self.page = app, app.page

    # ---------- раздел в настройках ----------
    def section(self) -> ft.Column:
        """Тема, оформление и палитра. Применяются сразу, чтобы видеть результат."""
        self.box = ft.Column(spacing=10, tight=True)
        self.dlg = None                 # окно настроек: его цвета меняем сразу
        self.fill()
        return self.box

    def fill(self):
        st, p = self.app.cfg.settings, self.app.pal
        base = looks.BASE[looks.get_look(st.look)["layout"]]
        cur = st.palettes.get(st.look, "main")
        own_looks, bad = looks.own("looks")
        own_pals, bad2 = looks.own("palettes")
        look_tiles = [self.look_tile(k, d) for k, d in looks.LOOKS.items()] + [self.look_tile(k, d, mine=True) for k, d in own_looks.items()]
        tiles = [self.tile(k, t, cur) for k, t in looks.BUILTIN[base].items()]
        tiles += [self.tile(k, t, cur, mine=True) for k, t in own_pals.items() if t["look"] == base]

        def seg(values, sel, on):
            return ft.SegmentedButton(selected=[sel], show_selected_icon=False, on_change=lambda e: on(list(e.control.selected)[0]),
                                      segments=[ft.Segment(value=k, label=ft.Text(n, no_wrap=True)) for k, n in values.items()])
        self.box.controls = [
            self.head("Тема"), seg(looks.THEMES, st.theme, lambda v: self.set(theme=v)),
            self.head("Оформление"), ft.Row(look_tiles + [self.plus("looks", 160, 96)], wrap=True, spacing=8, run_spacing=8),
            self.head("Цветовая палитра"), ft.Row(tiles + [self.plus("palettes", 100, 66)], wrap=True, spacing=8, run_spacing=8),
            *[ft.Text(f"Не прочитался файл {b}", size=13, color=p["bad"]) for b in bad + bad2]]

    def plus(self, kind, w, h):
        """Плитка «плюс» в конце ряда: создать в редакторе или взять из файла."""
        p = self.app.pal
        what = "оформление" if kind == "looks" else "палитру"
        items = [ft.PopupMenuItem("Создать в редакторе", icon=ft.Icons.TUNE if kind == "looks" else ft.Icons.PALETTE_OUTLINED,
                                  on_click=lambda e: self.edit_look() if kind == "looks" else self.edit()),
                 ft.PopupMenuItem("Добавить из файла", icon=ft.Icons.FILE_OPEN_OUTLINED, on_click=lambda e: self.app._bg(self.load()))]
        if os.name == "nt":
            items.append(ft.PopupMenuItem("Открыть папку с памяткой", icon=ft.Icons.FOLDER_OPEN,
                                          on_click=lambda e: os.startfile(real(looks.folder(kind)))))
        face = ft.Column([ft.Container(ft.Icon(ft.Icons.ADD_ROUNDED, size=34, color=p["text"]), width=w, height=h, border_radius=4,
                                       alignment=ft.Alignment.CENTER, bgcolor=p["pill"], border=ft.Border.all(1, p["edge"])),
                          ft.Container(ft.Text("Добавить", size=13, color=p["text"]), height=24 if kind == "looks" else 28,
                                       alignment=ft.Alignment.CENTER_LEFT)], spacing=4, tight=True)
        return ft.Container(ft.PopupMenuButton(content=face, items=items, tooltip=f"Добавить {what}", padding=0),
                            padding=7 if kind == "looks" else 6, width=w + (14 if kind == "looks" else 12))

    def menu(self, edit, item, key):
        return ft.PopupMenuButton(icon=ft.Icons.MORE_VERT, icon_size=18, icon_color=self.app.pal["muted"], width=28, height=24, padding=0,
                                  tooltip="Изменить, поделиться, удалить", items=[
            ft.PopupMenuItem("Изменить", icon=ft.Icons.EDIT_OUTLINED, on_click=lambda e: edit(key)),
            ft.PopupMenuItem("Поделиться файлом", icon=ft.Icons.IOS_SHARE, on_click=lambda e: self.app._bg(self.share(item))),
            ft.PopupMenuItem("Удалить", icon=ft.Icons.DELETE_OUTLINE, on_click=lambda e: self.remove(key, item))])

    def screen(self, d, pal, W=160, H=96):
        """Крошечный экран: как всё расставлено в этом оформлении."""
        q, rad = looks.palette(pal, self.app.is_dark, d), d["radius"]

        def box(x, y, w, h, c, r=2):
            return cv.Rect(x, y, w, h, border_radius=r, paint=ft.Paint(color=c, style=ft.PaintingStyle.FILL))
        sh = [box(0, 0, W, H, q["ground"], 0)]
        if d["background"] == "hotend":
            sh += T.background(q, W, H)
        elif d["background"] == "grid":
            sh += [box(x, 0, 1, H, q["grid"], 0) for x in range(10, W, 12)] + [box(0, y, W, 1, q["grid"], 0) for y in range(10, H, 12)]
        elif d["background"] == "dots":
            sh += [box(x, y, 2, 2, q["grid"], 1) for x in range(6, W, 9) for y in range(6, H, 9)]
        card = T.alpha(q["card"], q["card_alpha"])
        if d["layout"] == "cards":
            r = rad * 0.35
            for i, (x, y) in enumerate(((8, 14), (83, 14), (8, 55), (83, 55))):
                ink = q["text"] if i else "#FFFFFF"
                if i:
                    sh.append(cv.Rect(x, y, 69, 34, border_radius=r, paint=ft.Paint(color=q["edge"], stroke_width=max(0.6, d["border"] * 0.6), style=ft.PaintingStyle.STROKE)))
                sh.append(box(x, y, 69, 34, card if i else q["ready"], r))
                sh += [box(x + 8, y + 25 - 5 * n, 18, 3, (q["line"] if i else "#FFFFFF") if n < 3 else q["ghost"], 1.5) for n in range(4)]
                sh += [box(x + 36, y + 7, 16, 3, ink), box(x + 36, y + 17, 22, 9, ink, 1)]
        elif d["layout"] == "rows":
            sh += [box(108, 10, 52, 86, card, 0), box(0, 9, W, 1, q["text"], 0)]
            for n, k in enumerate((1.0, 0.7, 0.4, 0.85, 0.2)):
                y = 17 + n * 15
                sh += [box(7, y, 20, 3, q["text"]), box(34, y - 1, 16, 5, ("#B3261E", "#17703A")[n] if n < 2 else q["track"], min(2.5, rad / 3)),
                       box(58, y, 42, 2, q["ghost"]), box(58, y - 1, 42 * k, 4, q["line"]), box(7, y + 8, 93, 1, q["grid"], 0)]
            sh += [box(115, 17, 24, 4, q["text"]), box(115, 27, 38, 26, q["ground"], rad * 0.3)] + [box(126, 48 - 4 * n, 16, 2.6, q["line"], 1) for n in range(4)]
            sh += [box(115, 76, 38, 8, T.GREEN, min(4, rad * 0.3))]
        else:
            for i, x in enumerate((8, 45, 82, 119)):
                ink = "#FFFFFF" if i == 0 else q["text"]
                sh.append(box(x, 14, 33, 74, q["ready"] if i == 0 else T.alpha(q["card"], max(0.55, q["card_alpha"])), rad * 0.3))
                sh += [box(x + 6, 20, 14, 3, ink), box(x + 6, 70, 18, 9, ink, 1)]
                sh += [box(x + 8, 60 - 5 * n, 16, 3, ("#FFFFFF" if i == 0 else q["line"]) if n < 5 - i or i == 0 else q["ghost"], 1.5) for n in range(6)]
        return ft.Container(cv.Canvas(sh, width=W, height=H), width=W, height=H, border_radius=4, clip_behavior=ft.ClipBehavior.HARD_EDGE)

    def look_tile(self, key, d, mine=False):
        st, p, on = self.app.cfg.settings, self.app.pal, key == self.app.cfg.settings.look
        pal = looks.get(looks.BASE[d["layout"]], st.palettes.get(key, "main"))
        foot = [ft.Text(d["name"], size=13, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS, font_family=p["font_b"] if on else p["font"],
                        color=p["text"], expand=True, tooltip=f"Автор: {d['author']}" if d.get("author") else None)]
        if mine:
            foot.append(self.menu(self.edit_look, d, key))
        elif on:
            foot.append(ft.Icon(ft.Icons.CHECK_ROUNDED, size=18, color=p["ok"]))
        return ft.Container(ft.Column([self.screen(d, pal), ft.Row(foot, width=160, height=24, spacing=2)], spacing=4),
                            padding=5, border_radius=6, ink=True, on_click=lambda e: self.set(look=key),
                            border=ft.Border.all(2, p["ok"] if on else "#00000000"))

    def set(self, theme=None, look=None):
        st = self.app.cfg.settings
        st.theme, st.look = theme or st.theme, look or st.look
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
        p, q = self.app.pal, looks.palette(t, self.app.is_dark, looks.get_look(self.app.cfg.settings.look))
        c = q
        r = min(10, q["radius"])
        bars = ft.Column([ft.Container(width=w, height=4, border_radius=2, bgcolor=col) for w, col in
                          ((16, c["ghost"]), (24, c["ghost"]), (30, c["line"]), (30, c["line"]), (24, c["line"]))],
                         spacing=2, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        mini = ft.Container(ft.Row([bars, ft.Text("61%", size=22 if q["digit"] < 0.5 else 16, font_family=q["font_num"], color=c["text"])], spacing=8,
                                   alignment=ft.MainAxisAlignment.CENTER),
                            bgcolor=T.alpha(c["card"], q["card_alpha"]), border=ft.Border.all(1, c["edge"]), border_radius=r, height=52)
        name = ft.Text(t["name"], size=13, font_family=p["font_b"] if key == cur else p["font"], color=p["text"], no_wrap=True,
                       overflow=ft.TextOverflow.ELLIPSIS, expand=True, tooltip=f"Автор: {t['author']}" if t.get("author") else None)
        foot = [name]
        if mine:
            foot.append(self.menu(self.edit, t, key))
        elif key == cur:
            foot.append(ft.Icon(ft.Icons.CHECK_ROUNDED, size=18, color=p["ok"]))
        return ft.Container(ft.Column([ft.Container(mini, bgcolor=c["ground"], padding=7, border_radius=4),
                                       ft.Row(foot, spacing=2, height=28)], spacing=4),
                            width=108, padding=4, border_radius=6, ink=True, on_click=lambda e: self.choose(key),
                            border=ft.Border.all(2, p["ok"] if key == cur else "#00000000"))

    def choose(self, key):
        st = self.app.cfg.settings
        st.palettes[st.look] = key
        self.apply()

    def remove(self, key, item):
        kind = looks.kind_of(item)

        def yes(_):
            looks.delete(kind, key)
            self.app.close()
            st = self.app.cfg.settings
            if kind == "looks":
                st.palettes.pop(key, None)
                if st.look == key:
                    st.look = "workshop"
            else:
                st.palettes = {k: v for k, v in st.palettes.items() if v != key}
            self.apply()
        self.page.show_dialog(self.app._dialog("Удалить оформление?" if kind == "looks" else "Удалить палитру?", ft.Text(
            f"«{item['name']}» исчезнет с этого компьютера. Вернуть можно будет только из файла.", width=360),
            [ft.TextButton("Отмена", on_click=lambda e: self.app.close()), ft.FilledButton("Удалить", on_click=yes)]))

    async def load(self):
        """Файл сам говорит, что в нём: оформление или палитра. Каким плюсиком открыли, неважно."""
        files = await self.app.file_picker.pick_files(dialog_title="Выберите файл оформления или палитры", allowed_extensions=["json"])
        if files:
            self.add_file(files[0].path)

    def add_file(self, path):
        try:
            item = looks.read(path)
            key = looks.save(item)
        except (ValueError, OSError) as e:
            self.app.toast(f"Файл не добавлен: {e}")
            return
        st = self.app.cfg.settings
        if looks.kind_of(item) == "looks":
            self.set(look=key)
            self.app.toast(f"Добавлено оформление «{item['name']}»")
            return
        if looks.BASE[looks.get_look(st.look)["layout"]] != item["look"]:
            st.look = item["look"]                  # палитра сделана для другой расстановки: показываем её там
        self.choose(key)
        self.app.toast(f"Добавлена палитра «{item['name']}» для оформления «{looks.get_look(st.look)['name']}»")

    async def share(self, item):
        path = await self.app.file_picker.save_file(dialog_title="Куда сохранить файл", file_name=f"{item['name']}.json")
        if not path:
            return
        path = path if path.lower().endswith(".json") else path + ".json"
        try:
            Path(path).write_text(json.dumps(looks.to_file(item), ensure_ascii=False, indent=2), encoding="utf-8")
            self.app.toast(f"Сохранено: {path}. Отправьте этот файл кому угодно")
        except OSError as e:
            self.app.toast(f"Не получилось сохранить: {e}")

    # ---------- своё оформление ----------
    def edit_look(self, key=""):
        st, p = self.app.cfg.settings, self.app.pal
        src = looks.get_look(key or st.look)
        d = dict(src, name=src["name"] if key else "Моё оформление", author=src.get("author", ""))
        stage = ft.Container(width=430, height=330, border_radius=6, clip_behavior=ft.ClipBehavior.HARD_EDGE)
        mini = ft.Container()
        name = ft.TextField(label="Название", value=d["name"], max_length=40, width=210, dense=True)
        author = ft.TextField(label="Автор", value=d["author"], hint_text="можно не писать", max_length=40, width=210, dense=True)
        hint = ft.Text(size=13, color=p["muted"])

        def pal():
            return looks.get(looks.BASE[d["layout"]], st.palettes.get(key or st.look, "main"))

        def show(update=True):
            self.render(stage, looks.palette(pal(), self.app.is_dark, d))
            mini.content = self.screen(d, pal())
            hint.value = looks.LAYOUTS[d["layout"]][1]
            if update:
                self.page.update()

        def pick(field, values):
            def on(e):
                d[field] = list(e.control.selected)[0]
                show()
            return ft.SegmentedButton(selected=[d[field]], show_selected_icon=False, on_change=on, segments=[
                ft.Segment(value=k, label=ft.Text(v if isinstance(v, str) else v[0], size=13, no_wrap=True)) for k, v in values.items()])

        def slider(field, unit, note):
            lo, hi, title = looks.NUMBERS[field]
            val = ft.Text(f"{d[field]}{unit}", size=14, font_family=p["font_b"], color=p["text"], width=44)

            def on(e):
                d[field] = round(e.control.value)
                val.value = f"{d[field]}{unit}"
                show()
            return ft.Column([part(title, note), ft.Row([ft.Slider(min=lo, max=hi, value=d[field], expand=True, height=28, on_change=on), val], spacing=4)], spacing=0)

        def part(title, note):
            return ft.Column([ft.Text(title, size=14, font_family=p["font_b"], color=p["text"]), ft.Text(note, size=12, color=p["muted"])], spacing=0)

        def save(_):
            d["name"], d["author"] = (name.value or "").strip() or "Моё оформление", (author.value or "").strip()
            try:
                new = looks.save(looks.check(looks.to_file(d)), key)
            except (ValueError, OSError) as ex:
                log.warning("Оформление не сохранено: %s", ex)
                self.app.toast(f"Не получилось сохранить: {ex}")
                return
            if not key and looks.get_look(st.look)["layout"] == d["layout"] and st.look in st.palettes:
                st.palettes[new] = st.palettes[st.look]                 # цвета остаются те же, что на примере
            self.app.close()
            self.set(look=new)
            self.app.toast(f"Оформление «{d['name']}» сохранено и включено")

        left = ft.Column([stage, ft.Row([mini, ft.Column([ft.Text("Так расставится главный экран", size=14, font_family=p["font_b"], color=p["text"]), hint],
                                                          spacing=2, expand=True)], spacing=12, width=430),
                          ft.Row([name, author], spacing=10)], spacing=12, width=430)
        right = ft.Column([
            part("Расстановка", "Как стоят принтеры на главном экране"), pick("layout", looks.LAYOUTS),
            part("Фон", "Рисунок позади карточек. Его цвет задаёт палитра"), pick("background", looks.BACKGROUNDS),
            part("Шрифт", "Меняется во всей программе, вместе с окнами"), pick("font", looks.FONT_SETS),
            slider("radius", "", "Углы карточек, окон и кнопок"),
            slider("glass", "%", "Насколько фон виден сквозь карточки. Больше 0: матовое стекло"),
            slider("border", "", "Толщина контура карточек"),
            ft.Text("Цвета выбираются отдельно: у палитр в настройках свой плюсик.", size=13, color=p["muted"])], spacing=9, width=410)
        show(update=False)
        self.page.show_dialog(self.app._dialog("Своё оформление", self.two(left, right),
                                               [ft.TextButton("Отмена", on_click=lambda e: self.app.close()), ft.FilledButton("Сохранить и включить", on_click=save)]))

    def two(self, left, right):
        return ft.Column([ft.Row([left, right], spacing=24, wrap=True, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)],
                         width=min(870, self.app.win[0] - 90), height=min(640, self.app.win[1] - 190), scroll=ft.ScrollMode.AUTO)

    # ---------- своя палитра ----------
    def edit(self, key=""):
        st = self.app.cfg.settings
        self.d = looks.get_look(st.look)
        src = looks.get(looks.BASE[self.d["layout"]], key or st.palettes.get(st.look, "main"))
        self.key = key
        self.t = {"name": src["name"] if key else "Моя палитра", "author": src.get("author", ""), "look": src["look"],
                  "colors": {m: dict(c) for m, c in src["colors"].items()}}
        self.m = "dark" if self.app.is_dark else "light"      # какой вариант правим сейчас
        self.sel = "line"
        p = self.app.pal
        self.stage = ft.Container(width=430, height=330, border_radius=6, clip_behavior=ft.ClipBehavior.HARD_EDGE)
        self.warn = ft.Text(size=13, color=p["bad"], visible=False)
        self.name = ft.TextField(label="Название", value=self.t["name"], max_length=40, width=210, dense=True)
        self.author = ft.TextField(label="Автор", value=self.t["author"], hint_text="можно не писать", max_length=40, width=210, dense=True)
        self.variant = ft.SegmentedButton(selected=[self.m], show_selected_icon=False, on_change=self.set_variant, segments=[
            ft.Segment(value="dark", label=ft.Text("Тёмная тема", no_wrap=True)), ft.Segment(value="light", label=ft.Text("Светлая тема", no_wrap=True))])
        self.rows = {k: self.row(k, n, w) for k, n, w in looks.COLORS}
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
        self.page.show_dialog(self.app._dialog(f"Своя палитра для оформления «{self.d['name']}»", self.two(left, right),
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
        p = looks.palette(self.t, self.m == "dark", self.d)
        if blink:                       # производные цвета не трогаем: загореться должно только само место
            p[blink] = BLINK
        self.render(self.stage, p, blink)
        c = self.c
        faults = [n for k, n in (("text", "главный текст"), ("muted", "тихий текст")) if looks.contrast(c[k], c["card"]) < 4.5]
        self.warn.visible, self.warn.value = bool(faults), f"Плохо читается на карточке: {', '.join(faults)}. Сделайте светлее или темнее"
        if update:
            try:
                self.stage.update()
                self.warn.update()
            except Exception:
                pass

    @staticmethod
    def render(stage, p, blink=None):
        """Пример: карточка (или строки с панелью) в палитре p."""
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
        if p["layout"] == "rows":
            row = demo(ConsoleRow, "K1 Max", "print", 430, 84, **printing)
            row.selected = True
            row.paint()
            art = PartArt(p, Settings())
            art.state, art.view, art.t0 = row.state, "print", now - 2
            art.set_size(180, 150)
            art.draw(now)
            side = ft.Container(ft.Row([ft.Container(art.root, bgcolor=p["ground"], border_radius=min(20, p["radius"])),
                                        ft.Column([ft.Text("61%", size=44, font_family=p["font_num"], color=p["text"]), ft.Text("Панель справа", size=14, color=p["muted"])], spacing=0)],
                                       spacing=16), bgcolor=T.alpha(p["card"], p["card_alpha"]), padding=12, width=430)
            pic = ft.Column([row.root, demo(ConsoleRow, "Ender", "pause", 430, 62, progress=0.3).root, side], spacing=0)
        else:
            glass = p["layout"] == "tall"
            card = demo(GlassCard, "K1 Max", "print", 250, 312, **printing) if glass else demo(PrinterCard, "K1 Max", "print", 390, 270, **printing)
            if blink == "edge":
                card.root.border = ft.Border.all(4, BLINK)              # тонкую рамку иначе не заметить
            pic = ft.Container(card.root, padding=ft.Padding(90, 9, 0, 0) if glass else ft.Padding(20, 30, 0, 0))
        stage.bgcolor = p["ground"]
        stage.content = ft.Stack([cv.Canvas(T.background(p, 430, 330), width=430, height=330), ft.Container(pic, ignore_interactions=True)])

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
        h, s, v = colorsys.rgb_to_hsv(*(x / 255 for x in looks.rgb(self.c[self.sel])))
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
        ok = bool(looks.HEX.match(value))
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
            key = looks.save(looks.check(looks.to_file(self.t)), self.key)
        except (ValueError, OSError) as ex:
            log.warning("Палитра не сохранена: %s", ex)
            self.app.toast(f"Не получилось сохранить: {ex}")
            return
        self.app.close()
        self.choose(key)
        self.app.toast(f"Палитра «{self.t['name']}» сохранена и включена")
