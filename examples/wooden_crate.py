"""Wooden crate made of planks: a frame on every edge, slats between, each board a bit off."""

import forge as f

META = {
    'name': 'wooden_crate',
    # The budget follows the size parameter: within 3 cm of it on every axis.
    'budget': lambda p: {'tris': 1500,
                         'size': {a: [p.size - 0.03, p.size + 0.03] for a in 'xyz'}},
    'params': {'size': 0.6, 'wood': '#9a7448'},
}


def build(ctx):
    s, t = ctx.params.size, 0.022  # crate size and board thickness
    m = f.Mesh(ctx.name)
    rng = ctx.random('boards')
    wood = f.srgb(ctx.params.wood)

    def board(size, at):
        k = rng.uniform(0.82, 1.1)  # every board a slightly different shade
        col = tuple(min(1.0, c * k) for c in wood[:3])
        p = m.box(size, at=at, color=col, bevel=0.004)
        p.rotate((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
        return p

    h = s / 2
    # Core box, slightly inset, so the crate is closed behind the slats.
    m.box((s - 2 * t, s - 2 * t, s - 2 * t), at=(0, 0, h), color='#5a4128')
    # Slats: three per side, on all six faces.
    w = (s - 2 * t) / 3 - 0.006
    for i in range(3):
        o = -h + t + w / 2 + 0.003 + i * (w + 0.006)
        board((s - 2 * t, t, w), (0, -h + t / 2, h + o))      # front
        board((s - 2 * t, t, w), (0, h - t / 2, h + o))       # back
        board((t, s - 2 * t, w), (-h + t / 2, 0, h + o))      # left
        board((t, s - 2 * t, w), (h - t / 2, 0, h + o))       # right
        board((s - 2 * t, w, t), (0, o, s - t / 2))           # top
        board((s - 2 * t, w, t), (0, o, t / 2))               # bottom
    # Frame: twelve edge battens, thicker than the slats.
    e = 0.05
    for x in (-1, 1):
        for y in (-1, 1):
            board((e, e, s), (x * (h - e / 2), y * (h - e / 2), h))
    for z in (e / 2, s - e / 2):
        for y in (-1, 1):
            board((s - 2 * e, e, e), (0, y * (h - e / 2), z))
        for x in (-1, 1):
            board((e, s - 2 * e, e), (x * (h - e / 2), 0, z))
    m.blotches('#3d3024', coverage=0.3, size=0.15, strength=0.5, seed=ctx.seed)
    m.weather(ctx.rng, edge_wear=0.25, cavity=0.35, ground_ao=0.3, face_jitter=0.05)
    return m.done()
