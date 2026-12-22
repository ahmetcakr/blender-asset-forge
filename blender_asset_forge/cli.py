"""The `forge` command. Runs on the normal Python (no dependencies) and drives Blender headless."""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import textwrap
from glob import glob

from . import __version__

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, '_runner.py')


# ---------------------------------------------------------------- finding Blender

def _candidates():
    env = os.environ.get('BLENDER') or os.environ.get('BLENDER_PATH')
    if env:
        yield env
    found = shutil.which('blender')
    if found:
        yield found
    home = os.path.expanduser('~')
    system = platform.system()
    if system == 'Darwin':
        yield '/Applications/Blender.app/Contents/MacOS/Blender'
        yield os.path.join(home, 'Applications/Blender.app/Contents/MacOS/Blender')
    elif system == 'Windows':
        for root in (os.environ.get('ProgramFiles', r'C:\Program Files'),
                     os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')):
            yield from sorted(glob(os.path.join(root, 'Blender Foundation', 'Blender*', 'blender.exe')),
                              reverse=True)
        yield from sorted(glob(os.path.join(home, 'AppData', 'Local', 'Programs', 'Blender*',
                                            'blender.exe')), reverse=True)
    else:
        yield os.path.join(home, '.local/opt/blender/blender')
        yield from sorted(glob(os.path.join(home, '.local/opt/blender*/blender')), reverse=True)
        yield from sorted(glob('/opt/blender*/blender'), reverse=True)
        yield '/snap/bin/blender'
        yield '/usr/bin/blender'


def find_blender(explicit=None):
    for path in ([explicit] if explicit else _candidates()):
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    raise SystemExit('forge: Blender not found. Install Blender 4.2 or newer, or point to it with '
                     '--blender PATH or the BLENDER environment variable.')


def hdri_dir(blender=None):
    """Blender's bundled CC0 world HDRIs (studiolights/world), or None. The preview lights with these."""
    try:
        exe = os.path.realpath(find_blender(blender))
    except SystemExit:
        return None
    here = os.path.dirname(exe)
    tail = ('datafiles', 'studiolights', 'world')
    found = []
    for root in (here, os.path.join(here, '..', 'Resources'), '/usr/share/blender'):
        found += glob(os.path.join(root, '*', *tail))
    found = [d for d in found if os.path.isfile(os.path.join(d, 'interior.exr'))]
    return os.path.normpath(sorted(found)[-1]) if found else None


# ---------------------------------------------------------------- running

class ForgeError(Exception):
    """A command failed inside Blender (or Blender itself failed)."""

    def __init__(self, message, details=''):
        super().__init__(message)
        self.details = details


def run(args, blender=None, verbose=False):
    """Run one command inside Blender; returns its result dict or raises ForgeError."""
    exe = find_blender(blender)
    cmd = [exe, '-b', '--factory-startup', '--python-exit-code', '1', '-P', RUNNER, '--',
           json.dumps(args)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    result = error = None
    for line in proc.stdout.splitlines():
        if line.startswith('FORGE_RESULT '):
            result = json.loads(line[len('FORGE_RESULT '):])
        elif line.startswith('FORGE_ERROR '):
            error = json.loads(line[len('FORGE_ERROR '):])
    if verbose:
        sys.stderr.write(proc.stdout[-6000:] + proc.stderr[-4000:])
    if error:
        raise ForgeError(error['error'], error['traceback'])
    if proc.returncode != 0 or result is None:
        raise ForgeError(f'Blender failed (exit code {proc.returncode})',
                         proc.stdout[-6000:] + proc.stderr[-4000:])
    return result


# ---------------------------------------------------------------- output

def _rel(path):
    """The path as the user would type it from here; whole on Windows when it is on another drive."""
    try:
        return os.path.relpath(path)
    except ValueError:
        return path


def _fmt_size(s):
    return f'{s["x"]:.2f} x {s["y"]:.2f} x {s["z"]:.2f} m' if s else 'empty'


def _print_stats(st):
    for o in st['objects']:
        print(f'  {o["name"]:<24} {_fmt_size(o["size"]):<26} {o["tris"]:>7} tris')
    if len(st['objects']) > 1:
        print(f'  {"(total)":<24} {_fmt_size(st.get("size")):<26} {st["tris"]:>7} tris')
    extras = []
    if st['bones']:
        extras.append(f'{st["bones"]} bones, up to {st["max_weights_per_vertex"]} weights/vertex')
    if st['animations']:
        extras.append('animations: ' + ', '.join(a['name'] for a in st['animations']))
    if st['materials']:
        extras.append('materials: ' + ', '.join(st['materials']))
    if st['images']:
        extras.append('images: ' + ', '.join(f'{i["name"]} {i["size"][0]}x{i["size"][1]}'
                                             for i in st['images']))
    for e in extras:
        print('  ' + e)


def _print_checks(checks):
    if not checks:
        return True
    ok = all(c['ok'] for c in checks)
    print('checks:')
    for c in checks:
        print(f'  {"ok  " if c["ok"] else "FAIL"} {c["rule"]:<10} {c["value"]} ({c["limit"]})')
        if c.get('detail'):
            print(f'       {c["detail"]}')
    return ok


def _params(items):
    out = {}
    for item in items or []:
        key, sep, value = item.partition('=')
        if not sep:
            raise SystemExit(f'forge: --param needs KEY=VALUE, got {item!r}')
        out[key] = value
    return out


def _rules(a):
    rules = {}
    for key in ('tris', 'verts', 'bones', 'materials', 'weights'):
        if getattr(a, key, None) is not None:
            rules[key] = getattr(a, key)
    size = {axis: getattr(a, axis) for axis in 'xyz' if getattr(a, axis, None)}
    if size:
        rules['size'] = size
    if getattr(a, 'origin', None):
        rules['origin'] = a.origin
    return rules


TEMPLATE = '''\
"""{name}: describe what it is, its style and where it is used."""

import forge as f

META = {{
    'name': '{name}',
    # Real-world size in meters, Z up, front faces -Y. Checked on every build.
    'budget': {{'tris': 1000, 'size': {{'z': [0.5, 1.5]}}}},
    # Values that can be changed with --param key=value.
    'params': {{}},
}}


def build(ctx):
    m = f.Mesh(ctx.name)
    m.box((0.6, 0.4, 0.9), color='#8a7a66', bevel=0.02, anchor='base')
    m.weather(ctx.rng)
    return m.done()
'''


def describe(r):
    """forge analyze's result as short text, for people and agents."""
    o, li = r['object'], r['lighting']
    lines = []
    if r.get('upright'):
        u = r['upright']
        lines.append(f'straightened: the object leaned {u["tilt_was_deg"]} deg, turned {u["turned_deg"]} deg into '
                     f'{os.path.basename(u["image"])}; every pixel below refers to that picture')
    lines += [f'picture {r["image"]["width"]} x {r["image"]["height"]} px, background {r["background"]}',
             f'object box {o["box_px"]} ({o["size_px"][0]} x {o["size_px"][1]} px), {o["axis"]}, '
             f'tilt {o["tilt_deg"]} deg, aspect {o["aspect"]}:1',
             f'lighting: left-right {li["left_minus_right"]:+}, top-bottom {li["top_minus_bottom"]:+}, '
             f'highlights {li["highlights"]:.0%}, deep shadow {li["deep_shadow"]:.0%}',
             'colors: ' + ', '.join(f'{c["hex"]} {c["share"]:.0%}' for c in r['colors']),
             f'bands along the {o["axis"]} axis, {"top to bottom" if o["axis"] == "vertical" else "left to right"}:']
    for b in r['bands']:
        wd = b['width_px']
        line = (f'  {b["n"]}. px {b["from_px"]}-{b["to_px"]} ({b["share_of_length"]:.0%} of length), '
                f'width max {wd["max"]} mean {wd["mean"]} profile {wd["profile"]}, '
                f'colors {" ".join(c["hex"] for c in b["colors"])}, lum {b["luminance"]} contrast {b["contrast"]} '
                f'sat {b["saturation"]}, symmetry {b["symmetry"]}, left-right {b["left_minus_right"]:+}')
        for kind in ('bright_spots', 'dark_spots'):
            sp = b.get(kind) or {}
            name = kind.replace('_', ' ')
            if sp.get('row'):
                rw = sp['row']
                line += (f'; {rw["count"]} {name} in a line ({rw["size_px"]} px, every {rw["spacing_px"]} px) at '
                         + ' '.join(f'({x:.0f},{y:.0f})' for x, y in rw['at_px']))
            if sp.get('texture'):
                line += f'; {name}: {sp["texture"]}'
            elif sp.get('other_at_px'):
                line += f'; {name} at ' + ' '.join(f'({x:.0f},{y:.0f})' for x, y in sp['other_at_px'][:8])
        lines.append(line)
    lines += ['note: ' + n for n in r.get('notes', [])]
    return '\n'.join(lines)


# ---------------------------------------------------------------- commands

def main(argv=None):
    try:
        return _main(argv)
    except ForgeError as e:
        if e.details:
            sys.stderr.write(e.details.rstrip() + '\n')
        raise SystemExit(f'forge: {e}')


def _main(argv=None):
    p = argparse.ArgumentParser(
        prog='forge',
        description='Headless Blender asset forge: build models from Python recipes, measure them, '
                    'render previews and check budgets.')
    p.add_argument('--version', action='version', version=f'blender-asset-forge {__version__}')
    p.add_argument('--blender', help='path to the Blender executable (or set BLENDER)')
    p.add_argument('--json', action='store_true', help='print the raw JSON result')
    p.add_argument('-v', '--verbose', action='store_true', help="show Blender's output")
    sub = p.add_subparsers(dest='cmd', required=True)

    def recipe_opts(sp):
        sp.add_argument('--seed', type=int, help='random seed (default: META["seed"] or 0)')
        sp.add_argument('--param', action='append', metavar='KEY=VALUE', help='override a recipe parameter')
        sp.add_argument('--draft', action='store_true',
                        help='bake wear and projected pictures small and quick, while iterating')

    def preview_opts(sp):
        sp.add_argument('--size', type=int, default=512, help='pixels per view (default 512)')
        sp.add_argument('--no-human', action='store_true', help='leave out the 1.8 m figure')
        sp.add_argument('--look', choices=['auto', 'pbr', 'flat'], default='auto',
                        help='auto: lit with reflections when the model has metal, gloss or glow')

    b = sub.add_parser('build', help='run a recipe and export a .glb')
    b.add_argument('recipe')
    b.add_argument('-o', '--out', help='output .glb (default: <recipe name>.glb here)')
    b.add_argument('--preview', nargs='?', const='', metavar='PNG',
                   help='also render a preview sheet (default: next to the .glb)')
    recipe_opts(b)
    preview_opts(b)

    v = sub.add_parser('preview', help='render a six-view sheet of a recipe or model file')
    v.add_argument('input', help='recipe .py, or .glb/.gltf/.fbx/.obj')
    v.add_argument('-o', '--out', help='output .png (default: <input name>.png here)')
    recipe_opts(v)
    preview_opts(v)

    i = sub.add_parser('inspect', help='report size, triangles, materials, bones, animations')
    i.add_argument('input')
    recipe_opts(i)

    c = sub.add_parser('check', help='check a model against budgets (exit code 1 on failure)')
    c.add_argument('input')
    for key in ('tris', 'verts', 'bones', 'materials', 'weights'):
        c.add_argument(f'--{key}', type=int, help=f'max {key}')
    for axis in 'xyz':
        c.add_argument(f'--{axis}', metavar='MIN:MAX', help=f'size along {axis.upper()} in meters')
    c.add_argument('--origin', choices=['base'], help='origin must be at the bottom center')
    recipe_opts(c)

    cv = sub.add_parser('convert', help='convert a recipe or .fbx/.obj/.gltf model to .glb')
    cv.add_argument('input')
    cv.add_argument('-o', '--out', help='output .glb (default: <input name>.glb here)')
    recipe_opts(cv)

    an = sub.add_parser('analyze', help='measure a reference picture: bands, sizes in px, colors, spots')
    an.add_argument('input', help='a .png, .jpg or .webp picture')
    an.add_argument('-o', '--out', help='also write the result as JSON here')
    an.add_argument('--image', metavar='PNG', help='write a copy of the picture with the bands numbered')
    an.add_argument('--upright', metavar='PNG',
                    help='where to write the straightened copy when the object leans '
                         '(default: <picture name>_upright.png next to the picture)')
    an.add_argument('--no-upright', action='store_true', help='measure the picture as it is, even when the object leans')

    def look_opts(sp, size):
        sp.add_argument('--size', type=int, default=size, help=f'height in pixels (default {size})')
        sp.add_argument('--width', type=int, help='width in pixels (default: the same as --size, a square)')
        sp.add_argument('--backdrop', default='dark', help='dark, light, warm or a #hex color (default dark)')
        sp.add_argument('--azimuth', type=float, help='camera turned from the front, degrees (default -30)')
        sp.add_argument('--elevation', type=float, help='camera looking down, degrees (default 14)')
        sp.add_argument('--lens', type=float, help='focal length in mm (default 60)')
        sp.add_argument('--samples', type=int, help='render samples (default 64)')
        sp.add_argument('--exposure', type=float, help='brighter (+1) or darker (-1)')
        sp.add_argument('--hdri', help="one of Blender's studio lights, e.g. forest.exr (default interior.exr)")
        sp.add_argument('--bloom', type=float, help='glow spill for glowing parts, 0 to turn off (default 0.5)')
        sp.add_argument('--engine', choices=['eevee', 'cycles'],
                        help='eevee: fast; cycles: path traced, slower, true glass and glow that lights (default eevee)')

    r = sub.add_parser('render', help='a beauty shot of one or more models on a studio backdrop')
    r.add_argument('inputs', nargs='+', help='recipes or model files; several stand side by side')
    r.add_argument('-o', '--out', help='output .png (default: <first input name>.png here)')
    recipe_opts(r)
    look_opts(r, 1024)

    t = sub.add_parser('turntable', help='a looping animation of a model turning around (GIF, WebP or MP4)')
    t.add_argument('input', help='recipe or model file; a rig plays its first animation while turning')
    t.add_argument('-o', '--out', help='output .gif, .webp, .mp4, or a folder for the PNG frames '
                                       '(default: <input name>.gif here)')
    t.add_argument('--frames', type=int, default=72, help='frames for one full turn (default 72)')
    t.add_argument('--fps', type=int, default=24, help='frames per second (default 24)')
    recipe_opts(t)
    look_opts(t, 480)

    u = sub.add_parser('ui', help='open the local web app (upload an image, get a model)')
    u.add_argument('--dir', default='forge-workspace', help='workspace folder (default ./forge-workspace)')
    u.add_argument('--port', type=int, default=5190)
    u.add_argument('--no-browser', action='store_true', help="don't open a browser tab")

    sk = sub.add_parser('skill', help='copy the agent skill (SKILL.md, API.md) into a skills folder')
    sk.add_argument('dest', nargs='?', default=os.path.join('.claude', 'skills'),
                    help='skills folder (default .claude/skills; ~/.claude/skills for all projects)')

    n = sub.add_parser('new', help='write a recipe template')
    n.add_argument('name')
    n.add_argument('--dir', default='.')

    sub.add_parser('doctor', help='show the Blender that will be used')

    a = p.parse_args(argv)

    if a.cmd == 'new':
        path = os.path.join(a.dir, f'{a.name}.py')
        if os.path.exists(path):
            raise SystemExit(f'forge: {path} exists')
        os.makedirs(a.dir, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(TEMPLATE.format(name=a.name))
        print(path)
        return 0

    if a.cmd == 'skill':
        dest = os.path.join(os.path.expanduser(a.dest), 'blender-asset-forge')
        os.makedirs(dest, exist_ok=True)
        for name in ('SKILL.md', 'API.md'):
            shutil.copyfile(os.path.join(HERE, 'skill', name), os.path.join(dest, name))
        print(dest)
        return 0

    if a.cmd == 'doctor':
        exe = find_blender(a.blender)
        res = run({'cmd': 'doctor'}, a.blender, a.verbose)
        res['path'] = exe
        if a.json:
            print(json.dumps(res, indent=2))
        else:
            print(f'Blender {res["blender"]} (Python {res["python"]}) at {exe}')
            print('glTF exporter: ' + ('ok' if res['gltf'] else 'MISSING'))
        return 0

    stem = lambda path: os.path.splitext(os.path.basename(path))[0]  # noqa: E731
    args = {'cmd': a.cmd, 'seed': getattr(a, 'seed', None), 'params': _params(getattr(a, 'param', None)),
            'draft': getattr(a, 'draft', False)}

    if a.cmd == 'build':
        out = a.out or f'{stem(a.recipe)}.glb'
        args.update(recipe=os.path.abspath(a.recipe), out=os.path.abspath(out), size=a.size,
                    human=not a.no_human, look=a.look)
        if a.preview is not None:
            args['preview'] = os.path.abspath(a.preview or os.path.splitext(out)[0] + '.png')
        res = run(args, a.blender, a.verbose)
        if a.json:
            print(json.dumps(res, indent=2))
            return 0 if all(c['ok'] for c in res['checks']) else 1
        print(f'built {_rel(res["out"])} ({res["bytes"] / 1024:.1f} KB, seed {res["seed"]}, '
              f'{res["seconds"]} s)')
        _print_stats(res['stats'])
        if res.get('notes'):
            print('notes from the recipe:')
            for ln in res['notes']:
                print('  ' + ln)
        ok = _print_checks(res['checks'])
        if res.get('preview'):
            print(f'preview: {_rel(res["preview"])}')
        return 0 if ok else 1

    if a.cmd == 'preview':
        out = a.out or f'{stem(a.input)}.png'
        args.update(input=os.path.abspath(a.input), out=os.path.abspath(out), size=a.size,
                    human=not a.no_human, look=a.look)
        res = run(args, a.blender, a.verbose)
        print(json.dumps(res, indent=2) if a.json else res['preview'])
        return 0

    if a.cmd == 'analyze':
        args.update(input=os.path.abspath(a.input))
        if a.image:
            args['image'] = os.path.abspath(a.image)
        if not a.no_upright:
            args['upright'] = os.path.abspath(a.upright or os.path.join(
                os.path.dirname(os.path.abspath(a.input)), f'{stem(a.input)}_upright.png'))
        res = run(args, a.blender, a.verbose)
        if a.out:
            with open(a.out, 'w', encoding='utf-8') as fh:
                json.dump(res, fh, indent=1)
        print(json.dumps(res, indent=2) if a.json else describe(res))
        return 0

    if a.cmd in ('render', 'turntable'):
        inputs = a.inputs if a.cmd == 'render' else [a.input]
        default = f'{stem(inputs[0])}.' + ('png' if a.cmd == 'render' else 'gif')
        out = os.path.abspath(a.out or default)
        args.update(cmd='render', inputs=[os.path.abspath(x) for x in inputs], size=a.size, backdrop=a.backdrop,
                    azimuth=a.azimuth, elevation=a.elevation, lens=a.lens, samples=a.samples,
                    exposure=a.exposure, hdri=a.hdri, bloom=a.bloom, engine=a.engine, width=a.width)
        if a.cmd == 'render':
            args['out'] = out
            res = run(args, a.blender, a.verbose)
            print(json.dumps(res, indent=2) if a.json else _rel(res['out']))
            return 0
        ext = os.path.splitext(out)[1].lower()
        if ext and ext not in ('.gif', '.webp', '.mp4'):
            raise SystemExit(f'forge: turntable writes .gif, .webp, .mp4 or a folder, not {ext}')
        ffmpeg = shutil.which('ffmpeg')
        if ext and not ffmpeg:
            raise SystemExit('forge: making a .gif/.webp/.mp4 needs ffmpeg on PATH; '
                             'give a folder as -o to keep the PNG frames instead')
        import tempfile
        frames_dir = tempfile.mkdtemp(prefix='forge_turntable_') if ext else out
        args.update(out=frames_dir, frames=a.frames)
        res = run(args, a.blender, a.verbose)
        if ext:
            src = ['-framerate', str(a.fps), '-i', os.path.join(frames_dir, 'frame_%04d.png')]
            if ext == '.gif':
                enc = ['-vf', 'split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a',
                       '-loop', '0']
            elif ext == '.webp':
                enc = ['-c:v', 'libwebp', '-lossless', '0', '-q:v', '82', '-loop', '0']
            else:
                enc = ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18']
            proc = subprocess.run([ffmpeg, '-y', '-loglevel', 'error', *src, *enc, out],
                                  capture_output=True, text=True)
            shutil.rmtree(frames_dir, ignore_errors=True)
            if proc.returncode != 0:
                raise SystemExit(f'forge: ffmpeg failed: {proc.stderr.strip()[-800:]}')
        print(_rel(out))
        return 0

    if a.cmd == 'ui':
        from .ui.server import serve
        serve(os.path.abspath(a.dir), a.port, a.blender, open_browser=not a.no_browser)
        return 0

    if a.cmd == 'convert':
        out = a.out or f'{stem(a.input)}.glb'
        args.update(input=os.path.abspath(a.input), out=os.path.abspath(out))
        res = run(args, a.blender, a.verbose)
        print(json.dumps(res, indent=2) if a.json else _rel(res['out']))
        return 0

    if a.cmd == 'inspect':
        args.update(input=os.path.abspath(a.input))
        res = run(args, a.blender, a.verbose)
        if a.json:
            print(json.dumps(res, indent=2))
        else:
            print(_rel(res['input']))
            _print_stats(res['stats'])
        return 0

    if a.cmd == 'check':
        args.update(input=os.path.abspath(a.input), rules=_rules(a))
        res = run(args, a.blender, a.verbose)
        if a.json:
            print(json.dumps(res, indent=2))
            return 0 if all(c['ok'] for c in res['checks']) else 1
        print(_rel(res['input']))
        _print_stats(res['stats'])
        if not res['checks']:
            print('no rules given (use --tris, --z, ... or META["budget"] in a recipe)')
            return 0
        return 0 if _print_checks(res['checks']) else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
