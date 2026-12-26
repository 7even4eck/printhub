"""Рисует значки программы в app/assets/icons (нужно только при изменении рисунка).

Две подложки (светлая и тёмная) × три состояния: обычный, ready (можно снимать), alert (ошибка).
Мелкие размеры упрощены: без букв, хотенд крупнее. Нужны: pip install playwright pillow, браузер Chrome.
Запуск: python tools/make_icons.py [путь к chrome]
"""
import io
import sys
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "app" / "assets" / "icons"
PLATE = {"light": ("#F0FDF4", "#CFE3D6", "#7D8580"), "dark": ("#1B211F", "#3A4541", "#C3C8C5")}      # подложка, край, рёбра
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def svg(theme, state, small):
    plate, edge, fins = PLATE[theme]
    s = f'<rect x="4" y="4" width="248" height="248" rx="54" fill="{plate}" stroke="{edge}" stroke-width="8"/>'
    if small:
        s += (f'<rect x="66" y="30" width="124" height="22" fill="{fins}"/><rect x="28" y="66" width="200" height="98" rx="18" fill="#1FA653"/>'
              '<path d="M88 164 H168 L146 222 H110 Z" fill="#FF7A3D"/>')
    else:
        s += "".join(f'<rect x="78" y="{y}" width="100" height="10" rx="5" fill="{fins}"/>' for y in (24, 42))
        s += (f'<rect x="116" y="52" width="24" height="18" fill="{fins}"/><rect x="36" y="68" width="184" height="104" rx="22" fill="#16A34A"/>'
              '<text x="128" y="146" text-anchor="middle" font-family="DejaVu Sans, Arial" font-weight="bold" font-size="68" letter-spacing="-4" fill="#FFF">PH</text>'
              '<path d="M104 172 H152 L140 214 H116 Z" fill="#FF7A3D"/>')
    if state:
        r = 66 if small else 50
        c = 256 - r - 4
        s += f'<circle cx="{c}" cy="{c}" r="{r + 8}" fill="{plate}"/><circle cx="{c}" cy="{c}" r="{r}" fill="{"#0E7A36" if state == "ready" else "#DC2626"}"/>'
        k = r / 50
        if state == "ready":
            s += f'<path d="M{c - 24 * k} {c + 1 * k} L{c - 7 * k} {c + 18 * k} L{c + 25 * k} {c - 17 * k}" fill="none" stroke="#FFF" stroke-width="{13 * k}" stroke-linecap="round" stroke-linejoin="round"/>'
        else:
            s += f'<path d="M{c} {c - 26 * k} V{c + 5 * k}" stroke="#FFF" stroke-width="{13 * k}" stroke-linecap="round"/><circle cx="{c}" cy="{c + 25 * k}" r="{7.5 * k}" fill="#FFF"/>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 256 256">{s}</svg>'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=sys.argv[1] if len(sys.argv) > 1 else None)
        pg = b.new_page(viewport={"width": 1024, "height": 1024})

        def shot(*a):
            pg.set_content('<body style="margin:0;background:transparent">' + svg(*a))
            return Image.open(io.BytesIO(pg.screenshot(omit_background=True))).convert("RGBA")
        for theme in PLATE:
            for state in ("", "ready", "alert"):
                big, small = shot(theme, state, False), shot(theme, state, True)
                imgs = [(small if n <= 32 else big).resize((n, n), Image.LANCZOS) for n in SIZES]
                imgs[-1].save(OUT / f"{theme}{'-' + state if state else ''}.ico", sizes=[(n, n) for n in SIZES], append_images=imgs[:-1])
        b.close()


if __name__ == "__main__":
    main()
