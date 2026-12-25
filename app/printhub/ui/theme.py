"""Цвета и шрифты (стиль «Мастерская»): фон — стол принтера с сеткой, карточка — деталь на нём.

Правило: цвет только по делу. Зелёный — печатает и готово, оранжевый — греется, красный — нужна помощь.
"""

GREEN = "#17803F"
GREEN_DARK = "#0E5A2B"
GREEN_LIGHT = "#2FC46B"
YELLOW = "#EAB308"
ORANGE = "#FF8A3D"
RED = "#EF4444"
SKY = "#38BDF8"
GRAY = "#9CA3AF"

# шрифты лежат в assets/fonts, лицензия OFL
FONTS = {"Golos": "fonts/Golos-Regular.ttf", "Golos Bold": "fonts/Golos-SemiBold.ttf",
         "Sofia": "fonts/SofiaXC-Bold.ttf", "Sofia Heavy": "fonts/SofiaXC-ExtraBold.ttf"}
RADIUS = 6             # одно скругление на всю программу

# glass_solid — окна и всплывающие плашки, pill — плашки внутри окон, track — тонкие линии
LIGHT = dict(
    dark=False, ground="#DFE2DE", grid="#D2D6D1", card="#F8F9F6", edge="#A9B0AB",
    text="#1B201E", muted="#525A56", ghost="#A4ABA6", head="#2A302D", fins="#7D8580",
    glass_solid="#F8F9F6", pill="#E9ECE8", sheet="#F8F9F6", track="#C3C9C4", steam="#7D8580",
    ok="#126B34", warm="#9A4300", bad="#B3261E", line="#1C9A4C", fresh="#7CD79F", ready="#17703A",
)
DARK = dict(
    dark=True, ground="#202423", grid="#2B302F", card="#202423", edge="#59615D",
    text="#F2F1EB", muted="#B4BAB6", ghost="#6B7470", head="#F2F1EB", fins="#C3C8C5",
    glass_solid="#2A2F2D", pill="#363C39", sheet="#2A2F2D", track="#4A524E", steam="#C3C8C5",
    ok="#6FDD9A", warm="#FFA666", bad="#FF8A80", line="#2FC46B", fresh="#A5EBC1", ready="#17703A",
)


def mix(a: str, b: str, k: float) -> str:
    k = max(0.0, min(1.0, k))
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * k):02X}" for x, y in zip(ca, cb))


def heat_color(t: float) -> str:
    """Цвет сопла: серый → жёлтый → оранжевый → красный."""
    stops = [(40, "#8C9390"), (110, "#FFC24D"), (170, ORANGE), (220, "#FF6A3D")]
    if t <= stops[0][0]:
        return stops[0][1]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            return mix(c0, c1, (t - t0) / (t1 - t0))
    return stops[-1][1]


def alpha(color: str, a: float) -> str:
    """#RRGGBB + прозрачность 0..1 → #AARRGGBB (формат Flet)."""
    return f"#{round(max(0, min(1, a)) * 255):02X}{color[1:7]}"
