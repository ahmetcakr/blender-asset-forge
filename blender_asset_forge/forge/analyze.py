"""Measure a reference picture before modeling: what the pixels say, as numbers.

forge analyze reference.png -> composition (background, bounding box, axis, tilt), lighting, and
the object cut into bands along its long axis where its width jumps or narrows (pommel, grip,
guard, head, blade...). Each band gets its pixel range, width profile, colors, contrast,
symmetry, and small bright or dark spots (rivets, studs, eye holes). An annotated copy of the
picture numbers the bands. The agent turns this into the written analysis and the recipe.
"""

import math

import bpy
import numpy as np

from . import reference

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


# ---------------------------------------------------------------- helpers

def _hex(rgb):
    return '#' + ''.join(f'{int(round(max(0.0, min(1.0, float(c))) * 255)):02x}' for c in rgb[:3])


def _components(mask, max_area=None):
    """Connected 8-neighbour components of a boolean mask, from row runs with union-find.
    Returns a list of (area, (x0, y0, x1, y1), (cx, cy)); regions over max_area are skipped."""
    runs = []          # (row, start, end)
    starts = []
    for y in range(mask.shape[0]):
        row = mask[y]
        if not row.any():
            starts.append(len(runs))
            continue
        d = np.diff(np.concatenate(([0], row.view(np.int8), [0])))
        s, e = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
        starts.append(len(runs))
        runs.extend((y, int(a), int(b)) for a, b in zip(s, e))
    starts.append(len(runs))
    parent = list(range(len(runs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for y in range(1, mask.shape[0]):
        prev = range(starts[y - 1], starts[y])
        for i in range(starts[y], starts[y + 1]):
            _, a, b = runs[i]
            for j in prev:
                _, c, d = runs[j]
                if c <= b and a <= d:      # overlap including diagonals (ends are exclusive)
                    ri, rj = find(i), find(j)
                    if ri != rj:
                        parent[ri] = rj
    groups = {}
    for i, (y, a, b) in enumerate(runs):
        g = groups.setdefault(find(i), [0, a, y, b, y, 0.0, 0.0])
        n = b - a
        g[0] += n
        g[1], g[2], g[3], g[4] = min(g[1], a), min(g[2], y), max(g[3], b), max(g[4], y)
        g[5] += (a + b - 1) / 2 * n
        g[6] += y * n
    out = []
    for area, x0, y0, x1, y1, sx, sy in groups.values():
        if max_area is None or area <= max_area:
            out.append((area, (x0, y0, x1, y1 + 1), (sx / area, sy / area)))
    return out


def _median(v, k):
    if k <= 1 or len(v) < k:
        return v.copy()
    pad = k // 2
    p = np.pad(v, pad, mode='edge')
    return np.median(np.lib.stride_tricks.sliding_window_view(p, k), axis=1)


def _kmeans(px, k=3, iters=12):
    """Main colors of pixels (n, 3): [(rgb, share)], biggest first. Deterministic."""
    if len(px) == 0:
        return []
    if len(px) > 6000:
        px = px[np.linspace(0, len(px) - 1, 6000).astype(int)]
    lum = px @ LUMA
    order = np.argsort(lum)
    centers = px[order[np.linspace(0, len(px) - 1, k).astype(int)]].copy()
    for _ in range(iters):
        lab = np.argmin(((px[:, None, :] - centers[None]) ** 2).sum(-1), axis=1)
        for c in range(k):
            sel = px[lab == c]
            if len(sel):
                centers[c] = sel.mean(0)
    lab = np.argmin(((px[:, None, :] - centers[None]) ** 2).sum(-1), axis=1)
    out = [(centers[c], float((lab == c).mean())) for c in range(k)]
    merged = []
    for rgb, share in sorted(out, key=lambda t: -t[1]):
        for m in merged:
            if np.abs(m[0] - rgb).max() < 0.06:
                m[1] += share
                break
        else:
            if share > 0.03:
                merged.append([rgb, share])
    return [(rgb, share) for rgb, share in merged]


def _saturation(rgb):
    mx, mn = rgb.max(-1), rgb.min(-1)
    return np.where(mx > 1e-4, (mx - mn) / np.maximum(mx, 1e-4), 0.0)


# ---------------------------------------------------------------- bands

def _boundaries(w, length, tone=None):
    """Rows where the width profile jumps or narrows to a neck, or the color changes."""
    n = len(w)
    k = max(2, int(round(length * 0.006)))
    cands = []
    for t in range(k, n - k):
        a, b = w[t - k], w[t + k]
        hi, lo = max(a, b), min(a, b)
        if hi > 0 and hi - lo > max(6, 0.3 * hi):
            cands.append((hi - lo) / hi * hi ** 0.5)
        else:
            cands.append(0.0)
    jump = np.zeros(n)
    jump[k:n - k] = cands
    span = max(4, int(length * 0.02))
    peaks = []
    for t in range(n):
        if jump[t] > 0 and jump[t] == jump[max(0, t - span):t + span + 1].max():
            if not peaks or t - peaks[-1][0] > span:
                peaks.append((t, float(jump[t])))
    # necks: a narrow waist between two wider stretches
    win = max(6, int(length * 0.03))
    for t in range(win, n - win):
        if w[t] == w[max(0, t - 2):t + 3].min():
            up, down = w[t - win:t].max(), w[t + 1:t + win + 1].max()
            if w[t] < 0.72 * min(up, down) and min(up, down) - w[t] > 5:
                if all(abs(t - p) > span for p, _ in peaks):
                    peaks.append((t, (min(up, down) - w[t]) / min(up, down) * min(up, down) ** 0.5))
    # color: rows' mean (luminance, saturation) changes for good
    if tone is not None:
        kk = max(4, int(round(length * 0.025)))
        for t in range(kk, n - kk):
            d = float(np.abs(tone[t - kk:t].mean(0) - tone[t:t + kk].mean(0)).max())
            if d > 0.16 and d == max(float(np.abs(tone[u - kk:u].mean(0) - tone[u:u + kk].mean(0)).max())
                                     for u in range(max(kk, t - span), min(n - kk, t + span + 1))):
                if all(abs(t - p) > span for p, _ in peaks):
                    peaks.append((t, d * 4))
    peaks.sort()
    return peaks


def _bands(w, length, tone=None, max_bands=10):
    peaks = _boundaries(w, length, tone)
    min_len = max(4, int(length * 0.025))
    while True:
        cuts = [0] + [p for p, _ in peaks] + [len(w)]
        short = [i for i in range(len(cuts) - 1) if cuts[i + 1] - cuts[i] < min_len]
        if not peaks or (not short and len(cuts) - 1 <= max_bands):
            return cuts
        if short:   # drop the weaker boundary of the shortest band
            i = min(short, key=lambda i: cuts[i + 1] - cuts[i])
            options = [j for j in (i - 1, i) if 0 <= j < len(peaks)]
        else:
            options = range(len(peaks))
        j = min(options, key=lambda j: peaks[j][1])
        peaks.pop(j)


# ---------------------------------------------------------------- digits for the annotated picture

_DIGITS = ['111101101101111', '010110010010111', '111001111100111', '111001111001111', '101101111001001',
           '111100111001111', '111100111101111', '111001001001001', '111101111101111', '111101111001111']


def _draw_number(img, n, x, y, scale, color):
    for k, ch in enumerate(str(n)):
        bits = _DIGITS[int(ch)]
        for i, bit in enumerate(bits):
            if bit == '1':
                r, c = divmod(i, 3)
                y0, x0 = y + r * scale, x + (k * 4 + c) * scale
                img[max(0, y0):max(0, y0 + scale), max(0, x0):max(0, x0 + scale)] = color


# ---------------------------------------------------------------- main

def analyze(path, out_png=None):
    a = reference.pixels(path)
    H, W = a.shape[:2]
    rgb, alpha = a[..., :3], a[..., 3]
    bg = reference.background(a)
    field = reference.object_field(a)
    mask = field > 0
    if mask.sum() < 50:
        raise ValueError('analyze: found no object; the picture needs a plain or transparent background')
    # keep the big pieces; specks of noise on the background are not the object
    comps = _components(mask)
    big = max(c[0] for c in comps)
    boxes = [c[1] for c in comps if c[0] >= big * 0.01]
    keep = np.zeros_like(mask)
    keep[min(b[1] for b in boxes):max(b[3] for b in boxes), min(b[0] for b in boxes):max(b[2] for b in boxes)] = True
    mask &= keep
    ys, xs = np.nonzero(mask)
    bx0, bx1, by0, by1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    cx, cy = float(xs.mean()), float(ys.mean())
    cov = np.cov(np.stack([xs - cx, ys - cy]))
    ev, evec = np.linalg.eigh(cov)
    major = evec[:, 1]
    tilt = math.degrees(math.atan2(major[0], major[1]))   # 0 = vertical, + leans right at the top
    if tilt > 90:
        tilt -= 180
    if tilt < -90:
        tilt += 180
    vertical = (by1 - by0) >= (bx1 - bx0)

    lum = rgb @ LUMA
    obj = mask
    lum_o = lum[obj]
    left, right = lum[:, :int(round(cx))][obj[:, :int(round(cx))]], lum[:, int(round(cx)):][obj[:, int(round(cx)):]]
    top, bottom = lum[:int(round(cy))][obj[:int(round(cy))]], lum[int(round(cy)):][obj[int(round(cy)):]]
    result = {
        'image': {'width': W, 'height': H},
        'background': ('transparent' if bg is None else _hex(bg)),
        'object': {'box_px': [bx0, by0, bx1, by1], 'size_px': [bx1 - bx0, by1 - by0],
                   'share_of_picture': round(float(mask.mean()), 3),
                   'axis': 'vertical' if vertical else 'horizontal', 'tilt_deg': round(tilt, 1),
                   'aspect': round(max(bx1 - bx0, by1 - by0) / max(1, min(bx1 - bx0, by1 - by0)), 2),
                   'center_px': [round(cx, 1), round(cy, 1)]},
        'lighting': {'left_minus_right': round(float(left.mean() - right.mean()), 3) if len(left) and len(right) else 0,
                     'top_minus_bottom': round(float(top.mean() - bottom.mean()), 3) if len(top) and len(bottom) else 0,
                     'highlights': round(float((lum_o > 0.88).mean()), 3),
                     'deep_shadow': round(float((lum_o < 0.08).mean()), 3)},
        'colors': [{'hex': _hex(c), 'share': round(s, 2)} for c, s in _kmeans(rgb[obj], 5)],
    }

    # Work along the long axis: rows of a vertical object, columns of a horizontal one.
    m = mask if vertical else mask.T
    A = a if vertical else a.transpose(1, 0, 2)
    L = lum if vertical else lum.T
    t0, t1 = (by0, by1) if vertical else (bx0, bx1)
    anyr = m[t0:t1].any(1)
    first = np.where(anyr, m[t0:t1].argmax(1), 0)
    last = np.where(anyr, m.shape[1] - 1 - m[t0:t1, ::-1].argmax(1), 0)
    span = np.where(anyr, last - first + 1, 0).astype(np.float64)
    w = _median(span, 5)
    S = _saturation(A[..., :3])
    tone = np.zeros((t1 - t0, 2))
    for t in range(t0, t1):
        row = m[t]
        if row.any():
            tone[t - t0] = (np.median(L[t][row]), np.median(S[t][row]) * 2)   # studs and specks do not count
        elif t > t0:
            tone[t - t0] = tone[t - t0 - 1]
    cuts = _bands(w, t1 - t0, tone)
    bands = []
    for i in range(len(cuts) - 1):
        s0, s1 = t0 + cuts[i], t0 + cuts[i + 1]
        sub = m[s0:s1]
        if not sub.any():
            continue
        ww = span[cuts[i]:cuts[i + 1]]
        cols = np.nonzero(sub.any(0))[0]
        c0, c1 = int(cols.min()), int(cols.max()) + 1
        mid = (c0 + c1) / 2
        px = A[s0:s1][sub][:, :3]
        bl = L[s0:s1][sub]
        # symmetry: the band mirrored about its own middle
        box = sub[:, c0:c1]
        sym = float((box & box[:, ::-1]).sum() / max(1, (box | box[:, ::-1]).sum()))
        half = int(round(mid))
        lh, rh = L[s0:s1, :half][sub[:, :half]], L[s0:s1, half:][sub[:, half:]]
        samples = [int(ww[min(len(ww) - 1, int(round(f * (len(ww) - 1))))]) for f in np.linspace(0, 1, 7)]
        band = {
            'n': len(bands) + 1,
            'from_px': s0, 'to_px': s1, 'length_px': s1 - s0,
            'share_of_length': round((s1 - s0) / (t1 - t0), 3),
            'width_px': {'max': int(ww.max()), 'mean': round(float(ww.mean()), 1), 'profile': samples},
            'across_px': [c0, c1],
            'center_offset_px': round(mid - (cx if vertical else cy), 1),
            'colors': [{'hex': _hex(c), 'share': round(s, 2)} for c, s in _kmeans(px, 3)],
            'luminance': round(float(bl.mean()), 2), 'contrast': round(float(bl.std()), 2),
            'saturation': round(float(_saturation(px).mean()), 2),
            'highlights': round(float((bl > 0.88).mean()), 3),
            'symmetry': round(sym, 2),
            'left_minus_right': round(float(lh.mean() - rh.mean()), 2) if len(lh) and len(rh) else 0,
        }
        # small spots: rivets, studs, gems (bright) and holes, sockets (dark)
        region = np.zeros_like(sub)
        region[:, c0:c1] = sub[:, c0:c1]
        area = int(region.sum())
        bands.append(band)
        for kind, sel in (('bright_spots', (L[s0:s1] > 0.78) & region), ('dark_spots', (L[s0:s1] < 0.12) & region)):
            lo_a, hi_a = max(6, area * 0.0008), area * 0.06
            spots = [c for c in _components(sel, hi_a) if c[0] >= lo_a]
            # a spot is round-ish and not a long streak
            spots = [c for c in spots if max(c[1][2] - c[1][0], c[1][3] - c[1][1]) <= 3 * min(c[1][2] - c[1][0], c[1][3] - c[1][1])]
            if not spots:
                continue
            pts = [((sx, sy + s0) if vertical else (sy + s0, sx), ar) for ar, _, (sx, sy) in spots]
            across = 0 if vertical else 1
            tol = max(3.0, 0.07 * (c1 - c0))
            best = []
            for (p, ar) in pts:   # the biggest group lined up along the axis, of similar size
                grp = [(q, br) for q, br in pts if abs(q[across] - p[across]) <= tol and ar / 3 <= br <= ar * 3]
                if len(grp) > len(best):
                    best = grp
            info = {}
            if len(best) >= 3:
                best.sort(key=lambda g: g[0][1 - across])
                along = [g[0][1 - across] for g in best]
                gaps = np.diff(along)
                size = float(np.sqrt(np.median([b for _, b in best])))
                med = float(np.median(gaps)) if len(gaps) else 0
                if size >= 3 and med > 0 and gaps.min() >= 0.5 * med and gaps.max() <= 1.6 * med:
                    info['row'] = {'count': len(best), 'at_px': [[round(q[0], 1), round(q[1], 1)] for q, _ in best],
                                   'spacing_px': round(float(np.median(gaps)), 1),
                                   'size_px': round(size, 1)}
            rest = len(pts) - len(info.get('row', {}).get('at_px', []))
            if rest > 12:
                info['texture'] = f'{rest} scattered small spots: a hammered, pitted or engraved surface'
            elif rest > 0:
                info['other_at_px'] = [[round(q[0], 1), round(q[1], 1)] for q, _ in pts
                                       if [round(q[0], 1), round(q[1], 1)] not in info.get('row', {}).get('at_px', [])]
            band[kind] = info
    result['bands'] = bands
    result['notes'] = _notes(result)
    if out_png:
        _annotate(a, mask, bands, vertical, out_png)
        result['annotated'] = out_png
    return result


def _notes(r):
    """Plain hints that numbers alone hide."""
    notes = []
    o, li = r['object'], r['lighting']
    if abs(o['tilt_deg']) > 8:
        notes.append(f'The object is tilted {o["tilt_deg"]} degrees from {"vertical" if o["axis"] == "vertical" else "horizontal"}: '
                     'measure lengths along its axis, not along the picture edges.')
    if abs(li['left_minus_right']) > 0.08:
        side = 'left' if li['left_minus_right'] > 0 else 'right'
        notes.append(f'Light comes from the {side}: the other side is darker. A half that is dark on one side only '
                     'is shading (a bevel or a ridge), not paint; paint both sides alike.')
    for b in r['bands']:
        if abs(b['left_minus_right']) > 0.2:
            side = 'left' if b['left_minus_right'] < 0 else 'right'
            notes.append(f'Band {b["n"]}: the {side} side is {abs(b["left_minus_right"]):.2f} darker. On metal that is '
                         'usually a ridge or bevel turned away from the light (a diamond or fullered blade), '
                         'not a second paint color.')
        row = (b.get('bright_spots') or {}).get('row')
        if row:
            notes.append(f'Band {b["n"]}: {row["count"]} bright spots of about {row["size_px"]} px in a line, '
                         f'{row["spacing_px"]} px apart: studs, rivets or gems; model each one.')
        drow = (b.get('dark_spots') or {}).get('row')
        if drow:
            notes.append(f'Band {b["n"]}: {drow["count"]} dark spots in a line, {drow["spacing_px"]} px apart: '
                         'grooves, holes or gaps between segments.')
    return notes


def _annotate(a, mask, bands, vertical, out_png):
    H, W = a.shape[:2]
    bgc = np.array((0.62, 0.64, 0.67), dtype=np.float32)
    img = a[..., :3] * a[..., 3:4] + bgc * (1 - a[..., 3:4])
    img = img.copy()
    palette = [(0.95, 0.35, 0.1), (0.1, 0.55, 0.95)]
    scale = max(2, int(min(H, W) / 120))
    for b in bands:
        col = np.array(palette[(b['n'] - 1) % 2], dtype=np.float32)
        s0, s1 = b['from_px'], b['to_px']
        if vertical:
            img[s0:s0 + max(1, scale // 2), :] = col
            img[s0:s1, :scale] = col
            _draw_number(img, b['n'], scale * 2, (s0 + s1) // 2 - scale * 2, scale, col)
        else:
            img[:, s0:s0 + max(1, scale // 2)] = col
            img[:scale, s0:s1] = col
            _draw_number(img, b['n'], (s0 + s1) // 2 - scale * 2, scale * 2, scale, col)
        for kind, c in (('bright_spots', (1.0, 0.85, 0.1)), ('dark_spots', (0.2, 0.9, 0.9))):
            info = b.get(kind, {})
            for x, y in info.get('row', {}).get('at_px', []) + info.get('other_at_px', []):
                x, y = int(x), int(y)
                r = max(2, scale)
                img[max(0, y - r):y + r + 1, max(0, x - r):max(0, x - r) + 1] = c
                img[max(0, y - r):y + r + 1, min(W - 1, x + r):min(W - 1, x + r) + 1] = c
                img[max(0, y - r):max(0, y - r) + 1, max(0, x - r):x + r + 1] = c
                img[min(H - 1, y + r):min(H - 1, y + r) + 1, max(0, x - r):x + r + 1] = c
    out = np.ones((H, W, 4), dtype=np.float32)
    out[..., :3] = img
    im = bpy.data.images.new('forge_analysis', W, H, alpha=False)
    im.pixels.foreach_set(out[::-1].ravel())
    im.filepath_raw = out_png
    im.file_format = 'PNG'
    im.save()
    bpy.data.images.remove(im)
