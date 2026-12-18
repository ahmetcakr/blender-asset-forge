"""Colors. Recipes write sRGB ('#rrggbb' or 0..1 tuples); meshes store linear values, as glTF expects."""


def _srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(c):
    c = max(0.0, min(1.0, c))
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def srgb(value):
    """'#rrggbb', '#rgb' or an (r, g, b[, a]) tuple in 0..1 -> (r, g, b, a) sRGB floats."""
    if isinstance(value, str):
        h = value.strip().lstrip('#')
        if len(h) == 3:
            h = ''.join(ch * 2 for ch in h)
        if len(h) not in (6, 8):
            raise ValueError(f'bad color {value!r}: use #rrggbb')
        parts = [int(h[i:i + 2], 16) / 255 for i in range(0, len(h), 2)]
        return tuple(parts) + ((1.0,) if len(parts) == 3 else ())
    t = tuple(float(v) for v in value)
    if len(t) == 3:
        t += (1.0,)
    if len(t) != 4:
        raise ValueError(f'bad color {value!r}')
    return t


def linear(value):
    """Any color accepted by srgb() -> linear (r, g, b, a), the form stored in the mesh."""
    r, g, b, a = srgb(value)
    return (_srgb_to_linear(r), _srgb_to_linear(g), _srgb_to_linear(b), a)


def to_hex(lin):
    """Linear (r, g, b[, a]) -> '#rrggbb' sRGB."""
    return '#' + ''.join(f'{round(_linear_to_srgb(c) * 255):02x}' for c in lin[:3])


def mix(a, b, t):
    """Mix two linear colors (tuples); t=0 -> a, t=1 -> b."""
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def scale(c, k):
    """Multiply the RGB of a linear color by k (alpha kept)."""
    return (c[0] * k, c[1] * k, c[2] * k, c[3])
