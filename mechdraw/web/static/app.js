// Mechdraw front end. Plain modules, no build step. The server owns all choices (GET /api/meta).
import { createReview } from './review.js';
import { createRebuild } from './rebuild.js';
import { WORK, createChat } from './chat.js';
import { LOCAL, count, createService, json } from './service.js';
import { createEditor } from './edit.js';
import { createCad } from './cad.js';
const $ = s => document.querySelector(s);
const el = (tag, props = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') n.className = v;
    else if (k === 'data') Object.assign(n.dataset, v);
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else if (k in n) n[k] = v;
    else n.setAttribute(k, v);
  }
  n.append(...kids.filter(k => k != null && k !== false && k !== ''));
  return n;
};
const S = { meta: null, job: null, look: false, opts: {}, parts: {}, viewer: null, page: 0, touched: new Set(), tab: 'checks' };
const KEEP = ['company', 'drawn_by', 'checked_by', 'approved_by', 'standard', 'projection', 'units', 'sheet'];      // remembered between visits

// ------------------------------------------------------------------ server
async function api(path, init) {
  const r = await fetch('api/' + path, init);
  if (r.status === 204) return null;
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : `The server answered with error ${r.status}`);
  return j;
}
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => t.hidden = true, 7000);
}
const guard = fn => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message || String(e)); } };

// ----------------------------------------------------------------- screens
function show(name) {
  for (const s of document.querySelectorAll('.screen')) s.hidden = s.id !== name;
  if (name !== 'setup') $('#agent-who').replaceChildren();              // the panels next to the sheets have the same fields
  const step = { upload: 0, setup: 1, sheets: 2, work: S.job?.model ? 2 : 0 }[name];
  document.querySelectorAll('.steps li').forEach((li, i) => {
    li.classList.toggle('on', i === step); li.classList.toggle('past', i < step);
    if (i === step) li.setAttribute('aria-current', 'step'); else li.removeAttribute('aria-current');
  });
  const looks = name === 'cad' || name === 'work' && S.look;             // the steps are those of a drawing
  $('.steps:not(.mode)').hidden = looks; $('#mode').hidden = !looks;
  bar(name);
  if (name === 'upload') mine();
}
/** What was drawn on this computer before. Other computers get no list. */
async function mine(all = false) {
  let list = [];
  try { list = await api('jobs', { headers: LOCAL }); } catch { /* not for this computer */ }
  const day = t => { const d = new Date(t * 1000), now = new Date(); return d.toDateString() === now.toDateString() ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : d.toLocaleDateString([], { day: 'numeric', month: 'short', ...(d.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }) }); };
  const looked = j => j.view && !j.sheets && j.state !== 'drawing';
  const says = j => BUSY[j.state] ? BUSY[j.state] : j.sheets ? count(j.sheets, 'sheet') : j.state === 'failed' ? `Could not be ${j.view ? 'opened' : 'drawn'}` : j.view ? 'CAD Viewer' : 'Not drawn yet';
  const gone = guard(async j => {
    if (!confirm(`Delete "${j.name}"${looked(j) ? '' : ' with all its drawings'}? This cannot be undone.`)) return;
    await api('jobs/' + j.id, { method: 'DELETE' });
    if (S.job?.id === j.id) { S.job = null; history.replaceState(null, '', ' '); }
    await mine(all);
  });
  $('#mine').hidden = !list.length;
  $('#mine-hint').textContent = S.meta?.keep_hours ? `Deleted ${count(Math.round(S.meta.keep_hours / 24), 'day')} after the last change` : '';
  $('#mine-all').hidden = all || list.length <= 8;
  $('#mine-list').replaceChildren(...list.slice(0, all ? undefined : 8).map(j => el('li', {},
    el('button', { class: 'open', type: 'button', onclick: guard(() => begin({ id: j.id }, looked(j))) },
      j.picture ? el('img', { src: `api/jobs/${j.id}/files/${j.picture.split('/').map(encodeURIComponent).join('/')}?v=${Math.round(j.changed)}`, alt: '', loading: 'lazy' }) : el('span', { class: 'blank' + (looked(j) ? ' model' : ''), 'aria-hidden': 'true' }),
      el('b', {}, j.name), el('span', {}, `${says(j)}, ${day(j.changed)}`)),
    el('button', { class: 'x', type: 'button', title: 'Delete', 'aria-label': `Delete ${j.name}`, onclick: () => gone(j) }, '×'))));
}
function bar(name = [...document.querySelectorAll('.screen')].find(s => !s.hidden)?.id) {
  if (S.meta?.app && S.told !== Edit.unsaved) { S.told = Edit.unsaved; api('window', { ...json({ state: { unsaved: S.told } }, LOCAL), method: 'PUT' }).catch(() => {}); }
  $('#bar-actions').replaceChildren(...{
    cad: () => [el('button', { class: 'btn quiet', onclick: () => $('#cad-file').click() }, 'Open another file'),
      S.job.model.drawable !== false && el('button', { class: 'btn main', onclick: toDrawings }, S.job.result ? 'Back to drawings' : 'Make drawings')].filter(Boolean),
    setup: () => [el('button', { class: 'btn quiet', onclick: home }, 'New file'), el('button', { class: 'btn quiet', onclick: toViewer }, 'CAD Viewer'), S.job.result && el('button', { class: 'btn quiet', onclick: () => openSheets() }, 'Back to drawings')].filter(Boolean),
    sheets: () => {
      if (Edit.on) return Edit.actions();
      const r = S.job.result;
      return [el('button', { class: 'btn quiet', onclick: toViewer }, 'CAD Viewer'), el('button', { class: 'btn quiet', onclick: () => openSetup() }, 'Change options'), el('button', { class: 'btn', onclick: Edit.enter }, 'Edit drawings'),
        el('a', { class: 'btn quiet', href: file(r.zip, true) }, 'Everything (ZIP)'),
        el('a', { class: 'btn main', href: file(r.set_pdf, true) }, 'Download set (PDF)')];
    },
  }[name]?.() || []);
}
function home() { if (!Edit.leave()) return; location.hash = ''; S.job = null; S.look = false; S.page = 0; S.parts = {}; $('#file').value = ''; show('upload'); }
const file = (path, dl) => `api/jobs/${S.job.id}/files/${path.split('/').map(encodeURIComponent).join('/')}?v=${Math.round((S.job.result?.stamp || 0))}${dl ? '&download=true' : ''}`;

const BUSY = { queued: 'In the queue', reading: 'Reading the assembly', drawing: 'Drawing the set', reviewing: 'The AI model is reviewing the set', redrawing: 'Drawing this sheet again',
  rebuilding: 'An AI model is building the parts again from the sheets', comparing: 'Comparing what was built with the model' };
async function follow() {
  clearTimeout(follow.t);
  const id = S.job?.id;
  if (!id) return;
  let j;
  try { j = await api('jobs/' + id); } catch (e) { toast(e.message); return home(); }
  if (S.job?.id !== id) return;
  const before = S.job.state;
  S.job = j;
  S.look ||= j.model?.drawable === false;                            // nothing else can be done with it
  if (S.look && j.model) { show('cad'); return Cad.show(); }         // also while it is being drawn
  if (BUSY[j.state]) {
    show('work');
    $('#work-title').textContent = S.look ? 'Opening the model' : j.state === 'drawing' && !j.model ? BUSY.reading : BUSY[j.state];
    $('#work-msg').textContent = j.message || '';
    $('#rule-fill').style.width = `${Math.round(j.progress * 100)}%`;
    $('#rule').setAttribute('aria-valuenow', Math.round(j.progress * 100));
    follow.t = setTimeout(follow, 800);
  } else if (j.state === 'failed') {
    toast(j.error || 'Something went wrong');
    j.model ? openSetup() : home();
  } else if (j.state === 'done') {
    S.ready = null;                                  // the review may have changed the options
    if (j.error) toast(j.error);
    if (before === 'reviewing' && !j.error) { S.tab = 'review'; Review.reset(); }
    if (['rebuild', 'compare'].includes(j.task) && BUSY[before]) { S.tab = 'rebuild'; Rebuild.reset(); }
    if (S.job?.id === id) openSheets();
  }
  else { if (j.error) toast(j.error); openSetup(); }
}
/** look: only to look at it, in the CAD Viewer. */
async function begin(job, look = false) { S.job = job; S.look = look; S.parts = {}; location.hash = (look ? 'view=' : 'job=') + job.id; await follow(); }
const turnTo = look => guard(async () => { if (!Edit.leave()) return; S.look = look; location.hash = (look ? 'view=' : 'job=') + S.job.id; await follow(); });
const toViewer = turnTo(true), toDrawings = turnTo(false);

const upload = guard(async (f, look = false) => {
  const ending = (/\.[^.]+$/.exec(f.name)?.[0] || '').toLowerCase(), step = ['.step', '.stp'].includes(ending);
  if (!look && !step && S.meta.viewer.includes(ending)) { look = true; toast('Drawings can only be made from a STEP file. This one opens in the CAD Viewer.'); }
  if (!look && !step) throw new Error('Only STEP files (.step, .stp) can be read. In your CAD program, export the assembly as STEP AP214 or AP242.');
  if (f.size > S.meta.max_mb * 1048576) throw new Error(`This file is ${Math.round(f.size / 1048576)} MB. The limit is ${S.meta.max_mb} MB.`);
  const form = new FormData();
  form.append('file', f);
  if (look) form.append('view', 'true');
  $('#drop-title').textContent = 'UPLOADING ' + f.name.toUpperCase().slice(0, 34);
  $('#drop').classList.add('busy');
  try { await begin(await api('jobs', { method: 'POST', body: form }), look); }
  finally { $('#drop').classList.remove('busy'); $('#drop-title').textContent = 'DROP A STEP FILE HERE'; $('#file').value = $('#cad-file').value = ''; }
});

// ------------------------------------------------------------------ set up
const PROJ = {
  first: '<svg viewBox="0 0 64 28" aria-hidden="true"><path d="M4 8 26 3v22L4 20z"/><circle cx="48" cy="14" r="11"/><circle cx="48" cy="14" r="6"/></svg>',
  third: '<svg viewBox="0 0 64 28" aria-hidden="true"><circle cx="16" cy="14" r="11"/><circle cx="16" cy="14" r="6"/><path d="M38 8 60 3v22l-22-5z"/></svg>',
};
const FORM = [
  ['Sheet', true, [
    { k: 'standard', t: 'seg', label: 'Drafting standard', of: [['ISO', 'ISO'], ['ASME', 'ASME']] },
    { k: 'sheet', t: 'sheet', label: 'Sheet size' },
    { k: 'projection', t: 'seg', label: 'Projection', of: [['first', 'First angle', PROJ.first], ['third', 'Third angle', PROJ.third]] },
    { k: 'units', t: 'seg', label: 'Units', of: [['mm', 'Millimetres'], ['in', 'Inches']] },
    { k: 'scale', t: 'select', label: 'Scale of part drawings', of: () => [['auto', 'Automatic, largest that reads well'], ...S.meta.scales.map(s => [s, s])] },
  ]],
  ['Sheets to draw', true, [
    { k: 'assembly_sheet', t: 'check', label: 'Assembly drawing', hint: 'Views, section and overall sizes' },
    { k: 'exploded_sheet', t: 'check', label: 'Exploded view and parts list', hint: 'Balloons match the item numbers' },
    { k: 'part_sheets', t: 'check', label: 'A detail sheet for every made part' },
  ]],
  ['Views', false, [
    { k: 'sections', t: 'check', label: 'Section views', hint: 'Bores and pockets shown cut open' },
    { k: 'isometric', t: 'check', label: 'Isometric view' },
    { k: 'shaded_iso', t: 'check', label: 'Shade the isometric view' },
    { k: 'hidden_lines', t: 'select', label: 'Hidden lines', of: [['auto', 'Automatic, where they help'], ['show', 'Always'], ['none', 'Never']] },
    { k: 'tangent_edges', t: 'check', label: 'Tangent edges' },
    { k: 'up_axis', t: 'select', label: 'Model axis that points up', of: [['auto', 'Automatic'], ['z', 'Z'], ['y', 'Y']] },
  ]],
  ['Dimensions', false, [
    { k: 'dimension_style', t: 'select', label: 'Style', of: [['auto', 'Automatic: from the datum, patterns by their spacing'], ['baseline', 'Baseline only'], ['ordinate', 'Ordinate']] },
    { k: 'datums', t: 'check', label: 'Datum symbols A, B, C' },
    { k: 'hole_tables', t: 'check', label: 'Hole table when a face has many holes' },
    { k: 'decimals', t: 'select', num: true, label: 'Decimals', of: [[0, '0'], [1, '1'], [2, '2'], [3, '3'], [4, '4']] },
    { k: 'general_tolerance', t: 'select', label: 'General tolerance, for sizes without one of their own', of: () => [['', 'Not given'], ['f', 'ISO 2768-f, fine'], ['m', 'ISO 2768-m, medium'], ['c', 'ISO 2768-c, coarse'], ['v', 'ISO 2768-v, very coarse'],
      ...(['', 'f', 'm', 'c', 'v'].includes(S.opts.general_tolerance) ? [] : [[S.opts.general_tolerance, S.opts.general_tolerance]])] },
    { t: 'note', text: 'Tolerances for single sizes: draw the set, then open the AI review next to the sheets. Only what you accept is printed.' },
  ]],
  ['Title block', true, [
    { k: 'company', t: 'text', label: 'Company' }, { k: 'project', t: 'text', label: 'Project' },
    { k: 'drawn_by', t: 'text', label: 'Drawn by', half: true }, { k: 'checked_by', t: 'text', label: 'Checked by', half: true },
    { k: 'approved_by', t: 'text', label: 'Approved by', half: true }, { k: 'date', t: 'text', label: 'Date', half: true, ph: 'Today' },
    { k: 'number_prefix', t: 'text', label: 'Drawing number starts with', half: true, ph: 'From the file name' }, { k: 'revision', t: 'text', label: 'Revision', half: true },
    { k: 'default_finish', t: 'text', label: 'Finish, if a part has none', half: true }, { k: 'surface_finish', t: 'text', label: 'General surface texture', half: true, ph: 'Ra 3.2' },
    { k: 'coating', t: 'select', label: 'Sizes of coated parts apply', of: [['', 'Not stated on the sheets'], ['before', 'Before coating'], ['after', 'After coating']] },
    { k: 'revision_block', t: 'check', label: 'Revision table' },
    { k: 'notes', t: 'area', label: 'General notes, one per line' },
  ]],
  ['Files', false, [{ k: 'formats', t: 'multi', of: [['pdf', 'PDF'], ['dxf', 'DXF'], ['svg', 'SVG'], ['png', 'PNG']], hint: 'One combined PDF is always made.' }]],
];

function setOpt(k, v, touch = true) {
  S.opts[k] = v;
  if (touch) S.touched.add(k);
  if (k === 'standard') {                          // sensible partners, unless the person chose otherwise
    const iso = v === 'ISO', from = iso ? S.meta.ansi : S.meta.iso, to = iso ? S.meta.iso : S.meta.ansi;
    const i = from.indexOf(S.opts.sheet);
    if (i >= 0) S.opts.sheet = to[i];
    if (!S.touched.has('projection')) S.opts.projection = iso ? 'first' : 'third';
    buildForm();
  }
  if (KEEP.includes(k)) try { localStorage.setItem('mechdraw', JSON.stringify(Object.fromEntries(KEEP.map(q => [q, S.opts[q]])))); } catch {}
  estimate();
}

function field(f) {
  const v = S.opts[f.k], id = 'o-' + f.k;
  const of = typeof f.of === 'function' ? f.of() : f.of;
  if (f.t === 'note') return el('p', { class: 'hint' }, f.text);
  if (f.t === 'check') {
    const box = el('input', { type: 'checkbox', id, checked: v, onchange: e => setOpt(f.k, e.target.checked) });
    return el('label', { class: 'switch' }, box, el('i'), el('span', {}, f.label, f.hint && el('small', {}, f.hint)));
  }
  if (f.t === 'seg' || f.t === 'multi') {
    const many = f.t === 'multi';
    const seg = el('div', { class: 'seg' }, ...of.map(([val, text, art]) => {
      const inp = el('input', { type: many ? 'checkbox' : 'radio', name: id, value: val, checked: many ? v.includes(val) : v === val,
        onchange: e => setOpt(f.k, many ? of.map(o => o[0]).filter(q => q === val ? e.target.checked : S.opts[f.k].includes(q)) : val) });
      const lab = el('label', {}, inp, el('span', {}, text));
      if (art) lab.querySelector('span').insertAdjacentHTML('afterbegin', art);
      return lab;
    }));
    return el('fieldset', { class: 'field' }, f.label && el('legend', {}, f.label), seg, f.hint && el('small', {}, f.hint));
  }
  if (f.t === 'sheet') {
    const series = S.opts.standard === 'ASME' ? S.meta.ansi : S.meta.iso, big = S.meta.sheets[series.at(-1)][0];
    const opts = [...series, 'auto'].map(n => {
      const [w, h] = S.meta.sheets[n] || [0, 0], k = 54 / Math.sqrt(big), s = Math.sqrt(w) * k / (w || 1);   // square-root scale keeps A4 visible next to A0
      const art = n === 'auto' ? el('b', { class: 'auto' }, 'Auto') : el('b', { style: `width:${w * s}px;height:${h * s}px` });
      const inp = el('input', { type: 'radio', name: id, value: n, checked: v === n, onchange: () => setOpt('sheet', n) });
      return el('label', { title: n === 'auto' ? 'Smallest sheet that stays readable, per part' : `${n}, ${w} x ${h} mm` }, inp, el('span', {}, art, el('em', {}, n === 'auto' ? 'per part' : n.replace('ANSI ', ''))));
    });
    return el('fieldset', { class: 'field' }, el('legend', {}, f.label), el('div', { class: 'sizes' }, ...opts));
  }
  let inp;
  if (f.t === 'select') {
    inp = el('select', { id, onchange: e => setOpt(f.k, f.num ? +e.target.value : e.target.value) }, ...of.map(([val, text]) => el('option', { value: val, selected: v === val }, text)));
  } else if (f.t === 'area') {
    inp = el('textarea', { id, rows: 3, value: (v || []).join('\n'), oninput: e => setOpt(f.k, e.target.value.split('\n').map(s => s.trim()).filter(Boolean)) });
  } else inp = el('input', { type: 'text', id, value: v || '', placeholder: f.ph || '', maxLength: 60, oninput: e => setOpt(f.k, e.target.value) });
  return el('div', { class: 'field' + (f.half ? ' half' : '') }, el('label', { htmlFor: id }, f.label), inp);
}

function buildForm() {
  const open = [...document.querySelectorAll('#groups details')].map(d => d.open);
  $('#groups').replaceChildren(...FORM.map(([title, on, fields], i) =>
    el('details', { open: open[i] ?? on }, el('summary', {}, title), el('div', { class: 'fields' }, ...fields.map(field)))));
}

const partOpt = p => S.parts[p.id] ??= {};
const kindOf = p => partOpt(p).kind || p.kind;
function estimate() {
  const m = S.job?.model;
  if (!m) return;
  const made = m.parts.filter(p => kindOf(p) === 'make').length, asm = m.instances > 1, details = S.opts.part_sheets ? (asm ? made : 1) : 0;
  const n = (asm && S.opts.assembly_sheet) + (asm && S.opts.exploded_sheet) + details;
  $('#estimate').textContent = n ? `About ${n} sheet${n > 1 ? 's' : ''}` : 'Turn on at least one kind of sheet';
  $('#generate').disabled = !n;
  if (S.details !== details) Rebuild.option(S.details = details);
}

function buildParts() {
  const seg = p => el('div', { class: 'seg small' }, ...[['make', 'Make'], ['buy', 'Buy']].map(([v, t]) =>
    el('label', {}, el('input', { type: 'radio', name: 'k-' + p.id, checked: kindOf(p) === v, onchange: () => { partOpt(p).kind = v; row(p).classList.toggle('buy', v === 'buy'); estimate(); } }), el('span', {}, t))));
  const row = p => document.getElementById('r-' + p.id);
  const inp = (p, k, extra = {}) => el('input', { type: 'text', value: partOpt(p)[k] ?? (k === 'name' ? p.name : ''), maxLength: 60, 'aria-label': `${k} of ${p.name}`,
    data: { k }, oninput: e => partOpt(p)[k] = e.target.value, ...extra });
  $('#rows').replaceChildren(...S.job.model.parts.map(p => {
    const mat = inp(p, 'material', { placeholder: 'Add' }); mat.setAttribute('list', 'materials');
    return el('tr', { id: 'r-' + p.id, class: kindOf(p) === 'buy' ? 'buy' : '', onmouseenter: () => S.viewer?.highlight(p.id), onmouseleave: () => S.viewer?.highlight(S.pick), onfocusin: () => pick(p.id, false) },
      el('td', {}, el('span', { class: 'chip', style: `--c:${p.color}` }, String(p.item))), el('td', {}, inp(p, 'name')), el('td', { class: 'num' }, String(p.qty)), el('td', {}, seg(p)),
      el('td', {}, mat), el('td', {}, inp(p, 'finish', { placeholder: 'Add' })), el('td', { class: 'num dim' }, p.size.map(v => +v.toFixed(1)).join(' × ')));
  }));
}
function pick(id, scroll = true) {
  S.pick = id;
  document.querySelectorAll('#rows tr').forEach(r => r.classList.toggle('sel', r.id === 'r-' + id));
  if (id && scroll) document.getElementById('r-' + id)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  S.viewer?.highlight(id);
}

const openSetup = guard(async () => {
  const j = S.job, m = j.model;
  if (S.ready !== j.id) {                            // first visit for this file, or a reload
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem('mechdraw') || '{}'); } catch {}
    S.opts = { ...S.meta.defaults, ...saved, ...(j.options || {}) };
    S.parts = structuredClone(j.options?.parts || {});
    S.touched = new Set(j.options ? ['projection'] : []);
    S.pick = null; S.ready = j.id;
    buildForm(); buildParts();
  }
  $('#asm-name').textContent = m.name;
  $('#asm-facts').textContent = m.instances > 1 ? `${m.unique} unique parts, ${m.instances} in total` : 'Single part';
  $('#explode').closest('label').hidden = m.instances < 2;
  show('setup'); S.details = null; estimate();
  if (S.shown !== j.id) {
    S.shown = j.id;
    try {
      const { Viewer } = await import('./viewer3d.js');
      S.viewer ??= new Viewer($('#stage3d'), id => pick(id));
      const data = await api(`jobs/${j.id}/model`);
      if (S.job?.id === j.id) { $('#explode').value = 0; S.viewer.load(solids(data)); S.viewer.explode(0); S.viewer.highlight(null); }
    } catch (e) { console.warn(e); $('#nogl').hidden = false; }
  }
});

/** Surfaces without a solid are only for the CAD Viewer, because no drawing shows them. */
function solids(data) {
  const open = new Set(data.parts.filter(p => p.loose).map(p => p.id));
  return { ...data, parts: data.parts.filter(p => !open.has(p.id)), instances: data.instances.filter(i => !open.has(i.part)) };
}

const generate = guard(async () => {
  const parts = Object.fromEntries(Object.entries(S.parts).map(([k, v]) => [k, Object.fromEntries(Object.entries(v).filter(([, q]) => q !== '' && q != null))]).filter(([, v]) => Object.keys(v).length));
  S.job = await api(`jobs/${S.job.id}/draw${await Service.wish()}`, json({ ...S.opts, parts }, LOCAL));
  await follow();
});

// ---------------------------------------------------------------- drawings
const badge = (id, what) => n => { const b = $(id); b.hidden = !n; b.textContent = n; b.title = `${n} ${what}`; };
const Service = createService({ S, el, api, toast, guard, follow, redraw: () => {
  const at = document.activeElement?.id;                                  // the field that was just changed is made anew
  if ($('#setup').hidden) { Review.draw(); Rebuild.draw(); } else Rebuild.option();
  if (at) document.getElementById(at)?.focus();
} });
const Review = createReview({ S, el, api, guard, follow, go: i => go(i), setBadge: badge('#badge', 'open'), service: Service });
const Rebuild = createRebuild({ S, el, api, guard, follow, go: i => go(i), setBadge: badge('#badge-rebuild', 'not the same'), service: Service, openReview: () => tab('review') });
const Chat = createChat({ S, el, api, guard, follow, service: Service, setBadge: badge('#badge-chat', 'waiting for your decision'), news: guard(async () => {
  const id = S.job.id, j = await api('jobs/' + id);                       // it may have filed suggestions
  if (S.job?.id === id && S.job.state === 'done' && j.state === 'done') { S.job.review = j.review; Review.news(); }
}) });
const Cad = createCad({ S, el, api, guard });
const TABS = ['checks', 'rebuild', 'review', 'chat'];
function tab(name) {
  S.tab = name;
  for (const t of TABS) { $('#' + t).hidden = t !== name; $('#tab-' + t).setAttribute('aria-selected', String(t === name)); }
  $('#sheets').classList.toggle('wide', name !== 'checks');
  Review.draw();
  Rebuild.draw();
  Chat.draw();
  fit();
}
const V = { s: 1, x: 0, y: 0, w: 1, h: 1 };
const sheet = () => S.job.result.sheets[S.page];
const label = s => s.kind === 'assembly' ? 'ASSEMBLY' : s.kind === 'exploded' ? 'EXPLODED' + (s.title.includes(', ') ? ': ' + s.title.split(', ').slice(1).join(', ') : ' VIEW') : s.title;
const findings = r => S.job.result.qa.filter(f => r ? f.page === r.page : f.page == null);

const Edit = createEditor({ S, el, api, toast, guard, follow, service: Service, V, fit, bar, refresh: async page => { S.page = page; openSheets(); await Edit.opened; } });
function openSheets() {
  const r = S.job.result;
  r.stamp ??= Date.now();
  show('sheets');
  $('#rail').replaceChildren(...r.sheets.map((s, i) => {
    const f = findings(s), e = f.filter(q => q.level === 'error').length;
    return el('button', { class: 'thumb', data: { i }, onclick: () => go(i) }, el('img', { src: file(s.files.png), alt: '', loading: 'lazy' }),
      s.part && Rebuild.kind(s.part) !== 'none' && el('i', { class: 'proof ' + Rebuild.kind(s.part), title: 'Built again from this sheet alone' }, Rebuild.label(s.part)),
      el('span', { title: s.title }, el('b', {}, s.number), el('em', {}, label(s))), e ? el('i', { class: 'dot bad', title: `${e} error(s)` }) : el('i', { class: 'dot ok', title: 'No errors' }));
  }));
  go(Math.min(S.page, r.sheets.length - 1));
  tab(S.tab);
}
function go(i) {
  const r = S.job.result;
  S.page = (i + r.sheets.length) % r.sheets.length;
  const s = sheet(), img = $('#page');
  document.querySelectorAll('.thumb').forEach((t, k) => { t.classList.toggle('on', k === S.page); if (k === S.page) { t.setAttribute('aria-current', 'page'); t.scrollIntoView({ block: 'nearest', inline: 'nearest' }); } else t.removeAttribute('aria-current'); });
  img.onload = () => { V.w = img.naturalWidth || 1190; V.h = img.naturalHeight || 842; fit(); img.classList.add('in'); };
  img.classList.remove('in');
  img.alt = `Sheet ${s.page}: ${s.number} ${s.title}`;
  img.src = file(s.files.svg);
  if (Edit.ready) Edit.turn();
  $('#pos').textContent = `${s.page} of ${r.sheets.length}`;
  $('#files').replaceChildren(...['pdf', 'dxf', 'svg', 'png'].filter(k => s.files[k]).map(k => el('a', { href: file(s.files[k], true), title: `Download this sheet as ${k.toUpperCase()}` }, k.toUpperCase())));
  checks();
  Review.turned();
  Review.draw();
  Rebuild.turned();
  Rebuild.draw();
}
function checks() {
  const r = S.job.result, s = sheet(), sum = r.summary;
  const item = f => el('li', { class: f.level }, el('b', {}, f.rule.replaceAll('-', ' ')), f.message);
  const mine = findings(s), all = findings(null);
  $('#checks').replaceChildren(...[
    el('div', { class: 'verdict ' + (sum.errors ? 'bad' : 'ok') }, el('b', {}, sum.errors ? count(sum.errors, 'error') : 'No errors'), el('span', {}, `${count(sum.sheets, 'sheet')} checked, ${count(sum.warnings, 'warning')}`)),
    el('h3', {}, `${s.number} ${s.kind === 'part' ? s.title : label(s)}`),
    el('dl', {}, ...[['Sheet', s.size], ['Scale', s.scale], s.dimensions && ['Dimensions', s.dimensions], s.datums.length && ['Datums', [...new Set(s.datums)].sort().join(', ')],
      s.part && ['Rebuilt', Rebuild.label(s.part)], Object.keys(s.by_hand || {}).length && ['By hand', Object.entries(s.by_hand).map(([k, n]) => `${n} ${k}`).join(', ')]].filter(Boolean).flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, String(v))])),
    mine.length ? el('ul', {}, ...mine.map(item)) : el('p', { class: 'hint' }, 'Nothing to report on this sheet.'),
    !S.job.outdated && el('button', { class: 'btn', type: 'button', onclick: () => { Chat.write(WORK); tab('chat'); } }, 'Let Claude or Codex work on it'),
    ...(all.length ? [el('h3', {}, 'Whole set'), el('ul', {}, ...all.map(item))] : []),
    r.qa.some(f => f.rule === 'material') ? el('button', { class: 'btn quiet', onclick: () => openSetup() }, 'Fill in materials') : null,
    el('p', { class: 'hint' }, 'The checks cover drafting rules, not your design. Have a competent person review every sheet before manufacture.'),
  ].filter(Boolean));
}
function place() {
  for (const i of [$('#page'), $('#ink')]) if (i) {
    i.style.width = V.w * V.s + 'px'; i.style.height = V.h * V.s + 'px';
    i.style.transform = `translate(${V.x}px, ${V.y}px)`;
  }
  Edit.scaled();
  $('#zoom').textContent = Math.round(V.s / V.fit * 100) + '%';
}
function fit() {
  const b = $('#view'), m = 28;
  V.fit = V.s = Math.min((b.clientWidth - m) / V.w, (b.clientHeight - m) / V.h);
  V.x = (b.clientWidth - V.w * V.s) / 2; V.y = (b.clientHeight - V.h * V.s) / 2;
  place();
}
function zoom(f, cx, cy) {
  const b = $('#view');
  cx ??= b.clientWidth / 2; cy ??= b.clientHeight / 2;
  const s = Math.max(V.fit * 0.6, Math.min(V.fit * 14, V.s * f));
  V.x = cx - (cx - V.x) * s / V.s; V.y = cy - (cy - V.y) * s / V.s; V.s = s;
  place();
}

// -------------------------------------------------------------------- wire
/** In the window of the application there is no browser that puts a download somewhere, so the window asks where it shall go. */
const saveAs = guard(async a => {
  const r = await api(a.getAttribute('href').split('?')[0].replace(/^api\//, ''), { method: 'POST', headers: LOCAL });
  if (r.saved) toast(`Saved: ${r.saved}`);
});
function wire() {
  $('#mine-all').addEventListener('click', () => mine(true));
  addEventListener('click', e => { const a = e.target.closest?.('a[href*="download=true"]'); if (a && S.meta?.app) { e.preventDefault(); saveAs(a); } });
  const drop = $('#drop');
  $('#file').addEventListener('change', e => e.target.files[0] && upload(e.target.files[0]));
  const look = $('#cad-pick'), file = $('#cad-file'), over = e => !!e.target.closest?.('#cad-pick');
  look.addEventListener('click', e => { e.preventDefault(); file.click(); });
  file.addEventListener('change', () => file.files[0] && upload(file.files[0], true));
  for (const t of ['dragenter', 'dragover']) addEventListener(t, e => { e.preventDefault(); if (!$('#upload').hidden) { drop.classList.toggle('over', !over(e)); look.classList.toggle('over', over(e)); } });
  addEventListener('dragleave', e => { if (!e.relatedTarget) for (const b of [drop, look]) b.classList.remove('over'); });
  addEventListener('drop', e => {
    e.preventDefault();
    for (const b of [drop, look]) b.classList.remove('over');
    const f = e.dataTransfer?.files[0];
    if (f && (!$('#upload').hidden || !$('#cad').hidden)) upload(f, over(e) || !$('#cad').hidden);
  });
  Cad.wire();
  $('#home').addEventListener('click', e => { e.preventDefault(); home(); });
  $('#options').addEventListener('submit', e => { e.preventDefault(); generate(); });
  $('#cancel').addEventListener('click', guard(async () => { S.job = await api(`jobs/${S.job.id}/cancel`, { method: 'POST' }); await follow(); }));
  $('#explode').addEventListener('input', e => S.viewer?.explode(e.target.value / 100));
  document.querySelectorAll('[data-cam]').forEach(b => b.addEventListener('click', () => S.viewer?.look(b.dataset.cam)));
  $('#bulk').addEventListener('submit', e => {
    e.preventDefault();
    const v = $('#bulk-mat').value.trim();
    for (const p of S.job.model.parts) if (kindOf(p) === 'make') { partOpt(p).material = v; document.querySelector(`#r-${p.id} [data-k=material]`).value = v; }
  });
  for (const t of TABS) $('#tab-' + t).addEventListener('click', () => tab(t));
  $('#prev').addEventListener('click', () => go(S.page - 1)); $('#next').addEventListener('click', () => go(S.page + 1));
  $('#zin').addEventListener('click', () => zoom(1.4)); $('#zout').addEventListener('click', () => zoom(1 / 1.4)); $('#fit').addEventListener('click', fit);
  const v = $('#view'), fingers = new Map();
  v.addEventListener('wheel', e => { e.preventDefault(); const b = v.getBoundingClientRect(); zoom(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0016)), e.clientX - b.left, e.clientY - b.top); }, { passive: false });
  v.addEventListener('pointerdown', e => { v.setPointerCapture(e.pointerId); fingers.set(e.pointerId, [e.clientX, e.clientY]); if (!(Edit.on && fingers.size === 1 && Edit.down(e))) v.classList.add('drag'); });
  v.addEventListener('pointermove', e => {
    const p = fingers.get(e.pointerId);
    if (Edit.on && fingers.size < 2 && Edit.move(e, !!p) || !p) return;
    if (fingers.size === 1) { V.x += e.clientX - p[0]; V.y += e.clientY - p[1]; place(); }
    else {                                              // pinch
      const q = [...fingers].find(([k]) => k !== e.pointerId)[1], b = v.getBoundingClientRect();
      const d0 = Math.hypot(p[0] - q[0], p[1] - q[1]), d1 = Math.hypot(e.clientX - q[0], e.clientY - q[1]);
      if (d0 > 5) zoom(d1 / d0, q[0] - b.left, q[1] - b.top);
    }
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
  });
  for (const t of ['pointerup', 'pointercancel']) v.addEventListener(t, e => { if (Edit.on && fingers.size === 1) Edit.up(e); fingers.delete(e.pointerId); if (!fingers.size) v.classList.remove('drag'); });
  v.addEventListener('dblclick', e => { if (Edit.on) return; const b = v.getBoundingClientRect(); V.s > V.fit * 1.05 ? fit() : zoom(3, e.clientX - b.left, e.clientY - b.top); });
  addEventListener('resize', () => { if (!$('#sheets').hidden) fit(); });
  addEventListener('keydown', e => {
    if (!$('#sheets').hidden && Edit.ready && Edit.key(e)) return;
    if ($('#sheets').hidden || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || e.ctrlKey || e.metaKey) return;
    const f = { ArrowLeft: () => go(S.page - 1), ArrowRight: () => go(S.page + 1), '+': () => zoom(1.4), '=': () => zoom(1.4), '-': () => zoom(1 / 1.4), 0: fit }[e.key];
    if (f) { e.preventDefault(); f(); }
  });
  addEventListener('hashchange', route);
  // An AI tool in a terminal works next to this page, so look for news while one of its panels is open.
  setInterval(async () => {
    const box = $('#' + S.tab), at = document.activeElement;
    if (['checks', 'chat'].includes(S.tab) || Edit.on || document.hidden || $('#sheets').hidden || S.job?.state !== 'done' || box.contains(at) && /INPUT|TEXTAREA|SELECT/.test(at.tagName) && at.type !== 'radio') return;
    const id = S.job.id, same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    try {
      const j = await api('jobs/' + id);
      if (S.job?.id !== id || S.job.state !== 'done') return;
      if (j.state !== 'done') return follow();
      if (!same(j.review, S.job.review)) { S.job.review = j.review; Review.news(); }
      if (!same([j.readers, j.rebuild], [S.job.readers, S.job.rebuild])) { S.job.readers = j.readers; S.job.rebuild = j.rebuild; Rebuild.draw(); }
    } catch { /* the next look may work */ }
  }, 4000);
}
const route = guard(async () => {
  const [, kind, id] = /(job|view)=([\w-]{16})/.exec(location.hash) || [], look = kind === 'view';
  if (!id) return show('upload');
  if (S.job?.id === id && S.look === look) return;
  if (!Edit.leave()) { location.hash = (S.look ? 'view=' : 'job=') + S.job.id; return; }
  S.look = look;
  if (S.job?.id !== id) S.job = { id };
  await follow();
});

(async () => {
  wire();
  try { S.meta = await api('meta'); } catch { show('upload'); return toast('The Mechdraw server does not answer. Start it with: python -m mechdraw serve'); }
  $('#limit').textContent = `${S.meta.max_mb} MB`;
  $('#cad-file').accept = S.meta.viewer.join();
  $('#cad-pick').title = `Opens ${S.meta.viewer.join(', ')}`;
  $('#agent').hidden = !S.meta.at_home;
  $('#materials').replaceChildren(...S.meta.materials.map(m => el('option', { value: m })));
  $('#examples').replaceChildren(...S.meta.examples.map(x => el('button', { class: 'link', onclick: guard(async () => { const f = new FormData(); f.append('example', x.id); await begin(await api('jobs', { method: 'POST', body: f })); }) }, `Try the ${x.name.toLowerCase()}`)));
  await route();
})();
