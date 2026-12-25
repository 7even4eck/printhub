"""Внешний вид программы. Три понятия, от общего к частному:

Тема       — светлая, тёмная или как в системе. Выбирается один раз, под неё подстраивается остальное.
Оформление — весь экран целиком: расстановка, шрифты, фон. «Мастерская», «Пульт» или «Спокойное стекло».
Палитра    — цвета внутри оформления: по 9 для тёмной и для светлой темы. Остальные оттенки считаются сами.
             Свои палитры лежат файлами .json в папке palettes рядом с настройками.

Красный (беда), оранжевый (нагрев) и зелёная карточка «Можно снимать» одинаковы везде:
по ним человек узнаёт, что случилось.
"""
import json
import logging
import re
from pathlib import Path

from .paths import data_dir

log = logging.getLogger("printhub.looks")

LOOKS = {"workshop": "Мастерская", "console": "Пульт", "glass": "Спокойное стекло"}

# ключ, название, что красит. Этот же список видит человек в окне «Своя палитра» и в памятке
COLORS = [
    ("ground", "Фон окна", "Всё, что позади карточек"),
    ("grid", "Рисунок на фоне", "Сетка в «Мастерской», линии в «Пульте», хотенд в «Стекле»"),
    ("card", "Карточка", "Фон карточек, окон и панели справа в «Пульте»"),
    ("edge", "Контур", "Тонкая рамка вокруг карточки"),
    ("text", "Главный текст", "Имя принтера, проценты, время"),
    ("muted", "Тихий текст", "Место принтера, подписи, значки"),
    ("ghost", "Будущие слои", "Ненапечатанная часть детали и направляющая"),
    ("head", "Хотенд", "Корпус хотенда. Сопло всегда цвета температуры"),
    ("line", "Пластик", "Напечатанные слои, если у принтера не выбран свой цвет"),
]
KEYS = [c[0] for c in COLORS]


THEMES = {"system": "Системная", "light": "Светлая", "dark": "Тёмная"}


def _p(look, name, dark, light):
    return {"look": look, "name": name, "author": "", "colors": {"dark": dict(zip(KEYS, dark.split())), "light": dict(zip(KEYS, light.split()))}}


#                      фон     рисунок карточка контур текст   тихий   будущие хотенд  пластик
BUILTIN = {
    "workshop": {
        "main": _p("workshop", "Зелёная",
                   "#202423 #2B302F #202423 #59615D #F2F1EB #B4BAB6 #6B7470 #F2F1EB #2FC46B",
                   "#DFE2DE #D2D6D1 #F8F9F6 #A9B0AB #1B201E #525A56 #A4ABA6 #2A302D #1C9A4C"),
        "blueprint": _p("workshop", "Чертёж",
                        "#123A66 #1D4A7C #123A66 #6E9BC8 #F4F8FC #BBD2E8 #6E95BE #F4F8FC #FFFFFF",
                        "#E9EFF5 #CBDAE8 #F7FAFD #7FA3C7 #12345A #41597A #8FAAC6 #12345A #1F5FA8"),
        "gold": _p("workshop", "Золотой стол",
                   "#1C180D #2B2514 #1C180D #6B5C34 #FBF3DC #D2C49A #7E7350 #FBF3DC #F2C14E",
                   "#D3A94A #C59A3A #FCF6E4 #8F6E1E #29230F #5C5130 #B3A47A #29230F #A8740F"),
        "quiet": _p("workshop", "Тихая",
                    "#0B0C0C #121414 #0B0C0C #2E3332 #C9CCC8 #8B918D #3C423F #B9BDB9 #1F8F4E",
                    "#C9CCC9 #BFC3BF #D6D9D6 #9EA49F #242827 #474D49 #9AA09B #3A403D #3C7A54"),
        "contrast": _p("workshop", "Контраст",
                       "#000000 #000000 #000000 #FFFFFF #FFFFFF #FFFFFF #8C8C8C #FFFFFF #FFE600",
                       "#FFFFFF #FFFFFF #FFFFFF #000000 #000000 #000000 #767676 #000000 #0033CC"),
    },
    "console": {
        "main": _p("console", "Зелёная",
                   "#151817 #2C312F #1F2423 #5C6561 #F0F2F0 #AEB6B1 #68716C #F0F2F0 #2FC46B",
                   "#FFFFFF #DADDDB #ECEFEC #848C88 #16181A #565D59 #A0A8A3 #16181A #15963F"),
        "blue": _p("console", "Синяя",
                   "#0E1620 #233040 #17222F #53677D #EDF3F9 #A9BACB #64778B #EDF3F9 #4DA6F5",
                   "#FFFFFF #D5DDE6 #E9EFF5 #7D8C9B #121A22 #4F5D6B #9CAAB8 #121A22 #1F6FB2"),
        "amber": _p("console", "Янтарь",
                    "#17130B #332A17 #221C10 #6E5C33 #FFE9BF #C9B283 #7A6A45 #FFE9BF #FFB52E",
                    "#FFFBF2 #E8DDC4 #F5EBD5 #9A875C #2A2110 #635636 #B0A27E #2A2110 #B87400"),
        "contrast": _p("console", "Контраст",
                       "#000000 #5A5A5A #1A1A1A #FFFFFF #FFFFFF #E6E6E6 #8C8C8C #FFFFFF #FFE600",
                       "#FFFFFF #9A9A9A #EDEDED #000000 #000000 #1F1F1F #767676 #000000 #0033CC"),
    },
    "glass": {
        "main": _p("glass", "Зелёная",
                   "#0F3524 #18472F #14231B #4F7A63 #EFF7F2 #B5CCBF #6C8577 #EFF7F2 #3CCB78",
                   "#1D6B45 #2C8157 #F2F8F4 #FFFFFF #10231A #40574A #7F988A #10231A #17803F"),
        "blue": _p("glass", "Синяя",
                   "#10283F #193854 #111E2A #4E6D88 #EEF5FA #B3C6D6 #6A8093 #EEF5FA #5AB0F2",
                   "#1F4E79 #2E628F #F1F6FA #FFFFFF #0F1F2E #3F5466 #7F95A8 #0F1F2E #1F6FB2"),
        "graphite": _p("glass", "Графит",
                       "#3A3F3D #4B514E #1E2221 #7C8581 #F2F1EB #C0C6C2 #7A827E #F2F1EB #2FC46B",
                       "#C9CECB #BAC0BC #FFFFFF #AEB5B1 #1B201E #4C524F #939A96 #1B201E #1C9A4C"),
        "violet": _p("glass", "Фиолетовая",
                     "#211A3A #2F2650 #1B1628 #665A8C #F3F0FA #C0B8D6 #7A7196 #F3F0FA #A98BF0",
                     "#4A3B78 #5B4B8C #F6F3FB #FFFFFF #1D1530 #4E4566 #8E86A3 #1D1530 #6A3FC0"),
    },
}

# у каждого оформления свои шрифты: обычный, полужирный, имена принтеров, крупные числа
FONTS = {"workshop": ("Golos", "Golos Bold", "Sofia", "Sofia Heavy"), "console": ("Plex", "Plex Bold", "Plex Bold", "Plex Bold"),
         "glass": ("Onest", "Onest Bold", "Onest Bold", "Onest Bold")}

HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


# ---------- цвет ----------
def rgb(c):
    return [int(c[i:i + 2], 16) for i in (1, 3, 5)]


def mix(a, b, k):
    k = max(0.0, min(1.0, k))
    return "#" + "".join(f"{round(x + (y - x) * k):02X}" for x, y in zip(rgb(a), rgb(b)))


def luminance(c):
    v = [x / 255 for x in rgb(c)]
    v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def contrast(a, b):
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def visible_on(color, back, need=1.7):
    """Чёрный пластик на чёрной карточке не видно: сдвигаем цвет, пока не станет заметен."""
    to = "#FFFFFF" if luminance(back) < 0.25 else "#000000"
    k = 0.0
    while contrast(mix(color, to, k), back) < need and k < 1:
        k += 0.08
    return mix(color, to, k)


# ---------- палитра ----------
def palette(pal: dict, dark: bool) -> dict:
    """9 цветов палитры для тёмной или светлой темы → все цвета программы."""
    c = pal["colors"]["dark" if dark else "light"]
    glass = pal["look"] == "glass"
    dark = luminance(c["card"]) < 0.25
    on_ground = max((c["text"], c["card"], "#FFFFFF", "#101312"), key=lambda x: (contrast(x, c["ground"]) >= 4.5, x == c["text"], contrast(x, c["ground"])))
    solid = mix(c["card"], c["text"], 0.05) if dark else c["card"]
    p = dict(c, style=pal["look"], dark=dark, radius={"glass": 22, "console": 3}.get(pal["look"], 6), card_alpha=0.82 if glass else 1.0,
             **dict(zip(("font", "font_b", "font_name", "font_num"), FONTS[pal["look"]])),
             on_ground=on_ground, on_ground_soft=mix(on_ground, c["ground"], 0.25),
             glass_solid=solid, sheet=solid, pill=mix(solid, c["text"], 0.09), track=mix(solid, c["text"], 0.22),
             fins=mix(c["head"], c["card"], 0.35), steam=c["muted"], ready="#17703A")
    # состояния одинаковы везде, отличается только яркость: на тёмном светлее, на светлом темнее
    sets = dict(ok="#6FDD9A", warm="#FFA666", bad="#FF8A80"), dict(ok="#126B34", warm="#9A4300", bad="#B3261E")
    p.update(max(sets, key=lambda x: min(contrast(v, b) for v in x.values() for b in ((c["card"], c["ground"]) if pal["look"] == "console" else (c["card"],)))))
    return p


# ---------- файлы ----------
GUIDE = "КАК СДЕЛАТЬ ПАЛИТРУ.txt"


def folder() -> Path:
    d = data_dir() / "palettes"
    d.mkdir(parents=True, exist_ok=True)
    guide = d / GUIDE
    try:
        text = guide_text()
        if not guide.exists() or guide.read_text(encoding="utf-8-sig") != text:
            guide.write_text(text, encoding="utf-8-sig")
    except OSError as e:
        log.warning("Памятка не записана: %s", e)
    return d


def guide_text() -> str:
    rows = "\n".join(f'  {k:<8} {n}. {w}.' for k, n, w in COLORS)
    sample = json.dumps(to_file(dict(BUILTIN["workshop"]["blueprint"], name="Моя палитра", author="Ваше имя")), ensure_ascii=False, indent=2)
    return f"""КАК СДЕЛАТЬ СВОЮ ПАЛИТРУ ДЛЯ PRINTHUB

Самый простой способ: Настройки -> «Своя палитра».
Там видно, что красит каждый цвет, и файл писать не нужно.

Вручную: создайте в этой папке файл с окончанием .json и таким содержимым:

{sample}

ЧТО ЗА ЧТО ОТВЕЧАЕТ
  name     Название палитры.
  author   Кто сделал. Можно не писать.
  look     Для какого оформления: workshop (Мастерская), console (Пульт)
           или glass (Спокойное стекло).
  dark     Цвета для тёмной темы.
  light    Цвета для светлой темы. Можно сделать только один из двух,
           тогда он подойдёт к обеим темам.

ЦВЕТА ДЛЯ КАЖДОЙ ТЕМЫ
{rows}

Цвет пишется так: # и шесть знаков, например #2FC46B.
Если какой-то цвет пропущен, возьмётся из стандартной палитры.

НЕ МЕНЯЕТСЯ НИГДЕ: красный (беда), оранжевый (нагрев)
и зелёная карточка «Можно снимать». По ним сразу видно, что с принтером.

Поделиться: отправьте файл .json другу или в проект на GitHub.
"""


def to_file(pal: dict) -> dict:
    return {"printhub_palette": 1, "name": pal["name"], "author": pal.get("author", ""), "look": pal["look"],
            "colors": {m: {k: pal["colors"][m][k] for k in KEYS} for m in ("dark", "light")}}


def check(raw) -> dict:
    """Проверяет содержимое файла палитры. Ошибки — понятными словами (ValueError)."""
    got = raw.get("colors") if isinstance(raw, dict) else None
    if not isinstance(got, dict) or not any(isinstance(got.get(m), dict) for m in ("dark", "light")):
        raise ValueError("это не палитра PrintHub: в файле нет цветов dark или light")
    look = raw.get("look") or raw.get("theme") or "workshop"        # в 0.7 и 0.8 это поле называлось theme
    if look not in LOOKS:
        raise ValueError(f"неизвестное оформление «{str(look)[:30]}»: нужно workshop, console или glass")
    titles, colors = {k: n for k, n, _ in COLORS}, {}
    for m, word in (("dark", "тёмная"), ("light", "светлая")):
        if not isinstance(got.get(m), dict):
            continue
        colors[m] = dict(BUILTIN[look]["main"]["colors"][m])
        for k, v in got[m].items():
            if k not in titles:
                continue
            if not isinstance(v, str) or not HEX.match(v.strip()):
                raise ValueError(f"цвет «{titles[k]}» ({k}, {word} тема) записан неверно: {str(v)[:30]}. Нужно так: #2FC46B")
            colors[m][k] = v.strip().upper()
    colors.setdefault("dark", dict(colors.get("light", {})))
    colors.setdefault("light", dict(colors["dark"]))

    def text(key, n):
        return re.sub(r"\s+", " ", str(raw.get(key) or "")).strip()[:n]
    return {"name": text("name", 40) or "Без названия", "author": text("author", 40), "look": look, "colors": colors}


def read(path) -> dict:
    path = Path(path)
    if path.stat().st_size > 65_536:
        raise ValueError("файл слишком большой для палитры")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError:
        raise ValueError("это не текстовый файл") from None
    except json.JSONDecodeError as e:
        raise ValueError(f"ошибка в строке {e.lineno}: пропущена запятая, кавычка или скобка") from None
    return check(raw)


def own() -> tuple[dict, list]:
    """Свои палитры из папки: ({id: палитра}, [что не прочиталось])."""
    out, bad = {}, []
    for f in sorted(folder().glob("*.json")):
        try:
            out["own:" + f.stem] = read(f)
        except (ValueError, OSError) as e:
            bad.append(f"{f.name}: {e}")
    return out, bad


def save(pal: dict, key: str = "") -> str:
    """Записывает свою палитру. key — изменить существующую, иначе новый файл. Возвращает её id."""
    d = folder()
    stem = key.removeprefix("own:") if key.startswith("own:") else ""
    if not stem:
        base = re.sub(r"[^\w -]", "", pal["name"]).strip()[:40] or "palitra"
        stem, n = base, 2
        while (d / f"{stem}.json").exists():
            stem, n = f"{base} {n}", n + 1
    (d / f"{stem}.json").write_text(json.dumps(to_file(pal), ensure_ascii=False, indent=2), encoding="utf-8")
    return "own:" + stem


def delete(key: str):
    if key.startswith("own:"):
        (folder() / f"{key[4:]}.json").unlink(missing_ok=True)


def get(look: str, key: str) -> dict:
    """Палитра оформления по id. Если своя пропала или сломалась — стандартная."""
    look = look if look in BUILTIN else "workshop"
    if key.startswith("own:") and not re.search(r"[\\/]", key):
        try:
            pal = read(folder() / f"{key[4:]}.json")
            if pal["look"] == look:
                return pal
        except (ValueError, OSError) as e:
            log.warning("Палитра %s не открылась (%s), беру стандартную", key, e)
    return BUILTIN[look].get(key) or BUILTIN[look]["main"]
