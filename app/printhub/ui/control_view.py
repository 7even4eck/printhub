# -*- coding: utf-8 -*-
"""Панель «Управление»: движение, пластик, температура, обдув и скорость.

Кнопки сами гаснут, когда действие опасно, а рядом написано почему. Правила — в manual.py.
"""
import asyncio
import logging
import time

import flet as ft

from .. import manual
from ..notify import system_notify
from ..paths import assets_dir
from . import theme as T

log = logging.getLogger("printhub.control")
FANS = {"model": "Обдув детали", "case": "Вытяжка корпуса", "side": "Боковой обдув"}


class ControlView:
    def __init__(self, app, slot):
        self.app, self.slot, self.d, self.pal = app, slot, slot.driver, app.pal
        self.closed = False
        self.busy = False                  # одна команда за раз
        self.step = 10
        self.amount = 10
        self.guards = []                   # [(кнопка, функция «почему нельзя»)]
        self._build()

    # ---------- построение ----------
    def _btn(self, text, icon, action, why, filled=False, tip=None):
        cls = ft.FilledButton if filled else ft.FilledTonalButton
        b = cls(text, icon=icon, tooltip=tip, on_click=lambda _: self.app._bg(self.act(action)))
        self.guards.append((b, why))
        return b

    def _arrow(self, icon, axis, sign, tip):
        b = ft.IconButton(icon, tooltip=tip, icon_size=26, width=52, height=52, bgcolor=self.pal["pill"], icon_color=T.GREEN,
                          disabled_color=self.pal["muted"],
                          on_click=lambda _: self.app._bg(self.act(lambda: self.d.jog(axis, sign * self.step))))
        self.guards.append((b, lambda: self.no_move(axis, sign * self.step)))
        return b

    def _choice(self, values, current, fmt, on_pick):
        row = ft.Row(spacing=6, wrap=True)

        def draw(cur):
            row.controls = [ft.Container(
                ft.Text(fmt(v), size=13, weight=ft.FontWeight.W_600, color="#FFFFFF" if v == cur else self.pal["text"]),
                padding=ft.Padding(12, 7, 12, 7), border_radius=999, bgcolor=T.GREEN if v == cur else self.pal["pill"], ink=True,
                on_click=lambda _, v=v: (on_pick(v), draw(v), self.refresh())) for v in values]
        draw(current)
        return row

    def _title(self, text):
        return ft.Text(text, size=15, weight=ft.FontWeight.W_700)

    def _build(self):
        d, p, st = self.d, self.pal, self.d.state
        small = dict(size=13, color=p["muted"])
        self.temps, self.pos = ft.Text(size=16, weight=ft.FontWeight.W_600), ft.Text(**small)
        self.note = ft.Text(size=13, color=T.RED, weight=ft.FontWeight.W_600, visible=False)
        self.ring = ft.ProgressRing(width=16, height=16, stroke_width=2, visible=False)

        # движение
        self.clear = ft.Checkbox(label="Стол пустой, ничего не мешает", value=False, on_change=lambda _: self.refresh())
        self.step = d.steps[-2]
        steps = self._choice(d.steps, self.step, lambda v: f"{v:g} мм", lambda v: setattr(self, "step", v))
        gap = ft.Container(width=52, height=52)
        home = ft.IconButton(ft.Icons.HOME, tooltip="Хоуминг: принтер находит начало всех осей", icon_size=26, width=52, height=52,
                             bgcolor=T.GREEN, icon_color="#FFFFFF", disabled_color=p["muted"],
                             on_click=lambda _: self.app._bg(self.act(d.home)))
        self.home_btn = home
        self.guards.append((home, lambda: self.no_move()))
        I = ft.Icons
        pad = ft.Column([
            ft.Row([gap, self._arrow(I.KEYBOARD_ARROW_UP, "Y", 1, "Ось Y вперёд (+)"), gap], spacing=6),
            ft.Row([self._arrow(I.KEYBOARD_ARROW_LEFT, "X", -1, "Ось X влево (−)"), home,
                    self._arrow(I.KEYBOARD_ARROW_RIGHT, "X", 1, "Ось X вправо (+)")], spacing=6),
            ft.Row([gap, self._arrow(I.KEYBOARD_ARROW_DOWN, "Y", -1, "Ось Y назад (−)"), gap], spacing=6)], spacing=6)
        height = ft.Column([
            self._arrow(I.UNFOLD_MORE, "Z", 1, "Сопло дальше от стола"), ft.Text("Высота Z", **small),
            self._arrow(I.UNFOLD_LESS, "Z", -1, "Сопло ближе к столу")],
            spacing=6, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        self.move_why = ft.Text(**small)
        motion = ft.Column([
            self._title("Движение"), self.clear, steps, ft.Row([pad, ft.Container(width=24), height]),
            self.move_why, self._btn("Отключить моторы", I.POWER_SETTINGS_NEW, d.motors_off, self.no_move,
                                     tip="Оси можно будет двигать рукой. Потом нужен хоуминг")], spacing=10)

        # пластик
        temp0 = getattr(self.slot, "print_temp", 0)
        self.material = ft.Dropdown(label="Пластик", width=250, value="print" if temp0 else "PLA", on_select=lambda _: self.refresh(),
                                    options=([ft.DropdownOption(key="print", text=f"Как в печати ({temp0}°)")] if temp0 else [])
                                    + [ft.DropdownOption(key=k, text=f"{k} ({v}°)") for k, v in manual.MATERIALS.items()])
        self.fil_why = ft.Text(**small)
        self.fil_text = ft.Text(size=14, weight=ft.FontWeight.W_600, color=T.GREEN)
        self.cancel_btn = ft.OutlinedButton("Остановить", icon=I.STOP, visible=False, on_click=lambda _: self.slot.filament.cancel())
        items = [self._title("Пластик")]
        if d.can_extrude:
            items += [
                self.material,
                ft.Row([self._btn("Вытянуть", I.UPLOAD, lambda: self.wizard("unload"), self.no_wizard, True,
                                  "Сам нагреет сопло и вытянет пруток, потом пришлёт уведомление"),
                        self._btn("Заправить", I.DOWNLOAD, lambda: self.wizard("load"), self.no_wizard, True,
                                  "Вставьте пруток до упора: сопло нагреется, и пластик пойдёт сам")], spacing=8),
                self.fil_text, self.cancel_btn,
                ft.Text("Понемногу:", **small),
                self._choice((1, 5, 10, 25), self.amount, lambda v: f"{v} мм", lambda v: setattr(self, "amount", v)),
                ft.Row([self._btn("Выдавить", I.ARROW_DOWNWARD, lambda: d.extrude(self.amount, 5), self.no_extrude),
                        self._btn("Втянуть", I.ARROW_UPWARD, lambda: d.extrude(-self.amount, 15), self.no_extrude)], spacing=8),
                self.fil_why]
        elif st.ace:
            full = [a for a in st.ace if not a["empty"]]
            self.ace_slot = ft.Dropdown(label="Слот ACE", width=250, value=next((str(a["slot"]) for a in full if a["loaded"]), None),
                                        on_select=lambda _: self.refresh(), options=[ft.DropdownOption(
                                            key=str(a["slot"]), text=f"Слот {a['slot']}: {a['type']}",
                                            leading_icon=ft.Icon(I.CIRCLE, color=a["color"] or p["muted"])) for a in full])

            def feed(kind):
                return lambda: d.ace_feed(int(self.ace_slot.value), kind)
            items += [self.ace_slot, ft.Row([
                self._btn("Подать", I.DOWNLOAD, feed(1), self.no_ace, True), self._btn("Вытянуть", I.UPLOAD, feed(2), self.no_ace, True),
                self._btn("Стоп", I.STOP, feed(3), self.no_ace)], spacing=8, wrap=True), self.fil_why,
                ft.Text("Этот принтер не умеет подавать пластик по миллиметрам через сеть, только целиком через ACE.", **small)]
        else:
            items.append(ft.Text("Этот принтер не принимает команды подачи пластика по сети. Это делается на его экране, "
                                 "а нагреть сопло можно отсюда.", **small))
        filament = ft.Column(items, spacing=10)

        # температура
        def heater(label, limit, setter, presets, why):
            f = ft.TextField(label=f"{label}, °C", width=110, dense=True, keyboard_type=ft.KeyboardType.NUMBER,
                             on_submit=lambda _: go())

            def go(v=None):
                try:
                    t = int(f.value if v is None else v)
                except (TypeError, ValueError):
                    self.say("Введите число градусов")
                    return
                if not 0 <= t <= limit():
                    self.say(f"{label}: можно от 0 до {limit()}°")
                    return
                self.app._bg(self.act(lambda: setter(t), "Готово"))
            b = ft.FilledTonalButton("Нагреть", on_click=lambda _: go())
            offs = ft.OutlinedButton("Выкл.", on_click=lambda _: go(0))
            self.guards += [(b, why), (offs, lambda: why() or self.no_off(label))]
            chips = [ft.TextButton(f"{x}°", on_click=lambda _, x=x: go(x)) for x in presets]
            self.guards += [(c, why) for c in chips]
            return ft.Row([f, b, offs, *chips], spacing=4, wrap=True)
        heat = ft.Column([
            self._title("Температура"),
            heater("Сопло", lambda: st.max_nozzle, self.set_nozzle, (210, 240), self.no_heat),
            heater("Стол", lambda: st.max_bed, d.set_bed, (60, 75), self.no_heat),
            ft.Text("Если забыть про нагрев на свободном принтере, PrintHub выключит его через 20 минут. "
                    "Для этого программа должна быть открыта.", **small)], spacing=8)

        # обдув и скорость
        def slider(label, value, low, high, div, fmt, setter, why):
            txt = ft.Text(fmt(value), size=13, width=50)

            def moved(e):
                txt.value = fmt(e.control.value)
                txt.update()
            s = ft.Slider(value=max(low, min(high, value)), min=low, max=high, divisions=div, expand=True, active_color=T.GREEN,
                          on_change=moved, on_change_end=lambda e: self.app._bg(self.act(lambda v=round(e.control.value): setter(v), "Готово")))
            self.guards.append((s, why))
            return ft.Row([ft.Text(label, size=13, width=130), s, txt])
        extra = [self._title("Обдув и скорость")]
        for k, v in st.fans.items():
            extra.append(slider(FANS.get(k, k), v, 0, 100, 20, lambda x: f"{round(x)}%", lambda v, k=k: d.set_fan(k, v), self.no_heat))
        if d.speed_modes:
            extra.append(ft.Row([ft.Text("Скорость печати", size=13, width=130)] + [
                self._btn(t, None, lambda m=m: d.set_speed(m), self.no_speed) for m, t in d.speed_modes.items()], spacing=6, wrap=True))
        else:
            extra.append(slider("Скорость печати", st.speed, 20, 200, 18, lambda x: f"{round(x)}%", d.set_speed, self.no_speed))
            extra.append(slider("Поток пластика", st.flow, 80, 120, 40, lambda x: f"{round(x)}%", d.set_flow, self.no_speed))

        def box(c):
            return ft.Container(c, padding=16, border_radius=18, bgcolor=p["pill"], border=ft.Border.all(1, p["track"]))
        self.resume_btn = ft.FilledButton("Продолжить печать", icon=I.PLAY_ARROW, visible=False,
                                          on_click=lambda _: self.app._bg(self.act(d.resume, "Продолжаем")))
        self.root = ft.Column([
            ft.Row([self.temps, self.ring]), self.pos, self.note, self.resume_btn,
            ft.Row([ft.Container(box(motion), width=320), ft.Container(box(filament), width=350)], wrap=True, spacing=12, run_spacing=12,
                   vertical_alignment=ft.CrossAxisAlignment.START),
            box(heat), box(ft.Column(extra, spacing=4))], spacing=12, width=684, height=620, scroll=ft.ScrollMode.AUTO)

    # ---------- почему нельзя ----------
    def no_move(self, axis="", mm=0.0):
        return self.wait() or manual.why_no_move(self.d.state, axis, mm, self.clear.value)

    def no_extrude(self):
        return self.wait() or manual.why_no_extrude(self.d.state, self.need())

    def no_wizard(self):
        m = manual.mode(self.d.state)
        return self.wait() or ("" if m in ("idle", "paused") and not self.d.state.homing else "сейчас нельзя: принтер занят")

    def no_ace(self):
        if manual.mode(self.d.state) != "idle":
            return "только на свободном принтере"
        return self.wait() or ("" if self.ace_slot.value else "выберите слот")

    def no_heat(self):
        return "" if manual.mode(self.d.state) != "none" else "принтер не отвечает"

    def no_off(self, label):
        return "во время печати нельзя" if manual.mode(self.d.state) in ("printing", "paused") else ""

    def no_speed(self):
        return "" if manual.mode(self.d.state) in ("printing", "paused") else "только во время печати"

    def wait(self):
        return "выполняю команду…" if self.busy or self.slot.filament.busy else ""

    def need(self) -> int:
        return self.slot.print_temp if self.material.value == "print" else manual.MATERIALS[self.material.value]

    # ---------- работа ----------
    def say(self, text):
        self.note.value, self.note.visible = text, bool(text)
        self.refresh()

    async def set_nozzle(self, t):
        await self.d.set_nozzle(manual.check_nozzle(self.d.state, t))

    async def act(self, action, ok=""):
        if self.busy:
            return
        self.busy, self.note.visible = True, False
        self.slot.heat_touch = time.time()
        self.refresh()
        try:
            await action()
            if ok:
                self.app.toast(ok)
        except Exception as ex:
            log.warning("Ручное управление: %s: %s", type(ex).__name__, ex)
            self.note.value, self.note.visible = f"Не получилось: {ex}", True
        finally:
            self.busy = False
            self.slot.heat_touch = time.time()
            self.refresh()

    async def wizard(self, what):
        """Запускаем отдельно от окна: можно закрыть его и уйти за катушкой."""
        self.app._bg(run_wizard(self.app, self.slot, what, self.need()))

    def refresh(self):
        if self.closed:
            return
        st, fil = self.d.state, self.slot.filament

        def tt(t, tg):
            return f"{round(t)}°" + (f" → {round(tg)}°" if tg else "")
        self.temps.value = f"Сопло {tt(st.nozzle, st.nozzle_target)}     Стол {tt(st.bed, st.bed_target)}"
        home = "Хоуминг пройден" if set("XYZ") <= set(st.homed) else "Хоуминг не сделан"
        self.pos.value = ("Идёт хоуминг…" if st.homing else home) + (
            "   ·   X {:.1f}   Y {:.1f}   Z {:.1f}".format(*st.pos) if st.pos and st.homed else "")
        self.ring.visible = self.busy or fil.busy
        for b, why in self.guards:
            b.disabled = bool(why())
            if b is self.home_btn:
                b.bgcolor, b.icon_color = (self.pal["pill"], self.pal["muted"]) if b.disabled else (T.GREEN, "#FFFFFF")
            elif isinstance(b, ft.IconButton):
                b.icon_color = T.alpha(T.GRAY, 0.4) if b.disabled else T.GREEN
        why = self.no_move() or ("" if st.homed else "Сначала нажмите домик: хоуминг")
        self.move_why.value = why[:1].upper() + why[1:]
        if self.d.can_extrude:
            why = "" if fil.busy else self.no_extrude()
            self.fil_why.value = why[:1].upper() + why[1:]
            self.fil_text.value, self.fil_text.visible, self.cancel_btn.visible = fil.text, bool(fil.text), fil.busy
        elif st.ace:
            why = self.no_ace()
            self.fil_why.value = why[:1].upper() + why[1:]
        self.resume_btn.visible = st.phase == "paused" and not fil.busy
        try:
            self.root.update()
        except Exception:
            pass

    async def loop(self):
        n = 0
        while not self.closed:
            if n % 3 == 0 and self.d.state.online:
                try:
                    await self.d.poll_manual()
                except Exception:
                    pass
            self.refresh()
            n += 1
            await asyncio.sleep(0.7)

    def open(self):
        def gone(_=None):
            self.closed = True
        dlg = self.app._dialog(f"Управление: {self.slot.entry.title}", self.root, [
            ft.TextButton("Закрыть", on_click=lambda _: self.app.close())])
        dlg.on_dismiss = gone
        self.refresh()
        self.app.page.show_dialog(dlg)
        self.app._bg(self.loop())


async def run_wizard(app, slot, what, temp):
    s, title = app.cfg.settings, slot.entry.title
    try:
        done = await slot.filament.run(what, temp)
        if not done:
            app.toast("Остановлено")
            return
        msg = ((f"{title}: пластик вытянут", "Выньте пруток и ставьте новую катушку. Сопло пока тёплое.") if what == "unload" else
               (f"{title}: пластик заправлен", "Уберите лишний пластик с сопла. " + (
                   "Можно продолжать печать." if slot.driver.state.phase == "paused" else "Готово.")))
        slot.heat_touch = time.time()
        slot.filament.text = msg[1]                  # итог виден и в открытой панели
        system_notify(*msg, sound=s.notify_sound, icon_path=str(assets_dir() / "icon.png"))
        app.toast(". ".join(msg))
    except Exception as ex:
        log.warning("Мастер %s: %s", what, ex)
        system_notify(f"{title}: не получилось", str(ex), sound=s.notify_sound, icon_path=str(assets_dir() / "icon.png"))
        app.toast(f"{title}: {ex}")
