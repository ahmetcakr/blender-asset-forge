"""A recipe that skips forge.Mesh: plain bpy objects with a modifier, returned as a list."""

import bpy

META = {'name': 'plain_bpy', 'budget': {'size': {'z': [0.99, 1.01]}}}


def build(ctx):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 3))
    cube = bpy.context.object
    cube.name = 'bevelled_cube'
    mod = cube.modifiers.new('bevel', 'BEVEL')
    mod.width = 0.1
    mod.segments = 2
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.3, location=(2, 0, 0))
    return [cube, bpy.context.object]
