"""A plate facing the front with the picture next to it (plate.png, made by the test) projected on it."""

import forge as f

META = {'name': 'projected_plate', 'origin': 'keep', 'texture': 128}


def build(ctx):
    m = f.Mesh(ctx.name)
    plate = m.box((0.4, 0.02, 0.4), at=(0, 0, 0.2), color='#808080')
    plate.project(px=((0, 0), (64, 64)), to=((-0.2, 0.4), (0.2, 0.0)), image='plate.png', depth=0.0015)
    return m.done()
