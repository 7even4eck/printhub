"""Стеклянная карточка принтера с «линией печати» по периметру и живым мини-хотендом.

Этапы анимации (view):
  heat   — нагрев: сопло разгорается, дрожит воздух, снизу тёплое свечение стола
  print  — печать: хотенд едет по краю карточки и покачивается, за ним тянется линия
  pause  — пауза: хотенд приподнят, линия жёлтая
  done   — готово: линия замкнулась, по ней пробегает блик
  cool   — остывание: свечение гаснет, поднимается пар
  ready  — можно снимать: зелёная плашка с галочкой
  idle   — свободен; offline — нет связи; error — ошибка
"""
import math

import flet as ft
import flet.canvas as cv

from . import theme as T

W, H = 360, 440
X0, Y0, X1, B, R, SX = 8, 8, W - 8, H - 8, 24, 250


def _perimeter_points(n=240):
    """Точки вдоль скруглённого прямоугольника, начиная снизу справа и влево (как в логотипе)."""
    q = math.pi * R / 2
    side = (B - R) - (Y0 + R)
    top = (X1 - R) - (X0 + R)
    segs = [
        (SX - (X0 + R), lambda k: (SX - k * (SX - X0 - R), B)),
        (q, lambda k: (X0 + R + R * math.cos(math.pi / 2 + k * math.pi / 2), B - R + R * math.sin(math.pi / 2 + k * math.pi / 2))),
        (side, lambda k: (X0, B - R - k * side)),
        (q, lambda k: (X0 + R + R * math.cos(math.pi + k * math.pi / 2), Y0 + R + R * math.sin(math.pi + k * math.pi / 2))),
        (top, lambda k: (X0 + R + k * top, Y0)),
        (q, lambda k: (X1 - R + R * math.cos(1.5 * math.pi + k * math.pi / 2), Y0 + R + R * math.sin(1.5 * math.pi + k * math.pi / 2))),
        (side, lambda k: (X1, Y0 + R + k * side)),
        (q, lambda k: (X1 - R + R * math.cos(k * math.pi / 2), B - R + R * math.sin(k * math.pi / 2))),
        ((X1 - R) - SX, lambda k: (X1 - R - k * ((X1 - R) - SX), B)),
    ]
    total = sum(s[0] for s in segs)
    pts = []
    for i in range(n + 1):
        d = total * i / n
        for length, fn in segs:
            if d <= length or fn is segs[-1][1]:
                pts.append(fn(min(1.0, d / length) if length else 0))
                break
            d -= length
    return pts


PTS = _perimeter_points()


def point_at(f: float):
    f = max(0.0, min(1.0, f))
    i = f * (len(PTS) - 1)
    a, b = PTS[int(i)], PTS[min(len(PTS) - 1, int(i) + 1)]
    k = i - int(i)
    return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k


def _path_upto(f: float):
    n = max(1, int(f * (len(PTS) - 1)))
    els = [cv.Path.MoveTo(*PTS[0])] + [cv.Path.LineTo(*p) for p in PTS[1:n + 1]]
    if f >= 1:
        els.append(cv.Path.LineTo(*PTS[-1]))
    return els


def fmt_time(sec: int) -> str:
    sec = max(0, int(sec))
    h, m = sec // 3600, (sec % 3600) // 60
    return f"{h} ч {m} мин" if h else f"{m} мин"


def stroke(color, width, dash=None):
    return ft.Paint(color=color, stroke_width=width, style=ft.PaintingStyle.STROKE, stroke_cap=ft.StrokeCap.ROUND,
                    stroke_join=ft.StrokeJoin.ROUND, stroke_dash_pattern=dash)


def fill(color, blur=None):
    return ft.Paint(color=color, style=ft.PaintingStyle.FILL, blur_image=blur)


class PrinterCard:
    """Обычный Python-класс; сам элемент интерфейса — self.root."""

    def __init__(self, entry, pal, on_open, on_rename, settings, on_copy=None, on_module=None):
        self.entry = entry
        self.pal = pal
        self.settings = settings
        self.view = "offline"
        self.state = None
        self._f_drawn = -1.0
        self.mac_failed = False      # MAC узнать не удалось (например, принтер за другим роутером)
        self._view_t0 = 0.0
        self._build()
        self.on_module = on_module or (lambda card, what: None)
        self.on_copy = on_copy or (lambda text, what: None)
        self.root = ft.Container(content=self.stack, width=W, height=H, on_click=lambda e: on_open(self),
                                 border_radius=30, on_hover=self._on_hover)
        self.edit_btn.on_click = lambda e: on_rename(self)

    # ---------- IP и MAC при наведении ----------
    def _on_hover(self, e):
        inside = e.data is True or str(e.data).lower() == "true"
        if inside:
            self.set_net_texts()
        if self.net_box.visible != inside:
            self.net_box.visible = inside
            try:
                self.net_box.update()
            except Exception:
                pass

    def _net_chip(self, label):
        p = self.pal
        value = ft.Text(size=13, weight=ft.FontWeight.W_600, color=p["text"], font_family="Consolas",
                        no_wrap=True, expand=True)
        icon = ft.Icon(ft.Icons.CONTENT_COPY_ROUNDED, size=15, color=p["muted"])
        chip = ft.Container(
            ft.Row([ft.Text(label, size=11, weight=ft.FontWeight.W_700, color=p["muted"], width=32), value, icon],
                   spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding(12, 7, 10, 7), border_radius=12, bgcolor=p["pill"],
            tooltip=f"Нажмите, чтобы скопировать {label}", ink=True,
            on_click=lambda e: self._copy(value.value, label, icon))
        return chip, value

    def _copy(self, text, label, icon):
        if not text or text in ("—", "узнаю…"):
            return
        self.on_copy(text, label)
        icon.name, icon.color = ft.Icons.CHECK_ROUNDED, T.GREEN_LIGHT     # галочка на секунду — скопировано
        try:
            icon.update()
        except Exception:
            return

        async def back():
            import asyncio
            await asyncio.sleep(1.2)
            icon.name, icon.color = ft.Icons.CONTENT_COPY_ROUNDED, self.pal["muted"]
            try:
                icon.update()
            except Exception:
                pass
        try:
            import asyncio
            self._back_task = asyncio.get_running_loop().create_task(back())
        except RuntimeError:
            pass

    def set_net_texts(self):
        self.ip_val.value = self.entry.ip or "—"
        self.mac_val.value = self.entry.mac or ("—" if self.view == "offline" or self.mac_failed else "узнаю…")

    # ---------- построение ----------
    def _build(self):
        p = self.pal
        self.bed_glow = ft.Container(left=0, right=0, bottom=0, height=90)
        self.glass = ft.Container(
            left=0, top=0, width=W, height=H, border_radius=30,
            bgcolor=p["glass"] if self.settings.glass else p["glass_solid"],
            blur=ft.Blur(22, 22) if self.settings.glass else None,
            border=ft.Border.all(1, p["edge"]),
            shadow=ft.BoxShadow(blur_radius=40, color=p["shadow"], offset=ft.Offset(0, 16)),
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            content=ft.Stack([self.bed_glow], width=W, height=H),
        )
        self.name_txt = ft.Text(size=19, weight=ft.FontWeight.W_700, color=p["text"], no_wrap=True,
                                overflow=ft.TextOverflow.ELLIPSIS, expand=True)
        self.edit_btn = ft.IconButton(ft.Icons.EDIT_OUTLINED, icon_size=16, icon_color=p["muted"],
                                      tooltip="Переименовать принтер", width=34, height=34)
        self.place_txt = ft.Text(size=12, color=p["muted"], no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS, expand=True)
        self.status_dot = ft.Container(width=8, height=8, border_radius=4)
        self.status_txt = ft.Text(size=12, weight=ft.FontWeight.W_600, color=p["text"])
        status_pill = ft.Container(ft.Row([self.status_dot, self.status_txt], spacing=6, tight=True),
                                   padding=ft.Padding(10, 4, 10, 4), border_radius=999, bgcolor=p["pill"])
        header = ft.Column([
            ft.Row([self.name_txt, self.edit_btn], spacing=2, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([ft.Icon(ft.Icons.PLACE_OUTLINED, size=13, color=p["muted"]), self.place_txt, status_pill],
                   spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ], spacing=2)

        self.ghost = ft.Image(src="box_ghost.svg", width=150, height=120, left=0, top=0)
        self.fill_img = ft.Image(src="box.svg", width=150, height=120, left=0, bottom=0)
        self.fill_clip = ft.Container(left=0, bottom=0, width=150, height=0, clip_behavior=ft.ClipBehavior.HARD_EDGE,
                                      content=ft.Stack([self.fill_img], width=150, height=120))
        self.idle_img = ft.Image(src="printer_idle.svg", width=150, height=120, left=0, top=0, visible=False)
        preview = ft.Container(ft.Stack([self.ghost, self.fill_clip, self.idle_img], width=150, height=120),
                               height=124, border_radius=18, bgcolor=p["well"], alignment=ft.Alignment.CENTER)
        self.file_txt = ft.Text(size=14, weight=ft.FontWeight.W_600, color=p["text"], no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS)
        self.sub_txt = ft.Text(size=13, color=p["muted"], no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS, expand=True)
        self.mods = ft.Row(spacing=4, tight=True)          # значки модулей: камера, подсветка, ACE…
        self._mods_shown = None
        self.modules = {}                                  # что показать: ответ принтера + решения человека
        self.pct_txt = ft.Text(size=34, weight=ft.FontWeight.W_700, color=p["text"])
        self.time_txt = ft.Text(size=14, color=p["muted"], no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS, expand=True)
        self.noz_dot = ft.Container(width=9, height=9, border_radius=5)
        self.noz_txt = ft.Text(size=16, weight=ft.FontWeight.W_600, color=p["text"])
        self.bed_txt = ft.Text(size=16, weight=ft.FontWeight.W_600, color=p["text"])

        def tile(label, value_row):
            return ft.Container(ft.Column([ft.Text(label, size=12, color=p["muted"]), value_row], spacing=1),
                                padding=ft.Padding(12, 8, 12, 8), border_radius=14, bgcolor=p["pill"], expand=True)

        temps = ft.Row([tile("Сопло", ft.Row([self.noz_dot, self.noz_txt], spacing=6)),
                        tile("Стол", ft.Row([self.bed_txt]))], spacing=10)
        content = ft.Container(
            ft.Column([header, preview, ft.Column([self.file_txt, ft.Row([self.sub_txt, self.mods], spacing=6, height=26)], spacing=2),
                       ft.Row([self.pct_txt, self.time_txt], spacing=10, vertical_alignment=ft.CrossAxisAlignment.END),
                       temps], spacing=12),
            left=0, top=0, width=W, height=H, padding=ft.Padding(28, 22, 28, 60))
        self.ready_sub = ft.Text(size=13, color="#FFFFFF")
        self.ready_box = ft.Container(
            ft.Column([ft.Icon(ft.Icons.CHECK_ROUNDED, color="#FFFFFF", size=40),
                       ft.Text("Можно снимать", size=20, weight=ft.FontWeight.W_700, color="#FFFFFF"), self.ready_sub],
                      horizontal_alignment=ft.CrossAxisAlignment.CENTER, alignment=ft.MainAxisAlignment.CENTER, spacing=4),
            left=28, right=28, top=92, height=124, border_radius=18, bgcolor="#F015803D", visible=False)

        # --- холст: линия печати и мини-хотенд ---
        self.track = cv.Path(_path_upto(1), paint=stroke(p["track"], 3, [2, 7]))
        self.line = cv.Path([], paint=stroke(T.GREEN_LIGHT, 5))
        self.glint = cv.Path([], paint=stroke("#00FFFFFF", 5))
        self.glow = cv.Circle(0, 0, 9, paint=fill("#00000000", ft.Blur(4, 4)))
        self.shimmer = cv.Path([], paint=stroke("#00000000", 1.5))
        self.steam = cv.Path([], paint=stroke("#00000000", 2))
        self.fin1 = cv.Rect(0, 0, 22, 3, border_radius=1.5, paint=fill(T.GRAY))
        self.fin2 = cv.Rect(0, 0, 22, 3, border_radius=1.5, paint=fill(T.GRAY))
        self.neck = cv.Rect(0, 0, 6, 4, paint=fill("#6B7280"))
        self.block = cv.Rect(0, 0, 32, 15, border_radius=4, paint=fill(T.GREEN))
        self.nozzle = cv.Path([], paint=fill(T.GREEN_DARK))
        self.drop = cv.Circle(0, 0, 2.5, paint=fill("#0022C55E"))
        self.base_shapes = [self.track, self.line, self.glint]
        self.head_shapes = [self.glow, self.shimmer, self.steam, self.fin1, self.fin2, self.neck, self.block, self.nozzle, self.drop]
        self._head_shown = False
        self.canvas = cv.Canvas(list(self.base_shapes), width=W, height=H)
        # плашка с IP и MAC: видна, только пока курсор над карточкой; нажатие копирует
        ip_chip, self.ip_val = self._net_chip("IP")
        mac_chip, self.mac_val = self._net_chip("MAC")
        self.net_box = ft.Container(
            ft.Column([ip_chip, mac_chip], spacing=6),
            left=28, right=28, top=92, padding=8, border_radius=18, visible=False,
            bgcolor=p["glass_solid"], border=ft.Border.all(1, p["edge"]),
            shadow=ft.BoxShadow(blur_radius=18, color=p["shadow"], offset=ft.Offset(0, 6)))
        # линия печати нарисована поверх всего, но нажатия пропускает к кнопкам под собой
        line_layer = ft.Container(self.canvas, left=0, top=0, width=W, height=H, ignore_interactions=True)
        self.ready_box.ignore_interactions = True
        self.stack = ft.Stack([self.glass, content, self.ready_box, line_layer, self.net_box], width=W, height=H)

    # ---------- данные ----------
    def set_entry_texts(self):
        e = self.entry
        self.name_txt.value = e.title
        model = e.model or (self.state.model if self.state else "") or "Принтер"
        model = model.removeprefix("Anycubic ")      # иначе место принтера не помещается
        self.place_txt.value = f"{model} · {e.place or 'место не указано'}"

    def _set_modules(self, s, view):
        """Маленькие значки того, что есть у принтера. Перерисовываем, только если что-то изменилось."""
        m = self.modules
        ace = [] if view == "offline" else s.ace
        sign = repr((m, ace))
        if sign == self._mods_shown:
            return
        self._mods_shown, p, out = sign, self.pal, []

        def badge(content, tip, what=None, pad=5):
            out.append(ft.Container(content, height=24, padding=ft.Padding(pad, 4, pad, 4), border_radius=8, bgcolor=p["pill"],
                                    tooltip=tip, ink=bool(what),
                                    on_click=(lambda e, w=what: self.on_module(self, w)) if what else None))

        def icon(name, color=None):
            return ft.Icon(name, size=15, color=color or p["muted"])

        if ace:
            tip = "ACE Pro\n" + "\n".join(
                f"Слот {a['slot']}: " + ("пусто" if a["empty"] else a["type"] + (" (заправлен)" if a["loaded"] else "")) for a in ace)
            badge(ft.Row([ft.Container(width=9, height=9, border_radius=5, bgcolor=None if a["empty"] else a["color"] or p["muted"],
                                       border=ft.Border.all(1, p["muted"])) for a in ace[:8]], spacing=3, tight=True), tip, pad=6)
        if m.get("cfs"):
            badge(icon(ft.Icons.PALETTE_OUTLINED), "Подключён блок катушек CFS")
        if m.get("chamber"):
            badge(ft.Row([icon(ft.Icons.THERMOSTAT), ft.Text(f"{m['chamber']}°", size=11, color=p["muted"])], spacing=1, tight=True),
                  f"Температура внутри корпуса: {m['chamber']}°")
        if m.get("usb"):
            badge(icon(ft.Icons.USB), "Вставлена флешка")
        if "light" in m:
            on = m["light"] == 1
            badge(icon(ft.Icons.LIGHTBULB if on else ft.Icons.LIGHTBULB_OUTLINE, T.YELLOW if on else None),
                  "Подсветка включена. Нажмите, чтобы выключить" if on else "Подсветка выключена. Нажмите, чтобы включить", "light")
        if m.get("camera"):
            badge(icon(ft.Icons.VIDEOCAM_OUTLINED, T.GREEN), "Открыть камеру", "camera")
        self.mods.controls = out

    def apply(self, state, view: str, ready_temp: int, now: float):
        """Обновить тексты по свежему состоянию принтера (раз в ~секунду)."""
        if view != self.view:
            self._view_t0 = now
        self.state, self.view = state, view
        s, p = state, self.pal
        self.set_entry_texts()
        self._set_modules(s, view)
        labels = {
            "heat": ("Подготовка", T.YELLOW), "print": ("Печатает", T.GREEN_LIGHT), "pause": ("Пауза", T.YELLOW),
            "stopping": ("Остановка", T.YELLOW), "done": ("Готово", T.GREEN_LIGHT), "cool": ("Остывает", T.SKY),
            "ready": ("Готово", T.GREEN_LIGHT), "idle": ("Свободен", T.GRAY), "offline": ("Нет связи", T.RED),
            "error": ("Ошибка", T.RED),
        }
        txt, col = labels.get(view, ("—", T.GRAY))
        self.status_txt.value, self.status_dot.bgcolor = txt, col

        printing_like = view in ("heat", "print", "pause", "stopping", "done", "cool", "ready")
        self.file_txt.value = s.file if (printing_like and s.file) else ("—" if view != "idle" else "Ожидает задание")
        self.idle_img.visible = view in ("idle", "offline", "error")
        self.ghost.visible = self.fill_clip.visible = not self.idle_img.visible
        prog = 1.0 if view in ("done", "cool", "ready") else s.progress
        self.fill_clip.height = 120 * prog

        if view == "heat":
            stage = "Калибровка и очистка сопла" if s.selftest not in (0, 100) else (
                "Нагрев сопла и стола" if s.nozzle_target and s.nozzle < s.nozzle_target - 8 else "Подготовка")
            self.sub_txt.value, self.pct_txt.value, self.time_txt.value = stage, "Нагрев", "печать скоро начнётся"
        elif view in ("print", "pause", "stopping"):
            self.sub_txt.value = f"Слой {s.layer} из {s.total_layers}" if s.total_layers else "Печать"
            self.pct_txt.value = f"{round(s.progress * 100)}%"
            self.time_txt.value = {"pause": "на паузе", "stopping": "останавливается"}.get(
                view, f"осталось {fmt_time(s.left_s)}" if s.left_s > 0 else "")
        elif view in ("done", "cool", "ready"):
            self.sub_txt.value = {"done": "Печать завершена", "cool": "Остывание после печати", "ready": "Деталь готова"}[view]
            self.pct_txt.value = "100%"
            self.time_txt.value = "можно снимать" if view == "ready" else f"стол {round(s.bed)}° → {ready_temp}°"
        elif view == "offline":
            self.sub_txt.value, self.pct_txt.value, self.time_txt.value = s.note or f"Не отвечает ({self.entry.ip})", "—", "и перезагрузите его" if s.note else "ищу в сети…"
        elif view == "error":
            self.sub_txt.value, self.pct_txt.value, self.time_txt.value = f"Код ошибки {s.error}", "!", "проверьте принтер"
        else:
            self.sub_txt.value, self.pct_txt.value, self.time_txt.value = "", "—", "принтер свободен"

        def tt(t, tg):
            return f"{round(t)}°" + (f" / {round(tg)}°" if tg else "")
        self.noz_txt.value, self.bed_txt.value = tt(s.nozzle, s.nozzle_target), tt(s.bed, s.bed_target)
        self.noz_dot.bgcolor = T.heat_color(s.nozzle)
        bed_k = max(0.0, min(1.0, (s.bed - 28) / 40)) if view in ("heat", "print", "pause", "cool") else 0
        self.bed_glow.gradient = ft.LinearGradient(begin=ft.Alignment.BOTTOM_CENTER, end=ft.Alignment.TOP_CENTER,
                                                   colors=[T.alpha("#F97316", 0.32 * bed_k), T.alpha("#F97316", 0)])
        self.ready_box.visible = view == "ready"
        self.ready_sub.value = f"Стол остыл до {round(s.bed)}°"

    @property
    def animated(self) -> bool:
        return self.settings.animations and self.view in ("heat", "print", "pause", "done", "cool")

    def draw(self, now: float):
        """Перерисовать линию и хотенд (до ~15 раз в секунду для анимированных этапов)."""
        s, view = self.state, self.view
        if s is None:
            return
        e = now - self._view_t0
        anim = self.settings.animations
        line_col = T.YELLOW if view in ("pause", "stopping") else (T.RED if view == "error" else T.GREEN_LIGHT)
        if view in ("done", "cool", "ready"):
            f = 1.0
        elif view in ("print", "pause", "stopping"):
            f = s.progress
        else:
            f = 0.0
        if abs(f - self._f_drawn) > 0.002 or getattr(self, "_line_col", None) != line_col:
            self.line.elements = _path_upto(f) if f > 0.001 and view not in ("idle", "offline") else []
            self.line.paint = stroke(line_col, 5)
            self._line_col, self._f_drawn = line_col, f

        # блик по замкнутой линии сразу после окончания печати
        if view == "done" and anim and e < 3.5:
            g = (e * 0.42) % 1.0
            seg = [p for p in PTS[int(g * 240):int(g * 240) + 15]]
            self.glint.elements = [cv.Path.MoveTo(*seg[0])] + [cv.Path.LineTo(*q) for q in seg[1:]] if len(seg) > 1 else []
            self.glint.paint = stroke(T.alpha("#FFFFFF", max(0.0, 1 - abs(e - 1.7) / 1.8)), 5)
        else:
            self.glint.elements = []

        show_head = view not in ("idle", "offline")
        hf = f
        if view == "print" and anim:
            hf = f + math.sin(e * 7) * 0.006           # покачивание «кладёт пластик»
        px, py = point_at(hf)
        if view in ("pause", "stopping"):
            py -= 12                                   # приподнят
        hot = T.heat_color(s.nozzle)
        hot_k = max(0.0, min(1.0, (s.nozzle - 40) / 180))
        if show_head != self._head_shown:
            self.canvas.shapes = self.base_shapes + (self.head_shapes if show_head else [])
            self._head_shown = show_head
        self.glow.x, self.glow.y = px, py
        self.glow.paint = fill(T.alpha(hot, 0.15 + 0.75 * hot_k), ft.Blur(4, 4))
        self.fin1.x, self.fin1.y = px - 11, py - 36
        self.fin2.x, self.fin2.y = px - 11, py - 31
        self.neck.x, self.neck.y = px - 3, py - 28
        self.block.x, self.block.y = px - 16, py - 24
        self.nozzle.elements = [cv.Path.MoveTo(px - 5, py - 9), cv.Path.LineTo(px + 5, py - 9),
                                cv.Path.LineTo(px + 2, py - 1), cv.Path.LineTo(px - 2, py - 1), cv.Path.Close()]
        self.nozzle.paint = fill(hot if s.nozzle > 60 else T.GREEN_DARK)
        # дрожание горячего воздуха при нагреве и печати
        if anim and view in ("heat", "print", "done") and hot_k > 0.05:
            y1, y2 = -2 + (e * 14) % 10, -2 + (e * 14 + 5) % 10
            self.shimmer.elements = [cv.Path.MoveTo(px - 9, py + y1), cv.Path.QuadraticTo(px - 11, py + y1 - 3, px - 9, py + y1 - 6),
                                     cv.Path.MoveTo(px + 9, py + y2), cv.Path.QuadraticTo(px + 11, py + y2 - 3, px + 9, py + y2 - 6)]
            self.shimmer.paint = stroke(T.alpha(hot, (0.6 if view != "heat" else 1.0) * hot_k), 1.5)
        else:
            self.shimmer.elements = []
        # пар при остывании
        steam_k = max(0.0, min(1.0, (s.nozzle - 45) / 150)) if view == "cool" else 0
        if anim and steam_k > 0.02:
            a1, a2 = (e * 22) % 30, (e * 22 + 15) % 30
            self.steam.elements = [cv.Path.MoveTo(px - 4, py - 40 - a1), cv.Path.QuadraticTo(px - 8, py - 45 - a1, px - 4, py - 50 - a1),
                                   cv.Path.MoveTo(px + 4, py - 40 - a2), cv.Path.QuadraticTo(px + 8, py - 45 - a2, px + 4, py - 50 - a2)]
            self.steam.paint = stroke(T.alpha(self.pal["steam"], 0.8 * steam_k), 2)
        else:
            self.steam.elements = []
        self.drop.x, self.drop.y = px, py + 3
        self.drop.paint = fill("#FF22C55E" if (view == "heat" and s.nozzle_target and s.nozzle >= s.nozzle_target - 3) else "#0022C55E")
