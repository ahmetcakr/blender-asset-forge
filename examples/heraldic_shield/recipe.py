"""A heater shield built from a picture (reference.png, drawn by draw_reference.py): the outline,
the sun, the chevron and every rivet are traced from it, the picture is projected onto the front,
and the back is planks with leather straps and a grip.

Shows the reference workflow: META['reference'] pairs picture pixels with model points once;
f.trace() cuts shapes out of the picture in those coordinates; Part.project() paints the picture
onto the front faces (depth makes its carving relief); every build checks the silhouette against
the picture (stats.match) and draws the overlay in the preview.
"""

import math

import forge as f

S = 0.9 / 970                       # m per px: the shield is 970 px tall in the picture, 0.9 m built


def P(x, y):                        # picture pixel -> model (X, Z); the point of the shield at z = 0
    return ((x - 450) * S, (1040 - y) * S)


META = {
    'name': 'heraldic_shield',
    'reference': {'px': ((0, 0), (900, 1100)), 'to': (P(0, 0), P(900, 1100))},
    'budget': {'tris': 12000, 'size': {'z': [0.88, 0.93]}, 'match': 0.9},
    'focus': [(0, -0.05, 0.71, 0.14), (0.25, 0.0, 0.5, 0.12), (0, 0.06, 0.55, 0.2)],
    'params': {'wood': '#7a5232', 'leather': '#5a3520', 'iron': '#a3a09b'},
    'texture': 2048,
}

T = 0.028                           # board thickness
FRONT = -T / 2                      # y of the front face before the curve


def bulge(v):                       # the board curves back toward its sides
    return (v.x, v.y + 0.2 * v.x * v.x, v.z)


def build(ctx):
    p = ctx.params
    m = f.Mesh(ctx.name)

    # ---- the board, cut along its planks so the back can be painted plank by plank
    outline = f.trace('shape', simplify=2.0)[0]
    board = m.extrude(outline, T, plane='XZ', color=p.wood)
    xs = [i * 0.11 for i in range(-3, 4)]
    for x in xs:
        board.cut((x + 0.055, 0, 0), normal=(1, 0, 0))
    rng = ctx.random('planks')
    shades = [f.shade(p.wood, 0.85 + 0.3 * rng.random()) for _ in range(8)]
    for i, x in enumerate(xs + [0.44]):
        lo = x - 0.055
        board.paint_where(shades[i], lambda c, lo=lo: c.y > 0 and lo <= c.x < lo + 0.11, per='face')
    board.wear(grain=0.8, dirt=0.35, edges=0.4)

    # ---- the rim: a band of short iron plates following the traced outline, a little inside it
    pts = f.trace('shape', simplify=5.0)[0]
    n = len(pts)
    cx = sum(u for u, _ in pts) / n
    cz = sum(v for _, v in pts) / n
    rim = []
    for i in range(n):
        (u0, v0), (u1, v1) = pts[i], pts[(i + 1) % n]
        du, dv = u1 - u0, v1 - v0
        ln = math.hypot(du, dv)
        if ln < 1e-4:
            continue
        nu, nv = -dv / ln, du / ln                          # left normal; flip it toward the middle
        mu, mv = (u0 + u1) / 2, (v0 + v1) / 2
        if (cx - mu) * nu + (cz - mv) * nv < 0:
            nu, nv = -nu, -nv
        w = 0.036
        rim.append(m.box((ln + 0.008, T + 0.012, w), at=(mu + nu * w / 2, 0, mv + nv * w / 2),
                         rot=(0, -math.degrees(math.atan2(dv, du)), 0), color='#c99a3a'))

    # ---- raised charges: the sun's rays, its disc, and the chevron, traced from the picture
    rays = f.trace('light', threshold=0.5, pick=(450, 140), region=((280, 100), (620, 440)), simplify=1.0)[0]
    charges = [m.extrude(rays, 0.008, at=(0, FRONT - 0.003, 0), plane='XZ', color='#e0ae3c')]
    sun = P(450, 270)
    charges.append(m.cylinder(80 * S, 0.012, at=(sun[0], FRONT - 0.005, sun[1]), axis='Y', segments=32,
                              color='#eec04a').bevel(0.003))
    chevron = f.trace('light', threshold=0.8, pick=(450, 560), region=((150, 440), (760, 900)), simplify=1.0)[0]
    charges.append(m.extrude(chevron, 0.006, at=(0, FRONT - 0.002, 0), plane='XZ', color='#dfe3e8'))

    # ---- rivets: one dome on every light dot the picture has on its bordure
    rivets = []
    for dot in f.trace('color', color='#fae296', tolerance=0.18, min_area=12, simplify=0.5):
        u = sum(a for a, _ in dot) / len(dot)
        v = sum(b for _, b in dot) / len(dot)
        rivets.append(m.sphere(0.009, at=(u, FRONT - 0.003, v), scale=(1, 1, 1), subdiv=1, color='#f2d98a'))

    # ---- the back: two leather straps for the forearm and a wooden grip
    back = T / 2
    straps = []
    for z, w in ((0.6, 0.36), (0.42, 0.3)):
        straps.append(m.box((w, 0.008, 0.045), at=(0.02, back + 0.003, z), color=p.leather, bevel=0.002))
        for sx in (-1, 1):
            rivets.append(m.sphere(0.008, at=(0.02 + sx * (w / 2 - 0.02), back + 0.007, z), subdiv=1, color=p.iron))
    straps.append(m.box((0.045, 0.03, 0.13), at=(-0.1, back + 0.02, 0.52), color=f.shade(p.wood, 0.8), bevel=0.008))
    for z in (0.47, 0.57):
        straps.append(m.box((0.06, 0.02, 0.018), at=(-0.1, back + 0.008, z), color=p.iron, bevel=0.002))

    # curve everything with the board, then lay the picture on the front
    m.all.deform(bulge)
    for part in rim:
        part.material('metal').wear(scratches=0.3, edges=0.5, dirt=0.3)
    for part in charges:
        part.material('metal').wear(scratches=0.25, edges=0.4)
    for part in rivets:
        part.material('metal')
    for part in straps:
        part.wear(dirt=0.4, edges=0.3)
    m.all.project(depth=0.0012)

    m.weather(ctx.rng, edge_wear=0.08, cavity=0.35, ground_ao=0.0, face_jitter=0.02)
    return m.done(smooth_angle=35)
