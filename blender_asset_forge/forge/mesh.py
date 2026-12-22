"""The modeling API: build one low-poly mesh from parts, with colors stored per face corner.

Units are meters, Z is up and the model's front faces -Y (Blender's front view). Colors are
sRGB hex in recipes and are stored linear in a 'Col' corner attribute, so bmesh operations
(bevel, duplicate, ...) carry them along and glTF exports them as COLOR_0.
"""

import json
import math

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

from . import color as _color
from . import noise as _noise

DEFAULT_COLOR = '#b4b4b4'
MATERIAL_NAME = 'forge_vertex_color'


# ---------------------------------------------------------------- helpers

def _rot(rot):
    """None, an (x, y, z) Euler in degrees, or a mathutils Matrix -> 4x4 rotation matrix."""
    if rot is None:
        return Matrix.Identity(4)
    if isinstance(rot, Matrix):
        return rot.to_4x4()
    return Euler([math.radians(a) for a in rot], 'XYZ').to_matrix().to_4x4()


def _axis(axis):
    """Matrix turning local +Z to the given axis ('X', 'Y', 'Z', '-X', ... or a vector)."""
    if axis is None:
        return Matrix.Identity(4)
    if isinstance(axis, str):
        sign = -1.0 if axis.startswith('-') else 1.0
        v = {'X': (1, 0, 0), 'Y': (0, 1, 0), 'Z': (0, 0, 1)}[axis.lstrip('+-').upper()]
        axis = Vector(v) * sign
    target = Vector(axis).normalized()
    if (target - Vector((0, 0, -1))).length < 1e-9:
        return Matrix.Rotation(math.pi, 4, 'X')
    return Vector((0, 0, 1)).rotation_difference(target).to_matrix().to_4x4()


# Local (u, v, depth) -> world axes for extrude(); all right-handed.
_PLANES = {
    'XY': Matrix.Identity(4),
    'XZ': Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1))),
    'YZ': Matrix(((0, 0, 1, 0), (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 1))),
}


def _place(at, rot, axis):
    return Matrix.Translation(Vector(at)) @ _rot(rot) @ _axis(axis)


def _scale_matrix(s):
    if isinstance(s, (int, float)):
        s = (s, s, s)
    return Matrix.Diagonal(Vector((s[0], s[1], s[2], 1.0)))


def _smoothstep(a, b, x):
    if b == a:
        return 1.0 if x >= b else 0.0
    t = max(0.0, min(1.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def _signed_area(pts):
    return sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
               for i in range(len(pts))) / 2


# Surface kinds: (metallic, roughness). The color always comes from the 'Col' attribute.
KINDS = {
    'matte': (0.0, 0.9),       # stone, wood, cloth, skin, paint
    'shiny': (0.0, 0.3),       # lacquer, gems, glass-like, wet
    'metal': (1.0, 0.42),      # steel, iron, bronze, worn gold
    'polished': (1.0, 0.18),   # mirror steel, bright gold, chrome
    'glow': (0.0, 0.6),        # emissive: runes, lamps, crystals, magic (needs a glow color)
    'glass': (0.0, 0.04),      # see-through, tinted by the painted color: windows, bottles, lenses
}


def material(kind='matte', glow=None, strength=3.0):
    """The shared material of a surface kind, made once per file.

    Base color comes from the vertex colors in every kind, so one mesh keeps its painting. 'glow'
    also emits `glow` (hex) at `strength`: glTF has no per-vertex emission, so each glow color
    is its own material (exported as emissive, which games read as light).
    """
    if kind not in KINDS:
        raise ValueError(f"material kind must be one of {', '.join(KINDS)}, not {kind!r}")
    if kind == 'glow':
        if glow is None:
            raise ValueError("material('glow') needs a glow color, e.g. glow='#66ccff'")
        name = f'forge_glow_{_color.to_hex(_color.linear(glow))[1:]}_{strength:g}'
    else:
        name = MATERIAL_NAME if kind == 'matte' else f'forge_{kind}'
    m = bpy.data.materials.get(name)
    if m:
        return m
    metallic, roughness = KINDS[kind]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes = m.node_tree.nodes
    bsdf = next(n for n in nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Roughness'].default_value = roughness
    bsdf.inputs['Metallic'].default_value = metallic
    attr = nodes.new('ShaderNodeVertexColor')
    attr.layer_name = 'Col'
    m.node_tree.links.new(attr.outputs['Color'], bsdf.inputs['Base Color'])
    m.metallic, m.roughness = metallic, roughness          # viewport and Workbench
    m['forge_kind'] = kind
    if kind == 'glow':
        bsdf.inputs['Emission Color'].default_value = _color.linear(glow)
        bsdf.inputs['Emission Strength'].default_value = strength
    if kind == 'glass':
        glass(m)
    return m


def glass(m):
    """Make a material see-through (glTF KHR_materials_transmission), thin like a pane."""
    bsdf = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Transmission Weight'].default_value = 1.0
    bsdf.inputs['IOR'].default_value = 1.45
    for prop, value in (('use_raytrace_refraction', True), ('use_transparent_shadow', True),
                        ('use_screen_refraction', True), ('use_thickness_from_shadow', False)):
        if hasattr(m, prop):
            setattr(m, prop, value)
    if hasattr(m, 'thickness_mode'):
        m.thickness_mode = 'SLAB'
    for n in m.node_tree.nodes:    # a pane 2 mm thick: what is behind it is barely shifted
        if n.type == 'OUTPUT_MATERIAL' and 'Thickness' in n.inputs:
            n.inputs['Thickness'].default_value = 0.002


# ---------------------------------------------------------------- parts

def _surface_at(base, pts):
    """Front and back heights of an inflated part at 2D points of its own plane (0 outside it),
    and which points lie on it."""
    import numpy as np
    co, T = base['co'], base['tris']
    A, B, C = co[T[:, 0]], co[T[:, 1]], co[T[:, 2]]
    det = (B[:, 1] - C[:, 1]) * (A[:, 0] - C[:, 0]) + (C[:, 0] - B[:, 0]) * (A[:, 1] - C[:, 1])
    det = np.where(np.abs(det) < 1e-18, 1e-18, det)
    front, back = np.zeros(len(pts)), np.zeros(len(pts))
    on = np.zeros(len(pts), dtype=bool)
    for lo in range(0, len(pts), 256):
        p = pts[lo:lo + 256]
        dx, dy = p[:, None, 0] - C[None, :, 0], p[:, None, 1] - C[None, :, 1]
        l1 = ((B[:, 1] - C[:, 1])[None] * dx + (C[:, 0] - B[:, 0])[None] * dy) / det[None]
        l2 = ((C[:, 1] - A[:, 1])[None] * dx + (A[:, 0] - C[:, 0])[None] * dy) / det[None]
        l3 = 1 - l1 - l2
        worst = np.minimum(np.minimum(l1, l2), l3)
        k = worst.argmax(1)                     # the triangle the point is in (or nearest to it)
        r = np.arange(len(p))
        inside = worst[r, k] > -1e-6
        on[lo:lo + 256] = inside
        w1, w2, w3 = l1[r, k], l2[r, k], l3[r, k]
        t = T[k]
        for out, val in ((front, base['front']), (back, base['back'])):
            v = w1 * val[t[:, 0]] + w2 * val[t[:, 1]] + w3 * val[t[:, 2]]
            out[lo:lo + 256] = np.where(inside, v, 0.0)
    return front, back, on


def _fill_harmonic(values, known, tris, iterations=400):
    """Values at the unknown vertices of a triangle mesh, filled smoothly from the known ones
    (each unknown the mean of its neighbors). Used where a layer leaves the part under it: a hole
    in that part (between a skull's eyes, nose and teeth) or past its edge."""
    import numpy as np
    if known.all() or not known.any():
        return values
    n = len(values)
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e = np.concatenate([e, e[:, ::-1]])
    deg = np.bincount(e[:, 0], minlength=n).astype(float)
    deg[deg == 0] = 1
    v = np.where(known, values, values[known].mean())
    for _ in range(iterations):
        mean = np.bincount(e[:, 0], weights=v[e[:, 1]], minlength=n) / deg
        v = np.where(known, values, mean)
    return v


RAGGED_STEP = 1.6      # an outline stretch this much longer than the same stretch smoothed zig-zags


def _segment_distance(q, A, B):
    """Distance from each point q (k, 2) to the closest of the segments A[j] -> B[j]."""
    import numpy as np
    out = np.full(len(q), np.inf)
    e = B - A
    ee = np.maximum((e * e).sum(1), 1e-30)
    for lo in range(0, len(q), 2048):
        p = q[lo:lo + 2048, None, :]
        t = np.clip(((p - A) * e).sum(2) / ee, 0, 1)
        d = p - (A + t[..., None] * e)
        out[lo:lo + 2048] = np.sqrt((d * d).sum(2)).min(1)
    return out


def _inset_ring(pts, edge):
    """For each point of a counter-clockwise outline, its partner `edge` m inside: the closest
    point of the outline shrunk by `edge`. Where the outline is narrower than two bands (a barb, a
    notch, a hook's point) the partners gather at the base instead of crossing, so the faces between
    the outline and the ring never fold over each other."""
    import numpy as np
    P = np.asarray(pts, dtype=np.float64)
    A, B = P, np.roll(P, -1, 0)
    lo, hi = P.min(0), P.max(0)
    cell = max(edge / 3, float((hi - lo).max()) / 600)
    xs = np.arange(lo[0] + cell / 2, hi[0], cell)
    zs = np.arange(lo[1] + cell / 2, hi[1], cell)
    gx, gz = np.meshgrid(xs, zs)
    g = np.stack([gx.ravel(), gz.ravel()], 1)
    inside = np.zeros(len(g), dtype=bool)          # even-odd test
    for (ax, az), (bx, bz) in zip(A, B):
        cross = (az > g[:, 1]) != (bz > g[:, 1])
        xc = ax + (g[:, 1] - az) * (bx - ax) / ((bz - az) if bz != az else 1e-30)
        inside ^= cross & (g[:, 0] < xc)
    g = g[inside]
    deep = g[_segment_distance(g, A, B) >= edge] if len(g) else g
    out = []
    for i, b in enumerate(P):
        a, c = P[i - 1], P[(i + 1) % len(P)]
        d1, d2 = (b - a) / max(np.linalg.norm(b - a), 1e-12), (c - b) / max(np.linalg.norm(c - b), 1e-12)
        n1, n2 = np.array([-d1[1], d1[0]]), np.array([-d2[1], d2[0]])
        bis = n1 + n2
        bis = bis / np.linalg.norm(bis) if np.linalg.norm(bis) > 1e-6 else n1
        if not len(deep):                          # thinner than two bands everywhere
            out.append(Vector(b + bis * edge * 0.45))
            continue
        target = deep[np.argmin(((deep - b) ** 2).sum(1))]
        # walk from the outline toward that point until exactly `edge` from the outline
        lo_t, hi_t = 0.0, 1.0
        for _ in range(24):
            mid = (lo_t + hi_t) / 2
            if _segment_distance((b + (target - b) * mid)[None], A, B)[0] >= edge:
                hi_t = mid
            else:
                lo_t = mid
        out.append(Vector(b + (target - b) * hi_t))
    return out


def _ragged(poly):
    """How much of an outline zig-zags: the share of its edge that runs RAGGED_STEP times longer
    than the same stretch smoothed over 2 % of the outline's size (a trace that caught the backdrop's
    noise or the dark gaps between bones), and the box (x0, z0, x1, z1) of its longest such stretch."""
    import numpy as np
    p = np.array(poly + poly[:1], dtype=float)
    seg = np.hypot(*np.diff(p, axis=0).T)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    span = float(max(np.ptp(p[:, 0]), np.ptp(p[:, 1])))
    if s[-1] <= 0 or span <= 0:
        return 0.0, None
    n = 2000
    t = np.linspace(0, s[-1], n, endpoint=False)
    q = np.stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])], 1)
    k = max(1, int(round(span * 0.02 / (s[-1] / n))))
    if 2 * k + 1 >= n:
        return 0.0, None
    ker = np.ones(2 * k + 1) / (2 * k + 1)
    sm = np.stack([np.convolve(np.concatenate([q[-k:, i], q[:, i], q[:k, i]]), ker, 'valid') for i in range(2)], 1)

    def lengths(a):
        return np.hypot(*np.diff(np.vstack([a, a[:1]]), axis=0).T)

    w = 4 * k

    def window(a):
        c = np.concatenate([a[-w:], a, a[:w]])
        cs = np.cumsum(np.concatenate([[0.0], c]))
        return cs[2 * w + 1:] - cs[:-2 * w - 1]
    bad = window(lengths(q)) / np.maximum(window(lengths(sm)), 1e-12) > RAGGED_STEP
    share = float(bad.mean())
    if not bad.any():
        return 0.0, None
    if bad.all():
        run = np.arange(n)
    else:                                   # the longest stretch, going round
        start = int(np.argmin(bad))
        order = np.roll(np.arange(n), -start)
        runs, cur = [], []
        for i in order:
            if bad[i]:
                cur.append(i)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        run = np.array(max(runs, key=len))
    box = q[run]
    return share, [round(float(box[:, 0].min()), 4), round(float(box[:, 1].min()), 4),
                   round(float(box[:, 0].max()), 4), round(float(box[:, 1].max()), 4)]


CARVE_FLOOR = 0.3       # a hollow keeps this share of the swelling under it, so it never cuts through


def _carve(front, co, edge, dist, step, carve, size, band, image, px, to):
    """inflate(carve=): the front heights with the picture's dark hollows sunk in, nothing raised."""
    import numpy as np
    from . import reference
    mp = reference.mapping(px, to, 'inflate')
    if image is None and reference.SPEC:
        image = reference.SPEC.get('image')
    a = reference.pixels(reference.path(image, 'inflate'))
    lum = (0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]).astype(np.float32)
    (x0, y0, x1, y1), (u0, z0, u1, z1) = mp
    per_m = abs((x1 - x0) / (u1 - u0))
    # how much darker each pixel is than what lies around it, at the size of the hollows
    dark = np.maximum(reference._blur(lum, size * per_m * 0.75) - lum, 0) * a[..., 3]
    # a bowl, not a shaft: the walls slope over a fifth of the hollow (and never finer than the
    # mesh holds), or the outline of each hole stands as a stepped cliff
    dark = reference._blur(dark, max(step * 0.75, size * 0.2) * per_m)
    H, W = lum.shape
    pix = np.array([reference.to_pixel(u, v, mp) for u, v in co])
    ix = np.clip(np.round(pix[:, 0]).astype(int), 0, W - 1)
    iy = np.clip(np.round(pix[:, 1]).astype(int), 0, H - 1)
    d = dark[iy, ix]
    top = float(np.percentile(d[~edge], 95)) if (~edge).any() else 0.0
    if top < 0.03:          # no hollow darker than its surroundings: leave the surface as it is
        return front
    s = np.clip((d / top - 0.2) / 0.8, 0, 1)
    s = s * s * (3 - 2 * s)
    bw = band if band is not None else 2 * step
    fade = np.clip(dist / max(bw, 1e-9), 0, 1)
    fade = fade * fade * (3 - 2 * fade)
    return np.maximum(front - carve * s * fade, front * CARVE_FLOOR)


def lathe_profile(outline, steps=24, ends='closed'):
    """A front outline [(x, z), ...] (a trace of a helmet, pot, dome, bottle, column) as a profile
    [(radius, z), ...] for Mesh.lathe(), bottom to top: at each of `steps` heights the radius is
    half the outline's width there. ends='closed' adds poles (radius 0) at the bottom and top,
    'top' only at the top (an open helmet rim), 'open' none. Center the lathe on the outline:
    at=((min x + max x) / 2, y, 0) of its widest part, or 0 for a picture centered on the model."""
    pts = [tuple(map(float, p)) for p in outline]
    if len(pts) < 3:
        raise ValueError('lathe_profile: the outline needs at least 3 points')
    if ends not in ('closed', 'top', 'open'):
        raise ValueError("lathe_profile: ends must be 'closed', 'top' or 'open'")
    zs = [p[1] for p in pts]
    z0, z1 = min(zs), max(zs)
    prof = []
    for i in range(int(steps)):
        z = z0 + (z1 - z0) * (i + 0.5) / steps
        xs = []
        for (ax, az), (bx, bz) in zip(pts, pts[1:] + pts[:1]):
            if (az > z) != (bz > z):
                xs.append(ax + (z - az) * (bx - ax) / (bz - az))
        if xs:
            prof.append(((max(xs) - min(xs)) / 2, z))
    if not prof:
        raise ValueError('lathe_profile: the outline has no height')
    if ends == 'closed':
        prof.insert(0, (0.0, z0))
    else:
        prof.insert(0, (prof[0][0], z0))
    prof.append((0.0, z1) if ends in ('closed', 'top') else (prof[-1][0], z1))
    return prof


class Part:
    """A group of vertices in a Mesh (one primitive, or a copy). Methods return self to chain."""

    def __init__(self, mesh, verts):
        self.mesh = mesh
        self.verts = list(verts)

    # -- selection
    def _live(self):
        self.verts = [v for v in self.verts if v.is_valid]
        return self.verts

    @property
    def faces(self):
        """Faces of this part, in index order (deterministic)."""
        self.mesh.bm.faces.index_update()
        fs = {f for v in self._live() for f in v.link_faces}
        return sorted(fs, key=lambda f: f.index)

    @property
    def edges(self):
        self.mesh.bm.edges.index_update()
        es = {e for v in self._live() for e in v.link_edges}
        return sorted(es, key=lambda e: e.index)

    def bounds(self):
        """(min Vector, max Vector) of the part."""
        vs = self._live()
        lo = Vector((min(v.co.x for v in vs), min(v.co.y for v in vs), min(v.co.z for v in vs)))
        hi = Vector((max(v.co.x for v in vs), max(v.co.y for v in vs), max(v.co.z for v in vs)))
        return lo, hi

    @property
    def center(self):
        lo, hi = self.bounds()
        return (lo + hi) / 2

    # -- transforms
    def transform(self, matrix):
        bmesh.ops.transform(self.mesh.bm, matrix=matrix, verts=self._live())
        return self

    def move(self, x=0.0, y=0.0, z=0.0):
        return self.transform(Matrix.Translation((x, y, z)))

    def rotate(self, rot, pivot=None):
        """Rotate by an (x, y, z) Euler in degrees around pivot (default: the part's center)."""
        p = Vector(pivot) if pivot is not None else self.center
        return self.transform(Matrix.Translation(p) @ _rot(rot) @ Matrix.Translation(-p))

    def scale(self, s, pivot=None):
        """Scale by a number or (x, y, z) around pivot (default: the part's center)."""
        p = Vector(pivot) if pivot is not None else self.center
        return self.transform(Matrix.Translation(p) @ _scale_matrix(s) @ Matrix.Translation(-p))

    def deform(self, fn):
        """fn(Vector) -> Vector (or tuple) for each vertex: tapers, bends, twists, anything."""
        for v in self._live():
            v.co = Vector(fn(v.co.copy()))
        return self

    def jitter(self, amount, rng):
        """Move each vertex by a random offset up to `amount` m: the hand-made look."""
        for v in self._live():
            v.co += Vector((rng.uniform(-amount, amount), rng.uniform(-amount, amount),
                            rng.uniform(-amount, amount)))
        return self

    def displace(self, amount, size=0.5, seed=0):
        """Push vertices along their normal by smooth noise (features about `size` m). For rocks."""
        self.mesh.bm.normal_update()
        moves = []
        for v in self._live():
            n = _noise.fbm(v.co.x / size, v.co.y / size, v.co.z / size, seed)
            moves.append((v, v.normal * ((n - 0.5) * 2 * amount)))
        for v, d in moves:
            v.co += d
        return self

    def bevel(self, width, segments=1, angle=30.0):
        """Chamfer the part's edges sharper than `angle` degrees. New faces keep the colors."""
        es = [e for e in self.edges if e.is_manifold and e.calc_face_angle(0.0) > math.radians(angle)]
        if not es:
            return self
        res = bmesh.ops.bevel(self.mesh.bm, geom=es, offset=width, offset_type='OFFSET',
                              segments=segments, profile=0.5, affect='EDGES', clamp_overlap=True)
        known = set(self._live())
        self.verts = self.verts + [v for v in res['verts'] if v not in known]
        return self

    def cut(self, at, normal=(0, 0, 1)):
        """Slice the part with a plane through `at` facing `normal`, adding an edge loop there.

        Shape and colors stay; it gives a straight border for paint_where(..., per='face'):
        a hem, a cuff, a stripe, a waterline.
        """
        bm = self.mesh.bm
        live = self._live()
        res = bmesh.ops.bisect_plane(bm, geom=live + self.edges + self.faces, dist=1e-6,
                                     plane_co=Vector(at), plane_no=Vector(normal))
        known = set(live)
        self.verts = live + [g for g in res['geom'] if isinstance(g, bmesh.types.BMVert) and g not in known]
        return self

    # -- copies
    def copy(self):
        """A duplicate of this part (geometry and colors) as a new Part."""
        bm = self.mesh.bm
        geom = self._live() + self.edges + self.faces
        res = bmesh.ops.duplicate(bm, geom=geom)
        return Part(self.mesh, [g for g in res['geom'] if isinstance(g, bmesh.types.BMVert)])

    def mirror(self, axis='X', about=0.0):
        """A mirrored copy across the plane axis=about (e.g. the left side of a symmetric model)."""
        i = 'XYZ'.index(axis.upper())
        c = self.copy()
        s = [1.0, 1.0, 1.0]
        s[i] = -1.0
        off = [0.0, 0.0, 0.0]
        off[i] = about
        c.transform(Matrix.Translation(off) @ _scale_matrix(s) @ Matrix.Translation([-o for o in off]))
        bmesh.ops.reverse_faces(self.mesh.bm, faces=c.faces)
        return c

    # -- color
    def paint(self, color):
        """Paint every face of the part one flat color."""
        lin = _color.linear(color)
        layer = self.mesh.layer
        for f in self.faces:
            for loop in f.loops:
                loop[layer] = lin
        return self

    def material(self, kind, glow=None, strength=3.0):
        """Give the part's faces a surface kind: 'matte' (default), 'shiny', 'metal', 'polished'
        or 'glow' (with glow='#hex' and strength). Colors stay as painted."""
        i = self.mesh._material_slot(kind, glow, strength)
        for f in self.faces:
            f.material_index = i
        return self

    def wear(self, scratches=0.0, brushed=0.0, rust=0.0, dirt=0.0, edges=0.0, grain=0.0):
        """Wear on the part's faces, each 0..1, baked into textures when the model is exported:
        scratches (thin crossing lines), brushed (fine streaks along the model's long side, for
        metal), rust (orange-brown patches that stop being metal), dirt (dark grime in cavities
        and patches), edges (corners rubbed bright), grain (wood grain along this part's own
        long side: each plank gets its own direction). The painted colors stay underneath."""
        amounts = {'scratches': scratches, 'brushed': brushed, 'rust': rust, 'dirt': dirt, 'edges': edges,
                   'grain': grain}
        for k, v in amounts.items():
            if not 0.0 <= float(v) <= 1.0:
                raise ValueError(f'wear {k} must be between 0 and 1, not {v!r}')
        layers = self.mesh.bm.faces.layers.float
        for k, v in amounts.items():          # make the layers first: a new layer invalidates face references
            if v and layers.get('fx_' + k) is None:
                layers.new('fx_' + k)
        faces = self.faces
        if grain and layers.get('fx_grainaxis') is None:
            layers.new('fx_grainaxis')
            faces = self.faces
        for k, v in amounts.items():
            layer = layers.get('fx_' + k)
            if layer is not None:
                for f in faces:
                    f[layer] = float(v)
        if grain:    # the grain runs along the part's longest side (0 = X, 1 = Y, 2 = Z)
            lo, hi = self.bounds()
            size = hi - lo
            axis = float(max(range(3), key=lambda i: size[i]))
            layer = layers.get('fx_grainaxis')
            for f in faces:
                f[layer] = axis
        return self

    def project(self, px=None, to=None, image=None, sides='front', facing=0.3, relief=0.0, depth=None,
                angle=0.0, fit=False):
        """Project a picture onto the part's faces that look toward the front (-Y), like a slide
        projector, and bake it into the color texture: emblems, engravings, filigree, faces, text, a
        painted pattern. px=((x0, y0), (x1, y1)) are two pixels of the picture (y down) and
        to=((u0, z0), (u1, z1)) the model points (X, Z in m, as built) they land on; both default to
        META['reference']. image: a file path, relative to the recipe; default META's image, else
        the reference.* next to it. sides='both' also projects
        onto faces looking back (+Y), seen mirrored. sides='wrap' wraps the picture all the way round
        the part's vertical axis (helmets, vases, armor, columns: decoration that goes round): the
        front stays close to the picture, the sides are not smeared and the back continues it
        mirrored; facing is then not used. Faces turned away by more than `facing` (0..1)
        fade to their painted color.

        depth (m) gives the picture's carving and embossing real depth in the baked normal map: its
        fine light-dark detail becomes height (lighter rises, darker sinks, broad shading ignored),
        up to `depth` m deep, so grooves and raised edges catch the light from every side. About
        0.001-0.004 for engraving, runes and filigree on a weapon. relief is the older knob: relief=1
        is depth=0.0015.

        angle (degrees, counterclockwise on screen) is how far this part is turned in the picture
        (forge analyze notes it per band): the picture is turned back by it around the part's own
        middle, so a pattern drawn slightly crooked lands square on a part built square.

        fit=True presses the part's own face in the picture straight onto the part, however it is
        drawn there: turned, skewed by perspective, or a little off the mapping. Around where the
        part lies in the picture, the picture's outline gives its four sides; that four-cornered
        piece of picture is stretched onto the part's front. For flat-faced parts that show their
        own outline (a hammer block, a plaque, a shield, a book): not for a part that is round, or
        whose outline in the picture is hidden by neighbors on all sides. A side where a neighbor
        joins keeps the mapping's own edge.
        Wear on the same faces lies on top."""
        from . import reference
        (x0, y0, x1, y1), (u0, z0, u1, z1) = reference.mapping(px, to, 'project')
        if image is None and reference.SPEC:
            image = reference.SPEC.get('image')
        if sides not in ('front', 'both', 'wrap'):
            raise ValueError("project: sides must be 'front', 'both' or 'wrap'")
        if depth is None:
            depth = 0.0015 * float(relief)
        if depth < 0:
            raise ValueError('project: depth must not be negative')
        spec = {'image': image, 'px': [x0, y0, x1, y1], 'to': [u0, z0, u1, z1], 'sides': sides,
                'facing': float(facing), 'depth': float(depth), 'angle': float(angle)}
        if angle:   # turned around the part's own middle, where it lies in the picture
            lo, hi = self.bounds()
            cu, cz = (lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2
            spec['pivot'] = [round(x0 + (cu - u0) * (x1 - x0) / (u1 - u0), 3),
                             round(y0 + (cz - z0) * (y1 - y0) / (z1 - z0), 3)]
        if fit:
            if sides == 'wrap':
                raise ValueError("project: fit=True is for flat faces, not sides='wrap'")
            lo, hi = self.bounds()
            px_of = lambda u, z: (x0 + (u - u0) * (x1 - x0) / (u1 - u0), y0 + (z - z0) * (y1 - y0) / (z1 - z0))  # noqa: E731
            (ax, ay), (bx, by) = px_of(lo[0], hi[2]), px_of(hi[0], lo[2])     # top left, bottom right
            rect = (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
            pic = reference.pixels(reference.path(image, 'project'))
            mask = (pic[..., 3] > 0.5) if reference.background(pic) is None else reference.object_mask(pic)
            quad = reference.fit_face(mask, rect)
            if quad is None:
                print(f'project(fit=True): no outline of this part found in the picture around px '
                      f'{tuple(round(v) for v in rect)}; projected without fitting')
            else:
                r0x, r0y, r1x, r1y = rect
                spec['warp'] = [round(v, 9) for v in reference.homography(
                    [(r0x, r0y), (r1x, r0y), (r1x, r1y), (r0x, r1y)], quad)]
        if sides == 'wrap':     # wrapped around the model's vertical axis, its plan an ellipse
            lo, hi = self.mesh.all.bounds()
            w, d = max(hi[0] - lo[0], 1e-6), max(hi[1] - lo[1], 1e-6)
            spec['axis'] = [round((lo[0] + hi[0]) / 2, 5), round((lo[1] + hi[1]) / 2, 5), round(d / w, 5)]
        if spec not in self.mesh._projections:
            self.mesh._projections.append(spec)
        index = self.mesh._projections.index(spec) + 1
        layers = self.mesh.bm.faces.layers.int
        layer = layers.get('fx_proj') or layers.new('fx_proj')   # before taking faces: it invalidates them
        for f in self.faces:
            f[layer] = index
        return self

    def paint_where(self, color, test, per='corner'):
        """Paint where test(Vector) -> bool: collars, cuffs, belts, soles, hair lines.

        per='corner' tests each face corner, so a border across a face blends over that face
        (smooth on organic shapes); per='face' tests face centers for crisp, blocky borders.
        """
        lin = _color.linear(color)
        layer = self.mesh.layer
        for f in self.faces:
            if per == 'face':
                if test(f.calc_center_median()):
                    for loop in f.loops:
                        loop[layer] = lin
            else:
                for loop in f.loops:
                    if test(loop.vert.co):
                        loop[layer] = lin
        return self

    def gradient(self, start, end, axis='Z'):
        """Paint a gradient from `start` (low end of the axis) to `end` (high end)."""
        i = 'XYZ'.index(axis.upper())
        lo, hi = self.bounds()
        a, b = _color.linear(start), _color.linear(end)
        layer = self.mesh.layer
        span = (hi[i] - lo[i]) or 1.0
        for f in self.faces:
            for loop in f.loops:
                loop[layer] = _color.mix_linear(a, b, (loop.vert.co[i] - lo[i]) / span)
        return self


# ---------------------------------------------------------------- mesh

class Mesh:
    """Builds one object. Every primitive returns a Part; call done() to get the Blender object."""

    def __init__(self, name='model'):
        self.name = name
        self.bm = bmesh.new()
        self.layer = self.bm.loops.layers.float_color.new('Col')
        self._materials = [('matte', None, 3.0)]   # slot 0: every face starts matte
        self._projections = []                    # Part.project() pictures, baked after the build
        self._inflated = []                       # inflate() parts, for the 'flat' check
        self._outlines = []                       # front outlines of extrude/blade/inflate, for 'ragged' and 'overlap'

    def _material_slot(self, kind, glow, strength):
        key = (kind, glow if kind == 'glow' else None, float(strength) if kind == 'glow' else 3.0)
        material(*key)                      # validates the kind now, not at done()
        if key not in self._materials:
            self._materials.append(key)
        return self._materials.index(key)

    def _part(self, verts, color):
        p = Part(self, verts)
        p.paint(color)
        return p

    def _outline(self, kind, shape, pts, m, verts):
        """Remember a part's outline as seen from the front (X, Z as built), for the 'ragged' and
        'overlap' checks. Outlines laid on another plane, or turned away from the front, are skipped."""
        if abs(m.col[2].xyz.normalized().y) < 0.99 or len(pts) < 3:
            return
        poly = [((m @ Vector((u, v, 0))).x, (m @ Vector((u, v, 0))).z) for u, v in pts]
        ys = [v.co.y for v in verts]
        share, box = _ragged(poly)
        cut = []          # edges the trace's region box cut straight, as built
        region, tol = getattr(shape, 'region', None), getattr(shape, 'pixel', 0.0) * 1.5
        if region:
            u0, v0, u1, v1 = region
            for i in range(len(pts)):
                (ua, va), (ub, vb) = pts[i], pts[(i + 1) % len(pts)]
                if any(abs(ua - e) <= tol and abs(ub - e) <= tol for e in (u0, u1)) or \
                        any(abs(va - e) <= tol and abs(vb - e) <= tol for e in (v0, v1)):
                    cut.append([[round(c, 5) for c in poly[i]], [round(c, 5) for c in poly[(i + 1) % len(pts)]]])
        self._outlines.append({'kind': kind, 'traced': bool(getattr(shape, 'traced', False)),
                               'poly': [[round(x, 5), round(z, 5)] for x, z in poly],
                               'y': [round(min(ys), 5), round(max(ys), 5)], 'cut': cut,
                               'pixel': getattr(shape, 'pixel', 0.0),
                               'ragged': round(share, 3), 'ragged_box': box})

    @property
    def all(self):
        """The whole mesh as one Part."""
        return Part(self, list(self.bm.verts))

    # -- primitives
    def box(self, size, at=(0, 0, 0), rot=None, color=DEFAULT_COLOR, bevel=0.0, segments=1,
            anchor='center'):
        """Box of size (x, y, z). anchor='base' puts `at` at the bottom center."""
        res = bmesh.ops.create_cube(self.bm, size=1.0)
        sx, sy, sz = size
        m = _place(at, rot, None) @ Matrix.Translation((0, 0, sz / 2 if anchor == 'base' else 0))
        bmesh.ops.transform(self.bm, matrix=m @ _scale_matrix((sx, sy, sz)), verts=res['verts'])
        p = Part(self, res['verts'])
        if bevel > 0:
            p.bevel(bevel, segments, angle=1.0)
        return p.paint(color)

    def cylinder(self, radius, height, at=(0, 0, 0), axis='Z', rot=None, segments=12,
                 radius_top=None, caps=True, color=DEFAULT_COLOR, anchor='center'):
        """Cylinder (or cone with radius_top) along `axis`. anchor='base': `at` is the bottom center."""
        r2 = radius if radius_top is None else radius_top
        res = bmesh.ops.create_cone(self.bm, cap_ends=caps, cap_tris=False, segments=segments,
                                    radius1=radius, radius2=r2, depth=height)
        off = Matrix.Translation((0, 0, height / 2 if anchor == 'base' else 0))
        bmesh.ops.transform(self.bm, matrix=_place(at, rot, axis) @ off, verts=res['verts'])
        return self._part(res['verts'], color)

    def cone(self, radius, height, at=(0, 0, 0), axis='Z', rot=None, segments=12,
             color=DEFAULT_COLOR, anchor='base'):
        """Pointed cone. Unlike cylinder, anchor defaults to 'base'."""
        return self.cylinder(radius, height, at, axis, rot, segments, 0.0, True, color, anchor)

    def sphere(self, radius, at=(0, 0, 0), rot=None, scale=None, subdiv=2, segments=None, rings=None,
               color=DEFAULT_COLOR):
        """Ico sphere (subdiv 1 = 20 faces, 2 = 80, 3 = 320), or a UV sphere with segments/rings."""
        if segments or rings:
            res = bmesh.ops.create_uvsphere(self.bm, u_segments=segments or 8, v_segments=rings or 6,
                                            radius=1.0)
        else:
            res = {'verts': self._ico(subdiv)}
        s = Vector(scale if scale is not None else (1, 1, 1)) * radius
        bmesh.ops.transform(self.bm, matrix=_place(at, rot, None) @ _scale_matrix(s), verts=res['verts'])
        return self._part(res['verts'], color)

    def _ico(self, subdiv):
        """Unit ico sphere added to the mesh. Built in a scratch bmesh: in Blender 5.x
        create_icosphere (subdivisions >= 2) frees every vertex reference to the bmesh it runs in,
        which would leave earlier parts empty."""
        tmp = bmesh.new()
        try:
            bmesh.ops.create_icosphere(tmp, subdivisions=subdiv, radius=1.0)
            new = {v: self.bm.verts.new(v.co) for v in tmp.verts}
            for f in tmp.faces:
                self.bm.faces.new([new[v] for v in f.verts])
            return list(new.values())
        finally:
            tmp.free()

    def torus(self, radius, thickness, at=(0, 0, 0), axis='Z', rot=None, segments=12, sides=6,
              color=DEFAULT_COLOR):
        """Ring of major radius `radius` and tube radius `thickness`, around `axis`."""
        m = _place(at, rot, axis)
        rings = []
        for i in range(segments):
            a = i / segments * 2 * math.pi
            ring = []
            for j in range(sides):
                b = j / sides * 2 * math.pi
                rr = radius + thickness * math.cos(b)
                ring.append(self.bm.verts.new(m @ Vector((rr * math.cos(a), rr * math.sin(a),
                                                          thickness * math.sin(b)))))
            rings.append(ring)
        for i in range(segments):
            a, b = rings[i], rings[(i + 1) % segments]
            for j in range(sides):
                k = (j + 1) % sides
                self.bm.faces.new((a[j], b[j], b[k], a[k]))
        return self._part([v for r in rings for v in r], color)

    def lathe(self, profile, segments=12, at=(0, 0, 0), axis='Z', rot=None, color=DEFAULT_COLOR,
              colors=None, caps=True, angle=360.0):
        """Spin a profile of (radius, height) points around `axis` (bottom to top).

        A point with radius 0 becomes a pole. `colors` gives one color per band (len(profile)-1)
        for stripes such as barrel hoops. `caps` closes open ends. `angle` < 360 makes a slice.
        """
        m = _place(at, rot, axis)
        full = angle >= 360.0
        n = segments if full else segments + 1
        rings = []
        for r, z in profile:
            if r <= 1e-9:
                rings.append([self.bm.verts.new(m @ Vector((0, 0, z)))])
            else:
                ring = []
                for i in range(n):
                    a = math.radians(angle) * i / segments
                    ring.append(self.bm.verts.new(m @ Vector((r * math.cos(a), r * math.sin(a), z))))
                rings.append(ring)
        band_faces = []
        for k in range(len(rings) - 1):
            a, b = rings[k], rings[k + 1]
            fs = []
            if len(a) > 1 or len(b) > 1:
                for i in range(segments):
                    j = (i + 1) % n
                    if len(a) == 1:
                        quad = (a[0], b[j], b[i])
                    elif len(b) == 1:
                        quad = (a[i], a[j], b[0])
                    else:
                        quad = (a[i], a[j], b[j], b[i])
                    fs.append(self.bm.faces.new(quad))
            band_faces.append(fs)
        if caps and full:
            if len(rings[0]) > 1:
                band_faces[0].append(self.bm.faces.new(list(reversed(rings[0]))))
            if len(rings[-1]) > 1:
                band_faces[-1].append(self.bm.faces.new(rings[-1]))
        part = Part(self, [v for r in rings for v in r])
        if colors is None:
            return part.paint(color)
        if len(colors) != len(band_faces):
            raise ValueError(f'lathe: {len(colors)} colors for {len(band_faces)} bands')
        for fs, c in zip(band_faces, colors):
            lin = _color.linear(c)
            for f in fs:
                for loop in f.loops:
                    loop[self.layer] = lin
        return part

    def extrude(self, shape, depth, at=(0, 0, 0), plane='XY', rot=None, color=DEFAULT_COLOR,
                anchor='center', top_scale=1.0):
        """Prism from a 2D polygon [(u, v), ...] (concave is fine) drawn on `plane`, `depth` thick.

        plane 'XY': u=X, v=Y, thickness along Z. 'XZ': u=X, v=Z, thickness along Y (front
        outlines: signs, blades, fences). 'YZ': u=Y, v=Z, thickness along X (side outlines).
        anchor='base' starts the prism at `at`; 'center' centers it. top_scale < 1 shrinks the
        far face toward the centroid (bevelled plates, pyramids).
        """
        src = shape
        pts = [tuple(p) for p in shape]
        if _signed_area(pts) < 0:
            pts.reverse()
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        z0 = 0.0 if anchor == 'base' else -depth / 2
        m = _place(at, rot, None) @ _PLANES[plane.upper()]
        bot = [self.bm.verts.new(m @ Vector((x, y, z0))) for x, y in pts]
        top = [self.bm.verts.new(m @ Vector((cx + (x - cx) * top_scale, cy + (y - cy) * top_scale,
                                               z0 + depth))) for x, y in pts]
        k = len(pts)
        for i in range(k):
            j = (i + 1) % k
            self.bm.faces.new((bot[i], bot[j], top[j], top[i]))
        self.bm.faces.new(list(reversed(bot)))
        self.bm.faces.new(top)
        self._outline('extrude', src, pts, m, bot + top)
        return self._part(bot + top, color)

    def blade(self, outline, thickness=0.012, edge=0.012, spine=None, spine_thickness=None,
              at=(0, 0, 0), rot=None, color='#aeb4ba', edge_color=None):
        """A sharpened plate from a 2D outline [(u, v), ...] in the XZ plane (u = X, v = Z, the
        flat side faces -Y): sword and axe blades, spearheads, knives, sickles, crescents.

        The outline edge is sharp (zero thickness); `edge` m in from it the faces reach the full
        `thickness`, so the bevel band catches light like a honed edge. `spine` marks a blunt
        back: outline indices, or a test (u, v) -> bool; those points keep `spine_thickness`
        (default: thickness). `thickness` may be a function (u, v) -> m to thin the tip.
        The band is painted `edge_color` (default: a lighter `color`). Returns the Part; give it
        .material('metal') or 'polished' so it shines.
        """
        pts = [tuple(map(float, p)) for p in outline]
        if len(pts) < 3:
            raise ValueError('blade outline needs at least 3 points')
        flip = _signed_area(pts) < 0
        if flip:
            pts.reverse()
        n = len(pts)
        if spine is None:
            back = set()
        elif callable(spine):
            back = {i for i, p in enumerate(pts) if spine(*p)}
        else:
            back = {(n - 1 - i) if flip else i for i in spine}
        thick = thickness if callable(thickness) else (lambda u, v: thickness)
        m = _place(at, rot, None) @ _PLANES['XZ']
        ring = _inset_ring(pts, edge)
        new = self.bm.verts.new
        ring_f, ring_b, out_f, out_b = [], [], [], []
        for i, (u, v) in enumerate(pts):
            q = ring[i]
            t = thick(q.x, q.y)
            ring_f.append(new(m @ Vector((q.x, q.y, t / 2))))
            ring_b.append(new(m @ Vector((q.x, q.y, -t / 2))))
            if i in back:
                st = spine_thickness if spine_thickness is not None else t
                out_f.append(new(m @ Vector((u, v, st / 2))))
                out_b.append(new(m @ Vector((u, v, -st / 2))))
            else:
                e = new(m @ Vector((u, v, 0.0)))
                out_f.append(e)
                out_b.append(e)
        face = self.bm.faces.new
        # the middle, front and back, as constrained Delaunay triangles: an n-gon falls into long
        # slivers that crease a tapered blade, and where the ring has small bumps (at barbs) some
        # of them turn inside out
        from mathutils.geometry import delaunay_2d_cdt
        out = delaunay_2d_cdt([Vector(p) for p in ring], [(i, (i + 1) % n) for i in range(n)],
                              [list(range(n))], 1, 1e-9)
        mid_f, mid_b = [], []
        for k, (co, ids) in enumerate(zip(out[0], out[3])):
            own = [i for i in ids if i < n]
            if own:
                mid_f.append(ring_f[own[0]])
                mid_b.append(ring_b[own[0]])
            else:                    # where the ring crosses itself: a new point between
                t = thick(co.x, co.y)
                mid_f.append(new(m @ Vector((co.x, co.y, t / 2))))
                mid_b.append(new(m @ Vector((co.x, co.y, -t / 2))))
        for tri in out[2]:
            a, b, c = (out[0][i] for i in tri)
            if (b - a).cross(c - a) < 0:
                tri = tri[::-1]
            if len({mid_f[i] for i in tri}) == 3:
                face([mid_f[i] for i in tri])
                face([mid_b[i] for i in reversed(tri)])
        band = []
        for i in range(n):
            j = (i + 1) % n
            band.append(face((out_f[i], out_f[j], ring_f[j], ring_f[i])))
            band.append(face((out_b[j], out_b[i], ring_b[i], ring_b[j])))
            if i in back and j in back:
                band.append(face((out_f[j], out_f[i], out_b[i], out_b[j])))
            elif i in back:
                band.append(face((out_f[i], out_b[i], out_f[j])))
            elif j in back:
                band.append(face((out_f[j], out_b[i], out_b[j])))
        verts = list(dict.fromkeys(ring_f + ring_b + out_f + out_b + mid_f + mid_b))
        self._outline('blade', outline, pts, m, verts)
        part = self._part(verts, color)
        lin = _color.linear(edge_color or _color.shade(color, 1.25))
        for f in band:
            for loop in f.loops:
                loop[self.layer] = lin
        return part

    def inflate(self, outline, depth, back=None, at=(0, 0, 0), plane='XZ', rot=None, color=DEFAULT_COLOR,
                profile='round', step=None, rim=0.0, detail=0.0, detail_size=0.01, band=None,
                image=None, px=None, to=None, over=None, carve=0.0, carve_size=None):
        """A solid that swells out of a 2D outline [(u, v), ...] like a pillow: thickest far from
        the edge, closing smoothly at it. Unlike extrude() it is not a cookie cut from a plate:
        heads, skulls, helmets, shells, cushions, leaves, bellies, padded leather, sculpted
        ornaments. The outline may be concave (f.trace() outlines work as they are).

        plane/at/rot as in extrude(); on 'XZ' the front swells toward -Y by `depth` m and the back
        toward +Y by `back` m (default: depth). profile: 'round' (quarter circle: steep at the edge,
        full in the middle), 'dome' (gentle all the way), 'flat' (a plateau with rounded edges).
        step: mesh spacing in m (default: the outline's longer side / 24, finer with detail); triangles grow with
        (size / step)^2, about 4 per step^2 of area. rim > 0 keeps a straight wall that thick
        at the edge.

        detail > 0 (m) presses the reference picture's fine relief into the front as real
        geometry: lighter than its surroundings rises, darker sinks, up to `detail` m. Only
        detail smaller than detail_size (m) counts, so a dark area is not dug out as a hole; it
        fades out within `band` m of the edge (default detail_size, at least 2 steps), so the outline stays where it
        is. Without a step it picks one fine enough (detail_size / 2.5), so budget the triangles. image/px/to as in Part.project(); default
        META['reference'].

        carve > 0 (m) sinks the picture's dark hollows into the front as real cavities, up to
        `carve` m deep: eye sockets, nose and mouth of a skull or a face, the slots of a visor.
        Nothing rises, so the bone between the holes stays on the surface instead of standing out
        as ridges (detail= raises what is lighter). carve_size (m) is about the widest hollow
        (default: the outline's longer side / 4); without a step it picks carve_size / 10, so the
        bowls come out smooth: budget the triangles.
        """
        import numpy as np
        from mathutils.geometry import delaunay_2d_cdt
        if profile not in ('round', 'dome', 'flat'):
            raise ValueError("inflate: profile must be 'round', 'dome' or 'flat'")
        pts = [tuple(map(float, p)) for p in outline]
        if len(pts) < 3:
            raise ValueError('inflate outline needs at least 3 points')
        if _signed_area(pts) < 0:
            pts.reverse()
        depth = float(depth)
        back = depth if back is None else float(back)
        if depth < 0 or back < 0 or rim < 0 or detail < 0 or carve < 0:
            raise ValueError('inflate: depth, back, rim, detail and carve must not be negative')
        us, vs = [p[0] for p in pts], [p[1] for p in pts]
        span = (max(us) - min(us), max(vs) - min(vs))
        if not step:     # relief needs points closer than its own features, or it folds
            step = min(max(span) / 24, detail_size / 2.5) if detail > 0 else max(span) / 24
            if carve > 0:     # a hollow needs a few points across to have a floor and walls
                step = min(step, (carve_size or max(span) / 4) / 10)
        step = float(step)
        if step <= 0:
            raise ValueError('inflate: step must be positive')
        # the outline, cut so no edge is longer than a step
        ring = []
        for i, a in enumerate(pts):
            b = pts[(i + 1) % len(pts)]
            k = max(1, int(math.ceil(math.dist(a, b) / step)))
            ring += [(a[0] + (b[0] - a[0]) * j / k, a[1] + (b[1] - a[1]) * j / k) for j in range(k)]
        nb = len(ring)
        seg_a = np.array(ring)
        seg_b = np.roll(seg_a, -1, axis=0)

        def edge_distance(q):          # distance of points q (n, 2) to the outline
            d = seg_b - seg_a
            ll = np.maximum((d * d).sum(1), 1e-18)
            t = np.clip(((q[:, None, :] - seg_a[None]) * d[None]).sum(2) / ll[None], 0, 1)
            c = seg_a[None] + t[..., None] * d[None]
            return np.sqrt(((q[:, None, :] - c) ** 2).sum(2)).min(1)

        def inside(q):                 # even-odd test of points q (n, 2) against the outline
            x, y = q[:, 0:1], q[:, 1:2]
            ax, ay, bx, by = seg_a[None, :, 0], seg_a[None, :, 1], seg_b[None, :, 0], seg_b[None, :, 1]
            cross = (ay > y) != (by > y)
            xs = ax + (y - ay) * (bx - ax) / np.where(by == ay, 1e-18, by - ay)
            return ((cross & (x < xs)).sum(1) % 2) == 1

        # a staggered (triangle-friendly) grid inside, kept half a step off the edge
        gu = np.arange(min(us) + step / 2, max(us), step)
        rows = []
        for r, v in enumerate(np.arange(min(vs) + step / 2, max(vs), step * 0.866)):
            rows.append(np.stack([gu + (step / 2 if r % 2 else 0), np.full(len(gu), v)], 1))
        grid = np.concatenate(rows) if rows else np.zeros((0, 2))
        # a ring of points a little inside the outline, so the steep first slope is even all round
        nrm = np.zeros_like(seg_a)
        d1 = seg_a - np.roll(seg_a, 1, axis=0)
        d2 = seg_b - seg_a
        for d in (d1, d2):
            ln = np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
            nrm += np.stack([-d[:, 1], d[:, 0]], 1) / ln       # left of the way round: inside
        nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
        inner = seg_a + nrm * step * 0.6
        if len(inner):
            inner = inner[inside(inner)]
            inner = inner[edge_distance(inner) > step * 0.45]
            keep = []
            for q in inner:                                    # thin it where corners bunch it up
                if all((q[0] - k[0]) ** 2 + (q[1] - k[1]) ** 2 > (step * 0.6) ** 2 for k in keep[-8:]):
                    keep.append(q)
            inner = np.array(keep).reshape(-1, 2)
        if len(grid):
            grid = grid[inside(grid)]
            grid = grid[edge_distance(grid) > step * 1.1]
        grid = np.concatenate([inner, grid]) if len(inner) else grid
        extra = [Vector(p) for p in grid]
        for _ in range(4):
            # a triangle with all three corners on the outline would have no thickness: give it a middle
            out = delaunay_2d_cdt([Vector(p) for p in ring] + extra, [(i, (i + 1) % nb) for i in range(nb)],
                                  [list(range(nb))], 1, 1e-9)
            edge = np.array([any(o < nb for o in ids) for ids in out[3]])
            flat = [t for t in out[2] if len(t) == 3 and all(edge[i] for i in t)]
            if not flat:
                break
            extra += [(out[0][a] + out[0][b] + out[0][c]) / 3 for a, b, c in flat]
        else:
            raise ValueError('inflate: the outline is too thin for this step; give a smaller step')
        co = np.array([tuple(v) for v in out[0]])
        tris = [t for t in out[2] if len(t) == 3]
        n = len(co)

        # height: the surface a membrane fixed at the outline makes under even pressure (smooth,
        # with no crease where the swelling from opposite edges meets), then shaped by the profile
        T = np.array(tris)
        ea, wt = [], []
        mass = np.zeros(n)
        for k in range(3):              # cotangent weights: the true Laplacian on uneven triangles
            i, j, o = T[:, k], T[:, (k + 1) % 3], T[:, (k + 2) % 3]
            e1, e2 = co[i] - co[o], co[j] - co[o]
            cross = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
            ea.append(np.stack([i, j], 1))
            wt.append(0.5 * (e1 * e2).sum(1) / np.maximum(cross, 1e-18))
            np.add.at(mass, o, cross / 6)
        ea, wt = np.concatenate(ea), np.concatenate(wt)
        deg = np.zeros(n)
        np.add.at(deg, ea[:, 0], wt)
        np.add.at(deg, ea[:, 1], wt)
        pin = edge | (deg <= 0)
        dist = np.where(edge, 0.0, edge_distance(co))
        free = ~pin

        def lap(x):                     # (D - W) x on the free points, the pinned ones held at 0
            x = np.where(free, x, 0.0)
            acc = np.zeros(n)
            np.add.at(acc, ea[:, 0], wt * x[ea[:, 1]])
            np.add.at(acc, ea[:, 1], wt * x[ea[:, 0]])
            return np.where(free, deg * x - acc, 0.0)

        p = np.zeros(n)                 # conjugate gradients on (D - W) p = area
        r = np.where(free, mass / max(mass.max(), 1e-30), 0.0)
        d = r.copy()
        rr = r @ r
        for _ in range(4 * int(math.sqrt(n)) + 50):
            ad = lap(d)
            alpha = rr / max(d @ ad, 1e-30)
            p += alpha * d
            r -= alpha * ad
            rr2 = r @ r
            if rr2 < 1e-24 * max(n, 1):
                break
            d = r + (rr2 / rr) * d
            rr = rr2
        p = np.clip(p / max(p.max(), 1e-12), 0, 1)
        if profile == 'round':
            h = np.sqrt(p)
        elif profile == 'dome':
            h = p
        else:
            q = np.clip(p / 0.3, 0, 1)
            h = np.sqrt(np.clip(1 - (1 - q) ** 2, 0, 1)) * 0.85 + 0.15 * p
        front = h * depth
        if detail > 0:
            from . import reference
            mp = reference.mapping(px, to, 'inflate')
            if image is None and reference.SPEC:
                image = reference.SPEC.get('image')
            a = reference.pixels(reference.path(image, 'inflate'))
            lum = (0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]).astype(np.float32)
            alpha = a[..., 3]
            (x0, y0, x1, y1), (u0, z0, u1, z1) = mp
            r = abs(detail_size * (x1 - x0) / (u1 - u0))
            fine = (lum - reference._blur(lum, r)) * alpha
            # the mesh can only hold detail about two steps wide: smooth finer pixels away first,
            # or each point picks one pixel and the surface turns into facets
            fine = reference._blur(fine, abs(step * (x1 - x0) / (u1 - u0)) * 0.75)
            H, W = lum.shape
            pix = np.array([reference.to_pixel(u, v, mp) for u, v in co])
            ix = np.clip(np.round(pix[:, 0]).astype(int), 0, W - 1)
            iy = np.clip(np.round(pix[:, 1]).astype(int), 0, H - 1)
            f = fine[iy, ix]
            spread = float(np.std(f[~edge])) if (~edge).any() else 0.0
            if spread > 1e-6:
                bw = band if band is not None else max(2 * step, detail_size)
                fade = np.clip(dist / max(bw, 1e-9), 0, 1)
                fade = fade * fade * (3 - 2 * fade)
                front = front + detail * np.clip(f / (2 * spread), -1, 1) * fade
                front = np.maximum(front, 0.0)
        if carve > 0:
            front = _carve(front, co, edge, dist, step, carve, carve_size or max(span) / 4,
                           band, image, px, to)

        m = _place(at, rot, None) @ _PLANES[plane.upper()]
        half = rim / 2
        wf = front + half                       # local height of the front and the back surface
        wb = -h * back - half
        if over is not None:
            # sit on another inflated part: start from its surfaces, front and back, so this one is
            # a raised layer on it (a skull face on a helmet) instead of a second solid crossing it
            base = getattr(over, '_inflate', None)
            if base is None:
                raise ValueError('inflate: over= must be a part made by inflate()')
            to_base = base['m'].inverted() @ m
            if max(abs(to_base[i][2] - (1.0 if i == 2 else 0.0)) for i in range(3)) > 1e-6:
                raise ValueError('inflate: over= needs the same plane and rot as that part')
            q = np.array([tuple((to_base @ Vector((u, v, 0)))[:3]) for u, v in co])
            bf, bb, on = _surface_at(base, q[:, :2])
            # Where the layer leaves the part below (its holes, or past its edge) there is no
            # surface to sit on: carry the surface over smoothly instead of dropping to its
            # middle plane, which stood up as steps and bone ridges between eyes, nose and teeth.
            tri_arr = np.array(tris)
            bf = _fill_harmonic(bf, on, tri_arr)
            bb = _fill_harmonic(bb, on, tri_arr)
            wf = wf + bf - q[:, 2]
            if back > 0:
                wb = wb + bb - q[:, 2]
            else:     # front only: its back hides just inside the part below, never on its surface
                wb = bf - q[:, 2] - min(0.003, max(depth, 1e-4))
        new = self.bm.verts.new
        vf = [new(m @ Vector((u, v, wf[i]))) for i, (u, v) in enumerate(co)]
        # where both sides meet at the edge they share the point, so the solid is closed
        shared = edge & (np.abs(wf - wb) < 1e-7)
        vb = [vf[i] if shared[i] else new(m @ Vector((u, v, wb[i]))) for i, (u, v) in enumerate(co)]
        face = self.bm.faces.new
        for a_, b_, c_ in tris:
            face((vf[a_], vf[b_], vf[c_]))
            face((vb[c_], vb[b_], vb[a_]))
        # a wall along the outline where the sides do not meet (rim, or sitting on another part)
        count = set()
        for a_, b_, c_ in tris:
            count.update(((a_, b_), (b_, c_), (c_, a_)))
        for a_, b_ in list(count):
            if (b_, a_) in count:
                continue
            if shared[a_] and shared[b_]:
                continue
            if shared[a_]:
                face((vf[b_], vf[a_], vb[b_]))
            elif shared[b_]:
                face((vf[b_], vf[a_], vb[a_]))
            else:
                face((vf[b_], vf[a_], vb[a_], vb[b_]))
        verts = list(dict.fromkeys(vf + vb))
        if over is None:      # a layer lies on its part's face: it is judged with that part
            self._outline('inflate', outline, pts, m, verts)
        if over is None:      # a layer on another part is judged with that part
            # width = the widest circle that fits inside: a claw-winged guard is as thin as its
            # body, not as its bounding box
            fit = 2 * float(dist.max()) if len(dist) else min(span)
            self._inflated.append({'thickness': round(depth + back + rim, 4), 'width': round(min(min(span), fit), 4),
                                   'center': [round(c, 3) for c in m @ Vector((sum(us) / len(us), sum(vs) / len(vs), 0))]})
        part = self._part(verts, color)
        part._inflate = {'m': m, 'co': co, 'tris': np.array(tris), 'front': wf, 'back': wb}
        return part

    def sweep(self, path, profile, color=DEFAULT_COLOR, scales=None, closed=False, caps=True):
        """Sweep a closed 2D profile [(x, y), ...] along a 3D path [(x, y, z), ...].

        `scales` gives one size factor per path point (tapers). closed=True joins the path ends.
        Pipes, cables, handles, horns, tails.
        """
        P = [Vector(p) for p in path]
        prof = [tuple(p) for p in profile]
        if _signed_area(prof) < 0:
            prof.reverse()
        count = len(P)
        tangents = []
        for i in range(count):
            if closed:
                t = P[(i + 1) % count] - P[i - 1]
            else:
                t = P[min(i + 1, count - 1)] - P[max(i - 1, 0)]
            tangents.append(t.normalized())
        up = Vector((0, 0, 1)) if abs(tangents[0].z) < 0.9 else Vector((1, 0, 0))
        normal = (up - tangents[0] * up.dot(tangents[0])).normalized()
        rings = []
        for i in range(count):
            t = tangents[i]
            normal = (normal - t * normal.dot(t)).normalized()
            binormal = t.cross(normal)
            s = scales[i] if scales else 1.0
            rings.append([self.bm.verts.new(P[i] + (normal * x + binormal * y) * s) for x, y in prof])
        k = len(prof)
        segs = count if closed else count - 1
        for i in range(segs):
            a, b = rings[i], rings[(i + 1) % count]
            for j in range(k):
                jj = (j + 1) % k
                self.bm.faces.new((a[j], a[jj], b[jj], b[j]))
        if caps and not closed:
            self.bm.faces.new(list(reversed(rings[0])))
            self.bm.faces.new(rings[-1])
        return self._part([v for r in rings for v in r], color)

    def skin(self, nodes, links, color=DEFAULT_COLOR, subdiv=1, smooth=0.0):
        """One seamless organic surface around a stick figure: bodies, limbs, creatures, trees.

        nodes: {name: ((x, y, z), radius)}; radius is a number or (rx, ry) for flat sections.
        links: [(a, b), ...] or [(a, b, color), ...] joining node names. Each face gets the color
        of the link it wraps (the nearest one), so the arm can be skin and the torso the shirt.
        Limbs flow into the torso with real joints, unlike primitives stuck together.
        subdiv: 0 boxy, 1 low-poly rounded (default), 2 smooth (4x the triangles).
        smooth: 0..1 rounds branch joints (shoulders, hips) more.
        """
        names = list(nodes)
        index = {n: i for i, n in enumerate(names)}
        for link in links:
            for n in link[:2]:
                if n not in index:
                    raise ValueError(f'skin: link names unknown node {n!r}')
        pts = [Vector(nodes[n][0]) for n in names]
        radii = []
        for n in names:
            r = nodes[n][1]
            r = (float(r), float(r)) if isinstance(r, (int, float)) else (float(r[0]), float(r[1]))
            # subdivision pulls the skin's square sections in by about a tenth: give it back so
            # the radius asked for is the radius you get
            k = 1.1 if subdiv > 0 else 1.0
            radii.append((r[0] * k, r[1] * k))
        me = bpy.data.meshes.new('_forge_skin')
        me.from_pydata([tuple(p) for p in pts], [(index[l[0]], index[l[1]]) for l in links], [])
        obj = bpy.data.objects.new('_forge_skin', me)
        bpy.context.scene.collection.objects.link(obj)
        try:
            mod = obj.modifiers.new('skin', 'SKIN')
            mod.branch_smoothing = max(0.0, min(1.0, smooth))
            data = me.skin_vertices[0].data
            for i, r in enumerate(radii):
                data[i].radius = r
                data[i].use_root = False
            # one root per connected piece, else the skin modifier fails
            seen = set()
            adj = {i: set() for i in range(len(names))}
            for l in links:
                a, b = index[l[0]], index[l[1]]
                adj[a].add(b)
                adj[b].add(a)
            for i in range(len(names)):
                if i in seen:
                    continue
                data[i].use_root = True
                stack = [i]
                while stack:
                    k = stack.pop()
                    if k not in seen:
                        seen.add(k)
                        stack.extend(adj[k] - seen)
            if subdiv > 0:
                sub = obj.modifiers.new('sub', 'SUBSURF')
                sub.levels = sub.render_levels = int(subdiv)
            dg = bpy.context.evaluated_depsgraph_get()
            ev = obj.evaluated_get(dg)
            out = ev.to_mesh()
            vs = [self.bm.verts.new(v.co.copy()) for v in out.vertices]
            faces = [self.bm.faces.new([vs[i] for i in p.vertices]) for p in out.polygons]
            ev.to_mesh_clear()
        finally:
            bpy.data.objects.remove(obj)
            bpy.data.meshes.remove(me)
        # color each face by the link whose tube it lies on (distance to the axis minus radius)
        segs = []
        for l in links:
            a, b = index[l[0]], index[l[1]]
            col = _color.linear(l[2] if len(l) > 2 else color)
            segs.append((pts[a], pts[b], sum(radii[a]) / 2, sum(radii[b]) / 2, col))
        layer = self.layer
        default = _color.linear(color)
        for f in faces:
            c = f.calc_center_median()
            best, lin = None, default
            for a, b, ra, rb, col in segs:
                ab = b - a
                t = 0.0 if ab.length_squared < 1e-12 else max(0.0, min(1.0, (c - a).dot(ab) / ab.length_squared))
                d = (c - (a + ab * t)).length - (ra + (rb - ra) * t)
                if best is None or d < best:
                    best, lin = d, col
            for loop in f.loops:
                loop[layer] = lin
        return Part(self, vs)

    # -- whole-mesh operations
    def merge(self, distance=0.0005):
        """Weld vertices closer than `distance` (joins touching parts into one surface)."""
        bmesh.ops.remove_doubles(self.bm, verts=list(self.bm.verts), dist=distance)
        return self

    def weather(self, rng=None, edge_wear=0.12, cavity=0.3, ground_ao=0.35, ao_height=None,
                face_jitter=0.04, part=None):
        """Hand-painted shading baked into the colors.

        edge_wear lightens convex corners, cavity darkens concave ones, ground_ao darkens toward
        the bottom (ao_height m, default a third of the height), face_jitter varies each face's
        brightness a little (needs rng). Run it once, after painting.
        """
        bm = self.bm
        bm.normal_update()
        bm.faces.index_update()
        verts = (part._live() if part else list(bm.verts))
        if not verts:
            return self
        zmin = min(v.co.z for v in self.bm.verts)
        zmax = max(v.co.z for v in self.bm.verts)
        h = ao_height or max((zmax - zmin) / 3, 1e-6)
        shade = {}
        for v in verts:
            if v.link_edges:
                s = sum((e.other_vert(v).co - v.co).normalized().dot(v.normal) for e in v.link_edges
                        if (e.other_vert(v).co - v.co).length > 1e-9) / len(v.link_edges)
            else:
                s = 0.0
            convex = max(0.0, min(1.0, -s * 1.5))
            concave = max(0.0, min(1.0, s * 1.5))
            ao = 1.0 - ground_ao * (1.0 - _smoothstep(0.0, 1.0, (v.co.z - zmin) / h))
            shade[v] = ao * (1.0 - cavity * concave) * (1.0 + edge_wear * convex)
        faces = part.faces if part else list(bm.faces)
        layer = self.layer
        for f in faces:
            k = 1.0 + (rng.uniform(-face_jitter, face_jitter) if rng and face_jitter else 0.0)
            for loop in f.loops:
                c = loop[layer]
                m = shade.get(loop.vert, 1.0) * k
                loop[layer] = (c[0] * m, c[1] * m, c[2] * m, c[3])
        return self

    def blotches(self, color, coverage=0.3, size=0.4, strength=0.85, softness=0.12, seed=0, part=None,
                 up=False):
        """Patches of `color` (rust, moss, soot, blood) from smooth noise; features ~`size` m.

        coverage is the share of the (eligible) surface corners covered, 0..1: the noise cut-off
        is taken from its own distribution, so the number means what it says. softness widens the
        blend band (also as a share). Colors blend per corner, so patch edges are soft, not blocky.
        up=True keeps patches on faces that look up (moss, snow, dust).
        """
        if coverage <= 0:
            return self
        self.bm.normal_update()
        lin = _color.linear(color)
        layer = self.layer
        faces = part.faces if part else list(self.bm.faces)
        noise_at = {}
        work = []
        for f in faces:
            k = _smoothstep(0.15, 0.65, f.normal.z) if up else 1.0
            if k <= 0:
                continue
            for loop in f.loops:
                v = loop.vert
                if v not in noise_at:
                    p = v.co
                    noise_at[v] = _noise.fbm(p.x / size, p.y / size, p.z / size, seed)
                work.append((loop, noise_at[v], k))
        if not work:
            return self
        values = sorted(n for _, n, _ in work)

        def quantile(q):
            q = max(0.0, min(1.0, q))
            return values[min(len(values) - 1, int(q * len(values)))]

        lo, hi = quantile(1.0 - coverage - softness), quantile(1.0 - coverage + softness)
        for loop, n, k in work:
            t = _smoothstep(lo, hi, n) * strength * k
            if t > 0:
                loop[layer] = _color.mix_linear(tuple(loop[layer]), lin, t)
        return self

    def done(self, smooth_angle=None):
        """Finish: fix normals, write the Blender object (linked to the scene) and return it.

        Flat shaded by default (low-poly look); smooth_angle (degrees) smooths faces meeting at
        less than that angle.
        """
        bm = self.bm
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        me = bpy.data.meshes.new(self.name)
        bm.to_mesh(me)
        bm.free()
        attr = me.color_attributes.get('Col')
        if attr is not None:
            me.color_attributes.active_color = attr
            me.color_attributes.render_color_index = me.color_attributes.active_color_index
        for key in self._materials:
            me.materials.append(material(*key))
        if smooth_angle is None:
            me.shade_flat()
        else:
            me.shade_smooth()
            me.set_sharp_from_angle(angle=math.radians(smooth_angle))
        if self._projections:
            # the picture is placed in the coordinates the recipe used; keep them, as the origin moves later
            pos = me.attributes.new('fx_pos', 'FLOAT_VECTOR', 'POINT')
            pos.data.foreach_set('vector', [c for v in me.vertices for c in v.co])
        obj = bpy.data.objects.new(self.name, me)
        if self._projections:
            obj['forge_projections'] = json.dumps(self._projections)
        if self._inflated:
            obj['forge_inflated'] = json.dumps(self._inflated)
        if self._outlines:
            obj['forge_outlines'] = json.dumps(self._outlines)
        bpy.context.scene.collection.objects.link(obj)
        return obj
