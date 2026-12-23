# -*- coding: utf-8 -*-
"""Проверка камеры K1 Max / K1C через go2rtc. Только чтение, на печать не влияет.

go2rtc — открытая программа для камер (github.com/AlexxIT/go2rtc, лицензия MIT). В ней есть готовый
режим для камер Creality (#format=creality); через неё же камеру показывает интеграция ha_creality_ws.
Скрипт:
  1. один раз скачивает go2rtc с официальной страницы GitHub (≈10 МБ) в эту папку;
  2. запускает её только на этом компьютере (адрес 127.0.0.1), подключает к камере принтера;
  3. 8 секунд записывает видео в camera_<ip>.mp4 и сохраняет из него 3 кадра;
  4. закрывает go2rtc.
"""
import datetime
import io
import os
import platform
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile

VERSION = "v1.9.14"      # с этой версией камера K1C / K1 Max проверена автором ha_creality_ws
API = "http://127.0.0.1:1984"
NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
log = []


def out(s=""):
    print(s)
    log.append(str(s))


def get_go2rtc(version=VERSION):
    win = sys.platform == "win32"
    base = f"https://github.com/AlexxIT/go2rtc/releases/download/{version}/"
    exe = f"go2rtc_{version}" + (".exe" if win else "")
    if os.path.exists(exe):
        return os.path.abspath(exe)
    name = "go2rtc_win64.zip" if win else "go2rtc_linux_amd64"
    out(f"  Скачиваю go2rtc {version} с GitHub ({name})…")
    with urllib.request.urlopen(base + name, timeout=120) as r:      # через обычный интернет (и прокси, если есть)
        data = r.read()
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            # внутри архива файл называется go2rtc_windows_amd64.exe — берём любой .exe
            member = next((n for n in z.namelist() if n.lower().endswith(".exe")), None)
            if member is None:
                raise RuntimeError(f"в архиве нет программы, внутри: {z.namelist()}")
            with open(exe, "wb") as f:
                f.write(z.read(member))
    else:
        open(exe, "wb").write(data)
        os.chmod(exe, 0o755)
    out(f"  ✓ go2rtc скачана ({len(data) // 1024} КБ)")
    return os.path.abspath(exe)


def api(path, timeout=5):
    with NOPROXY.open(API + path, timeout=timeout) as r:
        return r.read()


def run(ip, version=VERSION):
    """Одна проверка: запустить go2rtc нужной версии, записать 8 секунд, вернуть True, если видео пришло."""
    tag = ip.replace(".", "_")
    logname = f"go2rtc_log_{tag}_{version}.txt"
    proc, size, stats = None, 0, {}
    try:
        exe = get_go2rtc(version)
        with open("go2rtc.yaml", "w", encoding="utf-8") as f:
            f.write("api:\n  listen: \"127.0.0.1:1984\"\n"
                    "rtsp:\n  listen: \"\"\n"
                    "rtmp:\n  listen: \"\"\n"
                    "webrtc:\n  listen: \"\"\n  ice_servers: []\n"       # без внешних серверов: только ваша сеть
                    "log:\n  level: info\n  webrtc: trace\n  streams: trace\n"
                    f"streams:\n  printer: webrtc:http://{ip}:8000/call/webrtc_local#format=creality\n")
        with open(logname, "w", encoding="utf-8", errors="replace") as glog:
            proc = subprocess.Popen([exe, "-config", "go2rtc.yaml"], stdout=glog, stderr=subprocess.STDOUT,
                                    creationflags=0x08000000 if sys.platform == "win32" else 0)
        for _ in range(50):
            try:
                api("/api")
                break
            except Exception:
                time.sleep(0.2)
        else:
            out(f"  ✗ go2rtc не запустилась (см. {logname})")
            return False
        out(f"  ✓ go2rtc {version} запущена, записываю 8 секунд…")

        def watch():                                  # состояние снимаем, пока соединение ещё живо
            for _ in range(9):
                time.sleep(1.5)
                try:
                    stats["last"] = api("/api/streams?src=printer").decode("utf-8", "replace")
                except Exception:
                    return
        threading.Thread(target=watch, daemon=True).start()
        mp4 = f"camera_{tag}.mp4"
        t0 = time.time()
        try:
            with NOPROXY.open(API + "/api/stream.mp4?src=printer", timeout=15) as r, open(mp4, "wb") as f:
                while time.time() - t0 < 8:
                    chunk = r.read1(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    size += len(chunk)
        except Exception as e:
            out(f"  ✗ Видео не пошло: {type(e).__name__}: {e}")
        out(f"  Получено видео: {size // 1024} КБ")
        out(f"  Состояние: {' '.join(stats.get('last', 'нет данных').split())[:1500]}")
        if size > 10000:
            frames(mp4, tag)
    except Exception as e:
        out(f"  ✗ Ошибка: {type(e).__name__}: {e}")
    finally:
        if proc:
            proc.terminate()
            try:
                proc.wait(5)
            except Exception:
                proc.kill()
    return size > 10000


def main():
    last = "last_ip.txt"
    default = open(last).read().strip() if os.path.exists(last) else ""
    ip = input(f"IP принтера с камерой{f' [{default}]' if default else ''}: ").strip() or default
    open(last, "w").write(ip)
    tag = ip.replace(".", "_")
    out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  Принтер: {ip}  ({platform.platform()})")
    run(ip)
    open(f"go2rtc_result_{tag}.txt", "w", encoding="utf-8").write("\n".join(log))
    print(f"\nГотово. Пришлите go2rtc_result_{tag}.txt, go2rtc_log_{tag}_*.txt и картинки camera_{tag}_*.jpg")


def frames(mp4, tag):
    try:
        import av
    except ImportError:
        out("  (компонент av не установлен — кадры не сохранены, но видео записано)")
        return
    try:
        with av.open(mp4) as c:
            st = c.streams.video[0]
            n, saved, first_t, last_t, size = 0, 0, None, None, None
            def decoded():
                for pkt in c.demux(st):
                    try:
                        yield from pkt.decode()
                    except Exception:          # обрезанный хвост записи — не ошибка
                        continue
            for fr in decoded():
                n += 1
                t = float(fr.time) if fr.time is not None else None
                first_t = first_t if first_t is not None else t
                last_t = t
                size = (fr.width, fr.height)
                if n in (3, 40, 120) and saved < 3:
                    saved += 1
                    fn = f"camera_{tag}_{saved}.jpg"
                    fr.to_image().save(fn, quality=90)
                    out(f"  ✓ Кадр сохранён: {fn} ({fr.width}×{fr.height})")
            dur = (last_t - first_t) if first_t is not None and last_t else 0
            fps = f"≈ {n / dur:.1f} кадр/с" if dur > 0.5 else ""
            out(f"  Итог: {n} кадров {fps}, разрешение {f'{size[0]}×{size[1]}' if size else '?'}, кодек {st.codec_context.name}")
    except Exception as e:
        out(f"  ✗ Не удалось разобрать видео: {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
