"""A can with the reference picture (can.png, made by the test) projected on it; ctx.params.sides
picks 'front' or 'wrap'. The picture has an opaque white background, never to be laid on the can."""

import forge as f

META = {
    'name': 'wrapped_can',
    'texture': 128,
    'params': {'sides': 'front'},
    'budget': {'match': None},     # the can is wider than the picture's band on purpose
    # picture 80 x 80 px over a 0.4 x 0.4 m square, standing on the ground
    'reference': {'image': 'can.png', 'px': ((0, 0), (80, 80)), 'to': ((-0.2, 0.4), (0.2, 0.0))},
}


def build(ctx):
    m = f.Mesh(ctx.name)
    can = m.cylinder(0.12, 0.3, at=(0, 0, 0.2), segments=32, color='#3060c0')
    can.project(sides=ctx.params.sides, facing=0.0)
    return m.done()
