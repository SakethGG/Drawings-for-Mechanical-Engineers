// The AI review: how to start it, and the list where a person accepts, changes or rejects what it suggests.
// Everything that comes from a model or a CAD file is set as text, never as HTML.
const LOCAL = { 'X-Mechdraw': '1' };                     // see `local` in web/app.py
const json = (body, extra = {}) => ({ method: 'POST', headers: { 'Content-Type': 'application/json', ...extra }, body: JSON.stringify(body) });
const count = (n, t) => `${n} ${t}${n === 1 ? '' : 's'}`;

export function createReview({ S, el, api, toast, guard, follow, go, setBadge }) {
  const P = { ways: null, ways_of: null, mode: 'key', provider: '', url: '', models: [], model: '', note: '', again: false, open: {}, edit: null };
  const root = () => document.querySelector('#review');
  const review = () => S.job?.review;
  const all = r => [...r.items, ...r.views];
  const open_ = r => all(r).filter(i => i.state === 'proposed').length + r.questions.filter(q => q.state === 'open').length;

  // ------------------------------------------------------------ starting it
  async function ways() {
    if (P.ways_of !== S.job.id) {
      P.ways = await api(`jobs/${S.job.id}/ai`, { headers: LOCAL });
      P.ways_of = S.job.id;
      P.provider ||= (P.ways.providers.find(p => p.key) || P.ways.providers[0]).id;
    }
    return P.ways;
  }
  const chosen = () => P.ways.providers.find(p => p.id === P.provider);
  const connect = guard(async (key, remember) => {
    const r = await api('ai/models', json({ provider: P.provider, key, base_url: chosen().own_address ? P.url : '', remember }, LOCAL));
    P.models = r.models; P.model = r.default; chosen().key = r.key || 'none needed';
    if (!r.models.length) toast('This service lists no models');
    draw();
  });
  const start = guard(async () => {
    S.job = await api(`jobs/${S.job.id}/review`, json({ provider: P.provider, model: P.model, base_url: chosen().own_address ? P.url : '', note: P.note }, LOCAL));
    P.again = false;
    await follow();
  });
  async function copy(text, button) {
    try { await navigator.clipboard.writeText(text); button.textContent = 'Copied'; }
    catch { button.textContent = 'Select the text and copy it'; }
    setTimeout(() => button.textContent = 'Copy', 2500);
  }

  function withKey() {
    const p = chosen(), [least, most] = P.ways.requests;
    const pick = el('select', { id: 'ai-provider', onchange: e => { P.provider = e.target.value; P.models = []; P.model = ''; P.url = ''; draw(); } },
      ...P.ways.providers.map(q => el('option', { value: q.id, selected: q.id === P.provider }, q.name)));
    const url = p.own_address && el('div', { class: 'field' }, el('label', { htmlFor: 'ai-url' }, 'Address of the service'),
      el('input', { type: 'text', id: 'ai-url', value: P.url || p.base_url, placeholder: 'https://host/v1', oninput: e => P.url = e.target.value.trim() }));
    if (p.own_address && !P.url) P.url = p.base_url;
    const key = el('input', { type: 'password', id: 'ai-key', autocomplete: 'off', spellcheck: false, placeholder: { environment: 'Uses the key from the environment', saved: 'Uses the saved key', typed: 'Uses the key that you entered' }[p.key] || 'Paste your API key' });
    const remember = el('input', { type: 'checkbox', id: 'ai-remember' });
    const keyField = p.id !== 'ollama' && el('div', { class: 'field' }, el('label', { htmlFor: 'ai-key' }, 'API key ', p.keys && el('a', { href: p.keys, target: '_blank', rel: 'noopener noreferrer' }, 'Get one')), key,
      el('label', { class: 'tick' }, remember, 'Remember it on this computer, in a file that only your user account can read'),
      ['saved', 'typed'].includes(p.key) && el('button', { class: 'link', type: 'button', onclick: guard(async () => { await api('ai/forget', json({ provider: p.id, base_url: p.own_address ? P.url : '' }, LOCAL)); P.ways_of = null; P.models = []; await ways(); draw(); }) }, 'Forget this key'));
    const models = P.models.length > 0 && el('div', { class: 'field' }, el('label', { htmlFor: 'ai-model' }, 'Model. It should be able to read pictures'),
      el('select', { id: 'ai-model', onchange: e => { P.model = e.target.value; draw(); } }, el('option', { value: '' }, 'Choose a model'), ...P.models.map(m => el('option', { value: m, selected: m === P.model }, m))));
    const note = el('div', { class: 'field' }, el('label', { htmlFor: 'ai-note' }, 'What should it know? Load, speed, how the parts are made'), el('textarea', { id: 'ai-note', rows: 3, maxLength: 1500, value: P.note, oninput: e => P.note = e.target.value }));
    const where = p.id === 'ollama' ? 'Nothing leaves this computer.' : `Pictures of the sheets, part names and sizes go to ${p.id === 'other' ? 'the address above' : p.name}, which charges your account.`;
    return [el('div', { class: 'field' }, el('label', { htmlFor: 'ai-provider' }, 'Service'), pick), url, keyField, models || el('button', { class: 'btn', type: 'submit' }, 'Connect'),
      P.models.length > 0 && note, P.models.length > 0 && el('button', { class: 'btn main', type: 'button', disabled: !P.model, onclick: start }, 'Start the review'),
      el('p', { class: 'hint' }, `${where} One review of this set takes ${least} to ${most} requests.`)].filter(Boolean);
  }
  function withTool() {
    return [el('p', {}, 'Paste one of these into a terminal, or into the terminal of VS Code:'),
      ...P.ways.commands.map(c => { const b = el('button', { class: 'btn quiet', type: 'button', onclick: () => copy(c.text, b) }, 'Copy'); return el('div', { class: 'cmd' }, el('b', {}, c.name), b, el('pre', { tabIndex: 0 }, c.text)); }),
      (() => { const b = el('button', { class: 'btn quiet', type: 'button', onclick: () => copy(P.ways.task, b) }, 'Copy'); return el('div', { class: 'cmd' }, el('b', {}, 'Any other agent'), b, el('pre', { tabIndex: 0 }, P.ways.task)); })(),
      el('p', { class: 'hint' }, 'Keep this page open. What the tool finds appears here, and you decide about it here.')];
  }
  function intro() {
    const tabs = el('div', { class: 'seg small', role: 'group', 'aria-label': 'How to run the review' }, ...[['key', 'With an API key'], ['tool', 'With your own AI tool']].map(([v, t]) =>
      el('label', {}, el('input', { type: 'radio', name: 'ai-mode', checked: P.mode === v, onchange: () => { P.mode = v; draw(); } }), el('span', {}, t))));
    return el('form', { class: 'ask', autocomplete: 'off', onsubmit: e => { e.preventDefault(); if (P.mode === 'key' && !P.models.length) connect(document.querySelector('#ai-key')?.value.trim() || '', !!document.querySelector('#ai-remember')?.checked); } },
      el('h3', {}, 'Let an AI model review this set'),
      el('p', {}, 'It improves the views, suggests tolerances with a reason for each, and lists what only you can decide. No tolerance is printed before you accept it.'),
      tabs, ...(P.mode === 'key' ? withKey() : withTool()), review() && el('button', { class: 'link', type: 'button', onclick: () => { P.again = false; draw(); } }, 'Back to the suggestions'));
  }

  // A set from before the review has no list of features. Its own options draw it again.
  const again = guard(async () => { S.job = await api(`jobs/${S.job.id}/draw`, json(S.job.options || {})); P.ways_of = null; await follow(); });
  const old = () => el('div', { class: 'ask' }, el('h3', {}, 'Draw this set again first'),
    el('p', {}, 'It was drawn by an older version of Mechdraw, which did not save what a review needs. Drawing it again keeps your options. The new sheets replace the old ones and can look different.'),
    el('button', { class: 'btn main', type: 'button', onclick: again }, 'Draw it again'));

  // ------------------------------------------------------------ deciding
  const decide = guard(async change => {
    S.job.review = await api(`jobs/${S.job.id}/decide`, json(change));
    P.edit = null;
    draw();
  });
  const print = guard(async () => { S.job = await api(`jobs/${S.job.id}/apply`, { method: 'POST' }); await follow(); });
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
    const ids = [...new Set([...sheets.filter(s => s.part).map(s => s.part), ...all(r).map(i => i.part), ...r.questions.map(q => q.part)])].filter(Boolean);
    return [
      r.summary && el('p', { class: 'summary' }, r.summary),
      el('p', { class: 'hint' }, `${r.by}, ${r.made}. ${n('accepted')} accepted, ${n('rejected')} rejected, ${n('proposed')} open.`),
      group('', 'Whole set', '', null, r),
      ...ids.map(id => group(id, names[id]?.name || id, r.roles[id], sheets.find(s => s.part === id)?.page ?? null, r)),
      r.problems?.length > 0 && el('details', { open: P.open._ ?? false, ontoggle: e => { if (e.target.isConnected) P.open._ = e.target.open; } }, el('summary', {}, el('span', {}, 'Left out'), el('em', {}, String(r.problems.length))), el('div', { class: 'group' }, el('p', { class: 'hint' }, 'These suggestions did not fit the part, or a step failed.'), el('ul', {}, ...r.problems.map(p => el('li', {}, p))))),
      el('button', { class: 'link', type: 'button', onclick: guard(async () => { await ways(); P.again = true; draw(); }) }, 'Run another review'),
      el('div', { class: 'print' }, el('p', { class: 'hint' }, r.pending ? 'The sheets do not show your latest decisions yet.' : 'The sheets show what you have accepted.'), el('button', { class: 'btn main', type: 'button', disabled: !r.pending, onclick: print }, 'Draw with my decisions')),
    ].filter(Boolean);
  }

  // ------------------------------------------------------------ on the page
  function draw() {
    const r = review(), box = root(), top = box.scrollTop;
    setBadge(r ? open_(r) : 0);
    if (S.tab !== 'review') return;
    if (S.job.outdated) box.replaceChildren(old());
    else if (r && !P.again) box.replaceChildren(...list(r));
    else if (P.ways_of === S.job.id) box.replaceChildren(intro());
    else {
      box.replaceChildren(el('p', { class: 'hint' }, 'One moment'));
      ways().then(draw, e => box.replaceChildren(el('p', { class: 'hint' }, e.message)));
    }
    box.scrollTop = top;
  }
  // An AI tool in a terminal writes its findings next to the drawings, so look there while the panel is open.
  setInterval(async () => {
    if (S.tab !== 'review' || document.hidden || document.querySelector('#sheets').hidden || S.job?.state !== 'done' || root().contains(document.activeElement) && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
    const id = S.job.id;
    try {
      const j = await api('jobs/' + id);
      if (S.job?.id !== id || S.job.state !== 'done') return;
      if (j.state !== 'done') return follow();
      if (JSON.stringify(j.review) !== JSON.stringify(S.job.review)) { S.job.review = j.review; P.again = false; draw(); }
    } catch { /* the next look may work */ }
  }, 4000);
  return { draw, reset() { P.open = {}; P.edit = null; }, turned() { P.open = Object.fromEntries(Object.entries(P.open).filter(([k]) => k === '' || k === '_')); } };
}
