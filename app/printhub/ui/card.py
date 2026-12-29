"""Карточка принтера и деталь, которую на ней печатает хотенд.

PartArt     — рисунок: стол, слои и хотенд. Один на все оформления.
CardBase    — тексты, кнопки и подробности. Что где стоит, решают наследники:
PrinterCard — «Мастерская»: слева деталь, справа главное крупно.
GlassCard   — «Спокойное стекло»: высокая карточка, деталь посередине.
Строки и панель оформления «Пульт» — в console_view.py.

Этапы (view):
  heat   — нагрев: хотенд ждёт у стола, сопло меняет цвет
  print  — печать: хотенд ездит по текущему слою, под соплом горячий пластик, позади он остывает
  pause  — пауза: хотенд приподнят; stopping — остановка
  done   — готово: по детали снизу вверх пробегает блик, хотенд уезжает наверх
  cool   — остывание: деталь из оранжевой становится зелёной, поднимается пар
  ready  — можно снимать: вся карточка зелёная
  idle   — свободен; offline — нет связи; error — ошибка
"""
import asyncio
import math

import flet as ft
import flet.canvas as cv

from . import theme as T
from .buttons import bed_icon, nozzle_icon
from ..looks import contrast, visible_on
from .part import N, TOP, VIEW_H, VIEW_W, clip, layer_y, shape_for

PASS = 3.2             # секунд на один проход хотенда вдоль слоя
PARK = (168.0, 6.0)    # где хотенд стоит, когда печати нет
LABELS = {"heat": "Греется", "print": "Печатает", "pause": "Пауза", "stopping": "Останавливается", "done": "Готово",
          "cool": "Остывает", "ready": "Готово", "idle": "Свободен", "offline": "Нет связи", "error": "Ошибка"}


def fmt_time(sec: int) -> str:
    sec = max(0, int(sec))
    h, m = sec // 3600, (sec % 3600) // 60
    return f"{h} ч {m} мин" if h else f"{m} мин"


def stroke(color, width):
    return ft.Paint(color=color, stroke_width=width, style=ft.PaintingStyle.STROKE, stroke_cap=ft.StrokeCap.ROUND,
                    stroke_join=ft.StrokeJoin.ROUND)


def fill(color):
    return ft.Paint(color=color, style=ft.PaintingStyle.FILL)


class PartArt:
    """Стол, слои детали и хотенд. Неподвижное и подвижное на разных холстах, чтобы не перерисовывать лишнее."""

    def __init__(self, pal, settings):
        p = self.pal = pal
        self.settings = settings
        self.state, self.view, self.plastic, self.t0 = None, "offline", None, 0.0
        self._static_key = None
        self.w = self.h = 0
        self.static_canvas = cv.Canvas([], left=0, top=0)
        self.canvas = cv.Canvas([], left=0, top=0)
        self.rail = cv.Line(0, 0, 0, 0, paint=stroke(p["ghost"], 2))
        self.now = cv.Path([], paint=stroke(p["line"], 5))
        self.trail = [cv.Path([], paint=stroke(p["line"], 5)) for _ in range(3)]
        self.wave = cv.Path([], paint=stroke("#FFFFFF", 5))
        self.fins = cv.Path([], paint=stroke(p["fins"], 2))
        self.block = cv.Rect(0, 0, 10, 10, border_radius=3, paint=fill(p["head"]))
        self.nozzle = cv.Path([], paint=fill(p["fins"]))
        self.steam = cv.Path([], paint=stroke("#00000000", 2))
        self.canvas.shapes = [self.rail, self.now, *self.trail, self.wave, self.steam, self.fins, self.block, self.nozzle]
        self.root = ft.Stack([self.static_canvas, self.canvas])
        self.set_size(VIEW_W, VIEW_H)

    def set_size(self, w, h):
        self.w, self.h = w, h
        self.k = max(0.05, min(w / VIEW_W, h / VIEW_H))              # масштаб рисунка
        self.ox, self.oy = (w - VIEW_W * self.k) / 2, (h - VIEW_H * self.k) / 2 + TOP * self.k
        for c in (self.root, self.static_canvas, self.canvas):
            c.width, c.height = w, h
        self._static_key = None

    @property
    def animated(self) -> bool:
        return self.settings.animations and self.view in ("heat", "print", "done", "cool")

    @property
    def part_color(self) -> str:
        return visible_on(self.plastic or self.pal["line"], self.pal["card"])

    def _pt(self, x, y):
        return self.ox + x * self.k, self.oy + y * self.k

    def _rows(self, rows):
        """Отрезки [(номер слоя, список отрезков)] → элементы пути."""
        els = []
        for i, row in rows:
            for a, b in row:
                x0, y = self._pt(a, layer_y(i))
                els += [cv.Path.MoveTo(x0, y), cv.Path.LineTo(self.ox + b * self.k, y)]
        return els

    def _share(self) -> float:
        """Какая часть высоты напечатана: по слоям, а если принтер их не сообщил — по проценту."""
        s = self.state
        if self.view in ("done", "cool", "ready"):
            return 1.0
        if self.view not in ("print", "pause", "stopping", "error"):
            return 0.0
        return max(0.0, min(1.0, s.layer / s.total_layers if s.total_layers and s.layer else s.progress))

    def _draw_static(self, share, shape):
        """Готовые слои, контур будущих и стол. Вызывается, только когда что-то изменилось."""
        p, view, s, k = self.pal, self.view, self.state, self.k
        ghost = "#7FC79A" if view == "ready" else p["ghost"]
        empty = view in ("idle", "offline") or (view == "error" and not share)
        part = "#FFFFFF" if view == "ready" else p["bad"] if view == "error" else self.part_color
        if view in ("done", "cool"):
            part = T.mix(self.part_color, T.ORANGE, (s.bed - 32) / 40)            # тёплая деталь остывает до зелёной
        cur = N if share >= 1 else int(share * N)
        key = (cur, part, empty, view == "ready", id(shape), self.w, self.h)
        if key == self._static_key:
            return False
        self._static_key = key
        x0, y0 = self._pt(4, 191)
        shapes = [cv.Line(x0, y0, self.ox + 196 * k, y0, paint=stroke(ghost, 3 * k))]
        if not empty:
            shapes = [cv.Path(self._rows((i, shape[i]) for i in range(cur, N)), paint=stroke(ghost, max(1.0, 1.4 * k))),
                      cv.Path(self._rows((i, shape[i]) for i in range(cur)), paint=stroke(part, 5.6 * k)), *shapes]
        self.static_canvas.shapes = shapes
        return True

    def draw(self, now: float) -> bool:
        """Передвинуть хотенд. Возвращает True, если изменились и неподвижные слои."""
        s, view, p, k = self.state, self.view, self.pal, self.k
        if s is None:
            return False
        e, anim = now - self.t0, self.settings.animations
        shape, share = shape_for(s.file), self._share()
        changed = self._draw_static(share, shape)
        self.now.elements, self.wave.elements, self.steam.elements = [], [], []
        for t in self.trail:
            t.elements = []
        hx, hy = PARK
        if view in ("print", "pause", "stopping", "error") and share < 1 and (share or view != "error"):
            i = int(share * N)
            row, y = shape[i], layer_y(i)
            a, b, part_done = row[0][0], row[-1][1], share * N - i
            ph = (e / PASS) % 2 if anim and view == "print" else 0.35 if view == "print" else 0.0
            right = ph < 1
            q = ph if right else 2 - ph
            hx, hy = a + (b - a) * q, y - 3
            if view == "print":
                fresh = T.mix(self.part_color, "#FFFFFF" if p["dark"] else p["card"], 0.5)
                # слой толстеет, пока печатается; за соплом хвост: горячий → тёплый → остывший
                self.now.elements, self.now.paint = self._rows([(i, row)]), stroke(fresh, (1.6 + 4 * part_done) * k)
                for t, (d0, d1, c) in zip(self.trail, ((26, 38, 0.3), (13, 26, 0.65), (0, 13, 1.0))):
                    seg = clip(row, hx - d1, hx - d0) if right else clip(row, hx + d0, hx + d1)
                    t.elements, t.paint = self._rows([(i, seg)]), stroke(T.mix(fresh, T.ORANGE, c), 5.6 * k)
            else:
                hy -= 12                                                    # приподнят
        elif view == "heat":
            hx, hy = 26, 176
        elif view == "done" and anim:
            hy = max(PARK[1], layer_y(N - 1) - 3 - e * 8)
            c = int(e * 12)                                                 # блик бежит снизу вверх
            self.wave.elements = self._rows((i, shape[i]) for i in range(max(0, c - 3), min(N, c)))
            self.wave.paint = stroke("#FFFFFF", 5.6 * k)
        # хотенд: (x, y) — кончик сопла
        x, y = self._pt(hx, hy)
        off = view == "offline"
        self.rail.x1, self.rail.x2, self.rail.y1, self.rail.y2 = self._pt(4, 0)[0], self._pt(196, 0)[0], y - 19.5 * k, y - 19.5 * k
        self.rail.paint = stroke("#7FC79A" if view == "ready" else p["ghost"], 2.2 * k)
        els = []
        for d in (32, 36.5, 41):
            els += [cv.Path.MoveTo(x - 11 * k, y - d * k), cv.Path.LineTo(x + 11 * k, y - d * k)]
        self.fins.elements, self.fins.paint = els, stroke(p["ghost"] if off else p["fins"] if view != "ready" else "#C3E8D0", 2.6 * k)
        b = self.block
        b.x, b.y, b.width, b.height, b.border_radius = x - 20 * k, y - 28 * k, 40 * k, 17 * k, 3.5 * k
        b.paint = fill(p["ghost"] if off else "#FFFFFF" if view == "ready" else p["head"])
        self.nozzle.elements = [cv.Path.MoveTo(x - 7 * k, y - 11 * k), cv.Path.LineTo(x + 7 * k, y - 11 * k),
                                cv.Path.LineTo(x + 2.5 * k, y), cv.Path.LineTo(x - 2.5 * k, y), cv.Path.Close()]
        self.nozzle.paint = fill(p["ghost"] if off else T.heat_color(s.nozzle))
        # пар, пока деталь остывает
        warm = max(0.0, min(1.0, (s.bed - 30) / 30)) if view == "cool" and anim else 0
        if warm > 0.03:
            top = layer_y(N - 1) - 6
            for n, dx in enumerate((-26, 0, 26)):
                up = (e * 9 + n * 9) % 27
                sx, sy = self._pt(sum(shape[-1][0]) / 2 + dx * 0.6, top - up)
                self.steam.elements += [cv.Path.MoveTo(sx, sy), cv.Path.QuadraticTo(sx + 5 * k * math.sin(e * 2 + n), sy - 5 * k, sx, sy - 10 * k)]
            self.steam.paint = stroke(T.alpha(p["steam"], 0.75 * warm), 2 * k)
        return changed

    def redraw(self, now: float):
        changed = self.draw(now)
        try:
            if changed:
                self.static_canvas.update()
            self.canvas.update()
        except Exception:
            pass


class CardBase:
    """Общее для всех оформлений: данные и элементы. Сам элемент интерфейса — self.root, его собирает build()."""
    BIG = "Sofia Heavy"

    def __init__(self, entry, pal, on_open, on_rename, settings, on_copy=None, on_module=None, on_taken=None, on_enter=None):
        self.entry, self.pal, self.settings = entry, pal, settings
        self.view, self.state = "offline", None
        self.mac_failed = False      # MAC узнать не удалось (например, принтер за другим роутером)
        self.hovered = False
        self.hint = None             # подсказка у мышки, одна на всё окно
        self.on_badge = False        # мышка над значком, у которого своя подсказка
        self.modules = {}            # что показать: ответ принтера + решения человека
        self.plastic = None          # цвет пластика этого принтера; None — цвет палитры
        self._mods_shown = None
        self.w = self.h = 0
        self.on_open = on_open
        self.on_module = on_module or (lambda card, what: None)
        self.on_copy = on_copy or (lambda text, what: None)
        self.on_enter = on_enter or (lambda card: None)
        self.on_taken = on_taken or (lambda card: None)
        self.art = PartArt(pal, settings)
        self.make()
        self.edit_btn.on_click = lambda e: on_rename(self)
        self.root = self.build()
        self.paint()

    def make(self):
        """Элементы с данными. Размеры и места задаёт оформление."""
        p = self.pal
        cut = dict(no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS)
        self.name_txt = ft.Text(font_family=p["font_name"], expand=True, **cut)
        self.edit_btn = ft.IconButton(ft.Icons.EDIT_OUTLINED, icon_size=17, tooltip="Имя, место и цвет пластика", width=36, height=36, opacity=0, on_hover=self._on_badge)
        self.status_txt = ft.Text(size=16, font_family=p["font_b"], **cut)
        self.pct_txt = ft.Text(font_family=p["font_num"], no_wrap=True, style=ft.TextStyle(height=1.0))
        self.time_txt = ft.Text(size=18, font_family=p["font_b"], max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)
        self.place_txt = ft.Text(size=15, expand=True, **cut)
        self.mods = ft.Row(spacing=2, tight=True)
        self.taken_btn = ft.FilledButton("Деталь снята", visible=False, on_click=lambda e: self.on_taken(self), height=44,
                                         style=ft.ButtonStyle(bgcolor="#FFFFFF", color=T.GREEN_DARK, padding=ft.Padding(18, 0, 18, 0),
                                                              shape=ft.RoundedRectangleBorder(radius=min(12, p["radius"])),
                                                              text_style=ft.TextStyle(size=16, font_family=p["font_b"])))
        # подробности
        self.file_txt = ft.Text(size=14, font_family=p["font_b"], color=p["text"], **cut)
        self.sub_txt = ft.Text(size=13, color=p["muted"], max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)
        self.noz_txt = ft.Text(size=14, font_family=p["font_b"], color=p["text"])
        self.bed_txt = ft.Text(size=14, font_family=p["font_b"], color=p["text"])
        self.ip_chip, self.ip_val = self._net_chip("IP")
        self.mac_chip, self.mac_val = self._net_chip("MAC")

    hint_picture = None

    def hint_shown(self):
        """Подсказка показалась. Карточке догружать нечего."""

    def hint_rows(self):
        """Подробности для подсказки у мышки: (заголовок, пояснение, [(значок, имя, значение)])."""
        s, v = self.state, self.view
        if s is None or v == "offline":
            return self.model, "Нажмите, и я скажу, что мешает связи", []

        def icon(name):
            return lambda color: ft.Icon(name, size=18, color=color)
        rows = []
        if v in ("print", "pause", "stopping") and s.total_layers:
            rows.append((icon(ft.Icons.LAYERS_OUTLINED), "Слой", f"{s.layer} из {s.total_layers}"))
        rows += [(nozzle_icon, "Сопло", self.noz_txt.value), (bed_icon, "Стол", self.bed_txt.value)]
        if self.modules.get("chamber"):
            rows.append((icon(ft.Icons.THERMOSTAT), "В корпусе", f"{self.modules['chamber']}°"))
        return (self.file_txt.value or self.model).removesuffix(".gcode"), self.sub_txt.value if v == "heat" else "", rows

    def frame(self, content):
        p = self.pal
        content = ft.GestureDetector(content, on_hover=self._on_move, hover_interval=25)
        return ft.Container(content, border_radius=p["radius"], blur=ft.Blur(24, 24) if p["card_alpha"] < 1 else None,
                            clip_behavior=ft.ClipBehavior.HARD_EDGE, on_click=lambda e: self.on_open(self), on_hover=self._on_hover)

    # что переопределяют оформления
    def build(self):
        raise NotImplementedError

    def set_size(self, w, h):
        raise NotImplementedError

    def fit(self):
        """Подобрать размер крупного числа под текст."""

    def show_details(self, on: bool):
        self.edit_btn.opacity = 1 if on else 0

    def paint(self):
        """Цвета карточки под этап: обычная, «можно снимать» (зелёная) или ошибка (красный контур)."""
        p, ready = self.pal, self.view == "ready"
        self.root.bgcolor = p["ready"] if ready else T.alpha(p["card"], p["card_alpha"])
        if self.view == "error":
            width, color = max(3, p["border"]), p["bad"]
        elif ready:                                  # на зелёном фоне зелёной карточке нужен светлый край
            width, color = (2, "#A5EBC1") if contrast(p["ready"], p["ground"]) < 1.6 else (1, p["ready"])
        else:
            width, color = p["border"], p["edge"]
        self.root.border = ft.Border.all(width, color)
        main, soft = ("#FFFFFF", "#DDF3E4") if ready else (p["text"], p["muted"])
        self.name_txt.color = self.pct_txt.color = self.time_txt.color = main
        self.place_txt.color = self.edit_btn.icon_color = soft
        self.status_txt.color = "#FFFFFF" if ready else self.state_color()
        self.taken_btn.visible = ready

    def state_color(self):
        p = self.pal
        return {"heat": p["warm"], "cool": p["warm"], "pause": p["warm"], "stopping": p["warm"], "print": p["ok"], "done": p["ok"],
                "ready": p["ok"], "offline": p["bad"], "error": p["bad"]}.get(self.view, p["muted"])

    @property
    def animated(self) -> bool:
        return self.art.animated

    def draw(self, now):
        return self.art.draw(now)

    def redraw(self, now):
        self.art.redraw(now)

    def _net_chip(self, label):
        p = self.pal
        value = ft.Text(size=13, color=p["text"], font_family="Consolas", no_wrap=True, expand=True)
        icon = ft.Icon(ft.Icons.CONTENT_COPY_ROUNDED, size=14, color=p["muted"])
        chip = ft.Container(
            ft.Row([ft.Text(label, size=12, color=p["muted"], width=30), value, icon], spacing=4,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding(8, 5, 8, 5), border_radius=4, bgcolor=p["pill"],
            tooltip=f"Нажмите, чтобы скопировать {label}", ink=True, on_click=lambda e: self._copy(value.value, label, icon))
        return chip, value

    # ---------- наведение и копирование ----------
    def _on_hover(self, e):
        inside = e.data is True or str(e.data).lower() == "true"
        if inside:
            self.on_enter(self)
        self.set_hover(inside)

    def _on_move(self, e):
        if not self.hint:
            return
        # у карандаша и значков внизу свои подсказки, две сразу не показываем
        if self.on_badge or (e.local_position.x > self.w - 66 and e.local_position.y < 62):
            self.hint.leave(self)
        else:
            self.hint.move(self, e.global_position.x, e.global_position.y)

    def _on_badge(self, e):
        self.on_badge = e.data is True or str(e.data).lower() == "true"
        if self.on_badge and self.hint:
            self.hint.leave(self)

    def set_hover(self, inside: bool, update=True):
        if inside == self.hovered:
            return
        self.hovered = inside
        if not inside:
            self.on_badge = False
            if self.hint:
                self.hint.leave(self)
        self.show_details(inside)
        if not update:
            return
        try:
            self.root.update()
        except Exception:
            pass

    def _copy(self, text, label, icon):
        if not text or text in ("—", "узнаю…"):
            return
        self.on_copy(text, label)
        icon.icon, icon.color = ft.Icons.CHECK_ROUNDED, self.pal["ok"]     # галочка на секунду: скопировано
        try:
            icon.update()
        except Exception:
            return

        async def back():
            await asyncio.sleep(1.2)
            icon.icon, icon.color = ft.Icons.CONTENT_COPY_ROUNDED, self.pal["muted"]
            try:
                icon.update()
            except Exception:
                pass
        try:
            self._back_task = asyncio.get_running_loop().create_task(back())
        except RuntimeError:
            pass

    def net_block(self):
        """Адреса для окна принтера: каждый раз новые плашки, свежий MAC попадает в них сам (find_mac)."""
        ip, self.ip_val = self._net_chip("IP")
        mac, self.mac_val = self._net_chip("MAC")
        ip.expand = mac.expand = True
        self.set_net_texts()
        return ft.Row([ip, mac], spacing=8, visible=False)

    def set_net_texts(self):
        self.ip_val.value = self.entry.ip or "—"
        self.mac_val.value = self.entry.mac or ("—" if self.view == "offline" or self.mac_failed else "узнаю…")

    # ---------- данные ----------
    @property
    def model(self) -> str:
        m = self.entry.model or (self.state.model if self.state else "") or "Принтер"
        return m.removeprefix("Anycubic ")

    def set_entry_texts(self):
        self.name_txt.value = self.entry.title
        self.place_txt.value = self.entry.place or self.model

    def _set_modules(self, s, view):
        """Маленькие значки того, что есть у принтера. Перерисовываем, только если что-то изменилось."""
        m, p = self.modules, self.pal
        ace = [] if view == "offline" else s.ace
        sign = repr((m, ace, view == "ready"))
        if sign == self._mods_shown:
            return
        self._mods_shown, out = sign, []
        self.on_badge = False
        soft = "#DDF3E4" if view == "ready" else p["muted"]

        def badge(content, tip, what=None):
            out.append(ft.Container(content, height=30, padding=ft.Padding(5, 5, 5, 5), border_radius=4, tooltip=tip, ink=bool(what), on_hover=self._on_badge,
                                    on_click=(lambda e, w=what: self.on_module(self, w)) if what else None))

        def icon(name, color=None):
            return ft.Icon(name, size=19, color=color or soft)

        if ace:
            tip = "ACE Pro\n" + "\n".join(
                f"Слот {a['slot']}: " + ("пусто" if a["empty"] else a["type"] + (" (заправлен)" if a["loaded"] else "")) for a in ace)
            badge(ft.Row([ft.Container(width=11, height=11, border_radius=6, bgcolor=None if a["empty"] else a["color"] or soft,
                                       border=ft.Border.all(1, soft)) for a in ace[:8]], spacing=3, tight=True), tip)
        if m.get("cfs"):
            badge(icon(ft.Icons.PALETTE_OUTLINED), "Подключён блок катушек CFS")
        if m.get("usb"):
            badge(icon(ft.Icons.USB), "Вставлена флешка")
        if "light" in m:
            on = m["light"] == 1
            badge(icon(ft.Icons.LIGHTBULB if on else ft.Icons.LIGHTBULB_OUTLINE, T.YELLOW if on else None),
                  "Подсветка включена. Нажмите, чтобы выключить" if on else "Подсветка выключена. Нажмите, чтобы включить", "light")
        if m.get("camera"):
            badge(icon(ft.Icons.VIDEOCAM_OUTLINED), "Открыть камеру", "camera")
        self.mods.controls = out

    def apply(self, state, view: str, ready_temp: int, now: float):
        """Обновить тексты по свежему состоянию принтера (раз в ~секунду)."""
        if view != self.view or not self.art.t0:
            self.art.t0 = now
        self.state, self.view = state, view
        self.art.state, self.art.view, self.art.plastic = state, view, self.plastic
        s = state
        self.set_entry_texts()
        self._set_modules(s, view)
        self.status_txt.value = LABELS.get(view, "—")
        sub = ""
        if view == "heat":
            big = f"{round(s.nozzle)}°"
            sub = "Калибровка и очистка сопла" if s.selftest not in (0, 100) else "Подготовка к печати"
            left = f"Сопло греется до {round(s.nozzle_target)}°" if s.nozzle_target and s.nozzle < s.nozzle_target - 8 else sub
        elif view in ("print", "pause", "stopping"):
            big = f"{min(99, int(s.progress * 100 + 0.001))}%"        # 100% только когда печать правда закончена
            sub = f"Слой {s.layer} из {s.total_layers}" if s.total_layers else ""
            left = f"Осталось {fmt_time(s.left_s)}" if s.left_s > 0 else sub
        elif view in ("done", "cool"):
            big, left = f"{round(s.bed)}°", f"Стол остывает до {ready_temp}°"
        elif view == "ready":
            big, left = f"{round(s.bed)}°", "Стол остыл, можно снимать"
        elif view == "offline":
            big, left = "—", s.why or s.note or "Ищу в сети…"
        elif view == "error":
            big, left = str(s.error or "!"), "Код ошибки. Проверьте принтер"
        else:
            big, left = "—", "Можно печатать"
        self.pct_txt.value, self.time_txt.value = big, left
        self.fit()
        chamber = self.modules.get("chamber")
        self.sub_txt.value = " · ".join(x for x in (sub, f"в корпусе {chamber}°" if chamber else "") if x)
        self.sub_txt.visible = bool(self.sub_txt.value)
        self.file_txt.value = s.file if s.file and view not in ("idle", "offline", "error") else self.model

        def tt(t, tg):
            return f"{round(t)}°" + (f" / {round(tg)}°" if tg else "")
        self.noz_txt.value, self.bed_txt.value = tt(s.nozzle, s.nozzle_target), tt(s.bed, s.bed_target)
        self.paint()


class PrinterCard(CardBase):
    """«Мастерская»."""

    def build(self):
        self.info = ft.Container(ft.Column([
            ft.Row([self.name_txt, self.edit_btn], spacing=0, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self.status_txt, ft.Container(expand=True), self.pct_txt, self.time_txt,
            ft.Row([self.place_txt, self.mods], spacing=6, height=30, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self.taken_btn], spacing=4), top=0, right=0, bottom=0, padding=ft.Padding(4, 18, 20, 18))
        self.art.root.left, self.art.root.top = 12, 14
        self.stack = ft.Stack([self.art.root, self.info])
        return self.frame(self.stack)

    def set_size(self, w: float, h: float):
        if (w, h) == (self.w, self.h):
            return
        self.w, self.h = w, h
        self.root.width, self.root.height = self.stack.width, self.stack.height = w, h
        art = min(w * (0.4 if w < 480 else 0.46), h * 1.25)
        self.art.set_size(art - 16, h - 28)
        self.info.left = art + 8
        self.text_w = w - art - 32
        self.name_txt.size = max(26, min(40, h * 0.105))
        self.fit()

    def fit(self):
        if self.h:
            p = self.pal
            n = max(3, len(self.pct_txt.value or ""))
            # у готовой детали снизу кнопка: числу остаётся то, что не заняли имя, две строки пояснения, место и кнопка
            tall = min(self.h * 0.25, self.h - 254) if self.view == "ready" else self.h * 0.31
            self.pct_txt.size = round(max(40, min(170, tall, self.text_w / (p["digit"] * n))))


class GlassCard(CardBase):
    """«Спокойное стекло»: сверху имя, посередине деталь, внизу крупное число."""

    def build(self):
        self.art_box = ft.Container(self.art.root, alignment=ft.Alignment.CENTER, expand=True)
        self.info = ft.Container(ft.Column([
            ft.Row([self.name_txt, self.edit_btn], spacing=0, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self.status_txt, self.art_box, self.pct_txt, self.time_txt,
            ft.Row([self.place_txt, self.mods], spacing=6, height=30, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self.taken_btn], spacing=4), left=0, right=0, top=0, bottom=0, padding=ft.Padding(24, 20, 20, 18))
        self.stack = ft.Stack([self.info])
        return self.frame(self.stack)

    def set_size(self, w: float, h: float):
        if (w, h) == (self.w, self.h):
            return
        self.w, self.h = w, h
        self.root.width, self.root.height = self.stack.width, self.stack.height = w, h
        self.name_txt.size = max(22, min(30, h * 0.045))
        self.fit()

    def fit(self):
        if not self.h:
            return
        n = max(3, len(self.pct_txt.value or ""))
        self.pct_txt.size = big = round(max(44, min(84, self.h * 0.11, (self.w - 48) / (self.pal["digit"] * n))))
        # всё, что не деталь: имя, состояние, число, время, место, кнопка и отступы
        rest = 44 + 24 + big + 28 + 30 + 38 + 34 + (48 if self.view == "ready" else 0)
        size = (self.w - 44, max(60, self.h - rest))
        if size != (self.art.w, self.art.h):
            self.art.set_size(*size)
