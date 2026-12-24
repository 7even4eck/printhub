# -*- coding: utf-8 -*-
"""Видео камеры прямо в окне PrintHub.

Путь видео:  принтер → go2rtc (WebRTC) → этот модуль (расшифровка H264) → кадры RGBA → ft.RawImage

Kobra (Anycubic) отдаёт обычный поток FLV, для него go2rtc не нужна (FlvPlayer).

go2rtc (github.com/AlexxIT/go2rtc, MIT) скачивается один раз при первом открытии камеры, контрольная
сумма проверяется. Запрос к камере go2rtc отправляет не напрямую, а через CameraServer (camera.py):
он исправляет ответ принтера, иначе go2rtc выбрасывает видео. Программа запускается только на время
просмотра, слушает только 127.0.0.1, закрыта паролем, и включена в ней одна функция — выдача видео.
"""
import atexit
import base64
import hashlib
import io
import json
import logging
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile

from .paths import data_dir

log = logging.getLogger(__name__)
VERSION = "v1.9.14"
BASE = f"https://github.com/AlexxIT/go2rtc/releases/download/{VERSION}/"
# платформа → (файл на GitHub, SHA-256)
BUILDS = {
    "win32": ("go2rtc_win64.zip", "dd4167d75cb04abe618855b7c71f8658bd009f60c1a71835d134d2c11c939907"),
    "linux": ("go2rtc_linux_amd64", "32d616af226bd731678ffde328b94cfb94e30339bfefc469cfb76323144615a6"),
}
MAX_W = 1280          # в окно отдаём не больше 1280 точек по ширине: картинка чёткая, процессор свободен
_NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_install_lock = threading.Lock()


def go2rtc_path():
    return data_dir() / "bin" / (f"go2rtc_{VERSION}" + (".exe" if sys.platform == "win32" else ""))


def ensure_go2rtc():
    """Путь к go2rtc; если её ещё нет — скачать с официальной страницы и проверить."""
    exe = go2rtc_path()
    with _install_lock:
        if exe.exists():
            return exe
        if sys.platform not in BUILDS:
            raise RuntimeError("Для этой системы модуля камеры нет")
        name, sha = BUILDS[sys.platform]
        log.info("Скачиваю go2rtc %s", VERSION)
        with urllib.request.urlopen(BASE + name, timeout=60) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != sha:
            raise RuntimeError("Модуль камеры скачался с ошибкой, попробуйте ещё раз")
        if name.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                data = z.read(next(n for n in z.namelist() if n.lower().endswith(".exe")))
        exe.parent.mkdir(parents=True, exist_ok=True)
        tmp = exe.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.chmod(0o755)
        tmp.replace(exe)
        return exe


def _read_exact(r, n):
    buf = b""
    while len(buf) < n:
        part = r.read(n - len(buf))
        if not part:
            raise EOFError("поток закончился")
        buf += part
    return buf


def h264_packets(r):
    """Кадры H264 (Annex B) из потокового MP4. Разбираем сами: обычный разбор копит секунды видео «про запас»."""
    start, params = b"\x00\x00\x00\x01", b""
    while True:
        head = _read_exact(r, 8)
        size, kind = int.from_bytes(head[:4], "big"), head[4:]
        if not 8 <= size <= 50_000_000:
            raise ValueError(f"непонятный блок видео {kind!r}")
        body = _read_exact(r, size - 8)
        if kind == b"moov":
            i = body.find(b"avcC")
            if i < 0:
                raise ValueError("в потоке нет H264")
            i += 4 + 5                                   # версия, профиль, уровень, длина
            for mask in (0x1F, 0xFF):                    # наборы SPS, затем PPS
                count = body[i] & mask
                i += 1
                for _ in range(count):
                    n = int.from_bytes(body[i:i + 2], "big")
                    params += start + body[i + 2:i + 2 + n]
                    i += 2 + n
        elif kind == b"mdat":
            out, i, key = b"", 0, False
            while i + 4 <= len(body):
                n = int.from_bytes(body[i:i + 4], "big")
                nal = body[i + 4:i + 4 + n]
                key = key or (nal and nal[0] & 0x1F == 5)
                out += start + nal
                i += 4 + n
            if out:
                yield params + out if key else out


class CameraPlayer:
    """Один просмотр: go2rtc + расшифровка в отдельном потоке. Свежий кадр всегда в self.frame."""
    needs_go2rtc = True
    log_details = True

    def __init__(self, relay_url: str):
        self.relay_url = relay_url
        self.status = "Подключаюсь к камере…"   # текст поверх видео ("" — видео идёт)
        self.failures = 0
        self.frame = None                        # последний кадр (полный размер)
        self.rgba = None                         # (номер, ширина, высота, пиксели) для показа
        self.count = 0
        self._stop = threading.Event()
        self._proc = None
        self._resp = None
        self._lock = threading.Lock()
        atexit.register(self.close)
        threading.Thread(target=self._run, daemon=True).start()

    def close(self):
        self._stop.set()
        self._kill()
        atexit.unregister(self.close)

    def _kill(self):
        with self._lock:
            proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.kill()                          # поток чтения сам завершится: соединение оборвётся
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                pass

    def _run(self):
        wait = 3
        while not self._stop.is_set():
            began, first = time.time(), self.count
            try:
                self._prepare_and_play()
            except Exception as e:
                if self._stop.is_set():
                    break
                # адрес своей камеры может содержать пароль — в журнал его не пишем
                log.warning("Камера: %s: %s", type(e).__name__, e if self.log_details else "подробности скрыты")
            finally:
                self._kill()
            if self._stop.is_set():
                break
            got = self.count > first
            self.failures = 0 if got else self.failures + 1
            if got and time.time() - began > 60:
                wait = 3
            if self.needs_go2rtc and not go2rtc_path().exists():
                text = "Не удалось скачать модуль камеры. Проверьте интернет и антивирус"
            else:
                text = "Видео прервалось" if got else "Камера не прислала видео"
            self.status = f"{text}. Повторю через {wait} с…"
            self._stop.wait(wait)
            wait = min(30, wait * 2)

    def _prepare_and_play(self):
        if not go2rtc_path().exists():
            self.status = "Скачиваю модуль камеры (7 МБ, один раз)…"
        exe = ensure_go2rtc()
        self.status = "Подключаюсь к камере…"
        self._session(exe)

    def _session(self, exe):
        import av
        with socket.socket() as s:                # свободный порт
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        password = secrets.token_urlsafe(16)
        cfg = {
            "api": {"listen": f"127.0.0.1:{port}", "username": "printhub", "password": password,
                    "local_auth": True, "allow_paths": ["/api/stream.mp4"]},
            "rtsp": {"listen": ""}, "rtmp": {"listen": ""}, "srtp": {"listen": ""},
            "webrtc": {"listen": "", "ice_servers": []},      # только локальная сеть
            "log": {"level": "warn"},
            "streams": {"p": f"webrtc:{self.relay_url}#format=creality"},
        }
        with self._lock:
            if self._stop.is_set():
                return
            self._proc = subprocess.Popen(
                [str(exe), "-config", json.dumps(cfg)], cwd=str(exe.parent), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=0x08000000 if sys.platform == "win32" else 0)
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/stream.mp4?src=p", headers={
            "Authorization": "Basic " + base64.b64encode(f"printhub:{password}".encode()).decode()})
        end = time.time() + 8
        while True:                               # ждём, пока программа запустится
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                if self._stop.is_set() or time.time() > end or (self._proc and self._proc.poll() is not None):
                    raise RuntimeError("модуль камеры не запустился")
                time.sleep(0.1)
        codec = av.CodecContext.create("h264", "r")
        codec.thread_type = "NONE"                # многопоточность добавила бы задержку
        with _NOPROXY.open(req, timeout=12) as r:
            for data in h264_packets(r):
                if self._stop.is_set():
                    return
                try:
                    frames = codec.decode(av.Packet(data))
                except av.FFmpegError as e:       # битый кадр — ждём следующий
                    log.debug("Кадр пропущен: %s", e)
                    continue
                for f in frames:
                    self._show(f)

    def _show(self, f):
        w = min(MAX_W, f.width)
        h = f.height * w // f.width // 2 * 2
        img = f.reformat(width=w, height=h, format="rgba")
        plane, row = img.planes[0], w * 4
        raw = bytes(plane)
        if plane.line_size != row:                # убрать выравнивание строк
            raw = b"".join(raw[i * plane.line_size:i * plane.line_size + row] for i in range(h))
        if not self.count:
            log.info("Камера: видео пошло %s×%s", f.width, f.height)
        self.count += 1
        self.frame, self.rgba, self.status = f, (self.count, w, h, raw), ""


class _Live:
    """Отдаёт столько данных, сколько уже пришло, а не ждёт полного куска: иначе видео отстаёт на секунды."""

    def __init__(self, resp):
        self.resp = resp

    def read(self, n=-1):
        return self.resp.read1(n)


class FlvPlayer(CameraPlayer):
    """Камера Kobra: обычный HTTP-поток FLV. get_url() просит принтер включить видео и возвращает адрес."""
    needs_go2rtc = False

    def __init__(self, get_url):
        self.get_url = get_url
        super().__init__("")

    def _kill(self):
        resp, self._resp = getattr(self, "_resp", None), None
        if resp:
            try:
                resp.close()
            except Exception:
                pass

    def _prepare_and_play(self):
        import av
        self.status = "Подключаюсь к камере…"
        url = self.get_url()
        self._resp = r = _NOPROXY.open(url, timeout=12)
        # маленькая «разведка» потока вместо стандартных 5 секунд, чтобы картинка появилась сразу
        with av.open(_Live(r), format="flv", options={"fflags": "nobuffer", "probesize": "65536", "analyzeduration": "200000"}) as c:
            st = c.streams.video[0]
            st.codec_context.thread_type = "NONE"
            for pkt in c.demux(st):
                if self._stop.is_set():
                    return
                try:
                    frames = pkt.decode()
                except av.FFmpegError as e:
                    log.debug("Кадр пропущен: %s", e)
                    continue
                for f in frames:
                    self._show(f)
        raise EOFError("поток закончился")


class UrlPlayer(CameraPlayer):
    """Своя камера по адресу: RTSP, MJPEG, FLV, HLS — всё, что понимает FFmpeg."""
    needs_go2rtc = False
    log_details = False

    def __init__(self, url):
        self.url = url
        super().__init__("")

    def _kill(self):
        pass                                    # поток сам выйдет: чтение ограничено 10 секундами

    def _prepare_and_play(self):
        import av
        self.status = "Подключаюсь к камере…"
        opts = {"fflags": "nobuffer", "flags": "low_delay"}
        if self.url.lower().startswith("rtsp"):
            opts["rtsp_transport"] = "tcp"
        with av.open(self.url, options=opts, timeout=(10, 10)) as c:
            st = c.streams.video[0]
            st.codec_context.thread_type = "NONE"
            for f in c.decode(st):
                if self._stop.is_set():
                    return
                self._show(f)
        raise EOFError("поток закончился")
