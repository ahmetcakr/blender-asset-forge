"""A cross cut from the reference picture (cross.png, made by the test) with f.trace(), projected
and checked against the picture. ctx.params.shift moves it off the drawing."""

import forge as f

META = {
    'name': 'traced_cross',
    'texture': 128,
    'params': {'shift': 0.0},
    # picture 80 x 80 px over a 0.4 x 0.4 m square, standing on the ground
    'reference': {'image': 'cross.png', 'px': ((0, 0), (80, 80)), 'to': ((-0.2, 0.4), (0.2, 0.0))},
}


def build(ctx):
    m = f.Mesh(ctx.name)
    outlines = f.trace()
    cross = m.extrude(outlines[0], 0.03, at=(ctx.params.shift, 0, 0), plane='XZ', color='#808080')
    cross.project()
    return m.done()
