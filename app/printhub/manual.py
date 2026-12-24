# -*- coding: utf-8 -*-
"""Правила безопасности и мастера ручного управления. Без интерфейса, чтобы легко проверять.

Что можно делать, решает состояние принтера, а не его модель:
  свободен → всё; пауза → пластик и температура; печать → температура (сопло не выключить), обдув, скорость.
"""
import asyncio
import logging
import time

log = logging.getLogger("printhub.manual")
MATERIALS = {"PLA": 210, "PETG": 240, "ABS": 250, "ASA": 250, "TPU": 225}     # температура сопла для подачи
MIN_EXTRUDE = 185                 # холоднее пластик не толкаем ни при каких настройках
CHUNK = 25                        # длинную подачу делим на куски: так её можно остановить, и принтер не откажет
AUTO_OFF = 20 * 60                # забыли про нагрев → через 20 минут выключаем


def mode(st) -> str:
    """idle | paused | printing | none"""
    if not st.online:
        return "none"
    return {"idle": "idle", "finished": "idle", "paused": "paused", "printing": "printing", "prepare": "printing"}.get(st.phase, "none")


def why_no_move(st, axis="", mm=0.0, clear=True) -> str:
    """Пусто — двигать можно, иначе причина простыми словами."""
    m = mode(st)
    if m == "none":
        return "нет связи с принтером" if not st.online else "принтер сейчас занят"
    if m != "idle":
        return "во время печати и на паузе двигать нельзя: деталь испортится"
    if st.homing:
        return "идёт хоуминг"
    if not clear:
        return "подтвердите, что стол пустой"
    if axis:
        if st.homed and axis not in st.homed or not st.homed:
            return "сначала сделайте хоуминг"
        if axis == "Z" and mm < 0:
            if not st.pos:
                return "принтер не сообщил высоту"
            if st.pos[2] + mm < 0:
                return "сопло упрётся в стол"
    return ""


def why_no_extrude(st, need: int) -> str:
    m = mode(st)
    if m not in ("idle", "paused"):
        return "нет связи с принтером" if not st.online else "во время печати пластик не трогаем"
    if st.homing:
        return "идёт хоуминг"
    low = max(MIN_EXTRUDE, need - 10)
    if st.nozzle < low:
        return f"сопло холодное: {round(st.nozzle)}°, нужно {low}°"
    return ""


def check_nozzle(st, t: int) -> int:
    """Проверенная температура сопла или понятная ошибка."""
    if not 0 <= t <= st.max_nozzle:
        raise ValueError(f"сопло этого принтера греется до {st.max_nozzle}°")
    if mode(st) == "printing" and t < 170:
        raise ValueError("во время печати сопло выключать нельзя")
    return t


class Filament:
    """Мастера «вытянуть» и «заправить». Один на принтер; cancel() останавливает между кусками."""

    def __init__(self, driver):
        self.d = driver
        self.text = ""                 # что происходит сейчас
        self.busy = False
        self._cancel = False

    def cancel(self):
        self._cancel = True

    async def _heat(self, temp: int):
        st = self.d.state
        await self.d.set_nozzle(check_nozzle(st, temp))
        end = time.time() + 420
        while st.nozzle < temp - 5:
            self._check()
            if time.time() > end:
                raise TimeoutError("сопло не нагрелось за 7 минут, проверьте принтер")
            self.text = f"Грею сопло: {round(st.nozzle)}° из {temp}°"
            await asyncio.sleep(0.5)

    def _check(self):
        if self._cancel:
            raise asyncio.CancelledError
        if mode(self.d.state) not in ("idle", "paused"):
            raise RuntimeError("принтер занят или пропала связь")

    async def push(self, mm: float, speed: float, need: int):
        left, sign = abs(mm), 1 if mm > 0 else -1
        while left > 0.01:
            self._check()
            bad = why_no_extrude(self.d.state, need)
            if bad:
                raise RuntimeError(bad)
            part = min(CHUNK, left)
            await self.d.extrude(sign * part, speed)
            left -= part

    async def run(self, what: str, temp: int):
        """what: unload | load. Возвращает True, если дошли до конца."""
        if self.busy:
            raise RuntimeError("уже выполняется")
        self.busy, self._cancel = True, False
        try:
            await self._heat(temp)
            if what == "unload":
                self.text = "Вытягиваю пластик…"
                await self.push(10, 5, temp)         # сначала чуть выдавить, чтобы кончик не застрял
                await self.push(-20, 30, temp)
                await self.push(-60, 15, temp)
            else:
                self.text = "Подаю пластик…"
                await self.push(75, 5, temp)
            return True
        except asyncio.CancelledError:
            if not self._cancel:                     # закрывается само приложение
                raise
            log.info("Мастер остановлен человеком")
            return False
        finally:
            self.busy, self.text = False, ""
