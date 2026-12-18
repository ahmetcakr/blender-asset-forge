"""A ready human base: one seamless body with five-finger hands, a face, hair and clothes, and a
rig with weights, in an A-pose. Recipes change proportions, colors and clothes, then add gear.

    h = f.human(m, height=1.75, body='female', top='#8a2b2b', sleeves='long', hair_style='long')
    m.box(...)                       # gear, placed with h.joints['hand.L'] and friends
    return h.rig(m.done(smooth_angle=55))

Coordinates are built for 1.8 m and scaled to `height`: feet on z=0, centered on x=0, facing -Y.
Left is +X (the character's left).
"""

import math

import bpy
from mathutils import Vector

from . import color as _color

BONES = [  # name, head joint, tail joint, parent
    ('hips', 'pelvis', 'belly', None),
    ('spine', 'belly', 'chest', 'hips'),
    ('chest', 'chest', 'collar', 'spine'),
    ('neck', 'collar', 'neck', 'chest'),
    ('head', 'neck', 'head_top', 'neck'),
]
for _s in 'LR':
    BONES += [
        (f'shoulder.{_s}', f'clavicle.{_s}', f'shoulder.{_s}', 'chest'),
        (f'upper_arm.{_s}', f'shoulder.{_s}', f'elbow.{_s}', f'shoulder.{_s}'),
        (f'forearm.{_s}', f'elbow.{_s}', f'wrist.{_s}', f'upper_arm.{_s}'),
        (f'hand.{_s}', f'wrist.{_s}', f'hand_end.{_s}', f'forearm.{_s}'),
        (f'thigh.{_s}', f'hip.{_s}', f'knee.{_s}', 'hips'),
        (f'shin.{_s}', f'knee.{_s}', f'ankle.{_s}', f'thigh.{_s}'),
        (f'foot.{_s}', f'ankle.{_s}', f'ball.{_s}', f'shin.{_s}'),
        (f'toe.{_s}', f'ball.{_s}', f'toe.{_s}', f'foot.{_s}'),
    ]


class Human:
    """What f.human() made: parts, joint positions and the rig builder."""

    def __init__(self, mesh, joints, radii, k):
        self.mesh = mesh
        self.joints = joints      # name -> Vector, e.g. 'hand.L', 'head_top', 'chest'
        self._radii = radii
        self.k = k                # height / 1.8
        self.body = None          # the skin Part (torso, limbs, hands, feet)
        self.head = None          # the head sphere Part

    def rig(self, obj, name='rig'):
        """Make the armature, parent `obj` to it and weight every vertex (gear included) to the
        nearest bones, at most two per vertex. Returns the armature: return it from build()."""
        arm_data = bpy.data.armatures.new(name)
        arm = bpy.data.objects.new(name, arm_data)
        bpy.context.scene.collection.objects.link(arm)
        view = bpy.context.view_layer
        view.update()
        for o in view.objects:
            if o is not None:
                o.select_set(False)
        view.objects.active = arm
        arm.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        eb = arm_data.edit_bones
        for bname, a, b, parent in BONES:
            bone = eb.new(bname)
            bone.head = self.joints[a]
            bone.tail = self.joints[b]
            if parent:
                bone.parent = eb[parent]
                bone.use_connect = (eb[parent].tail - bone.head).length < 1e-6
        bpy.ops.object.mode_set(mode='OBJECT')

        obj.parent = arm
        mod = obj.modifiers.new('rig', 'ARMATURE')
        mod.object = arm
        groups = {bname: obj.vertex_groups.new(name=bname) for bname, *_ in BONES}
        segs = []
        for bname, a, b, _ in BONES:
            segs.append((bname, self.joints[a], self.joints[b],
                         self._radii.get(a, 0.03 * self.k), self._radii.get(b, 0.03 * self.k)))
        blend = 0.035 * self.k
        for v in obj.data.vertices:
            p = v.co
            scored = []
            for bname, a, b, ra, rb in segs:
                ab = b - a
                t = max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
                scored.append(((p - (a + ab * t)).length - (ra + (rb - ra) * t), bname))
            scored.sort()
            (d1, b1), (d2, b2) = scored[0], scored[1]
            gap = d2 - d1
            if gap >= blend:
                groups[b1].add([v.index], 1.0, 'REPLACE')
            else:
                w2 = 0.5 * (1.0 - gap / blend)
                groups[b1].add([v.index], 1.0 - w2, 'REPLACE')
                groups[b2].add([v.index], w2, 'REPLACE')
        return arm


def human(m, height=1.8, body='male', build=1.0, skin='#d9a27c', top='#4f7a32', sleeves='short',
          bottom='#3d5878', legs='long', shoes='#5a4636', hair='#5a3a22', hair_style='short',
          eyes='#3b4a58', fingers=True):
    """Add a human to mesh `m` and return a Human (see the module docstring).

    body 'male' or 'female' sets the build of shoulders, chest, waist and hips; build scales the
    girth (0.85 slim .. 1.25 heavy). sleeves 'short' | 'long' | 'none'; legs 'long' | 'shorts';
    hair_style 'short' | 'long' | 'bald'. fingers=False gives mitten hands (fewer triangles).
    """
    k = height / 1.8
    fem = body == 'female'
    before = set(m.bm.verts)
    g = build

    def P(x, y, z):
        return Vector((x * k, y * k, z * k))

    nodes, radii, links = {}, {}, []

    def node(name, at, r, girth=True):
        rr = r * k * (g if girth else 1.0)
        nodes[name] = (tuple(at), rr)
        radii[name] = rr
        return at

    joints = {}

    # torso
    joints['pelvis'] = node('pelvis', P(0, 0, 0.97), 0.14 if fem else 0.13)
    joints['belly'] = node('belly', P(0, 0, 1.13), 0.118 if fem else 0.135)
    joints['chest'] = node('chest', P(0, 0.0 if fem else 0.005, 1.31), 0.145 if fem else 0.155)
    joints['collar'] = node('collar', P(0, 0.01, 1.45), 0.062 if fem else 0.07)
    joints['neck'] = node('neck', P(0, 0.01, 1.56), 0.048 if fem else 0.055)
    head_c = P(0, -0.005, 1.63)
    joints['head_core'] = node('head_core', head_c, 0.06, girth=False)
    joints['head_top'] = P(0, -0.005, 1.75)
    radii['head_top'] = 0.1 * k
    links += [('pelvis', 'belly', top), ('belly', 'chest', top), ('chest', 'collar', top),
              ('collar', 'neck', skin), ('neck', 'head_core', skin)]
    sx = 0.175 if fem else 0.19
    for s, side in ((1, 'L'), (-1, 'R')):
        def J(name, at, r, girth=True):
            joints[f'{name}.{side}'] = node(f'{name}.{side}', at, r, girth)
            return joints[f'{name}.{side}']

        joints[f'clavicle.{side}'] = P(0.04 * s, 0.01, 1.44)
        J('shoulder', P(sx * s, 0.01, 1.41), 0.068 if fem else 0.075)
        J('sleeve', P((sx + 0.08) * s, 0.01, 1.31), 0.062 if fem else 0.068)
        J('elbow', P((sx + 0.17) * s, 0.02, 1.18), 0.045 if fem else 0.05)
        wrist = J('wrist', P((sx + 0.31) * s, 0.0, 1.00), 0.036 if fem else 0.04)
        hand_c = P((sx + 0.36) * s, -0.01, 0.92)
        arm_skin = {'short': ('sleeve', 'elbow'), 'long': ('wrist', 'wrist'), 'none': ('shoulder', 'shoulder')}
        if sleeves not in arm_skin:
            raise ValueError("sleeves must be 'short', 'long' or 'none'")
        chain = ['shoulder', 'sleeve', 'elbow', 'wrist']
        covered = chain.index(arm_skin[sleeves][0])
        links.append(('chest', f'shoulder.{side}', top))
        for i in range(3):
            a, b = chain[i], chain[i + 1]
            links.append((f'{a}.{side}', f'{b}.{side}', top if i < covered else skin))

        d = (hand_c - wrist).normalized()
        across = Vector((0, 1, 0))
        across = (across - d * across.dot(d)).normalized()
        palm_n = d.cross(across).normalized()
        if palm_n.x * s > 0:          # the palm faces the thigh
            palm_n = -palm_n
        joints[f'hand_end.{side}'] = wrist + d * 0.17 * k
        if fingers:
            palm = J('palm', wrist + d * 0.045 * k, 0.036, girth=False)
            links += [(f'wrist.{side}', f'palm.{side}', skin)]
            spread = (-0.024, -0.008, 0.008, 0.024)      # index (front, -Y) .. little finger
            length = (0.07, 0.078, 0.072, 0.058)
            for i, (o, ln) in enumerate(zip(spread, length)):
                kn = wrist + d * 0.088 * k + across * o * k
                fn = f'f{i}'
                J(f'{fn}a', kn, 0.0105, girth=False)
                J(f'{fn}b', kn + (d * 0.5 * ln + palm_n * 0.08 * ln) * k, 0.009, girth=False)
                J(f'{fn}c', kn + (d * 0.9 * ln + palm_n * 0.28 * ln) * k, 0.0072, girth=False)
                links += [(f'palm.{side}', f'{fn}a.{side}', skin), (f'{fn}a.{side}', f'{fn}b.{side}', skin),
                          (f'{fn}b.{side}', f'{fn}c.{side}', skin)]
            t0 = J('thumb0', wrist + (d * 0.03 - across * 0.022 + palm_n * 0.012) * k, 0.014, girth=False)
            t1 = J('thumb1', t0 + (d * 0.4 - across * 0.45 + palm_n * 0.35).normalized() * 0.035 * k, 0.011,
                   girth=False)
            J('thumb2', t1 + (d * 0.6 - across * 0.2 + palm_n * 0.5).normalized() * 0.03 * k, 0.0085, girth=False)
            links += [(f'palm.{side}', f'thumb0.{side}', skin), (f'thumb0.{side}', f'thumb1.{side}', skin),
                      (f'thumb1.{side}', f'thumb2.{side}', skin)]
        else:
            J('hand', hand_c, 0.05, girth=False)
            J('fingers', hand_c + d * 0.07 * k, 0.036, girth=False)
            links += [(f'wrist.{side}', f'hand.{side}', skin), (f'hand.{side}', f'fingers.{side}', skin)]

        # legs
        hx = 0.1 if fem else 0.095
        J('hip', P(hx * s, 0, 0.90), 0.11 if fem else 0.105)
        J('thigh', P(0.1 * s, -0.005, 0.72), 0.088 if fem else 0.085)
        J('knee', P(0.1 * s, -0.01, 0.50), 0.062 if fem else 0.066)
        J('cuff', P(0.1 * s, 0.0, 0.15), 0.058 if fem else 0.064)
        J('ankle', P(0.1 * s, 0.01, 0.08), 0.052 if fem else 0.058, girth=False)
        J('ball', P(0.1 * s, -0.08, 0.05), 0.05 if fem else 0.055, girth=False)
        J('toe', P(0.1 * s, -0.15 if not fem else -0.14, 0.045), 0.045 if fem else 0.05, girth=False)
        if legs not in ('long', 'shorts'):
            raise ValueError("legs must be 'long' or 'shorts'")
        low = bottom if legs == 'long' else skin
        links += [('pelvis', f'hip.{side}', bottom), (f'hip.{side}', f'thigh.{side}', bottom),
                  (f'thigh.{side}', f'knee.{side}', low), (f'knee.{side}', f'cuff.{side}', low),
                  (f'cuff.{side}', f'ankle.{side}', shoes), (f'ankle.{side}', f'ball.{side}', shoes),
                  (f'ball.{side}', f'toe.{side}', shoes)]

    h = Human(m, joints, radii, k)
    body_part = m.skin(nodes, links, subdiv=1, smooth=0.6)
    # Garment edges: cut the body along each edge, then paint whole faces on either side, so
    # the borders run straight (link colors alone zigzag along the faces).
    reach = 0.3 * k * max(g, 1.0)                 # torso and legs, not the hands beside them
    hem_z = 0.93 * k
    body_part.cut((0, 0, hem_z))
    torso = (sx + 0.03) * k                       # inside the shoulders: the arms stay as they are
    body_part.paint_where(top, lambda c: hem_z < c.z < 1.25 * k and abs(c.x) < torso, per='face')
    body_part.paint_where(bottom, lambda c: 0.75 * k < c.z < hem_z and abs(c.x) < reach, per='face')
    if legs == 'shorts':
        leg_z = 0.7 * k
        body_part.cut((0, 0, leg_z))
        body_part.paint_where(bottom, lambda c: leg_z < c.z <= 0.75 * k and abs(c.x) < reach, per='face')
        body_part.paint_where(skin, lambda c: 0.45 * k < c.z < leg_z and abs(c.x) < reach, per='face')
    if sleeves == 'short':
        for s in (1, -1):
            side = 'L' if s > 0 else 'R'
            at = joints[f'sleeve.{side}']
            axis = (joints[f'elbow.{side}'] - joints[f'shoulder.{side}']).normalized()
            on_arm = lambda c, s=s: c.x * s > 0.15 * k * max(g, 1.0) and c.z > 1.05 * k
            body_part.cut(at, axis)
            body_part.paint_where(skin, lambda c, at=at, axis=axis, on_arm=on_arm:
                                  on_arm(c) and (c - at).dot(axis) > 0, per='face')
            body_part.paint_where(top, lambda c, at=at, axis=axis, on_arm=on_arm:
                                  on_arm(c) and (c - at).dot(axis) <= 0 and c.z > 1.2 * k, per='face')
    body_part.paint_where(_color.shade(shoes, 0.55), lambda c: c.z < 0.03 * k)
    body_part.paint_where(_color.shade(top, 0.8), lambda c: 1.47 * k < c.z < 1.52 * k and abs(c.x) < 0.1 * k)
    h.body = body_part

    # head and face
    hs = 0.96 if fem else 1.0
    head = m.sphere(0.1 * k * hs, at=head_c, scale=(0.86, 1.0, 1.12), subdiv=2, color=skin)
    if hair_style not in ('short', 'long', 'bald'):
        raise ValueError("hair_style must be 'short', 'long' or 'bald'")
    if hair_style != 'bald':
        head.paint_where(hair, lambda c: c.z > head_c.z + 0.05 * k or (c.y > head_c.y + 0.035 * k and c.z > head_c.z - 0.07 * k))
        # A shell a little larger than the skull; the face and (for short hair) the nape are
        # pulled back inside the head, which leaves a hairline.
        shell = m.sphere(0.1 * k * hs * 1.07, at=head_c + P(0, 0.01, 0.012), scale=(0.87, 1.0, 1.08),
                         subdiv=2, color=hair)

        def tuck(v):
            face = v.y < head_c.y - 0.025 * k and v.z < head_c.z + 0.045 * k
            nape = hair_style == 'short' and v.z < head_c.z - 0.065 * k
            low_sides = abs(v.x - head_c.x) > 0.06 * k and v.z < head_c.z - 0.01 * k and hair_style == 'short'
            return head_c + (v - head_c) * 0.8 if (face or nape or low_sides) else v

        shell.deform(tuck)
    if hair_style == 'long':   # falls behind the head down to the shoulders
        m.sphere(0.1 * k * hs, at=head_c + P(0, 0.035, -0.06), scale=(0.98, 0.72, 1.5), subdiv=2, color=hair)
    h.head = head
    fy = head_c.y - 0.086 * k * hs          # the face's surface, roughly
    for s in (1, -1):
        m.sphere(0.022 * k, at=head_c + P(0.084 * s * hs, 0.008, -0.005), scale=(0.5, 1.0, 1.3), subdiv=1,
                 color=skin)                                                          # ears
        m.sphere(0.0125 * k, at=(head_c.x + 0.033 * s * k, fy + 0.004 * k, head_c.z + 0.012 * k),
                 scale=(1.15, 0.6, 0.85), subdiv=1, color='#f1ece4')                  # eye white
        m.sphere(0.0075 * k, at=(head_c.x + 0.033 * s * k, fy - 0.0025 * k, head_c.z + 0.012 * k),
                 scale=(1.0, 0.6, 1.0), subdiv=1, color=eyes)                          # iris
        m.box((0.03 * k, 0.008 * k, 0.007 * k), at=(head_c.x + 0.034 * s * k, fy + 0.006 * k, head_c.z + 0.037 * k),
              rot=(0, 8 * s, 0), color=_color.shade(hair, 0.8))                       # brow
    m.extrude([(-0.011, 0.0), (0.011, 0.0), (0.0, 0.034)], 0.022 * k, at=(head_c.x, fy - 0.002 * k, head_c.z - 0.028 * k),
              plane='XZ', top_scale=0.3, color=_color.shade(skin, 0.97)).scale(k, pivot=(head_c.x, fy, head_c.z - 0.028 * k))  # nose
    m.box((0.034 * k, 0.008 * k, 0.006 * k), at=(head_c.x, fy + 0.01 * k, head_c.z - 0.052 * k),
          color=_color.mix(skin, '#8c3b33', 0.6))                                      # mouth

    # Scale everything just made so the top of the head (hair included) is exactly `height`.
    new = [v for v in m.bm.verts if v not in before]
    top_z = max(v.co.z for v in new)
    f = height / top_z
    for v in new:
        v.co *= f
    h.joints = {n: j * f for n, j in joints.items()}
    h._radii = {n: r * f for n, r in radii.items()}
    h.k = k * f
    return h
