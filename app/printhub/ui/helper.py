"""Живой помощник в «О приложении»: смотрит на мышку, говорит, замечает, что открыли."""
import asyncio
import random
import time
from datetime import datetime

import flet as ft

from . import ember_words
from .helper_words import TALK
from .mascot import MOODS

QUIET = 28                 # столько секунд тишины, и скажет что-нибудь сам


class Helper:
    def __init__(self, app, width, back, lounge=False):
        self.app, self.page, p = app, app.page, app.pal
        self.pet = app._mascot(width, back, "work", lounge)
        self.words = ember_words.TALK if app.door.here else TALK[self.pet.who]
        self.turn, self.spoke, self.over_at, self.last = 0, time.time(), 0.0, ""
        # вся фраза стоит на месте сразу, непроизнесённая часть прозрачная: строки не прыгают
        self.said, self.rest = ft.TextSpan(""), ft.TextSpan("", style=ft.TextStyle(color="#00000000"))
        self.text = ft.Text(size=13, color=p["text"], spans=[self.said, self.rest])
        self.bubble = ft.Container(self.text, padding=ft.Padding(12, 9, 12, 9), bgcolor=p["pill"], width=width, visible=False,
                                   border_radius=ft.BorderRadius(top_left=12, top_right=12, bottom_left=2, bottom_right=12))
        self.face = ft.Container(self.pet.root, on_hover=self._over)
        if self.pet.lounge:                                    # полулежит на фоне: реплика над головой, поверх волос
            self.bubble.width = width * 0.82
            self.bubble.left, self.bubble.bottom = 0, self.pet.high * 0.9
            self.face.left, self.face.bottom = 0, 0
            self.root = ft.Stack([self.face, self.bubble], width=width, expand=True)
            self.eyes = width * 0.21, self.pet.high - width * 0.34
        else:
            self.root = ft.Column([self.bubble, self.face], spacing=8, tight=True)
            self.eyes = 92, 95

    def start(self, section):
        now = datetime.now().hour
        self.say("night" if now < 5 and section == "main" else "hello" if section == "main" else section)
        self.page.run_task(self._life)

    @property
    def alive(self):
        return self.app.guest is self.pet

    # ---------- речь ----------
    def say(self, key="", text=""):
        """key — о чём; text — готовая фраза. Новая реплика перебивает старую."""
        lines = [x for x in self.words.get(key, []) if x != self.last] or self.words.get(key, [])
        line = text or (random.choice(lines) if lines else "")
        if line:
            self.turn += 1
            self.last = line
            self.page.run_task(self._speak, line, self.turn)

    async def _speak(self, line, turn):
        self.spoke, self.bubble.visible = time.time(), True
        step = 1 if self.pet.animated else len(line)
        try:
            for i in range(step, len(line) + 1, step):
                if turn != self.turn or not self.alive:
                    return
                self.said.text, self.rest.text = line[:i], line[i:]
                self.pet.talking = self.pet.animated and line[i - 1].isalpha()
                self.root.update()
                await asyncio.sleep(0.035 if line[i - 1] not in ".!?…," else 0.16)
        except Exception:                                      # окно закрыли на полуслове
            return
        finally:
            if turn == self.turn:
                self.pet.talking, self.spoke = False, time.time()

    async def _life(self):
        while self.alive:
            await asyncio.sleep(1)
            if time.time() - self.spoke > QUIET and self.alive and not self.app.hidden:
                self.say("idle")

    # ---------- взгляд и прикосновения ----------
    def look(self, x, y):
        """Мышка от левого нижнего угла помощника, в точках."""
        x, y = x - self.eyes[0], y + self.eyes[1]
        self.pet.gaze = (max(-1.0, min(1.0, x / 340)), max(-1.0, min(1.0, y / 240)))

    def _over(self, e):
        inside = e.data is True or str(e.data).lower() == "true"
        if inside and time.time() - self.over_at > 12 and time.time() - self.spoke > 2:
            self.over_at = time.time()
            self.say("over")

    def poke(self):
        moods = list(MOODS)
        self.pet.mood = moods[(moods.index(self.pet.mood) + 1) % len(moods)]
        self.say(self.pet.mood)
