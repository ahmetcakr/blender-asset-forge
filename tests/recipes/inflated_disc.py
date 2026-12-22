"""A disc traced from the reference picture (disc.png, made by the test) and inflated into a solid.
ctx.params: depth/back (m), detail (m of picture relief pressed in, 0 = none), carve (m of the
picture's dark hollows sunk in, read from `image`), layer (m: a
smaller disc inflated over the front of the first), shape ('lathe': spun with lathe_profile;
'within': traced inside a box only)."""

import forge as f

META = {
    'name': 'inflated_disc',
    'origin': 'keep',
    'params': {'depth': 0.07, 'back': 0.05, 'detail': 0.0, 'carve': 0.0, 'image': 'disc.png', 'layer': 0.0, 'shape': 'inflate'},
    # picture 80 x 80 px over a 0.4 x 0.4 m square, standing on the ground
    'reference': {'image': 'disc.png', 'px': ((0, 0), (80, 80)), 'to': ((-0.2, 0.4), (0.2, 0.0))},
}


def build(ctx):
    m = f.Mesh(ctx.name)
    p = ctx.params
    if p.shape == 'lathe':          # the disc's outline spun: a ball 0.3 m across
        m.lathe(f.lathe_profile(f.trace()[0], steps=16), segments=24, at=(0, 0, 0))
        return m.done()
    if p.shape == 'within':         # only the disc's part inside a box on the left, 0.01 m in
        box = [(-0.3, 0.0), (-0.05, 0.0), (-0.05, 0.4), (-0.3, 0.4)]
        m.inflate(f.trace(within=box, inset=0.01)[0], 0.05, step=0.01)
        return m.done()
    disc = m.inflate(f.trace()[0], p.depth, back=p.back, step=0.01, detail=p.detail, detail_size=0.03,
                     carve=p.carve, carve_size=0.15, image=p.image, color='#808080')
    if p.layer:     # a smaller disc layered on the first one's front only
        inner = [(0.05 * x / 0.15, 0.2 + 0.05 * (z - 0.2) / 0.15) for x, z in f.trace()[0]]
        m.inflate(inner, p.layer, back=0, over=disc, step=0.01, color='#c0a060')
    return m.done(smooth_angle=60)
