"""A blade and a guard bar traced from the reference picture (sword.png, made by the test), each
from its own region. ctx.params.guard_to: the last picture row of the guard's region (21 meets
the blade, more runs down into it); zigzag: the guard is an extruded saw-tooth outline instead;
shade: only the blade, from shade.png (its right half lost in shadow), traced with mirror= when
mirror is set; blade_from: the first picture row of the blade's region (22 meets the guard)."""

import forge as f

META = {
    'name': 'sword_parts',
    'params': {'guard_to': 21, 'zigzag': 0, 'shade': 0, 'mirror': 0, 'blade_from': 22},
    'budget': {'floating': None},     # the bar only touches the blade here
    # picture 80 x 80 px over a 0.4 x 0.4 m square, standing on the ground
    'reference': {'image': 'sword.png', 'px': ((0, 0), (80, 80)), 'to': ((-0.2, 0.4), (0.2, 0.0))},
}


def build(ctx):
    m = f.Mesh(ctx.name)
    p = ctx.params
    if p.shade:
        blade = f.trace(region=((24, 22), (56, 80)), image='shade.png', mirror=True if p.mirror else None)[0]
        m.blade(blade, thickness=0.01, edge=0.004)
        return m.done()
    blade = f.trace(region=((24, p.blade_from), (56, 80)))[0]
    m.blade(blade, thickness=0.01, edge=0.004)
    if p.zigzag:     # the bar's outline with teeth 6 mm deep, 8 mm apart, along its bottom
        bottom = [(-0.12 + 0.004 * i, 0.29 - (0.006 if i % 2 else 0.0)) for i in range(61)]
        guard = bottom + [(0.12, 0.33), (-0.12, 0.33)]
    else:
        guard = f.trace(region=((10, 10), (70, p.guard_to + 1)))[0]
    m.extrude(guard, 0.03, plane='XZ', color='#808080')
    return m.done()
