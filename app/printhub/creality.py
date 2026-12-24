"""Драйвер принтеров Creality на стоковой прошивке (K1, K1C, K1 Max, Ender-3 V3 KE и родственные).

Протокол (проверен на железе, подробности — docs/creality-protocol.md):
  * WebSocket ws://IP:9999 — принтер сам присылает статус; команды {"method":"set"|"get","params":{...}}
  * HTTP POST http://IP/upload/<имя> — загрузка файла (multipart, поле "file")
Важно: принтер не отвечает на служебные WebSocket-ping, поэтому keepalive отключён.
"""
import asyncio
import json
import logging
import time
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import websockets  # версия 15+: параметр proxy=None отключает системный прокси для локальной сети

log = logging.getLogger("printhub.creality")
GCODE_DIR = "/usr/data/printer_data/gcodes"


@dataclass
class PrinterState:
    online: bool = False
    phase: str = "offline"     # offline | idle | prepare | printing | paused | stopping | finished | error
    raw_state: int = -1
    nozzle: float = 0.0
    nozzle_target: float = 0.0
    bed: float = 0.0
    bed_target: float = 0.0
    progress: float = 0.0      # 0..1
    left_s: int = 0
    job_s: int = 0
    file: str = ""
    layer: int = 0
    total_layers: int = 0
    light: int = -1
    hostname: str = ""
    model: str = ""
    selftest: int = 0
    error: int = 0
    updated: float = 0.0
    note: str = ""             # подсказка на карточке, когда нет связи («Включите LAN-режим»)
    # Дополнительные модули, о которых сообщил сам принтер (значки на карточке). Нет ключа — нет модуля:
    # camera, light (0/1), usb, cfs, chamber (температура внутри корпуса, °C)
    modules: dict = field(default_factory=dict)
    ace: list = field(default_factory=list)   # слоты ACE Pro (Anycubic): [{"slot","type","color","empty","loaded"}]


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _phase(d: dict) -> str:
    """Переводим коды Creality в понятное состояние (коды выяснены на KE, K1C и K1 Max)."""
    err = (d.get("err") or {}).get("errcode", 0) if isinstance(d.get("err"), dict) else 0
    if err:
        return "error"
    st = int(_f(d.get("state"), -1))
    busy = int(_f(d.get("deviceState"), 0)) == 1
    if st in (5, 6):
        return "paused"
    if st == 7:
        return "stopping"
    if st == 2:
        return "finished"
    if st == 8:
        return "printing"
    if st == 1 or (busy and st == 0):
        wst = int(_f(d.get("withSelfTest"), 0))
        prog = _f(d.get("printProgress"))
        tgt = _f(d.get("targetNozzleTemp"))
        noz = _f(d.get("nozzleTemp"))
        if wst not in (0, 100) or (prog <= 1 and (tgt == 0 or noz < tgt - 8)):
            return "prepare"
        return "printing"
    return "idle"


def find_modules(d: dict) -> dict:
    """Что есть у принтера. Смотрим на его ответы, а не на название модели: модуль могли подключить позже."""
    m = {}
    if _f(d.get("video")) == 1 or _f(d.get("webrtcSupport")) == 1:
        m["camera"] = True
    # Ender-3 V3 KE (F005) сообщает lightSw и без лампы, поэтому сам не показываем. Поставили лампу —
    # включается проверкой в окне «Модули»
    if "lightSw" in d and d.get("model") != "F005":
        m["light"] = int(_f(d["lightSw"]))
    if _f(d.get("cfsConnect")) == 1:
        m["cfs"] = True
    if _f(d.get("boxTemp")) > 0:             # у открытых принтеров здесь всегда 0
        m["chamber"] = round(_f(d["boxTemp"]))
    return m


class CrealityPrinter:
    kind = "creality"

    def __init__(self, ip: str, on_change=None):
        self.ip = ip
        self.on_change = on_change          # вызывается (state) при каждом обновлении
        self.raw: dict = {}
        self.state = PrinterState()
        self.files: list = []               # [{"name", "size", "layer_h"}]
        self.history: dict = {}
        self._ws = None
        self._task = None
        self._stop = False
        self._files_event = asyncio.Event()
        self._cam_port = False              # порт камеры открыт (камеру могли подключить позже)
        self._cam_checked = 0.0
        self.fail_count = 0

    # ---------- соединение ----------
    def start(self):
        self._stop = False
        if not self._task or self._task.done():
            self._task = asyncio.get_event_loop().create_task(self._run())

    async def close(self):
        self._stop = True
        if self._ws:
            await self._ws.close()
        if self._task:
            self._task.cancel()

    def set_ip(self, ip: str):
        if ip != self.ip:
            log.info("Принтер %s: новый адрес %s → %s", self.state.hostname or "?", self.ip, ip)
            self.ip = ip
            if self._ws:
                asyncio.get_event_loop().create_task(self._ws.close())

    async def _run(self):
        delay = 2
        while not self._stop:
            try:
                async with _ws_connect(f"ws://{self.ip}:9999", open_timeout=6,
                                       ping_interval=None, close_timeout=2, max_size=8 * 1024 * 1024) as ws:
                    self._ws = ws
                    self.fail_count = 0
                    delay = 2
                    log.info("Подключён к %s", self.ip)
                    async for msg in ws:
                        await self._handle(msg)
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.fail_count += 1
                log.info("%s: нет связи (%s: %s)", self.ip, type(e).__name__, e)
            self._ws = None
            if self.state.online:
                self.state.online = False
                self.state.phase = "offline"
                self._emit()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def _handle(self, msg):
        if msg == "ok":
            return
        try:
            d = json.loads(msg)
        except (ValueError, TypeError):
            return
        if not isinstance(d, dict):
            return
        if d.get("ModeCode") == "heart_beat":
            await self._send_raw("ok")
            return
        if "retGcodeFileInfo" in d or "retGcodeFileInfo2" in d:
            self.files = self._parse_files(d)
            self._files_event.set()
            return
        if "historyList" in d:
            self.history = d
            return
        self.raw.update(d)
        self._recompute()

    def _recompute(self):
        d = self.raw
        s = self.state
        s.online = True
        s.raw_state = int(_f(d.get("state"), -1))
        s.phase = _phase(d)
        s.nozzle, s.nozzle_target = _f(d.get("nozzleTemp")), _f(d.get("targetNozzleTemp"))
        s.bed, s.bed_target = _f(d.get("bedTemp0")), _f(d.get("targetBedTemp0"))
        s.progress = max(0.0, min(1.0, _f(d.get("printProgress")) / 100))
        s.left_s, s.job_s = int(_f(d.get("printLeftTime"))), int(_f(d.get("printJobTime")))
        s.file = (d.get("printFileName") or "").rsplit("/", 1)[-1]
        s.layer, s.total_layers = int(_f(d.get("layer"))), int(_f(d.get("TotalLayer")))
        s.light = int(_f(d.get("lightSw"), -1))
        s.hostname, s.model = d.get("hostname", s.hostname), d.get("model", s.model)
        s.modules = find_modules(d)
        if self._cam_port:
            s.modules["camera"] = True
        elif "camera" not in s.modules and time.time() - self._cam_checked > 300:
            self._cam_checked = time.time()
            self._cam_task = asyncio.get_running_loop().create_task(self._look_for_camera())
        s.selftest = int(_f(d.get("withSelfTest")))
        s.error = (d.get("err") or {}).get("errcode", 0) if isinstance(d.get("err"), dict) else 0
        s.updated = time.time()
        self._emit()

    async def _look_for_camera(self):
        """Раз в 5 минут проверяем, не подключили ли камеру к принтеру, который о ней не говорит."""
        from .camera import camera_kind
        self._cam_port = await asyncio.to_thread(camera_kind, self.ip) != "none"

    def _emit(self):
        if self.on_change:
            try:
                self.on_change(self.state)
            except Exception:
                log.exception("Ошибка в обработчике состояния")

    @staticmethod
    def _parse_files(d) -> list:
        out = []
        if "retGcodeFileInfo2" in d and isinstance(d["retGcodeFileInfo2"], list):     # формат K1/K2
            for it in d["retGcodeFileInfo2"]:
                if isinstance(it, dict):
                    out.append({"name": it.get("name") or Path(str(it.get("path", ""))).name,
                                "size": int(_f(it.get("size"))), "layer_h": _f(it.get("layerHeight"))})
        info = d.get("retGcodeFileInfo")
        if isinstance(info, dict):                                                     # формат KE и наших K1C/K1 Max
            for rec in filter(None, str(info.get("fileInfo", "")).split(";")):
                p = rec.split(":")
                if len(p) >= 2:
                    out.append({"name": p[1], "size": int(_f(p[2] if len(p) > 2 else 0)),
                                "layer_h": _f(p[3] if len(p) > 3 else 0)})
        return out

    # ---------- команды ----------
    async def _send_raw(self, text):
        if self._ws:
            try:
                await self._ws.send(text)
            except Exception as e:
                log.warning("%s: не удалось отправить (%s)", self.ip, e)

    async def _set(self, **params):
        log.info("%s ← set %s", self.ip, params)
        if not self._ws:
            raise ConnectionError("Нет связи с принтером")
        await self._ws.send(json.dumps({"method": "set", "params": params}))

    async def pause(self):
        await self._set(pause=1)

    async def resume(self):
        await self._set(pause=0)

    async def stop(self):
        await self._set(stop=1)

    async def set_light(self, on: bool):
        await self._set(lightSw=1 if on else 0)

    async def refresh_files(self, timeout=8.0) -> list:
        self._files_event.clear()
        if not self._ws:
            raise ConnectionError("Нет связи с принтером")
        await self._ws.send(json.dumps({"method": "get", "params": {"reqGcodeFile": 1}}))
        try:
            await asyncio.wait_for(self._files_event.wait(), timeout)
        except asyncio.TimeoutError:
            log.warning("%s: список файлов не пришёл", self.ip)
        return self.files

    async def start_print(self, filename: str):
        await self._set(enableSelfTest=0)
        await asyncio.sleep(1.0)
        await self._set(opGcodeFile=f"printprt:{GCODE_DIR}/{filename}")

    async def upload(self, local_path: str) -> str:
        """Загружает файл на принтер. Возвращает имя файла на принтере."""
        path = Path(local_path)
        name = path.name

        def _do():
            data = path.read_bytes()
            b = uuid.uuid4().hex
            head = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
                    f"Content-Type: application/octet-stream\r\n\r\n").encode("utf-8")
            body = head + data + f"\r\n--{b}--\r\n".encode()
            url = f"http://{self.ip}/upload/{urllib.request.quote(name)}"
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers={"Content-Type": f"multipart/form-data; boundary={b}"})
            # принтер в локальной сети — системный прокси не используем
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=600) as r:
                return r.status, r.read()[:200]

        log.info("%s: загрузка %s (%d байт)", self.ip, name, path.stat().st_size)
        status, resp = await asyncio.to_thread(_do)
        if status != 200:
            raise IOError(f"Принтер ответил {status}: {resp!r}")
        return name


last_probe_error = ""


def _ws_connect(url, **kw):
    """websockets.connect без системного прокси; на старых версиях библиотеки — без параметра proxy."""
    try:
        return websockets.connect(url, proxy=None, **kw)
    except TypeError:
        return websockets.connect(url, **kw)


async def probe(ip: str, timeout: float = 5.0):
    """Быстро спрашивает принтер по адресу: возвращает (hostname, model) или None.
    Причина неудачи — в creality.last_probe_error (показывается в окне «Добавить принтер» и пишется в лог)."""
    global last_probe_error
    last_probe_error = ""
    try:
        async with _ws_connect(f"ws://{ip}:9999", open_timeout=timeout, ping_interval=None, close_timeout=1) as ws:
            end = time.time() + timeout
            while time.time() < end:
                msg = await asyncio.wait_for(ws.recv(), max(0.1, end - time.time()))
                try:
                    d = json.loads(msg)
                except (ValueError, TypeError):
                    continue
                if isinstance(d, dict) and ("hostname" in d or "model" in d):
                    return d.get("hostname", "") or ip, d.get("model", "")
            last_probe_error = "принтер ответил, но не прислал своё имя"
    except Exception as e:
        last_probe_error = f"{type(e).__name__}: {e}"
    log.warning("Проверка %s не удалась: %s", ip, last_probe_error)
    return None
