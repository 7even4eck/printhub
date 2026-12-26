# -*- coding: utf-8 -*-
"""Драйвер принтеров Anycubic Kobra в LAN-режиме, без изменения прошивки (проверено: Kobra 3 Max).

Как устроена связь (подробности — docs/anycubic-protocol.md):
  1. GET http://IP:18910/info — модель и временный ключ. Если LAN-режим выключен, принтер так и отвечает.
  2. Подписанный запрос → зашифрованные логин и пароль. Они меняются, поэтому нигде не сохраняются и не пишутся в лог.
  3. MQTT с шифрованием на порту 9883: вопросы, ответы и команды.
  4. Файлы — POST на адрес, который принтер сообщает сам.
Протокол описан в открытых проектах anycubic-lan (MIT) и kobra-connect (Apache-2.0).
"""
import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
import ssl
import string
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from . import previews
from .creality import PrinterState, _f

log = logging.getLogger("printhub.anycubic")
PREFIX = "anycubic/anycubicCloud/v1"
PORT = 18910
_NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

RUNNING = {"printing", "resuming", "resumed"}
PREPARING = {"init", "downloading", "checking", "preheating", "auto_leveling", "leveling", "heating", "preparing", "slicing"}
PAUSED = {"pausing", "paused"}
STOPPING = {"stopping", "stopped", "stoped", "canceled", "cancelled"}        # stoped — так пишет сама прошивка
JOB_WORDS = RUNNING | PREPARING | PAUSED | STOPPING | {"finished", "failed"}

MATERIALS = ("PETG", "PLA", "ABS", "ASA", "TPU", "PA", "PC", "PVA", "HIPS")
ERRORS = {
    10301: "принтер занят или не принял задание, посмотрите на его экран",
    10110: "принтер не понял команду",
    10112: "принтер не принял параметры",
    10115: "принтер не смог прочитать файл",
    19007: "принтеру нужен G-code из слайсера, этот файл он не принял",
}


class LanModeOff(Exception):
    def __str__(self):
        return "на принтере выключен LAN-режим"


class Refused(Exception):
    """Принтер ответил отказом (команда точно не выполнена)."""

    def __init__(self, code, msg=""):
        self.code = code
        super().__init__(f"{ERRORS.get(code, msg or 'принтер отказал')} (код {code})")


# ---------- вход ----------
def _with_host(url: str, ip: str) -> str:
    """После смены сети принтер может назвать старый адрес — подставляем тот, по которому он отвечает."""
    u = urllib.parse.urlsplit(url)
    return u._replace(netloc=ip + (f":{u.port}" if u.port else "")).geturl()


def read_info(ip: str, timeout: float = 5.0) -> dict:
    with _NOPROXY.open(f"http://{ip}:{PORT}/info", timeout=timeout) as r:
        d = json.loads(r.read(200_000))
    if not isinstance(d, dict) or not d.get("modelId"):
        raise ValueError("незнакомый ответ принтера")
    return d


def identity(info: dict, ip: str) -> tuple:
    """(имя в сети, модель). Имя постоянное: модель + 4 последних знака MAC или серийного номера."""
    model = str(info.get("modelName") or f"Anycubic {info.get('modelId')}")
    m = re.search(r"((?:[0-9A-Fa-f]{2}[-:]){5}[0-9A-Fa-f]{2})", str(info.get("usn") or ""))
    uid = re.sub(r"[^0-9A-Za-z]", "", m.group(1) if m else str(info.get("cn") or info.get("usn") or ""))
    short = re.sub(r"[^0-9A-Za-z]", "", model.replace("Anycubic", ""))
    return f"{short}-{uid[-4:].upper() if uid else ip.rsplit('.', 1)[-1]}", model


def handshake(ip: str) -> dict:
    """Данные для подключения. Содержит секреты: не логировать!"""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.padding import PKCS7
    info = read_info(ip)
    if info.get("ctrlType") != "lan":
        raise LanModeOff()
    token = info["token"]
    ts, nonce = int(time.time() * 1000), "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(6))
    keyed = hashlib.md5(token[:16].encode()).hexdigest()
    q = urllib.parse.urlencode({
        "ts": ts, "nonce": nonce, "sign": hashlib.md5(f"{keyed}{ts}{nonce}".encode()).hexdigest(),
        "did": "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(32))})
    url = _with_host(info["ctrlInfoUrl"], ip)
    req = urllib.request.Request(url + ("&" if "?" in url else "?") + q, method="POST",
                                 headers={"Content-Type": "application/json"})
    with _NOPROXY.open(req, timeout=10) as r:
        ctrl = json.loads(r.read(200_000))
    if ctrl.get("code") != 200:
        raise Refused(ctrl.get("code"), str(ctrl.get("message") or "вход отклонён"))
    iv = ctrl["data"]["token"].encode()[:16].ljust(16, b"\0")
    dec = Cipher(algorithms.AES(token[16:32].encode()), modes.CBC(iv)).decryptor()
    un = PKCS7(128).unpadder()
    creds = json.loads(un.update(dec.update(base64.b64decode(ctrl["data"]["info"])) + dec.finalize()) + un.finalize())
    m = re.match(r"mqtts?://[^:/]+(?::(\d+))?", creds["broker"])
    creds["_port"] = int((m and m.group(1)) or 9883)
    creds["_info"] = info
    return creds


last_probe_error = ""


async def probe(ip: str, timeout: float = 5.0):
    """(имя, модель, включён ли LAN-режим) или None."""
    global last_probe_error
    last_probe_error = ""
    try:
        info = await asyncio.to_thread(read_info, ip, timeout)
        return (*identity(info, ip), info.get("ctrlType") == "lan")
    except Exception as e:
        last_probe_error = f"{type(e).__name__}: {e}"
        return None


# ---------- состояние ----------
def parse_ace(boxes) -> list:
    """[{"slot", "type", "color", "empty", "loaded"}] — по всем блокам ACE подряд."""
    res = []
    for n, b in enumerate(b for b in boxes or [] if isinstance(b, dict)):
        for s in b.get("slots") or []:
            c = s.get("color") or []
            if c and isinstance(c[0], (list, tuple)):
                c = c[0]
            res.append({"box": b.get("id", n), "index": int(_f(s.get("index"))), "slot": n * 4 + int(_f(s.get("index"))) + 1, "type": s.get("type") or "?",
                        "color": "#%02X%02X%02X" % tuple(int(_f(x)) & 255 for x in c[:3]) if len(c) >= 3 else "",
                        "empty": s.get("edit_status") == 2 or not s.get("type"),
                        "loaded": b.get("loaded_slot") == s.get("index") or s.get("status") == 5})
    return res


def material_of(text: str) -> str:
    """Материал из названия файла или слота: «Катушка_PETG_7h55m.gcode» → PETG."""
    parts = re.split(r"[^A-Z0-9]+", str(text).upper())
    return next((m for m in MATERIALS if m in parts), "")


def read_paints(path) -> list:
    """Какие пластики нужны файлу: [{"index", "type", "color": [r, g, b]}]. Читает весь файл — вызывать в потоке.

    Слайсер Anycubic пишет строку «; paint_info = [...]». Если её нет, считаем команды смены инструмента T0…T15."""
    import zipfile
    zf = zipfile.ZipFile(path) if zipfile.is_zipfile(path) else None
    try:
        inner = next((n for n in zf.namelist() if n.lower().endswith(".gcode")), None) if zf else None
        if zf and not inner:
            return []
        tools = set()
        with (zf.open(inner) if zf else open(path, "rb")) as f:
            for line in f:
                if line.startswith(b"; paint_info"):
                    try:
                        info = json.loads(line.split(b"=", 1)[1])
                        res = [{"index": int(p["paint_index"]), "type": str(p.get("material_type") or ""),
                                "color": [int(c) for c in (p.get("paint_color") or [255, 255, 255])[:3]]} for p in info]
                        if res:
                            return res
                    except (ValueError, KeyError, TypeError, IndexError):
                        pass
                elif line[:1] == b"T" and (m := re.match(rb"T(\d{1,2})\s*(;.*)?$", line.strip())) and int(m.group(1)) < 16:
                    tools.add(int(m.group(1)))
        return [{"index": i, "type": "", "color": [255, 255, 255]} for i in sorted(tools or {0})]
    finally:
        if zf:
            zf.close()


class AnycubicPrinter:
    kind = "anycubic"
    steps = (1, 10, 50)               # принтер принимает только целые миллиметры
    can_extrude = False               # команды «выдавить N мм» в LAN-режиме нет; с ACE есть подача и вытягивание
    can_download = False              # по сети принтер файлы не отдаёт (см. docs/anycubic-protocol.md)
    speed_modes = {1: "Тихо", 2: "Обычно", 3: "Быстро"}

    def __init__(self, ip: str, on_change=None):
        self.ip = ip
        self.on_change = on_change
        self.state = PrinterState()
        self.files: list = []
        self.fail_count = 0
        self.info: dict = {}               # последний полный отчёт о принтере
        self.job: dict = {}                # текущее задание
        self._seen_job = False             # печать шла, пока мы на связи: только тогда показываем «готово»
        self._cli = None
        self._creds = None
        self._task = None
        self._stop = False
        self._waiters: list = []           # [(тип, действие, future)]
        self._last_msg = 0.0
        self._light_type = None
        self._fitted = None                # ответ «что подключено»: {"camera": 1, "multiColorBox": 1, "udisk": 0}
        self._ace_known = False            # принтер уже ответил, есть ли у него ACE

    # ---------- соединение ----------
    def start(self):
        self._stop = False
        if not self._task or self._task.done():
            self._task = asyncio.get_event_loop().create_task(self._run())

    async def close(self):
        self._stop = True
        if self._task:
            self._task.cancel()
        await self._disconnect()

    def set_ip(self, ip: str):
        if ip != self.ip:
            log.info("Принтер %s: новый адрес %s → %s", self.state.hostname or "?", self.ip, ip)
            self.ip = ip
            self._last_msg = 0.0           # рабочий цикл увидит «тишину» и переподключится

    async def _run(self):
        delay = 2
        while not self._stop:
            try:
                await self._connect()
                self.fail_count, delay = 0, 2
                log.info("Подключён к %s", self.ip)
                await self._poll()
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.fail_count += 1
                note = "Включите LAN-режим на принтере" if isinstance(e, LanModeOff) else ""
                if self.state.note != note:
                    self.state.note = note
                    self._emit()
                log.info("%s: нет связи (%s: %s)", self.ip, type(e).__name__, e)
            await self._disconnect()
            if self.state.online:
                self.state.online, self.state.phase = False, "offline"
                self._emit()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def _connect(self):
        import paho.mqtt.client as mqtt
        loop = asyncio.get_running_loop()
        creds = self._creds = await asyncio.to_thread(handshake, self.ip)
        self.state.hostname, self.state.model = identity(creds["_info"], self.ip)
        path = f"{creds['_info']['modelId']}/{creds['deviceId']}"
        self._topic_in, self._topic_out = f"{PREFIX}/printer/public/{path}", f"{PREFIX}/web/printer/{path}"
        ready = loop.create_future()

        def connected(cli, _ud, _fl, rc, _pr=None):
            if not rc.is_failure:
                cli.subscribe(self._topic_in + "/#")

            def done():
                if not ready.done():
                    ready.set_exception(ConnectionError(f"вход отклонён: {rc}")) if rc.is_failure else ready.set_result(None)
            loop.call_soon_threadsafe(done)

        def message(_cli, _ud, msg):
            try:
                loop.call_soon_threadsafe(self._handle, msg.payload)
            except RuntimeError:           # приложение уже закрывается
                pass

        def lost(*_):
            def mark():
                if self._cli is cli:
                    self._last_msg = 0.0
            try:
                loop.call_soon_threadsafe(mark)
            except RuntimeError:
                pass

        cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="printhub-" + secrets.token_hex(6))
        cli.username_pw_set(creds["username"], creds["password"])
        # сертификат принтер выписывает себе сам, проверять его не по чему; связь при этом зашифрована
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        if creds.get("devicecrt") and creds.get("devicepk"):
            await asyncio.to_thread(self._load_cert, ctx, creds)
        cli.tls_set_context(ctx)
        cli.connect_timeout = 8
        cli.on_connect, cli.on_message, cli.on_disconnect = connected, message, lost
        self._cli = cli
        await asyncio.to_thread(cli.connect, self.ip, creds["_port"], 60)
        cli.loop_start()
        await asyncio.wait_for(ready, 15)
        self._last_msg = time.time()

    @staticmethod
    def _load_cert(ctx, creds):
        import os
        import tempfile
        names = []
        try:
            for key in ("devicecrt", "devicepk"):
                with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as f:
                    f.write(creds[key])
                    names.append(f.name)
            ctx.load_cert_chain(*names)
        finally:
            for n in names:
                os.unlink(n)

    async def _disconnect(self):
        cli, self._cli = self._cli, None
        for *_, fut in self._waiters:
            if not fut.done():
                fut.set_exception(ConnectionError("Нет связи с принтером"))
        self._waiters.clear()
        if cli:
            def stop():
                try:
                    cli.disconnect()
                    cli.loop_stop()
                except Exception:
                    pass
            await asyncio.to_thread(stop)

    async def _poll(self):
        """Принтер сам почти ничего не присылает — спрашиваем его."""
        slow = 0.0
        while not self._stop:
            now = time.time()
            if now - self._last_msg > 20:
                raise ConnectionError("принтер перестал отвечать")
            self._send("info", "query", {})
            if now - slow > 30:
                slow = now
                self._send("multiColorBox", "getInfo", {})
                self._send("light", "query", {})
                self._send("peripherie", "query", {})          # так это слово пишет сама прошивка
            await asyncio.sleep(2 if self._seen_job or self.state.nozzle > 50 else 4)

    # ---------- обмен ----------
    def _send(self, kind: str, action: str, data):
        if not self._cli:
            raise ConnectionError("Нет связи с принтером")
        self._cli.publish(f"{self._topic_out}/{kind}", json.dumps({
            "type": kind, "action": action, "timestamp": int(time.time() * 1000), "msgid": str(uuid.uuid4()), "data": data}))

    async def _ask(self, kind: str, action: str, data, timeout=8.0) -> dict:
        """Отправить и дождаться ответа. Отказ принтера → Refused, тишина → TimeoutError."""
        fut = asyncio.get_running_loop().create_future()
        item = (kind, action, fut)
        self._waiters.append(item)
        try:
            log.info("%s ← %s/%s", self.ip, kind, action)
            self._send(kind, action, data)
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise TimeoutError("принтер не подтвердил команду, проверьте его экран") from None
        finally:
            if item in self._waiters:
                self._waiters.remove(item)

    def _handle(self, payload: bytes):
        try:
            d = json.loads(payload.decode("utf-8", "replace"))
        except ValueError:
            return
        self._last_msg = time.time()
        if not isinstance(d, dict) or not d.get("type"):
            return
        kind, action, word = d["type"], d.get("action"), str(d.get("state") or "")
        code = int(_f(d.get("code"), 200))
        failed = word == "failed"
        for item in [w for w in self._waiters if w[0] == kind and w[1] == action]:
            self._waiters.remove(item)
            if not item[2].done():
                item[2].set_exception(Refused(code, str(d.get("msg") or ""))) if failed else item[2].set_result(d)
        data = d.get("data") if isinstance(d.get("data"), dict) else {}
        if kind == "info" and data:
            self.info = data
            self._recompute()
        elif kind == "print" and word in JOB_WORDS and not (failed and action != "start" and not self._seen_job):
            if failed and not self._seen_job:
                return                                # отказ начать печать — о нём сообщит сама команда
            self.job["state"] = word
            self.state.error = code if failed else 0
            self._apply_phase(word)
            self._emit()
        elif kind == "multiColorBox" and action == "getInfo" and not failed:
            self._ace_known = True
            self.state.ace = parse_ace(data.get("multi_color_box"))
        elif kind == "axis" and isinstance(data.get("coordinates"), dict):
            c = data["coordinates"]
            self.state.pos = tuple(_f(c.get(k)) for k in "xyz")
        elif kind == "peripherie" and data and not failed:
            self._fitted = data
        elif kind == "light" and action == "query" and not failed:
            lights = data.get("lights") or []
            self._light_type = lights[0].get("type") if lights else None
            self.state.light = int(_f(lights[0].get("status"))) if lights else -1

    def _apply_phase(self, word: str, paused=False):
        s = self.state
        if word in STOPPING:
            s.phase = "stopping"
        elif word == "failed":
            s.phase = "error"
        elif word == "finished":
            s.phase = "finished"
        elif paused or word in PAUSED:
            s.phase = "paused"
        else:
            s.phase = "prepare" if word in PREPARING else "printing"
        if s.phase in ("prepare", "printing", "paused"):
            self._seen_job = True

    def _recompute(self):
        d, s = self.info, self.state
        s.online, s.note, s.model = True, "", d.get("model") or s.model
        t = d.get("temp") or {}
        s.nozzle, s.nozzle_target = _f(t.get("curr_nozzle_temp")), _f(t.get("target_nozzle_temp"))
        s.bed, s.bed_target = _f(t.get("curr_hotbed_temp")), _f(t.get("target_hotbed_temp"))
        job, last = d.get("project"), d.get("last_project") or {}
        if isinstance(job, dict) and job:
            self.job = dict(job)
            self._fill_job(job)
            s.error = 0
            self._apply_phase(str(job.get("state") or "printing"), paused=job.get("pause") == 1)
        elif self._seen_job:
            # задание исчезло: смотрим, чем оно кончилось
            if s.phase == "finished" or str(last.get("state")) == "finished":
                self._fill_job(last)
                s.phase, s.progress, s.left_s, self._seen_job = "finished", 1.0, 0, False
            elif s.phase != "stopping":
                s.phase = "stopping"                  # один шаг «остановка», чтобы не показать «готово»
            else:
                s.phase, self._seen_job = "idle", False
        elif s.phase != "finished" or d.get("state") != "free":
            s.phase = "idle" if d.get("state") in ("free", None) else "prepare"
            self.job = {}
        s.modules = self._modules()
        s.speed = int(_f(d.get("print_speed_mode"), 2)) or 2
        s.fans = {"model": int(_f(d.get("fan_speed_pct")))}
        s.updated = time.time()
        self._emit()

    def _modules(self) -> dict:
        m, fit = {}, self._fitted
        # адрес видео принтер сообщает и без камеры, поэтому главнее ответ «что подключено»
        if _f(fit.get("camera")) == 1 if fit and "camera" in fit else (self.info.get("urls") or {}).get("rtspUrl"):
            m["camera"] = True
        if self._light_type is not None:
            m["light"] = int(self.state.light == 1)
        if fit and _f(fit.get("udisk")) == 1:
            m["usb"] = True
        return m

    def _fill_job(self, j: dict):
        s = self.state
        s.progress = max(0.0, min(1.0, _f(j.get("progress")) / 100))
        s.left_s, s.job_s = int(_f(j.get("remain_time")) * 60), int(_f(j.get("print_time")) * 60)   # принтер считает в минутах
        s.file = str(j.get("filename") or "").rsplit("/", 1)[-1]
        s.layer, s.total_layers = int(_f(j.get("curr_layer"))), int(_f(j.get("total_layers")))

    def _emit(self):
        if self.on_change:
            try:
                self.on_change(self.state)
            except Exception:
                log.exception("Ошибка в обработчике состояния")

    # ---------- команды ----------
    async def _job_cmd(self, action: str):
        await self._job_cmd_with(action, {})

    async def _job_cmd_with(self, action: str, extra: dict):
        """Номер задания у локальной печати бывает 0 — тогда принтер ждёт «-1». Повтор безопасен: только после отказа."""
        num = int(_f(self.job.get("task_id"), -1))
        ids = [str(num), "-1"] if num > 0 else ["-1"]
        for i, task in enumerate(ids):
            try:
                await self._ask("print", action, {"taskid": task, **extra})
                return
            except Refused:
                if i == len(ids) - 1:
                    raise

    async def pause(self):
        await self._job_cmd("pause")

    async def resume(self):
        await self._job_cmd("resume")

    async def stop(self):
        await self._job_cmd("stop")

    async def set_light(self, on: bool):
        # принтер не назвал лампу, но человек уверен, что она есть: пробуем обычный номер
        kind = 3 if self._light_type is None else self._light_type
        await self._ask("light", "control", {"type": kind, "status": int(on), "brightness": 100 if on else 0})
        self.state.light = int(on)

    # ---------- ручное управление ----------
    async def poll_manual(self):
        self._send("axis", "query", {})

    async def _move(self, axis: int, kind: int, mm: int, timeout: float):
        try:
            await self._ask("axis", "move", {"axis": axis, "move_type": kind, "distance": mm}, timeout)
        except Refused as e:
            raise RuntimeError("принтер не сдвинулся: это край или сначала нужен хоуминг" if kind != 2 else str(e)) from None

    async def home(self):
        self.state.homed, self.state.homing = "", True
        try:
            await self._move(4, 2, 0, 90)          # X и Y вместе
            await self._move(3, 2, 0, 180)
            self.state.homed = "XYZ"
        finally:
            self.state.homing = False
            await self.poll_manual()

    async def jog(self, axis: str, mm: float):
        await self._move("XYZ".index(axis) + 1, 1 if mm > 0 else 0, abs(int(mm)), abs(mm) / 5 + 10)
        await self.poll_manual()

    async def motors_off(self):
        await self._ask("axis", "turnOff", None)
        self.state.homed = ""

    async def _heat(self, kind: int, nozzle: int, bed: int):
        try:                                       # tempature — так это слово пишет сама прошивка
            await self._ask("tempature", "set", {"type": kind, "target_nozzle_temp": nozzle, "target_hotbed_temp": bed}, 5)
        except (Refused, TimeoutError):            # другой вид той же команды; повтор здесь безопасен
            key, val = ("target_nozzle_temp", nozzle) if kind == 0 else ("target_hotbed_temp", bed)
            await self._ask("print", "update", {"taskid": "-1", "settings": {key: val}}, 5)

    async def set_nozzle(self, t: int):
        await self._heat(0, int(t), 0)

    async def set_bed(self, t: int):
        await self._heat(1, 0, int(t))

    async def set_fan(self, name: str, pct: int):
        await self._ask("fan", "setSpeed", {"fan_speed_pct": int(pct)}, 5)

    async def set_speed(self, v: int):
        await self._job_cmd_with("update", {"settings": {"print_speed_mode": int(v)}})

    async def ace_feed(self, slot: int, kind: int):
        """kind: 1 — подать, 2 — вытянуть, 3 — остановить подачу."""
        a = next((a for a in self.state.ace if a["slot"] == slot), None)
        if not a:
            raise RuntimeError("такого слота нет")
        await self._ask("multiColorBox", "feedFilament", {"multi_color_box": [
            {"id": a["box"], "feed_status": {"slot_index": a["index"], "type": kind}}]}, 15)

    async def refresh_files(self, timeout=10.0) -> list:
        d = await self._ask("file", "listLocal", {"path": "/", "keyword": "", "page_num": 1, "page_size": 100}, timeout)
        recs = (d.get("data") or {}).get("records") or []
        self.files = [{"name": r["filename"], "size": int(_f(r.get("size"))), "layer_h": 0}
                      for r in recs if isinstance(r, dict) and r.get("filename") and not r.get("is_dir")]
        return self.files

    async def picture(self, name: str) -> bytes | None:
        """Картинка модели: принтер хранит её рядом с файлом. None — у этого файла её нет."""
        d = (await self._ask("file", "fileDetails", {"root": "local", "filename": name}, 10)).get("data") or {}
        if d.get("filename") not in (None, name):
            raise RuntimeError("принтер ответил про другой файл")
        info = d.get("file_details") if isinstance(d.get("file_details"), dict) else {}
        return previews.from_base64(info.get("png_image")) or previews.from_base64(info.get("thumbnail"))

    def _ams(self, slots) -> dict:
        """slots: [(пластик файла из read_paints, номер слота ACE с 1)]."""
        if not self._ace_known:
            raise RuntimeError("принтер ещё не сообщил про ACE, попробуйте через несколько секунд")
        if not self.state.ace:
            return {"use_ams": False, "ams_box_mapping": []}
        if not slots:
            raise RuntimeError("не выбран слот ACE")
        by_num, mapping = {a["slot"]: a for a in self.state.ace}, []
        for paint, num in slots:
            a = by_num.get(num)
            if not a or a["empty"]:
                raise RuntimeError(f"слот {num} пустой")
            rgb = [int(a["color"][i:i + 2], 16) for i in (1, 3, 5)] if a["color"] else [255, 255, 255]
            mapping.append({"paint_index": paint["index"], "ams_index": num - 1, "paint_color": paint["color"],
                            "ams_color": rgb, "material_type": a["type"]})
        return {"use_ams": True, "ams_box_mapping": mapping}

    async def start_print(self, filename: str, slots=None):
        if self.state.phase not in ("idle", "finished"):
            raise RuntimeError("принтер занят")
        ams = self._ams(slots)
        base = {"taskid": "-1", "filename": filename, "filepath": "/", "filetype": 1, "file_key": "", "file_name": "",
                "project_type": 1, "ams_settings": ams}
        # Прошивки отличаются. Другой вид команды пробуем ТОЛЬКО после явного отказа: при тишине печать могла начаться.
        forms = [{**base, "task_settings": {"ai_detect": 0, "camera_timelapse": 0, "auto_leveling": 1}},
                 {**base, "task_settings": {"ai_detect": 0, "camera_timelapse": 0}}]
        if not ams["use_ams"]:             # с ACE так нельзя: принтер сам решил бы, какой пластик взять
            forms.append({"taskid": "-1", "filename": filename, "filetype": 1})
        for i, data in enumerate(forms):
            try:
                await self._ask("print", "start", data, 20)
                log.info("%s: печать принята (вид команды %d)", self.ip, i + 1)
                return
            except Refused as e:
                log.warning("%s: запуск, вид команды %d: отказ %s", self.ip, i + 1, e.code)
                if e.code not in (10110, 10112, 10115) or i == len(forms) - 1:
                    raise

    async def upload(self, local_path: str) -> str:
        path = Path(local_path)
        url = (self.info.get("urls") or {}).get("fileUploadurl")
        if not url:
            raise ConnectionError("принтер ещё не сообщил адрес для загрузки, попробуйте через несколько секунд")

        def _do():
            b = uuid.uuid4().hex
            head = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
                    f"Content-Type: application/octet-stream\r\n\r\n").encode("utf-8")
            req = urllib.request.Request(_with_host(url, self.ip), data=head + path.read_bytes() + f"\r\n--{b}--\r\n".encode(),
                                         method="POST", headers={"Content-Type": f"multipart/form-data; boundary={b}"})
            try:
                with _NOPROXY.open(req, timeout=900) as r:
                    return r.read(2000)
            except urllib.error.HTTPError as e:       # адрес с ключом в текст ошибки не попадает
                raise IOError(f"принтер ответил {e.code}") from None

        log.info("%s: загрузка %s (%d байт)", self.ip, path.name, path.stat().st_size)
        resp = await asyncio.to_thread(_do)
        try:
            d = json.loads(resp)
        except ValueError:
            d = {}
        code = int(_f(d.get("code"), 200)) if isinstance(d, dict) else 200
        if code not in (0, 200):
            raise Refused(code, str(d.get("message") or d.get("msg") or ""))
        return path.name

    async def start_camera(self):
        """Попросить принтер включить видео. Ответ не обязателен: поток мог уже идти."""
        try:
            await self._ask("video", "startCapture", {}, 5)
        except Exception as e:
            log.info("%s: включение камеры: %s", self.ip, e)
        url = (self.info.get("urls") or {}).get("rtspUrl") or f"http://{self.ip}:18088/flv"
        return _with_host(url, self.ip)
