"""A man in a polo shirt, jeans and boots, 1.8 m, in an A-pose ready for rigging.

Shows how to make people and creatures: one skin() stick figure gives a seamless body whose
links carry the clothes' colors, then paint_where() adds the edges between garments, and small
primitives add the head, hair and face.
"""

import forge as f

META = {
    'name': 'villager',
    'budget': {'tris': 3000, 'size': {'z': [1.74, 1.86]}},
    # close-ups in the preview: the head, the left hand, the left foot
    'focus': [(0, -0.01, 1.62, 0.17), (0.55, -0.01, 0.93, 0.12), (0.1, -0.06, 0.07, 0.12)],
    'params': {'skin': '#d9a27c', 'shirt': '#4f7a32', 'jeans': '#3d5878', 'boots': '#b89466',
               'hair': '#7a4426'},
}


def build(ctx):
    p = ctx.params
    shirt_dark = f.shade(p.shirt, 0.8)
    m = f.Mesh(ctx.name)

    # The body: a stick figure with a radius at each joint. Left side (+X); right is mirrored.
    nodes = {
        'pelvis': ((0, 0, 0.97), 0.13),
        'belly': ((0, 0, 1.13), 0.135),
        'chest': ((0, 0.005, 1.31), 0.155),
        'collar': ((0, 0.01, 1.45), 0.07),
        'neck': ((0, 0.01, 1.56), 0.055),
        'head_core': ((0, -0.005, 1.63), 0.06),   # inside the head: keeps it joined to the neck
    }
    links = [('pelvis', 'belly', p.shirt), ('belly', 'chest', p.shirt), ('chest', 'collar', p.shirt),
             ('collar', 'neck', p.skin), ('neck', 'head_core', p.skin)]
    for s, side in ((1, 'l'), (-1, 'r')):
        n = lambda name: f'{name}_{side}'
        nodes.update({
            n('shoulder'): ((0.19 * s, 0.01, 1.41), 0.075),
            n('sleeve'): ((0.27 * s, 0.01, 1.31), 0.068),    # end of the short sleeve
            n('elbow'): ((0.36 * s, 0.02, 1.18), 0.05),
            n('wrist'): ((0.50 * s, 0.0, 1.00), 0.04),
            n('hand'): ((0.55 * s, -0.01, 0.92), 0.05),
            n('fingers'): ((0.58 * s, -0.015, 0.85), 0.036),
            n('hip'): ((0.095 * s, 0, 0.90), 0.105),
            n('thigh'): ((0.10 * s, -0.005, 0.72), 0.085),
            n('knee'): ((0.10 * s, -0.01, 0.50), 0.066),
            n('cuff'): ((0.10 * s, 0.0, 0.15), 0.064),       # rolled jeans cuff
            n('ankle'): ((0.10 * s, 0.01, 0.08), 0.058),
            n('toe'): ((0.10 * s, -0.15, 0.05), 0.05),
        })
        links += [
            ('chest', n('shoulder'), p.shirt), (n('shoulder'), n('sleeve'), p.shirt),
            (n('sleeve'), n('elbow'), p.skin), (n('elbow'), n('wrist'), p.skin),
            (n('wrist'), n('hand'), p.skin), (n('hand'), n('fingers'), p.skin),
            ('pelvis', n('hip'), p.jeans), (n('hip'), n('thigh'), p.jeans), (n('thigh'), n('knee'), p.jeans),
            (n('knee'), n('cuff'), p.jeans), (n('cuff'), n('ankle'), p.boots),
            (n('ankle'), n('toe'), p.boots),
        ]
    body = m.skin(nodes, links, subdiv=1, smooth=0.6)

    # Garment edges the links can't draw: shirt hem over the hips, collar, cuff roll, soles.
    body.paint_where(p.shirt, lambda c: 0.93 < c.z < 1.2 and abs(c.x) < 0.2)
    body.paint_where(shirt_dark, lambda c: 1.47 < c.z < 1.52 and abs(c.x) < 0.1)
    body.paint_where(f.shade(p.jeans, 1.25), lambda c: 0.135 < c.z < 0.19)
    body.paint_where('#3b2f25', lambda c: c.z < 0.03)

    # Head, hair, ears and face.
    head = m.sphere(0.1, at=(0, -0.005, 1.63), scale=(0.88, 1.0, 1.12), subdiv=2, color=p.skin)
    head.paint_where(p.hair, lambda c: c.z > 1.68 or (c.y > 0.03 and c.z > 1.56))
    m.sphere(0.093, at=(0, 0.01, 1.70), scale=(0.95, 1.05, 0.62), subdiv=2, color=p.hair)  # hair volume
    for s in (1, -1):
        m.sphere(0.022, at=(0.088 * s, 0.0, 1.625), scale=(0.5, 1.0, 1.3), subdiv=1, color=p.skin)
        m.box((0.02, 0.01, 0.014), at=(0.033 * s, -0.098, 1.645), color='#2a1d17')   # eyes
        m.box((0.032, 0.01, 0.008), at=(0.033 * s, -0.094, 1.672), color=p.hair)     # brows
    m.box((0.018, 0.02, 0.032), at=(0, -0.1, 1.618), color=f.shade(p.skin, 0.95))   # nose
    m.box((0.04, 0.01, 0.007), at=(0, -0.093, 1.575), color='#8c4b3e')               # mouth

    m.weather(ctx.rng, edge_wear=0.04, cavity=0.25, ground_ao=0.2, face_jitter=0.02)
    return m.done(smooth_angle=55)
