# -*- coding: utf-8 -*-
"""Этап 0 / шаг 1: поиск принтеров в локальной сети (только проверка портов, ничего не отправляет)."""
import socket, ipaddress, concurrent.futures, datetime

PORTS = {
    9999:  "Creality API (WebSocket)",
    7125:  "Moonraker API (Klipper)",
    18910: "Anycubic (файлы по LAN)",
    9883:  "Anycubic LAN MQTT",
    80:    "веб-страница",
    8000:  "камера (WebRTC)",
    8080:  "камера / веб",
}

def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))   # пакет не отправляется, только узнаём свой адрес
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()

def is_open(ip, port):
    try:
        with socket.create_connection((ip, port), timeout=0.6):
            return True
    except OSError:
        return False

def guess(ports):
    if 9999 in ports and 7125 in ports:
        return "Похоже на Creality (K1C 2025 / с Moonraker)"
    if 9999 in ports:
        return "Похоже на Creality (K1C / Ender-3 V3 KE)"
    if 18910 in ports or 9883 in ports:
        return "Похоже на Anycubic (LAN-режим включён)"
    if 7125 in ports:
        return "Устройство с Moonraker (Klipper)"
    return "Неизвестное устройство"

def main():
    me = local_ip()
    if not me:
        print("Не удалось определить адрес этого компьютера. Он подключён к сети?")
        return
    net = ipaddress.ip_network(me + "/24", strict=False)
    print(f"Этот компьютер: {me}")
    print(f"Ищу принтеры в сети {net} ... (около 30 секунд)\n")

    hosts = [str(h) for h in net.hosts() if str(h) != me]
    found = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=256) as ex:
        futs = {ex.submit(is_open, h, p): (h, p) for h in hosts for p in PORTS}
        for f in concurrent.futures.as_completed(futs):
            h, p = futs[f]
            if f.result():
                found.setdefault(h, set()).add(p)

    candidates = {h: p for h, p in found.items() if p & {9999, 7125, 18910, 9883}}
    lines = []
    if not candidates:
        lines.append("Принтеров не нашёл.")
        lines.append("Проверьте, что принтеры включены и в той же Wi-Fi сети, что и компьютер.")
        lines.append("(Kobra 3 Max без LAN-режима и Kobra 2 Max здесь и не должны появиться — это нормально.)")
    else:
        lines.append(f"Найдено устройств, похожих на принтеры: {len(candidates)}\n")
        for h in sorted(candidates, key=lambda x: ipaddress.ip_address(x)):
            try:
                name = socket.gethostbyaddr(h)[0]
            except OSError:
                name = "-"
            lines.append(f"  IP: {h}    имя в сети: {name}")
            lines.append(f"     {guess(found[h])}")
            for p in sorted(found[h]):
                lines.append(f"     порт {p}: {PORTS[p]}")
            lines.append("")
    text = "\n".join(lines)
    print(text)
    with open("scan_result.txt", "w", encoding="utf-8") as fh:
        fh.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M}\nЭтот компьютер: {me}\n\n{text}\n")
    print("Результат сохранён в файл scan_result.txt — пришлите его или скриншот этого окна.")

if __name__ == "__main__":
    main()
