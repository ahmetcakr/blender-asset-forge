"""Beauty renders for sharing: a still of one or more models, or a turntable of one.

The models stand on a seamless studio sweep (a floor that curves up into a back wall, so there is
no horizon line), lit by a soft key light, a cool rim light and a dim HDRI. Glowing parts get a
bloom in the compositor. The camera stays put and the model turns, so the lights stay where they
are and highlights travel over the surface.
"""

import math
import os

import bpy
from mathutils import Vector

from . import color as _color
from .mesh import glass as _glass
from .measure import world_bounds
from .preview import use_eevee

BACKDROPS = {'dark': '#2b2f36', 'light': '#c9ccd1', 'warm': '#3a312b'}


def _hex(c):
    return tuple(_color.linear(c))[:3]


def _mesh_points(objects, limit=30000):
    """World-space vertices of the meshes (evaluated: modifiers and poses applied)."""
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    meshes = [o for o in objects if o.type == 'MESH']
    total = sum(len(o.data.vertices) for o in meshes) or 1
    step = max(1, total // limit)
    for o in meshes:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        vs = me.vertices
        pts += [mw @ vs[i].co for i in range(0, len(vs), step)]
        ev.to_mesh_clear()
    return pts


def _fit(points, direction, up, fov, margin=1.08, aspect=1.0):
    """Camera target and distance so every point fits the frame (width / height = aspect) seen
    along `direction`; `fov` is the horizontal angle."""
    right = direction.cross(up).normalized()
    upv = right.cross(direction).normalized()
    rs = [p.dot(right) for p in points]
    us = [p.dot(upv) for p in points]
    fs = [p.dot(direction) for p in points]
    center = right * ((min(rs) + max(rs)) / 2) + upv * ((min(us) + max(us)) / 2)
    cf = (min(fs) + max(fs)) / 2
    tx = math.tan(fov / 2) / margin
    ty = tx / aspect
    c_r, c_u = center.dot(right), center.dot(upv)
    dist = 0.0
    for r, u, fo in zip(rs, us, fs):
        dist = max(dist, abs(r - c_r) / tx - (fo - cf), abs(u - c_u) / ty - (fo - cf))
    return center + direction * cf, dist


def _material(name, rgb, roughness=0.85):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Base Color'].default_value = (*rgb, 1.0)
    bsdf.inputs['Roughness'].default_value = roughness
    return m


def _sweep(size, azimuth, rgb):
    """A floor that curves up into a back wall, facing the camera (turned by `azimuth`)."""
    back, bend, height, width, front = 2.0 * size, 5.0 * size, 12 * size, 40 * size, 30 * size
    prof = [(-front, 0.0), (back, 0.0)]
    for i in range(1, 13):
        a = math.pi / 2 * i / 12
        prof.append((back + bend * math.sin(a), bend * (1 - math.cos(a))))
    prof.append((back + bend, height))
    verts, faces = [], []
    for x in (-width / 2, width / 2):
        verts += [(x, y, z) for y, z in prof]
    n = len(prof)
    for i in range(n - 1):
        faces.append((i, i + 1, n + i + 1, n + i))
    me = bpy.data.meshes.new('forge_sweep')
    me.from_pydata(verts, [], faces)
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new('forge_sweep', me)
    ob.rotation_euler = (0, 0, -math.radians(azimuth))   # its back wall faces the camera
    ob.data.materials.append(_material('forge_sweep', rgb))
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _area(name, energy, size, location, target, rgb=(1, 1, 1)):
    light = bpy.data.lights.new(name, 'AREA')
    light.energy = energy
    light.size = size
    light.color = rgb
    ob = bpy.data.objects.new(name, light)
    ob.location = location
    ob.rotation_euler = (Vector(target) - Vector(location)).to_track_quat('-Z', 'Y').to_euler()
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _world(hdri, strength, rgb, detail=0.15):
    """Mostly an even grey light, with a little of the HDRI for something to see in reflections:
    an HDRI's bright top lights the floor far more than the wall, which draws a line on the sweep."""
    s = bpy.context.scene
    world = bpy.data.worlds.new('forge_showcase_world')
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputWorld')
    env = nt.nodes.new('ShaderNodeTexEnvironment')
    env.image = bpy.data.images.load(os.path.join(
        bpy.utils.system_resource('DATAFILES', path='studiolights/world'), hdri), check_existing=True)
    light = nt.nodes.new('ShaderNodeBackground')
    light.inputs['Strength'].default_value = strength
    plain = nt.nodes.new('ShaderNodeBackground')
    plain.inputs['Color'].default_value = (*rgb, 1.0)
    path = nt.nodes.new('ShaderNodeLightPath')
    mix = nt.nodes.new('ShaderNodeMixShader')
    even = nt.nodes.new('ShaderNodeMix')
    even.data_type = 'RGBA'
    even.inputs['Factor'].default_value = 1.0 - detail
    even.inputs['B'].default_value = (0.55, 0.56, 0.58, 1.0)
    nt.links.new(env.outputs['Color'], even.inputs['A'])
    nt.links.new(even.outputs['Result'], light.inputs['Color'])
    nt.links.new(path.outputs['Is Camera Ray'], mix.inputs['Fac'])
    nt.links.new(light.outputs['Background'], mix.inputs[1])
    nt.links.new(plain.outputs['Background'], mix.inputs[2])
    nt.links.new(mix.outputs['Shader'], out.inputs['Surface'])
    s.world = world


def _bloom(strength):
    """Glare (bloom) in the compositor, so glowing parts spill light. Skipped if the API differs."""
    s = bpy.context.scene
    try:
        ng = bpy.data.node_groups.new('forge_bloom', 'CompositorNodeTree')
        ng.interface.new_socket('Image', in_out='OUTPUT', socket_type='NodeSocketColor')
        rl = ng.nodes.new('CompositorNodeRLayers')
        glare = ng.nodes.new('CompositorNodeGlare')
        glare.inputs['Type'].default_value = 'Bloom'
        glare.inputs['Quality'].default_value = 'High'
        glare.inputs['Threshold'].default_value = 0.9
        glare.inputs['Strength'].default_value = strength
        glare.inputs['Size'].default_value = 0.6
        out = ng.nodes.new('NodeGroupOutput')
        ng.links.new(rl.outputs['Image'], glare.inputs['Image'])
        ng.links.new(glare.outputs['Image'], out.inputs[0])
        s.compositing_node_group = ng
        s.render.use_compositing = True
    except (AttributeError, KeyError, TypeError, RuntimeError) as e:
        print(f'forge: no bloom ({e})')


def _has_glow(objects):
    for o in objects:
        for slot in getattr(o, 'material_slots', []):
            if slot.material and slot.material.get('forge_kind') == 'glow':
                return True
            m = slot.material
            if m and m.use_nodes:
                for n in m.node_tree.nodes:
                    if n.type == 'BSDF_PRINCIPLED' and n.inputs['Emission Strength'].default_value > 0:
                        return True
    return False


def _split_glass(objects):
    """EEVEE draws an object with see-through material in a later layer, and it cannot see its own
    other parts through it (a candle inside a lantern). Glass faces become their own object here."""
    import bmesh
    for o in [x for x in objects if x.type == 'MESH']:
        glassy = set()
        for i, slot in enumerate(o.material_slots):
            m = slot.material
            bsdf = m and m.use_nodes and next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
            if bsdf and bsdf.inputs['Transmission Weight'].default_value > 0.5:
                _glass(m)    # imported glass: EEVEE only refracts when the material asks for it
                glassy.add(i)
        if not glassy or len(glassy) == len(o.material_slots):
            continue
        twin = o.copy()
        twin.data = o.data.copy()
        twin.name = o.name + '_glass'
        for c in o.users_collection:
            c.objects.link(twin)
        for ob, keep_glass in ((o, False), (twin, True)):
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if (f.material_index in glassy) != keep_glass],
                             context='FACES')
            bm.to_mesh(ob.data)
            bm.free()


def _cycles(samples):
    """Path tracing: true glass, glowing parts light what is around them. Uses a GPU when one works."""
    s = bpy.context.scene
    s.render.engine = 'CYCLES'
    s.cycles.samples = samples
    s.cycles.use_denoising = True
    s.cycles.use_adaptive_sampling = True
    s.cycles.max_bounces = 8
    s.cycles.transmission_bounces = 8
    s.cycles.transparent_max_bounces = 8
    s.cycles.device = 'CPU'
    try:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        for kind in ('OPTIX', 'CUDA', 'HIP', 'METAL', 'ONEAPI'):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == kind]
            if gpus:
                for d in prefs.devices:
                    d.use = d.type == kind
                s.cycles.device = 'GPU'
                break
    except (KeyError, AttributeError):
        pass


def _row(roots, gap_factor=0.22):
    """Put several models side by side along X, centered, bottoms on the floor."""
    if len(roots) < 2:
        return
    boxes = []
    for o in roots:
        lo, hi = world_bounds(_family(o))
        boxes.append((o, lo, hi))
    gap = gap_factor * max(max((hi - lo).x, (hi - lo).y) for _, lo, hi in boxes)
    x = 0.0
    for o, lo, hi in boxes:
        o.location.x += x - lo.x
        o.location.y -= (lo.y + hi.y) / 2
        x += (hi - lo).x + gap
    for o, _, _ in boxes:
        o.location.x -= (x - gap) / 2


def _family(o):
    return [o] + list(o.children_recursive)


def _clip(objects):
    """(start, end) frames of the first armature's action, or None."""
    for o in objects:
        ad = getattr(o, 'animation_data', None)
        if o.type == 'ARMATURE' and ad and ad.action:
            a, b = ad.action.frame_range
            if b > a:
                return int(a), int(b)
    return None


def _clip_frame(clip, i, frames):
    """Set the scene to where the clip is at turntable frame i: the clip plays a whole number of
    times in one turn, so the loop has no jump."""
    length = clip[1] - clip[0]
    loops = max(1, round(frames / length))
    t = (i / frames * loops * length) % length
    bpy.context.scene.frame_set(clip[0] + int(t), subframe=t - int(t))


def render(objects, out, size=1024, frames=0, backdrop='dark', azimuth=-30.0, elevation=14.0,
           lens=60.0, samples=64, hdri='interior.exr', bloom=0.5, spin=360.0, exposure=0.0, engine='eevee', width=None):
    """Render a still (frames=0) to `out` (a .png) or a turntable of `frames` PNGs into the folder
    `out`. Returns the list of written files."""
    s = bpy.context.scene
    roots = [o for o in objects if o.parent is None]
    everything = [x for o in roots for x in _family(o)]
    _row(roots)
    bpy.context.view_layer.update()

    rgb = _hex(BACKDROPS.get(backdrop, backdrop))
    if engine == 'cycles':
        _cycles(samples)
    else:
        use_eevee(s)
    s.render.resolution_x, s.render.resolution_y = width or size, size
    s.render.resolution_percentage = 100
    s.render.film_transparent = False
    s.render.image_settings.file_format = 'PNG'
    s.render.image_settings.color_mode = 'RGB'
    s.view_settings.view_transform = 'AgX'
    try:
        s.view_settings.look = 'AgX - Medium High Contrast'
    except TypeError:
        s.view_settings.look = 'None'
    s.view_settings.exposure = exposure
    s.eevee.taa_render_samples = samples
    s.eevee.use_raytracing = True
    s.eevee.use_shadows = True
    s.eevee.shadow_ray_count = 2
    s.eevee.shadow_step_count = 8

    # The turning pivot: every model hangs from one empty at the middle of the floor.
    pivot = bpy.data.objects.new('forge_pivot', None)
    s.collection.objects.link(pivot)
    lo, hi = world_bounds(everything)
    mid = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, 0.0))
    pivot.location = mid
    for o in roots:
        mw = o.matrix_world.copy()
        o.parent = pivot
        o.matrix_parent_inverse = pivot.matrix_world.inverted()
        o.matrix_world = mw
    bpy.context.view_layer.update()

    # Camera direction: from the front (-Y), turned by azimuth, looking down by elevation.
    az, el = math.radians(azimuth), math.radians(elevation)
    direction = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), -math.sin(el))).normalized()
    cam_data = bpy.data.cameras.new('forge_showcase')
    cam_data.lens = lens
    cam_data.sensor_fit = 'HORIZONTAL'
    cam = bpy.data.objects.new('forge_showcase', cam_data)
    s.collection.objects.link(cam)
    s.camera = cam
    fov = cam_data.angle

    clip = _clip(everything)
    for o in everything:      # imports come in the rest pose (for measuring); here the clip should show
        if o.type == 'ARMATURE':
            o.data.pose_position = 'POSE'
    turns = max(frames, 1)
    pts = []
    samples_at = range(0, turns, max(1, turns // 12)) if frames else [0]
    for i in samples_at:   # fit the whole turn (and the clip) into the frame
        pivot.rotation_euler = (0, 0, math.radians(spin * i / turns))
        if clip:
            _clip_frame(clip, i, turns)
        bpy.context.view_layer.update()
        pts += _mesh_points(everything, 6000)
    pivot.rotation_euler = (0, 0, 0)
    target, dist = _fit(pts, direction, Vector((0, 0, 1)), fov, aspect=(width or size) / size)
    cam.location = target - direction * dist
    cam.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
    cam_data.clip_start = dist * 0.02
    cam_data.clip_end = dist * 50

    # Studio: sweep, lights and world scale with the model.
    radius = max((hi - lo).length / 2, 0.05)
    _sweep(radius, azimuth, rgb)
    flat = Vector((direction.x, direction.y, 0)).normalized()
    side = flat.cross(Vector((0, 0, 1))).normalized()
    ctr = Vector((mid.x, mid.y, (lo.z + hi.z) / 2))
    d = 3.2 * radius
    key = ctr - flat * d * 0.8 - side * d * 0.9 + Vector((0, 0, d * 1.1))
    _area('forge_key', 55 * d * d, 2.2 * radius, key, ctr, (1.0, 0.96, 0.9))
    rim = ctr + flat * d * 1.0 + side * d * 0.9 + Vector((0, 0, d * 0.8))
    rim = _area('forge_rim', 70 * d * d, 1.4 * radius, rim, ctr, (0.8, 0.88, 1.0))
    try:   # the rim light lights the models only: on the floor its half-space edge shows as a line
        models = bpy.data.collections.new('forge_models')
        s.collection.children.link(models)
        for o in everything:
            models.objects.link(o)
        rim.light_linking.receiver_collection = models
    except AttributeError:
        pass
    fill = ctr - flat * d * 0.9 + side * d * 1.1 + Vector((0, 0, d * 0.9))
    _area('forge_fill', 14 * d * d, 3.0 * radius, fill, ctr, (0.9, 0.93, 1.0))
    _world(hdri, 0.3, rgb)
    if bloom and _has_glow(everything):
        _bloom(bloom)

    _split_glass(everything)

    written = []
    if not frames:
        s.render.filepath = os.path.abspath(out)
        bpy.ops.render.render(write_still=True)
        return [os.path.abspath(out)]
    os.makedirs(out, exist_ok=True)
    for i in range(frames):
        pivot.rotation_euler = (0, 0, math.radians(spin * i / frames))
        if clip:
            _clip_frame(clip, i, frames)
        path = os.path.join(os.path.abspath(out), f'frame_{i:04d}.png')
        s.render.filepath = path
        bpy.ops.render.render(write_still=True)
        written.append(path)
    return written
