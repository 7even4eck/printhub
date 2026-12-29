"""Драйвер принтеров Creality на стоковой прошивке (K1, K1C, K1 Max, Ender-3 V3 KE и родственные).

Протокол (проверен на железе, подробности — docs/creality-protocol.md):
  * WebSocket ws://IP:9999 — принтер сам присылает статус; команды {"method":"set"|"get","params":{...}}
  * HTTP POST http://IP/upload/<имя> — загрузка файла (multipart, поле "file")
Важно: принтер не отвечает на служебные WebSocket-ping, поэтому keepalive отключён.
"""
import asyncio
import http.client
import json
import logging
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import websockets  # версия 15+: параметр proxy=None отключает системный прокси для локальной сети

from . import previews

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
    why: str = ""              # что показала проверка связи, коротко (reach.py)
    # Дополнительные модули, о которых сообщил сам принтер (значки на карточке). Нет ключа — нет модуля:
    # camera, light (0/1), usb, cfs, chamber (температура внутри корпуса, °C)
    modules: dict = field(default_factory=dict)
    # Для панели управления
    pos: tuple = ()            # (x, y, z), мм; пусто — принтер не сообщил
    homed: str = ""            # какие оси прошли хоуминг: "XYZ"
    homing: bool = False
    max_nozzle: int = 300
    max_bed: int = 100
    fans: dict = field(default_factory=dict)      # {"model": 40, "case": 0, "side": 0}, %
    speed: int = 100           # Creality — проценты; Kobra — режим 1…3
    flow: int = 100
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


def parse_axes(text) -> dict:
    """«X:219.00 Y:113.50 Z:125.53» → {"X": 219.0, "Y": 113.5, "Z": 125.53}."""
    res = {}
    for part in str(text or "").split():
        k, _, v = part.partition(":")
        if k in ("X", "Y", "Z") and v:
            res[k] = _f(v)
    return res


class CrealityPrinter:
    kind = "creality"
    steps = (0.1, 1, 10, 50)          # шаги перемещения, мм
    can_extrude = True                # подача пластика любой длины
    speed_modes = None                # скорость задаётся в процентах
    can_download = True               # отдаёт файлы по сети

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
        pos = parse_axes(d.get("curPosition"))
        s.pos = tuple(pos[k] for k in "XYZ") if len(pos) == 3 else ()
        s.homed = "".join(k for k, v in parse_axes(d.get("autohome")).items() if v == 1)
        s.homing = int(_f(d.get("deviceState"))) == 7
        s.max_nozzle, s.max_bed = int(_f(d.get("maxNozzleTemp")) or 300), int(_f(d.get("maxBedTemp")) or 100)
        s.speed, s.flow = int(_f(d.get("curFeedratePct"), 100)), int(_f(d.get("curFlowratePct"), 100))
        s.fans = {"model": int(_f(d.get("modelFanPct")))}
        if "chamber" in s.modules:               # у открытых принтеров вентиляторов корпуса нет
            s.fans.update(case=int(_f(d.get("caseFanPct"))), side=int(_f(d.get("auxiliaryFanPct"))))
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

    # ---------- ручное управление ----------
    async def gcode(self, *lines):
        for ln in lines:
            await self._set(gcodeCmd=ln)
            await asyncio.sleep(0.15)

    async def poll_manual(self):
        """Свежие положение и хоуминг: сам принтер присылает их редко."""
        if self._ws:
            await self._ws.send(json.dumps({"method": "get", "params": {"ReqPrinterPara": 1}}))

    async def _until(self, test, timeout, text):
        end = time.time() + timeout
        while time.time() < end:
            if not self.state.online:
                raise ConnectionError("Нет связи с принтером")
            if test():
                return
            await self.poll_manual()
            await asyncio.sleep(0.5)
        raise TimeoutError(text)

    async def home(self):
        for axes, need, limit in (("X Y", "XY", 60), ("Z", "XYZ", 150)):
            self.raw.pop("autohome", None)         # ждём свежий ответ, а не прошлый хоуминг
            self.state.homed = ""
            await self._set(autohome=axes)
            await asyncio.sleep(1.5)
            await self._until(lambda n=need: set(n) <= set(self.state.homed) and not self.state.homing, limit,
                              f"хоуминг {axes} не подтверждён, посмотрите на принтер")

    async def jog(self, axis: str, mm: float):
        # старое положение обманет и проверку движения, и защиту от удара в стол — сначала спрашиваем свежее
        self.raw.pop("curPosition", None)
        self.state.pos = ()
        await self._until(lambda: self.state.pos, 5, "принтер не сообщил своё положение, двигать не буду")
        i, before = "XYZ".index(axis), self.state.pos
        if axis == "Z" and before[2] + mm < 0:
            raise RuntimeError("сопло упрётся в стол")
        # свои «скобки» SAVE/RESTORE: режим координат принтера после команды остаётся прежним
        await self.gcode("SAVE_GCODE_STATE NAME=PRINTHUB", "G91", f"G1 {axis}{mm:g} F{600 if axis == 'Z' else 3000}",
                         "RESTORE_GCODE_STATE NAME=PRINTHUB")
        want = abs(mm) * 0.5
        await self._until(lambda: self.state.pos and before and abs(self.state.pos[i] - before[i]) >= want,
                          abs(mm) / (10 if axis == "Z" else 50) + 5, "принтер не сдвинулся: возможно, это край или он не принял команду")

    async def motors_off(self):
        await self.gcode("M84")

    async def set_nozzle(self, t: int):
        await self._set(nozzleTempControl=int(t))

    async def set_bed(self, t: int):
        await self._set(bedTempControl={"num": 0, "val": int(t)})

    async def set_fan(self, name: str, pct: int):
        await self.gcode(f"M106 P{('model', 'case', 'side').index(name)} S{round(255 * pct / 100)}")

    async def set_speed(self, v: int):
        await self._set(setFeedratePct=int(v))

    async def set_flow(self, v: int):
        await self._set(setFlowratePct=int(v))

    async def extrude(self, mm: float, speed: float = 5.0):
        """mm > 0 — выдавить, < 0 — втянуть; speed — мм/с."""
        await self.gcode("SAVE_GCODE_STATE NAME=PRINTHUB", "M83", f"G1 E{mm:g} F{speed * 60:g}",
                         "RESTORE_GCODE_STATE NAME=PRINTHUB")
        await asyncio.sleep(abs(mm) / speed)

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


    async def picture(self, name: str) -> bytes | None:
        """Картинка модели из файла на принтере. Читаем только края файла. None — картинки в файле нет."""
        url = f"http://{self.ip}/downloads/gcode/{urllib.request.quote(name, safe='')}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def work():
            data = b""
            with opener.open(urllib.request.Request(url, headers={"Range": f"bytes=0-{previews.HEAD - 1}"}), timeout=15) as r:
                if "text/html" in r.headers.get("Content-Type", ""):
                    raise FileNotFoundError("принтер прислал страницу вместо файла")
                while len(data) < previews.HEAD and (chunk := r.read(65_536)):
                    data += chunk
                    if previews.enough(data):
                        break
            pic = previews.find(data)
            if pic:
                return pic
            with opener.open(urllib.request.Request(url, headers={"Range": f"bytes=-{previews.TAIL}"}), timeout=15) as r:
                return previews.find(r.read(previews.TAIL)) if r.status == 206 else None      # 200 — отдаёт только целиком, не качаем
        return await asyncio.to_thread(work)

    async def download(self, name: str, target: str, on_progress=None):
        """Копирует файл с принтера на компьютер. Тем же адресом пользуется Creality Print.

        Сначала пишем во временный файл рядом и переименовываем, только когда скачано всё:
        обрыв связи не оставит на диске половину G-code под настоящим именем.
        При обрыве докачиваем с того же места (если принтер умеет) или начинаем заново."""
        target = Path(target)
        part = target.with_name(target.name + ".part")
        quoted = urllib.request.quote(name, safe="")
        listed = next((f["size"] for f in self.files if f["name"] == name), 0)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        urls = [f"http://{self.ip}/downloads/gcode/{quoted}",
                f"http://{self.ip}:7125/server/files/gcodes/{quoted}"]      # Moonraker есть не на всех прошивках

        def fetch(url):
            have = part.stat().st_size if part.exists() else 0
            req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
            with opener.open(req, timeout=30) as r:
                kind, length = r.headers.get("Content-Type", ""), r.headers.get("Content-Length")
                resumed = have and r.status == 206 and r.headers.get("Content-Range", "").startswith(f"bytes {have}-")
                log.info("%s: ответ %s, тип %s, длина %s, с байта %s, в списке %s",
                         self.ip, r.status, kind, length, have if resumed else 0, listed)
                if "text/html" in kind:
                    raise FileNotFoundError("принтер прислал страницу вместо файла")
                got = have if resumed else 0
                # размер из списка нужен, только если сам ответ его не назвал
                total = got + int(length) if length else listed
                with open(part, "ab" if resumed else "wb") as f:
                    while chunk := r.read(262_144):
                        f.write(chunk)
                        got += len(chunk)
                        if on_progress and total:
                            on_progress(min(1.0, got / total))
            if not got:
                raise EOFError("принтер отдал пустой файл")
            if total and got < total:
                raise IOError(f"файл пришёл не целиком: {got} из {total} байт")
            return got

        def from_url(url):
            for attempt in range(1, 5):
                try:
                    return fetch(url)
                except (urllib.error.HTTPError, FileNotFoundError, PermissionError) as e:
                    if getattr(e, "code", 0) == 416:          # докачать нельзя: начинаем с начала
                        part.unlink(missing_ok=True)
                    elif getattr(e, "code", 0) < 500:
                        raise                                 # повтор не поможет
                    error = e
                except (OSError, EOFError, http.client.HTTPException) as e:
                    error = e
                log.warning("%s: копирование, попытка %d: %s: %s", self.ip, attempt, type(error).__name__, error)
                if attempt < 4:
                    time.sleep(attempt)
            raise error

        def rename():
            for attempt in range(10):                         # антивирус может на секунду занять новый файл
                try:
                    part.replace(target)
                    return
                except PermissionError:
                    if attempt == 9:
                        raise IOError("Windows не даёт записать файл: он открыт в другой программе или папка защищена") from None
                    time.sleep(0.5)

        def work():
            part.unlink(missing_ok=True)                      # остаток от прошлого раза
            try:
                try:
                    got = from_url(urls[0])
                except Exception as first:
                    log.warning("%s: основной адрес не сработал: %s: %s", self.ip, type(first).__name__, first)
                    if isinstance(first, PermissionError):
                        raise
                    part.unlink(missing_ok=True)
                    try:
                        got = fetch(urls[1])
                    except Exception as second:
                        log.info("%s: запасной адрес: %s: %s", self.ip, type(second).__name__, second)
                        raise first from None
                rename()
                return got
            finally:
                part.unlink(missing_ok=True)

        log.info("%s: скачивание файла «%s»", self.ip, name)
        try:
            got = await asyncio.to_thread(work)
        except urllib.error.HTTPError as e:
            raise IOError("принтер не нашёл этот файл (404)" if e.code == 404 else f"принтер ответил {e.code}") from None
        except PermissionError:
            raise IOError("в эту папку нельзя записать, выберите другую") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            raise IOError("принтер не отвечает на запрос файла, проверьте связь") from None
        except http.client.HTTPException as e:
            raise IOError(f"связь оборвалась ({type(e).__name__})") from None
        log.info("%s: файл скачан (%d байт)", self.ip, got)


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
