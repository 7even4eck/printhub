"""Где лежат настройки и логи.

Обычный режим: %APPDATA%\\PrintHub (Windows) или ~/.printhub.
Портативный режим (флешка): если рядом с программой лежит файл `portable.txt`
или папка `data`, всё хранится в этой папке `data` рядом с программой.
"""
import os
import sys
from pathlib import Path


def app_root() -> Path:
    """Папка, где лежит программа (для .exe — папка с exe, для исходников — папка app/..)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def is_portable() -> bool:
    root = app_root()
    return (root / "portable.txt").exists() or (root / "data").is_dir()


def data_dir() -> Path:
    if is_portable():
        d = app_root() / "data"
    elif os.name == "nt" and os.environ.get("APPDATA"):
        d = Path(os.environ["APPDATA"]) / "PrintHub"
    else:
        d = Path.home() / ".printhub"
    d.mkdir(parents=True, exist_ok=True)
    return d


def logs_dir() -> Path:
    d = data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def assets_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "assets"


def real(path) -> str:
    """Настоящее место папки. Python из Microsoft Store хранит данные не там, где говорит, и Проводник их не находит."""
    return os.path.realpath(path)
