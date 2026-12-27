"""Запуск: python -m printhub.restore файл.gcode папка имя

Пишет в папку model.step, model.stl, model.3mf. Ход работы — строками JSON в stdout, последняя с итогом.
"""
import json
import sys
import time
from pathlib import Path


def tell(**k):
    print(json.dumps(k), flush=True)


def convert(src, out, name, tell=tell):
    from shapely.geometry.polygon import orient

    from . import read, shape, solid, write
    out, t0 = Path(out), time.time()
    layers = read.read(src, lambda k: tell(stage="read", k=round(k, 3)))
    tell(stage="shape", k=0)
    floors, arcs = shape.floors(layers, lambda k: tell(stage="shape", k=round(k, 3)))
    tell(stage="solid", k=0)
    body = solid.Solid(floors, arcs, lambda k: tell(stage="solid", k=round(k * 0.5, 3)))
    mesh = body.mesh()
    write.stl(mesh, out / "model.stl")
    write.threemf(mesh, out / "model.3mf", name)
    tell(stage="solid", k=0.7)
    body.build()
    write.step(body, out / "model.step", name)
    box = [f(v) for f, v in zip((min, min, max, max), zip(*(f.shape.bounds for f in floors)))]
    volume = sum(f.shape.area * (f.z1 - f.z0) for f in floors)
    # для рисунка в окне: до 60 этажей, контуры попроще
    every = max(1, len(floors) // 60)
    pick = sorted({*range(0, len(floors), every), len(floors) - 1})
    pic = []
    for i in pick:
        s = floors[i].shape.simplify(max(box[2] - box[0], box[3] - box[1]) / 400)
        rings = [[[round(x, 2), round(y, 2)] for x, y in r.coords[:-1]] for g in map(orient, getattr(s, "geoms", [s])) if not g.is_empty for r in (g.exterior, *g.interiors)]
        pic.append([round(floors[i].z0, 2), round(floors[i + every].z0 if i + every < len(floors) else floors[i].z1, 2), rings])
    tell(done=True, size=[round(box[2] - box[0], 2), round(box[3] - box[1], 2), round(floors[-1].z1, 2)], layers=len(layers), floors=len(floors), faces=len(body.faces),
         bodies=len(body.bodies), volume=round(volume / 1000, 2), arcs=sum(f.kind == "round" for f in body.faces), seconds=round(time.time() - t0, 1), pic=pic, box=[round(b, 2) for b in box])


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
