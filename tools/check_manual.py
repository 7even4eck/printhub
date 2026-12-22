# -*- coding: utf-8 -*-
"""Проверка камеры и ручного управления Creality (K1 / K1C / K1 Max / Ender-3 V3 KE), стоковая прошивка.

Часть 1 — камера: только чтение, можно запускать даже во время печати.
Часть 2 — ручное управление: хоуминг, движение, нагрев сопла, выдавить/втянуть 5 мм.
          Только на СВОБОДНОМ принтере, каждый шаг спрашивает разрешение. Ctrl+C = остудить и остановиться.
Команды отправляются через {"method":"set","params":{"gcodeCmd": "..."}} — так делает и интеграция ha_creality_ws.
"""
import datetime
import json
import os
import socket
import threading
import time
import urllib.request
import warnings

warnings.filterwarnings("ignore")
log, raw = [], []
NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def out(s=""):
    print(s)
    log.append(str(s))


def yes(q):
    return input(f"\n{q} (да/нет): ").strip().lower() in ("да", "д", "y", "yes", "lf")


# ---------------- часть 1: камера ----------------
def port_open(ip, port, t=2.0):
    try:
        with socket.create_connection((ip, port), timeout=t):
            return True
    except OSError:
        return False


def grab_mjpeg_frame(url, timeout=6):
    """Читает поток MJPEG и возвращает первый JPEG-кадр."""
    with NOPROXY.open(url, timeout=timeout) as r:
        buf = b""
        end = time.time() + timeout
        while time.time() < end and len(buf) < 3_000_000:
            chunk = r.read(4096)
            if not chunk:
                break
            buf += chunk
            a = buf.find(b"\xff\xd8")
            b = buf.find(b"\xff\xd9", a + 2)
            if a != -1 and b != -1:
                return buf[a:b + 2]
    return None


def camera_part(ip, tag):
    out("\n=== Часть 1: камера ===")
    for port, name in [(8000, "WebRTC (новые прошивки K1C / K1 Max)"), (8080, "MJPEG (старые прошивки)"),
                       (4408, "Fluidd/веб-камера (рут)"), (80, "веб")]:
        out(f"  порт {port:<5} {'✓ открыт ' if port_open(ip, port) else '✗ закрыт '} — {name}")
    saved = False
    for url in (f"http://{ip}:8080/?action=snapshot", f"http://{ip}:8080/?action=stream",
                f"http://{ip}:4408/webcam/?action=snapshot"):
        try:
            if "stream" in url:
                frame = grab_mjpeg_frame(url)
            else:
                with NOPROXY.open(url, timeout=5) as r:
                    frame = r.read()
                    if not frame.startswith(b"\xff\xd8"):
                        frame = None
            if frame:
                fn = f"camera_{tag}.jpg"
                open(fn, "wb").write(frame)
                out(f"  ✓ Кадр получен: {url.split('/?')[0]} → сохранён в {fn} ({len(frame) // 1024} КБ)")
                saved = True
                break
        except Exception as e:
            out(f"  ✗ {url.split('//')[1]}: {type(e).__name__}")
    if not saved and port_open(ip, 8000):
        try:
            req = urllib.request.Request(f"http://{ip}:8000/call/webrtc_local", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json"})
            with NOPROXY.open(req, timeout=5) as r:
                out(f"  WebRTC отвечает: HTTP {r.status} — камера работает по WebRTC (кадр возьмём в приложении)")
        except urllib.error.HTTPError as e:
            out(f"  WebRTC отвечает: HTTP {e.code} — камера работает по WebRTC (кадр возьмём в приложении)")
        except Exception as e:
            out(f"  ✗ WebRTC не ответил: {type(e).__name__}")
    if not saved and not port_open(ip, 8000):
        out("  Камера не найдена (у KE своей камеры нет — это нормально).")


# ---------------- часть 2: ручное управление ----------------
class Printer:
    def __init__(self, ip):
        from websockets.sync.client import connect
        self.ws = connect(f"ws://{ip}:9999", open_timeout=5, ping_interval=None, close_timeout=2, proxy=None)
        self.state = {}
        self.alive = True
        threading.Thread(target=self._rx, daemon=True).start()

    def _rx(self):
        while self.alive:
            try:
                msg = self.ws.recv()
            except Exception:
                self.alive = False
                break
            if msg == "ok":
                continue
            raw.append(msg if isinstance(msg, str) else repr(msg))
            try:
                d = json.loads(msg)
            except (ValueError, TypeError):
                continue
            if isinstance(d, dict):
                if d.get("ModeCode") == "heart_beat":
                    try:
                        self.ws.send("ok")
                    except Exception:
                        pass
                elif "retGcodeFileInfo" not in d and "historyList" not in d:
                    self.state.update(d)

    def set(self, **params):
        frame = json.dumps({"method": "set", "params": params})
        log.append(f">> {frame}")
        self.ws.send(frame)

    def g(self, *lines):
        for ln in lines:
            out(f"   G-code: {ln}")
            self.set(gcodeCmd=ln)
            time.sleep(0.4)

    def num(self, k):
        try:
            return float(self.state.get(k, 0))
        except (TypeError, ValueError):
            return 0.0

    def line(self):
        s = self.state
        return (f"state={s.get('state')} dev={s.get('deviceState')} сопло {self.num('nozzleTemp'):.0f}/{self.num('targetNozzleTemp'):.0f}° "
                f"стол {self.num('bedTemp0'):.0f}° хоуминг {s.get('autohome')} позиция {s.get('curPosition')}")

    def watch(self, sec, every=2):
        end = time.time() + sec
        while time.time() < end:
            out(f"   {datetime.datetime.now():%H:%M:%S}  {self.line()}")
            time.sleep(every)


def manual_part(ip):
    out("\n=== Часть 2: ручное управление ===")
    p = Printer(ip)
    time.sleep(3)
    out(f"Сейчас: {p.line()}")
    if str(p.state.get("deviceState")) == "1":
        out("✗ Принтер занят заданием — ручное управление проверяем только на свободном принтере.")
        return
    if not yes("Принтер свободен, на столе НИЧЕГО нет, пластик заправлен. Начинаем?"):
        out("Часть 2 пропущена.")
        return
    try:
        if yes("Шаг 1: хоуминг всех осей (G28)?"):
            p.g("G28")
            p.watch(40, 4)
            out(f"   Пользователь: хоуминг прошёл = {input('Принтер сделал хоуминг? (да/нет): ').strip()}")
        if yes("Шаг 2: сдвинуть голову: Z вверх на 10 мм, затем X и Y на 20 мм?"):
            before = p.state.get("curPosition")
            p.g("G91", "G1 Z10 F600", "G1 X20 Y20 F3000", "G90")
            p.watch(8, 2)
            out(f"   позиция была {before} → стала {p.state.get('curPosition')}")
            out(f"   Пользователь: двигался = {input('Голова сдвинулась? (да/нет): ').strip()}")
        if yes("Шаг 3: нагреть сопло до 200° (стол не греется)?"):
            p.set(nozzleTempControl=200)                       # «родная» команда Creality
            time.sleep(3)
            native = p.num("targetNozzleTemp") >= 199
            out(f"   родная команда nozzleTempControl: {'✓ работает' if native else '✗ не сработала, пробую G-code'}")
            if not native:
                p.g("M104 S200")
                time.sleep(3)
                out(f"   G-code M104: {'✓ работает' if p.num('targetNozzleTemp') >= 199 else '✗ не сработал'}")
            t0 = time.time()
            while p.num("targetNozzleTemp") >= 199 and time.time() - t0 < 240 and p.num("nozzleTemp") < 195:
                out(f"   {datetime.datetime.now():%H:%M:%S}  {p.line()}")
                time.sleep(5)
            out(f"   сопло {p.num('nozzleTemp'):.0f}°")
            if p.num("nozzleTemp") >= 190 and yes("Шаг 4: выдавить 5 мм пластика, затем втянуть 5 мм?"):
                p.g("M83", "G1 E5 F300")
                time.sleep(3)
                out(f"   Пользователь: выдавил = {input('Из сопла вышел пластик? (да/нет): ').strip()}")
                p.g("G1 E-5 F1800")
                time.sleep(2)
                out(f"   Пользователь: втянул = {input('Пруток втянулся (перестал течь)? (да/нет): ').strip()}")
    except KeyboardInterrupt:
        out("\nCtrl+C — останавливаюсь")
    finally:
        out("Остужаю сопло")
        try:
            p.set(nozzleTempControl=0)
            p.g("M104 S0")
            time.sleep(2)
            out(f"   цель сопла теперь {p.num('targetNozzleTemp'):.0f}°")
        except Exception as e:
            out(f"   ✗ не удалось отправить: {e}. Выключите нагрев на экране принтера!")
        p.alive = False


def main():
    last = "last_ip.txt"
    default = open(last).read().strip() if os.path.exists(last) else ""
    ip = input(f"IP принтера{f' [{default}]' if default else ''}: ").strip() or default
    open(last, "w").write(ip)
    tag = ip.replace(".", "_")
    out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  Принтер: {ip}")
    try:
        camera_part(ip, tag)
        if yes("Перейти к части 2 — ручное управление (двигает оси и греет сопло)?"):
            manual_part(ip)
    finally:
        open(f"manual_result_{tag}.txt", "w", encoding="utf-8").write("\n".join(log))
        open(f"manual_raw_{tag}.txt", "w", encoding="utf-8").write("\n".join(raw))
        print(f"\nГотово. Пришлите manual_result_{tag}.txt (и camera_{tag}.jpg, если появился).")


if __name__ == "__main__":
    main()
