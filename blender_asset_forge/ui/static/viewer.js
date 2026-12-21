// 3D viewer: orbit camera, 1 m grid, a 1.8 m figure for scale, wireframe toggle, adjustable lights.
// glTF is Y-up, so the model stands on y = 0 (blender-asset-forge puts origins at the bottom center).

import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { EXRLoader } from 'three/addons/loaders/EXRLoader.js';

// Light settings; the panel and the handles in the view edit these. Angles in degrees.
// The defaults match the PBR preview sheet (forge/preview.py): same HDRI at 0.8, same sun, AgX, no extra light.
export const LIGHT_DEFAULTS = {
  sunAzimuth: 310,     // around the model, 0 = from the front (+Z), 90 = from the right
  sunElevation: 36,    // -90 (from below) .. 90 (from straight above)
  sun: 1.6,
  sunColor: '#ffffff',
  ambient: 0,          // sky/ground fill
  ambientColor: '#ffffff',
  env: 'interior',     // one of Blender's world HDRIs, or 'room' (a plain built-in room)
  reflections: 0.8,    // environment light: soft light from all around, also what metal and gloss reflect
  envRotation: 0,      // turns that room around the model, degrees
  envColor: '#ffffff', // tints the room
  envGlare: 1.0,       // the room's bright ceiling panels: 0 = no hot spots on metal, only the soft room
  rim: 0.0,            // back light that outlines the silhouette
  rimColor: '#dfe8ff',
  fill: 0.0,           // soft light from the camera's side
  fillColor: '#fff4e8',
  shadows: true,
  rays: true,          // draw the main light's parallel rays with its handle
  // Extra lamps: { color, intensity, pos: [x, y, z] } with pos in model radii from its center.
  lamps: [],
};

const MAX_LAMPS = 8;

// View settings, not lighting: what is behind the model and how the model is drawn.
export const VIEW_DEFAULTS = {
  background: 'dark',  // dark | light | transparent (a checkerboard shows through)
  edges: false,        // dark lines on hard edges
  opacity: 1,          // model opacity, 0.1 .. 1
};
const BACKGROUNDS = { dark: 0x1f2226, light: 0xe6e8eb };
const EDGE_ANGLE = 30;   // degrees between faces that makes an edge

export class Viewer {
  constructor(el) {
    this.el = el;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.toneMapping = THREE.AgXToneMapping;   // as the preview sheet: bright light keeps its hue
    el.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x1f2226);
    this.camera = new THREE.PerspectiveCamera(40, 1, 0.01, 500);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;

    // Reflections: a neutral room, so metal has something to mirror (without it, metal is black).
    this.pmrem = new THREE.PMREMGenerator(this.renderer);
    this.envKey = '';
    this.hdris = {};               // name -> Promise of the loaded texture
    this.onEnvError = null;

    this.hemi = new THREE.HemisphereLight(0xffffff, 0x3a3f45, 1);
    this.scene.add(this.hemi);
    this.sun = new THREE.DirectionalLight(0xffffff, 2);
    this.sun.castShadow = true;
    this.sun.shadow.mapSize.set(2048, 2048);
    this.sun.shadow.bias = -0.0005;
    this.sun.shadow.normalBias = 0.01;
    this.scene.add(this.sun, this.sun.target);
    this.rim = new THREE.DirectionalLight(0xdfe8ff, 0);
    this.fill = new THREE.DirectionalLight(0xfff4e8, 0);
    this.scene.add(this.rim, this.rim.target, this.fill, this.fill.target);
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.ground = new THREE.Mesh(new THREE.PlaneGeometry(40, 40), new THREE.ShadowMaterial({ opacity: 0.35 }));
    this.ground.rotation.x = -Math.PI / 2;
    this.ground.receiveShadow = true;
    this.ground.position.y = -0.002;   // under the grid lines
    this.scene.add(this.ground);
    this.focus = new THREE.Vector3(0, 0.6, 0);
    this.radius = 1;
    this.light = { ...LIGHT_DEFAULTS, lamps: [] };
    this.lampLights = [];
    this.onLightChange = null;   // called with the settings after a drag in the view

    // Handles: the sun and each lamp show as a small ball you can drag. Shown with showHandles().
    this.handles = new THREE.Group();
    this.handles.visible = false;
    this.scene.add(this.handles);
    this.sunHandle = makeHandle(0xffd54a, true);
    this.sunHandle.userData.kind = 'sun';
    // The sun is far away (parallel light, parallel shadows), so its handle carries a bundle of parallel
    // rays across the model: it shows a direction, not a lamp at that spot. Lamps are the lights at a spot.
    this.sunLine = new THREE.LineSegments(new THREE.BufferGeometry(),
      new THREE.LineDashedMaterial({ color: 0xffd54a, dashSize: 0.05, gapSize: 0.04, transparent: true, opacity: 0.55,
        toneMapped: false, depthTest: false }));
    this.sunLine.renderOrder = 9;
    this.sunLine.raycast = () => {};
    this.handles.add(this.sunHandle, this.sunLine);
    this.setupDrag();

    this.grids = {
      dark: new THREE.GridHelper(40, 40, 0x50565e, 0x33383e),
      light: new THREE.GridHelper(40, 40, 0xa3a9b1, 0xc9cdd2),
    };
    for (const g of Object.values(this.grids)) g.material.toneMapped = false;
    this.scene.add(this.grids.dark, this.grids.light);
    this.view = { ...VIEW_DEFAULTS };
    this.figure = makeFigure();
    this.figure.visible = false;
    this.scene.add(this.figure);

    this.model = null;
    this.mixer = null;
    this.clips = [];
    this.wire = false;
    this.loader = new GLTFLoader();
    this.clock = new THREE.Clock();
    this.home = { pos: new THREE.Vector3(2, 1.6, 3), target: new THREE.Vector3(0, 0.6, 0) };
    this.resetView();
    this.setLight({});
    this.setView({});

    new ResizeObserver(() => this.resize()).observe(el);
    this.resize();
    this.renderer.setAnimationLoop(() => this.frame());
  }

  resize() {
    const w = this.el.clientWidth || 1, h = this.el.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  // Change any of LIGHT_DEFAULTS' keys; the rest stay.
  setLight(changes) {
    const L = Object.assign(this.light, changes);
    if (changes.lamps) L.lamps = changes.lamps.slice(0, MAX_LAMPS).map((l) => ({ ...l, pos: [...l.pos] }));
    const r = Math.max(this.radius, 1) * 4;
    this.sun.intensity = L.sun;
    this.sun.color.set(L.sunColor);
    this.sun.position.copy(this.focus).addScaledVector(sunDir(L.sunAzimuth, L.sunElevation), r);
    this.sun.target.position.copy(this.focus);
    this.rim.intensity = L.rim;
    this.rim.color.set(L.rimColor);
    this.rim.position.copy(this.focus).addScaledVector(sunDir(L.sunAzimuth + 180, 25), r);
    this.rim.target.position.copy(this.focus);
    this.hemi.intensity = L.ambient;
    this.hemi.color.set(L.ambientColor);
    this.scene.environmentIntensity = L.reflections;
    this.buildEnvironment(L.env, L.envColor, L.envGlare);
    this.scene.environmentRotation.set(0, THREE.MathUtils.degToRad(L.envRotation), 0);
    this.scene.backgroundRotation.set(0, 0, 0);
    this.sun.castShadow = L.shadows;
    this.ground.visible = L.shadows;
    const cam = this.sun.shadow.camera;   // fit the shadow box around the model
    const s = Math.max(this.radius, 0.3) * 1.6;
    cam.left = cam.bottom = -s;
    cam.right = cam.top = s;
    cam.near = 0.01;
    cam.far = r * 2 + s * 2;
    cam.updateProjectionMatrix();
    this.syncLamps();
    this.placeHandles();
    return L;
  }

  // A new lamp in front of the model, up and to the left of the camera's view.
  addLamp(color = '#ffb46b') {
    if (this.light.lamps.length >= MAX_LAMPS) return this.light;
    const n = this.light.lamps.length;   // each new lamp a sixth of a turn further round the model
    const side = new THREE.Vector3(-0.55, 0.45, 0.55).applyQuaternion(this.camera.quaternion)
      .applyAxisAngle(new THREE.Vector3(0, 1, 0), (n * Math.PI) / 3);
    const lamps = [...this.light.lamps, { color, intensity: 2, pos: side.toArray().map((v) => +v.toFixed(3)) }];
    return this.setLight({ lamps });
  }

  removeLamp(i) {
    return this.setLight({ lamps: this.light.lamps.filter((_, k) => k !== i) });
  }

  syncLamps() {
    const lamps = this.light.lamps;
    while (this.lampLights.length > lamps.length) {
      const { light, handle } = this.lampLights.pop();
      this.scene.remove(light);
      this.handles.remove(handle);
      light.dispose();
    }
    while (this.lampLights.length < lamps.length) {
      const light = new THREE.PointLight(0xffffff, 1, 0, 2);
      light.shadow.mapSize.set(1024, 1024);    // a lamp casts shadows that spread out from it
      light.shadow.bias = -0.002;
      light.shadow.normalBias = 0.01;
      const handle = makeHandle(0xffffff, false);
      this.scene.add(light);
      this.handles.add(handle);
      this.lampLights.push({ light, handle });
    }
    const d0 = Math.max(this.radius, 0.15) * 1.5;   // intensity is "as bright as the sun" at this distance
    lamps.forEach((l, i) => {
      const { light, handle } = this.lampLights[i];
      light.color.set(l.color);
      light.intensity = l.intensity * d0 * d0;
      light.position.copy(this.lampPos(l));
      light.castShadow = this.light.shadows;
      light.shadow.camera.near = Math.max(this.radius, 0.15) * 0.02;
      light.shadow.camera.far = Math.max(this.radius, 0.15) * 30;
      handle.userData = { kind: 'lamp', index: i };
      handle.material.color.set(l.color);
    });
  }

  lampPos(l) {
    return new THREE.Vector3(...l.pos).multiplyScalar(Math.max(this.radius, 0.15)).add(this.focus);
  }

  // The camera frames a sphere of 1.1 radii, so handles at 0.95 radii stay on screen.
  handleDistance() { return Math.max(this.radius, 0.15) * 0.95; }

  placeHandles() {
    const L = this.light;
    const size = Math.max(this.radius, 0.15) * 0.045;
    const p = this.focus.clone().addScaledVector(sunDir(L.sunAzimuth, L.sunElevation), this.handleDistance());
    this.sunHandle.position.copy(p);
    this.sunHandle.scale.setScalar(size * 1.3);
    this.sunHandle.material.color.set(L.sunColor);
    const dir = sunDir(L.sunAzimuth, L.sunElevation);
    const side = new THREE.Vector3(0, 1, 0).cross(dir);
    if (side.lengthSq() < 1e-6) side.set(1, 0, 0);
    side.normalize();
    const up = dir.clone().cross(side).normalize();
    const r = Math.max(this.radius, 0.15), d = this.handleDistance(), pts = [];
    for (const [a, b] of [[0, 0], [-1, -1], [1, -1], [-1, 1], [1, 1], [0, -1.4], [0, 1.4], [-1.4, 0], [1.4, 0]]) {
      const o = this.focus.clone().addScaledVector(side, a * r * 0.45).addScaledVector(up, b * r * 0.45);
      pts.push(o.clone().addScaledVector(dir, d), o.clone().addScaledVector(dir, -d * 0.9));
    }
    this.sunLine.geometry.setFromPoints(pts);
    this.sunLine.visible = L.rays;
    this.sunLine.computeLineDistances();
    this.sunLine.material.dashSize = size * 0.8;
    this.sunLine.material.gapSize = size * 0.6;
    this.lampLights.forEach(({ handle }, i) => {
      handle.position.copy(this.lampPos(L.lamps[i]));
      handle.scale.setScalar(size);
    });
  }

  showHandles(on) { this.handles.visible = on; }

  // Where a handle is on screen, in CSS pixels from the viewer's top left (for tests and tools).
  handleOnScreen(kind = 'sun', index = 0) {
    const h = kind === 'sun' ? this.sunHandle : this.lampLights[index].handle;
    const p = h.position.clone().project(this.camera);
    return { x: (p.x + 1) / 2 * this.el.clientWidth, y: (1 - p.y) / 2 * this.el.clientHeight };
  }

  // Drag a handle: the sun slides over a sphere around the model, a lamp moves in the plane
  // facing the camera. Orbiting is paused while dragging.
  setupDrag() {
    const ray = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    const canvas = this.renderer.domElement;
    let drag = null;
    const aim = (e) => {
      const r = canvas.getBoundingClientRect();
      ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(ndc, this.camera);
    };
    this.el.addEventListener('pointerdown', (e) => {
      if (!this.handles.visible || e.button !== 0) return;
      aim(e);
      const targets = [this.sunHandle, ...this.lampLights.map((l) => l.handle)];
      const hit = ray.intersectObjects(targets, false)[0];
      if (!hit) return;
      e.stopPropagation();
      e.preventDefault();
      this.controls.enabled = false;
      const normal = this.camera.getWorldDirection(new THREE.Vector3());
      drag = { obj: hit.object, plane: new THREE.Plane().setFromNormalAndCoplanarPoint(normal, hit.object.position) };
      canvas.style.cursor = 'grabbing';
    }, { capture: true });
    window.addEventListener('pointermove', (e) => {
      if (drag) {
        aim(e);
        const { kind, index } = drag.obj.userData;
        if (kind === 'sun') {
          const sphere = new THREE.Sphere(this.focus, this.handleDistance());
          let p = ray.ray.intersectSphere(sphere, new THREE.Vector3());
          if (!p) p = ray.ray.closestPointToPoint(this.focus, new THREE.Vector3());
          const d = p.sub(this.focus).normalize();
          const el = THREE.MathUtils.clamp(THREE.MathUtils.radToDeg(Math.asin(d.y)), -90, 90);
          const az = (THREE.MathUtils.radToDeg(Math.atan2(d.x, d.z)) + 360) % 360;
          this.setLight({ sunAzimuth: Math.round(az), sunElevation: Math.round(el) });
        } else {
          const p = ray.ray.intersectPlane(drag.plane, new THREE.Vector3());
          if (p) {
            const lamps = this.light.lamps.map((l) => ({ ...l }));
            const rel = p.sub(this.focus).divideScalar(Math.max(this.radius, 0.15));
            lamps[index].pos = rel.toArray().map((v) => +v.toFixed(3));
            this.setLight({ lamps });
          }
        }
        if (this.onLightChange) this.onLightChange(this.light);
        return;
      }
      if (!this.handles.visible || e.target !== canvas) return;
      aim(e);   // hover: show that handles can be grabbed
      const over = ray.intersectObjects([this.sunHandle, ...this.lampLights.map((l) => l.handle)], false).length;
      canvas.style.cursor = over ? 'grab' : '';
    });
    window.addEventListener('pointerup', () => {
      if (!drag) return;
      drag = null;
      this.controls.enabled = true;
      canvas.style.cursor = '';
    });
  }

  frame() {
    const dt = this.clock.getDelta();
    if (this.mixer) this.mixer.update(dt);
    if (this.mixer && this.view.edges && this.model) this.followEdges();
    this.controls.update();
    if (this.light.fill > 0) {   // the fill follows the camera, a little to its left and above
      this.fill.intensity = this.light.fill;
      this.fill.color.set(this.light.fillColor);
      const off = new THREE.Vector3(-0.6, 0.5, 0).applyQuaternion(this.camera.quaternion);
      this.fill.position.copy(this.camera.position).add(off.multiplyScalar(this.radius * 2));
      this.fill.target.position.copy(this.controls.target);
    } else this.fill.intensity = 0;
    if (this.el.offsetParent !== null) this.renderer.render(this.scene, this.camera);
  }

  clear() {
    if (!this.model) return;
    this.scene.remove(this.model);
    this.model.traverse((o) => {
      if (o.geometry) o.geometry.dispose();
      const mats = o.material ? (Array.isArray(o.material) ? o.material : [o.material]) : [];
      for (const m of mats) { for (const k in m) if (m[k] && m[k].isTexture) m[k].dispose(); m.dispose(); }
    });
    this.model = null;
    this.mixer = null;
  }

  load(url) {
    return new Promise((resolve, reject) => {
      this.loader.load(url, (gltf) => {
        this.clear();
        this.model = gltf.scene;
        this.scene.add(this.model);
        this.clips = gltf.animations || [];
        this.mixer = this.clips.length ? new THREE.AnimationMixer(this.model) : null;
        this.action = null;
        this.model.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
        this.setWire(this.wire);
        this.model.traverse((o) => {
          if (!o.isMesh) return;
          const mats = Array.isArray(o.material) ? o.material : [o.material];
          for (const m of mats) m.userData.base = { opacity: m.opacity, transparent: m.transparent, depthWrite: m.depthWrite };
        });
        this.setView({});
        const box = new THREE.Box3().setFromObject(this.model);
        const size = box.getSize(new THREE.Vector3());
        // Figure stands to the left of the model, like in the preview sheet.
        this.figure.position.set(box.min.x - 0.5, 0, (box.min.z + box.max.z) / 2);
        const center = box.getCenter(new THREE.Vector3());
        const r = Math.max(size.length() / 2, 0.15);
        this.focus.copy(center);
        this.radius = r;
        this.setLight({});
        const dist = r / Math.sin(THREE.MathUtils.degToRad(this.camera.fov / 2)) * 1.1;
        const dir = new THREE.Vector3(0.6, 0.45, 1).normalize();
        this.home = { pos: center.clone().addScaledVector(dir, dist), target: center };
        this.camera.near = Math.max(0.001, dist / 1000);
        this.camera.updateProjectionMatrix();
        this.resetView();
        resolve({ size, tris: countTris(this.model), clips: this.clips.map((c) => c.name) });
      }, undefined, reject);
    });
  }

  resetView() {
    this.camera.position.copy(this.home.pos);
    this.controls.target.copy(this.home.target);
    this.controls.update();
  }

  // What metal reflects and what lights from all around: an HDRI (or the built-in room), tinted, with its
  // brightest spots tamed by glare < 1. Rebuilt only when these change; HDRIs load once.
  buildEnvironment(name, color, glare) {
    const key = `${name}|${color}|${glare}`;
    if (key === this.envKey) return;
    this.envKey = key;
    const tint = new THREE.Color(color);
    const use = (scene, after) => {
      if (this.envKey !== key) return after && after();   // changed again while loading
      const old = this.scene.environment;
      this.scene.environment = this.pmrem.fromScene(scene, 0.0, 0.1, 100).texture;
      if (old) old.dispose();
      if (after) after();
    };
    if (name === 'room') {
      const room = new RoomEnvironment();
      room.traverse((o) => {
        if (o.isLight) o.color.copy(tint);
        if (!o.material) return;
        const m = o.material;
        if (m.emissiveIntensity > 1) {        // a ceiling panel
          m.emissive.copy(tint);
          m.emissiveIntensity *= glare;
        } else m.color.multiply(tint);
      });
      // the room sits at the origin in its own scene; blur a little like before
      const env = this.pmrem.fromScene(room, 0.04);
      const old = this.scene.environment;
      this.scene.environment = env.texture;
      if (old) old.dispose();
      room.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
      return;
    }
    if (!this.hdris[name]) {
      this.hdris[name] = new EXRLoader().loadAsync(`/api/hdri/${name}.exr`);
      this.hdris[name].catch(() => { delete this.hdris[name]; });
    }
    this.hdris[name].then((tex) => {
      const sky = new THREE.Mesh(new THREE.SphereGeometry(10, 64, 32), new THREE.ShaderMaterial({
        side: THREE.BackSide, depthWrite: false,
        uniforms: { map: { value: tex }, tint: { value: tint }, glare: { value: glare } },
        vertexShader: `varying vec3 vDir;
          void main() { vDir = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
        // Blender's equirect mapping (u = -atan2(y, x) / 2pi + 0.5) in glTF axes (Blender x, y, z = x, -z, y)
        // comes out as atan(z, x), so the HDRI faces where it does in the preview; glare < 1 pulls the brightest spots (lamps, the sun) down toward white paper.
        fragmentShader: `uniform sampler2D map; uniform vec3 tint; uniform float glare; varying vec3 vDir;
          void main() {
            vec3 d = normalize(vDir);
            vec2 uv = vec2(atan(d.z, d.x) * 0.15915494 + 0.5, asin(clamp(d.y, -1.0, 1.0)) * 0.31830989 + 0.5);
            vec3 c = texture2D(map, uv).rgb;
            float peak = max(max(c.r, c.g), c.b);
            vec3 tame = peak > 1.0 ? c / peak * (1.0 + log(peak) * 0.25) : c;
            gl_FragColor = vec4(mix(tame, c, glare) * tint, 1.0);
          }`,
      }));
      const scene = new THREE.Scene();
      scene.add(sky);
      use(scene, () => { sky.geometry.dispose(); sky.material.dispose(); });
    }, () => {
      // no HDRI to be had (Blender's datafiles not found): fall back to the built-in room
      if (this.light.env === name) {
        this.setLight({ env: 'room' });
        if (this.onLightChange) this.onLightChange(this.light);
      }
      if (this.onEnvError) this.onEnvError(name);
    });
  }

  // Change any of VIEW_DEFAULTS' keys; the rest stay.
  setView(changes) {
    const V = Object.assign(this.view, changes);
    if (!(V.background in BACKGROUNDS) && V.background !== 'transparent') V.background = 'dark';
    V.opacity = THREE.MathUtils.clamp(Number(V.opacity) || 1, 0.1, 1);
    const light = V.background === 'light';
    this.scene.background = V.background === 'transparent' ? null : new THREE.Color(BACKGROUNDS[V.background]);
    this.renderer.setClearColor(0x000000, 0);
    this.grids.dark.visible = !light;
    this.grids.light.visible = light;
    this.el.classList.toggle('checker', V.background === 'transparent');
    if (this.model) {
      this.model.traverse((o) => {
        if (!o.isMesh || o.userData.isEdges) return;
        const mats = Array.isArray(o.material) ? o.material : [o.material];
        for (const m of mats) {
          const b = m.userData.base || { opacity: 1, transparent: false, depthWrite: true };
          const see = V.opacity < 1;
          if (m.transparent !== (see || b.transparent)) m.needsUpdate = true;
          m.transparent = see || b.transparent;
          m.opacity = b.opacity * V.opacity;
          m.depthWrite = see ? false : b.depthWrite;
          m.polygonOffset = V.edges;    // push faces back a hair so the edge lines win
          m.polygonOffsetFactor = 1;
          m.polygonOffsetUnits = 1;
        }
        this.setEdges(o, V.edges);
      });
    }
    return V;
  }

  setEdges(mesh, on) {
    let lines = mesh.children.find((c) => c.userData.isEdges);
    if (on && !lines) {
      const geo = new THREE.EdgesGeometry(mesh.geometry, EDGE_ANGLE);
      lines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: 0x0c0d0f, transparent: true }));
      lines.userData.isEdges = true;
      lines.raycast = () => {};
      lines.frustumCulled = false;
      if (mesh.isSkinnedMesh) {
        // Lines can't be skinned on the GPU: remember which vertex each end is, and move it every frame.
        const pos = mesh.geometry.attributes.position, at = new Map();
        for (let i = pos.count - 1; i >= 0; i--) at.set(`${pos.getX(i)},${pos.getY(i)},${pos.getZ(i)}`, i);
        const ends = geo.attributes.position;
        lines.userData.source = Int32Array.from({ length: ends.count },
          (_, k) => at.get(`${ends.getX(k)},${ends.getY(k)},${ends.getZ(k)}`) ?? 0);
        // EdgesGeometry rounds nothing, so every end has an exact match
      }
      mesh.add(lines);
    }
    if (lines) {
      lines.visible = on;
      lines.material.color.set(this.view.background === 'light' ? 0x15171a : 0x050607);
      lines.material.opacity = 0.75 * this.view.opacity;
    }
  }

  // Play one of the model's animation clips by name, or stop with '' (back to the rest pose).
  playClip(name) {
    if (!this.mixer) return;
    this.mixer.stopAllAction();
    this.action = null;
    const clip = this.clips.find((c) => c.name === name);
    if (clip) {
      this.action = this.mixer.clipAction(clip);
      this.action.play();
    } else {
      this.model.traverse((o) => { if (o.isSkinnedMesh) o.skeleton.pose(); });
      this.mixer.update(0);
      if (this.view.edges) this.followEdges();
    }
  }

  // Skinned meshes: put each edge line's ends where the animated vertices are now.
  followEdges() {
    const v = new THREE.Vector3();
    // bones as of this frame's mixer update (the renderer would only do this later, a frame too late)
    this.model.updateMatrixWorld(true);
    const updated = new Set();
    this.model.traverse((o) => {
      if (!o.isSkinnedMesh) return;
      const lines = o.children.find((c) => c.userData.isEdges && c.visible && c.userData.source);
      if (!lines) return;
      if (!updated.has(o.skeleton)) { o.skeleton.update(); updated.add(o.skeleton); }
      const src = lines.userData.source, out = lines.geometry.attributes.position;
      for (let k = 0; k < src.length; k++) {
        o.getVertexPosition(src[k], v);
        out.setXYZ(k, v.x, v.y, v.z);
      }
      out.needsUpdate = true;
    });
  }

  // The view as a PNG data URL, without the light handles; transparent where the background is 'transparent'.
  capture() {
    const shown = this.handles.visible;
    this.handles.visible = false;
    this.renderer.render(this.scene, this.camera);
    const url = this.renderer.domElement.toDataURL('image/png');
    this.handles.visible = shown;
    return url;
  }

  setFigure(on) { this.figure.visible = on; }

  setWire(on) {
    this.wire = on;
    if (!this.model) return;
    this.model.traverse((o) => {
      const mats = o.material ? (Array.isArray(o.material) ? o.material : [o.material]) : [];
      for (const m of mats) m.wireframe = on;
    });
  }
}

function sunDir(az, el) {
  // a hair off the poles: a shadow camera looking straight up or down has no "up" to orient by
  const a = THREE.MathUtils.degToRad(az), e = THREE.MathUtils.degToRad(THREE.MathUtils.clamp(el, -89.9, 89.9));
  return new THREE.Vector3(Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e));
}

function makeHandle(color, sun) {
  // Unlit ball (always visible, drawn over the model); the sun gets a ring around it.
  const mat = new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true, toneMapped: false });
  const ball = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), mat);
  ball.renderOrder = 10;
  const ring = new THREE.Mesh(new THREE.RingGeometry(1.35, 1.6, 32),
    new THREE.MeshBasicMaterial({ color: sun ? 0xffd54a : 0xffffff, depthTest: false, transparent: true,
      opacity: 0.8, side: THREE.DoubleSide, toneMapped: false }));
  ring.renderOrder = 10;
  ring.raycast = () => {};
  ring.onBeforeRender = (renderer, scene, camera) => ring.quaternion.copy(camera.quaternion);
  ball.add(ring);
  return ball;
}

function countTris(root) {
  let n = 0;
  root.traverse((o) => {
    if (!o.isMesh) return;
    const g = o.geometry;
    n += (g.index ? g.index.count : g.attributes.position.count) / 3;
  });
  return n;
}

function makeFigure() {
  // The same plain 1.8 m figure as the preview sheet, facing +Z (glTF front).
  const g = new THREE.Group();
  const mat = new THREE.MeshLambertMaterial({ color: 0x7d8796, transparent: true, opacity: 0.55 });
  const box = (w, h, d, x, y) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
    m.position.set(x, y + h / 2, 0);
    g.add(m);
  };
  box(0.13, 0.86, 0.16, -0.1, 0);
  box(0.13, 0.86, 0.16, 0.1, 0);
  box(0.42, 0.62, 0.22, 0, 0.86);
  box(0.1, 0.64, 0.12, -0.27, 0.82);
  box(0.1, 0.64, 0.12, 0.27, 0.82);
  box(0.1, 0.06, 0.1, 0, 1.48);
  const head = new THREE.Mesh(new THREE.IcosahedronGeometry(0.13, 1), mat);
  head.scale.set(0.95, 1.08, 1.05);
  head.position.set(0, 1.66, 0);
  g.add(head);
  return g;
}
