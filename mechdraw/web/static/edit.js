// Changing a finished sheet by hand, on the page itself. The server draws every mark, also while it is dragged, so it follows the
// same rules as on the finished sheet. Outlines and numbers come from the model: they can be measured here, but not typed.
// Coordinates are millimetres on the sheet, x to the right and y up. Text from a CAD file is set as text, or escaped by the server.
import { json, count } from './service.js';

const MM = 96 / 25.4, NS = 'http://www.w3.org/2000/svg';
const TOOLS = [
  ['select', 'Select', 'V', 'M5 3l13 8-6 1.4L9 19z'],
  ['size', 'Dimension', 'D', 'M4 4v16M20 4v16M4 12h16M4 12l4-2v4zM20 12l-4-2v4z'],
  ['round', 'Ø / R', 'R', 'M12 5a7 7 0 1 0 .1 0zM5 19 19 5'],
  ['angle', 'Angle', 'A', 'M4 20h17M4 20 16 5M14 20a10 10 0 0 0-4-7.500'],
  ['note', 'Note', 'N', 'M4 20l8-10h9M4 20l1-5M4 20l5-2'],
  ['text', 'Text', 'T', 'M5 6h14M12 6v13'],
  ['axis', 'Centre line', 'C', 'M12 2v7M12 11v2M12 15v7M2 12h7M11 12h2M15 12h7'],
];
const SIGNS = ['Ø', '⌴', '⌵', '↧', '□', '±', '°'];
const SIZES = ['linear', 'ordinate', 'aligned', 'angle', 'round'];
const TIPS = {
  select: '', size: ['Click a corner, a centre or an edge', 'Click the second place', 'Click where the size shall stand. Hold Shift to measure along the slope'],
  round: ['Click a circle or an arc', 'Click where the size shall stand'], angle: ['Click the first straight edge', 'Click the second edge', 'Click where the angle shall stand'],
  note: ['Click what the arrow points at', 'Click where the note shall stand'], text: ['Click where the text shall start'], axis: ['Click a circle for a centre mark, or the first place of a centre line', 'Click the second place'],
};
const clone = o => structuredClone(o), same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const near = (l, [x, y]) => {                              // [distance, foot] of a point and a line
  const [a, b, c, d] = l, u = c - a, v = d - b, t = Math.min(1, Math.max(0, ((x - a) * u + (y - b) * v) / (u * u + v * v || 1)));
  return [Math.hypot(a + t * u - x, b + t * v - y), [a + t * u, b + t * v]];
};
const inside = ([a, b, c, d], [x, y], m = 0) => x >= a - m && x <= c + m && y >= b - m && y <= d + m;

export function createEditor({ S, el, api, toast, guard, follow, service, V, fit, bar, refresh }) {
  const $ = s => document.querySelector(s);
  // sheets: the changes of every sheet that was touched since the last save. saved: what the server has. options: new texts for title blocks
  const E = { on: false, keys: {}, data: null, state: null, sheets: {}, saved: {}, options: {}, undo: [], redo: [], label: '', sel: null, tool: 'select', dir: 'auto', picks: [], ghost: null, press: null, drag: null, hot: null, spot: null, guide: null };
  let nodes = new Map(), svg = null, over = null, flying = false, again = false, live = null, count_drags = 0;
  const empty = () => ({ changes: {}, added: [] });
  const mine = () => E.sheets[E.data.key] || { ...empty(), ...clone(E.data.change) };
  const item = id => E.state?.items.find(i => i.id === id);
  const view = id => E.data.views.find(v => v.id === id);
  const added = (c, id) => c.added.find(a => a.id === id);
  const own = id => { const c = mine(); return added(c, id) || c.changes[id] || {}; };
  const unit = () => 1 / (V.s * MM);                       // one pixel of the screen, in millimetres on the sheet

  // ------------------------------------------------------------ the list of changes
  const wanted = () => ({ sheets: Object.fromEntries(Object.entries(E.sheets).filter(([k, c]) => !same(c, E.saved[k]))), options: titles() });
  const titles = () => {
    const { parts, ...set } = E.options, p = Object.fromEntries(Object.entries(parts || {}).filter(([, v]) => Object.keys(v).length));
    return Object.keys(p).length ? { ...set, parts: p } : set;
  };
  const dirty = () => { const w = wanted(); return !!(Object.keys(w.sheets).length || Object.keys(w.options).length); };
  const snap = () => ({ page: S.page, sheets: clone(E.sheets), options: clone(E.options) });
  function step(label) { if (label !== E.label) { E.undo.push(snap()); E.redo = []; E.label = label; } }
  /** Every change goes through here. label: steps in a row with the same one are undone together. */
  function change(label, fn) {
    step(label);
    const c = clone(mine());
    fn(c);
    for (const [k, v] of Object.entries(c.changes)) if (!Object.keys(v).length) delete c.changes[k];
    E.sheets[E.data.key] = c;
    render(); bar();
  }
  const set = (id, k, v, plain = '') => change(`${id}.${k}`, c => { const t = added(c, id) || (c.changes[id] ??= {}); if (same(v, plain)) delete t[k]; else t[k] = v; });
  async function travel(from, to) {
    if (!from.length) return;
    to.push(snap());
    const was = from.pop();
    E.sheets = was.sheets; E.options = was.options; E.label = '';
    if (was.page !== S.page) await refresh(was.page); else { await render(); panel(); }
    bar();
  }
  const undo = guard(() => travel(E.undo, E.redo)), redo = guard(() => travel(E.redo, E.undo));
  function remove(id) {
    const i = item(id), v = view(id);
    if (!(i?.may.includes('gone') || v?.gone)) return;
    select(null);
    change('gone' + id, c => { if (added(c, id)) c.added = c.added.filter(a => a.id !== id); else c.changes[id] = { gone: true }; });
  }
  const forget = id => change('forget' + id, c => { delete c.changes[id]; c.added = c.added.filter(a => a.id !== id); });

  // ------------------------------------------------------------ drawing: the server gives the marks, this puts them in place
  async function render() {
    if (flying) { again = true; return flying; }
    flying = (async () => {
      do {
        again = false;
        const key = E.data.key, c = mine();
        try {
          const st = await api(`jobs/${S.job.id}/sheets/${E.data.page}/try`, json({ change: E.ghost ? { ...c, added: [...c.added, E.ghost] } : c, options: titles() }));
          if (E.on && E.data?.key === key) { E.state = st; draw(); }
        } catch (e) { if (!again) toast(e.message); }
      } while (again);
      flying = false;
    })();
    return flying;
  }
  const node = (tag, at = {}, inner = '') => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(at)) n.setAttribute(k, v); if (inner) n.innerHTML = inner; return n; };
  function build() {
    const [W, H] = E.data.size;
    svg = node('svg', { id: 'ink', viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'The sheet that is being changed' });
    svg.append(node('style', {}, E.data.style), node('rect', { width: W, height: H, fill: '#fff' }), node('g', {}, E.data.fixed));
    nodes = new Map();
    for (const v of E.data.views) { const g = node('g', {}, v.svg); svg.append(g); nodes.set('view ' + v.id, { g }); }
    svg.append(node('g', { class: 'marks' }), over = node('g', { class: 'over' }));
    $('#ink')?.remove();
    $('#view').append(svg);
    V.w = W * MM; V.h = H * MM;
  }
  function draw() {
    const H = E.data.size[1], seen = new Set();
    for (const v of E.data.views) {
      const s = E.state.views.find(q => q.id === v.id), g = nodes.get('view ' + v.id).g;
      g.style.display = s ? '' : 'none';
      if (s) g.setAttribute('transform', `translate(${s.shift[0]} ${-s.shift[1]})`);
    }
    for (const i of E.state.items) {
      let n = nodes.get(i.id);
      if (!n) { n = { g: node('g'), svg: '' }; nodes.set(i.id, n); svg.querySelector('.marks').append(n.g); }
      if (n.svg !== i.svg) { n.g.innerHTML = i.svg; n.svg = i.svg; }
      seen.add(i.id);
    }
    for (const [k, n] of nodes) if (!k.startsWith('view ') && !seen.has(k)) { n.g.remove(); nodes.delete(k); }
    if (E.sel && !item(E.sel) && !E.state.views.some(v => v.id === E.sel)) select(null);
    overlay(H); tell();
  }
  const body = id => E.state.views.find(v => v.id === id)?.body;
  function overlay() {
    if (!over || !E.state) return;
    const H = E.data.size[1], u = unit(), out = [];
    const frame = ([a, b, c, d], cls, m = 4 * u) => out.push(node('rect', { class: cls, x: a - m, y: H - d - m, width: c - a + 2 * m, height: d - b + 2 * m }));
    for (const [id, n] of nodes) if (n.svg != null) { n.g.classList.toggle('sel', id === E.sel); n.g.classList.toggle('hot', id === E.hot && id !== E.sel); }
    if (E.sel) { const b = item(E.sel)?.box || body(E.sel); if (b) frame(b, 'frame'); }
    if (E.hot && !item(E.hot) && E.hot !== E.sel && body(E.hot)) frame(body(E.hot), 'frame hot');
    if (E.guide) { const [hor, v] = E.guide, [W] = E.data.size; out.push(node('path', { class: 'guide', d: hor ? `M0 ${H - v}H${W}` : `M${v} 0V${H}` })); }
    const mark = (s, cls) => {
      if (s.circle) return out.push(node('circle', { class: cls + ' ring', cx: s.paper[0], cy: H - s.paper[1], r: s.r }));
      if (s.line) return out.push(node('path', { class: cls + ' ring', d: `M${s.line[0]} ${H - s.line[1]}L${s.line[2]} ${H - s.line[3]}` }));
      const [x, y] = s.paper, r = 5 * u;
      out.push(s.what === 'centre' ? node('circle', { class: cls, cx: x, cy: H - y, r }) : node('rect', { class: cls, x: x - r, y: H - y - r, width: 2 * r, height: 2 * r }));
    };
    E.picks.forEach(s => mark(s, 'spot fixed'));
    if (E.spot) mark(E.spot, 'spot');
    over.replaceChildren(...out);
  }

  // ------------------------------------------------------------ what is under the pointer
  const at = e => { const b = $('#view').getBoundingClientRect(), u = unit(); return [(e.clientX - b.left - V.x) * u, E.data.size[1] - (e.clientY - b.top - V.y) * u]; };
  function hit(p) {
    const t = 5 * unit();
    let best = null, least = Infinity;
    for (const i of E.state.items) {
      let d = Infinity;
      if (i.boxes) {
        for (const b of i.boxes) if (inside(b, p, t)) d = Math.min(d, inside(b, p) ? 0 : t / 2);
        for (const l of i.lines) { const [q] = near(l, p); if (q < t) d = Math.min(d, t + q); }      // words before lines
      } else if (inside(i.box, p)) d = 3 * t;
      if (i.id === E.sel) d -= t / 4;
      if (d < least) { least = d; best = i.id; }
    }
    if (best) return best;
    const v = E.state.views.filter(q => inside(q.body, p, 1)).sort((a, b) => (a.body[2] - a.body[0]) * (a.body[3] - a.body[1]) - (b.body[2] - b.body[0]) * (b.body[3] - b.body[1]))[0];
    return v?.id || null;
  }
  const origin = id => { const v = view(id), s = E.state.views.find(q => q.id === id).shift; return [v.origin[0] + s[0], v.origin[1] + s[1]]; };
  /** The place on the part that the pointer catches. want: point, circle, line, any */
  function catches(p, want, skip = '') {
    const u = unit();
    let best = null, least = 11 * u;
    for (const q of E.state.views) {
      const v = view(q.id), P = v.places;
      if (!P || !inside(q.body, p, 12 * u) || want !== 'any' && !v.sizes) continue;
      const [ox, oy] = origin(v.id), s = v.scale, paper = (x, y) => [ox + x * s, oy + y * s];
      const take = (d, got) => { if (d < least) { least = d; best = { view: v.id, ...got }; } };
      if (want !== 'circle' && want !== 'line') for (const [x, y, what] of P.points) if (what !== skip) { const c = paper(x, y); take(Math.hypot(c[0] - p[0], c[1] - p[1]) + (what === 'middle' ? 2 * u : 0), { at: [x, y], what, paper: c }); }
      if (best?.at && want !== 'any') continue;
      if (want !== 'line') for (const [x, y, r, a0, a1] of P.circles) {
        const c = paper(x, y), deg = Math.atan2(p[1] - c[1], p[0] - c[0]) * 180 / Math.PI, d = Math.abs(Math.hypot(p[0] - c[0], p[1] - c[1]) - r * s);
        if (((deg - a0) % 360 + 360) % 360 <= a1 - a0) take(d + 3 * u, { circle: [x, y, r], full: a1 - a0 > 359, paper: c, r: r * s, on: [x + r * Math.cos(deg * Math.PI / 180), y + r * Math.sin(deg * Math.PI / 180)] });
      }
      if (want !== 'circle') for (const l of P.lines) { const w = [...paper(l[0], l[1]), ...paper(l[2], l[3])], [d, f] = near(w, p); take(d + 3 * u, { line: w, own: l, on: [(f[0] - ox) / s, (f[1] - oy) / s] }); }
    }
    return best;
  }

  // ------------------------------------------------------------ adding things: pick places, then the new thing follows the pointer
  const say = t => { const b = $('#edit-tip'); b.textContent = t; b.hidden = !t; };
  const tip = () => say(TIPS[E.tool]?.[E.ghost ? TIPS[E.tool].length - 1 : E.picks.length] || '');
  function use(name) {
    if (['size', 'round', 'angle', 'axis'].includes(name) && !E.data.views.some(v => v.sizes)) return toast('Sizes and centre lines can be added on the sheets of single parts. This sheet shows several parts together, so an edge can end where another part begins.');
    E.tool = name; E.picks = []; E.spot = E.hot = null;
    if (E.ghost) { E.ghost = null; render(); }
    if (name !== 'select') select(null, false);
    for (const b of document.querySelectorAll('#edit-tools button')) b.setAttribute('aria-pressed', String(b.dataset.tool === name));
    $('#view').classList.toggle('aim', name !== 'select');
    tip(); overlay(); panel();
  }
  const fresh = () => 'new:' + (Math.max(0, ...mine().added.map(a => +a.id.slice(4) || 0)) + 1);
  /** The new thing with its number or words at p. */
  function placed(p, along) {
    const [a, b] = E.picks, id = fresh(), sub = (q, r) => [q[0] - r[0], q[1] - r[1]], mm = q => q.map(n => +n.toFixed(3));
    if (E.tool === 'round') return { id, kind: 'round', view: a.view, at: a.circle.slice(0, 2), radius: a.circle[2], as: a.full ? 'dia' : 'rad', g: mm(sub(p, a.paper)) };
    if (E.tool === 'note') return { id, kind: 'note', view: a.view, at: a.at, g: mm(sub(p, a.paper)), lines: ['NOTE'] };
    if (E.tool === 'angle') return { id, kind: 'angle', view: a.view, lines: [a.own, b.own], c: mm(sub(p, a.corner)) };
    const [x0, y0] = a.paper, [x1, y1] = b.paper, L = Math.hypot(x1 - x0, y1 - y0);
    const out = (v, q, r) => Math.max(0, Math.min(q, r) - v, v - Math.max(q, r));
    let dir = along ? 'a' : E.dir;
    if (dir === 'auto') dir = Math.abs(x1 - x0) < 0.02 ? 'v' : Math.abs(y1 - y0) < 0.02 ? 'h' : out(p[1], y0, y1) >= out(p[0], x0, x1) ? 'h' : 'v';
    const base = { id, view: a.view, p: a.at, r: b.at };
    if (dir === 'a') { const off = (-(p[0] - x0) * (y1 - y0) + (p[1] - y0) * (x1 - x0)) / L; return { ...base, kind: 'aligned', off: +(Math.sign(off || 1) * Math.max(3, Math.abs(off))).toFixed(3), c: 0 }; }
    return { ...base, kind: 'linear', dir, off: +(dir === 'h' ? p[1] - y0 : p[0] - x0).toFixed(3), c: 0 };
  }
  function commit(a) {
    E.ghost = null;
    change('add' + a.id, c => { c.added.push(a); });
    use('select');
    render().then(() => { select(a.id); if (a.lines && a.kind !== 'angle') { const t = $('#edit textarea'); t?.focus(); t?.select(); } });
  }
  function aim(p, e) {                                     // the pointer moves while a tool is in use
    const full = { size: 2, round: 1, angle: 2, note: 1, axis: 2, text: 0 }[E.tool];
    E.spot = null;
    if (E.picks.length === full && full && E.tool !== 'axis') { E.ghost = placed(p, e.shiftKey); render(); } else if (E.tool !== 'text') E.spot = spot(p);
    overlay();
  }
  function spot(p) {
    if (E.tool === 'size') return catches(p, 'point') || (E.picks.length ? null : catches(p, 'line'));
    if (E.tool === 'axis') return catches(p, 'point', 'side of a circle') || (E.picks.length ? null : catches(p, 'circle'));
    return catches(p, { round: 'circle', angle: 'line', note: 'any' }[E.tool]);
  }
  function click(p, e) {                                   // a click while a tool is in use
    if (E.ghost) return commit(placed(p, e.shiftKey));
    if (E.tool === 'text') return commit({ id: fresh(), kind: 'text', view: '', at: p.map(v => +v.toFixed(3)), lines: ['TEXT'] });
    let s = spot(p);
    if (E.tool === 'note') {                               // an arrow may point at any place of a view: on a surface it ends with a dot
      const v = s?.view || E.state.views.find(q => inside(q.body, p, 1))?.id;
      if (!v) return toast('The arrow of a note points at a view. Use Text for words without an arrow.');
      const [ox, oy] = origin(v), k = view(v).scale, q = s?.on || s?.at || [(p[0] - ox) / k, (p[1] - oy) / k];
      s = { view: v, at: q, what: 'place', paper: [ox + q[0] * k, oy + q[1] * k] };
    }
    if (!s) return toast(TIPS[E.tool][E.picks.length] + '. Zoom in when they lie close together.');
    if (E.picks[0] && E.picks[0].view !== s.view) return toast('Both places have to be in the same view.');
    if (E.tool === 'size' && s.line) {
      const [a, b, c, d] = s.own, w = s.line;
      E.picks = [{ view: s.view, at: [a, b], what: 'corner', paper: [w[0], w[1]] }, { view: s.view, at: [c, d], what: 'corner', paper: [w[2], w[3]] }];
    } else if (E.tool === 'axis' && s.circle) return commit({ id: fresh(), kind: 'cross', view: s.view, at: s.circle.slice(0, 2), radius: s.circle[2] });
    else {
      if (E.picks[0] && same(E.picks[0].at || E.picks[0].own, s.at || s.own)) return toast('Click another place.');
      E.picks.push(s);
    }
    if (E.tool === 'axis' && E.picks.length === 2) return commit({ id: fresh(), kind: 'axis', view: s.view, p: E.picks[0].at, r: E.picks[1].at });
    if (E.tool === 'angle' && E.picks.length === 2) {
      const [[a, b, c, d], [f, g, h, i]] = E.picks.map(q => q.line), det = (c - a) * (i - g) - (d - b) * (h - f);
      if (Math.abs(det) < 1e-4 * Math.hypot(c - a, d - b) * Math.hypot(h - f, i - g)) { E.picks.pop(); return toast('These two edges are parallel. Measure their distance with Dimension.'); }
      const t = ((f - a) * (i - g) - (g - b) * (h - f)) / det;
      E.picks[0].corner = [a + t * (c - a), b + t * (d - b)];
    }
    tip(); overlay();
  }

  // ------------------------------------------------------------ moving things
  /** An entry of `added` after it was dragged by d. */
  function shifted(a, [dx, dy]) {
    const add = (q, d) => q.map((v, k) => +(v + d[k]).toFixed(3)), r = v => +v.toFixed(3);
    if (a.kind === 'linear') return { ...a, off: r(a.off + (a.dir === 'h' ? dy : dx)), c: r(a.c + (a.dir === 'h' ? dx : dy)) };
    if (a.kind === 'aligned') { const L = Math.hypot(a.r[0] - a.p[0], a.r[1] - a.p[1]), ux = (a.r[0] - a.p[0]) / L, uy = (a.r[1] - a.p[1]) / L; return { ...a, off: r(a.off - dx * uy + dy * ux), c: r(a.c + dx * ux + dy * uy) }; }
    const k = { round: 'g', note: 'g', angle: 'c', text: 'at' }[a.kind];
    return k ? { ...a, [k]: add(a[k], [dx, dy]) } : a;
  }
  const movable = id => item(id)?.may.includes('move') || !!view(id);
  const start = id => ({ id, entry: added(mine(), id), from: item(id)?.went || mine().changes[id]?.move || [0, 0], lane: item(id)?.lane });
  function shove(g, d, label) {
    const way = view(g.id)?.way;
    if (way === 'x') d = [d[0], 0];
    if (way === 'y') d = [0, d[1]];
    change(label, c => {
      if (g.entry) c.added = c.added.map(a => a.id === g.id ? shifted(g.entry, d) : a);
      else (c.changes[g.id] ??= {}).move = [+(g.from[0] + d[0]).toFixed(3), +(g.from[1] + d[1]).toFixed(3)];
    });
  }
  function drag(p, e) {
    const g = E.drag;
    let d = [p[0] - g.p[0], p[1] - g.p[1]];
    E.guide = null;
    if (g.lane && !e.altKey) {                             // dimension lines like to stand in line
      const [hor, v] = g.lane, k = hor ? 1 : 0, now = v + d[k];
      const to = E.state.items.filter(i => i.lane && i.id !== g.id && i.lane[0] === hor).map(i => i.lane[1]).sort((a, b) => Math.abs(a - now) - Math.abs(b - now))[0];
      if (to != null && Math.abs(to - now) < 5 * unit()) { d = [...d]; d[k] = to - v; E.guide = [hor, to]; }
    }
    shove(g, d, g.label);
  }

  // ------------------------------------------------------------ pointer and keys. True means that the page need not do anything
  function down(e) {
    if (!E.state || e.button) return false;
    const p = at(e), h = E.tool === 'select' ? hit(p) : null;
    E.press = { x: e.clientX, y: e.clientY, p, h, take: !!h && movable(h) && (!!item(h) || h === E.sel) };
    return E.press.take;
  }
  function move(e, held) {
    if (!E.state) return false;
    const p = at(e), w = E.press;
    if (E.drag) { drag(p, e); return true; }
    if (!held) {
      if (E.tool !== 'select') aim(p, e);
      else { const h = hit(p); if (h !== E.hot) { E.hot = h; overlay(); } $('#view').style.cursor = !h ? '' : movable(h) && (item(h) || h === E.sel) ? 'move' : 'pointer'; }
      return false;
    }
    if (w?.take && Math.hypot(e.clientX - w.x, e.clientY - w.y) > 3) { select(w.h); E.drag = { ...start(w.h), p: w.p, label: 'drag' + ++count_drags }; drag(p, e); }
    return !!w?.take;
  }
  function up(e) {
    const w = E.press;
    E.press = null;
    if (E.drag) { E.drag = E.guide = null; overlay(); panel(); return true; }
    if (w && e.type === 'pointerup' && Math.hypot(e.clientX - w.x, e.clientY - w.y) <= 4) { if (E.tool === 'select') select(w.h); else click(at(e), e); }
    return !!w?.take;
  }
  function key(e) {
    const typing = /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) && !/radio|checkbox/.test(e.target.type), cmd = e.ctrlKey || e.metaKey, k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    if (cmd && k === 's') { e.preventDefault(); save(); return true; }
    if (typing) { if (k === 'Escape') e.target.blur(); return true; }
    if (cmd) { if (k === 'z' || k === 'y') { e.preventDefault(); (k === 'y' || e.shiftKey ? redo : undo)(); } return true; }
    if (k === 'Escape') { if (E.drag) return true; if (E.ghost || E.picks.length) use(E.tool); else if (E.tool !== 'select') use('select'); else select(null); return true; }
    if ((k === 'Delete' || k === 'Backspace') && E.sel) { e.preventDefault(); remove(E.sel); return true; }
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[k];
    if (d) { e.preventDefault(); if (E.sel && movable(E.sel)) { const n = e.shiftKey ? 5 : 0.5; shove(start(E.sel), d.map(v => v * n), 'nudge' + E.sel); } return true; }
    const t = !e.altKey && !e.target.closest('button, summary, a') && TOOLS.find(q => q[2].toLowerCase() === k);
    if (t) { use(t[0]); return true; }
    return false;
  }
  function select(id, redraw = true) {
    if (id !== E.sel) E.label = '';
    E.sel = id;
    if (redraw) { overlay(); panel(); }
  }

  // ------------------------------------------------------------ the panel on the right
  const field = (label, value, oninput, more = {}) => {
    const { half, list, ...rest } = more, id = 'e-' + label.replace(/\W+/g, '-').toLowerCase();
    const inp = el('input', { id, type: 'text', maxLength: 60, value, oninput: e => oninput(e.target.value), autocomplete: 'off', ...rest });
    if (list) inp.setAttribute('list', list);
    return el('div', { class: 'field' + (half ? ' half' : '') }, el('label', { htmlFor: id }, label), inp);
  };
  const pick = (label, value, of, onchange, more = {}) => {
    const id = 'e-' + label.replace(/\W+/g, '-').toLowerCase();
    return el('div', { class: 'field' + (more.half ? ' half' : '') }, el('label', { htmlFor: id }, label), el('select', { id, onchange: e => onchange(e.target.value) }, ...of.map(([v, t]) => el('option', { value: v, selected: v === value }, t))));
  };
  const button = (text, onclick, cls = 'btn quiet') => el('button', { type: 'button', class: cls, onclick }, text);
  const upper = t => t[0].toUpperCase() + t.slice(1);
  const hint = t => el('p', { class: 'hint' }, t);
  function words(value, oninput, rows = 4) {               // a text field with buttons for the signs that a keyboard lacks
    const t = el('textarea', { rows, value, spellcheck: false, 'aria-label': 'Text', oninput: e => oninput(e.target.value.split('\n')) });
    return [el('div', { class: 'signs', role: 'group', 'aria-label': 'Insert a sign' }, ...SIGNS.map(c => el('button', { type: 'button', onclick: () => { t.setRangeText(c, t.selectionStart, t.selectionEnd, 'end'); t.focus(); t.dispatchEvent(new Event('input')); } }, c))), t];
  }
  const isNew = id => !!added(mine(), id);
  function feet(id, off = 'Take it off the sheet') {       // what can be done with every selected thing
    const c = mine().changes[id], i = item(id);
    return el('div', { class: 'acts' }, (i?.may.includes('gone') || view(id)?.gone) && button(off, () => remove(id)),
      !isNew(id) && c && button('As it was drawn', () => { change('reset' + id, q => { delete q.changes[id]; }); panel(); }));
  }
  const kindOf = i => added(mine(), i.id)?.kind || i.kind;
  const FORMS = {
    size: i => {
      const t = own(i.id), brackets = !i.new && i.text.startsWith('(') && i.text.endsWith(')');
      const put = k => v => set(i.id, k, v.trim());
      return [el('h3', {}, upper(i.name)), el('div', { class: 'fields' }, field('Before the number', t.before || '', put('before'), { half: true, placeholder: '2X', maxLength: 40 }), field('After it', t.after || '', put('after'), { half: true, placeholder: 'TYP', maxLength: 40 }),
        field('Tolerance', t.tol || '', put('tol'), { placeholder: kindOf(i) === 'angle' ? '±0.5' : '±0.1   +0.1/-0.05   H7', maxLength: 40 }),
        el('label', { class: 'switch' }, el('input', { type: 'checkbox', checked: t.ref ?? brackets, onchange: e => set(i.id, 'ref', e.target.checked, brackets) }), el('i'), el('span', {}, 'Reference size, in brackets', el('small', {}, 'For information only, not to be checked')))),
        hint('The number is measured on the model, so it cannot be typed. A tolerance that you type here counts as approved by you.'), feet(i.id)];
    },
    note: i => {
      const t = own(i.id), size = i.words.join(' ').match(/\d/) && !i.new;
      if (!i.may.includes('lines')) return [el('h3', {}, upper(i.name)), hint('Drag it where it is easier to read.'), feet(i.id)];
      return [el('h3', {}, i.new ? 'Your text' : 'Note'), ...words((t.lines || i.text).join('\n'), v => i.new ? set(i.id, 'lines', v, null) : set(i.id, 'lines', v, i.words)),
        size && hint('The model gave these numbers. If you type others, the checks will say so.'), feet(i.id)];
    },
    notes: i => [el('h3', {}, 'Notes, one per line'), ...words((mine().changes[i.id]?.lines || i.text).join('\n'), v => set(i.id, 'lines', v, i.words), 9), hint('The numbers in front are added by themselves.'), feet(i.id)],
    revisions: i => {
      const rows = () => clone(mine().changes[i.id]?.rows || i.text), put = (label, r) => change(label, c => { c.changes[i.id] = { rows: r }; });
      const next = r => /^[A-Y]$/.test(r) ? String.fromCharCode(r.charCodeAt(0) + 1) : /^\d+$/.test(r) ? String(+r + 1).padStart(r.length, '0') : '';
      const cell = (r, k, name, w) => el('input', { type: 'text', class: w, value: rows()[r][k], 'aria-label': `${name}, row ${r + 1}`, placeholder: name, maxLength: 60, oninput: e => { const q = rows(); q[r][k] = e.target.value; put(`rev${r}.${k}`, q); } });
      return [el('h3', {}, 'Revisions'), ...rows().map((_, r) => el('div', { class: 'rev' }, cell(r, 0, 'Rev', 'short'), cell(r, 1, 'What has changed', ''), cell(r, 2, 'Date', 'date'), cell(r, 3, 'By', 'short'),
        rows().length > 1 && el('button', { type: 'button', class: 'x', title: 'Remove this row', 'aria-label': `Remove row ${r + 1}`, onclick: () => { put('revgone' + r, rows().filter((_, k) => k !== r)); panel(); } }, '×'))),
        el('div', { class: 'acts' }, button('Add a revision', () => { const q = rows(), l = q.at(-1), d = new Date(); put('revnew' + q.length, [...q, [next(l[0]), '', `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`, l[3]]]); panel(); [...document.querySelectorAll('#edit .rev')].at(-1).children[1].focus(); })),
        hint('The last row gives the revision in the title block of this sheet.'), feet(i.id)];
    },
    title: () => {
      const T = E.data.title, val = k => E.options[k] ?? T.set[k] ?? '', put = k => v => { step('title.' + k); if (v === (T.set[k] ?? '')) delete E.options[k]; else E.options[k] = v; render(); bar(); };
      const of = p => [['name', 'Title'], ['material', 'Material'], ['finish', 'Finish']].map(([k, t]) => field(t, E.options.parts?.[p.id]?.[k] ?? p[k], part(p, k), k === 'material' ? { list: 'materials' } : {}));
      const tol = val('general_tolerance');
      return [el('h3', {}, 'Title block'), T.part && el('div', { class: 'fields' }, ...of(T.part)), el('h3', {}, 'On every sheet of the set'),
        el('div', { class: 'fields' }, field('Company', val('company'), put('company')), field('Project', val('project'), put('project')), field('Drawn by', val('drawn_by'), put('drawn_by'), { half: true }), field('Checked by', val('checked_by'), put('checked_by'), { half: true }),
          field('Approved by', val('approved_by'), put('approved_by'), { half: true }), field('Date', val('date'), put('date'), { half: true, placeholder: 'As drawn' }), field('Revision', val('revision'), put('revision'), { half: true }), field('Surface texture', val('surface_finish'), put('surface_finish'), { half: true, placeholder: 'Ra 3.2' }),
          pick('General tolerance', tol, [['', 'Not given'], ['f', 'ISO 2768-f, fine'], ['m', 'ISO 2768-m, medium'], ['c', 'ISO 2768-c, coarse'], ['v', 'ISO 2768-v, very coarse'], ...(['', 'f', 'm', 'c', 'v'].includes(tol) ? [] : [[tol, tol]])], put('general_tolerance')))];
    },
    parts: () => [el('h3', {}, 'Parts list'), hint('What you change here also changes the title blocks. Item numbers and quantities come from the assembly.'),
      el('div', { class: 'list' }, ...E.data.parts.map(p => el('div', { class: 'part' }, el('b', {}, String(p.item)), ...[['name', 'Name'], ['material', 'Material']].map(([k, t]) => {
        const inp = el('input', { type: 'text', value: E.options.parts?.[p.id]?.[k] ?? p[k], placeholder: p.kind === 'buy' && k === 'material' ? 'PURCHASED' : t, 'aria-label': `${t} of item ${p.item}`, maxLength: 60, oninput: e => part(p, k)(e.target.value) });
        if (k === 'material') inp.setAttribute('list', 'materials');
        return inp;
      }))))],
    other: i => [el('h3', {}, upper(i.name)), hint({ datum: 'It slides along its edge, and its stem gets longer or shorter.', axis: 'It belongs to the shape that it runs through, so it cannot be moved.', balloon: 'Drag the number. The dot stays on its part.', block: 'Drag the table where it is out of the way.' }[i.kind] || 'Drag it where it is easier to read.'), feet(i.id)],
  };
  const part = (p, k) => v => {
    step(`part.${p.id}.${k}`);
    const o = (E.options.parts ??= {})[p.id] ??= {};
    if (v.trim().toUpperCase() === (p[k] || '').toUpperCase()) delete o[k]; else o[k] = v;
    render(); bar();
  };
  function form(i) {
    const k = kindOf(i);
    return (SIZES.includes(k) ? FORMS.size : k === 'text' ? FORMS.note : FORMS[k] || FORMS.other)(i);
  }
  const viewForm = v => [el('h3', {}, v.title), hint({ x: 'It stays in line with the front view, so it moves to the left and right only.', y: 'It stays in line with the front view, so it moves up and down only.' }[v.way]
    || (v.id === 'front' && E.data.views.some(q => q.way !== 'xy') ? 'Drag it. The views that are lined up with it come along.' : 'Drag it, or use the arrow keys.')), feet(v.id)];

  // -------- views and scale: this needs the model, so the sheet is drawn again
  const P = { open: false, of: '', plan: {} };
  function planForm() {
    const d = E.data, now = S.job.result.sheets[S.page];
    if (!d.plan || !d.title.part) return null;
    if (P.of !== d.key + now.scale + S.job.result.stamp) { P.of = d.key + now.scale + S.job.result.stamp; P.plan = {}; }
    const val = (k, plain) => k in P.plan ? P.plan[k] : d.overrides[k] ?? plain, put = (k, v) => { P.plan[k] = v; panel(); };
    const all = [['top', 'Top'], ['bottom', 'Bottom'], ['left', 'Left'], ['right', 'Right'], ['back', 'Back']], shown = val('views', null) || d.plan.views, auto = !val('views', null);
    const cut = val('section', undefined), mode = cut === false ? 'none' : cut ? 'cut' : 'auto', looks = { front: 2, back: 2, top: 1, bottom: 1, left: 0, right: 0 }, box = d.plan.box;
    const range = cut ? [box[looks[cut.view] ?? 0], box[(looks[cut.view] ?? 0) + 3]] : [];
    return el('details', { class: 'plan', open: P.open, ontoggle: e => { P.open = e.target.open; } }, el('summary', {}, 'Views and scale'), el('div', { class: 'fields' },
      el('fieldset', { class: 'field' }, el('legend', {}, 'Views next to the front view'), el('div', { class: 'ticks' }, el('label', { class: 'tick' }, el('input', { type: 'checkbox', checked: auto, onchange: e => put('views', e.target.checked ? null : shown.filter(q => q !== 'front')) }), 'Automatic'),
        ...all.map(([k, t]) => el('label', { class: 'tick' }, el('input', { type: 'checkbox', checked: shown.includes(k), disabled: auto, onchange: e => put('views', all.map(q => q[0]).filter(q => q === k ? e.target.checked : shown.includes(q))) }), t)))),
      pick('Scale', val('scale', null) || '', [['', `Automatic (now ${now.scale})`], ...S.meta.scales.map(s => [s, s])], v => put('scale', v || null)),
      pick('Side that faces you', val('front', null) || '', [['', 'Automatic'], ...['+x', '-x', '+y', '-y', '+z', '-z'].map(a => [a, `${a.toUpperCase()} of the model`])], v => { P.plan.up = null; put('front', v || null); }),
      pick('Section', mode, [['auto', 'Automatic'], ['none', 'No section'], ['cut', 'Cut at a place that I choose']], v => put('section', v === 'none' ? false : v === 'auto' ? null : { view: shown.find(q => q !== 'front') || 'front', at: +((box[looks[shown.find(q => q !== 'front') || 'front']] + box[looks[shown.find(q => q !== 'front') || 'front'] + 3]) / 2).toFixed(3) })),
      mode === 'cut' && pick('Which view is cut', cut.view || 'front', ['front', ...all.map(q => q[0])].map(q => [q, upper(q)]), v => put('section', { view: v, at: +((box[looks[v]] + box[looks[v] + 3]) / 2).toFixed(3) }), { half: true }),
      mode === 'cut' && field('Where, in mm', String(cut.at), v => { P.plan.section = { ...cut, at: parseFloat(v) }; }, { half: true, inputMode: 'decimal' }),
      mode === 'cut' && hint(`Between ${+range[0].toFixed(3)} and ${+range[1].toFixed(3)}, along the direction in which this view looks.`),
      el('div', { class: 'acts' }, button('Draw this sheet again', redrawn, 'btn main')), hint('The model is drawn anew with these views. What you changed by hand is put back where it still belongs.')));
  }
  const redrawn = guard(async () => {
    if (P.plan.section && !Number.isFinite(P.plan.section.at)) throw new Error('Where shall the cut be? Enter a number in millimetres.');
    if (!Object.keys(P.plan).length) throw new Error('Nothing has been changed here yet.');
    const plan = clone(P.plan);
    if (dirty() && !await save()) return;
    S.job = await api(`jobs/${S.job.id}/sheets/${E.data.page}/plan`, json({ plan }));
    P.of = '';
    await follow();
  });

  function overview() {
    const names = Object.fromEntries(E.data.views.map(v => [v.id, v.title])), by = new Map();
    for (const i of E.state.items) if (i.kind !== 'axis') by.set(i.view, [...(by.get(i.view) || []), i]);
    const list = el('select', { 'aria-label': 'Choose something on the sheet', onchange: e => e.target.value && select(e.target.value) }, el('option', { value: '' }, 'Or choose it from a list'),
      ...E.data.views.filter(v => body(v.id)).map(v => el('option', { value: v.id }, v.title)), ...[...by].map(([v, q]) => el('optgroup', { label: names[v] || 'Sheet' }, ...q.map(i => el('option', { value: i.id }, i.name)))));
    return [el('h3', {}, 'Change this sheet'), el('p', {}, 'Click something on the sheet to reword it or take it off, and drag it to move it. The buttons above the sheet add new things.'),
      list, el('div', { class: 'acts' }, button('Title block', () => select('title')), item('revisions') && button('Revisions', () => select('revisions')), item('notes') && button('Notes', () => select('notes')), item('parts') && button('Parts list', () => select('parts'))), planForm()];
  }
  function panel() {
    if (!E.on || !E.state) return;
    const i = item(E.sel), v = !i && view(E.sel);
    const dirs = E.tool === 'size' && el('div', { class: 'seg small', role: 'group', 'aria-label': 'Direction' }, ...[['auto', 'Auto'], ['h', 'Level'], ['v', 'Upright'], ['a', 'Slope']].map(([k, t]) => el('label', {}, el('input', { type: 'radio', name: 'e-dir', checked: E.dir === k, onchange: () => { E.dir = k; } }), el('span', {}, t))));
    const top = E.tool !== 'select' ? [el('h3', {}, TOOLS.find(t => t[0] === E.tool)[1]), dirs, hint('Esc ends it.')] : i || v ? [button('‹ Whole sheet', () => select(null), 'link'), ...(i ? form(i) : viewForm(v))] : overview();
    live = el('div', { class: 'live', 'aria-live': 'polite' });
    $('#edit').replaceChildren(...top.filter(Boolean), live);
    tell();
  }
  function tell() {                                        // the part of the panel that changes with every step, also while somebody types
    if (!live || !E.state) return;
    const st = E.state, ghost = E.ghost?.id, wrong = st.lost.filter(q => q.id === E.sel && q.id !== ghost), lost = st.lost.filter(q => q.id !== E.sel && q.id !== ghost), late = st.lost.find(q => q.id === ghost);
    if (E.ghost) say(late ? late.text.replace(/^.*?: /, '').replace(/^./, c => c.toUpperCase()) : TIPS[E.tool].at(-1));
    const f = st.findings.filter(q => q.rule !== 'edit-lost'), errors = f.filter(q => q.level === 'error').length;
    live.replaceChildren(...[
      ...wrong.map(q => el('p', { class: 'wrong' }, upper(q.text.replace(/^a change of [^:]*: /, '')))),
      ...(lost.length ? [el('h3', {}, 'Found no place any more'), el('ul', { class: 'back' }, ...lost.map(q => el('li', {}, el('span', {}, upper(q.text)), button('Forget it', () => { forget(q.id); }, 'link'))))] : []),
      ...(st.gone.length && !E.sel ? [el('h3', {}, 'Taken off'), el('ul', { class: 'back' }, ...st.gone.map(q => el('li', {}, el('span', {}, upper(q.name)), button('Put it back', () => forget(q.id), 'link'))))] : []),
      el('div', { class: 'verdict ' + (errors ? 'bad' : 'ok') }, el('b', {}, errors ? count(errors, 'error') : 'No errors'), el('span', {}, `on this sheet, ${count(f.length - errors, 'warning')}`)),
      f.length ? el('ul', {}, ...f.map(q => el('li', { class: q.level }, el('b', {}, q.rule.replaceAll('-', ' ')), q.message))) : null,
      !E.sel && E.tool === 'select' && !same(mine(), empty()) ? button('Undo all changes on this sheet', () => { change('clear' + Date.now(), c => { c.changes = {}; c.added = []; }); panel(); }, 'link') : null,
    ].filter(Boolean));
  }

  // ------------------------------------------------------------ coming, saving, leaving
  async function open() {                                  // the sheet S.page
    const page = S.job.result.sheets[S.page].page;
    const d = await api(`jobs/${S.job.id}/sheets/${page}`);
    if (!E.on || S.job.result.sheets[S.page].page !== page) return;
    d.change = { ...empty(), ...d.change };
    E.data = d; E.state = d.state; E.sel = null; E.picks = []; E.ghost = E.drag = E.spot = E.hot = null; E.label = '';
    E.saved[d.key] = d.change; E.keys[S.page] = d.key;
    build(); fit(); draw(); use('select'); mark();
    if (E.sheets[d.key] || Object.keys(titles()).length) await render();
  }
  const enter = guard(async () => {
    E.on = true; E.keys = {}; E.sheets = {}; E.saved = {}; E.options = {}; E.undo = []; E.redo = [];
    $('#sheets').classList.add('editing', 'wide');
    $('#sheets').classList.toggle('old', !S.job.editable);
    if (S.job.editable) return refresh(S.page);
    E.data = null;
    $('#edit').replaceChildren(service.old('the editor'));
    bar(); fit();
  });
  /** Out of the editor. False when there are changes that somebody wants to keep. */
  function leave() {
    if (!E.on) return true;
    if (dirty() && !confirm('Leave the editor and lose what you have not saved?')) return false;
    E.on = false; E.data = E.state = live = null; say(''); mark();
    $('#ink')?.remove(); $('#view').classList.remove('aim'); $('#view').style.cursor = '';
    $('#sheets').classList.remove('editing', 'old');
    if (!$('#sheets').hidden) refresh(S.page);
    return true;
  }
  const save = guard(async () => {
    if (!dirty()) return true;
    $('#edit-save')?.setAttribute('disabled', '');
    try {
      const w = wanted();
      S.job = await api(`jobs/${S.job.id}/edits`, json(w));
      S.ready = null;                                      // the form with the options has to be filled in again
      E.sheets = {}; E.options = {}; E.undo = []; E.redo = [];
      await refresh(S.page);
      toast('Saved. The PDF, DXF and ZIP files have your changes.');
      return true;
    } finally { bar(); }
  });
  /** The small pictures say which sheets have changes that are not saved yet. */
  const mark = () => { const w = wanted().sheets; document.querySelectorAll('.thumb').forEach((t, i) => t.classList.toggle('waits', E.on && E.keys[i] in w)); };
  const actions = () => !S.job.editable ? [button('Back', leave)] : (mark(), [
    el('button', { type: 'button', class: 'btn quiet', disabled: !E.undo.length, title: 'Undo (Ctrl or Cmd + Z)', onclick: undo }, 'Undo'), el('button', { type: 'button', class: 'btn quiet', disabled: !E.redo.length, title: 'Do it again (Shift + Ctrl or Cmd + Z)', onclick: redo }, 'Redo'),
    button(dirty() ? 'Discard' : 'Done', leave), el('button', { type: 'button', id: 'edit-save', class: 'btn main', disabled: !dirty(), title: 'Save (Ctrl or Cmd + S)', onclick: save }, 'Save changes')]);

  $('#edit-tools').replaceChildren(...TOOLS.map(([id, name, k, d]) => {
    const b = el('button', { type: 'button', title: `${name} (${k})`, data: { tool: id }, 'aria-pressed': String(id === 'select'), onclick: () => use(id) }, el('span', {}, name));
    b.prepend(node('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, `<path d="${d}"/>`));
    return b;
  }));
  $('#view').addEventListener('pointerleave', () => { if (E.on && E.state && !E.drag) { E.hot = E.spot = null; overlay(); } });
  addEventListener('beforeunload', e => { if (E.on && dirty()) e.preventDefault(); });
  const turn = () => { me.opened = guard(open)(); };
  const me = { opened: null, enter, leave, turn, save, actions, down, move, up, key, scaled: overlay, get on() { return E.on; }, get unsaved() { return E.on && dirty(); }, get ready() { return E.on && !!S.job?.editable; } };
  return me;
}
