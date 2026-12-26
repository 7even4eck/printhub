"""Значок у часов и его меню.

Меню собирается заново при каждом нажатии: сначала то, где нужен человек, потом все принтеры.
pystray живёт в своём потоке, поэтому сам ничего не делает, а передаёт действия программе (call).
"""
import logging
import os
import sys
import threading
import time
from dataclasses import dataclass, field

from .sorting import arrange
from .ui.layout import headline

log = logging.getLogger("printhub.tray")
MAX_PRINTERS = 15


@dataclass
class Entry:
    """Строка меню. Без действия и вложенного меню — просто надпись; text="-" — разделитель."""
    text: str
    action: object = None
    checked: object = None         # None — без галочки, True/False — с галочкой или без
    default: bool = False          # выполняется по щелчку левой кнопкой
    sub: list = field(default_factory=list)


LINE = Entry("-")


def short(text: str, n=48) -> str:
    text = text.replace("&", "&&")                 # одиночный & Windows прячет
    return text if len(text) <= n else text[:n - 1] + "…"


def status(view, st, fmt_time) -> str:
    """Хвост строки принтера: «61%, 2 ч 44 мин»."""
    if view in ("print", "pause", "stopping"):
        pct = f"{min(99, int(st.progress * 100 + 0.001))}%"
        return f"{pct}, пауза" if view == "pause" else f"{pct}, {fmt_time(st.left_s)}" if st.left_s > 0 else pct
    return {"heat": f"греется, {round(st.nozzle)}°", "done": "готово", "cool": f"остывает, стол {round(st.bed)}°", "ready": "можно снимать",
            "idle": "свободен", "offline": "нет связи", "error": f"ошибка {st.error}", "stopping": "останавливается"}.get(view, "")


def quiet_text(until: float) -> str:
    if until <= time.time():
        return ""
    return "пока не включу" if until == float("inf") else "до " + time.strftime("%H:%M", time.localtime(until))


def until_morning() -> float:
    t = time.localtime()
    day = t.tm_mday + (1 if t.tm_hour >= 8 else 0)
    return time.mktime((t.tm_year, t.tm_mon, day, 8, 0, 0, 0, 0, -1))


def build(app, fmt_time) -> list[Entry]:
    """Всё меню. app — PrintHubApp; действия здесь только называются, выполняет их программа."""
    found = app._items()
    line = [s for _, group in arrange([i[3] for i in found], "need", "name") for s in group]
    items = [next(i for i in found if i[3] is s) for s in line]
    out = [Entry("Открыть PrintHub", lambda: app.show_window(), default=True), LINE]
    urgent = []
    for view, _, title, slot in items:
        if view == "error":
            urgent.append(Entry(short(f"{title}: ошибка {slot.driver.state.error}, посмотреть"), lambda s=slot: app.show_window(s)))
        elif view == "ready":
            urgent.append(Entry(short(f"{title}: деталь снята"), lambda s=slot: app.taken(s.card)))
        elif view == "pause":
            urgent.append(Entry(short(f"{title}: продолжить печать"), lambda s=slot: app.act(s.driver.resume(), f"{s.entry.title}: продолжаем")))
    if urgent:
        out += [Entry("Нужны вы:"), *urgent, LINE]
    for view, _, title, slot in items[:MAX_PRINTERS]:
        st, mods = slot.driver.state, slot.modules()
        sub = [Entry("Открыть", lambda s=slot: app.show_window(s))]
        if mods.get("camera"):
            sub.append(Entry("Камера", lambda s=slot: app.show_window(s, "camera")))
        if "light" in mods:
            on = mods["light"] == 1
            sub.append(Entry("Подсветка", lambda s=slot, on=on: app.act(app.set_light(s, not on), f"{s.entry.title}: подсветка " + ("выключена" if on else "включена")), checked=on))
        if st.phase in ("printing", "prepare"):
            sub += [LINE, Entry("Пауза", lambda s=slot: app.act(s.driver.pause(), f"{s.entry.title}: пауза отправлена"))]
        elif st.phase == "paused":
            sub += [LINE, Entry("Продолжить печать", lambda s=slot: app.act(s.driver.resume(), f"{s.entry.title}: продолжаем"))]
        if st.phase in ("printing", "prepare", "paused"):
            sub.append(Entry("Остановить…", lambda s=slot: app.show_window(s, "stop")))      # спросит «точно?» в окне
        out.append(Entry(short(f"{title}: {status(view, st, fmt_time)}"), sub=sub))
    if not items:
        out.append(Entry("Принтеров пока нет"))
    elif len(items) > MAX_PRINTERS:
        out.append(Entry(f"И ещё {len(items) - MAX_PRINTERS}, все в окне", lambda: app.show_window()))
    q = quiet_text(app.quiet_until)
    sub = [Entry("На час", lambda: app.set_quiet(time.time() + 3600)), Entry("До утра (8:00)", lambda: app.set_quiet(until_morning())),
           Entry("Пока не включу", lambda: app.set_quiet(float("inf")))]
    if q:
        sub = [Entry("Снова присылать", lambda: app.set_quiet(0)), LINE, *sub]
    out += [LINE, Entry(f"Не беспокоить: {q}" if q else "Не беспокоить", sub=sub, checked=True if q else None),
            Entry("Настройки", lambda: app.show_window(what="settings")), LINE, Entry("Закрыть PrintHub", lambda: app.quit())]
    return out


def tooltip(app) -> str:
    """Подсказка при наведении: главное и кто раньше закончит. Windows показывает до 127 знаков."""
    items = app._items()
    lines = ["PrintHub", headline(items)]
    busy = sorted((i for i in items if i[0] == "print" and i[1] > 0), key=lambda i: i[1])
    if busy:
        lines.append(f"{busy[0][2]}: {status('print', busy[0][3].driver.state, app.fmt_time)}")
    return "\n".join(x for x in lines if x)[:120]


class Tray:
    def __init__(self, app, call):
        self.app, self.call = app, call
        self.icon = None

    def start(self) -> bool:
        """Поставить значок. False — на этом компьютере его поставить нельзя, окно тогда закрывается обычно."""
        if sys.platform != "win32" and not os.environ.get("PYSTRAY_BACKEND"):
            return False
        try:
            import pystray
        except Exception as e:
            log.warning("Значок у часов недоступен: %s", e)
            return False

        class Icon(pystray.Icon):
            def _on_notify(self, wparam, lparam):
                if lparam == 0x0205:                  # правая кнопка: собрать меню по свежему состоянию
                    self._update_menu()
                return super()._on_notify(wparam, lparam)
        self.pystray = pystray
        try:
            self.icon = Icon("printhub", self._image(self.app._icon), "PrintHub", menu=pystray.Menu(self._items))
            threading.Thread(target=self._run, daemon=True, name="tray").start()
        except Exception:
            log.exception("Значок у часов не появился")
            self.icon = None
            return False
        return True

    def _run(self):
        try:
            self.icon.run()
        except Exception:
            log.exception("Значок у часов остановился")
            self.icon = None

    @staticmethod
    def _image(path):
        from PIL import Image
        im = Image.open(path)
        try:
            im.size = (32, 32)
        except Exception:
            pass
        return im.convert("RGBA")

    def _items(self):
        try:
            entries = build(self.app, self.app.fmt_time)
        except Exception:                             # меню должно открыться при любой неожиданности
            log.exception("Меню собрано не полностью")
            entries = [Entry("Открыть PrintHub", lambda: self.app.show_window(), default=True), Entry("Закрыть PrintHub", lambda: self.app.quit())]
        return self._convert(entries)

    def _convert(self, entries):
        P, out = self.pystray, []
        for e in entries:
            if e.text == "-":
                out.append(P.Menu.SEPARATOR)
                continue
            action = P.Menu(*self._convert(e.sub)) if e.sub else self._act(e.action) if e.action else None
            out.append(P.MenuItem(e.text, action, checked=None if e.checked is None else self._mark(e.checked),
                                  default=e.default, enabled=bool(e.sub or e.action)))
        return out

    # pystray разрешает функциям ровно (icon, item) и (item), без дополнительных параметров
    def _act(self, action):
        return lambda icon, item: self.call(action)

    @staticmethod
    def _mark(value):
        return lambda item: value

    def refresh(self):
        """Картинка и подсказка под новое состояние."""
        if not self.icon:
            return
        try:
            if getattr(self, "_path", None) != self.app._icon:
                self._path = self.app._icon
                self.icon.icon = self._image(self._path)
            text = tooltip(self.app)
            if text != getattr(self, "_text", None):
                self._text = self.icon.title = text
        except Exception as e:
            log.debug("Значок у часов не обновился: %s", e)

    def stop(self):
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
