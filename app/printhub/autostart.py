"""Запуск вместе с Windows: одна запись в реестре текущего пользователя, права администратора не нужны.

Пишем через системную reg.exe, а не напрямую: Python из Microsoft Store работает в «песочнице»,
и записи, сделанные им самим, Windows не видит.
"""
import logging
import subprocess
import sys
from pathlib import Path

from .paths import is_portable

log = logging.getLogger("printhub.autostart")
KEY = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"


def available() -> bool:
    return sys.platform == "win32" and not is_portable()       # с флешки автозапуск не имеет смысла


def command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --tray'
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe")                       # без чёрного окна
    main = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{quiet if quiet.exists() else exe}" "{main}" --tray'


def _reg(*args):
    return subprocess.run(["reg", *args], capture_output=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def enabled() -> bool:
    try:
        return available() and _reg("query", KEY, "/v", "PrintHub").returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def set_enabled(on: bool):
    """Включить или выключить. RuntimeError, если Windows не дала."""
    try:
        r = _reg("add", KEY, "/v", "PrintHub", "/t", "REG_SZ", "/d", command(), "/f") if on else _reg("delete", KEY, "/v", "PrintHub", "/f")
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"Windows не дала изменить автозапуск ({type(e).__name__})") from None
    if enabled() != on:
        raise RuntimeError(f"Windows не дала изменить автозапуск (код {r.returncode})")
    log.info("Запуск вместе с Windows: %s", "включён" if on else "выключен")


def refresh():
    """Папку программы могли перенести: обновить путь в записи."""
    try:
        if enabled():
            set_enabled(True)
    except RuntimeError as e:
        log.warning("%s", e)
