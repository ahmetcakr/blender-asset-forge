"""Uses every modeling call once, laid out in a row, so a test (and an eye) can check them."""

import math

import forge as f

META = {'name': 'all_features', 'origin': 'keep', 'params': {'x': 0.0},
        'budget': {'floating': None}}   # a sampler: its parts sit side by side in the air


def build(ctx):
    m = f.Mesh(ctx.name)
    x = 0.0
    m.box((0.4, 0.4, 0.4), at=(x, 0, 0), color='#c0392b', bevel=0.04, anchor='base')        # box
    x += 0.7
    m.cylinder(0.2, 0.5, at=(x, 0, 0), color='#2980b9', anchor='base')                      # cylinder Z
    m.cylinder(0.06, 0.5, at=(x, 0, 0.25), axis='X', color='#1f618d', segments=8)           # along X
    x += 0.7
    m.cone(0.2, 0.5, at=(x, 0, 0), color='#e67e22')                                         # cone
    x += 0.7
    m.sphere(0.2, at=(x, 0, 0.2), color='#27ae60')                                         # ico
    m.sphere(0.12, at=(x, 0, 0.5), segments=10, rings=6, color='#1e8449')                   # uv
    x += 0.7
    m.torus(0.18, 0.05, at=(x, 0, 0.25), axis='Y', color='#8e44ad')                         # torus
    x += 0.7
    m.lathe([(0, 0), (0.2, 0), (0.12, 0.25), (0.2, 0.5), (0, 0.5)], at=(x, 0, 0),
            colors=['#555', '#f1c40f', '#f39c12', '#555'])                                  # lathe
    x += 0.7
    star = [(math.cos(a) * (0.2 if i % 2 == 0 else 0.09), math.sin(a) * (0.2 if i % 2 == 0 else 0.09))
            for i, a in enumerate(k * math.pi / 5 + math.pi / 2 for k in range(10))]
    m.extrude(star, 0.06, at=(x, 0, 0.25), plane='XZ', color='#f1c40f')                      # star, upright
    m.extrude(star, 0.06, at=(x, 0.3, 0.03), plane='XY', color='#d4ac0d', top_scale=0.6)     # star, flat
    m.extrude(star, 0.06, at=(x, -0.3, 0.25), plane='YZ', color='#b7950b')                   # star, side
    x += 0.7
    ring = [(0.2 * math.cos(a), 0.2 * math.sin(a), 0.25 + 0.1 * math.sin(2 * a))
            for a in (k * 2 * math.pi / 16 for k in range(16))]
    pipe = [(0.03 * math.cos(a), 0.03 * math.sin(a)) for a in (k * 2 * math.pi / 6 for k in range(6))]
    m.sweep([(x + p[0], p[1], p[2]) for p in ring], pipe, closed=True, color='#16a085')     # closed sweep
    x += 0.7
    arm = m.box((0.3, 0.08, 0.08), at=(x + 0.25, 0, 0.3), rot=(0, -30, 0), color='#7f8c8d')
    arm.mirror('X', about=x)                                                                 # mirror
    for i in range(3):                                                                       # copies
        arm.copy().move(0, 0.25 * (i + 1), 0).paint('#95a5a6')
    # Color helpers take hex and give hex, ready for color=.
    m.box((0.2, 0.2, 0.2), at=(x + 0.7, 0, 0), color=f.mix('#ff0000', '#0000ff', 0.5), anchor='base')
    m.box((0.2, 0.2, 0.2), at=(x + 1.0, 0, 0), color=f.shade('#808080', 0.5), anchor='base')
    # organic: two pieces (each needs its own root), flat sections, per-link colors, paint_where
    body = m.skin({'a': ((x + 1.5, 0, 0.1), 0.1), 'b': ((x + 1.5, 0, 0.5), (0.12, 0.06)),
                   'c': ((x + 1.7, 0, 0.6), 0.05), 'd': ((x + 2.0, 0, 0.1), 0.05),
                   'e': ((x + 2.0, 0, 0.4), 0.05)},
                  [('a', 'b', '#2255aa'), ('b', 'c', '#d9a27c'), ('d', 'e')], subdiv=1, smooth=0.5)
    body.paint_where('#111111', lambda c: c.z < 0.05)
    body.paint_where('#eeeeee', lambda c: c.z > 0.55, per='face')
    body.cut((x + 1.5, 0, 0.3)).paint_where('#aa2222', lambda c: 0.3 < c.z < 0.45, per='face')   # cut
    m.weather(ctx.rng)
    return m.done()
