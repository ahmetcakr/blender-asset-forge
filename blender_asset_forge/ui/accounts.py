"""Accounts: the AI agents the web app can use, and how each one signs in.

An account is one provider and one way in:

  login  the provider's own command-line agent, signed in with the user's account (Claude Code,
         Gemini CLI, Codex CLI). blender-asset-forge never sees a password or token: it only runs the
         CLI, which keeps its own sign-in.
  api    an API key, billed per use: the Claude API, or any OpenAI-compatible endpoint (Gemini,
         OpenAI, DeepSeek, OpenRouter, a local Ollama...).

They are saved in <config>/accounts.json, readable only by the user. Keys never go to the browser.
"""

import glob
import json
import os
import re
import select
import shutil
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid

from .store import _read_json, _write_json, config_dir

try:  # sign-in runs in a pseudo-terminal where there is one (Linux, macOS)
    import fcntl
    import pty
    import termios
    HAVE_PTY = True
except ImportError:
    HAVE_PTY = False

PROVIDERS = {
    'anthropic': {
        'name': 'Claude',
        'login': {'cli': 'claude', 'engine': 'claude-code', 'label': 'Claude Code'},
        'api': {'engine': 'anthropic', 'label': 'Claude API', 'env': 'ANTHROPIC_API_KEY',
                'keys_url': 'https://console.anthropic.com/settings/keys', 'model': 'claude-opus-5-5'},
    },
    'gemini': {
        'name': 'Gemini',
        # Google ended Gemini CLI for personal accounts (2026-06-18); Antigravity CLI replaces it.
        'login': {'cli': 'agy', 'engine': 'antigravity-cli', 'label': 'Antigravity CLI'},
        'api': {'engine': 'openai', 'label': 'Gemini API', 'env': 'GEMINI_API_KEY',
                'base_url': 'https://generativelanguage.googleapis.com/v1beta/openai/',
                'keys_url': 'https://aistudio.google.com/apikey'},
    },
    'openai': {
        'name': 'OpenAI',
        'login': {'cli': 'codex', 'engine': 'codex-cli', 'label': 'Codex CLI'},
        'api': {'engine': 'openai', 'label': 'OpenAI API', 'env': 'OPENAI_API_KEY',
                'base_url': 'https://api.openai.com/v1', 'keys_url': 'https://platform.openai.com/api-keys'},
    },
    'deepseek': {
        'name': 'DeepSeek',
        'api': {'engine': 'openai', 'label': 'DeepSeek API', 'env': 'DEEPSEEK_API_KEY',
                'base_url': 'https://api.deepseek.com', 'keys_url': 'https://platform.deepseek.com/api_keys'},
    },
    'custom': {
        'name': 'OpenAI-compatible',
        'api': {'engine': 'openai', 'label': 'OpenAI-compatible', 'env': '', 'base_url': '', 'keys_url': ''},
    },
}

# How to get each command-line agent, shown when it is missing.
INSTALL = {
    'claude': 'Install Claude Code (https://claude.com/claude-code), or give its path.',
    'agy': 'Install it with: curl -fsSL https://antigravity.google/cli/install.sh | bash (or give its path).',
    'codex': 'Install it with: npm install -g @openai/codex (or give its path).',
}

# How to add the optional anthropic package to the environment blender-asset-forge runs in.
INSTALL_ANTHROPIC = 'pip install anthropic (with pipx: pipx inject blender-asset-forge anthropic)'

FIELDS = ('provider', 'method', 'label', 'model', 'key', 'base_url', 'path', 'effort')
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
LEGACY = {'claude-code': 'claude-code', 'api': 'claude-api'}   # old project 'engine' values


class Account:
    def __init__(self, data):
        self.id = data['id']
        self.provider = data['provider']
        self.method = data['method']
        self.label = data.get('label') or ''
        self.model = data.get('model') or ''
        self.key = data.get('key') or ''
        self.base_url = data.get('base_url') or ''
        self.path = data.get('path') or ''
        self.effort = data.get('effort') or ''
        if self.provider == 'gemini' and os.path.basename(self.path).startswith('gemini'):
            self.path = ''   # saved for Gemini CLI, which Antigravity CLI replaced for sign-in

    @property
    def spec(self):
        return PROVIDERS[self.provider][self.method]

    @property
    def engine(self):
        return self.spec['engine']

    @property
    def cli(self):
        return self.spec.get('cli')

    @property
    def name(self):
        return self.label or self.spec['label']

    def api_key(self):
        """The saved key, or the provider's usual environment variable."""
        env = self.spec.get('env')
        return self.key or (os.environ.get(env, '') if env else '')

    def url(self):
        return (self.base_url or self.spec.get('base_url') or '').rstrip('/')

    def data(self):
        return {'id': self.id, **{f: getattr(self, f) for f in FIELDS}}

    def public(self):
        d = {f: getattr(self, f) for f in FIELDS if f != 'key'}
        d.update(id=self.id, name=self.name, engine=self.engine, provider_name=PROVIDERS[self.provider]['name'],
                 key_set=bool(self.key), key_hint=('…' + self.key[-4:]) if len(self.key) >= 8 else '',
                 env=self.spec.get('env', ''), env_set=bool(self.spec.get('env') and os.environ.get(self.spec['env'])),
                 keys_url=self.spec.get('keys_url', ''), default_url=self.spec.get('base_url', ''))
        return d


# ---------------------------------------------------------------- the saved list

class Accounts:
    def __init__(self):
        self.path = os.path.join(config_dir(), 'accounts.json')
        self.lock = threading.Lock()
        data = _read_json(self.path, None)
        if data is None:
            data = _from_old_settings()
        self.items = [Account(a) for a in data.get('accounts', []) if _valid(a)]
        self.default = data.get('default') or ''
        if not self.get(self.default):
            self.default = self.items[0].id if self.items else ''

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        _write_json(self.path, {'default': self.default, 'accounts': [a.data() for a in self.items]})
        try:
            os.chmod(self.path, 0o600)  # it holds API keys
        except OSError:
            pass

    def get(self, aid):
        return next((a for a in self.items if a.id == aid), None)

    def resolve(self, ref):
        """An account id, or a project's old 'engine' value."""
        return self.get(ref) or self.get(LEGACY.get(ref, '')) or None

    def public(self):
        return {'default': self.default, 'accounts': [a.public() for a in self.items], 'providers': _providers()}

    def add(self, data):
        provider, method = data.get('provider'), data.get('method')
        if provider not in PROVIDERS or method not in PROVIDERS[provider]:
            raise ValueError('Pick a provider and a way to connect.')
        with self.lock:
            a = Account({'id': _new_id(provider, method, self), 'provider': provider, 'method': method})
            _apply(a, data)
            if provider == 'custom' and not a.base_url:
                raise ValueError('Give the address of the OpenAI-compatible endpoint, e.g. http://localhost:11434/v1')
            self.items.append(a)
            if not self.default:
                self.default = a.id
            self.save()
        return a

    def update(self, aid, data):
        with self.lock:
            a = self.get(aid)
            if not a:
                raise ValueError('No such account.')
            _apply(a, data)
            self.save()
        return a

    def remove(self, aid):
        with self.lock:
            self.items = [a for a in self.items if a.id != aid]
            if self.default == aid:
                self.default = self.items[0].id if self.items else ''
            self.save()

    def set_default(self, aid):
        with self.lock:
            if not self.get(aid):
                raise ValueError('No such account.')
            self.default = aid
            self.save()


def _valid(a):
    return isinstance(a, dict) and a.get('id') and a.get('provider') in PROVIDERS \
        and a.get('method') in PROVIDERS[a['provider']]


def _apply(a, data):
    for f in ('label', 'model', 'base_url', 'path'):
        if isinstance(data.get(f), str):
            setattr(a, f, data[f].strip())
    if isinstance(data.get('effort'), str):
        e = data['effort'].strip()
        a.effort = e if e in EFFORTS else ''
    if isinstance(data.get('key'), str) and data['key'].strip():
        a.key = data['key'].strip()
    if data.get('clear_key'):
        a.key = ''


def _new_id(provider, method, accounts):
    base = f'{provider}-{method}'
    return base if not accounts.get(base) else f'{base}-{uuid.uuid4().hex[:6]}'


def _providers():
    out = []
    for pid, p in PROVIDERS.items():
        methods = {}
        for m in ('login', 'api'):
            if m in p:
                s = p[m]
                methods[m] = {'label': s['label'], 'env': s.get('env', ''), 'keys_url': s.get('keys_url', ''),
                              'base_url': s.get('base_url', ''), 'cli': s.get('cli', ''),
                              'install': INSTALL.get(s.get('cli', ''), '')}
        out.append({'id': pid, 'name': p['name'], 'methods': methods})
    return out


def _from_old_settings():
    """First start after the accounts update: turn settings.json's two engines into accounts."""
    old = _read_json(os.path.join(config_dir(), 'settings.json'), {})
    accounts = [
        {'id': 'claude-code', 'provider': 'anthropic', 'method': 'login', 'path': old.get('claude_path', ''),
         'model': old.get('cli_model', '')},
        {'id': 'claude-api', 'provider': 'anthropic', 'method': 'api', 'key': old.get('api_key', ''),
         'model': old.get('api_model') or 'claude-opus-5-5', 'effort': old.get('effort') or 'high'},
    ]
    return {'default': 'claude-api' if old.get('engine') == 'api' else 'claude-code', 'accounts': accounts}


# ---------------------------------------------------------------- finding the command-line agents

def _vscode_claude():
    """The Claude Code extension for VS Code (and Code - OSS, Cursor...) ships the CLI: newest first."""
    home = os.path.expanduser('~')
    exts = []
    for editor in ('.vscode', '.vscode-oss', '.vscode-insiders', '.cursor', '.windsurf'):
        exts += glob.glob(os.path.join(home, editor, 'extensions', 'anthropic.claude-code-*', 'resources',
                                       'native-binary', 'claude*'))

    def version(path):
        name = path.split('anthropic.claude-code-')[1].split(os.sep)[0]
        return [int(x) if x.isdigit() else 0 for x in name.split('-')[0].split('.')]

    return [p for p in sorted(exts, key=version, reverse=True) if os.path.isfile(p) and os.access(p, os.X_OK)]


def find_cli(name, explicit=''):
    """The CLI's path, or ''."""
    if explicit:
        return explicit if os.path.isfile(explicit) and os.access(explicit, os.X_OK) else ''
    hit = shutil.which(name)
    if hit:
        return hit
    home = os.path.expanduser('~')
    places = [os.path.join(home, d, name) for d in ('.local/bin', '.npm-global/bin', '.bun/bin', 'bin', '.volta/bin')]
    places += [os.path.join(home, '.claude', 'local', name), os.path.join('/usr/local/bin', name),
               os.path.join('/opt/homebrew/bin', name)]
    if os.name == 'nt':
        appdata = os.environ.get('APPDATA', '')
        places += [os.path.join(appdata, 'npm', name + '.cmd')]
    for p in places:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    if name == 'claude':
        found = _vscode_claude()
        if found:
            return found[0]
    return ''


def _run(cmd, timeout=15):
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
                           encoding='utf-8', errors='replace')
        return r.returncode, (r.stdout or '') + (r.stderr or '')
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def status(acct):
    """{'ready': bool, 'text': str, 'path': str}: is this account usable now? Runs the CLI's own
    status check for sign-in accounts; API accounts only check that a key is there (see test())."""
    if acct.method == 'api':
        if acct.engine == 'anthropic':
            try:
                import anthropic  # noqa: F401
            except ImportError:
                return {'ready': False, 'text': f'Needs the anthropic package: {INSTALL_ANTHROPIC}'}
            if acct.api_key():
                return {'ready': True, 'text': 'Key set. Billed per use on your API account.'}
            return {'ready': True, 'text': 'No key saved: uses ANTHROPIC_API_KEY or an `ant auth login` profile.'}
        if acct.provider == 'custom' and not acct.api_key():
            return {'ready': True, 'text': 'No key: fine for a local server such as Ollama.'}
        if acct.api_key():
            src = 'saved key' if acct.key else f'{acct.spec["env"]} from the environment'
            return {'ready': True, 'text': f'Ready ({src}). Billed per use.'}
        return {'ready': False, 'text': 'No API key yet.'}

    exe = find_cli(acct.cli, acct.path)
    if not exe:
        return {'ready': False, 'text': f'{acct.spec["label"]} not found. {INSTALL[acct.cli]}', 'path': ''}
    if acct.cli == 'claude':
        code, out = _run([exe, 'auth', 'status'])
        try:
            signed = bool(json.loads(out[out.index('{'):]).get('loggedIn'))
        except ValueError:
            signed = code == 0
    else:  # codex login status, agy login --status: exit 0 when signed in
        code, out = _run([exe, 'login', 'status'] if acct.cli == 'codex' else [exe, 'login', '--status'])
        signed = code == 0
    return {'ready': signed, 'path': exe, 'signed_in': signed,
            'text': 'Signed in.' if signed else 'Found, but not signed in.'}


# ---------------------------------------------------------------- sign-in (runs the CLI's own login)

class Logins:
    """Runs the CLI's own sign-in (`claude auth login`, `codex login`, `agy login --no-browser`)
    in a pseudo-terminal and keeps its output, so the page can show the sign-in link it prints and
    pass back a code when it asks for one. Without a pseudo-terminal (Windows) it runs with plain
    pipes."""

    def __init__(self):
        self.runs = {}

    def start(self, acct):
        if acct.method != 'login':
            raise ValueError('This account uses an API key; there is nothing to sign in to.')
        exe = find_cli(acct.cli, acct.path)
        if not exe:
            raise ValueError(f'{acct.spec["label"]} not found. {INSTALL[acct.cli]}')
        run = self.runs.get(acct.id)
        if run and run['proc'].poll() is None:
            return self.state(acct.id)
        env = dict(os.environ)
        if acct.cli == 'claude':
            cmd = [exe, 'auth', 'login']
        elif acct.cli == 'codex':
            cmd = [exe, 'login']
        else:   # the sign-in link and a code to paste back, instead of a browser it opens itself
            cmd = [exe, 'login', '--no-browser']
        run = {'lines': [], 'started': time.time(), 'cli': acct.cli, 'asks_code': False, 'fd': None,
               'text': ''}
        cwd = os.path.expanduser('~')
        if HAVE_PTY:
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 50, 400, 0, 0))  # wide: no wrapped links
            env.setdefault('TERM', 'xterm-256color')
            proc = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave, env=env, cwd=cwd,
                                    start_new_session=True, close_fds=True)
            os.close(slave)
            run['fd'] = master
            reader = self._read_pty
        else:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=env, cwd=cwd, text=True, encoding='utf-8', errors='replace')
            reader = self._read_pipe
        run['proc'] = proc
        self.runs[acct.id] = run
        threading.Thread(target=reader, args=(run,), daemon=True).start()
        return self.state(acct.id)

    def _add(self, run, chunk):
        run['text'] = (run['text'] + _plain(chunk))[-20000:]
        lines = [ln.strip() for ln in re.split(r'[\r\n]+', run['text'])]
        run['lines'] = [ln for ln in lines if ln and not set(ln) <= set('─│╭╮╰╯▀▄▌▐█▖▗▘▙▚▛▜▝▞▟ ')][-40:]
        low = run['text'][-400:].lower()
        run['asks_code'] = any(w in low for w in ('authorization code', 'paste code', 'paste the code', 'enter code', 'enter the code', 'code:'))

    def _read_pty(self, run):
        fd = run['fd']
        while True:
            try:
                r, _, _ = select.select([fd], [], [], 1.0)
            except (OSError, ValueError):
                break
            if run['proc'].poll() is not None and not r:
                break
            if r:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    break
                if not data:
                    break
                self._add(run, data.decode('utf-8', 'replace'))
        try:
            os.close(fd)
        except OSError:
            pass
        run['fd'] = None

    def _read_pipe(self, run):
        for line in run['proc'].stdout:
            self._add(run, line)

    def send_code(self, aid, code):
        run = self.runs.get(aid)
        code = (code or '').strip()
        if not run or run['proc'].poll() is not None:
            raise ValueError('The sign-in is not running any more; press Sign in again.')
        if not code or len(code) > 2000 or any(c in code for c in '\r\n'):
            raise ValueError('Paste the code shown after signing in.')
        if run['fd'] is not None:
            os.write(run['fd'], code.encode('utf-8') + b'\r')
        else:
            run['proc'].stdin.write(code + '\n')
            run['proc'].stdin.flush()
        run['asks_code'] = False
        return self.state(aid)

    def state(self, aid):
        run = self.runs.get(aid)
        if not run:
            return {'running': False, 'lines': []}
        code = run['proc'].poll()
        if code is None and time.time() - run['started'] > 600:
            run['proc'].terminate()
        lines = list(run['lines'])
        urls = [u for line in lines for u in re.findall(r'https?://[^\s"\'<>]+', line)]
        rejected = run['text'].lower().count('failed to authenticate')
        return {'running': code is None, 'code': code, 'lines': lines[-8:], 'asks_code': run['asks_code'] and code is None,
                'rejected': rejected,
                'url': next((u for u in reversed(urls) if 'localhost' not in u and '127.0.0.1' not in u),
                            urls[-1] if urls else '')}

    def stop(self, aid):
        run = self.runs.get(aid)
        if run and run['proc'].poll() is None:
            run['proc'].terminate()


def _plain(text):
    text = re.sub(r'\x1b\[[0-9;?<>=]*[ -/]*[@-~]', '', text)        # CSI
    text = re.sub(r'\x1b\][^\x07\x1b]*(\x07|\x1b\\)', '', text)      # OSC (titles, links)
    return re.sub(r'\x1b[()][0-9A-Za-z]|\x1b[=>78]', '', text)


# ---------------------------------------------------------------- API test: list the models

def test(acct, timeout=20):
    """Ask the endpoint for its models: proves the address and the key work. Returns model ids."""
    if acct.method != 'api':
        st = status(acct)
        if not st['ready']:
            raise ValueError(st['text'])
        return []
    if acct.engine == 'anthropic':
        try:
            import anthropic
        except ImportError:
            raise ValueError(f'Needs the anthropic package: {INSTALL_ANTHROPIC}')
        key = acct.api_key()
        try:
            client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
            return sorted(m.id for m in client.models.list(limit=100))
        except Exception as e:  # the SDK's own errors carry a readable message
            raise ValueError(f'Claude API: {e}')
    data = http_json('GET', acct.url() + '/models', acct.api_key(), timeout=timeout)
    items = data.get('data') if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError('The endpoint answered, but not with a model list.')
    ids = [str(m.get('id', '')).removeprefix('models/') for m in items if isinstance(m, dict)]
    return sorted(i for i in ids if i)


class HttpError(ValueError):
    def __init__(self, status, message):
        super().__init__(f'{status}: {message}')
        self.status = status
        self.message = message


def http_json(method, url, key='', body=None, timeout=600):
    """A JSON request with the standard library. Raises HttpError (with the provider's message) or
    ValueError (unreachable)."""
    if not url.startswith(('http://', 'https://')):
        raise ValueError(f'Not a web address: {url!r}')
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': 'blender-asset-forge'}
    if key:
        headers['Authorization'] = f'Bearer {key}'
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise HttpError(e.code, _error_text(e.read())) from None
    except (ConnectionError, OSError) as e:
        raise ValueError(f'Cannot reach {url}: {e}') from None
    except urllib.error.URLError as e:
        raise ValueError(f'Cannot reach {url}: {e.reason}') from None
    except TimeoutError:
        raise ValueError(f'No answer from {url} in {timeout} s.') from None
    try:
        return json.loads(raw or b'{}')
    except ValueError:
        raise ValueError(f'{url} did not answer with JSON.') from None


def _error_text(raw):
    text = raw.decode('utf-8', 'replace')
    try:
        d = json.loads(text)
    except ValueError:
        return text.strip()[:500] or 'no details'
    if isinstance(d, list) and d:
        d = d[0]
    err = d.get('error', d) if isinstance(d, dict) else d
    if isinstance(err, dict):
        return str(err.get('message') or err)[:500]
    return str(err)[:500]
