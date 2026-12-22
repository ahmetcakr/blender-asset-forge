"""`forge ui`: a local web app. Standard library only; listens on 127.0.0.1.

Requests that change anything must carry the header `X-Forge: 1` and a JSON body, so other web
pages cannot trigger them, and the Host header must be localhost (against DNS rebinding).
"""

import base64
import binascii
import json
import mimetypes
import os
import threading
import time
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .. import __version__, cli
from . import accounts, engines, prompt
from .store import IMAGE_TYPES, MODEL_TYPES, Store

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')
MAX_BODY = 40 * 1024 * 1024
MAX_IMAGE = 5 * 1024 * 1024   # the Claude API takes images up to 5 MB
SERVED = {'model.glb': 'model/gltf-binary', 'preview.png': 'image/png', 'recipe.py': 'text/plain; charset=utf-8',
          'analysis.png': 'image/png', 'analysis.md': 'text/markdown; charset=utf-8'}
SERVED.update({'reference' + ext: media for ext, media in IMAGE_TYPES.items()})

mimetypes.add_type('text/javascript', '.js')
mimetypes.add_type('text/css', '.css')


class Job:
    def __init__(self):
        self.cancelled = False
        self.proc = None
        self.built = False

    def cancel(self):
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


class App:
    def __init__(self, workspace, blender=None):
        self.store = Store(workspace)
        self.accounts = accounts.Accounts()
        self.logins = accounts.Logins()
        self.blender = blender
        self.jobs = {}
        self.lock = threading.Lock()
        self._hdri = False

    def hdri_dir(self):
        if self._hdri is False:
            self._hdri = cli.hdri_dir(self.blender)
        return self._hdri

    def hdris(self):
        d = self.hdri_dir()
        return sorted(f[:-4] for f in os.listdir(d) if f.endswith('.exr')) if d else []

    # ------------------------------------------------------------ jobs
    def start(self, project, label, fn):
        with self.lock:
            if project.id in self.jobs:
                raise ValueError('This model is busy; wait or press Stop.')
            job = Job()
            self.jobs[project.id] = job
        project.update(status='running', activity=label, error=None)

        def work():
            try:
                fn(job)
                project.update(status='idle', activity=None)
            except engines.Cancelled:
                project.say('system', 'Stopped.', 'progress')
                project.update(status='idle', activity=None)
            except (engines.EngineError, cli.ForgeError, ValueError) as e:
                details = getattr(e, 'details', '')
                project.say('system', str(e) + (f'\n\n{details[-3000:]}' if details else ''), 'error')
                project.update(status='error', activity=None, error=str(e))
            except Exception as e:  # keep the server alive, show the bug
                project.say('system', f'Internal error: {e}\n\n{traceback.format_exc()[-3000:]}', 'error')
                project.update(status='error', activity=None, error=str(e))
            finally:
                with self.lock:
                    self.jobs.pop(project.id, None)

        threading.Thread(target=work, daemon=True).start()

    def account_for(self, project):
        """The project's account (or, for an old project, the one its engine maps to), else the default."""
        acct = self.accounts.resolve(project.meta.get('account') or project.meta.get('engine') or '') \
            or self.accounts.get(self.accounts.default)
        if not acct:
            raise ValueError('Add an account first (Accounts).')
        return acct

    def agent_turn(self, project, text, first=False):
        acct = self.account_for(project)
        before = project.meta.get('turn_account')     # the account that answered the last turn
        if before and before != acct.id and not first:
            # Another agent takes over: it gets the conversation so far, and no engine keeps an
            # old session that does not know what the other agent did.
            prev = self.accounts.get(before)
            engines.forget_sessions(project)
            text = engines.handoff(project, prev.name if prev else project.meta.get('turn_agent') or before, text)
        project.update(account=acct.id, engine=acct.engine, agent=acct.name)

        def fn(job):
            def progress(line):
                project.say('agent', line, 'progress')
            message = text
            if first:
                progress('Measuring the reference')
                measured = engines.analyze(project, self.blender)
                if measured:
                    message = text.replace('\n\nUser note:', '\n\nMeasurements of the picture (forge analyze; '
                                           'x right, y down, in pixels; analysis.png numbers the bands):\n'
                                           + measured + '\n\nUser note:', 1) if '\n\nUser note:' in text else (
                        text + '\n\nMeasurements of the picture (forge analyze; x right, y down, in pixels; '
                        'analysis.png numbers the bands):\n' + measured)
                if job.cancelled:
                    raise engines.Cancelled()
            answer = engines.run(project, message, acct, progress, job, self.blender)
            if project.read_recipe() is None:
                raise engines.EngineError('The agent finished without writing a recipe.')
            # Build once more ourselves: the viewer and stats always match recipe.py.
            res = engines.build(project, self.blender)
            failed = engines.failed_checks(res)
            if failed and not job.cancelled:
                # The agent may have stopped on an older build or misread it: it fixes what fails, once.
                project.say('agent', answer or 'Done.')
                progress(f'The final build fails {len(failed)} check{"s" if len(failed) > 1 else ""}: '
                         'asking the agent to fix it')
                answer = engines.run(project, engines.fix_message(failed), acct, progress, job, self.blender)
                res = engines.build(project, self.blender)
                failed = engines.failed_checks(res)
                if failed:
                    answer = (answer or 'Done.') + '\n\nStill failing: ' + '; '.join(
                        f'{c["rule"]} ({c.get("detail") or c.get("value")})' for c in failed)
            project.update(turn_account=acct.id, turn_agent=acct.name)
            project.say('agent', answer or 'Done.')
        self.start(project, 'Generating' if first else 'Updating', fn)

    def build_job(self, project):
        def fn(job):
            engines.build(project, self.blender)
            project.say('system', 'Built from the recipe.', 'progress')
        self.start(project, 'Building', fn)

    def import_job(self, project):
        def fn(job):
            src = project.path(project.source())
            cli.run({'cmd': 'convert', 'input': src, 'out': project.path('model.glb'),
                     'seed': None, 'params': {}}, self.blender)
            cli.run({'cmd': 'preview', 'input': src, 'out': project.path('preview.png'), 'size': 512,
                     'human': True, 'seed': None, 'params': {}}, self.blender)
            res = cli.run({'cmd': 'inspect', 'input': src, 'seed': None, 'params': {}}, self.blender)
            project.update(stats=res['stats'], checks=[])
        self.start(project, 'Opening', fn)

    # ------------------------------------------------------------ state
    def accounts_info(self, with_status=False):
        """The accounts for the page; with_status runs each CLI's own sign-in check (slower)."""
        d = self.accounts.public()
        if with_status:
            for a in d['accounts']:
                a['status'] = accounts.status(self.accounts.get(a['id']))
                a['login'] = self.logins.state(a['id'])
        return d

    def state(self):
        return {'version': __version__, 'workspace': self.store.root, 'projects': self.store.list(),
                'accounts': self.accounts_info(), 'config': self.accounts.path, 'hdris': self.hdris()}


def _decode(data_url):
    """Base64 or a data: URL -> bytes."""
    if ',' in data_url and data_url.startswith('data:'):
        data_url = data_url.split(',', 1)[1]
    try:
        return base64.b64decode(data_url, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError('The file could not be read (bad base64).')


def make_handler(app, port):
    allowed_hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}

    class Handler(BaseHTTPRequestHandler):
        server_version = f'blender-asset-forge/{__version__}'

        def log_message(self, fmt, *args):  # quiet
            pass

        # -------------------------------------------------------- helpers
        def send_json(self, data, status=HTTPStatus.OK):
            body = json.dumps(data).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def error(self, status, message):
            self.send_json({'error': message}, status)

        def send_file(self, path, media=None):
            if not os.path.isfile(path):
                return self.error(HTTPStatus.NOT_FOUND, 'not found')
            media = media or mimetypes.guess_type(path)[0] or 'application/octet-stream'
            with open(path, 'rb') as fh:
                body = fh.read()
            self.send_response(HTTPStatus.OK)
            self.send_header('Content-Type', media)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def host_ok(self):
            if self.headers.get('Host') not in allowed_hosts:
                self.error(HTTPStatus.FORBIDDEN, 'bad host')
                return False
            return True

        def body(self):
            if self.headers.get('X-Forge') != '1' or 'json' not in (self.headers.get('Content-Type') or ''):
                raise PermissionError('missing X-Forge header')
            n = int(self.headers.get('Content-Length') or 0)
            if n > MAX_BODY:
                raise ValueError('The file is too large (40 MB at most).')
            return json.loads(self.rfile.read(n) or b'{}')

        # -------------------------------------------------------- GET
        def do_GET(self):
            if not self.host_ok():
                return
            parts = [p for p in urlparse(self.path).path.split('/') if p]
            if not parts:
                return self.send_file(os.path.join(STATIC, 'index.html'), 'text/html; charset=utf-8')
            if parts[0] == 'static':
                path = os.path.realpath(os.path.join(STATIC, *parts[1:]))
                if not path.startswith(os.path.realpath(STATIC) + os.sep):
                    return self.error(HTTPStatus.NOT_FOUND, 'not found')
                return self.send_file(path)
            if parts == ['api', 'state']:
                return self.send_json(app.state())
            if parts == ['api', 'accounts']:
                return self.send_json(app.accounts_info(with_status=True))
            if len(parts) == 3 and parts[:2] == ['api', 'hdri'] and parts[2].endswith('.exr') and parts[2][:-4] in app.hdris():
                return self.send_file(os.path.join(app.hdri_dir(), parts[2]), 'image/x-exr')
            if len(parts) >= 3 and parts[:2] == ['api', 'projects']:
                project = app.store.get(parts[2])
                if not project:
                    return self.error(HTTPStatus.NOT_FOUND, 'no such model')
                if len(parts) == 3:
                    return self.send_json(project.detail())
                if len(parts) == 5 and parts[3] == 'file' and parts[4] in SERVED:
                    return self.send_file(project.path(parts[4]), SERVED[parts[4]])
            self.error(HTTPStatus.NOT_FOUND, 'not found')

        # -------------------------------------------------------- POST
        def do_POST(self):
            if not self.host_ok():
                return
            parts = [p for p in urlparse(self.path).path.split('/') if p]
            try:
                data = self.body()
                return self.route_post(parts, data)
            except PermissionError as e:
                self.error(HTTPStatus.FORBIDDEN, str(e))
            except (ValueError, KeyError, TypeError) as e:
                self.error(HTTPStatus.BAD_REQUEST, str(e) or 'bad request')

        def route_post(self, parts, data):
            if parts == ['api', 'accounts']:
                acct = app.accounts.add(data)
                return self.send_json({'id': acct.id, **app.accounts_info(with_status=True)})
            if len(parts) == 4 and parts[:2] == ['api', 'accounts']:
                acct = app.accounts.get(parts[2])
                if not acct:
                    return self.error(HTTPStatus.NOT_FOUND, 'no such account')
                action = parts[3]
                if action == 'update':
                    app.accounts.update(acct.id, data)
                elif action == 'remove':
                    app.logins.stop(acct.id)
                    app.accounts.remove(acct.id)
                elif action == 'default':
                    app.accounts.set_default(acct.id)
                elif action == 'login':
                    st = app.logins.start(acct)
                    return self.send_json({'login': st, **app.accounts_info(with_status=True)})
                elif action == 'code':
                    app.logins.send_code(acct.id, data.get('code'))
                elif action == 'test':
                    models = accounts.test(acct)
                    return self.send_json({'models': models, 'status': accounts.status(acct)})
                else:
                    return self.error(HTTPStatus.NOT_FOUND, 'not found')
                return self.send_json(app.accounts_info(with_status=True))

            if parts == ['api', 'projects']:  # new model from an image
                img = data['image']
                ext = os.path.splitext(img['name'])[1].lower()
                if ext not in IMAGE_TYPES:
                    raise ValueError('Use a PNG, JPEG or WebP image.')
                raw = _decode(img['data'])
                if len(raw) > MAX_IMAGE:
                    raise ValueError('The image is larger than 5 MB after scaling; please use a smaller one.')
                name = (data.get('name') or os.path.splitext(img['name'])[0]).strip()[:60] or 'model'
                acct = app.accounts.get(data.get('account') or app.accounts.default)
                if not acct:
                    raise ValueError('Add an account first (Accounts), or pick one.')
                project = app.store.create(name, 'image', description=data.get('description', ''),
                                           account=acct.id, engine=acct.engine, agent=acct.name)
                with open(project.path('reference' + ext), 'wb') as fh:
                    fh.write(raw)
                note = (data.get('description') or '').strip()
                project.say('user', note or '(reference image)')
                size = img.get('size')
                size = tuple(int(v) for v in size[:2]) if isinstance(size, list) and len(size) >= 2 else None
                app.agent_turn(project, prompt.first_message(note, size), first=True)
                return self.send_json(project.detail())

            if parts == ['api', 'projects', 'open']:  # open an existing recipe or model file
                fname = os.path.basename(data['name'])
                ext = os.path.splitext(fname)[1].lower()
                raw = _decode(data['data'])
                if ext == '.py':
                    project = app.store.create(os.path.splitext(fname)[0], 'recipe')
                    project.write_recipe(raw.decode('utf-8'))
                    app.build_job(project)
                elif ext in MODEL_TYPES:
                    if ext == '.gltf':
                        raise ValueError('Open .gltf files as .glb (one file); .gltf needs its side files.')
                    project = app.store.create(os.path.splitext(fname)[0], 'model', source_name=fname)
                    with open(project.path('source' + ext), 'wb') as fh:
                        fh.write(raw)
                    app.import_job(project)
                else:
                    raise ValueError('Open a recipe (.py) or a model (.glb, .fbx, .obj).')
                return self.send_json(project.detail())

            if len(parts) == 4 and parts[:2] == ['api', 'projects']:
                project = app.store.get(parts[2])
                if not project:
                    return self.error(HTTPStatus.NOT_FOUND, 'no such model')
                action = parts[3]
                if action == 'message':
                    text = (data.get('text') or '').strip()
                    if not text:
                        raise ValueError('Write a message first.')
                    if project.meta.get('kind') == 'model':
                        raise ValueError('Opened model files cannot be changed by chat; open a recipe instead.')
                    project.say('user', text)
                    if project.meta.get('kind') == 'recipe' and not project.meta.get('engine'):
                        # A recipe opened from disk: give the agent the current code first.
                        text = ('This is the current recipe.py in the folder. ' + text)
                    app.agent_turn(project, text)
                elif action == 'recipe':
                    code = data.get('code')
                    if not isinstance(code, str) or not code.strip():
                        raise ValueError('The recipe is empty.')
                    project.write_recipe(code)
                    project.say('user', 'Edited the recipe by hand.', 'progress')
                    app.build_job(project)
                elif action == 'account':   # another agent goes on with this model from the next message
                    acct = app.accounts.get(data.get('account') or '')
                    if not acct:
                        raise ValueError('No such account.')
                    if project.meta.get('kind') == 'model':
                        raise ValueError('Opened model files have no agent.')
                    if project.id in app.jobs:
                        raise ValueError('Wait until the agent has finished, or stop it.')
                    if not project.meta.get('turn_account') and project.meta.get('engine'):
                        old = app.account_for(project)   # a model made before turns were recorded
                        project.update(turn_account=old.id, turn_agent=old.name)
                    if acct.id != project.meta.get('account'):
                        project.update(account=acct.id, engine=acct.engine, agent=acct.name)
                        if project.meta.get('turn_account') and acct.id != project.meta['turn_account']:
                            project.say('system', f'{acct.name} takes over from your next message, '
                                        'with the conversation so far.', 'progress')
                elif action == 'rename':
                    name = (data.get('name') or '').strip()[:60]
                    if not name:
                        raise ValueError('Give a name.')
                    project.update(name=name)
                elif action == 'cancel':
                    job = app.jobs.get(project.id)
                    if job:
                        job.cancel()
                else:
                    return self.error(HTTPStatus.NOT_FOUND, 'not found')
                return self.send_json(project.detail())
            self.error(HTTPStatus.NOT_FOUND, 'not found')

    return Handler


def serve(workspace, port=5190, blender=None, open_browser=True):
    cli.find_blender(blender)  # fail early, with the usual message
    os.makedirs(workspace, exist_ok=True)
    app = App(workspace, blender)
    # Jobs do not survive a restart: anything left 'running' is idle now.
    for s in app.store.list():
        if s['status'] == 'running':
            app.store.get(s['id']).update(status='idle', activity=None)
    httpd = ThreadingHTTPServer(('127.0.0.1', port), make_handler(app, port))
    url = f'http://127.0.0.1:{port}/'
    print(f'blender-asset-forge UI: {url}  (workspace: {workspace})  Ctrl+C to stop')
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for job in list(app.jobs.values()):
            job.cancel()
        for aid in list(app.logins.runs):
            app.logins.stop(aid)
        httpd.server_close()
        time.sleep(0.1)
