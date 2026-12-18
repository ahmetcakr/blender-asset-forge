"""Measure models and check them against budgets."""

import bpy
from mathutils import Vector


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


def _size(lo, hi):
    d = hi - lo
    return {'x': _r(d.x), 'y': _r(d.y), 'z': _r(d.z)}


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
    bone weights per vertex, default 4, the glTF limit); origin: 'base' (bottom center at 0).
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
    if rules.get('origin') == 'base' and 'bounds' in st:
        lo, hi = st['bounds']['min'], st['bounds']['max']
        off = max(abs((lo[0] + hi[0]) / 2), abs((lo[1] + hi[1]) / 2), abs(lo[2]))
        add('origin', off <= 0.01, _r(off), 'bottom center within 0.01 m of 0')
    return res
