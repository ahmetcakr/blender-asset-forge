"""A curved one-edged saber: a polished blade that widens before the tip, a gold crescent guard,
a glowing rune line along the blade, a wrapped grip and a gold pommel.

Shows the surface kinds: blade() gives a honed edge that catches light, material('polished')
and material('metal') make steel and gold shine, and material('glow') lights the runes. The
preview switches to the lit, reflective look by itself because the model has such parts.
Built pointing up (+Z) with the origin in the middle of the grip, where the hand holds it.
"""

import math

import forge as f

META = {
    'name': 'crescent_saber',
    'origin': 'keep',
    'budget': {'tris': 2500, 'size': {'z': [0.95, 1.15]}},
    'focus': [(0.02, 0, 0.05, 0.12), (0.06, 0, 0.82, 0.14)],   # guard and grip, the tip
    'params': {'length': 0.84, 'steel': '#c9cfd6', 'gold': '#d8a93e', 'grip': '#3a2418',
               'rune': '#2fb6ff'},
}


def build(ctx):
    p = ctx.params
    L = p.length
    m = f.Mesh(ctx.name)
    z0 = 0.075                       # blade root, just above the guard

    # Blade outline in X (across) and Z (along). The back (+X side) curves forward, the edge
    # follows it, and the last fifth widens into a yelman before the point.
    def back(t):                     # t 0..1 along the blade -> x of the back
        return 0.016 + 0.11 * t ** 2.2

    def width(t):
        w = 0.038 - 0.006 * t
        if t > 0.72:                 # the yelman: a widening, then the point
            k = (t - 0.72) / 0.28
            w += 0.022 * math.sin(min(k, 0.6) / 0.6 * math.pi / 2) - 0.06 * max(0.0, k - 0.6) ** 1.4 / 0.4 ** 1.4
        return max(w, 0.0)

    steps = 18
    ts = [i / steps for i in range(steps + 1)]
    root = z0 - 0.035                # the tang runs down into the guard
    edge_side = [(back(0) - width(0), root)] + [(back(t) - width(t), z0 + L * t) for t in ts[:-1]]
    tip = (back(1.0) + 0.012, z0 + L)
    back_side = [(back(t), z0 + L * t) for t in reversed(ts[:-1])] + [(back(0), root)]
    outline = edge_side + [tip] + back_side
    spine = range(len(edge_side) + 1, len(outline))    # the back stays blunt, except at the tip
    blade = m.blade(outline, thickness=lambda u, v: 0.0085 - 0.005 * (v - z0) / L, edge=0.009,
                    spine=[i for i in spine if outline[i][1] < z0 + L * 0.7],
                    spine_thickness=0.006, color=p.steel, edge_color=f.shade(p.steel, 1.35))
    blade.material('polished')

    # Runes: small glowing marks along the flat, on both faces.
    for i in range(5):
        t = 0.12 + i * 0.1
        x = back(t) - width(t) * 0.45
        for side in (-1, 1):
            r = m.box((0.006, 0.0016, 0.016 if i % 2 else 0.01), at=(x, side * 0.0036, z0 + L * t),
                      rot=(0, -8 - 25 * t, 0), color=p.rune)
            r.material('glow', glow=p.rune, strength=1.6)

    # Guard: a gold crescent whose horns point up along the blade.
    horn = [(math.cos(a) * 0.075, z0 - 0.006 + math.sin(a) * 0.05)
            for a in [math.radians(200 + 140 * i / 10) for i in range(11)]]
    inner = [(math.cos(a) * 0.05, z0 + 0.008 + math.sin(a) * 0.028)
             for a in [math.radians(340 - 140 * i / 10) for i in range(11)]]
    guard = m.extrude(horn + inner, 0.022, at=(0.01, 0, 0), plane='XZ', color=p.gold)
    guard.bevel(0.002).material('metal')
    m.sphere(0.012, at=(0.01, -0.012, z0 - 0.03), scale=(1, 0.5, 1), subdiv=2,
             color=p.rune).material('glow', glow=p.rune, strength=1.4)
    m.sphere(0.012, at=(0.01, 0.012, z0 - 0.03), scale=(1, 0.5, 1), subdiv=2,
             color=p.rune).material('glow', glow=p.rune, strength=1.4)

    # Grip: wrapped bands, then a gold ferrule and a pommel bent toward the edge side.
    bands = 8
    prof = [(0.0135 + (0.0015 if i % 2 else 0.0), -0.075 + i * 0.14 / bands) for i in range(bands + 1)]
    m.lathe([(0.0, -0.075)] + prof + [(0.0, z0 - 0.01)], segments=10,
            colors=[p.grip] * (len(prof) + 1), at=(0.01, 0, 0))
    m.cylinder(0.017, 0.014, at=(0.01, 0, -0.082), color=p.gold).material('metal')
    pommel = m.sphere(0.02, at=(0.004, 0, -0.1), scale=(1.1, 0.8, 1.2), subdiv=2, color=p.gold)
    pommel.material('metal')
    m.weather(ctx.rng, edge_wear=0.15, cavity=0.25, ground_ao=0.0, face_jitter=0.02)
    return m.done()
