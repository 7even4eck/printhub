"""Системные уведомления Windows (всплывают, даже если окно свёрнуто).

Используется пакет win11toast. Если его нет или это не Windows — уведомление показывается только внутри приложения.
"""
import logging
import sys
import threading

log = logging.getLogger("printhub.notify")

try:
    if sys.platform == "win32":
        from win11toast import notify as _toast  # type: ignore
    else:
        _toast = None
except Exception:  # пакет не установлен
    _toast = None


def system_notify(title: str, body: str, sound: bool = True, icon_path: str = "", on_click=None):
    """on_click вызывается из чужого потока, когда человек нажал на уведомление."""
    if not _toast:
        return False

    def _go():
        try:
            kw = {"app_id": "PrintHub"}
            if icon_path:
                kw["icon"] = icon_path
            if not sound:
                kw["audio"] = {"silent": "true"}
            if on_click:
                try:
                    from win11toast import toast  # type: ignore
                    toast(title, body, on_click=lambda *a: on_click(), on_dismissed=lambda *a: None, on_failed=lambda *a: None, **kw)
                    return
                except Exception as e:
                    log.debug("Уведомление с нажатием не вышло, показываю обычное: %s", e)
            _toast(title, body, **kw)
        except Exception as e:
            log.debug("Системное уведомление не показано: %s", e)

    threading.Thread(target=_go, daemon=True).start()
    return True
