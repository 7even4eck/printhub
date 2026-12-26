"""Значок программы на панели задач: подложка под цвет панели и метка состояния.

Менять можно только значок запущенной программы. У ярлыка и .exe Windows хранит одну картинку,
поэтому там остаётся универсальная icon.ico со светлой подложкой.
"""
import logging
import os

from .paths import assets_dir

log = logging.getLogger("printhub.taskbar")


def taskbar_dark(fallback: bool) -> bool:
    """Тёмная ли панель задач. В Windows это отдельная настройка от темы программ."""
    if os.name != "nt":
        return fallback
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 0
    except OSError:
        return fallback                     # старая Windows без этой настройки


def state_of(views) -> str:
    """Самое важное из состояний принтеров: ошибка, потом «можно снимать»."""
    views = list(views)
    return "alert" if "error" in views else "ready" if "ready" in views else ""


def icon_path(dark: bool, state: str) -> str:
    f = assets_dir() / "icons" / f"{'dark' if dark else 'light'}{'-' + state if state else ''}.ico"
    return str(f if f.exists() else assets_dir() / "icon.ico")
