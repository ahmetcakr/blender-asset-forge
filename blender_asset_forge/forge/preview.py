"""Preview sheet: six views of the model in one PNG, so an agent (or a person) can look at it.

Layout (3 x 2 tiles, each `size` px):
    top row:    front (orthographic) with a 1.8 m figure | right side (orthographic) with the
                figure | from above, like a game camera (perspective)
    bottom row: front-left 3/4 | back-right 3/4 | close-up of the focus points (perspective)
The close-up shows META['focus'] (up to four points, then in a 2 x 2 grid) or, by default, the
top quarter of the model (a character's head). The ground is a 1 m checkerboard. Matte models
render with Workbench (fast, outlined); models with metal, gloss or glow render with EEVEE under
a studio HDRI, so reflections and light show.
"""

import math
import os
import tempfile

import bpy
import numpy as np
from mathutils import Vector

from .measure import world_bounds
from .mesh import Mesh


def use_eevee(scene):
    """Render with EEVEE. Blender 4.2 to 4.4 call it BLENDER_EEVEE_NEXT, other versions BLENDER_EEVEE."""
    try:
        scene.render.engine = 'BLENDER_EEVEE'
    except TypeError:
        scene.render.engine = 'BLENDER_EEVEE_NEXT'

HUMAN_HEIGHT = 1.8
BACKGROUND = (0.62, 0.64, 0.67)


def _helper_material(name, hex_color):
    """Plain material for the figure and ground, so they look the same in texture color mode."""
    from .color import linear
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = linear(hex_color)
    m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Base Color'].default_value = linear(hex_color)
    bsdf.inputs['Roughness'].default_value = 0.85
    if not any(n.type == 'VERTEX_COLOR' for n in m.node_tree.nodes):   # checkerboard in the PBR look
        vc = m.node_tree.nodes.new('ShaderNodeVertexColor')
        vc.layer_name = 'Col'
        m.node_tree.links.new(vc.outputs['Color'], bsdf.inputs['Base Color'])
    return m


def _use(obj, material):
    obj.data.materials.clear()
    obj.data.materials.append(material)
    return obj


def _human(name):
    """A plain 1.8 m figure facing -Y, feet at z=0, centered on x=y=0."""
    m = Mesh(name)
    c = '#7d8796'
    m.box((0.13, 0.16, 0.86), at=(-0.1, 0, 0), color=c, anchor='base')
    m.box((0.13, 0.16, 0.86), at=(0.1, 0, 0), color=c, anchor='base')
    m.box((0.42, 0.22, 0.62), at=(0, 0, 0.86), color=c, anchor='base')
    m.box((0.1, 0.12, 0.64), at=(-0.27, 0, 0.82), color=c, anchor='base')
    m.box((0.1, 0.12, 0.64), at=(0.27, 0, 0.82), color=c, anchor='base')
    m.box((0.1, 0.1, 0.06), at=(0, 0, 1.48), color=c, anchor='base')
    m.sphere(0.13, at=(0, 0, 1.66), scale=(0.95, 1.05, 1.08), color=c, subdiv=2)
    return _use(m.done(), _helper_material('forge_helper_figure', c))


def _ground(lo, hi, z):
    """1 m checkerboard covering lo..hi (x, y) with a margin."""
    m = Mesh('forge_ground')
    x0, x1 = math.floor(lo.x) - 2, math.ceil(hi.x) + 2
    y0, y1 = math.floor(lo.y) - 2, math.ceil(hi.y) + 2
    for i in range(x0, x1):
        for j in range(y0, y1):
            col = '#d4d6d9' if (i + j) % 2 else '#c6c9cd'
            m.box((1.0, 1.0, 0.01), at=(i + 0.5, j + 0.5, z - 0.01), color=col, anchor='base')
    return _use(m.done(), _helper_material('forge_helper_ground', '#cdd0d3'))


def _color_source(objects):
    """What the model's color comes from: image textures, vertex colors or plain materials."""
    meshes = [o for o in objects if o.type == 'MESH']
    for o in meshes:
        for m in o.data.materials:
            if m and m.use_nodes and any(n.type == 'TEX_IMAGE' and n.image for n in m.node_tree.nodes):
                return 'TEXTURE'
    if any(o.data.color_attributes for o in meshes):
        return 'VERTEX'
    return 'MATERIAL'


def _setup_render(size, color_type):
    s = bpy.context.scene
    s.render.engine = 'BLENDER_WORKBENCH'
    s.render.resolution_x = s.render.resolution_y = size
    s.render.resolution_percentage = 100
    s.render.film_transparent = False
    s.render.image_settings.file_format = 'PNG'
    s.view_settings.view_transform = 'Standard'
    sh = s.display.shading
    sh.light = 'STUDIO'
    sh.color_type = color_type
    sh.show_cavity = True
    sh.cavity_type = 'BOTH'
    sh.show_shadows = True
    sh.shadow_intensity = 0.35
    sh.show_object_outline = True
    sh.object_outline_color = (0.08, 0.08, 0.1)
    if s.world is None:
        s.world = bpy.data.worlds.new('forge_world')
    s.world.color = BACKGROUND
    s.display.render_aa = '8'


def _wants_pbr(objects):
    """Does the model have metal, gloss or glow that only a PBR render shows?"""
    for o in objects:
        if o.type != 'MESH':
            continue
        for m in o.data.materials:
            if not (m and m.use_nodes):
                continue
            for n in m.node_tree.nodes:
                if n.type != 'BSDF_PRINCIPLED':
                    continue
                ins = n.inputs
                if (ins['Metallic'].default_value > 0.05 or ins['Metallic'].is_linked
                        or ins['Roughness'].default_value < 0.5
                        or ins['Emission Strength'].default_value > 0.0):
                    return True
    return False


def _setup_eevee(size):
    """PBR look: a CC0 interior HDRI (bundled with Blender; FORGE_HDRI picks another) lights and reflects, the background
    stays the plain preview grey, and a sun gives shadows. Returns objects to remove after."""
    s = bpy.context.scene
    use_eevee(s)
    s.render.resolution_x = s.render.resolution_y = size
    s.render.resolution_percentage = 100
    s.render.film_transparent = False
    s.render.image_settings.file_format = 'PNG'
    s.view_settings.view_transform = 'AgX'     # bright glow keeps its hue instead of clipping white
    s.view_settings.look = 'None'
    s.view_settings.exposure = 0.0
    s.eevee.taa_render_samples = 16
    world = bpy.data.worlds.new('forge_preview_world')
    if not world.node_tree:
        world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputWorld')
    env = nt.nodes.new('ShaderNodeTexEnvironment')
    hdri = os.path.join(bpy.utils.system_resource('DATAFILES', path='studiolights/world'),
                        os.environ.get('FORGE_HDRI', 'interior.exr'))
    env.image = bpy.data.images.load(hdri, check_existing=True)
    light = nt.nodes.new('ShaderNodeBackground')
    light.inputs['Strength'].default_value = 0.8
    plain = nt.nodes.new('ShaderNodeBackground')
    plain.inputs['Color'].default_value = (*BACKGROUND, 1.0)
    path = nt.nodes.new('ShaderNodeLightPath')
    mix = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(env.outputs['Color'], light.inputs['Color'])
    nt.links.new(path.outputs['Is Camera Ray'], mix.inputs['Fac'])
    nt.links.new(light.outputs['Background'], mix.inputs[1])
    nt.links.new(plain.outputs['Background'], mix.inputs[2])
    nt.links.new(mix.outputs['Shader'], out.inputs['Surface'])
    old_world = s.world
    s.world = world
    sun = bpy.data.objects.new('forge_sun', bpy.data.lights.new('forge_sun', 'SUN'))
    sun.data.energy = 1.6
    sun.data.angle = math.radians(8)
    sun.rotation_euler = (math.radians(50), math.radians(-25), math.radians(-30))
    s.collection.objects.link(sun)
    return [sun], (old_world, world)


def _camera():
    cam = bpy.data.objects.new('forge_camera', bpy.data.cameras.new('forge_camera'))
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    return cam


def _aim(cam, target):
    cam.rotation_euler = (target - cam.location).to_track_quat('-Z', 'Y').to_euler()


def layout(objects):
    """Place several models side by side along X (only for the preview; export happens first)."""
    meshes = [o for o in objects if o.type == 'MESH' and o.parent is None]
    if len(meshes) < 2:
        return
    sizes = []
    for o in meshes:
        lo, hi = world_bounds([o])
        sizes.append((o, lo, hi))
    gap = max(0.3, 0.25 * max((hi - lo).x for _, lo, hi in sizes))
    x = 0.0
    for o, lo, hi in sizes:
        o.location.x += x - lo.x
        x += (hi - lo).x + gap
    shift = x / 2
    for o, _, _ in sizes:
        o.location.x -= shift
    bpy.context.view_layer.update()


def _world_points(objects):
    from .measure import _Evaluated
    pts = []
    for o in objects:
        if o.type == 'MESH':
            mw = o.matrix_world
            with _Evaluated(o) as me:
                pts.extend(mw @ v.co for v in me.vertices)
    return pts


def _default_focus(objects, lo, hi):
    """The top quarter of the model: a character's head and shoulders, a barrel's rim."""
    dims = hi - lo
    band = [p for p in _world_points(objects) if p.z >= hi.z - 0.25 * dims.z]
    if not band:
        return [((lo + hi) / 2, max(dims.length / 2, 0.05))]
    blo = Vector((min(p.x for p in band), min(p.y for p in band), min(p.z for p in band)))
    bhi = Vector((max(p.x for p in band), max(p.y for p in band), max(p.z for p in band)))
    return [((blo + bhi) / 2, max((bhi - blo).length / 2, 0.08 * dims.length, 0.03))]


def parse_focus(spec, shift=None):
    """META['focus'] -> [(Vector, radius)]: items are (x, y, z, radius) or {'at': (x, y, z),
    'size': radius}, in the recipe's coordinates; `shift` is what set_origin moved the model by."""
    out = []
    for item in (spec or [])[:4]:
        if isinstance(item, dict):
            at, r = item['at'], item.get('size', 0.15)
        else:
            at, r = item[:3], (item[3] if len(item) > 3 else 0.15)
        v = Vector(at)
        if shift is not None:
            v -= shift
        out.append((v, max(float(r), 0.01)))
    return out


def match_reference(objects, shift, size=512):
    """Lay an orthographic front render of the model over META['reference'] in its mapping.

    Returns (stats, tiles, masks): stats = {'iou', 'model_in_ref', 'ref_in_model', 'offset_px'},
    where offset_px is how far the model's silhouette center sits from the picture's (picture
    pixels, +x right, +y down); tiles = (overlay, diff) size x size RGBA arrays, bottom row first;
    masks = (picture, model) boolean arrays over the picture, row 0 at the top. None when there is
    no reference mapping."""
    from . import reference
    spec = reference.SPEC
    if not spec or 'px' not in spec or 'to' not in spec:
        return None
    m = reference.mapping(None, None, 'reference')
    pic = reference.pixels(reference.path(None, 'reference'))
    H, W = pic.shape[:2]
    sx = shift.x if shift is not None else 0.0
    sz = shift.z if shift is not None else 0.0
    (ua, za), (ub, zb) = reference.to_model(0, 0, m), reference.to_model(W, H, m)
    ulo, uhi, zlo, zhi = min(ua, ub) - sx, max(ua, ub) - sx, min(za, zb) - sz, max(za, zb) - sz
    flip_x, flip_y = ub < ua, zb > za     # picture x grows with -X, or picture y grows with +Z
    rx, ry = (size, max(2, round(size * H / W))) if W >= H else (max(2, round(size * W / H)), size)
    b = world_bounds(objects)
    s = bpy.context.scene
    _setup_render(size, _color_source(objects))
    s.render.resolution_x, s.render.resolution_y = rx, ry
    s.render.film_transparent = True
    s.display.shading.show_shadows = False
    cam = _camera()
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = max(uhi - ulo, zhi - zlo)
    cam.data.clip_start = 0.01
    cam.data.clip_end = 1000
    cam.location = ((ulo + uhi) / 2, (b[0].y if b else 0) - 50, (zlo + zhi) / 2)
    cam.rotation_euler = (math.radians(90), 0, 0)
    tmp = tempfile.mkdtemp(prefix='forge_match_')
    p = os.path.join(tmp, 'front.png')
    s.render.filepath = p
    try:
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(p)
        a = np.empty(rx * ry * 4, dtype=np.float32)
        img.pixels.foreach_get(a)
        bpy.data.images.remove(img)
    finally:
        bpy.data.objects.remove(cam, do_unlink=True)
        s.render.film_transparent = False
        if os.path.exists(p):
            os.remove(p)
        os.rmdir(tmp)
    model = a.reshape(ry, rx, 4)[::-1]            # row 0 at the top, like the picture
    if flip_x:
        model = model[:, ::-1]
    if flip_y:
        model = model[::-1]
    # the picture, sampled at the render's pixel centers
    ys = np.minimum(((np.arange(ry) + 0.5) * H / ry).astype(int), H - 1)
    xs = np.minimum(((np.arange(rx) + 0.5) * W / rx).astype(int), W - 1)
    ref = pic[ys][:, xs]
    # filled in from the border: dark eye sockets or shadows inside the object stay the object
    rmask = reference.object_mask(ref) > 0.5
    mmask = model[..., 3] > 0.5
    both = (rmask & mmask).sum()
    nm, nr = mmask.sum(), rmask.sum()
    union = (rmask | mmask).sum()

    def center(mask):
        yy, xx = np.nonzero(mask)
        return (xx.mean() + 0.5) * W / rx, (yy.mean() + 0.5) * H / ry

    stats = {'iou': round(float(both / union), 3) if union else 0.0,
             'model_in_ref': round(float(both / nm), 3) if nm else 0.0,
             'ref_in_model': round(float(both / nr), 3) if nr else 0.0}
    if nm and nr:
        (mx, my), (px_, py_) = center(mmask), center(rmask)
        stats['offset_px'] = [round(float(mx - px_), 1), round(float(my - py_), 1)]

    # overlay: the picture with the model's outline drawn on it (and a light tint inside)
    bg = np.array(BACKGROUND, dtype=np.float32)
    over = ref[..., :3] * ref[..., 3:4] + bg * (1 - ref[..., 3:4])
    over = np.where(mmask[..., None], over * 0.8 + np.array((1.0, 0.55, 0.1), dtype=np.float32) * 0.2, over)
    grow = mmask.copy()
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
        grow |= np.roll(np.roll(mmask, dy, 0), dx, 1)
    shrink = mmask.copy()
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        shrink &= np.roll(np.roll(mmask, dy, 0), dx, 1)
    over[grow & ~shrink] = (1.0, 0.35, 0.05)
    # diff: grey both, red model only, blue picture only
    diff = np.empty((ry, rx, 3), dtype=np.float32)
    diff[:] = bg * 0.9
    diff[rmask & mmask] = (0.55, 0.55, 0.55)
    diff[mmask & ~rmask] = (0.85, 0.2, 0.15)
    diff[rmask & ~mmask] = (0.2, 0.4, 0.9)

    def tile(rgb):
        t = np.ones((size, size, 4), dtype=np.float32)
        t[..., :3] = BACKGROUND
        oy, ox = (size - ry) // 2, (size - rx) // 2
        t[oy:oy + ry, ox:ox + rx, :3] = rgb
        return t[::-1].copy()                   # Blender rows start at the bottom
    return stats, (tile(over), tile(diff)), (rmask, mmask)


def render_sheet(objects, out_path, size=512, human=True, focus=None, look='auto', overlay=None):
    """Render the six-view sheet of `objects` to out_path (PNG). Returns the path.

    focus: [(Vector, radius)] for the close-up tile (see parse_focus); None = top quarter.
    look: 'auto' (PBR with reflections when the model has metal, gloss or glow, else the fast
    flat look), 'pbr' or 'flat'.
    overlay: the two tiles from match_reference(); they become a fourth column (the model's
    outline in orange on the reference picture on top, silhouette difference below).
    """
    b = world_bounds(objects)
    if b is None:
        raise ValueError('nothing to preview: no mesh vertices')
    color_type = _color_source(objects)
    lo, hi = b
    dims = hi - lo
    center = (lo + hi) / 2
    floor = min(lo.z, 0.0)

    fig_front = fig_side = None
    if human:
        fig_front = _human('forge_human_front')
        fig_front.location = (lo.x - 0.45, center.y, floor)
        fig_side = _human('forge_human_side')
        fig_side.location = (center.x, hi.y + 0.45, floor)
        fig_side.rotation_euler = (0, 0, math.radians(90))
    glo = Vector((min(lo.x - 1.0, lo.x), lo.y - 1.0, floor))
    ghi = Vector((hi.x, hi.y + 1.0, hi.z))
    ground = _ground(glo, ghi, floor)
    bpy.context.view_layer.update()

    pbr = look == 'pbr' or (look == 'auto' and _wants_pbr(objects))
    extra, worlds = [], None
    if pbr:
        extra, worlds = _setup_eevee(size)
    else:
        _setup_render(size, color_type)
    cam = _camera()
    tmp = tempfile.mkdtemp(prefix='forge_preview_')
    paths = []

    def show(front, side):
        if fig_front:
            fig_front.hide_render = not front
        if fig_side:
            fig_side.hide_render = not side

    def shot(name):
        p = os.path.join(tmp, name + '.png')
        bpy.context.scene.render.filepath = p
        bpy.ops.render.render(write_still=True)
        paths.append(p)

    # Orthographic views: model plus the figure, ground at the bottom.
    top = max(hi.z, floor + (HUMAN_HEIGHT if human else 0))
    cam.data.type = 'ORTHO'
    cam.data.clip_start = 0.01
    cam.data.clip_end = 1000

    # front: looking +Y
    show(True, False)
    xmin = lo.x - 0.85 if human else lo.x
    w, h = hi.x - xmin, top - floor
    cam.data.ortho_scale = max(w, h) * 1.15
    cam.location = ((xmin + hi.x) / 2, lo.y - 50, (floor + top) / 2)
    cam.rotation_euler = (math.radians(90), 0, 0)
    shot('front')

    # right side: looking -X
    show(False, True)
    ymax = hi.y + 0.85 if human else hi.y
    w = ymax - lo.y
    cam.data.ortho_scale = max(w, h) * 1.15
    cam.location = (hi.x + 50, (lo.y + ymax) / 2, (floor + top) / 2)
    cam.rotation_euler = (math.radians(90), 0, math.radians(90))
    shot('side')

    # Close-ups: model only.
    show(False, False)
    cam.data.type = 'PERSP'
    cam.data.angle = math.radians(35)
    radius = max(dims.length / 2, 0.05)
    dist = radius / math.sin(cam.data.angle / 2) * 1.05
    cam.data.clip_start = max(0.001, dist * 0.01)
    for name, d in (('front34', Vector((-1.0, -1.35, 0.8))), ('back34', Vector((1.1, 1.3, 0.65))),
                    ('above', Vector((-0.75, -1.1, 1.75)))):
        cam.location = center + d.normalized() * dist
        _aim(cam, center)
        shot(name)

    # Close-ups of the focus points: one per tile, two tall halves, or a 2 x 2 grid.
    # Two points get two tall half tiles side by side.
    points = focus or _default_focus(objects, lo, hi)
    sub = size if len(points) == 1 else size // 2
    tall = len(points) == 2
    rs = bpy.context.scene.render
    rs.resolution_x, rs.resolution_y = (sub, size) if tall else (sub, sub)
    half = math.atan(math.tan(cam.data.angle / 2) * (0.5 if tall else 1.0))  # narrower side
    look = Vector((-0.8, -1.3, 0.75)).normalized()
    for k, (at, r) in enumerate(points):
        d = r / math.sin(half) * 1.1
        cam.data.clip_start = max(0.001, d * 0.01)
        cam.location = at + look * d
        _aim(cam, at)
        shot(f'focus{k}')

    for o in (fig_front, fig_side, ground, cam, *extra):
        if o is not None:
            bpy.data.objects.remove(o, do_unlink=True)
    if worlds:
        bpy.context.scene.world = worlds[0]
        bpy.data.worlds.remove(worlds[1])

    def load(p):
        img = bpy.data.images.load(p)
        w, h = img.size
        a = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(a)
        bpy.data.images.remove(img)
        os.remove(p)
        return a.reshape(h, w, 4)

    def frame(t):  # thin dark frame around each tile
        t[:2, :, :3] = t[-2:, :, :3] = t[:, :2, :3] = t[:, -2:, :3] = 0.1
        return t

    views = [frame(load(p)) for p in paths[:5]]
    closeups = [frame(load(p)) for p in paths[5:]]
    os.rmdir(tmp)
    def pad(t):  # odd sizes: fill up to a full tile
        if t.shape[:2] == (size, size):
            return t
        full = np.ones((size, size, 4), dtype=np.float32)
        full[..., :3] = BACKGROUND
        full[:t.shape[0], :t.shape[1]] = t
        return full

    if len(closeups) == 1:
        detail = closeups[0]
    elif len(closeups) == 2:
        detail = pad(np.concatenate(closeups, axis=1))
    else:
        blank = np.ones((sub, sub, 4), dtype=np.float32)
        blank[..., :3] = BACKGROUND
        cells = closeups + [frame(blank.copy()) for _ in range(4 - len(closeups))]
        # Blender rows start at the bottom: first two points go in the upper half
        detail = pad(np.concatenate([np.concatenate(cells[2:4], axis=1), np.concatenate(cells[0:2], axis=1)], axis=0))
    front, side, front34, back34, above = views
    top = [front, side, above]
    bottom = [front34, back34, detail]
    if overlay is not None:
        top.append(frame(overlay[0].copy()))
        bottom.append(frame(overlay[1].copy()))
    top_row = np.concatenate(top, axis=1)
    bottom_row = np.concatenate(bottom, axis=1)
    sheet = np.concatenate([bottom_row, top_row], axis=0)  # Blender images start at the bottom row

    img = bpy.data.images.new('forge_sheet', size * len(top), size * 2, alpha=False)
    img.pixels.foreach_set(sheet.ravel())
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    img.filepath_raw = out_path
    img.file_format = 'PNG'
    img.save()
    bpy.data.images.remove(img)
    return out_path
