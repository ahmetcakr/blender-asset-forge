"""A two-bone arm with one clip that swings the upper bone: for checking that clips survive convert."""

import math

import bpy

META = {'name': 'waving_arm', 'origin': 'keep'}


def build(ctx):
    arm_data = bpy.data.armatures.new('arm')
    rig = bpy.data.objects.new('waving_arm', arm_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    root = arm_data.edit_bones.new('root')
    root.head, root.tail = (0, 0, 0), (0, 0, 0.5)
    upper = arm_data.edit_bones.new('upper')
    upper.head, upper.tail, upper.parent = (0, 0, 0.5), (0, 0, 1.0), root
    bpy.ops.object.mode_set(mode='OBJECT')

    bpy.ops.mesh.primitive_cylinder_add(radius=0.05, depth=1.0, location=(0, 0, 0.5), vertices=8)
    stick = bpy.context.object
    stick.name = 'stick'
    for name in ('root', 'upper'):
        stick.vertex_groups.new(name=name)
    for v in stick.data.vertices:
        stick.vertex_groups['upper' if v.co.z > 0 else 'root'].add([v.index], 1.0, 'REPLACE')
    stick.parent = rig
    stick.modifiers.new('rig', 'ARMATURE').object = rig

    rig.animation_data_create()
    action = bpy.data.actions.new('Wave')
    rig.animation_data.action = action
    bone = rig.pose.bones['upper']
    bone.rotation_mode = 'XYZ'
    for frame, angle in ((1, 0), (12, 60), (24, 0)):
        bone.rotation_euler = (math.radians(angle), 0, 0)
        bone.keyframe_insert('rotation_euler', frame=frame)
    return [rig]
