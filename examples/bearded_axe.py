"""A bearded war axe, 1 m: a polished steel head with a hooked beard and a back spike, a line of
glowing runes along the cheek, a brass-ringed socket, an ash haft wrapped in leather and a brass
pommel.

Shows blade() on a shape that is not a sword (the outline is drawn as seen from the front, the
blunt parts are picked by a test), wear(brushed, scratches) on steel, wear(grain) on the haft, a
leather wrap of tilted bands, and runes that glow.
"""

import math

import forge as f

META = {
    'name': 'bearded_axe',
    'budget': {'tris': 9000, 'size': {'z': [0.98, 1.02]}},
    'focus': [(0.09, 0, 0.82, 0.16), (0, 0, 0.2, 0.15), (0, 0, 0.02, 0.06)],
    'params': {'steel': '#c4cbd3', 'brass': '#c39a4e', 'wood': '#6e4529', 'leather': '#4a2c1c',
               'rune': '#45d3ff'},
    'texture': 1024,
}

HAFT_R = 0.017
TOP = 0.97


def build(ctx):
    p = ctx.params
    m = f.Mesh(ctx.name)

    # ---- the head: outline seen from the front (u = X, v = Z), edge on the +X side
    outline = [
        (0.0, 0.905), (0.06, 0.903), (0.11, 0.915), (0.155, 0.94), (0.19, 0.965),          # top, blunt
        (0.2, 0.95), (0.212, 0.9), (0.216, 0.84), (0.21, 0.78), (0.196, 0.73), (0.172, 0.69),  # the edge
        (0.14, 0.66), (0.108, 0.642), (0.085, 0.64),                                          # beard tip
        (0.082, 0.655), (0.07, 0.7), (0.052, 0.748), (0.03, 0.775), (0.0, 0.78),              # inside of the beard
    ]

    def blunt(u, v):
        return u < 0.03 or (v > 0.9 and u < 0.17) or (u < 0.09 and v < 0.78 and not (u > 0.075 and v < 0.66))

    head = m.blade(outline, thickness=lambda u, v: max(0.005, 0.02 - 0.075 * u), edge=0.011, spine=blunt,
                   spine_thickness=0.018, color=p.steel, edge_color=f.shade(p.steel, 1.25))
    head.material('metal').wear(brushed=0.5, scratches=0.35)

    # an etched line on both cheeks, following the edge a finger's width in
    edge = outline[4:14]
    inset = []
    for i, (u, v) in enumerate(edge):
        a, b = edge[max(i - 1, 0)], edge[min(i + 1, len(edge) - 1)]
        du, dv = b[0] - a[0], b[1] - a[1]
        n = math.hypot(du, dv) or 1.0
        inset.append((u + 0.024 * dv / n, v - 0.024 * du / n))     # step inward, right of the edge's direction
    for (u0, v0), (u1, v1) in zip(inset, inset[1:]):
        u, v = (u0 + u1) / 2, (v0 + v1) / 2
        t = max(0.005, 0.02 - 0.075 * u)
        ang = -math.degrees(math.atan2(v1 - v0, u1 - u0))
        for side in (-1, 1):
            m.box((math.hypot(u1 - u0, v1 - v0) + 0.002, 0.0008, 0.0024), at=(u, side * (t / 2 - 0.0002), v),
                  rot=(0, ang, 0), color='#6d737b').material('metal')

    # back spike: a four-sided spike going -X from the socket
    spike = m.cone(0.024, 0.11, at=(-0.022, 0, 0.845), axis='-X', segments=4, color=p.steel)
    spike.rotate((45, 0, 0), pivot=(-0.022, 0, 0.845)).scale((1, 0.7, 1), pivot=(-0.022, 0, 0.845))
    spike.material('metal').wear(brushed=0.4, scratches=0.3)

    # socket over the haft with brass rings and rivets
    socket = m.cylinder(0.027, 0.15, at=(0, 0, 0.765), segments=12, anchor='base', color=f.shade(p.steel, 0.92))
    socket.material('metal').wear(scratches=0.3, edges=0.3)
    brass = []
    for z in (0.765, 0.915):
        brass.append(m.torus(0.028, 0.005, at=(0, 0, z), segments=16, sides=6, color=p.brass))
    for s in (1, -1):
        brass.append(m.sphere(0.0055, at=(0, s * 0.027, 0.8), subdiv=1, color=p.brass))
        brass.append(m.sphere(0.0055, at=(0, s * 0.027, 0.88), subdiv=1, color=p.brass))

    # runes: a line of short glowing marks along the cheek, on both faces
    rr = ctx.random('runes')
    for i in range(6):
        u = 0.05 + i * 0.022
        v = 0.86 - 0.012 * i + 0.004 * (i % 2)
        for side in (-1, 1):
            t = max(0.005, 0.02 - 0.075 * u)
            h = 0.016 if i % 2 else 0.01
            m.box((0.004, 0.0012, h), at=(u, side * (t / 2 + 0.0002), v), rot=(0, rr.uniform(-25, 25), 0),
                  color='#1a6f8a').material('glow', glow=p.rune, strength=2.2)

    # ---- the haft: ash, a little thicker at the grip, with a cap above the head
    haft = m.lathe([(HAFT_R * 1.08, 0.02), (HAFT_R * 1.12, 0.3), (HAFT_R, 0.6), (HAFT_R * 0.95, TOP)],
                   segments=12, color=p.wood)
    haft.wear(grain=0.9, dirt=0.3, edges=0.3)
    brass.append(m.cylinder(HAFT_R * 1.1, 0.03, at=(0, 0, TOP - 0.012), segments=12, color=p.brass))
    brass.append(m.sphere(HAFT_R * 1.0, at=(0, 0, TOP + 0.004), scale=(1, 1, 0.8), subdiv=2, color=p.brass))

    # leather wrap: overlapping bands, each turn tilted a little the other way
    z0, z1, turns = 0.06, 0.34, 11
    step = (z1 - z0) / turns
    for i in range(turns):
        z = z0 + step * (i + 0.5)
        band = m.cylinder(HAFT_R * 1.12 + 0.0032, step * 1.25, at=(0, 0, z), segments=12, color=p.leather,
                          rot=(7 if i % 2 else -7, 3, 0))
        band.paint_where(f.shade(p.leather, 0.75), lambda c, z=z: c.z < z - step * 0.45, per='corner')
        band.wear(dirt=0.4, edges=0.3)
    for z in (z0 - 0.004, z1 + 0.004):
        m.torus(HAFT_R * 1.2 + 0.002, 0.003, at=(0, 0, z), segments=16, sides=6, color=f.shade(p.leather, 0.8))

    # pommel: a brass knob with a ring of studs
    brass.append(m.lathe([(0.0, 0.0), (0.02, 0.0), (0.026, 0.012), (0.024, 0.026), (HAFT_R * 1.1, 0.036),
                          (0.0, 0.036)], segments=16, color=p.brass))
    for k in range(6):
        a = math.radians(60 * k)
        brass.append(m.sphere(0.0045, at=(0.025 * math.cos(a), 0.025 * math.sin(a), 0.014), subdiv=1, color=p.brass))
    for part in brass:
        part.material('metal').wear(scratches=0.3, edges=0.4)

    m.weather(ctx.rng, edge_wear=0.06, cavity=0.3, ground_ao=0.0, face_jitter=0.015)
    return m.done(smooth_angle=40)
