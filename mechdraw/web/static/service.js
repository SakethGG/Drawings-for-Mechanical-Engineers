// The ways to ask an AI model, used by the review, the rebuild test and the chat: Claude Code or Codex on this computer with the plan of the person,
// a service with an API key, or a tool of the person's own in a terminal. What is chosen here holds for all. A key goes to the server once and never comes back.
export const LOCAL = { 'X-Mechdraw': '1' };              // see `local` in web/app.py
export const json = (body, extra = {}) => ({ method: 'POST', headers: { 'Content-Type': 'application/json', ...extra }, body: JSON.stringify(body) });
export const count = (n, t) => `${n} ${t}${n === 1 ? '' : 's'}`;

export function createService({ S, el, api, toast, guard, follow, redraw }) {
  let kept = {};
  try { kept = JSON.parse(localStorage.getItem('mechdraw-ai') || '{}'); } catch {}
  const P = { ways: null, ways_of: null, programs: [], mode: ['plan', 'key', 'tool'].includes(kept.mode) ? kept.mode : kept.model ? 'key' : 'plan', who: kept.who || '',
    provider: kept.provider || '', url: kept.url || '', models: [], model: kept.model || '', auto: !!kept.auto };
  const remember = () => { try { localStorage.setItem('mechdraw-ai', JSON.stringify({ mode: P.mode, who: P.who, provider: P.provider, url: P.url, model: P.model, auto: P.auto })); } catch {} };

  async function ways(again) {
    if (P.ways_of !== S.job.id || again) {
      P.ways = await api(`jobs/${S.job.id}/ai${again ? '?check=true' : ''}`, { headers: LOCAL });
      P.ways_of = S.job.id;
      P.programs = P.ways.programs;
      if (!P.ways.providers.some(p => p.id === P.provider)) P.provider = (P.ways.providers.find(p => p.key) || P.ways.providers[0]).id;
    }
    return P.ways;
  }
  const chosen = () => P.ways.providers.find(p => p.id === P.provider);
  const where = () => ({ provider: P.provider, base_url: chosen().own_address ? P.url : '' });
  const connect = guard(async (key, keep) => {
    const r = await api('ai/models', json({ ...where(), key, remember: keep }, LOCAL));
    P.models = r.models; P.model = r.models.includes(P.model) ? P.model : r.default; chosen().key = r.key || 'none needed';
    if (!r.models.length) toast('This service lists no models');
    remember(); redraw();
  });

  // ------------------------------------------------------------ with a plan
  const able = () => P.programs.filter(p => p.installed && p.signed_in);
  /** Who answers: the program that was chosen, or the first one that can. {p: the program, model: empty for the one that it takes by itself} */
  function who() {
    const [id, model] = P.who.split('|'), p = able().find(q => q.id === id);
    return p ? { p, model: p.models.some(m => m.id === model) ? model : '' } : { p: able()[0], model: '' };
  }
  /** What has been used stays the choice, also when the other program can be used again. */
  const use = ({ p, model }) => { P.who = `${p.id}|${model}`; remember(); };
  function picker(id, changed) {
    const now = who(), one = (p, m) => el('option', { value: `${p.id}|${m?.id || ''}`, selected: p === now.p && (m?.id || '') === now.model }, m ? `${p.name}, ${m.name}` : p.name);
    return el('select', { id, title: 'Who answers, and with which model', onchange: e => { P.who = e.target.value; remember(); changed(); } }, ...P.programs.map(p => el('optgroup', { label: `With your ${p.plan}` },
      ...(able().includes(p) ? [one(p), ...p.models.map(m => one(p, m))] : [el('option', { disabled: true }, `${p.name}: ${p.installed ? 'not signed in' : 'not installed'}`)]))));
  }
  const charged = p => p.by_plan ? `count towards the limits of your ${p.plan}` : `are charged to the account that ${p.name} uses`;
  /** What to do when neither program can be used yet. check: looks again. */
  function missing(check) {
    const button = el('button', { class: 'btn', type: 'button', onclick: async () => { button.disabled = true; try { await check(); } finally { button.disabled = false; } } }, 'Check again');
    return [el('p', {}, 'With a Claude or ChatGPT plan you need no API key. Claude Code or Codex does the work on this computer, and it counts towards your plan. One of the two is enough:'),
      ...P.programs.map(p => el('div', { class: 'cmd' }, el('b', {}, p.name), el('span', { class: 'hint' }, `for a ${p.plan}`),
        p.installed ? el('p', {}, 'It is installed, but nobody is signed in. Type this into a terminal and sign in there:') : el('p', {}, el('a', { href: p.install, target: '_blank', rel: 'noopener noreferrer' }, 'Install it'), ', then type this into a terminal and sign in there:'),
        el('pre', { tabIndex: 0 }, p.sign_in))),
      button, el('p', { class: 'hint' }, 'Mechdraw never sees your password.')];
  }
  const recheck = guard(async () => { await ways(true); redraw(); });
  function withPlan({ go, begin, sends, requests, extra = [] }) {
    const { p } = who(), [least, most] = requests;
    if (!p) return missing(recheck);
    return [el('div', { class: 'field' }, el('label', { htmlFor: 'ai-who' }, 'Who does it'), picker('ai-who', redraw)), ...extra, el('button', { class: 'btn main', type: 'button', onclick: begin }, go),
      el('p', { class: 'hint' }, `${p.name} runs on this computer, signed in by you. ${sends} go to ${p.maker}. This takes ${least} to ${most} requests, which ${charged(p)}.`)];
  }

  // ------------------------------------------------------------ with a key, or in a terminal
  /** Starts a review or a rebuild with what was chosen. */
  async function start(kind, more = {}) {
    await ways();
    const { p, model } = who();
    if (P.mode === 'plan' && !p) throw new Error('Neither Claude Code nor Codex can be used at the moment. Install one of them and sign in');
    if (P.mode === 'plan') use({ p, model });
    const by = P.mode === 'plan' ? { provider: p.id, model } : { ...where(), model: P.model };
    S.job = await api(`jobs/${S.job.id}/${kind}`, json({ ...by, ...more }, LOCAL));
    await follow();
  }
  async function copy(text, button) {
    try { await navigator.clipboard.writeText(text); button.textContent = 'Copied'; }
    catch { button.textContent = 'Select the text and copy it'; }
    setTimeout(() => button.textContent = 'Copy', 2500);
  }

  /** The fields for a service with a key. go: text of the button that starts, begin: what it does, sends: what goes to the service, extra: more fields. */
  function withKey({ go, begin, sends, requests, extra = [] }) {
    const p = chosen(), [least, most] = requests;
    const pick = el('select', { id: 'ai-provider', onchange: e => { P.provider = e.target.value; P.models = []; P.model = ''; P.url = ''; redraw(); } },
      ...P.ways.providers.map(q => el('option', { value: q.id, selected: q.id === P.provider }, q.name)));
    if (p.own_address && !P.url) P.url = p.base_url;
    const url = p.own_address && el('div', { class: 'field' }, el('label', { htmlFor: 'ai-url' }, 'Address of the service'),
      el('input', { type: 'text', id: 'ai-url', value: P.url, placeholder: 'https://host/v1', oninput: e => P.url = e.target.value.trim() }));
    const key = el('input', { type: 'password', id: 'ai-key', autocomplete: 'off', spellcheck: false, placeholder: { environment: 'Uses the key from the environment', saved: 'Uses the saved key', typed: 'Uses the key that you entered' }[p.key] || 'Paste your API key' });
    const keyField = p.id !== 'ollama' && el('div', { class: 'field' }, el('label', { htmlFor: 'ai-key' }, 'API key ', p.keys && el('a', { href: p.keys, target: '_blank', rel: 'noopener noreferrer' }, 'Get one')), key,
      el('label', { class: 'tick' }, el('input', { type: 'checkbox', id: 'ai-remember' }), 'Remember it on this computer, in a file that only your user account can read'),
      ['saved', 'typed'].includes(p.key) && el('button', { class: 'link', type: 'button', onclick: guard(async () => { await api('ai/forget', json(where(), LOCAL)); P.ways_of = null; P.models = []; await ways(); redraw(); }) }, 'Forget this key'));
    const models = P.models.length > 0 && el('div', { class: 'field' }, el('label', { htmlFor: 'ai-model' }, 'Model. It should be able to read pictures'),
      el('select', { id: 'ai-model', onchange: e => { P.model = e.target.value; remember(); redraw(); } }, el('option', { value: '' }, 'Choose a model'), ...P.models.map(m => el('option', { value: m, selected: m === P.model }, m))));
    const goes = p.id === 'ollama' ? 'Nothing leaves this computer.' : `${sends} go to ${p.id === 'other' ? 'the address above' : p.name}, which charges your account.`;
    return [el('div', { class: 'field' }, el('label', { htmlFor: 'ai-provider' }, 'Service'), pick), url, keyField, models || el('button', { class: 'btn', type: 'submit' }, 'Connect'),
      ...(P.models.length ? [...extra, el('button', { class: 'btn main', type: 'button', disabled: !P.model, onclick: begin }, go)] : []),
      el('p', { class: 'hint' }, `${goes} This takes ${least} to ${most} requests.`)].filter(Boolean);
  }
  /** Commands for a tool in a terminal, with a button to copy each. */
  function commands({ commands, task }) {
    const one = (name, text) => { const b = el('button', { class: 'btn quiet', type: 'button', onclick: () => copy(text, b) }, 'Copy'); return el('div', { class: 'cmd' }, el('b', {}, name), b, el('pre', { tabIndex: 0 }, text)); };
    return [el('p', {}, 'Paste one of these into a terminal, or into the terminal of VS Code:'), ...commands.map(c => one(c.name, c.text)), one('Any other agent', task)];
  }
  /** The form around all ways. */
  function form({ title, about, key, tool, back, name }) {
    const tabs = el('div', { class: 'seg small', role: 'group', 'aria-label': 'How to pay for it' }, ...[['plan', 'Claude or ChatGPT plan'], ['key', 'API key'], ['tool', 'Terminal']].map(([v, t]) =>
      el('label', {}, el('input', { type: 'radio', name, checked: P.mode === v, onchange: () => { P.mode = v; remember(); redraw(); } }), el('span', {}, t))));
    return el('form', { class: 'ask', autocomplete: 'off', onsubmit: e => { e.preventDefault(); if (P.mode === 'key' && !P.models.length) connect(document.querySelector('#ai-key')?.value.trim() || '', !!document.querySelector('#ai-remember')?.checked); } },
      el('h3', {}, title), ...about.map(t => el('p', {}, t)), tabs, ...(P.mode === 'plan' ? withPlan(key) : P.mode === 'key' ? withKey(key) : tool()), back && el('button', { class: 'link', type: 'button', onclick: back[1] }, back[0]));
  }
  // A set from an older version lacks data. Its own options draw it again.
  const again = guard(async () => { S.job = await api(`jobs/${S.job.id}/draw`, json(S.job.options || {})); P.ways_of = null; await follow(); });
  const old = what => el('div', { class: 'ask' }, el('h3', {}, 'Draw this set again first'),
    el('p', {}, `It was drawn by an older version of Mechdraw, which did not save what ${what} needs. Drawing it again keeps your options. The new sheets replace the old ones and can look different.`),
    el('button', { class: 'btn main', type: 'button', onclick: again }, 'Draw it again'));
  /** Can a test start by itself after a drawing? */
  const set = () => P.mode === 'plan' ? !P.programs.length || able().length > 0 : !!P.model;
  return { P, ways, start, commands, form, old, remember, who, use, picker, missing, charged, set, ready: () => P.ways_of === S.job.id };
}
