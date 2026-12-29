"""Консоль: журнал программы вживую и несколько простых команд. Открывается 11 нажатиями на логотип в «О приложении»."""
import asyncio
import base64
import logging
import time
from collections import deque

import flet as ft

from .. import VERSION
from ..logs import RECORD, logs_dir
from .keep import unseal

log = logging.getLogger("printhub.ui")
TAPS, LINES, TAIL = 11, 600, 250
BACK, TEXT, DIM, GREEN, WARN, BAD = "#0E1210", "#C6CFC9", "#7D8781", "#3DDC84", "#F0B35A", "#FF7A6B"
MONO, FALLBACK = "Consolas", ["Cascadia Mono", "DejaVu Sans Mono", "Courier New", "monospace"]
STATES = {"offline": "не в сети", "idle": "свободен", "heat": "греется", "print": "печатает", "pause": "пауза", "error": "ошибка",
          "done": "готово", "cool": "остывает", "ready": "можно снимать"}
HELP = [("help", "этот список"), ("printers", "принтеры и их состояние"), ("log [N]", "последние N строк журнала"), ("errors", "только предупреждения и ошибки"),
        ("version", "версия программы"), ("copy", "скопировать всё с экрана"), ("save", "сохранить в файл"), ("clear", "очистить экран"), ("exit", "закрыть")]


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
        self.taps, self.last = 0, 0.0
        self.alive = False

    def tap(self, _=None):
        """Нажатия считаются подряд: замешкался на три секунды — сначала."""
        now = time.time()
        self.taps = self.taps + 1 if now - self.last < 3 else 1
        self.last = now
        if self.taps >= TAPS:
            self.taps = 0
            self.open()

    # ---------- окно ----------
    def open(self):
        app = self.app
        self.alive, self.busy, self.text, self.stick = True, False, "", True
        w, h = app.win
        self.style = ft.TextStyle(font_family=MONO, font_family_fallback=FALLBACK, size=13, height=1.35)
        self.out = ft.ListView([], expand=True, spacing=0, on_scroll=self._scrolled, scroll_interval=100, padding=ft.Padding(14, 12, 14, 6))
        self.field = ft.TextField(border=ft.InputBorder.NONE, autofocus=True, expand=True, dense=True, content_padding=ft.Padding(0, 6, 0, 6), cursor_color=GREEN,
                                  text_style=self.style, color=TEXT, enable_suggestions=False, autocorrect=False, on_submit=lambda e: self.page.run_task(self._enter))
        prompt = ft.Row([ft.Text("printhub>", style=self.style, color=GREEN), self.field], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        close = ft.IconButton(ft.Icons.CLOSE, icon_size=18, icon_color=DIM, tooltip="Закрыть", on_click=lambda e: app.close())
        bar = ft.Container(ft.Row([ft.Icon(ft.Icons.TERMINAL, size=17, color=DIM), ft.Text("Консоль", size=14, color=TEXT, expand=True), close], spacing=8),
                           bgcolor="#171D1A", padding=ft.Padding(14, 0, 4, 0), height=38)
        body = ft.Container(ft.Column([bar, ft.SelectionArea(self.out, expand=True), ft.Container(prompt, bgcolor=BACK, padding=ft.Padding(14, 2, 14, 8))], spacing=0),
                            width=min(980, w - 90), height=min(640, h - 110), bgcolor=BACK, border_radius=10, clip_behavior=ft.ClipBehavior.ANTI_ALIAS)
        self.feed = _Feed()
        logging.getLogger("printhub").addHandler(self.feed)
        self._print([f"PrintHub {VERSION}. Журнал работы. Список команд: help"], GREEN)
        self._print(_tail(TAIL))
        app.hint.leave()
        self.page.show_dialog(ft.AlertDialog(content=body, content_padding=0, bgcolor=BACK, shape=ft.RoundedRectangleBorder(radius=10), on_dismiss=self._gone))
        self.page.run_task(self._pump)

    def _gone(self, _=None):
        self.alive, self.text = False, ""
        logging.getLogger("printhub").removeHandler(self.feed)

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
                 "copy": self._copy, "save": self._save, "clear": self._clear, "exit": self._exit}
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

    async def _exit(self, _):
        self.app.close()

    async def _copy(self, _):
        await self._clip("\n".join(t.value for t in self.out.controls), "Скопировано.")

    async def _clip(self, text, done):
        try:
            await self.app.clipboard.set(text)
            self._print([done], GREEN)
        except Exception as e:
            log.warning("Буфер обмена недоступен: %s", e)
            self._print(["Буфер обмена занят. Сохранить файлом: save"], WARN)

    async def _save(self, _):
        text = self.text or "\n".join(t.value for t in self.out.controls)
        path = await self.app.file_picker.save_file(dialog_title="Куда сохранить", file_name="PrintHub.txt", allowed_extensions=["txt"])
        if not path:
            return
        path += "" if path.lower().endswith(".txt") else ".txt"
        try:
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write(text)
            self._print([f"Сохранено: {path}"], GREEN)
        except OSError as e:
            self._print([f"Не удалось сохранить: {e}"], BAD)
