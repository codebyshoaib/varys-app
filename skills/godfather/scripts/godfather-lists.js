// godfather-lists.js — Lists (#276), both desk views: the running lists Varys keeps for the operator from the chat
// (opq_lists.py, /api/lists), off the board. Served at /lists.js and loaded the first time it opens (GF.openLists in
// godfather-common.js), so neither view's first load gets heavier; it brings its own styles (Home's overlay in 3D lacked
// the classic page's, so nothing here leans on either page's CSS beyond the colour tokens). A page over the board with its
// own address (/#lists, /#lists/<slug>), like People.
//   the rail     open lists first (title, "N you" = items waiting on the operator, "17 open · 3 tasks · 5 waiting ·
//                started 24 Nov"), then the archived ones
//   a list       its title and about; filters All / Open / Waiting on you (from every list) / Waiting on others / Tasks /
//                Closed; a row per item: the tick, its number, its words, who said it, when and where, and where it stands
//                (an item made a task follows it live: "#274 running", then it ticks itself). Hovering a row shows Make a
//                task, Waiting… and Drop; opening it shows its full text, every change (who, when) and the five actions
//   add          a box under the list for a quick one at the desk; most items come from the chat
//   sub-items (#313)  an item can sit under another, three levels deep: a fold arrow and a bar (2/5) on a parent, guide lines;
//                Expand all · Collapse all (what is folded is kept per list in localStorage); a filter or a search shows a
//                match with its parents above it; an opened item gains Add a sub-item… and Move under…; ticking a parent
//                with open work under it asks first, inside its row
// The operator's changes here (tick, reopen, drop, wait, decide, make a task, add) are POST /api/lists/item, recorded as
// theirs; Varys sees them on its next turn ("since you last wrote"). Rename and archive go through Varys.
(function () {
  const GF = window.GF;
  const { h, post, toast } = GF;
  const STYLE = `
dialog.ls-page { --l-acc: var(--accent, var(--ink)); --l-acc-ink: var(--accent-ink, var(--bg)); --l-you: var(--you, #f0531a); --l-you-ink: var(--you-ink, #fff);
  --l-chip: color-mix(in srgb, var(--ink) 6%, var(--panel)); --l-task: color-mix(in srgb, #3d63d6 75%, var(--ink));
  border: 1px solid var(--line); border-radius: 14px; background: var(--panel); color: var(--ink); padding: 0; font: 14px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif;
  width: min(1100px, calc(100vw - 24px)); height: min(820px, calc(100dvh - 32px)); max-width: none; max-height: none; overflow: hidden; }
dialog.ls-page[open] { display: grid; grid-template-rows: auto minmax(0, 1fr); }
dialog.ls-page::backdrop { background: rgba(0, 0, 0, .4); }
.ls-page :where(button) { font: inherit; font-size: 12.5px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--ink);
  padding: 4px 10px; cursor: pointer; }
.ls-page :where(button:hover) { border-color: var(--l-acc); }
.ls-page :where(button:focus-visible, input:focus-visible, a:focus-visible) { outline: 2px solid var(--l-acc); outline-offset: 1px; }
.ls-page button.primary { background: var(--l-acc); border-color: var(--l-acc); color: var(--l-acc-ink); }
.ls-page button:disabled { opacity: .55; cursor: default; }
.ls-page input[type=text], .ls-page input[type=search] { font: inherit; font-size: 13px; border: 1px solid var(--line); border-radius: 8px; padding: 6px 10px;
  background: var(--panel); color: var(--ink); min-width: 0; }
.ls-hd { display: flex; align-items: center; gap: 10px 12px; padding: 12px 16px; border-bottom: 1px solid var(--line); min-width: 0; flex-wrap: wrap; }
.ls-hd .ttl { flex: 1 1 260px; min-width: 0; }
.ls-hd .ttl b { display: block; font-size: 17px; }
.ls-hd .ttl small { display: block; color: var(--muted); font-size: 12.5px; }
.ls-hd .ls-find { width: 200px; }
.ls-hd .x { font-size: 15px; line-height: 1; padding: 5px 9px; }
.ls-body { display: grid; grid-template-columns: 250px minmax(0, 1fr); min-height: 0; min-width: 0; }
.ls-rail { border-right: 1px solid var(--line); overflow: auto; padding: 10px 8px 14px; display: flex; flex-direction: column; gap: 2px; min-height: 0; }
.ls-li { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 1px 8px; text-align: left; width: 100%; border: 1px solid transparent !important;
  border-radius: 10px !important; padding: 8px 10px !important; background: transparent !important; }
.ls-li:hover { background: var(--l-chip) !important; }
.ls-li[aria-current="true"] { background: color-mix(in srgb, var(--l-acc) 9%, var(--panel)) !important; border-color: color-mix(in srgb, var(--l-acc) 35%, var(--line)) !important;
  box-shadow: inset 3px 0 0 var(--l-acc); }
.ls-li b { font-weight: 600; font-size: 13.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ls-li .n { font-size: 12px; color: var(--muted); font-weight: 600; text-align: right; white-space: nowrap; }
.ls-li .n.you { color: var(--l-you); }
.ls-li small { grid-column: 1 / -1; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.ls-sub { padding: 14px 10px 4px; font-size: 11px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); font-weight: 600; }
.ls-main { display: grid; grid-template-rows: auto auto minmax(0, 1fr) auto; min-height: 0; min-width: 0; }
.ls-lh { display: flex; gap: 6px 14px; align-items: flex-start; padding: 14px 18px 4px; flex-wrap: wrap; }
.ls-lh h2 { margin: 0; font-size: 19px; line-height: 1.25; overflow-wrap: anywhere; }
.ls-lh .about { flex: 1 1 260px; color: var(--muted); font-size: 13px; line-height: 1.45; padding-top: 3px; overflow-wrap: anywhere; }
.ls-back { display: none; }
.ls-filters { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px 18px 10px; border-bottom: 1px solid var(--line); }
.ls-filters button { border-radius: 999px; font-size: 12.5px; padding: 3px 11px; }
.ls-filters button[aria-pressed="true"] { background: var(--ink); color: var(--bg, var(--panel)); border-color: var(--ink); }
.ls-filters button.you { border-color: color-mix(in srgb, var(--l-you) 60%, var(--line)); color: var(--l-you); }
.ls-filters button.you[aria-pressed="true"] { background: var(--l-you); color: var(--l-you-ink); border-color: var(--l-you); }
.ls-items { overflow: auto; padding: 4px 12px 12px; min-height: 0; }
.ls-cal { margin: 6px 0 10px; padding: 8px 12px; border: 1px solid var(--line); border-radius: 10px; background: var(--panel); }
.ls-cal h3 { margin: 0 0 4px; font-size: 11.5px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); font-weight: 600; }
.ls-cal .ev { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 8px; padding: 3px 0; font-size: 13.5px; }
.ls-cal .ev.past { color: var(--muted); } .ls-cal .ev .tm { font-variant-numeric: tabular-nums; color: var(--muted); } .ls-cal .ev .tt { overflow-wrap: anywhere; }
.ls-cal .ev.hold .tt { font-style: italic; } .ls-cal .err { color: var(--muted); font-size: 12px; margin-top: 4px; }
.ls-group { padding: 12px 8px 2px; font-size: 11.5px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); font-weight: 600; }
.ls-row { --d: 0; display: grid; grid-template-columns: 22px 30px 28px minmax(0, 1fr) auto; margin-left: calc(var(--d) * 22px); position: relative; gap: 2px 8px; align-items: start; padding: 9px 6px; border-top: 1px solid var(--line); border-radius: 8px; }
.ls-row:first-child, .ls-group + .ls-row { border-top: 0; }
.ls-row[data-depth="1"], .ls-row[data-depth="2"] { border-left: 1px solid var(--line); border-top-left-radius: 0; border-bottom-left-radius: 0; }
.ls-row.ctx .txt { color: var(--muted); }
.ls-row .fold { all: unset; width: 22px; height: 22px; margin-top: 0; text-align: center; line-height: 22px; cursor: pointer; color: var(--muted); border-radius: 6px; font-size: 12px; }
.ls-row .fold:hover { background: var(--l-chip); color: var(--ink); }
.ls-row .fold:focus-visible { outline: 2px solid var(--l-acc); }
.ls-prog { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--muted); white-space: nowrap; }
.ls-bar { width: 54px; height: 5px; border-radius: 3px; background: var(--l-chip); overflow: hidden; border: 1px solid var(--line); }
.ls-bar i { display: block; height: 100%; background: var(--ok, #2f8a4a); }
.ls-tools { margin-left: auto; display: inline-flex; gap: 6px; }
.ls-tools button { border-radius: 999px; font-size: 12px; padding: 3px 10px; }
.ls-ask { grid-column: 4 / -1; margin: 6px 0 2px; padding: 8px 12px; border: 1px solid var(--l-you); border-radius: 10px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; font-size: 13px; }
.ls-ask span { flex: 1 1 200px; }
.ls-more select { font: inherit; font-size: 13px; border: 1px solid var(--line); border-radius: 8px; padding: 5px 8px; background: var(--panel); color: var(--ink); max-width: 100%; }
.ls-row:hover, .ls-row.open { background: var(--l-chip); }
.ls-row .tick { width: 18px; height: 18px; margin: 2px 0 0 4px; accent-color: var(--l-acc); cursor: pointer; }
.ls-row .num { color: var(--muted); font: 12.5px/1.6 var(--mono, ui-monospace, monospace); text-align: right; }
.ls-row .txt { all: unset; cursor: pointer; display: block; min-width: 0; overflow-wrap: anywhere; font-size: 14px; line-height: 1.4; }
.ls-row .txt:focus-visible { outline: 2px solid var(--l-acc); outline-offset: 2px; border-radius: 4px; }
.ls-row.closed .txt { color: var(--muted); }
.ls-row.dropped .txt { text-decoration: line-through; }
.ls-row .meta { display: block; color: var(--muted); font-size: 12px; margin-top: 1px; }
.ls-row .meta a { color: var(--l-acc); }
.ls-row .meta .lt { border: 1px solid var(--line); border-radius: 999px; padding: 0 6px; margin-right: 4px; }
.ls-row .right { display: flex; gap: 6px; align-items: center; justify-content: flex-end; flex-wrap: wrap; max-width: 330px; }
.ls-row .hov { display: none; gap: 5px; }
.ls-row:hover .hov, .ls-row:focus-within .hov { display: inline-flex; }
.ls-row.open .hov { display: none; }
.ls-row .hov button { font-size: 12px; padding: 2px 8px; }
.ls-chip { font-size: 12px; border-radius: 6px; padding: 1px 8px; white-space: nowrap; border: 1px solid var(--line); color: var(--muted); max-width: 300px; overflow: hidden; text-overflow: ellipsis; }
.ls-chip.task { border-color: transparent; background: color-mix(in srgb, var(--l-task) 14%, var(--panel)); color: var(--l-task); font-weight: 600; cursor: pointer; }
.ls-chip.you { border-color: var(--l-you); background: var(--l-you); color: var(--l-you-ink); font-weight: 600; }
.ls-chip.wait { border-color: transparent; background: color-mix(in srgb, #c9a227 22%, var(--panel)); color: color-mix(in srgb, #9a7400 70%, var(--ink)); }
.ls-chip.done { border-color: transparent; color: var(--ok, #2f8a4a); }
.ls-chip.decided { border-color: color-mix(in srgb, var(--ok, #2f8a4a) 45%, var(--line)); color: var(--ok, #2f8a4a); }
.ls-more { grid-column: 4 / -1; margin: 8px 0 4px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--panel); }
.ls-more .detail { white-space: pre-wrap; font-size: 13.5px; line-height: 1.5; overflow-wrap: anywhere; margin-bottom: 8px; }
.ls-more .hist { color: var(--muted); font-size: 12px; line-height: 1.55; margin-bottom: 10px; }
.ls-more .acts { display: flex; flex-wrap: wrap; gap: 6px; }
.ls-more .say { display: flex; gap: 6px; margin-top: 8px; flex-wrap: wrap; }
.ls-more .say input { flex: 1 1 220px; }
.ls-empty { color: var(--muted); font-size: 13.5px; line-height: 1.5; padding: 18px 8px; max-width: 560px; }
.ls-add { border-top: 1px solid var(--line); padding: 10px 18px 12px; }
.ls-add form { display: flex; gap: 8px; }
.ls-add input { flex: 1; }
.ls-add small { display: block; color: var(--muted); font-size: 12px; margin-top: 6px; }
@media (max-width: 760px) {
  dialog.ls-page { width: 100vw; height: 100dvh; border-radius: 0; border: 0; }
  .ls-hd { padding: 10px 12px; } .ls-hd .ask, .ls-hd .ls-find { display: none; }
  .ls-body { grid-template-columns: minmax(0, 1fr); }
  .ls-rail { border-right: 0; }
  .ls-main { display: none; }
  dialog.ls-page.showing .ls-rail { display: none; } dialog.ls-page.showing .ls-main { display: grid; }
  .ls-back { display: inline-flex; }
  .ls-row { grid-template-columns: 22px 30px 24px minmax(0, 1fr); } .ls-row .right { grid-column: 4; justify-content: flex-start; }
}`;
  const FILTERS = [['all', 'All'], ['open', 'Open'], ['you', 'Waiting on you'], ['others', 'Waiting on others'], ['tasks', 'Tasks'], ['closed', 'Closed']];
  let dlg = null, data = null, sel = null, filter = 'open', find = '', openItem = null, opts = {}, timer = 0, busy = false, asking = null;

  function css() { if (!document.getElementById('gf-lists-css')) document.head.prepend(h('style', { id: 'gf-lists-css' }, STYLE)); }
  const day = (ts) => ts ? new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) : '';
  const when = (ts) => ts ? day(ts) + ' ' + new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hour12: false }) : '';
  const setHash = (slug) => {
    const want = '#lists' + (slug ? '/' + encodeURIComponent(slug) : '');
    if (location.hash !== want) history.replaceState(null, '', location.pathname + location.search + want);
  };
  const ask = (text) => { if (GF.chatDraft(text)) dlg.close(); else toast('Say it to Varys in the chat: "' + text + '…"'); };
  const isUrl = (s) => /^https?:\/\//.test(s || '');
  // what is folded, per list, kept in this browser (items by number; never needed, so every access is guarded)
  const FOLD = 'gf-lists-folded:';
  const folded = (l) => { try { return new Set(JSON.parse(localStorage.getItem(FOLD + l.slug) || '[]')); } catch (e) { return new Set(); } };
  const saveFolded = (l, set) => { try { localStorage.setItem(FOLD + l.slug, JSON.stringify([...set])); } catch (e) { /* kept for this visit only */ } };
  const parentsOf = (l) => l.items.filter(i => i.kids && i.kids.all);
  const byN = (l) => new Map(l.items.map(i => [i.n, i]));
  // everything under an item (the items come in tree order, so it is the run of deeper rows after it)
  function under(l, it) {
    const i = l.items.indexOf(it), out = [];
    for (let k = i + 1; k < l.items.length && l.items[k].depth > it.depth; k++) out.push(l.items[k]);
    return out;
  }
  const openUnder = (l, it) => under(l, it).filter(x => !x.closed);
  const height = (l, it) => under(l, it).reduce((m, x) => Math.max(m, x.depth - it.depth), 0);
  // the rows to draw: those the filter or search keeps, each with its parents above it (as context), minus what is folded
  function visible(l, keepFn, ignoreFold) {
    const m = byN(l), keep = new Set(), ctx = new Set();
    for (const it of l.items) if (keepFn(it)) {
      keep.add(it.n);
      for (let p = m.get(it.parent); p; p = m.get(p.parent)) if (!keep.has(p.n)) ctx.add(p.n);
    }
    const f = ignoreFold ? new Set() : folded(l), out = [];
    for (const it of l.items) {
      if (!keep.has(it.n) && !ctx.has(it.n)) continue;
      let hidden = false;
      for (let p = m.get(it.parent); p; p = m.get(p.parent)) if (f.has(p.n)) hidden = true;
      if (!hidden) out.push({ it, ctx: !keep.has(it.n) });
    }
    return out;
  }

  async function load() {
    const r = await fetch('/api/lists', { cache: 'no-store' });
    const j = await r.json();
    if (j.error) throw new Error(j.error);
    data = j;
  }
  const lists = () => (data && data.lists) || [];
  const cur = () => lists().find(l => l.slug === sel) || null;
  const inFilter = (it) => filter === 'all' ? true : filter === 'open' ? !it.closed : filter === 'you' ? it.you
    : filter === 'others' ? it.status === 'waiting' && !it.you : filter === 'tasks' ? it.status === 'task' && !it.closed : it.closed;
  function matches(it, l) {
    if (!find) return true;
    const hay = [it.text, it.detail, it.who, it.source, it.waiting_on, it.decided, it.label, l.title].join(' ').toLowerCase();
    return find.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w));
  }

  // ── the rail ──
  function railItem(l) {
    const c = l.counts;
    const sub = l.archived ? [c.all ? `${c.all} items` : 'empty', c.closed === c.all && c.all ? 'all closed' : `${c.open} open`].join(' · ')
      : [`${c.open} open`, c.tasks ? `${c.tasks} task${c.tasks === 1 ? '' : 's'}` : '', c.others + c.you ? `${c.others + c.you} waiting` : '',
        c.done && !c.open ? 'all done' : '', 'started ' + day(l.created_at)].filter(Boolean).join(' · ');
    return h('button', { type: 'button', class: 'ls-li', 'aria-current': String(l.slug === sel && !find && filter !== 'you'), 'data-list': l.slug,
      onclick: () => { sel = l.slug; find = ''; if (filter === 'you') filter = 'open'; openItem = null; dlg.classList.add('showing'); setHash(sel); render(); } },
      h('b', {}, l.title), c.you ? h('span', { class: 'n you' }, `${c.you} you`) : h('span', { class: 'n' }, String(c.open || '')),
      h('small', {}, sub));
  }
  function renderRail() {
    const rail = dlg.querySelector('.ls-rail');
    const live = lists().filter(l => !l.archived), old = lists().filter(l => l.archived);
    rail.replaceChildren(...(live.length ? live.map(railItem) : [h('div', { class: 'ls-empty' }, 'No open lists.')]),
      old.length ? h('div', { class: 'ls-sub' }, 'Archived') : null, ...old.map(railItem));
  }

  // ── an item ──
  function chip(it) {
    if (it.status === 'task') {
      return h('button', { type: 'button', class: 'ls-chip task', title: it.task ? `#${it.task.id} ${it.task.title}: open its window` : '',
        onclick: (e) => { e.stopPropagation(); if (opts.open && it.task_id) { dlg.close(); opts.open(it.task_id); } } }, it.label);
    }
    const cls = it.status === 'waiting' ? (it.you ? 'you' : 'wait') : it.status === 'done' ? 'done' : it.status === 'decided' ? 'decided' : '';
    const words = it.status === 'done' ? (doneVia(it) || 'done') : it.label;
    return h('span', { class: 'ls-chip ' + cls, title: words }, words);
  }
  const doneVia = (it) => { const e = (it.history || []).slice().reverse().find(x => x.action === 'done'); return e && e.text ? e.text : ''; };
  function meta(it, l, showList) {
    const src = it.source ? (isUrl(it.source) ? h('a', { href: it.source, target: '_blank', rel: 'noopener noreferrer' }, 'link') : it.source) : null;
    const bits = [it.who || (it.added_by === 'you' ? 'you' : null), it.said_at ? when(it.said_at) : when(it.created_at), src].filter(Boolean);
    const out = [];
    bits.forEach((b, i) => { if (i) out.push(' · '); out.push(b); });
    return h('span', { class: 'meta' }, showList ? h('span', { class: 'lt' }, l.title) : null, ...out);
  }
  async function act(it, l, action, extra) {
    if (busy) return;
    busy = true;
    let j;
    try { j = await post('/api/lists/item', { action, list: l.slug, n: it.n, ...(extra || {}) }); } catch (e) { j = { ok: false, error: 'Could not reach the dashboard' }; }
    busy = false;
    if (j && j.open && j.open.length && (action === 'tick' || action === 'drop')) {  // the server saw open work under it: ask in the row
      asking = { id: it.id, action, n: j.open.length }; openItem = null; renderItems(); return false;
    }
    asking = null;
    toast(j.out || j.error || 'Done', !j.ok);
    if (!j.ok) return false;
    try { await load(); } catch (e) { /* keep what we have */ }
    render();
    if (opts.after) opts.after();
    return true;
  }
  // a parent with open work under it asks first (inside its row); Tick all / Drop all sends all
  function guard(it, l, action) {
    const n = openUnder(l, it).length;
    if (n && !(asking && asking.id === it.id)) { asking = { id: it.id, action, n }; openItem = null; renderItems(); return Promise.resolve(false); }
    return act(it, l, action);
  }
  function sayBox(more, it, l, prompt, action, extra) {
    const old = more.querySelector('.say'); if (old) old.remove();
    const inp = h('input', { type: 'text', placeholder: prompt, 'aria-label': prompt });
    const f = h('form', { class: 'say' }, inp, h('button', { type: 'submit', class: 'primary' }, 'Save'),
      h('button', { type: 'button', onclick: () => f.remove() }, 'Cancel'));
    f.addEventListener('submit', (e) => { e.preventDefault(); const t = inp.value.trim(); if (!t) { inp.focus(); return; } act(it, l, action, { text: t, ...(extra || {}) }); });
    more.append(f);
    inp.focus();
  }
  const HIST = { add: 'added', tick: 'ticked', reopen: 'reopened', drop: 'dropped', wait: 'waiting on', decide: 'decided:', link: 'linked to',
    task: 'made a task:', edit: 'edited', done: 'ticked:', note: '', move: 'moved' };
  // Move under…: the top level, or any item that isn't it, nor under it, and leaves the tree three levels at most
  function movePicker(more, it, l) {
    const old = more.querySelector('.say'); if (old) old.remove();
    const mine = new Set([it.n, ...under(l, it).map(x => x.n)]), h_ = height(l, it);
    const sel_ = h('select', { 'aria-label': 'Move under' }, h('option', { value: '' }, 'The top level'),
      ...l.items.filter(x => !mine.has(x.n) && x.depth + 1 + h_ <= 2).map(x => h('option', { value: String(x.n) }, '    '.repeat(x.depth) + x.n + ' ' + x.text.slice(0, 70))));
    if (it.parent) sel_.value = String(it.parent);
    const f = h('form', { class: 'say' }, sel_, h('button', { type: 'submit', class: 'primary' }, 'Move'), h('button', { type: 'button', onclick: () => f.remove() }, 'Cancel'));
    f.addEventListener('submit', (e) => { e.preventDefault(); act(it, l, 'move', { under: sel_.value ? Number(sel_.value) : null }); });
    more.append(f);
    sel_.focus();
  }
  function moreBox(it, l) {
    const more = h('div', { class: 'ls-more' });
    if (it.detail) more.append(h('div', { class: 'detail', dir: 'auto' }, it.detail));
    const hist = (it.history || []).map(e => h('div', {}, when(e.at) + ' · ' + [e.who === 'its task' ? '' : e.who, HIST[e.action] ?? e.action,
      e.action === 'add' ? (e.text && e.text !== it.text ? '(' + e.text + ')' : '') : e.text].filter(Boolean).join(' ')));
    if (hist.length) more.append(h('div', { class: 'hist' }, ...hist));
    const b = (label, cls, fn) => h('button', { type: 'button', class: cls || '', onclick: fn }, label);
    more.append(h('div', { class: 'acts' },
      it.closed ? b('Reopen', 'primary', () => act(it, l, 'reopen')) : b('Done', 'primary', () => guard(it, l, 'tick')),
      it.status === 'task' ? null : b('Make a task', '', () => act(it, l, 'task')),
      b('Waiting on…', '', () => sayBox(more, it, l, 'Waiting on whom? (you, or a name)', 'wait')),
      b('Decided…', '', () => sayBox(more, it, l, 'What was decided?', 'decide')),
      it.depth < 2 ? b('Add a sub-item…', '', () => sayBox(more, it, l, 'The sub-item…', 'add', { under: it.n })) : null,
      b('Move under…', '', () => movePicker(more, it, l)),
      b('Ask Varys', '', () => ask(`About item ${it.n} on the "${l.title}" list: `)),
      it.status === 'dropped' ? null : b('Drop', '', () => guard(it, l, 'drop'))));
    return more;
  }
  function row(it, l, showList, ctx, flat) {
    const isOpen = openItem === it.id;
    const box = h('input', { type: 'checkbox', class: 'tick', 'aria-label': (it.status === 'done' ? 'Reopen: ' : 'Done: ') + it.text });
    box.checked = it.status === 'done';
    box.addEventListener('change', () => (box.checked ? guard(it, l, 'tick') : act(it, l, 'reopen')).then(ok => { if (!ok) box.checked = !box.checked; }));
    const isParent = !!(it.kids && it.kids.all);
    const fs = isParent && !flat ? folded(l) : null;
    const fold = isParent && !flat
      ? h('button', { type: 'button', class: 'fold', 'aria-expanded': String(!fs.has(it.n)), 'aria-label': (fs.has(it.n) ? 'Show' : 'Hide') + ' what is under ' + it.text,
          onclick: () => { const f = folded(l); f.has(it.n) ? f.delete(it.n) : f.add(it.n); saveFolded(l, f); renderItems(); } }, fs.has(it.n) ? '▸' : '▾')
      : h('span');
    const prog = isParent ? h('span', { class: 'ls-prog', title: `${it.kids.closed} of ${it.kids.all} under it closed` },
      h('span', { class: 'ls-bar' }, h('i', { style: `width:${Math.round(100 * it.kids.closed / it.kids.all)}%` })), `${it.kids.closed}/${it.kids.all}`) : null;
    const toggle = () => { openItem = isOpen ? null : it.id; renderItems(); };
    const hov = it.closed ? null : h('span', { class: 'hov' },
      it.status === 'task' ? null : h('button', { type: 'button', onclick: () => act(it, l, 'task') }, 'Make a task'),
      h('button', { type: 'button', onclick: () => { openItem = it.id; renderItems(); const m = dlg.querySelector(`.ls-row[data-id="${it.id}"] .ls-more`);
        if (m) sayBox(m, it, l, 'Waiting on whom? (you, or a name)', 'wait'); } }, 'Waiting…'),
      h('button', { type: 'button', onclick: () => act(it, l, 'drop') }, 'Drop'));
    const depth = it.depth || 0;
    const r = h('div', { class: 'ls-row' + (isOpen ? ' open' : '') + (it.closed ? ' closed' : '') + (it.status === 'dropped' ? ' dropped' : '') + (ctx ? ' ctx' : ''),
      'data-id': it.id, 'data-n': it.n, 'data-status': it.status, 'data-depth': String(depth), style: `--d:${depth}` },
      fold, box, h('span', { class: 'num' }, String(it.n)),
      h('div', {}, h('button', { type: 'button', class: 'txt', 'data-vim-item': '', 'aria-expanded': String(isOpen), onclick: toggle, dir: 'auto' }, it.text), meta(it, l, showList)),
      h('span', { class: 'right' }, prog, hov, chip(it)));
    if (asking && asking.id === it.id) {
      const verb = asking.action === 'drop' ? 'Drop' : 'Tick';
      r.append(h('div', { class: 'ls-ask', role: 'alert' }, h('span', {}, `${asking.n} item${asking.n === 1 ? '' : 's'} under this one ${asking.n === 1 ? 'is' : 'are'} still open. ${verb} ${asking.n === 1 ? 'it' : 'all of them'} too?`),
        h('button', { type: 'button', class: 'primary', 'data-ask': 'all', onclick: () => act(it, l, asking.action, { all: true }) }, `${verb} all ${asking.n + 1}`),
        h('button', { type: 'button', 'data-ask': 'cancel', onclick: () => { asking = null; renderItems(); } }, 'Cancel')));
    }
    if (isOpen) r.append(moreBox(it, l));
    return r;
  }

  // ── the main column ──
  function calBlock(l) {
    const c = data && data.calendar;
    if (!c || !c.on || l.slug !== 'today' || (filter !== 'open' && filter !== 'all')) return null;
    const evs = c.events || [];
    if (!evs.length && !c.error) return null;
    const rows = [];
    for (const [day, w] of [['today', 'On your calendar today'], ['tomorrow', 'Tomorrow']]) {
      const es = evs.filter(e => e.day === day);
      if (!es.length) continue;
      rows.push(h('h3', {}, w), ...es.map(e => h('div', { class: 'ev' + (e.past ? ' past' : '') + (e.kind === 'hold' ? ' hold' : ''), 'data-ev': e.id },
        h('span', { class: 'tm' }, e.time), h('span', { class: 'tt' }, e.title + (e.meet ? ' · Meet' : '') + (e.kind === 'hold' ? ' · hold, waiting for your yes' : '')))));
    }
    if (c.error) rows.push(h('div', { class: 'err' }, 'The calendar could not be read the last time: ' + c.error));
    return h('div', { class: 'ls-cal', role: 'group', 'aria-label': 'Calendar' }, ...rows);
  }
  function renderItems() {
    const host = dlg.querySelector('.ls-items');
    const keep = host.scrollTop;
    const out = [];
    if (find || filter === 'you') {  // across every list, grouped by list
      for (const l of lists()) {
        if (!(filter === 'you' || !l.archived || find)) continue;
        const its = visible(l, it => find ? matches(it, l) && (filter === 'all' || inFilter(it)) : inFilter(it), true);  // a match, its parents above it
        if (!its.length) continue;
        out.push(h('div', { class: 'ls-group' }, l.title + (l.archived ? ' (archived)' : '')), ...its.map(v => row(v.it, l, false, v.ctx, true)));
      }
      if (!out.length) out.push(h('div', { class: 'ls-empty' }, find ? `Nothing on any list matches “${find}”.` : 'Nothing on any list is waiting on you.'));
    } else {
      const l = cur();
      if (l) {
        const cal = calBlock(l);  // #346: today's meetings above the Today list, read-only
        if (cal) out.push(cal);
        const its = visible(l, inFilter, filter !== 'all' && filter !== 'open');
        out.push(...its.map(v => row(v.it, l, false, v.ctx, filter !== 'all' && filter !== 'open')));
        if (!its.length) out.push(h('div', { class: 'ls-empty' }, l.items.length ? 'Nothing here with this filter.' : 'Nothing on this list yet. Tell Varys in the chat ("add to the '
          + l.title + ' list: …"), or add one below.'));
      }
    }
    host.replaceChildren(...out);
    host.scrollTop = keep;
  }
  function renderMain() {
    const main = dlg.querySelector('.ls-main');
    const l = cur();
    if (!lists().length) {
      main.replaceChildren(h('div', { class: 'ls-empty', style: 'padding:24px' }, 'No lists yet. Lists are running checklists Varys keeps for you: '
        + 'say "start a list of …" or "add to my list: …" in the chat, and they show here (and on your phone), off the board.'));
      return;
    }
    const all = find || filter === 'you';
    const c = all ? lists().filter(x => !x.archived).reduce((a, x) => { for (const k in x.counts) a[k] = (a[k] || 0) + x.counts[k]; return a; }, {}) : (l ? l.counts : {});
    const back = h('button', { type: 'button', class: 'ls-back', onclick: () => { dlg.classList.remove('showing'); } }, '‹ Lists');
    const head = all
      ? h('div', { class: 'ls-lh' }, back, h('h2', {}, find ? 'Search' : 'Waiting on you'), h('div', { class: 'about' }, find ? `Every list, for “${find}”.`
        : 'The items on every list that need your word.'))
      : h('div', { class: 'ls-lh' }, back, h('h2', {}, l ? l.title : ''), h('div', { class: 'about' }, [l && l.about, l ? `Started ${when(l.created_at)}` + (l.archived ? ' · archived' : '') + '.' : '']
        .filter(Boolean).join(' ')), l ? h('button', { type: 'button', title: 'Rename and archive go through Varys', onclick: () => ask(`About the "${l.title}" list: rename it to `) }, '⋯ Rename · Archive') : null);
    const fl = h('div', { class: 'ls-filters', role: 'group', 'aria-label': 'Show' }, ...FILTERS.map(([k, w]) => {
      const n = c[k] || 0;
      return h('button', { type: 'button', class: k === 'you' ? 'you' : '', 'aria-pressed': String(filter === k), 'data-filter': k,
        onclick: () => { filter = k; openItem = null; render(); } }, `${w} ${n}`);
    }));
    if (!all && l && parentsOf(l).length) {  // Expand all · Collapse all: for this list, kept in this browser
      const setAll = (on) => { saveFolded(l, on ? new Set(parentsOf(l).map(i => i.n)) : new Set()); renderItems(); };
      fl.append(h('span', { class: 'ls-tools' }, h('button', { type: 'button', 'data-tool': 'expand', onclick: () => setAll(false) }, 'Expand all'),
        h('button', { type: 'button', 'data-tool': 'collapse', onclick: () => setAll(true) }, 'Collapse all')));
    }
    const add = all || !l || l.archived ? h('div') : (() => {
      const inp = h('input', { type: 'text', placeholder: 'Add to this list…', 'aria-label': 'Add to ' + l.title, maxlength: 300 });
      const f = h('form', {}, inp, h('button', { type: 'submit', class: 'primary' }, 'Add'));
      f.addEventListener('submit', async (e) => {
        e.preventDefault();
        const t = inp.value.trim(); if (!t) { inp.focus(); return; }
        let j;
        try { j = await post('/api/lists/item', { action: 'add', list: l.slug, text: t }); } catch (x) { j = { ok: false, error: 'Could not reach the dashboard' }; }
        toast(j.out || j.error || 'Added', !j.ok);
        if (!j.ok) return;
        inp.value = '';
        if (filter === 'closed') filter = 'open';
        await load(); render();
        dlg.querySelector('.ls-add input').focus();
      });
      return h('div', { class: 'ls-add' }, f, h('small', {}, `Most items arrive from the chat ("add to the ${l.title} list: …"); this box is for a quick one at the desk.`));
    })();
    main.replaceChildren(head, fl, h('div', { class: 'ls-items' }), add);
    renderItems();
  }
  function render() { renderRail(); renderMain(); }

  function build() {
    const findBox = h('input', { type: 'search', class: 'ls-find', placeholder: 'Search all lists…', 'aria-label': 'Search all lists' });
    let t = 0;
    findBox.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => {
      find = findBox.value.trim(); openItem = null;
      if (find) { filter = 'all'; dlg.classList.add('showing'); }  // a search looks through everything
      render(); }, 150); });
    dlg.replaceChildren(
      h('header', { class: 'ls-hd' },
        h('div', { class: 'ttl' }, h('b', {}, 'Lists'), h('small', {}, 'Running lists Varys keeps for you: tick here or on the phone; tell Varys to add, link or make tasks')),
        findBox, h('button', { type: 'button', class: 'ask', onclick: () => ask('About my lists: ') }, 'Ask Varys…'),
        h('button', { type: 'button', class: 'x', 'aria-label': 'Close', onclick: () => dlg.close() }, '✕')),
      h('div', { class: 'ls-body' }, h('nav', { class: 'ls-rail', 'aria-label': 'Lists' }), h('section', { class: 'ls-main', 'aria-label': 'The list' })));
  }

  // a tick on the phone shows here: read again every 15 s while open, unless something is being typed
  function poll() {
    clearInterval(timer);
    timer = setInterval(async () => {
      if (!dlg || !dlg.open || document.hidden || busy) return;
      const a = document.activeElement;
      if (a && dlg.contains(a) && a.matches('input[type=text]') && a.value) return;
      try { await load(); render(); } catch (e) { /* the next one */ }
    }, 15000);
  }

  async function open(slug, o) {
    opts = { ...opts, ...(o || {}) };
    css();
    if (!dlg) {
      dlg = h('dialog', { class: 'ls-page', id: 'lists-page', 'aria-label': 'Lists' });
      document.body.append(dlg);
      build();
      dlg.addEventListener('close', () => { clearInterval(timer); if (/^#lists/.test(location.hash)) history.replaceState(null, '', location.pathname + location.search);
        if (opts.after) opts.after(); });
    }
    try { await load(); } catch (e) { toast('Couldn\'t read the lists: ' + e.message, true); return; }
    const live = lists().filter(l => !l.archived);
    sel = slug && lists().some(l => l.slug === slug) ? slug : (sel && lists().some(l => l.slug === sel) ? sel : (live[0] || lists()[0] || {}).slug || null);
    if (find) { find = ''; const f = dlg.querySelector('.ls-find'); if (f) f.value = ''; filter = 'open'; }  // each opening starts at a list, not a search
    if (slug === 'you') { filter = 'you'; } else if (filter === 'you' && slug) filter = 'open';
    dlg.classList.toggle('showing', !!slug);
    if (o && o.item) { openItem = o.item; if (filter !== 'all') filter = 'open'; }  // #392: from the board's Lists lane: at that item, opened
    render();
    if (!dlg.open) dlg.showModal();
    if (o && o.item) { const row = dlg.querySelector(`.ls-row[data-id="${o.item}"]`); if (row) row.scrollIntoView({ block: 'center' }); }
    setHash(slug === 'you' ? 'you' : sel);
    poll();
  }

  GF.listsView = { open, reload: async () => { await load(); render(); } };
})();
