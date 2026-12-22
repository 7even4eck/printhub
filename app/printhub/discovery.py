"""Поиск принтеров в сети.

Ищем открытый порт 9999 (Creality) во всех известных подсетях: сети самого компьютера,
сети, где принтеры были раньше, и сети, добавленные вручную в настройках.
Найденный принтер узнаём по имени в сети (hostname), поэтому смена IP ничего не ломает.
"""
import asyncio
import ipaddress
import logging
import socket

from .creality import probe

log = logging.getLogger("printhub.discovery")


def local_networks() -> set:
    nets = set()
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
    for ip in ips:
        if not ip.startswith(("127.", "169.254.")):
            nets.add(ipaddress.ip_network(ip + "/24", strict=False))
    return nets


def candidate_networks(known_ips=(), extra=()) -> list:
    nets = local_networks()
    for ip in known_ips:
        try:
            nets.add(ipaddress.ip_network(ip + "/24", strict=False))
        except ValueError:
            pass
    for n in extra:
        try:
            nets.add(ipaddress.ip_network(n, strict=False))
        except ValueError:
            pass
    return sorted(nets, key=str)


async def _port_open(ip: str, port: int, timeout: float) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
        w.close()
        return True
    except Exception:
        return False


async def scan(networks, timeout: float = 0.7, concurrency: int = 200, progress=None) -> list:
    """Возвращает [{"ip", "hostname", "model"}] для всех найденных принтеров Creality."""
    hosts = [str(h) for n in networks for h in n.hosts()]
    sem = asyncio.Semaphore(concurrency)
    found_ips = []
    done = 0

    async def check(ip):
        nonlocal done
        async with sem:
            if await _port_open(ip, 9999, timeout):
                found_ips.append(ip)
        done += 1
        if progress and done % 50 == 0:
            progress(done / len(hosts))

    log.info("Поиск принтеров в сетях: %s", ", ".join(map(str, networks)))
    await asyncio.gather(*(check(h) for h in hosts))
    results = []
    for ip, info in zip(found_ips, await asyncio.gather(*(probe(ip) for ip in found_ips))):
        if info:
            results.append({"ip": ip, "hostname": info[0], "model": info[1]})
    log.info("Найдено принтеров: %d", len(results))
    return results
