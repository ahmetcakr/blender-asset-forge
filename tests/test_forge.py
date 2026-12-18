"""End-to-end tests: they run the real CLI, which runs the real Blender (skipped without one).

    python -m unittest discover -s tests -v
"""

import glob
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from blender_forge.cli import find_blender  # noqa: E402

try:
    find_blender()
    HAVE_BLENDER = True
except SystemExit:
    HAVE_BLENDER = False

EXAMPLES = sorted(glob.glob(os.path.join(ROOT, 'examples', '*.py')))


def forge(*args, check=True):
    """Run the CLI; returns (exit code, stdout, stderr)."""
    env = dict(os.environ, PYTHONPATH=ROOT)
    p = subprocess.run([sys.executable, '-m', 'blender_forge', *args], capture_output=True, text=True,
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
