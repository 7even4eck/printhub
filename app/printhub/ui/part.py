"""Деталь из слоёв: из чего нарисована модель на карточке.

Модель это N строк снизу вверх, каждая строка — список отрезков (x0, x1) в поле 200 × 236.
Высота настоящая (слой сообщает принтер), а форма условная: одна из простых фигур.
У одного и того же файла фигура всегда одинаковая.
"""
import math
import zlib

N = 28                 # сколько слоёв рисуем
VIEW_W, VIEW_H, TOP = 200, 236, 40      # поле рисунка; TOP — запас сверху под хотенд


def layer_y(i: int) -> float:
    return 185 - i * 6.2


def _vase(t):
    w = 34 + 30 * math.sin(t * 3.3 + 0.35) + max(0.0, t - 0.86) * 110
    return [(100 - w, 100 + w)]


def _spool(t):
    return [(24, 176)] if t < 0.13 or t > 0.87 else [(66, 134)]


def _bracket(t):
    if t < 0.2:
        return [(26, 174)]
    if t < 0.62:
        return [(26, 58 + (0.62 - t) * 130)]
    return [(26, 34), (50, 58)] if 0.7 < t < 0.8 else [(26, 58)]


def _boat(t):
    if t < 0.4:
        return [(44 - 50 * t, 150 + 74 * t)]                    # корпус
    if t < 0.82:
        return [(56, 70), (100, 118)] if 0.5 < t < 0.68 else [(56, 118)]      # рубка с окном
    return [(74, 94)]                                           # труба


def _tower(t):
    w = 62 - 34 * t + (12 if t > 0.86 else 0)
    return [(100 - w, 88), (112, 100 + w)] if 0.08 < t < 0.3 or 0.5 < t < 0.66 else [(100 - w, 100 + w)]


SHAPES = [[f(i / (N - 1)) for i in range(N)] for f in (_vase, _spool, _bracket, _boat, _tower)]


def shape_for(name: str):
    return SHAPES[zlib.crc32((name or "").encode("utf-8")) % len(SHAPES)]


def clip(row, lo, hi):
    """Часть строки между lo и hi: над пустотами пластик не кладём."""
    return [(max(a, lo), min(b, hi)) for a, b in row if min(b, hi) > max(a, lo)]
