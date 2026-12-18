"""A townswoman, 1.68 m, rigged and in an A-pose: the human base with her own clothes and a bag.

f.human() gives the body (five-finger hands, face, hair, clothes colors) and its joints; the
recipe adds gear at those joints; h.rig() adds the skeleton and weights everything to it.
"""

import forge as f

META = {
    'name': 'townswoman',
    'budget': {'tris': 6000, 'size': {'z': [1.64, 1.72]}, 'bones': 21},
    'params': {'dress': '#8a3b2e', 'skirt': '#3f4a5c'},
    'focus': [(0, -0.01, 1.52, 0.16), (0.47, -0.02, 0.83, 0.1), (0.09, -0.06, 0.06, 0.11)],
}


def build(ctx):
    p = ctx.params
    m = f.Mesh(ctx.name)
    h = f.human(m, height=1.68, body='female', top=p.dress, sleeves='long', bottom=p.skirt,
                shoes='#3a2c24', hair='#2e1f17', hair_style='long', skin='#c98f6c', eyes='#4a3424')
    # a shoulder bag: strap across the chest, bag at the right hip
    chest, hip = h.joints['chest'], h.joints['hip.R']
    m.sweep([(0.13, 0.01, 1.32), (0.0, -0.125, 1.15), (-0.15, -0.09, 0.95)],
            [(-0.012, -0.004), (0.012, -0.004), (0.012, 0.004), (-0.012, 0.004)], color='#5b3a22')
    m.box((0.2, 0.08, 0.16), at=(hip.x - 0.08, -0.04, hip.z - 0.02), color='#6b4528', bevel=0.012)
    m.weather(ctx.rng, edge_wear=0.04, cavity=0.25, ground_ao=0.2, face_jitter=0.02)
    return h.rig(m.done(smooth_angle=55))
