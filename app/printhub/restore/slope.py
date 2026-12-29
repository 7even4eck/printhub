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
ROUND = 0.03            # то же для круглого профиля: шар, лежачий цилиндр, скругление
STEEP = 12              # за слой контур не уезжает дальше стольких его высот, иначе это ступенька


# ---------- контур → отрезки и дуги ----------
@dataclass
class Lines:
    """Контур: узлы, и что идёт из каждого узла в следующий. nodes [n, 2], bows [n] = (cx, cy, r) или None."""
    nodes: np.ndarray
    bows: list
    full: bool = False              # целый круг: узлы на 0° и 180°


def _turn(a, p, q, cx, cy, a0, a1):
    """Угол дуги от p до q со знаком: в какую сторону, подсказывает точка контура сразу после p."""
    i = int(np.hypot(*(a - p).T).argmin())
    j = int(np.hypot(*(a - q).T).argmin())
    k = (i + max(1, ((j - i) % len(a)) // 2)) % len(a)               # точка посередине дуги
    m = math.atan2(a[k][1] - cy, a[k][0] - cx)
    d = (a1 - a0) % (2 * math.pi)
    return d if (m - a0) % (2 * math.pi) < d else d - 2 * math.pi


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
            bows.append(found[1][:3])
            i = found[0]
        else:
            bows.append(None)
            i += 1
    # короткий отрезок у конца дуги, который лежит на её же круге, — это тоже она; два куска одной дуги — одна
    i = 0
    while i < len(nodes) and len(nodes) > 2:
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
    while i < len(nodes) and len(nodes) > 2:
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
    # дугу больше 140° делим точно посередине, чтобы она делилась одинаково на всех слоях
    out, bb = [], []
    for i in range(m):
        out.append(fixed[i])
        bb.append(bows[i])
        if bows[i]:
            cx, cy, r = bows[i]
            q = fixed[(i + 1) % m]
            a0, a1 = math.atan2(fixed[i][1] - cy, fixed[i][0] - cx), math.atan2(q[1] - cy, q[0] - cx)
            turn = _turn(a, fixed[i], q, cx, cy, a0, a1)
            if abs(turn) > 2.45:
                out.append(np.array([cx + r * math.cos(a0 + turn / 2), cy + r * math.sin(a0 + turn / 2)]))
                bb.append(bows[i])
    return Lines(np.array(out), bb)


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


# ---------- круглый профиль ----------
@dataclass
class Bow:
    """Участок, где контур едет по дуге: значения = c + w · sqrt(r² − (h − z)²). Так едут шар, лежачий цилиндр и любое скругление."""
    r: float
    z: float
    c: np.ndarray
    w: np.ndarray

    def wide(self, h):
        return np.sqrt(np.maximum(self.r ** 2 - (h - self.z) ** 2, 0.0))

    def at(self, h):
        return self.c + self.w * self.wide(h)


def bend(z, y, old=None):
    """Подобрать круглый профиль к участку. None — не круглый."""
    m = int(np.ptp(y, axis=0).argmax())
    if np.ptp(y[:, m]) < 0.15:
        return None
    zm = z.mean()

    def solve(r, z0, snap=False):
        """При известном круге остальное считается сразу. Отклонение — поперёк поверхности."""
        inside = r * r - (z - z0) ** 2
        if inside.min() < -(0.02 * r + 0.03) ** 2:
            return None
        g = np.sqrt(np.maximum(inside, 0))
        gm = g.mean()
        den = ((g - gm) ** 2).sum()
        if den < 1e-9:
            return None
        w = ((g - gm)[:, None] * (y - y.mean(0))).sum(0) / den
        w[np.abs(w) * np.ptp(g) < 0.012] = 0
        if snap:
            near = np.abs(np.abs(w) - 1) < 0.05
            w[near] = np.sign(w[near])
        c = (y - g[:, None] * w).mean(0)
        slope = np.abs(w) * (np.abs(z - z0) / np.maximum(g, 0.02 * r))[:, None]
        d = (y - c - g[:, None] * w) / np.sqrt(1 + slope ** 2)
        return Bow(r, z0, c, w), d
    starts = [(old.r, old.z)] if old else []
    u, v = z - zm, y[:, m] - y[:, m].mean()
    for A, get in ((np.column_stack([2 * u, 2 * v, np.ones(len(u))]), lambda q: (q[2] + q[0] ** 2 + q[1] ** 2, q[0])),
                   (np.column_stack([v * v, v, u, np.ones(len(u))]), None)):
        try:
            q = np.linalg.lstsq(A, u * u + v * v if get else -u * u, rcond=None)[0]
        except np.linalg.LinAlgError:
            continue
        if get:
            r2, z0 = get(q)
        elif q[0] > 1e-6:                                            # эллипс: u² + a·v² + b·v + c·u + d = 0
            z0 = -q[2] / 2
            r2 = z0 ** 2 + q[1] ** 2 / (4 * q[0]) - q[3]
        else:
            continue
        if 0.04 < r2 < 4e6:
            starts.append((math.sqrt(r2), z0 + zm))
    best = None
    for r, z0 in starts:
        for snap in (True, False):
            p, got = np.array([r, z0]), solve(r, z0, snap)
            if not got:                                              # край профиля вышел за круг: чуть увеличим
                p[0] = np.abs(z - z0).max() + 1e-3
                got = solve(*p, snap)
            if not got:
                continue
            for _ in range(12):
                e = got[1].ravel()
                J = []
                for i in (0, 1):
                    q = p.copy()
                    q[i] += 1e-4 * (1 + abs(p[0]))
                    t = solve(*q, snap)
                    if not t:
                        break
                    J.append((t[1].ravel() - e) / (q[i] - p[i]))
                if len(J) < 2:
                    break
                J = np.array(J).T
                step = np.linalg.lstsq(J.T @ J + 1e-9 * np.eye(2), -J.T @ e, rcond=None)[0]
                k = 1.0
                while k > 0.05:
                    t = solve(*(p + k * step), snap) if (p + k * step)[0] > 0.1 else None
                    if t and (t[1] ** 2).sum() < (e ** 2).sum():
                        break
                    k /= 2
                else:
                    break
                p, got = p + k * step, t
                if np.abs(k * step).max() < 1e-5:
                    break
            err = np.abs(got[1]).max()
            if err <= ROUND and (best is None or err < best[0] - (0 if best[2] == snap else 0.012 if best[2] else -0.012)):
                best = err, got[0], snap
    if not best or best[1].r > 1500:
        return None
    b = best[1]
    b.r, b.z = float(b.r), float(b.z)
    return b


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
            bow = None
            if n - a >= 6 and b < n:                                 # прямая кончилась: может, профиль круглый
                t, step = min(n, max(a + 6, b + 2)), 4
                bow = bend(z[a:t], sig[a:t])
                while bow and t < n:
                    u = min(n, t + step)
                    more = bend(z[a:u], sig[a:u], bow)
                    if more:
                        t, bow, step = u, more, step * 2
                    elif step > 1:
                        step = max(1, step // 4)
                    else:
                        break
                if bow and t - a > 1.6 * (b - a):
                    b = t
                else:
                    bow = None
            parts.append((a, b, bow) if bow else (a, b, *best[:2]))
            a = b
        flat = lambda p: len(p) == 4
        if len(parts) > 1 and parts[-1][1] - parts[-1][0] == 1:      # одинокий последний слой: наклон от предыдущего
            a, b = parts[-1][:2]
            k = (sig[a] - sig[a - 1]) / (z[a] - z[a - 1])
            parts[-1] = (a, b, k, sig[a] - k * z[a])
        if len(parts) > 1 and parts[0][1] - parts[0][0] == 1:
            k = (sig[1] - sig[0]) / (z[1] - z[0])
            parts[0] = (0, 1, k, sig[0] - k * z[0])
        at = lambda p, h: p[2] * h + p[3] if flat(p) else p[2].at(h)
        # отвесная стенка точнее скругления: скругление подвигаем к ней вплотную
        for i, p in enumerate(parts):
            if flat(p):
                continue
            for j, end in ((i - 1, p[2].z), (i + 1, p[2].z)):
                if 0 <= j < len(parts) and flat(parts[j]) and not parts[j][2].any():
                    d = parts[j][3] - (p[2].c + p[2].w * p[2].r)      # касание в самом широком месте профиля
                    if np.abs(d).max() < 0.04:
                        p[2].c = p[2].c + d
                        break
        self.segs, z0, v0 = [], self.z0, at(parts[0], self.z0)

        def add(p, z1, v1):
            nonlocal z0, v0
            if z1 - z0 > 1e-4:
                self.segs.append([round(float(z0), 4), round(float(z1), 4), v0, v1, None if flat(p) else p[2]])
            z0, v0 = z1, v1
        for p, q in zip(parts, parts[1:]):
            lo, hi = z[p[1] - 1], z[q[0]]
            mid = min(self.bounds, key=lambda h: abs(h - (lo + hi) / 2))                            # лучше ровно на границе слоёв
            tries = [mid, *np.linspace(lo, hi, 13)]
            gap = [np.abs(at(p, h) - at(q, h)).max() for h in tries]
            best = float(mid if gap[0] < 0.03 or gap[0] < min(gap) + 0.004 else round(tries[int(np.argmin(gap))], 2))
            if not lo - 1e-6 <= best <= hi + 1e-6:
                best = float(lo + hi) / 2
            u, v = at(p, best), at(q, best)
            off = np.abs(u - v).max()
            if flat(p) and flat(q) and off < 0.08:
                add(p, best, u if not p[2].any() else v if not q[2].any() else (u + v) / 2)
            elif flat(p) != flat(q) and off < 0.08:                   # поверхность точная, прямой участок подстроится
                add(p, best, v if flat(p) else u)
            elif off < 0.002:
                add(p, best, u)
            else:                                                    # излом между слоями
                t0, t1 = (lo, hi) if off >= 0.08 else (best - 0.15 * (hi - lo), best + 0.15 * (hi - lo))
                add(p, t0, at(p, t0))
                add((0, 0, 0, 0), t1, at(q, t1))
        add(parts[-1], self.z1, at(parts[-1], self.z1))
        self.ends = [at(parts[0], z[0]), at(parts[-1], z[-1])]
        self._split()

    def _split(self):
        """Круглый профиль делим в самом широком месте: выше и ниже него контур едет в одну сторону."""
        out = []
        for s in self.segs:
            b = s[4]
            if b and s[0] + 1e-3 < b.z < s[1] - 1e-3:
                m, v = round(b.z, 4), b.at(b.z)
                out += [[s[0], m, s[2], v, b], [m, s[1], v, s[3], b]]
            else:
                out.append(s)
        self.segs = out

    @property
    def knots(self):
        """Высоты плоскостей: концы участков, а на круглом профиле ещё и частые промежуточные, для гладкой сетки."""
        if self.free:
            return self._knots
        out = [self.segs[0][0]]
        for z0, z1, _, _, b in self.segs:
            if b:
                t0, t1 = (math.asin(max(-1, min(1, (h - b.z) / b.r))) for h in (z0, z1))
                n = max(1, math.ceil((t1 - t0) / (2 * math.acos(max(0.9, 1 - 0.004 / b.r)))))
                out += [round(b.z + b.r * math.sin(t0 + (t1 - t0) * i / n), 4) for i in range(1, n)]
            out.append(z1)
        return out

    @knots.setter
    def knots(self, v):
        self._knots = v

    def settle(self, lines, reach):
        """Низ трубки, который почти совпал с тем, что под ним, кладём точно туда."""
        if self.free or not len(lines) or self.shape.full:
            return
        n = 2 * len(self.shape.nodes)
        s = self.segs[0][2].copy()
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
        if self.segs[0][4] is None:                                  # круглую поверхность не портим
            self.segs[0][2] = s

    def blunt(self, top):
        """Конец не вытягиваем за последний слой: там стенка уже соседняя."""
        if self.free:
            return
        h, v = float(self.mids[-1 if top else 0]), self.ends[-1 if top else 0]
        if top:
            self.segs = [x for x in self.segs if x[0] < h - 1e-4]
            self.segs[-1][1], self.segs[-1][3] = round(h, 4), v
            self.segs.append([round(h, 4), self.z1, v, v, None])
        else:
            self.segs = [x for x in self.segs if x[1] > h + 1e-4]
            self.segs[0][0], self.segs[0][2] = round(h, 4), v
            self.segs.insert(0, [self.z0, round(h, 4), v, v, None])

    def tip(self, top, free, step):
        """Макушка круглого профиля. Последний слой бывает выше неё или чуть не доходит: если рядом никого, кончаем точно на макушке."""
        if self.free or self.segs[-1 if top else 0][4] is None:
            return
        s = self.segs[-1 if top else 0]
        b, way = s[4], 1 if top else -1
        end = self.z1 if top else self.z0
        n = 2 * len(self.shape.nodes)
        ball = np.abs(b.c[n + 2::3]).max(initial=0) < 0.1 and self.shape.full
        d = (end - b.z) * way - b.r
        if not ball and 1e-4 < d < 0.6 * step:                       # скругление кончается ровно на плоскости верха
            b.r, b.c = b.r + d, b.c - b.w * d
        pole = round(b.z + way * math.sqrt(max(b.r ** 2 - (0.0009 if ball else 0.0144), 0)), 4)
        over = (end - pole) * way                                    # больше нуля — слой вылез за макушку
        i, j = (1, 3) if top else (0, 2)
        if (pole - s[0 if top else 1]) * way < 0.01:
            return
        if over > 1e-4 or free and ball and over > -0.8 * step and (top or pole >= 0):
            s[i], s[j] = pole, b.at(pole)
            if free:
                if top:
                    self.z1 = pole
                else:
                    self.z0 = pole
            else:
                rest = [pole, end, s[j], s[j], None] if top else [end, pole, s[j], s[j], None]
                self.segs.insert(len(self.segs) if top else 0, rest)

    def piece(self, h):
        """Номер участка, в который попадает высота."""
        return next((i for i, s in enumerate(self.segs) if h < s[1] - 1e-6), len(self.segs) - 1)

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
        a, b, u, v, bow = self.segs[i]
        t = (h - a) / (b - a)
        s = bow.at(h) if bow and 1e-6 < t < 1 - 1e-6 else u * (1 - t) + v * t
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
            r = max(x[2 * n + 3 * m + 2] for s in self.segs for x in s[2:4])
            if self.shape.full:
                da = math.pi
            else:
                da = 0.0
                for x in (self.segs[0][2], self.segs[-1][3]):
                    p, q = x[2 * j:2 * j + 2], x[2 * ((j + 1) % n):2 * ((j + 1) % n) + 2]
                    da = max(da, 2 * math.asin(min(1, math.dist(p, q) / 2 / max(x[2 * n + 3 * m + 2], 1e-3))))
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
