// 3D viewer: orbit camera, 1 m grid, a 1.8 m figure for scale, wireframe toggle, adjustable lights.
// glTF is Y-up, so the model stands on y = 0 (blender-forge puts origins at the bottom center).

import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

// Light settings; the panel and the handles in the view edit these. Angles in degrees.
export const LIGHT_DEFAULTS = {
  sunAzimuth: 35,      // around the model, 0 = from the front (+Z), 90 = from the right
  sunElevation: 50,    // -90 (from below) .. 90 (from straight above)
  sun: 2.0,
  sunColor: '#ffffff',
  ambient: 0.8,        // sky/ground fill
  ambientColor: '#ffffff',
  reflections: 1.0,    // environment: what metal and gloss reflect
  rim: 0.0,            // back light that outlines the silhouette
  rimColor: '#dfe8ff',
  fill: 0.0,           // soft light from the camera's side
  shadows: true,
  // Extra lamps: { color, intensity, pos: [x, y, z] } with pos in model radii from its center.
  lamps: [],
};

const MAX_LAMPS = 8;

export class Viewer {
  constructor(el) {
    this.el = el;
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    el.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x1f2226);
    this.camera = new THREE.PerspectiveCamera(40, 1, 0.01, 500);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;

    // Reflections: a neutral room, so metal has something to mirror (without it, metal is black).
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    pmrem.dispose();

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
    this.sunLine = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3()]),
      new THREE.LineDashedMaterial({ color: 0xffd54a, dashSize: 0.05, gapSize: 0.04, transparent: true, opacity: 0.7 }));
    this.handles.add(this.sunHandle, this.sunLine);
    this.setupDrag();

    const grid = new THREE.GridHelper(40, 40, 0x50565e, 0x33383e);
    this.scene.add(grid);
    this.figure = makeFigure();
    this.scene.add(this.figure);

    this.model = null;
    this.mixer = null;
    this.wire = false;
    this.loader = new GLTFLoader();
    this.clock = new THREE.Clock();
    this.home = { pos: new THREE.Vector3(2, 1.6, 3), target: new THREE.Vector3(0, 0.6, 0) };
    this.resetView();
    this.setLight({});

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
    this.sunLine.geometry.setFromPoints([p, this.focus]);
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
    this.controls.update();
    if (this.light.fill > 0) {   // the fill follows the camera, a little to its left and above
      this.fill.intensity = this.light.fill;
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
        this.model.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
        this.setWire(this.wire);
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
        resolve({ size, tris: countTris(this.model) });
      }, undefined, reject);
    });
  }

  resetView() {
    this.camera.position.copy(this.home.pos);
    this.controls.target.copy(this.home.target);
    this.controls.update();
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
  const mat = new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true });
  const ball = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), mat);
  ball.renderOrder = 10;
  const ring = new THREE.Mesh(new THREE.RingGeometry(1.35, 1.6, 32),
    new THREE.MeshBasicMaterial({ color: sun ? 0xffd54a : 0xffffff, depthTest: false, transparent: true,
      opacity: 0.8, side: THREE.DoubleSide }));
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
