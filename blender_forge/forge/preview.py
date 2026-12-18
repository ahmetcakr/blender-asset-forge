"""Preview sheet: four views of the model in one PNG, so an agent (or a person) can look at it.

Layout (each tile `size` px):
    top-left: front (orthographic) with a 1.8 m human figure for scale
    top-right: right side (orthographic) with the same figure
    bottom-left: front-left 3/4 close-up (perspective)
    bottom-right: back-right 3/4 close-up (perspective)
The ground is a 1 m checkerboard. Workbench renders, so it is fast and needs no GPU setup.
"""

import math
import os
import tempfile

import bpy
import numpy as np
from mathutils import Vector

from .measure import world_bounds
from .mesh import Mesh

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


def render_sheet(objects, out_path, size=512, human=True):
    """Render the four-view sheet of `objects` to out_path (PNG). Returns the path."""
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
    for name, d in (('front34', Vector((-1.0, -1.35, 0.8))), ('back34', Vector((1.1, 1.3, 0.65)))):
        cam.location = center + d.normalized() * dist
        _aim(cam, center)
        shot(name)

    for o in (fig_front, fig_side, ground, cam):
        if o is not None:
            bpy.data.objects.remove(o, do_unlink=True)

    tiles = []
    for p in paths:
        img = bpy.data.images.load(p)
        a = np.empty(size * size * 4, dtype=np.float32)
        img.pixels.foreach_get(a)
        tiles.append(a.reshape(size, size, 4))
        bpy.data.images.remove(img)
        os.remove(p)
    os.rmdir(tmp)
    for t in tiles:  # thin dark frame around each tile
        t[:2, :, :3] = t[-2:, :, :3] = t[:, :2, :3] = t[:, -2:, :3] = 0.1
    top_row = np.concatenate([tiles[0], tiles[1]], axis=1)
    bottom_row = np.concatenate([tiles[2], tiles[3]], axis=1)
    sheet = np.concatenate([bottom_row, top_row], axis=0)  # Blender images start at the bottom row

    img = bpy.data.images.new('forge_sheet', size * 2, size * 2, alpha=False)
    img.pixels.foreach_set(sheet.ravel())
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    img.filepath_raw = out_path
    img.file_format = 'PNG'
    img.save()
    bpy.data.images.remove(img)
    return out_path
