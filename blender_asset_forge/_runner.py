"""Entry point inside Blender. The CLI starts `blender -b -P runner.py -- '<json>'`.

The last stdout line starting with FORGE_RESULT carries the JSON result; FORGE_ERROR carries a
failure. Blender exits with code 1 on an exception (--python-exit-code 1).
"""

import json
import os
import random
import sys
import time
import traceback
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bpy  # noqa: E402

from forge import analyze, measure, preview, reference, scene, showcase, texture  # noqa: E402


class Params(dict):
    """Recipe parameters; read as ctx.params.name or ctx.params['name']."""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(f'no parameter {key!r} (declare it in META["params"])') from None


class Context:
    def __init__(self, name, seed, params):
        self.name = name
        self.seed = seed
        self.rng = random.Random(seed)
        self.params = params

    def random(self, salt):
        """A separate random stream for one part, so adding parts does not reshuffle others."""
        return random.Random(f'{self.seed}:{salt}')


def _cast(text, default):
    if isinstance(default, bool):
        return text.lower() in ('1', 'true', 'yes', 'on')
    if isinstance(default, int):
        return int(text)
    if isinstance(default, float):
        return float(text)
    if isinstance(default, (list, dict)):
        return json.loads(text)
    return text


def load_recipe(path):
    # Compiled from the source every time: an import would reuse __pycache__, which can be stale
    # when a recipe is saved twice in one second with the same length (the editor's Build button).
    with open(path, encoding='utf-8') as fh:
        source = fh.read()
    mod = types.ModuleType('forge_recipe')
    mod.__file__ = path
    sys.modules['forge_recipe'] = mod
    exec(compile(source, path, 'exec'), mod.__dict__)
    if not callable(getattr(mod, 'build', None)):
        raise ValueError(f'{path}: a recipe must define build(ctx)')
    return mod


def run_recipe(path, seed=None, params=None):
    """Run a recipe in an empty scene; returns (objects, meta)."""
    mod = load_recipe(path)
    meta = dict(getattr(mod, 'META', {}) or {})
    name = meta.get('name') or os.path.splitext(os.path.basename(path))[0]
    p = Params(meta.get('params') or {})
    for key, text in (params or {}).items():
        if key not in p:
            raise ValueError(f'unknown parameter {key!r}; declared: {", ".join(p) or "none"}')
        p[key] = _cast(text, p[key])
    s = seed if seed is not None else meta.get('seed', 0)
    scene.reset()
    reference.configure(os.path.dirname(os.path.abspath(path)), meta.get('reference'))
    # what build() prints (the recipe's own lines, the engine's warnings) goes into the result,
    # so it reaches whoever reads the build report instead of vanishing in Blender's output
    import contextlib
    import io
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        result = mod.build(Context(name, s, p))
    meta['_notes'] = [ln for ln in printed.getvalue().splitlines() if ln.strip()][:40]
    objs = list(result) if isinstance(result, (list, tuple)) else [result]
    for o in objs:
        if not isinstance(o, bpy.types.Object):
            raise TypeError(f'build() must return Blender objects (use Mesh.done()), got {type(o).__name__}')
    budget = meta.get('budget')
    if callable(budget):  # a budget may depend on the parameters
        meta['budget'] = budget(p)
    if len(objs) == 1 and objs[0].name.startswith('model'):
        objs[0].name = name
    bpy.context.view_layer.update()
    shifts = []
    for o in objs:
        scene.bake(o)
        if o.type == 'ARMATURE':
            shifts.append(scene.set_rig_origin(o, meta.get('origin', 'base')))
        else:
            shifts.append(scene.set_origin(o, meta.get('origin', 'base')))
    bpy.context.view_layer.update()
    # only meshes with Part.wear() or Part.project(); pictures are found next to the recipe
    texture.bake_all(objs, meta.get('texture'), os.path.dirname(os.path.abspath(path)))
    focus = meta.get('focus')
    if callable(focus):
        focus = focus(p)
    # focus points are in the recipe's coordinates; follow the model when it was moved
    meta['focus'] = preview.parse_focus(focus, shifts[0] if len(objs) == 1 else None) if focus else None
    meta['_shift'] = shifts[0] if len(objs) == 1 else None
    return objs, meta, s


def cmd_build(a):
    t0 = time.time()
    objs, meta, seed = run_recipe(a['recipe'], a.get('seed'), a.get('params'))
    scene.export_glb(objs, a['out'])
    st = measure.stats(scene.with_children(objs))
    size = a.get('size', 512)
    matched = None
    if len(objs) == 1 and reference.SPEC and 'px' in reference.SPEC:
        matched = preview.match_reference(scene.with_children(objs), meta.get('_shift'), size)
        st['match'] = matched[0]
        st['open_cut'] = [dict(o, px=measure._place_px(o['box']))
                          for o in measure.open_cuts(measure.outlines(scene.with_children(objs)), matched[2])]
    rules = dict(meta.get('budget') or {})
    rules.setdefault('floating', 0)   # made parts must hold together; imported files are not judged
    rules.setdefault('dark_metal', 0.05)
    rules.setdefault('flat', 0.3)
    rules.setdefault('ragged', 0.1)
    rules.setdefault('overlap', 0.05)
    rules.setdefault('open_cut', 0.2)
    if matched:
        rules.setdefault('match', 0.6)
    if 'origin' not in rules and meta.get('origin', 'base') == 'base' and len(objs) == 1:
        rules['origin'] = 'base'
    res = {'out': os.path.abspath(a['out']), 'bytes': os.path.getsize(a['out']), 'seed': seed,
           'stats': st, 'checks': measure.check(st, rules), 'notes': meta.get('_notes', [])}
    if a.get('preview'):
        preview.layout(objs)
        res['preview'] = preview.render_sheet(scene.with_children(objs), a['preview'], size, a.get('human', True),
                                              meta.get('focus') if len(objs) == 1 else None, a.get('look', 'auto'),
                                              matched[1] if matched else None)
    res['seconds'] = round(time.time() - t0, 2)
    return res


def _load_any(path, seed=None, params=None):
    if path.endswith('.py'):
        objs, meta, _ = run_recipe(path, seed, params)
        return objs, meta
    scene.reset()
    return scene.import_file(path), {}


def cmd_preview(a):
    objs, meta = _load_any(a['input'], a.get('seed'), a.get('params'))
    matched = None
    if len(objs) == 1 and meta and reference.SPEC and 'px' in reference.SPEC:
        matched = preview.match_reference(scene.with_children(objs), meta.get('_shift'), a.get('size', 512))
    preview.layout(objs)
    return {'preview': preview.render_sheet(scene.with_children(objs), a['out'], a.get('size', 512), a.get('human', True),
                                            meta.get('focus') if len(objs) == 1 else None, a.get('look', 'auto'),
                                            matched[1] if matched else None)}


def cmd_inspect(a):
    objs, _ = _load_any(a['input'], a.get('seed'), a.get('params'))
    return {'input': os.path.abspath(a['input']), 'stats': measure.stats(objs)}


def cmd_check(a):
    objs, meta = _load_any(a['input'], a.get('seed'), a.get('params'))
    rules = dict(meta.get('budget') or {})
    rules.update(a.get('rules') or {})
    st = measure.stats(scene.with_children(objs))
    return {'input': os.path.abspath(a['input']), 'stats': st, 'checks': measure.check(st, rules)}


def cmd_convert(a):
    objs, _ = _load_any(a['input'], a.get('seed'), a.get('params'))
    roots = [o for o in objs if o.parent is None]
    scene.export_glb(roots, a['out'])
    return {'out': os.path.abspath(a['out']), 'bytes': os.path.getsize(a['out'])}


def cmd_doctor(a):
    return {'blender': bpy.app.version_string, 'python': sys.version.split()[0],
            'gltf': hasattr(bpy.ops.export_scene, 'gltf')}


def cmd_analyze(a):
    reference.configure(os.path.dirname(a['input']), None)
    return analyze.analyze(a['input'], a.get('image'), a.get('upright'))


def cmd_render(a):
    inputs = a['inputs']
    if len(inputs) == 1:
        objs, _ = _load_any(inputs[0], a.get('seed'), a.get('params'))
    else:   # several models: recipes are built and exported first, then all are imported together
        import tempfile
        tmp = tempfile.mkdtemp(prefix='forge_render_')
        files = []
        for i, path in enumerate(inputs):
            if path.endswith('.py'):
                built, _, _ = run_recipe(path, a.get('seed'))
                files.append(os.path.join(tmp, f'{i}.glb'))
                scene.export_glb([o for o in built if o.parent is None], files[-1])
            else:
                files.append(path)
        scene.reset()
        objs = []
        for path in files:
            objs += scene.import_file(path)
    opts = {k: a[k] for k in ('size', 'frames', 'backdrop', 'azimuth', 'elevation', 'lens', 'samples',
                              'hdri', 'bloom', 'spin', 'exposure', 'engine', 'width') if a.get(k) is not None}
    written = showcase.render(scene.with_children(objs), a['out'], **opts)
    return {'out': os.path.abspath(a['out']), 'files': written}


COMMANDS = {'render': cmd_render, 'analyze': cmd_analyze, 'convert': cmd_convert, 'build': cmd_build, 'preview': cmd_preview, 'inspect': cmd_inspect, 'check': cmd_check,
            'doctor': cmd_doctor}


def main():
    args = json.loads(sys.argv[sys.argv.index('--') + 1])
    texture.DRAFT = bool(args.get('draft'))
    try:
        out = COMMANDS[args['cmd']](args)
    except Exception as e:  # report to the CLI, then fail the process
        print('FORGE_ERROR ' + json.dumps({'error': f'{type(e).__name__}: {e}',
                                           'traceback': traceback.format_exc()}), flush=True)
        raise
    print('FORGE_RESULT ' + json.dumps(out), flush=True)


main()
