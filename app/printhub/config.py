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
    kind: str = "creality"     # протокол: creality | anycubic
    model: str = ""
    name: str = ""             # ваше название, например «Большой K1 Max»
    place: str = ""            # где стоит, например «Мастерская, стол у окна»
    mac: str = ""              # MAC-адрес Wi-Fi принтера (узнаём сами, показываем при наведении на карточку)

    plastic: str = ""          # цвет пластика на карточке: "" — сам (слот ACE или цвет палитры), #RRGGBB — выбранный

    # Модули (окно «Модули»). Режимы: auto — как сообщает принтер, on — есть, off — нет, own — своё устройство
    camera: str = "auto"
    camera_url: str = ""       # своя камера: rtsp://… или http://…
    light: str = "auto"
    light_on: str = ""         # своя лампа или умная розетка: ссылки «включить» и «выключить»
    light_off: str = ""

    def modules_of(self, reported: dict, own_light=False) -> dict:
        """Что показать на карточке: ответ принтера + решения человека."""
        m = dict(reported)
        if self.camera in ("on", "own"):
            m["camera"] = True
        elif self.camera == "off":
            m.pop("camera", None)
        if self.light == "own":
            m["light"] = int(own_light)
        elif self.light == "on":
            m.setdefault("light", 0)
        elif self.light == "off":
            m.pop("light", None)
        return m

    @property
    def title(self) -> str:
        return self.name or self.hostname or self.ip


@dataclass
class Settings:
    # внешний вид, подробности в looks.py
    theme: str = "system"          # тема: system | light | dark
    look: str = "workshop"         # оформление: workshop | console | glass
    palettes: dict = field(default_factory=dict)   # палитра каждого оформления: {"workshop": "blueprint"}
# порядок принтеров, ключи в sorting.py: сначала sort, при равенстве sort2; desc — в обратную сторону
    sort: str = "need"
    sort2: str = "name"
    desc: bool = False
    desc2: bool = False
    groups: bool = True            # заголовки групп, когда делим по производителю, модели, месту…
    animations: bool = True
    mascot: str = "sloyonik"       # маскот: ключ из ui/mascot.py или none
    ember: dict = field(default_factory=dict)
    labels: bool = False           # подписи у кнопок; без них — значки с подсказками
    ready_temp: int = 35           # «можно снимать», когда стол остыл до этой температуры
    notify_finished: bool = True
    notify_ready: bool = True
    notify_paused: bool = True
    notify_error: bool = True
    notify_offline: bool = False
    notify_sound: bool = True
    on_close: str = "ask"          # крестик окна: ask — спросить, tray — спрятать к часам, exit — закрыть программу
    keep_files: bool = True        # сами копируем файлы с принтеров в папку программы (archive.py)
    camera_snapshots: bool = False # кнопка «Снимок» в окне камеры
    subnets: list = field(default_factory=list)   # дополнительные сети для поиска, напр. "192.168.1.0/24"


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
                if s.get("theme") in ("workshop", "console", "glass"):     # 0.7 и 0.8: theme и mode значили другое
                    s["look"], s["theme"] = s["theme"], s.get("mode") or "system"
                elif not isinstance(s.get("look"), str):
                    # в 0.6 тёмная тема включалась сама, поэтому выбором человека её не считаем
                    if s.get("look") and s.get("theme") == "dark":
                        s["theme"] = "system"
                    s.pop("look", None)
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
