"""One-handed short sword: diamond-section blade, cross guard, wrapped grip, round pommel.

Built pointing up (+Z) with the origin in the middle of the grip, where the hand holds it.
"""

import forge as f

META = {
    'name': 'short_sword',
    'origin': 'keep',
    'budget': {'tris': 600, 'size': {'z': [0.75, 0.9]}},
    'params': {'blade_length': 0.6, 'steel': '#b8bcc2', 'leather': '#4a2c1c'},
}


def build(ctx):
    L = ctx.params.blade_length
    steel, dark = ctx.params.steel, '#5a5c60'
    m = f.Mesh(ctx.name)
    guard_z = 0.065
    # Blade: a diamond cross section swept up, narrowing to the tip.
    m.sweep(
        path=[(0, 0, guard_z), (0, 0, guard_z + L * 0.7), (0, 0, guard_z + L * 0.92), (0, 0, guard_z + L)],
        profile=[(-0.024, 0), (0, 0.0055), (0.024, 0), (0, -0.0055)],
        scales=[1.0, 0.92, 0.55, 0.04], color=steel)
    # Fuller: a dark groove along the middle of both faces.
    for side in (-1, 1):
        m.box((0.008, 0.002, L * 0.6), at=(0, side * 0.0045, guard_z + L * 0.33), color='#7d8188')
    # Cross guard with flared ends.
    m.box((0.16, 0.024, 0.022), at=(0, 0, guard_z - 0.011), color=dark, bevel=0.004)
    for x in (-1, 1):
        m.box((0.022, 0.03, 0.034), at=(x * 0.08, 0, guard_z - 0.011), color=dark, bevel=0.004)
    # Grip: a wrapped cylinder (stripes as bands), then the pommel.
    bands = 6
    prof = [(0.014 + (0.0015 if i % 2 else 0.0), -0.07 + i * 0.12 / bands) for i in range(bands + 1)]
    m.lathe([(0.0, -0.07)] + prof + [(0.0, 0.05)], segments=8,
            colors=[ctx.params.leather] * (len(prof) + 1))
    m.sphere(0.024, at=(0, 0, -0.085), scale=(1, 0.8, 1), subdiv=1, color=dark)
    m.weather(ctx.rng, edge_wear=0.3, cavity=0.3, ground_ao=0.0, face_jitter=0.03)
    return m.done()
