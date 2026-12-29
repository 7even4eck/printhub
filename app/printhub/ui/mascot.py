"""Маскоты PrintHub. Нарисованы кодом, цвета берут из палитры.

Рисуем в поле 400×345, потом сжимаем до нужного размера. Настроения: work — работает, happy — готово, oops — нужна помощь, sleep — спит.
Новый маскот: функция draw(pen, mood, f), где f — номер кадра (два с половиной в секунду), и строка в MASCOTS. Больше ничего менять не нужно.
"""
import math
from functools import lru_cache

import flet as ft
import flet.canvas as cv

from ..looks import contrast, mix

W, H, FPS = 400, 345, 2.5
FLOOR = 334
HOT, SUN, CREAM, INK = "#FF7A3D", "#FFC23D", "#F4F1EA", "#14211A"
MOODS = {"work": "работает", "happy": "готово, можно снимать", "oops": "нужна помощь", "sleep": "спит, принтеры свободны"}


# ---------- силуэт → слои печати ----------
def _spans(shape, y):
    """Где горизонталь y проходит внутри фигуры."""
    kind, *a = shape
    if kind == "oval":
        cx, cy, rx, ry = a
        k = 1 - ((y - cy) / ry) ** 2
        return [(cx - rx * math.sqrt(k), cx + rx * math.sqrt(k))] if k > 0 else []
    if kind == "box":
        x, top, w, h, r = a
        if not top <= y <= top + h:
            return []
        d = max(0, top + r - y, y - (top + h - r))
        inset = r - math.sqrt(max(0, r * r - d * d))
        return [(x + inset, x + w - inset)]
    p, r0, r1 = a                                       # tube: труба вдоль кривой
    out = []
    for i in range(61):
        t = i / 60
        u = 1 - t
        cx, cy = (u ** 3 * p[0][n] + 3 * u * u * t * p[1][n] + 3 * u * t * t * p[2][n] + t ** 3 * p[3][n] for n in (0, 1))
        r = r0 + (r1 - r0) * t
        if abs(y - cy) < r:
            d = math.sqrt(r * r - (y - cy) ** 2)
            out.append((cx - d, cx + d))
    return out


def _join(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + 0.5:
            out[-1][1] = max(b, out[-1][1])
        else:
            out.append([a, b])
    return out


@lru_cache(maxsize=256)
def _layers(shapes, cut, h, gap):
    """Полоски (x, y, ширина) по форме фигур; cut — фигуры, под которые оставляем просвет."""
    out, y = [], FLOOR - h
    while y > 0:
        mid = y + h / 2
        row = _join([s for f in shapes for s in _spans(f, mid)])
        for c0, c1 in _join([s for f in cut for s in _spans(f, mid)]):
            row = [part for a, b in row for part in ((a, min(b, c0)), (max(a, c1), b)) if part[1] > part[0]]
        out += [(a, y, b - a) for a, b in row if b - a > h * 0.55]
        y -= h + gap
    return tuple(out)


class Pen:
    """Собирает фигуры для холста. small — крошечный размер: слои толще, глаза крупнее."""

    def __init__(self, k, body, back, small):
        self.k, self.small, self.shapes = k, small, []
        self.gaze, self.beat = None, -1
        self.body, self.dark, self.light = body, mix(body, "#000000", 0.24), mix(body, "#FFFFFF", 0.3)
        self.white = CREAM if contrast(CREAM, back) > 1.6 else mix(back, "#000000", 0.62)      # на светлом фоне белое не видно
        self.table = mix(back, self.white, 0.3)

    def _add(self, s):
        self.shapes.append(s)

    def bar(self, x, y, w, h, color, r=None):
        k = self.k
        self._add(cv.Rect(x * k, y * k, w * k, h * k, border_radius=(h / 2 if r is None else r) * k, paint=ft.Paint(color=color, style=ft.PaintingStyle.FILL)))

    def dot(self, x, y, r, color):
        self._add(cv.Circle(x * self.k, y * self.k, r * self.k, paint=ft.Paint(color=color, style=ft.PaintingStyle.FILL)))

    def ring(self, x, y, r, w, color):
        self._add(cv.Circle(x * self.k, y * self.k, r * self.k, paint=ft.Paint(color=color, style=ft.PaintingStyle.STROKE, stroke_width=w * self.k)))

    def poly(self, pts, color):
        k = self.k
        self._add(cv.Path([cv.Path.MoveTo(pts[0][0] * k, pts[0][1] * k), *[cv.Path.LineTo(x * k, y * k) for x, y in pts[1:]], cv.Path.Close()],
                          paint=ft.Paint(color=color, style=ft.PaintingStyle.FILL)))

    def curve(self, start, bends, w, color):
        """bends — дуги: (точка притяжения, конец)."""
        k = self.k
        path = [cv.Path.MoveTo(start[0] * k, start[1] * k)]
        x0, y0 = start
        for (cx, cy), (x, y) in bends:
            path.append(cv.Path.CubicTo((x0 + 2 * (cx - x0) / 3) * k, (y0 + 2 * (cy - y0) / 3) * k, (x + 2 * (cx - x) / 3) * k, (y + 2 * (cy - y) / 3) * k, x * k, y * k))
            x0, y0 = x, y
        self._add(cv.Path(path, paint=ft.Paint(color=color, style=ft.PaintingStyle.STROKE, stroke_width=max(1, w * k), stroke_cap=ft.StrokeCap.ROUND, stroke_join=ft.StrokeJoin.ROUND)))

    def layers(self, shapes, color, cut=()):
        h, gap = (19, 7) if self.small else (9, 2.2)
        for x, y, w in _layers(tuple(shapes), tuple(cut), h, gap):
            self.bar(x, y, w, h, color)

    def gear(self, x, y, r, turn, color, core):
        """Шестерёнка: восемь зубцов, turn — поворот."""
        pts = []
        for i in range(8):
            for a, k in ((-0.30, 0.76), (-0.19, 1), (0.19, 1), (0.30, 0.76)):
                w = turn + i * math.pi / 4 + a
                pts.append((x + r * k * math.cos(w), y + r * k * math.sin(w)))
        self.poly(pts, color)
        self.dot(x, y, r * 0.34, core)
        if not self.small:
            self.dot(x, y, r * 0.14, INK)

    def crown(self, x, y, w, h, tilt=0.0):
        """Корона, стоит на точке (x, y)."""
        ca, sa = math.cos(tilt), math.sin(tilt)

        def at(u, v):
            return x + u * w * ca + v * h * sa, y + u * w * sa - v * h * ca
        self.poly([at(u, v) for u, v in ((-0.5, 0), (-0.56, 0.8), (-0.24, 0.42), (0, 1.15), (0.24, 0.42), (0.56, 0.8), (0.5, 0))], SUN)
        if not self.small:
            for (u, v), c in (((-0.56, 0.86), self.white), ((0, 1.2), HOT), ((0.56, 0.86), self.white)):
                self.dot(*at(u, v), 4.4, c)

    def wrench(self, x, y, angle, size=1.0):
        """Гаечный ключ: (x, y) — где держат, angle — куда смотрит зев."""
        dx, dy = math.cos(angle), math.sin(angle)
        a, b, k = 30 * size, 62 * size, size
        self.curve((x - dx * a, y - dy * a), [((x, y), (x + dx * b, y + dy * b))], 10 * k, self.white)
        hx, hy = x + dx * (b + 8 * k), y + dy * (b + 8 * k)
        self.poly([(hx + 21 * k * math.cos(angle + t), hy + 21 * k * math.sin(angle + t)) for t in (0.45, 0.95, 1.6, 2.3, 3.14, 3.98, 4.68, 5.33, 5.83)] +
                  [(hx + 5 * k * math.cos(angle - 0.9), hy + 5 * k * math.sin(angle - 0.9)), (hx - 3 * k * dx, hy - 3 * k * dy), (hx + 5 * k * math.cos(angle + 0.9), hy + 5 * k * math.sin(angle + 0.9))], self.white)

    # общие детали
    def eye(self, x, y, mood, f, k=1.0, rim=None):
        k *= 1.5 if self.small else 1
        if mood == "sleep":
            self.curve((x - 11 * k, y), [((x, y + 11 * k), (x + 11 * k, y))], 5.5 * k, rim or "#FFFFFF")
        elif mood == "happy":
            self.curve((x - 11 * k, y + 4 * k), [((x, y - 12 * k), (x + 11 * k, y + 4 * k))], 6 * k, rim or "#FFFFFF")
        elif mood == "work" and f % 9 == 8:                     # моргнул
            self.curve((x - 10 * k, y), [((x, y + 2 * k), (x + 10 * k, y))], 5 * k, rim or "#FFFFFF")
        else:
            big = mood == "oops"
            if rim:
                self.dot(x, y, (20 if big else 18) * k, rim)
            self.dot(x, y, (17 if big else 15) * k, "#FFFFFF")
            gx, gy = self.gaze or (0.4, 0.2)
            shift = (3 if f % 2 else -3) * k if big else 5 * gx * k
            y += 0 if big else 4 * gy * k - k
            self.dot(x + shift, y + k, (6 if big else 11) * k, INK)
            if not big:
                self.dot(x + shift + 4 * k, y - 4 * k, 3.6 * k, "#FFFFFF")

    def nozzle(self, x, y, color=HOT, up=False, k=1.0):
        d = -1 if up else 1
        self.bar(x - 19 * k, y - 9 * k if not up else y - 6 * k, 38 * k, 15 * k, self.white, 5 * k)
        self.poly([(x - 13 * k, y + 7 * k * d), (x + 13 * k, y + 7 * k * d), (x + 5 * k, y + 25 * k * d), (x - 5 * k, y + 25 * k * d)], color)

    def pile(self, x, f, widths):
        """Деталь под соплом растёт по слою за кадр."""
        n = 1 + f % len(widths)
        for i, w in enumerate(widths[:n]):
            self.bar(x - w / 2, FLOOR - (i + 1) * 9, w, 7, self.light)
        self.bar(x - 10, FLOOR - n * 9, 20, 7, HOT)

    def noodles(self, x, y):
        """Лапша вместо детали."""
        self.curve((x, y), [((x - 34, y + 12), (x - 6, y + 24)), ((x + 32, y + 34), (x, y + 42)), ((x - 44, y + 44), (x - 12, y + 54)), ((x + 26, y + 58), (x + 14, y + 40))], 6, self.light)

    def salute(self, x, y, f):
        for i, (dx, dy) in enumerate(((-38, -26), (-16, -46), (16, -46), (38, -26), (-52, -2), (52, -2))):
            m = 1 + 0.16 * ((f + i) % 3)
            self.dot(x + dx * m, y + dy * m, 5.5, (HOT, self.light, self.white, SUN)[i % 4])

    def zzz(self, x, y, f):
        for i in range(1 + f % 3):
            s, a, b = 8 + 4 * i, x + 24 * i, y - 27 * i
            self.curve((a, b), [((a, b), (a + s, b)), ((a + s, b), (a, b + s)), ((a, b + s), (a + s, b + s))], 3.4, self.white)

    def floor(self):
        self.bar(14, FLOOR, 372, 5, self.table, 2.5)


# ---------- сами маскоты ----------
def sloyonik(pen, mood, f):
    """Слон из слоёв печати, хобот у него — сопло."""
    trunk = {"happy": ((222, 140), (300, 110), (318, 150), (312, 60)), "sleep": ((222, 160), (268, 170), (280, 220), (282, 292))}.get(
        mood, ((222, 150), (290, 140), (318, 170), (316, 232)))
    pen.curve((62, 225), [((32, 231), (36, 265))], 8, pen.dark)
    pen.dot(36, 268, 7, HOT)
    ear = (("oval", 98, 138, 56, 70), ("oval", 84, 112, 48, 48))
    gap = 12 if pen.small else 7
    halo = tuple((n, x, y, a + gap, b + gap) for n, x, y, a, b in ear)
    pen.layers((("oval", 165, 125, 92, 88), ("oval", 140, 232, 84, 62), ("box", 72, 240, 46, 94, 16), ("box", 152, 240, 46, 94, 16), ("tube", trunk, 34, 16)), pen.body, halo)
    pen.layers(ear, pen.dark)
    pen.eye(203, 112, mood, f)
    if not pen.small:
        pen.dot(212, 146, 9, HOT)
    if pen.beat > 0 and not pen.small:                           # рот под хоботом
        pen.bar(206, 172, 22, 5 + 4 * pen.beat, INK, 5)
    x, y = trunk[3]
    if mood == "happy":
        pen.nozzle(x, y - 8, SUN, up=True)
        pen.salute(x, 74, f)
    elif mood == "sleep":
        pen.nozzle(x, y + 8, "#8A918D")
        pen.zzz(268, 74, f)
    elif mood == "oops":
        pen.curve((188, 88), [((202, 83), (216, 79))], 5.5, "#FFFFFF")
        pen.nozzle(x, y + 12)
        pen.noodles(x, y + 40)
    else:
        pen.nozzle(x, y + 12)
        pen.pile(x, f, (74, 74, 60, 60, 46, 34))


def hotik(pen, mood, f):
    """Ожившая печатающая головка."""
    low = 12 if mood == "sleep" else 0
    pen.bar(190, low, 20, 42, pen.light, 4)
    for i in range(3):
        pen.bar(120, 40 + i * 21 + low, 160, 12, pen.white)
    arms = {"happy": ((66, 150), (48, 78), (334, 150), (352, 78)), "oops": ((40, 190), (70, 100), (360, 190), (330, 100)),
            "sleep": ((58, 190), (66, 262), (342, 190), (334, 262))}.get(mood, ((52, 170), (48, 122 if f % 4 < 2 else 134), (348, 174), (355, 218)))
    for start, bend, hand in (((96, 175), arms[0], arms[1]), ((304, 175), arms[2], arms[3])):
        pen.curve(start, [(bend, hand)], 13, pen.dark)
        pen.dot(*hand, 13, pen.white)
    pen.bar(92, 104 + low, 216, 126, pen.body, 30)
    pen.eye(158, 158 + low, mood, f, 1.4)
    pen.eye(242, 158 + low, mood, f, 1.4)
    y = 198 + low
    if mood == "oops":
        pen.ring(200, y + 6, 8, 5, INK)
    elif pen.beat > 0:
        pen.bar(186, y - 4, 28, 9 + 6 * pen.beat, INK, 7)
    elif mood != "sleep":
        pen.curve((182, y - 2), [((200, y + (28 if mood == "happy" else 16)), (218, y - 2))], 6, INK)
    pen.poly([(154, 236 + low), (246, 236 + low), (217, 290 + low), (183, 290 + low)], {"happy": SUN, "sleep": "#8A918D"}.get(mood, HOT))
    if mood == "happy":
        pen.salute(72, 66, f)
        pen.salute(328, 66, f + 1)
    elif mood == "sleep":
        pen.zzz(300, 78, f)
    elif mood == "oops":
        pen.curve((200, 292), [((150, 300), (176, 316)), ((230, 336), (246, 312)), ((250, 294), (212, 306)), ((120, 334), (112, 316))], 6, pen.light)
    else:
        pen.pile(200, f, (190, 170, 130, 90))


def katushka(pen, mood, f):
    """Улитка, у которой вместо домика катушка пластика."""
    low = 34 if mood == "sleep" else 0
    neck = ((292, 300), (330, 270), (306, 220 + low), (318, 176 + low))
    if mood != "sleep":
        for x, y in ((290, 92), (356, 92)):
            pen.curve((322 + (x - 322) * 0.45, 142), [((322 + (x - 322) * 0.7, 118), (x, y + 8))], 9, pen.light)
    pen.layers((("box", 52, 284, 286, 50, 22), ("tube", neck, 26, 30), ("oval", 322, 168 + low, 38, 34)), pen.light, (("oval", 172, 190, 119, 119),))
    pen.ring(172, 190, 102, 20, pen.dark)
    for i in range(3 if pen.small else 6):                       # витки
        step = 18 if pen.small else 9
        pen.ring(172, 190, 45 + step * i, step - 1.5, HOT if i % 2 else "#FF9A68")
    pen.ring(172, 190, 25, 20, pen.body)
    if not pen.small:
        turn = 0 if mood == "sleep" else f * 0.35                # катушка крутится
        for i in range(3):
            pen.dot(172 + 25 * math.cos(turn + i * 2.094), 190 + 25 * math.sin(turn + i * 2.094), 5, pen.white)
    if mood == "sleep":
        pen.eye(304, 196, mood, f, 0.9)
        pen.eye(340, 196, mood, f, 0.9)
        pen.zzz(322, 132, f)
    else:
        pen.eye(290, 90, mood, f, 1, pen.light if mood != "happy" else pen.white)
        pen.eye(356, 90, mood, f, 1, pen.light if mood != "happy" else pen.white)
        if mood == "oops":
            pen.ring(336, 180, 6, 4, INK)
        elif pen.beat > 0:
            pen.bar(328, 178, 16, 5 + 4 * pen.beat, INK, 5)
        else:
            pen.curve((322, 178), [((336, 192), (348, 176))], 5, INK)
        if not pen.small:
            pen.dot(304, 176, 7, HOT)
    if mood == "happy":
        pen.salute(322, 72, f)
    if mood == "oops":                                           # размоталась
        pen.curve((92, 256), [((20, 236), (34, 276)), ((60, 318), (72, 284)), ((60, 250), (22, 292)), ((6, 328), (50, 328))], 7, HOT)
    else:
        end = 20 + (6 * (f % 5) if mood == "work" else 0)
        pen.curve((84, 262), [((44, 300), (end, 330))], 7, HOT)


def filamentina(pen, mood, f):
    """Принтесса-мастерица: пучки из шестерёнок, очки, комбинезон и гаечный ключ."""
    wave = math.sin(f * 0.8)
    low = 10 if mood == "sleep" else -6 * (f % 2) if mood == "happy" else 0      # во сне оседает, от радости подпрыгивает
    glow = mix(pen.body, "#FFFFFF", 0.78)
    turn = {"sleep": 0.2, "oops": 0.2}.get(mood, f * 0.2)
    # пучки крутятся навстречу, как в редукторе
    tone = {"happy": SUN, "sleep": "#8A918D"}.get(mood, HOT)
    core = mix(tone, "#FFFFFF", 0.3)
    pen.gear(116, 50 + low, 40, turn, tone, core)
    if mood != "oops":
        pen.gear(284, 50 + low, 40, -turn + 0.39, tone, core)
    else:                                                        # одна отскочила на пружинке
        pen.curve((278, 62), [((306, 54), (288, 40)), ((274, 26), (306, 26)), ((330, 24), (312, 8))], 5, pen.white)
        pen.gear(348, 296, 38, 0.5 + 0.12 * (f % 2), HOT, core)
    # ноги и комбинезон
    for x in (166, 214):
        pen.bar(x, 276 + max(0, low), 20, 46 - max(0, low), pen.light, 6)
        pen.bar(x - 7, 314 + min(0, low), 34, 20, pen.dark, 9)
    pen.bar(186, 164 + low, 28, 24, pen.white, 5)
    pen.bar(152, 182 + low, 96, 104, pen.body, 22)
    pen.bar(158, 220 + low, 84, 66, pen.dark, 12)
    for x in (163, 227):
        pen.bar(x, 185 + low, 10, 44, pen.dark, 4)
        pen.dot(x + 5, 227 + low, 5.5, SUN)
    pen.bar(180, 242 + low, 40, 26, pen.light, 6)
    if not pen.small:
        pen.curve((187, 249 + low), [((200, 255 + low), (213, 249 + low))], 3, pen.dark)
    if mood == "sleep":                                          # на зарядке
        pen.curve((156, 276 + low), [((110, 322), (62, 304)), ((30, 292), (30, 262))], 6, pen.white)
        pen.bar(18, 236, 24, 30, pen.light, 6)
        pen.bar(8, 218, 44, 22, pen.white, 6)
        pen.wrench(330, 322, math.pi * 0.985, 0.8)
    # руки до головы
    if mood == "work":
        a = -math.pi / 2 + 0.16 + 0.24 * wave
        pen.curve((242, 204), [((304, 206), (316, 158))], 13, pen.dark)
        pen.wrench(316, 156, a)
        pen.dot(316, 158, 12, pen.white if pen.small else mix(pen.white, pen.dark, 0.12))
        pen.curve((158, 204), [((96, 196), (80, 236))], 13, pen.dark)
        pen.nozzle(78, 248, k=0.95)
        pen.pile(78, f, (74, 74, 60, 46, 34))
    elif mood == "sleep":
        for m in (-1, 1):
            pen.curve((200 + m * 42, 206 + low), [((200 + m * 78, 244 + low), (200 + m * 40, 264 + low))], 13, pen.dark)
            pen.dot(200 + m * 40, 264 + low, 12, pen.white)
    # голова и экран
    pen.bar(114, 44 + low, 172, 128, pen.body, 44)
    pen.bar(146, 51 + low, 84, 7, pen.light, 3.5)
    pen.bar(130, 72 + low, 140, 84, INK, 32)
    ey, d, big = 110 + low, 33, 1.2 if pen.small else 1
    gx, gy = pen.gaze or (0.25, 0.1)
    for m in (-1, 1):
        x = 200 + m * d
        if mood == "sleep":
            pen.curve((x - 12, ey), [((x, ey + 12), (x + 12, ey))], 5.5, glow)
        elif mood == "happy":
            pen.curve((x - 12 * big, ey + 5), [((x, ey - 14), (x + 12 * big, ey + 5))], 6 * big, glow)
        elif mood == "work" and f % 9 == 8:
            pen.curve((x - 11, ey), [((x, ey + 3), (x + 11, ey))], 5, glow)
        else:
            wide = mood == "oops"
            pen.dot(x, ey, (15 if wide else 14) * big, glow)
            shift = (2.5 if f % 2 else -2.5) if wide else 4.5 * gx
            pen.dot(x + shift, ey + (0 if wide else 4 * gy), (4.5 if wide else 7.5) * big, INK)
            if not pen.small and not wide:
                pen.dot(x + shift + 3.5, ey + 4 * gy - 4, 3, "#FFFFFF")
    # очки: на глазах, во сне подняты на лоб, при ошибке съехали
    if mood == "sleep":
        gy_, slant = 66 + low, 0
    else:
        gy_, slant = ey, 7 if mood == "oops" else 0
    for m in (-1, 1):
        pen.ring(200 + m * d, gy_ + m * slant, 23, 7 if pen.small else 6, SUN)
    pen.curve((190, gy_ - slant * 0.3), [((200, gy_ - 3), (210, gy_ + slant * 0.3))], 6, SUN)
    if not pen.small:
        for m in (-1, 1):
            pen.bar(200 + m * 57 - 7, ey + 21, 14, 7, HOT, 3.5)
            x, y = 200 + m * d, ey + (m * slant if mood == "oops" else 0)
            if mood == "sleep":                                  # реснички опущены
                for a, b, c in ((9, 6, 14), (14, 1, 8)):
                    pen.curve((x + m * a, y + b), [((x + m * (a + 2), y + (b + c) / 2), (x + m * (a + 5), y + c))], 3.6, glow)
            else:
                for a, b in ((17, 19), (23, 11)):
                    pen.curve((x + m * a, y - b), [((x + m * (a + 3), y - b - 2), (x + m * (a + 7), y - b - 6))], 3.6, glow)
    my = 140 + low
    if mood == "oops":
        pen.curve((190, my + 5), [((195, my - 3), (200, my + 4)), ((205, my + 11), (210, my + 3))], 5, glow)
    elif pen.beat > 0:
        pen.bar(190, my - 3, 20, 4 + 4 * pen.beat, glow, 5)
    elif mood == "happy":
        pen.bar(187, my - 5, 26, 14, glow, 7)
        pen.bar(187, my - 6, 26, 6, INK, 0)
    elif mood != "sleep":
        pen.curve((190, my), [((200, my + 9), (210, my))], 5, glow)
    if mood == "sleep":
        pen.crown(236, 46 + low, 54, 24, 0.32)
    else:
        pen.crown(200, 47 + low - (7 if mood == "happy" and f % 2 else 0), 58, 26, 0.05 * wave if mood == "work" else -0.16 if mood == "oops" else 0)
    # руки поверх головы
    if mood == "happy":
        pen.curve((158, 204 + low), [((52, 214 + low), (50, 140 + low))], 13, pen.dark)
        pen.dot(50, 138 + low, 12, pen.white)
        pen.curve((242, 204 + low), [((350, 214 + low), (350, 140 + low))], 13, pen.dark)
        pen.wrench(350, 138 + low, -math.pi / 2 + 0.3 * (1 if f % 2 else -1), 0.9)
        pen.dot(350, 138 + low, 12, mix(pen.white, pen.dark, 0.12))
        pen.salute(66, 72, f)
        pen.salute(334, 66, f + 1)
    elif mood == "oops":
        for m in (-1, 1):
            pen.curve((200 + m * 42, 206), [((200 + m * 108, 216), (200 + m * 80, 160))], 13, pen.dark)
            pen.dot(200 + m * 80, 158, 12, pen.white)
        pen.noodles(70, 274)
        if not pen.small:
            for x, y in ((306, 322), (276, 326)):                # гайки рассыпались
                pen.dot(x, y, 6, SUN)
    elif mood == "sleep":
        pen.zzz(330, 70, f)


MASCOTS = {
    "sloyonik": ("Слоёник", sloyonik),
    "hotik": ("Хотик", hotik),
    "katushka": ("Улитушка", katushka),                          # ключ прежний, чтобы не сбить выбранного
    "filamentina": ("Филаментина", filamentina),
}


class Mascot:
    """Живой рисунок маскота. back — цвет под ним: по нему подбираются видимые цвета."""

    def __init__(self, who, p, back, width, mood="work", animated=True):
        self.name, self._draw = MASCOTS[who]
        self.who, self.p, self.fps = who, p, FPS
        self.k, self.mood, self.animated = width / W, mood, animated
        self.back, self.small = back, width < 90
        # цвет пластика из палитры; если на этом фоне он теряется, берём светлее или темнее
        body = p["line"]
        for to in ("#FFFFFF", "#0B1A12"):
            for step in range(8):
                c = mix(p["line"], to, step * 0.1)
                if contrast(c, back) >= 2.2:
                    body = c
                    break
            else:
                continue
            break
        self.body = body
        self.gaze, self.talking = None, False         # куда смотрит (-1…1) и говорит ли сейчас
        self.high = H * self.k
        self.root = cv.Canvas([], width=width, height=self.high)
        self.shown = None
        self.draw(0)

    def draw(self, now) -> bool:
        """Перерисовать, если кадр сменился."""
        fps = min(self.fps, 3) if self.small else self.fps          # крошечному рисунку плавность не нужна, а процессор бережём
        f = int(int(now * fps) * self.fps / fps) % 3600 if self.animated else 5
        gaze = self.gaze and tuple(round(v * 5) / 5 for v in self.gaze)
        beat = int(now * 9) % 3 if self.talking else -1
        if (f, self.mood, gaze, beat) == self.shown:
            return False
        self.shown = (f, self.mood, gaze, beat)
        pen = Pen(self.k, self.body, self.back, self.small)
        pen.p, pen.gaze, pen.beat = self.p, gaze, beat
        pen.floor()
        self._draw(pen, self.mood, f)
        self.root.shapes = pen.shapes
        return True

    def tick(self, now):
        if self.draw(now):
            try:
                self.root.update()
            except Exception:                                    # его окно уже закрыли
                return False
        return True


def mood_of(views) -> str:
    """Настроение по состояниям всех принтеров: важное побеждает."""
    v = set(views)
    if v & {"error", "pause"}:
        return "oops"
    if "ready" in v:
        return "happy"
    return "work" if v & {"print", "heat", "stopping", "cool", "done"} else "sleep"
