"""Копии файлов с принтеров: у каждого принтера своя папка рядом с программой.

Копируем сами и по одному, только пока принтер свободен: во время печати его слабый процессор и Wi-Fi не трогаем.
Началась печать или человек сам взялся за файлы — бросаем и продолжим позже. С принтера ничего не удаляем.
Anycubic свои файлы по сети не отдаёт: в его папку попадает то, что отправили через PrintHub.
"""
import asyncio
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path

from .paths import app_root, data_dir

log = logging.getLogger("printhub.archive")
NAME = "Файлы с принтеров"
FREE = ("idle", "finished")
EVERY = 600                             # как часто спрашивать список файлов, секунд
AGAIN = 3600                            # не вышло — попробовать через час
RESERVE = 3_000_000_000                 # столько места на диске не занимаем никогда


class Busy(Exception):
    """Принтер занялся делом: копирование бросаем."""


def safe(name, spare="file.gcode") -> str:
    """Имя на принтере может содержать знаки, запрещённые в Windows."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or spare


def root() -> Path:
    for d in (app_root() / NAME, data_dir() / NAME):
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".проба"
            probe.write_bytes(b"")
            probe.unlink()
            return d
        except OSError as e:
            log.warning("Папка %s не подходит: %s", d, e)
    raise OSError("не нашлось папки, куда можно сохранять файлы")


class Archive:
    def __init__(self, app):
        self.app = app
        self.now = None                 # (имя принтера, файл, доля) — что копируется сейчас
        self.changed = 0                # растёт с каждым новым файлом: окно видит, что список устарел
        self.asked, self.wait = {}, {}
        self.index = {}                 # {hostname: {"dir": папка, "files": {имя на принтере: размер}}}
        try:
            self.index = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass

    @property
    def _path(self):
        return data_dir() / "archive.json"

    def _save(self):
        try:
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.index, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self._path)
        except OSError as e:
            log.warning("Список сохранённых файлов не записан: %s", e)

    # ---------- папки ----------
    def folder(self, entry) -> Path:
        """Папка принтера. Переименовали принтер — папка тоже меняет имя."""
        base, rec = root(), self.index.setdefault(entry.hostname, {"dir": "", "files": {}})
        want = safe(entry.title, "Принтер")
        if any(r["dir"] == want for h, r in self.index.items() if h != entry.hostname):
            want = safe(f"{want} ({entry.hostname})")
        have = base / rec["dir"] if rec["dir"] else None
        if have and not have.is_dir():                       # папку удалили целиком: начинаем заново
            have, rec["files"] = None, {}
        if rec["dir"] != want or not have:
            if have and not (base / want).exists():
                try:
                    have.rename(base / want)
                except OSError:                              # открыта в Проводнике: переименуем в другой раз
                    return have
            rec["dir"] = want
            self._save()
        d = base / want
        d.mkdir(exist_ok=True)
        return d

    def files(self) -> list:
        """Всё, что сохранено: [{path, name, printer, size, time}], новые сверху."""
        out, base = [], root()
        for d in [base, *(x for x in base.iterdir() if x.is_dir())]:
            for f in d.iterdir():
                if f.suffix.lower() in (".gcode", ".3mf") and f.is_file():
                    st = f.stat()
                    out.append(dict(path=f, name=f.name, printer=d.name if d != base else "", size=st.st_size, time=st.st_mtime))
        return sorted(out, key=lambda f: -f["time"])

    def _target(self, entry, name) -> Path:
        """Куда положить. Прошлую версию файла с тем же именем не затираем."""
        t = self.folder(entry) / safe(name)
        if t.exists():
            k = 2
            while (old := t.with_name(f"{t.stem} (старый {k - 1}){t.suffix}")).exists():
                k += 1
            t.rename(old)
        return t

    def _done(self, entry, name, size):
        self.index[entry.hostname]["files"][name] = size
        self.changed += 1
        self._save()

    def put(self, entry, name, path):
        """Файл отправили на принтер отсюда: копия сразу попадает в папку принтера."""
        try:
            size = os.path.getsize(path)
            d = self.folder(entry) / safe(name)
            if not (d.exists() and d.stat().st_size == size) and d.resolve() != Path(path).resolve():
                shutil.copyfile(path, self._target(entry, name))
            self._done(entry, name, size)
        except OSError as e:
            log.warning("Копия «%s» не сохранена: %s", name, e)

    # ---------- само копирование ----------
    async def run(self):
        while True:
            await asyncio.sleep(20)
            if not self.app.cfg.settings.keep_files:
                continue
            for slot in list(self.app.slots):
                try:
                    await self._printer(slot)
                except Busy:
                    log.info("%s: копирование отложено, принтер занят", slot.entry.title)
                except Exception as e:
                    log.warning("%s: копии файлов: %s: %s", slot.entry.title, type(e).__name__, e)
                finally:
                    self.now = None

    @staticmethod
    def _free(slot) -> bool:
        d = slot.driver
        return bool(d and d.can_download and d.state.online and d.state.phase in FREE and not slot.downloading)

    async def _printer(self, slot):
        host, d = slot.entry.hostname, slot.driver
        if not self._free(slot) or time.time() - self.asked.get(host, 0) < EVERY:
            return
        self.asked[host] = time.time()
        files = await d.refresh_files()
        self.folder(slot.entry)
        for f in files:
            name, size = f["name"], f["size"]
            rec = self.index[host]["files"]
            if rec.get(name) == size or time.time() < self.wait.get((host, name), 0) or not name:
                continue
            if shutil.disk_usage(root()).free < size + RESERVE:
                log.warning("Мало места на диске, «%s» не копирую", name)
                continue
            if not self._free(slot) or not self.app.cfg.settings.keep_files:
                self.asked[host] = 0                          # освободится — продолжим сразу
                raise Busy

            def step(k, name=name):
                self.now = (slot.entry.title, name, k)
                if not self._free(slot):
                    raise Busy
            self.now = (slot.entry.title, name, 0.0)
            new = root() / f".{safe(name)}.new"               # старая версия уходит в сторону, только когда новая уже скачана
            try:
                await d.download(name, new, step)
                have = self.folder(slot.entry) / safe(name)
                if not (have.exists() and have.stat().st_size == new.stat().st_size):      # такой же уже лежит
                    await asyncio.to_thread(new.replace, self._target(slot.entry, name))
                self._done(slot.entry, name, size)
            except Busy:
                self.asked[host] = 0
                raise
            except Exception as e:
                self.wait[host, name] = time.time() + AGAIN
                log.warning("%s: «%s» не скопирован: %s", slot.entry.title, name, e)
            finally:
                new.unlink(missing_ok=True)
