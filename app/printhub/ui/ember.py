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


def draw(pen, mood, f):
    p, t, small = pen.p, f / FPS, pen.small
    sleep, angry, happy = mood == "sleep", mood == "oops", mood == "happy"
    heat = {"sleep": 0.45, "oops": 1.12, "happy": 1.04}.get(mood, 0.95)            # высота пламени
    tip = pen.body
    fire = FIRE + (tip,)
    dim = tuple(mix(c, "#5A1010", 0.35) for c in fire) if sleep else fire
    ember = tuple(mix(c, "#8A1410", 0.5) for c in fire)                           # дальний, тёмный слой огня
    metal = p["head"] if luminance(p["head"]) > 0.12 else mix(p["head"], "#FFFFFF", 0.45)
    leather, suit = _deep(p["card"], 0.012), mix(pen.body, "#000000", 0.42)
    shine = mix(leather, "#FFFFFF", 0.32)
    hot = "#8A918D" if sleep else ("#FFF3C4" if angry else ("#FF7A3D" if int(t * 2) % 2 else "#FF9450"))
    breath = 1.6 * math.sin(t * 1.6)
    b = Brush(pen, 188, 184, 0.53)
    b.turn = -0.07 + 0.012 * math.sin(t * 0.9)

    # огонь за головой: снизу тёмный, сверху светлый слой
    back = [(-104, 20, -190, 60, -215, -40), (-104, -40, -200, -40, -205, -170), (-92, -90, -165, -130, -150, -270), (-56, -130, -100, -200, -62, -310),
            (-10, -145, -20, -230, 22, -325), (44, -135, 74, -215, 112, -305), (86, -100, 150, -160, 190, -270), (106, -50, 196, -80, 250, -190), (108, 10, 200, 20, 262, -80)]
    if small:
        back = back[1::2]
    if not small:
        b.dot(0, -70, 170 * heat, "#30FF6A1E", glow=46)
    for layer, (shades, wide, reach) in enumerate(((ember, 104, 1.0), (dim, 74, 0.8))):
        for i, (x0, y0, x1, y1, x2, y2) in enumerate(back):
            h = heat * reach * (1 + 0.09 * math.sin(t * 4 + i * 2.1 + layer))
            mid, end = (x0 + (x1 - x0) * h, y0 + (y1 - y0) * h), (x0 + (x2 - x0) * h, y0 + (y2 - y0) * h)
            b.lock([(x0 * 0.35, y0 * 0.5 - 10), (x0, y0), mid, end], wide * (1.35 if small else 1), shades, t, 15, i * 1.7 + layer * 2, 1.0)

    if not small and not sleep:                                                    # искры
        for i in range(9 if not angry else 16):
            s_ = (t * 0.45 + i * 0.137) % 1
            b.dot(-170 + (i * 97) % 360 + 14 * math.sin(t * 2 + i), -60 - 200 * s_ * heat, 3.4 * (1 - s_) + 0.6, FIRE[1] if i % 2 else FIRE[2])

    # шея, комбинезон, куртка
    turn, b.turn = b.turn, 0.0
    b.shape([(-37, 60), (-34, 130), (-52, 216), (52, 216), (34, 130), (37, 60)], SHADE)
    b.shape([(-31, 104), (31, 104), (34, 148), (0, 170), (-34, 142)], "#A86450")
    y = 176 + breath
    b.shape([(-130, y + 60), (-62, y + 18), (-42, y - 8), (0, y + 12), (42, y - 8), (62, y + 18), (130, y + 60), (150, 420), (-150, 420)],
            ((-120, 0), (120, 0), (mix(suit, "#FFFFFF", 0.14), suit, mix(suit, "#000000", 0.4))))
    b.shape([(-45, y - 28), (-38, y), (0, y + 18), (38, y), (45, y - 28), (53, y + 18), (0, y + 46), (-53, y + 18)], mix(suit, "#FFFFFF", 0.2))
    b.line([(0, y + 22), (0, 420)], 7, mix(suit, "#000000", 0.6))
    b.line([(0, y + 22), (0, 420)], 2.4, metal)
    for m in (-1, 1):
        def g(P, m=m):
            return [(m * x_, y_) for x_, y_ in P]
        b.shape(g([(56, y), (122, y + 28), (196, y + 54), (238, y + 112), (268, 430), (66, 430), (62, y + 150), (48, y + 62)]),
                (g([(60, 0)])[0], g([(250, 0)])[0], (mix(leather, "#FFFFFF", 0.1), leather)))
        b.shape(g([(50, y - 18), (86, y), (114, y + 38), (99, y + 86), (118, y + 122), (66, y + 214), (52, y + 124), (44, y + 44)]), mix(leather, "#FFFFFF", 0.09))
        b.line(g([(50, y - 17), (86, y), (114, y + 38), (99, y + 86), (118, y + 122), (66, y + 214)]), 2.6, shine)
        b.line(g([(128, y + 32), (196, y + 55), (237, y + 112), (262, 330), (268, 430)]), 4.5, "#FF8A3D" if m < 0 else tip)
    b.line([(-46, y + 14), (-33, y + 74), (0, y + 106), (33, y + 74), (46, y + 14)], 3, metal)
    swing = 3 * math.sin(t * 1.3)
    _nozzle(b, swing, y + 120, 1.15, metal, hot)

    # плеть из нити
    if not small:
        way = [(214, 420), (188, 330), (232, 262), (282, 226), (300, 150 + 6 * math.sin(t * 2)), (262, 96), (296 + 8 * math.sin(t * 2.4), 40)]
        if not sleep:
            b.line(way, 12, "#66FF7A22", glow=7)
        b.line(way, 6, ((214, 420), (290, 40), ("#8A2A12", "#E8521E", "#FFC23D")) if not sleep else "#6B3A30")

    # голова
    b.turn = turn
    b.shape([(-108, -50), (-102, -126), (-50, -168), (10, -174), (70, -160), (106, -110), (108, -40), (96, 44), (-96, 44)], ember[3])
    b.shape([(90, 2), (101, 0), (101, 28), (90, 44), (80, 40)], SHADE)
    b.shape(FACE, ((-90, 0), (90, 20), (SKIN, SKIN, SKIN2)))
    b.shape([(-86, -44), (-64, -40), (-12, -80), (30, -90), (60, -48), (87, -6), (88, -44), (60, -112), (0, -132), (-60, -112)], "#8CDB8F70")
    if not small:
        for x in (-57, 58):
            b.dot(x, 48, 13, "#66F0604E", glow=8)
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
        b.shape([(-17, -32), (-40, -44), (-66, -46), (-86, -34), (-64, -40), (-40, -37)], "#8E2F10")
        b.shape([(17, -36 - hop), (38, -53 - hop), (64, -58 - hop), (88, -41 - hop), (64, -50 - hop), (40, -45 - hop)], "#8E2F10")
    if not small:
        b.line([(6, 46), (8, 53), (2, 57)], 2.4, LINE)

    def lips(P):
        up_ = 1.6 if happy else (-2.5 if angry else 0)
        k = 1.25 if small else 0.76
        return [(2 + (x_ - 2) * k, 87 + (y_ - 84) * k - max(0, x_) * 0.05 * up_) for x_, y_ in P]
    b.shape(lips([(-25, 83), (-10, 77), (-3, 76), (2, 78), (8, 75), (18, 76), (33, 77), (20, 84), (2, 85), (-12, 85)]), "#B92F4C")
    b.shape(lips([(-22, 84), (-8, 86), (6, 86), (28, 79), (18, 93), (4, 98), (-10, 94)]), "#DB4A66")
    if not small:
        b.line(lips([(-26, 83), (-10, 85), (4, 85), (20, 83), (35, 75)]), 2, "#6E1A2E")
        b.line(lips([(-2, 92), (8, 92)]), 3, "#D9FFB3BE")

    # пряди спереди
    front = [([(20, -156), (-52, -150), (-104, -84), (-110, 10), (-118, 110), (-98, 238)], 58, 0), ([(20, -150), (-40, -130), (-88, -70), (-96, 6), (-100, 80), (-122, 160)], 34, 1.4),
             ([(26, -154), (84, -140), (112, -70), (108, 20), (120, 100), (100, 206)], 50, 2.4), ([(24, -150), (70, -118), (96, -54), (98, 16), (112, 74)], 30, 3.6),
             ([(24, -152), (-20, -122), (-46, -76), (-50, -10)], 34, 0.7), ([(26, -150), (6, -112), (-14, -72), (-12, -34)], 20, 2.0)]
    for pts, wide, ph in front:
        b.lock(pts, wide * (1.2 if small else 1), dim, t, 9, ph, 0.3)
    if not small:                                                                  # отдельные нити по прядям
        for i, (pts, wide, ph) in enumerate(front[:4]):
            s_ = [(x_ + 5 * math.sin(t * 5 + ph - j), y_) for j, (x_, y_) in enumerate(pts)]
            b.line(s_, 2.2, "#A6FFE7A0" if not sleep else "#40FFE7A0")
        _nozzle(b, 108, 74, 0.6, metal, None)

    # корона из сопел
    b.shape([(-66, -132), (-34, -150), (0, -156), (36, -151), (70, -134), (72, -150), (36, -168), (0, -173), (-36, -167), (-70, -148)],
            ((-70, 0), (72, 0), (mix(metal, "#FFFFFF", 0.3), metal, mix(metal, "#000000", 0.35))))
    for x_, y_, k_ in ((-56, -158, 0.72), (-29, -173, 0.88), (1, -181, 1.12), (31, -174, 0.88), (58, -159, 0.72)):
        _nozzle(b, x_, y_, k_ * (1.2 if small else 1), metal, hot, up=True)
