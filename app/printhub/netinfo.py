# -*- coding: utf-8 -*-
"""Узнаём MAC-адрес принтера по его IP.

Самый надёжный способ без доступа к роутеру — ARP-таблица компьютера: как только мы
поговорили с принтером по сети, Windows запоминает его MAC (тот самый, что видит роутер).
Запасной вариант — страница http://IP/info (есть на Ender-3 V3 KE и K1C), но там может
быть MAC другого сетевого интерфейса, поэтому она только на крайний случай.
"""
import json
import logging
import re
import subprocess
import sys
import urllib.request

log = logging.getLogger(__name__)
_MAC_RE = re.compile(r"([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}")
_NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fmt_mac(mac: str) -> str:
    """Любую запись MAC приводит к виду AA:BB:CC:DD:EE:FF (или "" если это не MAC)."""
    digits = re.sub(r"[^0-9a-fA-F]", "", mac or "")
    if len(digits) != 12 or digits in ("0" * 12, "f" * 12, "F" * 12):
        return ""
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2)).upper()


def _from_arp(ip: str) -> str:
    try:
        if sys.platform == "win32":
            out = subprocess.run(["arp", "-a", ip], capture_output=True, text=True, timeout=5,
                                 creationflags=0x08000000).stdout          # без мигающего окна консоли
        else:
            with open("/proc/net/arp") as f:
                out = f.read()
        for line in out.splitlines():
            if re.search(rf"(^|\s){re.escape(ip)}(\s|$)", line):
                m = _MAC_RE.search(line)
                if m:
                    return fmt_mac(m.group(0))
    except Exception as e:
        log.debug("ARP для %s не удалось: %s", ip, e)
    return ""


def _from_info(ip: str) -> str:
    try:
        with _NOPROXY.open(f"http://{ip}/info", timeout=3) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
        for key in ("mac", "wlan_mac", "wifi_mac", "macAddress"):
            if isinstance(d, dict) and d.get(key):
                return fmt_mac(str(d[key]))
    except Exception:
        pass
    return ""


def mac_for(ip: str) -> str:
    """Возвращает MAC в виде AA:BB:CC:DD:EE:FF или "" если узнать не удалось. Блокирующая — вызывать в потоке."""
    if not ip:
        return ""
    return _from_arp(ip) or _from_info(ip)
