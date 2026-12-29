"""Этажи → цельное тело. Между этажами общие рёбра и точки, поэтому выходит одна деталь, а не стопка пластин.

Плоскость k лежит под этажом k. На ней сходятся контур нижнего этажа (A) и верхнего (B). Площадки: где A есть, а B нет, пол смотрит вверх;
наоборот — вниз. Каждое ребро принадлежит ровно двум граням, на этом всё и держится.
"""
import math
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely import Polygon

from .shape import GRID, Floor, key

HALF = GRID / 2 * 1.0001
TIGHT = 0.015            # ближе этого дуга и чужой контур мешают друг другу, мм


@dataclass
class Face:
    kind: str                       # flat | wall | round | slant | cone | ruled
    loops: list                     # [[(ребро, вперёд?), …], …], первый контур внешний
    up: bool = True                 # flat: куда смотрит
    base: tuple = ()                # wall: (p, q); round: (cx, cy, r, выпуклая?); остальные: (низ, верх, дуга низа, дуга верха, z низа, z верха, выпуклая?)
    z: float = 0.0
    area: float = 0.0
    spot: tuple = ()                # точка внутри площадки
    poly: Polygon = None


@dataclass
class Unit:
    """Стенка одного этажа: будущая грань или её часть."""
    lo: tuple
    hi: tuple
    tl: int = None
    th: int = None
    mark: tuple = None              # None у отвесной
    up: int = 0                     # номер плоскости, где верх
    bow: tuple = None               # (r, z) круглого профиля

    @property
    def post(self):
        return self.lo == self.hi


@dataclass
class Body:
    outer: list = field(default_factory=list)       # номера граней
    voids: list = field(default_factory=list)       # закрытые полости: [[грани], …]


class Solid:
    def __init__(self, floors, arcs, progress=lambda k: None):
        self.arcs = arcs
        full = []
        for f in floors:                                             # разрыв по высоте — пустой этаж
            if full and f.z0 > full[-1].z1 + 1e-6:
                full.append(Floor(full[-1].z1, f.z0, []))
            full.append(f)
        self.floors = full
        self.z = [full[0].z0] + [f.z1 for f in full]
        level = {round(z, 6): k for k, z in enumerate(self.z)}
        self.tops = [[] for _ in self.z]                              # [плоскость] → контуры, которые приходят в неё снизу
        for g, f in enumerate(full):
            for r in f.rings:
                r.up = g + 1 if r.z1 is None else level[round(r.z1, 6)]
                if not r.ghost:
                    self.tops[r.up].append(r)
        self.planes = []
        for k in range(len(full) + 1):
            self.planes.append(self._plane(k))
            if not k % 20:
                progress(k / (len(full) + 1))

    # ---------- плоскость между этажами ----------
    def _plane(self, k):
        """chains: отрезок контура → точки на нём с учётом другого контура; flats: площадки."""
        near = self.floors[k].rings if k < len(self.floors) else []
        sides = [[r.points(True) for r in self.tops[k]], [r.points(False) for r in near if not r.ghost]]
        through = [Polygon(r.points(False)) for r in near if r.ghost]          # проходят насквозь: здесь только знаем, что они есть
        segs = [[s for r in rr for i in range(len(r)) if (s := (r[i], r[(i + 1) % len(r)]))[0] != s[1]] for rr in sides]
        chains = self._chains(segs) if segs[0] and segs[1] else {s: list(s) for s in segs[0] + segs[1]}
        own = []
        for ss in segs:                                                # контуры, пересобранные по общим точкам: больше нигде друг друга не пересекают
            e = {ab for s in ss for ab in zip(chains[s], chains[s][1:])}
            own.append({ab for ab in e if (ab[1], ab[0]) not in e})    # стенка туда и обратно по одному месту — толщины нет
        area = [[Polygon([p for i in range(len(r)) for p in chains.get((r[i], r[(i + 1) % len(r)]), r[i:i + 1])[:-1]] or r) for r in rr if len(r) > 2] + through for rr in sides]

        def inside(edges, shape):
            hit = np.zeros(len(edges), bool)
            if edges:
                m = np.array([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in edges])
                for p in shape:                                        # внутри нечётного числа контуров — внутри детали
                    x0, y0, x1, y1 = p.bounds
                    some = np.flatnonzero((m[:, 0] >= x0) & (m[:, 0] <= x1) & (m[:, 1] >= y0) & (m[:, 1] <= y1))
                    if len(some):
                        hit[some] ^= shapely.contains_xy(p, m[some, 0], m[some, 1])
            return hit
        up, down = [], []
        for mine, other, shape, here, there in ((own[0], own[1], area[1], up, down), (own[1], own[0], area[0], down, up)):
            only = [e for e in mine if e not in other]
            for e, hit in zip(only, inside(only, shape)):
                if (e[1], e[0]) in other or not hit:
                    here.append(e)
                else:
                    there.append((e[1], e[0]))
        up, lost = self._trace(up)
        down, more = self._trace(down)
        # щепка, которую округление вывернуло наизнанку, принадлежит другой стороне
        return dict(chains=chains, up=up + [(h[::-1], []) for h in more], down=down + [(h[::-1], []) for h in lost])

    @staticmethod
    def _chains(segs):
        """Отрезки двух контуров → точки на них. Snap rounding: все пересечения ложатся на сетку, и отрезок проходит через каждую
        точку, чью клетку задел. После этого отрезки встречаются только в точках, щелей быть не может."""
        a, b = (np.array(s) for s in segs)
        la, lb = shapely.linestrings(a), shapely.linestrings(b)
        i, j = shapely.STRtree(lb).query(la, predicate="intersects")
        cross = shapely.get_coordinates(shapely.intersection(la[i], lb[j]))
        nodes = list({p for s in segs for ab in s for p in ab} | {key(c) for c in cross})
        xy = np.array(nodes)
        todo = list(dict.fromkeys(segs[0] + segs[1]))
        t = np.array(todo)
        lines = shapely.linestrings(t)
        li, pi = shapely.STRtree(shapely.points(xy)).query(lines, predicate="dwithin", distance=GRID)
        p0, d, p = t[li, 0], t[li, 1] - t[li, 0], xy[pi]
        # отрезок задевает клетку вокруг точки
        lo, hi = np.zeros(len(li)), np.ones(len(li))
        for ax in (0, 1):
            with np.errstate(divide="ignore", invalid="ignore"):
                u, v = (p[:, ax] - HALF - p0[:, ax]) / d[:, ax], (p[:, ax] + HALF - p0[:, ax]) / d[:, ax]
            flat = d[:, ax] == 0
            miss = flat & (np.abs(p[:, ax] - p0[:, ax]) > HALF)
            lo = np.where(flat, np.where(miss, 2, lo), np.maximum(lo, np.minimum(u, v)))
            hi = np.where(flat, hi, np.minimum(hi, np.maximum(u, v)))
        hit = lo <= hi
        where = ((p - p0) * d).sum(1)
        on = defaultdict(list)
        for i, j, w in zip(li[hit].tolist(), pi[hit].tolist(), where[hit].tolist()):
            on[i].append((w, nodes[j]))
        return {ab: [ab[0], *(q for _, q in sorted(on[i]) if q != ab[0] and q != ab[1]), ab[1]] for i, ab in enumerate(todo)}

    @staticmethod
    def _trace(edges):
        """Направленные рёбра (площадка слева) → [(внешний контур, [дырки])] и дырки, которым не нашлось места."""
        nxt = defaultdict(list)
        for a, b in edges:
            nxt[a].append(b)
        loops, used = [], set()
        for e in edges:
            if e in used:
                continue
            loop, (a, b) = [], e
            while (a, b) not in used:
                used.add((a, b))
                loop.append(a)
                ways = [c for c in nxt[b] if (b, c) not in used]
                if not ways:
                    break
                back = math.atan2(a[1] - b[1], a[0] - b[0])
                a, b = b, min(ways, key=lambda c: (back - math.atan2(c[1] - b[1], c[0] - b[0])) % (2 * math.pi) or 9)
            if len(loop) > 2:
                loops.append(loop)
        outs, holes = [], []
        for lp in loops:
            x = np.array(lp)
            s = float((x[:, 0] * np.roll(x[:, 1], -1) - x[:, 1] * np.roll(x[:, 0], -1)).sum()) / 2
            (outs if s > 0 else holes).append((abs(s), lp))
        outs.sort(key=lambda o: o[0])
        polys = [Polygon(lp) for _, lp in outs]
        res, lost = [(lp, []) for _, lp in outs], []
        for size, h in holes:
            probe = Polygon(h)
            probe = (probe if probe.is_valid else probe.buffer(0)).representative_point()
            for i, p in enumerate(polys):
                if outs[i][0] <= size:                                 # это остров внутри дырки, а не то, в чём она прорезана
                    continue
                if p.is_valid and p.contains(probe) or not p.is_valid and p.buffer(0).contains(probe):
                    res[i][1].append(h)
                    break
            else:
                lost.append(h)
        return res, lost

    @staticmethod
    def _cells(r):
        """Стенка контура по кусочкам: (отрезок или точка низа, отрезок или точка верха)."""
        one = lambda p, q: (p,) if p == q else (p, q)
        if r.links:
            a, b = r.edges[0].lo[:-1], r.edges[0].hi[:-1]
            n, m = len(a), len(b)
            return [(one(a[i % n], a[p % n]), one(b[j % m], b[q % m])) for (i, j), (p, q) in zip(r.links, r.links[1:])]
        return [(one(*x), one(*y)) for e in r.edges for x, y in zip(zip(e.lo, e.lo[1:]), zip(e.hi, e.hi[1:]))]

    # ---------- сетка ----------
    def mesh(self):
        """Треугольники (точки, грани) без щелей: для STL и 3MF."""
        idx, verts, tris = {}, [], []

        def v(p, k):
            n = idx.get((p, k))
            if n is None:
                n = idx[p, k] = len(verts)
                verts.append((p[0], p[1], self.z[k]))
            return n
        def fill(b, t):
            for w in [(b[j], b[j + 1], t[0]) for j in range(len(b) - 1)] + [(b[-1], t[j + 1], t[j]) for j in range(len(t) - 1)]:
                if len(set(w)) == 3:
                    tris.append(w)
        for g, floor in enumerate(self.floors):
            lo = self.planes[g]["chains"]
            for r in floor.rings:
                if r.ghost:
                    continue
                hi = self.planes[r.up]["chains"]
                for a, b in self._cells(r):
                    fill([v(p, g) for p in (lo[a] if len(a) > 1 else a)], [v(p, r.up) for p in (hi[b] if len(b) > 1 else b)])
        for k, plane in enumerate(self.planes):
            for name in ("up", "down"):
                for out, holes in plane[name]:
                    p = Polygon(out, holes)
                    if not p.is_valid:
                        p = shapely.make_valid(p)
                    for t in shapely.get_parts(shapely.constrained_delaunay_triangles(p)):
                        c = [key(x) for x in shapely.get_coordinates(shapely.geometry.polygon.orient(t))[:3]]
                        if len(set(c)) == 3:
                            a = [v(x, k) for x in c]
                            tris.append(tuple(a) if name == "up" else tuple(reversed(a)))
        return verts, tris

    # ---------- грани для STEP ----------
    def build(self):
        """Рёбра, точки и грани. Стенки, которые идут через несколько этажей без изменений, становятся одной."""
        n = len(self.floors)
        self.units = []                                               # [этаж] → [Unit]
        for g, f in enumerate(self.floors):
            uu = []
            for r in f.rings:
                if r.ghost:
                    continue
                if r.links:
                    uu += [Unit(a, b, mark=("free",), up=r.up) for a, b in self._cells(r)]
                    continue
                for e in r.edges:
                    if e.tl is not None and len(set(e.lo)) > 1 and len(set(e.hi)) > 1:
                        uu.append(Unit(tuple(e.lo), tuple(e.hi), e.tl, e.th, e.mark, 0, e.bow))
                    else:
                        uu += self._flatten(e.lo, e.hi, e.mark, e.bow)
            for u in uu:
                u.up = u.up or g + 1
            self.units.append(uu)

        self._tight()
        return self._assemble(3)

    def _assemble(self, again):
        n = len(self.floors)
        came = [[] for _ in self.z]
        for uu in self.units:
            for u in uu:
                came[u.up].append(u)
        # общие рёбра в каждой плоскости
        self.edges, eid = [], {}
        chain = [dict() for _ in range(n + 1)]                        # [плоскость][кривая] → [(ребро, вперёд?)]
        flat_loops = [[] for _ in range(n + 1)]
        for k in range(n + 1):
            segs, hard = defaultdict(set), set()
            near = [(u.hi, u.th) for u in came[k]]
            near += [(u.lo, u.tl) for u in self.units[k]] if k < n else []
            fine = {}
            ch = self.planes[k]["chains"]
            for pts, tag in near:
                hard |= {pts[0], pts[-1]}
                if len(pts) < 2:
                    fine[pts] = None
                    continue
                ff = [pts[0]]
                for s in zip(pts, pts[1:]):
                    ff += ch[s][1:] if s[0] != s[1] else []
                fine[pts] = ff
                for a, b in zip(ff, ff[1:]):
                    segs[a].add((b, tag))
                    segs[b].add((a, tag))
            soft = {p for p, s in segs.items() if p not in hard and len(s) == 2 and len({q for q, _ in s}) == 2 and len({t for _, t in s}) == 1 and next(iter(s))[1] is not None}

            def cut(points, closed):
                """Точки → рёбра, точки посреди дуги пропускаем."""
                if closed:
                    i = next((i for i, p in enumerate(points) if p not in soft), 0)
                    points = points[i:] + points[:i + 1]
                out, a, way = [], points[0], [points[0]]
                for p in points[1:]:
                    way.append(p)
                    if p not in soft:
                        out.append((a, p, way))
                        a, way = p, [p]
                return out

            def edge(a, b, way):
                known = eid.get((k, way[0], way[1]))
                if known:
                    return known
                tags = {t for q, t in segs[way[0]] if q == way[1]}
                tag = next(iter(tags)) if len(tags) == 1 else None
                ccw = True
                if tag is not None:
                    cx, cy, _ = self.arcs.list[tag]
                    ccw = (way[0][0] - cx) * (way[1][1] - cy) - (way[0][1] - cy) * (way[1][0] - cx) > 0
                n_ = len(self.edges)
                eid[k, way[0], way[1]], eid[k, way[-1], way[-2]] = (n_, True), (n_, False)      # узнаём ребро с любого конца
                self.edges.append((k, a, b, tag, ccw))
                return n_, True
            for pts, ff in fine.items():
                chain[k][pts] = [edge(*c) for c in cut(ff, False)] if ff else []
            for up in (True, False):
                for out, holes in self.planes[k]["up" if up else "down"]:
                    loops = [[edge(*c) for c in cut(lp, True)] for lp in (out, *holes)]
                    a = Polygon(out, holes)
                    a = a if a.is_valid else a.buffer(0)
                    spot = a.representative_point() if not a.is_empty else shapely.Point(out[0])
                    if not up:
                        loops = [[(e, not f) for e, f in reversed(lp)] for lp in loops]
                    flat_loops[k].append(Face("flat", loops, up, (), self.z[k], a.area, (spot.x, spot.y), a))
        wrong = {x for k, ff in enumerate(flat_loops) for f in ff for x in self._crossed(f, k)}
        if wrong and again:                                            # дуги площадки задели друг друга: эти оставляем гранями
            for g, uu in enumerate(self.units):
                self.units[g] = [x for u in uu for x in (self._flatten(u.lo, u.hi, u.mark, u.bow) if (g, u.tl) in wrong or (u.up, u.th) in wrong else [u])]
                for u in self.units[g]:
                    u.up = u.up or g + 1
            return self._assemble(again - 1)
        return self._faces(chain, flat_loops)

    def _crossed(self, face, k):
        """Площадка по настоящим дугам, а не по хордам. Если она сама себя пересекает, возвращает эти дуги: {(плоскость, дуга)}."""
        tags, loops = set(), []
        for lp in face.loops:
            pts = []
            for e, fwd in lp:
                _, a, b, tag, ccw = self.edges[e]
                way = [a]
                if tag is not None:
                    tags.add((k, tag))
                    cx, cy, r = self.arcs.list[tag]
                    a0 = math.atan2(a[1] - cy, a[0] - cx)
                    da = (math.atan2(b[1] - cy, b[0] - cx) - a0) % (2 * math.pi)
                    da = da if ccw else da - 2 * math.pi
                    n = max(2, math.ceil(abs(da) / 0.1))
                    way += [(cx + r * math.cos(a0 + da * i / n), cy + r * math.sin(a0 + da * i / n)) for i in range(1, n)]
                way.append(b)
                pts += way[:-1] if fwd else way[:0:-1]
            loops.append(pts)
        if not tags:
            return tags
        p = Polygon(loops[0], [h for h in loops[1:] if len(h) > 2])
        return set() if p.is_valid and (len(tags) < 2 or 2 * p.area / p.length > 0.12) else tags      # и слишком узкие серпы между дугами туда же

    def _flatten(self, lo, hi, mark, bow=None):
        """Кусок стенки → плоские грани. Перекрученный четырёхугольник делим на два треугольника."""
        out = []
        for i, (a, b) in enumerate(zip(zip(lo, lo[1:]), zip(hi, hi[1:]))):
            if a == b:
                if a[0] != a[1]:
                    out.append(Unit(a, a, mark=(mark[0], "still", mark[2], i) if mark else None, bow=bow if mark else None))
                continue
            la, lb = math.dist(*a), math.dist(*b)
            m = (*mark, i) if mark else ("free",)
            if la < 1e-9 or lb < 1e-9:
                if la > 1e-9 or lb > 1e-9:
                    out.append(Unit(a if la > 1e-9 else a[:1], b if lb > 1e-9 else b[:1], mark=("free",), bow=bow))
                continue
            d = [(q[0] - p[0], q[1] - p[1]) for p, q in (a, b)]
            if bow or abs(d[0][0] * d[1][1] - d[0][1] * d[1][0]) / max(la, lb) < 0.004:      # низ и верх параллельны: грань плоская
                if mark and abs(d[0][0] * (b[0][1] - a[0][1]) - d[0][1] * (b[0][0] - a[0][0])) / la < 0.0015:
                    m = (mark[0], "still", mark[2], i)              # едет вдоль самой себя: одна плоскость на все участки
                out.append(Unit(a, b, mark=m, bow=bow))
            else:
                out += [Unit(a, b[:1], mark=("free",), bow=bow), Unit(a[1:], b, mark=("free",), bow=bow)]
        return out

    def _tight(self):
        """Дуга почти вплотную к контуру соседнего этажа: на глаз там щепка в микроны, а для CAD пересечение. Такую дугу оставляем гранями."""
        bad, tops = set(), [[] for _ in self.z]
        for g, uu in enumerate(self.units):
            for i, u in enumerate(uu):
                tops[u.up].append((g, i))
        for k in range(1, len(self.floors)):
            ch, sides, who = self.planes[k]["chains"], [], ([], [])
            for side in (0, 1):
                who[side].extend(tops[k] if side == 0 else [(k, i) for i in range(len(self.units[k]))])
                sides.append([[ab for s in zip(pts, pts[1:]) if s[0] != s[1] for ab in zip(ch[s], ch[s][1:])] for pts in ((self.units[g][i].lo if side else self.units[g][i].hi) for g, i in who[side])])
            sets = [{tuple(sorted(ab)) for c in side for ab in c} for side in sides]
            # две разные дуги скрестились: точка пересечения лежит на хордах, а не на самих кругах
            on = [defaultdict(set), defaultdict(set)]
            for side in (0, 1):
                for i, (g, j) in enumerate(who[side]):
                    if self.units[g][j].tl is not None:
                        for ab in sides[side][i]:
                            for p in ab:
                                on[side][p].add(i)
            for p in on[0].keys() & on[1].keys():
                for i in on[0][p]:
                    for j in on[1][p]:
                        (g, x), (h, y) = who[0][i], who[1][j]
                        u, v = self.units[g][x], self.units[h][y]
                        if u.th != v.tl and p not in (u.hi[0], u.hi[-1]) and p not in (v.lo[0], v.lo[-1]):
                            bad |= {(g, x), (h, y)}
            for names, side, mine, other in ((who[0], sides[0], *sets), (who[1], sides[1], *sets[::-1])):
                far = [ab for ab in other if ab not in mine]
                own = [(i, ab) for i, c in enumerate(side) if self.units[names[i][0]][names[i][1]].tl is not None for ab in c if tuple(sorted(ab)) not in other]
                if not far or not own:
                    continue
                m = np.array([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for _, (a, b) in own])
                hit = shapely.STRtree(shapely.linestrings(np.array(far))).query(shapely.points(m), predicate="dwithin", distance=TIGHT)[0]
                bad |= {names[own[h][0]] for h in hit.tolist()}
        for g in {g for g, _ in bad}:
            self.units[g] = [x for i, u in enumerate(self.units[g]) for x in (self._flatten(u.lo, u.hi, u.mark, u.bow) if (g, i) in bad else [u])]
            for u in self.units[g]:
                u.up = u.up or g + 1

    def _faces(self, chain, flats):
        n = len(self.floors)
        faces = [f for ff in flats for f in ff]
        users = defaultdict(int)                                       # сколько площадок на ребре
        for f in faces:
            for lp in f.loops:
                for e, _ in lp:
                    users[e] += 1
        stacks, done = [], set()
        by_lo = [defaultdict(list) for _ in range(n)]
        for g, uu in enumerate(self.units):
            for i, u in enumerate(uu):
                by_lo[g][u.lo].append(i)
        for g in range(n):
            for i, u in enumerate(self.units[g]):
                if (g, i) in done:
                    continue
                way, top = [u], u.up - 1
                # выше стоит продолжение той же грани, а ребро между ними никому больше не нужно
                while top + 1 < n and u.mark != ("free",):
                    c = way[-1].hi
                    if len(chain[top + 1][c]) != 1 or users[chain[top + 1][c][0][0]]:
                        break
                    j = next((j for j in by_lo[top + 1][c] if (top + 1, j) not in done and self.units[top + 1][j].mark == u.mark
                              and (self.units[top + 1][j].post == u.post or "still" in (u.mark or ())) and (self.units[top + 1][j].tl is None) == (u.tl is None)), None)
                    if j is None:
                        break
                    top += 1
                    done.add((top, j))
                    way.append(self.units[top][j])
                stacks.append((g, top, way))
        need = defaultdict(set)                                        # точка → плоскости, где она нужна
        for f in faces:
            for lp in f.loops:
                for e, _ in lp:
                    k, a, b, *_ = self.edges[e]
                    need[a].add(k)
                    need[b].add(k)
        for g, top, way in stacks:
            for k, c in ((g, way[0].lo), (top + 1, way[-1].hi)):
                need[c[0]].add(k)
                need[c[-1]].add(k)
                for e, _ in chain[k][c]:
                    need[self.edges[e][1]].add(k)
                    need[self.edges[e][2]].add(k)
        posts, self.bent = {}, {}                                      # bent: боковое ребро → (r, z), если оно дуга

        def post(track):
            """Боковые рёбра снизу вверх. track: [(точка, плоскость, профиль до следующей), …]."""
            ks = [(p, k) for p, k, _ in track if k in need[p]]
            bows = {k: b for _, k, b in track[:-1]}
            out = []
            for a, b in zip(ks, ks[1:]):
                same = {w for k, w in bows.items() if a[1] <= k < b[1]}
                if a[0] != b[0] and len(same) == 1 and None not in same:
                    self.bent[a, b] = same.pop()
                if (a, b) not in posts:
                    posts[a, b] = len(self.edges)
                    self.edges.append(((a[1], b[1]), a[0], b[0], self.bent.get((a, b)), True))
                out.append((posts[a, b], True))
            return out
        for g, top, way in stacks:
            lo, hi, u = way[0].lo, way[-1].hi, way[0]
            left = [(x.lo[0], g + i, x.bow) for i, x in enumerate(way)] + [(hi[0], top + 1, None)]
            right = [(x.lo[-1], g + i, x.bow) for i, x in enumerate(way)] + [(hi[-1], top + 1, None)]
            loop = [*chain[g][lo], *post(right), *[(e, not f) for e, f in reversed(chain[top + 1][hi])], *[(e, not f) for e, f in reversed(post(left))]]
            z0, z1 = self.z[g], self.z[top + 1]
            if u.bow and "still" not in u.mark and not (len(lo) < 2 or len(hi) < 2):
                a, b = (self.arcs.list[u.tl], self.arcs.list[way[-1].th]) if u.tl is not None else (None, None)
                faces.append(Face("bent", [loop], base=(lo, hi, a, b, z0, z1, u.bow), z=z0))
                self._lift(faces[-1], lo, hi, z0, z1)
                continue
            if u.tl is None:
                faces.append(Face("wall", [loop], base=(lo[0], lo[-1]), z=z0) if lo == hi else Face("slant", [loop], base=(lo, hi, None, None, z0, z1, True), z=z0))
                self._lift(faces[-1], lo, hi, z0, z1)
                continue
            a, b = self.arcs.list[u.tl], self.arcs.list[way[-1].th]
            ccw = (lo[0][0] - a[0]) * (lo[1][1] - a[1]) - (lo[0][1] - a[1]) * (lo[1][0] - a[0]) > 0
            if u.post:
                faces.append(Face("round", [loop], base=(*a, ccw), z=z0))
                continue
            same = math.dist(a[:2], b[:2]) < 0.003 and abs(a[2] - b[2]) > 0.004 and all(abs((p[0] - a[0]) * (q[1] - a[1]) - (p[1] - a[1]) * (q[0] - a[0])) / max(a[2], b[2]) < 0.004 for p, q in ((lo[0], hi[0]), (lo[-1], hi[-1])))
            faces.append(Face("cone" if same else "ruled", [loop], base=(lo, hi, a, b, z0, z1, ccw), z=z0))
            self._lift(faces[-1], lo, hi, z0, z1)
        self.faces = faces
        self.bodies = self._bodies()
        return self

    @staticmethod
    def _lift(face, lo, hi, z0, z1):
        """Сколько наклонная грань добавляет к объёму и как она видна сверху."""
        if lo == hi:
            return
        way = [*((*p, z0) for p in lo), *((*p, z1) for p in reversed(hi))]
        vol = area = 0.0
        a = way[0]
        for b, c in zip(way[1:], way[2:]):
            s = ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2
            vol += s * (a[2] + b[2] + c[2]) / 3
            area += s
        face.up, face.area, face.poly = area > 0, abs(vol), Polygon([p[:2] for p in way]) if abs(area) > 1e-6 else None

    def _bodies(self):
        """Какие грани образуют отдельные тела и где внутри закрытые полости."""
        parent = list(range(len(self.faces)))

        def root(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        by_edge = {}
        for i, f in enumerate(self.faces):
            for lp in f.loops:
                for e, _ in lp:
                    parent[root(i)] = root(by_edge.setdefault(e, i))
        groups = defaultdict(list)
        for i in range(len(self.faces)):
            groups[root(i)].append(i)
        solids, voids = [], []
        for ff in groups.values():
            vol = sum(self.faces[i].area * (self.faces[i].z if self.faces[i].kind == "flat" else 1) * (1 if self.faces[i].up else -1) for i in ff)
            (solids if vol > 0 else voids).append((abs(vol), ff))
        solids.sort(key=lambda s: s[0])
        bodies = [Body(ff) for _, ff in solids]
        for _, ff in voids:
            f = min((self.faces[i] for i in ff if self.faces[i].kind == "flat"), key=lambda f: f.z)
            for b in bodies:                                           # чьё тело окружает полость: считаем площадки под ней
                under = sum(-1 if q.up else 1 for q in (self.faces[i] for i in b.outer) if q.poly is not None and q.z < f.z - 1e-9 and shapely.contains_xy(q.poly, *f.spot))
                if under > 0:
                    b.voids.append(ff)
                    break
        return bodies
