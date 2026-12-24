"""Поиск принтеров в сети.

Ищем открытые порты 9999 (Creality) и 18910 (Anycubic). Где искать, определяется само, вписанных адресов здесь нет:
  * все сети, к которым подключён компьютер, — адрес и размер каждой берём у Windows;
  * если сеть огромная (офис, общежитие) — ближайшие 1022 адреса и все устройства, которые
    компьютер уже видел в этой сети (таблица соседей Windows);
  * сети, где принтеры были раньше, и сети, добавленные вручную в настройках.
Найденный принтер узнаём по имени в сети (hostname), поэтому смена IP ничего не ломает.
"""
import asyncio
import ipaddress
import logging
import socket
import struct
import sys

from . import anycubic, creality

log = logging.getLogger("printhub.discovery")


MAX_PREFIX = 22      # самая большая сеть, которую просматриваем целиком: /22 = 1022 адреса (так раздаёт TP-Link Deco)


def parse_ip_table(data: bytes) -> dict:
    """Таблица адресов Windows (GetIpAddrTable) → {адрес: длина маски}."""
    res = {}
    for i in range(struct.unpack_from("<I", data)[0]):
        addr, _index, mask = struct.unpack_from("<4sI4s", data, 4 + i * 24)
        bits = bin(int.from_bytes(mask, "big")).count("1")
        if any(addr) and bits:
            res[socket.inet_ntoa(addr)] = bits
    return res


def parse_neighbor_table(data: bytes) -> set:
    """Таблица соседей Windows (GetIpNetTable) → адреса устройств, с которыми компьютер уже общался."""
    res = set()
    for i in range(struct.unpack_from("<I", data)[0]):
        _index, mac_len, _mac, addr, kind = struct.unpack_from("<II8s4sI", data, 4 + i * 24)
        ip = ipaddress.IPv4Address(addr)
        if mac_len and kind != 2 and ip.is_private and not ip.is_loopback and not ip.is_link_local:   # 2 — устаревшая запись
            res.add(str(ip))
    return res


def _windows_neighbors() -> set:
    if sys.platform != "win32":
        return set()
    try:
        import ctypes
        api, size = ctypes.windll.iphlpapi, ctypes.c_ulong(0)
        api.GetIpNetTable(None, ctypes.byref(size), 0)
        size.value += 2400                       # запас: таблица могла вырасти между вызовами
        buf = ctypes.create_string_buffer(size.value)
        if api.GetIpNetTable(buf, ctypes.byref(size), 0) == 0:
            return parse_neighbor_table(buf.raw)
    except Exception as e:
        log.warning("Таблица соседей недоступна: %s", e)
    return set()


def _windows_prefixes() -> dict:
    """Настоящие размеры сетей: домашний роутер — обычно /24, а Deco — /22, и принтер может быть «за» 254 адресами."""
    if sys.platform != "win32":
        return {}
    try:
        import ctypes
        api, size = ctypes.windll.iphlpapi, ctypes.c_ulong(0)
        api.GetIpAddrTable(None, ctypes.byref(size), 0)
        buf = ctypes.create_string_buffer(size.value)
        if api.GetIpAddrTable(buf, ctypes.byref(size), 0) == 0:
            return parse_ip_table(buf.raw)
    except Exception as e:
        log.warning("Размер сети не узнали, считаю /24: %s", e)
    return {}


def network_of(ip: str, prefix: int = 24):
    return ipaddress.ip_network(f"{ip}/{max(MAX_PREFIX, min(30, prefix))}", strict=False)


def local_networks() -> set:
    ips = set()
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))       # пакет не отправляется — так узнаём свой основной адрес
        ips.add(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    prefixes = _windows_prefixes()
    return {network_of(ip, prefixes.get(ip, 24)) for ip in ips if not ip.startswith(("127.", "169.254."))}


def candidate_networks(known_ips=(), extra=()) -> list:
    nets = local_networks()
    for n in [f"{ip}/24" for ip in known_ips] + list(extra) + sorted(_windows_neighbors()):
        try:
            nets.add(ipaddress.ip_network(n, strict=False))
        except ValueError:
            pass
    return list(ipaddress.collapse_addresses(n for n in nets if n.version == 4))   # без повторов


def describe(networks) -> str:
    """Понятная строка для окна поиска: где ищем и сколько адресов."""
    big = [n for n in networks if n.prefixlen <= 30]
    total = sum(max(1, n.num_addresses - 2) if n.prefixlen <= 30 else n.num_addresses for n in networks)
    return "; ".join(f"{n[0]} – {n[-1]}" for n in big[:3]) + (" и др." if len(big) > 3 else "") + f" (адресов: {total})"


async def _port_open(ip: str, port: int, timeout: float) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
        w.close()
        return True
    except Exception:
        return False


async def identify(ip: str, timeout: float = 5.0, **ports):
    """Кто по этому адресу? ports: creality=True / anycubic=True — какие протоколы пробовать (по умолчанию оба)."""
    async def ask_creality():
        info = await creality.probe(ip, timeout) if ports.get("creality", not ports) else None
        return info and {"kind": "creality", "ip": ip, "hostname": info[0], "model": info[1], "note": ""}

    async def ask_anycubic():
        info = await anycubic.probe(ip, timeout) if ports.get("anycubic", not ports) else None
        return info and {"kind": "anycubic", "ip": ip, "hostname": info[0], "model": info[1],
                         "note": "" if info[2] else "Включите на принтере LAN-режим и перезагрузите его"}

    a, b = await asyncio.gather(ask_creality(), ask_anycubic())
    return a or b


async def scan(networks, timeout: float = 0.7, concurrency: int = 200, progress=None) -> list:
    """Возвращает [{"kind", "ip", "hostname", "model", "note"}] для всех найденных принтеров."""
    hosts = [str(h) for n in networks for h in (n.hosts() if n.prefixlen <= 30 else n)]
    sem = asyncio.Semaphore(concurrency)
    found = []
    done = 0

    async def check(ip):
        nonlocal done
        async with sem:
            a, b = await asyncio.gather(_port_open(ip, 9999, timeout), _port_open(ip, anycubic.PORT, timeout))
            if a or b:
                found.append((ip, a, b))
        done += 1
        if progress and done % 50 == 0:
            progress(done / len(hosts))

    log.info("Поиск принтеров в сетях: %s", ", ".join(str(n) for n in networks if n.prefixlen <= 30))
    await asyncio.gather(*(check(h) for h in hosts))
    results = []
    for item in await asyncio.gather(*(identify(ip, creality=a, anycubic=b) for ip, a, b in found)):
        if item:
            results.append(item)
    log.info("Найдено принтеров: %d", len(results))
    return results
