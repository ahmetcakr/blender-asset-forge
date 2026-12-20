"""Measure models and check them against budgets."""

import bmesh
import json

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def _r(x, n=3):
    return round(float(x), n)


class _Evaluated:
    """The mesh as drawn (modifiers and skinning applied), in a `with` block."""

    def __init__(self, obj):
        self.obj = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())

    def __enter__(self):
        return self.obj.to_mesh()

    def __exit__(self, *exc):
        self.obj.to_mesh_clear()


def world_bounds(objects):
    """(min, max) Vectors over all drawn mesh vertices of the objects, in world space; None if empty."""
    lo = Vector((float('inf'),) * 3)
    hi = Vector((float('-inf'),) * 3)
    any_vert = False
    for o in objects:
        if o.type != 'MESH':
            continue
        mw = o.matrix_world
        with _Evaluated(o) as me:
            pts = [mw @ v.co for v in me.vertices]
        for p in pts:
            lo = Vector((min(lo.x, p.x), min(lo.y, p.y), min(lo.z, p.z)))
            hi = Vector((max(hi.x, p.x), max(hi.y, p.y), max(hi.z, p.z)))
            any_vert = True
    return (lo, hi) if any_vert else None


def _islands(meshes):
    """Connected pieces of all meshes in world space: [(verts [Vector], tris [(i, j, k)])].

    Vertices at the same spot are welded first, so flat shading and UV seams do not split pieces.
    """
    out = []
    for o in meshes:
        bm = bmesh.new()
        with _Evaluated(o) as me:
            bm.from_mesh(me)
        bm.transform(o.matrix_world)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-5)
        bmesh.ops.triangulate(bm, faces=list(bm.faces))
        bm.verts.index_update()
        seen = set()
        for start in bm.verts:
            if start.index in seen:
                continue
            comp, stack = [], [start]
            while stack:
                v = stack.pop()
                if v.index in seen:
                    continue
                seen.add(v.index)
                comp.append(v)
                stack.extend(e.other_vert(v) for e in v.link_edges)
            local = {v.index: i for i, v in enumerate(comp)}
            faces = {f for v in comp for f in v.link_faces}
            tris = [tuple(local[v.index] for v in f.verts) for f in faces]
            if tris:
                out.append(([v.co.copy() for v in comp], tris))
        bm.free()
    return out


def _inside(p, tree):
    """Is point p inside the closed surface in tree? (ray parity along +Z)"""
    hits, origin, d = 0, p.copy(), Vector((0.0, 0.0, 1.0))
    for _ in range(64):
        loc, _n, _i, _dist = tree.ray_cast(origin, d)
        if loc is None:
            break
        hits += 1
        origin = loc + d * 1e-5
    return hits % 2 == 1


def floating(meshes, touch=0.0005, ground=0.1):
    """Groups of pieces with no chain of contact down to the ground: a head hovering over its
    neck (with its hair and eyes stuck in it), a strap beside the wrist. Pieces are in contact
    when they cut into each other, touch (within `touch` m) or one sits inside the other.
    A piece rests on the ground when its bottom is within `ground` x the model's height of the
    lowest point (rocks sunk to different depths still count). Returns [{center, size}] per
    floating group."""
    pieces = _islands(meshes)
    if len(pieces) < 2:
        return []
    boxes = []
    for vs, _ in pieces:
        boxes.append((Vector((min(v.x for v in vs), min(v.y for v in vs), min(v.z for v in vs))),
                      Vector((max(v.x for v in vs), max(v.y for v in vs), max(v.z for v in vs)))))
    floor = min(lo.z for lo, _ in boxes)
    reach = max(0.01, ground * (max(hi.z for _, hi in boxes) - floor))
    trees = [BVHTree.FromPolygons(vs, tris) for vs, tris in pieces]

    def near(i, j):
        (a0, a1), (b0, b1) = boxes[i], boxes[j]
        return all(a0[k] - touch <= b1[k] and b0[k] - touch <= a1[k] for k in range(3))

    def contact(i, j):
        if trees[i].overlap(trees[j]):
            return True
        if _inside(pieces[i][0][0], trees[j]) or _inside(pieces[j][0][0], trees[i]):
            return True
        return any(trees[j].find_nearest(v, touch)[0] is not None for v in pieces[i][0])

    n = len(pieces)
    links = {i: [] for i in range(n)}
    for i in range(n):
        for j in range(i + 1, n):
            if near(i, j) and contact(i, j):
                links[i].append(j)
                links[j].append(i)
    held = set()
    stack = [i for i in range(n) if boxes[i][0].z <= floor + reach]
    while stack:
        i = stack.pop()
        if i not in held:
            held.add(i)
            stack.extend(links[i])
    out, seen = [], set(held)
    for i in range(n):
        if i in seen:
            continue
        group, stack = [], [i]
        while stack:
            k = stack.pop()
            if k not in seen:
                seen.add(k)
                group.append(k)
                stack.extend(links[k])
        lo = Vector([min(boxes[k][0][c] for k in group) for c in range(3)])
        hi = Vector([max(boxes[k][1][c] for k in group) for c in range(3)])
        out.append({'center': [_r(c) for c in (lo + hi) / 2], 'size': _size(lo, hi)})
    return out


def _size(lo, hi):
    d = hi - lo
    return {'x': _r(d.x), 'y': _r(d.y), 'z': _r(d.z)}


DARK_METAL = 0.15   # linear luminance; about sRGB #6c6c6c


def _is_metal(m):
    if m is None:
        return False
    if 'forge_kind' in m:        # forge's own materials say what they are (baked wear links Metallic to an image)
        return m['forge_kind'] in ('metal', 'polished')
    if m.use_nodes and m.node_tree:
        for n in m.node_tree.nodes:
            if n.type == 'BSDF_PRINCIPLED':
                return n.inputs['Metallic'].default_value > 0.5 or n.inputs['Metallic'].is_linked
    return m.metallic > 0.5


def dark_metal(meshes):
    """Metal faces painted too dark. A metal's color is how much light it reflects, so dark
    paint on metal renders near black under any light. Returns {'share', 'darkest', 'at'} or None:
    share of the metal surface area below DARK_METAL, its darkest color (sRGB hex) and where."""
    from .color import to_hex
    total = dark = 0.0
    worst, worst_at = None, None
    for o in meshes:
        me = o.data
        metal = {i for i, m in enumerate(me.materials) if _is_metal(m)}
        attr = me.color_attributes.get('Col')
        if not metal or attr is None or attr.domain != 'CORNER':
            continue
        cols = [tuple(d.color) for d in attr.data]
        mw = o.matrix_world
        for poly in me.polygons:
            if poly.material_index not in metal:
                continue
            idx = range(poly.loop_start, poly.loop_start + poly.loop_total)
            r = sum(cols[i][0] for i in idx) / poly.loop_total
            g = sum(cols[i][1] for i in idx) / poly.loop_total
            b = sum(cols[i][2] for i in idx) / poly.loop_total
            lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
            total += poly.area
            if lum < DARK_METAL:
                dark += poly.area
                if worst is None or lum < worst[0]:
                    worst, worst_at = (lum, (r, g, b)), mw @ poly.center
    if total <= 0:
        return None
    return {'share': _r(dark / total, 3),
            'darkest': to_hex(worst[1]) if worst else None,
            'at': [_r(c) for c in worst_at] if worst_at else None}


def stats(objects):
    """Everything worth knowing about a model, as plain JSON-able data.

    Sizes are meters in Blender axes (Z up). Triangles count what the exporter will write.
    """
    meshes = [o for o in objects if o.type == 'MESH']
    out = {'objects': [], 'tris': 0, 'verts': 0}
    for o in meshes:
        me = o.data  # counts come from the mesh data; size from the drawn (skinned) mesh
        tris = sum(len(p.vertices) - 2 for p in me.polygons)
        b = world_bounds([o])
        groups = {g.index: g.name for g in o.vertex_groups}
        max_w = 0
        if groups:
            for v in me.vertices:
                max_w = max(max_w, sum(1 for g in v.groups if g.weight > 1e-4 and g.group in groups))
        out['objects'].append({
            'name': o.name,
            'tris': tris,
            'verts': len(me.vertices),
            'size': _size(*b) if b else None,
            'materials': [m.name for m in me.materials if m],
            'color_attributes': [a.name for a in me.color_attributes],
            'uv_maps': [u.name for u in me.uv_layers],
            'max_weights_per_vertex': max_w,
        })
        out['tris'] += tris
        out['verts'] += len(me.vertices)
    b = world_bounds(meshes)
    if b:
        lo, hi = b
        out['size'] = _size(lo, hi)
        out['bounds'] = {'min': [_r(c) for c in lo], 'max': [_r(c) for c in hi]}
    arms = [o for o in objects if o.type == 'ARMATURE']
    out['bones'] = sum(len(a.data.bones) for a in arms)
    out['materials'] = sorted({m for ob in out['objects'] for m in ob['materials']})
    out['max_weights_per_vertex'] = max([ob['max_weights_per_vertex'] for ob in out['objects']] or [0])
    out['animations'] = [{'name': a.name, 'frames': [_r(a.frame_range[0], 1), _r(a.frame_range[1], 1)]}
                         for a in bpy.data.actions]
    out['images'] = [{'name': i.name, 'size': list(i.size)} for i in bpy.data.images
                     if i.type == 'IMAGE' and i.size[0] > 0]
    out['floating'] = floating(meshes)
    out['inflated'] = [dict(p, ratio=_r(p['thickness'] / max(p['width'], 1e-9), 2))
                       for o in meshes if 'forge_inflated' in o for p in json.loads(o['forge_inflated'])]
    out['dark_metal'] = dark_metal(meshes)
    return out


def _range(spec):
    """[min, max], 'min:max' or a single max number -> (min or None, max or None)."""
    if isinstance(spec, (int, float)):
        return None, float(spec)
    if isinstance(spec, str):
        a, _, b = spec.partition(':')
        return (float(a) if a else None), (float(b) if b else None)
    a, b = spec
    return (None if a is None else float(a)), (None if b is None else float(b))


def check(st, rules):
    """Compare stats with rules; returns a list of {rule, ok, value, limit}.

    Rules: tris, verts, bones, materials (max numbers); size: {x|y|z: [min, max]}; weights (max
    bone weights per vertex, default 4, the glTF limit); origin: 'base' (bottom center at 0);
    floating (max groups of parts hanging in the air; builds default to 0, None turns it off);
    dark_metal (max share of metal surface painted too dark to reflect; builds default to 0.05);
    flat (min thickness : width of every inflate() part; builds default to 0.3: thinner reads as
    a cutout from the side);
    match (min overlap of the front silhouette with META['reference']; default 0.6 when it is set).
    """
    rules = dict(rules or {})
    rules.setdefault('weights', 4)
    res = []

    def add(name, ok, value, limit):
        res.append({'rule': name, 'ok': bool(ok), 'value': value, 'limit': limit})

    for key, value in (('tris', st['tris']), ('verts', st['verts']), ('bones', st['bones']),
                       ('materials', len(st['materials'])), ('weights', st['max_weights_per_vertex'])):
        if key in rules and rules[key] is not None:
            add(key, value <= rules[key], value, f'<= {rules[key]}')
    for axis, spec in (rules.get('size') or {}).items():
        lo, hi = _range(spec)
        v = (st.get('size') or {}).get(axis)
        ok = v is not None and (lo is None or v >= lo) and (hi is None or v <= hi)
        add(f'size.{axis}', ok, v, f'{"" if lo is None else lo}..{"" if hi is None else hi} m')
    if rules.get('floating') is not None and 'floating' in st:
        fl = st['floating']
        r = {'rule': 'floating', 'ok': len(fl) <= rules['floating'], 'value': len(fl),
             'limit': f'<= {rules["floating"]} pieces in the air; every part must cut into another or rest on the ground'}
        if fl:
            r['detail'] = '; '.join(
                f'piece at ({c[0]:.2f}, {c[1]:.2f}, {c[2]:.2f}) m, {z["x"]:.2f} x {z["y"]:.2f} x {z["z"]:.2f} m'
                for c, z in ((f['center'], f['size']) for f in fl[:8]))
        res.append(r)
    dm = st.get('dark_metal')
    if rules.get('dark_metal') is not None and dm:
        r = {'rule': 'dark_metal', 'ok': dm['share'] <= rules['dark_metal'], 'value': dm['share'],
             'limit': f'<= {rules["dark_metal"]} of the metal surface painted darker than #6c6c6c'}
        if not r['ok']:
            at = dm['at']
            r['detail'] = (f'darkest {dm["darkest"]} at ({at[0]:.2f}, {at[1]:.2f}, {at[2]:.2f}) m. A metal\'s '
                           'color is how much light it reflects, so dark paint renders black. Paint metal '
                           'light (dark steel #8a8f96 or lighter) and let the kind add the shine; a dark '
                           'non-reflective part should be matte instead')
        res.append(r)
    infl = st.get('inflated')
    if rules.get('flat') is not None and infl:
        worst = min(infl, key=lambda p: p['ratio'])
        r = {'rule': 'flat', 'ok': worst['ratio'] >= rules['flat'], 'value': worst['ratio'],
             'limit': f'>= {rules["flat"]} thickness : width of inflated parts'}
        if not r['ok']:
            c = worst['center']
            r['detail'] = (f'the part at ({c[0]:.2f}, {c[1]:.2f}, {c[2]:.2f}) m is {worst["thickness"]:.3f} m thick '
                           f'and {worst["width"]:.3f} m wide, so from the side it is a plate. Give it more depth '
                           'and back, or set budget["flat"] lower for a plaque or a relief')
        res.append(r)
    if rules.get('origin') == 'base' and 'bounds' in st:
        lo, hi = st['bounds']['min'], st['bounds']['max']
        off = max(abs((lo[0] + hi[0]) / 2), abs((lo[1] + hi[1]) / 2), abs(lo[2]))
        add('origin', off <= 0.01, _r(off), 'bottom center within 0.01 m of 0')
    mt = st.get('match')
    if rules.get('match') is not None and mt:
        r = {'rule': 'match', 'ok': mt['iou'] >= rules['match'], 'value': mt['iou'],
             'limit': f'>= {rules["match"]} overlap of the front view with the reference picture'}
        if not r['ok']:
            off = mt.get('offset_px', [0, 0])
            r['detail'] = (f'{mt["model_in_ref"]:.0%} of the model lies on the picture\'s object and '
                           f'{mt["ref_in_model"]:.0%} of the object is covered; centers differ by '
                           f'({off[0]}, {off[1]}) px. In the preview\'s last column red is model only, '
                           'blue is picture only: move or reshape those parts, or fix px/to')
        res.append(r)
    return res
