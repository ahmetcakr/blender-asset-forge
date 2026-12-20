"""A six-sided iron lantern, 0.66 m with its handle: glowing amber panes, a flared roof with a
finial and a ring, and a stepped base; a candle burns behind, the iron worn and rusted.

Shows surfaces and wear together: material('metal') on the iron, material('glass') on the panes,
material('glow') on the candle flame, and wear(rust, dirt, edges) baked into textures on the iron only.
"""

import math

import forge as f

META = {
    'name': 'iron_lantern',
    'budget': {'tris': 6000, 'size': {'z': [0.62, 0.70]}},
    'focus': [(0, -0.12, 0.5, 0.13), (0, -0.14, 0.22, 0.12), (0.1, -0.1, 0.04, 0.1)],
    'params': {'iron': '#84827e', 'glass': '#f6e0b8', 'glow': '#ffa53a', 'rust': 0.4},
    'texture': 1024,
}

R = 0.13            # corner radius of the body
Z0, Z1 = 0.075, 0.40  # body bottom and top


def corners(r, z, turn=0.0):
    return [(r * math.cos(math.radians(60 * k + turn)), r * math.sin(math.radians(60 * k + turn)), z)
            for k in range(6)]


def build(ctx):
    p = ctx.params
    m = f.Mesh(ctx.name)
    iron, dark = p.iron, f.shade(p.iron, 0.88)
    parts = []

    # Stepped base: a hex plinth with a chamfered lip, on six small feet.
    parts.append(m.lathe([(0.0, 0.018), (0.150, 0.018), (0.156, 0.03), (0.150, 0.042), (0.138, 0.048),
                          (0.138, 0.062), (0.146, Z0), (0.0, Z0)], segments=6, color=iron))
    for x, y, _ in corners(0.13, 0.0):
        parts.append(m.sphere(0.02, at=(x, y, 0.017), scale=(1, 1, 0.9), subdiv=1, color=dark))

    # Six thin panes of amber glass, and inside them a candle on a dish with its flame.
    apothem = (R - 0.004) * math.cos(math.radians(30))
    panes = []
    for k in range(6):
        a = math.radians(60 * k + 30)
        pane = m.box((R - 0.004, 0.003, Z1 - Z0), at=(apothem * math.cos(a), apothem * math.sin(a), (Z0 + Z1) / 2),
                     rot=(0, 0, 60 * k + 30 + 90), color=p.glass)
        pane.material('glass')
        panes.append(pane)
    m.cylinder(0.05, 0.008, at=(0, 0, Z0 + 0.004), segments=16, anchor='base', color=iron).material('metal')
    top = Z0 + 0.13
    candle = m.lathe([(0.0, Z0 + 0.01), (0.034, Z0 + 0.01), (0.034, top - 0.008), (0.031, top),
                      (0.0, top - 0.004)], segments=16, color='#eadfc6')
    candle.deform(lambda v: (v.x, v.y, v.z + (0.005 * math.sin(7 * math.atan2(v.y, v.x)) if v.z > top - 0.03 else 0)))
    m.cylinder(0.0025, 0.016, at=(0, 0, top + 0.004), segments=6, color='#2a2018')
    m.sphere(0.014, at=(0, 0, top + 0.03), scale=(1, 1, 2.4), subdiv=2, color='#c86a10').material(
        'glow', glow=p.glow, strength=14.0)

    # Frame: square corner posts, rails top, middle and bottom, a cross bar on every pane.
    for i, (x, y, _) in enumerate(corners(R + 0.004, 0)):
        parts.append(m.box((0.016, 0.016, Z1 - Z0 + 0.01), at=(x, y, (Z0 + Z1) / 2),
                           rot=(0, 0, 60 * i + 45), color=iron, bevel=0.002))
    for z, h in ((Z0 + 0.006, 0.014), (Z1 - 0.006, 0.016)):     # floor and ceiling plates
        parts.append(m.cylinder(R + 0.008, h, at=(0, 0, z), segments=6, color=iron).bevel(0.0015))
    for k in range(6):                       # the middle rail: one bar along each pane
        a = math.radians(60 * k + 30)
        r = (R + 0.002) * math.cos(math.radians(30))
        parts.append(m.box((R + 0.006, 0.008, 0.008), at=(r * math.cos(a), r * math.sin(a), Z0 + 0.7 * (Z1 - Z0)),
                           rot=(0, 0, 60 * k + 30 + 90), color=iron))
    for k in range(6):                      # a thin vertical muntin in the middle of each pane
        a = math.radians(60 * k + 30)
        r = (R - 0.001) * math.cos(math.radians(30))
        parts.append(m.box((0.007, 0.006, Z1 - Z0 - 0.02), at=(r * math.cos(a), r * math.sin(a), (Z0 + Z1) / 2),
                           rot=(0, 0, 60 * k + 30 + 90), color=iron))

    # Door handle and hinge on the front pane (-Y).
    front = -R * math.cos(math.radians(30)) - 0.006
    parts.append(m.torus(0.012, 0.0028, at=(0.05, front - 0.004, 0.22), axis='Y', segments=10, sides=4, color=iron))
    for z in (0.12, 0.34):
        parts.append(m.cylinder(0.006, 0.03, at=(-0.064, front + 0.001, z), segments=8, color=iron))

    # Roof: a flared hex dome over an overhanging eave, then a neck, a finial and a ring.
    parts.append(m.lathe([(0.0, Z1), (0.168, Z1 + 0.004), (0.172, Z1 + 0.016), (0.160, Z1 + 0.022),
                          (0.118, Z1 + 0.05), (0.082, Z1 + 0.085), (0.056, Z1 + 0.112),
                          (0.040, Z1 + 0.128), (0.0, Z1 + 0.13)], segments=6, color=iron))
    # chimney cap with vent holes faked as a dark band
    cap = m.lathe([(0.0, Z1 + 0.125), (0.040, Z1 + 0.125), (0.046, Z1 + 0.14), (0.046, Z1 + 0.16),
                   (0.030, Z1 + 0.175), (0.0, Z1 + 0.18)], segments=12, color=iron)
    cap.paint_where('#3a332d', lambda c: Z1 + 0.142 < c.z < Z1 + 0.155, per='corner')
    parts.append(cap)
    parts.append(m.sphere(0.018, at=(0, 0, Z1 + 0.19), subdiv=2, color=iron))
    ring = m.torus(0.04, 0.0065, at=(0, 0, Z1 + 0.245), axis='Y', segments=20, sides=6, color=iron)
    parts.append(ring)

    # Roof ribs along each roof corner, with a little curl at the eave.
    for k in range(6):
        a = math.radians(60 * k)
        ca, sa = math.cos(a), math.sin(a)
        path = [(rr * ca, rr * sa, z) for rr, z in
                ((0.17, Z1 + 0.018), (0.158, Z1 + 0.026), (0.122, Z1 + 0.056), (0.084, Z1 + 0.09), (0.05, Z1 + 0.122))]
        parts.append(m.sweep(path, [(-0.004, -0.004), (0.004, -0.004), (0.004, 0.004), (-0.004, 0.004)],
                             scales=[1.2, 1.0, 1.0, 0.9, 0.7], color=iron))
        parts.append(m.sphere(0.009, at=(0.17 * ca, 0.17 * sa, Z1 + 0.014), subdiv=1, color=iron))

    for part in parts:
        part.material('metal').wear(rust=p.rust, dirt=0.35, edges=0.55, scratches=0.15)

    m.weather(ctx.rng, edge_wear=0.08, cavity=0.35, ground_ao=0.3, face_jitter=0.02)
    for pane in panes:    # glass stays clean: shading baked into it would tint the light through it
        pane.paint(p.glass)
    return m.done(smooth_angle=40)
