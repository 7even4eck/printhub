"""Запись STEP, STL и 3MF без сторонних программ."""
import math
import struct
import zipfile
from datetime import datetime

import numpy as np

from . import MADE_BY


def step(solid, path, name):
    """STEP AP214, миллиметры. Нужен solid.build()."""
    def text(s):
        return "".join(c if 32 <= ord(c) < 127 and c not in "'\\" else "''" if c == "'" else "\\\\" if c == "\\" else f"\\X2\\{ord(c):04X}\\X0\\" for c in s if ord(c) < 0x10000)
    n, title = 0, text(name)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('Restored from G-code'),'2;1');\n"
                f"FILE_NAME('{title}','{datetime.now():%Y-%m-%dT%H:%M:%S}',(''),(''),'{MADE_BY}','PrintHub','');\n"
                "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n")

        def add(s):
            nonlocal n
            n += 1
            f.write(f"#{n}={s};\n")
            return f"#{n}"

        def num(v):
            s = f"{v:.6f}".rstrip("0")
            return "0." if s in ("-0.", "0.") else s

        def refs(x):
            return "(" + ",".join(x) + ")"
        dirs, points, verts, frames = {}, {}, {}, {}

        def direction(x, y, z):
            ln = math.sqrt(x * x + y * y + z * z)
            k = tuple(f"{c / ln:.12f}" for c in (x, y, z))
            if k not in dirs:
                dirs[k] = add("DIRECTION('',(" + ",".join(k) + "))")
            return dirs[k]

        def point(x, y, z):
            k = num(x), num(y), num(z)
            if k not in points:
                points[k] = add("CARTESIAN_POINT('',(" + ",".join(k) + "))")
            return points[k]

        def vertex(p, k):
            if (p, k) not in verts:
                verts[p, k] = add(f"VERTEX_POINT('',{point(*p, solid.z[k])})")
            return verts[p, k]

        def frame(x, y, z, axis, ref):
            k = point(x, y, z), direction(*axis), direction(*ref)
            if k not in frames:
                frames[k] = add(f"AXIS2_PLACEMENT_3D('',{k[0]},{k[1]},{k[2]})")
            return frames[k]
        Z, X = (0, 0, 1), (1, 0, 0)
        curve = {}

        def edge(i):
            if i in curve:
                return curve[i]
            k, a, b, tag, ccw = solid.edges[i]
            if isinstance(k, tuple):                                   # боковое
                v0, v1 = vertex(a, k[0]), vertex(b, k[1])
                way = direction(b[0] - a[0], b[1] - a[1], solid.z[k[1]] - solid.z[k[0]])
                line = add(f"LINE('',{point(*a, solid.z[k[0]])},{add(f'VECTOR({chr(39) * 2},{way},1.)')})")
                curve[i] = add(f"EDGE_CURVE('',{v0},{v1},{line},.T.)")
            elif tag is None:
                line = add(f"LINE('',{point(*a, solid.z[k])},{add(f'VECTOR({chr(39) * 2},{direction(b[0] - a[0], b[1] - a[1], 0)},1.)')})")
                curve[i] = add(f"EDGE_CURVE('',{vertex(a, k)},{vertex(b, k)},{line},.T.)")
            else:
                cx, cy, r = solid.arcs.list[tag]
                c = add(f"CIRCLE('',{frame(cx, cy, solid.z[k], Z, X)},{num(r)})")
                curve[i] = add(f"EDGE_CURVE('',{vertex(a, k)},{vertex(b, k)},{c},{'.T.' if ccw else '.F.'})")
            return curve[i]

        def ruled(lo, hi, a, b, z0, z1, _):
            """Поверхность, натянутая между двумя дугами."""
            def turn(p, c):
                a0, a1 = (math.atan2(q[1] - c[1], q[0] - c[0]) for q in (p[0], p[-1]))
                m = math.atan2(p[1][1] - c[1], p[1][0] - c[0])
                d = (a1 - a0) % (2 * math.pi)
                return a0, d if (m - a0) % (2 * math.pi) < math.pi else d - 2 * math.pi
            arcs = [(c, z, *turn(p, c)) for p, c, z in ((lo, a, z0), (hi, b, z1))]
            n = max(1, math.ceil(max(abs(x[3]) for x in arcs) / 1.6))
            rows, weights = [], []
            for i in range(2 * n + 1):
                row, ww = [], []
                for (cx, cy, r), z, a0, da in arcs:
                    w = math.cos(da / n / 2) if i % 2 else 1.0
                    t = a0 + da * i / (2 * n)
                    row.append(point(cx + r / w * math.cos(t), cy + r / w * math.sin(t), z))
                    ww.append(f"{w:.12f}")
                rows.append(refs(row))
                weights.append(refs(ww))
            many = ",".join(["3", *["2"] * (n - 1), "3"])
            return add(f"(BOUNDED_SURFACE()B_SPLINE_SURFACE(2,1,{refs(rows)},.UNSPECIFIED.,.F.,.F.,.F.)B_SPLINE_SURFACE_WITH_KNOTS(({many}),(2,2),"
                       f"({','.join(f'{i}.' for i in range(n + 1))}),(0.,1.),.UNSPECIFIED.)GEOMETRIC_REPRESENTATION_ITEM()RATIONAL_B_SPLINE_SURFACE({refs(weights)})REPRESENTATION_ITEM('')SURFACE())")
        faces = []
        for fc in solid.faces:
            bounds = []
            for j, lp in enumerate(fc.loops):
                o = add(f"EDGE_LOOP('',{refs([add(f'ORIENTED_EDGE({chr(39) * 2},*,*,{edge(e)},' + ('.T.' if fwd else '.F.') + ')') for e, fwd in lp])})")
                bounds.append(add(f"{'FACE_BOUND' if j else 'FACE_OUTER_BOUND'}('',{o},.T.)"))
            same = ".T."
            if fc.kind == "flat":
                surf = add(f"PLANE('',{frame(0, 0, fc.z, (0, 0, 1 if fc.up else -1), X)})")
            elif fc.kind == "wall":
                (x0, y0), (x1, y1) = fc.base
                surf = add(f"PLANE('',{frame(x0, y0, fc.z, (y1 - y0, x0 - x1, 0), (x1 - x0, y1 - y0, 0))})")
            elif fc.kind == "slant":
                lo, hi, _, _, z0, z1, _ = fc.base
                way = [*((*p, z0) for p in dict.fromkeys((lo[0], lo[-1]))), *((*p, z1) for p in dict.fromkeys((hi[-1], hi[0])))]
                nx, ny, nz = (sum(p[i] * q[j] - p[j] * q[i] for p, q in zip(way, way[1:] + way[:1])) for i, j in ((1, 2), (2, 0), (0, 1)))
                # середина грани: ошибка округления делится на все углы поровну
                ref = max(((q[0] - p[0], q[1] - p[1], q[2] - p[2]) for p, q in zip(way, way[1:] + way[:1])), key=lambda v: v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
                surf = add(f"PLANE('',{frame(*(sum(p[i] for p in way) / len(way) for i in range(3)), (nx, ny, nz), ref)})")
            elif fc.kind == "cone":
                _, _, (cx, cy, r0), (_, _, r1), z0, z1, convex = fc.base
                axis, small, z = (Z, r0, z0) if r1 > r0 else ((0, 0, -1), r1, z1)
                surf = add(f"CONICAL_SURFACE('',{frame(cx, cy, z, axis, X)},{num(small)},{math.atan2(abs(r1 - r0), z1 - z0):.12f})")
                same = ".T." if convex else ".F."
            elif fc.kind == "ruled":
                surf = ruled(*fc.base)
            else:
                cx, cy, r, convex = fc.base
                surf = add(f"CYLINDRICAL_SURFACE('',{frame(cx, cy, 0, Z, X)},{num(r)})")
                same = ".T." if convex else ".F."
            faces.append(add(f"ADVANCED_FACE('',{refs(bounds)},{surf},{same})"))
        solids = []
        for b in solid.bodies:
            shell = add(f"CLOSED_SHELL('',{refs([faces[i] for i in b.outer])})")
            if b.voids:
                inner = [add(f"ORIENTED_CLOSED_SHELL('',*,{add(f'CLOSED_SHELL({chr(39) * 2},{refs([faces[i] for i in v])})')},.T.)") for v in b.voids]
                solids.append(add(f"BREP_WITH_VOIDS('{title}',{shell},{refs(inner)})"))
            else:
                solids.append(add(f"MANIFOLD_SOLID_BREP('{title}',{shell})"))
        mm = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
        rad = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
        sr = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
        tol = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.005),{mm},'distance_accuracy_value','')")
        ctx = add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({tol}))GLOBAL_UNIT_ASSIGNED_CONTEXT(({mm},{rad},{sr}))REPRESENTATION_CONTEXT('',''))")
        rep = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('{title}',{refs([frame(0, 0, 0, Z, X), *solids])},{ctx})")
        app = add("APPLICATION_CONTEXT('automotive design')")
        add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{app})")
        prod = add(f"PRODUCT('{title}','{title}','',({add(f'PRODUCT_CONTEXT({chr(39) * 2},{app},{chr(39)}mechanical{chr(39)})')}))")
        add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part','',({prod}))")
        form = add(f"PRODUCT_DEFINITION_FORMATION('','',{prod})")
        pd = add(f"PRODUCT_DEFINITION('design','',{form},{add(f'PRODUCT_DEFINITION_CONTEXT({chr(39)}part definition{chr(39)},{app},{chr(39)}design{chr(39)})')})")
        add(f"SHAPE_DEFINITION_REPRESENTATION({add(f'PRODUCT_DEFINITION_SHAPE({chr(39) * 2},{chr(39) * 2},{pd})')},{rep})")
        f.write("ENDSEC;\nEND-ISO-10303-21;\n")


def check(mesh):
    """Объём сетки и нет ли в ней щелей."""
    v, t = np.array(mesh[0], float), np.array(mesh[1], np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    n = len(v)
    there, back = np.sort(e[:, 0] * n + e[:, 1]), np.sort(e[:, 1] * n + e[:, 0])
    return float((a * np.cross(b, c)).sum() / 6), bool((there == back).all())


def stl(mesh, path):
    verts, tris = mesh
    with open(path, "wb") as f:
        f.write(f"{MADE_BY}, restored from G-code".encode().ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        for t in tris:
            a, b, c = (verts[i] for i in t)
            u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
            n = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]
            ln = math.sqrt(sum(x * x for x in n)) or 1.0
            f.write(struct.pack("<12fH", *(x / ln for x in n), *a, *b, *c, 0))


def threemf(mesh, path, name):
    verts, tris = mesh
    safe = name.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="ru" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
             f'<metadata name="Title">{safe}</metadata><metadata name="Application">{MADE_BY}</metadata>\n<resources><object id="1" name="{safe}" type="model"><mesh><vertices>\n'
             + "\n".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in verts) + "\n</vertices><triangles>\n"
             + "\n".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris) + '\n</triangles></mesh></object></resources>\n<build><item objectid="1"/></build>\n</model>\n')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" '
                   'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" '
                   'Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", model)
