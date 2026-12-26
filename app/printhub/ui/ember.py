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


def _eye(b, side, mood, t, wink, look):
    m = -1 if side == "r" else 1

    def f(P):
        return [(m * (-45 + (x + 45) * 1.17) + (4 if m < 0 else -4) * 0.4, 8 + (y - 6) * 1.32) for x, y in P]
    blink = mood == "sleep" or wink or (t % 4.6) > 4.42
    if blink:
        dy = 5 if mood == "sleep" else 0
        b.line(f([(-18, 12 + dy), (-44, 22 + dy), (-72, 8 + dy)]), 6, LASH)
        b.line(f([(-64, 14 + dy), (-80, 6 + dy)]), 4.5, LASH)
        return
    calm = {"oops": 3.5, "happy": 0, "work": 1.5}.get(mood, 0)                    # прищур
    up = [(-17, 16), (-28, 3 + calm), (-46, -5 + calm), (-62, -3 + calm), (-74, 3)]
    low = [(-62, 17), (-44, 22), (-28, 20)]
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


def _hand(b, x, y, leather, shine):
    """Кулак в перчатке."""
    b.shape([(x - 24, y + 26), (x - 27, y), (x - 20, y - 20), (x + 4, y - 25), (x + 24, y - 16), (x + 27, y + 6), (x + 20, y + 28)], mix(leather, "#FFFFFF", 0.1))
    for i in range(3):
        yy = y - 10 + i * 12
        b.line([(x - 25, yy), (x - 2, yy - 3), (x + 14, yy + 1)], 2.4, mix(leather, "#000000", 0.5))
    b.line([(x - 20, y - 20), (x + 4, y - 25), (x + 24, y - 16)], 2.6, shine)
    b.shape([(x + 10, y - 20), (x + 27, y - 8), (x + 22, y + 8), (x + 2, y - 2)], mix(leather, "#FFFFFF", 0.16))


def draw(pen, mood, f):
    p, t, small = pen.p, f / FPS, pen.small
    sleep, angry, happy = mood == "sleep", mood == "oops", mood == "happy"
    power = {"sleep": 0.35, "oops": 1.7, "happy": 1.2}.get(mood, 1.0)             # сила пламени: размах волн и искры
    tip = pen.body
    fire = FIRE + (tip,)
    dim = tuple(mix(c, "#5A1010", 0.35) for c in fire) if sleep else fire
    metal = p["head"] if luminance(p["head"]) > 0.12 else mix(p["head"], "#FFFFFF", 0.45)
    leather, suit = _deep(p["card"], 0.007), mix(pen.body, "#000000", 0.5)
    shine, gloss = mix(leather, "#FFFFFF", 0.5), mix(leather, "#FFFFFF", 0.17)
    wine = "#7C1230"
    hot = "#8A918D" if sleep else ("#FFF3C4" if angry else ("#FF7A3D" if int(t * 2) % 2 else "#FF9450"))
    breath = 1.5 * math.sin(t * 1.6)
    b = Brush(pen, 176, 184, 0.45)
    tilt = -0.06 + 0.012 * math.sin(t * 0.9)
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

    # плащ и стоячий воротник
    for P in two([(60, y + 20), (150, y + 34), (214, y + 84), (262, y + 190), (300, 460), (90, 460)]):
        b.shape(P, ((0, y), (0, 440), (mix(wine, "#000000", 0.25), mix(wine, "#000000", 0.72))))
        b.line(P[1:5], 3.4, metal)
    for P in two([(36, y + 34), (52, y - 44), (92, y - 116), (150, y - 170), (152, y - 92), (138, y - 12), (112, y + 42)]):
        b.shape(P, ((0, y - 170), (0, y + 40), (mix(wine, "#FF5A3A", 0.25), wine, mix(wine, "#000000", 0.5))))
        b.line(P[1:4], 2, mix(wine, "#000000", 0.45))
        b.line(P[3:7], 4.6, metal)

    # шея, закрытый костюм
    b.shape([(-37, 60), (-34, 130), (-46, 200), (46, 200), (34, 130), (37, 60)], SHADE)
    b.shape([(-31, 104), (31, 104), (34, 148), (0, 168), (-34, 142)], "#A86450")
    side = ((-120, 0), (120, 0), (mix(suit, "#FFFFFF", 0.2), suit, mix(suit, "#000000", 0.45)))
    b.shape([(-34, y - 26), (0, y - 20), (34, y - 26), (46, y + 2), (110, y + 30), (128, y + 90), (112, y + 150), (92, y + 210), (-92, y + 210), (-112, y + 150), (-128, y + 90), (-110, y + 30), (-46, y + 2)], side)
    # корсаж поверх костюма: застёгнут, со шнуровкой из раскалённой нити
    b.shape([(-114, y + 76), (-62, y + 72), (-24, y + 92), (0, y + 112), (24, y + 92), (62, y + 72), (114, y + 76), (108, y + 140), (80, y + 210), (90, y + 290), (-90, y + 290), (-80, y + 210), (-108, y + 140)],
            ((-114, 0), (114, 0), (mix(leather, "#FFFFFF", 0.14), leather, mix(leather, "#FFFFFF", 0.05), leather)))
    b.line([(-114, y + 76), (-62, y + 72), (-24, y + 92), (0, y + 112), (24, y + 92), (62, y + 72), (114, y + 76)], 4, metal)
    for P in two([(66, y + 76), (66, y + 140), (48, y + 210), (54, y + 290)]):
        b.line(P, 2.4, shine)
    for P in two([(96, y + 92), (94, y + 142), (72, y + 204)]):
        b.line(P, 5, gloss)
    if not small:
        for i in range(6):
            a, c, r = y + 128 + i * 24, y + 152 + i * 24, 17
            b.line([(-r, a), (r, c)], 3, "#FF8A3D" if not sleep else "#8A3A1A")
            b.line([(r, a), (-r, c)], 3, "#FFC23D" if not sleep else "#8A3A1A")
            b.dot(-r, a, 3.6, metal)
            b.dot(r, a, 3.6, metal)

    # ошейник-чокер и сопло
    b.shape([(-39, y - 42), (0, y - 30), (39, y - 42), (42, y - 20), (0, y - 7), (-42, y - 20)], ((-40, 0), (40, 0), (gloss, leather)))
    b.line([(-39, y - 42), (0, y - 30), (39, y - 42)], 2.4, metal)
    _nozzle(b, 2 * math.sin(t * 1.3), y + 8, 0.95, metal, hot)

    # руки в длинных перчатках
    b.shape([(112, y + 44), (164, y + 60), (196, y + 130), (206, y + 220), (200, 460), (146, 460), (150, y + 220), (136, y + 130)], ((130, 0), (206, 0), (gloss, leather)))
    b.line([(188, y + 104), (204, y + 200), (200, 460)], 3.4, shine)
    b.shape([(-112, y + 44), (-160, y + 56), (-206, y + 126), (-250, y + 200), (-252, y + 236), (-216, y + 240), (-176, y + 190), (-138, y + 120)], ((-250, 0), (-130, 0), (leather, gloss)))
    hx, hy = -246, y + 66
    b.shape([(-256, y + 238), (-272, y + 200), (-268, y + 130), (hx - 20, hy + 20), (hx + 20, hy + 20), (-220, y + 136), (-210, y + 200), (-222, y + 240)], ((-272, 0), (-212, 0), (gloss, leather)))
    b.line([(-262, y + 226), (-273, y + 196), (-268, y + 130), (hx - 21, hy + 22)], 3.2, shine)
    b.line([(-266, y + 118), (-244, y + 124), (-221, y + 118)], 5, metal)

    # наплечники
    for m in (-1, 1):
        def g(P, m=m):
            return [(m * x_, y_) for x_, y_ in P]
        for k, (dx, dy) in enumerate(((22, 40), (11, 20), (0, 0))):
            P = g([(78 + dx, y + 18 + dy), (118 + dx, y + 4 + dy), (166 + dx, y + 20 + dy), (206 + dx * 1.3, y + 62 + dy), (160 + dx, y + 58 + dy), (112 + dx, y + 56 + dy)])
            b.shape(P, (P[1], P[4], (mix(leather, "#FFFFFF", 0.24), leather)))
            b.line(P[1:4], 3, metal if k == 2 else shine)
        if not small:
            for x_, y_ in ((112, 28), (140, 30), (166, 42)):
                b.dot(m * x_, y + y_, 5, metal)

    # плеть: рукоять-хотенд и раскалённая нить
    b.line([(hx + 8, hy + 50), (hx - 6, hy - 44)], 13, mix(leather, "#FFFFFF", 0.22))
    b.line([(hx + 8, hy + 50), (hx - 6, hy - 44)], 3, metal)
    _nozzle(b, hx - 8, hy - 48, 0.9, metal, hot, up=True)
    w1, w2 = 9 * math.sin(t * 1.7) * power ** 0.5, 12 * math.sin(t * 1.7 - 0.9) * power ** 0.5
    lash = [(hx - 10, hy - 74), (hx - 22, hy - 150), (hx + 22 + w1, hy - 232), (hx + 84 + w1, hy - 246), (hx + 92 + w2, hy - 190), (hx + 40 + w2, hy - 176), (hx - 6 + w2, hy - 236), (hx - 58 + w2, hy - 330)]
    if not sleep and not small:
        b.line(lash, 13, "#66FF7A22", glow=8)
    b.line(lash, 9 if small else 6, (lash[0], lash[-1], ("#E8521E", "#FF9A3D", "#FFE9A8")) if not sleep else "#6B3A30")
    _hand(b, hx, hy, leather, shine)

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
    wink = happy and 1.2 < t % 5 < 2.6
    look = (2 + 4 * math.sin(t * 0.55), 0.8 * math.sin(t * 0.4))
    _eye(b, "l", mood, t, False, look)
    _eye(b, "r", mood, t, wink, look)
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
    b.shape([(-78, -108), (-42, -132), (0, -140), (42, -133), (80, -110), (83, -128), (44, -152), (0, -160), (-44, -151), (-82, -126)],
            ((-78, 0), (80, 0), (mix(metal, "#FFFFFF", 0.35), metal, mix(metal, "#000000", 0.4))))
    b.dot(0, -147, 7, "#C2183F")
    for x_, y_, k_ in ((-66, -136, 0.72), (-35, -154, 0.95), (0, -164, 1.3), (35, -155, 0.95), (67, -138, 0.72)):
        _nozzle(b, x_, y_, k_ * (1.15 if small else 1), metal, hot, up=True)
    if not small and not sleep:                                                    # искры с хвоста
        for i in range(int(10 * power)):
            s_ = (t * 0.4 + i * 0.137) % 1
            b.dot(130 + (i * 53) % 190 + 16 * math.sin(t * 2 + i), 160 - (i * 71) % 260 - 190 * s_, 3.6 * (1 - s_) + 0.6, FIRE[1] if i % 2 else FIRE[2])
