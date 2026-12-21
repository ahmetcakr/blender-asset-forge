"""The two engines that turn a reference image (and chat messages) into a recipe.

claude-code: runs the Claude Code CLI headless in the project folder (uses the user's own Claude
             Code sign-in; no API key). It may only read and write files there and run ./forge.
api:         calls the Claude API with the `anthropic` SDK (optional extra: pip install
             'blender-forge[api]'), with one tool that builds the recipe and returns the preview.
"""

import base64
import glob
import json
import os
import shutil
import subprocess
import sys

from .. import cli
from . import prompt
from .store import IMAGE_TYPES

MAX_API_TURNS = 14


class EngineError(Exception):
    pass


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- shared: building

def build(project, blender=None, draft=False):
    """Build recipe.py into model.glb + preview.png and store the stats. Returns the result dict.
    draft: quick small texture bakes, for the agent's own tries (the app builds the final one in full)."""
    res = cli.run({'cmd': 'build', 'recipe': project.path('recipe.py'), 'out': project.path('model.glb'),
                   'preview': project.path('preview.png'), 'size': 512, 'human': True,
                   'seed': None, 'params': {}, 'draft': draft}, blender)
    project.update(stats=res['stats'], checks=res['checks'], error=None)
    return res


def analyze(project, blender=None):
    """Measure the reference picture: writes analysis.json and analysis.png, returns the text
    for the agent, or None when the picture cannot be measured (a busy background)."""
    ref = project.reference()
    if not ref:
        return None
    try:
        res = cli.run({'cmd': 'analyze', 'input': project.path(ref), 'image': project.path('analysis.png'),
                       'seed': None, 'params': {}}, blender)
    except cli.ForgeError:
        return None
    with open(project.path('analysis.json'), 'w', encoding='utf-8') as fh:
        json.dump(res, fh, indent=1)
    return cli.describe(res)


def report(res):
    """A build result as short text for the agent."""
    lines = [f'Built model.glb ({res["bytes"] / 1024:.1f} KB).']
    for o in res['stats']['objects']:
        s = o['size']
        lines.append(f'- {o["name"]}: {s["x"]:.3f} x {s["y"]:.3f} x {s["z"]:.3f} m, {o["tris"]} tris')
    for ln in res.get('notes') or []:
        lines.append(f'- note: {ln}')
    for c in res['checks']:
        lines.append(f'- check {c["rule"]}: {"ok" if c["ok"] else "FAIL"} ({c["value"]}, {c["limit"]})'
                     + (f': {c["detail"]}' if c.get('detail') else ''))
    return '\n'.join(lines)


# ---------------------------------------------------------------- Claude Code CLI

def find_claude(explicit=''):
    """Path to the Claude Code CLI, or None."""
    candidates = [explicit] if explicit else []
    candidates.append(shutil.which('claude') or '')
    home = os.path.expanduser('~')
    candidates += [os.path.join(home, '.claude', 'local', 'claude'), os.path.join(home, '.local', 'bin', 'claude')]
    # The VS Code extension ships the CLI too; take the newest.
    exts = []
    for editor in ('.vscode', '.vscode-oss', '.vscode-insiders', '.cursor', '.windsurf'):
        exts += glob.glob(os.path.join(home, editor, 'extensions', 'anthropic.claude-code-*', 'resources',
                                       'native-binary', 'claude*'))

    def version(path):
        name = path.split('anthropic.claude-code-')[1].split(os.sep)[0]
        return [int(x) if x.isdigit() else 0 for x in name.split('-')[0].split('.')]

    candidates += sorted(exts, key=version, reverse=True)
    for c in candidates:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def _forge_wrapper(project):
    """./forge in the project folder runs this blender-forge with this Python."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(cli.__file__)))  # folder holding blender_forge/
    path = project.path('forge')
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('#!/bin/sh\n'
                 f'PYTHONPATH="{root}${{PYTHONPATH:+:$PYTHONPATH}}" exec "{sys.executable}" -m blender_forge "$@"\n')
    os.chmod(path, 0o755)


def _describe_tool(name, inp):
    if name in ('Write', 'Edit') and os.path.basename(inp.get('file_path', '')) == 'analysis.md':
        return 'Writing the analysis'
    if name in ('Write', 'Edit'):
        return f'{"Writing" if name == "Write" else "Editing"} {os.path.basename(inp.get("file_path", ""))}'
    if name == 'Read':
        f = os.path.basename(inp.get('file_path', ''))
        if f == 'analysis.png':
            return 'Looking at the measured bands'
        return 'Looking at the preview' if f == 'preview.png' else 'Looking at the reference' \
            if f.startswith('reference') else f'Reading {f}'
    if name == 'Bash':
        cmd = inp.get('command', '')
        return 'Building the model' if ' build ' in f' {cmd} ' else f'Running {cmd[:60]}'
    return name


def run_claude_code(project, text, settings, on_progress, job):
    exe = find_claude(settings.get('claude_path'))
    if not exe:
        raise EngineError('Claude Code CLI not found. Install Claude Code, or set its path in Settings.')
    _forge_wrapper(project)
    session = project.meta.get('session')
    cmd = [exe, '-p', text, '--output-format', 'stream-json', '--verbose',
           '--permission-mode', 'acceptEdits',
           '--append-system-prompt', prompt.system_prompt('claude-code', project.reference())]
    if settings.get('cli_model'):
        cmd += ['--model', settings.get('cli_model')]
    if session:
        cmd += ['--resume', session]
    cmd += ['--allowedTools', 'Read', 'Write', 'Edit', 'Bash(./forge:*)']
    proc = subprocess.Popen(cmd, cwd=project.dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace')
    job.proc = proc
    final, failed = None, None
    for line in proc.stdout:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        kind = ev.get('type')
        if kind == 'system' and ev.get('subtype') == 'init' and ev.get('session_id'):
            project.update(session=ev['session_id'])
        elif kind == 'assistant':
            for b in ev.get('message', {}).get('content', []):
                if b.get('type') == 'tool_use':
                    on_progress(_describe_tool(b.get('name'), b.get('input') or {}))
                elif b.get('type') == 'text' and b.get('text', '').strip():
                    on_progress(b['text'].strip())
        elif kind == 'result':
            if ev.get('session_id'):
                project.update(session=ev['session_id'])
            if ev.get('is_error') or ev.get('subtype') != 'success':
                failed = ev.get('result') or ev.get('subtype') or 'Claude Code stopped with an error'
            else:
                final = ev.get('result') or ''
    proc.wait()
    job.proc = None
    if job.cancelled:
        raise Cancelled()
    if failed or proc.returncode != 0:
        err = proc.stderr.read()[-2000:] if proc.stderr else ''
        raise EngineError(failed or f'Claude Code exited with code {proc.returncode}: {err.strip()}')
    return final or ''


# ---------------------------------------------------------------- Claude API

ANALYSIS_TOOL = {
    'name': 'save_analysis',
    'description': 'Save your written analysis of the reference picture (markdown) as analysis.md.',
    'strict': True,
    'eager_input_streaming': True,
    'input_schema': {
        'type': 'object',
        'properties': {'markdown': {'type': 'string', 'description': 'The whole analysis.'}},
        'required': ['markdown'],
        'additionalProperties': False,
    },
}

BUILD_TOOL = {
    'name': 'build_recipe',
    'description': ('Write the complete recipe file (Python source for blender-forge) and build it. '
                    'Returns the build report (size, triangles, budget checks) and the four-view preview '
                    'sheet image, or the error traceback if the recipe failed.'),
    'strict': True,
    'eager_input_streaming': True,
    'input_schema': {
        'type': 'object',
        'properties': {'code': {'type': 'string', 'description': 'The whole recipe.py file.'}},
        'required': ['code'],
        'additionalProperties': False,
    },
}


def _image_block(path):
    ext = os.path.splitext(path)[1].lower()
    media = IMAGE_TYPES.get(ext, 'image/png')
    with open(path, 'rb') as fh:
        data = base64.standard_b64encode(fh.read()).decode('ascii')
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': media, 'data': data}}


def api_available():
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def run_api(project, text, settings, on_progress, job, blender=None, client=None):
    """`client` is for tests; normally an anthropic.Anthropic() is made from the settings."""
    try:
        import anthropic
    except ImportError:
        anthropic = None
    if client is None:
        if anthropic is None:
            raise EngineError("The API engine needs the anthropic package: pip install 'blender-forge[api]'")
        key = settings.get('api_key')
        # No key in the settings: the SDK finds ANTHROPIC_API_KEY or an `ant auth login` profile.
        client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    api_errors = (anthropic.APIStatusError, anthropic.APIConnectionError) if anthropic else ()

    history_path = project.path('api_messages.json')
    try:
        with open(history_path, encoding='utf-8') as fh:
            messages = json.load(fh)
    except (OSError, ValueError):
        messages = []
    content = []
    if not messages and project.reference():
        content.append(_image_block(project.path(project.reference())))
        if os.path.isfile(project.path('analysis.png')):
            content.append({'type': 'text', 'text': 'The same picture with the measured bands numbered:'})
            content.append(_image_block(project.path('analysis.png')))
    content.append({'type': 'text', 'text': text})
    messages.append({'role': 'user', 'content': content})

    def save():
        with open(history_path, 'w', encoding='utf-8') as fh:
            json.dump(messages, fh)

    system = prompt.system_prompt('api')
    final = ''
    bad_json = 0
    for _ in range(MAX_API_TURNS):
        if job.cancelled:
            raise Cancelled()
        try:
            with client.beta.messages.stream(
                model=settings.get('api_model') or 'claude-opus-5-5',
                max_tokens=64000,
                betas=['server-side-fallback-2026-07-01'],
                fallbacks='default',
                output_config={'effort': settings.get('effort') or 'high'},
                system=system,
                tools=[ANALYSIS_TOOL, BUILD_TOOL],
                messages=messages,
            ) as stream:
                msg = stream.get_final_message()
        except ValueError:
            # The SDK could not parse a streamed tool input at all: ask again (bounded).
            bad_json += 1
            if bad_json > 2:
                raise EngineError('The model sent unreadable tool input several times.')
            continue
        except TypeError as e:
            raise EngineError(f'Your anthropic package is too old for this request ({e}). '
                              "Run: pip install -U 'blender-forge[api]'") from e
        except api_errors as e:
            if isinstance(e, anthropic.APIStatusError):
                raise EngineError(f'Claude API error {e.status_code}: {e.message}') from e
            raise EngineError(f'Cannot reach the Claude API: {e}') from e

        messages.append({'role': 'assistant', 'content': [b.to_dict() for b in msg.content]})
        save()
        for b in msg.content:
            if b.type == 'text' and b.text.strip():
                final = b.text.strip()
        if msg.stop_reason == 'refusal':
            raise EngineError('The model declined this request.')
        if msg.stop_reason == 'max_tokens':
            raise EngineError('The reply was cut off (max_tokens). Try a simpler request.')
        if msg.stop_reason == 'pause_turn':
            continue
        uses = [b for b in msg.content if b.type == 'tool_use']
        if not uses:
            break
        if final:
            on_progress(final)
            final = ''
        results = []
        for u in uses:
            if u.name == 'save_analysis':
                md = (u.input or {}).get('markdown') if isinstance(u.input, dict) else None
                if not isinstance(md, str) or not md.strip():
                    results.append({'type': 'tool_result', 'tool_use_id': u.id, 'is_error': True,
                                    'content': json.dumps({'INVALID_INPUT': 'save_analysis needs {"markdown": "<text>"}'})})
                    continue
                project.write_analysis(md)
                on_progress('Wrote the analysis')
                results.append({'type': 'tool_result', 'tool_use_id': u.id, 'content': 'Saved analysis.md.'})
                continue
            code = (u.input or {}).get('code') if isinstance(u.input, dict) else None
            if u.name != 'build_recipe' or not isinstance(code, str) or not code.strip():
                results.append({'type': 'tool_result', 'tool_use_id': u.id, 'is_error': True,
                                'content': json.dumps({'INVALID_INPUT': 'build_recipe needs {"code": "<recipe>"}'})})
                continue
            project.write_recipe(code)
            on_progress('Building the model')
            try:
                res = build(project, blender, draft=True)
            except cli.ForgeError as e:
                on_progress(f'Build failed: {e}')
                results.append({'type': 'tool_result', 'tool_use_id': u.id, 'is_error': True,
                                'content': f'{e}\n\n{e.details[-4000:]}'})
                continue
            job.built = True
            on_progress('Looking at the preview')
            results.append({'type': 'tool_result', 'tool_use_id': u.id, 'content': [
                {'type': 'text', 'text': report(res)}, _image_block(project.path('preview.png'))]})
        messages.append({'role': 'user', 'content': results})
        save()
    else:
        raise EngineError(f'Stopped after {MAX_API_TURNS} turns without finishing.')
    return final
