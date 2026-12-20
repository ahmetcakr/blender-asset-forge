"""Draws reference.png, the coat of arms the shield recipe is built from (needs Pillow).

An original design in plain heraldry: azure, a chevron argent, in chief a sun or, within a
bordure or studded. Flat colors with dark outlines on a transparent background, like clipart.
"""

import math
import os

from PIL import Image, ImageDraw

W, H = 900, 1100
SS = 2                       # draw at twice the size, then shrink: smooth edges
INK = (34, 26, 22, 255)


def S(pts):
    return [(x * SS, y * SS) for x, y in pts]


def shield(inset):
    """Heater shield: a flat top, straight sides down to y = 520, then curves to the point."""
    top, left, right, bottom = 70 + inset, 90 + inset, 810 - inset, 1040 - inset * 1.4
    pts = [(left, top), (right, top), (right, 520)]
    for i in range(1, 25):
        t = i / 24
        pts.append((right + (450 - right) * (1 - math.cos(t * math.pi / 2)),
                    520 + (bottom - 520) * math.sin(t * math.pi / 2) ** 1.25))
    for i in range(23, 0, -1):
        t = i / 24
        pts.append((left + (450 - left) * (1 - math.cos(t * math.pi / 2)),
                    520 + (bottom - 520) * math.sin(t * math.pi / 2) ** 1.25))
    pts.append((left, 520))
    return pts


def chevron(grow, cx=450, apex=470, arm=300, thick=115):
    t = thick + 2 * grow
    return [(cx, apex - grow), (cx + arm + 60 + grow, apex + arm + 40),
            (cx + arm + 60 + grow - t * 0.75, apex + arm + 40 + t * 0.62), (cx, apex + t * 1.15 - grow),
            (cx - arm - 60 - grow + t * 0.75, apex + arm + 40 + t * 0.62), (cx - arm - 60 - grow, apex + arm + 40)]


def rivet(d, x, y):
    d.ellipse(S([(x - 10, y - 10), (x + 10, y + 10)]), fill=INK)
    d.ellipse(S([(x - 6, y - 7), (x + 5, y + 4)]), fill=(250, 226, 150, 255))


def main():
    img = Image.new('RGBA', (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.polygon(S(shield(0)), fill=INK)
    d.polygon(S(shield(9)), fill=(214, 168, 62, 255))       # the gold bordure
    d.polygon(S(shield(52)), fill=INK)
    d.polygon(S(shield(60)), fill=(33, 63, 122, 255))       # the blue field

    # the chevron, clipped to the field
    layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.polygon(S(chevron(8)), fill=INK)
    ld.polygon(S(chevron(0)), fill=(222, 226, 232, 255))
    field = Image.new('L', img.size, 0)
    ImageDraw.Draw(field).polygon(S(shield(60)), fill=255)
    alpha = Image.composite(layer.split()[3], Image.new('L', img.size, 0), field)
    img.paste(layer, (0, 0), alpha)

    # the sun: a disc with sixteen rays, every other one long
    sx, sy, r = 450, 270, 78
    rays = []
    for k in range(32):
        a = math.pi * 2 * k / 32 - math.pi / 2
        rr = (r * 1.95 if k % 4 == 0 else r * 1.6) if k % 2 == 0 else r * 1.12
        rays.append((sx + rr * math.cos(a), sy + rr * math.sin(a)))
    d.polygon(S([(sx + (x - sx) * 1.08, sy + (y - sy) * 1.08) for x, y in rays]), fill=INK)
    d.polygon(S(rays), fill=(232, 182, 58, 255))
    d.ellipse(S([(sx - r - 7, sy - r - 7), (sx + r + 7, sy + r + 7)]), fill=INK)
    d.ellipse(S([(sx - r, sy - r), (sx + r, sy + r)]), fill=(240, 196, 74, 255))
    d.ellipse(S([(sx - r * 0.62, sy - r * 0.62), (sx + r * 0.62, sy + r * 0.62)]),
              outline=(176, 120, 30, 255), width=6 * SS)

    # rivets along the bordure
    for x in range(120, 800, 76):
        rivet(d, x, 101)
    outer = shield(30)
    for i in range(3, len(outer) - 1, 3):
        rivet(d, *outer[i])

    img.resize((W, H), Image.LANCZOS).save(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'reference.png'))


if __name__ == '__main__':
    main()
