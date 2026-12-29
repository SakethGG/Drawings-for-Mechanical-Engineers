// The AI review: how to start it, and the list where a person accepts, changes or rejects what it suggests.
// Everything that comes from a model or a CAD file is set as text, never as HTML.
import { LOCAL, count, json } from './service.js';

export function createReview({ S, el, api, guard, follow, go, setBadge, service }) {
  const P = { note: '', again: false, parts: null, open: {}, edit: null };                  // parts: the ones to review, or null for all
  const root = () => document.querySelector('#review');
  const review = () => S.job?.review;
  const all = r => [...r.items, ...r.views];
  const open_ = r => all(r).filter(i => i.state === 'proposed').length + r.questions.filter(q => q.state === 'open').length;

  // ------------------------------------------------------------ starting it
  const start = guard(async () => { const parts = (P.parts || []).join(','); await service.start('review', { note: P.note, parts }); P.again = false; P.parts = null; });
  function intro() {
    const w = service.P.ways.review, made = S.job.result.sheets.filter(s => s.part), here = S.job.result.sheets[S.page];
    if (!made.length) return el('p', { class: 'hint' }, 'This set has no detail sheets. Turn them on under "Sheets to draw".');
    const n = P.parts?.length || made.length, step = w.requests.map((v, i) => (v - w.one[i]) / Math.max(made.length - 1, 1));
    const some = here?.part ? [here.part] : null, left = review()?.left?.filter(id => made.some(s => s.part === id)) || [], same = a => JSON.stringify(a) === JSON.stringify(P.parts);
    const choice = [[null, `All ${count(made.length, 'part')}`], left.length && [left, `The ${count(left.length, 'part')} that ${left.length === 1 ? 'is' : 'are'} left`], some && made.length > 1 && [some, `Only ${here.title}, the sheet that is open`],
      P.parts && !same(left) && !same(some) && [P.parts, `Only ${count(P.parts.length, 'part')}`]].filter(Boolean);
    const scope = choice.length > 1 && el('div', { class: 'field' }, el('label', { htmlFor: 'ai-scope' }, 'Which parts'), el('select', { id: 'ai-scope', onchange: e => { P.parts = choice[e.target.value][0]; draw(); } },
      ...choice.map(([ids, text], i) => el('option', { value: i, selected: same(ids) }, text))));
    const note = el('div', { class: 'field' }, el('label', { htmlFor: 'ai-note' }, 'What should it know? Load, speed, how the parts are made'), el('textarea', { id: 'ai-note', rows: 3, maxLength: 1500, value: P.note, oninput: e => P.note = e.target.value }));
    return service.form({ name: 'ai-mode', title: 'Let an AI model review this set',
      about: ['It improves the views, suggests tolerances with a reason for each, and lists what only you can decide. No tolerance is printed before you accept it.'],
      key: { go: 'Start the review', begin: start, sends: 'Pictures of the sheets, part names and sizes', requests: w.one.map((v, i) => Math.round(v + step[i] * (n - 1))), extra: [scope, note].filter(Boolean) },
      tool: () => [...service.commands(w), el('p', { class: 'hint' }, 'Keep this page open. What the tool finds appears here, and you decide about it here.')],
      back: review() && ['Back to the suggestions', () => { P.again = false; P.parts = null; draw(); }] });
  }

  // ------------------------------------------------------------ deciding
  const decide = guard(async change => {
    S.job.review = await api(`jobs/${S.job.id}/decide`, json(change));
    P.edit = null;
    draw();
  });
  const print = guard(async () => { S.job = await api(`jobs/${S.job.id}/apply${await service.wish()}`, { method: 'POST', headers: LOCAL }); await follow(); });
  const choose = (i, state, text) => el('button', { type: 'button', class: 'pick ' + state, 'aria-pressed': String(i.state === state), onclick: () => decide({ [i.id]: { state: i.state === state ? 'proposed' : state } }) }, text);

  function tolerance(i) {
    const input = P.edit === i.id && el('input', { type: 'text', value: String(i.value), maxLength: 20, 'aria-label': `Value for ${i.label}` });
    return el('li', { class: 'sug ' + i.state },
      el('b', {}, i.text), el('span', { class: 'on' }, i.label),
      el('p', {}, i.reason), i.effect && el('p', { class: 'effect' }, i.effect),
      i.confidence !== 'high' && el('p', { class: i.confidence === 'low' ? 'unsure' : 'hint' }, i.confidence === 'low' ? 'The model is not sure about this one.' : 'The model is fairly sure.'),
      i.suggested != null && String(i.suggested) !== String(i.value) && el('p', { class: 'hint' }, `You changed this. The suggestion was ${i.suggested}.`),
      i.stale && el('p', { class: 'unsure' }, 'This feature is no longer on the sheet.'),
      input ? el('form', { class: 'edit change', onsubmit: e => { e.preventDefault(); decide({ [i.id]: { state: 'accepted', value: input.value.trim() } }); } }, input, el('button', { class: 'btn' }, 'Accept'), el('button', { class: 'btn quiet', type: 'button', onclick: () => { P.edit = null; draw(); } }, 'Cancel'),
        i.type === 'size' && el('small', {}, 'A class such as H7, or limits such as +0.1/-0.05'))
        : el('div', { class: 'picks' }, !i.stale && choose(i, 'accepted', i.state === 'accepted' ? 'Accepted' : 'Accept'), !i.stale && el('button', { type: 'button', class: 'pick', onclick: () => { P.edit = i.id; draw(); root().querySelector('.change input')?.select(); } }, 'Change'), choose(i, 'rejected', i.state === 'rejected' ? 'Rejected' : 'Reject')));
  }
  const view = v => el('li', { class: 'sug view ' + v.state }, el('b', {}, 'Views'), el('span', { class: 'on' }, v.changes.join('; ')), el('p', {}, v.reason),
    el('div', { class: 'picks' }, choose(v, 'accepted', v.state === 'accepted' ? 'Kept' : 'Keep'), choose(v, 'rejected', v.state === 'rejected' ? 'Undone' : 'Undo')));
  function question(q) {
    const input = el('input', { type: 'text', value: q.answer, maxLength: 400, placeholder: 'Your answer', 'aria-label': q.question });
    if (q.topic === 'material') input.setAttribute('list', 'materials');
    const goes = q.part && ['material', 'finish'].includes(q.topic);
    return el('li', { class: 'sug question ' + (q.state === 'open' ? 'proposed' : 'accepted') }, el('b', {}, q.question), q.why && el('p', {}, q.why),
      el('form', { class: 'edit', onsubmit: e => { e.preventDefault(); decide({ [q.id]: { answer: input.value.trim(), state: 'done' } }); } }, input, el('button', { class: 'btn quiet' }, q.state === 'open' ? 'Save' : 'Saved')),
      goes && el('small', {}, `Goes into the title block as the ${q.topic}.`));
  }
  function group(id, title, role, page, r) {
    const items = r.items.filter(i => i.part === id), views = r.views.filter(v => v.part === id), questions = r.questions.filter(q => q.part === id);
    if (!items.length && !views.length && !questions.length) return null;
    const left = open_({ items, views, questions }), wait = items.filter(i => i.state === 'proposed' && !i.stale);
    const here = page != null && S.job.result.sheets[S.page]?.page === page;
    return el('details', { open: P.open[id] ?? (here || page == null), ontoggle: e => {
      if (!e.target.isConnected || P.open[id] === e.target.open) return;
      P.open[id] = e.target.open;
      if (e.target.open && page != null && !here) go(S.job.result.sheets.findIndex(s => s.page === page));
    } }, el('summary', {}, el('span', {}, title), el('em', {}, left ? `${left} open` : 'Done')),
    el('div', { class: 'group' }, role && el('p', { class: 'hint' }, role),
      el('ul', {}, ...views.map(view), ...items.map(tolerance), ...questions.map(question)),
      wait.length > 1 && el('button', { class: 'link', type: 'button', onclick: () => decide(Object.fromEntries(wait.map(i => [i.id, { state: 'accepted' }]))) }, `Accept the ${wait.length} open tolerances of this part`)));
  }
  function list(r) {
    const n = s => all(r).filter(i => i.state === s).length, sheets = S.job.result.sheets, names = Object.fromEntries(S.job.result.parts.map(p => [p.id, p]));
    const again = parts => guard(async () => { await service.ways(); P.again = true; P.parts = parts; draw(); }), left = (r.left || []).filter(id => sheets.some(s => s.part === id));
    const ids = [...new Set([...sheets.filter(s => s.part).map(s => s.part), ...all(r).map(i => i.part), ...r.questions.map(q => q.part)])].filter(Boolean);
    return [
      r.summary && el('p', { class: 'summary' }, r.summary),
      el('p', { class: 'hint' }, `${r.by}, ${r.made}. ${n('accepted')} accepted, ${n('rejected')} rejected, ${n('proposed')} open.`),
      group('', 'Whole set', '', null, r),
      ...ids.map(id => group(id, names[id]?.name || id, r.roles[id], sheets.find(s => s.part === id)?.page ?? null, r)),
      left.length > 0 && el('div', { class: 'verdict bad' }, el('b', {}, `${count(left.length, 'part')} left`), el('span', {}, `The review stopped early. ${r.stopped || ''}`), el('button', { class: 'btn', type: 'button', onclick: again(left) }, left.length === 1 ? 'Go on with it' : 'Go on with them')),
      r.problems?.length > 0 && el('details', { open: P.open._ ?? false, ontoggle: e => { if (e.target.isConnected) P.open._ = e.target.open; } }, el('summary', {}, el('span', {}, 'Left out'), el('em', {}, String(r.problems.length))), el('div', { class: 'group' }, el('p', { class: 'hint' }, 'These suggestions did not fit the part, or a step failed.'), el('ul', {}, ...r.problems.map(p => el('li', {}, p))))),
      el('button', { class: 'link', type: 'button', onclick: again(null) }, 'Run another review'),
      el('div', { class: 'print' }, el('p', { class: 'hint' }, r.pending ? 'The sheets do not show your latest decisions yet.' : 'The sheets show what you have accepted.'), el('button', { class: 'btn main', type: 'button', disabled: !r.pending, onclick: print }, 'Draw with my decisions')),
    ].filter(Boolean);
  }

  // ------------------------------------------------------------ on the page
  function draw() {
    const r = review(), box = root(), top = box.scrollTop;
    setBadge(r ? open_(r) : 0);
    if (S.tab !== 'review') return box.replaceChildren();              // two forms with the same fields must not stand side by side
    if (S.job.outdated) box.replaceChildren(service.old('a review'));
    else if (r && !P.again) box.replaceChildren(...list(r));
    else if (service.ready()) box.replaceChildren(intro());
    else {
      box.replaceChildren(el('p', { class: 'hint' }, 'One moment'));
      service.ways().then(draw, e => box.replaceChildren(el('p', { class: 'hint' }, e.message)));
    }
    box.scrollTop = top;
  }
  return { draw, news() { P.again = false; P.parts = null; draw(); }, reset() { P.open = {}; P.edit = null; P.parts = null; }, turned() { P.open = Object.fromEntries(Object.entries(P.open).filter(([k]) => k === '' || k === '_')); } };
}
