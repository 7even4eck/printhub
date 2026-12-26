"""Порядок принтеров: два уровня («Сначала» и «Затем»), у каждого своё направление, и группы с заголовками.

Принтеры, у которых нужного признака нет (место не указано, ничего не печатает), всегда в конце своей группы,
в какую сторону ни сортируй.
"""
import re

PLASTICS = [("#F4F4F0", "Белый"), ("#9A9FA3", "Серый"), ("#23272A", "Чёрный"), ("#D92D27", "Красный"), ("#F0761B", "Оранжевый"),
            ("#F5C71A", "Жёлтый"), ("#2FA84F", "Зелёный"), ("#1BB5B0", "Бирюзовый"), ("#2B6FD6", "Синий"), ("#7A45C9", "Фиолетовый"),
            ("#F08BB4", "Розовый"), ("#8A5A35", "Коричневый"), ("#F0CFA8", "Телесный"), ("#C9A23A", "Золото")]
BRANDS = {"creality": "Creality", "anycubic": "Anycubic"}
RANK = {"error": 0, "ready": 1, "pause": 2, "cool": 3, "done": 3, "idle": 5, "offline": 6}
STATES = [("Ошибка", ("error",)), ("Можно снимать", ("ready",)), ("Пауза", ("pause",)), ("Остывают", ("done", "cool")),
          ("Печатают", ("print", "stopping")), ("Греются", ("heat",)), ("Свободны", ("idle",)), ("Нет связи", ("offline",))]

# ключ: (название, подпись прямого порядка, подпись обратного, можно ли делить на группы)
AZ, ZA = "от А до Я", "от Я до А"
KEYS = {
    "need": ("Где нужен я", "сначала срочные", "срочные в конце", False),
    "state": ("Состояние", "от ошибок к свободным", "от свободных к ошибкам", True),
    "time": ("Сколько осталось", "сначала меньше", "сначала больше", False),
    "progress": ("Готовность", "сначала начатые", "сначала почти готовые", False),
    "job": ("Сколько уже печатает", "сначала меньше", "сначала больше", False),
    "name": ("Имя", AZ, ZA, False),
    "brand": ("Производитель", AZ, ZA, True),
    "model": ("Модель", AZ, ZA, True),
    "place": ("Место", AZ, ZA, True),
    "plastic": ("Цвет пластика", AZ, ZA, True),
    "file": ("Файл печати", AZ, ZA, True),
    "nozzle": ("Температура сопла", "сначала холодные", "сначала горячие", False),
    "bed": ("Температура стола", "сначала холодные", "сначала горячие", False),
    "ip": ("IP-адрес", "по возрастанию", "по убыванию", False),
    "own": ("Свой порядок", "перетаскивайте карточки", "", False),
}
NONE_TITLE = {"place": "Место не указано", "plastic": "Цвет не указан", "file": "Ничего не печатают", "model": "Модель неизвестна"}


def natural(text: str):
    """«K1 Max 2» раньше, чем «K1 Max 10»."""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", text.casefold().replace("ё", "е")) if x]


def color_name(color: str) -> str:
    if not color:
        return ""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    return min(PLASTICS, key=lambda p: sum((x - int(p[0][i:i + 2], 16)) ** 2 for x, i in zip(a, (1, 3, 5))))[1]


def model_of(slot) -> str:
    m = slot.entry.model or (slot.driver.state.model if slot.driver else "") or ""
    return re.sub(r"^(Anycubic|Creality)\s+", "", m)


def value(slot, key: str):
    """(ключ сравнения или None, если признака нет; название группы)."""
    st, view = slot.driver.state, slot.view
    if key == "need":
        return (RANK.get(view, 4), st.left_s or 10 ** 9), ""
    if key == "state":
        i = next((i for i, (_, vs) in enumerate(STATES) if view in vs), len(STATES) - 1)
        return i, STATES[i][0]
    if key == "time":
        if view in ("ready", "done", "cool"):
            return 0, ""
        return (st.left_s or 10 ** 8, "") if view in ("print", "pause", "heat", "stopping") else (None, "")
    if key == "progress":
        return (st.progress, "") if view in ("print", "pause", "stopping") else (1.0, "") if view in ("ready", "done", "cool") else (None, "")
    if key in ("nozzle", "bed", "job"):
        if view == "offline":
            return None, ""
        if key == "job":
            return (st.job_s, "") if view in ("print", "pause", "stopping") else (None, "")
        return round(st.nozzle if key == "nozzle" else st.bed), ""
    if key == "ip":
        return (natural(slot.entry.ip), "") if slot.entry.ip else (None, "")
    if key == "name":
        return natural(slot.entry.title), ""
    text = {"brand": lambda: BRANDS.get(slot.entry.kind, slot.entry.kind.capitalize()), "model": lambda: model_of(slot),
            "place": lambda: slot.entry.place.strip(), "plastic": lambda: color_name(slot.plastic),
            "file": lambda: st.file if view not in ("idle", "offline") else ""}[key]()
    return (natural(text) if text else None), text or NONE_TITLE.get(key, "")


def arrange(slots, first="need", second="name", desc1=False, desc2=False) -> list[tuple[str, list]]:
    """Принтеры по порядку: [(название группы, принтеры)]. Без групп — одна запись с пустым названием."""
    first = first if first in KEYS else "need"
    out = list(slots)
    for key, desc in ((second, desc2), (first, desc1)):                # сортировка устойчивая: сначала второй уровень
        if key not in KEYS or key == "own":
            continue
        have = [s for s in out if value(s, key)[0] is not None]
        have.sort(key=lambda s: value(s, key)[0], reverse=desc)
        if desc:                                                       # при равенстве порядок второго уровня не переворачиваем
            have = _keep_ties(have, [s for s in out if s in have], key)
        out = have + [s for s in out if value(s, key)[0] is None]
    if not KEYS[first][3]:
        return [("", out)] if out else []
    groups = []
    for s in out:
        title = value(s, first)[1]
        if not groups or groups[-1][0] != title:
            groups.append((title, []))
        groups[-1][1].append(s)
    return groups


def _keep_ties(have, before, key):
    out, i = [], 0
    while i < len(have):
        v = value(have[i], key)[0]
        same = [s for s in before if value(s, key)[0] == v]
        out += same
        i += len(same)
    return out


def describe(first, second, desc1, desc2) -> str:
    """Подсказка: «Производитель от А до Я, затем имя от А до Я»."""
    def one(k, d):
        name, up, down, _ = KEYS[k]
        return name if k == "own" else f"{name}: {down if d else up}"
    text = one(first if first in KEYS else "need", desc1)
    return text + (f", затем {one(second, desc2)[0].lower() + one(second, desc2)[1:]}" if second in KEYS and first != "own" and second != first else "")
