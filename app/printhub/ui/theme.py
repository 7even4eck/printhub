"""Цвета светлой и тёмной темы (стиль «матовое стекло»)."""

GREEN = "#16A34A"
GREEN_DARK = "#15803D"
GREEN_LIGHT = "#22C55E"
YELLOW = "#EAB308"
RED = "#EF4444"
SKY = "#38BDF8"
GRAY = "#9CA3AF"

LIGHT = dict(
    dark=False, ground="#EAF2EE", blobs=["#86EFAC", "#5EEAD4", "#FDE68A"],
    glass="#7AFFFFFF", glass_solid="#F7FFFFFF", edge="#D9FFFFFF", shadow="#29143A24",
    text="#111827", muted="#4B5563", pill="#99FFFFFF", well="#80FFFFFF",
    track="#2E111827", steam="#64748B", sheet="#DBFFFFFF", field="#24111827",
)
DARK = dict(
    dark=True, ground="#0E1512", blobs=["#15803D", "#0F766E", "#854D0E"],
    glass="#8018201C", glass_solid="#F218201C", edge="#24FFFFFF", shadow="#80000000",
    text="#F3F4F6", muted="#A3ADA8", pill="#14FFFFFF", well="#0FFFFFFF",
    track="#33FFFFFF", steam="#CBD5E1", sheet="#E6161E1A", field="#29FFFFFF",
)


def mix(a: str, b: str, k: float) -> str:
    k = max(0.0, min(1.0, k))
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * k):02X}" for x, y in zip(ca, cb))


def heat_color(t: float) -> str:
    """Цвет раскалённого сопла: серый → жёлтый → оранжевый → красный."""
    stops = [(40, "#6B7280"), (110, "#FACC15"), (170, "#F97316"), (220, RED)]
    if t <= stops[0][0]:
        return stops[0][1]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            return mix(c0, c1, (t - t0) / (t1 - t0))
    return stops[-1][1]


def alpha(color: str, a: float) -> str:
    """#RRGGBB + прозрачность 0..1 → #AARRGGBB (формат Flet)."""
    return f"#{round(max(0, min(1, a)) * 255):02X}{color[1:7]}"
