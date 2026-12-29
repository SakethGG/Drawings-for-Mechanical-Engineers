// The rebuild test: somebody who sees only a sheet builds the part again, and the result is compared with the model.
// Everything that comes from a model or a CAD file is set as text, never as HTML.
import { LOCAL, count } from './service.js';

export function createRebuild({ S, el, api, guard, follow, go, setBadge, service, openReview }) {
  const P = { again: null, open: {}, box: null, box_of: '', n: 0 };    // again: the parts to test, when the form is open although there are results. n: see option
  const root = () => document.querySelector('#rebuild');
  const sheets = () => S.job.result.sheets.filter(s => s.part);
  const names = { passed: 'Same part', failed: 'Differs', open: 'Cannot be built', old: 'Sheet has changed', none: 'Not tested' };
  const of = pid => S.job.rebuild?.[pid];
  const state = pid => { const r = of(pid); return !r ? 'none' : r.valid ? r.state : 'old'; };
  const kind = pid => ({ passed: 'ok', failed: 'bad', open: 'bad' })[state(pid)] || 'none';
  const inch = r => r.units === 'in';
  const volume = (r, v) => inch(r) ? `${(v / 16387.064).toLocaleString('en', { minimumFractionDigits: 4, maximumFractionDigits: 4 })} in³` : `${v.toLocaleString('en', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} mm³`;
  const length = (r, v) => inch(r) ? `${(v / 25.4).toFixed(4)} in` : `${v.toFixed(3)} mm`;
  const percent = r => { const d = 100 * (r.rebuilt - r.volume) / r.volume; return `${d > 0 ? '+' : ''}${d.toFixed(Math.abs(d) < 1 ? 3 : 1).replace(/^-(0\.0+)$/, '$1')} %`; };

  // ------------------------------------------------------------ starting it
  const start = guard(async () => { const parts = (P.again || []).join(','); P.again = null; await service.start('rebuild', { parts }); });
  const prepare = async again => { P.box = await api(`jobs/${S.job.id}/readers?again=${again}&parts=${(P.again || []).join(',')}`, { method: 'POST', headers: LOCAL }); P.box_of = S.job.id; S.job.readers = P.box.parts; draw(); };
  const compare = guard(async () => { S.job = await api(`jobs/${S.job.id}/compare`, { method: 'POST', headers: LOCAL }); P.again = null; await follow(); });
  function withTool() {
    const button = (cls, text, again) => el('button', { class: cls, type: 'button', onclick: guard(async e => { e.target.disabled = true; try { await prepare(again); } finally { e.target.disabled = false; } }) }, text);
    const there = Object.keys(S.job.readers || {}).length > 0;
    if (P.box_of !== S.job.id) return [el('p', {}, 'The sheets go into a folder of their own, outside of this project, so that your tool finds nothing else about the parts.'),
      there && el('p', {}, 'They have been prepared before.'), button('btn main', there ? 'Go on with them' : 'Prepare the sheets', false), there && button('link', 'Prepare them anew and throw away what has been built from them', true)].filter(Boolean);
    const got = Object.values(S.job.readers || {}), done = got.filter(v => v === 'done').length;
    return [...service.commands(P.box), el('p', {}, done ? `Your tool has built ${done} of ${count(got.length, 'part')}.` : `Your tool has not finished a part yet. Keep this page open.`),
      el('button', { class: 'btn main', type: 'button', disabled: !done, onclick: compare }, 'Compare with the model'),
      done > 0 && button('link', 'Prepare the sheets anew and throw away what it has built', true)].filter(Boolean);
  }
  const always = e => { service.P.auto = e.target.checked; service.remember(); };
  const asks = n => ({ sends: 'Pictures of the detail sheets', requests: service.P.ways.rebuild.requests.map(v => v * n) });
  function intro() {
    const n = P.again?.length || sheets().length;
    const auto = el('label', { class: 'tick' }, el('input', { type: 'checkbox', checked: service.P.auto, onchange: always }), 'Do this after every drawing, before the sheets are shown');
    return service.form({ name: 'ai-mode-rebuild', title: P.again && n < sheets().length ? `Test ${count(n, 'sheet')} again` : 'Can the parts be made from these sheets?',
      about: ['An AI model gets a sheet and nothing else, and builds the part again. Every size it uses has to be printed on the sheet: the program refuses all others.', 'Then the program compares volume and shape with your model. If they differ, the sheet has a gap or can be misread.'],
      key: { go: 'Start the test', begin: start, ...asks(n), extra: [auto] }, tool: withTool,
      back: S.job.rebuild && Object.keys(S.job.rebuild).length ? ['Back to the results', () => { P.again = null; draw(); }] : null });
  }

  // ------------------------------------------------------------ before there are drawings
  const on = document.querySelector('#agent-on'), box = document.querySelector('#agent-who');
  /** The switch above "Generate drawings": shall an agent do this as soon as the set is drawn? The same choice as the tick in the form. n: how many detail sheets there will be. */
  function option(n = P.n) {
    const say = text => box.replaceChildren(el('p', { class: 'hint' }, text));
    P.n = n;
    on.disabled = !n;
    on.checked = n > 0 && service.P.auto;
    document.querySelector('#agent-why').textContent = n ? 'From the finished sheets alone, to show whether a size is missing. Without it, no AI is used.' : 'It needs detail sheets, and this set will have none.';
    if (!on.checked || document.querySelector('#setup').hidden) return box.replaceChildren();
    if (!service.ready()) { say('One moment'); return service.ways().then(() => option(), e => say(e.message)); }
    box.replaceChildren(service.form({ name: 'ai-mode-option', about: service.P.mode === 'key' || service.who().p ? [] : ['Nobody can do this yet. The set is drawn all the same.'], key: asks(n) }));
  }
  on.addEventListener('change', async e => { always(e); await option(); if (on.checked) box.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); });

  // ------------------------------------------------------------ results
  function part(s) {
    const r = of(s.part), how = state(s.part), here = S.job.result.sheets[S.page]?.page === s.page, i = S.job.result.sheets.indexOf(s);
    const body = !r ? [el('p', { class: 'hint' }, 'Nobody has built this part from its sheet yet.')] : how === 'old' ? [el('p', { class: 'hint' }, 'The sheet has changed since the test, so the result no longer counts.')] : [
      r.volume != null && el('dl', {}, ...[['Volume in the model', volume(r, r.volume)], ['Built from the sheet', volume(r, r.rebuilt)], ['Difference', percent(r)], ['Largest distance', `${length(r, r.off)}, ${length(r, r.tolerance)} allowed`]].flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, v)])),
      r.refused && el('p', {}, 'The steps of the reader cannot be built from what is printed:'), r.refused && el('ul', {}, ...r.refused.split('\n').map(t => el('li', { class: 'miss' }, t))),
      r.differences?.length > 0 && el('ul', {}, ...r.differences.map(d => el('li', { class: 'miss' }, d.text)), r.more > 0 && el('li', {}, `And ${r.more} more`)),
      r.missing.length > 0 && el('p', {}, 'The reader did not find on the sheet:'), r.missing.length > 0 && el('ul', {}, ...r.missing.map(t => el('li', { class: 'miss' }, t))),
      el('p', { class: 'hint' }, `${r.by}, ${r.made}${r.tries > 1 ? `, ${r.tries} readings` : ''}`)];
    return el('details', { open: P.open[s.part] ?? here, ontoggle: e => {
      if (!e.target.isConnected || P.open[s.part] === e.target.open) return;
      P.open[s.part] = e.target.open;
      if (e.target.open && !here) go(i);
    } }, el('summary', {}, el('span', {}, s.title), el('em', { class: kind(s.part) }, names[how])), el('div', { class: 'group' }, ...body.filter(Boolean),
      how !== 'passed' && s.no_size?.length > 0 && el('p', { class: 'hint' }, `The notes on this sheet leave ${count(s.no_size.length, 'shape')} to the CAD model. It cannot pass until they are shown and have a size.`),
      how !== 'passed' && el('button', { class: 'link', type: 'button', onclick: () => ask([s.part]) }, 'Test this sheet')));
  }
  const ask = guard(async parts => { await service.ways(); P.again = parts; P.box_of = ''; draw(); });
  function list() {
    const all = sheets(), n = k => all.filter(s => state(s.part) === k).length, same = n('passed'), bad = n('failed') + n('open'), left = all.filter(s => state(s.part) !== 'passed').map(s => s.part);
    return [
      el('div', { class: 'verdict ' + (bad ? 'bad' : same === all.length ? 'ok' : '') }, el('b', {}, same === all.length ? 'Every sheet gave the same part' : bad ? `${count(bad, 'sheet')} did not give the same part` : `${same} of ${count(all.length, 'sheet')} proven`),
        el('span', {}, same === all.length ? 'Volume and shape agree with the model.' : `${same} the same, ${bad} different, ${all.length - same - bad} not tested`)),
      ...all.map(part),
      bad > 0 && el('p', { class: 'hint' }, 'A difference is a gap on the sheet or a mistake of the reader. Look at these places first. The AI review gets this list too, and can change the views of these sheets.'),
      bad > 0 && el('button', { class: 'btn quiet', type: 'button', onclick: openReview }, 'Open the AI review'),
      left.length > 0 && left.length < all.length && el('button', { class: 'btn', type: 'button', onclick: () => ask(left) }, left.length > 1 ? `Test the other ${left.length} sheets` : `Test ${left.length && all.find(s => s.part === left[0]).number} again`),
      el('button', { class: 'link', type: 'button', onclick: () => ask([]) }, 'Test all sheets again'),
      el('p', { class: 'hint' }, 'This proves that the sizes on a sheet are complete and fit the model. It says nothing about tolerances, material or whether the design is right.'),
    ].filter(Boolean);
  }

  // ------------------------------------------------------------ on the page
  function draw() {
    const box = root(), top = box.scrollTop, have = S.job?.rebuild && Object.keys(S.job.rebuild).length;
    setBadge(sheets().filter(s => kind(s.part) === 'bad').length);
    if (S.tab !== 'rebuild') return box.replaceChildren();              // two forms with the same fields must not stand side by side
    if (!sheets().length) box.replaceChildren(el('p', { class: 'hint' }, 'This set has no detail sheets. Turn them on under "Sheets to draw".'));
    else if (!S.job.testable) box.replaceChildren(service.old('this test'));
    else if (have && !P.again) box.replaceChildren(...list());
    else if (service.ready()) box.replaceChildren(intro());
    else {
      box.replaceChildren(el('p', { class: 'hint' }, 'One moment'));
      service.ways().then(draw, e => box.replaceChildren(el('p', { class: 'hint' }, e.message)));
    }
    box.scrollTop = top;
  }
  return { draw, option, state, kind, label: pid => names[state(pid)], volume, percent, reset() { P.open = {}; P.again = null; }, turned() { P.open = {}; } };
}
