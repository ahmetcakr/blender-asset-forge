// 3D viewer: orbit camera, 1 m grid, a 1.8 m figure for scale, wireframe toggle.
// glTF is Y-up, so the model stands on y = 0 (blender-forge puts origins at the bottom center).

import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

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

    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x3a3f45, 2.2));
    const sun = new THREE.DirectionalLight(0xffffff, 2.2);
    sun.position.set(-3, 6, 4);
    this.scene.add(sun);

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

  frame() {
    const dt = this.clock.getDelta();
    if (this.mixer) this.mixer.update(dt);
    this.controls.update();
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
        this.setWire(this.wire);
        const box = new THREE.Box3().setFromObject(this.model);
        const size = box.getSize(new THREE.Vector3());
        // Figure stands to the left of the model, like in the preview sheet.
        this.figure.position.set(box.min.x - 0.5, 0, (box.min.z + box.max.z) / 2);
        const center = box.getCenter(new THREE.Vector3());
        const r = Math.max(size.length() / 2, 0.15);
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
