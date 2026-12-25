// 3D preview: orbit, highlight a part, pull the assembly apart.
import * as THREE from './vendor/three.module.js';
import { OrbitControls } from './vendor/OrbitControls.js';

const bytes = s => Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer;

export class Viewer {
  constructor(el, onPick) {
    this.el = el;
    this.gl = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.gl.setPixelRatio(Math.min(devicePixelRatio, 2));
    el.prepend(this.gl.domElement);
    this.scene = new THREE.Scene();
    this.scene.add(new THREE.HemisphereLight(0xdff1ff, 0x22364a, 2.2));
    const sun = new THREE.DirectionalLight(0xffffff, 2.4);
    sun.position.set(0.6, 1, 0.8);
    this.scene.add(sun);
    this.cam = new THREE.PerspectiveCamera(32, 1, 0.1, 1e5);
    this.ctl = new OrbitControls(this.cam, this.gl.domElement);
    this.ctl.enableDamping = true;
    this.ctl.addEventListener('change', () => this.dirty = true);
    this.root = new THREE.Group();
    this.scene.add(this.root);
    this.items = [];
    this.watch = new ResizeObserver(() => this.resize());
    this.watch.observe(el);
    let down = null;
    this.gl.domElement.addEventListener('pointerdown', e => down = [e.clientX, e.clientY]);
    this.gl.domElement.addEventListener('pointerup', e => {
      if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 4) onPick?.(this.hit(e));
    });
    this.alive = true;
    const loop = () => {
      if (!this.alive) return;
      requestAnimationFrame(loop);
      if (this.el.offsetParent === null) return;
      this.ctl.update();
      if (this.dirty) { this.dirty = false; this.gl.render(this.scene, this.cam); }
    };
    loop();
  }

  load(data) {
    for (const q of Object.values(this.geo || {})) for (const r of [q.g, q.e, q.mat, q.line]) r.dispose();
    this.root.clear();
    this.spread = 0;
    this.items = [];
    this.root.rotation.x = data.up === 'z' ? -Math.PI / 2 : 0;
    const geo = {};
    for (const p of data.parts) {
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(bytes(p.v)), 3));
      g.setIndex(new THREE.BufferAttribute(new Uint32Array(bytes(p.t)), 1));
      g.computeVertexNormals();
      const e = new THREE.BufferGeometry();
      e.setAttribute('position', new THREE.BufferAttribute(new Float32Array(bytes(p.e)), 3));
      const color = new THREE.Color().setRGB(...p.color, THREE.SRGBColorSpace);
      geo[p.id] = {
        g, e, line: new THREE.LineBasicMaterial({ color: 0x0a1522, transparent: true, opacity: 0.85 }),
        mat: new THREE.MeshStandardMaterial({ color, roughness: 0.55, metalness: 0.15, side: THREE.DoubleSide,
          polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }),
      };
    }
    this.geo = geo;
    const box = new THREE.Box3();
    for (const i of data.instances) {
      const { g, e, mat, line } = geo[i.part];
      const o = new THREE.Group();
      const m = new THREE.Mesh(g, mat);
      m.userData.part = i.part;
      o.add(m, new THREE.LineSegments(e, line));
      const inner = new THREE.Group();
      inner.matrixAutoUpdate = false;
      inner.matrix.fromArray(i.m);
      inner.add(o);
      const outer = new THREE.Group();
      outer.add(inner);
      this.root.add(outer);
      g.computeBoundingBox();
      const b = g.boundingBox.clone().applyMatrix4(inner.matrix);
      box.union(b);
      this.items.push({ outer, c: b.getCenter(new THREE.Vector3()), part: i.part });
    }
    const c = box.getCenter(new THREE.Vector3());
    for (const i of this.items) i.dir = i.c.clone().sub(c);
    this.center = c.clone().applyEuler(this.root.rotation);
    this.radius = box.getSize(new THREE.Vector3()).length() / 2 || 1;
    this.cam.near = this.radius / 100;
    this.cam.far = this.radius * 60;
    this.look('iso');
    this.resize();
  }

  look(name) {
    const d = { iso: [1, 0.8, 1], front: [0, 0, 1], top: [0, 1, 0.001], right: [1, 0, 0] }[name];
    const v = new THREE.Vector3(...d).normalize();
    this.ctl.target.copy(this.center);
    this.cam.position.copy(this.center).addScaledVector(v, this.radius * (1 + 0.9 * (this.spread || 0)) * 3.9);
    this.cam.updateProjectionMatrix();
    this.dirty = true;
  }

  explode(t) {
    const k = (1 + 0.9 * t) / (1 + 0.9 * (this.spread || 0));       // step back as the parts spread
    this.cam.position.sub(this.ctl.target).multiplyScalar(k).add(this.ctl.target);
    this.spread = t;
    for (const i of this.items) i.outer.position.copy(i.dir).multiplyScalar(t * 1.4);
    this.dirty = true;
  }

  highlight(id) {
    for (const [k, g] of Object.entries(this.geo || {})) {
      const on = !id || k === id;
      g.mat.transparent = !on; g.mat.opacity = on ? 1 : 0.12; g.mat.depthWrite = on;
      g.mat.emissive.set(id && on ? 0x7a3205 : 0);
      g.line.opacity = on ? 0.85 : 0.12;
      g.mat.needsUpdate = true;
    }
    this.dirty = true;
  }

  hit(e) {
    const r = this.gl.domElement.getBoundingClientRect();
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2), this.cam);
    return ray.intersectObjects(this.root.children, true).find(h => h.object.userData.part)?.object.userData.part || null;
  }

  resize() {
    const w = this.el.clientWidth, h = this.el.clientHeight;
    if (!w || !h) return;
    this.gl.setSize(w, h, false);
    this.cam.aspect = w / h;
    // Keep the model framed on narrow screens too.
    this.cam.fov = w < h ? 32 * Math.min(1.8, h / w) : 32;
    this.cam.updateProjectionMatrix();
    this.dirty = true;
  }
}
