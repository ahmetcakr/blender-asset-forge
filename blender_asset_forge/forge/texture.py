"""Surface detail baked into textures: projected pictures (Part.project) and wear (Part.wear: scratches,
brushed metal, rust, dirt in the cavities, worn edges).

Both write face attributes (fx_*). After the recipe runs, every mesh that has any gets a UV unwrap and
baked images (color, roughness, metallic, and a normal map when a projection has depth) made by Cycles
on top of its painted vertex colors. The images replace the vertex colors in its materials and travel
inside the .glb. Meshes without either are left alone.
"""

import json
import math
import os

import bpy

WEAR = ('scratches', 'brushed', 'rust', 'dirt', 'edges', 'grain')
PREFIX = 'fx_'
DEFAULT_SIZE = 512
PROJECT_SIZE = 1024      # a projected picture needs the pixels
RAYS = 6     # samples when dirt (AO) or worn edges (bevel) trace rays; everything else needs one
DRAFT = False   # forge build --draft: small, one-sample bakes while iterating
DRAFT_SIZE = 256

RUST_DARK = (0.085, 0.028, 0.009)    # linear
RUST_LIGHT = (0.27, 0.08, 0.022)
DIRT = (0.05, 0.04, 0.03)


def has_wear(obj):
    return obj.type == 'MESH' and any(a.name.startswith(PREFIX) for a in obj.data.attributes)


def bake_all(objects, size=None, base=None):
    """Bake projections and wear into every mesh among objects (and their children) that has some.
    size: image side (default 512, 1024 with a projection); base: the recipe's folder, where projected
    pictures are found. Returns the textured object names."""
    meshes = []
    for o in objects:
        for x in [o, *o.children_recursive]:
            if has_wear(x) and x not in meshes:
                meshes.append(x)
    if not meshes:
        return []
    s = bpy.context.scene
    old = (s.render.engine, s.cycles.samples, s.cycles.device)
    s.render.engine = 'CYCLES'
    s.cycles.device = 'CPU'
    s.cycles.use_denoising = False
    s.cycles.seed = 0
    try:
        for o in meshes:
            n = DRAFT_SIZE if DRAFT else size or (PROJECT_SIZE if o.get('forge_projections') else DEFAULT_SIZE)
            _bake(o, int(n), base)
    finally:
        s.render.engine, s.cycles.samples, s.cycles.device = old
    return [o.name for o in meshes]


# ---------------------------------------------------------------- one mesh

def _picture(path, base):
    """Load a projected picture: a path relative to the recipe, or the reference.* next to it."""
    from . import reference
    if base and not reference.BASE:
        reference.BASE = base
    file = reference.path(path, 'project')
    img = bpy.data.images.load(file, check_existing=True)
    a = reference.pixels(file)
    if reference.background(a) is None:
        return img
    # no real transparency: cut the background away, so it is never laid on the model
    name = img.name + '.cut'
    if name in bpy.data.images:
        return bpy.data.images[name]
    h, w = a.shape[:2]
    cut = a.copy()
    cut[..., 3] = reference._blur(reference.object_mask(a), 1)
    out = bpy.data.images.new(name, w, h, alpha=True)
    out.colorspace_settings.name = img.colorspace_settings.name
    out.pixels.foreach_set(cut[::-1].ravel())
    out.pack()
    return out


def _height(path, base):
    """A height map of the picture's carving and embossing, as a data image (0.5 = flat): its fine
    light-dark detail, lighter rising, with the broad shading of the photo taken away. Features
    up to about 1/120 of the picture's long side count; it fades to flat at the outline, so the
    silhouette does not turn into a cliff."""
    import numpy as np
    from . import reference
    file = reference.path(path, 'project')
    name = os.path.basename(file) + '.height'
    if name in bpy.data.images:
        return bpy.data.images[name]
    a = reference.pixels(file)
    # the object, as _picture() sees it: its alpha, or what is not the background around it
    m = (a[..., 3] > 0.5) if reference.background(a) is None else reference.object_mask(a)
    m = m.astype(np.float32)
    lum = a[..., :3] @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    ys, xs = np.nonzero(m)
    size = max(xs.max() - xs.min(), ys.max() - ys.min()) if len(xs) else max(a.shape[:2])
    r = max(3.0, size / 120)
    low = reference._blur(lum * m, r) / np.maximum(reference._blur(m, r), 1e-6)
    hp = reference._blur((lum - low) * m, 1)
    inside = np.clip(reference._blur(m, r) * 2 - 1, 0, 1)        # 0 at the outline, 1 well inside
    scale = np.percentile(np.abs(hp[m > 0]), 98) if m.any() else 1.0
    h = np.clip(hp / max(float(scale), 1e-4), -1, 1) * inside
    rows, cols = h.shape
    out = np.empty((rows, cols, 4), dtype=np.float32)
    out[..., :3] = (0.5 + 0.5 * h)[..., None]
    out[..., 3] = 1.0
    img = bpy.data.images.new(name, cols, rows, alpha=False, float_buffer=True, is_data=True)
    img.pixels.foreach_set(out[::-1].ravel())
    img.pack()
    return img


def _bake(obj, size, base=None):
    _unwrap(obj)
    span = max(obj.dimensions) or 1.0
    axis = max(range(3), key=lambda i: obj.dimensions[i])     # brushed streaks run along the long side
    projections = json.loads(obj.get('forge_projections', '[]'))
    for p in projections:
        p.setdefault('depth', 0.0015 * p.get('relief', 0.0))   # recipes saved before depth existed
        p.setdefault('angle', 0.0)
        p['picture'] = _picture(p['image'], base)
        if p['depth'] > 0:
            p['height'] = _height(p['image'], base)
    kinds = ['color', 'roughness', 'metallic'] + (['normal'] if any(p['depth'] > 0 for p in projections) else [])
    images = {k: bpy.data.images.new(f'{obj.name}_{k}', size, size, alpha=False,
                                     float_buffer=False, is_data=(k != 'color'))
              for k in kinds}
    for k, img in images.items():
        img.generated_color = (0.5, 0.5, 1.0, 1.0) if k == 'normal' else (0.5, 0.5, 0.5, 1.0)
    # own copies of the shared materials: the baked images belong to this object only
    mats = []
    for i, slot in enumerate(obj.material_slots):
        base = slot.material
        m = base.copy()
        m.name = f'{base.name}.{obj.name}'
        obj.material_slots[i].material = m
        mats.append(m)
    present = {k for k in WEAR if obj.data.attributes.get(PREFIX + k)}
    rays = RAYS if present & {'dirt', 'edges'} and not DRAFT else 1
    nets = [_wear_network(m, span, axis, projections, present) for m in mats]

    sel = {o: o.select_get() for o in bpy.context.view_layer.objects}
    for o in sel:
        o.select_set(o is obj)
    bpy.context.view_layer.objects.active = obj
    try:
        for k, img in images.items():
            bpy.context.scene.cycles.samples = rays if k in ('color', 'roughness') else 1
            for m, net in zip(mats, nets):
                net['out'](k)
                node = m.node_tree.nodes.new('ShaderNodeTexImage')
                node.image = img
                node.name = 'forge_bake_target'
                m.node_tree.nodes.active = node
            if k == 'normal':
                bpy.ops.object.bake(type='NORMAL', normal_space='TANGENT', margin=max(2, size // 128), use_clear=True)
            else:
                bpy.ops.object.bake(type='EMIT', margin=max(2, size // 128), use_clear=True)
            for m in mats:
                m.node_tree.nodes.remove(m.node_tree.nodes['forge_bake_target'])
            img.pack()
    finally:
        for o, was in sel.items():
            o.select_set(was)
    for m in mats:
        _final_material(m, images)


def _unwrap(obj):
    me = obj.data
    if not me.uv_layers:
        me.uv_layers.new(name='UVMap')
    sel = {o: o.select_get() for o in bpy.context.view_layer.objects}
    for o in sel:
        o.select_set(o is obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.01, area_weight=0.0, scale_to_bounds=False)
    bpy.ops.object.mode_set(mode='OBJECT')
    for o, was in sel.items():
        o.select_set(was)


# ---------------------------------------------------------------- shader

class _Net:
    """Small helper to wire shader nodes."""

    def __init__(self, m):
        self.nt = m.node_tree
        self.n = self.nt.nodes
        self.l = self.nt.links

    def node(self, kind, **inputs):
        nd = self.n.new(kind)
        for k, v in inputs.items():
            self.set(nd.inputs[k], v)
        return nd

    def set(self, sock, v):
        if hasattr(v, 'is_output') or hasattr(v, 'links'):
            self.l.new(v, sock)
        else:
            sock.default_value = v

    def math(self, op, a, b=0.0, clamp=False):
        nd = self.node('ShaderNodeMath')
        nd.operation = op
        nd.use_clamp = clamp
        self.set(nd.inputs[0], a)
        self.set(nd.inputs[1], b)
        return nd.outputs[0]

    def ramp(self, v, lo, hi):
        """0 below lo, 1 above hi, smooth between."""
        nd = self.node('ShaderNodeMapRange')
        nd.interpolation_type = 'SMOOTHSTEP'
        self.set(nd.inputs['Value'], v)
        nd.inputs['From Min'].default_value = lo
        nd.inputs['From Max'].default_value = hi
        return nd.outputs['Result']

    def mix(self, a, b, fac, kind='RGBA'):
        nd = self.node('ShaderNodeMix')
        nd.data_type = kind
        nd.clamp_factor = True
        if kind == 'RGBA':
            self.set(nd.inputs[6], a)
            self.set(nd.inputs[7], b)
            self.set(nd.inputs[0], fac)
            return nd.outputs[2]
        self.set(nd.inputs[2], a)
        self.set(nd.inputs[3], b)
        self.set(nd.inputs[0], fac)
        return nd.outputs[0]

    def attr(self, name):
        nd = self.node('ShaderNodeAttribute')
        nd.attribute_type = 'GEOMETRY'
        nd.attribute_name = name
        return nd.outputs['Fac']


WRAP = 0.75     # how far the wrap evens out: 0 = flat projection (smeared sides), 1 = even all round


def _wrapped_x(net, xyz, axis):
    """The x a point would have in the picture when it is wrapped round the vertical axis: the angle
    from the front is turned back toward the front (the back mirrors it), then eased, so the front
    keeps close to the picture and the sides still get some of it instead of one smeared pixel."""
    cx, cy, k = axis
    dx = net.math('SUBTRACT', xyz.outputs['X'], cx)
    dy = net.math('DIVIDE', net.math('SUBTRACT', xyz.outputs['Y'], cy), k)
    phi = net.math('ARCTAN2', dx, net.math('MULTIPLY', dy, -1.0))          # 0 in front, +-pi behind
    a = net.math('ABSOLUTE', phi)
    folded = net.math('MULTIPLY', net.math('SIGN', phi), net.math('MINIMUM', a, net.math('SUBTRACT', math.pi, a)))
    eased = net.math('DIVIDE', net.math('SINE', net.math('MULTIPLY', folded, WRAP)), math.sin(WRAP * math.pi / 2))
    rho = net.math('SQRT', net.math('ADD', net.math('MULTIPLY', dx, dx), net.math('MULTIPLY', dy, dy)))
    return net.math('ADD', net.math('MULTIPLY', rho, eased), cx)


def _wear_network(m, span, axis, projections=(), present=WEAR):
    """Build the wear patterns in m's node tree; returns {'out': fn(pass)} that routes color, roughness
    or metallic into an Emission shader for baking."""
    net = _Net(m)
    bsdf = next(x for x in net.n if x.type == 'BSDF_PRINCIPLED')
    out = next(x for x in net.n if x.type == 'OUTPUT_MATERIAL')
    base_rough = bsdf.inputs['Roughness'].default_value
    base_metal = bsdf.inputs['Metallic'].default_value
    col = net.node('ShaderNodeVertexColor')
    col.layer_name = 'Col'
    color = col.outputs['Color']
    rough = base_rough
    metal = base_metal

    texco = net.node('ShaderNodeTexCoord')
    coords = texco.outputs['Object']
    s = 1.0 / span            # patterns scale with the model, so a dagger and a door both look worn

    # projected pictures: placed by the recipe's own coordinates (fx_pos), faded on faces turned away
    height = 0.0
    if projections:
        pos = net.node('ShaderNodeAttribute')
        pos.attribute_type = 'GEOMETRY'
        pos.attribute_name = 'fx_pos'
        xyz = net.node('ShaderNodeSeparateXYZ')
        net.set(xyz.inputs[0], pos.outputs['Vector'])
        nrm = net.node('ShaderNodeSeparateXYZ')
        net.set(nrm.inputs[0], texco.outputs['Normal'])
        which = net.attr('fx_proj')
        for k, p in enumerate(projections):
            pic = p['picture']
            w, h = pic.size
            x0, y0, x1, y1 = p['px']
            u0, z0, u1, z1 = p['to']
            xs = xyz.outputs['X']
            if p['sides'] == 'wrap':
                xs = _wrapped_x(net, xyz, p['axis'])
            # model (x, z) -> picture pixel (y down), turned back by the part's angle -> image UV (v up)
            pu = net.math('ADD', net.math('MULTIPLY', net.math('SUBTRACT', xs, u0), (x1 - x0) / (u1 - u0)), x0)
            pv = net.math('ADD', net.math('MULTIPLY', net.math('SUBTRACT', xyz.outputs['Z'], z0), (y1 - y0) / (z1 - z0)), y0)
            if p.get('warp'):    # the part's square place -> its own four-cornered face in the picture
                hm = p['warp']
                den = net.math('ADD', net.math('ADD', net.math('MULTIPLY', pu, hm[6]), net.math('MULTIPLY', pv, hm[7])), hm[8])
                nu = net.math('ADD', net.math('ADD', net.math('MULTIPLY', pu, hm[0]), net.math('MULTIPLY', pv, hm[1])), hm[2])
                nv = net.math('ADD', net.math('ADD', net.math('MULTIPLY', pu, hm[3]), net.math('MULTIPLY', pv, hm[4])), hm[5])
                pu, pv = net.math('DIVIDE', nu, den), net.math('DIVIDE', nv, den)
            elif p['angle']:
                cxp, cyp = p.get('pivot') or ((x0 + x1) / 2, (y0 + y1) / 2)
                c, sn = math.cos(math.radians(p['angle'])), math.sin(math.radians(p['angle']))
                du, dv = net.math('SUBTRACT', pu, cxp), net.math('SUBTRACT', pv, cyp)
                pu = net.math('ADD', net.math('ADD', net.math('MULTIPLY', du, c), net.math('MULTIPLY', dv, sn)), cxp)
                pv = net.math('ADD', net.math('SUBTRACT', net.math('MULTIPLY', dv, c), net.math('MULTIPLY', du, sn)), cyp)
            uv = net.node('ShaderNodeCombineXYZ')
            net.set(uv.inputs['X'], net.math('MULTIPLY', pu, 1.0 / w))
            net.set(uv.inputs['Y'], net.math('SUBTRACT', 1.0, net.math('MULTIPLY', pv, 1.0 / h)))
            tex = net.node('ShaderNodeTexImage')
            tex.image = pic
            tex.extension = 'CLIP'
            tex.interpolation = 'Cubic'
            net.set(tex.inputs['Vector'], uv.outputs['Vector'])
            toward = net.math('MULTIPLY', nrm.outputs['Y'], -1.0)
            if p['sides'] == 'both':
                toward = net.math('ABSOLUTE', nrm.outputs['Y'])
            face = net.ramp(toward, p['facing'], min(1.0, p['facing'] + 0.25))
            if p['sides'] == 'wrap':
                face = 1.0
            cmp = net.node('ShaderNodeMath')
            cmp.operation = 'COMPARE'
            net.set(cmp.inputs[0], which)
            cmp.inputs[1].default_value = float(k + 1)
            cmp.inputs[2].default_value = 0.5
            here = cmp.outputs[0]
            mask = net.math('MULTIPLY', net.math('MULTIPLY', here, face), tex.outputs['Alpha'])
            color = net.mix(color, tex.outputs['Color'], mask)
            if p['depth'] > 0:     # height in meters: the fine detail, +-depth/2 around the surface
                hmap = net.node('ShaderNodeTexImage')
                hmap.image = p['height']
                hmap.extension = 'CLIP'
                hmap.interpolation = 'Cubic'
                net.set(hmap.inputs['Vector'], uv.outputs['Vector'])
                hv = net.math('MULTIPLY', net.math('SUBTRACT', hmap.outputs['Color'], 0.5), p['depth'])
                height = net.math('ADD', height, net.math('MULTIPLY', hv, mask))

    def scaled(vec):
        nd = net.node('ShaderNodeVectorMath')
        nd.operation = 'MULTIPLY'
        net.set(nd.inputs[0], coords)
        nd.inputs[1].default_value = vec
        return nd.outputs[0]

    def noise(vec, scale, detail=4.0, roughness=0.55):
        nd = net.node('ShaderNodeTexNoise', Scale=scale, Detail=detail, Roughness=roughness)
        net.set(nd.inputs['Vector'], vec)
        return nd.outputs['Fac']

    # only the kinds of wear this mesh uses are built: AO and bevel trace rays and cost bake time
    amounts = {k: net.attr(PREFIX + k) for k in present}
    blotch = noise(scaled((s, s, s)), 6.0, 8.0, 0.65)     # large uneven patches for rust and dirt
    color, rough, metal = _wear(net, amounts, color, rough, metal, base_rough, blotch, coords, scaled, noise,
                                s, span, axis)

    rough = net.math('MAXIMUM', net.math('MINIMUM', rough, 1.0), 0.04)
    return _router(net, bsdf, out, color, rough, metal, height, span)


def _wear(net, amounts, color, rough, metal, base_rough, blotch, coords, scaled, noise, s, span, axis):
    """The wear patterns, each only when the mesh uses it. Returns (color, roughness, metallic)."""
    white = (1, 1, 1, 1)
    if 'brushed' in amounts:   # fine streaks along the long axis
        stretch = [s * 220.0] * 3
        stretch[axis] = s * 4.0
        streak = noise(scaled(tuple(stretch)), 1.0, 2.0, 0.5)
        brushed = amounts['brushed']
        rough = net.math('ADD', rough, net.math('MULTIPLY', net.math('SUBTRACT', streak, 0.5),
                                                net.math('MULTIPLY', brushed, 0.35)))
        color = net.mix(color, net.mix(color, white, 0.12), net.math('MULTIPLY', streak, brushed))

    if 'grain' in amounts:     # wood: fine dark lines and broader bands along each part's own long side
        along = net.attr(PREFIX + 'grainaxis')
        pick = (net.math('LESS_THAN', along, 0.5), None, net.math('GREATER_THAN', along, 1.5))
        pick = (pick[0], net.math('SUBTRACT', net.math('SUBTRACT', 1.0, pick[0]), pick[2]), pick[2])
        lines = bands = None
        for i in range(3):
            fine = [s * 260.0] * 3
            fine[i] = s * 3.0
            broad = [s * 45.0] * 3
            broad[i] = s * 1.2
            ln = net.math('MULTIPLY', noise(scaled(tuple(fine)), 1.0, 6.0, 0.62), pick[i])
            bd = net.math('MULTIPLY', noise(scaled(tuple(broad)), 1.0, 3.0, 0.5), pick[i])
            lines = ln if lines is None else net.math('ADD', lines, ln)
            bands = bd if bands is None else net.math('ADD', bands, bd)
        amt = amounts['grain']
        dark = net.mix(color, (0.0, 0.0, 0.0, 1.0), 0.45)
        color = net.mix(color, dark, net.math('MULTIPLY', net.ramp(lines, 0.5, 0.68), amt, clamp=True))
        color = net.mix(color, net.mix(color, (0.0, 0.0, 0.0, 1.0), 0.25),
                        net.math('MULTIPLY', net.ramp(bands, 0.4, 0.65), amt, clamp=True))
        rough = net.math('ADD', rough, net.math('MULTIPLY', net.ramp(lines, 0.5, 0.68), net.math('MULTIPLY', amt, 0.06)))

    if 'scratches' in amounts:
        # long thin strokes in a few directions. Each set is voronoi stretched hard along one turned axis,
        # so its cell edges become long near-parallel lines; a noise mask keeps only pieces of them.
        lines = None
        for k, (rot, sc) in enumerate((((0.3, 0.2, 0.5), 22.0), ((-0.4, 0.6, -0.9), 17.0),
                                       ((1.1, -0.3, 2.0), 27.0))):
            mp = net.node('ShaderNodeMapping')
            net.set(mp.inputs['Vector'], coords)
            mp.inputs['Rotation'].default_value = rot
            mp.inputs['Scale'].default_value = (s * sc * 0.025, s * sc, s * sc)
            mp.inputs['Location'].default_value = (k * 3.7, k * 1.9, k * 5.3)
            vor = net.node('ShaderNodeTexVoronoi')
            vor.feature = 'DISTANCE_TO_EDGE'
            net.set(vor.inputs['Vector'], mp.outputs['Vector'])
            vor.inputs['Scale'].default_value = 1.0
            line = net.math('SUBTRACT', 1.0, net.ramp(vor.outputs['Distance'], 0.0, 0.018))
            keep = noise(scaled((s * 5 * (k + 1),) * 3), 1.0, 2.0)
            line = net.math('MULTIPLY', line, net.ramp(keep, 0.52, 0.6))
            lines = line if lines is None else net.math('MAXIMUM', lines, line)
        scratch = net.math('MULTIPLY', lines, amounts['scratches'], clamp=True)
        color = net.mix(color, net.mix(color, white, 0.35), scratch)
        rough = net.mix(rough, 0.6, scratch, 'FLOAT')

    if 'edges' in amounts:
        # where a rounded (bevel) normal turns away from the face's own normal, the surface is at a corner;
        # works on low-poly shapes, where Pointiness calls every vertex a corner
        geo = net.node('ShaderNodeNewGeometry')
        bevel = net.node('ShaderNodeBevel', Radius=span * 0.012)
        bevel.samples = 6
        dot = net.node('ShaderNodeVectorMath')
        dot.operation = 'DOT_PRODUCT'
        net.set(dot.inputs[0], bevel.outputs['Normal'])
        net.set(dot.inputs[1], geo.outputs['True Normal'])
        edge = net.ramp(net.math('SUBTRACT', 1.0, dot.outputs['Value']), 0.01, 0.08)
        edge = net.math('MULTIPLY', net.math('MULTIPLY', edge, net.ramp(blotch, 0.3, 0.6)), amounts['edges'],
                        clamp=True)
        color = net.mix(color, net.mix(color, white, 0.3), edge)
        rough = net.mix(rough, net.math('MULTIPLY', base_rough, 0.6), edge, 'FLOAT')

    if 'rust' in amounts:      # patches that eat in from the blotch noise; rust is not metal
        rust_amt = amounts['rust']
        # the blotch noise sits around 0.5; the threshold slides with the amount so the covered share
        # grows about in step with it (0.25 a few spots, 0.5 clear patches, 1.0 nearly all)
        rust = net.ramp(net.math('ADD', blotch, net.math('MULTIPLY', rust_amt, 0.14)), 0.615, 0.64)
        rust = net.math('MULTIPLY', rust, net.math('GREATER_THAN', rust_amt, 0.001))
        tone = noise(scaled((s * 25,) * 3), 1.0, 3.0)
        rust_col = net.mix((*RUST_DARK, 1), (*RUST_LIGHT, 1), tone)
        color = net.mix(color, rust_col, rust)
        rough = net.mix(rough, 0.92, rust, 'FLOAT')
        metal = net.mix(metal, 0.0, rust, 'FLOAT')

    if 'dirt' in amounts:      # settles in cavities (ambient occlusion) and in patches
        ao = net.node('ShaderNodeAmbientOcclusion', Distance=span * 0.08)
        ao.samples = 8
        cavity = net.math('SUBTRACT', 1.0, ao.outputs['AO'])
        grime = net.math('ADD', net.math('MULTIPLY', cavity, 1.6),
                         net.math('MULTIPLY', net.math('SUBTRACT', blotch, 0.45), 1.2))
        dirt = net.math('MULTIPLY', net.ramp(grime, 0.05, 0.6), amounts['dirt'], clamp=True)
        color = net.mix(color, net.mix(color, (*DIRT, 1), 0.75), dirt)
        rough = net.mix(rough, 0.95, dirt, 'FLOAT')
    return color, rough, metal


def _router(net, bsdf, out, color, rough, metal, height, span):
    """Returns {'out': fn(pass)}: routes color, roughness or metallic into an Emission shader for an EMIT
    bake, or the (bumped) BSDF for the normal bake."""
    emit = net.node('ShaderNodeEmission', Strength=1.0)
    values = {'color': color, 'roughness': rough, 'metallic': metal}
    if not isinstance(height, float):
        bump = net.node('ShaderNodeBump', Strength=1.0, Distance=1.0)     # the height is in meters
        net.set(bump.inputs['Height'], height)
        net.set(bsdf.inputs['Normal'], bump.outputs['Normal'])

    def route(k):
        if k == 'normal':          # the normal bake reads the BSDF's shading normal (bumped)
            net.l.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
            return
        v = values[k]
        if not (hasattr(v, 'is_output') or hasattr(v, 'links')):
            emit.inputs['Color'].default_value = (v, v, v, 1.0)
            for lk in list(emit.inputs['Color'].links):
                net.l.remove(lk)
        else:
            net.l.new(v, emit.inputs['Color'])
        net.l.new(emit.outputs['Emission'], out.inputs['Surface'])

    return {'out': route}


def _final_material(m, images):
    """Throw away the bake network; leave a plain Principled BSDF reading the baked images."""
    nt = m.node_tree
    old = next(x for x in nt.nodes if x.type == 'BSDF_PRINCIPLED')
    kept = ('Emission Color', 'Emission Strength', 'Transmission Weight', 'IOR')
    keep = {k: old.inputs[k].default_value[:] if hasattr(old.inputs[k].default_value, '__len__')
            else old.inputs[k].default_value for k in kept}
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    uv = nt.nodes.new('ShaderNodeUVMap')
    uv.uv_map = 'UVMap'
    for k, sock in (('color', 'Base Color'), ('roughness', 'Roughness'), ('metallic', 'Metallic')):
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = images[k]
        nt.links.new(uv.outputs['UV'], tex.inputs['Vector'])
        nt.links.new(tex.outputs['Color'], bsdf.inputs[sock])
    if 'normal' in images:
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = images['normal']
        nt.links.new(uv.outputs['UV'], tex.inputs['Vector'])
        nm = nt.nodes.new('ShaderNodeNormalMap')
        nm.uv_map = 'UVMap'
        nt.links.new(tex.outputs['Color'], nm.inputs['Color'])
        nt.links.new(nm.outputs['Normal'], bsdf.inputs['Normal'])
    for k in kept:
        bsdf.inputs[k].default_value = keep[k]
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
