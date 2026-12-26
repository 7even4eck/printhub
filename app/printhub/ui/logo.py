"""Логотип PrintHub, нарисованный кодом: цвета берёт из палитры. Исходник: assets/logo/logo.svg."""
import flet as ft
import flet.canvas as cv

from ..looks import contrast, luminance

W, H = 628, 226
# контуры букв (DejaVu Sans Bold), команды как в SVG
PRINT = (
    "M 35.5 76.2 L 68.0 76.2 Q 82.5 76.2 90.2 82.6 Q 98.0 89.0 98.0 100.9 Q 98.0 112.8 90.2 119.3 Q 82.5 125.7 68.0 125.7 L 55.1 125.7 "
    "L 55.1 152.0 L 35.5 152.0 Z M 55.1 90.4 L 55.1 111.5 L 65.9 111.5 Q 71.6 111.5 74.7 108.8 Q 77.8 106.0 77.8 100.9 Q 77.8 95.8 74.7 "
    "93.1 Q 71.6 90.4 65.9 90.4 Z M 147.2 110.6 Q 144.8 109.5 142.5 109.0 Q 140.1 108.4 137.7 108.4 Q 130.7 108.4 126.9 112.9 Q 123.1 "
    "117.4 123.1 125.8 L 123.1 152.0 L 105.0 152.0 L 105.0 95.1 L 123.1 95.1 L 123.1 104.5 Q 126.6 98.9 131.2 96.3 Q 135.7 93.8 142.1 "
    "93.8 Q 143.0 93.8 144.1 93.8 Q 145.1 93.9 147.2 94.2 Z M 150.2 95.1 L 168.4 95.1 L 168.4 152.0 L 150.2 152.0 Z M 150.2 73.0 L "
    "168.4 73.0 L 168.4 87.8 L 150.2 87.8 Z M 237.1 117.4 L 237.1 152.0 L 218.8 152.0 L 218.8 146.4 L 218.8 125.5 Q 218.8 118.1 218.5 "
    "115.3 Q 218.1 112.5 217.3 111.2 Q 216.3 109.4 214.4 108.5 Q 212.6 107.5 210.3 107.5 Q 204.6 107.5 201.3 111.9 Q 198.1 116.2 198.1 "
    "124.0 L 198.1 152.0 L 179.9 152.0 L 179.9 95.1 L 198.1 95.1 L 198.1 103.5 Q 202.2 98.5 206.8 96.1 Q 211.4 93.8 217.0 93.8 Q 226.9 "
    "93.8 232.0 99.8 Q 237.1 105.8 237.1 117.4 Z M 267.8 79.0 L 267.8 95.1 L 286.5 95.1 L 286.5 108.1 L 267.8 108.1 L 267.8 132.2 Q "
    "267.8 136.2 269.4 137.6 Q 270.9 139.0 275.6 139.0 L 285.0 139.0 L 285.0 152.0 L 269.4 152.0 Q 258.6 152.0 254.1 147.5 Q 249.6 "
    "143.0 249.6 132.2 L 249.6 108.1 L 240.6 108.1 L 240.6 95.1 L 249.6 95.1 L 249.6 79.0 Z "
)
HUB = (
    "M 388.1 91.5 L 401.6 91.5 L 401.6 111.5 L 421.6 111.5 L 421.6 91.5 L 435.1 91.5 L 435.1 144.0 L 421.6 144.0 L 421.6 121.7 L 401.6 "
    "121.7 L 401.6 144.0 L 388.1 144.0 Z M 443.4 128.7 L 443.4 104.6 L 456.0 104.6 L 456.0 108.6 Q 456.0 111.8 456.0 116.6 Q 455.9 "
    "121.4 455.9 123.0 Q 455.9 127.8 456.2 129.9 Q 456.4 132.0 457.0 132.9 Q 457.8 134.2 459.1 134.8 Q 460.3 135.5 461.9 135.5 Q 465.9 "
    "135.5 468.1 132.5 Q 470.4 129.4 470.4 124.1 L 470.4 104.6 L 482.9 104.6 L 482.9 144.0 L 470.4 144.0 L 470.4 138.3 Q 467.5 141.8 "
    "464.3 143.4 Q 461.1 145.0 457.3 145.0 Q 450.5 145.0 446.9 140.8 Q 443.4 136.7 443.4 128.7 Z M 512.0 135.9 Q 516.0 135.9 518.2 "
    "132.9 Q 520.3 130.0 520.3 124.3 Q 520.3 118.7 518.2 115.8 Q 516.0 112.8 512.0 112.8 Q 507.9 112.8 505.8 115.8 Q 503.6 118.8 503.6 "
    "124.3 Q 503.6 129.9 505.8 132.9 Q 507.9 135.9 512.0 135.9 Z M 503.6 110.4 Q 506.2 106.9 509.4 105.3 Q 512.6 103.7 516.7 103.7 Q "
    "523.9 103.7 528.6 109.5 Q 533.3 115.2 533.3 124.3 Q 533.3 133.5 528.6 139.2 Q 523.9 145.0 516.7 145.0 Q 512.6 145.0 509.4 143.4 Q "
    "506.2 141.8 503.6 138.3 L 503.6 144.0 L 491.0 144.0 L 491.0 89.3 L 503.6 89.3 Z "
)


def _path(data: str, k: float):
    out, t, i = [], data.split(), 0
    n = {"M": 2, "L": 2, "Q": 4, "Z": 0}
    while i < len(t):
        c = t[i]
        v = [float(x) * k for x in t[i + 1:i + 1 + n[c]]]
        i += 1 + n[c]
        out.append(cv.Path.MoveTo(*v) if c == "M" else cv.Path.LineTo(*v) if c == "L" else cv.Path.QuadraticTo(*v) if c == "Q" else cv.Path.Close())
    return out


def heat(canvas, color):
    """Перекрасить сопло на готовом логотипе."""
    s = list(canvas.shapes)
    s[-2] = cv.Path(s[-2].elements, paint=ft.Paint(color=color, style=ft.PaintingStyle.FILL))
    canvas.shapes = s


def logo(pal, back: str, height: float):
    """back — цвет, на котором стоит логотип. Зелёный хотенд остаётся зелёным, если его видно на фоне."""
    k = height / H
    dark = luminance(back) < 0.25
    ink = "#F2F1EB" if dark else "#1F2937"
    block = "#16A34A" if contrast("#16A34A", back) >= 2.4 else ink
    line = "#22C55E" if contrast("#22C55E", back) >= 2.0 and block != ink else ink
    hub = "#FFFFFF" if luminance(block) < 0.5 else "#17201B"
    fins = "#9CA3AF" if block != ink else ink

    def fill(c):
        return ft.Paint(color=c, style=ft.PaintingStyle.FILL)
    ring = ft.Paint(color=line, stroke_width=7 * k, style=ft.PaintingStyle.STROKE, stroke_cap=ft.StrokeCap.ROUND, stroke_join=ft.StrokeJoin.ROUND)
    outline = "M 457 202 L 457 209 Q 457 216 450 216 L 24 216 Q 10 216 10 202 L 10 24 Q 10 10 24 10 L 604 10 Q 618 10 618 24 L 618 202 Q 618 216 604 216 L 478 216"
    shapes = [cv.Path(_path(outline, k), paint=ring), cv.Path(_path(PRINT, k), paint=fill(ink))]
    shapes += [cv.Rect(387 * k, y * k, 140 * k, 8 * k, border_radius=4 * k, paint=fill(fins)) for y in (30, 43, 56)]
    shapes += [cv.Rect(446 * k, 64 * k, 22 * k, 9 * k, paint=fill(fins)),
               cv.Rect(317 * k, 72 * k, 280 * k, 98 * k, border_radius=18 * k, paint=fill(block)),
               cv.Path(_path("M 431 169 L 483 169 L 467 198 L 447 198 Z", k), paint=fill(block)),
               cv.Path(_path(HUB, k), paint=fill(hub))]
    return cv.Canvas(shapes, width=W * k, height=height)
