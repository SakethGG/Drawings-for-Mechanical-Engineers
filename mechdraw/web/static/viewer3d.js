// 3D preview: orbit, highlight a part, pull the assembly apart. The CAD Viewer builds on it, see bench.js.
import * as THREE from './vendor/three.module.js';
import { OrbitControls } from './vendor/OrbitControls.js';

function bytes(s) {
  if (Uint8Array.fromBase64) return Uint8Array.fromBase64(s).buffer;
  const t = atob(s), out = new Uint8Array(t.length);
  for (let i = 0; i < t.length; i++) out[i] = t.charCodeAt(i);
  return out.buffer;
}
const SIDES = { iso: [1, 0.8, 1], front: [0, 0, 1], back: [0, 0, -1], top: [0, 1, 0.001], bottom: [0, -1, 0.001], right: [1, 0, 0], left: [-1, 0, 0] };

export { THREE };
export class Viewer {
  constructor(el, onPick) {
    this.el = el;
    this.onPick = onPick;
    this.away = 3.9;                                     // how far the eye stays from a model, in radii of it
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
      if (down && !e.button && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 4) this.click(e);
    });
    this.alive = true;
    const loop = () => {
      if (!this.alive) return;
      requestAnimationFrame(loop);
      if (this.el.offsetParent === null) return;
      this.ctl.update();
      if (this.dirty) { this.dirty = false; this.render(); }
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
      const m = new THREE.Mesh(g, mat), lines = new THREE.LineSegments(e, line);
      o.add(m, lines);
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
      m.userData.i = this.items.length;
      this.items.push({ outer, inner: o, mesh: m, lines, box: b, c: b.getCenter(new THREE.Vector3()), part: i.part });
    }
    const c = box.getCenter(new THREE.Vector3());
    for (const i of this.items) i.way = i.c.clone().sub(c).multiplyScalar(1.4);      // where it goes when the model is pulled apart
    this.look('iso');
    this.resize();
  }

  /** Puts an item where it belongs now. */
  place(i) { i.outer.position.copy(i.way).multiplyScalar(this.spread); }
  boxOf(i) { return i.box.clone().translate(i.outer.position); }
  shown() { return this.items; }

  /** The sphere around these items. */
  ball(items = this.shown()) {
    const b = new THREE.Box3();
    for (const i of items.length ? items : this.items) b.union(this.boxOf(i));
    this.root.updateMatrixWorld();
    const s = b.applyMatrix4(this.root.matrixWorld).getBoundingSphere(new THREE.Sphere());
    s.radius ||= 1;
    return s;
  }

  /** To call when parts have moved. seen: the sphere around all of them, hidden ones too. */
  measure() { return this.seen = this.ball(this.items); }

  look(name) {
    this.measure();
    this.face(new THREE.Vector3(...SIDES[name]), this.ball());
  }
  /** Looks at a sphere from the direction v. */
  face(v, ball) {
    this.ctl.target.copy(ball.center);
    this.cam.position.copy(ball.center).addScaledVector(v.normalize(), ball.radius * this.away);
    this.dirty = true;
  }

  explode(t) {
    this.spread = t;
    for (const i of this.items) this.place(i);
    const was = this.seen, now = this.measure();                                  // step back as the parts spread
    const off = this.cam.position.clone().sub(this.ctl.target).multiplyScalar(now.radius / was.radius);
    this.ctl.target.add(now.center).sub(was.center);
    this.cam.position.copy(this.ctl.target).add(off);
    this.dirty = true;
  }

  render() {
    const far = this.cam.position.distanceTo(this.ctl.target), r = this.seen?.radius || 1;
    this.cam.near = Math.max(far / 100, r / 2000);
    this.cam.far = this.cam.position.distanceTo(this.seen?.center || this.ctl.target) + r * 4;
    this.cam.updateProjectionMatrix();
    this.gl.render(this.scene, this.cam);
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

  click(e) { const h = this.hit(e); this.onPick?.(h ? this.items[h.object.userData.i].part : null); }

  /** Where the pointer is, from -1 to 1. */
  at(e) {
    const r = this.gl.domElement.getBoundingClientRect();
    return new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2);
  }
  hit(e) {
    const ray = new THREE.Raycaster();
    ray.setFromCamera(this.at(e), this.cam);
    return ray.intersectObjects(this.shown().map(i => i.mesh), false)[0] || null;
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
