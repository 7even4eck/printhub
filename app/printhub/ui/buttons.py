"""Кнопки: значок с подсказкой или значок со словом (настройка «Подписи у кнопок»).

Словами всегда остаётся то, что нельзя перепутать: состояние, время, «Деталь снята», вопросы «точно?».
"""
import flet as ft
import flet.canvas as cv

from . import theme as T


def button(p, labels: bool, icon, text: str, on_click, kind="tonal", tip="", size=46, expand=None, disabled=False):
    """kind: main — главное действие, tonal — обычное, danger — опасное (красный значок), plain — без подложки."""
    back = {"main": T.GREEN, "tonal": p["pill"], "danger": p["pill"]}.get(kind)
    ink = {"main": "#FFFFFF", "danger": p["bad"]}.get(kind, p["text"])
    shape = ft.RoundedRectangleBorder(radius=min(12, p["radius"]))
    if labels:
        return ft.TextButton(text, icon=icon, tooltip=tip or None, on_click=on_click, height=size, expand=expand, disabled=disabled, style=ft.ButtonStyle(
            shape=shape, bgcolor=back, color=p["text"] if kind == "danger" else ink, icon_color=ink, padding=ft.Padding(14, 0, 14, 0)))
    return ft.IconButton(icon, tooltip=tip or text, on_click=on_click, icon_size=24, width=None if expand else size + 4, height=size, expand=expand,
                         disabled=disabled, icon_color=ink, disabled_color=p["ghost"], style=ft.ButtonStyle(shape=shape, bgcolor=back))


def _picture(shapes, tip, w=20, h=20):
    return ft.Container(cv.Canvas(shapes, width=w, height=h), width=w, height=h, tooltip=tip)


def nozzle_icon(color, tip="Сопло"):
    """Сопло: такое же, как у хотенда на карточке."""
    f = ft.Paint(color=color, style=ft.PaintingStyle.FILL)
    M, L = cv.Path.MoveTo, cv.Path.LineTo
    return _picture([cv.Rect(3, 2, 14, 7, border_radius=2, paint=f),
                     cv.Path([M(6, 10.5), L(14, 10.5), L(11.4, 16), L(8.6, 16), cv.Path.Close()], paint=f), cv.Circle(10, 18.4, 1.1, paint=f)], tip)


def bed_icon(color, tip="Стол"):
    """Стол с теплом над ним."""
    f = ft.Paint(color=color, style=ft.PaintingStyle.FILL)
    s = ft.Paint(color=color, style=ft.PaintingStyle.STROKE, stroke_width=1.8, stroke_cap=ft.StrokeCap.ROUND)
    M, C = cv.Path.MoveTo, cv.Path.CubicTo
    waves = []
    for x in (5, 10, 15):
        waves += [M(x, 11), C(x - 2.6, 8.4, x + 2.6, 5.6, x, 3)]
    return _picture([cv.Rect(1.5, 14, 17, 4, border_radius=1.5, paint=f), cv.Path(waves, paint=s)], tip)
