"""A metal box and a dark painted (shiny, not metal) post with baked wear: textures instead of vertex colors."""

import forge as f

META = {'name': 'worn_box', 'texture': 128, 'params': {'rust': 0.6}}


def build(ctx):
    m = f.Mesh(ctx.name)
    m.box((0.4, 0.4, 0.4), at=(0, 0, 0.2), color='#8e959f', bevel=0.02).material('metal') \
        .wear(scratches=1, brushed=0.8, edges=0.7)
    m.cylinder(0.1, 0.6, at=(0.4, 0, 0), anchor='base', color='#2c4a63').material('shiny') \
        .wear(rust=ctx.params.rust, dirt=0.5)
    return m.done()
