"""Workspace on disk: one folder per project, plus the app settings.

    <workspace>/projects/<id>/
        meta.json        name, kind, status, stats, checks, engine session
        chat.json        what the user and the agent said, plus progress lines
        reference.<ext>  the uploaded image (image projects)
        source.<ext>     an opened model file (model projects)
        recipe.py        the recipe (image and recipe projects)
        model.glb        what the viewer shows
        preview.png      the four-view sheet
"""

import json
import os
import re
import threading
import time

IMAGE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp'}
MODEL_TYPES = ('.glb', '.gltf', '.fbx', '.obj')


def _write_json(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _read_json(path, default):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def slug(text):
    s = re.sub(r'[^a-z0-9]+', '_', (text or '').lower()).strip('_')
    return s[:40] or 'model'


class Project:
    def __init__(self, path):
        self.dir = path
        self.id = os.path.basename(path)
        self.lock = threading.RLock()
        self.meta = _read_json(self.path('meta.json'), {})
        self.chat = _read_json(self.path('chat.json'), [])

    def path(self, name):
        return os.path.join(self.dir, name)

    def save(self):
        with self.lock:
            _write_json(self.path('meta.json'), self.meta)
            _write_json(self.path('chat.json'), self.chat)

    def update(self, **fields):
        with self.lock:
            self.meta.update(fields)
            self.meta['updated'] = time.time()
            self.save()

    def say(self, role, text, kind='message'):
        """Add a chat entry. role: user | agent | system; kind: message | progress | error."""
        with self.lock:
            self.chat.append({'role': role, 'kind': kind, 'text': text, 'time': time.time()})
            self.save()

    def reference(self):
        """File name of the reference image, or None."""
        for ext in IMAGE_TYPES:
            if os.path.isfile(self.path('reference' + ext)):
                return 'reference' + ext
        return None

    def source(self):
        for ext in MODEL_TYPES:
            if os.path.isfile(self.path('source' + ext)):
                return 'source' + ext
        return None

    def read_recipe(self):
        try:
            with open(self.path('recipe.py'), encoding='utf-8') as fh:
                return fh.read()
        except OSError:
            return None

    def write_recipe(self, code):
        with open(self.path('recipe.py'), 'w', encoding='utf-8') as fh:
            fh.write(code)

    def read_analysis(self):
        try:
            with open(self.path('analysis.md'), encoding='utf-8') as fh:
                return fh.read()
        except OSError:
            return None

    def write_analysis(self, text):
        with open(self.path('analysis.md'), 'w', encoding='utf-8') as fh:
            fh.write(text)

    def summary(self):
        m = self.meta
        return {'id': self.id, 'name': m.get('name'), 'kind': m.get('kind'), 'status': m.get('status'),
                'created': m.get('created'), 'updated': m.get('updated'),
                'has_preview': os.path.isfile(self.path('preview.png')),
                'reference': self.reference(), 'size': (m.get('stats') or {}).get('size'),
                'tris': (m.get('stats') or {}).get('tris')}

    def detail(self):
        d = self.summary()
        d.update(meta=self.meta, chat=self.chat, recipe=self.read_recipe(), analysis=self.read_analysis(),
                 has_bands=os.path.isfile(self.path('analysis.png')),
                 has_model=os.path.isfile(self.path('model.glb')), source=self.source())
        return d


class Store:
    def __init__(self, root):
        self.root = root
        self.projects_dir = os.path.join(root, 'projects')
        os.makedirs(self.projects_dir, exist_ok=True)
        self._cache = {}
        self._lock = threading.Lock()

    def get(self, pid):
        if not re.fullmatch(r'[A-Za-z0-9_-]+', pid or ''):
            return None
        path = os.path.join(self.projects_dir, pid)
        if not os.path.isfile(os.path.join(path, 'meta.json')):
            return None
        with self._lock:
            if pid not in self._cache:
                self._cache[pid] = Project(path)
            return self._cache[pid]

    def list(self):
        out = []
        for name in os.listdir(self.projects_dir):
            p = self.get(name)
            if p:
                out.append(p.summary())
        out.sort(key=lambda s: s.get('created') or 0, reverse=True)
        return out

    def create(self, name, kind, **meta):
        base = time.strftime('%Y%m%d-%H%M%S') + '-' + slug(name)
        pid, n = base, 2
        while os.path.exists(os.path.join(self.projects_dir, pid)):
            pid, n = f'{base}-{n}', n + 1
        os.makedirs(os.path.join(self.projects_dir, pid))
        now = time.time()
        _write_json(os.path.join(self.projects_dir, pid, 'meta.json'),
                    dict(meta, name=name, kind=kind, status='idle', created=now, updated=now))
        _write_json(os.path.join(self.projects_dir, pid, 'chat.json'), [])
        return self.get(pid)


# ---------------------------------------------------------------- settings

def config_dir():
    base = os.environ.get('XDG_CONFIG_HOME') or os.path.join(os.path.expanduser('~'), '.config')
    if os.name == 'nt':
        base = os.environ.get('APPDATA') or base
    return os.path.join(base, 'blender-forge')


DEFAULT_SETTINGS = {
    'engine': 'claude-code',      # 'claude-code' or 'api'
    'claude_path': '',            # empty: find it
    'cli_model': '',              # empty: Claude Code's default
    'api_key': '',                # empty: ANTHROPIC_API_KEY or an `ant auth login` profile
    'api_model': 'claude-opus-5-5',
    'effort': 'high',
}


class Settings:
    def __init__(self):
        self.path = os.path.join(config_dir(), 'settings.json')
        self.data = dict(DEFAULT_SETTINGS, **_read_json(self.path, {}))

    def get(self, key):
        return self.data.get(key, DEFAULT_SETTINGS.get(key))

    def update(self, changes):
        for key, value in changes.items():
            if key in DEFAULT_SETTINGS and isinstance(value, str):
                self.data[key] = value.strip()
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        _write_json(self.path, self.data)
        try:
            os.chmod(self.path, 0o600)  # it may hold an API key
        except OSError:
            pass

    def public(self):
        """Settings for the browser: the API key is never sent back, only whether one is set."""
        d = {k: v for k, v in self.data.items() if k != 'api_key'}
        key = self.data.get('api_key') or ''
        d['api_key_set'] = bool(key)
        d['api_key_hint'] = ('…' + key[-4:]) if len(key) >= 8 else ''
        return d
