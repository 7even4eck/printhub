"""Запуск: python -m printhub (из папки app)."""
import flet as ft

from .logs import setup_logging
from .paths import assets_dir


def run():
    import sys
    hidden = "--tray" in sys.argv                      # запуск вместе с Windows: сразу к часам, без окна
    setup_logging()
    from .ui.app import main
    import os
    web_port = os.environ.get("PRINTHUB_WEB")          # для разработки: открыть в браузере
    if web_port:
        ft.run(main, assets_dir=str(assets_dir()), view=ft.AppView.WEB_BROWSER, port=int(web_port), no_cdn=True)
    else:
        from . import instance
        if instance.already_running():
            return
        instance.listen()
        ft.run(main, assets_dir=str(assets_dir()), view=ft.AppView.FLET_APP_HIDDEN if hidden else ft.AppView.FLET_APP)


if __name__ == "__main__":
    run()
