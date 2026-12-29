"""Журнал работы и выгрузка логов для отчёта об ошибке."""
import io
import json
import logging
import platform
import re
import zipfile
from datetime import datetime
from logging.handlers import RotatingFileHandler

from . import VERSION
from .paths import logs_dir, data_dir, is_portable


RECORD = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging():
    root = logging.getLogger("printhub")
    if root.handlers:
        return
    root.setLevel(logging.DEBUG)
    fh = RotatingFileHandler(logs_dir() / "printhub.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(logging.Formatter(RECORD))
    root.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setLevel(logging.INFO)
    sh.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root.addHandler(sh)
    root.info("PrintHub %s запущен (%s, портативный=%s)", VERSION, platform.platform(), is_portable())


_IP = re.compile(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b")
_MAC = re.compile(r"\b[0-9A-Fa-f]{2}(?:[:-]?[0-9A-Fa-f]{2}){5}\b")
_LOGIN = re.compile(r"(\w+://)[^/@\s\"']+@")          # rtsp://логин:пароль@камера — пароль не должен попасть в отчёт
_GCODE = re.compile(r"[^/\\\"':;]+\.gcode(?:\.3mf)?", re.IGNORECASE)


class Anonymizer:
    """Заменяет IP, MAC, имена принтеров и файлов на условные — одинаковые значения получают одинаковые метки."""

    def __init__(self, hostnames=(), names=()):
        self.maps = {}
        self.words = [w for w in list(hostnames) + list(names) if w and len(w) >= 3]

    def _tag(self, kind, value):
        m = self.maps.setdefault(kind, {})
        if value not in m:
            m[value] = f"<{kind}{len(m) + 1}>"
        return m[value]

    def __call__(self, text: str) -> str:
        text = _IP.sub(lambda mo: self._tag("ip", mo.group(0)), text)
        text = _MAC.sub(lambda mo: self._tag("mac", mo.group(0).upper()), text)
        text = _GCODE.sub(lambda mo: self._tag("file", mo.group(0)) + ".gcode", text)
        for w in sorted(self.words, key=len, reverse=True):
            text = text.replace(w, self._tag("printer", w))
        return text


def export_logs(dest_path: str, cfg, anonymize: bool) -> str:
    """Собирает логи + сведения о системе + настройки (без личного при anonymize) в ZIP."""
    hide = Anonymizer([p.hostname for p in cfg.printers], [p.name for p in cfg.printers] + [p.place for p in cfg.printers]) \
        if anonymize else (lambda s: s)

    def anon(s):                           # пароли убираем всегда, даже без анонимизации
        return hide(_LOGIN.sub(r"\1***@", s))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(logs_dir().glob("printhub.log*")):
            z.writestr(f"logs/{f.name}", anon(f.read_text(encoding="utf-8", errors="replace")))
        info = {
            "version": VERSION, "time": datetime.now().isoformat(timespec="seconds"),
            "os": platform.platform(), "python": platform.python_version(),
            "portable": is_portable(), "anonymized": anonymize,
        }
        z.writestr("system.json", json.dumps(info, ensure_ascii=False, indent=2))
        cfg_path = data_dir() / "config.json"
        if cfg_path.exists():
            z.writestr("config.json", anon(cfg_path.read_text(encoding="utf-8")))
    with open(dest_path, "wb") as fh:
        fh.write(buf.getvalue())
    logging.getLogger("printhub").info("Логи выгружены (анонимно=%s)", anonymize)
    return dest_path
