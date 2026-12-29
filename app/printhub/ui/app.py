"""Главное окно PrintHub: сетка карточек, диалоги, уведомления, автопоиск."""
import asyncio
import logging
import os
import sys
import threading
import time
import urllib.request
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import flet as ft
import flet.canvas as cv

from ..config import Config, PrinterEntry
from .. import creality, looks, previews
from ..anycubic import AnycubicPrinter, material_of, read_paints
from ..camera import CameraServer
from ..creality import CrealityPrinter
from ..discovery import candidate_networks, describe as describe_nets, identify, scan
from .. import manual
from ..netinfo import mac_for
from ..reach import examine, general
from ..notify import system_notify
from ..sorting import KEYS, PLASTICS, arrange, describe
from .. import autostart, instance, taskbar
from ..tray import Tray, quiet_text
from ..paths import assets_dir
from ..archive import Archive, safe as safe_name
from . import theme as T
from .camera_view import CameraView, make_player
from .control_view import ControlView
from .look_view import LookView
from .buttons import bed_icon, button, nozzle_icon
from .card import GlassCard, PrinterCard, fmt_time
from .console_view import PANEL, ROW_MAX, ROW_MIN, ConsolePanel, ConsoleRow, header_row
from .about_view import AboutView
from .restore_view import RestoreView
from .hint import CardHint, FileHint
from .logo import logo
from .mascot import MASCOTS, MOODS, Mascot, mood_of
from .layout import GAP, HEAD, columns, grouped, headline, side_by_side, tile

log = logging.getLogger("printhub.ui")
PAD = 32               # поля окна


class Slot:
    """Один принтер: запись в настройках + драйвер + карточка + память о последней печати."""

    def __init__(self, entry: PrinterEntry):
        self.entry = entry
        self.driver: CrealityPrinter | AnycubicPrinter | None = None
        self.card: PrinterCard | None = None
        self.prev_phase = None
        self.job_done = False        # печать закончилась, ждём «можно снимать»
        self.done_at = 0.0
        self.ready_notified = False
        self.dismissed = False       # пользователь нажал «Деталь снята»
        self.view = "offline"
        self.paints = {}             # файл → какие пластики ему нужны (знаем для загруженных отсюда)
        self.downloading = False
        self.filament = None         # мастера «вытянуть» и «заправить»
        self.heat_touch = 0.0        # когда последний раз управляли вручную: забытый нагрев выключаем сами
        self.print_temp = 0          # температура сопла в последней печати
        self.own_light = False       # своя лампа: что мы включали в последний раз
        self.picture_lock = asyncio.Lock()
        self.mac_tried_at = 0.0      # когда последний раз пытались узнать MAC
        self.trouble, self.trouble_at = None, 0.0      # почему нет связи (reach.Verdict) и когда проверяли

    @property
    def plastic(self):
        """Цвет пластика: выбранный человеком, иначе из заправленного слота ACE, иначе None (цвет палитры)."""
        if self.entry.plastic:
            return self.entry.plastic
        ace = self.driver.state.ace if self.driver else []
        return next((a["color"] for a in ace if a["loaded"] and a["color"]), None)

    def modules(self) -> dict:
        """Модули для карточки. Свои камера и лампа видны, даже когда сам принтер выключен."""
        st = self.driver.state if self.driver else None
        m = self.entry.modules_of(st.modules if st and st.online else {}, self.own_light)
        if not (st and st.online):
            m = {k: v for k, v in m.items() if getattr(self.entry, k, "") == "own"}
        return m


class PrintHubApp:
    def __init__(self, page: ft.Page):
        self.page = page
        self.cfg = Config.load()
        self.slots: list[Slot] = []
        self.last_scan = 0.0
        self.scanning = False
        self.tray = None                 # значок у часов
        self.hidden = False              # окно спрятано к часам
        self.quiet_until = 0.0           # «Не беспокоить» до этого времени
        self.fmt_time = fmt_time
        self.panel = None                # панель справа в оформлении «Пульт»
        self.pet = None                  # маскот вверху окна
        if self.cfg.settings.mascot not in (*MASCOTS, "none"):          # маскот из другой версии: берём первого
            self.cfg.settings.mascot = next(iter(MASCOTS))
        self.guest = None                # маскот в открытом окне: поиск, «О приложении»
        self.hint = CardHint(page)       # подсказка у мышки
        self.file_picker = ft.FilePicker()
        page.services.append(self.file_picker)
        self.clipboard = ft.Clipboard()
        self.cameras = CameraServer(self.cfg.settings)
        self.archive = Archive(self)
        page.services.append(self.clipboard)

    # ---------- оформление ----------
    @property
    def is_dark(self) -> bool:
        m = self.cfg.settings.theme
        return self.page.platform_brightness == ft.Brightness.DARK if m == "system" else m == "dark"

    @property
    def dark(self) -> bool:
        return self.pal["dark"]

    @property
    def pal(self):
        st = self.cfg.settings
        key = (st.look, st.palettes.get(st.look, "main"), self.is_dark)
        if getattr(self, "_pal_key", None) != key:
            look = looks.get_look(st.look)
            self._pal, self._pal_key = looks.palette(looks.get(looks.BASE[look["layout"]], key[1]), key[2], look), key
        return self._pal

    def build(self):
        page = self.page
        page.title = "PrintHub"
        page.padding = 0
        page.window.width, page.window.height = 1240, 860
        page.window.min_width, page.window.min_height = 440, 600
        self.set_icon(update=False)
        page.fonts = T.FONTS
        page.on_resize = lambda e: self.relayout(e.width, e.height)
        page.on_platform_brightness_change = lambda e: (self.set_icon(update=False), self.restyle())
        self.restyle(first=True)

    def set_icon(self, update=True):
        """Значок на панели задач: подложка под цвет панели, галочка «можно снимать» или знак ошибки."""
        dark = taskbar.taskbar_dark(self.page.platform_brightness == ft.Brightness.DARK)
        path = taskbar.icon_path(dark, taskbar.state_of(s.view for s in self.slots))
        same, self._icon = path == getattr(self, "_icon", None), path
        if self.tray:
            self.tray.refresh()
        if same:
            return
        self.page.window.icon = path
        if update:
            try:
                self.page.update()
            except Exception as e:
                log.warning("Значок не сменился: %s", e)

    def restyle(self, first=False):
        self._pal_key = None                        # файл своей палитры мог измениться
        p = self.pal
        page = self.page
        page.theme_mode = ft.ThemeMode.DARK if self.dark else ft.ThemeMode.LIGHT
        page.bgcolor = p["ground"]
        shape = ft.RoundedRectangleBorder(radius=min(12, p["radius"]))
        page.theme = page.dark_theme = ft.Theme(
            color_scheme_seed=T.GREEN, font_family=p["font"],
            filled_button_theme=ft.FilledButtonTheme(style=ft.ButtonStyle(shape=shape)),
            outlined_button_theme=ft.OutlinedButtonTheme(style=ft.ButtonStyle(shape=shape)),
            text_button_theme=ft.TextButtonTheme(style=ft.ButtonStyle(shape=shape)))

        self.bed = cv.Canvas([], left=0, top=0)              # сетка стола
        self.grid = ft.Row(wrap=True, spacing=GAP, run_spacing=GAP, alignment=ft.MainAxisAlignment.START)
        self.head_txt = ft.Text(size=19, color=p["on_ground"], max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)
        self.pet = self._mascot(56, p["ground"], mood_of(s.view for s in self.slots))
        self.head_txt.expand = True
        self.head_box = ft.Container(ft.Row(([self._press(self.pet)] if self.pet else []) + [self.head_txt], spacing=14), expand=True, padding=ft.Padding(20, 0, 12, 0))
        shape = ft.RoundedRectangleBorder(radius=min(12, p["radius"]))
        btn_style = ft.ButtonStyle(shape=shape, bgcolor=p["on_ground"], color=p["ground"], padding=ft.Padding(18, 0, 18, 0),
                                   text_style=ft.TextStyle(size=16, font_family=p["font_b"]))
        words = self.cfg.settings.labels
        def tool(icon, tip, on_click):
            return ft.IconButton(icon, tooltip=tip, icon_color=p["on_ground"], width=44, height=44, on_click=on_click,
                                 style=ft.ButtonStyle(shape=shape))
        # помощника не видно (выключен или окно узкое) — его работу берёт на себя значок
        model = self.model_btn = tool(ft.Icons.VIEW_IN_AR_OUTLINED, "Размотка: модель из G-code", lambda e: self.open_restore())
        header = ft.Row([
            logo(p, p["ground"], 50), self.head_box,
            ft.Row([ft.OutlinedButton("Порядок", icon=ft.Icons.SORT_ROUNDED, height=44, on_click=lambda e: self.open_sort(),
                                      style=ft.ButtonStyle(shape=shape, color=p["on_ground"], side=ft.BorderSide(1, p["edge"]))) if words else
                    tool(ft.Icons.SORT_ROUNDED, "Порядок", lambda e: self.open_sort()),
                    ft.FilledButton("Добавить", height=44, tooltip="Добавить принтер", on_click=lambda e: self.open_add(), style=btn_style) if words else
                    ft.IconButton(ft.Icons.ADD_ROUNDED, tooltip="Добавить принтер", width=44, height=44, icon_color=p["ground"], on_click=lambda e: self.open_add(),
                                  style=ft.ButtonStyle(shape=shape, bgcolor=p["on_ground"])),
                    model,
                    tool(ft.Icons.REFRESH, "Найти принтеры заново", lambda e: self.page.run_task(self.rediscover, True)),
                    tool(ft.Icons.TUNE, "Настройки", lambda e: self.open_settings()),
                    tool(ft.Icons.INFO_OUTLINE, "О приложении", lambda e: self.open_about())], spacing=6, tight=True),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=0)
        self.header, self.sort_btn = header, header.controls[2].controls[0]
        self._sort_tip()
        self.header_box = ft.Column([header], spacing=10)
        self.host = self._mascot(230, p["ground"])          # встречает, пока принтеров нет
        self.empty = ft.Container(
            ft.Column([
                self._press(self.host) if self.host else ft.Icon(ft.Icons.PRINT_OUTLINED, size=56, color=p["on_ground_soft"]),
                ft.Text("Принтеров пока нет", size=22, weight=ft.FontWeight.W_700, color=p["on_ground"]),
                ft.Text("PrintHub найдёт принтеры Creality и Anycubic в вашей сети. Принтеры и компьютер должны быть в одной сети.",
                        size=14, color=p["on_ground_soft"], text_align=ft.TextAlign.CENTER),
                ft.FilledButton("Найти принтеры", icon=ft.Icons.SEARCH, on_click=lambda e: self.open_add(), style=btn_style),
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=12),
            padding=40, alignment=ft.Alignment.CENTER, visible=False)
        page.controls.clear()
        self.panel = None
        self.hint.leave()
        self.hint.style(self.dark)
        if p["layout"] == "rows":                 # «Пульт»: слева строки, справа панель выбранного принтера
            self.grid = ft.Column(spacing=0)
            self.columns_box, self.panel_box = ft.Container(), ft.Container()
            rows = ft.Column([self.empty, self.grid], spacing=0, scroll=ft.ScrollMode.AUTO, expand=True)
            page.add(ft.Stack([self.bed, ft.Column([
                ft.Container(self.header_box, padding=ft.Padding(PAD, 14, PAD, 14), border=ft.Border(bottom=ft.BorderSide(2, p["text"]))),
                ft.Row([ft.Container(ft.Column([self.columns_box, rows], spacing=0), padding=ft.Padding(PAD - 12, 0, PAD - 12, 0), expand=True),
                        self.panel_box], spacing=0, expand=True, vertical_alignment=ft.CrossAxisAlignment.START)], spacing=0, expand=True)], expand=True))
        else:
            body = ft.Column([self.header_box, self.empty, self.grid], spacing=GAP, scroll=ft.ScrollMode.AUTO, expand=True)
            page.add(ft.Stack([self.bed, ft.Container(body, padding=ft.Padding(PAD, 22, PAD, 0), expand=True), self.hint.box], expand=True))
        # пересоздаём карточки под новое оформление
        for slot in self.slots:
            self._make_card(slot)
        self.relayout()

    def _make_card(self, slot: Slot):
        kind = {"rows": ConsoleRow, "tall": GlassCard}.get(self.pal["layout"], PrinterCard)
        slot.card = kind(slot.entry, self.pal, self.select if kind is ConsoleRow else self.open_printer, self.open_rename, self.cfg.settings,
                                self.copy_text, self.on_module, self.taken, self.hover_one)
        slot.card.hint = self.hint
        slot.card.modules, slot.card.plastic = slot.modules(), slot.plastic
        if slot.driver and slot.driver.state:
            slot.card.apply(slot.driver.state, slot.view, self.cfg.settings.ready_temp, time.time())
            slot.card.draw(time.time())
        else:
            slot.card.set_entry_texts()

    # ---------- сетка: размер окна и порядок ----------
    def relayout(self, width=None, height=None):
        """Окно изменило размер: подогнать фон, шапку и карточки."""
        w, h = width or self.page.width or 1240, height or self.page.height or 860
        self.win = (w, h)
        self.bed.width, self.bed.height = w, h
        self.bed.shapes = T.background(self.pal, w, h)
        # узкое окно: кнопки уходят на вторую строку
        logo, title, tools = self.header.controls if len(self.header.controls) == 3 else (*self.header.controls, self.header_box.controls[1])
        self.narrow = w < (900 if self.cfg.settings.labels else 560)
        self.header.controls = [logo, title] if self.narrow else [logo, title, tools]
        self.header_box.controls = [self.header, tools] if self.narrow else [self.header]
        tools.wrap = self.narrow
        self.refresh_grid()

    def _mascot(self, width, back, mood="work"):
        """Выбранный маскот или None. Незнакомое имя (настройки от другой версии) — тоже без маскота."""
        st = self.cfg.settings
        return Mascot(st.mascot, self.pal, back, width, mood, st.animations) if st.mascot in MASCOTS else None

    def _press(self, pet):
        """Маскот на главном экране: нажали — открывается «Размотка»."""
        pet.box = ft.GestureDetector(pet.root, mouse_cursor=ft.MouseCursor.CLICK, on_tap=lambda e: self.open_restore())
        return pet.box

    def _pet_mood(self):
        """Настроение маскота вверху: по всем принтерам сразу."""
        self.model_btn.visible = not (self.pet and self.win[0] >= 760 and self.slots) and not (self.host and not self.slots)
        if self.pet:
            self.pet.mood = mood_of(s.view for s in self.slots)
            self.pet.box.visible = self.pet.root.visible = bool(self.slots) and self.win[0] >= 760      # в узком окне место нужнее словам, на пустом экране есть большой
            self.pet.root.tooltip = f"{self.pet.name}: {MOODS[self.pet.mood]}\nНажмите: «Размотка», верну модель из G-code"
            self.pet.tick(time.time())

    def _items(self):
        out = []
        for s in self.slots:
            st = s.driver.state if s.driver else None
            out.append((s.view, st.left_s if st else 0, s.entry.title, s))
        return out

    def hover_one(self, card):
        """Подробности открыты только у одной карточки: событие «курсор ушёл» иногда теряется."""
        self.hover_at = time.time()
        for s in self.slots:
            if s.card and s.card is not card:
                s.card.set_hover(False)

    def refresh_grid(self):
        items = self._items()
        for s in self.slots:
            if s.card:
                s.card.set_hover(False, update=False)
        groups = self._groups()
        slots = [s for _, g in groups for s in g]
        own = self.cfg.settings.sort == "own"
        w, h = self.win
        head_h = 50 + (54 if self.narrow else 0)
        if w < 560 and self.narrow and self.cfg.settings.labels:
            head_h += 50
        if self.pal["layout"] == "rows":
            self._console_layout(groups, slots, w, h, head_h + 30, own)
        else:
            room = (w - 2 * PAD, h - 22 - head_h - 2 * GAP)
            tall, titled = self.pal["layout"] == "tall", bool(groups) and groups[0][0] != ""
            one_row = side_by_side([len(g) for _, g in groups], *room) if titled and tall else None
            sizes = [one_row] * len(slots) if one_row else grouped([len(g) for _, g in groups], *room, tall) if titled else (columns if tall else tile)(len(slots), *room)
            for slot, (cw, ch) in zip(slots, sizes):
                slot.card.set_size(cw, ch)
                if slot.card.state is not None:
                    slot.card.draw(time.time())
            cells = []
            for title, group in groups:
                if one_row:
                    width = one_row[0] * len(group) + GAP * (len(group) - 1)
                    cells.append(ft.Column([self._group_title(title, len(group), width),
                                            ft.Row([self._cell(s, own) for s in group], spacing=GAP, width=width)], spacing=GAP, width=width))
                    continue
                cells += ([self._group_title(title, len(group), room[0])] if titled else []) + [self._cell(s, own) for s in group]
            self.grid.controls = cells + ([ft.Container(width=max(1, room[0]), height=1)] if slots else [])
        self.shown = self._shape(groups)
        self.head_txt.value = headline(items)
        self._pet_mood()
        self.empty.visible = not self.slots
        self.page.update()

    def _groups(self):
        """Принтеры в выбранном порядке: [(заголовок группы, принтеры)]. Заголовки пустые, если делить не на что."""
        st = self.cfg.settings
        groups = arrange([s for s in self.slots if s.card], st.sort, st.sort2, st.desc, st.desc2)
        if len(groups) > 1 and st.groups:
            return groups
        slots = [s for _, g in groups for s in g]
        return [("", slots)] if slots else []

    @staticmethod
    def _shape(groups):
        return [(title, [id(s) for s in g]) for title, g in groups]

    def _group_title(self, title, count, width):
        p = self.pal
        return ft.Container(ft.Row([ft.Text(title, size=19, font_family=p["font_b"], color=p["on_ground"], no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS),
                                    ft.Text(str(count), size=15, color=p["on_ground_soft"]),
                                    ft.Container(height=1, expand=True, bgcolor=p["on_ground_soft"], opacity=0.5)], spacing=10,
                                   vertical_alignment=ft.CrossAxisAlignment.CENTER), width=width, height=HEAD)

    # ---------- оформление «Пульт» ----------
    def _console_layout(self, groups, slots, w, h, head_h, own):
        wide = w >= 900 and bool(slots)                  # на узком окне панели нет, строка открывает окно принтера
        width = w - 2 * (PAD - 12) - (PANEL if wide else 0)
        body = h - head_h
        titled = bool(groups) and groups[0][0] != ""
        heads = len(groups) * (HEAD + 14) if titled else 0
        row_h = max(ROW_MIN, min(ROW_MAX, (body - 50 - heads) / max(1, len(slots))))
        if getattr(self, "chosen", None) not in slots:
            self.chosen = slots[0] if slots else None
        for slot in slots:
            slot.card.selected = wide and slot is self.chosen
            slot.card.set_size(width, row_h)
            slot.card.paint()
            slot.card.draw(time.time())
        self.columns_box.content = header_row(self.pal, width) if slots else None
        self.grid.controls = []
        for title, group in groups:
            if titled:
                self.grid.controls.append(ft.Container(self._group_title(title, len(group), width - 24), padding=ft.Padding(12, 14, 12, 0)))
            self.grid.controls += [self._cell(s, own) for s in group]
        self.panel_box.visible = wide
        if not wide:
            self.panel = None
            return
        self.panel_box.height = body
        if self.panel is None or self.panel.slot is not self.chosen or self.panel.entry_sign != self._sign(self.chosen):
            self.panel = ConsolePanel(self, self.chosen)
            self.panel.entry_sign = self._sign(self.chosen)
            self.panel_box.content = self.panel.root
        self.panel.set_size(PANEL, body)
        self._feed_panel()

    @staticmethod
    def _sign(slot):
        e = slot.entry
        return (e.name, e.place, e.plastic, e.ip, e.mac)

    def _feed_panel(self):
        """Свежие данные выбранного принтера на панель."""
        slot, c = self.chosen, self.panel
        c.modules, c.plastic, c.mac_failed = slot.modules(), slot.plastic, slot.card.mac_failed
        c.apply(slot.driver.state, slot.view, self.cfg.settings.ready_temp, time.time())
        c.set_net_texts()
        c.draw(time.time())

    def select(self, card):
        slot = next(s for s in self.slots if s.card is card)
        if self.panel is None:
            self.open_printer(card)
        elif slot is not self.chosen:
            self.chosen = slot
            self.refresh_grid()

    def act(self, coro, ok_text):
        async def go():
            try:
                await coro
                self.toast(ok_text)
            except Exception as ex:
                log.exception("Команда не выполнена")
                self.toast(f"Не получилось: {ex}")
        self._bg(go())

    def ask_stop(self, slot):
        def yes(_):
            self.close()
            self.act(slot.driver.stop(), "Стоп отправлен")
        self.page.show_dialog(self._dialog("Остановить печать?", ft.Text(f"{slot.entry.title}: печать будет прервана, продолжить её будет нельзя.", width=360),
                                           [ft.TextButton("Отмена", on_click=lambda _: self.close()), ft.FilledButton("Остановить", on_click=yes)]))

    def open_control(self, slot):
        ControlView(self, slot).open()

    def _cell(self, slot, movable):
        """В режиме «Свой порядок» карточку можно перетащить на место другой."""
        root = slot.card.root
        if not movable or len(self.slots) < 2:
            return root
        p = self.pal
        name = ft.Text(slot.entry.title, color=p["text"], style=ft.TextStyle(size=34, font_family=p["font_name"], decoration=ft.TextDecoration.NONE, decoration_color="#00000000"))
        ghost = ft.Container(name, width=slot.card.w, height=slot.card.h, alignment=ft.Alignment.CENTER, opacity=0.85, bgcolor=p["glass_solid"], border=ft.Border.all(2, p["line"]), border_radius=p["radius"])
        drag = ft.Draggable(root, group="cards", content_feedback=ghost, data=slot, on_drag_start=lambda e: self.hint.leave())
        return ft.DragTarget(drag, group="cards", on_accept=lambda e, to=slot: self.move_slot(e.src.data, to))

    def move_slot(self, slot, to):
        if slot is to:
            return
        a, b = self.slots.index(slot), self.slots.index(to)
        self.slots.insert(b, self.slots.pop(a))
        self.cfg.printers = [s.entry for s in self.slots]
        self.cfg.save()
        self.refresh_grid()

    def _sort_tip(self):
        st = self.cfg.settings
        self.sort_btn.tooltip = "Порядок. " + describe(st.sort, st.sort2, st.desc, st.desc2)

    def open_sort(self):
        """Порядок принтеров: слева «Сначала», справа «Затем». Нажатие выбирает, второе переворачивает. Видно сразу."""
        st, p = self.cfg.settings, self.pal
        if st.sort not in KEYS:
            st.sort = "need"
        before = (st.sort, st.sort2, st.desc, st.desc2, st.groups)
        w = min(680, self.win[0] - 90)
        left, right = ft.Column(spacing=2, expand=True), ft.Column(spacing=2, expand=True)
        titles = ft.Switch(label="Заголовки групп")

        def apply():
            self.cfg.save()
            self._sort_tip()
            fill()
            self.refresh_grid()

        def press(level, key):
            field, desc = ("sort", "desc") if level == 1 else ("sort2", "desc2")
            if getattr(st, field) == key:
                if not key or not KEYS[key][2]:            # у «Не важно» и «Своего порядка» обратной стороны нет
                    return
                setattr(st, desc, not getattr(st, desc))
            else:
                setattr(st, field, key)
                setattr(st, desc, False)
                if st.sort2 == st.sort:                    # слева выбрали то, что было справа
                    st.sort2, st.desc2 = "", False
                if level == 1 and key == "own":
                    self.toast("Перетащите карточку на место другой, порядок запомнится")
            apply()

        def row(level, key):
            on = key == (st.sort if level == 1 else st.sort2)
            off = level == 2 and (st.sort == "own" or key == st.sort)
            name, up, down, _ = KEYS.get(key, ("Не важно", "", "", False))
            desc = st.desc if level == 1 else st.desc2
            ink = "#FFFFFF" if on else p["text"]
            way = [ft.Text(down if desc else up, size=12, color="#DDF3E4", visible=w >= 560),
                   ft.Icon(ft.Icons.ARROW_UPWARD_ROUNDED if desc else ft.Icons.ARROW_DOWNWARD_ROUNDED, size=16, color="#FFFFFF", visible=bool(down))] if on else []
            return ft.Container(ft.Row([ft.Text(name, size=14, color=ink, font_family=p["font_b"] if on else p["font"], expand=True, no_wrap=True), *way], spacing=5),
                                height=33, padding=ft.Padding(11, 0, 9, 0), border_radius=min(8, p["radius"]), bgcolor=T.GREEN if on and not off else None,
                                opacity=0.35 if off else 1, ink=not off, on_click=None if off else (lambda e: press(level, key)),
                                tooltip="Нажмите ещё раз: " + (up if desc else down) if on and down else None)

        def fill():
            left.controls = [row(1, k) for k in KEYS]
            right.controls = [row(2, k) for k in ["", *(k for k in KEYS if k != "own")]]
            can = KEYS[st.sort][3]
            titles.value, titles.disabled = st.groups and can, not can
            titles.tooltip = None if can else "Есть, когда слева состояние, производитель, модель, место, цвет или файл"

        def set_titles(e):
            st.groups = e.control.value
            apply()

        def cancel(_):
            self.close()
            if (st.sort, st.sort2, st.desc, st.desc2, st.groups) != before:
                st.sort, st.sort2, st.desc, st.desc2, st.groups = before
                apply()
        titles.on_change = set_titles
        fill()
        high = len(KEYS) * 35

        def head(title, note):
            return ft.Row([ft.Text(title, size=16, font_family=p["font_b"], color=p["text"]), ft.Text(note, size=13, color=p["muted"], no_wrap=True)],
                          spacing=8, expand=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        body = ft.Column([
            ft.Text("Нажмите, чтобы выбрать. Нажмите ещё раз, чтобы перевернуть.", size=13, color=p["muted"]),
            ft.Row([head("Сначала", ""), ft.Container(width=25), head("Затем", "если одинаково")], spacing=0),
            ft.Row([left, ft.Container(width=1, height=high, bgcolor=p["edge"], margin=ft.Margin(12, 0, 12, 0)), right], spacing=0,
                   vertical_alignment=ft.CrossAxisAlignment.START),
            titles], spacing=10, width=w, height=min(high + 125, self.win[1] - 190), scroll=ft.ScrollMode.AUTO)
        dlg = self._dialog("Порядок принтеров", body, [ft.TextButton("Отмена", on_click=cancel), ft.FilledButton("Готово", on_click=lambda _: self.close())])
        dlg.barrier_color = "#33000000"                    # фон почти не затемняем: видно, как карточки переставляются
        self.page.show_dialog(dlg)

    def resort(self):
        """Состояния изменились: обновить значок, строку вверху и порядок, но не дёргать карточки под курсором."""
        self.set_icon()
        items = self._items()
        ids = self._shape(self._groups())
        if ids != getattr(self, "shown", None) and not (
                time.time() - getattr(self, "hover_at", 0) < 60 and any(s.card and s.card.hovered for s in self.slots)):
            self.refresh_grid()
            return
        self._pet_mood()
        text = headline(items)
        if text != self.head_txt.value:
            self.head_txt.value = text
            try:
                self.head_txt.update()
            except Exception:
                pass

    def taken(self, card):
        """«Деталь снята»: принтер снова свободен."""
        slot = next(s for s in self.slots if s.card is card)
        slot.job_done, slot.dismissed = False, True
        self.on_state(slot, slot.driver.state)

    # ---------- принтеры ----------
    def start(self):
        for entry in self.cfg.printers:
            self._add_slot(entry, save=False)
        self.refresh_grid()
        self._start_tray()
        self.page.run_task(self.anim_loop)
        self.page.run_task(self.watch_loop)
        self.page.run_task(self.archive.run)

    # ---------- окно и значок у часов ----------
    def _start_tray(self):
        loop = asyncio.get_running_loop()

        def call(fn):
            """Действие из чужого потока выполнить в потоке программы."""
            def safe():
                try:
                    fn()
                except Exception:
                    log.exception("Действие из меню не выполнено")
            loop.call_soon_threadsafe(safe)
        self.call = call
        instance.on_show, instance.on_quit = lambda: call(self.show_window), lambda: call(self.quit)
        if self.page.web:
            return
        tray = Tray(self, call)
        if tray.start():
            self.tray = tray
            tray.refresh()
            self.page.window.prevent_close = True
            threading.Thread(target=autostart.refresh, daemon=True).start()
        self.page.window.on_event = self._on_window
        if "--tray" in sys.argv:                 # запустились вместе с Windows
            if self.tray:
                self.hidden = True
            else:
                self.show_window()

    def _on_window(self, e):
        if e.type == ft.WindowEventType.CLOSE and self.tray:
            how = self.cfg.settings.on_close
            if how == "tray" and self.tray.icon:
                self.hide_window()
            elif how == "exit" or not self.tray.icon:
                self.quit()
            else:
                self.ask_close()

    def ask_close(self):
        if getattr(self, "_asking", False):               # крестик нажали ещё раз: вопрос уже на экране
            return
        self._asking = True

        def choose(how):
            self._asking = False
            self.cfg.settings.on_close = how
            self.cfg.save()
            self.close()
            self.hide_window() if how == "tray" else self.quit()
        text = ("PrintHub может остаться работать значком у часов: будет следить за принтерами и присылать уведомления. "
                "Если значка не видно, нажмите стрелку «^» рядом с часами. Принтеры печатают в любом случае.\n\n"
                "Запомню ваш выбор, поменять его можно в настройках.")
        dlg = self._dialog("Спрятать или закрыть?", ft.Text(text, width=420),
                           [ft.TextButton("Закрыть программу", on_click=lambda _: choose("exit")),
                            ft.FilledButton("Спрятать к часам", on_click=lambda _: choose("tray"))])
        dlg.on_dismiss = lambda e: setattr(self, "_asking", False)
        self.page.show_dialog(dlg)

    def hide_window(self):
        self.hidden = True
        self.page.window.visible = False
        self.page.window.skip_task_bar = True
        self.page.update()
        log.info("Окно спрятано к часам")

    def show_window(self, slot=None, what=""):
        """Показать окно и, если просили, сразу нужное: принтер, камеру, вопрос об остановке, настройки."""
        async def go():
            w = self.page.window
            w.visible, w.skip_task_bar, w.minimized = True, False, False
            self.hidden = False
            self.page.update()
            try:
                await w.to_front()
            except Exception as ex:
                log.debug("Окно не вышло вперёд: %s", ex)
            self.refresh_grid()
            if slot in self.slots:
                {"camera": self.open_camera, "stop": self.ask_stop}.get(what, lambda s: self.open_printer(s.card))(slot)
            elif what == "settings":
                self.open_settings()
        self._bg(go())

    def quit(self):
        """Закрыть программу совсем. Нагрев, включённый из панели управления, выключаем: следить за ним будет некому."""
        if getattr(self, "_leaving", False):
            return
        self._leaving = True

        async def go():
            for s in self.slots:
                st = s.driver.state
                if s.heat_touch and st.online and manual.mode(st) == "idle" and (st.nozzle_target or st.bed_target):
                    try:
                        await asyncio.wait_for(s.driver.set_nozzle(0), 3)
                        await asyncio.wait_for(s.driver.set_bed(0), 3)
                        log.info("%s: нагрев выключен перед закрытием", s.entry.title)
                    except Exception:
                        log.exception("Нагрев не выключился")
            for s in self.slots:
                try:
                    await asyncio.wait_for(s.driver.close(), 2)
                except (Exception, asyncio.CancelledError):
                    pass
            if self.tray:
                self.tray.stop()
            log.info("PrintHub закрыт")
            threading.Timer(4, os._exit, (0,)).start()      # если окно почему-то не закроется само
            self.page.window.prevent_close = False
            self.page.update()
            try:
                await self.page.window.destroy()
            except Exception as ex:                  # окно закрылось раньше, чем ответило
                log.debug("Окно закрылось: %s", ex)
        self._bg(go())

    def set_quiet(self, until: float):
        self.quiet_until = until
        q = quiet_text(until)
        self.toast(f"Уведомлений не будет: {q}. Об ошибке всё равно сообщу" if q else "Уведомления снова включены")

    def _add_slot(self, entry: PrinterEntry, save=True):
        slot = Slot(entry)
        slot.driver = (AnycubicPrinter if entry.kind == "anycubic" else CrealityPrinter)(entry.ip, on_change=lambda st, s=slot: self.on_state(s, st))
        slot.filament = manual.Filament(slot.driver)
        self._make_card(slot)
        self.slots.append(slot)
        slot.driver.start()
        if save:
            if not self.cfg.find(entry.hostname):
                self.cfg.printers.append(entry)
            self.cfg.save()
        return slot

    def view_for(self, slot: Slot, st) -> str:
        ph = st.phase
        now = time.time()
        if ph in ("prepare", "printing"):
            slot.job_done, slot.ready_notified, slot.dismissed = False, False, False
        if slot.prev_phase in ("printing", "prepare") and ph in ("finished", "idle") and not slot.job_done:
            if ph == "finished" or st.progress >= 0.99 or slot.prev_phase == "printing":
                slot.job_done, slot.done_at = True, now
        elif ph == "finished" and not slot.job_done and not slot.dismissed:
            # приложение запустили, когда печать уже закончилась — сразу показываем остывание/«можно снимать»
            slot.job_done, slot.done_at, slot.ready_notified = True, now - 10, True
        mapping = {"prepare": "heat", "printing": "print", "paused": "pause", "stopping": "stopping",
                   "offline": "offline", "error": "error"}
        if ph in mapping:
            return mapping[ph]
        if slot.job_done:
            if now - slot.done_at < 4:
                return "done"
            if st.bed > self.cfg.settings.ready_temp + 0.5 or st.nozzle > 60:
                return "cool"
            return "ready"
        return "idle"

    def on_state(self, slot: Slot, st):
        view = self.view_for(slot, st)
        prev_view = slot.view
        if st.phase == "printing":
            slot.heat_touch = 0.0
            if st.nozzle_target >= manual.MIN_EXTRUDE:
                slot.print_temp = round(st.nozzle_target)
        self._notify_transitions(slot, prev_view, view, st)
        slot.view, slot.prev_phase = view, st.phase
        if view != "offline":
            slot.trouble, slot.trouble_at, st.why = None, 0.0, ""
        if st.hostname and st.model and not slot.entry.model:
            slot.entry.model = st.model
            self.cfg.save()
        if view != "offline" and not slot.entry.mac and time.time() - slot.mac_tried_at > 60:
            slot.mac_tried_at = time.time()
            self._bg(self.find_mac(slot))
        if slot.card:
            slot.card.modules, slot.card.plastic = slot.modules(), slot.plastic
            slot.card.apply(st, view, self.cfg.settings.ready_temp, time.time())
            slot.card.draw(time.time())
            try:
                slot.card.root.update()
            except Exception:
                pass
            self.hint.refresh(slot.card)
            if self.panel and self.panel.slot is slot:
                self._feed_panel()
                try:
                    self.panel.root.update()
                except Exception:
                    pass
        if view != prev_view:
            self.resort()

    def _notify_transitions(self, slot, old, new, st):
        if old == new:
            return
        s, name = self.cfg.settings, slot.entry.title
        msg = None
        if new == "done" and s.notify_finished:
            msg = (f"{name}: печать завершена", f"{st.file} · {fmt_time(st.job_s)}" if st.job_s else st.file)
        elif new == "ready" and old in ("cool", "done") and s.notify_ready and not slot.ready_notified:
            slot.ready_notified = True
            msg = (f"{name}: можно снимать", f"Стол остыл до {round(st.bed)}°")
        elif new == "pause" and old in ("print", "heat") and s.notify_paused:
            msg = (f"{name}: пауза", "Печать приостановлена — возможно, кончился пластик")
        elif new == "error" and s.notify_error:
            msg = (f"{name}: ошибка", f"Код ошибки {st.error}. Проверьте принтер.")
        elif new == "offline" and old not in ("offline",) and s.notify_offline:
            msg = (f"{name}: нет связи", "Принтер пропал из сети")
        if msg:
            log.info("Уведомление: %s — %s", *msg)
            if new == "error" or time.time() >= self.quiet_until:       # «Не беспокоить» не прячет только ошибки
                system_notify(msg[0], msg[1], sound=s.notify_sound, icon_path=str(assets_dir() / "icon.png"),
                              on_click=lambda: self.call(lambda: self.show_window(slot)))
            self.toast(f"{msg[0]}. {msg[1]}")

    async def find_mac(self, slot: Slot):
        """MAC узнаём в фоне, как только принтер на связи, и запоминаем в настройках."""
        mac = await asyncio.to_thread(mac_for, slot.entry.ip)
        if slot.card:
            slot.card.mac_failed = not mac
        if mac and mac != slot.entry.mac:
            slot.entry.mac = mac
            self.cfg.save()
            log.info("MAC принтера %s: %s", slot.entry.title, mac)
            if self.panel and self.panel.slot is slot:
                self.refresh_grid()
        if slot.card:
            slot.card.set_net_texts()
            try:
                slot.card.mac_val.update()
            except Exception:                              # окно принтера сейчас закрыто
                pass

    def copy_text(self, text: str, what: str):
        async def go():
            try:
                await self.clipboard.set(text)
                self.toast(f"{what} скопирован: {text}")
            except Exception as e:
                log.warning("Не удалось скопировать в буфер обмена: %s", e)
                self.toast("Не получилось скопировать — выделите текст и нажмите Ctrl+C")
        self._bg(go())

    def _bg(self, coro):
        """Запустить фоновую задачу (держим ссылку, чтобы Python её не выбросил)."""
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return
        self._tasks = getattr(self, "_tasks", set())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def toast(self, text: str):
        if self.hidden:
            log.info("%s", text)
            return
        p = self.pal
        try:
            self.page.show_dialog(ft.SnackBar(ft.Text(text, color=p["text"]), bgcolor=p["sheet"],
                                              behavior=ft.SnackBarBehavior.FLOATING, duration=6000))
        except Exception:
            pass

    async def anim_loop(self):
        while True:
            now = time.time()
            for slot in self.slots:
                c = slot.card
                if c and c.animated and c.state is not None:
                    # этап «готово» сам переходит в «остывание» по таймеру
                    if slot.view == "done" and now - slot.done_at >= 4 and slot.driver:
                        self.on_state(slot, slot.driver.state)
                        continue
                    if not self.hidden:
                        c.redraw(now)
            if not self.hidden and self.panel and self.panel.animated and self.panel.state is not None:
                self.panel.redraw(now)
            if not self.hidden:
                for m in (self.pet, self.host if not self.slots else None):
                    if m and m.root.visible:
                        m.tick(now)
                if self.guest and not self.guest.tick(now):
                    self.guest = None
            await asyncio.sleep(1 / 15)

    async def watch_loop(self):
        """Следит за пропавшими принтерами и ищет их по имени, если сменился IP."""
        while True:
            await asyncio.sleep(15)
            for s in self.slots:
                await self._forgotten_heat(s)
            self.resort()
            lost = [s for s in self.slots if s.driver and not s.driver.state.online and s.driver.fail_count >= 2]
            if lost and time.time() - self.last_scan > 90:
                await self.rediscover(False)
            for s in lost:
                if not s.driver.state.online and time.time() - s.trouble_at > 60:
                    try:
                        await self.find_trouble(s)
                    except Exception:
                        log.exception("Проверка связи не удалась")

    async def find_trouble(self, slot):
        """Выяснить, почему нет связи, и показать коротко на карточке."""
        slot.trouble_at = time.time()
        st, e = slot.driver.state, slot.entry
        v = await examine(e.ip, e.kind, e.mac, [x.entry.ip for x in self.slots if x.driver and x.driver.state.online], st.note)
        if st.online:
            return None
        slot.trouble = v
        if st.why != v.short:
            st.why = v.short
            self.on_state(slot, st)
        return v

    async def _forgotten_heat(self, slot):
        st = slot.driver.state
        if not slot.heat_touch or slot.filament.busy or manual.mode(st) != "idle" or time.time() - slot.heat_touch < manual.AUTO_OFF:
            return
        slot.heat_touch = 0.0
        if not (st.nozzle_target or st.bed_target):
            return
        try:
            await slot.driver.set_nozzle(0)
            await slot.driver.set_bed(0)
            self.toast(f"{slot.entry.title}: нагрев выключен, им не пользовались 20 минут")
        except Exception:
            log.exception("Не удалось выключить забытый нагрев")
            slot.heat_touch = time.time() - manual.AUTO_OFF + 60       # попробуем ещё раз через минуту

    async def rediscover(self, manual: bool):
        if self.scanning:
            return []
        self.scanning, self.last_scan = True, time.time()
        if manual:
            self.toast("Ищу принтеры в сети…")
        try:
            nets = candidate_networks([s.entry.ip for s in self.slots], self.cfg.settings.subnets)
            found = await scan(nets)
        finally:
            self.scanning = False
        changed = 0
        for f in found:
            slot = next((s for s in self.slots if s.entry.hostname == f["hostname"]), None)
            if slot and slot.entry.ip != f["ip"]:
                slot.entry.ip = f["ip"]
                slot.driver.set_ip(f["ip"])
                changed += 1
        if changed:
            self.cfg.save()
            self.toast(f"Обновлены адреса принтеров: {changed}")
        elif manual:
            self.toast(f"Найдено принтеров в сети: {len(found)}")
        return found

    # ---------- диалоги ----------
    def _dialog(self, title, content, actions):
        self.hint.leave()
        p = self.pal
        return ft.AlertDialog(title=ft.Text(title, weight=ft.FontWeight.W_700), content=content, actions=actions,
                              bgcolor=p["glass_solid"], shape=ft.RoundedRectangleBorder(radius=self.pal["radius"] + 2))

    def close(self):
        try:
            self.page.pop_dialog()
        except Exception:
            pass

    def open_rename(self, card: PrinterCard):
        e = card.entry
        name = ft.TextField(label="Имя", value=e.name, hint_text="Например, Большой K1 Max", autofocus=True)
        place = ft.TextField(label="Где стоит", value=e.place, hint_text="Например, Мастерская, стол у окна")

        p, pick = self.pal, {"c": e.plastic}
        dots = ft.Row(wrap=True, spacing=6, run_spacing=6, width=380)

        def dot(color, tip):
            on = pick["c"] == color
            return ft.Container(ft.Icon(ft.Icons.AUTO_AWESOME, size=16, color=p["text"]) if not color else None, width=34, height=34,
                                border_radius=17, bgcolor=color or p["pill"], tooltip=tip, alignment=ft.Alignment.CENTER,
                                border=ft.Border.all(3 if on else 1, p["ok"] if on else p["muted"]), on_click=lambda _, c=color: choose(c))

        def choose(color):
            pick["c"] = color
            dots.controls = [dot("", "Сам: цвет слота ACE, а без ACE цвет палитры")] + [dot(c, t) for c, t in PLASTICS]
            self.page.update()

        def save(_):
            e.name, e.place, e.plastic = name.value.strip(), place.value.strip(), pick["c"]
            slot = next(s for s in self.slots if s.card is card)
            card.plastic = slot.plastic
            self.cfg.save()
            card.set_entry_texts()
            self.close()
            self.refresh_grid()

        self.page.show_dialog(self._dialog("Имя, место и пластик", ft.Column([
            name, place, ft.Text("Какой пластик заправлен (так красим деталь на карточке)", size=13, color=self.pal["muted"]), dots, ft.Text(f"В сети: {e.hostname} · {e.ip}", size=12, color=self.pal["muted"])], tight=True, spacing=12, width=380),
            [ft.TextButton("Отмена", on_click=lambda _: self.close()), ft.FilledButton("Сохранить", on_click=save)]))
        choose(e.plastic)

    def open_trouble(self, slot):
        """Нет связи: что проверили, что мешает и что сделать."""
        p, e = self.pal, slot.entry
        pet = self.guest = self._mascot(110, p["glass_solid"])
        if pet:
            pet.mood = "oops"
        title, body = ft.Text(size=18, font_family=p["font_b"], color=p["text"]), ft.Text(size=14, color=p["text"])
        checks, steps = ft.Column(spacing=6, tight=True), ft.Column(spacing=10, tight=True)
        bar = ft.ProgressBar(color=T.GREEN, bgcolor=p["pill"], bar_height=6, border_radius=3)
        again, find = ft.FilledButton("Проверить снова", icon=ft.Icons.REFRESH), ft.OutlinedButton("Найти в сети", icon=ft.Icons.WIFI_FIND)
        alive = {"on": True}

        def show(v):
            title.value, body.value = v.short, v.text
            checks.controls = [ft.Row([ft.Icon(ft.Icons.CHECK_ROUNDED if ok else ft.Icons.CLOSE_ROUNDED, size=18, color=p["ok"] if ok else p["bad"]), ft.Text(name, size=13, color=p["muted"])], spacing=8)
                               for name, ok in v.checks]
            steps.controls = [ft.Row([ft.Container(ft.Text(str(n), size=13, color="#FFFFFF", font_family=p["font_b"]), width=24, height=24, border_radius=12, bgcolor=T.GREEN, alignment=ft.Alignment.CENTER),
                                      ft.Text(text, size=14, color=p["text"], expand=True)], spacing=10, vertical_alignment=ft.CrossAxisAlignment.START) for n, text in enumerate(v.steps, 1)]

        def busy(on, words=""):
            bar.opacity, again.disabled, find.disabled = 1 if on else 0, on, on
            if on:
                title.value = words

        async def check(search=False):
            busy(True, "Ищу в сети…" if search else "Проверяю связь…")
            self.page.update()
            try:
                if search:
                    await self.rediscover(False)
                v = None if slot.driver.state.online else await self.find_trouble(slot)
            except Exception:
                log.exception("Проверка связи не удалась")
                v = slot.trouble
            if alive["on"]:
                busy(False)
                show(v) if v else ok()
                self.page.update()

        def ok():
            title.value, body.value, checks.controls, steps.controls = "Связь есть", "Принтер снова отвечает. Можно закрывать.", [], []
            if pet:
                pet.mood = "happy"

        async def wait():
            """Связь может вернуться сама, пока человек читает."""
            while alive["on"]:
                await asyncio.sleep(1)
                if slot.driver.state.online:
                    ok()
                    busy(False)
                    return self.page.update()
        again.on_click, find.on_click = lambda _: self.page.run_task(check), lambda _: self.page.run_task(check, True)
        dlg = self._dialog(e.title, ft.Column([
            ft.Row(([pet.root] if pet else []) + [ft.Column([title, body], spacing=6, expand=True)], spacing=16, vertical_alignment=ft.CrossAxisAlignment.START),
            bar, steps, ft.Divider(height=1, color=p["edge"]), checks, ft.Row([again, find], spacing=10, wrap=True)],
            tight=True, spacing=14, width=500, scroll=ft.ScrollMode.AUTO if self.win[1] < 640 else None),
            [ft.TextButton("Окно принтера", on_click=lambda _: (self.close(), self.open_printer(slot.card, True))), ft.TextButton("Закрыть", on_click=lambda _: self.close())])

        def gone(_):
            alive["on"] = False
        dlg.on_dismiss = gone
        busy(False)
        if slot.trouble:
            show(slot.trouble)
        self.page.show_dialog(dlg)
        self.page.run_task(wait)
        if not slot.trouble or time.time() - slot.trouble_at > 20:
            self.page.run_task(check)

    def open_printer(self, card: PrinterCard, anyway=False):
        slot = next(s for s in self.slots if s.card is card)
        d, p = slot.driver, self.pal
        st = d.state
        if slot.view == "offline" and not anyway:
            return self.open_trouble(slot)
        files_list = ft.ListView(spacing=4)

        def fit_files():
            """Списку файлов всё место, что осталось в окне от остального."""
            files_list.height = max(200, self.win[1] - 433 - (45 if st.ace else 0) - (40 if net.visible else 0))
        busy = ft.ProgressRing(width=18, height=18, visible=False)
        info = ft.Text(size=13, color=p["muted"], visible=False)

        def say(text):
            info.value, info.visible = text, bool(text)

        async def act(coro, ok_text):
            try:
                await coro
                self.toast(ok_text)
            except Exception as ex:
                log.exception("Команда не выполнена")
                self.toast(f"Не получилось: {ex}")

        def confirm(title, text, on_yes):
            def yes(_):
                self.close()
                on_yes()
            self.page.show_dialog(self._dialog(title, ft.Text(text, width=360),
                                               [ft.TextButton("Отмена", on_click=lambda _: self.close()),
                                                ft.FilledButton("Да", on_click=yes)]))

        def ask_start(name):
            if d.state.phase not in ("idle", "finished"):
                self.toast("Принтер занят, новую печать пока не начать")
            elif d.state.ace:
                self.open_slots(slot, name, act)
            else:
                confirm("Начать печать?", f"«{name}» на принтере {slot.entry.title}. Стол свободен?",
                        lambda: self.page.run_task(act, d.start_print(name), "Печать запущена"))

        # подсказка с картинкой живёт внутри окна: поверх окон подсказки главного экрана не видны
        file_hint, under = CardHint(self.page, lambda: (460, self.win[1] - 156)), {"file": None}
        file_hint.style(self.dark)

        def move(e):
            x, y = e.local_position.x, e.local_position.y
            if under["file"]:
                file_hint.move(under["file"], x, y)

        async def load_files(_=None):
            busy.visible = True
            files_list.controls = [ft.Text("Загружаю список…", color=p["muted"])]
            self.page.update()
            try:
                files = await d.refresh_files()
            except Exception as ex:
                files = []
                say(f"Не получилось: {ex}")
            busy.visible = False

            def over(e, tip):
                if e.data is True or str(e.data).lower() == "true":
                    under["file"] = tip
                elif under["file"] is tip:
                    under["file"] = None
                    file_hint.leave(tip)
            file_hint.leave()
            files_list.controls = [
                ft.Container(ft.Row([
                    ft.Container(ft.Column([ft.Text(f["name"], size=13, weight=ft.FontWeight.W_600, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS),
                               ft.Text(f"{f['size'] / 1e6:.1f} МБ" + (f" · слой {f['layer_h']:.2f}" if f.get("layer_h") else ""),
                                       size=11, color=p["muted"])], spacing=0, alignment=ft.MainAxisAlignment.CENTER), expand=True, height=42,
                                 # только над именем: у кнопок справа свои подсказки
                                 on_hover=lambda e, tip=FileHint(file_hint, slot, f["name"], f["size"]): over(e, tip)),
                    ft.IconButton(ft.Icons.DOWNLOAD, icon_color=p["text"] if d.can_download else T.alpha(T.GRAY, 0.35), disabled=not d.can_download,
                                  tooltip="Скопировать на компьютер" if d.can_download else
                                  "Этот принтер не отдаёт файлы по сети",
                                  on_click=lambda _, n=f["name"]: self._bg(download(n))),
                    ft.IconButton(ft.Icons.PLAY_ARROW_ROUNDED, tooltip="Напечатать", icon_color=T.GREEN,
                                  on_click=lambda _, n=f["name"]: ask_start(n)),
                ]), padding=ft.Padding(10, 4, 4, 4), border_radius=4, bgcolor=p["pill"])
                for f in files] or [ft.Text("Файлов нет", color=p["muted"])]
            self.page.update()

        def drop_empty(paths):
            """Убирает пустышки от окна сохранения, чтобы их не приняли за скопированный файл."""
            for f in paths:
                try:
                    if f.is_file() and f.stat().st_size == 0:
                        f.unlink()
                except OSError as ex:
                    log.warning("Пустой файл не убран: %s", ex)

        async def download(name):
            if slot.downloading:
                self.toast("Дождитесь конца прошлого копирования")
                return
            safe = safe_name(name)
            path = await self.file_picker.save_file(dialog_title="Куда сохранить файл с принтера", file_name=safe)
            if not path:
                return
            made = {Path(path)}                            # окно сохранения само создаёт здесь пустой файл
            if "." not in Path(path).name:
                path += Path(safe).suffix or ".gcode"
            slot.downloading, share = True, [0.0]

            def show(text):
                say(text)
                try:
                    info.update()
                except Exception:                          # окно уже закрыли, копирование продолжается
                    pass
            task = asyncio.create_task(d.download(name, path, lambda k: share.__setitem__(0, k)))
            try:
                while not task.done():
                    show(f"Копирую «{name}»: {round(share[0] * 100)}%")
                    await asyncio.wait({task}, timeout=0.5)
                task.result()
                show(f"Сохранено: {path}")
                self.toast(f"{slot.entry.title}: файл скопирован на компьютер")
            except Exception as ex:
                log.warning("Копирование с принтера: %s: %s", type(ex).__name__, ex)
                show(f"Скопировать не удалось: {ex}")
                self.toast(f"{slot.entry.title}: файл не скопирован. {ex}")
            finally:
                slot.downloading = False
                drop_empty(made | {Path(path)})

        async def upload(_):
            files = await self.file_picker.pick_files(dialog_title="Выберите G-code", allowed_extensions=["gcode", "3mf"] if d.kind == "anycubic" else ["gcode"])
            if not files:
                return
            path = files[0].path
            busy.visible = True
            say(f"Загружаю {files[0].name}…")
            self.page.update()
            try:
                name = await d.upload(path)
                if self.cfg.settings.keep_files:
                    await asyncio.to_thread(self.archive.put, slot.entry, name, path)
                pic = await asyncio.to_thread(previews.from_file, path)
                if pic:
                    previews.save(slot.entry.hostname, name, os.path.getsize(path), pic)
                if d.kind == "anycubic":
                    slot.paints[name] = await asyncio.to_thread(read_paints, path)
                say(f"Файл загружен: {name}")
                busy.visible = False
                self.page.update()
                self.page.run_task(load_files)             # новый файл сразу виден в списке
                ask_start(name)
            except Exception as ex:
                log.exception("Загрузка не удалась")
                busy.visible = False
                say(f"Загрузка не удалась: {ex}")
                self.page.update()

        controls, words = [], self.cfg.settings.labels

        def add(icon, text, on_click, kind="tonal"):
            b = button(p, words, icon, text, on_click, kind)
            controls.append(b)
            return b
        if st.phase in ("printing", "prepare"):
            add(ft.Icons.PAUSE_ROUNDED, "Пауза", lambda _: self.page.run_task(act, d.pause(), "Пауза отправлена"), "main")
        if st.phase == "paused":
            add(ft.Icons.PLAY_ARROW_ROUNDED, "Продолжить", lambda _: self.page.run_task(act, d.resume(), "Продолжаем"), "main")
        if st.phase in ("printing", "prepare", "paused"):
            add(ft.Icons.STOP_ROUNDED, "Стоп", lambda _: self.ask_stop(slot), "danger")
        if st.online:
            add(ft.Icons.OPEN_WITH_ROUNDED, "Управление", lambda _: self.open_control(slot))
        if slot.modules().get("camera"):
            add(ft.Icons.VIDEOCAM_OUTLINED, "Камера", lambda _: self.open_camera(slot))
        if "light" in slot.modules():
            lit = {"on": slot.modules().get("light") == 1}

            def paint_light():
                lamp.icon = ft.Icons.LIGHTBULB if lit["on"] else ft.Icons.LIGHTBULB_OUTLINE
                lamp.tooltip = "Выключить подсветку" if lit["on"] else "Включить подсветку"
                color = T.YELLOW if lit["on"] else p["text"]
                if words:
                    lamp.style.icon_color = color
                else:
                    lamp.icon_color = color

            async def toggle(_):
                want = not lit["on"]
                try:
                    await self.set_light(slot, want)
                    lit["on"] = want
                    paint_light()
                    lamp.update()
                except Exception as ex:
                    log.warning("Подсветка не переключилась: %s", ex)
                    self.toast(f"Подсветка не переключилась: {ex}")
            lamp = add(ft.Icons.LIGHTBULB_OUTLINE, "Подсветка", toggle)
            paint_light()
        if slot.job_done and slot.view in ("ready", "cool"):
            def dismiss(_):
                self.taken(card)
                self.close()
            controls.append(ft.TextButton("Деталь снята", icon=ft.Icons.CHECK, on_click=dismiss))

        head = ft.Column([
            ft.Text(" · ".join(x for x in (card.model, slot.entry.place) if x), size=13, color=p["muted"]),
            ft.Text(f"{card.status_txt.value} · {card.pct_txt.value}", size=20, weight=ft.FontWeight.W_700),
            ft.Row([nozzle_icon(p["muted"]), ft.Text(card.noz_txt.value, size=15), ft.Container(width=8), bed_icon(p["muted"]), ft.Text(card.bed_txt.value, size=15)], spacing=6),
            ft.Text(st.file or "", size=13, color=p["muted"], no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS),
        ], spacing=4)
        ace = ft.Row([ft.Container(ft.Row([
            ft.Container(width=14, height=14, border_radius=7, bgcolor=a["color"] or None, border=ft.Border.all(1, p["muted"])),
            ft.Text(f"{a['slot']}: " + ("пусто" if a["empty"] else a["type"]), size=12,
                    weight=ft.FontWeight.W_700 if a["loaded"] else None)], spacing=6, tight=True),
            padding=ft.Padding(10, 6, 10, 6), border_radius=4, bgcolor=p["pill"]) for a in st.ace], wrap=True, spacing=6, visible=bool(st.ace))
        net = card.net_block()

        def toggle_net(_):
            net.visible = not net.visible
            fit_files()
            net_btn.icon = ft.Icons.ERROR_ROUNDED if net.visible else ft.Icons.ERROR_OUTLINE_ROUNDED
            net_btn.tooltip = "Скрыть адреса" if net.visible else "Адреса в сети: IP и MAC"
            self.page.update()
        net_btn = ft.IconButton(ft.Icons.ERROR_OUTLINE_ROUNDED, icon_color=p["muted"], icon_size=24, tooltip="Адреса в сети: IP и MAC", on_click=toggle_net)
        content = ft.Column([
            net, head, ft.Row(controls, wrap=True, spacing=8), ace,
            ft.Divider(),
            ft.Row([ft.Text("Файлы на принтере", weight=ft.FontWeight.W_600), busy, ft.Container(expand=True),
                    button(p, words, ft.Icons.UPLOAD_FILE, "Загрузить", upload, "main", "Загрузить файл с компьютера и напечатать", 40),
                    button(p, words, ft.Icons.REFRESH, "Обновить", lambda _: self.page.run_task(load_files), "plain", "Обновить список файлов", 40)]),
            info,                                          # ход загрузки и копирования: рядом с кнопкой, а не внизу
            files_list,
        ], tight=True, spacing=10, width=460, scroll=ft.ScrollMode.AUTO)
        def top(icon, tip, on_click):
            return ft.IconButton(icon, icon_color=p["muted"], icon_size=24, tooltip=tip, on_click=on_click)
        fit_files()
        content = ft.Stack([ft.GestureDetector(content, on_hover=move, hover_interval=25), file_hint.box], width=460)
        dlg = self._dialog(slot.entry.title, content, [])
        dlg.title.expand, dlg.title.no_wrap, dlg.title.overflow = True, True, ft.TextOverflow.ELLIPSIS
        # от частого к редкому; «Закрыть» всегда крайняя справа и отделена от «Убрать», чтобы не промахнуться
        dlg.title = ft.Row([
            dlg.title,
            top(ft.Icons.EXTENSION_OUTLINED, "Модули: камера, лампа и другие", lambda _: self.open_modules(slot)),
            net_btn,
            top(ft.Icons.DELETE_OUTLINE, "Убрать принтер из списка", lambda _: confirm(
                "Убрать принтер?", "Принтер исчезнет из PrintHub (сам принтер не изменится). Вернуть можно через «Добавить принтер».",
                lambda: self.remove_slot(slot))),
            ft.Container(width=1, height=24, bgcolor=p["edge"], margin=ft.Margin(6, 0, 6, 0)),
            top(ft.Icons.CLOSE_ROUNDED, "Закрыть", lambda _: self.close())], width=460, spacing=0)
        self.page.show_dialog(dlg)
        if st.online:
            self.page.run_task(load_files)

    def on_module(self, card, what):
        """Нажали на значок модуля прямо на карточке."""
        slot = next(s for s in self.slots if s.card is card)
        if what == "camera":
            self.open_camera(slot)
        elif what == "light":
            async def toggle():
                try:
                    await self.set_light(slot, slot.modules().get("light") != 1)
                except Exception as ex:
                    log.exception("Подсветка не переключилась")
                    self.toast(f"Не получилось: {ex}")
            self._bg(toggle())

    async def set_light(self, slot, on: bool):
        e = slot.entry
        if e.light != "own":
            await slot.driver.set_light(on)
            return
        url = e.light_on if on else e.light_off
        if not url:
            raise RuntimeError("не указана ссылка для " + ("включения" if on else "выключения"))

        def call():
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(url, timeout=5) as r:
                r.read(1000)
        try:
            await asyncio.to_thread(call)
        except Exception as ex:                      # ссылку с возможным паролем в сообщение не включаем
            raise RuntimeError(f"лампа не ответила ({type(ex).__name__})") from None
        slot.own_light = on
        if isinstance(slot, Slot):                   # при проверке в окне «Модули» карточку не трогаем
            self.on_state(slot, slot.driver.state)

    def open_modules(self, slot):
        """Что стоит на принтере. Обычно всё находится само; здесь можно проверить, поправить или добавить своё."""
        e, p = slot.entry, self.pal
        seen = slot.driver.state.modules

        def pick(what, value, own):
            return ft.Dropdown(value=value, width=400, on_select=lambda _: refresh(), options=[
                ft.DropdownOption(key="auto", text="Определять самому" + (" (сейчас есть)" if what in seen else " (сейчас нет)")),
                ft.DropdownOption(key="on", text="Есть"), ft.DropdownOption(key="off", text="Нет"),
                ft.DropdownOption(key="own", text=own)])

        cam, lamp = pick("camera", e.camera, "Своя камера по адресу"), pick("light", e.light, "Своя лампа или умная розетка")
        cam_url = ft.TextField(label="Адрес камеры", value=e.camera_url, hint_text="rtsp://192.168.1.60/stream или http://…")
        on_url = ft.TextField(label="Ссылка «включить»", value=e.light_on, hint_text="http://192.168.1.70/relay/0?turn=on")
        off_url = ft.TextField(label="Ссылка «выключить»", value=e.light_off, hint_text="http://192.168.1.70/relay/0?turn=off")
        cam_res, lamp_res = ft.Text(size=13, color=p["muted"]), ft.Text(size=13, color=p["muted"])
        cam_btn, lamp_btn = ft.OutlinedButton("Проверить камеру"), ft.OutlinedButton("Проверить лампу")
        ask = ft.Row([ft.Text("Лампа мигнула?", weight=ft.FontWeight.W_600),
                      ft.FilledButton("Да", on_click=lambda _: answer(True)), ft.OutlinedButton("Нет", on_click=lambda _: answer(False))],
                     visible=False, spacing=8)

        def refresh(update=True):
            cam_url.visible = cam.value == "own"
            on_url.visible = off_url.visible = lamp.value == "own"
            cam_btn.visible, lamp_btn.visible = cam.value != "off", lamp.value != "off"
            if update:
                self.page.update()

        def draft():
            """Запись с тем, что сейчас введено в окне: проверяем её, не трогая сохранённую."""
            return replace(e, camera=cam.value, camera_url=cam_url.value.strip(), light=lamp.value,
                           light_on=on_url.value.strip(), light_off=off_url.value.strip())

        def problem(x):
            if x.camera == "own" and not x.camera_url.lower().startswith(("rtsp://", "rtsps://", "http://", "https://")):
                return cam_res, "Адрес камеры должен начинаться с rtsp:// или http://"
            if x.light == "own" and not all(u.lower().startswith(("http://", "https://")) for u in (x.light_on, x.light_off)):
                return lamp_res, "Нужны две ссылки, обе начинаются с http://"
            return None

        async def test_cam(_):
            x = draft()
            bad = problem(replace(x, light="auto"))
            cam_res.value = bad[1] if bad else "Проверяю, до 25 секунд…"
            cam_btn.disabled = not bad
            self.page.update()
            if bad:
                return
            player = None
            try:
                player, _why = await make_player(self, SimpleNamespace(entry=x, driver=slot.driver))
                end = time.time() + 25
                while player and not player.count and player.failures < 2 and time.time() < end:
                    await asyncio.sleep(0.2)
                ok = bool(player and player.count)
                if ok:
                    cam_res.value = f"✓ Камера работает, {player.frame.width}×{player.frame.height}"
                    if cam.value in ("auto", "on"):
                        cam.value = "auto" if "camera" in seen else "on"
                else:
                    cam_res.value = "✗ Видео нет. " + ("Проверьте адрес: он должен открываться и в других программах"
                                                      if x.camera == "own" else "Проверьте, что камера подключена и принтер включён")
            except Exception as ex:
                log.warning("Проверка камеры: %s", type(ex).__name__)
                cam_res.value = "✗ Проверить не получилось"
            finally:
                if player:
                    await asyncio.to_thread(player.close)
            cam_btn.disabled = False
            refresh()

        async def test_lamp(_):
            x = draft()
            bad = problem(replace(x, camera="auto"))
            if bad:
                bad[0].value = bad[1]
                self.page.update()
                return
            lamp_btn.disabled, ask.visible, lamp_res.value = True, False, "Смотрите на лампу: сейчас мигнёт…"
            self.page.update()
            was = slot.modules().get("light") == 1
            probe = SimpleNamespace(entry=x, driver=slot.driver, own_light=was)
            sent = 0
            try:
                for state in (not was, was):
                    await self.set_light(probe, state)
                    sent += 1
                    await asyncio.sleep(2)
                lamp_res.value, ask.visible = "", True
            except Exception as ex:
                lamp_res.value = f"✗ Не получилось: {ex}"
                if sent:                                  # вернуть как было
                    lamp_res.value += ". Проверьте, в каком положении осталась лампа"
            lamp_btn.disabled = False
            self.page.update()

        def answer(yes):
            ask.visible = False
            if lamp.value != "own":
                lamp.value = ("auto" if "light" in seen else "on") if yes else "off"
            lamp_res.value = "✓ Лампа работает" if yes else (
                "Проверьте ссылки и питание лампы" if lamp.value == "own" else "Понял, значок лампы показывать не буду")
            refresh()

        def save(_):
            x = draft()
            bad = problem(x)
            if bad:
                bad[0].value = bad[1]
                self.page.update()
                return
            e.camera, e.camera_url, e.light, e.light_on, e.light_off = x.camera, x.camera_url, x.light, x.light_on, x.light_off
            self.cfg.save()
            self.close()
            self.close()                                 # и окно принтера: кнопки в нём уже старые
            self.on_state(slot, slot.driver.state)
            self.toast("Модули сохранены")

        cam_btn.on_click = lambda ev: self._bg(test_cam(ev))
        lamp_btn.on_click = lambda ev: self._bg(test_lamp(ev))
        refresh(update=False)
        self.page.show_dialog(self._dialog(f"Модули: {e.title}", ft.Column([
            ft.Text("Поставили на принтер что-то новое? Нажмите «Проверить».", size=13, color=p["muted"]),
            ft.Text("Камера", weight=ft.FontWeight.W_600), cam, cam_url, ft.Row([cam_btn]), cam_res,
            ft.Text("Подсветка", weight=ft.FontWeight.W_600), lamp, on_url, off_url, ft.Row([lamp_btn]), lamp_res, ask,
        ], tight=True, spacing=10, width=420, scroll=ft.ScrollMode.AUTO),
            [ft.TextButton("Отмена", on_click=lambda _: self.close()), ft.FilledButton("Сохранить", on_click=save)]))

    def open_slots(self, slot, name, act):
        """Kobra с ACE: из какого слота брать пластик."""
        d, p = slot.driver, self.pal
        full = [a for a in d.state.ace if not a["empty"]]
        known = slot.paints.get(name)
        rows = ft.Column(spacing=10, tight=True)
        warn = ft.Text(size=13, color=T.RED, weight=ft.FontWeight.W_600, visible=False)
        start = ft.FilledButton("Напечатать")
        picks = []

        def check(_=None):
            nums = [x.value for _, x in picks]
            start.disabled = not all(nums)
            bad = []
            for paint, x in picks:
                a = next((a for a in full if str(a["slot"]) == x.value), None)
                need = material_of(paint["type"])
                if a and need and material_of(a["type"]) != need:
                    bad.append(f"файл для {need}, а в слоте {a['slot']} — {a['type']}")
            warn.value, warn.visible = "Внимание: " + "; ".join(bad) + ". Печать может испортиться.", bool(bad)
            if _ is not None:
                self.page.update()

        def build(paints):
            picks.clear()
            rows.controls = []
            for i, paint in enumerate(paints):
                need = material_of(paint["type"])
                same = [a for a in full if material_of(a["type"]) == need] if need else full
                # слот выбираем сами, только когда вариант один; иначе решает человек
                value = str(same[0]["slot"]) if len(paints) == 1 and len(same) == 1 else None
                box = ft.Dropdown(label="Слот" if len(paints) == 1 else f"Цвет {i + 1}" + (f" ({need})" if need else ""),
                                  value=value, width=360, on_select=check, options=[ft.DropdownOption(
                                      key=str(a["slot"]), text=f"Слот {a['slot']}: {a['type']}" + (" · заправлен" if a["loaded"] else ""),
                                      leading_icon=ft.Icon(ft.Icons.CIRCLE, color=a["color"] or p["muted"])) for a in full])
                picks.append((paint, box))
                rows.controls.append(box)
            check()

        body = [ft.Text(f"«{name}» на принтере {slot.entry.title}", size=13, color=p["muted"])]
        if not known:                       # файл уже был на принтере: сколько в нём цветов, принтер не говорит
            guess = {"type": material_of(name), "color": [255, 255, 255]}

            def count(e):
                build([{"index": i, **guess} for i in range(int(e.control.value))])
                self.page.update()
            body.append(ft.Dropdown(label="Сколько цветов в файле", value="1", width=360, on_select=count,
                                    options=[ft.DropdownOption(key=str(i), text=str(i)) for i in range(1, max(4, len(full)) + 1)]))
            known = [{"index": 0, **guess}]
        if full:
            build(known)
        else:
            start.disabled = True
            rows.controls = [ft.Text("Все слоты ACE пустые. Вставьте пластик и откройте это окно снова.")]
        body += [rows, warn, ft.Text("Перед печатью проверьте, что стол свободен.", size=13)]

        def go(_):
            slots = [(paint, int(x.value)) for paint, x in picks]
            self.close()
            self.page.run_task(act, d.start_print(name, slots), "Печать запущена")
        start.on_click = go
        self.page.show_dialog(self._dialog("Какой пластик взять?", ft.Column(body, tight=True, spacing=12, width=380),
                                           [ft.TextButton("Отмена", on_click=lambda _: self.close()), start]))

    def open_camera(self, slot):
        try:
            self.close()
            CameraView(self, slot).open()
        except Exception as ex:
            log.exception("Камера не открылась")
            self.toast(f"Камера не открылась: {ex}")

    def remove_slot(self, slot):
        self.page.run_task(slot.driver.close)
        self.slots.remove(slot)
        self.cfg.printers = [p for p in self.cfg.printers if p.hostname != slot.entry.hostname]
        self.cfg.save()
        self.close()
        self.refresh_grid()

    def open_add(self):
        p = self.pal
        results = ft.Column(spacing=6)
        bar = ft.ProgressBar(value=0, color=T.GREEN)
        status = ft.Text("Ищу принтеры в сети…", size=13, color=p["muted"])
        ip_field = ft.TextField(label="Или добавить по IP", hint_text="например, 192.168.1.50", expand=True)

        def add(item):
            if self.cfg.find(item["hostname"]):
                self.toast("Этот принтер уже добавлен")
                return
            self._add_slot(PrinterEntry(hostname=item["hostname"] or item["ip"], ip=item["ip"], model=item.get("model", ""),
                                       kind=item.get("kind", "creality")))
            self.refresh_grid()
            self.toast(f"Добавлен: {item['hostname']}")
            item["_btn"].disabled, item["_btn"].content = True, "Добавлен"
            self.page.update()

        def row(item):
            btn = ft.FilledButton("Добавить", on_click=lambda _: add(item))
            item["_btn"] = btn
            if self.cfg.find(item["hostname"]):
                btn.disabled, btn.content = True, "Уже есть"
            note = [ft.Text(item["note"], size=12, color=T.YELLOW)] if item.get("note") else []
            return ft.Container(ft.Row([
                ft.Icon(ft.Icons.PRINT, color=T.GREEN),
                ft.Column([ft.Text(item["hostname"] or "Принтер", weight=ft.FontWeight.W_600),
                           ft.Text(f"{item.get('model', '')} · {item['ip']}", size=12, color=p["muted"]), *note], spacing=0, expand=True),
                btn]), padding=10, border_radius=4, bgcolor=p["pill"])

        pet = self.guest = self._mascot(120, p["glass_solid"])

        def mood(name):
            if pet:
                pet.mood = name

        async def run_scan():
            nets = candidate_networks([s.entry.ip for s in self.slots], self.cfg.settings.subnets)
            status.value = "Ищу: " + describe_nets(nets)
            self.page.update()

            def prog(k):
                bar.value = k
                try:
                    bar.update()
                except Exception:
                    pass
            found = await scan(nets, progress=prog)
            bar.value = 1
            results.controls = [row(f) for f in found] or [ft.Text(await general(), size=13, color=p["muted"])]
            status.value = f"Найдено: {len(found)}"
            mood("happy" if found else "oops")
            self.page.update()

        async def add_ip(_):
            ip = (ip_field.value or "").strip()
            if not ip:
                return
            status.value = f"Проверяю {ip}…"
            self.page.update()
            item = await identify(ip, 6)
            if not item:
                try:
                    v = await examine(ip)
                except ValueError:
                    status.value = "Это не похоже на адрес. Он выглядит так: 192.168.1.23"
                else:
                    log.info("Проверка адреса: %s", creality.last_probe_error)
                    status.value = f"{v.text} {v.steps[0]}. Если это Anycubic, включите на нём LAN-режим."
                self.page.update()
                return
            results.controls.insert(0, row(item))
            # запомним сеть, чтобы потом находить принтер при смене IP
            net = ".".join(ip.split(".")[:3]) + ".0/24"
            if net not in self.cfg.settings.subnets:
                self.cfg.settings.subnets.append(net)
                self.cfg.save()
            status.value = f"Найден {item['hostname']}"
            mood("happy")
            self.page.update()

        self.page.show_dialog(self._dialog("Добавить принтер", ft.Column([
            ft.Row(([pet.root] if pet else []) + [ft.Column([status, bar], spacing=12, expand=True)], spacing=16), results, ft.Row([ip_field, ft.FilledButton("Проверить", on_click=add_ip)])],
            tight=True, spacing=12, width=480, scroll=ft.ScrollMode.AUTO),
            [ft.TextButton("Готово", on_click=lambda _: self.close())]))
        self.page.run_task(run_scan)

    def open_settings(self):
        s, p = self.cfg.settings, self.pal
        look = LookView(self)
        anim = ft.Switch(label="Анимации", value=s.animations)
        ready = ft.TextField(label="«Можно снимать», когда стол остыл до, °C", value=str(s.ready_temp), width=320)
        nf = [("notify_finished", "Печать завершена"), ("notify_ready", "Можно снимать"), ("notify_paused", "Пауза"),
              ("notify_error", "Ошибка"), ("notify_offline", "Принтер пропал из сети"), ("notify_sound", "Звук уведомлений")]
        boxes = {k: ft.Checkbox(label=t, value=getattr(s, k)) for k, t in nf}
        shots = ft.Checkbox(label="Кнопка «Снимок» в окне камеры", value=s.camera_snapshots)
        keep = ft.Switch(label="Сохранять файлы с принтеров на компьютер", value=s.keep_files, tooltip="Копирует сам, пока принтер свободен. У каждого принтера своя папка")
        subnets = ft.TextField(label="Дополнительные сети для поиска (через запятую)", value=", ".join(s.subnets),
                               hint_text="обычно не нужно, находятся сами")

        labels = ft.Switch(label="Подписи у кнопок", value=s.labels, tooltip="Выключено: значки, что они значат, видно при наведении")
        boot_was = autostart.enabled()
        boot = ft.Switch(label="Запускать вместе с Windows, сразу к часам", value=boot_was, visible=autostart.available() and bool(self.tray))
        on_close = ft.Dropdown(label="Когда закрываю окно крестиком", value=s.on_close, width=320, visible=bool(self.tray), options=[
            ft.DropdownOption(key="tray", text="Спрятать к часам"), ft.DropdownOption(key="exit", text="Закрыть программу"),
            ft.DropdownOption(key="ask", text="Спросить")])

        # маскоты: живые картинки, выбранный обведён
        chosen, tiles = {"who": s.mascot if s.mascot in MASCOTS else "none"}, ft.Row(wrap=True, spacing=8, run_spacing=8)

        def everyone():
            return [*MASCOTS, "none"]

        def pick(who):
            chosen["who"] = who
            tiles.controls = [tile_for(w) for w in everyone()]
            tiles.update()

        def tile_for(who):
            on = chosen["who"] == who
            art = Mascot(who, p, p["pill"], 116, "happy" if on else "work", False).root if who != "none" else \
                ft.Container(ft.Icon(ft.Icons.BLOCK, size=34, color=p["muted"]), width=116, height=100, alignment=ft.Alignment.CENTER)
            return ft.Container(ft.Column([art, ft.Text(MASCOTS[who][0] if who in MASCOTS else "Без маскота", size=13, color=p["text"])], spacing=4, tight=True,
                                          horizontal_alignment=ft.CrossAxisAlignment.CENTER), padding=ft.Padding(12, 10, 12, 8), bgcolor=p["pill"], border_radius=min(12, p["radius"]),
                                border=ft.Border.all(2, p["ok"] if on else "#00000000"), on_click=lambda e: pick(who))
        tiles.controls = [tile_for(w) for w in everyone()]

        def save(_):
            s.animations, s.mascot = anim.value, chosen["who"]
            s.on_close, s.labels = on_close.value, labels.value
            if boot.value != boot_was:
                try:
                    autostart.set_enabled(boot.value)
                except RuntimeError as ex:
                    self.toast(str(ex))
            try:
                s.ready_temp = max(20, min(80, int(ready.value)))
            except ValueError:
                pass
            for k, b in boxes.items():
                setattr(s, k, b.value)
            s.camera_snapshots, s.keep_files = shots.value, keep.value
            s.subnets = [x.strip() for x in (subnets.value or "").split(",") if x.strip()]
            self.cfg.save()
            self.close()
            self.restyle()

        before = (s.theme, s.look, dict(s.palettes))

        def cancel(_):
            """Оформление меняется сразу, поэтому «Отмена» возвращает прежнее."""
            self.close()
            if (s.theme, s.look, s.palettes) != before:
                s.theme, s.look, s.palettes = before
                self.cfg.save()
                self.restyle()

        look_box = look.section()
        dlg = look.dlg = self._dialog("Настройки", ft.Column([
            look_box, ft.Text("Маскот", weight=ft.FontWeight.W_600), tiles, ft.Row([anim, labels], wrap=True, spacing=24), ft.Divider(),
            ft.Text("Окно", weight=ft.FontWeight.W_600, visible=bool(self.tray)), on_close, boot,
            ft.Text("Печать", weight=ft.FontWeight.W_600), ready, keep,
            ft.Text("Уведомления", weight=ft.FontWeight.W_600), *boxes.values(),
            ft.Text("Камера", weight=ft.FontWeight.W_600), shots,
            ft.Text("Сеть", weight=ft.FontWeight.W_600), subnets,
        ], tight=True, spacing=10, width=min(724, self.win[0] - 90), scroll=ft.ScrollMode.AUTO, height=min(620, self.win[1] - 190)),
            [ft.TextButton("Отмена", on_click=cancel), ft.FilledButton("Сохранить", on_click=save)])
        self.page.show_dialog(dlg)

    def open_restore(self):
        RestoreView(self).open()

    def open_about(self, section="main"):
        AboutView(self, section).open()


async def main(page: ft.Page):
    app = PrintHubApp(page)
    app.build()
    app.start()
