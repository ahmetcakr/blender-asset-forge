"""A treasure chest, lid thrown open: plank walls and a barrel lid, iron straps, corner plates and
rivets, a lock plate with its hasp, ring handles, and a heap of gold coins with gems and a goblet.

Shows building from many small parts with ctx.random streams (every plank, coin and gem is placed
by a seeded generator, so --seed gives another heap), rotating a group of parts around a hinge, and
three kinds of wear on one model: dirt and worn edges on the wood, rust on the iron, scratches on
the gold, and wood grain that follows each plank.
"""

import math

import forge as f

META = {
    'name': 'treasure_chest',
    'budget': {'tris': 30000, 'size': {'x': [0.7, 0.9], 'z': [0.6, 0.95]}},
    'focus': [(0, -0.25, 0.3, 0.14), (0.05, 0.0, 0.5, 0.2), (0.37, 0, 0.28, 0.12)],
    'params': {'wood': '#6a3d22', 'iron': '#8d8a85', 'gold': '#e2b448', 'coins': 520, 'open': 105.0},
    'texture': 2048,
}

W, D, H = 0.72, 0.46, 0.40      # body width (X), depth (Y), height (Z)
T = 0.026                       # plank thickness
R = D / 2                       # lid radius


def build(ctx):
    p = ctx.params
    m = f.Mesh(ctx.name)
    rng = ctx.random('planks')
    wood_parts, iron_parts, gold_parts, lid = [], [], [], []

    def plank_color():
        return f.shade(f.mix(p.wood, '#5e3a24', rng.random() * 0.6), 0.9 + rng.random() * 0.2)

    # ---- body: four planks a wall, a bottom
    n = 4
    for i in range(n):
        z = H * (i + 0.5) / n
        h = H / n - 0.004
        for sy in (-1, 1):   # front and back
            wood_parts.append(m.box((W, T, h), at=(0, sy * (D / 2 - T / 2), z), color=plank_color(), bevel=0.004)
                              .jitter(0.0015, rng))
        for sx in (-1, 1):   # the sides, between front and back
            wood_parts.append(m.box((T, D - 2 * T, h), at=(sx * (W / 2 - T / 2), 0, z), color=plank_color(),
                                    bevel=0.004).jitter(0.0015, rng))
    wood_parts.append(m.box((W - 2 * T, D - 2 * T, 0.02), at=(0, 0, 0.03), color=f.shade(p.wood, 0.6)))

    # ---- iron: corner plates, a band round the top and the bottom, two straps over the front
    def rivet(x, y, z, r=0.0065):
        iron_parts.append(m.sphere(r, at=(x, y, z), scale=(1, 1, 1), subdiv=1, color=p.iron))

    for sx in (-1, 1):
        for sy in (-1, 1):
            x, y = sx * (W / 2 + 0.002), sy * (D / 2 + 0.002)
            iron_parts.append(m.box((0.004, 0.09, H + 0.004), at=(x, y - sy * 0.043, H / 2), color=p.iron))
            iron_parts.append(m.box((0.09, 0.004, H + 0.004), at=(x - sx * 0.043, y, H / 2), color=p.iron))
            for z in (0.04, H / 2, H - 0.04):
                rivet(x + 0.002 * sx, y - sy * 0.06, z)
                rivet(x - sx * 0.06, y + 0.002 * sy, z)
            # a squat iron foot under each corner
            iron_parts.append(m.box((0.07, 0.07, 0.03), at=(sx * (W / 2 - 0.03), sy * (D / 2 - 0.03), -0.002),
                                    color=p.iron, bevel=0.006, anchor='base'))
    for z in (0.025, H - 0.022):        # bands round the body: four flat bars each
        for sy in (-1, 1):
            iron_parts.append(m.box((W + 0.01, 0.005, 0.028), at=(0, sy * (D / 2 + 0.0025), z), color=p.iron, bevel=0.0015))
        for sx in (-1, 1):
            iron_parts.append(m.box((0.005, D + 0.01, 0.028), at=(sx * (W / 2 + 0.0025), 0, z), color=p.iron, bevel=0.0015))
    for sx in (-1, 1):
        x = sx * 0.2
        for sy in (-1, 1):
            iron_parts.append(m.box((0.045, 0.005, H), at=(x, sy * (D / 2 + 0.004), H / 2), color=p.iron))
            for z in (0.08, 0.16, 0.24, 0.32):
                rivet(x, sy * (D / 2 + 0.007), z)

    # lock plate with a keyhole, on the front
    iron_parts.append(m.box((0.1, 0.008, 0.12), at=(0, -D / 2 - 0.006, H - 0.075), color=p.iron, bevel=0.006))
    key = [(0, 0.012), (0.008, 0.005), (0.004, -0.002), (0.006, -0.024), (-0.006, -0.024), (-0.004, -0.002),
           (-0.008, 0.005)]
    m.extrude(key, 0.004, at=(0, -D / 2 - 0.0105, H - 0.07), plane='XZ', color='#1a1410')
    for x, z in ((-0.038, H - 0.03), (0.038, H - 0.03), (-0.038, H - 0.12), (0.038, H - 0.12)):
        rivet(x, -D / 2 - 0.011, z, 0.005)

    # ring handles on the sides
    for sx in (-1, 1):
        x = sx * (W / 2 + 0.004)
        iron_parts.append(m.box((0.014, 0.07, 0.035), at=(x, 0, H * 0.72), color=p.iron, bevel=0.004))
        iron_parts.append(m.torus(0.045, 0.007, at=(sx * (W / 2 + 0.012), 0, H * 0.72 - 0.04), axis='X',
                                  segments=16, sides=6, color=p.iron))

    # ---- the lid: planks round a half cylinder, end caps, straps, then turned open on the hinge
    planks = 7
    for i in range(planks):
        a0, a1 = 180 * i / planks, 180 * (i + 1) / planks
        phi = math.radians((a0 + a1) / 2)
        chord = 2 * (R - T / 2) * math.sin(math.radians(a1 - a0) / 2)
        lid.append(m.box((W - 0.004, chord + 0.002, T), at=(0, (R - T / 2) * math.cos(phi), H + (R - T / 2) * math.sin(phi)),
                         rot=(math.degrees(phi) + 90, 0, 0), color=plank_color(), bevel=0.003))
        wood_parts.append(lid[-1])
    cap = [((R - 0.001) * math.cos(math.radians(a)), H + (R - 0.001) * math.sin(math.radians(a))) for a in range(0, 181, 15)]
    for sx in (-1, 1):
        lid.append(m.extrude(cap, T, at=(sx * (W / 2 - T / 2), 0, 0), plane='YZ', color=plank_color()))
        wood_parts.append(lid[-1])
    for x in (-0.2, 0.2, -W / 2 + 0.03, W / 2 - 0.03):          # straps over the lid
        wide = 0.045 if abs(x) < 0.3 else 0.05
        for k in range(14):
            phi = math.radians(180 * (k + 0.5) / 14)
            chord = 2 * (R + 0.003) * math.sin(math.radians(180 / 14) / 2) + 0.003
            lid.append(m.box((wide, chord, 0.005), at=(x, (R + 0.003) * math.cos(phi), H + (R + 0.003) * math.sin(phi)),
                             rot=(math.degrees(phi) + 90, 0, 0), color=p.iron))
            iron_parts.append(lid[-1])
            if k % 3 == 1 and abs(x) < 0.3:
                lid.append(m.sphere(0.006, at=(x, (R + 0.007) * math.cos(phi), H + (R + 0.007) * math.sin(phi)),
                                    subdiv=1, color=p.iron))
                iron_parts.append(lid[-1])
    # the hasp hangs from the lid's front edge
    lid.append(m.box((0.05, 0.007, 0.1), at=(0, -R - 0.006, H - 0.03), color=p.iron, bevel=0.004))
    iron_parts.append(lid[-1])
    lid.append(m.torus(0.014, 0.004, at=(0, -R - 0.012, H - 0.07), axis='Y', segments=10, sides=4, color=p.iron))
    iron_parts.append(lid[-1])
    for part in lid:
        part.rotate((-p.open, 0, 0), pivot=(0, D / 2, H))

    # ---- the treasure: a mound of gold under a layer of loose coins, gems and a goblet
    ax, ay, top = W / 2 - T - 0.006, D / 2 - T - 0.006, 0.1
    base = H - 0.04

    def heap(x, y):     # height of the gold surface at (x, y)
        k = 1 - (x / ax) ** 2 - (y / ay) ** 2
        return base + top * max(k, 0) ** 0.9

    mound = m.sphere(1.0, at=(0, 0, base), scale=(ax, ay, top), subdiv=3, color=f.shade(p.gold, 0.8))
    mound.deform(lambda v: (v.x, v.y, heap(v.x, v.y) - 0.004 if v.z >= base else base - 0.02))
    gold_parts.append(mound)
    cr = ctx.random('coins')
    placed = 0
    while placed < p.coins:
        x, y = (cr.random() * 2 - 1) * ax, (cr.random() * 2 - 1) * ay
        if (x / ax) ** 2 + (y / ay) ** 2 > 1:
            continue
        z = heap(x, y)
        gx = (heap(x + 0.01, y) - heap(x - 0.01, y)) / 0.02      # slope: coins lie along the heap
        gy = (heap(x, y + 0.01) - heap(x, y - 0.01)) / 0.02
        tilt = (math.degrees(math.atan(gy)) + cr.uniform(-12, 12), -math.degrees(math.atan(gx)) + cr.uniform(-12, 12),
                cr.uniform(0, 360))
        coin = m.cylinder(0.017, 0.004, at=(x, y, z + 0.001), rot=tilt, segments=12,
                          color=f.shade(p.gold, cr.uniform(0.85, 1.1)))
        gold_parts.append(coin)
        placed += 1
    for x, y, rz in ((-0.12, -0.33, 20), (0.1, -0.36, 70), (0.16, -0.31, 140), (-0.3, -0.3, 5)):   # spilled
        gold_parts.append(m.cylinder(0.017, 0.0035, at=(x, y, 0.00175), rot=(0, 0, rz), segments=10, color=p.gold))
    gold_parts.append(m.cylinder(0.017, 0.0035, at=(0.33, -0.245, 0.03), rot=(75, 0, 10), segments=10, color=p.gold))

    gems = ctx.random('gems')
    for color in ('#c3182c', '#1f9a52', '#2453c8', '#c3182c', '#8a2bc4'):
        x, y = gems.uniform(-0.6, 0.6) * ax, gems.uniform(-0.5, 0.5) * ay
        m.sphere(0.02, at=(x, y, heap(x, y) + 0.008), scale=(1, 0.8, 0.7), subdiv=1, color=color,
                 rot=(0, 0, gems.uniform(0, 90))).material('shiny')

    goblet = m.lathe([(0.0, 0.0), (0.04, 0.0), (0.04, 0.007), (0.014, 0.016), (0.008, 0.05), (0.016, 0.06),
                      (0.012, 0.068), (0.03, 0.08), (0.05, 0.1), (0.056, 0.15), (0.052, 0.152), (0.046, 0.11),
                      (0.0, 0.085)], segments=20, color=p.gold)
    gx0, gy0 = 0.15, 0.05
    goblet.rotate((18, -22, 0), pivot=(0, 0, 0)).move(gx0, gy0, heap(gx0, gy0) - 0.035)
    gold_parts.append(goblet)
    for k in range(6):   # a ring of red stones round the goblet's stem knot
        a = math.radians(60 * k)
        gem = m.sphere(0.006, at=(0.016 * math.cos(a), 0.016 * math.sin(a), 0.064), subdiv=1, color='#c3182c')
        gem.rotate((18, -22, 0), pivot=(0, 0, 0)).move(gx0, gy0, heap(gx0, gy0) - 0.035).material('shiny')

    for part in wood_parts:
        part.wear(dirt=0.45, edges=0.5, scratches=0.15, grain=0.85)
    for part in iron_parts:
        part.material('metal').wear(rust=0.3, edges=0.4, dirt=0.3)
    for part in gold_parts:
        part.material('polished').wear(scratches=0.2)

    m.weather(ctx.rng, edge_wear=0.1, cavity=0.4, ground_ao=0.3, face_jitter=0.03)
    return m.done(smooth_angle=35)
