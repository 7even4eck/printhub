"""Сетка карточек: подбирает число колонок и размер карточек, чтобы окно было занято целиком."""

GAP = 24
MIN_W, MIN_H, MAX_H = 370, 300, 900


def columns(n: int, width: float, height: float) -> list[tuple[int, int]]:
    """Высокие карточки «Стекла»: сколько поместится в ряд, лишь бы не уже 270."""
    if n < 1:
        return []
    fit = max(1, min(n, int((width + GAP) // (270 + GAP))))
    rows = -(-n // fit)
    cols = -(-n // rows)                      # 5 принтеров: 3 + 2, а не 4 + 1
    h = max(430, min(900, (height - GAP * (rows - 1)) / rows))
    first = n - cols * (rows - 1)
    return [(int((width - GAP * (k - 1)) / k), int(h)) for k in [first] + [cols] * (rows - 1) for _ in range(k)]


def tile(n: int, width: float, height: float) -> list[tuple[int, int]]:
    """Размеры n карточек по порядку. Если в верхнем ряду меньше карточек, они шире:
    первыми стоят принтеры, которым нужен человек, им и место."""
    if n < 1:
        return []
    width = max(280, width)
    best = None
    for cols in range(1, n + 1):
        w = (width - GAP * (cols - 1)) / cols
        if cols > 1 and w < MIN_W:
            break
        rows = -(-n // cols)
        raw = (height - GAP * (rows - 1)) / rows
        h = max(MIN_H, min(MAX_H, raw))
        fits = raw >= MIN_H
        # помещается без прокрутки: чем крупнее рисунок, тем лучше; не помещается: чем больше колонок, тем лучше
        score = (1, min(w / 1.7, h)) if fits else (0, cols)
        if best is None or score > best[0]:
            best = (score, cols, rows, h)
    _, cols, rows, h = best
    first = n - cols * (rows - 1)
    out = []
    for r in range(rows):
        k = first if r == 0 else cols
        out += [(int((width - GAP * (k - 1)) / k), int(h))] * k
    return out


HEAD = 30              # высота заголовка группы


def side_by_side(sizes: list[int], width: float, height: float):
    """Высокие карточки: группы рядом в один ряд, каждая под своим заголовком. None — не помещаются."""
    n = sum(sizes)
    w = (width - GAP * (n - 1)) / n
    return (int(w), int(max(430, min(MAX_H, height - HEAD - GAP)))) if w >= 270 else None


def grouped(sizes: list[int], width: float, height: float, tall=False) -> list[tuple[int, int]]:
    """Размеры карточек, разложенных по группам (sizes — сколько принтеров в каждой). У каждой группы свои ряды."""
    if len(sizes) == 1:
        return (columns if tall else tile)(sizes[0], width, height - (HEAD + GAP))
    width = max(280, width)
    min_w, min_h = (270, 430) if tall else (MIN_W, MIN_H)
    height -= len(sizes) * (HEAD + GAP)
    best = None
    for cols in range(1, max(sizes) + 1):
        w = (width - GAP * (cols - 1)) / cols
        if cols > 1 and w < min_w:
            break
        rows = sum(-(-n // cols) for n in sizes)
        raw = (height - GAP * (rows - 1)) / rows
        h = max(min_h, min(MAX_H, raw))
        score = (1, cols if tall else min(w / 1.7, h)) if raw >= min_h else (0, cols)
        if best is None or score > best[0]:
            best = (score, cols, h)
    _, cols, h = best
    out = []
    for n in sizes:
        rows = -(-n // cols)
        c = -(-n // rows)
        for k in [n - c * (rows - 1)] + [c] * (rows - 1):
            out += [(int((width - GAP * (k - 1)) / k), int(h))] * k
    return out


def headline(items) -> str:
    """Одна строка вверху окна: что сейчас важно."""
    names = {v: [i[2] for i in items if i[0] == v] for v in ("error", "ready", "pause", "print", "heat")}

    def who(lst):
        return lst[0] if len(lst) == 1 else f"{len(lst)} " + ("принтера" if len(lst) % 10 in (2, 3, 4) and len(lst) % 100 not in (12, 13, 14) else "принтеров")
    if names["error"]:
        return f"{who(names['error'])}: нужна помощь"
    if names["ready"]:
        return f"{who(names['ready'])}: можно снимать деталь"
    if names["pause"]:
        return f"{who(names['pause'])}: пауза"
    busy = names["print"] + names["heat"]
    if busy:
        return f"{who(busy)} в работе, всё идёт само" if len(busy) > 1 else f"{busy[0]} в работе, всё идёт само"
    if items and all(i[0] == "offline" for i in items):
        return "Нет связи с принтерами"
    return "Принтеры свободны" if items else ""
