"""Одна программа на компьютер.

Когда окно спрятано к часам, легко запустить PrintHub второй раз. Вместо второй копии показываем окно первой.
Если запущена другая версия (после обновления), старая закрывается, и дальше работает новая.
Связь идёт только внутри компьютера (127.0.0.1), случайный порт и пароль лежат в папке данных.
"""
import json
import logging
import secrets
import socket
import threading
import time

from . import VERSION
from .paths import data_dir

log = logging.getLogger("printhub.instance")
on_show = None             # программа ставит сюда свои функции, когда готова
on_quit = None


def _file():
    return data_dir() / "instance.json"


def _ask(port, token):
    with socket.create_connection(("127.0.0.1", port), timeout=1.5) as s:
        s.settimeout(3)
        s.sendall(json.dumps({"token": token, "version": VERSION}).encode() + b"\n")
        return s.recv(100).decode("ascii", "replace").strip()


def already_running() -> bool:
    """True — другая копия жива и показала своё окно, запускаться не надо."""
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        port, token = int(d["port"]), str(d["token"])
        answer = _ask(port, token)
    except (OSError, ValueError, KeyError, TypeError):
        return False                                  # файла нет или та копия уже закрыта
    if answer == "shown":
        log.info("PrintHub уже запущен, показываю его окно")
        return True
    if answer == "leaving":
        log.info("Запущена другая версия, жду, пока она закроется")
        for _ in range(50):
            time.sleep(0.2)
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            except OSError:
                break
    return False


def listen():
    try:
        srv = socket.create_server(("127.0.0.1", 0))
        token = secrets.token_hex(16)
        _file().write_text(json.dumps({"port": srv.getsockname()[1], "token": token}), encoding="utf-8")
    except OSError as e:
        log.warning("Проверка второго запуска не работает: %s", e)
        return

    def serve():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            try:
                with c:
                    c.settimeout(3)
                    d = json.loads(c.makefile("rb").readline(1000) or b"{}")
                    if not secrets.compare_digest(str(d.get("token", "")), token):
                        continue
                    same = d.get("version") == VERSION
                    c.sendall(b"shown" if same else b"leaving")
                    todo = on_show if same else on_quit
                if todo:
                    todo()
            except (OSError, ValueError, TypeError, AttributeError) as e:
                log.debug("Непонятный запрос: %s", e)
    threading.Thread(target=serve, daemon=True, name="instance").start()
