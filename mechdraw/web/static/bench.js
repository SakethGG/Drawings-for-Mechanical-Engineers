// The 3D part of the CAD Viewer: select, hide, move and turn single parts, on top of the preview.
import { THREE, Viewer } from './viewer3d.js';
import { TransformControls } from './vendor/TransformControls.js';

const TINT = { sel: 0.7, over: 0.3 };                                      // how orange a part becomes
const still = new THREE.Matrix4();

export class Bench extends Viewer {
  /** on.select(): the selection is another one. on.before(): a part is about to be moved. on.change(): parts are moving. on.done(): they have moved. */
  constructor(el, on) {
    super(el);
    this.on = on;
    this.mode = 'look';
    this.away = 4.5;                                                     // room for the tools above and below
    this.sel = new Set(); this.hidden = new Set(); this.over = new Set(); this.moves = new Map();
    this.ctl.zoomToCursor = true;
    const lamp = new THREE.DirectionalLight(0xffffff, 0.8);              // goes along with the eye, so that no side is ever dark
    lamp.position.set(-0.3, 0.2, 1);
    this.cam.add(lamp);
    this.scene.add(this.cam);
    this.through = new THREE.LineBasicMaterial({ color: 0xd1580f, transparent: true, opacity: 0.45, depthTest: false });      // a selected part is seen through the others
    this.pivot = new THREE.Object3D();
    const c = this.canvas = this.gl.domElement;
    this.grip = new TransformControls(this.cam, c);
    this.grip.setSpace('local');                                         // along the axes of the model, whichever way it stands
    this.scene.add(this.grip.getHelper());
    this.grip.addEventListener('change', () => this.dirty = true);
    this.grip.addEventListener('dragging-changed', e => {
      this.ctl.enabled = !e.value;
      if (e.value) this.begin(); else this.end();
    });
    this.grip.addEventListener('objectChange', () => {
      this.pivot.updateMatrix();
      this.shift(this.pivot.matrix.clone().multiply(new THREE.Matrix4().makeTranslation(this.hold.clone().negate())));
    });
    // Before the other listeners: whoever takes hold of a part does not turn the view.
    el.addEventListener('pointerdown', e => this.grab(e), true);
    el.addEventListener('pointermove', e => this.pull(e), true);
    for (const t of ['pointerup', 'pointercancel']) el.addEventListener(t, e => this.drop(e), true);
    c.addEventListener('dblclick', () => this.sel.size && this.fit(this.sel));
  }

  load(data) {
    this.grip.detach();
    for (const p of Object.values(this.skins || {})) p.dispose();
    this.skins = {};
    this.sel.clear(); this.hidden.clear(); this.over.clear(); this.moves.clear();
    super.load(data);
    for (const i of this.items) i.outer.matrixAutoUpdate = false;
    this.root.add(this.pivot);
  }

  // ------------------------------------------------------------- places
  place(i) {
    i.outer.matrix.makeTranslation(i.way.clone().multiplyScalar(this.spread));
    const m = this.moves.get(i.mesh.userData.i);
    if (m) i.outer.matrix.multiply(m);
    i.outer.matrixWorldNeedsUpdate = true;
  }
  boxOf(i) { return i.box.clone().applyMatrix4(i.outer.matrix); }
  shown() { return this.items.filter(i => i.outer.visible); }
  explode(t) { super.explode(t); this.regrip(); }

  /** Other ways for the parts to go: where they really come out. They glide there when the model is apart already. */
  routes(offsets) {
    const from = this.items.map(i => i.way.clone()), to = offsets.map(o => new THREE.Vector3(...o)), start = performance.now(), items = this.items;
    const step = now => {
      if (this.items !== items) return;
      const k = this.spread ? Math.min(1, Math.max(0, now - start) / 500) : 1;
      items.forEach((i, n) => i.way.lerpVectors(from[n], to[n], k));
      this.explode(this.spread);
      if (k < 1) requestAnimationFrame(step);
    };
    step(start);
  }

  fit(which) {
    const items = which?.size ? [...which].map(n => this.items[n]).filter(i => i.outer.visible) : this.shown();
    this.face(this.cam.position.clone().sub(this.ctl.target), this.ball(items));
  }

  /** Which axis of the model points up. */
  stand(up) { this.root.rotation.x = up === 'z' ? -Math.PI / 2 : 0; this.look('iso'); this.regrip(); }

  /** How far the middle of an item has moved, and whether it was turned too. */
  moved(n) {
    const m = this.moves.get(n);
    if (!m) return null;
    const by = this.items[n].c.clone().applyMatrix4(m).sub(this.items[n].c);
    return { by: by.toArray(), turned: Math.abs(new THREE.Quaternion().setFromRotationMatrix(m).w) < 1 - 1e-9 };
  }

  // ---------------------------------------------- what is selected and hidden
  select(which) { this.sel = new Set([...which].filter(n => !this.hidden.has(n))); this.paint(); this.regrip(); this.on.select(); }
  glow(which) { this.over = new Set(which); this.paint(); }
  hide(which, yes = true) {
    for (const n of which) { yes ? this.hidden.add(n) : this.hidden.delete(n); this.items[n].outer.visible = !yes; }
    this.select(this.sel);
  }

  /** Everything that Undo brings back. */
  state() { return { hidden: [...this.hidden], moves: [...this.moves].map(([n, m]) => [n, m.clone()]) }; }
  restore(s) {
    this.hidden = new Set(s.hidden); this.moves = new Map(s.moves);
    this.items.forEach((i, n) => { i.outer.visible = !this.hidden.has(n); this.place(i); });
    this.measure();
    this.select(this.sel);
  }
  putBack(which) { for (const n of which) { this.moves.delete(n); this.place(this.items[n]); } this.measure(); this.regrip(); }

  skin(part, kind) {
    const k = part + kind;
    if (!this.skins[k]) { this.skins[k] = this.geo[part].mat.clone(); this.skins[k].color.lerp(new THREE.Color(0xee7a2b), TINT[kind]); }
    return this.skins[k];
  }
  paint() {
    this.items.forEach((i, n) => {
      const kind = this.sel.has(n) ? 'sel' : this.over.has(n) ? 'over' : '';
      if (kind === (i.kind || '')) return;
      i.kind = kind;
      i.mesh.material = kind ? this.skin(i.part, kind) : this.geo[i.part].mat;
      if (kind === 'sel') { i.ghost ??= new THREE.LineSegments(this.geo[i.part].e, this.through); i.ghost.renderOrder = 1; i.inner.add(i.ghost); }
      else if (i.ghost) i.inner.remove(i.ghost);
    });
    this.dirty = true;
  }

  // -------------------------------------------------------------- moving
  setMode(mode) { this.mode = mode; this.regrip(); }

  /** Puts the handles in the middle of what is selected. */
  regrip() {
    const items = [...this.sel].map(n => this.items[n]);
    if (this.mode === 'look' || !items.length) this.grip.detach();
    else {
      const b = new THREE.Box3();
      for (const i of items) b.union(this.boxOf(i));
      b.getCenter(this.pivot.position);
      this.pivot.quaternion.identity();
      this.grip.setMode(this.mode === 'move' ? 'translate' : 'rotate');
      this.grip.attach(this.pivot);
    }
    this.dirty = true;
  }

  begin() {
    this.on.before();
    this.hold = this.pivot.position.clone();
    this.start = new Map([...this.sel].map(n => [n, (this.moves.get(n) || still).clone()]));
  }
  /** Moves what is selected by d, seen from where it was at the beginning. */
  shift(d) {
    for (const [n, m] of this.start) {
      const e = new THREE.Matrix4().makeTranslation(this.items[n].way.clone().multiplyScalar(this.spread));
      this.moves.set(n, e.clone().invert().multiply(d).multiply(e).multiply(m));
      this.place(this.items[n]);
    }
    this.dirty = true;
    this.on.change();
  }
  end() { this.start = null; this.measure(); this.regrip(); this.on.done(); }

  grab(e) {
    if (this.drag || e.button || !e.isPrimary || e.target !== this.canvas || this.mode !== 'move') return;
    if (this.grip.object) {
      this.grip.pointerHover(Object.assign(this.at(e), { button: 0 }));
      if (this.grip.axis) return;                                        // an arrow lies over the part
    }
    const h = this.hit(e);
    if (!h) return;
    e.stopPropagation();
    this.canvas.setPointerCapture(e.pointerId);
    const n = h.object.userData.i;
    this.drag = { id: e.pointerId, n, from: h.point, x: e.clientX, y: e.clientY, plane: new THREE.Plane().setFromNormalAndCoplanarPoint(this.cam.getWorldDirection(new THREE.Vector3()), h.point) };
  }
  pull(e) {
    this.grip.rotationSnap = e.shiftKey ? Math.PI / 12 : null;
    const d = this.drag;
    if (!d || e.pointerId !== d.id) return;
    e.stopPropagation();
    if (!d.on) {
      if (Math.hypot(e.clientX - d.x, e.clientY - d.y) < 4) return;
      d.on = true;
      if (!this.sel.has(d.n)) this.select([d.n]);
      this.begin();
    }
    const ray = new THREE.Raycaster();
    ray.setFromCamera(this.at(e), this.cam);
    const to = ray.ray.intersectPlane(d.plane, new THREE.Vector3());
    if (!to) return;
    const by = to.sub(d.from).applyQuaternion(this.root.quaternion.clone().invert());
    this.shift(new THREE.Matrix4().makeTranslation(by));
    this.pivot.position.copy(this.hold).add(by);
  }
  drop(e) {
    const d = this.drag;
    if (!d || e.pointerId !== d.id) return;
    e.stopPropagation();
    this.drag = null;
    if (d.on) this.end(); else this.pick(d.n, e);
  }

  click(e) {
    if (this.grip.object && this.grip.axis) return;                      // that was for the handles
    const h = this.hit(e);
    this.pick(h ? h.object.userData.i : null, e);
  }
  pick(n, e) {
    if (e.shiftKey || e.ctrlKey || e.metaKey) {
      if (n === null) return;
      const s = new Set(this.sel);
      s.has(n) ? s.delete(n) : s.add(n);
      this.select(s);
    } else this.select(n === null ? [] : [n]);
    this.on.select(n);
  }
}
