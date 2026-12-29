"""Запуск: python -m printhub.restore файл.gcode папка имя

Пишет в папку model.step, model.stl, model.3mf. Ход работы — строками JSON в stdout, последняя с итогом.
"""
import json
import math
import sys
import time
from pathlib import Path


def tell(**k):
    print(json.dumps(k), flush=True)


def convert(src, out, name, tell=tell):
    import shapely

    from . import read, shape, solid, write
    out, t0 = Path(out), time.time()
    layers = read.read(src, lambda k: tell(stage="read", k=round(k, 3)))
    tell(stage="shape", k=0)
    outs = shape.outlines(layers, lambda k: tell(stage="shape", k=round(k, 3)))
    want = sum(s.area * lay.height for s, lay in zip(outs, layers))
    for smooth in (True, False):                                     # плавные наклоны не сошлись — проверенная лесенка
        try:
            model = shape.floors(layers, outs, smooth, lambda k: tell(stage="shape", k=round(k, 3)))
            tell(stage="solid", k=0)
            body = solid.Solid(model.floors, model.arcs, lambda k: tell(stage="solid", k=round(k * 0.5, 3)))
            mesh = body.mesh()
            volume, tight = write.check(mesh)
            if not smooth or tight and abs(volume / want - 1) < 0.03:
                break
            note = f"volume {volume:.1f} of {want:.1f}, tight {tight}"
        except Exception:
            if not smooth:
                raise
            import traceback
            note = traceback.format_exc()
    write.stl(mesh, out / "model.stl")
    write.threemf(mesh, out / "model.3mf", name)
    tell(stage="solid", k=0.7)
    body.build()
    write.step(body, out / "model.step", name)
    verts = mesh[0]
    box = [f(v[i] for v in verts) for f, i in ((min, 0), (min, 1), (max, 0), (max, 1))]
    tall = model.floors[-1].z1
    # для рисунка в окне: этажи, вольные формы режем мельче, всего до 60 кусков, контуры попроще
    cuts = {f.z0 for f in model.floors}
    rims = {round(t.z1, 3) for t in model.tubes} if len(model.floors) < 25 else set()      # где у детали есть край: его обводим
    cuts = sorted(cuts)
    if len(cuts) > 60:
        cuts = [c for i, c in enumerate(cuts) if i % math.ceil(len(cuts) / 60) == 0]
    pic, fine = [], max(box[2] - box[0], box[3] - box[1]) / 400
    small = lambda p: [[round(x, 2), round(y, 2)] for x, y in p]
    for a, b in zip(cuts, [*cuts[1:], tall]):
        rings = []
        for t in model.tubes:
            if not t.z0 - 1e-6 <= (a + b) / 2 < t.z1 - 1e-6 or len(p := model.ring(t, (a + b) / 2)) < 3:
                continue
            lo, hi = model.ring(t, max(a, t.z0)), model.ring(t, min(b, t.z1))
            if lo == hi or len(lo) != len(hi) or t.free:
                rings.append([small(shapely.LinearRing(p).simplify(fine).coords[:-1]), None])
            else:                                                    # наклонная стенка: низ и верх точка в точку
                rings.append([small(lo), small(hi)])
        pic.append([round(a, 2), round(b, 2), rings, round(b, 3) in rims])
    kinds = [f.kind for f in body.faces]
    tell(done=True, size=[round(box[2] - box[0], 2), round(box[3] - box[1], 2), round(tall, 2)], layers=len(layers), floors=len(model.floors), faces=len(body.faces),
         bodies=len(body.bodies), volume=round(volume / 1000, 2), arcs=kinds.count("round"), slopes=sum(kinds.count(k) for k in ("slant", "cone", "ruled", "bent")), smooth=smooth,
         note=None if smooth else note, seconds=round(time.time() - t0, 1), pic=pic, box=[round(b, 2) for b in box])


if __name__ == "__main__":
    from . import CannotRestore
    try:
        convert(*sys.argv[1:4])
    except CannotRestore as e:
        tell(error=str(e))
    except Exception as e:                               # в журнал уйдёт весь путь ошибки, человеку — коротко
        import traceback
        tell(error=f"Не получилось разобрать этот файл ({type(e).__name__}).", trace=traceback.format_exc())
        sys.exit(1)
