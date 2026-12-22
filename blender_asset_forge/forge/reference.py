"""The reference picture: one mapping from its pixels to the model, shared by Part.project(),
trace() and the front overlay check.

META['reference'] = {'image': 'reference.png', 'px': ((x0, y0), (x1, y1)), 'to': ((u0, z0), (u1, z1))}
says that picture pixel (x0, y0) (y down) lands on model point X=u0, Z=z0 (in m, as built) and
(x1, y1) on (u1, z1). 'image' is optional: by default the reference.* next to the recipe.
"""

import glob
import math
import os

import bpy
import numpy as np

EXTENSIONS = ('png', 'jpg', 'jpeg', 'webp')

BASE = None   # the recipe's folder, set by the runner
SPEC = None   # META['reference'], set by the runner
_cache = {}


def configure(base, spec):
    """Called by the runner before build(): the recipe folder and META['reference'] (or None)."""
    global BASE, SPEC
    BASE = base
    SPEC = None
    if spec:
        if not isinstance(spec, dict):
            raise ValueError("META['reference'] must be a dict like {'px': ((x0, y0), (x1, y1)), 'to': ((u0, z0), (u1, z1))}")
        unknown = set(spec) - {'image', 'px', 'to'}
        if unknown:
            raise ValueError(f"META['reference']: unknown key(s) {', '.join(sorted(unknown))}; use image, px, to")
        SPEC = dict(spec)
        if 'px' in SPEC or 'to' in SPEC:
            mapping(SPEC.get('px'), SPEC.get('to'), 'META reference')   # check it early
    _cache.clear()


def path(image=None, who='project'):
    """Absolute path of a picture: relative to the recipe, else META's image, else reference.*"""
    base = BASE or os.getcwd()
    if image is None and SPEC:
        image = SPEC.get('image')
    if image is None:
        found = sorted(f for ext in EXTENSIONS for f in glob.glob(os.path.join(base, f'reference.{ext}')))
        if not found:
            raise ValueError(f'{who}: no image given and no reference.png/.jpg next to the recipe in {base}')
        return found[0]
    p = image if os.path.isabs(image) else os.path.join(base, image)
    if not os.path.isfile(p):
        raise ValueError(f'{who}: image not found: {p}')
    return p


def mapping(px=None, to=None, who='project'):
    """((x0, y0, x1, y1), (u0, z0, u1, z1)) from the arguments or META['reference']."""
    if px is None and SPEC:
        px = SPEC.get('px')
    if to is None and SPEC:
        to = SPEC.get('to')
    if px is None or to is None:
        raise ValueError(f"{who}: give px= and to=, or set META['reference'] = {{'px': ..., 'to': ...}}")
    try:
        (x0, y0), (x1, y1) = px
        (u0, z0), (u1, z1) = to
    except (TypeError, ValueError):
        raise ValueError(f'{who}: px must be ((x0, y0), (x1, y1)) pixels and to ((u0, z0), (u1, z1)) model points')
    if x1 == x0 or y1 == y0 or u1 == u0 or z1 == z0:
        raise ValueError(f'{who}: px and to must be two different corners (no zero width or height)')
    return (float(x0), float(y0), float(x1), float(y1)), (float(u0), float(z0), float(u1), float(z1))


def pixels(file):
    """The picture as a float array [row, column, RGBA], row 0 at the top, sRGB values 0..1."""
    if file in _cache:
        return _cache[file]
    img = bpy.data.images.load(file, check_existing=False)
    try:
        w, h = img.size
        if not w or not h:
            raise ValueError(f'cannot read picture {file}')
        a = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(a)
    finally:
        bpy.data.images.remove(img)
    a = a.reshape(h, w, 4)[::-1].copy()
    _cache[file] = a
    return a


def to_model(x, y, m):
    (x0, y0, x1, y1), (u0, z0, u1, z1) = m
    return u0 + (x - x0) * (u1 - u0) / (x1 - x0), z0 + (y - y0) * (z1 - z0) / (y1 - y0)


def to_pixel(u, z, m):
    (x0, y0, x1, y1), (u0, z0, u1, z1) = m
    return x0 + (u - u0) * (x1 - x0) / (u1 - u0), y0 + (z - z0) * (y1 - y0) / (z1 - z0)


# ---------------------------------------------------------------- masks

def _hex(c):
    if isinstance(c, str):
        s = c.lstrip('#')
        if len(s) == 3:
            s = ''.join(ch * 2 for ch in s)
        if len(s) != 6:
            raise ValueError(f'trace: color must be "#rrggbb", not {c!r}')
        return np.array([int(s[i:i + 2], 16) / 255 for i in (0, 2, 4)], dtype=np.float32)
    v = np.array(c[:3], dtype=np.float32)
    return v / 255 if v.max() > 1 else v


def background(a):
    """Has the picture a see-through background? Else the color of its border."""
    if (a[..., 3] < 0.5).mean() > 0.02:
        return None
    border = np.concatenate([a[0, :, :3], a[-1, :, :3], a[:, 0, :3], a[:, -1, :3]])
    return np.median(border, axis=0)


def _border(a):
    return np.concatenate([a[0, :, :3], a[-1, :, :3], a[:, 0, :3], a[:, -1, :3]])


def background_colors(a):
    """The background's colors read off the border: one for a flat backdrop, two for a checkerboard
    painted in as fake transparency. None when the picture has real transparency."""
    if background(a) is None:
        return None
    border = _border(a)
    lum = border @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    lo, hi = np.percentile(lum, 10), np.percentile(lum, 90)
    if hi - lo > 0.04:                              # two tones: split them halfway
        cut = (lo + hi) / 2
        pair = [np.median(border[lum < cut], axis=0), np.median(border[lum >= cut], axis=0)]
        # a checkerboard is two close greys; two strong colors are the picture itself running
        # to the edge, not a backdrop
        grey = all(float(c.max() - c.min()) < 0.06 for c in pair)
        if grey and float(np.abs(pair[0] - pair[1]).max()) < 0.25:
            return pair
    return [np.median(border, axis=0)]


def _bg_distance(px, colors):
    return np.min([np.linalg.norm(px - c, axis=-1) for c in colors], axis=0) / math.sqrt(3)


def background_tolerance(a):
    """How far from the background color a pixel must be to count as the object. Read off the
    border's own noise, so a dark blade on a near-black backdrop (or a bright edge on a white
    one) is not swallowed as background the way a fixed margin swallows it."""
    colors = background_colors(a)
    if colors is None:
        return None
    noise = float(np.percentile(_bg_distance(_border(a), colors), 99))
    if noise > 0.05:          # no flat backdrop around the picture: keep the old fixed margin
        return 0.12
    return min(0.12, max(0.03, 2.0 * noise + 0.02))


def object_mask(a, tolerance=None):
    """1 on the object, 0 on its background. A picture without real transparency is filled in from
    its border along the background color (a flat color, or a checkerboard painted in as fake
    transparency), so dark or bright spots inside the object stay part of it."""
    if background(a) is None:
        return (a[..., 3] >= 0.5).astype(np.float32)
    bg = object_field(a, tolerance) < 0
    reach = np.zeros_like(bg)
    reach[0, :], reach[-1, :], reach[:, 0], reach[:, -1] = bg[0, :], bg[-1, :], bg[:, 0], bg[:, -1]
    while True:
        grow = reach.copy()
        grow[1:] |= reach[:-1]
        grow[:-1] |= reach[1:]
        grow[:, 1:] |= reach[:, :-1]
        grow[:, :-1] |= reach[:, 1:]
        grow &= bg
        if (grow == reach).all():
            break
        reach = grow
    return (~reach).astype(np.float32)


def object_field(a, tolerance=None):
    """> 0 where the picture shows the object, < 0 on its background (alpha, or the border's
    color or checkerboard). tolerance None: read off the background's noise."""
    colors = background_colors(a)
    if colors is None:
        return a[..., 3] - 0.5
    if tolerance is None:
        tolerance = background_tolerance(a)
    return _bg_distance(a[..., :3], colors) - tolerance


def _field(a, mode, threshold, color, tolerance):
    rgb, alpha = a[..., :3], a[..., 3]
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    seen = alpha - 0.5
    if mode == 'alpha':
        return alpha - (0.5 if threshold is None else threshold)
    if mode == 'shape':
        return object_field(a, tolerance)
    if mode == 'dark':
        return np.minimum((0.35 if threshold is None else threshold) - lum, seen)
    if mode == 'light':
        return np.minimum(lum - (0.65 if threshold is None else threshold), seen)
    if mode == 'color':
        if color is None:
            raise ValueError("trace: mode 'color' needs color='#rrggbb'")
        d = np.linalg.norm(rgb - _hex(color), axis=-1) / math.sqrt(3)
        return np.minimum((0.15 if tolerance is None else tolerance) - d, seen)
    raise ValueError(f"trace: mode must be 'shape', 'alpha', 'dark', 'light' or 'color', not {mode!r}")


def _close(mask, r):
    """Binary closing: grow by r px, then shrink by r (8-neighbour steps)."""
    if r <= 0:
        return mask
    m = np.pad(mask, r + 1, constant_values=False)

    def shifted(m):
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy or dx:
                    yield np.roll(np.roll(m, dy, 0), dx, 1)   # the padding keeps rolls from wrapping
    for _ in range(r):
        g = m.copy()
        for sh in shifted(m):
            g |= sh
        m = g
    for _ in range(r):
        g = m.copy()
        for sh in shifted(m):
            g &= sh
        m = g
    return m[r + 1:-(r + 1), r + 1:-(r + 1)]


def _hull(pts):
    """Convex hull of 2D points (monotone chain)."""
    p = sorted(set((float(x), float(y)) for x, y in pts))
    if len(p) < 3:
        return p

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for q in p:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 0:
            lo.pop()
        lo.append(q)
    for q in reversed(p):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], q) <= 0:
            hi.pop()
        hi.append(q)
    return lo[:-1] + hi[:-1]


def _blur(f, r):
    r = int(round(r))
    if r <= 0:
        return f
    k = 2 * r + 1
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (r, r)
        c = np.cumsum(np.pad(f, pad, mode='edge'), axis=axis, dtype=np.float64)
        c = np.insert(c, 0, 0, axis=axis)
        f = ((np.take(c, range(k, c.shape[axis]), axis=axis) -
              np.take(c, range(0, c.shape[axis] - k), axis=axis)) / k).astype(np.float32)
    return f


# ---------------------------------------------------------------- contours

def _contours(f):
    """Marching squares on field f (inside where f >= 0). f is padded with outside, so every loop
    closes. Returns loops of (x, y) points in f's pixel grid, all wound the same way relative to
    the inside: outer outlines one way, holes the other."""
    h, w = f.shape
    ins = f >= 0
    code = (ins[:-1, :-1].astype(np.uint8) | ins[:-1, 1:] << 1 | ins[1:, 1:] << 2 | ins[1:, :-1] << 3)
    ys, xs = np.nonzero((code != 0) & (code != 15))
    nxt = {}

    def point(key):
        kind, x, y = key
        if kind == 'h':   # between (x, y) and (x + 1, y)
            a, b = float(f[y, x]), float(f[y, x + 1])
            return x + a / (a - b), float(y)
        a, b = float(f[y, x]), float(f[y + 1, x])
        return float(x), y + a / (a - b)

    for y, x in zip(ys.tolist(), xs.tolist()):
        corners = (f[y, x], f[y, x + 1], f[y + 1, x + 1], f[y + 1, x])   # clockwise on screen
        edges = (('h', x, y), ('v', x + 1, y), ('h', x, y + 1), ('v', x, y))
        cross = []   # (edge, entering the inside?) going clockwise
        for i in range(4):
            a, b = corners[i] >= 0, corners[(i + 1) % 4] >= 0
            if a != b:
                cross.append((edges[i], b))
        if len(cross) == 2:
            pairs = [(cross[0], cross[1])] if cross[0][1] else [(cross[1], cross[0])]
        else:   # saddle: the cell center decides whether the two insides touch
            if not cross[0][1]:
                cross = cross[1:] + cross[:1]   # start at an entering crossing
            center = sum(corners) / 4 >= 0
            if center:
                pairs = [(cross[2], cross[1]), (cross[0], cross[3])]
            else:
                pairs = [(cross[0], cross[1]), (cross[2], cross[3])]
        for (e_in, _), (e_out, _) in pairs:
            nxt[e_out] = e_in   # from the leaving crossing to the entering one
    loops = []
    while nxt:
        start, cur = next(iter(nxt.items()))
        del nxt[start]
        loop = [start]
        while cur != start:
            loop.append(cur)
            cur = nxt.pop(cur, None)
            if cur is None:
                break
        if cur == start and len(loop) >= 3:
            loops.append([point(k) for k in loop])
    return loops


def _area(pts):
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                     for i in range(len(pts)))


def _dp(pts, eps):
    """Douglas-Peucker on an open polyline."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        (ax, ay), (bx, by) = pts[i], pts[j]
        dx, dy = bx - ax, by - ay
        n = math.hypot(dx, dy) or 1e-12
        best, at = -1.0, -1
        for k in range(i + 1, j):
            d = abs((pts[k][0] - ax) * dy - (pts[k][1] - ay) * dx) / n
            if d > best:
                best, at = d, k
        if best > eps:
            keep[at] = True
            stack += [(i, at), (at, j)]
    return [p for p, k in zip(pts, keep) if k]


def _simplify(loop, eps):
    if eps <= 0 or len(loop) < 8:
        return loop
    far = max(range(len(loop)), key=lambda k: (loop[k][0] - loop[0][0]) ** 2 + (loop[k][1] - loop[0][1]) ** 2)
    a = _dp(loop[:far + 1], eps)
    b = _dp(loop[far:] + [loop[0]], eps)
    out = a[:-1] + b[:-1]
    return out if len(out) >= 3 else loop


def _inside(pt, loop):
    x, y = pt
    hit = False
    for i in range(len(loop)):
        (ax, ay), (bx, by) = loop[i], loop[i - 1]
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


class Outline(list):
    """A traced outline: a plain list of (x, z) points that also remembers the trace's region box
    (u0, z0, u1, z1 in model coordinates) and a pixel's size in m, so the build can find where
    the region cut the shape off in a straight line (the 'overlap' check)."""
    traced = True
    region = None
    pixel = 0.0


def trace(mode='shape', region=None, pick=None, image=None, px=None, to=None, threshold=None,
          color=None, tolerance=None, blur=0, simplify=1.0, min_area=30, holes=False, within=None,
          inset=0.0, close=0, mirror=None):
    """Outlines of shapes in the reference picture, in model coordinates (X, Z in m, as built),
    ready for Mesh.extrude(outline, depth, plane='XZ') or Mesh.blade(outline): the extruded part
    then lies exactly on the projected drawing.

    mode: what counts as the shape. 'shape' = the object against its background (transparent or
    a flat border color); 'alpha' = alpha >= threshold (0.5); 'dark' = darker than threshold
    (0.35, luminance 0..1); 'light' = lighter than threshold (0.65); 'color' = within tolerance
    (0.15) of color='#rrggbb'. Transparent pixels never count, except in 'alpha'.
    region=((x0, y0), (x1, y1)): only look inside this pixel box (y down); default the whole
    picture. pick=(x, y): keep only the outline around this pixel (the emblem you point at).
    blur (px) merges speckles first; simplify (px) drops points closer than that to the line;
    outlines smaller than min_area px^2 are dropped.
    px/to/image: the same mapping as Part.project(); default META['reference'].
    within=outline (model coordinates, e.g. another trace) keeps only what lies inside it, inset m
    in from its edge: the skull inside a helmet's outline, never spilling over the cheek guards.
    close (px) shuts gaps and notches narrower than about twice that: a skull traced by its bone
    color loses its dark eye sockets, nose and mouth, and without close= the outline is only the
    bone between them (a sliver that inflates into ridges). Use about a third of an eye's width.
    mirror=True (or the axis as a pixel column) counts a pixel as shape when it or its mirror image
    across the region's middle (or that column) is: a part on a symmetric object's axis (a blade, a
    grip, a pommel, a skull) then comes out symmetric, and a shadow that eats one shoulder or one
    side of a jaw no longer leaves a notch there.
    Returns a list of outlines [(x, z), ...] counter-clockwise, biggest first; with holes=True a
    list of (outline, [hole, ...]) instead.
    """
    m = mapping(px, to, 'trace')
    a = pixels(path(image, 'trace'))
    H, W = a.shape[:2]
    if region is None:
        rx0, ry0, rx1, ry1 = 0, 0, W, H
    else:
        (rx0, ry0), (rx1, ry1) = region
        rx0, rx1 = sorted((int(math.floor(rx0)), int(math.ceil(rx1))))
        ry0, ry1 = sorted((int(math.floor(ry0)), int(math.ceil(ry1))))
        rx0, ry0, rx1, ry1 = max(rx0, 0), max(ry0, 0), min(rx1, W), min(ry1, H)
        if rx1 - rx0 < 2 or ry1 - ry0 < 2:
            raise ValueError(f'trace: region {region} is outside the {W} x {H} picture')
    f = _blur(_field(a, mode, threshold, color, tolerance), blur)
    if mirror is not None and mirror is not False:
        axis = (rx0 + rx1 - 1) / 2 if mirror is True else float(mirror)
        if not rx0 - 0.5 <= axis <= rx1 - 0.5:
            raise ValueError(f'trace: mirror axis x={axis:g} is outside the region x {rx0}..{rx1}')
        src = np.clip(np.round(2 * axis - np.arange(rx0, rx1)).astype(int), 0, W - 1)
        f = np.maximum(f[ry0:ry1, rx0:rx1], f[ry0:ry1][:, src])
    else:
        f = f[ry0:ry1, rx0:rx1]
    if close > 0:
        solid = _close(f > 0, int(round(close)))
        f = np.where(solid & (f <= 0), 0.05, f)
    if within is not None:
        poly = np.array([to_pixel(u, z, m) for u, z in within], dtype=np.float64)
        if len(poly) < 3:
            raise ValueError('trace: within needs an outline of at least 3 points')
        ys, xs = np.mgrid[ry0:ry1, rx0:rx1]
        x, y = xs.ravel()[:, None] + 0.0, ys.ravel()[:, None] + 0.0
        ax, ay = poly[None, :, 0], poly[None, :, 1]
        bx, by = np.roll(poly[:, 0], -1)[None], np.roll(poly[:, 1], -1)[None]
        inside = np.zeros(x.shape[0], dtype=bool)
        for lo in range(0, x.shape[0], 4096):      # even-odd test, in slices to bound memory
            xx, yy = x[lo:lo + 4096], y[lo:lo + 4096]
            cross = (ay > yy) != (by > yy)
            xs_ = ax + (yy - ay) * (bx - ax) / np.where(by == ay, 1e-12, by - ay)
            inside[lo:lo + 4096] = ((cross & (xx < xs_)).sum(1) % 2) == 1
        keep = inside.reshape(f.shape).astype(np.float32)
        r = abs(float(inset) * (m[0][2] - m[0][0]) / (m[1][2] - m[1][0]))
        if r > 0:      # shrink: a pixel stays only if everything within r of it is inside
            keep = (_blur(keep, r) > 0.999).astype(np.float32)
        f = np.where(keep > 0, f, -1.0)
    f = np.pad(f, 1, constant_values=-1.0)
    loops = _contours(f)
    # grid point (i, j) of the padded field is the center of pixel (rx0 + i - 1, ry0 + j - 1)
    loops = [[(x + rx0 - 0.5, y + ry0 - 0.5) for x, y in lp] for lp in loops]
    loops = [lp for lp in loops if abs(_area(lp)) >= min_area]
    if not loops:
        raise ValueError(f'trace: nothing found (mode {mode!r}); try another mode, threshold or region')
    outer_sign = math.copysign(1, _area(max(loops, key=lambda lp: abs(_area(lp)))))
    outers = [lp for lp in loops if _area(lp) * outer_sign > 0]
    inner = [lp for lp in loops if _area(lp) * outer_sign < 0]
    if pick is not None:
        around = [lp for lp in outers if _inside(pick, lp)]
        if not around:
            raise ValueError(f'trace: no outline around pixel {tuple(pick)}; it is not on a {mode!r} shape')
        outers = [min(around, key=lambda lp: abs(_area(lp)))]
    outers.sort(key=lambda lp: -abs(_area(lp)))
    full = abs(_area(_hull(outers[0])))
    if full > 0 and abs(_area(outers[0])) / full < 0.5:
        print(f'trace: the outline ({mode!r}) fills only {abs(_area(outers[0])) / full:.0%} of its convex '
              'hull: a ragged sliver between dark or light features, not the whole shape? '
              'Look at it on the picture; close= (px) shuts the gaps.')

    def model(lp):
        pts = [to_model(x, y, m) for x, y in _simplify(lp, simplify)]
        if _area(pts) < 0:
            pts.reverse()
        o = Outline(pts)
        (ua, za), (ub, zb) = to_model(rx0 - 0.5, ry0 - 0.5, m), to_model(rx1 - 0.5, ry1 - 0.5, m)
        o.region = (min(ua, ub), min(za, zb), max(ua, ub), max(za, zb))
        o.pixel = abs((m[1][2] - m[1][0]) / (m[0][2] - m[0][0]))
        return o

    if not holes:
        return [model(lp) for lp in outers]
    out = []
    for lp in outers:
        mine = [h for h in inner if _inside(h[0], lp) and abs(_area(h)) < abs(_area(lp))]
        out.append((model(lp), [model(h)[::-1] for h in mine]))
    return out


# ---------------------------------------------------------------- fitting a part's face

FIT_MARGIN = 0.15     # how far around a part's place in the picture its own outline is looked for


def _edge(samples, at, n_side):
    """A line through edge samples: pos = a * at + b, fitted twice, the second time without the
    samples far off the first line (a notch, a neighbor). None with too few samples."""
    at, pos = np.asarray(at, dtype=np.float64), np.asarray(samples, dtype=np.float64)
    if len(at) < max(6, n_side // 4):
        return None
    a, b = np.polyfit(at, pos, 1)
    res = np.abs(pos - (a * at + b))
    keep = res <= max(1.5, 2.5 * np.median(res))
    if keep.sum() >= 6:
        a, b = np.polyfit(at[keep], pos[keep], 1)
    return float(a), float(b)


def fit_face(mask, rect):
    """Where a part's front face is in the picture. rect = (x0, y0, x1, y1): where the part lies
    in the picture by the mapping (y down). Inside that place and a margin around it, each side of
    the picture's own outline (top, bottom, left, right) is fitted with a straight line; a side
    where the outline runs on past the place (a neighbor joins there) keeps the rectangle's own side.
    Returns the four corners (top left, top right, bottom right, bottom left) in pixels, or None
    when no outline of the part is found there."""
    H, W = mask.shape
    x0, y0, x1, y1 = rect
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    w, h = x1 - x0, y1 - y0
    if w < 4 or h < 4:
        return None
    wx0, wx1 = int(max(0, math.floor(x0 - FIT_MARGIN * w))), int(min(W, math.ceil(x1 + FIT_MARGIN * w)))
    wy0, wy1 = int(max(0, math.floor(y0 - FIT_MARGIN * h))), int(min(H, math.ceil(y1 + FIT_MARGIN * h)))
    win = mask[wy0:wy1, wx0:wx1]
    if win.sum() < 0.3 * w * h:
        return None
    # sample the middle 70 % of each side, so the corners (bevels, chamfers) do not bend the lines
    cols = [c for c in range(int(x0 + 0.15 * w), int(x1 - 0.15 * w) + 1) if wx0 <= c < wx1]
    rows = [r for r in range(int(y0 + 0.15 * h), int(y1 - 0.15 * h) + 1) if wy0 <= r < wy1]

    def side(lines, along, first, at_edge):
        got, at, touching = [], [], 0
        for k in along:
            line = lines(k)
            idx = np.nonzero(line)[0]
            if not len(idx):
                continue
            v = idx[0] if first else idx[-1]
            if v == (0 if first else len(line) - 1):
                touching += 1          # the outline runs on past the window: a neighbor
                continue
            got.append(v + at_edge)
            at.append(k)
        if touching > 0.5 * max(1, len(along)):
            return None
        return _edge(got, at, len(along))

    top = side(lambda c: win[:, c - wx0], cols, True, wy0)
    bottom = side(lambda c: win[:, c - wx0], cols, False, wy0)
    left = side(lambda r: win[r - wy0, :], rows, True, wx0)
    right = side(lambda r: win[r - wy0, :], rows, False, wx0)
    if top is None and bottom is None and left is None and right is None:
        return None
    # a side not found keeps the rectangle's own (no slope)
    top = top or (0.0, y0)
    bottom = bottom or (0.0, y1)
    left = left or (0.0, x0)
    right = right or (0.0, x1)

    def corner(hz, vt):           # y = a x + b meets x = c y + d
        a, b = hz
        c, d = vt
        y = (a * d + b) / (1 - a * c)
        return (c * y + d, y)
    quad = [corner(top, left), corner(top, right), corner(bottom, right), corner(bottom, left)]
    # a sane quadrilateral near the part's place, or nothing
    qx = [p[0] for p in quad]
    qy = [p[1] for p in quad]
    if not (max(qx) - min(qx) > 0.5 * w and max(qy) - min(qy) > 0.5 * h
            and max(qx) - min(qx) < 1.6 * w + 2 and max(qy) - min(qy) < 1.6 * h + 2):
        return None
    return quad


def homography(src, dst):
    """3x3 matrix mapping four points src onto four points dst (projective)."""
    A, b = [], []
    for (x, y), (u, v) in zip(src, dst):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        b.append(u)
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b.append(v)
    h = np.linalg.solve(np.array(A, dtype=np.float64), np.array(b, dtype=np.float64))
    return [*map(float, h), 1.0]
