"""Tests for the accounts and the non-Claude engines: the saved accounts (and the move from the
old settings), the OpenAI-compatible tool loop (a scripted endpoint, real Blender builds), and how
the Antigravity CLI and Codex CLI runners read their JSON events (fake CLIs that print them).

    python -m unittest discover -s tests -v
"""

import base64
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from blender_asset_forge.cli import find_blender  # noqa: E402

try:
    find_blender()
    HAVE_BLENDER = True
except SystemExit:
    HAVE_BLENDER = False

CONE = os.path.join(ROOT, 'examples', 'traffic_cone.py')
PIXEL = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')


class FakeJob:
    cancelled = False
    proc = None
    built = False


def fresh_config():
    os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp(prefix='forge_cfg_')
    return os.path.join(os.environ['XDG_CONFIG_HOME'], 'blender-asset-forge')


def new_project(store, reference=True):
    project = store.create('cone', 'image')
    if reference:
        with open(project.path('reference.png'), 'wb') as fh:
            fh.write(PIXEL)
    return project


class AccountsTest(unittest.TestCase):
    def test_settings_folder_from_before_the_rename_moves(self):
        cfg = fresh_config()
        old = os.path.join(os.path.dirname(cfg), 'blender-forge')
        os.makedirs(old)
        with open(os.path.join(old, 'accounts.json'), 'w') as fh:
            json.dump({'accounts': [], 'default': None}, fh)
        from blender_asset_forge.ui.store import config_dir
        self.assertEqual(config_dir(), cfg)
        self.assertTrue(os.path.exists(os.path.join(cfg, 'accounts.json')))
        self.assertFalse(os.path.exists(old))

    def test_old_settings_become_accounts(self):
        cfg = fresh_config()
        os.makedirs(cfg)
        with open(os.path.join(cfg, 'settings.json'), 'w') as fh:
            json.dump({'engine': 'api', 'api_key': 'sk-ant-old-12345678', 'api_model': 'claude-x',
                       'effort': 'medium', 'cli_model': 'opus'}, fh)
        from blender_asset_forge.ui.accounts import Accounts
        acc = Accounts()
        self.assertEqual(acc.default, 'claude-api')
        api = acc.get('claude-api')
        self.assertEqual((api.key, api.model, api.effort, api.engine), ('sk-ant-old-12345678', 'claude-x', 'medium', 'anthropic'))
        self.assertEqual(acc.get('claude-code').model, 'opus')
        # Old projects name their engine; it maps to these accounts.
        self.assertIs(acc.resolve('api'), api)
        self.assertIs(acc.resolve('claude-code'), acc.get('claude-code'))

    def test_add_edit_and_keys(self):
        fresh_config()
        from blender_asset_forge.ui.accounts import Accounts
        acc = Accounts()
        g = acc.add({'provider': 'gemini', 'method': 'api', 'key': ' AIza-secret-key ', 'model': 'gemini-x'})
        self.assertEqual(g.key, 'AIza-secret-key')
        self.assertEqual(g.url(), 'https://generativelanguage.googleapis.com/v1beta/openai')
        self.assertNotIn('AIza-secret-key', json.dumps(acc.public()))
        acc.update(g.id, {'key': '', 'model': 'gemini-y'})       # an empty key keeps the saved one
        self.assertEqual((g.key, g.model), ('AIza-secret-key', 'gemini-y'))
        again = Accounts()                                         # it was saved
        self.assertEqual(again.get(g.id).model, 'gemini-y')
        two = acc.add({'provider': 'gemini', 'method': 'api'})
        self.assertNotEqual(two.id, g.id)
        with self.assertRaises(ValueError):
            acc.add({'provider': 'deepseek', 'method': 'login'})  # DeepSeek has no sign-in agent
        os.environ['DEEPSEEK_API_KEY'] = 'from-env'
        try:
            d = acc.add({'provider': 'deepseek', 'method': 'api'})
            self.assertEqual(d.api_key(), 'from-env')
        finally:
            del os.environ['DEEPSEEK_API_KEY']


# ---------------------------------------------------------------- OpenAI-compatible loop

def call(cid, name, args):
    return {'id': cid, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}


def answer(content='', calls=None, finish=None):
    msg = {'role': 'assistant', 'content': content}
    if calls:
        msg['tool_calls'] = calls
    return {'choices': [{'message': msg, 'finish_reason': finish or ('tool_calls' if calls else 'stop')}]}


class ScriptedEndpoint:
    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def __call__(self, url, key, body):
        self.requests.append((url, key, json.loads(json.dumps(body))))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


@unittest.skipUnless(HAVE_BLENDER, 'Blender not found')
class OpenAILoopTest(unittest.TestCase):
    def setUp(self):
        fresh_config()
        from blender_asset_forge.ui.accounts import Accounts
        from blender_asset_forge.ui.store import Store
        self.store = Store(tempfile.mkdtemp(prefix='forge_ws_'))
        self.acct = Accounts().add({'provider': 'deepseek', 'method': 'api', 'key': 'sk-ds-1234', 'model': 'deepseek-flash'})
        with open(CONE, encoding='utf-8') as fh:
            self.code = fh.read()

    def test_tool_loop_builds_and_shows_the_preview(self):
        from blender_asset_forge.ui import engines
        project = new_project(self.store)
        ep = ScriptedEndpoint([
            answer('Looking at it.', [call('c1', 'save_analysis', {'markdown': '# Cone'})]),
            answer('', [call('c2', 'build_recipe', {'code': self.code})]),
            answer('Made a 0.70 m cone.'),
        ])
        progress = []
        out = engines.run_openai(project, 'Make it.', self.acct, progress.append, FakeJob(), post=ep)
        self.assertEqual(out, 'Made a 0.70 m cone.')
        self.assertTrue(os.path.isfile(project.path('model.glb')))
        self.assertEqual(project.read_analysis(), '# Cone')
        self.assertIn('Building the model', progress)
        url, key, first = ep.requests[0]
        self.assertEqual(url, 'https://api.deepseek.com/chat/completions')
        self.assertEqual(key, 'sk-ds-1234')
        self.assertEqual(first['model'], 'deepseek-flash')
        self.assertEqual([t['function']['name'] for t in first['tools']], ['save_analysis', 'build_recipe'])
        self.assertEqual(first['messages'][0]['role'], 'system')
        self.assertEqual(first['messages'][1]['content'][0]['type'], 'image_url')
        # After the build: the tool answer carries the report, then a user message the preview.
        third = ep.requests[2][2]['messages']
        tool = next(m for m in third if m['role'] == 'tool' and m['tool_call_id'] == 'c2')
        self.assertIn('check tris: ok', tool['content'])
        self.assertEqual(third[-1]['role'], 'user')
        self.assertEqual(third[-1]['content'][1]['type'], 'image_url')
        # The next chat turn goes on from the saved history.
        ep2 = ScriptedEndpoint([answer('Done, now red.')])
        engines.run_openai(project, 'Make it red.', self.acct, progress.append, FakeJob(), post=ep2)
        msgs = ep2.requests[0][2]['messages']
        self.assertEqual(msgs[-1], {'role': 'user', 'content': 'Make it red.'})
        self.assertGreater(len(msgs), 6)

    def test_a_model_without_vision_works_from_text(self):
        from blender_asset_forge.ui import accounts, engines
        project = new_project(self.store)
        ep = ScriptedEndpoint([
            accounts.HttpError(400, 'This model does not support image input'),
            answer('', [call('c1', 'build_recipe', {'code': self.code})]),
            answer('Made it without seeing the picture.'),
        ])
        progress = []
        out = engines.run_openai(project, 'Make it.', self.acct, progress.append, FakeJob(), post=ep)
        self.assertEqual(out, 'Made it without seeing the picture.')
        self.assertTrue(project.meta.get('no_pictures'))
        self.assertIn('This model cannot read pictures; working from the measurements', progress)
        for _, _, body in ep.requests[1:]:
            self.assertNotIn('image_url', json.dumps(body))
        self.assertIn('cannot see pictures', ep.requests[1][2]['messages'][0]['content'])

    def test_errors_are_readable(self):
        from blender_asset_forge.ui import accounts, engines
        project = new_project(self.store)
        ep = ScriptedEndpoint([accounts.HttpError(401, 'Authentication Fails, Your api key is invalid')])
        with self.assertRaises(engines.EngineError) as cm:
            engines.run_openai(project, 'Make it.', self.acct, lambda s: None, FakeJob(), post=ep)
        self.assertIn('401', str(cm.exception))
        self.assertIn('invalid', str(cm.exception))
        # Bad tool arguments get an error answer, not a crash.
        ep = ScriptedEndpoint([
            {'choices': [{'message': {'role': 'assistant', 'content': None, 'tool_calls': [
                {'id': 'x', 'type': 'function', 'function': {'name': 'build_recipe', 'arguments': '{not json'}}]},
                'finish_reason': 'tool_calls'}]},
            answer('Sorry.'),
        ])
        engines.run_openai(new_project(self.store), 'Make it.', self.acct, lambda s: None, FakeJob(), post=ep)
        tool = ep.requests[1][2]['messages'][-1]
        self.assertEqual(tool['role'], 'tool')
        self.assertIn('INVALID_JSON', tool['content'])

    def test_needs_a_model(self):
        from blender_asset_forge.ui import engines
        self.acct.model = ''
        with self.assertRaises(engines.EngineError):
            engines.run_openai(new_project(self.store), 'x', self.acct, lambda s: None, FakeJob(), post=ScriptedEndpoint([]))


# ---------------------------------------------------------------- the CLI runners, with fake CLIs

FAKE_AGY = r'''
import json, sys
with open('argv.json', 'w') as fh: fh.write(json.dumps(sys.argv[1:]))
def say(kind, **body): print(json.dumps({'event': kind, kind: body}), flush=True)
def step(i, kind, state='DONE', **more): say('step_update', conversation_id='conv-42', step_index=i, state=state, step_type=kind, **more)
print(json.dumps({'event': 'init', 'conversation_id': 'conv-42', 'cwd': '.', 'permission_mode': 'request-review'}), flush=True)
step(0, 'user_input')
step(1, 'agent_response', state='ACTIVE', text_delta='Reading the ')
step(1, 'agent_response', text_delta='picture.')
step(2, 'tool', state='ACTIVE', tool_name='write_file', tool_info={'file_path': 'recipe.py'})
with open('recipe.py', 'w') as fh: fh.write('x = 1\n')
step(2, 'tool', tool_name='write_file', tool_info={'file_path': 'recipe.py'})
step(3, 'tool', state='ACTIVE', tool_name='run_command', tool_info={'command': './forge build recipe.py -o model.glb'})
step(4, 'agent_response', text_delta='Made a cone.')
step(5, 'checkpoint')
say('result', conversation_id='conv-42', status='SUCCESS', response='Reading the picture.\n\nMade a cone.', num_turns=1)
'''

FAKE_CODEX = r'''
import json, sys
with open('argv.json', 'w') as fh: fh.write(json.dumps(sys.argv[1:]))
with open('stdin.txt', 'w', encoding='utf-8') as fh: fh.write(sys.stdin.read())
def say(**e): print(json.dumps(e), flush=True)
say(type='thread.started', thread_id='th-7')
say(type='turn.started')
say(type='item.completed', item={'id': 'i0', 'type': 'agent_message', 'text': 'Measuring first.'})
say(type='item.started', item={'id': 'i1', 'type': 'command_execution', 'command': './forge build recipe.py -o model.glb', 'status': 'in_progress'})
say(type='item.completed', item={'id': 'i1', 'type': 'command_execution', 'command': './forge build recipe.py', 'status': 'completed'})
say(type='item.completed', item={'id': 'i2', 'type': 'file_change', 'changes': [{'path': 'recipe.py', 'kind': 'add'}]})
say(type='item.completed', item={'id': 'i3', 'type': 'agent_message', 'text': 'Made a cone.'})
say(type='turn.completed', usage={'input_tokens': 1, 'output_tokens': 1})
'''

FAKE_CLAUDE = r'''
import json, sys
with open('argv.json', 'w') as fh: fh.write(json.dumps(sys.argv[1:]))
with open('stdin.txt', 'w', encoding='utf-8') as fh: fh.write(sys.stdin.read())
def say(**e): print(json.dumps(e), flush=True)
say(type='system', subtype='init', session_id='s-9')
say(type='assistant', message={'content': [{'type': 'text', 'text': 'Measuring.'},
    {'type': 'tool_use', 'name': 'Bash', 'input': {'command': './forge build recipe.py -o model.glb'}}]})
say(type='result', subtype='success', is_error=False, result='Made a cone.', session_id='s-9')
'''

# A first message as the app sends it: several lines, which cmd.exe would cut at the first one.
MULTILINE = 'Make a 3D model of the object in the reference image.\n\nThe picture is 64 x 64 px.\n\nUser note: "tall", 50% red'

FAKE_FAIL = r'''
import sys
print('Error: Not logged in. Run `codex login` or set CODEX_API_KEY.', file=sys.stderr)
sys.exit(1)
'''


def read_text(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def read_json(path):
    return json.loads(read_text(path))


def fake_cli(body):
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


class CliRunnerTest(unittest.TestCase):
    def setUp(self):
        fresh_config()
        from blender_asset_forge.ui.accounts import Accounts
        from blender_asset_forge.ui.store import Store
        self.store = Store(tempfile.mkdtemp(prefix='forge_ws_'))
        self.accounts = Accounts()

    def test_antigravity_cli(self):
        from blender_asset_forge.ui import engines
        acct = self.accounts.add({'provider': 'gemini', 'method': 'login', 'path': fake_cli(FAKE_AGY), 'model': 'gemini-x'})
        self.assertEqual(acct.engine, 'antigravity-cli')
        project = new_project(self.store)
        progress = []
        out = engines.run(project, 'Make it.', acct, progress.append, FakeJob())
        self.assertEqual(out, 'Made a cone.')
        self.assertEqual(project.meta['agy_conversation'], 'conv-42')
        self.assertEqual(progress, ['Reading the picture.', 'Writing recipe.py', 'Building the model'])
        argv = read_json(project.path('argv.json'))
        self.assertEqual(argv[:2], ['-p', 'Make it.'])
        for flag in ('--output-format', 'stream-json', '--mode', 'accept-edits', '--model', 'gemini-x'):
            self.assertIn(flag, argv)
        # Instructions are in the folder; of the commands only ./forge may run.
        self.assertIn('blender-asset-forge', read_text(project.path('AGENTS.md')))
        perms = json.loads(argv[argv.index('--settings') + 1])['permissions']
        self.assertEqual([r for r in perms['allow'] if r.startswith('command')], ['command(./forge)'])
        # The next turn goes on with the same conversation.
        engines.run(project, 'Again.', acct, progress.append, FakeJob())
        argv = read_json(project.path('argv.json'))
        self.assertEqual(argv[argv.index('--conversation') + 1], 'conv-42')

    def test_old_gemini_cli_path_is_dropped(self):
        from blender_asset_forge.ui.accounts import Account
        a = Account({'id': 'g', 'provider': 'gemini', 'method': 'login', 'path': '/usr/bin/gemini'})   # saved before
        self.assertEqual((a.cli, a.path), ('agy', ''))

    def test_codex_cli(self):
        from blender_asset_forge.ui import engines
        acct = self.accounts.add({'provider': 'openai', 'method': 'login', 'path': fake_cli(FAKE_CODEX)})
        project = new_project(self.store)
        progress = []
        out = engines.run(project, MULTILINE, acct, progress.append, FakeJob())
        self.assertEqual(out, 'Made a cone.')
        self.assertEqual(project.meta['codex_thread'], 'th-7')
        self.assertEqual(progress, ['Building the model', 'Writing recipe.py', 'Measuring first.'])
        argv = read_json(project.path('argv.json'))
        self.assertEqual(argv[:3], ['exec', '--sandbox', 'workspace-write'])
        self.assertIn('--json', argv)
        self.assertIn('--image=' + project.path('reference.png'), argv)
        self.assertEqual(argv[-1], '-')   # the prompt comes on stdin, all its lines
        self.assertEqual(read_text(project.path('stdin.txt')), MULTILINE)
        self.assertIn('blender-asset-forge', read_text(project.path('AGENTS.md')))
        engines.run(project, 'Again.', acct, progress.append, FakeJob())
        argv = read_json(project.path('argv.json'))
        self.assertEqual(argv[3:5], ['resume', 'th-7'])
        self.assertEqual((argv[-1], read_text(project.path('stdin.txt'))), ('-', 'Again.'))
        self.assertFalse(any(a.startswith('--image') for a in argv))

    def test_claude_code(self):
        from blender_asset_forge.ui import engines
        acct = self.accounts.add({'provider': 'anthropic', 'method': 'login', 'path': fake_cli(FAKE_CLAUDE)})
        project = new_project(self.store)
        progress = []
        out = engines.run(project, MULTILINE, acct, progress.append, FakeJob())
        self.assertEqual(out, 'Made a cone.')
        self.assertEqual(project.meta['session'], 's-9')
        self.assertEqual(progress, ['Measuring.', 'Building the model'])
        argv = read_json(project.path('argv.json'))
        self.assertNotIn(MULTILINE, argv)
        self.assertEqual(read_text(project.path('stdin.txt')), MULTILINE)
        system = argv[argv.index('--append-system-prompt-file') + 1]
        self.assertIn('blender-asset-forge', read_text(system))
        self.assertEqual(argv[argv.index('--allowedTools') + 1:], ['Read', 'Write', 'Edit', 'Bash(./forge:*)'])
        engines.run(project, 'Again.', acct, progress.append, FakeJob())
        argv = read_json(project.path('argv.json'))
        self.assertEqual(argv[argv.index('--resume') + 1], 's-9')

    def test_cli_failure_says_what_to_do(self):
        from blender_asset_forge.ui import engines
        acct = self.accounts.add({'provider': 'openai', 'method': 'login', 'path': fake_cli(FAKE_FAIL)})
        with self.assertRaises(engines.EngineError) as cm:
            engines.run(new_project(self.store), 'Make it.', acct, lambda s: None, FakeJob())
        self.assertIn('Not logged in', str(cm.exception))
        self.assertIn('Sign in from Accounts', str(cm.exception))

    def test_missing_cli(self):
        from blender_asset_forge.ui import accounts, engines
        acct = self.accounts.add({'provider': 'gemini', 'method': 'login', 'path': '/nonexistent/agy'})
        st = accounts.status(acct)
        self.assertFalse(st['ready'])
        self.assertIn('antigravity.google/cli/install.sh', st['text'])
        with self.assertRaises(engines.EngineError):
            engines.run(new_project(self.store), 'x', acct, lambda s: None, FakeJob())


FAKE_AGY_LOGIN = r'''
import os, sys
marker = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'signed-in')
if sys.argv[1:] == ['login', '--status']:
    sys.exit(0 if os.path.exists(marker) else 1)
assert sys.argv[1:] == ['login', '--no-browser'], sys.argv
print('Open this link in a browser to sign in:', flush=True)
print('https://accounts.google.com/o/oauth2/v2/auth?client_id=x&state=1', flush=True)
for attempt in range(3):
    code = input('Paste the authorization code: ')
    if code == 'good-code':
        open(marker, 'w').close()
        print('Signed in.', flush=True)
        sys.exit(0)
    print('Failed to authenticate: invalid_grant', flush=True)
    print('https://accounts.google.com/o/oauth2/v2/auth?client_id=x&state=2', flush=True)
sys.exit(1)
'''


@unittest.skipUnless(sys.platform.startswith(('linux', 'darwin')), 'needs a pseudo-terminal')
class GoogleSignInTest(unittest.TestCase):
    def setUp(self):
        fresh_config()

    def wait(self, logins, aid, test, seconds=15):
        import time
        end = time.time() + seconds
        while time.time() < end:
            st = logins.state(aid)
            if test(st):
                return st
            time.sleep(0.1)
        self.fail(f'timed out: {logins.state(aid)}')

    def test_sign_in_from_the_page(self):
        from blender_asset_forge.ui import accounts
        acc = accounts.Accounts()
        a = acc.add({'provider': 'gemini', 'method': 'login', 'path': fake_cli(FAKE_AGY_LOGIN)})
        self.assertFalse(accounts.status(a)['signed_in'])
        logins = accounts.Logins()
        logins.start(a)
        st = self.wait(logins, a.id, lambda s: s['asks_code'])
        self.assertEqual(st['url'], 'https://accounts.google.com/o/oauth2/v2/auth?client_id=x&state=1')
        # A wrong code: told so, with the new link.
        logins.send_code(a.id, 'bad-code')
        st = self.wait(logins, a.id, lambda s: s['rejected'] and s['asks_code'])
        self.assertTrue(st['url'].endswith('state=2'))
        with self.assertRaises(ValueError):
            logins.send_code(a.id, 'two\nlines')
        # The right code: signed in.
        logins.send_code(a.id, 'good-code')
        st = self.wait(logins, a.id, lambda s: not s['running'])
        self.assertEqual(st['code'], 0)
        self.assertTrue(accounts.status(a)['signed_in'])


if __name__ == '__main__':
    unittest.main()
