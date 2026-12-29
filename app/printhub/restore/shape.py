"""Стенки → контуры слоёв → этажи: подряд идущие одинаковые слои становятся одним."""
import math
from dataclasses import dataclass

import numpy as np
import shapely
from shapely import LineString, MultiLineString, MultiPolygon, Point, Polygon
from shapely.ops import substring

from . import CannotRestore

GRID = 1e-3             # сетка координат, мм
SAME = 0.045            # контуры ближе этого считаем одинаковыми: это дрожь слайсера, а не форма
PULL = 0.045            # точку контура ближе этого к нижнему этажу кладём на него
FOOT = 0.35             # первый слой слайсер поджимает («слоновья нога»), до такой разницы берём контур второго
OFF, SAG = 0.02, 0.15   # дуга: насколько точки могут отойти от круга и насколько грань срезает круг


@dataclass
class Edge:
    """Кусок контура этажа: снизу и сверху. У отвесной стенки это одно и то же."""
    lo: list                        # точки
    hi: list
    tl: int = None                  # номер дуги, None — прямые отрезки
    th: int = None
    bow: tuple = None               # (r, z): на этом участке контур едет по дуге в высоту, см. slope.Bow
    mark: tuple = None              # (трубка, участок по высоте, номер куска): одинаковые метки соседних этажей — одна грань


@dataclass
class Ring:
    edges: list
    hole: bool = False
    links: list = None              # вольная форма: пары (точка низа, точка верха), см. slope.strip
    tube: int = 0
    z1: float = None                # вольная форма тянется до этой высоты, через чужие плоскости
    near: list = None               # её контур на верху своего этажа
    ghost: bool = False             # продолжение такой стенки: сама стенка записана этажом ниже

    def points(self, top):
        return [p for e in self.edges for p in (e.hi if top else e.lo)[:-1]]


@dataclass
class Floor:
    z0: float
    z1: float
    rings: list


class Post:
    """Отвесная трубка: контур один на всю высоту."""

    def __init__(self, ring, z0, z1, hole, arcs):
        self.ring, self.z0, self.z1, self.hole, self.free = ring, z0, z1, hole, False
        pts = [key(c) for c in shapely.geometry.polygon.orient(Polygon(ring), -1 if hole else 1).exterior.coords[:-1]]
        pts = [p for i, p in enumerate(pts) if p != pts[i - 1]]
        tags = [arcs.of.get((pts[i], pts[(i + 1) % len(pts)])) for i in range(len(pts))]
        m, self.curves = len(pts), []
        start = next((i for i in range(m) if tags[i] is None or tags[i - 1] != tags[i]), 0)
        i = 0
        while i < m:
            p = (start + i) % m
            way, tag = [pts[p], pts[(p + 1) % m]], tags[p]
            i += 1
            while tag is not None and i < m and tags[(start + i) % m] == tag:
                way.append(pts[(start + i + 1) % m])
                i += 1
            if way[0] == way[-1]:                                    # замкнулась сама на себя: делим, у ребра должно быть два конца
                h = len(way) // 2
                self.curves += [(way[:h + 1], tag), (way[h:], tag)]
            else:
                self.curves.append((way, tag))

    def at(self, h, arcs):
        return self.curves


def key(c):
    """Точка на сетке: одинаковые точки сравниваем как числа."""
    return round(float(c[0]), 3), round(float(c[1]), 3)


def multi(g):
    """Только многоугольники, без мусора."""
    parts = [p for p in shapely.get_parts(shapely.get_parts(g)) if isinstance(p, Polygon) and p.area > 0.02]
    return MultiPolygon(parts)


# ---------- контур слоя ----------
def _ring(wall):
    """Замкнутая стенка → многоугольник по середине линии. None — стенка не замкнута."""
    line = LineString(wall.pts)
    start = Point(wall.pts[0])
    if len(wall.pts) < 4 or line.length < 3 * wall.width:
        return None
    if math.dist(wall.pts[0], wall.pts[-1]) > max(1.5 * wall.width, 0.6):
        tail = substring(line, 0.5, 1, normalized=True)              # шов внахлёст: конец прошёл дальше начала
        if tail.distance(start) > 0.05:
            return None
        line = substring(line, 0, line.length / 2 + tail.project(start))
    elif (tail := substring(line, 0.5, 1, normalized=True)).distance(start) < 0.03:
        line = substring(line, 0, line.length / 2 + tail.project(start))
    pts = list(line.coords)
    if len(pts) > 3 and math.dist(pts[0], pts[-1]) < 0.05:
        pts.pop()
    if len(pts) < 3:
        return None
    p = Polygon(pts)
    if not p.is_valid:
        p = max(multi(p.buffer(0)).geoms, key=lambda g: g.area, default=None)
    return p if p is not None and p.area > 0.02 else None


def _beside(ring, others, w):
    """Идёт ли контур вплотную вдоль другого: значит, это внутренняя стенка."""
    pts = shapely.points(shapely.get_coordinates(ring.exterior.segmentize(2.0)))
    return any(o is not ring and shapely.distance(pts, o.exterior).max() < 1.7 * w for o in others)


def outline(layer) -> MultiPolygon:
    rings, loose, strokes = [], [], []
    for w in layer.walls:
        p = _ring(w)
        if p is None:
            if w.outer:
                strokes.append(LineString(w.pts).buffer(w.width / 2, cap_style="flat", join_style="mitre", mitre_limit=2))
        else:
            (rings if w.outer else loose).append((p, w.width))
    sure = [p for p, _ in rings]
    for p, w in sorted(loose, key=lambda r: -r[0].area):
        if not _beside(p, sure, w):
            rings.append((p, w))
        sure.append(p)                                               # и отброшенные тоже: за второй стенкой идёт третья
    rings.sort(key=lambda r: -r[0].area)
    polys = [p for p, _ in rings]
    tree = shapely.STRtree(polys) if polys else None
    depth = []
    for i, p in enumerate(polys):
        inside = tree.query(p.representative_point(), predicate="within")
        depth.append(sum(1 for j in inside if j < i))
    whole = MultiPolygon()
    for d in range(max(depth, default=-1) + 1):                      # снаружи внутрь: деталь, отверстие, деталь в отверстии…
        side = 1 if d % 2 == 0 else -1
        part = shapely.union_all([p.buffer(side * w / 2, join_style="mitre", mitre_limit=3) for (p, w), k in zip(rings, depth) if k == d])
        whole = whole.union(part) if side > 0 else whole.difference(part)
    if strokes:
        whole = shapely.union_all([whole, *strokes])
    return multi(shapely.set_precision(shapely.simplify(multi(whole), 0.002), GRID))


# ---------- сравнение и подгонка ----------
def _far(a, b):
    """Насколько далеко расходятся две замкнутые ломаные."""
    p, q = shapely.LinearRing(a), shapely.LinearRing(b)
    return max(shapely.distance(shapely.points(a), q).max(), shapely.distance(shapely.points(b), p).max())


def alike(a, b, tol) -> bool:
    if a.is_empty or b.is_empty or len(a.geoms) != len(b.geoms) or sum(len(g.interiors) for g in a.geoms) != sum(len(g.interiors) for g in b.geoms):
        return False
    if any(abs(p - q) > tol for p, q in zip(a.bounds, b.bounds)) or abs(a.area - b.area) > tol * (a.length + 1):
        return False
    for p, q in ((a, b), (b, a)):
        if shapely.distance(shapely.points(shapely.get_coordinates(p)), q.boundary).max() > tol:
            return False
    return True


def settle(new, lines, arcs):
    """Контур, который почти совпал с нижним, кладём точно на него: иначе между этажами останутся лишние щепки."""
    if not len(lines):
        return new
    tree = shapely.STRtree(lines)
    old = MultiLineString(list(lines))

    def pull(ring):
        c = np.array(ring.coords)
        if arcs.knows([key(p) for p in c]):                          # круг уже на месте
            return c
        pts = shapely.points(c)
        line = lines[tree.nearest(pts)]
        near = shapely.distance(pts, line) < PULL
        c[near] = shapely.get_coordinates(shapely.line_interpolate_point(line[near], shapely.line_locate_point(line[near], pts[near])))
        return shapely.get_coordinates(shapely.snap(LineString(c), old, PULL))
    moved = MultiPolygon([Polygon(pull(g.exterior), [pull(r) for r in g.interiors]) for g in new.geoms])
    if not moved.is_valid:
        moved = moved.buffer(0)
    moved = multi(shapely.set_precision(shapely.simplify(multi(moved), 0.0011), GRID))
    return moved if len(moved.geoms) == len(new.geoms) and moved.symmetric_difference(new).area < SAME * 2.5 * new.length else new


# ---------- круги и скругления ----------
class Arcs:
    """Дуги, которые уже нашли. Отрезок дуги узнаём по его концам, так соседние этажи получают одну и ту же дугу."""

    def __init__(self):
        self.list, self.of = [], {}                   # [(cx, cy, r)], {(точка, точка): номер}

    def add(self, cx, cy, r, pts):
        n = len(self.list)
        self.list.append((cx, cy, r))
        for a, b in zip(pts, pts[1:]):
            self.of[a, b] = self.of[b, a] = n

    def tag(self, cx, cy, r):
        """Номер дуги без привязки к отрезкам: для наклонных стенок."""
        if not hasattr(self, "_tags"):
            self._tags = {}
        if (cx, cy, r) not in self._tags:
            self._tags[cx, cy, r] = len(self.list)
            self.list.append((cx, cy, r))
        return self._tags[cx, cy, r]

    def knows(self, ring):
        return all(ab in self.of for ab in zip(ring, ring[1:]))

    def circles(self, shape):
        """Сначала целые круги: они не должны цепляться за соседний этаж."""
        return self.round(shape, self._circle)

    def round(self, shape, how=None):
        out = []
        for g in shape.geoms:
            rings = [(how or self._ring)([key(p) for p in r.coords[:-1]]) for r in (g.exterior, *g.interiors)]
            p = Polygon(rings[0], rings[1:])
            if not p.is_valid:                         # скругление задело соседний контур: оставляем как было
                p = g
            out.append(p)
        return MultiPolygon(out)

    @staticmethod
    def _points(cx, cy, r, a0, da, first=None, last=None, n=None):
        n = n or max(2, math.ceil(abs(da) / (2 * math.acos(max(0.5, 1 - 0.003 / r)))))
        pts = [key((cx + r * math.cos(a0 + da * i / n), cy + r * math.sin(a0 + da * i / n))) for i in range(n + 1)]
        return [first or pts[0], *pts[1:-1], last or pts[-1]]

    def _circle(self, pts):
        circle = None if len(pts) < 12 or self.knows([*pts, pts[0]]) else self._whole(np.array(pts))
        if not circle:
            return pts
        cx, cy, r = circle
        s = 1 if Polygon(pts).exterior.is_ccw else -1
        halves = [self._points(cx, cy, r, 0 if k == 0 else math.pi, s * math.pi) for k in (0, 1)]
        halves[1][-1], halves[1][0] = halves[0][0], halves[0][-1]
        if not self.knows(halves[0]):
            for h in halves:                                         # две половины: так круг понимают все CAD
                self.add(cx, cy, r, h)
        return halves[0][:-1] + halves[1][:-1]

    def _ring(self, pts):
        n = len(pts)
        if n < 8 or self.knows([*pts, pts[0]]):
            return pts
        a = np.array(pts)
        # начинаем с самого длинного отрезка: он точно не посередине дуги
        seg = np.hypot(*(np.roll(a, -1, 0) - a).T)
        k = (int(seg.argmax()) + 1) % n
        pts = pts[k:] + pts[:k] + [pts[k]]
        a = np.array(pts)
        out, i = [], 0
        while i < n:
            j, found = i + 1, None
            if (pts[i], pts[j]) not in self.of:
                best = i + 4
                while best <= n and (fit := self._fit(a[i:best + 1])) and not any((pts[q], pts[q + 1]) in self.of for q in range(i, best)):
                    j, found = best, fit
                    best += 1
            if found:
                cx, cy, r, da = found
                if abs(da) >= 0.25:
                    a0 = math.atan2(pts[i][1] - cy, pts[i][0] - cx)
                    cuts, out_last = 2 if abs(da) > 3.0 else 1, None
                    for c in range(cuts):
                        arc = self._points(cx, cy, r, a0 + da * c / cuts, da / cuts, pts[i] if c == 0 else out_last, pts[j] if c == cuts - 1 else None)
                        out_last = arc[-1]
                        self.add(cx, cy, r, arc)
                        out += arc[:-1]
                    i = j
                    continue
            out.append(pts[i])
            i += 1
        return out

    @staticmethod
    def _solve(a):
        m = a.mean(0)
        q = a - m
        A = np.column_stack([2 * q, np.ones(len(q))])
        try:
            s = np.linalg.lstsq(A, (q ** 2).sum(1), rcond=None)[0]
        except np.linalg.LinAlgError:
            return None
        r2 = s[2] + s[0] ** 2 + s[1] ** 2
        return (s[0] + m[0], s[1] + m[1], math.sqrt(r2)) if 0 < r2 < 1e7 else None

    def _whole(self, a):
        if len(a) < 12:
            return None
        c = self._solve(a)
        if not c:
            return None
        cx, cy, r = c
        seg = np.hypot(*(np.roll(a, -1, 0) - a).T)
        if np.abs(np.hypot(a[:, 0] - cx, a[:, 1] - cy) - r).max() > OFF or seg.max() > 1.1 * r or seg.max() ** 2 / (8 * r) > SAG:
            return None
        for c in reversed(self.list[-400:]):                         # такой круг уже есть этажом ниже
            if max(abs(c[0] - cx), abs(c[1] - cy), abs(c[2] - r)) < SAME:
                return c
        return round(cx, 3), round(cy, 3), round(r, 3)

    @staticmethod
    def _fit(a):
        """Дуга строго через крайние точки. (cx, cy, r, угол) или None."""
        p, q = a[0], a[-1]
        d = np.diff(a, axis=0)
        seg = np.hypot(*d.T)
        turn = np.arctan2(d[:-1, 0] * d[1:, 1] - d[:-1, 1] * d[1:, 0], (d[:-1] * d[1:]).sum(1))
        if seg.min() < 1e-5 or not (np.all(turn > 1e-4) or np.all(turn < -1e-4)) or np.abs(turn).max() > 0.56:
            return None
        c = Arcs._solve(a)
        if not c:
            return None
        chord, mid = q - p, (p + q) / 2
        ln = np.hypot(*chord)
        if ln < 1e-3:
            return None
        nrm = np.array([-chord[1], chord[0]]) / ln
        cx, cy = mid + nrm * ((np.array(c[:2]) - mid) @ nrm)
        r = math.hypot(p[0] - cx, p[1] - cy)
        if r > 2000 or np.abs(np.hypot(a[:, 0] - cx, a[:, 1] - cy) - r).max() > OFF or seg.max() ** 2 / (8 * r) > SAG or seg.max() > 0.6 * r:
            return None
        ang = np.unwrap(np.arctan2(a[:, 1] - cy, a[:, 0] - cx))
        return cx, cy, r, float(ang[-1] - ang[0])


# ---------- всё вместе ----------
@dataclass
class Model:
    floors: list
    arcs: Arcs
    tubes: list

    def ring(self, t, h):
        """Контур трубки на высоте h одним списком точек."""
        return [p for q, _ in t.at(h, self.arcs) for p in q[:-1]]


def outlines(layers, progress=lambda k: None):
    outs = []
    for i, lay in enumerate(layers):
        outs.append(outline(lay))
        if not i % 10:
            progress(0.7 * i / len(layers))
    if len(outs) > 1 and alike(outs[0], outs[1], FOOT):
        outs[0] = outs[1]
    if all(s.is_empty for s in outs):
        raise CannotRestore("Наружные стенки есть, но ни одна не замкнута. Форму по ним не собрать.")
    return outs


def floors(layers, outs, smooth=True, progress=lambda k: None) -> Model:
    """Собираем трубки. Если две стенки задели друг друга, эти две собираем проще, остальные не трогаем."""
    from .slope import polyholes, tracks
    todo, plain = polyholes(tracks(layers, outs)), {}
    for _ in range(4):
        model, owner = _tubes(layers, todo, plain, smooth, progress)
        bad = {owner[i] for i in _clash(model)}
        if not {t for t in bad if plain.get(t, 0) < 2}:
            break
        for t in bad:
            plain[t] = min(2, plain.get(t, 0) + 1)
    return model


def _clash(model):
    """Номера трубок, чьи контуры на одной высоте пересеклись."""
    out, rings = set(), {}
    for f in model.floors:
        for top in (False, True):
            ids, ll = [], []
            for r in f.rings:
                p = r.near if top and r.near else r.points(top)
                if len(set(p)) > 2:
                    k = tuple(p)
                    if k not in rings:
                        rings[k] = shapely.LinearRing(p)
                    ids.append(r.tube)
                    ll.append(rings[k])
            if len(ll) > 1:
                a, b = shapely.STRtree(ll).query(ll, predicate="intersects")
                out |= {ids[i] for i, j in zip(a, b) if i != j}
    return out


def _tubes(layers, todo, plain, smooth, progress):
    from .slope import Tube, _apart
    base = []                                                        # низ каждого слоя
    for i, lay in enumerate(layers):
        z = layers[i - 1].z if i else 0.0
        base.append(z if lay.z - z <= lay.height * 1.6 or not i else round(lay.z - lay.height, 4))
    tops = [lay.z for lay in layers]
    arcs, tubes, under, owner, sizes = Arcs(), [], {}, [], []

    def below(z):
        """Линии всех контуров, что подходят к высоте z снизу."""
        if z not in under:
            got = [shapely.LineString([*(p for q, _ in t.at(z, arcs) for p in q[:-1]), t.at(z, arcs)[0][0][0]]) for t in tubes if t.z0 < z - 1e-6 and t.z1 > z - 1e-6]
            under.clear()
            under[z] = np.array(got, dtype=object)
        return under[z]
    for num, t in enumerate(todo):
        if not num % 10:
            progress(0.7 + 0.3 * num / len(todo))
        n, i = len(t.rings), t.first
        groups, slope = [], False
        mid = t.rings[n // 2]
        if n == 1 or max(t.moves, default=0) < 1e-9 or max(_apart(r, mid) for r in t.rings) <= SAME:
            groups = [(0, n, mid)]
        elif n >= 3 and smooth and not plain.get(num):
            slope = True
        else:
            a = 0
            for b in range(1, n + 1):
                if b == n or _apart(t.rings[b], t.rings[a]) > SAME:
                    groups.append((a, b, t.rings[a]))
                    a = b
        if slope:
            tube = Tube(t, base[i], tops[i + n - 1], [(base[i + k] + tops[i + k]) / 2 for k in range(n)], [base[i + k] for k in range(n)])
            tube.settle(below(base[i]), PULL)
            tubes.append(tube)
        for a, b, ring in groups:
            z = base[i + a]
            one = MultiPolygon([ring])
            if plain.get(num, 0) < 2:
                one = arcs.round(settle(arcs.circles(one), below(z), arcs))
            tubes.append(Post(one.geoms[0].exterior, z, tops[i + b - 1], t.hole, arcs))
        if len(tubes) > len(owner):
            b = np.array([r.bounds for r in t.rings])
            sizes += [(*b[:, :2].min(0), *b[:, 2:].max(0))] * (len(tubes) - len(owner))
        owner += [num] * (len(tubes) - len(owner))
    _blunt([t for t in tubes if not isinstance(t, Post)], tubes, arcs)
    step = max(lay.height for lay in layers)
    boxes = {id(t): b for t, b in zip(tubes, sizes)}
    for t in tubes:
        if not isinstance(t, Post):
            for top, z in ((False, t.z0), (True, t.z1)):
                if t.free:
                    continue
                x0, y0, x1, y1 = boxes[id(t)]
                free = True                                          # рядом никто не проходит, не начинается и не кончается на этой же высоте
                for u in tubes:
                    if u is not t and u.z0 < z + 1e-6 and u.z1 > z - 1e-6:
                        a = boxes[id(u)]
                        free = free and (a[0] > x1 or a[2] < x0 or a[1] > y1 or a[3] < y0)
                t.tip(top, free, step)
    return Model(_cut(tubes, arcs), arcs, tubes), owner


def _blunt(slopes, tubes, arcs):
    """Наклонную стенку тянем на полслоя дальше её последнего слоя. Если там она упирается в соседнюю, не тянем."""
    ring = lambda t, z: shapely.LinearRing([p for q, _ in t.at(z, arcs) for p in q[:-1]])
    for t in slopes:
        if t.free:
            continue
        for top, z in ((False, t.z0), (True, t.z1)):
            me = ring(t, z)
            near = [u for u in tubes if u is not t and (u.z0 < z - 1e-6 and u.z1 > z - 1e-6 if top else u.z0 < z + 1e-6 and u.z1 > z + 1e-6)]
            if not me.is_valid or me.is_ccw == t.hole or any(shapely.distance(me, ring(u, z)) < 0.05 for u in near):
                t.blunt(top)


def _cut(tubes, arcs):
    """Трубки → этажи: на каждой высоте, где что-то начинается, кончается или меняет наклон, проходит плоскость."""
    zz = sorted({round(z, 4) for t in tubes for z in ([t.z0, t.z1] if isinstance(t, Post) else t.knots)})
    planes = [zz[0]]
    for z in zz[1:]:
        if z - planes[-1] > 1e-4:
            planes.append(z)
    for t in tubes:
        if t.free:
            t.knots = [min(planes, key=lambda p: abs(p - z)) for z in t.knots]
    order = sorted(range(len(tubes)), key=lambda n: tubes[n].z0)
    out = []
    for z0, z1 in zip(planes, planes[1:]):
        rings = []
        for n in order:
            t = tubes[n]
            if t.z0 > z0 + 1e-6:
                break
            if t.z1 < z1 - 1e-6:
                continue
            if t.free:
                from .slope import strip
                knots = t.knots
                start = max(z for z in knots if z <= z0 + 1e-6)
                a, b = t.at(z0, arcs)[0][0], t.at(z1, arcs)[0][0]
                if start < z0 - 1e-6:
                    rings.append(Ring([Edge(a, b)], t.hole, tube=n, ghost=True))
                    continue
                end = min(z for z in knots if z > z0 + 1e-6)
                near, b = b[:-1], t.at(end, arcs)[0][0]
                rings.append(Ring([Edge(a, b)], t.hole, strip(np.array(a[:-1]), np.array(b[:-1])), n, end, near))
                continue
            lo, hi = t.at(z0, arcs), t.at(z1, arcs)
            if isinstance(t, Post):
                rings.append(Ring([Edge(p, p, g, g) for p, g in lo], t.hole, tube=n))
            else:
                part = t.piece((z0 + z1) / 2)
                b = t.segs[part][4]
                b = b and (b.r, b.z)
                rings.append(Ring([Edge(p, q, g, h, b, (n, part, k)) for k, ((p, g), (q, h)) in enumerate(zip(lo, hi))], t.hole, tube=n))
        out.append(Floor(z0, z1, rings))
    return out
