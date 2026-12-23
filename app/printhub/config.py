"""Настройки: список принтеров (имя, место, адрес) и общие параметры.

Файл `config.json` лежит в папке данных (см. paths.py) и НИКОГДА не попадает в репозиторий.
"""
import json
import logging
from dataclasses import dataclass, field, asdict

from .paths import data_dir

log = logging.getLogger("printhub.config")


@dataclass
class PrinterEntry:
    hostname: str              # имя в сети — по нему узнаём принтер, даже если сменился IP
    ip: str
    kind: str = "creality"     # протокол: пока только creality
    model: str = ""
    name: str = ""             # ваше название, например «Большой K1 Max»
    place: str = ""            # где стоит, например «Мастерская, стол у окна»
    mac: str = ""              # MAC-адрес Wi-Fi принтера (узнаём сами, показываем при наведении на карточку)

    @property
    def title(self) -> str:
        return self.name or self.hostname or self.ip


@dataclass
class Settings:
    theme: str = "system"          # system | light | dark
    glass: bool = True             # эффект матового стекла
    animations: bool = True
    ready_temp: int = 35           # «можно снимать», когда стол остыл до этой температуры
    notify_finished: bool = True
    notify_ready: bool = True
    notify_paused: bool = True
    notify_error: bool = True
    notify_offline: bool = False
    notify_sound: bool = True
    camera_snapshots: bool = False # кнопка «Снимок» в окне камеры
    subnets: list = field(default_factory=list)   # дополнительные сети для поиска, напр. "192.168.68.0/24"


@dataclass
class Config:
    printers: list = field(default_factory=list)
    settings: Settings = field(default_factory=Settings)

    @property
    def path(self):
        return data_dir() / "config.json"

    @classmethod
    def load(cls) -> "Config":
        cfg = cls()
        p = cfg.path
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                cfg.printers = [PrinterEntry(**{k: v for k, v in pr.items() if k in PrinterEntry.__dataclass_fields__})
                                for pr in raw.get("printers", [])]
                s = raw.get("settings", {})
                cfg.settings = Settings(**{k: v for k, v in s.items() if k in Settings.__dataclass_fields__})
            except Exception:
                log.exception("Не удалось прочитать config.json — начинаю с пустых настроек")
        return cfg

    def save(self):
        data = {"printers": [asdict(p) for p in self.printers], "settings": asdict(self.settings)}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def find(self, hostname: str):
        return next((p for p in self.printers if p.hostname == hostname), None)
