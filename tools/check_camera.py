# -*- coding: utf-8 -*-
"""Проверка камеры Creality K1 Max / K1C (новые прошивки, WebRTC на порту 8000). Только чтение.

Как это устроено (так же делает веб-интерфейс принтера и интеграция ha_creality_ws):
  1. Создаём WebRTC-«предложение» только на приём видео.
  2. Отправляем его POST-запросом на http://IP:8000/call/webrtc_local:
     тело = base64( JSON {"type":"offer","sdp": ...} ), Content-Type: plain/text.
  3. Принтер отвечает base64( JSON {"type":"answer","sdp": ...} ) и начинает слать видео.
Скрипт 15 секунд принимает видео, сохраняет 3 кадра и пишет разрешение и частоту кадров.
Если порт 8000 закрыт, пробует старую MJPEG-камеру на порту 8080.
"""
import asyncio
import base64
import datetime
import json
import os
import socket
import time
import urllib.request
import warnings

warnings.filterwarnings("ignore")
log = []
NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def out(s=""):
    print(s)
    log.append(str(s))


def port_open(ip, port, t=2.0):
    try:
        with socket.create_connection((ip, port), timeout=t):
            return True
    except OSError:
        return False


def signal(ip, offer_sdp):
    body = base64.b64encode(json.dumps({"type": "offer", "sdp": offer_sdp}, separators=(",", ":")).encode()).decode()
    origin = f"http://{ip}:8000"
    req = urllib.request.Request(f"{origin}/call/webrtc_local", data=body.encode(), method="POST", headers={
        "Accept": "*/*", "Content-Type": "plain/text", "Origin": origin, "Referer": origin + "/"})
    with NOPROXY.open(req, timeout=10) as r:
        payload = r.read().decode("utf-8", "ignore").strip()
    if payload.startswith("v=0"):
        return payload
    return json.loads(base64.b64decode(payload).decode("utf-8", "ignore"))["sdp"]


H264_FMTP = "level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=42e01f"


def fix_answer(sdp):
    """Принтер отвечает H264 с профилем, который aiortc не принимает (он знает только «baseline»).
    Сам декодер (FFmpeg) показывает любой профиль, поэтому подменяем только строку параметров."""
    lines = sdp.replace("\r\n", "\n").split("\n")
    h264 = {ln.split(":", 1)[1].split()[0] for ln in lines if ln.startswith("a=rtpmap:") and "H264/" in ln.upper()}
    out_lines, have = [], set()
    for ln in lines:
        if ln.startswith("a=fmtp:") and ln[7:].split()[0] in h264:
            pt = ln[7:].split()[0]
            have.add(pt)
            ln = f"a=fmtp:{pt} {H264_FMTP}"
        out_lines.append(ln)
    for pt in h264 - have:                       # параметров не было — добавляем сразу после rtpmap
        i = next(i for i, ln in enumerate(out_lines) if ln.startswith(f"a=rtpmap:{pt} "))
        out_lines.insert(i + 1, f"a=fmtp:{pt} {H264_FMTP}")
    return "\r\n".join(ln for ln in out_lines if ln) + "\r\n"


async def webrtc(ip, tag, seconds=15):
    from aiortc import RTCPeerConnection, RTCSessionDescription, RTCConfiguration
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))      # только локальная сеть, без внешних серверов
    pc.addTransceiver("video", direction="recvonly")
    got = {"frames": 0, "size": None, "saved": 0, "first": None}
    done = asyncio.Event()

    @pc.on("track")
    def on_track(track):
        out(f"  ✓ Принтер начал передавать видео ({track.kind})")

        async def reader():
            while not done.is_set():
                try:
                    frame = await asyncio.wait_for(track.recv(), 5)
                except Exception as e:
                    out(f"  ✗ Видео прервалось: {type(e).__name__}")
                    break
                got["frames"] += 1
                got["first"] = got["first"] or time.time()
                got["size"] = (frame.width, frame.height)
                if got["saved"] < 3 and got["frames"] in (5, 60, 150):
                    fn = f"camera_{tag}_{got['saved'] + 1}.jpg"
                    frame.to_image().save(fn, quality=90)
                    got["saved"] += 1
                    out(f"  ✓ Кадр сохранён: {fn} ({frame.width}×{frame.height})")
        asyncio.ensure_future(reader())

    @pc.on("connectionstatechange")
    async def on_state():
        out(f"  соединение: {pc.connectionState}")

    await pc.setLocalDescription(await pc.createOffer())
    out("  Отправляю запрос камере…")
    try:
        answer = await asyncio.to_thread(signal, ip, pc.localDescription.sdp)
    except Exception as e:
        out(f"  ✗ Принтер не принял запрос: {type(e).__name__}: {e}")
        await pc.close()
        return False
    codec = next((ln.split(" ", 1)[1] for ln in answer.splitlines() if ln.startswith("a=rtpmap:")), "?")
    out(f"  ✓ Ответ получен, кодек видео: {codec}")
    out("  Параметры видео от принтера: " + "; ".join(ln for ln in answer.splitlines() if ln.startswith(("a=rtpmap", "a=fmtp"))))
    open(f"camera_raw_{tag}.txt", "w", encoding="utf-8").write(answer)
    try:
        await pc.setRemoteDescription(RTCSessionDescription(fix_answer(answer), "answer"))
    except Exception as e:
        out(f"  ✗ Не удалось принять параметры видео: {type(e).__name__}: {e}")
        await pc.close()
        return False
    await asyncio.sleep(seconds)
    done.set()
    if got["frames"]:
        dur = max(0.1, time.time() - got["first"])
        out(f"  Итог: {got['frames']} кадров за {dur:.0f} с ≈ {got['frames'] / dur:.1f} кадр/с, разрешение {got['size'][0]}×{got['size'][1]}")
    else:
        out("  ✗ Видео так и не пришло (соединение не установилось)")
    await pc.close()
    return got["frames"] > 0


def mjpeg(ip, tag):
    try:
        with NOPROXY.open(f"http://{ip}:8080/?action=snapshot", timeout=5) as r:
            data = r.read()
        if data.startswith(b"\xff\xd8"):
            fn = f"camera_{tag}_mjpeg.jpg"
            open(fn, "wb").write(data)
            out(f"  ✓ Кадр MJPEG сохранён: {fn}")
            return True
    except Exception as e:
        out(f"  ✗ MJPEG: {type(e).__name__}")
    return False


def main():
    last = "last_ip.txt"
    default = open(last).read().strip() if os.path.exists(last) else ""
    ip = input(f"IP принтера с камерой{f' [{default}]' if default else ''}: ").strip() or default
    open(last, "w").write(ip)
    tag = ip.replace(".", "_")
    out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  Принтер: {ip}")
    for port, name in [(8000, "WebRTC"), (8080, "MJPEG")]:
        out(f"  порт {port}: {'открыт' if port_open(ip, port) else 'закрыт'} ({name})")
    try:
        if port_open(ip, 8000):
            out("\n--- WebRTC (порт 8000) ---")
            asyncio.run(webrtc(ip, tag))
        elif port_open(ip, 8080):
            out("\n--- MJPEG (порт 8080) ---")
            mjpeg(ip, tag)
        else:
            out("Камера не найдена: порты 8000 и 8080 закрыты.")
    except ImportError:
        out("✗ Не установлен компонент aiortc. Запускайте через check_camera.bat.")
    except Exception as e:
        out(f"✗ Неожиданная ошибка: {type(e).__name__}: {e}")
    finally:
        open(f"camera_result_{tag}.txt", "w", encoding="utf-8").write("\n".join(log))
        print(f"\nГотово. Пришлите camera_result_{tag}.txt, camera_raw_{tag}.txt и картинки camera_{tag}_*.jpg")


if __name__ == "__main__":
    main()
