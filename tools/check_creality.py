# -*- coding: utf-8 -*-
"""Этап 0 / шаг 2: чтение статуса Creality (K1C, Ender-3 V3 KE). ТОЛЬКО ЧТЕНИЕ — команды не отправляются."""
import json, sys, time, urllib.request, datetime

LISTEN_SECONDS = 20
INTERESTING = ["model", "hostname", "deviceState", "state", "printFileName", "printProgress",
               "printLeftTime", "printJobTime", "nozzleTemp", "targetNozzleTemp",
               "bedTemp0", "targetBedTemp0", "boxTemp", "layer", "TotalLayer",
               "curPosition", "fan", "lightSw", "err"]

log = []
def out(s=""):
    print(s)
    log.append(s)

def check_moonraker(ip):
    out("--- Проверка 1: Moonraker (порт 7125, есть у K1C 2025) ---")
    try:
        with urllib.request.urlopen(f"http://{ip}:7125/printer/info", timeout=4) as r:
            info = json.load(r).get("result", {})
        out(f"✓ Moonraker отвечает. Состояние: {info.get('state')}, версия Klipper: {info.get('software_version')}")
        q = "print_stats&extruder&heater_bed&display_status"
        with urllib.request.urlopen(f"http://{ip}:7125/printer/objects/query?{q}", timeout=4) as r:
            st = json.load(r)["result"]["status"]
        ex, bed = st.get("extruder", {}), st.get("heater_bed", {})
        ps, ds = st.get("print_stats", {}), st.get("display_status", {})
        out(f"  Сопло: {ex.get('temperature', 0):.1f}° (цель {ex.get('target', 0):.0f}°)")
        out(f"  Стол:  {bed.get('temperature', 0):.1f}° (цель {bed.get('target', 0):.0f}°)")
        out(f"  Печать: {ps.get('state')}  файл: {ps.get('filename') or '-'}  прогресс: {ds.get('progress', 0)*100:.1f}%")
        return True
    except Exception as e:
        out(f"✗ Moonraker нет ({type(e).__name__}) — для первой ревизии K1C и KE это нормально.")
        return False

def check_websocket(ip):
    out("")
    out(f"--- Проверка 2: Creality WebSocket (порт 9999), слушаю {LISTEN_SECONDS} сек ---")
    try:
        from websockets.sync.client import connect
    except ImportError:
        out("✗ Не установлена библиотека websockets. Запускайте через файл 2_check_creality.bat.")
        return
    merged, count, raw = {}, 0, []
    try:
        with connect(f"ws://{ip}:9999", open_timeout=5) as ws:
            out("✓ Подключился. Принимаю данные...")
            end = time.time() + LISTEN_SECONDS
            while time.time() < end:
                try:
                    msg = ws.recv(timeout=max(0.1, end - time.time()))
                except TimeoutError:
                    break
                count += 1
                raw.append(msg if isinstance(msg, str) else repr(msg))
                try:
                    data = json.loads(msg)
                    if isinstance(data, dict):
                        merged.update(data)
                except (ValueError, TypeError):
                    pass
    except Exception as e:
        out(f"✗ Не удалось подключиться: {type(e).__name__}: {e}")
        return
    out(f"Получено сообщений: {count}")
    if not merged:
        out("Данных в формате JSON не пришло — пришлите этот файл, разберёмся.")
    else:
        out("\nГлавное:")
        for k in INTERESTING:
            if k in merged:
                out(f"  {k}: {merged[k]}")
        out("\nВсе поля, которые прислал принтер:")
        for k in sorted(merged):
            v = str(merged[k])
            out(f"  {k}: {v[:120] + '...' if len(v) > 120 else v}")
    with open(f"creality_raw_{ip.replace('.', '_')}.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(raw))

def main():
    ip = sys.argv[1] if len(sys.argv) > 1 else input("Введите IP принтера (например 192.168.1.50): ").strip()
    out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  Принтер: {ip}\n")
    check_moonraker(ip)
    check_websocket(ip)
    name = f"creality_result_{ip.replace('.', '_')}.txt"
    with open(name, "w", encoding="utf-8") as fh:
        fh.write("\n".join(log))
    print(f"\nГотово. Результат в файле {name} — пришлите его (и файл creality_raw_..., если появился).")

if __name__ == "__main__":
    main()
