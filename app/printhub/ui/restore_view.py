"""Окно «Размотка», модель из G-code: файл → модель → сохранить. Или сразу несколько файлов в одну папку. Помощник ведёт по шагам и подсказывает."""
import asyncio
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import flet as ft
import flet.canvas as cv

from .. import archive, previews, restore
from ..looks import mix
from ..paths import real
from . import theme as T
from .helper import Helper

log = logging.getLogger("printhub.ui")
FORMATS = {"step": ("STEP", "Для CAD: можно править размеры, грани и отверстия"),
           "stl": ("STL", "Просто форма. Откроется в любом слайсере"),
           "3mf": ("3MF", "То же для слайсера, но файл легче и с размерами")}
STAGES = {"read": ("Читаю файл", 0.0, 0.3), "shape": ("Ищу наружные стенки", 0.3, 0.45), "solid": ("Собираю деталь", 0.75, 0.25)}
HEAVY = 6000               # граней в STEP: больше — CAD будет думать долго
ROWS = 200
TONES = 24                 # оттенков на картинке детали


class RestoreView:
    def __init__(self, app):
        self.app, self.page, self.p = app, app.page, app.pal
        self.proc, self.tmp, self.job, self.seen = None, None, 0, -1
        self.printer, self.what, self.shown, self.open_ = "", "", [], True
        self.many, self.marked, self.kind = False, {}, "step"        # отмечаем несколько файлов: {путь: имя}

    # ---------- окно ----------
    def open(self):
        p, (w, h) = self.p, self.app.win
        self.width, self.height = min(900, w - 90), max(300, min(640, h - 170))
        self.body = ft.Column(spacing=12, expand=True)
        inside = ft.Container(self.body, expand=True)
        self.helper, self.app.guest, self.steps = None, None, ft.Column(spacing=4, tight=True)
        content = ft.Row([inside], width=self.width, height=self.height)
        if w >= 820 and self.height >= 420 and self.app._mascot(10, p["pill"]):
            self.helper = Helper(self.app, 200, p["glass_solid"])
            self.app.guest = self.helper.pet
            self.helper.face.on_click = lambda e: self.helper.poke()
            side = ft.Column([self.steps, ft.Container(expand=True), self.helper.root], width=210, height=self.height)
            content = ft.Row([side, ft.Container(width=1, bgcolor=p["edge"], height=self.height), inside], width=self.width, height=self.height, spacing=20,
                             vertical_alignment=ft.CrossAxisAlignment.START)
        dlg = self.app._dialog(restore.NAME, content, [])
        dlg.title = ft.Row([dlg.title, ft.Container(self.t(f"{restore.VERSION} · модель из G-code", 14), expand=True, padding=ft.Padding(0, 6, 0, 0)), ft.IconButton(ft.Icons.CLOSE_ROUNDED, icon_color=p["muted"], tooltip="Закрыть", on_click=lambda e: self.app.close())], width=self.width)
        if self.helper:
            dlg.content = ft.GestureDetector(content, hover_interval=60, on_hover=lambda e: self.helper.look(e.local_position.x - 92, e.local_position.y - (self.height - 95)))
        dlg.on_dismiss = lambda e: self.shut()
        self.pick()
        self.page.show_dialog(dlg)
        if self.helper:
            self.helper.start("conv" if self.files else "conv_none")
        self.page.run_task(self._watch)

    def shut(self):
        """Окно закрыли: незаконченную работу бросаем, временное убираем."""
        self.open_ = False
        self.stop()
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
            self.tmp = None

    def stop(self):
        self.job += 1
        if self.proc and self.proc.poll() is None:
            self.proc.kill()

    def say(self, key, mood=None):
        if self.helper:
            if mood:
                self.helper.pet.mood = mood
            self.helper.say(key)

    def update(self):
        if self.open_:
            try:
                self.page.update()
            except Exception:
                pass

    def at(self, n):
        """Где мы: пройденные шаги с галочкой, текущий выделен."""
        p = self.p
        self.steps.controls = [ft.Container(ft.Row([
            ft.Icon(ft.Icons.CHECK_ROUNDED if i < n else icon, size=20, color="#FFFFFF" if i == n else p["ok"] if i < n else p["muted"]),
            ft.Text(name, size=14, color="#FFFFFF" if i == n else p["text"] if i < n else p["muted"], font_family=p["font_b"] if i == n else p["font"])], spacing=10),
            padding=ft.Padding(12, 10, 12, 10), border_radius=min(10, p["radius"]), bgcolor=T.GREEN if i == n else None)
            for i, (name, icon) in enumerate((("Выбрать файл", ft.Icons.DESCRIPTION_OUTLINED), ("Собрать модель", ft.Icons.LAYERS_OUTLINED), ("Сохранить", ft.Icons.SAVE_ALT)))]

    def t(self, text, size=14, soft=True, **k):
        return ft.Text(text, size=size, color=self.p["muted"] if soft else self.p["text"], **k)

    def h(self, text):
        return ft.Text(text, size=18, font_family=self.p["font_b"], color=self.p["text"])

    # ---------- шаг 1: файл ----------
    def pick(self):
        self.stop()
        p, a = self.p, self.app.archive
        try:
            self.files, trouble = a.files(), ""
        except OSError as e:
            self.files, trouble = [], str(e)
        self.seen = a.changed
        self.at(0)
        self.list = ft.ListView(spacing=4, expand=True)
        self.status = self.t("", 13)
        self.go = ft.Row(spacing=8, visible=self.many)
        find = ft.TextField(hint_text="Найти файл", value=self.what, prefix_icon=ft.Icons.SEARCH, dense=True, expand=True, on_change=lambda e: self._filter(what=e.control.value), visible=len(self.files) > 5)
        folder = ft.IconButton(ft.Icons.FOLDER_OPEN, tooltip="Открыть папку с файлами", icon_color=p["text"], visible=os.name == "nt", on_click=lambda e: self._folder())
        names = sorted({f["printer"] for f in self.files if f["printer"]}, key=str.lower)
        if self.printer not in names:
            self.printer = ""
        self.chips = ft.Row(wrap=True, spacing=6, run_spacing=6, visible=len(names) > 1)
        self.names = names
        self.body.controls = [ft.Row([self.h("Выберите файл"), ft.Container(expand=True), folder,
                                      ft.OutlinedButton("Отметить несколько", icon=ft.Icons.CHECKLIST_ROUNDED, on_click=lambda e: self._many(True), visible=len(self.files) > 1 and not self.many),
                                      ft.OutlinedButton("Файл с компьютера", icon=ft.Icons.FILE_OPEN_OUTLINED, on_click=lambda e: self.app._bg(self._other()))], spacing=8),
                              ft.Row([find], visible=find.visible), self.chips, self.list, self.go, self.status]
        self._chips()
        self._bar()
        self._rows()
        if trouble:
            self.status.value = trouble

    def _chips(self):
        p = self.p
        self.chips.controls = [ft.Container(ft.Text(n or "Все", size=13, color="#FFFFFF" if n == self.printer else p["text"]), padding=ft.Padding(12, 6, 12, 6), border_radius=min(14, p["radius"] + 2),
                                            bgcolor=T.GREEN if n == self.printer else p["pill"], ink=True, on_click=lambda e, n=n: self._filter(printer=n)) for n in ("", *self.names)]

    def _many(self, on):
        self.many, self.marked = on, {}
        self.pick()
        if on:
            self.say("conv_many")
        self.update()

    def _bar(self):
        """Низ списка, когда отмечаем несколько."""
        n = len(self.marked)
        rest = [f for f in self.shown if str(f["path"]) not in self.marked]
        self.go.visible = self.many
        self.go.controls = [ft.FilledButton(f"Размотать: {n}" if n else "Отметьте файлы", icon=ft.Icons.PLAY_ARROW_ROUNDED, disabled=not n, on_click=lambda e: self.batch(list(self.marked))),
                            ft.TextButton("Отметить все" if rest else "Снять отметки", on_click=lambda e: self._mark_all(rest)), ft.TextButton("Отмена", on_click=lambda e: self._many(False))]

    def _mark(self, f):
        k = str(f["path"])
        self.marked.pop(k) if k in self.marked else self.marked.update({k: f["name"]})
        self._tick(f)
        self._bar()
        self.update()

    def _mark_all(self, rest):
        self.marked = {**self.marked, **{str(f["path"]): f["name"] for f in rest}} if rest else {}
        for f in self.shown:
            self._tick(f)
        self._bar()
        self.update()

    def _tick(self, f):
        on = str(f["path"]) in self.marked
        f["mark"].icon = (ft.Icons.CHECK_BOX_ROUNDED if on else ft.Icons.CHECK_BOX_OUTLINE_BLANK_ROUNDED) if self.many else ft.Icons.CHEVRON_RIGHT_ROUNDED
        f["mark"].color = T.GREEN if on else self.p["muted"]

    def _filter(self, what=None, printer=None):
        self.what = self.what if what is None else what
        self.printer = self.printer if printer is None else printer
        self._chips()
        self._rows()
        self._bar()
        self.update()

    def _rows(self):
        p = self.p
        found = [f for f in self.files if (not self.printer or f["printer"] == self.printer) and self.what.strip().lower() in f["name"].lower()]
        self.shown = found[:ROWS]
        rows = []
        for f in self.shown:
            f["box"] = ft.Container(ft.Icon(ft.Icons.VIEW_IN_AR_OUTLINED, size=22, color=p["muted"]), width=44, height=44, alignment=ft.Alignment.CENTER)
            f["mark"] = ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED)
            self._tick(f)
            when = time.strftime("%d.%m.%Y", time.localtime(f["time"]))
            rows.append(ft.Container(ft.Row([f["box"], ft.Column([
                ft.Text(f["name"], size=14, color=p["text"], weight=ft.FontWeight.W_600, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS),
                self.t(" · ".join(x for x in (f["printer"], f"{f['size'] / 1e6:.1f} МБ", when) if x), 12)], spacing=0, tight=True, expand=True),
                f["mark"]], spacing=10), padding=ft.Padding(8, 4, 8, 4), border_radius=min(10, p["radius"]), bgcolor=p["pill"], ink=True,
                on_click=lambda e, f=f: self._mark(f) if self.many else self.begin(f["path"])))
        if not rows:
            rows = [self.t("Ничего не нашлось." if self.files else "Здесь появятся файлы с ваших принтеров. PrintHub копирует их сам, когда принтер свободен. "
                           "А пока можно взять любой G-code с компьютера.", 14)]
        self.list.controls = rows
        self._state()
        self.page.run_task(self._pictures, list(self.shown))

    def _state(self):
        now = self.app.archive.now
        total = sum(f["size"] for f in self.files)
        size = f"{total / 1e9:.1f} ГБ" if total > 1e9 else f"{total / 1e6:.0f} МБ"
        text = f"Копирую с «{now[0]}»: {now[1]}, {round(now[2] * 100)}%" if now else f"Файлов: {len(self.files)}, {size}." if self.files else ""
        if not now and not self.app.cfg.settings.keep_files:
            text += " Копирование с принтеров выключено в настройках."
        new, self.status.value = text != self.status.value, text
        return new

    async def _watch(self):
        """Пока открыт выбор файла: видно, что копируется, и новые файлы появляются сами."""
        while self.open_:
            await asyncio.sleep(1)
            if self.list not in self.body.controls:
                continue
            if self.app.archive.changed != self.seen and not self.what and not self.many:
                first = not self.files
                self.pick()
                self.update()
                if first and self.files:
                    self.say("conv")
            elif self._state():
                self.update()

    async def _pictures(self, rows):
        for f in rows[:60]:
            if not self.open_ or rows != self.shown:
                return
            if "pic" not in f:
                f["pic"] = previews.load("архив", str(f["path"]), f["size"]) or await asyncio.to_thread(previews.from_file, f["path"])
                if f["pic"]:
                    previews.save("архив", str(f["path"]), f["size"], f["pic"])
            if f["pic"]:
                f["box"].content = ft.Image(src=f["pic"], width=42, height=42, fit=ft.BoxFit.CONTAIN)
                try:
                    f["box"].update()
                except Exception:
                    pass

    def _folder(self, where=None):
        try:
            os.startfile(where or real(archive.root()))
        except OSError as e:
            self.app.toast(f"Папка не открылась: {e}")

    async def _other(self):
        files = await self.app.file_picker.pick_files(dialog_title="Выберите G-code, можно несколько", allowed_extensions=["gcode", "3mf", "gco", "g"], allow_multiple=True)
        paths = [f.path for f in files or [] if f.path]
        if len(paths) > 1:
            self.batch(paths)
        elif paths:
            self.begin(Path(paths[0]))

    # ---------- шаг 2: работа ----------
    def begin(self, path):
        self.stop()
        self.path, self.stem = Path(path), stem(path)
        self.bar, self.step = ft.ProgressBar(value=0, color=T.GREEN, bgcolor=self.p["pill"], bar_height=8, border_radius=4), self.t("Начинаю", 14)
        self.body.controls = [self.h("Собираю модель"), ft.Text(self.path.name, size=14, color=self.p["text"], font_family=self.p["font_b"]), self.bar, self.step,
                              self.t("G-code хранит только путь сопла. Я беру наружные стенки каждого слоя и складываю из них деталь: заполнение и поддержки в неё не попадут.", 13),
                              ft.Row([ft.TextButton("Отмена", on_click=lambda e: self.back())])]
        self.at(1)
        self.say("conv_work", "work")
        self.update()
        self.page.run_task(self._work, self.job)

    def back(self):
        self.pick()
        self.update()

    async def _work(self, job):
        def show(k, words):
            if k - self.bar.value > 0.01 or self.step.value != words:
                self.bar.value, self.step.value = k, words
                self.update()
        last = await self._convert(self.path, self.stem, job, show)
        if job != self.job:
            return
        if last.get("done"):
            self.result(last)
        else:
            self.fail(last["error"])
        self.update()

    async def _convert(self, path, name, job, show):
        """Один файл. Возвращает итог: done или error. Готовые модели лежат в self.tmp."""
        loop = asyncio.get_running_loop()
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
        out = self.tmp = tempfile.mkdtemp(prefix="printhub_")
        last = {}

        def tell(m):
            if job == self.job and "stage" in m:
                words, a, share = STAGES[m["stage"]]
                show(a + share * m["k"], words)

        def work():
            """Отдельный процесс: окно не тормозит, а отмена срабатывает сразу."""
            exe = Path(sys.executable)
            if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
                exe = exe.with_name("python.exe")
            proc = subprocess.Popen([str(exe), "-m", "printhub.restore", str(path), out, name], cwd=Path(__file__).resolve().parents[2], stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env={**os.environ, "PYTHONUTF8": "1"})
            self.proc = proc
            if job != self.job:
                proc.kill()
            for line in proc.stdout:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                last.clear()
                last.update(m)
                loop.call_soon_threadsafe(tell, m)
            proc.wait()
        try:
            await asyncio.to_thread(work)
        except Exception as e:
            log.exception("Конвертер не запустился")
            last = {"error": f"Конвертер не запустился: {e}"}
        if last.get("done"):
            log.info("Размотка %s: %s", restore.VERSION, {k: v for k, v in last.items() if k not in ("pic", "box")})
        elif job == self.job:
            if last.get("trace"):
                log.warning("Размотка %s: %s", restore.VERSION, last["trace"])
            last = {"error": last.get("error") or "Не хватило памяти или файл повреждён."}
        return last

    # ---------- несколько файлов ----------
    def batch(self, paths):
        """Что будет сделано: файлы, формат. Папку спросим по кнопке."""
        self.stop()
        p = self.p
        self.kind = "step"
        self.queue = [{"path": Path(x), "stem": stem(x)} for x in paths]
        self.at(1)
        self.say("conv_many")
        self.tiles = ft.Row(spacing=8, vertical_alignment=ft.CrossAxisAlignment.START)
        self._formats()
        self.list = None
        lines = ft.ListView(spacing=4, expand=True)
        for q in self.queue:
            q["icon"], q["text"] = ft.Icon(ft.Icons.DESCRIPTION_OUTLINED, size=20, color=p["muted"]), self.t("В очереди", 12)
            lines.controls.append(ft.Container(ft.Row([q["icon"], ft.Column([ft.Text(q["path"].name, size=14, color=p["text"], no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS), q["text"]], spacing=0, tight=True, expand=True)], spacing=10),
                                               padding=ft.Padding(10, 5, 10, 5), border_radius=min(10, p["radius"]), bgcolor=p["pill"]))
        self.bar = ft.ProgressBar(value=0, color=T.GREEN, bgcolor=p["pill"], bar_height=8, border_radius=4, visible=False)
        self.saved = self.t("Модели лягут в одну папку под именами файлов. То, что там уже лежит, не перезапишу.", 13)
        self.buttons = ft.Row([ft.FilledButton("Выбрать папку и начать", icon=ft.Icons.FOLDER_OPEN, on_click=lambda e: self.app._bg(self._start())), ft.TextButton("Назад", on_click=lambda e: self.back())])
        self.title = self.h(f"Несколько файлов: {len(self.queue)}")
        self.body.controls = [self.title, self.tiles, lines, self.bar, self.saved, self.buttons]
        self.update()

    async def _start(self):
        job = self.job
        folder = await self.app.file_picker.get_directory_path(dialog_title="Куда складывать модели")
        if folder and job == self.job:
            await self.run_all(Path(folder))

    async def run_all(self, folder):
        self.stop()
        job, p, good, t0 = self.job, self.p, 0, time.time()
        self.tiles.disabled, self.tiles.opacity, self.bar.visible = True, 0.5, True
        self.buttons.controls = [ft.TextButton("Остановить", on_click=lambda e: self._halt())]
        self.saved.value = f"Папка: {folder}"
        self.say("conv_work", "work")
        kind = self.kind
        for i, q in enumerate(self.queue):
            q["icon"].icon, q["icon"].color = ft.Icons.AUTORENEW_ROUNDED, T.GREEN

            def show(k, words, i=i, q=q):
                k = (i + k) / len(self.queue)
                if k - self.bar.value > 0.005 or q["text"].value != words:
                    self.bar.value, q["text"].value = k, words
                    self.update()
            last = await self._convert(q["path"], q["stem"], job, show)
            if job != self.job:
                return
            why = last.get("error")
            if not why:
                target = free(folder / f"{q['stem']}.{kind}")
                try:
                    await asyncio.to_thread(shutil.copyfile, Path(self.tmp) / f"model.{kind}", target)
                except OSError as e:
                    log.warning("Модель не сохранена: %s", e)
                    why = "Не получилось сохранить: в эту папку нельзя записать или кончилось место."
            if job != self.job:
                return
            good += not why
            q["icon"].icon, q["icon"].color = (ft.Icons.ERROR_OUTLINE_ROUNDED, p["bad"]) if why else (ft.Icons.CHECK_CIRCLE_ROUNDED, p["ok"])
            q["text"].value = why or f"{target.name} · {' × '.join(f'{x:g}' for x in last['size'])} мм"
            self.bar.value = (i + 1) / len(self.queue)
            self.update()
        self.at(3 if good == len(self.queue) else 2)
        self.title.value = f"Готово: {good} из {len(self.queue)}"
        self.saved.value = f"Папка: {folder}. Время: {max(1, round(time.time() - t0))} с"
        self._ended(folder)
        self.say("conv_save" if good else "conv_fail", "happy" if good else "oops")
        self.update()

    def _halt(self):
        """Остановили на полпути: что готово, то сохранено."""
        self.stop()
        for q in self.queue:
            if q["icon"].icon in (ft.Icons.AUTORENEW_ROUNDED, ft.Icons.DESCRIPTION_OUTLINED):
                q["icon"].icon, q["icon"].color, q["text"].value = ft.Icons.REMOVE_CIRCLE_OUTLINE_ROUNDED, self.p["muted"], "Не дошла очередь"
        self.title.value = "Остановлено"
        self._ended(None)
        self.update()

    def _ended(self, folder):
        self.many, self.marked = False, {}
        self.buttons.controls = [ft.FilledButton("Другие файлы", icon=ft.Icons.ARROW_BACK_ROUNDED, on_click=lambda e: self.back())]
        if folder and os.name == "nt":
            self.buttons.controls.append(ft.OutlinedButton("Открыть папку", icon=ft.Icons.FOLDER_OPEN, on_click=lambda e: self._folder(folder)))

    def fail(self, why):
        self.say("conv_fail", "oops")
        self.body.controls = [self.h("Не получилось"), ft.Text(self.path.name, size=14, color=self.p["text"], font_family=self.p["font_b"]), self.t(why, 14, soft=False),
                              ft.Row([ft.FilledButton("Выбрать другой файл", icon=ft.Icons.ARROW_BACK_ROUNDED, on_click=lambda e: self.back())])]

    # ---------- шаг 3: сохранить ----------
    def result(self, r):
        p, heavy = self.p, r["faces"] > HEAVY
        self.kind = "stl" if heavy else "step"
        self.at(2)
        self.say("conv_heavy" if heavy else "conv_done", "happy")
        self.tiles = ft.Row(spacing=8, vertical_alignment=ft.CrossAxisAlignment.START)
        self.saved = self.t("", 13, soft=False, visible=False, selectable=True)
        self._formats()
        x, y, z = r["size"]
        facts = [("Размер", f"{x:g} × {y:g} × {z:g} мм"), ("Объём", f"{r['volume']:g} см³"), ("Слоёв", str(r["layers"]))]
        if r["bodies"] > 1:
            facts.append(("Деталей", str(r["bodies"])))
        wide = self.width - (251 if self.helper else 0)
        art = max(140, min(230, self.height - 370))
        note = ("Форма плавная, граней в STEP много: CAD будет открывать его долго. Для печати и просмотра лучше STL." if heavy else
                "Плавно собрать наклоны не вышло, поэтому они лесенкой по слоям. Размеры при этом точные." if not r.get("smooth", True) else
                "Размеры взяты из G-code: ширина и отверстия как есть, высота кратна слою. Фаски и скругления сглажены по слоям, лесенки не будет.")
        self.body.controls = [ft.Row([self.h("Готово, сохраняем"), ft.Container(expand=True), ft.TextButton("Другой файл", icon=ft.Icons.ARROW_BACK_ROUNDED, on_click=lambda e: self.back())]),
                              ft.Row([ft.Container(picture(r, p, wide * 0.55, art), bgcolor=p["pill"], border_radius=min(12, p["radius"]), width=wide * 0.55, height=art),
                                      ft.Column([ft.Text(self.stem, size=15, font_family=p["font_b"], color=p["text"], max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                                                 *[ft.Row([self.t(a, 13), ft.Text(b, size=13, color=p["text"], weight=ft.FontWeight.W_600)], spacing=8, wrap=True) for a, b in facts]], spacing=6, expand=True)],
                                     spacing=14, vertical_alignment=ft.CrossAxisAlignment.START),
                              self.tiles, self.t(note, 13), ft.Row([ft.FilledButton("Сохранить как…", icon=ft.Icons.SAVE_ALT, on_click=lambda e: self.app._bg(self.save()))]), self.saved]

    def _formats(self):
        p = self.p

        def choose(k):
            self.kind = k
            self._formats()
            self.update()
        self.tiles.controls = [ft.Container(ft.Column([ft.Text(name, size=16, font_family=p["font_b"], color=p["text"]), self.t(text, 12)], spacing=2, tight=True), padding=12, expand=True, height=92, ink=True,
                                            bgcolor=p["pill"], border_radius=min(12, p["radius"]), border=ft.Border.all(2, T.GREEN if k == self.kind else "#00000000"), on_click=lambda e, k=k: choose(k))
                               for k, (name, text) in FORMATS.items()]

    async def save(self):
        kind, job = self.kind, self.job
        path = await self.app.file_picker.save_file(dialog_title="Куда сохранить модель", file_name=f"{self.stem}.{kind}", allowed_extensions=[kind])
        if not path or job != self.job or not self.tmp:
            return
        target = Path(path)
        if target.suffix.lower() != f".{kind}":
            target = target.with_name(target.name + f".{kind}")
        try:
            await asyncio.to_thread(shutil.copyfile, Path(self.tmp) / f"model.{kind}", target)
            self.say("conv_save", "happy")
            self.saved.value, self.saved.visible = f"Сохранено: {target}", True
        except OSError as e:
            log.warning("Модель не сохранена: %s", e)
            self.say("conv_fail", "oops")
            self.saved.value, self.saved.visible = "Не получилось сохранить. Файл открыт в другой программе или в эту папку нельзя записать.", True
        self.update()


def stem(path):
    """Имя модели: имя файла без .gcode, .3mf и .gcode.3mf."""
    name = re.sub(r"\.(gcode|gco|g|3mf)$", "", Path(path).name, flags=re.I)
    return re.sub(r"\.gcode$", "", name, flags=re.I)


def free(path):
    """Свободное имя: модель.step, модель (2).step…"""
    n, out = 1, path
    while out.exists():
        n += 1
        out = path.with_name(f"{path.stem} ({n}){path.suffix}")
    return out


def picture(r, p, w, h):
    """Деталь в объёме: этажи снизу вверх, стенки светлее и темнее в зависимости от поворота."""
    body = p["line"]
    turn, tilt = math.radians(32), math.radians(28)
    ct, st, up, flat = math.cos(turn), math.sin(turn), math.cos(tilt), math.sin(tilt)
    x0, y0, x1, y1 = r["box"]
    cx, cy, top = (x0 + x1) / 2, (y0 + y1) / 2, r["size"][2]

    def at(x, y, z):
        a, b = (x - cx) * ct - (y - cy) * st, (x - cx) * st + (y - cy) * ct
        return a, -b * flat - z * up
    corners = [at(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (0, top)]
    lo_x, hi_x = min(c[0] for c in corners), max(c[0] for c in corners)
    lo_y, hi_y = min(c[1] for c in corners), max(c[1] for c in corners)
    k = min((w - 24) / max(hi_x - lo_x, 1e-6), (h - 24) / max(hi_y - lo_y, 1e-6))
    ox, oy = w / 2 - k * (lo_x + hi_x) / 2, h / 2 - k * (lo_y + hi_y) / 2

    def pt(x, y, z):
        a, b = at(x, y, z)
        return ox + a * k, oy + b * k

    def fill(c):
        return ft.Paint(color=c, style=ft.PaintingStyle.FILL)
    lap = 0.4 / k / up                                                # чуть внахлёст, чтобы между этажами не просвечивало
    shapes, shades = [], [mix(body, "#000000", 0.62 * (1 - i / (TONES - 1)) + 0.06) for i in range(TONES)]
    for z0, z1, rings, rim in r["pic"]:
        walls = []
        for ring, over in rings:
            over = over or ring
            for a, b, c, d in zip(ring, ring[1:] + ring[:1], over, over[1:] + over[:1]):
                nx, ny = b[1] - a[1], a[0] - b[0]                     # наружу
                ln = math.hypot(nx, ny)
                if not ln or (nx * st + ny * ct) >= 0:                # отвёрнута от нас
                    continue
                side = (nx * ct - ny * st) / ln
                lean = -((c[0] + d[0] - a[0] - b[0]) * nx + (c[1] + d[1] - a[1] - b[1]) * ny) / (2 * ln)      # насколько стенка завалена к середине
                lean /= math.hypot(lean, z1 - z0) or 1
                light = (side + 1) / 2 * math.sqrt(max(0.0, 1 - lean * lean)) + max(-0.3, lean)
                walls.append((-((a[0] + b[0]) * st + (a[1] + b[1]) * ct), max(0, min(TONES - 1, int(light * TONES))), a, b, c, d))
        walls.sort(key=lambda s: s[0])
        els, shade = [], None
        for _, c, a, b, a1, b1 in walls:
            if c != shade and els:
                shapes.append(cv.Path(els, paint=fill(shades[shade])))
                els = []
            shade = c
            q = pt(*a, z0 - lap), pt(*b, z0 - lap), pt(*b1, z1), pt(*a1, z1)
            els += [cv.Path.MoveTo(*q[0]), *(cv.Path.LineTo(*c_) for c_ in q[1:]), cv.Path.Close()]
        if els:
            shapes.append(cv.Path(els, paint=fill(shades[shade])))
        els = []
        for ring, over in rings:
            q = [pt(x, y, z1) for x, y in over or ring]
            els += [cv.Path.MoveTo(*q[0]), *(cv.Path.LineTo(*c_) for c_ in q[1:]), cv.Path.Close()]
        shapes.append(cv.Path(els, paint=fill(body)))
        if rim and len(r["pic"]) < 70:
            shapes.append(cv.Path(els, paint=ft.Paint(color=mix(body, "#FFFFFF", 0.35), style=ft.PaintingStyle.STROKE, stroke_width=1)))
    return cv.Canvas(shapes, width=w, height=h)
