"""The human base, optionally with the left arm raised through its rig (tests the weights)."""

import math

import forge as f

META = {'name': 'posed_human', 'params': {'raise_arm': False, 'fingers': True}}


def build(ctx):
    m = f.Mesh(ctx.name)
    h = f.human(m, fingers=ctx.params.fingers)
    m.box((0.05, 0.05, 0.05), at=h.joints['hand.L'] if 'hand.L' in h.joints else h.joints['palm.L'],
          color='#222222')                          # gear in the hand must follow the hand
    rig = h.rig(m.done())
    if ctx.params.raise_arm:
        bone = rig.pose.bones['upper_arm.L']
        bone.rotation_mode = 'XYZ'
        bone.rotation_euler = (math.radians(-70), 0, 0)   # swing the arm forward and up
    return rig
