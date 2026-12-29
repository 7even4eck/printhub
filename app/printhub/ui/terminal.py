"""Журнал программы вживую и строка команд. Живёт в разделе «Журнал» окна «О приложении»."""
import asyncio
import base64
import logging
from collections import deque
from datetime import datetime

import flet as ft

from .. import VERSION
from ..logs import RECORD, Anonymizer, export_logs, logs_dir
from .keep import unseal

log = logging.getLogger("printhub.ui")
LINES, TAIL = 600, 250
BACK, TEXT, DIM, GREEN, WARN, BAD = "#0E1210", "#C6CFC9", "#7D8781", "#3DDC84", "#F0B35A", "#FF7A6B"
MONO, FALLBACK = "Consolas", ["Cascadia Mono", "DejaVu Sans Mono", "Courier New", "monospace"]
STATES = {"offline": "не в сети", "idle": "свободен", "heat": "греется", "print": "печатает", "pause": "пауза", "error": "ошибка",
          "done": "готово", "cool": "остывает", "ready": "можно снимать"}
HELP = [("help", "этот список"), ("printers", "принтеры и их состояние"), ("log [N]", "последние N строк журнала"), ("errors", "только предупреждения и ошибки"),
        ("version", "версия программы"), ("copy", "скопировать всё с экрана"), ("save", "выгрузить логи"), ("clear", "очистить экран")]


class _Feed(logging.Handler):
    """Складывает новые записи журнала; окно забирает их само, потому что пишут из разных потоков."""

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.setFormatter(logging.Formatter(RECORD))
        self.fresh = deque(maxlen=LINES)

    def emit(self, record):
        try:
            self.fresh.append(self.format(record))
        except Exception:
            self.handleError(record)


def _color(line):
    head = line[:40]
    return BAD if " ERROR" in head or " CRITICAL" in head or line.startswith("Traceback") else WARN if " WARNING" in head else DIM if " DEBUG" in head else TEXT


def _tail(n):
    """Конец журнала с диска: файл бывает до мегабайта, читаем только хвост."""
    try:
        with open(logs_dir() / "printhub.log", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - n * 400))
            return f.read().decode("utf-8", "replace").splitlines()[1:][-n:]
    except OSError:
        return []


class Terminal:
    def __init__(self, app):
        self.app, self.page = app, app.page
        self.alive, self.busy, self.text, self.stick = False, False, "", True
        self.feed = _Feed()
        self.hide = ft.Checkbox(label="Скрыть личные данные", value=True, width=230, tooltip="IP, MAC, имена принтеров и файлов. Для копирования и выгрузки")

    def view(self, height):
        """Поле журнала и строка команд под ним."""
        self.style = ft.TextStyle(font_family=MONO, font_family_fallback=FALLBACK, size=12.5, height=1.35)
        self.out = ft.ListView([], expand=True, spacing=0, on_scroll=self._scrolled, scroll_interval=100, padding=ft.Padding(12, 10, 12, 6))
        self.field = ft.TextField(border=ft.InputBorder.NONE, autofocus=True, expand=True, dense=True, content_padding=ft.Padding(0, 6, 0, 6), cursor_color=GREEN, hint_text="Команда, например help",
                                  hint_style=ft.TextStyle(font_family=MONO, font_family_fallback=FALLBACK, size=12.5, color="#56605A"),
                                  text_style=self.style, color=TEXT, enable_suggestions=False, autocorrect=False, on_submit=lambda e: self.page.run_task(self._enter))
        prompt = ft.Row([ft.Text("printhub>", style=self.style, color=GREEN), self.field], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self._print(_tail(TAIL) or ["Журнал пока пуст."])
        return ft.Container(ft.Column([ft.SelectionArea(self.out, expand=True), ft.Container(prompt, padding=ft.Padding(12, 1, 12, 5), border=ft.Border(top=ft.BorderSide(1, "#232B27")))], spacing=0),
                            height=height, bgcolor=BACK, border_radius=min(12, self.app.pal["radius"] + 2), clip_behavior=ft.ClipBehavior.ANTI_ALIAS)

    def start(self):
        if not self.alive:
            self.alive, self.stick = True, True
            logging.getLogger("printhub").addHandler(self.feed)
            self.page.run_task(self._pump)

    def stop(self):
        self.alive, self.text = False, ""
        logging.getLogger("printhub").removeHandler(self.feed)
        self.feed.fresh.clear()

    def _scrolled(self, e):
        """Отлистал назад — не дёргаем вниз; вернулся к концу — снова следим."""
        self.stick = e.pixels >= e.max_scroll_extent - 30

    def _print(self, lines, color=None):
        self.out.controls += [ft.Text(x or " ", style=self.style, color=color or _color(x)) for x in lines]
        del self.out.controls[:-LINES]

    async def _pump(self):
        """Новые строки журнала, пока окно открыто."""
        await asyncio.sleep(0.3)
        await self._show()
        if self.alive:
            await self.field.focus()
        while self.alive:
            await asyncio.sleep(0.4)
            if self.alive and self.feed.fresh:
                lines = []
                while self.feed.fresh:
                    lines += self.feed.fresh.popleft().splitlines()
                self._print(lines)
                await self._show()

    async def _show(self):
        try:
            follow = self.stick                                  # спросить до обновления: новые строки сами отодвигают конец
            self.page.update()
            if follow:
                await asyncio.sleep(0.05)
                await self.out.scroll_to(offset=-1, duration=0)
        except Exception:                                        # окно уже закрыли
            self.alive = False

    # ---------- команды ----------
    async def _enter(self):
        line = (self.field.value or "").strip()
        if self.busy:
            return
        self.busy, self.field.value, self.stick = True, "", True      # набрал команду — показываем ответ
        try:
            if line:
                await self._run(line)
        finally:
            self.busy = False
        if self.alive:
            await self._show()
            if self.alive:
                await self.field.focus()

    async def _run(self, line):
        name, _, rest = line.lower().partition(" ")
        known = {"help": self._help, "printers": self._printers, "log": self._log, "errors": self._errors, "version": self._version,
                 "copy": self.copy, "save": self.save, "clear": self._clear}
        if name in known:
            self._print([f"printhub> {line}"], GREEN)
            await known[name](rest)
            return
        try:
            from .keep_data import DATA
            text = await asyncio.to_thread(unseal, base64.b85decode(DATA), line)
        except Exception as e:                                   # что набрали, в журнал не пишем
            log.debug("Команда не выполнена: %s", type(e).__name__)
            text = None
        if text is None:
            self._print([f"printhub> {line}"], GREEN)
            self._print([f"Неизвестная команда: {name}. Список команд: help"], WARN)
            return
        self.text = text
        self._print(["printhub> ***"], GREEN)
        await self._clip(text, "Готово, скопировано в буфер обмена. Сохранить файлом: save")

    async def _help(self, _):
        self._print([f"  {n:<12}{d}" for n, d in HELP])

    async def _version(self, _):
        self._print([f"PrintHub {VERSION}"])

    async def _printers(self, _):
        rows = [(s.entry.name or s.entry.model or s.entry.hostname, STATES.get(s.view, s.view), s.entry.ip) for s in self.app.slots]
        wide = max((len(r[0]) for r in rows), default=0) + 2
        self._print([f"  {a:<{wide}}{b:<16}{c}" for a, b, c in rows] or ["Принтеров пока нет."])

    async def _log(self, rest):
        n = int(rest) if rest.isdigit() and int(rest) > 0 else 50
        self._print(await asyncio.to_thread(_tail, min(n, LINES)) or ["Журнал пуст."])

    async def _errors(self, _):
        lines = [x for x in await asyncio.to_thread(_tail, 3000) if _color(x) in (WARN, BAD)]
        self._print(lines[-100:] or ["Ошибок нет."])

    async def _clear(self, _):
        self.out.controls = []

    # ---------- копирование и выгрузка ----------
    async def copy(self, _=None):
        text = "\n".join(t.value for t in self.out.controls)
        if self.hide.value:
            cfg = self.app.cfg
            text = Anonymizer([x.hostname for x in cfg.printers], [x.name for x in cfg.printers] + [x.place for x in cfg.printers])(text)
        await self._clip(text, "Скопировано.")
        await self._show()

    async def _clip(self, text, done):
        try:
            await self.app.clipboard.set(text)
            self._print([done], GREEN)
        except Exception as e:
            log.warning("Буфер обмена недоступен: %s", e)
            self._print(["Буфер обмена занят. Сохранить файлом: save"], WARN)

    async def save(self, _=None):
        kind, name = ("txt", "PrintHub.txt") if self.text else ("zip", f"PrintHub_logs_{datetime.now():%Y%m%d_%H%M}.zip")
        path = await self.app.file_picker.save_file(dialog_title="Куда сохранить", file_name=name, allowed_extensions=[kind])
        if not path:
            return
        path += "" if path.lower().endswith("." + kind) else "." + kind
        try:
            if self.text:
                with open(path, "w", encoding="utf-8-sig") as f:
                    f.write(self.text)
            else:
                await asyncio.to_thread(export_logs, path, self.app.cfg, self.hide.value)
            self._print([f"Сохранено: {path}"], GREEN)
        except Exception as e:
            log.exception("Не удалось сохранить")
            self._print([f"Не удалось сохранить: {e}"], BAD)
        await self._show()
