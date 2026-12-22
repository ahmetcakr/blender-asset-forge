"""End-to-end tests: they run the real CLI, which runs the real Blender (skipped without one).

    python -m unittest discover -s tests -v
"""

import glob
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import textwrap
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from blender_asset_forge.cli import find_blender  # noqa: E402

try:
    find_blender()
    HAVE_BLENDER = True
except SystemExit:
    HAVE_BLENDER = False

EXAMPLES = sorted(glob.glob(os.path.join(ROOT, 'examples', '*.py')))


def forge(*args, check=True):
    """Run the CLI; returns (exit code, stdout, stderr)."""
    env = dict(os.environ, PYTHONPATH=ROOT)
    p = subprocess.run([sys.executable, '-m', 'blender_asset_forge', *args], capture_output=True, text=True,
                       env=env, cwd=ROOT)
    if check and p.returncode != 0:
        raise AssertionError(f'forge {" ".join(args)} failed ({p.returncode}):\n{p.stdout}\n{p.stderr}')
    return p.returncode, p.stdout, p.stderr


def sha(path):
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def png_size(path):
    with open(path, 'rb') as fh:
        head = fh.read(24)
    assert head[:8] == b'\x89PNG\r\n\x1a\n', 'not a PNG'
    return struct.unpack('>II', head[16:24])


def write_png(path, w, h, raw_rows):
    """A minimal RGBA PNG (raw_rows: filter byte + w*4 bytes per row)."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    with open(path, 'wb') as fh:
        fh.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
                 + chunk(b'IDAT', zlib.compress(raw_rows)) + chunk(b'IEND', b''))


def read_glb(path):
    with open(path, 'rb') as fh:
        data = fh.read()
    n = struct.unpack('<I', data[12:16])[0]
    return json.loads(data[20:20 + n]), data[20 + n + 8:]


def glb_image(gltf, binary, texture_index):
    view = gltf['bufferViews'][gltf['images'][gltf['textures'][texture_index]['source']]['bufferView']]
    start = view.get('byteOffset', 0)
    return binary[start:start + view['byteLength']]


def png_pixels(data):
    """RGB pixels of an 8-bit RGB or RGBA PNG (the filters Blender writes), as (r, g, b) tuples."""
    w, h, depth, kind = struct.unpack('>IIBB', data[16:26])
    assert depth == 8 and kind in (2, 6), (depth, kind)
    bpp = 3 if kind == 2 else 4
    pos, idat = 8, b''
    while pos < len(data):
        n = struct.unpack('>I', data[pos:pos + 4])[0]
        if data[pos + 4:pos + 8] == b'IDAT':
            idat += data[pos + 8:pos + 8 + n]
        pos += 12 + n
    raw, stride, out, prev = zlib.decompress(idat), w * bpp, [], bytearray(w * bpp)
    for y in range(h):
        f, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = prev[i], (prev[i - bpp] if i >= bpp else 0)
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out += [tuple(line[i:i + 3]) for i in range(0, stride, bpp)]
        prev = line
    return out


def glb_channel(path, clip, node, prop):
    """The output values (as tuples) of one animation channel in a .glb."""
    with open(path, 'rb') as fh:
        data = fh.read()
    n = struct.unpack('<I', data[12:16])[0]
    gltf = json.loads(data[20:20 + n])
    binary = data[20 + n + 8:]
    width = {'SCALAR': 1, 'VEC3': 3, 'VEC4': 4}
    for anim in gltf['animations']:
        if anim['name'] != clip:
            continue
        for ch in anim['channels']:
            if gltf['nodes'][ch['target']['node']].get('name') == node and ch['target']['path'] == prop:
                acc = gltf['accessors'][anim['samplers'][ch['sampler']]['output']]
                view = gltf['bufferViews'][acc['bufferView']]
                w = width[acc['type']]
                start = view.get('byteOffset', 0) + acc.get('byteOffset', 0)
                vals = struct.unpack_from(f'<{acc["count"] * w}f', binary, start)
                return [vals[i:i + w] for i in range(0, len(vals), w)]
    raise AssertionError(f'no {clip}/{node}.{prop} channel in {path}')


@unittest.skipUnless(HAVE_BLENDER, 'Blender not found')
class ForgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='forge_test_')

    def out(self, name):
        return os.path.join(self.tmp, name)

    def test_examples_build_within_budget(self):
        self.assertGreaterEqual(len(EXAMPLES), 5)
        for recipe in EXAMPLES:
            with self.subTest(recipe=os.path.basename(recipe)):
                glb = self.out(os.path.basename(recipe)[:-3] + '.glb')
                _, stdout, _ = forge('--json', 'build', recipe, '-o', glb)
                res = json.loads(stdout)
                self.assertTrue(res['checks'], 'example has no budget')
                for c in res['checks']:
                    self.assertTrue(c['ok'], c)
                self.assertGreater(res['stats']['tris'], 0)
                self.assertTrue(all(n.startswith('forge_') for n in res['stats']['materials']),
                                res['stats']['materials'])
                self.assertTrue(os.path.getsize(glb) > 0)

    def test_every_modeling_call(self):
        recipe = os.path.join(ROOT, 'tests', 'recipes', 'all_features.py')
        _, stdout, _ = forge('--json', 'build', recipe, '-o', self.out('all.glb'))
        st = json.loads(stdout)['stats']
        self.assertGreater(st['tris'], 500)
        self.assertGreater(st['size']['x'], 5.5)  # the row of shapes really was laid out

    def test_plain_bpy_recipe_applies_modifiers(self):
        recipe = os.path.join(ROOT, 'tests', 'recipes', 'plain_bpy.py')
        _, stdout, _ = forge('--json', 'build', recipe, '-o', self.out('plain.glb'))
        objs = {o['name']: o for o in json.loads(stdout)['stats']['objects']}
        self.assertGreater(objs['bevelled_cube']['tris'], 12)  # the bevel modifier was applied
        for o in objs.values():  # each object got its own origin at the bottom center
            self.assertLess(abs(o['size']['z'] - (1.0 if o['name'] == 'bevelled_cube' else 0.6)), 0.01)

    def test_same_seed_same_bytes(self):
        recipe = os.path.join(ROOT, 'examples', 'wooden_crate.py')
        a, b, c = self.out('a.glb'), self.out('b.glb'), self.out('c.glb')
        forge('build', recipe, '-o', a)
        forge('build', recipe, '-o', b)
        forge('build', recipe, '-o', c, '--seed', '7')
        self.assertEqual(sha(a), sha(b))
        self.assertNotEqual(sha(a), sha(c))

    def test_params(self):
        recipe = os.path.join(ROOT, 'examples', 'wooden_crate.py')
        _, stdout, _ = forge('--json', 'build', recipe, '-o', self.out('big.glb'), '--param', 'size=0.9')
        size = json.loads(stdout)['stats']['size']
        self.assertAlmostEqual(size['z'], 0.9, delta=0.02)
        code, _, err = forge('build', recipe, '-o', self.out('x.glb'), '--param', 'nope=1', check=False)
        self.assertNotEqual(code, 0)
        self.assertIn('unknown parameter', err)

    def test_export_import_round_trip(self):
        recipe = os.path.join(ROOT, 'examples', 'oil_barrel.py')
        glb = self.out('barrel.glb')
        _, built, _ = forge('--json', 'build', recipe, '-o', glb)
        _, read, _ = forge('--json', 'inspect', glb)
        b, r = json.loads(built)['stats'], json.loads(read)['stats']
        self.assertEqual(b['tris'], r['tris'])
        for axis in 'xyz':
            self.assertAlmostEqual(b['size'][axis], r['size'][axis], delta=0.002)
        self.assertTrue(r['objects'][0]['color_attributes'], 'vertex colors lost in export')

    def test_check_fails_with_exit_code(self):
        glb = self.out('cone.glb')
        forge('build', os.path.join(ROOT, 'examples', 'traffic_cone.py'), '-o', glb)
        code, stdout, _ = forge('check', glb, '--tris', '10', '--z', '0.6:0.8', check=False)
        self.assertEqual(code, 1)
        self.assertIn('FAIL tris', stdout)
        self.assertIn('ok   size.z', stdout)
        code, _, _ = forge('check', glb, '--tris', '1000', '--origin', 'base')
        self.assertEqual(code, 0)

    def test_floating_parts(self):
        """A head above its neck fails; parts cut into each other or sunk in the ground pass."""
        recipe = self.out('floating.py')

        def build(head_z):
            with open(recipe, 'w') as fh:
                fh.write(
                    'import forge as f\n'
                    "META = {'name': 'pole'}\n"
                    'def build(ctx):\n'
                    '    m = f.Mesh(ctx.name)\n'
                    "    m.cylinder(0.05, 1.0, anchor='base')\n"
                    f'    m.sphere(0.1, at=(0, 0, {head_z}))\n'
                    '    m.sphere(0.02, at=(0.09, 0, %s))\n' % (head_z + 0.02) +   # an ear in the head
                    '    m.sphere(0.1, at=(0.5, 0, 0.0))\n'          # a rock sunk to its middle
                    '    m.sphere(0.1, at=(-0.5, 0, 0.05))\n'        # one sunk less deep
                    '    return m.done()\n')
            return forge('build', recipe, '-o', self.out('pole.glb'), check=False)

        code, stdout, _ = build(1.15)
        self.assertEqual(code, 1, stdout)
        self.assertIn('FAIL floating   1', stdout)
        self.assertIn('0.20 x 0.20 x 0.20 m', stdout)   # the head (with its ear), nothing else
        code, stdout, _ = build(1.05)
        self.assertEqual(code, 0, stdout)
        self.assertIn('ok   floating   0', stdout)

    def test_human_base_and_rig(self):
        """f.human builds a rigged body; posing a bone moves that arm (and the gear in its hand)."""
        recipe = os.path.join(ROOT, 'tests', 'recipes', 'posed_human.py')
        sizes, tris = {}, {}
        for flag in ('false', 'true'):
            _, stdout, _ = forge('--json', 'build', recipe, '-o', self.out(f'h_{flag}.glb'),
                                 '--param', f'raise_arm={flag}')
            res = json.loads(stdout)
            st = res['stats']
            self.assertEqual(st['bones'], 21)
            self.assertLessEqual(st['max_weights_per_vertex'], 2)
            self.assertEqual(st['floating'], [])
            self.assertTrue(all(c['ok'] for c in res['checks']), res['checks'])
            sizes[flag], tris[flag] = st['size'], st['tris']
        self.assertAlmostEqual(sizes['false']['z'], 1.8, delta=0.005)    # height is exact
        self.assertGreater(abs(sizes['true']['y'] - sizes['false']['y']), 0.2)   # the arm swung
        _, stdout, _ = forge('--json', 'inspect', self.out('h_true.glb'))
        self.assertEqual(json.loads(stdout)['stats']['bones'], 21)     # the rig is in the file
        _, stdout, _ = forge('--json', 'build', recipe, '-o', self.out('mitt.glb'), '--param', 'fingers=false')
        self.assertLess(json.loads(stdout)['stats']['tris'], tris['false'])   # mittens are cheaper

    def test_convert_keeps_animation(self):
        """Opening an animated file keeps its clips moving (import parks rigs in the rest pose to measure)."""
        built, opened = self.out('wave.glb'), self.out('wave_opened.glb')
        forge('build', os.path.join(ROOT, 'tests', 'recipes', 'waving_arm.py'), '-o', built)
        forge('convert', built, '-o', opened)
        for path in (built, opened):
            with self.subTest(file=os.path.basename(path)):
                rotations = glb_channel(path, 'Wave', 'upper', 'rotation')
                spread = max(max(q[i] for q in rotations) - min(q[i] for q in rotations) for i in range(4))
                self.assertGreater(spread, 0.3, f'the upper bone does not move: {rotations[:4]}')

    def test_wear_bakes_textures(self):
        """Part.wear() bakes color, roughness and metallic images into the .glb in place of vertex colors,
        the same bytes every time; a dark painted non-metal part is not taken for dark metal."""
        recipe = os.path.join(ROOT, 'tests', 'recipes', 'worn_box.py')
        a, b = self.out('worn_a.glb'), self.out('worn_b.glb')
        _, stdout, _ = forge('--json', 'build', recipe, '-o', a)
        res = json.loads(stdout)
        self.assertTrue(all(c['ok'] for c in res['checks']), res['checks'])
        self.assertTrue(all(n.startswith('forge_') for n in res['stats']['materials']), res['stats']['materials'])
        forge('build', recipe, '-o', b)
        self.assertEqual(sha(a), sha(b))
        with open(a, 'rb') as fh:
            data = fh.read()
        n = struct.unpack('<I', data[12:16])[0]
        gltf = json.loads(data[20:20 + n])
        self.assertGreaterEqual(len(gltf['images']), 2)          # color, and metallic+roughness packed
        for mat in gltf['materials']:
            pbr = mat['pbrMetallicRoughness']
            self.assertIn('baseColorTexture', pbr)
            self.assertIn('metallicRoughnessTexture', pbr)
        for prim in (p for m in gltf['meshes'] for p in m['primitives']):
            self.assertIn('TEXCOORD_0', prim['attributes'])
            self.assertNotIn('COLOR_0', prim['attributes'])      # would multiply the baked colors again
        bad = self.out('bad_wear.py')
        with open(bad, 'w') as fh:
            fh.write("import forge as f\ndef build(ctx):\n    m = f.Mesh()\n    m.box((1, 1, 1)).wear(rust=2)\n"
                     "    return m.done()\n")
        code, _, err = forge('build', bad, '-o', self.out('bad.glb'), check=False)
        self.assertNotEqual(code, 0)
        self.assertIn('wear rust must be between 0 and 1', err)

    def test_glass_and_grain(self):
        """material('glass') exports as see-through (KHR_materials_transmission); wear(grain) puts
        streaks into the baked color, so a plank's color varies more than without it."""
        def recipe(grain):
            path = self.out(f'pane_{grain}.py')
            with open(path, 'w') as fh:
                fh.write("import forge as f\ndef build(ctx):\n    m = f.Mesh('pane')\n"
                         f"    m.box((0.8, 0.1, 0.05), at=(0, 0, 0.025), color='#8a5a34').wear(dirt=0.2, grain={grain})\n"
                         "    m.box((0.3, 0.004, 0.3), at=(0, 0, 0.2), color='#e8f0f0').material('glass')\n"
                         "    return m.done()\n")
            return path

        spread = {}
        for grain in (0.0, 1.0):
            glb = self.out(f'pane_{grain}.glb')
            forge('build', recipe(grain), '-o', glb)
            gltf, binary = read_glb(glb)
            glass = [mat for mat in gltf['materials'] if mat['name'].startswith('forge_glass')]
            self.assertEqual(len(glass), 1, [mat['name'] for mat in gltf['materials']])
            self.assertEqual(glass[0]['extensions']['KHR_materials_transmission']['transmissionFactor'], 1)
            wood = next(mat for mat in gltf['materials'] if mat['name'].startswith('forge_vertex_color'))
            px = [p for p in png_pixels(glb_image(gltf, binary, wood['pbrMetallicRoughness']['baseColorTexture']['index']))
                  if sum(p) > 60 and p[0] > p[2] + 20]                  # the wood's texels, not the empty space
            lum = [sum(p) / 3 for p in px]
            mean = sum(lum) / len(lum)
            spread[grain] = (sum((v - mean) ** 2 for v in lum) / len(lum)) ** 0.5
        self.assertGreater(spread[1.0], spread[0.0] * 1.5, spread)

    def test_render_and_turntable(self):
        """forge render writes a still of the given size (wide with --width, several models in a row);
        forge turntable writes its frames into a folder, or a GIF when ffmpeg is there."""
        cone = os.path.join(ROOT, 'examples', 'traffic_cone.py')
        crate = os.path.join(ROOT, 'examples', 'wooden_crate.py')
        still = self.out('still.png')
        forge('render', cone, '-o', still, '--size', '64', '--samples', '4')
        self.assertEqual(png_size(still), (64, 64))
        wide = self.out('wide.png')
        forge('render', cone, crate, '-o', wide, '--size', '48', '--width', '96', '--samples', '4')
        self.assertEqual(png_size(wide), (96, 48))
        frames = self.out('frames')
        forge('turntable', cone, '-o', frames, '--frames', '3', '--size', '48', '--samples', '2')
        self.assertEqual(sorted(os.listdir(frames)), ['frame_0000.png', 'frame_0001.png', 'frame_0002.png'])
        self.assertNotEqual(sha(os.path.join(frames, 'frame_0000.png')), sha(os.path.join(frames, 'frame_0001.png')))
        if shutil.which('ffmpeg'):
            gif = self.out('turn.gif')
            forge('turntable', cone, '-o', gif, '--frames', '3', '--size', '48', '--samples', '2')
            with open(gif, 'rb') as fh:
                self.assertEqual(fh.read(4), b'GIF8')

    def test_project_picture(self):
        """Part.project() bakes the picture onto the front: the left half red, the right half blue as in
        plate.png; depth adds a normal map; a missing picture is a clear error."""
        work = self.out('plate')
        os.makedirs(work)
        recipe = os.path.join(work, 'projected_plate.py')
        with open(os.path.join(ROOT, 'tests', 'recipes', 'projected_plate.py')) as src, open(recipe, 'w') as dst:
            dst.write(src.read())
        code, _, err = forge('build', recipe, '-o', self.out('p0.glb'), check=False)
        self.assertNotEqual(code, 0)
        self.assertIn('image not found', err)
        rows = [bytes([0]) + b''.join(bytes((220, 30, 30, 255)) if x < 32 else bytes((30, 30, 220, 255))
                                     for x in range(64)) for _ in range(64)]
        write_png(os.path.join(work, 'plate.png'), 64, 64, b''.join(rows))
        glb = self.out('plate.glb')
        _, stdout, _ = forge('--json', 'build', recipe, '-o', glb, '--draft')
        self.assertTrue(all(c['ok'] for c in json.loads(stdout)['checks']))
        gltf, binary = read_glb(glb)
        mat = gltf['materials'][0]
        self.assertIn('normalTexture', mat)
        color = png_pixels(glb_image(gltf, binary, mat['pbrMetallicRoughness']['baseColorTexture']['index']))
        # the front faces are where the picture's colors are: count clearly red and clearly blue texels
        red = sum(1 for r, g, b in color if r > 150 and b < 80)
        blue = sum(1 for r, g, b in color if b > 150 and r < 80)
        self.assertGreater(red, 200)
        self.assertGreater(blue, 200)
        # depth: the edge between the halves is a step in height, so the normal map bends there
        normal = png_pixels(glb_image(gltf, binary, mat['normalTexture']['index']))
        bent = sum(1 for r, g, b in normal if abs(r - 128) > 4 or abs(g - 128) > 4)
        self.assertGreater(bent, 20)

    def test_project_fit_presses_a_skewed_face_square(self):
        """A block face drawn skewed (turned and in perspective) with a frame on it, and a plate built
        square and 1 cm off: fit=True lands the frame square on the plate; without it the frame is
        crooked."""
        work = self.out('fit')
        os.makedirs(work)
        quad = [(110, 95), (300, 118), (292, 318), (98, 300)]   # top left, top right, bottom right, bottom left

        def inside(x, y, q):
            n = len(q)
            return all((q[(i + 1) % n][0] - q[i][0]) * (y - q[i][1]) - (q[(i + 1) % n][1] - q[i][1]) * (x - q[i][0]) >= 0
                       for i in range(n))

        def lerp(a, b, t):
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)

        def at(s, t):   # a point s across and t down the skewed face
            return lerp(lerp(quad[0], quad[1], s), lerp(quad[3], quad[2], s), t)
        outer = [at(0.15, 0.15), at(0.85, 0.15), at(0.85, 0.85), at(0.15, 0.85)]
        inner = [at(0.19, 0.19), at(0.81, 0.19), at(0.81, 0.81), at(0.19, 0.81)]
        rows = []
        for y in range(400):
            row = b''
            for x in range(400):
                if inside(x, y, outer) and not inside(x, y, inner):
                    row += bytes((25, 25, 25, 255))
                elif inside(x, y, quad):
                    row += bytes((200, 200, 205, 255))
                else:
                    row += bytes((0, 0, 0, 0))
            rows.append(bytes([0]) + row)
        write_png(os.path.join(work, 'face.png'), 400, 400, b''.join(rows))
        slopes = {}
        for fit in (False, True):
            recipe = os.path.join(work, f'plate{int(fit)}.py')
            with open(recipe, 'w') as fh:
                fh.write(textwrap.dedent(f'''
                    import forge as f
                    META = {{'name': 'plate', 'budget': {{'tris': 500}},
                            'reference': {{'image': 'face.png', 'px': ((0, 0), (400, 400)),
                                          'to': ((-0.2, 0.4), (0.2, 0.0))}}}}
                    def build(ctx):
                        m = f.Mesh(ctx.name)
                        m.box((0.19, 0.02, 0.2), at=(0.01, 0, 0.2), color='#888888').project(fit={fit})
                        return m.done()
                '''))
            png = self.out(f'fit{int(fit)}.png')
            forge('render', recipe, '-o', png, '--size', '400', '--azimuth', '0', '--elevation', '0',
                  '--lens', '300', '--backdrop', 'light', '--draft')
            with open(png, 'rb') as fh:
                data = fh.read()
            w = struct.unpack('>I', data[16:20])[0]
            dark = [(i % w, i // w) for i, (r, g, b) in enumerate(png_pixels(data)) if r + g + b < 210]
            ys = sorted(y for _, y in dark)
            cut = ys[len(ys) // 8]
            top = [(x, y) for x, y in dark if y <= cut]        # the frame's top edge
            n = len(top)
            mx, my = sum(x for x, _ in top) / n, sum(y for _, y in top) / n
            k = sum((x - mx) * (y - my) for x, y in top) / sum((x - mx) ** 2 for x, _ in top)
            slopes[fit] = math.degrees(math.atan(k))
        self.assertLess(abs(slopes[True]), 1.0, slopes)
        self.assertGreater(abs(slopes[False]), 2.5, slopes)

    def test_analyze_finds_relief_and_turned_parts(self):
        """A head carved with a fine pattern and drawn turned 5 degrees on a plain haft: analyze calls the
        head relief and turned (counterclockwise positive), and the plain haft neither."""
        def pixel(x, y):
            u, v = x - 60, y - 40                                            # head center
            c, s = math.cos(math.radians(5)), math.sin(math.radians(5))
            hu, hv = c * u - s * v, s * u + c * v                            # turned back by 5 degrees
            if abs(hu) < 50 and abs(hv) < 20:                                # head: a checker of 4 px cells
                return (200, 200, 205, 255) if (int(hu + 100) // 4 + int(hv + 100) // 4) % 2 else (90, 90, 95, 255)
            if 54 <= x < 66 and 60 <= y < 230:                               # plain haft
                return (120, 90, 60, 255)
            return (0, 0, 0, 0)
        rows = [bytes([0]) + b''.join(bytes(pixel(x, y)) for x in range(120)) for y in range(240)]
        pic = self.out('turned_head.png')
        write_png(pic, 120, 240, b''.join(rows))
        _, stdout, _ = forge('--json', 'analyze', pic)
        r = json.loads(stdout)
        self.assertNotIn('upright', r)
        head = r['bands'][0]
        haft = [b for b in r['bands'] if b['from_px'] <= 150 < b['to_px']][0]
        self.assertAlmostEqual(head['turned_deg'], 5, delta=1.0)
        self.assertGreater(head['fine_detail'], 0.09)
        self.assertEqual(haft['turned_deg'], 0)
        self.assertLess(haft['fine_detail'] or 0, 0.05)
        self.assertTrue(any('Band 1: strong surface detail' in n for n in r['notes']), r['notes'])
        self.assertTrue(any('angle=5' in n for n in r['notes']), r['notes'])

    def test_ragged_and_overlap_checks(self):
        """A guard traced from a region that runs down into the blade fails 'overlap' (its straight
        cut stands in front of the blade), regions that meet pass; a saw-tooth outline fails
        'ragged'; a blade region that starts below where the blade does fails 'open_cut'.
        trace(mirror=) fills the side of a blade a shadow ate from the other side."""
        work = self.out('sword_parts')
        os.makedirs(work)
        recipe = os.path.join(work, 'sword_parts.py')
        with open(os.path.join(ROOT, 'tests', 'recipes', 'sword_parts.py')) as src, open(recipe, 'w') as dst:
            dst.write(src.read())

        def px(x, y):       # a guard bar (rows 14-21) over a blade (rows 22-77)
            if 14 <= y <= 21 and 16 <= x <= 63:
                return (200, 200, 200, 255)
            if 22 <= y <= 77 and 28 <= x <= 51:
                return (150, 150, 150, 255)
            return (0, 0, 0, 0)
        rows = [bytes([0]) + b''.join(bytes(px(x, y)) for x in range(80)) for y in range(80)]
        write_png(os.path.join(work, 'sword.png'), 80, 80, b''.join(rows))

        def checks(*params):
            args = [a for k in params for a in ('--param', k)]
            _, stdout, _ = forge('--json', 'build', recipe, '-o', self.out('sword.glb'), *args, check=False)
            return {c['rule']: c for c in json.loads(stdout)['checks']}

        meet = checks()
        self.assertTrue(meet['overlap']['ok'], meet['overlap'])
        self.assertTrue(meet['ragged']['ok'], meet['ragged'])
        self.assertTrue(meet['open_cut']['ok'], meet['open_cut'])
        short = checks('blade_from=32')       # rows 22-31 of the blade are left out
        self.assertFalse(short['open_cut']['ok'], short['open_cut'])
        self.assertIn('picture px', short['open_cut']['detail'])
        clash = checks('guard_to=40')
        self.assertFalse(clash['overlap']['ok'], clash['overlap'])
        self.assertIn('picture px', clash['overlap']['detail'])
        saw = checks('zigzag=1')
        self.assertFalse(saw['ragged']['ok'], saw['ragged'])
        self.assertTrue(saw['overlap']['ok'], saw['overlap'])

        def shade(x, y):    # the same blade with its right half (x 40-51) as dark as the backdrop
            return (150, 150, 150, 255) if 22 <= y <= 77 and 28 <= x <= 39 else (0, 0, 0, 0)
        rows = [bytes([0]) + b''.join(bytes(shade(x, y)) for x in range(80)) for y in range(80)]
        write_png(os.path.join(work, 'shade.png'), 80, 80, b''.join(rows))
        width = {}
        for mirror in (0, 1):
            _, stdout, _ = forge('--json', 'build', recipe, '-o', self.out('shade.glb'),
                                 '--param', 'shade=1', '--param', f'mirror={mirror}', check=False)
            b = json.loads(stdout)['stats']['bounds']
            width[mirror] = b['max'][0] - b['min'][0]
        self.assertAlmostEqual(width[0], 0.06, delta=0.006)      # 12 px at 0.005 m/px: half a blade
        self.assertAlmostEqual(width[1], 0.12, delta=0.006)      # 24 px: the whole blade

    def test_inflate(self):
        """inflate() swells a traced outline into a closed solid, depth to the front and back to the
        back, with the outline where it was; detail presses the picture's fine relief in (a light
        dot rises) without moving the edge; over= layers one inflated part on another; lathe_profile spins an outline;
        trace(within=) cuts a shape to another outline; a part much
        thinner than wide fails the flat check."""
        work = self.out('disc')
        os.makedirs(work)
        recipe = os.path.join(work, 'inflated_disc.py')
        with open(os.path.join(ROOT, 'tests', 'recipes', 'inflated_disc.py')) as src, open(recipe, 'w') as dst:
            dst.write(src.read())

        def px(x, y):       # a grey disc 60 px across with a small white dot at its middle
            r2 = (x - 39.5) ** 2 + (y - 39.5) ** 2
            if r2 > 30 ** 2:
                return (0, 0, 0, 0)
            return (255, 255, 255, 255) if r2 < 4 ** 2 else (120, 120, 120, 255)
        rows = [bytes([0]) + b''.join(bytes(px(x, y)) for x in range(80)) for y in range(80)]
        write_png(os.path.join(work, 'disc.png'), 80, 80, b''.join(rows))

        def build(name, *params):
            args = [a for k in params for a in ('--param', k)]
            code, stdout, _ = forge('--json', 'build', recipe, '-o', self.out(name), *args, check=False)
            return code, json.loads(stdout)

        code, plain = build('disc.glb')
        self.assertEqual(code, 0, plain['checks'])
        lo, hi = plain['stats']['bounds']['min'], plain['stats']['bounds']['max']
        self.assertAlmostEqual(hi[0] - lo[0], 0.30, delta=0.01)          # 60 px at 0.005 m/px
        self.assertAlmostEqual(hi[1] - lo[1], 0.12, delta=0.004)         # depth + back
        self.assertAlmostEqual(-lo[1] / (hi[1] - lo[1]), 0.07 / 0.12, delta=0.03)   # front swells toward -Y
        self.assertAlmostEqual(plain['stats']['inflated'][0]['ratio'], 0.12 / 0.3, delta=0.02)
        flat = [c for c in plain['checks'] if c['rule'] == 'flat'][0]
        self.assertTrue(flat['ok'], flat)

        code, relief = build('disc_relief.glb', 'detail=0.01')
        self.assertEqual(code, 0, relief['checks'])
        rlo, rhi = relief['stats']['bounds']['min'], relief['stats']['bounds']['max']
        self.assertLess(rlo[1], lo[1] - 0.004)                           # the light dot stands out
        self.assertAlmostEqual(rhi[0] - rlo[0], hi[0] - lo[0], delta=0.001)   # the edge stayed

        # carve sinks the picture's dark hollows and raises nothing: the light dot stays flat,
        # a dark middle (hole.png: the same disc with a dark core) sinks the front's top in
        def hole(x, y):
            r2 = (x - 39.5) ** 2 + (y - 39.5) ** 2
            if r2 > 30 ** 2:
                return (0, 0, 0, 0)
            return (30, 30, 30, 255) if r2 < 15 ** 2 else (120, 120, 120, 255)
        rows = [bytes([0]) + b''.join(bytes(hole(x, y)) for x in range(80)) for y in range(80)]
        write_png(os.path.join(work, 'hole.png'), 80, 80, b''.join(rows))
        code, light = build('disc_carve_light.glb', 'carve=0.03')
        self.assertEqual(code, 0, light['checks'])
        self.assertAlmostEqual(light['stats']['bounds']['min'][1], lo[1], delta=0.001)
        code, carved = build('disc_carve.glb', 'carve=0.03', 'image=hole.png')
        self.assertEqual(code, 0, carved['checks'])
        clo, chi = carved['stats']['bounds']['min'], carved['stats']['bounds']['max']
        self.assertGreater(clo[1], lo[1] + 0.005)                        # the dark middle sank
        self.assertAlmostEqual(chi[1], hi[1], delta=0.001)               # the back stayed
        self.assertAlmostEqual(chi[0] - clo[0], hi[0] - lo[0], delta=0.001)   # and so did the edge

        # a layer over the disc rises from the disc's own front, not from the middle; the back
        # stays as it was and the layer is judged with the disc, not as a flat part of its own
        code, layered = build('disc_layer.glb', 'layer=0.02')
        self.assertEqual(code, 0, layered['checks'])
        llo, lhi = layered['stats']['bounds']['min'], layered['stats']['bounds']['max']
        self.assertAlmostEqual(llo[1], lo[1] - 0.02, delta=0.004)
        self.assertAlmostEqual(lhi[1], hi[1], delta=0.001)
        self.assertEqual(len(layered['stats']['inflated']), 1)
        self.assertEqual(layered['stats']['floating'], [])

        # lathe_profile turns the front outline into a profile: the disc spins into a ball
        code, ball = build('disc_ball.glb', 'shape=lathe')
        self.assertEqual(code, 0, ball['checks'])
        blo, bhi = ball['stats']['bounds']['min'], ball['stats']['bounds']['max']
        for axis in (0, 1, 2):
            self.assertAlmostEqual(bhi[axis] - blo[axis], 0.30, delta=0.012)

        # trace(within=, inset=) keeps only the part of the shape inside another outline
        _, cut = build('disc_within.glb', 'shape=within')     # covers only part of the picture
        clo, chi = cut['stats']['bounds']['min'], cut['stats']['bounds']['max']
        self.assertAlmostEqual(chi[0] - clo[0], 0.15 - 0.05 - 0.01, delta=0.008)

        code, thin = build('disc_thin.glb', 'depth=0.01', 'back=0.01')
        self.assertNotEqual(code, 0)
        flat = [c for c in thin['checks'] if c['rule'] == 'flat'][0]
        self.assertFalse(flat['ok'])
        self.assertIn('from the side it is a plate', flat['detail'])

    def test_project_wrap(self):
        """sides='wrap' lays the picture all the way round a round part (the front alone covers about
        half of it); a painted-in background (opaque white around the object) is never laid on it."""
        work = self.out('can')
        os.makedirs(work)
        recipe = os.path.join(work, 'wrapped_can.py')
        with open(os.path.join(ROOT, 'tests', 'recipes', 'wrapped_can.py')) as src, open(recipe, 'w') as dst:
            dst.write(src.read())

        def px(x, y):       # a red band 20 px either side of the middle, on opaque white
            return (220, 30, 30, 255) if 20 <= x < 60 and 10 <= y < 50 else (255, 255, 255, 255)
        rows = [bytes([0]) + b''.join(bytes(px(x, y)) for x in range(80)) for y in range(80)]
        write_png(os.path.join(work, 'can.png'), 80, 80, b''.join(rows))

        share = {}
        for sides in ('front', 'wrap'):
            glb = self.out(f'can_{sides}.glb')
            forge('build', recipe, '-o', glb, '--param', f'sides={sides}')
            gltf, binary = read_glb(glb)
            mat = gltf['materials'][0]
            pixels = png_pixels(glb_image(gltf, binary, mat['pbrMetallicRoughness']['baseColorTexture']['index']))
            red = sum(1 for p in pixels if p[0] > 150 and p[1] < 90 and p[2] < 90)
            blue = sum(1 for p in pixels if p[2] > 120 and p[0] < 110)
            white = sum(1 for p in pixels if min(p[:3]) > 230)
            share[sides] = red / max(red + blue, 1)
            self.assertEqual(white, 0, f'{sides}: the white background was laid on the can')
        self.assertGreater(share['wrap'], share['front'] * 1.5, share)

    def test_trace_and_match(self):
        """f.trace() cuts a shape from the reference picture in model coordinates; the build measures
        how well the front view covers the picture, and the preview gains the overlay column."""
        work = self.out('cross')
        os.makedirs(work)
        recipe = os.path.join(work, 'traced_cross.py')
        with open(os.path.join(ROOT, 'tests', 'recipes', 'traced_cross.py')) as src, open(recipe, 'w') as dst:
            dst.write(src.read())

        def opaque(x, y):   # a cross: bar 30..50 wide, arms 10..70 long; the rest see-through
            return (30 <= x < 50 and 10 <= y < 70) or (10 <= x < 70 and 25 <= y < 45)
        rows = [bytes([0]) + b''.join(bytes((200, 40, 40, 255)) if opaque(x, y) else bytes((0, 0, 0, 0))
                                     for x in range(80)) for y in range(80)]
        write_png(os.path.join(work, 'cross.png'), 80, 80, b''.join(rows))
        png = self.out('cross.png')
        _, stdout, _ = forge('--json', 'build', recipe, '-o', self.out('cross.glb'), '--draft',
                             '--preview', png, '--size', '128')
        res = json.loads(stdout)
        # the cross is 0.4 m wide (60 px at 0.005 m/px) and 0.3 m tall, standing on the ground
        size = res['stats']['bounds']['max'][0] - res['stats']['bounds']['min'][0]
        self.assertAlmostEqual(size, 0.30, delta=0.01)
        self.assertAlmostEqual(res['stats']['bounds']['max'][2], 0.30, delta=0.01)
        match = res['stats']['match']
        self.assertGreater(match['iou'], 0.9, match)
        self.assertLess(max(abs(v) for v in match['offset_px']), 1.5, match)
        self.assertTrue(all(c['ok'] for c in res['checks']), res['checks'])
        with open(png, 'rb') as fh:
            w, h = struct.unpack('>II', fh.read(24)[16:24])
        self.assertEqual((w, h), (4 * 128, 2 * 128))

        # moved off the drawing: the match check fails and says how far
        code, stdout, _ = forge('--json', 'build', recipe, '-o', self.out('cross2.glb'), '--draft',
                                '--param', 'shift=0.08', check=False)
        self.assertNotEqual(code, 0)
        res = json.loads(stdout)
        bad = [c for c in res['checks'] if c['rule'] == 'match'][0]
        self.assertFalse(bad['ok'])
        self.assertGreater(abs(res['stats']['match']['offset_px'][0]), 10)

        # pick on an empty pixel is a clear error
        with open(recipe) as fh:
            text = fh.read()
        with open(recipe, 'w') as fh:
            fh.write(text.replace('f.trace()', 'f.trace(pick=(2, 2))'))
        code, _, err = forge('build', recipe, '-o', self.out('cross3.glb'), check=False)
        self.assertNotEqual(code, 0)
        self.assertIn('no outline around pixel', err)

    def test_analyze_picture(self):
        """forge analyze cuts an object into bands where its width or color changes, finds a line of
        studs, notes a blade lit from one side, and writes the numbered picture."""
        def pixel(x, y):
            if 10 <= y < 40 and (x - 50) ** 2 + (y - 25) ** 2 <= 15 ** 2:       # disc
                return (200, 200, 205, 255)
            if 40 <= y < 100 and 44 <= x < 56:                                   # grip with studs
                if 48 <= x < 52 and any(abs(y - c) < 2 for c in (50, 62, 74, 86)):
                    return (250, 250, 250, 255)
                return (40, 30, 25, 255)
            if 100 <= y < 110 and 25 <= x < 75:                                  # guard
                return (150, 150, 155, 255)
            if 110 <= y < 230 and 40 <= x < 60 - (y - 110) // 12:               # blade, dark left half
                return (60, 60, 65, 255) if x < 50 else (225, 225, 230, 255)
            return (0, 0, 0, 0)
        rows = [bytes([0]) + b''.join(bytes(pixel(x, y)) for x in range(100)) for y in range(240)]
        pic = self.out('sword.png')
        write_png(pic, 100, 240, b''.join(rows))
        out = self.out('sword_bands.png')
        _, stdout, _ = forge('--json', 'analyze', pic, '--image', out)
        r = json.loads(stdout)
        self.assertEqual(r['background'], 'transparent')
        self.assertEqual(r['object']['axis'], 'vertical')
        self.assertEqual(r['object']['box_px'], [25, 10, 75, 230])
        starts = [b['from_px'] for b in r['bands']]
        for edge in (40, 100, 110):   # disc | grip | guard | blade
            self.assertTrue(any(abs(s - edge) <= 3 for s in starts), (edge, starts))
        grip = [b for b in r['bands'] if b['from_px'] <= 60 < b['to_px']][0]
        self.assertEqual(grip['bright_spots']['row']['count'], 4)
        self.assertAlmostEqual(grip['bright_spots']['row']['spacing_px'], 12, delta=1)
        blade = r['bands'][-1]
        self.assertLess(blade['left_minus_right'], -0.3)
        self.assertTrue(any('darker' in n for n in r['notes']))
        with open(out, 'rb') as fh:
            self.assertEqual(struct.unpack('>II', fh.read(24)[16:24]), (100, 240))
        # the text form names the bands and the studs
        _, text, _ = forge('analyze', pic)
        self.assertIn('4 bright spots in a line', text)

    def test_analyze_straightens_a_leaning_object(self):
        """A spear drawn at 30 degrees is turned upright into a copy that analyze measures instead, and
        that copy is the picture a recipe projects; an axe standing straight is left alone even though
        its head sticks out to one side."""
        def spear(u, v):   # upright model: shaft 8 px wide, a head 30 px wide at the top
            if -4 <= u < 4 and -100 <= v < 70:
                return (40, 40, 45, 255)
            if 70 <= v < 110 and abs(u) < 15 * (110 - v) / 40:
                return (210, 210, 215, 255)
            return (0, 0, 0, 0)

        def picture(path, shape, lean, w=260, h=260):
            c, s = math.cos(math.radians(lean)), math.sin(math.radians(lean))
            rows = []
            for y in range(h):
                row = []
                for x in range(w):
                    dx, dy = x - w / 2, h / 2 - y          # y up
                    u, v = c * dx - s * dy, s * dx + c * dy   # back into the upright model
                    row.append(bytes(shape(u, v)))
                rows.append(bytes([0]) + b''.join(row))
            write_png(path, w, h, b''.join(rows))

        pic = self.out('spear30.png')
        picture(pic, spear, 30)   # the top leans to the right
        _, stdout, _ = forge('--json', 'analyze', pic)
        r = json.loads(stdout)
        upright = self.out('spear30_upright.png')
        self.assertEqual(r['upright']['image'], upright)
        self.assertAlmostEqual(r['upright']['turned_deg'], -30, delta=1)
        self.assertEqual(r['object']['axis'], 'vertical')
        self.assertLess(abs(r['object']['tilt_deg']), 1.5)
        w, h = r['object']['size_px']
        self.assertAlmostEqual(h, 210, delta=6)   # the spear's own length, no longer a diagonal
        self.assertAlmostEqual(w, 30, delta=4)
        self.assertIn('spear30_upright.png', r['notes'][0])
        with open(upright, 'rb') as fh:
            self.assertEqual(struct.unpack('>II', fh.read(24)[16:24]), tuple(r['image'].values()))
        _, text, _ = forge('analyze', pic)
        self.assertTrue(text.startswith('straightened: the object leaned'), text)

        # --no-upright measures the picture as it is
        os.remove(upright)
        _, stdout, _ = forge('--json', 'analyze', pic, '--no-upright')
        self.assertNotIn('upright', json.loads(stdout))
        self.assertFalse(os.path.exists(upright))

        def axe(u, v):   # haft upright, head on the right only
            if -4 <= u < 4 and -100 <= v < 100:
                return (120, 80, 50, 255)
            if 4 <= u < 60 and 40 <= v < 95 - u // 3:
                return (180, 180, 190, 255)
            return (0, 0, 0, 0)
        pic = self.out('axe.png')
        picture(pic, axe, 0)
        _, stdout, _ = forge('--json', 'analyze', pic)
        self.assertNotIn('upright', json.loads(stdout))
        self.assertFalse(os.path.exists(self.out('axe_upright.png')))

        # a recipe projects from the upright copy: its pixels line up with the model
        forge('analyze', self.out('spear30.png'))
        recipe = self.out('spear_up.py')
        with open(recipe, 'w') as fh:
            fh.write(textwrap.dedent('''
                import forge as f
                S = 0.01
                META = {'name': 'spear_up', 'budget': {'tris': 2000},
                        'reference': {'image': 'spear30_upright.png', 'px': ((0, 0), (100, 100)),
                                      'to': ((0, 0), (1, -1))}}
                def build(ctx):
                    m = f.Mesh(ctx.name)
                    outline = f.trace('shape')[0]
                    m.extrude(outline, 0.02, plane='XZ', color='#888888')
                    return m.done()
            '''))
        _, stdout, _ = forge('--json', 'build', recipe, '-o', self.out('spear_up.glb'), '--draft')
        st = json.loads(stdout)['stats']
        self.assertAlmostEqual(st['size']['z'], 2.1, delta=0.08)   # 210 px upright at 1 cm per px
        self.assertAlmostEqual(st['size']['x'], 0.30, delta=0.05)
        self.assertGreater(st['match']['iou'], 0.9, st['match'])   # the front view covers the upright copy

    def test_surface_kinds_and_blade(self):
        """Metal, polished and glow parts export as glTF PBR and emissive materials; a blade has a
        sharp edge and a thick middle; parts made before an ico sphere keep their faces."""
        glb = self.out('saber.glb')
        _, stdout, _ = forge('--json', 'build', os.path.join(ROOT, 'examples', 'crescent_saber.py'), '-o', glb)
        self.assertIn('forge_polished', json.loads(stdout)['stats']['materials'])
        with open(glb, 'rb') as fh:
            data = fh.read()
        n = struct.unpack('<I', data[12:16])[0]
        mats = {m['name']: m for m in json.loads(data[20:20 + n])['materials']}
        self.assertEqual(mats['forge_polished']['pbrMetallicRoughness'].get('metallicFactor', 1.0), 1.0)
        self.assertLess(mats['forge_polished']['pbrMetallicRoughness']['roughnessFactor'], 0.3)
        self.assertEqual(mats['forge_metal']['pbrMetallicRoughness'].get('metallicFactor', 1.0), 1.0)
        glow = [m for k, m in mats.items() if k.startswith('forge_glow_')]
        self.assertTrue(glow and all(max(m['emissiveFactor']) > 0.5 for m in glow), glow)

        recipe = self.out('kinds.py')
        with open(recipe, 'w') as fh:
            fh.write(
                'import forge as f\n'
                "META = {'origin': 'keep', 'budget': {'floating': None}}\n"
                'def build(ctx):\n'
                '    m = f.Mesh()\n'
                "    box = m.box((0.2, 0.2, 0.2), color='#888888')\n"
                '    m.sphere(0.1, at=(1, 0, 0), subdiv=3)\n'
                "    box.material('metal')   # after the sphere: must still reach the box\n"
                "    m.blade([(0, 0), (0.1, 0), (0.05, 0.5)], thickness=0.02, edge=0.01, spine=[0, 1],\n"
                "            at=(2, 0, 0)).material('polished')\n"
                "    m.box((0.1, 0.1, 0.1), at=(3, 0, 0)).material('glow', glow='#ff8800')\n"
                '    return m.done()\n')
        glb = self.out('kinds.glb')
        _, stdout, _ = forge('--json', 'build', recipe, '-o', glb)
        st = json.loads(stdout)['stats']
        self.assertEqual(st['materials'], ['forge_glow_ff8800_3', 'forge_metal', 'forge_polished',
                                           'forge_vertex_color'])
        with open(glb, 'rb') as fh:
            data = fh.read()
        n = struct.unpack('<I', data[12:16])[0]
        used = {m['name'] for m in json.loads(data[20:20 + n])['materials']}
        self.assertIn('forge_metal', used)   # the box faces really carry it
        dark = recipe.replace('kinds', 'dark')
        with open(dark, 'w') as fh:
            fh.write("import forge as f\ndef build(ctx):\n    m = f.Mesh()\n"
                     "    m.box((1, 1, 1), color='#3a3d42', anchor='base').material('metal')\n    return m.done()\n")
        code, stdout, _ = forge('build', dark, '-o', glb, check=False)
        self.assertEqual(code, 1)
        self.assertIn('FAIL dark_metal', stdout)
        with open(recipe, 'w') as fh:
            fh.write("import forge as f\ndef build(ctx):\n    m = f.Mesh()\n    m.box((1, 1, 1)).material('chrome')\n"
                     "    return m.done()\n")
        code, _, err = forge('build', recipe, '-o', glb, check=False)
        self.assertNotEqual(code, 0)
        self.assertIn('material kind must be one of', err)

    def test_blade_barbs_do_not_fold(self):
        """Barbs on a blade's edge narrower than two honed bands come out as sharp bevel, not as
        faces folded over each other: every front triangle faces the front, every back one the back."""
        recipe = self.out('barbs.py')
        with open(recipe, 'w') as fh:
            fh.write(
                'import forge as f\n'
                "META = {'origin': 'keep'}\n"
                'def build(ctx):\n'
                '    m = f.Mesh()\n'
                '    side = []\n'
                '    for i in range(8):            # barbs 6 mm long, 8 mm apart, up a 6 cm wide blade\n'
                '        z = 0.1 + 0.04 * i\n'
                '        side += [(0.03, z), (0.036, z + 0.004), (0.03, z + 0.008)]\n'
                '    right = [(0.0, 0.0)] + side + [(0.03, 0.5), (0.0, 0.55)]\n'
                '    left = [(-x, z) for x, z in reversed(right[1:-1])]\n'
                "    m.blade(right + left, thickness=lambda u, v: 0.004 + 0.006 * min(1.0, v / 0.3), edge=0.008)\n"
                '    return m.done()\n')
        glb = self.out('barbs.glb')
        forge('build', recipe, '-o', glb)
        gltf, binary = read_glb(glb)

        def accessor(i, width, fmt):
            acc = gltf['accessors'][i]
            view = gltf['bufferViews'][acc['bufferView']]
            start = view.get('byteOffset', 0) + acc.get('byteOffset', 0)
            size = struct.calcsize('<' + fmt)
            stride = view.get('byteStride', size * width)
            return [struct.unpack_from('<' + fmt * width, binary, start + k * stride) for k in range(acc['count'])]

        flipped = total = 0
        for prim in gltf['meshes'][0]['primitives']:
            pos = accessor(prim['attributes']['POSITION'], 3, 'f')
            kind = {5121: 'B', 5123: 'H', 5125: 'I'}[gltf['accessors'][prim['indices']]['componentType']]
            idx = [i[0] for i in accessor(prim['indices'], 1, kind)]
            for t in range(0, len(idx), 3):
                a, b, c = (pos[k] for k in idx[t:t + 3])
                u = [b[k] - a[k] for k in range(3)]
                v = [c[k] - a[k] for k in range(3)]
                nz = u[0] * v[1] - u[1] * v[0]                # glTF +Z is the model's front (-Y)
                cz = (a[2] + b[2] + c[2]) / 3
                if abs(cz) > 1e-4 and abs(nz) > 1e-12:
                    total += 1
                    flipped += (nz > 0) != (cz > 0)
        self.assertGreater(total, 50)
        self.assertEqual(flipped, 0, f'{flipped} of {total} triangles face the wrong way')

    def test_preview_sheet(self):
        png = self.out('rock.png')
        forge('preview', os.path.join(ROOT, 'examples', 'rock.py'), '-o', png, '--size', '128')
        self.assertEqual(png_size(png), (384, 256))   # 3 x 2 tiles
        # three focus points: the close-up tile is a 2 x 2 grid of half-size shots
        png = self.out('villager.png')
        forge('preview', os.path.join(ROOT, 'examples', 'villager.py'), '-o', png, '--size', '128')
        self.assertEqual(png_size(png), (384, 256))
        # shiny parts switch to the lit look; two focus points make two tall halves
        png = self.out('saber.png')
        forge('preview', os.path.join(ROOT, 'examples', 'crescent_saber.py'), '-o', png, '--size', '128')
        self.assertEqual(png_size(png), (384, 256))
        forge('preview', os.path.join(ROOT, 'examples', 'crescent_saber.py'), '-o', png, '--size', '129',
              '--look', 'flat')
        self.assertEqual(png_size(png), (387, 258))

    def test_recipe_error_is_reported(self):
        bad = self.out('bad.py')
        with open(bad, 'w') as fh:
            fh.write('import forge as f\n\ndef build(ctx):\n    m = f.Mesh()\n    m.box((1, 1))\n')
        code, _, err = forge('build', bad, '-o', self.out('bad.glb'), check=False)
        self.assertNotEqual(code, 0)
        self.assertIn('ValueError', err)
        self.assertIn('bad.py', err)  # the traceback points into the recipe

    def test_new_template_builds(self):
        code, stdout, _ = forge('new', 'thing', '--dir', self.tmp)
        path = stdout.strip()
        self.assertTrue(os.path.isfile(path))
        _, stdout, _ = forge('--json', 'build', path, '-o', self.out('thing.glb'))
        self.assertTrue(all(c['ok'] for c in json.loads(stdout)['checks']))


if __name__ == '__main__':
    unittest.main()
