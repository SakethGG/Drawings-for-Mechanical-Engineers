// The CAD Viewer: look at any CAD file, hide and move its parts, pull it apart. Nothing is drawn or changed by that.
import { count } from './service.js';

const ICON = {
  look: '<path d="M5 3v13l3.6-3.3L11 18l2.4-1-2.3-5.1H16z"/>',
  move: '<path d="M11 2v18M2 11h18M8 5l3-3 3 3M8 17l3 3 3-3M5 8l-3 3 3 3M17 8l3 3-3 3"/>',
  turn: '<path d="M18.5 8A8 8 0 1 0 19 12M19 3v5h-5"/>',
  hide: '<path d="M2 11s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6zM4 19 18 3"/>',
  only: '<path d="M7 7h8v8H7zM3 6V3h3M16 3h3v3M19 16v3h-3M6 19H3v-3"/>',
  all: '<path d="M2 11s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6z"/><circle cx="11" cy="11" r="2.6"/>',
  undo: '<path d="M7 4 3 8l4 4M3 8h10a5 5 0 0 1 0 10H8"/>',
  back: '<path d="M4 20h14M11 3v11M7 10l4 4 4-4"/>',
};
const icon = k => `<svg viewBox="0 0 22 22" aria-hidden="true">${ICON[k]}</svg>`;
const MAC = /Mac|iP/.test(navigator.platform);

export function createCad({ S, el, api, guard }) {
  const $ = s => document.querySelector(s);
  let bench = null, shown = '', data = null, parts = {}, rows = [], top = null, past = [];

  // ------------------------------------------------------------ what can be done
  const chosen = () => [...bench.sel];
  const step = fn => () => { remember(); fn(); mark(); };
  const remember = () => { past.push(bench.state()); if (past.length > 200) past.shift(); };
  const hide = step(() => bench.hide(chosen()));
  const only = step(() => { const keep = new Set(bench.sel); bench.hide([...bench.items.keys()].filter(n => !keep.has(n))); bench.hide(keep, false); });
  const all = step(() => bench.hide([...bench.hidden], false));
  const back = step(() => bench.putBack(movedOnes()));
  const undo = () => { const s = past.pop(); if (s) bench.restore(s); mark(); };
  const mode = m => { bench.setMode(m); mark(); };
  /** What Put back is for: the selected parts that have moved, or all of them when nothing is selected. */
  const movedOnes = () => [...bench.moves.keys()].filter(n => !bench.sel.size || bench.sel.has(n));
  const TOOLS = [
    { k: 'look', key: 'v', text: 'Select', title: 'Click a part to select it, drag to turn the model', mode: true },
    { k: 'move', key: 'm', text: 'Move', title: 'Drag a part, or pull one of its arrows', mode: true },
    { k: 'turn', key: 'r', text: 'Rotate', title: 'Turn the selected parts by the rings. Hold Shift for steps of 15 degrees', mode: true }, null,
    { k: 'hide', key: 'h', text: 'Hide', title: 'Hide the selected parts', fn: hide, can: () => bench.sel.size },
    { k: 'only', key: 'i', text: 'Show only', title: 'Hide everything else', fn: only, can: () => bench.sel.size },
    { k: 'all', key: 'a', text: 'Show all', title: 'Show all hidden parts', fn: all, can: () => bench.hidden.size }, null,
    { k: 'back', key: 'b', text: 'Put back', title: 'Put the selected parts back to their place, or all when none is selected', fn: back, can: () => movedOnes().length },
    { k: 'undo', key: '', text: 'Undo', title: `Take back the last move or hide (${MAC ? '⌘' : 'Ctrl+'}Z)`, fn: undo, can: () => past.length },
  ];
  function toolbar() {
    $('#cad-tools').replaceChildren(...TOOLS.map(t => {
      if (!t) return el('hr');
      const b = el('button', { type: 'button', title: t.title + (t.key ? ` (${t.key.toUpperCase()})` : ''), onclick: () => t.mode ? mode(t.k) : t.fn() }, el('span', {}, t.text));
      b.insertAdjacentHTML('afterbegin', icon(t.k));
      b.setAttribute('aria-label', t.text);
      return t.b = b;
    }));
  }

  // ---------------------------------------------------------------- the list
  /** The product tree: groups as in the file, and equal parts of a group in one row. */
  function tree() {
    const group = (name, up) => ({ name, up, kids: new Map(), same: new Map(), all: [] });
    let t = group('');
    data.instances.forEach((q, n) => {
      let at = t;
      at.all.push(n);
      for (const [i, name] of q.path || []) {
        const k = `${i}/${name}`;
        if (!at.kids.has(k)) at.kids.set(k, group(name, at));
        at = at.kids.get(k);
        at.all.push(n);
      }
      if (!at.same.has(q.part)) at.same.set(q.part, { name: parts[q.part].name, part: q.part, up: at, all: [] });
      at.same.get(q.part).all.push(n);
    });
    while (t.kids.size === 1 && !t.same.size) t = t.kids.values().next().value;       // the whole model in one group says nothing
    t.up = null;
    return t;
  }
  const below = n => n.kids ? [...n.kids.values(), ...n.same.values()] : n.all.length > 1 ? n.all.map((i, k) => ({ name: n.name, no: k + 1, part: n.part, up: n, all: [i] })) : [];

  function row(n) {
    const inside = n.kids || n.all.length > 1, p = parts[n.part];
    const twist = inside ? el('button', { class: 'twist', type: 'button', 'aria-label': `Show what is in ${n.name}`, onclick: () => open(n, !n.open) }) : el('span', { class: 'twist' });
    const eye = el('button', { class: 'eye', type: 'button', onclick: step(() => bench.hide(n.all, !n.all.every(i => bench.hidden.has(i)))) });
    const name = el('button', { class: 'name', type: 'button', title: n.name, onclick: e => {
      const s = new Set(e.shiftKey || e.ctrlKey || e.metaKey ? bench.sel : []), off = n.all.every(i => s.has(i));
      for (const i of n.all) off ? s.delete(i) : s.add(i);
      bench.select(s);
    }, ondblclick: () => bench.fit(new Set(n.all)) }, p ? el('i', { style: `background:${p.color}` }) : null, el('b', {}, n.name), n.no ? el('em', {}, `no. ${n.no}`) : n.all.length > 1 ? el('em', {}, `× ${n.all.length}`) : null);
    n.list = el('ul', { hidden: true });
    n.row = el('div', { class: 'row', onmouseenter: () => bench.glow(n.all), onmouseleave: () => bench.glow([]) }, twist, name, eye);
    n.eye = eye; n.twist = twist;
    rows.push(n);
    return el('li', {}, n.row, n.list);
  }
  function open(n, yes) {
    n.open = yes;
    if (yes && !n.list.childElementCount) n.list.append(...below(n).map(row));         // made when it is needed: there may be thousands
    n.list.hidden = !yes;
    n.twist.setAttribute('aria-expanded', String(yes));
    mark();
  }
  function list() {
    const q = $('#cad-find').value.trim().toLowerCase();
    rows = [];
    let show = below(top);
    if (q) {
      const found = new Map();
      data.instances.forEach((i, n) => { if (parts[i.part].name.toLowerCase().includes(q)) found.set(i.part, [...(found.get(i.part) || []), n]); });
      show = [...found].map(([part, all]) => ({ name: parts[part].name, part, all }));
    }
    const ul = $('#cad-tree');
    ul.replaceChildren(...show.map(row));
    if (!show.length) ul.append(el('li', { class: 'hint' }, 'No part has this in its name.'));
    const groups = show.filter(n => n.kids), many = groups.reduce((s, n) => s + n.kids.size + n.same.size, show.length);
    for (const n of rows.slice()) if (n.kids) { if (many <= 40) open(n, true); else n.twist.setAttribute('aria-expanded', 'false'); } else if (n.all.length > 1) n.twist.setAttribute('aria-expanded', 'false');
    mark();
  }
  /** Opens the groups around a part that was clicked in the picture, and brings its row into view. */
  function reveal(n) {
    if ($('#cad-find').value) return;
    let at = top, line = [];
    while (at?.kids) { const next = [...at.kids.values()].find(k => k.all.includes(n)) || at.same.get(data.instances[n].part); line.push(next); at = next; }
    for (const g of line) if (g.kids && !g.open) open(g, true);
    line.at(-1)?.row?.scrollIntoView({ block: 'nearest' });
  }

  // --------------------------------------------------- what the page says about it
  const size = s => s.map(v => +v.toFixed(v < 10 ? 2 : 1)).join(' × ') + (data.unit ? ` ${data.unit}` : '');
  function mark() {
    for (const t of TOOLS) if (t) { if (t.mode) t.b.setAttribute('aria-pressed', String(bench.mode === t.k)); else t.b.disabled = !t.can(); }
    for (const n of rows) {
      const s = n.all.filter(i => bench.sel.has(i)).length, h = n.all.filter(i => bench.hidden.has(i)).length;
      n.row.className = 'row' + (s === n.all.length ? ' sel' : s ? ' some' : '') + (h === n.all.length ? ' off' : h ? ' partly' : '');
      n.eye.innerHTML = icon(h === n.all.length ? 'hide' : 'all');
      n.eye.title = h === n.all.length ? 'Show' : 'Hide';
      n.eye.setAttribute('aria-label', `${n.eye.title} ${n.name}${n.no ? ` no. ${n.no}` : ''}`);
    }
    about();
  }
  function about() {
    const box = $('#cad-about'), sel = chosen(), kinds = new Set(sel.map(n => data.instances[n].part));
    const facts = [];
    if (kinds.size === 1) {
      const p = parts[[...kinds][0]];
      facts.push(['Size', p.size ? size(p.size) : ''], ['Quantity', String(p.qty)]);
      const m = sel.length === 1 && bench.moved(sel[0]);
      if (m) facts.push(['Moved', m.by.map((v, i) => `${'XYZ'[i]} ${+v.toFixed(1)}`).join(', ') + (data.unit ? ` ${data.unit}` : '')], m.turned && ['Rotated', 'Yes']);
    }
    const hints = { look: 'Click a part to select it. Drag to turn the model, drag with the right button to shift it, scroll to zoom.', move: 'Drag a part to move it, or select it and pull an arrow.', turn: 'Select a part, then turn it by one of the rings.' };
    box.replaceChildren(...[
      sel.length ? el('h3', {}, kinds.size === 1 ? parts[[...kinds][0]].name + (sel.length > 1 ? ` × ${sel.length}` : '') : `${sel.length} parts selected`) : null,
      facts.length ? el('dl', {}, ...facts.filter(f => f && f[1]).flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, v)])) : null,
      sel.length && bench.mode === 'look' ? null : el('p', { class: 'hint' }, hints[bench.mode]),
      bench.hidden.size ? el('p', { class: 'hint' }, `${count(bench.hidden.size, 'part')} hidden`) : null,
    ].filter(Boolean));
  }

  // ------------------------------------------------------------------- opening
  async function show() {
    const j = S.job;
    $('#cad-name').textContent = j.model.name;
    $('#cad-facts').textContent = j.model.instances > 1 ? `${j.model.unique} different parts, ${j.model.instances} in total` : 'Single part';
    if (shown === j.id) return;                            // it still looks as it was left
    shown = '';
    $('#cad').classList.add('busy');
    try {
      const { Bench } = await import('./bench.js');
      bench ??= new Bench($('#stage-cad'), { before: remember, change: about, done: mark, select: n => { mark(); if (n != null) reveal(n); } });
    } catch (e) { console.warn(e); $('#cad-nogl').hidden = false; $('#cad').classList.remove('busy'); return; }
    try {
      const got = await api(`jobs/${j.id}/model`);
      if (S.job?.id !== j.id) return;
      data = got;
      const known = Object.fromEntries(j.model.parts.map(p => [p.id, p])), qty = {};
      for (const i of data.instances) qty[i.part] = (qty[i.part] || 0) + 1;
      parts = Object.fromEntries(data.parts.map(p => [p.id, { name: p.id, ...p, ...known[p.id], qty: qty[p.id], color: `rgb(${p.color.map(c => Math.round(c * 255))})` }]));
      past = [];
      top = tree();
      bench.setMode('look');
      bench.load(data);
      shown = j.id;
      $('#cad-find').value = '';
      $('#cad-find').hidden = data.parts.length < 8;
      $('#cad-explode').value = 0;
      $('#cad-explode').closest('label').hidden = data.instances.length < 2;
      $('#cad-unit').hidden = !!data.unit || data.unit === undefined;
      up(data.up);
      if (!TOOLS[0].b) toolbar();
      list();
    } finally { $('#cad').classList.remove('busy'); }
    if (data.instances.length > 1) api(`jobs/${j.id}/apart`).then(r => { if (shown === j.id && r.offsets?.length === bench.items.length) bench.routes(r.offsets); }).catch(() => {});      // until then, and if not, straight away from the middle
  }
  function up(axis) { data.up = axis; $('#cad-up').textContent = `${axis.toUpperCase()} up`; }

  function key(e) {
    if (!bench || !shown || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) && e.target.type !== 'range' || e.altKey) return;
    const k = e.key.toLowerCase();
    if (e.ctrlKey || e.metaKey) { if (k === 'z' && !e.shiftKey) { e.preventDefault(); undo(); } return; }
    if (k === 'escape') return bench.sel.size ? bench.select([]) : mode('look');
    if (k === 'f') return bench.fit(bench.sel);
    const t = TOOLS.find(t => t?.key === k);
    if (t) { e.preventDefault(); if (t.mode) mode(t.k); else if (t.can()) t.fn(); }
  }
  function wire() {
    $('#cad-find').addEventListener('input', () => list());
    $('#cad-explode').addEventListener('input', e => bench?.explode(e.target.value / 100));
    $('#cad-fit').addEventListener('click', () => bench?.fit(bench.sel));
    $('#cad-up').addEventListener('click', () => { if (bench && data) { up(data.up === 'z' ? 'y' : 'z'); bench.stand(data.up); } });
    document.querySelectorAll('[data-side]').forEach(b => b.addEventListener('click', () => bench?.look(b.dataset.side)));
    addEventListener('keydown', e => { if (!$('#cad').hidden) key(e); });
  }
  return { show: guard(show), wire };
}
