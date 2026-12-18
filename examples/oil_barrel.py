"""Steel oil drum (200 L): two rolling hoops, rims, bungs on the lid, dents and rust."""

import math

import forge as f

META = {
    'name': 'oil_barrel',
    'budget': {'tris': 900, 'size': {'x': [0.56, 0.62], 'z': [0.85, 0.92]}},
    'params': {'paint': '#2f4f74', 'rust': 0.35},
}


def build(ctx):
    paint, rim = ctx.params.paint, '#3a3a3a'
    m = f.Mesh(ctx.name)
    # (radius, height) from the bottom center up; each band gets its own color.
    profile = [
        (0.0, 0.0), (0.278, 0.0), (0.292, 0.012),        # bottom and its rim
        (0.288, 0.03), (0.288, 0.285),                  # body
        (0.297, 0.295), (0.297, 0.315), (0.288, 0.325),  # lower hoop
        (0.288, 0.555),
        (0.297, 0.565), (0.297, 0.585), (0.288, 0.595),  # upper hoop
        (0.288, 0.865), (0.294, 0.88),                  # top rim
        (0.272, 0.88), (0.272, 0.872), (0.0, 0.872),     # lid, sunk a little
    ]
    colors = [rim, rim, paint, paint, paint, paint, paint, paint, paint, paint, paint, paint, paint,
              rim, rim, paint]
    drum = m.lathe(profile, segments=18, colors=colors)
    # Dents: push a few spots of the wall inward.
    rng = ctx.random('dents')
    dents = [(rng.uniform(0, 2 * math.pi), rng.uniform(0.1, 0.8), rng.uniform(0.01, 0.025))
             for _ in range(3)]

    def dent(p):
        r = math.hypot(p.x, p.y)
        if r < 0.25:
            return p
        a = math.atan2(p.y, p.x)
        k = 1.0
        for da, dz, depth in dents:
            d = math.hypot((math.remainder(a - da, 2 * math.pi)) * r, p.z - dz)
            k -= depth / r * max(0.0, 1 - d / 0.12) ** 2
        return (p.x * k, p.y * k, p.z)

    drum.deform(dent)
    # Bungs (filler caps) on the lid.
    m.cylinder(0.03, 0.012, at=(0.17, 0.05, 0.872), segments=8, color=rim, anchor='base')
    m.cylinder(0.018, 0.01, at=(-0.17, -0.06, 0.872), segments=8, color=rim, anchor='base')
    m.blotches('#6e3a1e', coverage=ctx.params.rust, size=0.18, seed=ctx.seed)
    m.blotches('#4a2a18', coverage=ctx.params.rust * 0.4, size=0.08, seed=ctx.seed + 7)
    m.weather(ctx.rng, edge_wear=0.2, ground_ao=0.4)
    # Smooth the round wall, keep hoops and rims crisp.
    return m.done(smooth_angle=35)
