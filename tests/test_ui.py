"""Tests for the web app backend: the API engine's tool loop (with a fake client, real Blender)
and the HTTP server (security checks, opening files, settings).

    python -m unittest discover -s tests -v
"""

import base64
import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from blender_asset_forge.cli import find_blender  # noqa: E402

try:
    find_blender()
    HAVE_BLENDER = True
except SystemExit:
    HAVE_BLENDER = False

CONE = os.path.join(ROOT, 'examples', 'traffic_cone.py')


# ---------------------------------------------------------------- a fake Claude API client

class Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def to_dict(self):
        return dict(self.__dict__)


class FakeStream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


class FakeClient:
    """Answers with a scripted list of messages and records every request."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []
        self.beta = self
        self.messages = self

    def stream(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs, default=lambda o: o.to_dict())))
        return FakeStream(self.script.pop(0))


def message(stop, *blocks):
    return Block(stop_reason=stop, content=list(blocks))


class FakeJob:
    cancelled = False
    proc = None
    built = False


@unittest.skipUnless(HAVE_BLENDER, 'Blender not found')
class ApiEngineTest(unittest.TestCase):
    def setUp(self):
        os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp(prefix='forge_cfg_')
        from blender_asset_forge.ui.accounts import Accounts
        from blender_asset_forge.ui.store import Store
        self.store = Store(tempfile.mkdtemp(prefix='forge_ws_'))
        self.settings = Accounts().get('claude-api')

    def test_tool_loop_builds_and_sends_the_preview_back(self):
        from blender_asset_forge.ui import engines
        project = self.store.create('cone', 'image')
        with open(project.path('reference.png'), 'wb') as fh:
            fh.write(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='))
        with open(CONE, encoding='utf-8') as fh:
            code = fh.read()
        client = FakeClient([
            message('tool_use', Block(type='tool_use', id='a1', name='save_analysis',
                                      input={'markdown': '# Traffic cone\n## 1. Overall form'})),
            message('tool_use', Block(type='text', text='A traffic cone, about 0.7 m.'),
                    Block(type='tool_use', id='t1', name='build_recipe', input={'code': code})),
            message('end_turn', Block(type='text', text='Made a 0.70 m cone.')),
        ])
        progress = []
        answer = engines.run_api(project, 'Make it.', self.settings, progress.append, FakeJob(), client=client)
        self.assertEqual(answer, 'Made a 0.70 m cone.')
        self.assertTrue(os.path.isfile(project.path('model.glb')))
        self.assertTrue(os.path.isfile(project.path('preview.png')))
        self.assertIn('Building the model', progress)
        # First request: the reference image goes with the user's text; the build tool is offered.
        first = client.requests[0]
        self.assertEqual(first['model'], 'claude-opus-5-5')
        self.assertEqual(first['fallbacks'], 'default')
        self.assertEqual([t['name'] for t in first['tools']], ['save_analysis', 'build_recipe'])
        self.assertEqual(first['messages'][0]['content'][0]['type'], 'image')
        # The analysis is stored and shown in the app.
        self.assertEqual(project.read_analysis(), '# Traffic cone\n## 1. Overall form')
        self.assertIn('Wrote the analysis', progress)
        # Third request: the tool result carries the report and the preview image.
        result = client.requests[2]['messages'][-1]['content'][0]
        self.assertEqual(result['tool_use_id'], 't1')
        kinds = [c['type'] for c in result['content']]
        self.assertEqual(kinds, ['text', 'image'])
        self.assertIn('check tris: ok', result['content'][0]['text'])
        # History is kept for the next chat turn.
        with open(project.path('api_messages.json'), encoding='utf-8') as fh:
            self.assertEqual(len(json.load(fh)), 6)

    def test_analyze_measures_the_reference(self):
        from blender_asset_forge.ui import engines
        project = self.store.create('bar', 'image')
        # 8 x 16 px: a light bar on a transparent background
        import struct
        import zlib
        raw = b''.join(bytes([0]) + b''.join(bytes((200, 200, 200, 255)) if 1 <= x < 7 and 1 <= y < 15
                                             else bytes((0, 0, 0, 0)) for x in range(8)) for y in range(16))
        chunk = lambda k, d: struct.pack('>I', len(d)) + k + d + struct.pack('>I', zlib.crc32(k + d))  # noqa: E731
        with open(project.path('reference.png'), 'wb') as fh:
            fh.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 8, 16, 8, 6, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
        text = engines.analyze(project)
        self.assertIn('object box [1, 1, 7, 15]', text)
        self.assertTrue(os.path.isfile(project.path('analysis.png')))
        self.assertTrue(os.path.isfile(project.path('analysis.json')))
        self.assertTrue(project.detail()['has_bands'])

    def test_a_leaning_reference_is_turned_upright_for_the_agent(self):
        import math
        import struct
        import zlib
        from blender_asset_forge.ui import engines, prompt
        project = self.store.create('pole', 'image')

        def write(lean):   # a pole 8 x 100 px with a wide top, leaning `lean` degrees
            c, s = math.cos(math.radians(lean)), math.sin(math.radians(lean))
            rows = []
            for y in range(140):
                row = b''
                for x in range(140):
                    dx, dy = x - 70, 70 - y
                    u, v = c * dx - s * dy, s * dx + c * dy
                    on = (abs(u) < 4 and abs(v) < 50) or (abs(u) < 12 and 35 <= v < 50)
                    row += bytes((200, 200, 200, 255)) if on else bytes((0, 0, 0, 0))
                rows.append(bytes([0]) + row)
            chunk = lambda k, d: struct.pack('>I', len(d)) + k + d + struct.pack('>I', zlib.crc32(k + d))  # noqa: E731
            with open(project.path('reference.png'), 'wb') as fh:
                fh.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 140, 140, 8, 6, 0, 0, 0))
                         + chunk(b'IDAT', zlib.compress(b''.join(rows))) + chunk(b'IEND', b''))

        write(25)
        text = engines.analyze(project)
        self.assertIn('straightened', text)
        self.assertIn('reference_upright.png', text)
        self.assertEqual(project.picture(), 'reference_upright.png')
        self.assertIn('reference_upright.png', prompt.system_prompt('cli', project.picture()))
        # an upright picture later: the old straightened copy goes, the agent gets the reference
        write(0)
        text = engines.analyze(project)
        self.assertNotIn('straightened', text)
        self.assertEqual(project.picture(), 'reference.png')

    def test_bad_recipe_returns_an_error_result(self):
        from blender_asset_forge.ui import engines
        project = self.store.create('bad', 'image')
        client = FakeClient([
            message('tool_use', Block(type='tool_use', id='t1', name='build_recipe',
                                      input={'code': 'import forge as f\ndef build(ctx):\n    return 1/0\n'})),
            message('end_turn', Block(type='text', text='Sorry.')),
        ])
        engines.run_api(project, 'Make it.', self.settings, lambda s: None, FakeJob(), client=client)
        result = client.requests[1]['messages'][-1]['content'][0]
        self.assertTrue(result['is_error'])
        self.assertIn('ZeroDivisionError', result['content'])

    def test_forge_wrapper_runs_from_the_project_folder(self):
        # The Claude Code engine builds with ./forge; it must work without our PYTHONPATH.
        import subprocess
        from blender_asset_forge.ui import engines
        project = self.store.create('w', 'image')
        engines._forge_wrapper(project)
        env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
        cmd = [project.path('forge.cmd')] if os.name == 'nt' else ['./forge']
        p = subprocess.run(cmd + ['doctor'], cwd=project.dir, capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('glTF exporter: ok', p.stdout)

    def test_refusal_stops(self):
        from blender_asset_forge.ui import engines
        project = self.store.create('x', 'image')
        client = FakeClient([message('refusal')])
        with self.assertRaises(engines.EngineError):
            engines.run_api(project, 'Make it.', self.settings, lambda s: None, FakeJob(), client=client)


# ---------------------------------------------------------------- the HTTP server

def fake_cli(body):
    import stat
    import textwrap
    d = tempfile.mkdtemp(prefix='forge_cli_')
    path = os.path.join(d, 'agent')
    with open(path + ('.py' if os.name == 'nt' else ''), 'w', encoding='utf-8') as fh:
        fh.write(f'#!{sys.executable}\n' + textwrap.dedent(body))
    if os.name == 'nt':   # like an npm-installed CLI on Windows (codex.cmd): a .cmd that runs the script
        with open(path + '.cmd', 'w', encoding='utf-8') as fh:
            fh.write(f'@"{sys.executable}" "{path}.py" %*\r\n')
        return path + '.cmd'
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@unittest.skipUnless(HAVE_BLENDER, 'Blender not found')
class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp(prefix='forge_cfg_')
        from blender_asset_forge.ui.server import App, make_handler
        cls.port = free_port()
        cls.app = App(tempfile.mkdtemp(prefix='forge_ws_'))
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', cls.port), make_handler(cls.app, cls.port))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def request(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        h = {'Host': f'127.0.0.1:{self.port}'}
        if body is not None:
            h.update({'Content-Type': 'application/json', 'X-Forge': '1'})
        h.update(headers or {})
        c.request(method, path, body=None if body is None else json.dumps(body), headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def json(self, method, path, body=None, headers=None):
        status, data = self.request(method, path, body, headers)
        return status, json.loads(data)

    def wait_idle(self, pid, seconds=60):
        end = time.time() + seconds
        while time.time() < end:
            _, d = self.json('GET', f'/api/projects/{pid}')
            if d['status'] != 'running':
                return d
            time.sleep(0.3)
        self.fail('job did not finish')

    def test_page_and_state(self):
        status, page = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(b'blender-asset-forge', page)
        status, state = self.json('GET', '/api/state')
        self.assertEqual(status, 200)
        self.assertTrue({'claude-code', 'claude-api'} <= {a['id'] for a in state['accounts']['accounts']})

    def test_security_checks(self):
        # Changes need the X-Forge header (other web pages cannot send it without CORS).
        status, _ = self.request('POST', '/api/accounts', None, {'Content-Type': 'application/json',
                                                                 'Content-Length': '2'})
        self.assertEqual(status, 403)
        # Only localhost Host headers (DNS rebinding).
        status, _ = self.request('GET', '/api/state', headers={'Host': 'evil.example:80'})
        self.assertEqual(status, 403)
        # No files outside the static folder or the served list.
        status, _ = self.request('GET', '/static/../../cli.py')
        self.assertEqual(status, 404)
        status, _ = self.request('GET', '/api/projects/..%2F..%2Fetc/file/meta.json')
        self.assertEqual(status, 404)

    def test_open_recipe_builds_and_serves_the_model(self):
        with open(CONE, 'rb') as fh:
            data = base64.b64encode(fh.read()).decode()
        status, p = self.json('POST', '/api/projects/open', {'name': 'traffic_cone.py', 'data': data})
        self.assertEqual(status, 200, p)
        d = self.wait_idle(p['id'])
        self.assertEqual(d['status'], 'idle', d['chat'])
        self.assertTrue(all(c['ok'] for c in d['meta']['checks']))
        status, glb = self.request('GET', f'/api/projects/{p["id"]}/file/model.glb')
        self.assertEqual(status, 200)
        self.assertEqual(glb[:4], b'glTF')
        # Editing the recipe rebuilds; a broken recipe ends in an error the user can read.
        status, _ = self.json('POST', f'/api/projects/{p["id"]}/recipe', {'code': 'def build(ctx):\n    return 1/0\n'})
        self.assertEqual(status, 200)
        d = self.wait_idle(p['id'])
        self.assertEqual(d['status'], 'error')
        self.assertIn('ZeroDivisionError', d['chat'][-1]['text'])

    def test_another_agent_goes_on_where_the_last_stopped(self):
        # Two fake agents that leave the recipe alone, keep their prompt, and answer.
        codex = fake_cli("""
            import json, sys
            open('codex_argv.json', 'w').write(json.dumps(sys.argv[1:]))
            open('codex_stdin.txt', 'w', encoding='utf-8').write(sys.stdin.read())
            print(json.dumps({'type': 'thread.started', 'thread_id': 'th-1'}))
            print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'Made it taller.'}}))
        """)
        agy = fake_cli("""
            import json, sys
            open('agy_argv.json', 'w').write(json.dumps(sys.argv[1:]))
            print(json.dumps({'event': 'result', 'result': {'conversation_id': 'c-1', 'status': 'SUCCESS',
                                                            'response': 'Made it red.'}}))
        """)
        a = self.app.accounts.add({'provider': 'openai', 'method': 'login', 'path': codex})
        b = self.app.accounts.add({'provider': 'gemini', 'method': 'login', 'path': agy})
        with open(CONE, 'rb') as fh:
            data = base64.b64encode(fh.read()).decode()
        _, p = self.json('POST', '/api/projects/open', {'name': 'traffic_cone.py', 'data': data})
        pid = p['id']
        self.wait_idle(pid)
        project = self.app.store.get(pid)

        def say(text):
            status, d = self.json('POST', f'/api/projects/{pid}/message', {'text': text})
            self.assertEqual(status, 200, d)
            d = self.wait_idle(pid)
            self.assertEqual(d['status'], 'idle', d['chat'][-3:])
            return d

        def argv_of(name):
            with open(project.path(name), encoding='utf-8') as fh:
                return json.load(fh)

        def prompt_of(name):
            argv = argv_of(name)
            return argv[argv.index('-p') + 1] if '-p' in argv else argv[-1]

        self.json('POST', f'/api/projects/{pid}/account', {'account': a.id})
        say('Make it taller.')
        self.assertEqual(project.meta['codex_thread'], 'th-1')
        # Switch: told in the chat; the next agent gets the conversation, not the old session.
        status, d = self.json('POST', f'/api/projects/{pid}/account', {'account': b.id})
        self.assertEqual((status, d['meta']['account']), (200, b.id))
        self.assertIn('takes over from your next message', d['chat'][-1]['text'])
        say('Now make it red.')
        text = prompt_of('agy_argv.json')
        parts = ('taking over this model from another agent (Codex CLI)', 'User: Make it taller.',
                 'Agent: Made it taller.', 'recipe.py', 'The user now says:\n\nNow make it red.')
        if os.name == 'nt':
            # Antigravity gets the prompt as an argument. The real agy is agy.exe, which gets every
            # line; the fake here is a .cmd, and cmd.exe keeps only the first.
            parts = parts[:1]
        for part in parts:
            self.assertIn(part, text)
        self.assertNotIn('codex_thread', project.meta)
        self.assertEqual(project.meta['agy_conversation'], 'c-1')
        # The same agent again: no hand-over, it resumes its own conversation.
        say('Shorter.')
        self.assertEqual(prompt_of('agy_argv.json'), 'Shorter.')
        argv = argv_of('agy_argv.json')
        self.assertEqual(argv[argv.index('--conversation') + 1], 'c-1')
        # Back to the first: it starts a new thread and hears what the other agent did.
        self.json('POST', f'/api/projects/{pid}/account', {'account': a.id})
        say('Thanks.')
        argv = argv_of('codex_argv.json')
        self.assertNotIn('resume', argv)
        self.assertEqual(argv[-1], '-')   # the prompt came on stdin, whole
        with open(project.path('codex_stdin.txt'), encoding='utf-8') as fh:
            text = fh.read()
        self.assertIn('Agent: Made it red.', text)
        self.assertTrue(text.endswith('The user now says:\n\nThanks.'), text[-80:])

    def test_a_failed_final_build_goes_back_to_the_agent(self):
        # An agent that breaks the triangle budget and says it is fine; asked again, it fixes it.
        agent = fake_cli("""
            import json, re, sys
            if 'exec' not in sys.argv:   # a sign-in or version check, not a turn
                sys.exit(0)
            text = sys.stdin.read()
            with open('prompts.txt', 'a', encoding='utf-8') as fh:
                fh.write(text + '\\n=====\\n')
            recipe = open('recipe.py', encoding='utf-8').read()
            fixing = 'fails these checks' in text
            recipe = re.sub(r"'tris': \\d+", "'tris': 5000" if fixing else "'tris': 10", recipe)
            open('recipe.py', 'w', encoding='utf-8').write(recipe)
            said = 'Raised the budget back.' if fixing else 'All checks pass.'
            print(json.dumps({'type': 'thread.started', 'thread_id': 'th-9'}))
            print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': said}}))
        """)
        a = self.app.accounts.add({'provider': 'openai', 'method': 'login', 'path': agent})
        with open(CONE, 'rb') as fh:
            data = base64.b64encode(fh.read()).decode()
        _, p = self.json('POST', '/api/projects/open', {'name': 'traffic_cone.py', 'data': data})
        pid = p['id']
        self.wait_idle(pid)
        project = self.app.store.get(pid)
        self.json('POST', f'/api/projects/{pid}/account', {'account': a.id})
        status, d = self.json('POST', f'/api/projects/{pid}/message', {'text': 'Make it.'})
        self.assertEqual(status, 200, d)
        d = self.wait_idle(pid)
        self.assertEqual(d['status'], 'idle', d['chat'][-3:])
        with open(project.path('prompts.txt'), encoding='utf-8') as fh:
            prompts = fh.read().split('\n=====\n')
        self.assertIn('fails these checks', prompts[1])
        self.assertIn('- tris:', prompts[1])
        self.assertTrue(all(c['ok'] for c in project.meta['checks']), project.meta['checks'])
        texts = [e['text'] for e in d['chat']]
        self.assertTrue(any('asking the agent to fix it' in t for t in texts), texts)
        self.assertEqual(texts[-1], 'Raised the budget back.')

    def test_open_model_file(self):
        glb = os.path.join(tempfile.mkdtemp(), 'cone.glb')
        from blender_asset_forge import cli
        cli.run({'cmd': 'build', 'recipe': CONE, 'out': glb, 'seed': None, 'params': {}})
        with open(glb, 'rb') as fh:
            data = base64.b64encode(fh.read()).decode()
        status, p = self.json('POST', '/api/projects/open', {'name': 'cone.glb', 'data': data})
        self.assertEqual(status, 200, p)
        d = self.wait_idle(p['id'])
        self.assertEqual(d['status'], 'idle', d['chat'])
        self.assertAlmostEqual(d['meta']['stats']['size']['z'], 0.7, delta=0.01)
        self.assertTrue(d['has_preview'])
        # Opened model files are view-only: chat is refused.
        status, err = self.json('POST', f'/api/projects/{p["id"]}/message', {'text': 'make it red'})
        self.assertEqual(status, 400)

    def test_accounts_never_return_the_key(self):
        status, d = self.json('POST', '/api/accounts', {'provider': 'deepseek', 'method': 'api',
                                                        'key': 'sk-test-123456789', 'model': 'deepseek-flash'})
        self.assertEqual(status, 200, d)
        self.assertNotIn('sk-test-123456789', json.dumps(d))
        acc = next(a for a in d['accounts'] if a['id'] == d['id'])
        self.assertTrue(acc['key_set'])
        self.assertEqual(acc['key_hint'], '…6789')
        self.assertTrue(acc['status']['ready'])
        _, state = self.json('GET', '/api/state')
        self.assertNotIn('sk-test-123456789', json.dumps(state))
        # Saved for the user only, and editable without sending the key again.
        path = self.app.accounts.path
        if os.name != 'nt':   # Windows keeps it private through the user profile's own permissions
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        status, d = self.json('POST', f'/api/accounts/{acc["id"]}/update', {'model': 'deepseek-v4-pro'})
        self.assertEqual(status, 200, d)
        self.assertEqual(self.app.accounts.get(acc['id']).key, 'sk-test-123456789')
        status, d = self.json('POST', f'/api/accounts/{acc["id"]}/remove', {})
        self.assertNotIn(acc['id'], [a['id'] for a in d['accounts']])

    def test_custom_account_needs_an_address(self):
        status, d = self.json('POST', '/api/accounts', {'provider': 'custom', 'method': 'api'})
        self.assertEqual(status, 400)
        status, d = self.json('POST', '/api/accounts', {'provider': 'deepseek', 'method': 'login'})
        self.assertEqual(status, 400)

    def test_rejects_bad_uploads(self):
        status, err = self.json('POST', '/api/projects', {'image': {'name': 'x.gif', 'data': 'AAAA'}})
        self.assertEqual(status, 400)
        status, err = self.json('POST', '/api/projects/open', {'name': 'x.exe', 'data': 'AAAA'})
        self.assertEqual(status, 400)


if __name__ == '__main__':
    unittest.main()
