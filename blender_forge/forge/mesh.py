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
    return m


# ---------------------------------------------------------------- parts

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

    def wear(self, scratches=0.0, brushed=0.0, rust=0.0, dirt=0.0, edges=0.0):
        """Wear on the part's faces, each 0..1, baked into textures when the model is exported:
        scratches (thin crossing lines), brushed (fine streaks along the model's long side, for
        metal), rust (orange-brown patches that stop being metal), dirt (dark grime in cavities
        and patches), edges (corners rubbed bright). The painted colors stay underneath."""
        amounts = {'scratches': scratches, 'brushed': brushed, 'rust': rust, 'dirt': dirt, 'edges': edges}
        for k, v in amounts.items():
            if not 0.0 <= float(v) <= 1.0:
                raise ValueError(f'wear {k} must be between 0 and 1, not {v!r}')
        layers = self.mesh.bm.faces.layers.float
        for k, v in amounts.items():          # make the layers first: a new layer invalidates face references
            if v and layers.get('fx_' + k) is None:
                layers.new('fx_' + k)
        faces = self.faces
        for k, v in amounts.items():
            layer = layers.get('fx_' + k)
            if layer is not None:
                for f in faces:
                    f[layer] = float(v)
        return self

    def project(self, px=None, to=None, image=None, sides='front', facing=0.3, relief=0.0):
        """Project a picture onto the part's faces that look toward the front (-Y), like a slide
        projector, and bake it into the color texture: emblems, engravings, filigree, faces, text, a
        painted pattern. px=((x0, y0), (x1, y1)) are two pixels of the picture (y down) and
        to=((u0, z0), (u1, z1)) the model points (X, Z in m, as built) they land on; both default to
        META['reference']. image: a file path, relative to the recipe; default META's image, else
        the reference.* next to it. sides='both' also projects
        onto faces looking back (+Y), seen mirrored. Faces turned away by more than `facing` (0..1)
        fade to their painted color. relief > 0 (about 0.5..2) also bakes the picture's dark lines
        as engraved, so they catch the light. Wear on the same faces lies on top."""
        from . import reference
        (x0, y0, x1, y1), (u0, z0, u1, z1) = reference.mapping(px, to, 'project')
        if image is None and reference.SPEC:
            image = reference.SPEC.get('image')
        if sides not in ('front', 'both'):
            raise ValueError("project: sides must be 'front' or 'both'")
        spec = {'image': image, 'px': [x0, y0, x1, y1], 'to': [u0, z0, u1, z1], 'sides': sides,
                'facing': float(facing), 'relief': float(relief)}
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

        def inner(i):  # point `edge` m inside the outline, along the corner bisector
            a, b, c = Vector(pts[i - 1]), Vector(pts[i]), Vector(pts[(i + 1) % n])
            d1, d2 = (b - a).normalized(), (c - b).normalized()
            n1, n2 = Vector((-d1.y, d1.x)), Vector((-d2.y, d2.x))
            bis = n1 + n2
            if bis.length < 1e-6:
                bis = n1
            bis.normalize()
            cos = max(bis.dot(n1), 0.35)
            return b + bis * (edge / cos)

        new = self.bm.verts.new
        ring_f, ring_b, out_f, out_b = [], [], [], []
        for i, (u, v) in enumerate(pts):
            q = inner(i)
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
        center = [face(ring_f), face(list(reversed(ring_b)))]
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
        verts = list(dict.fromkeys(ring_f + ring_b + out_f + out_b))
        part = self._part(verts, color)
        lin = _color.linear(edge_color or _color.shade(color, 1.25))
        for f in band:
            for loop in f.loops:
                loop[self.layer] = lin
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
        bpy.context.scene.collection.objects.link(obj)
        return obj
