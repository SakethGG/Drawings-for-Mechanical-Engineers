// The chat with Claude about the set that is open. It runs through the Claude Code of the person: see web/assistant.py.
// Everything that Claude writes is set as text, never as HTML.
import { LOCAL, json } from './service.js';

const ASK = ['What do I still have to decide before this set can be used?', 'Explain the findings on this sheet', 'Would other views make this sheet easier to read?', 'Suggest fits and tolerances for this part'];

export function createChat({ S, el, api, guard, follow, setBadge, news, service }) {
  const P = { of: null, data: null, no: '', timer: 0, log: null, box: null, foot: null, end: true, sending: false };
  const root = () => document.querySelector('#claude');
  const at = more => `jobs/${S.job.id}/chat${more || ''}`;
  const open = () => S.tab === 'claude';
  const name = t => t.replace(/\bP\d{3,}\b/g, id => S.job.model?.parts.find(p => p.id === id)?.name || id);

  // ------------------------------------------------------------ what it says
  /** Paragraphs, lists, **bold** and `code`. */
  function rich(text) {
    const inline = t => t.split(/(\*\*[^*]+\*\*|`[^`]+`)/).filter(Boolean).map(q => /^\*\*.+\*\*$/.test(q) ? el('b', {}, q.slice(2, -2)) : /^`.+`$/.test(q) ? el('code', {}, q.slice(1, -1)) : q);
    const out = [];
    let list = null;
    for (const line of text.split('\n')) {
      const item = /^\s*(?:[-*•]|\d+[.)])\s+(.*)/.exec(line);
      if (item) { if (!list) out.push(list = el('ul', {})); list.append(el('li', {}, ...inline(item[1]))); }
      else if (line.trim()) { list = null; out.push(el('p', {}, ...inline(line.replace(/^#+\s*/, '')))); }
    }
    return out;
  }
  const decide = guard(async (id, accept) => {
    S.job = await api(at('/' + id), json({ accept }, LOCAL));
    if (accept) return follow();
    await load();
  });
  function large(src) {
    const d = el('dialog', { class: 'large', onclick: () => d.close(), onclose: () => d.remove() }, el('img', { src, alt: 'The sheet as it would look' }), el('button', { class: 'btn', type: 'button' }, 'Close'));
    document.body.append(d);
    d.showModal();
  }
  function change(c) {
    const said = { drawing: 'Being drawn', accepted: 'Accepted and drawn', rejected: 'Rejected' }[c.state];
    const src = c.picture && `api/${at(`/${c.id}.png`)}`;
    return el('div', { class: 'card ' + c.state }, el('b', {}, c.title), el('ul', {}, ...c.lines.map(t => el('li', {}, t))), el('p', {}, c.reason),
      src && el('button', { type: 'button', class: 'shot', title: 'Show it large', onclick: () => large(src) }, el('img', { src, alt: 'The sheet as it would look', onload: down })),
      said ? el('p', { class: 'hint' }, said) : el('div', { class: 'picks' }, el('button', { type: 'button', class: 'pick go', disabled: P.data.busy, onclick: () => decide(c.id, true) }, 'Accept and draw'),
        el('button', { type: 'button', class: 'pick', disabled: P.data.busy, onclick: () => decide(c.id, false) }, 'Reject')),
      !said && el('small', {}, c.part ? 'Draws this one sheet again.' : 'Draws the whole set again.'));
  }
  const one = i => i.kind === 'change' ? change(i) : i.kind === 'claude' ? el('div', { class: 'said' }, ...rich(name(i.text))) : el('p', { class: i.kind }, i.kind === 'step' ? name(i.text) : i.text);

  // ------------------------------------------------------------ the panel
  /** Asks the server for something and shows the conversation that it answers with. */
  const ask = (path, how) => guard(async (...a) => {
    const id = S.job.id;
    if (P.sending) return;
    P.sending = true;
    try {
      const d = await api(at(path), how(...a));
      if (S.job?.id !== id) return;
      P.data = d;
    } finally { P.sending = false; }
    show();
    if (P.data.busy) wait();
  });
  const post = ask('', text => json({ text, page: S.job.result.sheets[S.page]?.page }, LOCAL));
  const stop = ask('/stop', () => json({}, LOCAL));
  const fresh = ask('', () => ({ method: 'DELETE', headers: LOCAL }));
  async function send(text) {
    if (!text.trim() || !P.data || P.data.busy) return;
    P.end = true;
    await post(text);
    if (P.data?.busy && P.box.value === text) P.box.value = '';       // it has arrived
  }
  const check = guard(async () => { await load('?check=true'); });

  function setup(title, ...rest) {
    return el('div', { class: 'ask' }, el('h3', {}, title), ...rest, el('button', { class: 'btn', type: 'button', onclick: check }, 'Check again'));
  }
  function missing(c) {
    const page = el('a', { href: 'https://code.claude.com/docs/en/setup', target: '_blank', rel: 'noopener noreferrer' }, 'how to install it');
    return c.installed ? setup('Sign in to Claude Code first', el('p', {}, 'Claude Code is on this computer, but nobody is signed in. Open a terminal, type claude, and sign in there. Mechdraw never sees your password.'))
      : setup('This needs Claude Code', el('p', {}, 'The chat runs through Claude Code on this computer, with your own Claude account. Install it, type claude in a terminal and sign in. Here is ', page, '.'),
        el('p', { class: 'hint' }, 'Drawing, checking and editing work without it.'));
  }
  function hello() {
    return el('div', { class: 'ask' }, el('h3', {}, 'Ask Claude about this set'),
      el('p', {}, 'It looks at your sheets, explains what the checker found, tries other views and suggests tolerances. Nothing changes before you accept it.'),
      el('div', { class: 'starters' }, ...ASK.map(t => el('button', { type: 'button', class: 'pick', onclick: () => send(t) }, t))),
      el('p', { class: 'hint' }, `It runs through your own Claude Code. Your messages, pictures of the sheets, part names and sizes go to Anthropic, and ${P.data.claude.plan ? 'count towards the limits of your Claude plan' : 'are charged to the account that Claude Code uses'}.`));
  }
  function frame() {
    P.log = el('div', { class: 'log', 'aria-live': 'polite', onscroll: () => { P.end = P.log.scrollHeight - P.log.scrollTop - P.log.clientHeight < 60; } });
    P.box = el('textarea', { rows: 2, maxLength: 8000, placeholder: 'Ask, or say what should change', 'aria-label': 'Message to Claude',
      onkeydown: e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(P.box.value); } } });
    P.foot = el('div', { class: 'row' });
    root().replaceChildren(P.log, el('form', { class: 'say', onsubmit: e => { e.preventDefault(); send(P.box.value); } }, P.box, P.foot));
  }
  /** Follows what is being written, unless the person has scrolled up to read. */
  function down() { if (P.log && P.end && P.data?.items.length) P.log.scrollTop = P.log.scrollHeight; }
  /** Puts these into the log, each a key and what makes it. What has not changed stays, so that pictures do not flicker and a selection is not lost. */
  function fill(all) {
    all.forEach(([key, make], n) => {
      const old = P.log.children[n];
      if (old?.key === key) return;
      const node = make();
      node.key = key;
      old ? old.replaceWith(node) : P.log.append(node);
    });
    while (P.log.children.length > all.length) P.log.lastChild.remove();
  }
  function show() {
    const d = P.data, only = node => { P.log = null; root().replaceChildren(node); };
    setBadge(d ? d.items.filter(i => i.kind === 'change' && i.state === 'open').length : 0);
    if (!open()) return;
    if (S.job.outdated) return only(service.old('the chat'));
    if (!d?.claude) return only(el('p', { class: 'hint' }, P.no || 'One moment'));
    if (!d.busy && !(d.claude.installed && d.claude.signed_in) && !d.items.length) return only(missing(d.claude));
    if (!P.log) frame();
    fill([...(d.items.length ? d.items.map(i => [JSON.stringify(i) + (i.kind === 'change' && d.busy), () => one(i)]) : [['hello' + d.claude.plan, hello]]),
      ...(d.busy ? [['now ' + d.now, () => el('p', { class: 'now' }, name(d.now))]] : [])]);
    down();
    const now = `${d.busy} ${!!d.items.length}`;
    if (P.foot.key === now) return;                      // a button that is replaced while somebody clicks on it does nothing
    P.foot.key = now;
    P.foot.replaceChildren(d.items.length && !d.busy ? el('button', { class: 'link', type: 'button', onclick: fresh }, 'New conversation') : el('span', {}),
      d.busy ? el('button', { class: 'btn', type: 'button', onclick: stop }, 'Stop') : el('button', { class: 'btn main' }, 'Send'));
  }

  // ------------------------------------------------------------ news
  /** While the tab is closed only the conversation is read. So nothing starts Claude Code before somebody wants it. */
  const read = more => api(at(more || (open() ? '' : '?quiet=true')), { headers: LOCAL });
  async function load(more) {
    const id = S.job.id;
    try {
      const d = await read(more);
      if (S.job?.id !== id) return;
      P.data = { ...d, claude: d.claude || P.data?.claude }; P.no = '';
    } catch (e) { if (S.job?.id !== id) return; P.data = null; P.no = e.message; }
    show();
    if (P.data?.busy) wait();
  }
  function wait() {
    clearTimeout(P.timer);
    const id = S.job.id;
    P.timer = setTimeout(async () => {
      if (S.job?.id !== id) return;
      let d;
      try { d = await read(); } catch { return S.job?.id === id && wait(); }            // the next look may work
      if (S.job?.id !== id) return;
      P.data = { ...d, claude: d.claude || P.data?.claude };
      show();
      d.busy ? wait() : news();
    }, 500);
  }
  /** The set, the tab or the state of the drawing has changed. */
  function draw() {
    if (S.job?.state !== 'done') return;
    if (P.of !== S.job.id) { P.of = S.job.id; P.data = null; P.log = null; P.no = ''; P.end = true; clearTimeout(P.timer); }
    show();
    load();
  }
  return { draw };
}
