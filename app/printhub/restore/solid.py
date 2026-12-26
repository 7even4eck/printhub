"""Этажи → цельное тело. Между этажами общие рёбра и точки, поэтому выходит одна деталь, а не стопка пластин.

Плоскость k лежит под этажом k. На ней сходятся контур нижнего этажа (A) и верхнего (B). Площадки: где A есть, а B нет, пол смотрит вверх;
наоборот — вниз. Каждое ребро принадлежит ровно двум граням, на этом всё и держится.
"""
import math
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely import MultiPolygon, Polygon

from .shape import GRID, Floor, key

HALF = GRID / 2 * 1.0001
TIGHT = 0.015            # ближе этого дуга и чужой контур мешают друг другу, мм


@dataclass
class Face:
    kind: str                       # flat | wall | round
    loops: list                     # [[(ребро, вперёд?), …], …], первый контур внешний
    up: bool = True                 # flat: куда смотрит
    base: tuple = ()                # wall: (p, q); round: (cx, cy, r, выпуклая?)
    z: float = 0.0
    area: float = 0.0
    spot: tuple = ()                # точка внутри площадки
    poly: Polygon = None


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
                full.append(Floor(full[-1].z1, f.z0, MultiPolygon()))
            full.append(f)
        self.floors = full
        self.z = [full[0].z0] + [f.z1 for f in full]
        self.rings = [[self._pts(r) for g in f.shape.geoms for r in (shapely.geometry.polygon.orient(g).exterior, *shapely.geometry.polygon.orient(g).interiors)] for f in full]
        self.planes = []
        for k in range(len(full) + 1):
            self.planes.append(self._plane(k))
            if not k % 20:
                progress(k / (len(full) + 1))

    @staticmethod
    def _pts(ring):
        out = []
        for c in ring.coords[:-1]:
            c = key(c)
            if not out or out[-1] != c:
                out.append(c)
        return out[:-1] if len(out) > 1 and out[0] == out[-1] else out

    # ---------- плоскость между этажами ----------
    def _plane(self, k):
        """chains: отрезок контура → точки на нём с учётом другого контура; flats: площадки."""
        sides = [self.rings[k - 1] if k else [], self.rings[k] if k < len(self.floors) else []]
        segs = [[(r[i], r[(i + 1) % len(r)]) for r in rr for i in range(len(r))] for rr in sides]
        chains = self._chains(segs) if segs[0] and segs[1] else {s: list(s) for s in segs[0] + segs[1]}
        # контуры, пересобранные по общим точкам: больше нигде друг друга не пересекают
        own, area = [], []
        for ss, rr in zip(segs, sides):
            e = {ab for s in ss for ab in zip(chains[s], chains[s][1:])}
            own.append({ab for ab in e if (ab[1], ab[0]) not in e})    # стенка туда и обратно по одному месту — толщины нет
            loops = [[p for i in range(len(r)) for p in chains[r[i], r[(i + 1) % len(r)]][:-1]] for r in rr]
            parts = []                                                 # контур против часовой начинает новый кусок, по часовой — дырка в нём
            for r, lp in zip(rr, loops):
                if shapely.LinearRing(r).is_ccw or not parts:
                    parts.append((lp, []))
                else:
                    parts[-1][1].append(lp)
            area.append(MultiPolygon([Polygon(*x) for x in parts]) if parts else None)

        def inside(edges, shape):
            if not edges or shape is None:
                return [False] * len(edges)
            m = np.array([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in edges])
            return shapely.contains_xy(shape, m[:, 0], m[:, 1])
        up, down = [], []
        for mine, other, shape, here, there in ((own[0], own[1], area[1], up, down), (own[1], own[0], area[0], down, up)):
            only = [e for e in mine if e not in other]
            for e, hit in zip(only, inside(only, shape)):
                if (e[1], e[0]) in other or not hit:
                    here.append(e)
                else:
                    there.append((e[1], e[0]))
        return dict(chains=chains, up=self._trace(up), down=self._trace(down))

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
        """Направленные рёбра (площадка слева) → [(внешний контур, [дырки])]."""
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
        res = [(lp, []) for _, lp in outs]
        for size, h in holes:
            probe = Polygon(h)
            probe = (probe if probe.is_valid else probe.buffer(0)).representative_point()
            for i, p in enumerate(polys):
                if outs[i][0] <= size:                                 # это остров внутри дырки, а не то, в чём она прорезана
                    continue
                if p.is_valid and p.contains(probe) or not p.is_valid and p.buffer(0).contains(probe):
                    res[i][1].append(h)
                    break
        return res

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
        for g, rings in enumerate(self.rings):
            lo, hi = self.planes[g]["chains"], self.planes[g + 1]["chains"]
            for r in rings:
                for i in range(len(r)):
                    s = r[i], r[(i + 1) % len(r)]
                    b, t = [v(p, g) for p in lo[s]], [v(p, g + 1) for p in hi[s]]
                    tris += [(b[j], b[j + 1], t[0]) for j in range(len(b) - 1)]
                    tris += [(b[-1], t[j + 1], t[j]) for j in range(len(t) - 1)]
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
        of = self.arcs.of
        # кривые контуров: прямой отрезок или кусок дуги целиком
        self.curves = []                                              # [этаж] → [(точки кривой, номер дуги или None)]
        for rings in self.rings:
            cc = []
            for r in rings:
                tags = [of.get((r[i], r[(i + 1) % len(r)])) for i in range(len(r))]
                m = len(r)
                start = next((i for i in range(m) if tags[i] is None or tags[i - 1] != tags[i]), 0)
                i = 0
                while i < m:
                    p = (start + i) % m
                    pts, tag = [r[p], r[(p + 1) % m]], tags[p]
                    i += 1
                    while tag is not None and i < m and tags[(start + i) % m] == tag:
                        pts.append(r[(start + i + 1) % m])
                        i += 1
                    if pts[0] == pts[-1]:                                # замкнулась сама на себя: делим, у ребра должно быть два конца
                        h = len(pts) // 2
                        cc += [(pts[:h + 1], tag), (pts[h:], tag)]
                    else:
                        cc.append((pts, tag))
            self.curves.append(cc)

        self._tight()
        # общие рёбра в каждой плоскости
        self.edges, eid = [], {}
        chain = [dict() for _ in range(n + 1)]                        # [плоскость][кривая] → [(ребро, вперёд?)]
        flat_loops = [[] for _ in range(n + 1)]
        for k in range(n + 1):
            segs, hard = defaultdict(set), set()
            near = [c for g in (k - 1, k) if 0 <= g < n for c in self.curves[g]]
            fine = {}
            ch = self.planes[k]["chains"]
            for pts, tag in near:
                hard |= {pts[0], pts[-1]}
                ff = [pts[0]]
                for s in zip(pts, pts[1:]):
                    ff += ch[s][1:]
                fine[tuple(pts)] = ff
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
                chain[k][pts] = [edge(*c) for c in cut(ff, False)]
            for up in (True, False):
                for out, holes in self.planes[k]["up" if up else "down"]:
                    loops = [[edge(*c) for c in cut(lp, True)] for lp in (out, *holes)]
                    a = Polygon(out, holes)
                    a = a if a.is_valid else a.buffer(0)
                    spot = a.representative_point() if not a.is_empty else shapely.Point(out[0])
                    if not up:
                        loops = [[(e, not f) for e, f in reversed(lp)] for lp in loops]
                    flat_loops[k].append(Face("flat", loops, up, (), self.z[k], a.area, (spot.x, spot.y), a))
        return self._faces(chain, flat_loops)

    def _tight(self):
        """Дуга почти вплотную к контуру соседнего этажа: на глаз там щепка в микроны, а для CAD пересечение. Такую дугу оставляем гранями."""
        for k in range(1, len(self.floors)):
            ch, sides = self.planes[k]["chains"], []
            for g in (k - 1, k):
                sides.append([[ab for s in zip(pts, pts[1:]) for ab in zip(ch[s], ch[s][1:])] for pts, _ in self.curves[g]])
            sets = [{tuple(sorted(ab)) for c in side for ab in c} for side in sides]
            for g, side, mine, other in ((k - 1, sides[0], *sets), (k, sides[1], *sets[::-1])):
                far = [ab for ab in other if ab not in mine]
                own = [(i, ab) for i, c in enumerate(side) if self.curves[g][i][1] is not None for ab in c if tuple(sorted(ab)) not in other]
                if not far or not own:
                    continue
                m = np.array([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for _, (a, b) in own])
                hit = shapely.STRtree(shapely.linestrings(np.array(far))).query(shapely.points(m), predicate="dwithin", distance=TIGHT)[0]
                for i in {own[h][0] for h in hit.tolist()}:
                    self.curves[g][i] = (self.curves[g][i][0], None)
            # грани вместо дуги: каждый отрезок сам по себе
        self.curves = [[x for pts, tag in cc for x in ([(pts, tag)] if tag is not None else [([a, b], None) for a, b in zip(pts, pts[1:])])] for cc in self.curves]

    def _faces(self, chain, flats):
        n = len(self.floors)
        faces = [f for ff in flats for f in ff]
        users = defaultdict(int)                                       # сколько площадок на ребре
        for f in faces:
            for lp in f.loops:
                for e, _ in lp:
                    users[e] += 1
        names = [{tuple(p): (p, t) for p, t in cc} for cc in self.curves]
        stacks, done = [], set()
        for g in range(n):
            for c, (pts, tag) in names[g].items():
                if (g, c) in done:
                    continue
                top = g
                # выше стоит такая же кривая, а ребро между ними никому больше не нужно
                while top + 1 < n and c in names[top + 1] and len(chain[top + 1][c]) == 1 and not users[chain[top + 1][c][0][0]]:
                    top += 1
                    done.add((top, c))
                stacks.append((g, top, c, tag))
        need = defaultdict(set)                                        # точка → плоскости, где она нужна
        for f in faces:
            for lp in f.loops:
                for e, _ in lp:
                    k, a, b, *_ = self.edges[e]
                    need[a].add(k)
                    need[b].add(k)
        for g, top, c, _ in stacks:
            for k in (g, top + 1):
                for e, _ in chain[k][c]:
                    need[self.edges[e][1]].add(k)
                    need[self.edges[e][2]].add(k)
        posts = {}

        def post(p, k0, k1):
            """Вертикальные рёбра от плоскости k0 до k1."""
            ks = [k for k in sorted(need[p]) if k0 <= k <= k1]
            out = []
            for a, b in zip(ks, ks[1:]):
                if (p, a, b) not in posts:
                    posts[p, a, b] = len(self.edges)
                    self.edges.append(((a, b), p, p, None, True))
                out.append((posts[p, a, b], True))
            return out
        for g, top, c, tag in stacks:
            low, high = chain[g][c], chain[top + 1][c]
            loop = [*low, *post(c[-1], g, top + 1), *[(e, not f) for e, f in reversed(high)], *[(e, not f) for e, f in reversed(post(c[0], g, top + 1))]]
            if tag is None:
                faces.append(Face("wall", [loop], base=(c[0], c[-1]), z=self.z[g]))
            else:
                cx, cy, r = self.arcs.list[tag]
                ccw = (c[0][0] - cx) * (c[1][1] - cy) - (c[0][1] - cy) * (c[1][0] - cx) > 0
                faces.append(Face("round", [loop], base=(cx, cy, r, ccw), z=self.z[g]))
        self.faces = faces
        self.bodies = self._bodies()
        return self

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
            vol = sum(self.faces[i].area * self.faces[i].z * (1 if self.faces[i].up else -1) for i in ff if self.faces[i].kind == "flat")
            (solids if vol > 0 else voids).append((abs(vol), ff))
        solids.sort(key=lambda s: s[0])
        bodies = [Body(ff) for _, ff in solids]
        for _, ff in voids:
            f = min((self.faces[i] for i in ff if self.faces[i].kind == "flat"), key=lambda f: f.z)
            for b in bodies:                                           # чьё тело окружает полость: считаем площадки под ней
                under = sum(-1 if q.up else 1 for q in (self.faces[i] for i in b.outer) if q.kind == "flat" and q.z < f.z - 1e-9 and q.poly.contains(shapely.Point(f.spot)))
                if under > 0:
                    b.voids.append(ff)
                    break
        return bodies
