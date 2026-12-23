# -*- coding: utf-8 -*-
"""Почему компьютер не видит принтеры? Одна проверка для всех принтеров сразу. Только чтение.

1. Спрашивает, что показывают экраны принтеров: IP и название Wi-Fi.
2. Собирает настройки сети компьютера (Wi-Fi, размер сети, VPN).
3. Опрашивает ВСЕ адреса сети запросом ARP: на него отвечает любое устройство, которое физически доступно.
4. У ответивших проверяет порты принтеров и спрашивает имя.
5. Слушает, какие устройства сами объявляют себя в сети (mDNS).
6. Минуту следит за принтерами с экрана: вдруг связь то есть, то нет.
7. Пишет вывод простыми словами по каждому принтеру.
"""
import concurrent.futures as cf
import datetime
import ipaddress
import json
import os
import platform
import re
import socket
import struct
import subprocess
import sys
import time

WIN = sys.platform == "win32"
PORTS = {9999: "Creality", 80: "веб", 7125: "Moonraker", 8000: "камера", 8080: "камера (старая)", 4408: "Fluidd",
         18910: "Anycubic LAN", 9883: "Anycubic MQTT"}
log = []


def out(s=""):
    print(s)
    log.append(str(s))


def cmd(args, timeout=25):
    try:
        data = subprocess.run(args, capture_output=True, timeout=timeout).stdout
    except Exception as e:
        return f"({type(e).__name__}: {e})"
    for enc in ("utf-8", "cp866"):
        try:
            return data.decode(enc).strip()
        except UnicodeDecodeError:
            pass
    return data.decode("cp866", "replace").strip()


def ps(script):
    return cmd(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script])


def ps_list(script):
    try:
        d = json.loads(ps(script + " | ConvertTo-Json -Compress"))
        return d if isinstance(d, list) else [d]
    except ValueError:
        return []


def my_networks():
    """[(адрес, сеть, название подключения)] для работающих подключений."""
    if os.environ.get("TEST_NET"):
        ip = os.environ["TEST_NET"]
        return [(ip.split("/")[0], ipaddress.ip_network(ip, strict=False), "test")]
    res = []
    for r in ps_list("Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred | Select-Object IPAddress,PrefixLength,InterfaceAlias"):
        ip = r.get("IPAddress", "")
        if ip and not ip.startswith(("127.", "169.254.")):
            res.append((ip, ipaddress.ip_network(f"{ip}/{r['PrefixLength']}", strict=False), r.get("InterfaceAlias", "")))
    if not res:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        res.append((ip, ipaddress.ip_network(ip + "/24", strict=False), "?"))
    return res


def arp(ip):
    """MAC устройства, если оно отвечает на самом нижнем уровне сети; иначе ''."""
    if WIN:
        import ctypes
        buf, n = ctypes.create_string_buffer(8), ctypes.c_ulong(6)
        dest = struct.unpack("<I", socket.inet_aton(ip))[0]
        if ctypes.windll.iphlpapi.SendARP(ctypes.c_uint32(dest), ctypes.c_uint32(0), buf, ctypes.byref(n)) == 0 and n.value == 6:
            mac = buf.raw[:6]
            return ":".join(f"{b:02X}" for b in mac) if any(mac) else ""
        return ""
    return "00:00:00:00:00:01" if tcp(ip, 9999, 0.3) in ("open", "refused") else ""     # только для отладки на Linux


def tcp(ip, port, timeout=1.5):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return "open"
    except ConnectionRefusedError:
        return "refused"
    except OSError:
        return "none"


def who(ip):
    """Имя и модель принтера Creality."""
    try:
        from websockets.sync.client import connect
        with connect(f"ws://{ip}:9999", open_timeout=5, ping_interval=None, close_timeout=1, proxy=None) as ws:
            end = time.time() + 6
            while time.time() < end:
                d = json.loads(ws.recv(timeout=5))
                if isinstance(d, dict) and d.get("model"):
                    return f"{d.get('hostname', '')} ({d['model']})"
        return "порт открыт, но имя не прислал"
    except Exception as e:
        return f"порт открыт, но не ответил: {type(e).__name__}"


def mdns(my_ip, seconds=5):
    """{адрес: имена} — кто сам объявляет себя в сети."""
    def q(name, qtype=12):
        return b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">HH", qtype, 0x8001)
    names = ["_services._dns-sd._udp.local", "_http._tcp.local", "_workstation._tcp.local"]
    pkt = struct.pack(">6H", 0, 0, len(names), 0, 0, 0) + b"".join(q(n) for n in names)
    seen = {}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind((my_ip, 0))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
            s.settimeout(0.5)
            end, nxt = time.time() + seconds, 0
            while time.time() < end:
                if time.time() > nxt:
                    s.sendto(pkt, ("224.0.0.251", 5353))
                    nxt = time.time() + 2
                try:
                    data, addr = s.recvfrom(9000)
                    words = {w.decode() for w in re.findall(rb"[A-Za-z0-9][A-Za-z0-9 _.\-]{3,}", data)}
                    seen.setdefault(addr[0], set()).update(w for w in words if not w.startswith("_") and w not in ("local", "_tcp"))
                except (TimeoutError, OSError):
                    pass
    except OSError as e:
        out(f"  (не получилось послушать сеть: {e})")
    return seen


def ask_printers():
    print("Подойдите к принтерам: ВСЕ должны быть включены. Посмотрите на экранах IP и название Wi-Fi.")
    print("Вводите принтеры по одному. Чтобы закончить, оставьте название пустым и нажмите Enter.\n")
    res = []
    while True:
        name = input(f"Принтер {len(res) + 1} — название: ").strip()
        if not name:
            return res
        while True:
            ip = input("   IP на его экране (нет — просто Enter): ").strip().replace(",", ".")
            try:
                ip = str(ipaddress.IPv4Address(ip)) if ip else ""
                break
            except ValueError:
                print("   Это не похоже на IP. Нужно так: 192.168.68.109")
        ssid = input("   Название Wi-Fi на его экране (не видно — Enter): ").strip()
        res.append({"name": name, "ip": ip, "ssid": ssid, "arp": 0, "port": 0, "tries": 0})


def verdict(p, nets, devices, printers, pc_ssid):
    ip = p["ip"]
    others = [f"{i} — {d['who']}" for i, d in devices.items() if d.get("who") and i not in {x["ip"] for x in printers}]
    hint = ("\n     Но в сети есть принтеры с другими адресами: " + "; ".join(others)) if others else ""
    if not ip:
        return "адрес неизвестен: на экране нет IP, значит, принтер, скорее всего, не подключён к Wi-Fi." + hint
    if not any(ipaddress.ip_address(ip) in n for _, n, _ in nets):
        return f"принтер в ДРУГОЙ сети: его адрес {ip} не входит в сеть компьютера ({', '.join(str(n) for _, n, _ in nets)})."
    a, o, t = p["arp"], p["port"], max(1, p["tries"])
    is_any = re.search(r"kobra|кобра|anycubic|эникубик", p["name"], re.I)
    if o and o < t:
        return f"связь ПРОПАДАЕТ: принтер ответил {o} раз из {t}. Похоже на слабый Wi-Fi или переключение между узлами сети."
    if o:
        return "всё в порядке, принтер отвечает. PrintHub должен его видеть."
    if a:
        mac = devices.get(ip, {}).get("mac", "")
        tail = ("Для Anycubic это нормально, у них другой порт." if is_any and ip in devices else
                "Либо служба принтера зависла (поможет перезагрузка), либо по этому адресу сейчас другое устройство.")
        return f"по адресу {ip} кто-то отвечает (MAC {mac}, {a} раз из {t}), но порт принтера 9999 закрыт. {tail}" + hint
    base = f"по адресу {ip} НИКТО не отвечает, даже на самый простой запрос."
    if p["ssid"] and pc_ssid and p["ssid"].casefold() not in pc_ssid.casefold():
        return (f"{base}\n     Название Wi-Fi разное: принтер — «{p['ssid']}», компьютер — «{pc_ssid}». Это самая вероятная причина: "
                "сети с разными названиями роутер может разделять." + hint)
    return (f"{base}\n     Если на экране сейчас действительно этот адрес, значит, роутер не пропускает компьютер к принтеру "
            "(изоляция устройств) или у принтера зависла связь." + hint)


def main():
    out(f"Проверка сети PrintHub, {datetime.datetime.now():%Y-%m-%d %H:%M}, {platform.platform()}")
    printers = ask_printers()
    out("\n=== Что показывают экраны ===")
    for p in printers:
        out(f"  {p['name']}: IP {p['ip'] or 'нет'}, Wi-Fi «{p['ssid'] or 'не указан'}»")

    out("\n=== Сеть компьютера ===")
    nets, pc_ssid = my_networks(), ""
    for ip, n, name in nets:
        out(f"  {name}: {ip}, сеть {n} ({n[0]} … {n[-1]})")
    if WIN:
        prof = ps_list("Get-NetConnectionProfile | Select-Object Name,InterfaceAlias,NetworkCategory")
        pc_ssid = " / ".join(str(r.get("Name", "")) for r in prof)
        out(f"  Подключение: {pc_ssid or 'не узнали'}")
        out("  --- адаптеры (по ним видно VPN) ---")
        out(ps("Get-NetAdapter | Where-Object Status -eq 'Up' | Format-Table Name,InterfaceDescription,LinkSpeed -AutoSize | Out-String -Width 200"))
        out("  --- Wi-Fi ---")
        out(cmd(["netsh", "wlan", "show", "interfaces"]))
        out("  --- маршруты ---")
        out(cmd(["route", "print", "-4"]))

    out("\n=== Кто есть в сети (опрос всех адресов) ===")
    hosts = []
    for ip, n, _ in nets:
        # слишком большие сети (рабочие VPN) целиком не опрашиваем
        part = n if n.prefixlen >= 22 else ipaddress.ip_network(f"{ip}/24", strict=False)
        hosts += [str(h) for h in part.hosts() if str(h) != ip]
    hosts = list(dict.fromkeys(hosts))
    print(f"  Опрашиваю {len(hosts)} адресов, это займёт до минуты…")
    devices = {}
    with cf.ThreadPoolExecutor(128) as ex:
        for ip, mac in zip(hosts, ex.map(arp, hosts)):
            if mac:
                devices[ip] = {"mac": mac}
        jobs = {(ip, port): ex.submit(tcp, ip, port) for ip in devices for port in PORTS}
        for (ip, port), j in jobs.items():
            if j.result() == "open":
                devices[ip].setdefault("ports", []).append(port)
        # на случай, если ARP кого-то пропустил: порт принтера проверяем у всех адресов
        for ip, r in zip(hosts, ex.map(lambda h: tcp(h, 9999, 1.0), hosts)):
            if r == "open" and 9999 not in devices.setdefault(ip, {"mac": "?"}).setdefault("ports", []):
                devices[ip]["ports"].append(9999)
            elif r != "open" and devices.get(ip) == {"mac": "?", "ports": []}:
                del devices[ip]
        for ip, d in devices.items():
            if 9999 in d.get("ports", []):
                d["who"] = who(ip)
    for ip, d in sorted(devices.items(), key=lambda x: ipaddress.ip_address(x[0])):
        ports = ", ".join(f"{p} {PORTS[p]}" for p in d.get("ports", []))
        out(f"  {ip:<16}{d['mac']}  {d.get('who', '')}  {('порты: ' + ports) if ports else ''}")
    out(f"  Всего устройств: {len(devices)}, из них принтеров Creality: {sum(1 for d in devices.values() if 'who' in d)}")

    out("\n=== Кто объявляет себя сам (mDNS) ===")
    for ip, _, _ in nets:
        for a, words in sorted(mdns(ip).items()):
            out(f"  {a}: {', '.join(sorted(words))[:300]}")

    watch = [p for p in printers if p["ip"]]
    if watch:
        out("\n=== Минута наблюдения ===")
        with cf.ThreadPoolExecutor(32) as ex:
            for i in range(10):
                t0 = time.time()
                r = [(p, ex.submit(arp, p["ip"]), ex.submit(tcp, p["ip"], 9999, 3)) for p in watch]
                row = []
                for p, a, o in r:
                    p["tries"] += 1
                    a, o = bool(a.result()), o.result() == "open"
                    p["arp"] += a or o
                    p["port"] += o
                    row.append(f"{p['name']}: {'отвечает' if o else 'есть, порт закрыт' if a else 'молчит'}")
                out(f"  {datetime.datetime.now():%H:%M:%S}  " + " | ".join(row))
                if i < 9:
                    time.sleep(max(0, float(os.environ.get("TEST_STEP", 6)) - (time.time() - t0)))

    out("\n=== ВЫВОД ===")
    for p in printers:
        out(f"  • {p['name']}: {verdict(p, nets, devices, printers, pc_ssid)}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        out("\nОстановлено")
    except Exception as e:
        out(f"\n✗ Ошибка: {type(e).__name__}: {e}")
    name = f"network_result_{datetime.datetime.now():%H%M}.txt"
    with open(name, "w", encoding="utf-8") as f:
        f.write("\n".join(log))
    print(f"\nГотово. Пришлите файл {name}")
