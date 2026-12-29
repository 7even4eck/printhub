"""Почему принтер не отвечает: проверяем сеть по шагам и говорим словами, что мешает и что сделать.

examine() собирает факты, judge() делает из них вывод. Никуда, кроме адреса самого принтера, ничего не отправляем.
"""
import asyncio
import errno
import ipaddress
import logging
import socket
from dataclasses import dataclass, field

from . import anycubic, netinfo
from .discovery import _windows_prefixes

log = logging.getLogger("printhub.reach")
HOTSPOT = ipaddress.ip_network("192.168.137.0/24")          # «Мобильный хот-спот» Windows всегда раздаёт этот диапазон
_LOST = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EHOSTDOWN, errno.ENETDOWN, 10050, 10051, 10064, 10065, 1231, 1232}


@dataclass
class Facts:
    ip: str
    mine: dict = field(default_factory=dict)      # адреса компьютера: {адрес: длина маски}
    source: str = ""                              # с какого своего адреса компьютер пойдёт к принтеру
    port: str = "silent"                          # open | refused | silent | lost | forbidden
    seen: str = ""                                # MAC, который сейчас отвечает по этому адресу
    mac: str = ""                                 # MAC принтера, каким мы его помним
    friends: list = field(default_factory=list)   # адреса принтеров, которые на связи
    note: str = ""                                # что сказал сам драйвер («Включите LAN-режим»)


@dataclass
class Verdict:
    code: str
    short: str                                    # на карточку
    text: str
    steps: list
    checks: list = field(default_factory=list)    # [(что проверили, хорошо / плохо / None — неизвестно)]


def _net(ip, prefix):
    return ipaddress.ip_network(f"{ip}/{prefix}", strict=False)


def judge(f: Facts) -> Verdict:
    """Вывод по фактам. Без сети, поэтому легко проверить."""
    ip = ipaddress.ip_address(f.ip)
    tunnel = [a for a, bits in f.mine.items() if bits >= 31]        # адрес «сам себе сеть» бывает у VPN
    usual = {a: bits for a, bits in f.mine.items() if bits < 31}
    home = [a for a, bits in usual.items() if ip in _net(a, bits)]
    friend = any(ipaddress.ip_address(x) in _net(f.ip, 24) for x in f.friends)
    near = bool(home) or friend
    checks = [("Компьютер подключён к сети", bool(usual))]

    def say(code, short, text, *steps):
        return Verdict(code, short, text, list(steps), checks)
    vpn = "Выключите VPN и подождите полминуты. Помогло? Разрешите в его настройках доступ к локальной сети"
    if f.note:
        checks.append(("Принтер отвечает", True))
        checks.append(("LAN-режим включён", False))
        return say("lan", f.note, "Принтер в сети, но управлять им по Wi-Fi не разрешено.",
                   "На экране принтера откройте настройки сети и включите LAN-режим", "Перезагрузите принтер. PrintHub подключится сам")
    if not usual and not near:
        return say("no_net", "Компьютер без сети", "Компьютер не подключён ни к Wi-Fi, ни к кабелю, поэтому принтеры ему не видны.",
                   "Подключите компьютер к той же сети, где принтер", *([vpn] if tunnel else []))
    if not near and ip in HOTSPOT:
        checks.append(("Хот-спот на компьютере включён", False))
        return say("hotspot", "Хот-спот выключен", "Этот принтер подключался к хот-споту компьютера, а сейчас хот-спот не работает.",
                   "Windows: Параметры → Сеть и Интернет → Мобильный хот-спот → включить", "Подождите минуту: принтер подключится сам",
                   "Не подключился? Проверьте, что у хот-спота диапазон 2,4 ГГц")
    if not near:
        checks.append(("Принтер в той же сети", False))
        where = ", ".join(str(_net(a, b)) for a, b in list(usual.items())[:2])
        return say("other_net", "Другая сеть", f"Последний адрес принтера {f.ip}, а компьютер сейчас в сети {where}. Скорее всего, они подключены к разным Wi-Fi.",
                   "Проверьте, к какому Wi-Fi подключён компьютер. Гостевая сеть не подойдёт", "На экране принтера посмотрите его Wi-Fi и адрес. Адрес другой? Добавьте его через плюс вверху",
                   *([vpn] if tunnel else []))
    checks.append(("Принтер в той же сети", True))
    if home and f.source and f.source not in home and f.port != "open":
        checks.append(("Связь идёт напрямую", False))
        return say("vpn", "Мешает VPN", "Компьютер отправляет запросы к принтеру не в домашнюю сеть, а через другое соединение. Так делают программы VPN.",
                   vpn, "VPN нет? Отключите лишние сетевые подключения и попробуйте снова")
    if f.port == "open":
        checks.append(("Принтер отвечает", True))
        return say("open", "Отвечает, подключаюсь", "Принтер на месте и отвечает. Обычно связь появляется в течение минуты.",
                   "Подождите минуту", "Не подключился? Перезагрузите принтер: иногда у него зависает служба связи")
    if f.port == "forbidden":
        checks.append(("Windows пускает к принтеру", False))
        return say("firewall", "Не пускает защита", "Windows запретила программе эту связь. Так бывает из-за брандмауэра или антивируса.",
                   "Разрешите Python доступ к сети в брандмауэре и антивирусе", "Перезапустите PrintHub")
    if f.port == "refused":
        checks.append(("По адресу кто-то отвечает", True))
        checks.append(("Это служба принтера", False))
        return say("refused", "Принтер загружается?", f"Устройство по адресу {f.ip} включено, но управления не даёт. Либо принтер ещё загружается, либо адрес достался другому устройству.",
                   "Только включили? Подождите пару минут", "Сравните адрес на экране принтера с этим. Другой? Нажмите «Найти в сети»", "Адрес тот же? Перезагрузите принтер")
    if f.seen and (not f.mac or f.seen == f.mac):
        checks.append(("Принтер виден в сети", True))
        checks.append(("Отвечает на запросы", False))
        return say("blocked", "Мешает VPN" if tunnel else "Виден, но не отвечает",
                   "Принтер включён и виден в сети, но ответы не доходят." + (" На компьютере работает VPN, скорее всего дело в нём." if tunnel else " Обычно мешает антивирус, VPN или сам роутер."),
                   vpn if tunnel else "Выключите VPN, если он есть", "Приостановите на минуту сетевой экран антивируса и проверьте снова", "Перезагрузите принтер")
    checks.append(("Принтер отвечает", False))
    if tunnel:
        return say("vpn_maybe", "Выключен или мешает VPN", "По адресу принтера тишина. На компьютере работает VPN, он мог закрыть домашнюю сеть. Или принтер просто выключен.",
                   "Проверьте, включён ли принтер", vpn)
    return say("off", "Выключен или сменил адрес", "По адресу принтера тишина." + (" Остальные принтеры в этой сети на связи, значит, дело в нём самом." if friend else ""),
               "Проверьте, включён ли принтер и горит ли на нём значок Wi-Fi", "Сравните адрес на экране принтера с этим: " + f.ip,
               "Адрес другой? Нажмите «Найти в сети», PrintHub узнает принтер по имени",
               *(() if friend else ("Не видно ни одного принтера? Бывает, что роутер не даёт устройствам видеть друг друга. Тогда поможет хот-спот с компьютера: «О приложении» → «Принтеры и сеть»",)))


# ---------- факты ----------
def my_addresses() -> dict:
    """Адреса компьютера. В Windows сразу все подключения, вместе с VPN."""
    got = dict(_windows_prefixes())
    if not got:
        ips = {source_for("8.8.8.8")}
        try:
            ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError:
            pass
        got = {ip: 24 for ip in ips if ip}
    return {ip: bits for ip, bits in got.items() if not ip.startswith(("127.", "169.254.", "0."))}


def source_for(ip) -> str:
    """С какого адреса компьютер пойдёт к ip. Ничего не отправляет: только спрашивает у системы маршрут."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((ip, 9))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


async def knock(ip, port, timeout=4.0) -> str:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
        w.close()
        return "open"
    except (asyncio.TimeoutError, TimeoutError):
        return "silent"
    except ConnectionRefusedError:
        return "refused"
    except PermissionError:
        return "forbidden"
    except OSError as e:
        return "lost" if {e.errno, getattr(e, "winerror", None)} & _LOST else "silent"


async def examine(ip, kind="creality", mac="", friends=(), note="") -> Verdict:
    f = Facts(ip, mac=mac, friends=list(friends), note=note)
    f.mine = await asyncio.to_thread(my_addresses)
    f.source = source_for(ip)
    if not note:
        f.port = await knock(ip, 9999 if kind == "creality" else anycubic.PORT)
        if f.port in ("silent", "refused"):
            f.seen = await asyncio.to_thread(netinfo._from_arp, ip)
    v = judge(f)
    log.info("%s: %s (порт: %s, маски: %s)", ip, v.code, f.port, sorted(f.mine.values()))
    return v


async def general() -> str:
    """Поиск ничего не дал: что можно сказать о сети самого компьютера."""
    mine = await asyncio.to_thread(my_addresses)
    if not any(b < 31 for b in mine.values()):
        return "Компьютер не подключён к сети. Подключите его к тому же Wi-Fi, что и принтер, и откройте это окно снова."
    if any(b >= 31 for b in mine.values()):
        return "Не нашёл. На компьютере работает VPN, он часто закрывает домашнюю сеть. Выключите его и откройте это окно снова."
    return "Не нашёл. Проверьте, что принтер включён и в той же сети Wi-Fi. Или введите его IP ниже (на экране принтера: Настройки → Сеть)."
