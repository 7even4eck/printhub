"""Чтение G-code: наружные стенки по слоям."""
import io
import math
import re
import zipfile
from dataclasses import dataclass, field

from . import CannotRestore

OUTER = {"external perimeter", "outer wall", "wall-outer", "outer perimeter"}
OVER = {"overhang perimeter", "overhang wall"}                   # свисающий кусок стенки: и наружной, и внутренней
INNER = {"perimeter", "inner wall", "wall-inner", "internal perimeter", "inner perimeter"}
_KIND = re.compile(r";\s*(?:TYPE|FEATURE)\s*:\s*(.+)", re.I)
_LAYER = re.compile(r";\s*(?:LAYER_CHANGE|CHANGE_LAYER|LAYER\s*:\s*-?\d+|BEFORE_LAYER_CHANGE)\b", re.I)
_WIDTH = re.compile(r";\s*(?:WIDTH|LINE_WIDTH)\s*:\s*([\d.]+)", re.I)
_HEIGHT = re.compile(r";\s*(?:HEIGHT|LAYER_HEIGHT)\s*:\s*([\d.]+)", re.I)
_WORD = re.compile(r"([XYZEIJR])\s*(-?\d*\.?\d+)")


@dataclass
class Wall:
    pts: list                       # [(x, y), …] середина линии
    width: float
    outer: bool                     # False — весь из свисающих кусков, чья это стенка, решит shape.py


@dataclass
class Layer:
    z: float = 0.0
    height: float = 0.0
    walls: list = field(default_factory=list)


def _open(path):
    """Текст G-code, его размер и чем закрыть. 3MF с готовой печатью внутри тоже подходит."""
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        names = sorted(n for n in z.namelist() if n.lower().endswith(".gcode"))
        if not names:
            raise CannotRestore("В этом 3MF нет G-code. Скорее всего, это и есть исходная модель: её можно открыть в слайсере.")
        return io.TextIOWrapper(z.open(names[0]), "utf-8", errors="replace"), z.getinfo(names[0]).file_size
    f = open(path, "rb")
    if f.read(4) == b"GCDE":
        f.close()
        raise CannotRestore("Это двоичный G-code (bgcode), его я пока не читаю. В слайсере можно сохранить обычный .gcode.")
    size = f.seek(0, 2)
    f.seek(0)
    return io.TextIOWrapper(f, "utf-8", errors="replace"), size


def _arc(x0, y0, x1, y1, w, cw):
    """Точки дуги G2/G3, без начальной."""
    if "R" in w:
        r, dx, dy = w["R"], x1 - x0, y1 - y0
        d = math.hypot(dx, dy)
        if not d or abs(r) < d / 2:
            return [(x1, y1)]
        h = math.sqrt(r * r - d * d / 4) * (-1 if (r > 0) == cw else 1)
        cx, cy = (x0 + x1) / 2 - dy / d * h, (y0 + y1) / 2 + dx / d * h
    else:
        cx, cy = x0 + w.get("I", 0.0), y0 + w.get("J", 0.0)
    r = math.hypot(x0 - cx, y0 - cy)
    if r < 1e-6:
        return [(x1, y1)]
    a0, a1 = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
    da = (a0 - a1 if cw else a1 - a0) % (2 * math.pi) or 2 * math.pi
    n = max(2, math.ceil(da / min(0.35, 2 * math.acos(max(0.0, 1 - 0.004 / r)))))
    s = -1 if cw else 1
    return [(cx + r * math.cos(a0 + s * da * i / n), cy + r * math.sin(a0 + s * da * i / n)) for i in range(1, n)] + [(x1, y1)]


def read(path, progress=lambda k: None):
    """Слои снизу вверх. progress получает долю прочитанного."""
    text, size = _open(path)
    x = y = z = e = 0.0
    abs_xyz, abs_e, unit = True, True, 1.0
    kind, width, height = None, 0.0, 0.0
    layers, marks, seen = {}, 0, set()
    pts, kinds, wide, long, fed, top = [], set(), 0.0, 0.0, 0.0, 0.0

    def finish():
        nonlocal pts, kinds, wide, long, fed, top
        if len(pts) > 1 and long > 0.2 and kinds and "in" not in kinds:
            h = height or 0.2
            w = wide / long if wide else min(2.5, max(0.1, fed * 2.405 / (h * long)))      # нет ;WIDTH: считаем по пластику, нить 1.75
            key = ("m", marks) if marks else ("z", round(top, 3))
            lay = layers.setdefault(key, Layer())
            lay.z, lay.height = max(lay.z, top), height
            lay.walls.append(Wall(pts, w, "out" in kinds))
        pts, kinds, wide, long, fed, top = [], set(), 0.0, 0.0, 0.0, 0.0

    done, line_no = 0, 0
    with text:
        for line in text:
            line_no += 1
            done += len(line)
            if not line_no % 50_000:
                progress(min(1.0, done / max(1, size)))
            c = line[0]
            if c == ";":
                m = _KIND.match(line)
                if m:
                    name = m[1].strip().lower()
                    new = "out" if name in OUTER else "over" if name in OVER else "in" if name in INNER else None
                    seen.add(name)
                    if new != "over" and not (new == "out" and kinds <= {"out", "over"}) and not (new == "in" and kinds <= {"in", "over"}):
                        finish()
                    kind = new
                elif _LAYER.match(line):
                    if not line[1:].strip().upper().startswith("BEFORE"):
                        finish()
                        marks += 1
                elif m := _WIDTH.match(line):
                    width = float(m[1])
                elif m := _HEIGHT.match(line):
                    height = float(m[1])
                continue
            if c not in "GMgm":
                continue
            code = line.split(";", 1)[0].upper()
            cmd = code.split(None, 1)[0] if code.strip() else ""
            if cmd in ("G1", "G0", "G2", "G3", "G01", "G00", "G02", "G03"):
                w = {k: float(v) * (1.0 if k == "E" else unit) for k, v in _WORD.findall(code[len(cmd):])}
                nx, ny, nz = (w.get("X", x), w.get("Y", y), w.get("Z", z)) if abs_xyz else (x + w.get("X", 0), y + w.get("Y", 0), z + w.get("Z", 0))
                de = 0.0
                if "E" in w:
                    de = w["E"] - e if abs_e else w["E"]
                    e = w["E"] if abs_e else e + de
                moved = nx != x or ny != y or cmd[-1] in "23" and ("I" in w or "J" in w)
                if moved:
                    if de > 0 and kind:
                        if not pts:
                            pts = [(x, y)]
                        new = _arc(x, y, nx, ny, w, cmd[-1] == "2") if cmd[-1] in "23" else [(nx, ny)]
                        step = 0.0
                        for a, b in zip([(x, y)] + new, new):
                            step += math.dist(a, b)
                        pts += new
                        kinds.add(kind)
                        wide, long, fed, top = wide + width * step, long + step, fed + de, max(top, nz)
                    elif math.hypot(nx - x, ny - y) > 0.02:
                        finish()
                x, y, z = nx, ny, nz
            elif cmd == "G90":
                abs_xyz = abs_e = True
            elif cmd == "G91":
                abs_xyz = abs_e = False
            elif cmd == "M82":
                abs_e = True
            elif cmd == "M83":
                abs_e = False
            elif cmd == "G20":
                unit = 25.4
            elif cmd == "G21":
                unit = 1.0
            elif cmd == "G92":
                for k, v in _WORD.findall(code[3:]):
                    x, y, z, e = (float(v) if k == "X" else x, float(v) if k == "Y" else y, float(v) if k == "Z" else z, float(v) if k == "E" else e)
        finish()
    if not seen:
        raise CannotRestore("В файле нет пометок слайсера, где наружная стенка. Без них форму детали не восстановить. "
                            "Подойдут файлы из OrcaSlicer, Creality Print, PrusaSlicer, Bambu Studio, Anycubic Slicer и Cura.")
    if not layers:
        raise CannotRestore("В файле не нашлось ни одной наружной стенки.")
    return _stack(layers.values())


def _stack(raw):
    """Слои одной высоты вместе (печать по одной детали), низ модели на нуле."""
    by_z = {}
    for lay in raw:
        same = by_z.setdefault(round(lay.z, 2), Layer(lay.z, lay.height))
        same.walls += lay.walls
    out = [by_z[k] for k in sorted(by_z)]
    for i, lay in enumerate(out):
        gap = lay.z - out[i - 1].z if i else 0
        if not lay.height:
            lay.height = gap or (out[1].z - out[0].z if len(out) > 1 else lay.z) or 0.2
    floor = out[0].z - out[0].height
    for lay in out:
        lay.z = round(lay.z - floor, 4)
    return out
