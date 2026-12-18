"""Traffic cone, 70 cm, on a square rubber base, with two reflective bands. Scuffed and dirty."""

import forge as f

META = {
    'name': 'traffic_cone',
    'budget': {'tris': 400, 'size': {'x': [0.36, 0.4], 'z': [0.68, 0.72]}},
    'params': {'body': '#e8601c', 'band': '#e9e6dc'},
}


def build(ctx):
    body, band = ctx.params.body, ctx.params.band
    m = f.Mesh(ctx.name)
    m.box((0.38, 0.38, 0.035), color='#262626', bevel=0.012, anchor='base')
    profile = [(0.15, 0.035), (0.135, 0.15), (0.115, 0.27), (0.104, 0.33), (0.09, 0.40),
               (0.08, 0.45), (0.068, 0.51), (0.035, 0.68), (0.03, 0.70), (0.0, 0.70)]
    colors = [body, body, band, body, band, body, body, body, body]
    m.lathe(profile, segments=14, colors=colors, caps=True)
    m.blotches('#5b5146', coverage=0.25, size=0.12, strength=0.6, seed=ctx.seed)
    m.weather(ctx.rng, edge_wear=0.1, ground_ao=0.5, ao_height=0.25)
    return m.done(smooth_angle=40)
