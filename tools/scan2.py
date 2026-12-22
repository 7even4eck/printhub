# -*- coding: utf-8 -*-
"""Поиск v2: показывает ВСЕ устройства в сети с MAC-адресами + проверяет порты принтеров. Ничего не отправляет принтерам."""
import socket, ipaddress, concurrent.futures, subprocess, re, platform, datetime

WIN = platform.system() == "Windows"
PORTS = {9999: "Creality API", 7125: "Moonraker", 80: "веб", 4408: "Fluidd",
         8080: "камера/веб", 8000: "камера", 18910: "Anycubic файлы", 9883: "Anycubic MQTT"}
log = []
def out(s=""):
    print(s); log.append(s)

def my_ips():
    ips = set()
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80)); ips.add(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    return sorted(i for i in ips if not i.startswith(("127.", "169.254.")))

def ping(ip):
    cmd = ["ping", "-n", "1", "-w", "700", ip] if WIN else ["ping", "-c", "1", "-W", "1", ip]
    try:
        flags = 0x08000000 if WIN else 0   # без мигающих окон
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=flags, timeout=5).returncode == 0
    except Exception:
        return False

def open_ports(ip):
    res = []
    for p in PORTS:
        try:
            with socket.create_connection((ip, p), timeout=1.0):
                res.append(p)
        except OSError:
            pass
    return res

def arp_table():
    try:
        txt = subprocess.run(["arp", "-a"], capture_output=True, timeout=10).stdout.decode("cp866", "ignore")
    except Exception:
        return {}
    t = {}
    for m in re.finditer(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})", txt):
        t[m.group(1)] = m.group(2).upper().replace("-", ":")
    return t

def main():
    ips = my_ips()
    out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}")
    out(f"Адреса этого компьютера: {', '.join(ips) or 'НЕ НАЙДЕНЫ'}")
    if not ips:
        out("Компьютер не подключён к сети?"); return
    nets = sorted({ipaddress.ip_network(i + "/24", strict=False) for i in ips}, key=str)
    for net in nets:
        out(f"\n=== Сеть {net} ===  (ищу, до минуты...)")
        hosts = [str(h) for h in net.hosts() if str(h) not in ips]
        with concurrent.futures.ThreadPoolExecutor(64) as ex:
            alive = {h for h, ok in zip(hosts, ex.map(ping, hosts)) if ok}
        arp = arp_table()
        cand = alive | {h for h in arp if ipaddress.ip_address(h) in net}
        with concurrent.futures.ThreadPoolExecutor(64) as ex:
            ports = dict(zip(cand, ex.map(open_ports, cand)))
        cand |= {h for h, p in ports.items() if p}
        if not cand:
            out("  Никого не нашёл в этой сети."); continue
        out(f"  {'IP':<16}{'MAC':<19}{'ping':<6}порты")
        for h in sorted(cand, key=ipaddress.ip_address):
            p = ports.get(h, [])
            mark = "  <== ПОХОЖЕ НА ПРИНТЕР" if set(p) & {9999, 7125, 18910, 9883} else ""
            pstr = ", ".join(f"{x}({PORTS[x]})" for x in p) or "-"
            out(f"  {h:<16}{arp.get(h, '?'):<19}{'да' if h in alive else 'нет':<6}{pstr}{mark}")
    out("\nПодсказка: найдите в списке MAC-адрес, который показывает принтер на экране.")
    with open("scan2_result.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(log))
    print("\nРезультат сохранён в scan2_result.txt — пришлите его или скриншот окна.")

if __name__ == "__main__":
    main()
