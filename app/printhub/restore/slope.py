"""Наклоны без лесенки. Каждый контур прослеживаем снизу вверх, получается «трубка».

Стоит на месте — обычная отвесная стенка. Ровно едет — одна наклонная грань или конус на все слои. Плавная форма без ясных рёбер
сшивается от слоя к слою полосой треугольников. Слайсер режет деталь посередине слоя, поэтому контур слоя стоит на середине его высоты.
"""
import math
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely import LineString, Polygon

from .shape import GRID, OFF, SAG, SAME, Arcs, key

EVEN = 0.012            # насколько контур слоя может отойти от ровного наклона, мм
JITTER = 0.035          # а если слайсер сильно дрожит, то вот настолько
LOOSE = 0.05            # то же для вольной формы без рёбер
STILL = 0.02            # меньше этого за весь участок — стенка отвесная
STEEP = 12              # за слой контур не уезжает дальше стольких его высот, иначе это ступенька


# ---------- контур → отрезки и дуги ----------
@dataclass
class Lines:
    """Контур: узлы, и что идёт из каждого узла в следующий. nodes [n, 2], bows [n] = (cx, cy, r) или None."""
    nodes: np.ndarray
    bows: list
    full: bool = False              # целый круг: узлы на 0° и 180°


def lines(pts, ccw=True):
    """Разбор контура. Точки без повтора первой в конце."""
    a = np.array(pts, float)
    c = Arcs()._whole(a) if len(a) >= 12 else None
    if c:
        cx, cy, r = Arcs._solve(a)
        return Lines(np.array([[cx + r, cy], [cx - r, cy]]), [(cx, cy, r)] * 2, True)
    n = len(a)
    seg = np.hypot(*(np.roll(a, -1, 0) - a).T)
    k = (int(seg.argmax()) + 1) % n
    a = np.roll(a, -k, 0)
    b = np.vstack([a, a[:1]])
    nodes, bows, i = [], [], 0
    while i < n:
        best, found = i + 4, None
        while best <= n and (fit := Arcs._fit(b[i:best + 1])):
            found = best, fit
            best += 1
        nodes.append(b[i])
        if found and abs(found[1][3]) >= 0.25:
            bows.append(found[1][:3] if abs(found[1][3]) < 3.0 else None)
            if bows[-1] is None:                                     # большая дуга: пополам
                j = (i + found[0]) // 2
                bows[-1] = found[1][:3]
                nodes.append(b[j])
                bows.append(found[1][:3])
            i = found[0]
        else:
            bows.append(None)
            i += 1
    # короткий отрезок у конца дуги, который лежит на её же круге, — это тоже она; два куска одной дуги — одна
    i = 0
    while i < len(nodes) and len(nodes) > 3:
        m = len(nodes)
        prev, this, p, q = bows[i - 1], bows[i], nodes[i - 1], nodes[(i + 1) % m]
        ln, back = math.dist(nodes[i], q), math.dist(nodes[i], p)
        on = lambda c, bow: abs(math.hypot(c[0] - bow[0], c[1] - bow[1]) - bow[2]) < 1.5 * OFF
        if prev and not this and ln < 0.45 * prev[2] and ln < 1.5 and on(q, prev) or prev and this and on(q, prev) and on(p, this) and ln + back < 2.2 * min(prev[2], this[2]):
            del nodes[i], bows[i]                                    # узел между ними лишний, дуга идёт дальше
        elif this and not prev and back < 0.45 * this[2] and back < 1.5 and on(p, this):
            del nodes[i]
            del bows[i - 1]
        else:
            i += 1
            continue
        i = max(0, i - 1)
    # отрезки, которые продолжают друг друга
    i = 0
    while i < len(nodes) and len(nodes) > 3:
        p, q, s = nodes[i - 1], nodes[i], nodes[(i + 1) % len(nodes)]
        d = s - p
        ln = math.hypot(*d)
        if bows[i - 1] is None and bows[i] is None and ln > 1e-6 and abs(d[0] * (q - p)[1] - d[1] * (q - p)[0]) / ln < 0.004:
            del nodes[i], bows[i]
        else:
            i += 1
    nodes = np.array(nodes)
    # где отрезок переходит в дугу по касательной, узел ставим точно в точку касания
    m = len(nodes)
    fixed = nodes.copy()
    for i in range(m):
        prev, this = bows[i - 1], bows[i]
        if (prev is None) == (this is None):
            continue
        cx, cy, r = this or prev
        p, q = (nodes[i - 1], nodes[i]) if prev is None else (nodes[i], nodes[(i + 1) % m])
        d = q - p
        ln = math.hypot(*d)
        if ln < 0.3:
            continue
        t = ((cx - p[0]) * d[0] + (cy - p[1]) * d[1]) / ln ** 2
        f = p + t * d
        if abs(math.hypot(f[0] - cx, f[1] - cy) - r) < OFF and math.dist(f, nodes[i]) < 0.35 * r + 0.1:
            fixed[i] = f
    return Lines(fixed, bows)


def pair(a: Lines, b: Lines):
    """Сдвиг, при котором контур b ложится на a узел в узел. None — устроены по-разному."""
    n = len(a.nodes)
    if a.full or b.full:
        return 0 if a.full and b.full else None
    if len(b.nodes) != n or n > 400:
        return None
    ta, tb = np.array([x is not None for x in a.bows]), np.array([x is not None for x in b.bows])
    best = None
    for s in range(n):
        if ta[0] == tb[s] and (ta == np.roll(tb, -s)).all():
            d = np.abs(np.roll(b.nodes, -s, 0) - a.nodes).max()
            if best is None or d < best[0]:
                best = d, s
    if best is None:
        return None
    s = best[1]
    p, q = a.nodes, np.roll(b.nodes, -s, 0)
    da, db = np.roll(p, -1, 0) - p, np.roll(q, -1, 0) - q
    la, lb = np.hypot(*da.T), np.hypot(*db.T)
    turn = np.abs(da[:, 0] * db[:, 1] - da[:, 1] * db[:, 0]) / np.maximum(la * lb, 1e-9)
    long = np.minimum(la, lb) > 0.4
    if (turn[long] > 0.06).any() or ((da * db).sum(1) < 0).any():
        return None
    for x, y in zip(a.bows, b.bows[s:] + b.bows[:s]):
        if x and y and (max(x[2], y[2]) > 3 * min(x[2], y[2]) + 1):
            return None
    return s


def turned(a: Lines, s):
    return Lines(np.roll(a.nodes, -s, 0), a.bows[s:] + a.bows[:s], a.full)


# ---------- прослеживаем контуры ----------
@dataclass
class Track:
    first: int                                       # номер нижнего слоя
    rings: list = field(default_factory=list)        # контур на каждом слое: Polygon без дырок
    hole: bool = False
    moves: list = field(default_factory=list)        # насколько уехал при переходе на следующий слой


def _apart(p, q):
    a, b = shapely.points(shapely.get_coordinates(p)), shapely.points(shapely.get_coordinates(q))
    return max(shapely.distance(a, q.exterior).max(), shapely.distance(b, p.exterior).max())


def tracks(layers, outs):
    """Контуры слоёв → цепочки похожих контуров, один над другим."""
    done, live, z = [], [], None
    for i, (lay, s) in enumerate(zip(layers, outs)):
        rings = [(Polygon(r), h) for g in s.geoms for h, r in ((False, g.exterior), *((True, r) for r in g.interiors))]
        solid = i and lay.z - layers[i - 1].z <= lay.height * 1.6
        links, box = [], [np.array(p.bounds) for p, _ in rings]
        if solid:
            for t in live:
                last = np.array(t.rings[-1].bounds)
                for j, (p, h) in enumerate(rings):
                    if h == t.hole and (d := np.abs(box[j] - last).max()) < STEEP * lay.height:
                        links.append((d + 0.1 * abs(p.area - t.rings[-1].area) / (p.length + 1), id(t), t, j))
        links.sort(key=lambda x: x[:2])
        used_t, used_r, now = set(), set(), []
        for _, tid, t, j in links:
            if tid in used_t or j in used_r:
                continue
            d = _apart(t.rings[-1], rings[j][0])
            if d < STEEP * lay.height:
                used_t.add(tid)
                used_r.add(j)
                t.rings.append(rings[j][0])
                t.moves.append(d)
                now.append(t)
        done += [t for t in live if id(t) not in used_t]
        live = now + [Track(i, [p], h) for j, (p, h) in enumerate(rings) if j not in used_r]
    out = []
    for t in done + live:                                            # разрезаем там, где не наклон, а ступенька
        m, cut = t.moves, [0]
        for k, d in enumerate(m):
            if d <= SAME:
                continue
            near = max((m[j] for j in (k - 1, k + 1) if 0 <= j < len(m)), default=0)
            if near < 0.006 or d > 3.2 * near + 0.03:
                cut.append(k + 1)
        cut.append(len(t.rings))
        for a, b in zip(cut, cut[1:]):
            out.append(Track(t.first + a, t.rings[a:b], t.hole, m[a:b - 1]))
    return sorted(out, key=lambda t: t.first)


def polyholes(tracks):
    """Отверстие многогранником, который поворачивается от слоя к слою («полиотверстие» слайсера), — это круглое отверстие."""
    def even(ring):
        p = shapely.get_coordinates(ring.simplify(0.05))[:-1]
        if not 3 <= len(p) <= 40:
            return None
        way = np.roll(p, -1, 0) - p
        side = np.hypot(*way.T)
        ok = np.abs(side - np.median(side)) < 0.05 + 0.03 * np.median(side)     # у шва бывает лишний уголок
        if ok.sum() < max(3, 0.6 * len(p)):
            return None
        mid = (p + way / 2)[ok]                                      # середины сторон лежат на круге самого отверстия
        c = Arcs._solve(mid)
        if not c or np.abs(np.hypot(*(mid - c[:2]).T) - c[2]).max() > 0.02:
            return None
        n = round(math.pi / math.atan(np.median(side) / 2 / c[2]))
        return n, np.array(c[:2]), c[2], (math.atan2(mid[0][1] - c[1], mid[0][0] - c[0]) * n) % (2 * math.pi)
    for t in tracks:
        if not t.hole or len(t.rings) < 3:
            continue
        ev = [even(r) for r in t.rings]
        same = [(i, abs(a[3] - b[3])) for i, (a, b) in enumerate(zip(ev, ev[1:])) if a and b and a[0] == b[0] <= 30]
        runs = [i for i, d in same if 0.5 < d < 2 * math.pi - 0.5]
        if len(runs) < 2 or len(runs) < 0.6 * len(same):             # многогранник стоит на месте: таким его и задумали
            continue
        for i in {j for i in runs for j in (i - 1, i, i + 1, i + 2)}:
            if 0 <= i < len(ev) and ev[i] and ev[i][0] == ev[runs[0]][0]:
                t.rings[i] = shapely.Point(ev[i][1]).buffer(ev[i][2], quad_segs=24)
        t.moves = [_apart(a, b) for a, b in zip(t.rings, t.rings[1:])]
    return tracks


# ---------- трубка с наклонами ----------
class Tube:
    """Контур, который знает себя на любой высоте своего участка."""

    def __init__(self, track, z0, z1, mids, bounds):
        self.bounds = bounds
        self.z0, self.z1, self.hole = z0, z1, track.hole
        self.free = False
        rings = [self._pts(r, track.hole) for r in track.rings]
        ll = [lines(p) for p in rings]
        sort = [(x.full, len(x.nodes), sum(b is not None for b in x.bows)) for x in ll]
        usual = max(sort, key=sort.count)                            # как контур устроен на большинстве слоёв
        good = []
        for k, x in enumerate(ll):
            if sort[k] != usual:
                continue
            if good:
                s = pair(ll[good[-1]], x)
                if s is None:
                    continue
                ll[k] = turned(x, s)
            good.append(k)
        n = len(ll)
        self.free = len(good) < max(3, 0.35 * n) or max(np.diff([-1, *good, n])) > 6
        self.mids = np.array(mids)
        if not self.free:
            self.shape = ll[good[0]]
            self.bowed = [i for i, b in enumerate(self.shape.bows) if b]
            sig = np.array([np.concatenate([ll[k].nodes.ravel(), *(ll[k].bows[i] for i in self.bowed)]) for k in good])
            if track.first == 0 and good[:4] == [0, 1, 2, 3] and np.abs(sig[1] - 2 * sig[2] + sig[3]).max() < 0.03:
                more = 2 * sig[1] - sig[2]                           # первый слой слайсер поджимает: берём его с продолжения наклона
                if np.abs(sig[0] - more).max() < 0.6:
                    sig[0] = more
            self._fit(sig, self.mids[good])
            odd = [k for k in range(n) if k not in good]
            arcs = Arcs()
            self.free = any(_apart(Polygon([p for q, _ in self.at(self.mids[k], arcs) for p in q[:-1]]), track.rings[k])
                            > max(0.15, 0.6 * track.moves[min(k, n - 2)] if k in (0, n - 1) else 0) for k in odd)
        if self.free:
            self._sew(rings)
            self.knots = [z0, *self.mids, z1]

    def _sew(self, rings):
        """Вольная форма: берём не каждый слой, а только те, без которых поверхность отойдёт от остальных больше чем на LOOSE."""
        from .shape import _far
        lay = [np.array(shapely.get_coordinates(LineString([*p, p[0]]).simplify(0.02))[:-1]) for p in rings]
        n, z = len(lay), self.mids

        def turn(a, b):                                              # начинаем обход рядом с началом нижнего
            return np.roll(b, -int(np.hypot(*(b - a[0]).T).argmin()), 0)

        def sewn(a, k):
            b = turn(lay[a], lay[k])
            st = strip(lay[a], b)
            if k - a < 2:
                return b, st
            i, j = np.array(st[:-1]).T
            p, q = lay[a][i % len(lay[a])], b[j % len(b)]
            for m in sorted({*np.linspace(a + 1, k - 1, min(k - a - 1, 5)).astype(int).tolist()}):
                t = (z[m] - z[a]) / (z[k] - z[a])
                if _far(p * (1 - t) + q * t, lay[m]) > LOOSE:
                    return None
            return b, st
        used, self.strips, a, step = [0], [], 0, 2
        while a < n - 1:
            k, got = a + 1, sewn(a, a + 1)
            jump = step
            while jump:
                t = min(n - 1, a + jump)
                more = sewn(a, t) if t > k else None
                if more:
                    k, got = t, more
                    jump = 0 if t == n - 1 else jump * 2
                else:
                    jump = jump // 2 if a + jump > k else 0
            step = max(2, k - a)
            lay[k] = got[0]
            self.strips.append(got[1])
            used.append(k)
            a = k
        self.lay, self.mids = [lay[k] for k in used], self.mids[used]

    @staticmethod
    def _pts(ring, hole):
        r = shapely.geometry.polygon.orient(ring, -1 if hole else 1).exterior
        return [tuple(c) for c in r.coords[:-1]]

    def _fit(self, sig, z):
        """Ломаная по высоте: где контур едет ровно, хватает двух точек на весь участок."""
        n = len(sig)
        shake = np.median(np.abs(sig[:-2] - 2 * sig[1:-1] + sig[2:]).max(1)) if n > 4 else 0
        tol = min(JITTER, max(EVEN, 1.5 * shake)) if shake < JITTER else EVEN

        def fit(a, b):
            if b - a == 1:
                return np.zeros(sig.shape[1]), sig[a].copy(), 0.0
            x, y = z[a:b], sig[a:b]
            mean = y.mean(0)
            if np.abs(y - mean).max() < STILL:
                return np.zeros(sig.shape[1]), mean, 0.0
            xm = x.mean()
            k = ((x - xm)[:, None] * (y - mean)).sum(0) / ((x - xm) ** 2).sum()
            k[np.abs(k) * (x[-1] - x[0]) < STILL * 0.6] = 0          # что почти не едет, стоит на месте
            c = mean - k * xm
            return k, c, np.abs(y - (x[:, None] * k + c)).max()
        parts, a = [], 0
        while a < n:
            b, best = a + 1, fit(a, a + 1)
            step = 1
            while b < n:                                             # удваиваем шаг, потом уточняем
                t = min(n, b + step)
                f = fit(a, t)
                if f[2] <= tol:
                    b, best, step = t, f, step * 2
                elif step > 1:
                    step = max(1, step // 4)
                else:
                    break
            parts.append((a, b, *best[:2]))
            a = b
        if len(parts) > 1 and parts[-1][1] - parts[-1][0] == 1:      # одинокий последний слой: наклон от предыдущего
            a, b, _, _ = parts[-1]
            k = (sig[a] - sig[a - 1]) / (z[a] - z[a - 1])
            parts[-1] = (a, b, k, sig[a] - k * z[a])
        if len(parts) > 1 and parts[0][1] - parts[0][0] == 1:
            k = (sig[1] - sig[0]) / (z[1] - z[0])
            parts[0] = (0, 1, k, sig[0] - k * z[0])
        at = lambda p, h: p[2] * h + p[3]
        kn = [(self.z0, at(parts[0], self.z0))]
        for p, q in zip(parts, parts[1:]):
            lo, hi = z[p[1] - 1], z[q[0]]
            dk, dc = p[2] - q[2], p[3] - q[3]
            best = float(np.clip(-(dk * dc).sum() / max((dk ** 2).sum(), 1e-12), lo, hi))
            mid = self.bounds[p[1]]                              # лучше ровно на границе слоёв
            if np.abs(at(p, mid) - at(q, mid)).max() < 0.03 or abs(best - mid) < 0.02:
                best = mid
            else:
                best = round(best, 2)
            u, v = at(p, best), at(q, best)
            if np.abs(u - v).max() < 0.08:
                kn.append((best, u if not p[2].any() else v if not q[2].any() else (u + v) / 2))
            else:                                                    # излом между слоями
                kn += [(lo, at(p, lo)), (hi, at(q, hi))]
        kn.append((self.z1, at(parts[-1], self.z1)))
        self.knots, self.sig = [], []
        for h, s in kn:
            if self.knots and h - self.knots[-1] < 1e-4:
                continue
            self.knots.append(round(float(h), 4))
            self.sig.append(s)
        self.ends = [at(parts[0], z[0]), at(parts[-1], z[-1])]

    def settle(self, lines, reach):
        """Низ трубки, который почти совпал с тем, что под ним, кладём точно туда."""
        if self.free or not len(lines) or self.shape.full:
            return
        n = 2 * len(self.shape.nodes)
        s = self.sig[0].copy()
        p = s[:n].reshape(-1, 2)
        spots = shapely.get_coordinates(list(lines))
        for i, c in enumerate(p):
            d = np.hypot(*(spots - c).T)
            if d.min() < reach:
                p[i] = spots[d.argmin()]
                continue
            q = shapely.Point(c)
            d = shapely.distance(q, lines)
            if d.min() < reach:
                ln = lines[int(d.argmin())]
                p[i] = ln.interpolate(ln.project(q)).coords[0]
        s[:n] = p.ravel()
        self.sig[0] = s

    def blunt(self, top):
        """Конец не вытягиваем за последний слой: там стенка уже соседняя."""
        if self.free:
            return
        k = -1 if top else 0
        h = float(self.mids[k])
        self.sig[k] = self.ends[k]
        inner = [(a, s) for a, s in zip(self.knots, self.sig) if (a < h - 1e-4 if top else a > h + 1e-4)]
        edge = [(round(h, 4), self.ends[k]), (self.knots[k], self.ends[k])]
        both = inner + edge if top else edge[::-1] + inner
        self.knots, self.sig = [a for a, _ in both], [s for _, s in both]

    def piece(self, h):
        """Номер участка, в который попадает высота."""
        return max(0, min(len(self.knots) - 2, int(np.searchsorted(self.knots, h + 1e-6)) - 1))

    def at(self, h, arcs):
        """Контур на высоте h: [(точки, номер дуги или None), …]. У вольной формы один кусок без дуг."""
        if self.free:
            k = int(np.searchsorted(self.mids, h + 1e-6)) - 1
            if k < 0 or k >= len(self.lay) - 1:
                p = self.lay[0 if k < 0 else -1]
            else:
                t = (h - self.mids[k]) / (self.mids[k + 1] - self.mids[k])
                a, b = self.lay[k], self.lay[k + 1]
                p = a if t < 1e-3 else b if t > 1 - 1e-3 else np.array([a[i % len(a)] * (1 - t) + b[j % len(b)] * t for i, j in self.strips[k]])
            q = clean([key(c) for c in p])
            return [([*q, q[0]], None)]
        i = self.piece(h)
        t = (h - self.knots[i]) / (self.knots[i + 1] - self.knots[i])
        s = self.sig[i] * (1 - t) + self.sig[i + 1] * t
        n = len(self.shape.nodes)
        bows = {}
        for m, j in enumerate(self.bowed):
            cx, cy, r = s[2 * n + 3 * m:2 * n + 3 * m + 3]
            bows[j] = cx, cy, max(r, 0.03)
        if self.shape.full:
            cx, cy, r = (round(float(v), 4) for v in bows[0])
            sign, tag = -1 if self.hole else 1, arcs.tag(cx, cy, r)
            halves = [Arcs._points(cx, cy, r, 0 if k == 0 else math.pi, sign * math.pi, n=self.count(0)) for k in (0, 1)]
            halves[1][-1], halves[1][0] = halves[0][0], halves[0][-1]
            return [(q, tag) for q in halves]
        nodes = [key(c) for c in s[:2 * n].reshape(-1, 2)]
        out = []
        for j in range(n):
            p, q = nodes[j], nodes[(j + 1) % n]
            if j not in bows or p == q:
                out.append(([p, q], None))
                continue
            cx, cy, r = bows[j]
            ln = math.dist(p, q)
            mx, my, ux, uy = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2, -(q[1] - p[1]) / ln, (q[0] - p[0]) / ln
            d = (cx - mx) * ux + (cy - my) * uy                     # центр точно на серединном перпендикуляре
            cx, cy = mx + ux * d, my + uy * d
            r = math.dist(p, (cx, cy))
            a0 = math.atan2(p[1] - cy, p[0] - cx)
            da = (math.atan2(q[1] - cy, q[0] - cx) - a0 + math.pi) % (2 * math.pi) - math.pi
            out.append((Arcs._points(cx, cy, r, a0, da, p, q, n=self.count(j)), arcs.tag(round(cx, 4), round(cy, 4), round(r, 4))))
        return out

    def count(self, j):
        """На сколько отрезков делим дугу: одинаково на всей трубке."""
        if not hasattr(self, "_count"):
            self._count = {}
        if j not in self._count:
            m, n = self.bowed.index(j), len(self.shape.nodes)
            r = max(s[2 * n + 3 * m + 2] for s in self.sig)
            if self.shape.full:
                da = math.pi
            else:
                p = self.sig[0][2 * j:2 * j + 2]
                q = self.sig[0][2 * ((j + 1) % n):2 * ((j + 1) % n) + 2]
                da = 2 * math.asin(min(1, math.dist(p, q) / 2 / max(self.sig[0][2 * n + 3 * m + 2], 1e-3)))
            self._count[j] = max(3, math.ceil(max(da, 0.3) / (2 * math.acos(max(0.5, 1 - 0.003 / max(r, 0.05))))))
        return self._count[j]


def clean(q):
    out = []
    for c in q:
        if not out or out[-1] != c:
            out.append(c)
    while len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def strip(a, b):
    """Полоса между двумя замкнутыми ломаными: пары номеров (точка a, точка b), по одной точке за шаг, от общего начала до него же."""
    n, m = len(a), len(b)
    la, lb = (np.concatenate([[0], np.cumsum(np.hypot(*(np.roll(x, -1, 0) - x).T))]) for x in (a, b))
    la, lb = (la / la[-1]).tolist(), (lb / lb[-1]).tolist()
    pa, pb = [tuple(p) for p in np.asarray(a).tolist()], [tuple(p) for p in np.asarray(b).tolist()]
    i = j = 0
    out = [(0, 0)]
    while i < n or j < m:
        if i == n:
            j += 1
        elif j == m:
            i += 1
        else:
            da, db = math.dist(pa[(i + 1) % n], pb[j % m]), math.dist(pa[i % n], pb[(j + 1) % m])
            ahead = la[i + 1] - lb[j + 1]                            # не даём одному контуру убежать вперёд
            if abs(ahead) > 0.06:
                da, db = (1, 0) if ahead > 0 else (0, 1)
            if da < db or da == db and la[i + 1] < lb[j + 1]:
                i += 1
            else:
                j += 1
        out.append((i, j))
    return out
