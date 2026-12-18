"""Low-poly boulder: a squashed ico sphere pushed by noise, moss on top, darker underneath."""

import forge as f

META = {
    'name': 'rock',
    'budget': {'tris': 700, 'size': {'z': [0.5, 1.3]}},
    'params': {'size': 1.2, 'stone': '#8d877c', 'moss': '#5d6b38'},
}


def build(ctx):
    s = ctx.params.size
    m = f.Mesh(ctx.name)
    rng = ctx.random('shape')
    r = m.sphere(s / 2, scale=(1.0, rng.uniform(0.75, 0.95), rng.uniform(0.55, 0.75)), subdiv=3,
                 color=ctx.params.stone)
    r.displace(s * 0.12, size=s * 0.35, seed=ctx.seed)
    r.jitter(s * 0.015, rng)
    # Flatten the bottom so it sits on the ground.
    lo, _ = r.bounds()
    cut = lo.z + s * 0.12
    r.deform(lambda p: (p.x, p.y, max(p.z, cut)))
    m.merge(0.002)
    # Moss on surfaces facing up: blend by height with noisy patches.
    m.all.gradient('#6a655c', ctx.params.stone)
    m.blotches(ctx.params.moss, coverage=0.35, size=s * 0.25, strength=0.85, seed=ctx.seed + 3, up=True)
    m.weather(ctx.rng, edge_wear=0.15, cavity=0.3, ground_ao=0.3, face_jitter=0.06)
    return m.done()
