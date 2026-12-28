// The two ways to ask an AI model, used by the review and by the rebuild test: a service with an API key, or a tool of the person's own.
// What is chosen here holds for both. A key goes to the server once and never comes back.
export const LOCAL = { 'X-Mechdraw': '1' };              // see `local` in web/app.py
export const json = (body, extra = {}) => ({ method: 'POST', headers: { 'Content-Type': 'application/json', ...extra }, body: JSON.stringify(body) });
export const count = (n, t) => `${n} ${t}${n === 1 ? '' : 's'}`;

export function createService({ S, el, api, toast, guard, follow, redraw }) {
  let kept = {};
  try { kept = JSON.parse(localStorage.getItem('mechdraw-ai') || '{}'); } catch {}
  const P = { ways: null, ways_of: null, mode: 'key', provider: kept.provider || '', url: kept.url || '', models: [], model: kept.model || '', auto: !!kept.auto };
  const remember = () => { try { localStorage.setItem('mechdraw-ai', JSON.stringify({ provider: P.provider, url: P.url, model: P.model, auto: P.auto })); } catch {} };

  async function ways() {
    if (P.ways_of !== S.job.id) {
      P.ways = await api(`jobs/${S.job.id}/ai`, { headers: LOCAL });
      P.ways_of = S.job.id;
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
  /** Starts a review or a rebuild with the service that was chosen. */
  async function start(kind, more = {}) {
    await ways();
    S.job = await api(`jobs/${S.job.id}/${kind}`, json({ ...where(), model: P.model, ...more }, LOCAL));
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
  /** The form around both ways. */
  function form({ title, about, key, tool, back, name }) {
    const tabs = el('div', { class: 'seg small', role: 'group', 'aria-label': 'Who does it' }, ...[['key', 'With an API key'], ['tool', 'With your own AI tool']].map(([v, t]) =>
      el('label', {}, el('input', { type: 'radio', name, checked: P.mode === v, onchange: () => { P.mode = v; redraw(); } }), el('span', {}, t))));
    return el('form', { class: 'ask', autocomplete: 'off', onsubmit: e => { e.preventDefault(); if (P.mode === 'key' && !P.models.length) connect(document.querySelector('#ai-key')?.value.trim() || '', !!document.querySelector('#ai-remember')?.checked); } },
      el('h3', {}, title), ...about.map(t => el('p', {}, t)), tabs, ...(P.mode === 'key' ? withKey(key) : tool()), back && el('button', { class: 'link', type: 'button', onclick: back[1] }, back[0]));
  }
  // A set from an older version lacks data. Its own options draw it again.
  const again = guard(async () => { S.job = await api(`jobs/${S.job.id}/draw`, json(S.job.options || {})); P.ways_of = null; await follow(); });
  const old = what => el('div', { class: 'ask' }, el('h3', {}, 'Draw this set again first'),
    el('p', {}, `It was drawn by an older version of Mechdraw, which did not save what ${what} needs. Drawing it again keeps your options. The new sheets replace the old ones and can look different.`),
    el('button', { class: 'btn main', type: 'button', onclick: again }, 'Draw it again'));
  return { P, ways, start, commands, form, old, remember, ready: () => P.ways_of === S.job.id };
}
