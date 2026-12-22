"""Skull-helm dagger: dark-fantasy dagger, 0.60 m long.
Parts: round pommel with serpent emblem, black leather grip with 8 studs, engraved guard plate,
a bone skull seen through a spiked helmet (8 spikes), polished steel blade with etched fuller.
Proportions from the reference (px): total 1474; blade 726 long x 92 wide (1 : 7.9);
helmet 222 wide x 368 high; guard 203 wide; pommel 100; grip 70 x 245.
Blade : total = 0.49; helmet width : blade width = 2.4.
"""
import forge as f

S = 0.60 / 1474            # m per px
CX, TIP = 247, 1520


def P(x, y):
    return ((x - CX) * S, (TIP - y) * S)


def Z(y):
    return (TIP - y) * S


META = {
    'name': 'skull_helm_dagger',
    'budget': {'tris': 7000, 'size': {'z': [0.57, 0.63]}},
    'reference': {'px': ((0, 0), (496, 1568)), 'to': (P(0, 0), P(496, 1568))},
    'texture': 1024,
    'focus': [(0, 0, Z(610), 0.07), (0, 0, Z(300), 0.06)],
}

METAL = '#9a968e'
BONE = '#b5a88c'
STEEL = '#c9cfd6'
LEATHER = '#2a2826'


def build(ctx):
    m = f.Mesh(ctx.name)

    # --- blade ---
    bl = f.trace('shape', region=((185, 800), (310, 1525)), blur=2, simplify=3)[0]
    blade = m.blade(bl, thickness=0.009, edge=0.011, color=STEEL)
    blade.material('polished').project().wear(scratches=0.35, brushed=0.6)
    # tang hidden in the skull, ties blade to guard
    m.box((0.02, 0.008, Z(440) - Z(810)), at=(0, 0, Z(810)), anchor='base', color=METAL).material('metal')

    # --- helmet + skull ---
    # dark eye sockets read as background: blur closes them, holes=True keeps only the outer rim
    helm_o = f.trace('shape', region=((132, 438), (362, 798)), blur=10, simplify=2,
                     holes=True, pick=(247, 520))[0][0]
    # The skull shows through the helmet's face opening and sits BEHIND its face bands: it comes
    # from the helmet's own relief and picture. A colour-traced bone layer on top caught ragged
    # slivers that stood out from the side as white shards.
    helm = m.inflate(helm_o, 0.045, back=0.04, color=METAL, step=0.004, detail=0.0015,
                     detail_size=0.008)
    helm.material('metal').wear(dirt=0.4, edges=0.5, scratches=0.2)
    # no user note: a skull helm reads the same from behind, so the face goes on both sides
    helm.project(sides='both', depth=0.0015)

    # spikes: 2 per side, 4 on top
    sp = []
    for y in (545, 665):
        z = Z(y)
        for s in (1, -1):
            x0 = 0.044 * s
            sp.append(m.cone(0.0045, 0.026, at=(x0, -0.004, z), axis='X' if s > 0 else '-X', segments=8))
    for (bx, by, tx, ty, r) in ((190, 458, 183, 412, 0.0045), (304, 458, 312, 412, 0.0045),
                                (152, 478, 136, 445, 0.0035), (342, 478, 358, 445, 0.0035)):
        b, t = P(bx, by), P(tx, ty)
        v = (t[0] - b[0], 0, t[1] - b[1])
        L = (v[0] ** 2 + v[2] ** 2) ** 0.5
        sp.append(m.cone(r, L + 0.006, at=(b[0] - v[0] / L * 0.006, 0.0, b[1] - v[2] / L * 0.006),
                         axis=(v[0], 0, v[2]), segments=8))
    for c in sp:
        c.paint(METAL).material('metal')

    # --- guard plate ---
    # drawn, not traced: against the dark backdrop the trace frayed on the dark engraving and
    # caught the helmet's top spikes. An arched plate, symmetric about the grip (px 247).
    top_pts, bot_pts = [], []
    for i in range(15):
        t = -1 + 2 * i / 14
        x = 247 + 101 * t
        top_pts.append(P(x, 368 + 22 * t * t))
        bot_pts.append(P(x, 438 + 3 * t * t))
    g_o = top_pts + bot_pts[::-1]
    # a pillow plate, not a cut box: its picture goes on both faces and the box's open
    # engraving no longer shows through as dark holes on the back
    guard = m.inflate(g_o, 0.018, back=0.018, profile='flat', rim=0.004, color=METAL)
    guard.material('metal').wear(dirt=0.3, edges=0.5)
    guard.project(sides='both', depth=0.0015)

    # --- grip ---
    r = 35 * S
    gz0, gz1 = Z(376), Z(128)
    m.cylinder(r, gz1 - gz0, at=(0, 0, gz0), anchor='base', segments=12, color=LEATHER) \
        .material('matte').wear(dirt=0.2)
    for i in range(9):
        y = 150 + i * 29.5
        m.torus(r, 0.0016, at=(0, 0, Z(y)), segments=12, sides=4, color='#3a3734')
    for i in range(8):
        y = 136 + i * 29.5
        m.sphere(0.0022, at=(0, -r + 0.0004, Z(y)), subdiv=1, color='#c9c6c0').material('polished')
    m.cylinder(40 * S, 28 * S, at=(0, 0, Z(376)), anchor='base', segments=14, color=METAL).material('metal')

    # --- pommel ---
    pc = Z(90)
    pom = m.cylinder(50 * S, 0.014, at=(0, 0, pc), axis='Y', segments=24, color=METAL)
    pom.bevel(0.002).material('metal').project(sides='both', depth=0.0015).wear(edges=0.5, dirt=0.3)
    m.cylinder(0.009, 0.012, at=(0, 0, Z(140)), anchor='base', segments=10, color=METAL).material('metal')

    m.weather(ctx.rng, edge_wear=0.06, cavity=0.3, ground_ao=0.0, face_jitter=0.02)
    return m.done(smooth_angle=40)
