"""Общие цвета, шрифты и фон окна. Оформления и палитры — в printhub/looks.py.

Правило: цвет только по делу. Зелёный — печатает и готово, оранжевый — греется, красный — нужна помощь.
"""

import flet as ft
import flet.canvas as cv

from ..looks import luminance, mix

GREEN = "#17803F"
GREEN_DARK = "#0E5A2B"
GREEN_LIGHT = "#2FC46B"
YELLOW = "#EAB308"
ORANGE = "#FF8A3D"
RED = "#EF4444"
SKY = "#38BDF8"
GRAY = "#9CA3AF"

# шрифты лежат в assets/fonts, лицензия OFL
FONTS = {"Golos": "fonts/Golos-Regular.ttf", "Golos Bold": "fonts/Golos-SemiBold.ttf",
         "Sofia": "fonts/SofiaXC-Bold.ttf", "Sofia Heavy": "fonts/SofiaXC-ExtraBold.ttf",
         "Onest": "fonts/Onest-Regular.ttf", "Onest Bold": "fonts/Onest-SemiBold.ttf",
         "Plex": "fonts/Plex-Regular.ttf", "Plex Bold": "fonts/Plex-SemiBold.ttf"}
def heat_color(t: float) -> str:
    """Цвет сопла: серый → жёлтый → оранжевый → красный."""
    stops = [(40, "#8C9390"), (110, "#FFC24D"), (170, ORANGE), (220, "#FF6A3D")]
    if t <= stops[0][0]:
        return stops[0][1]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            return mix(c0, c1, (t - t0) / (t1 - t0))
    return stops[-1][1]


def alpha(color: str, a: float) -> str:
    """#RRGGBB + прозрачность 0..1 → #AARRGGBB (формат Flet)."""
    return f"#{round(max(0, min(1, a)) * 255):02X}{color[1:7]}"


def background(p, w, h):
    """Фон окна. «Мастерская»: сетка стола. «Стекло»: один большой хотенд, который кладёт слои."""
    def paint(color, width=1.0, fill=False):
        return ft.Paint(color=color, stroke_width=width, stroke_cap=ft.StrokeCap.ROUND,
                        style=ft.PaintingStyle.FILL if fill else ft.PaintingStyle.STROKE)
    if p["background"] == "clean":
        return []
    if p["background"] == "dots":
        dots = [ft.Offset(x, y) for x in range(20, int(w) + 1, 26) for y in range(20, int(h) + 1, 26)]
        return [cv.Points(points=dots, point_mode=cv.PointMode.POINTS, paint=paint(p["grid"], 5))]
    if p["background"] == "grid":
        lines = []
        for x in range(40, int(w) + 1, 40):
            lines += [cv.Path.MoveTo(x, 0), cv.Path.LineTo(x, h)]
        for y in range(40, int(h) + 1, 40):
            lines += [cv.Path.MoveTo(0, y), cv.Path.LineTo(w, y)]
        return [cv.Path(lines, paint=paint(p["grid"]))]
    k = max(w / 1440, h / 900)
    ox, oy = (w - 1440 * k) / 2, (h - 900 * k) / 2
    X, Y = lambda x: ox + x * k, lambda y: oy + y * k
    soft, mid, lit = mix(p["grid"], p["ground"], 0.35), p["grid"], mix(p["grid"], "#FFFFFF" if luminance(p["ground"]) < 0.4 else "#000000", 0.16)
    out = [cv.Line(X(430), Y(y), X(1010), Y(y), paint=paint(mid, 30 * k)) for y in (130, 182, 234)]
    out += [cv.Rect(X(150), Y(280), 1140 * k, 280 * k, border_radius=60 * k, paint=paint(soft, fill=True)),
            cv.Path([cv.Path.MoveTo(X(610), Y(560)), cv.Path.LineTo(X(830), Y(560)), cv.Path.LineTo(X(765), Y(690)),
                     cv.Path.LineTo(X(675), Y(690)), cv.Path.Close()], paint=paint(mid, fill=True)),
            cv.Line(X(-40), Y(705), X(720), Y(705), paint=paint(mix(lit, "#FFFFFF", 0.2), 30 * k))]
    out += [cv.Line(X(-40), Y(y), X(1500), Y(y), paint=paint(lit, 30 * k)) for y in (742, 779, 816, 853, 890)]
    return out
