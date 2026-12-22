"""The engines that turn a reference image (and chat messages) into a recipe. Which one runs
depends on the account (see accounts.py):

claude-code: the Claude Code CLI, headless in the project folder, with the user's own sign-in.
antigravity-cli: Google's Antigravity CLI (agy), the same way, with a Google sign-in.
codex-cli:   the Codex CLI, the same way (ChatGPT sign-in, or an OpenAI key it keeps itself).
             The command-line agents may only read and write files in the project folder and
             run ./forge there.
anthropic:   the Claude API with the `anthropic` SDK (optional extra: pip install
             'blender-asset-forge[api]'), with tools that save the analysis and build the recipe.
openai:      any OpenAI-compatible chat API (Gemini, OpenAI, DeepSeek, OpenRouter, Ollama...),
             with the same two tools, over the standard library. Models that cannot read
             pictures get the measurements and build reports as text.
"""

import base64
import json
import re
import os
import subprocess
import sys
import threading

from .. import cli
from . import accounts, prompt
from .store import IMAGE_TYPES, UPRIGHT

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


def failed_checks(res):
    return [c for c in res.get('checks', []) if not c.get('ok')]


def fix_message(failed):
    """What the agent hears when the app's own final build of recipe.py fails checks."""
    lines = [f'- {c["rule"]}: {c.get("detail") or c.get("value")} (limit: {c.get("limit")})' for c in failed]
    return ('The app built recipe.py once more after you finished, and that build fails these checks:\n'
            + '\n'.join(lines)
            + '\n\nFix recipe.py so every check passes, build it again and look at the result. Then say in '
              'one or two lines what you changed. Do not lower a limit to pass a check.')


def analyze(project, blender=None):
    """Measure the reference picture: writes analysis.json and analysis.png, returns the text
    for the agent, or None when the picture cannot be measured (a busy background)."""
    ref = project.reference()
    if not ref:
        return None
    try:
        if os.path.isfile(project.path(UPRIGHT)):
            os.remove(project.path(UPRIGHT))   # from an earlier picture: analyze writes it again if needed
        res = cli.run({'cmd': 'analyze', 'input': project.path(ref), 'image': project.path('analysis.png'),
                       'upright': project.path(UPRIGHT), 'seed': None, 'params': {}}, blender)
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
    return accounts.find_cli('claude', explicit) or None


def _forge_wrapper(project):
    """./forge in the project folder runs this blender-asset-forge with this Python: a shell script (also
    for Git Bash on Windows) and, on Windows, forge.cmd for cmd and PowerShell."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(cli.__file__)))  # folder holding blender_asset_forge/
    sep = os.pathsep
    path = project.path('forge')
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('#!/bin/sh\n'
                 f'PYTHONPATH="{root}${{PYTHONPATH:+{sep}$PYTHONPATH}}" exec "{sys.executable}" -m blender_asset_forge "$@"\n')
    os.chmod(path, 0o755)
    if os.name == 'nt':
        with open(project.path('forge.cmd'), 'w', encoding='utf-8', newline='\r\n') as fh:
            fh.write('@echo off\n'
                     f'set "PYTHONPATH={root};%PYTHONPATH%"\n'
                     f'"{sys.executable}" -m blender_asset_forge %*\n')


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


def run_claude_code(project, text, acct, on_progress, job):
    exe = find_claude(acct.path)
    if not exe:
        raise EngineError('Claude Code CLI not found. ' + accounts.INSTALL['claude'] + ' (Accounts)')
    _forge_wrapper(project)
    _write_instructions(project, SYSTEM_FILE)
    session = project.meta.get('session')
    # The prompt goes in on stdin and the instructions in a file: on Windows an npm-installed CLI is
    # a .cmd, and cmd.exe cuts an argument at its first line break.
    cmd = [exe, '-p', '--output-format', 'stream-json', '--verbose', '--permission-mode', 'acceptEdits',
           '--append-system-prompt-file', project.path(SYSTEM_FILE)]
    if acct.model:
        cmd += ['--model', acct.model]
    if session:
        cmd += ['--resume', session]
    cmd += ['--allowedTools', 'Read', 'Write', 'Edit', 'Bash(./forge:*)']
    final, failed = None, None
    for ev in _stream(cmd, project, job, stdin_text=text):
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
    if job.cancelled:
        raise Cancelled()
    if failed or job.returncode != 0:
        raise EngineError(failed or _cli_error('Claude Code', job))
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
    'description': ('Write the complete recipe file (Python source for blender-asset-forge) and build it. '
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


def run_api(project, text, acct, on_progress, job, blender=None, client=None):
    """`client` is for tests; normally an anthropic.Anthropic() is made from the account."""
    try:
        import anthropic
    except ImportError:
        anthropic = None
    if client is None:
        if anthropic is None:
            raise EngineError(f'The API engine needs the anthropic package: {accounts.INSTALL_ANTHROPIC}')
        key = acct.api_key()
        # No key in the account: the SDK finds ANTHROPIC_API_KEY or an `ant auth login` profile.
        client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    api_errors = (anthropic.APIStatusError, anthropic.APIConnectionError) if anthropic else ()

    history_path = project.path('api_messages.json')
    try:
        with open(history_path, encoding='utf-8') as fh:
            messages = json.load(fh)
    except (OSError, ValueError):
        messages = []
    content = []
    if not messages and project.picture():
        content.append(_image_block(project.path(project.picture())))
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
                model=acct.model or 'claude-opus-5-5',
                max_tokens=64000,
                betas=['server-side-fallback-2026-07-01'],
                fallbacks='default',
                output_config={'effort': acct.effort or 'high'},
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
                              f'Update it: {accounts.INSTALL_ANTHROPIC.replace("install", "install -U", 1)}') from e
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


# ---------------------------------------------------------------- the agent tools, shared by API loops

def _use_tool(project, name, inp, on_progress, job, blender):
    """Run save_analysis or build_recipe. Returns (ok, text for the model, picture path or None)."""
    inp = inp if isinstance(inp, dict) else {}
    if name == 'save_analysis':
        md = inp.get('markdown')
        if not isinstance(md, str) or not md.strip():
            return False, json.dumps({'INVALID_INPUT': 'save_analysis needs {"markdown": "<text>"}'}), None
        project.write_analysis(md)
        on_progress('Wrote the analysis')
        return True, 'Saved analysis.md.', None
    code = inp.get('code')
    if name != 'build_recipe' or not isinstance(code, str) or not code.strip():
        return False, json.dumps({'INVALID_INPUT': 'build_recipe needs {"code": "<recipe>"}'}), None
    project.write_recipe(code)
    on_progress('Building the model')
    try:
        res = build(project, blender, draft=True)
    except cli.ForgeError as e:
        on_progress(f'Build failed: {e}')
        return False, f'{e}\n\n{e.details[-4000:]}', None
    job.built = True
    on_progress('Looking at the preview')
    return True, report(res), project.path('preview.png')


# ---------------------------------------------------------------- OpenAI-compatible APIs

def _openai_tool(tool):
    return {'type': 'function', 'function': {'name': tool['name'], 'description': tool['description'],
                                             'parameters': tool['input_schema']}}


def _data_url(path):
    media = IMAGE_TYPES.get(os.path.splitext(path)[1].lower(), 'image/png')
    with open(path, 'rb') as fh:
        return f'data:{media};base64,' + base64.standard_b64encode(fh.read()).decode('ascii')


def _picture(path):
    return {'type': 'image_url', 'image_url': {'url': _data_url(path)}}


NO_PICTURE = '[a picture was here; this model cannot read pictures]'


def _without_pictures(messages):
    """Replace every picture in the history by a short note (for models without vision)."""
    out = []
    for m in messages:
        c = m.get('content')
        if isinstance(c, list):
            parts = [p if p.get('type') != 'image_url' else {'type': 'text', 'text': NO_PICTURE} for p in c]
            m = dict(m, content='\n\n'.join(p.get('text', '') for p in parts))
        out.append(m)
    return out


def _picture_refused(err):
    t = err.message.lower()
    return err.status in (400, 404, 415, 422) and any(w in t for w in (
        'image', 'vision', 'multimodal', 'image_url', 'unknown variant', 'content type'))


def _text_of(content):
    if isinstance(content, list):
        return '\n'.join(p.get('text', '') for p in content if isinstance(p, dict)).strip()
    return (content or '').strip()


def run_openai(project, text, acct, on_progress, job, blender=None, post=None):
    """Tool loop over an OpenAI-compatible /chat/completions. `post(url, key, body)` is for tests."""
    if not acct.model:
        raise EngineError(f'Pick a model for "{acct.name}" in Accounts (Test lists the models).')
    url = acct.url() + '/chat/completions'
    key = acct.api_key()
    if not key and acct.provider != 'custom':
        raise EngineError(f'No API key for "{acct.name}". Add one in Accounts.')
    post = post or (lambda u, k, b: accounts.http_json('POST', u, k, b))
    vision = not project.meta.get('no_pictures')

    history_path = project.path('chat_messages.json')
    try:
        with open(history_path, encoding='utf-8') as fh:
            messages = json.load(fh)
    except (OSError, ValueError):
        messages = []
    if not messages:
        messages.append({'role': 'system', 'content': prompt.system_prompt('api', vision=vision)})
        content = []
        if project.picture():
            content.append(_picture(project.path(project.picture())))
            if os.path.isfile(project.path('analysis.png')):
                content.append({'type': 'text', 'text': 'The same picture with the measured bands numbered:'})
                content.append(_picture(project.path('analysis.png')))
        content.append({'type': 'text', 'text': text})
        messages.append({'role': 'user', 'content': content if vision else _text_of(content)})
    else:
        messages.append({'role': 'user', 'content': text})

    def save():
        with open(history_path, 'w', encoding='utf-8') as fh:
            json.dump(messages, fh)

    tools = [_openai_tool(ANALYSIS_TOOL), _openai_tool(BUILD_TOOL)]
    final = ''
    for _ in range(MAX_API_TURNS):
        if job.cancelled:
            raise Cancelled()
        try:
            resp = post(url, key, {'model': acct.model, 'messages': messages, 'tools': tools, 'tool_choice': 'auto'})
        except accounts.HttpError as e:
            if vision and _picture_refused(e):
                # This model cannot read pictures: go on with the measurements and reports as text.
                vision = False
                project.update(no_pictures=True)
                messages = _without_pictures(messages)
                messages[0] = {'role': 'system', 'content': prompt.system_prompt('api', vision=False)}
                on_progress('This model cannot read pictures; working from the measurements')
                continue
            raise EngineError(f'{acct.name} error {e.status}: {e.message}') from None
        except ValueError as e:
            raise EngineError(str(e)) from None
        if job.cancelled:
            raise Cancelled()
        try:
            choice = resp['choices'][0]
            msg = choice['message']
        except (KeyError, IndexError, TypeError):
            raise EngineError(f'{acct.name} sent an answer without a message: {str(resp)[:300]}') from None
        finish = choice.get('finish_reason')
        reply = {k: v for k, v in msg.items() if v is not None}
        reply['role'] = 'assistant'
        calls = reply.get('tool_calls') or []
        for n, c in enumerate(calls):      # some endpoints leave out the call ids
            c.setdefault('id', f'call_{len(messages)}_{n}')
            c.setdefault('type', 'function')
        if not calls:
            reply.pop('tool_calls', None)
        reply.setdefault('content', '')
        messages.append(reply)
        save()
        said = _text_of(reply.get('content'))
        if finish == 'content_filter':
            raise EngineError('The model declined this request.')
        if not calls:
            if finish == 'length':
                raise EngineError('The reply was cut off (length). Try a simpler request.')
            final = said
            break
        if said:
            on_progress(said)
        pictures = []
        for c in calls:
            fn = c.get('function') or {}
            try:
                inp = json.loads(fn.get('arguments') or '{}')
            except ValueError:
                inp = None
            if not isinstance(inp, dict):
                messages.append({'role': 'tool', 'tool_call_id': c['id'], 'content': json.dumps(
                    {'INVALID_JSON': 'The arguments were not a JSON object; send the call again.'})})
                continue
            ok, out, pic = _use_tool(project, fn.get('name'), inp, on_progress, job, blender)
            messages.append({'role': 'tool', 'tool_call_id': c['id'], 'content': out if ok else 'ERROR: ' + out})
            if pic:
                pictures.append(pic)
        if pictures and vision:
            # Tool results carry text only: the preview goes in a user message right after them.
            messages.append({'role': 'user', 'content': [
                {'type': 'text', 'text': 'The preview sheet from that build:'}] + [_picture(p) for p in pictures]})
        save()
    else:
        raise EngineError(f'Stopped after {MAX_API_TURNS} turns without finishing.')
    return final


# ---------------------------------------------------------------- Antigravity CLI and Codex CLI

# Antigravity CLI: workspace edits are approved by --mode accept-edits; of the commands only
# ./forge may run, and nothing outside the project (web, browser, MCP) at all.
AGY_PERMISSIONS = {'allow': ['command(./forge)'], 'deny': ['read_url(*)', 'execute_url(*)', 'mcp(*)']}


SYSTEM_FILE = '.forge-instructions.md'   # Claude Code's added system prompt


def _write_instructions(project, filename):
    with open(project.path(filename), 'w', encoding='utf-8') as fh:
        fh.write(prompt.system_prompt('cli', project.picture()))


def _stream(cmd, project, job, env=None, stdin_text=None):
    """Run a CLI that prints JSON lines; yields the parsed events. stdin_text is written to its stdin."""
    proc = subprocess.Popen(cmd, cwd=project.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL if stdin_text is None else subprocess.PIPE,
                            text=True, encoding='utf-8', errors='replace', env=env)
    job.proc = proc
    err = []
    reader = threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True)
    reader.start()
    if stdin_text is not None:
        def feed():
            try:
                proc.stdin.write(stdin_text)
                proc.stdin.close()
            except OSError:   # it exited before reading
                pass
        threading.Thread(target=feed, daemon=True).start()
    try:
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict):
                yield ev
    finally:
        proc.wait()
        reader.join(5)
        proc.stdout.close()
        proc.stderr.close()
    job.proc = None
    job.stderr = ''.join(err)[-2000:]
    job.returncode = proc.returncode


def run_antigravity_cli(project, text, acct, on_progress, job):
    exe = accounts.find_cli('agy', acct.path)
    if not exe:
        raise EngineError('Antigravity CLI not found. ' + accounts.INSTALL['agy'])
    _forge_wrapper(project)
    _write_instructions(project, 'AGENTS.md')     # agy reads AGENTS.md from the folder it starts in
    cmd = [exe, '-p', text, '--output-format', 'stream-json', '--mode', 'accept-edits',
           '--settings', json.dumps({'permissions': AGY_PERMISSIONS})]
    if acct.model:
        cmd += ['--model', acct.model]
    if project.meta.get('agy_conversation'):
        cmd += ['--conversation', project.meta['agy_conversation']]
    steps, said, final, failed = {}, set(), None, None   # step index -> its text; indexes already shown

    def unsaid():
        return '\n\n'.join(t.strip() for i, t in sorted(steps.items(), key=lambda kv: kv[0] or 0)
                           if i not in said and t.strip())

    for ev in _stream(cmd, project, job):
        kind = ev.get('event') or ev.get('type')
        body = ev.get(kind) if isinstance(ev.get(kind), dict) else ev
        conv = body.get('conversation_id') or ev.get('conversation_id')
        if conv and conv != project.meta.get('agy_conversation'):
            project.update(agy_conversation=conv)
        if kind == 'step_update':
            idx = body.get('step_index')
            stype = body.get('step_type')
            if stype == 'agent_response':
                steps[idx] = steps.get(idx, '') + (body.get('text_delta') or '')
            elif stype == 'tool' and ('tool', idx) not in said:
                said.add(('tool', idx))
                if unsaid():
                    on_progress(unsaid())
                said.update(steps)
                on_progress(_describe_agy(body.get('tool_name') or '', body.get('tool_info')))
        elif kind == 'result':
            final = body.get('response')
            if body.get('status') not in (None, 'SUCCESS'):
                failed = body.get('error') or f'Antigravity CLI stopped ({body.get("status")})'
    if job.cancelled:
        raise Cancelled()
    if failed or job.returncode != 0:
        raise EngineError(failed or _cli_error('Antigravity CLI', job))
    return (unsaid() or final or '').strip()   # what was not shown as progress yet


def _describe_agy(name, info):
    """One progress line for a tool step; tool_info is a dict or a short text, depending on the tool."""
    info = info if isinstance(info, dict) else {'text': str(info or '')}
    path = info.get('file_path') or info.get('path') or info.get('absolute_path') or info.get('target') or ''
    if not path:   # field names differ per tool: take any value that looks like a file in the project
        path = next((v for v in info.values() if isinstance(v, str) and re.search(r'\.(py|png|md|json|glb)$', v)), '')
    command = info.get('command') or info.get('command_line') or ''
    low = name.lower()
    if 'command' in low or 'shell' in low or command:
        return _describe_tool('Bash', {'command': command or info.get('text', '')})
    if path and ('write' in low or 'edit' in low or 'replace' in low or 'create' in low):
        return _describe_tool('Write', {'file_path': path})
    if path and ('read' in low or 'view' in low):
        return _describe_tool('Read', {'file_path': path})
    return (name + (': ' + info['text'] if info.get('text') else '')).strip() or 'Working'


def run_codex_cli(project, text, acct, on_progress, job):
    exe = accounts.find_cli('codex', acct.path)
    if not exe:
        raise EngineError('Codex CLI not found. ' + accounts.INSTALL['codex'])
    _forge_wrapper(project)
    _write_instructions(project, 'AGENTS.md')
    # The sandbox lets it write only inside the project folder.
    cmd = [exe, 'exec', '--sandbox', 'workspace-write']
    thread = project.meta.get('codex_thread')
    if thread:
        cmd += ['resume', thread]
    cmd += ['--json', '--skip-git-repo-check']
    if acct.model:
        cmd += ['--model', acct.model]
    if not thread and project.picture():
        cmd.append('--image=' + project.path(project.picture()))
    cmd.append('-')   # the prompt comes on stdin (see run_claude_code)
    said, failed = '', None
    for ev in _stream(cmd, project, job, stdin_text=text):
        kind = ev.get('type')
        item = ev.get('item') or {}
        if kind == 'thread.started' and ev.get('thread_id'):
            project.update(codex_thread=ev['thread_id'])
        elif kind == 'item.started' and item.get('type') == 'command_execution':
            on_progress(_describe_tool('Bash', {'command': item.get('command', '')}))
        elif kind == 'item.completed' and item.get('type') == 'agent_message':
            if said.strip():
                on_progress(said.strip())
            said = item.get('text') or ''
        elif kind == 'item.completed' and item.get('type') == 'file_change':
            for ch in item.get('changes') or []:
                on_progress(_describe_tool('Write', {'file_path': ch.get('path', '')}))
        elif kind == 'turn.failed':
            failed = (ev.get('error') or {}).get('message') or 'Codex stopped with an error'
        elif kind == 'error':
            failed = ev.get('message') or 'Codex reported an error'
    if job.cancelled:
        raise Cancelled()
    if failed or job.returncode != 0:
        raise EngineError(failed or _cli_error('Codex CLI', job))
    return said.strip()


def _cli_error(name, job):
    err = (getattr(job, 'stderr', '') or '').strip()
    hint = ''
    low = err.lower()
    if 'login' in low or 'auth' in low or 'sign in' in low or 'api key' in low:
        hint = ' Sign in from Accounts.'
    return f'{name} exited with code {job.returncode}.{hint}' + (f'\n\n{err}' if err else '')


# ---------------------------------------------------------------- handing a model to another agent

# What each engine keeps to go on with its own conversation; all of it is dropped on a hand-over.
SESSION_KEYS = ('session', 'codex_thread', 'agy_conversation', 'gemini_session', 'no_pictures')
SESSION_FILES = ('api_messages.json', 'chat_messages.json')
HANDOFF_CHARS = 12000


def forget_sessions(project):
    """Drop every engine's own conversation, so the next agent starts clean from the hand-over."""
    with project.lock:
        for k in SESSION_KEYS:
            project.meta.pop(k, None)
        project.save()
    for name in SESSION_FILES:
        try:
            os.remove(project.path(name))
        except FileNotFoundError:
            pass


def handoff(project, before, text):
    """The new agent's first message: the task, the conversation so far and the user's message.
    before: the name of the agent that worked on it until now."""
    lines = []
    for e in project.chat[:-1]:            # the last entry is the message being answered now
        if e.get('kind') == 'progress':
            continue
        who = {'user': 'User', 'agent': 'Agent', 'system': 'Error'}.get(e.get('role'), e.get('role'))
        t = (e.get('text') or '').strip()
        if t:
            lines.append(f'{who}: {t[:2000] + " [...]" if len(t) > 2000 else t}')
    talk = '\n\n'.join(lines)
    if len(talk) > HANDOFF_CHARS:
        talk = '[earlier messages left out]\n\n' + talk[-HANDOFF_CHARS:]
    files = [f for f in ('recipe.py', 'analysis.md', 'analysis.json', 'analysis.png', UPRIGHT, 'preview.png')
             if os.path.isfile(project.path(f))]
    if project.meta.get('kind') == 'image':
        task = prompt.first_message(project.meta.get('description', '')).replace(
            'Make a 3D model', 'The task: make a 3D model', 1)
    else:
        task = 'The task: improve the recipe in recipe.py as the user asks.'
    parts = [f'You are taking over this model from another agent ({before}); go on from where it stopped.',
             task]
    if files:
        parts.append('Its work is in the folder and is current: ' + ', '.join(files)
                     + '. Read recipe.py and analysis.md (and look at preview.png) before changing anything.')
    if talk:
        parts.append('The conversation so far:\n\n' + talk)
    parts.append('The user now says:\n\n' + text)
    return '\n\n'.join(parts)


# ---------------------------------------------------------------- choosing the engine

def run(project, text, acct, on_progress, job, blender=None):
    engine = acct.engine
    if engine == 'claude-code':
        return run_claude_code(project, text, acct, on_progress, job)
    if engine == 'antigravity-cli':
        return run_antigravity_cli(project, text, acct, on_progress, job)
    if engine == 'codex-cli':
        return run_codex_cli(project, text, acct, on_progress, job)
    if engine == 'anthropic':
        return run_api(project, text, acct, on_progress, job, blender)
    if engine == 'openai':
        return run_openai(project, text, acct, on_progress, job, blender)
    raise EngineError(f'Unknown engine {engine!r}')
