import math
import forge as f

# Winged amethyst greatsword, 1.5 m overall, stylized fantasy, point down.
# Proportions from the picture (px): total 1485, wing span 528, blade 780 long x 170 wide (0.22),
# guard medallion r 90, grip 50 wide x 280 long, pommel star 160 wide.
S = 1.5 / 1485


def P(x, y):
    return ((x - 294) * S, (1526 - y) * S)


META = {
    'name': 'winged_amethyst_greatsword',
    'budget': {'tris': 5000, 'size': {'z': [1.45, 1.55], 'x': [0.5, 0.56]}},
    'reference': {'px': ((0, 0), (588, 1568)), 'to': (P(0, 0), P(588, 1568))},
    'focus': [P(294, 600)[:1] + (0.0, P(294, 600)[1], 0.2), (0.0, 0.0, P(294, 120)[1], 0.12)],
    'texture': 1024,
}

GOLD = '#d4ad62'
SILVER = '#cfd0d4'
STEEL = '#c9cfd6'
PURPLE = '#4a2c6a'
GEM = '#9a6ae0'


def build(ctx):
    m = f.Mesh(ctx.name)

    # --- blade
    # From the medallion down: the gold ornament at its top is the blade's own, from the picture.
    # A separate gold block cut out of that stretch stood in front of the blade with straight sides.
    # The wing roots touch the blade's flaring top, so a box would take feathers too: keep the trace
    # within the blade's own shape (read off the picture: a narrow neck flaring to the shoulders).
    half = [(294, 674), (238, 674), (229, 700), (219, 730), (210, 755), (203, 772), (203, 1534), (294, 1534)]
    keep = [P(x, y) for x, y in half] + [P(588 - x, y) for x, y in reversed(half[1:-1])]
    bl = f.trace('shape', region=((200, 670), (388, 1534)), pick=(294, 1100), blur=2, simplify=3,
                 within=keep)[0]
    blade = m.blade(bl, thickness=0.016, edge=0.022, color=STEEL)
    blade.material('metal').wear(scratches=0.25, brushed=0.4)
    blade.project(sides='both')

    # --- wings (left traced, right mirrored)
    wing_parts = []
    outs = f.trace('shape', region=((25, 255), (232, 915)), blur=1, simplify=2, min_area=400)
    for o in outs:
        w = m.extrude(o, 0.03, at=(0, 0.012, 0), plane='XZ', color=GOLD)
        wing_parts.append(w)
        wing_parts.append(w.mirror('X'))
    for w in wing_parts:
        w.material('metal').project(sides='both')

    # --- guard medallion
    gx, gz = P(294, 600)
    disc = m.cylinder(0.092, 0.05, at=(0, 0, gz), axis='Y', segments=28, color=GOLD)
    rim = m.torus(0.088, 0.012, at=(0, 0, gz), axis='Y', segments=28, sides=6, color=GOLD)
    # four diamond spikes: top y 490, bottom 712, left x 185, right 403 (px)
    star = []
    for ang, r in ((90, 110), (180, 109), (270, 112), (0, 109)):
        a = math.radians(ang)
        star.append((math.cos(a) * r * S, gz + math.sin(a) * r * S))
        b = math.radians(ang + 45)
        star.append((math.cos(b) * 22 * S, gz + math.sin(b) * 22 * S))
    spikes = m.extrude(star, 0.07, at=(0, 0, 0), plane='XZ', color=GOLD)
    gem = m.sphere(0.031, at=(0, -0.022, gz), scale=(1, 0.6, 1), subdiv=2, color=GEM)
    gem.material('shiny')
    gem_b = gem.mirror('Y')
    for p in (disc, rim, spikes):
        p.material('metal').project(sides='both')
    gem.project(sides='both')
    gem_b.project(sides='both')

    # --- grip
    z_top, z_bot = P(294, 182)[1], P(294, 470)[1]
    grip = m.cylinder(0.025, z_top - z_bot + 0.02, at=(0, 0, (z_top + z_bot) / 2), segments=12, color=PURPLE)
    grip.wear(dirt=0.15)
    path, turns, n = [], 4.5, 60
    for i in range(n + 1):
        t = i / n
        a = t * turns * 2 * math.pi
        path.append((0.026 * math.cos(a), 0.026 * math.sin(a), z_bot + t * (z_top - z_bot)))
    spiral = m.sweep(path, [(-0.006, -0.002), (0.006, -0.002), (0.006, 0.002), (-0.006, 0.002)], color=SILVER)
    spiral.material('metal')
    for y, r, h in ((190, 0.03, 0.022), (338, 0.031, 0.03), (482, 0.036, 0.045)):
        ring = m.cylinder(r, h, at=(0, 0, P(294, y)[1]), segments=16, color=GOLD)
        ring.material('metal')
        for k in range(6):
            a = math.radians(k * 60 + 30)
            m.sphere(0.006, at=(r * math.cos(a), r * math.sin(a), P(294, y)[1]), subdiv=1,
                     color=GEM).material('shiny')

    # --- pommel
    po = f.trace('shape', region=((205, 38), (385, 176)), blur=1, simplify=2, min_area=300)
    for o in po:
        pm = m.extrude(o, 0.03, at=(0, 0, 0), plane='XZ', color=GOLD)
        pm.material('metal').project(sides='both')
    pz = P(294, 122)[1]
    pg = m.sphere(0.022, at=(0, -0.012, pz), scale=(1, 0.7, 1), subdiv=2, color=GEM)
    pg.material('shiny').project(sides='both')
    pg.mirror('Y').material('shiny').project(sides='both')

    return m.done(smooth_angle=35)
