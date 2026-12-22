"""Demonic skull sword: dark-fantasy bastard sword, 1.35 m.
Parts: horned skull pommel, leather grip with barbed wire and iron bands, bone skull guard with
ram horns and claw wings, long dark steel blade with fuller and runes.
Proportions (px): total 1484; grip 300 (0.20); guard span 470 : blade width 70 = 6.7;
blade 870 long : 70 wide = 12.4; guard skull 120 wide.
Colors: steel #545555, iron #686662, bone #bab2a4, leather #413f3c, rusty wire #7a4a30.
"""
import math
import forge as f

S = 1.35 / 1484            # m per px
CX, TIP = 294, 1529


def P(x, y):
    return ((x - CX) * S, (TIP - y) * S)


def Z(y):
    return (TIP - y) * S


META = {
    'name': 'skull_sword',
    'budget': {'tris': 10000, 'size': {'z': [1.30, 1.40], 'x': [0.38, 0.48]}},
    'reference': {'px': ((0, 0), (588, 1568)), 'to': (P(0, 0), P(588, 1568))},
    'focus': [(0, 0, Z(540), 0.18), (0, 0, Z(90), 0.08)],
    'texture': 1024,
}


def build(ctx):
    m = f.Mesh(ctx.name)

    # blade
    out = f.trace('light', threshold=0.10, region=((222, 605), (366, 1535)), blur=2, simplify=3)[0]
    z_top = Z(640)
    blade = m.blade(out, thickness=lambda u, v: 0.004 + 0.009 * min(1.0, v / 0.5),
                    edge=0.012, color='#7c7e80', edge_color='#a4a7aa')
    blade.material('metal').project(depth=0.0015, sides='both').wear(scratches=0.4, brushed=0.5)

    # guard (claw wings and horns), iron
    g_out = [o for o in f.trace('light', threshold=0.10, region=((55, 424), (535, 655)), blur=4,
                               simplify=1.5, min_area=60)
             if max(p[0] for p in o) - min(p[0] for p in o) > 0.08]
    guards = []
    for o in g_out:
        gp = m.inflate(o, 0.016, back=0.016, step=0.008, color='#8a8680')
        gp.material('metal').project(sides='both')
        guards.append(gp)
    main_guard = max(guards, key=lambda p: (p.bounds()[1].x - p.bounds()[0].x))

    # steel throat under the skull jaw, joins blade and guard
    m.box((0.06, 0.016, 0.05), at=(0, 0, Z(622)), bevel=0.004,
          color='#8a8c8e').material('metal').project(sides='both')

    # bone skull in the guard
    # Drawn, not traced: a face is mostly dark holes (eye sockets, nose, open mouth), so a light
    # or color trace keeps only the bone between them, a sliver that swells into ridges between
    # the eyes, nose and teeth. The silhouette (cranium, cheekbones, jaw) is read off the picture;
    # the sockets and the mouth come from the relief and the projected picture.
    sk = [P(x, y) for x, y in (
        (293, 452), (315, 456), (330, 470), (337, 490), (340, 510), (348, 530), (344, 545),
        (335, 560), (330, 585), (318, 615), (305, 628), (292, 631), (279, 628), (266, 615),
        (256, 585), (250, 560), (241, 545), (238, 530), (246, 510), (249, 490), (256, 470),
        (271, 456))]
    skull = m.inflate(sk, 0.03, back=0.03, over=main_guard, detail=0.003, detail_size=0.012,
                      color='#bab2a4')
    skull.project(sides='both').wear(dirt=0.3)

    # grip
    zb, zt = Z(445), Z(140)
    m.lathe([(0.0, zb), (0.024, zb), (0.026, (zb + zt) / 2), (0.024, zt), (0.0, zt)],
            segments=14, color='#413f3c').wear(dirt=0.3, edges=0.3)
    for y, h in ((150, 30), (185, 18), (322, 18), (438, 22)):
        m.cylinder(0.030, h * S, at=(0, 0, Z(y)), segments=14,
                   color='#8a8a88').material('metal').wear(scratches=0.3, rust=0.2)
    # barbed wire helix
    path = []
    turns, n = 7, 140
    for i in range(n + 1):
        t = i / n
        a = t * turns * 2 * math.pi
        z = zb + 0.02 + t * (zt - zb - 0.05)
        path.append((0.027 * math.cos(a), 0.027 * math.sin(a), z))
    m.sweep(path, [(0.0018, 0), (0, 0.0018), (-0.0018, 0), (0, -0.0018)], color='#7a4a30')

    # pommel skull
    po = f.trace('light', threshold=0.13, region=((225, 40), (365, 160)), blur=2, simplify=1.5)[:1]
    for o in po:
        m.inflate(o, 0.025, back=0.025, color='#8e8c88').material('metal').project(sides='both')

    m.weather(ctx.rng, edge_wear=0.05, cavity=0.3, ground_ao=0.0, face_jitter=0.02)
    return m.done(smooth_angle=40)
