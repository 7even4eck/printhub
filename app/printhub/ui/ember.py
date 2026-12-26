"""Пасхалка. Если вы читаете это, значит, полезли в код. Не рассказывайте остальным :)

Рисунок — по частям и кодом: каждую прядь, веко и бровь можно двигать отдельно. Поле то же, что у маскотов: 400×345.
"""
import math

import flet as ft
import flet.canvas as cv

from ..looks import luminance, mix

FPS = 8
FIRE = ("#FFF3C4", "#FFC23D", "#FF7A22", "#E8321E")
SKIN, SKIN2, SHADE, LINE = "#FFD6BA", "#F0B497", "#C98066", "#8E4A3C"
JACKET, LASH = "#1B191F", "#22100F"


LOUNGE = 406                                  # высота поля, когда полулежит на краю стола
TALL = 900                                   # высота поля, когда она в полный рост (ширина та же, 400)
# что можно надеть и снять: ключ → (название, надето ли сначала)
THINGS = {"crown": ("Корона", True), "mask": ("Маска", False), "choker": ("Ошейник с шипами", True), "gloves": ("Перчатки", True), "whip": ("Плеть", True), "cape": ("Плащ", False)}
WEAR = {k: on for k, (_, on) in THINGS.items()}      # что на ней сейчас; меняет ember_door


def _deep(color, limit):
    """Темнее, пока не станет тёмной кожей куртки."""
    for i in range(12):
        c = mix(color, "#000000", i * 0.08)
        if luminance(c) <= limit:
            return c
    return "#0C0B0E"


class Brush:
    """Рисует в координатах героини: (0, 0) — переносица; умеет поворот и сдвиг."""

    def __init__(self, pen, x, y, k):
        self.pen, self.x, self.y, self.s, self.turn = pen, x, y, k, 0.0
        self.pivot = (0, 120)

    def at(self, x, y):
        if self.turn:
            px, py = self.pivot
            c, s = math.cos(self.turn), math.sin(self.turn)
            x, y = px + (x - px) * c - (y - py) * s, py + (x - px) * s + (y - py) * c
        return (self.x + x * self.s) * self.pen.k, (self.y + y * self.s) * self.pen.k

    def paint(self, color, w=None, glow=0.0):
        a = dict(style=ft.PaintingStyle.STROKE, stroke_width=max(0.7, w * self.s * self.pen.k), stroke_cap=ft.StrokeCap.ROUND, stroke_join=ft.StrokeJoin.ROUND) if w \
            else dict(style=ft.PaintingStyle.FILL)
        if glow:
            a["blur_image"] = glow * self.s * self.pen.k
        if isinstance(color, tuple):                           # (начало, конец, цвета)
            p0, p1, colors = color
            n = len(colors)
            a["gradient"] = ft.PaintLinearGradient(self.at(*p0), self.at(*p1), colors=list(colors), color_stops=[i / (n - 1) for i in range(n)])
        else:
            a["color"] = color
        return ft.Paint(**a)

    def _curve(self, pts, closed):
        P = [self.at(*q) for q in pts]
        n = len(P)
        g = (lambda i: P[i % n]) if closed else (lambda i: P[max(0, min(n - 1, i))])
        out = [cv.Path.MoveTo(*P[0])]
        for i in range(n if closed else n - 1):
            a, b, c, e = g(i - 1), g(i), g(i + 1), g(i + 2)
            out.append(cv.Path.CubicTo(b[0] + (c[0] - a[0]) / 6, b[1] + (c[1] - a[1]) / 6, c[0] - (e[0] - b[0]) / 6, c[1] - (e[1] - b[1]) / 6, *c))
        return out + ([cv.Path.Close()] if closed else [])

    def shape(self, pts, color, glow=0.0):
        self.pen.shapes.append(cv.Path(self._curve(pts, True), paint=self.paint(color, glow=glow)))

    def line(self, pts, w, color, glow=0.0):
        self.pen.shapes.append(cv.Path(self._curve(pts, False), paint=self.paint(color, w, glow)))

    def poly(self, pts, color, glow=0.0):
        P = [self.at(*q) for q in pts]
        self.pen.shapes.append(cv.Path([cv.Path.MoveTo(*P[0]), *[cv.Path.LineTo(*q) for q in P[1:]], cv.Path.Close()], paint=self.paint(color, glow=glow)))

    def dot(self, x, y, r, color, glow=0.0):
        self.pen.shapes.append(cv.Circle(*self.at(x, y), r * self.s * self.pen.k, paint=self.paint(color, glow=glow)))

    def limb(self, pts, widths, color):
        """Рука или нога: ось и толщина в каждой точке."""
        left, right = [], []
        for i, (x, y) in enumerate(pts):
            a, b = pts[max(0, i - 1)], pts[min(len(pts) - 1, i + 1)]
            dx, dy = b[0] - a[0], b[1] - a[1]
            d = math.hypot(dx, dy) or 1
            left.append((x - dy / d * widths[i] / 2, y + dx / d * widths[i] / 2))
            right.append((x + dy / d * widths[i] / 2, y - dx / d * widths[i] / 2))
        self.shape(left + right[::-1], color)

    def lock(self, pts, wide, colors, t, amp, phase, w0=0.35):
        """Прядь-язык пламени: от корня к острому кончику, извивается тем сильнее, чем ближе к кончику."""
        # мельче шаг вдоль оси, чтобы волна была гладкой
        axis = []
        for i in range(len(pts) - 1):
            (x0, y0), (x1, y1) = pts[i], pts[i + 1]
            axis += [(x0, y0), ((x0 + x1) / 2, (y0 + y1) / 2)]
        axis.append(pts[-1])
        n, left, right = len(axis), [], []
        for i, (x, y) in enumerate(axis):
            a, b = axis[max(0, i - 1)], axis[min(n - 1, i + 1)]
            dx, dy = b[0] - a[0], b[1] - a[1]
            d = math.hypot(dx, dy) or 1
            s = i / (n - 1)
            off = amp * s * s * math.sin(t * 5 + phase - s * 5)
            w = wide / 2 * (w0 + (1 - w0) * min(1, s * 3.2)) * (1 - s ** 2.4)
            nx, ny = -dy / d, dx / d
            left.append((x + nx * (off + w), y + ny * (off + w)))
            right.append((x + nx * (off - w), y + ny * (off - w)))
        self.shape(left + right[-2::-1], (pts[0], pts[-1], colors))


def _nozzle(b, x, y, k, metal, hot, up=False):
    d = -1 if up else 1
    dark = mix(metal, "#000000", 0.45)
    skin = ((x - 15 * k, y), (x + 15 * k, y), (mix(metal, "#FFFFFF", 0.35), metal, dark))
    b.poly([(x + a * k, y + c * k * d) for a, c in ((-6, -13), (6, -13), (6, -3), (14, -3), (15, 10), (10, 14), (-10, 14), (-15, 10), (-14, -3), (-6, -3))], skin)
    if hot and not b.pen.small:
        b.dot(x, y + 24 * k * d, 20 * k, "#66FF7A22", glow=9 * k)
    b.poly([(x + a * k, y + c * k * d) for a, c in ((-10, 14), (10, 14), (3.5, 28), (-3.5, 28))], hot or dark)


def _eye(b, side, mood, t, wink, look, mask=False):
    m = -1 if side == "r" else 1

    def f(P):
        return [(m * (-45 + (x + 45) * 1.17) + (4 if m < 0 else -4) * 0.4, 8 + (y - 6) * 1.32) for x, y in P]
    blink = mood == "sleep" or wink or (t % 4.6) > 4.42
    if blink:
        dy = 5 if mood == "sleep" else 0
        ink = "#E9C9B4" if mask else LASH                                          # на чёрной маске тёмных ресниц не видно
        if mask:
            b.shape(f([(-16, 12), (-30, 0), (-48, -6), (-64, -3), (-76, 5), (-62, 18), (-44, 23), (-28, 21)]), SKIN2)
            ink = LASH
        b.line(f([(-18, 12 + dy), (-44, 22 + dy), (-72, 8 + dy)]), 6, ink)
        b.line(f([(-64, 14 + dy), (-80, 6 + dy)]), 4.5, ink)
        return
    calm = {"oops": 3.5, "happy": 0, "work": 1.5}.get(mood, 0)                    # прищур
    up = [(-17, 16), (-28, 3 + calm), (-46, -5 + calm), (-62, -3 + calm), (-74, 3)]
    low = [(-62, 17), (-44, 22), (-28, 20)]
    if not mask:
        b.shape(f([(-16, 8), (-30, -8), (-50, -18), (-70, -14), (-86, -10), (-74, 3), (-46, -3)]), "#66C8456A")
    b.shape(f(up + low), "#FFFFFF")

    def between(x, y):                                                           # радужка не выходит за веки
        def cut(P):
            P = sorted(P)
            for (x0, y0), (x1, y1) in zip(P, P[1:]):
                if x0 <= x <= x1:
                    return y0 + (y1 - y0) * (x - x0) / ((x1 - x0) or 1)
            return 12
        return x, max(cut(up) - 1, min(cut([up[-1]] + low + [up[0]]) + 1, y))
    cx, cy = -45 + m * look[0], 6 + look[1]
    ring = [between(cx + 17 * math.cos(a * math.pi / 9), cy + 17 * math.sin(a * math.pi / 9)) for a in range(18)]
    b.shape(f(ring), (f([(cx, -10)])[0], f([(cx, 24)])[0], ("#0B5C34", "#1FA35A", "#8CF5B4")))
    b.shape(f([between(cx + 7.6 * math.cos(a * math.pi / 5), cy - 1 + 7.6 * math.sin(a * math.pi / 5)) for a in range(10)]), "#06180F")
    hx, hy = f([(cx + m * 6, 0 + calm)])[0]
    b.dot(hx, hy, 5, "#FFFFFF")
    b.dot(*f([(cx - m * 5, 13)])[0], 2.6, "#D9FFFFFF")
    b.shape(f([(-15, 17), (-27, 1 + calm), (-46, -9 + calm), (-64, -8 + calm), (-78, -6), (-92, -13), (-80, 4), (-73, 6), (-60, calm), (-45, -2 + calm), (-28, 6 + calm)]), LASH)
    b.line(f([(-70, 9), (-58, 19), (-44, 23.5)]), 2, "#6B3530")


FACE = [(-90, -40), (-89, 6), (-79, 50), (-55, 90), (-22, 117), (0, 122), (22, 117), (55, 90), (79, 50), (89, 6), (90, -40), (62, -118), (0, -138), (-62, -118)]


def _spool(b, x, y, metal):
    """Катушка, через которую продет хвост."""
    dark = "#17151B"
    b.shape([(x - 40, y + 20), (x - 6, y + 8), (x + 32, y + 6), (x + 26, y + 20), (x - 4, y + 30), (x - 36, y + 34)], dark)
    b.shape([(x - 22, y + 16), (x - 14, y - 18), (x + 18, y - 26), (x + 20, y + 10), (x, y + 20)], ((x - 24, 0), (x + 20, 0), ("#FFD27A", "#FF7A22", "#B0300E")))
    b.shape([(x - 32, y - 14), (x + 2, y - 28), (x + 38, y - 32), (x + 36, y - 20), (x + 4, y - 12), (x - 28, y - 2)], dark)
    b.line([(x - 32, y - 14), (x + 2, y - 28), (x + 38, y - 32)], 3, metal)
    b.line([(x - 36, y + 34), (x - 4, y + 30), (x + 26, y + 20)], 2.4, metal)


def _hand(b, x, y, base, shine, bare):
    """Кулак: в перчатке или без."""
    skin, fold = (SKIN2, LINE) if bare else (mix(base, "#FFFFFF", 0.1), mix(base, "#000000", 0.6))
    b.shape([(x - 24, y + 26), (x - 27, y), (x - 20, y - 20), (x + 4, y - 25), (x + 24, y - 16), (x + 27, y + 6), (x + 20, y + 28)], skin)
    for i in range(3):
        yy = y - 10 + i * 12
        b.line([(x - 25, yy), (x - 2, yy - 3), (x + 14, yy + 1)], 2.4, fold)
    if not bare:
        b.line([(x - 20, y - 20), (x + 4, y - 25), (x + 24, y - 16)], 3, shine)
    b.shape([(x + 10, y - 20), (x + 27, y - 8), (x + 22, y + 8), (x + 2, y - 2)], SKIN if bare else mix(base, "#FFFFFF", 0.18))


def _emblem(b, x, y, k, metal, hot, glow):
    """Наш логотип на ошейнике: рёбра, зелёный хотенд и раскалённое сопло."""
    if glow:
        b.dot(x, y + 30 * k, 34 * k, "#80FF6A1E", glow=14 * k)
    for i in range(3):
        b.line([(x - 13 * k, y - (24 - i * 7) * k), (x + 13 * k, y - (24 - i * 7) * k)], 4 * k, metal)
    b.poly([(x - 27 * k, y - 4 * k), (x + 27 * k, y - 4 * k), (x + 27 * k, y + 20 * k), (x - 27 * k, y + 20 * k)], "#16A34A")
    b.line([(x - 11 * k, y + 2 * k), (x - 11 * k, y + 14 * k)], 3.4 * k, "#FFFFFF")
    b.line([(x - 11 * k, y + 8 * k), (x, y + 8 * k)], 3.4 * k, "#FFFFFF")
    b.line([(x, y + 2 * k), (x, y + 14 * k)], 3.4 * k, "#FFFFFF")
    b.poly([(x + 7 * k, y + 20 * k), (x + 13 * k, y + 20 * k), (x + 9 * k, y + 36 * k), (x - 9 * k, y + 36 * k), (x - 13 * k, y + 20 * k)], hot)


def _lounge(b, t, y, metal, hot, rim, lit, bare, sleep, cape, whip):
    """Полулёжа на краю печатного стола: руки за спиной, ноги болтаются."""
    dark = "#0B0B0F"

    def wet(p0, p1):
        return p0, p1, (dark, "#1B1B22", "#5A5D6B", "#17171E", dark, dark, "#2A2B34", dark)
    # стол
    b.poly([(-266, 612), (486, 612), (470, 650), (-266, 650)], "#2B2A31")
    b.line([(-262, 613), (484, 613)], 5, metal)
    b.line([(-262, 640), (474, 640)], 3, "#FF8A3D" if not sleep else "#6B3A30")
    if cape:
        b.shape([(-110, 225), (-60, 330), (40, 470), (150, 600), (-150, 610), (-250, 606), (-190, 420)], ((-100, 230), (-100, 610), ("#7C1230", "#2A0612")))
    if whip:                                                                      # плеть свернулась рядом
        coil = [(-150 + 78 * math.cos(a * 0.7), 596 + 13 * math.sin(a * 0.7) - a * 0.35) for a in range(26)]
        b.line(coil, 8, (coil[0], coil[12], ("#E8521E", "#FFC23D")) if not sleep else "#6B3A30")

    def leg(knee, hip, phase, near):
        kx, ky = knee
        b.limb([hip, ((hip[0] + kx) / 2, (hip[1] + ky) / 2 - 6), (kx, ky)], (166, 144, 96), wet((kx - 190, ky - 40), (kx - 120, ky + 140)))
        a = 0.32 + 0.34 * math.sin(t * 1.9 + phase) * (0.25 if sleep else 1)      # качается от колена
        dx, dy = math.sin(a), math.cos(a)

        def at(P):                                                                # (вперёд, вниз вдоль голени) → точка
            return [(kx + dy * v + dx * u, ky - dx * v + dy * u) for v, u in P]
        b.limb(at([(0, -6), (4, 100), (0, 250)]), (96, 92, 42), wet(at([(-48, 100)])[0], at([(48, 100)])[0]))
        b.poly(at([(-25, 268), (-2, 318), (-19, 418), (-26, 418)]), dark)
        b.line(at([(-25, 272), (-25, 416)]), 3, lit)
        b.shape(at([(-22, 236), (22, 236), (26, 294), (48, 352), (84, 404), (104, 430), (70, 434), (40, 418), (16, 368), (-8, 330), (-27, 310)]), wet(at([(-30, 330)])[0], at([(80, 330)])[0]))
        b.line(at([(12, 256), (18, 306), (44, 364), (78, 410)]), 5, lit)
        if near:
            b.line([(hip[0] + 40, hip[1] - 66), ((hip[0] + kx) / 2, (hip[1] + ky) / 2 - 58), (kx - 24, ky - 34)], 8, lit)
            b.line(at([(-20, 30), (-24, 110), (-12, 210)]), 7, lit)
        b.line(at([(44, 20), (46, 100), (20, 236)]), 3, rim)

    # дальние рука и нога
    b.limb([(-10, 300), (-62, 450), (-52, 598)], (70, 54, 42), "#121217")
    b.shape([(-34, 586), (-66, 584), (-108, 600), (-104, 612), (-40, 614)], SHADE if bare else "#1B1B22")
    leg((612, 392), (330, 536), 2.1, False)

    # корпус
    b.shape([(-38, y - 14), (-84, y + 22), (-122, y + 62), (-92, y + 150), (-12, y + 250), (62, y + 330), (128, y + 414), (236, 616), (330, 610), (384, 556), (330, 478), (252, y + 238), (218, y + 172),
             (214, y + 100), (176, y + 44), (110, y + 10), (38, y - 14)], wet((-110, 420), (240, 300)))
    b.shape([(212, y + 168), (170, y + 196), (112, y + 176), (84, y + 136), (120, y + 160), (170, y + 168)], "#D9000000", glow=5)
    b.line([(204, y + 184), (164, y + 206), (114, y + 188)], 3, "#5A5D6B", glow=2)
    b.line([(70, y + 26), (140, y + 50), (178, y + 100)], 9, lit)
    b.line([(-78, y + 60), (-52, y + 134), (20, y + 226), (96, y + 330)], 8, lit)
    b.line([(238, y + 226), (300, 476), (352, 540)], 3, rim)

    leg((590, 424), (300, 556), 0.0, True)

    # ближняя рука: упирается за спиной
    b.limb([(-92, y + 62), (-158, y + 210), (-186, y + 268), (-176, 592)], (88, 66, 60, 42), wet((-215, 0), (-100, 0)))
    b.line([(-108, y + 64), (-168, y + 200), (-196, y + 280)], 6, lit)
    b.shape([(-154, 580), (-198, 578), (-236, 596), (-246, 610), (-166, 616), (-148, 606)], SKIN2 if bare else "#2A2A33")
    for i in range(3):
        b.line([(-206 + i * 14, 594), (-232 + i * 14, 609)], 2.4, LINE if bare else dark)


def draw(pen, mood, f, full=False, lounge=False):
    p, t, small = pen.p, f / FPS, pen.small
    sleep, angry, happy = mood == "sleep", mood == "oops", mood == "happy"
    power = {"sleep": 0.35, "oops": 1.7, "happy": 1.2}.get(mood, 1.0)             # сила пламени: размах волн и искры
    tip = pen.body
    fire = FIRE + (tip,)
    dim = tuple(mix(c, "#5A1010", 0.35) for c in fire) if sleep else fire
    metal = p["head"] if luminance(p["head"]) > 0.12 else mix(p["head"], "#FFFFFF", 0.45)
    has = WEAR
    latex, leather = "#0B0B0F", "#141318"
    lit, rim = "#C9CCD6", mix(tip, "#FFFFFF", 0.25)                               # блик и отсвет цвета пластика
    wine = "#7C1230"
    hot = "#8A918D" if sleep else ("#FFF3C4" if angry else ("#FF7A3D" if int(t * 2) % 2 else "#FF9450"))
    breath = 1.5 * math.sin(t * 1.6)
    b = Brush(pen, 84, 132, 0.315) if lounge else Brush(pen, 190, 142, 0.345) if full else Brush(pen, 176, 184, 0.45)
    tilt = -0.06 + 0.012 * math.sin(t * 0.9) + (0.05 * pen.gaze[0] if pen.gaze else 0)
    y = 176 + breath

    def two(P):
        return P, [(-x_, y_) for x_, y_ in P]

    # зарево и хвост: длинный, из многих языков пламени
    if not small:
        b.dot(150, -20, 210, "#2EFF6A1E", glow=60)
    b.turn = tilt
    sway = 7 * math.sin(t * 1.1)
    blaze = tuple(mix(c, "#5A1010", 0.35) for c in ("#FFD25A", "#FF9A2A", "#FF6A1C", "#EE3A1C", "#C81E2A", tip)) if sleep else ("#FFD25A", "#FF9A2A", "#FF6A1C", "#EE3A1C", "#C81E2A", tip)
    deep = tuple(mix(c, "#6A0C14", 0.5) for c in blaze)
    # языки, которые срываются с хвоста вверх и наружу
    tongues = [(104, -258, 78, -304, 112, -362), (160, -272, 158, -326, 214, -372), (218, -244, 246, -306, 312, -334), (268, -180, 322, -232, 358, -296), (292, -96, 352, -136, 382, -212),
               (292, 0, 350, -34, 388, -104), (276, 96, 334, 70, 372, 6), (284, 190, 336, 172, 366, 112), (208, 40, 176, 4, 182, -62), (214, 140, 178, 112, 170, 46)]
    for i, (x0, y0, x1, y1, x2, y2) in enumerate(tongues[::2] if small else tongues):
        h = power ** 0.5 * (0.86 + 0.14 * math.sin(t * 4.5 + i * 2.3))
        for shades, wide, k in ((deep[1:5], 74, 1.0), (blaze[1:4], 46, 0.76)):
            b.lock([(x0 - (x1 - x0) * 0.8, y0 - (y1 - y0) * 0.5), (x0, y0), (x0 + (x1 - x0) * h * k, y0 + (y1 - y0) * h * k), (x0 + (x2 - x0) * h * k, y0 + (y2 - y0) * h * k)], wide, shades, t, 12, i * 1.9, 1.0)
    mane = [(66, -8, 0), (58, 26, 1.3), (62, -34, 2.6), (52, 52, 3.9), (48, -58, 5.0), (44, 14, 0.6), (40, -20, 2.0)]
    for i, (wide, d, ph) in enumerate(mane[:5] if small else mane):
        g_ = 1 - 0.07 * i
        way = [(44, -196), (96, -268 + d * 0.35), (186 + d * 0.5, -262 + d * 0.7), (258 + d, -164 + d * 0.3), (268 + d, -30), (236 + d + sway, 106), (262 + d + sway * 2, 236), (236 + d * 1.2 + sway * 3, 372 * g_ + 60 * (1 - g_))]
        b.lock(way, wide * (1.35 if small else 1.15), deep if i < 3 else blaze, t, 16 * power ** 0.5, ph, 0.55)
    if not small:
        for i, d in enumerate((-30, -6, 18, 38)):                                 # светлые нити по хвосту
            b.line([(48, -196), (98, -266 + d * 0.35), (186 + d * 0.5, -258 + d * 0.7), (256 + d, -160), (266 + d, -30), (236 + d + sway + 5 * math.sin(t * 5 + i), 106), (258 + d + sway * 2, 226)], 2.2,
                   "#33FFE7A0" if sleep else "#80FFE27A")
    b.turn = 0.0

    def wet(x0, x1, y0=0.0, y1=0.0):
        """Блеск латекса: узкая яркая полоса на чёрном."""
        return (x0, y0), (x1, y1), (latex, "#17171E", "#5A5D6B", "#1B1B22", latex, latex, "#15151B", "#34353F", latex)

    bare = not has["gloves"]
    if not lounge:
        # плащ
        low = 1560 if full else 460
        if has["cape"]:
            for P in two([(60, y + 20), (150, y + 34), (214, y + 84), (262, y + 190), (300 + (90 if full else 0), low), (90, low)]):
                b.shape(P, ((0, y), (0, low), (mix(wine, "#000000", 0.25), mix(wine, "#000000", 0.75))))
                b.line(P[1:5], 3.4, metal)
            for P in two([(36, y + 34), (52, y - 44), (92, y - 116), (150, y - 170), (152, y - 92), (138, y - 12), (112, y + 42)]):
                b.shape(P, ((0, y - 170), (0, y + 40), (mix(wine, "#FF5A3A", 0.25), wine, mix(wine, "#000000", 0.5))))
                b.line(P[3:7], 4.6, metal)

        # дальняя рука: на поясе
        bare = not has["gloves"]
        elbow = (292, y + 330)
        b.limb([(158, y + 62), (214, y + 170), elbow], (82, 70, 56), wet(140, 270))
        b.limb([elbow, (232, y + 430), (150, y + 492)], (56, 46, 34), wet(160, 290))
        if full:
            b.shape([(166, y + 470), (150, y + 464), (118, y + 486), (104, y + 512), (116, y + 524), (150, y + 520), (172, y + 500)], SKIN2 if bare else "#24242C")
        b.line([(196, y + 100), (240, y + 190), (300, y + 300)], 5, lit)
        b.line([(178, y + 60), (232, y + 140), (308, y + 296)], 2.6, rim)
        if not bare:
            b.line([(196, y + 236), (228, y + 214), (262, y + 196)], 3, "#6C6F7C")

        # ноги и длинные каблуки
        if full:
            for m, axis in ((1, [(72, 790), (98, 1010), (112, 1290), (140, 1480), (136, 1770)]), (-1, [(-72, 790), (-88, 1010), (-76, 1290), (-92, 1480), (-78, 1770)])):
                b.limb(axis, (168, 146, 82, 96, 40), wet(axis[1][0] - 76, axis[1][0] + 76))
                shift = -22
                b.line([(x_ + shift, y_) for x_, y_ in axis[1:]], 7, "#8C909E")
                b.line([(axis[1][0] + shift, 940), (axis[1][0] + shift + 2, 1090)], 8, lit)
                b.line([(axis[3][0] + shift + 2, 1430), (axis[3][0] + shift, 1560)], 7, lit)
                b.line([(x_ + d_, y_) for (x_, y_), d_ in zip(axis[1:], (64, 40, 43, 20))], 3, rim)
                fx = axis[-1][0]
                def foot(P, m=m, fx=fx):
                    return [(fx + m * x_, y_) for x_, y_ in P]
                b.poly(foot([(-25, 1800), (-2, 1850), (-19, 1950), (-26, 1950)]), latex)                       # каблук
                b.line(foot([(-25, 1804), (-24, 1870), (-25, 1948)]), 3, lit)
                b.shape(foot([(-22, 1752), (22, 1752), (26, 1810), (48, 1868), (84, 1920), (104, 1946), (70, 1950), (40, 1934), (16, 1884), (-8, 1846), (-27, 1826)]), wet(fx - 30, fx + 80))
                b.line(foot([(12, 1772), (18, 1822), (44, 1880), (78, 1926)]), 5, lit)
                b.line(foot([(72, 1950), (40, 1935), (16, 1886), (-6, 1850)]), 3, rim)

    # шея и гладкий костюм до самого горла
    b.shape([(-37, 60), (-34, 130), (-40, 180), (40, 180), (34, 130), (37, 60)], SHADE)
    b.shape([(-31, 104), (31, 104), (34, 142), (0, 158), (-34, 138)], "#A86450")
    if lounge:
        _lounge(b, t, y, metal, hot, rim, lit, bare, sleep, has["cape"], has["whip"])
        b.shape([(-38, 60), (-34, 130), (-44, 178), (44, 178), (34, 130), (38, 60)], SHADE)
        b.shape([(-31, 104), (31, 104), (34, 142), (0, 158), (-34, 138)], "#A86450")
        b.shape([(-42, y - 24), (0, y - 14), (42, y - 24), (70, y + 14), (0, y + 30), (-66, y + 24)], latex)
    else:
        half = [(38, y - 18), (52, y + 8), (118, y + 30), (166, y + 50), (172, y + 90), (144, y + 140), (149, y + 196), (124, y + 262), (92, y + 324), (76, y + 392), (82, y + 440), (128, y + 536), (156, y + 628), (150, y + 694), (84, y + 742), (30, y + 762)]
        b.shape([(0, y - 10), *half, (0, y + 766), *[(-x_, y_) for x_, y_ in half[::-1]]], wet(-150, 150))
        if full:                                                                      # один цельный костюм: шва на бёдрах нет
            b.shape([(-138, 730), (0, 716), (138, 730), (142, 800), (146, 880), (140, 980), (40, 980), (14, 905), (-14, 905), (-40, 980), (-140, 980), (-146, 880), (-142, 800)],
                    ((0, 725), (0, 985), ("#000B0B0F", "#F20B0B0F", latex, "#F20B0B0F", "#000B0B0F")))
        # объём: мягкая тень под грудью и блики, которые огибают форму
        if not small:
            for m in (-1, 1):
                b.shape([(m * x_, y_) for x_, y_ in ((140, y + 186), (120, y + 234), (76, y + 256), (30, y + 240), (6, y + 196), (30, y + 222), (76, y + 232), (116, y + 212))], "#D9000000", glow=5)
                b.line([(m * x_, y_) for x_, y_ in ((126, y + 238), (78, y + 264), (28, y + 248))], 3, "#5A5D6B", glow=2)
        b.line([(-60, y + 44), (-104, y + 92), (-124, y + 150), (-116, y + 194)], 9, lit)
        b.line([(-40, y + 116), (-58, y + 150), (-54, y + 186)], 6, "#8C909E")
        b.line([(44, y + 92), (34, y + 134), (46, y + 180)], 7, "#B4B8C4")
        b.line([(-98, y + 300), (-60, y + 388), (-82, y + 470), (-124, y + 590)], 8, lit)
        b.line([(46, y + 300), (36, y + 390), (52, y + 480)], 5, "#5A5D6B")
        if not small:
            b.line([(0, y + 290), (-3, y + 370), (0, y + 440)], 3, "#33343F")
        b.line([(q[0] - 3, q[1]) for q in half[5:13]], 3, rim)
        b.line([(-34, y - 6), (0, y + 2), (34, y - 6)], 3, "#8C909E")

    # ошейник с шипами и раскалённый логотип
    if has["choker"]:
        b.shape([(-40, y - 46), (0, y - 33), (40, y - 46), (44, y - 18), (0, y - 3), (-44, y - 18)], ((-42, 0), (42, 0), ("#3A3A44", latex, latex, "#24242C")))
        for x_, dy, ang in ((-36, 6, -0.7), (-22, 1, -0.35), (22, 1, 0.35), (36, 6, 0.7)):
            cx, cy = x_, y - 24 - dy
            b.poly([(cx - 6, cy - 2), (cx + 6, cy - 2), (cx + 26 * math.sin(ang), cy + 24 * math.cos(ang))], ((cx - 6, cy), (cx + 6, cy), ("#FFFFFF", metal, mix(metal, "#000000", 0.5))))
        _emblem(b, 1.5 * math.sin(t * 1.3), y + 6, 0.95, metal, hot, not small and not sleep)

    if not lounge:
        # рука с плетью
        hx, hy = -246, y + 66
        b.limb([(-156, y + 62), (-206, y + 150), (-242, y + 226)], (82, 68, 54), wet(-250, -140))
        b.limb([(-244, y + 232), (-250, y + 160), (hx, hy + 14)], (54, 46, 38), wet(-272, -218))
        b.line([(-176, y + 70), (-216, y + 146)], 6, lit)
        b.line([(-262, y + 214), (-266, y + 150), (hx - 17, hy + 26)], 4, lit)
        if bare:
            b.limb([(-249, y + 118), (hx, hy + 14)], (42, 34), SKIN2)
        else:
            b.line([(-270, y + 204), (-246, y + 214), (-222, y + 204)], 3, "#6C6F7C")
        if has["whip"]:
            b.line([(hx + 8, hy + 50), (hx - 6, hy - 44)], 13, "#2C2C35")
            b.line([(hx + 8, hy + 50), (hx - 6, hy - 44)], 3, metal)
            _nozzle(b, hx - 8, hy - 48, 0.9, metal, hot, up=True)
            w1, w2 = 9 * math.sin(t * 1.7) * power ** 0.5, 12 * math.sin(t * 1.7 - 0.9) * power ** 0.5
            lash = [(hx - 10, hy - 74), (hx - 22, hy - 150), (hx + 22 + w1, hy - 232), (hx + 84 + w1, hy - 246), (hx + 92 + w2, hy - 190), (hx + 40 + w2, hy - 176), (hx - 6 + w2, hy - 236), (hx - 58 + w2, hy - 330)]
            if not sleep and not small:
                b.line(lash, 13, "#66FF7A22", glow=8)
            b.line(lash, 9 if small else 6, (lash[0], lash[-1], ("#E8521E", "#FF9A3D", "#FFE9A8")) if not sleep else "#6B3A30")
        _hand(b, hx, hy, leather, lit, bare)

    # голова
    b.turn = tilt
    b.shape([(90, 2), (101, 0), (101, 28), (90, 44), (80, 40)], SHADE)
    b.shape([(-90, 2), (-101, 0), (-101, 28), (-90, 44), (-80, 40)], SHADE)
    b.shape(FACE, ((-90, 0), (90, 20), (SKIN, SKIN, SKIN2)))
    b.shape([(-86, -30), (-78, -66), (-44, -98), (0, -106), (44, -98), (78, -66), (87, -26), (88, -44), (60, -112), (0, -132), (-60, -112), (-88, -44)], "#8CDB8F70")
    if not small:
        for x in (-57, 58):
            b.dot(x, 48, 13, "#55F0604E", glow=8)
        b.line(FACE[1:10], 2.2, LINE)
    wink = (happy and 1.2 < t % 5 < 2.6) or (lounge and not sleep and 3.0 < t % 7 < 4.3)
    look = (2 + 4 * math.sin(t * 0.55), 0.8 * math.sin(t * 0.4))
    if pen.gaze:                                                                  # следит за мышкой
        look = (10 * pen.gaze[0], 4.5 * pen.gaze[1])
    if has["mask"]:
        b.shape([(0, 34), (-24, 42), (-60, 42), (-94, 18), (-122, -50), (-88, -34), (-52, -26), (-20, -18), (0, -6), (20, -18), (52, -26), (88, -34), (122, -50), (94, 18), (60, 42), (24, 42)],
                ((-100, -30), (100, 40), ("#4A4C58", latex, "#1B1B22", latex, "#2A2A33")))
        b.line([(-122, -50), (-88, -34), (-52, -26), (-20, -18), (0, -6), (20, -18), (52, -26), (88, -34), (122, -50)], 2.6, metal)
    _eye(b, "l", mood, t, False, look, has["mask"])
    _eye(b, "r", mood, t, wink, look, has["mask"])
    hop = 3 * max(0, math.sin(t * 0.7)) if not angry else 0
    if angry:
        b.shape([(-14, -18), (-40, -36), (-66, -44), (-86, -38), (-64, -36), (-40, -27)], "#8E2F10")
        b.shape([(14, -18), (40, -36), (66, -44), (86, -38), (64, -36), (40, -27)], "#8E2F10")
    else:
        b.shape([(-15, -26), (-40, -41), (-66, -47), (-90, -40), (-64, -41), (-40, -33)], "#8E2F10")
        b.shape([(15, -31 - hop), (38, -50 - hop), (64, -59 - hop), (91, -48 - hop), (64, -51 - hop), (40, -42 - hop)], "#8E2F10")
    if not small:
        b.line([(6, 46), (8, 53), (2, 57)], 2.4, LINE)

    def lips(P):
        up_ = 1.6 if happy else (-2.5 if angry else 0)
        k = 1.25 if small else 0.8
        return [(2 + (x_ - 2) * k, 87 + (y_ - 84) * k - max(0, x_) * 0.05 * up_) for x_, y_ in P]
    b.shape(lips([(-25, 83), (-10, 77), (-3, 76), (2, 78), (8, 75), (18, 76), (33, 77), (20, 84), (2, 85), (-12, 85)]), "#A3203F")
    b.shape(lips([(-22, 84), (-8, 86), (6, 86), (28, 79), (18, 93), (4, 98), (-10, 94)]), "#CF3553")
    if not small:
        b.line(lips([(-26, 83), (-10, 85), (4, 85), (20, 83), (35, 75)]), 2, "#6E1A2E")
        b.line(lips([(-2, 92), (8, 92)]), 3, "#D9FFB3BE")
        if pen.beat > 0:                                                           # говорит
            b.shape(lips([(-15, 84), (3, 82), (22, 81), (14, 86 + 5 * pen.beat), (3, 88 + 5 * pen.beat), (-9, 87 + 4 * pen.beat)]), "#4A0F1E")
            b.line(lips([(-9, 85), (3, 84), (17, 83)]), 2.6, "#FFFFFF")
        b.dot(36, 74, 2.4, "#6E3A2E")                                             # родинка

    # волосы гладко собраны вверх, к катушке
    _spool(b, 46, -186, metal)
    b.shape([(-93, 26), (-107, -46), (-98, -114), (-52, -162), (10, -176), (66, -164), (102, -116), (107, -46), (93, 26), (86, -24), (76, -64), (44, -94), (6, -104), (-40, -96), (-74, -66), (-86, -24)],
            ((-60, 20), (50, -180), ("#D8301C", "#FF6A1C", "#FF9A2A", "#FFC23D") if not sleep else (dim[3], dim[2], dim[2])))
    if not small:
        for x_, y_, bx in ((-92, -20, -84), (-84, -56, -74), (-60, -86, -48), (-28, -100, -14), (8, -104, 22), (44, -94, 54), (74, -66, 74), (90, -24, 88)):
            b.line([(x_, y_), (bx, (y_ - 170) / 2 - 12), (40, -174)], 2, "#66B83A10")
            b.line([(x_ + 5, y_ - 2), (bx + 6, (y_ - 170) / 2 - 12), (42, -174)], 1.6, "#66FFF0B8")
    for pts, wide, ph in (([(-88, -36), (-106, 40), (-98, 124), (-112, 214), (-98, 292)], 24, 0), ([(90, -36), (106, 34), (98, 104), (110, 176)], 20, 2.2),
                          ([(-6, -112), (-52, -96), (-84, -48), (-92, 18), (-86, 70)], 24, 1.1)):
        b.lock(pts, wide * (1.3 if small else 1), blaze, t, 7 * power ** 0.5, ph, 0.35)
    if not small:
        _nozzle(b, 104, 58, 0.6, metal, None)

    # корона из сопел
    if has["crown"]:
        b.shape([(-78, -108), (-42, -132), (0, -140), (42, -133), (80, -110), (83, -128), (44, -152), (0, -160), (-44, -151), (-82, -126)],
                ((-78, 0), (80, 0), (mix(metal, "#FFFFFF", 0.35), metal, mix(metal, "#000000", 0.4))))
        b.dot(0, -147, 7, "#C2183F")
        for x_, y_, k_ in ((-66, -136, 0.72), (-35, -154, 0.95), (0, -164, 1.3), (35, -155, 0.95), (67, -138, 0.72)):
            _nozzle(b, x_, y_, k_ * (1.15 if small else 1), metal, hot, up=True)
    if not small and not sleep:                                                    # искры с хвоста
        for i in range(int(10 * power)):
            s_ = (t * 0.4 + i * 0.137) % 1
            b.dot(130 + (i * 53) % 190 + 16 * math.sin(t * 2 + i), 160 - (i * 71) % 260 - 190 * s_, 3.6 * (1 - s_) + 0.6, FIRE[1] if i % 2 else FIRE[2])
