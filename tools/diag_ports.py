# -*- coding: utf-8 -*-
"""Диагностика: отвечает ли принтер по сети и какие порты открыты. Ничего принтеру не отправляет."""
import socket, subprocess, platform, urllib.request, datetime, os
PORTS = {18910: "Anycubic служебный (вход, LAN-режим)", 9883: "Anycubic MQTT", 18088: "Anycubic камера",
         80: "веб", 7125: "Moonraker", 9999: "Creality API", 22: "SSH"}
log = []
def out(s=""):
    print(s); log.append(s)
ip = input("IP принтера: ").strip()
out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  IP {ip}")
win = platform.system() == "Windows"
try:
    r = subprocess.run(["ping", "-n" if win else "-c", "3", ip], capture_output=True, timeout=30)
    txt = r.stdout.decode("cp866" if win else "utf-8", "ignore")
    out(f"\nPing: {'✓ отвечает' if r.returncode == 0 and b'ttl=' in r.stdout.lower() else '✗ не отвечает'}")
except Exception as e:
    txt = ""; out(f"\nPing: не удалось запустить ({e})")
for line in txt.splitlines():
    if line.strip(): out("   " + line.strip())
out("\nПорты:")
for p, name in PORTS.items():
    try:
        with socket.create_connection((ip, p), timeout=4):
            out(f"   ✓ {p:<6} открыт   — {name}")
    except socket.timeout:
        out(f"   ✗ {p:<6} молчит   — {name}")
    except OSError as e:
        out(f"   ✗ {p:<6} закрыт   — {name} ({e.__class__.__name__})")
out("\nЗапрос http://IP:18910/info (ждём до 20 сек):")
try:
    with urllib.request.urlopen(f"http://{ip}:18910/info", timeout=20) as resp:
        body = resp.read().decode("utf-8", "ignore")
        import re
        body = re.sub(r'("token"\s*:\s*")[^"]+', r'\1***', body)
        body = re.sub(r'(s=)[A-Za-z0-9]+', r'\1***', body)
        out("   ✓ " + body[:600])
except Exception as e:
    out(f"   ✗ {type(e).__name__}: {e}")
name = f"diag_{ip.replace('.', '_')}.txt"
open(name, "w", encoding="utf-8").write("\n".join(log))
print(f"\nГотово. Пришлите файл {name} или скриншот этого окна.")
