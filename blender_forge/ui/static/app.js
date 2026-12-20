// blender-forge web app: gallery, new-from-image, open file, chat, recipe editor, info.

import { Viewer, LIGHT_DEFAULTS, VIEW_DEFAULTS } from './viewer.js';

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

let state = null;          // /api/state
let current = null;        // selected project detail
let currentId = location.hash.slice(1) || null;
let viewer = null;
let loadedModelKey = null; // avoid reloading the same model
let codeDirty = false;
let view = '3d';
let pollTimer = null;

// ---------------------------------------------------------------- api

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Forge': '1' },
    body: JSON.stringify(body),
  };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function toast(text, bad = false) {
  const t = $('#toast');
  t.textContent = text;
  t.classList.toggle('bad', bad);
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), bad ? 6000 : 2500);
}

function readFile(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

const fileUrl = (p, name) => `/api/projects/${p.id}/file/${name}?v=${Math.round((p.updated || 0) * 1000)}`;
const fmt = (n, d = 2) => Number(n).toFixed(d);
const sizeText = (s) => (s ? `${fmt(s.x)} × ${fmt(s.y)} × ${fmt(s.z)} m` : '');

// ---------------------------------------------------------------- gallery

async function refreshState() {
  state = await api('/api/state');
  renderGallery();
  return state;
}

function renderGallery() {
  const ul = $('#gallery');
  ul.innerHTML = '';
  $('#gallery-empty').hidden = state.projects.length > 0;
  for (const p of state.projects) {
    const li = document.createElement('li');
    li.classList.toggle('on', p.id === currentId);
    const thumb = document.createElement('div');
    thumb.className = 'thumb';
    if (p.has_preview) {
      thumb.classList.add('sheet');
      thumb.style.backgroundImage = `url("${fileUrl(p, 'preview.png')}")`;
    } else if (p.reference) {
      thumb.style.backgroundImage = `url("${fileUrl(p, p.reference)}")`;
    }
    const text = document.createElement('div');
    text.style.minWidth = '0';
    const name = document.createElement('div');
    name.className = 'g-name';
    name.textContent = p.name;
    const sub = document.createElement('div');
    sub.className = 'g-sub';
    const dot = document.createElement('span');
    dot.className = `dot ${p.status || 'idle'}`;
    const info = document.createElement('span');
    info.textContent = p.status === 'running' ? 'working…' : p.tris ? `${p.tris} tris` : p.kind;
    sub.append(dot, info);
    text.append(name, sub);
    li.append(thumb, text);
    li.onclick = () => select(p.id);
    ul.append(li);
  }
}

// ---------------------------------------------------------------- project

async function select(id) {
  if (codeDirty && current && current.id !== id && !confirm('Discard your recipe edits?')) return;
  currentId = id;
  codeDirty = false;
  loadedModelKey = null;
  history.replaceState(null, '', id ? `#${id}` : '#');
  renderGallery();
  if (!id) return showEmpty();
  try {
    current = await api(`/api/projects/${id}`);
  } catch {
    currentId = null;
    return showEmpty();
  }
  useLook(id);
  renderProject(true);
  schedulePoll();
}

function showEmpty() {
  current = null;
  $('#empty').hidden = false;
  $('#project').hidden = true;
  $('#side').hidden = true;
  $('.layout').classList.add('no-side');
}

function renderProject(first = false) {
  const p = current;
  $('#empty').hidden = true;
  $('#project').hidden = false;
  $('#side').hidden = false;
  $('.layout').classList.remove('no-side');
  $('#p-name').textContent = p.name;

  // chips: size, tris, checks
  const chips = $('#p-chips');
  chips.innerHTML = '';
  const stats = p.meta.stats;
  const chip = (text, cls = '') => {
    const c = document.createElement('span');
    c.className = `chip ${cls}`;
    c.textContent = text;
    chips.append(c);
  };
  if (stats && stats.size) chip(sizeText(stats.size));
  if (stats) chip(`${stats.tris} tris`);
  const checks = p.meta.checks || [];
  if (checks.length) {
    const bad = checks.filter((c) => !c.ok).length;
    chip(bad ? `${bad} check${bad > 1 ? 's' : ''} failed` : 'checks ok', bad ? 'bad' : 'ok');
  }
  if (p.meta.engine) chip(p.meta.engine === 'api' ? 'Claude API' : 'Claude Code');

  // views
  $('#view-tabs [data-view=ref]').hidden = !p.reference;
  $('#view-tabs [data-view=sheet]').hidden = !p.has_preview;
  if ((view === 'ref' && !p.reference) || (view === 'sheet' && !p.has_preview)) setView('3d');
  if (first) setView(p.has_model ? '3d' : p.reference ? 'ref' : '3d');
  $('#sheet-img').src = p.has_preview ? fileUrl(p, 'preview.png') : '';
  $('#ref-img').src = p.reference ? fileUrl(p, p.reference) : '';
  const dl = $('#p-download');
  dl.hidden = !p.has_model;
  dl.href = p.has_model ? fileUrl(p, 'model.glb') : '#';
  dl.download = `${p.name.replace(/[^\w.-]+/g, '_')}.glb`;
  $('#no-model').hidden = p.has_model;
  const modelKey = p.has_model ? fileUrl(p, 'model.glb') : null;
  if (modelKey && modelKey !== loadedModelKey) {
    loadedModelKey = modelKey;
    viewer.load(modelKey).then((r) => showClips(r.clips))
      .catch((e) => toast(`Could not show the model: ${e.message || e}`, true));
  } else if (!modelKey) {
    viewer.clear();
    loadedModelKey = null;
    showClips([]);
  }

  // busy
  const running = p.status === 'running';
  $('#busy').hidden = !running;
  $('#busy-text').textContent = `${p.meta.activity || 'Working'}…`;
  $('#btn-build').disabled = running;
  $('#chat-form button').disabled = running;

  // chat
  const isModel = p.kind === 'model';
  $('#chat-form').hidden = isModel;
  $('#chat-off').hidden = !isModel;
  $('#side-tabs [data-tab=recipe]').hidden = isModel;
  $('#side-tabs [data-tab=analysis]').hidden = p.kind !== 'image';
  renderChat(p.chat);
  renderAnalysis(p);

  // recipe
  if (!codeDirty) $('#code').value = p.recipe || '';
  renderInfo(p);
}

// The little Markdown agents write: **bold**, `code`, "- " lists and "#" headings.
// Built as DOM nodes, never as HTML, so nothing in a reply can inject markup.
function markdown(text) {
  const out = [];
  const lines = text.split('\n');
  lines.forEach((line, i) => {
    let heading = false;
    const h = line.match(/^#{1,6}\s+(.*)$/);
    if (h) { line = h[1]; heading = true; }
    line = line.replace(/^(\s*)[-*]\s+/, '$1• ');
    for (const part of line.split(/(\*\*[^*]+\*\*|`[^`]+`)/)) {
      if (!part) continue;
      if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
        const b = document.createElement('strong'); b.textContent = part.slice(2, -2); out.push(b);
      } else if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
        const c = document.createElement('code'); c.textContent = part.slice(1, -1); out.push(c);
      } else if (heading) {
        const b = document.createElement('strong'); b.textContent = part; out.push(b);
      } else out.push(document.createTextNode(part));
    }
    if (i < lines.length - 1) out.push(document.createTextNode('\n'));
  });
  return out;
}

function renderChat(entries) {
  const ol = $('#chat');
  const atBottom = ol.scrollHeight - ol.scrollTop - ol.clientHeight < 40;
  ol.innerHTML = '';
  for (const e of entries) {
    const li = document.createElement('li');
    li.className = e.kind === 'error' ? 'error' : e.kind === 'progress' ? 'progress' : e.role === 'user' ? 'user' : 'agent';
    if (li.className === 'agent') li.append(...markdown(e.text));
    else li.textContent = e.text;
    ol.append(li);
  }
  if (atBottom || current.status === 'running') ol.scrollTop = ol.scrollHeight;
}

let shownAnalysis = null;
function renderAnalysis(p) {
  const key = `${p.id}:${p.has_bands}:${p.analysis || ''}`;
  if (key === shownAnalysis) return;
  shownAnalysis = key;
  const link = $('#bands-link');
  link.hidden = !p.has_bands;
  if (p.has_bands) {
    const url = fileUrl(p, 'analysis.png');
    link.href = url;
    $('#bands-img').src = url;
  }
  const el = $('#analysis');
  el.textContent = '';
  if (p.analysis) el.append(...markdown(p.analysis));
  else {
    el.textContent = p.status === 'running' ? 'The agent writes its analysis of the picture here first.'
      : 'No written analysis for this model.';
    el.classList.add('muted');
    return;
  }
  el.classList.remove('muted');
}

function renderInfo(p) {
  const el = $('#tab-info');
  const st = p.meta.stats;
  const rows = [];
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  if (st) {
    rows.push(['Size', sizeText(st.size)], ['Triangles', st.tris], ['Vertices', st.verts]);
    if (st.bones) rows.push(['Bones', `${st.bones} (up to ${st.max_weights_per_vertex} weights/vertex)`]);
    if (st.materials && st.materials.length) rows.push(['Materials', st.materials.join(', ')]);
    if (st.animations && st.animations.length) rows.push(['Animations', st.animations.map((a) => a.name).join(', ')]);
    if (st.images && st.images.length) rows.push(['Textures', st.images.map((i) => `${i.name} ${i.size[0]}×${i.size[1]}`).join(', ')]);
  }
  rows.push(['Kind', p.kind], ['Folder', `${state.workspace}/projects/${p.id}`]);
  let html = '<div class="info"><table class="info-table">' +
    rows.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join('') + '</table>';
  const checks = p.meta.checks || [];
  if (checks.length) {
    html += '<h4>Checks</h4><table class="info-table">' + checks.map((c) =>
      `<tr><th class="${c.ok ? 'check-ok' : 'check-bad'}">${c.ok ? 'ok' : 'FAIL'}</th><td>${esc(c.rule)}: ${esc(c.value)} (${esc(c.limit)})${c.detail ? '<br>' + esc(c.detail) : ''}</td></tr>`).join('') + '</table>';
  }
  if (st && st.objects && st.objects.length > 1) {
    html += '<h4>Objects</h4><table class="info-table">' + st.objects.map((o) =>
      `<tr><th>${esc(o.name)}</th><td>${esc(sizeText(o.size))}, ${o.tris} tris</td></tr>`).join('') + '</table>';
  }
  el.innerHTML = html + '</div>';
}

function setView(v) {
  view = v;
  for (const b of $$('#view-tabs button')) b.classList.toggle('on', b.dataset.view === v);
  $('#view-3d').hidden = v !== '3d';
  $('#view-sheet').hidden = v !== 'sheet';
  $('#view-ref').hidden = v !== 'ref';
  if (v === '3d') viewer.resize();
}

function setTab(t) {
  for (const b of $$('#side-tabs button')) b.classList.toggle('on', b.dataset.tab === t);
  for (const id of ['chat', 'analysis', 'recipe', 'info']) $(`#tab-${id}`).hidden = id !== t;
}

// ---------------------------------------------------------------- polling

function schedulePoll() {
  clearTimeout(pollTimer);
  const anyRunning = state && state.projects.some((p) => p.status === 'running');
  const curRunning = current && current.status === 'running';
  if (!anyRunning && !curRunning) return;
  pollTimer = setTimeout(poll, 1200);
}

async function poll() {
  try {
    await refreshState();
    if (currentId) {
      const before = current && current.status;
      current = await api(`/api/projects/${currentId}`);
      renderProject();
      if (before === 'running' && current.status !== 'running') {
        if (current.status === 'error') toast(current.meta.error || 'Something went wrong.', true);
        else if (current.has_model) setView('3d');
      }
    }
  } catch (e) {
    // server restarting; try again
  }
  schedulePoll();
}

// ---------------------------------------------------------------- new from image

let newImage = null;

function openNew(file) {
  newImage = null;
  $('#new-preview').hidden = true;
  $('#new-drop-text').hidden = false;
  $('#new-error').hidden = true;
  $('#new-hint').hidden = true;
  $('#new-name').value = '';
  $('#new-note').value = '';
  $('#new-engine').value = state.settings.engine;
  $('#dlg-new').showModal();
  if (file) pickImage(file);
}

async function pickImage(file) {
  if (!/^image\/(png|jpeg|webp)$/.test(file.type)) return showNewError('Use a PNG, JPEG or WebP image.');
  if (file.size > 100 * 1024 * 1024) return showNewError('The image is larger than 100 MB.');
  try {
    newImage = await fitImage(file);
  } catch (err) {
    return showNewError('The image could not be read: ' + err.message);
  }
  $('#new-preview').src = newImage.data;
  $('#new-preview').hidden = false;
  $('#new-drop-text').hidden = true;
  $('#new-error').hidden = true;
  const [w, h] = newImage.size;
  $('#new-hint').hidden = Math.max(w, h) >= SMALL_SIDE;
  $('#new-hint').textContent = `Small picture (${w} × ${h} px): the model will follow its outline and ` +
    'colors, but small parts will be guesses. A larger picture gives a closer model.';
  if (!$('#new-name').value) $('#new-name').value = file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ');
}

// The model sees images at most ~1568 px on the long side, so a bigger one only costs upload
// time. Scale it down in the browser, keep PNG (and its transparency) when it fits, else JPEG.
const MAX_SIDE = 1568;
const MAX_BYTES = 4.5 * 1024 * 1024;   // the server and the Claude API take up to 5 MB

async function fitImage(file) {
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
  const size = [bmp.width, bmp.height];   // as drawn, before scaling: tells the agent the detail level
  if (k === 1 && file.size <= MAX_BYTES) {
    bmp.close();
    return { name: file.name, data: await readFile(file), size };
  }
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(bmp.width * k));
  canvas.height = Math.max(1, Math.round(bmp.height * k));
  const g = canvas.getContext('2d');
  g.imageSmoothingQuality = 'high';
  g.drawImage(bmp, 0, 0, canvas.width, canvas.height);
  bmp.close();
  const base = file.name.replace(/\.[^.]+$/, '') || 'image';
  let data = canvas.toDataURL('image/png');
  if (data.length * 0.75 <= MAX_BYTES) return { name: base + '.png', data, size };
  // too big as PNG (a photo): JPEG on white, since JPEG has no transparency
  g.globalCompositeOperation = 'destination-over';
  g.fillStyle = '#fff';
  g.fillRect(0, 0, canvas.width, canvas.height);
  for (const q of [0.92, 0.85, 0.75]) {
    data = canvas.toDataURL('image/jpeg', q);
    if (data.length * 0.75 <= MAX_BYTES) break;
  }
  return { name: base + '.jpg', data, size };
}

// Below this many pixels on the long side a picture (an inventory icon, a thumbnail) shows the
// outline and colors, not the proportions of small parts.
const SMALL_SIDE = 300;

function showNewError(text) {
  $('#new-error').textContent = text;
  $('#new-error').hidden = false;
}

async function submitNew() {
  if (!newImage) return showNewError('Choose an image first.');
  const engine = $('#new-engine').value;
  const e = state.engines;
  if (engine === 'claude-code' && !e.claude_code.found) return showNewError('Claude Code CLI not found. Set its path in Settings, or pick the Claude API.');
  if (engine === 'api' && !e.api.sdk) return showNewError("The Claude API engine needs: pip install 'blender-forge[api]'");
  $('#new-go').disabled = true;
  try {
    const p = await api('/api/projects', {
      image: newImage, name: $('#new-name').value, description: $('#new-note').value, engine,
    });
    $('#dlg-new').close();
    await refreshState();
    await select(p.id);
    setTab('chat');
  } catch (err) {
    showNewError(err.message);
  } finally {
    $('#new-go').disabled = false;
  }
}

// ---------------------------------------------------------------- open file

async function openFile(file) {
  if (file.size > 40 * 1024 * 1024) return toast('The file is larger than 40 MB.', true);
  try {
    const p = await api('/api/projects/open', { name: file.name, data: await readFile(file) });
    await refreshState();
    await select(p.id);
    setTab(p.kind === 'model' ? 'info' : 'recipe');
  } catch (err) {
    toast(err.message, true);
  }
}

function routeDrop(file) {
  if (!file) return;
  if (/^image\//.test(file.type)) openNew(file);
  else openFile(file);
}

// ---------------------------------------------------------------- settings

function openSettings() {
  const s = state.settings, e = state.engines;
  for (const r of $$('input[name=engine]')) r.checked = r.value === s.engine;
  $('#s-claude-path').value = s.claude_path || '';
  $('#s-cli-model').value = s.cli_model || '';
  $('#s-api-key').value = '';
  $('#s-api-key').placeholder = s.api_key_set ? `saved key ${s.api_key_hint}` : 'sk-ant-…';
  $('#s-api-model').value = s.api_model || 'claude-opus-5-5';
  $('#s-effort').value = s.effort || 'high';
  $('#s-cc-status').textContent = e.claude_code.found ? `Found: ${e.claude_code.path}` : 'Not found. Install Claude Code or give its path.';
  $('#s-api-status').textContent = !e.api.sdk
    ? "Needs the anthropic package: pip install 'blender-forge[api]'. Billed per use."
    : e.api.key ? 'Ready. Billed per use on your API account.' : 'No key set. Sign in with `ant auth login`, or paste an API key below. Billed per use.';
  $('#s-path').textContent = '~/.config/blender-forge/settings.json';
  $('#dlg-settings').showModal();
}

async function saveSettings() {
  const body = {
    engine: ($$('input[name=engine]').find((r) => r.checked) || {}).value || 'claude-code',
    claude_path: $('#s-claude-path').value,
    cli_model: $('#s-cli-model').value,
    api_model: $('#s-api-model').value,
    effort: $('#s-effort').value,
  };
  if ($('#s-api-key').value.trim()) body.api_key = $('#s-api-key').value.trim();
  try {
    state = await api('/api/settings', body);
    toast('Settings saved.');
  } catch (err) {
    toast(err.message, true);
  }
}

// ---------------------------------------------------------------- wiring

function wire() {
  $('#btn-new').onclick = () => openNew();
  $('#btn-open').onclick = () => $('#file-open').click();
  $('#btn-settings').onclick = openSettings;
  for (const b of $$('[data-act=new]')) b.onclick = () => openNew();
  for (const b of $$('[data-act=open]')) b.onclick = () => $('#file-open').click();
  $('#file-open').onchange = (e) => { const f = e.target.files[0]; e.target.value = ''; if (f) openFile(f); };

  // new-from-image dialog
  $('#new-drop').onclick = (e) => { if (e.target.id !== 'new-file') $('#new-file').click(); };
  $('#new-file').onchange = (e) => { const f = e.target.files[0]; if (f) pickImage(f); };
  const drop = $('#new-drop');
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('drag'); };
  drop.ondragleave = () => drop.classList.remove('drag');
  drop.ondrop = (e) => { e.preventDefault(); e.stopPropagation(); drop.classList.remove('drag'); const f = e.dataTransfer.files[0]; if (f) pickImage(f); };
  $('#new-form').onsubmit = (e) => {
    if (e.submitter && e.submitter.value === 'go') { e.preventDefault(); submitNew(); }
  };
  $('#settings-form').onsubmit = (e) => { if (e.submitter && e.submitter.value === 'save') saveSettings(); };

  // drop anywhere
  const stage = document.body;
  stage.addEventListener('dragover', (e) => { if (!$('#dlg-new').open) { e.preventDefault(); $('.stage').classList.add('drag'); } });
  stage.addEventListener('dragleave', (e) => { if (!e.relatedTarget) $('.stage').classList.remove('drag'); });
  stage.addEventListener('drop', (e) => {
    if ($('#dlg-new').open) return;
    e.preventDefault();
    $('.stage').classList.remove('drag');
    routeDrop(e.dataTransfer.files[0]);
  });

  // views and tabs
  for (const b of $$('#view-tabs button')) b.onclick = () => setView(b.dataset.view);
  for (const b of $$('#side-tabs button')) b.onclick = () => setTab(b.dataset.tab);
  // the scale figure is off unless the user turned it on; the choice is remembered
  const figureOn = localStorage.getItem('forge.figure') === '1';
  $('#t-figure').classList.toggle('on', figureOn);
  viewer.setFigure(figureOn);
  $('#t-figure').onclick = (e) => {
    const on = !e.target.classList.contains('on');
    e.target.classList.toggle('on', on); viewer.setFigure(on);
    localStorage.setItem('forge.figure', on ? '1' : '0');
  };
  $('#t-wire').onclick = (e) => { const on = !e.target.classList.contains('on'); e.target.classList.toggle('on', on); viewer.setWire(on); };
  $('#t-reset').onclick = () => viewer.resetView();
  setupLightPanel();
  setupViewPanel();

  // rename
  $('#p-name').ondblclick = async () => {
    const name = prompt('Name', current.name);
    if (!name || !name.trim()) return;
    try { current = await api(`/api/projects/${current.id}/rename`, { name }); renderProject(); refreshState(); }
    catch (err) { toast(err.message, true); }
  };

  // chat
  $('#chat-form').onsubmit = async (e) => {
    e.preventDefault();
    const text = $('#chat-input').value.trim();
    if (!text) return;
    try {
      current = await api(`/api/projects/${current.id}/message`, { text });
      $('#chat-input').value = '';
      renderProject();
      await refreshState();
      schedulePoll();
    } catch (err) { toast(err.message, true); }
  };
  $('#chat-input').onkeydown = (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) $('#chat-form').requestSubmit();
  };

  // recipe editor
  const code = $('#code');
  code.oninput = () => { codeDirty = true; };
  code.onkeydown = (e) => {
    if (e.key === 'Tab') {
      e.preventDefault();
      code.setRangeText('    ', code.selectionStart, code.selectionEnd, 'end');
      codeDirty = true;
    } else if (e.key === 's' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      $('#btn-build').click();
    }
  };
  $('#btn-build').onclick = async () => {
    try {
      current = await api(`/api/projects/${current.id}/recipe`, { code: code.value });
      codeDirty = false;
      renderProject();
      await refreshState();
      schedulePoll();
    } catch (err) { toast(err.message, true); }
  };
  $('#btn-stop').onclick = async () => {
    try { current = await api(`/api/projects/${current.id}/cancel`, {}); renderProject(); } catch (err) { toast(err.message, true); }
  };
  window.onbeforeunload = () => (codeDirty ? true : undefined);
}

async function main() {
  viewer = new Viewer($('#viewer'));
  window.forgeViewer = viewer;   // for the browser console and UI tests
  wire();
  await refreshState();
  if (currentId && state.projects.some((p) => p.id === currentId)) await select(currentId);
  else showEmpty();
  schedulePoll();
}


// Light and view panels. Each model keeps its own settings in this browser (forge.look.<id>); a model with
// none starts from the defaults, which match the preview sheet. Reset puts the open model back on them.
const LIGHT_PRESETS = {
  studio: { ...LIGHT_DEFAULTS },
  sunny: { sunAzimuth: 50, sunElevation: 60, sun: 3.0, sunColor: '#fff3dc', ambient: 0.3, ambientColor: '#dfefff',
    env: 'courtyard', reflections: 1.0, envColor: '#ffffff', envGlare: 1, rim: 0, rimColor: '#dfe8ff',
    fill: 0, fillColor: '#fff4e8', shadows: true },
  dusk: { sunAzimuth: 120, sunElevation: 8, sun: 2.4, sunColor: '#ff9a52', ambient: 0.2, ambientColor: '#6f7fb8',
    env: 'sunset', reflections: 0.7, envColor: '#ffffff', envGlare: 0.5, rim: 2.0, rimColor: '#8fb0ff',
    fill: 0, fillColor: '#ffd2a8', shadows: true },
  dark: { sunAzimuth: 30, sunElevation: 40, sun: 0.5, sunColor: '#b9c8ff', ambient: 0, ambientColor: '#ffffff',
    env: 'night', reflections: 1.0, envColor: '#ffffff', envGlare: 0.6, rim: 1.2, rimColor: '#dfe8ff',
    fill: 0, fillColor: '#fff4e8', shadows: false },
};
const ENV_NAMES = { room: 'Plain room', interior: 'Interior (preview)' };

let lookId = null;   // the model whose settings the panels show
const lookKey = (id) => `forge.look.${id}`;
function readLook(id) {
  try { return JSON.parse(localStorage.getItem(lookKey(id)) || '{}') || {}; } catch { return {}; }
}
function saveLook() {
  if (lookId) localStorage.setItem(lookKey(lookId), JSON.stringify({ light: viewer.light, view: viewer.view }));
}
const freshLight = () => ({ ...LIGHT_DEFAULTS, lamps: [] });
let showLight = () => {}, showView = () => {};

// Called when a model opens: its saved settings, or the defaults.
function useLook(id) {
  lookId = id;
  const saved = readLook(id);
  const light = Object.fromEntries(Object.entries(saved.light || {}).filter(([k]) => k in LIGHT_DEFAULTS));
  if (light.lamps && !Array.isArray(light.lamps)) delete light.lamps;
  if (light.env && !envChoices().includes(light.env)) delete light.env;
  const view = Object.fromEntries(Object.entries(saved.view || {}).filter(([k]) => k in VIEW_DEFAULTS));
  const merged = { ...freshLight(), ...light };
  if (state && !envChoices().includes(merged.env)) merged.env = 'room';
  showLight(viewer.setLight(merged));
  showView(viewer.setView({ ...VIEW_DEFAULTS, ...view }));
}

function envChoices() {
  return [...((state && state.hdris) || []), 'room'];
}

function setupLightPanel() {
  const panel = $('#light-panel');
  const list = $('#lamp-list');
  const envSelect = panel.querySelector('[data-light=env]');
  const fillEnv = () => {
    const names = envChoices();
    if (envSelect.options.length === names.length) return;
    envSelect.replaceChildren(...names.map((n) => new Option(ENV_NAMES[n] || n[0].toUpperCase() + n.slice(1), n)));
  };
  viewer.onEnvError = (name) => toast(`Could not load the ${name} environment.`, true);

  const showLamps = (L) => {
    // rebuild only when the count changes, so a drag or a slider keeps its focus
    if (list.children.length !== L.lamps.length) {
      list.replaceChildren(...L.lamps.map((_, i) => {
        const row = document.createElement('div');
        row.className = 'lamp';
        row.innerHTML = `<span>Lamp ${i + 1}</span><input type="range" min="0" max="10" step="0.1" data-lamp="${i}">`
          + `<input type="color" data-lamp-color="${i}" title="Lamp color">`
          + `<button data-lamp-remove="${i}" title="Remove this lamp">×</button>`;
        return row;
      }));
    }
    L.lamps.forEach((l, i) => {
      list.querySelector(`[data-lamp="${i}"]`).value = l.intensity;
      list.querySelector(`[data-lamp-color="${i}"]`).value = l.color;
    });
    $('#lamp-add').disabled = L.lamps.length >= 8;
  };
  showLight = (L) => {
    fillEnv();
    for (const input of panel.querySelectorAll('[data-light]')) {
      const k = input.dataset.light;
      if (input.type === 'checkbox') input.checked = !!L[k];
      else if (input.type === 'color' || input.tagName === 'SELECT') input.value = L[k];
      else {
        input.value = L[k];
        const out = input.nextElementSibling;
        if (out && out.tagName === 'OUTPUT') {
          out.textContent = /Azimuth|Elevation|Rotation/.test(k) ? `${L[k]}°` : Number(L[k]).toFixed(1);
        }
      }
    }
    showLamps(L);
  };
  const apply = (changes) => {
    const L = viewer.setLight(changes);
    saveLook();
    showLight(L);
  };
  viewer.onLightChange = (L) => { saveLook(); showLight(L); };   // dragged in the view
  showLight(viewer.setLight({}));

  panel.addEventListener('input', (e) => {
    const t = e.target, L = viewer.light;
    if (t.dataset.light) {
      const k = t.dataset.light;
      apply({ [k]: t.type === 'checkbox' ? t.checked : (t.type === 'color' || t.tagName === 'SELECT') ? t.value : Number(t.value) });
    } else if (t.dataset.lamp !== undefined || t.dataset.lampColor !== undefined) {
      const i = Number(t.dataset.lamp ?? t.dataset.lampColor);
      const lamps = L.lamps.map((l) => ({ ...l }));
      if (t.dataset.lamp !== undefined) lamps[i].intensity = Number(t.value);
      else lamps[i].color = t.value;
      apply({ lamps });
    }
  });
  panel.addEventListener('click', (e) => {
    const d = e.target.dataset || {};
    if (d.preset) {
      const p = { ...LIGHT_PRESETS[d.preset], lamps: viewer.light.lamps };
      if (!envChoices().includes(p.env)) p.env = envChoices()[0];
      apply(p);
    } else if (d.reset !== undefined) apply(freshLight());
    else if (d.lampRemove !== undefined) { const L = viewer.removeLamp(Number(d.lampRemove)); saveLook(); showLight(L); }
  });
  $('#lamp-add').onclick = () => { const L = viewer.addLamp(); saveLook(); showLight(L); };
  $('#t-light').onclick = (e) => {
    const on = !e.target.classList.contains('on');
    e.target.classList.toggle('on', on);
    panel.hidden = !on;
    viewer.showHandles(on);
    if (on) closeViewPanel();
  };
}

function closeLightPanel() {
  if (!$('#t-light').classList.contains('on')) return;
  $('#t-light').classList.remove('on');
  $('#light-panel').hidden = true;
  viewer.showHandles(false);
}

function closeViewPanel() {
  $('#t-view').classList.remove('on');
  $('#view-panel').hidden = true;
}

// View panel: background, edge lines, model opacity, animation.
function setupViewPanel() {
  const panel = $('#view-panel');
  showView = (V) => {
    for (const b of panel.querySelectorAll('[data-bg]')) b.classList.toggle('on', b.dataset.bg === V.background);
    panel.querySelector('[data-vset=edges]').checked = V.edges;
    const op = panel.querySelector('[data-vset=opacity]');
    op.value = V.opacity;
    op.nextElementSibling.textContent = `${Math.round(V.opacity * 100)}%`;
  };
  const apply = (changes) => {
    const V = viewer.setView(changes);
    saveLook();
    showView(V);
  };
  showView(viewer.setView({}));
  panel.addEventListener('click', (e) => {
    if (e.target.dataset.bg) apply({ background: e.target.dataset.bg });
    else if (e.target.dataset.reset !== undefined) apply({ ...VIEW_DEFAULTS });
  });
  panel.addEventListener('input', (e) => {
    const k = e.target.dataset.vset;
    if (k) apply({ [k]: e.target.type === 'checkbox' ? e.target.checked : Number(e.target.value) });
  });
  $('#clip').onchange = (e) => viewer.playClip(e.target.value);
  $('#t-view').onclick = (e) => {
    const on = !e.target.classList.contains('on');
    e.target.classList.toggle('on', on);
    panel.hidden = !on;
    if (on) closeLightPanel();
  };
  $('#t-shot').onclick = () => {
    const a = document.createElement('a');
    a.href = viewer.capture();
    a.download = `${(current ? current.name : 'model').replace(/[^\w.-]+/g, '_')}.png`;
    a.click();
  };
}

// After a model loads: offer its animation clips.
function showClips(names) {
  const sel = $('#clip');
  sel.replaceChildren(new Option('None (rest pose)', ''), ...names.map((n) => new Option(n, n)));
  $('#clip-row').hidden = !names.length;
}

main().catch((e) => toast(`Could not start: ${e.message}`, true));
