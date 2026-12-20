"""Scene plumbing: reset, import, bake modifiers, origins and glTF export."""

import os

import bpy
from mathutils import Matrix, Vector

IMPORTERS = {
    '.glb': lambda p: bpy.ops.import_scene.gltf(filepath=p),
    '.gltf': lambda p: bpy.ops.import_scene.gltf(filepath=p),
    '.fbx': lambda p: bpy.ops.import_scene.fbx(filepath=p),
    '.obj': lambda p: bpy.ops.wm.obj_import(filepath=p),
}


def reset():
    """Empty scene (no cube, camera or light)."""
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights,
                 bpy.data.actions, bpy.data.armatures, bpy.data.images):
        for item in list(coll):
            coll.remove(item)


def import_file(path):
    """Import a model file into the scene and return the new objects."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in IMPORTERS:
        raise ValueError(f'cannot import {ext} files (supported: {", ".join(sorted(IMPORTERS))})')
    before = set(bpy.data.objects)
    IMPORTERS[ext](path)
    new = [o for o in bpy.context.scene.objects if o not in before]
    # Leave out importer helpers: the glTF importer adds bone display shapes in its own
    # 'glTF_not_exported' collection.
    shapes = {pb.custom_shape for o in new if o.type == 'ARMATURE' for pb in o.pose.bones if pb.custom_shape}
    new = [o for o in new if o not in shapes
           and not any(c.name.startswith('glTF_not_exported') for c in o.users_collection)]
    for o in shapes:
        o.hide_render = True
    for o in new:
        if o.type == 'ARMATURE':
            o.data.pose_position = 'REST'  # measure and preview in the rest pose
    bpy.context.view_layer.update()
    return new


def bake(obj):
    """Apply modifiers and the object transform into the mesh data (root mesh objects only)."""
    if obj.type != 'MESH' or obj.parent is not None:
        return
    deps = bpy.context.evaluated_depsgraph_get()
    if obj.modifiers:
        ev = obj.evaluated_get(deps)
        me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=deps)
        old = obj.data
        obj.modifiers.clear()
        obj.data = me
        if old.users == 0:
            bpy.data.meshes.remove(old)
    obj.data.transform(obj.matrix_world)
    obj.matrix_world = Matrix.Identity(4)


def set_origin(obj, mode):
    """mode 'base': origin at the bottom center; 'center': at the bounding box center; 'keep'.

    Returns how far the geometry moved (a Vector), or None when it did not."""
    if mode == 'keep' or obj.type != 'MESH' or not obj.data.vertices:
        return None
    vs = [v.co for v in obj.data.vertices]
    lo = Vector((min(v.x for v in vs), min(v.y for v in vs), min(v.z for v in vs)))
    hi = Vector((max(v.x for v in vs), max(v.y for v in vs), max(v.z for v in vs)))
    c = (lo + hi) / 2
    if mode == 'base':
        c.z = lo.z
    elif mode != 'center':
        raise ValueError(f"origin must be 'base', 'center' or 'keep', not {mode!r}")
    obj.data.transform(Matrix.Translation(-c))
    return c


def with_children(objects):
    """The objects and everything parented under them (a rig's meshes), in a stable order."""
    out = []
    for o in objects:
        for x in [o] + sorted(o.children_recursive, key=lambda c: c.name):
            if x not in out:
                out.append(x)
    return out


def set_rig_origin(arm, mode):
    """set_origin for an armature: move the whole rig so its meshes' bottom center is at 0."""
    if mode == 'keep':
        return None
    from .measure import world_bounds
    b = world_bounds(with_children([arm]))
    if b is None:
        return None
    lo, hi = b
    c = (lo + hi) / 2
    if mode == 'base':
        c.z = lo.z
    arm.location -= c
    bpy.context.view_layer.update()
    return c


def export_glb(objects, path):
    """Export the given objects (and their children) to a binary glTF file."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    keep = set()
    for o in objects:
        keep.add(o)
        keep.update(o.children_recursive)
    for o in bpy.context.scene.objects:
        o.select_set(o in keep)
    animated = any(o.type == 'ARMATURE' or (o.animation_data and o.animation_data.action) for o in keep)
    # import_file() parks rigs in the rest pose for measuring; the exporter samples clips through the pose,
    # so in REST every clip would come out frozen. Pose them for the export only.
    rigs = [o for o in keep if o.type == 'ARMATURE' and o.data.pose_position == 'REST']
    for o in rigs:
        o.data.pose_position = 'POSE'
    try:
        bpy.ops.export_scene.gltf(
            filepath=os.path.abspath(path),
            export_format='GLB',
            use_selection=True,
            export_apply=True,
            export_yup=True,
            export_vertex_color='MATERIAL',   # the vertex colors, unless baked textures replaced them
            export_all_vertex_colors=False,
            export_animations=animated,
            export_extras=False,
        )
    finally:
        for o in rigs:
            o.data.pose_position = 'REST'
        bpy.context.view_layer.update()
