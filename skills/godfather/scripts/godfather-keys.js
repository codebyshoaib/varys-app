// godfather-keys.js — the desk dashboard's vim-style keyboard layer (#359), served at /keys.js and loaded by the desk's two
// pages (godfather-3d.html: the 3D and 2D scene; godfather-ui.html: the text view). The phone app (/m) never loads it.
// 
//
// ONE key table (TABLE below) holds every key: its group, how the sheet writes it, its words, the key sequences it answers
// to and what it does. The ? cheat sheet, the key badges on the tool bar's buttons and the task pane's buttons, and the
// tests' coverage check are all read from it, so they cannot drift from what the keys do.
//
// The page hands over what only it knows through GF.keys.mount({targets, task, openTask, openLane, openArchive, after,
// focusChat (opens the chat centred, box focused), view, scroll}): GF.keyTargets() is `targets`, the lanes and tasks in LAYOUT order (the 3D blocks have no screen
// order of their own), including the "+N more" stand-ins and the Done piles.
//
// Rules: never act while typing (an input, textarea, select, contenteditable, IME composition) and never with a modifier
// held, except ctrl-d / ctrl-u (prevented in NORMAL: the browser's bookmark / view-source); layers that own their keys keep
// them (Play, the Stats chart's brush, Schedule's reorder handle, an open "/" menu); Esc steps back one layer; dd and X ask
// first and ignore counts; the focus ring shows only after a key was pressed, so mouse users see nothing new.
(function () {
const GF = window.GF;
if (!GF || window.__gfKeysLoaded) return;
window.__gfKeysLoaded = true;
const { h } = GF;

// ── the setting (KEYS=vim|off: the page is served with it, a read of the queue brings a change) ──────────────────────────
const meta = document.querySelector('meta[name=gf-keys]');
let on = !(meta && meta.content === 'off');

// ── the pieces every key needs ───────────────────────────────────────────────────────────────────────────────────────────
let page = {};  // what the page handed over (mount)
const st = {
  count: '', pend: [],        // a count and the half-typed keys, shown as vim's showcmd
  cur: null, idx: 0,          // the cursor on the board: a target's key ('task:357'), and its place if it goes away
  shown: false,               // the ring appears only after a key was pressed
  item: null,                 // the cursor on a page's rows ([data-vim-item])
  confirm: null,              // {title, text, run}: dd and X ask first
  bar: null,                  // {kind: ':' | '/'}: the line at the bottom
  search: { q: '', hits: [], i: -1 },
  msg: '', msgBad: false, msgT: 0,
  hist: [], histI: -1, own: false,
  prevFocus: null,
};
const U = {};  // the elements: ui (mode line + bar), ring, tag, sheet
const typing = (el) => !!el && (el.isContentEditable
  || (el.tagName === 'INPUT' && !/^(button|checkbox|radio|range|submit|reset|file|color|image)$/i.test(el.type))
  || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT');
const interactive = (el) => !!el && !!el.closest && !!el.closest('button, a[href], summary, [role="button"], [role="tab"], [role="radio"], [role="menuitem"]');
// layers that own their keys
const owns = (el) => !!document.querySelector('.pl-on') || !!(el && el.closest && el.closest('.st-brush, .sc-hdl'));
const visible = (el) => !!el && !el.hidden && !!(el.offsetParent || el.getClientRects().length) && getComputedStyle(el).visibility !== 'hidden';

function topDialog() {
  const ds = [...document.querySelectorAll('dialog[open]')];
  if (ds.length < 2) return ds[0] || null;
  const e = document.elementFromPoint(innerWidth / 2, innerHeight / 2), d = e && e.closest && e.closest('dialog[open]');
  return d || ds[ds.length - 1];
}
// where the keys act now: the ? sheet, a task pane, any other dialog or page, or the board
function layer() {
  const d = topDialog();
  if (d) return { kind: d.classList.contains('vim-sheet') ? 'sheet' : d.id === 'task-pane' ? 'pane' : 'page', el: d };
  const dr = document.getElementById('drawer');
  if (dr && visible(dr)) return { kind: 'page', el: dr };
  for (const id of ['home-over', 'home-host']) { const e = document.getElementById(id); if (e && visible(e)) return { kind: 'page', el: e }; }
  return { kind: 'board', el: null };
}
const targets = () => { try { return (page.targets && page.targets()) || []; } catch (e) { return []; } };
const taskById = (id) => (page.task ? page.task(Number(id)) : null) || (targets().find(t => t.id === Number(id)) || {}).t || null;
const toast = (m, bad) => GF.toast(m, !!bad);

// ── the task's buttons and the keys that press them ─────────────────────────────────────────────────────────────────────
// stateButtons is the pane's own table (what a click can do in each state); the keys are read off it, not copied from it
const MAIN = ['answer', 'approve', 'now', 'ok', 'done-approve'];
function buttonsOf(t) {
  if (!t) return [];
  return (GF.stateButtons(t, (label, action, cls, needsText, prompt) => ({ label, action, cls, needsText, prompt })) || []).filter(Boolean);
}
// which button a key presses for this task: a the main one, A the next one (Just do it, Approve the steps, Redo), c Change, X Decline, dd Drop, s now
function actionFor(t, key) {
  const bs = buttonsOf(t);
  if (key === 'a') return bs.find(b => MAIN.includes(b.action)) || null;
  if (key === 'A') {
    const first = bs.find(b => MAIN.includes(b.action));
    return bs.find(b => b.action === 'go' || b.action === 'redo' || b.action === 'send-back') || (first && first.action === 'answer' ? bs.find(b => b.action === 'approve') : null) || null;
  }
  if (key === 'c') return bs.find(b => b.action === 'revise') || null;
  if (key === 'X') return bs.find(b => b.action === 'decline') || null;
  if (key === 'dd') return bs.find(b => b.action === 'drop') || null;
  if (key === 's') return bs.find(b => b.action === 'now') || (t && (t.status === 'inbox' || t.status === 'ready') && t.hands !== 'mine' ? { label: 'Run now', action: 'now' } : null);
  return null;
}
const KEY_OF = ['a', 'A', 'c', 'X', 'dd', 's'];

// ── the cursor on the board ──────────────────────────────────────────────────────────────────────────────────────────────
function curTarget(ts, peek) {  // peek: only where the cursor is, never put it somewhere
  ts = ts || targets();
  if (!ts.length || (peek && !st.cur)) return null;
  let i = st.cur ? ts.findIndex(t => t.key === st.cur) : -1;
  if (i < 0 && st.cur) i = Math.min(st.idx, ts.length - 1);  // the task left (it moved on, or was dropped): the place it held
  if (i < 0) {  // none yet: the block you clicked or tabbed to, else the first
    const a = document.activeElement, own = a && a.closest && a.closest('[data-id], [data-kind="more"], [data-kind="pile"], [data-kind="lrow"]');
    i = own ? ts.findIndex(t => t.el === own) : -1;
    if (i < 0) i = 0;
  }
  st.cur = ts[i].key; st.idx = i;
  return ts[i];
}
function setCur(ts, i, quiet) {
  i = Math.max(0, Math.min(ts.length - 1, i));
  const t = ts[i]; if (!t) return;
  st.cur = t.key; st.idx = i;
  if (!quiet) show();
  if (page.scroll && t.el && t.el.scrollIntoView) t.el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  paint();
}
const lanesOf = (ts) => [...new Set(ts.map(t => t.lane))];
function moveBy(n) {
  const ts = targets(); if (!ts.length) return msg('Nothing on the board');
  const had = !!st.cur, a = document.activeElement, own = a && a.closest && a.closest('[data-id], [data-kind="more"], [data-kind="pile"], [data-kind="lrow"]');
  const c = curTarget(ts), i = ts.indexOf(c);
  // the very first press starts the cursor at the top of the board, so j lands on the first task and 5j on the fifth
  setCur(ts, i + (!had && !own ? n - Math.sign(n) : n));
}
function moveLane(d, n) {
  const ts = targets(); if (!ts.length) return msg('Nothing on the board');
  const c = curTarget(ts), lanes = lanesOf(ts), li = lanes.indexOf(c.lane);
  const to = Math.max(0, Math.min(lanes.length - 1, li + d * n));
  if (to === li && st.shown) return paint();
  const row = ts.filter(t => t.lane === c.lane).indexOf(c), there = ts.filter(t => t.lane === lanes[to]);
  setCur(ts, ts.indexOf(there[Math.min(row, there.length - 1)]));
}
function jumpTo(n) {  // 357G
  const ts = targets(), i = ts.findIndex(t => t.id === n);
  if (i < 0) return msg(`No #${n} on the board`, true);
  setCur(ts, i);
}

// ── show / hide the cursor and the mode line ─────────────────────────────────────────────────────────────────────────────
let tick = 0;
function show() {
  if (st.shown) return;
  st.shown = true; document.documentElement.classList.add('vim-on');
  tick = setInterval(paint, 300);
  badges();
}
function msg(text, bad) {
  st.msg = text; st.msgBad = !!bad; clearTimeout(st.msgT);
  st.msgT = setTimeout(() => { st.msg = ''; paint(); }, 6000);
  show(); paint();
}
const clearMsg = () => { if (st.msg) { st.msg = ''; clearTimeout(st.msgT); } };

function modeNow() {
  if (st.confirm) return 'CONFIRM';
  if (st.bar) return st.bar.kind === ':' ? 'COMMAND' : 'SEARCH';
  return typing(document.activeElement) ? 'INSERT' : 'NORMAL';
}
function css() {
  if (document.getElementById('gf-keys-css')) return;
  document.head.append(h('style', { id: 'gf-keys-css' }, `
.vim-ui { position: fixed; left: 12px; bottom: 12px; z-index: 2147483000; display: flex; flex-direction: column; gap: 4px; max-width: min(760px, calc(100vw - 24px));
  font: 13px/1.35 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; color: var(--ink, #1c1d21); pointer-events: none; }
.vim-ui[hidden] { display: none; }
.vim-line, .vim-bar { display: flex; align-items: baseline; gap: 10px; padding: 4px 10px; border: 1px solid var(--line, #c9c6bd); border-radius: 8px;
  background: var(--panel, #fff); box-shadow: 0 4px 16px rgba(0,0,0,.18); }
.vim-bar { pointer-events: auto; margin: 0; } .vim-bar[hidden] { display: none; }
.vim-mode { font-weight: 700; letter-spacing: .04em; padding: 0 7px; border-radius: 5px; background: var(--accent, #2f5bd3); color: var(--accent-ink, #fff); }
.vim-ui[data-mode="INSERT"] .vim-mode { background: var(--ok, #2f855a); }
.vim-ui[data-mode="CONFIRM"] .vim-mode { background: var(--bad, #c0392b); }
.vim-ui[data-mode="COMMAND"] .vim-mode, .vim-ui[data-mode="SEARCH"] .vim-mode { background: var(--warn, #b7791f); }
.vim-cmd { color: var(--muted, #666); min-width: 1ch; } .vim-ctx { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.vim-msg { color: var(--muted, #666); } .vim-msg.bad { color: var(--bad, #c0392b); } .vim-ask { font-weight: 650; }
.vim-bar input { flex: 1; min-width: 28ch; font: inherit; border: 0; outline: 0; background: transparent; color: inherit; padding: 0; }
.vim-ring { position: fixed; z-index: 2147482999; pointer-events: none; box-sizing: border-box; border: 3px solid var(--accent, #2f5bd3); border-radius: 8px;
  box-shadow: 0 0 0 2px var(--panel, #fff), 0 0 14px color-mix(in srgb, var(--accent, #2f5bd3) 55%, transparent); }
.vim-ring[hidden], .vim-tag[hidden] { display: none; }
.vim-tag { position: fixed; z-index: 2147482999; pointer-events: none; transform: translate(-50%, -100%); white-space: nowrap; max-width: 90vw; overflow: hidden; text-overflow: ellipsis;
  font: 12px/1.3 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; padding: 2px 8px; border-radius: 6px; background: var(--ink, #1c1d21); color: var(--panel, #fff); }
.vim-on [data-vkey]::after { content: attr(data-vkey); margin-left: 6px; padding: 0 4px; border: 1px solid currentColor; border-radius: 4px; opacity: .6; font: 11px/1.3 ui-monospace, monospace; text-transform: none; letter-spacing: 0; }
.vim-sheet { border: 1px solid var(--line, #c9c6bd); border-radius: 14px; padding: 0; width: min(920px, calc(100vw - 32px)); max-height: calc(100vh - 48px);
  background: var(--panel, #fff); color: var(--ink, #1c1d21); box-shadow: 0 20px 60px rgba(0,0,0,.35); }
.vim-sheet::backdrop { background: rgba(0,0,0,.4); }
.vs-hd { display: flex; align-items: baseline; gap: 12px; padding: 14px 18px 8px; } .vs-hd b { font-size: 17px; } .vs-hd span { color: var(--muted, #666); font-size: 12.5px; }
.vs-cols { columns: 3 230px; column-gap: 26px; padding: 4px 18px 16px; }
.vs-grp { break-inside: avoid; margin: 0 0 14px; } .vs-grp h4 { margin: 0 0 4px; font-size: 11.5px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted, #666); }
.vs-row { display: flex; gap: 10px; align-items: baseline; padding: 2px 0; font-size: 13.5px; } .vs-k { flex: none; min-width: 7.2em; white-space: nowrap; }
.vs-sheet kbd, .vim-sheet kbd { font: 12px/1.3 ui-monospace, SFMono-Regular, Menlo, monospace; padding: 0 5px; border: 1px solid var(--line, #c9c6bd); border-bottom-width: 2px; border-radius: 4px; background: var(--bg, #f3f2ee); margin-right: 3px; }
.vs-ft { padding: 0 18px 14px; color: var(--muted, #666); font-size: 12.5px; line-height: 1.5; }
`));
}
function ui() {
  if (U.ui) return U.ui;
  css();
  U.cmd = h('span', { class: 'vim-cmd' }); U.mode = h('b', { class: 'vim-mode' }, 'NORMAL'); U.ctx = h('span', { class: 'vim-ctx' }); U.msg = h('span', { class: 'vim-msg' });
  U.pre = h('span', {}, ':'); U.input = h('input', { type: 'text', autocomplete: 'off', spellcheck: 'false', 'aria-label': 'Command line', id: 'vim-input' });
  U.bar = h('form', { class: 'vim-bar', hidden: true }, U.pre, U.input);
  U.ui = h('div', { class: 'vim-ui', id: 'vim-ui', hidden: true, role: 'status', 'aria-live': 'polite' }, U.bar, h('div', { class: 'vim-line' }, U.mode, U.cmd, U.ctx, U.msg));
  U.ring = h('div', { class: 'vim-ring', id: 'vim-ring', hidden: true });
  U.tag = h('div', { class: 'vim-tag', id: 'vim-tag', hidden: true });
  U.bar.addEventListener('submit', (e) => { e.preventDefault(); });
  U.input.addEventListener('keydown', barKey);
  document.body.append(U.ui, U.ring, U.tag);
  return U.ui;
}
// a layer in the top layer (a dialog) hides everything outside it, so the mode line, ring and tag live inside the top dialog
function place() {
  if (st.bar) return;  // the bar's box is never moved while it has the focus
  const host = topDialog() || document.body;
  for (const el of [U.ui, U.ring, U.tag]) if (el.parentNode !== host) host.append(el);
}
const trim = (s, n) => (s.length > n ? s.slice(0, n - 1) + '…' : s);
function hint(t) {
  const bs = buttonsOf(t), parts = ['⏎ open'];
  for (const b of bs) {
    const k = KEY_OF.find(k => k !== 's' && (actionFor(t, k) || {}).action === b.action);
    if (k) parts.push(`${k} ${b.label.replace(/…$/, '').toLowerCase()}`);
  }
  return parts.join(' · ');
}
// a 3D block is an empty box whose faces (its children) are what shows: its rect is the faces' together
function rectOf(el) {
  const r = el.getBoundingClientRect();
  if (r.width > 2 && r.height > 2) return r;
  let l = Infinity, t = Infinity, rr = -Infinity, b = -Infinity;
  for (const c of el.querySelectorAll('*')) {
    const q = c.getBoundingClientRect(); if (!q.width && !q.height) continue;
    l = Math.min(l, q.left); t = Math.min(t, q.top); rr = Math.max(rr, q.right); b = Math.max(b, q.bottom);
  }
  return l === Infinity ? r : { left: l, top: t, right: rr, bottom: b, width: rr - l, height: b - t };
}
let lastRect = '';
function paint() {
  if (!on || !st.shown) return;
  ui(); place();
  const L = layer(), mode = modeNow(), ts = L.kind === 'board' ? targets() : [];
  U.ui.hidden = false; U.ui.dataset.mode = mode; U.mode.textContent = mode;
  U.cmd.textContent = st.confirm ? '' : (st.count + st.pend.join('')) || '';
  let ring = null, tagText = '';
  if (st.confirm) { U.ctx.replaceChildren(h('span', { class: 'vim-ask' }, st.confirm.title + '? '), st.confirm.text + '  ', h('span', { class: 'vim-msg' }, 'y yes · n/Esc no')); }
  else if (L.kind === 'sheet') U.ctx.textContent = 'the keys · ? or Esc closes';
  else if (L.kind === 'board') {
    const c = ts.length ? curTarget(ts, true) : null;
    if (!c && ts.length) U.ctx.textContent = 'j k move · ? the keys';
    else if (c) {
      const lane = ts.filter(t => t.lane === c.lane), n = lane.indexOf(c) + 1;
      U.ctx.textContent = `${c.laneName || c.lane} · ${n} of ${lane.length}${c.kind === 'task' ? ` · #${c.id} ${trim(c.title || '', 60)}` : ''}`;
      ring = c.el; tagText = c.kind === 'task' && c.t ? `#${c.id} ${trim(c.title || '', 40)} · ${hint(c.t)}` : c.kind === 'lrow' ? `${trim(c.title || '', 40)} · x tick · ⏎ open` : c.kind === 'more' ? `${c.title || 'more'} · ⏎ open the list` : `${c.title || ''} · ⏎ open`;
    } else U.ctx.textContent = 'the board is empty';
  } else if (L.kind === 'pane') {
    const id = Number(L.el.dataset.task), t = taskById(id);
    U.ctx.textContent = t ? `#${id} ${trim(t.title || '', 60)} · ${hint(t).replace('⏎ open · ', '')}` : `#${id}`;
    badges();
  } else {
    const it = itemsOf(L.el), cur = st.item && it.includes(st.item) ? st.item : null;
    U.ctx.textContent = it.length ? `${it.indexOf(cur) + 1 || 0} of ${it.length} · ⏎ open · j k move · Esc closes` : 'j k scroll · gg G ends · Esc closes';
    ring = cur;
  }
  U.msg.textContent = st.msg; U.msg.classList.toggle('bad', st.msgBad);
  // the ring and its label follow the thing (3D blocks turn with the camera, the page scrolls): moved only when it did
  if (ring && ring.isConnected && ring.getClientRects().length) {
    const r = rectOf(ring), key = [r.left, r.top, r.width, r.height, tagText].map(v => typeof v === 'number' ? Math.round(v) : v).join('|');
    U.ring.hidden = false;
    if (key !== lastRect) {
      lastRect = key;
      Object.assign(U.ring.style, { left: r.left - 4 + 'px', top: r.top - 4 + 'px', width: r.width + 8 + 'px', height: r.height + 8 + 'px' });
      U.tag.hidden = !tagText; U.tag.textContent = tagText;
      const below = r.top < 34;
      U.tag.style.left = Math.max(80, Math.min(innerWidth - 80, r.left + r.width / 2)) + 'px';
      U.tag.style.top = (below ? r.bottom + 34 : r.top - 6) + 'px';
    }
  } else { U.ring.hidden = true; U.tag.hidden = true; lastRect = ''; }
  // .vim-cur: the cursor's own class (the ring is drawn beside the block, never on it: a filter or outline on a 3D block would flatten it)
  for (const el of document.querySelectorAll('.vim-cur')) if (el !== ring) el.classList.remove('vim-cur');
  if (ring && !ring.classList.contains('vim-cur')) ring.classList.add('vim-cur');
}
// the key on each button that has one: the tool bar's page buttons, and the pane's task buttons
function badges() {
  for (const e of TABLE) (e.page || []).forEach((sel, i) => { const b = document.querySelector(sel); if (b && !b.dataset.vkey) b.dataset.vkey = (e.keys[i] || e.keys[0]).replace(/ /g, ''); });
  const L = layer();
  if (L.kind !== 'pane') return;
  const t = taskById(Number(L.el.dataset.task));
  for (const k of KEY_OF) {
    const a = actionFor(t, k); if (!a) continue;
    const b = L.el.querySelector(`[data-act="${a.action}"]`);
    if (b && b.dataset.vkey !== k) b.dataset.vkey = k;
  }
}
addEventListener('scroll', () => { if (st.shown && !glide.busy()) paint(); }, true);  // (a glide paints once, when it ends)
addEventListener('resize', () => { if (st.shown) paint(); });
document.addEventListener('focusin', () => { if (st.shown) paint(); });
document.addEventListener('focusout', () => { if (st.shown) setTimeout(paint, 0); });

// ── the rows inside a page ──────────────────────────────────────────────────────────────────────────────────────────────
const itemsOf = (el) => [...el.querySelectorAll('[data-vim-item]')].filter(visible);
function scroller(el) {
  if (!el) return document.scrollingElement || document.documentElement;
  const ok = (e) => { const o = getComputedStyle(e).overflowY; return /auto|scroll/.test(o) && e.scrollHeight > e.clientHeight + 2; };
  const c = [el, ...el.querySelectorAll('*')].filter(ok).sort((a, b) => b.clientHeight - a.clientHeight)[0];
  return c || (el === document.body || el.id === 'home-host' ? document.scrollingElement || document.documentElement : el);
}
// ── smooth scrolling (#418) ───────────────────────────────────────────────────────────────────────────────────────────────
// j / k, ctrl-d / ctrl-u and
// gg / G on a page that scrolls (the chat above all: a long thread) used to jump 64 px or half a page per key press, and a held key
// repeated that step 30 times a second. Now one rAF loop moves a TARGET and the scroller eases toward it (exponential smoothing, so
// taps stack and every stop is a short ease): a tap is one eased step; j / k held past ~150 ms turns into a velocity scroll that
// speeds up to ~1100 px/s and eases out when the key goes up (the OS's key repeats are ignored: nothing steps per repeat);
// gg / G / ctrl-d / ctrl-u are eased jumps. Under prefers-reduced-motion nothing is animated: every press (a repeat too) steps at
// once. Per frame it reads scrollTop and writes scrollTop and nothing else (the scroll range is read again at most every 200 ms,
// and the ring is painted once at the end, not on each scroll event): no layout thrash on a long thread. Something else moving the
// scroller (the wheel, the chat following a streaming reply) is added to the target, not fought.
const reducedMotion = () => !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
const glide = (() => {
  const TAU = 70, VMAX = 1100, RAMP = 320, HOLD_AFTER = 150, STEP = 64;
  let el = null, layerEl = null, pickedAt = 0, pos = 0, target = 0, max = 0, maxAt = 0, written = 0, raf = 0, last = 0;
  let key = null, dir = 0, downAt = 0, v = 0, ran = false, tw = null;  // tw: a timed jump {from, to, t0, dur}
  const clamp = (y) => Math.max(0, Math.min(max, y));
  function bind(e) {
    if (e !== el || !raf) { el = e; pos = target = written = e.scrollTop; v = 0; tw = null; }
    max = e.scrollHeight - e.clientHeight; maxAt = performance.now();
  }
  function frame(t) {
    raf = 0;
    if (!el || !el.isConnected) return stop();
    const dt = Math.min(50, t - last || 16); last = t;
    const now = el.scrollTop;
    if (Math.abs(now - written) > 2) { target += now - pos; pos = now; }  // moved by something else: the target moves with it
    if (t - maxAt > 200) { max = el.scrollHeight - el.clientHeight; maxAt = t; }
    if (tw) {  // a jump (gg, G, ctrl-d, ctrl-u): ease in and out over a time that grows a little with the distance
      const u = Math.min(1, (t - tw.t0) / tw.dur), k = u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2;
      target = clamp(tw.to); pos = tw.from + (tw.to - tw.from) * k; if (u >= 1) { pos = target; tw = null; }
    } else {
      if (key && t - downAt > HOLD_AFTER) { v = Math.min(VMAX, v + VMAX * dt / RAMP); target += dir * v * dt / 1000; }
      target = clamp(target);
      pos += (target - pos) * (1 - Math.exp(-dt / TAU));
      if (!key && Math.abs(target - pos) < 0.5) pos = target;
    }
    el.scrollTop = pos; written = pos;
    if (!key && !tw && pos === target) return stop();
    raf = requestAnimationFrame(frame);
  }
  function jump(y) {
    const to = clamp(y), now = performance.now();
    tw = { from: pos, to, t0: now, dur: Math.max(220, Math.min(600, 200 + Math.abs(to - pos) * 0.15)) }; key = null; v = 0; target = to; start();
  }
  function start() { ran = true; if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); } }
  function stop() { raf = 0; key = null; v = 0; if (ran) { ran = false; if (st.shown) paint(); } }
  return {
    busy: () => !!raf,
    holding: (k) => key === k,
    // the scroller for a layer: the one picked a moment ago while it is the same layer (finding it reads every element)
    pick(L) {
      const now = performance.now();
      if (el && el.isConnected && layerEl === L.el && now - pickedAt < 3000) return el;
      layerEl = L.el; pickedAt = now; return scroller(L.el);
    },
    // a jump by delta (ctrl-d / ctrl-u: from where an earlier jump is going, so repeats add up) or to y (gg / G)
    step(e, delta) {
      if (reducedMotion()) { e.scrollTop += delta; return; }
      bind(e); jump(tw ? tw.to + delta : target + delta);
    },
    to(e, y) {
      if (reducedMotion()) { e.scrollTop = y; return; }
      bind(e); jump(y);
    },
    // j / k: a tap is one step; held (n = 1, the key still down after a moment) it keeps going at a speed
    press(e, d, n, k, rep) {
      if (reducedMotion()) { e.scrollTop += d * STEP * n; return; }
      if (rep && key === k) return;  // the OS's key repeat: the loop is already moving
      bind(e); if (tw) { target = tw.to; tw = null; } target = clamp(target + d * STEP * n);
      if (n === 1) { key = k; dir = d; downAt = performance.now(); v = 0; }
      start();
    },
    release(k) { if (key && (k == null || key === k)) { key = null; v = 0; } },
  };
})();
document.addEventListener('keyup', (e) => glide.release(e.key));
addEventListener('blur', () => glide.release(null));
document.addEventListener('visibilitychange', () => glide.release(null));

function pageMove(L, d, n, c) {
  const it = itemsOf(L.el);
  if (!it.length) { glide.press(glide.pick(L), d, n, c ? c.seq : null, !!(c && c.rep)); return; }
  let i = st.item ? it.indexOf(st.item) : -1;
  i = i < 0 ? (d > 0 ? 0 : it.length - 1) : Math.max(0, Math.min(it.length - 1, i + d * n));
  st.item = it[i]; it[i].scrollIntoView({ block: 'nearest' }); paint();
}
function pageEnds(L, last) {
  const it = itemsOf(L.el);
  if (it.length) { st.item = it[last ? it.length - 1 : 0]; st.item.scrollIntoView({ block: 'nearest' }); paint(); return; }
  const sc = glide.pick(L); glide.to(sc, last ? sc.scrollHeight : 0);
}
function pageHalf(L, d) {
  const it = itemsOf(L.el);
  if (it.length) return pageMove(L, d, 5);
  const sc = glide.pick(L); glide.step(sc, d * Math.max(80, sc.clientHeight / 2));
}

// ── doing things to a task ──────────────────────────────────────────────────────────────────────────────────────────────
// the task the keys mean: the pane's, else the cursor's
function ctxTask() {
  const L = layer();
  if (L.kind === 'pane') { const id = Number(L.el.dataset.task); return id ? { id, t: taskById(id), pane: L.el } : null; }
  if (L.kind !== 'board') return null;
  const c = curTarget(); return c && c.kind === 'task' ? { id: c.id, t: c.t || taskById(c.id), pane: null } : null;
}
async function afterAct(id, pane) {
  if (pane && page.openTask) await page.openTask(id);  // the pane reads the task again
  if (page.after) await page.after();
  paint();
}
async function press(b, c) {
  if (c.pane) { const btn = c.pane.querySelector(`[data-act="${b.action}"]`); if (btn) { btn.click(); return; } }
  const ok = await GF.act(b.action, c.id, b.needsText, b.prompt);
  if (ok) await afterAct(c.id, c.pane);
}
function doKey(key) {  // a A c s
  const c = ctxTask(); if (!c) return msg('Put the cursor on a task first (j k)', true);
  const b = actionFor(c.t, key);
  if (!b) return msg(`#${c.id}: ${key} has nothing to press while it is ${(c.t && c.t.status || '').replace('_', ' ')}`, true);
  if (b.action === 'done-approve') return ask('APPROVE DONE', `Approve #${c.id} "${trim((c.t && c.t.title) || '', 50)}" as done?`, () => press(b, c));  // #374: it closes the task: asks first
  press(b, c);
}
function ask(title, text, run) { st.confirm = { title, text, run }; show(); paint(); }
function doAsk(key, title) {
  const c = ctxTask(); if (!c) return msg('Put the cursor on a task first (j k)', true);
  const b = actionFor(c.t, key);
  if (!b) return msg(`#${c.id}: ${key === 'dd' ? 'drop' : 'decline'} is not offered while it is ${(c.t && c.t.status || '').replace('_', ' ')}`, true);
  ask(title, `${b.label.replace(/…$/, '')} #${c.id} "${trim((c.t && c.t.title) || '', 50)}"?`, () => press(b, c));
}
async function simple(action, label) {  // p P: hold, release
  const c = ctxTask(); if (!c) return msg('Put the cursor on a task first (j k)', true);
  if (await GF.act(action, c.id)) await afterAct(c.id, c.pane);
}
async function prio(d) {  // + more urgent, - less
  const c = ctxTask(); if (!c) return msg('Put the cursor on a task first (j k)', true);
  const t = c.t; if (!t) return;
  if (t.status === 'done' || t.status === 'dropped') return msg(`#${c.id} is ${t.status}: no priority`, true);
  const p = t.prio ?? 2, to = Math.max(0, Math.min(4, p - d));
  if (to === p) return msg(`#${c.id} is already P${p}`);
  if (await GF.actText('priority', c.id, 'P' + to)) await afterAct(c.id, c.pane);
}
function openCur() {
  const L = layer();
  if (L.kind === 'sheet') return;
  if (L.kind !== 'board') { const it = itemsOf(L.el); if (st.item && it.includes(st.item)) st.item.click(); else if (it.length === 1) it[0].click(); return; }
  const c = curTarget(); if (!c) return;
  show();
  if (c.kind === 'task') page.openTask && page.openTask(c.id);
  else if (c.kind === 'more') page.openLane && page.openLane(c.lane);
  else if (c.kind === 'pile') page.openArchive && page.openArchive(c.pile);
  else if (c.kind === 'lrow') page.openItem && page.openItem(c.item);  // #392: the board's Lists lane: the Lists page, at that item
}
// #392: x on a row of the Lists lane ticks it (the lane's own 5 s Undo)
function tickCur() {
  if (layer().kind !== 'board') return;
  const c = curTarget(undefined, true);
  if (!c || c.kind !== 'lrow') return msg('Put the cursor on a row of the Lists lane first (j k)', true);
  show();
  if (page.tickItem) page.tickItem(c.item);
}
function copyCur() {
  const c = ctxTask(); if (!c) return msg('Put the cursor on a task first (j k)', true);
  const text = `#${c.id} ${(c.t && c.t.title) || ''}`;
  const done = () => msg(`Copied ${trim(text, 60)}`);
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, () => legacyCopy(text, done));
  else legacyCopy(text, done);
}
function legacyCopy(text, done) {
  const ta = h('textarea', { style: 'position:fixed;opacity:0' }, text); document.body.append(ta); ta.select();
  let ok = false; try { ok = document.execCommand('copy'); } catch (e) { /* no clipboard */ }
  ta.remove(); if (ok) done(); else msg('Could not copy', true);
}
async function seenCur(undo) {
  const c = ctxTask(); if (!c) return msg('Put the cursor on a task first (j k)', true);
  const j = await GF.seen([c.id], undo);
  msg(j && j.ok === false ? 'Could not reach the PC' : undo ? `#${c.id}: seen undone` : `#${c.id}: marked seen`, j && j.ok === false);
  if (page.after) page.after();
}
function chatBox() {  // i: the Varys chat as a centred pane (the page's popup, large), the box focused: INSERT; Esc → NORMAL, Esc closes
  if (page.focusChat && page.focusChat() !== false) return;
  const ta = document.querySelector('#gf-dock-host textarea, .gfc-input textarea, dialog[open] textarea');
  if (ta) ta.focus(); else msg('No chat box here', true);
}
async function taskBox() {
  const c = ctxTask(); if (!c) return msg('Put the cursor on a task first (j k)', true);
  if (!c.pane && page.openTask) await page.openTask(c.id);
  const ta = document.querySelector('#task-pane .tp-row textarea');
  if (ta) ta.focus(); else msg('No box for this task', true);
}

// ── pages ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
function closeLayers() {
  for (const d of [...document.querySelectorAll('dialog[open]')]) if (!d.classList.contains('vim-sheet')) d.close();
  const dr = document.getElementById('drawer'); if (dr && visible(dr)) { const x = document.getElementById('drawer-close'); if (x) x.click(); else dr.hidden = true; }
}
// a page that opens with its own box focused would swallow the next keys: an empty box is let go once, within a few seconds (a slow page, the Lists search, takes its focus late)
function unfocus() {
  let n = 0;
  const t = setInterval(() => {
    const a = document.activeElement;
    if (typing(a) && !a.value && !st.bar && a.closest('dialog, #home-host, #drawer')) { a.blur(); clearInterval(t); }
    else if (++n > 40) clearInterval(t);
  }, 100);
}
const schedules = () => (page.schedules ? page.schedules() : msg('Schedules is not on this view', true));  // the 3D view has no button for it
function openPage(sel, fallback) {
  closeLayers(); unfocus();
  const b = document.querySelector(sel);
  if (b && sel === '#home-btn') { if (b.getAttribute('aria-pressed') !== 'true') b.click(); st.item = null; paint(); return; }
  if (b) b.click(); else if (fallback) fallback(); else return msg('That page is not on this view', true);
  st.item = null; paint();
}
function goQueue() {
  closeLayers();
  const q = document.getElementById('queue-btn'), hb = document.getElementById('home-btn');
  if (q && hb && hb.getAttribute('aria-pressed') === 'true') q.click();  // the text view
  else if (hb && hb.getAttribute('aria-pressed') === 'true') hb.click();  // the scene: Home over it
  st.item = null; paint();
}
function side(k) {
  closeLayers();
  const b = document.querySelector(`.gf-sb[data-side="${k}"]`);
  if (!b || b.hidden) return msg(k === 'problems' ? 'No problems right now' : 'That list is not here', true);
  b.click(); st.item = null; unfocus(); paint();
}
function cycleView() {
  const v = (page.view && page.view()) || 'text';
  if (v === '3d') { const b = document.querySelector('#view-sw [data-view="2d"]'); if (b) b.click(); else location.href = '/2d'; }
  else if (v === '2d') location.href = '/text';
  else location.href = '/3d';
}
function tabs(d) {
  const L = layer(), root = L.el || document;
  const list = [...root.querySelectorAll('[role="tablist"]')].find(visible);
  if (!list) return msg('No tabs here', true);
  const ts = [...list.querySelectorAll('[role="tab"]')].filter(visible); if (!ts.length) return;
  const i = Math.max(0, ts.findIndex(t => t.getAttribute('aria-selected') === 'true'));
  ts[(i + d + ts.length) % ts.length].click();
}
function resetView() { const r = document.getElementById('reset'); if (r && !r.hidden) r.click(); else msg('Nothing to reset in this view'); }

// ── search ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
function searchRun(q) {
  const L = layer();
  st.search = { q, hits: [], i: -1, page: L.kind !== 'board' };
  if (!q) return;
  if (L.kind !== 'board') {  // on a page: the text on it
    const found = window.find ? window.find(q, false, false, true) : false;
    msg(found ? `/${q}` : `Not found: ${q}`, !found); return;
  }
  const ts = targets(), lq = q.toLowerCase(), num = q.replace(/^#/, '');
  const isNum = /^\d+$/.test(num), hit = (t) => t.kind === 'task' && (isNum ? String(t.id) === num || (q[0] !== '#' && (t.title || '').toLowerCase().includes(lq)) : (t.title || '').toLowerCase().includes(lq));
  st.search.hits = ts.map((t, i) => (hit(t) ? i : -1)).filter(i => i >= 0);
  if (!st.search.hits.length) return msg(`Not found: ${q}`, true);
  const here = ts.indexOf(curTarget(ts)), at = st.search.hits.findIndex(i => i >= here);
  st.search.i = at < 0 ? 0 : at;
  setCur(ts, st.search.hits[st.search.i]); searchSay();
}
function searchSay() { const s = st.search; msg(`/${s.q}  ${s.i + 1} of ${s.hits.length} · n / N`); }
function searchNext(d) {
  const s = st.search, L = layer();
  if (!s.q) return msg('Nothing to search for: / first', true);
  if (L.kind !== 'board') { if (window.find) window.find(s.q, false, d < 0, true); return; }
  if (!s.hits.length) return msg(`Not found: ${s.q}`, true);
  s.i = (s.i + d + s.hits.length) % s.hits.length;
  setCur(targets(), s.hits[s.i]); searchSay();
}

// ── the command line ─────────────────────────────────────────────────────────────────────────────────────────────────────
function openBar(kind, text) {
  ui(); place();
  st.bar = { kind }; st.prevFocus = document.activeElement; show();
  U.pre.textContent = kind; U.bar.hidden = false; U.ui.hidden = false;
  U.input.value = text || ''; U.input.focus();
  paint();
}
function closeBar(back = true) {
  if (!st.bar) return;
  st.bar = null; U.bar.hidden = true; U.input.value = '';
  const p = st.prevFocus; st.prevFocus = null;
  if (back && p && p.isConnected && p !== document.body && p.focus) p.focus(); else if (document.activeElement === U.input) U.input.blur();
  paint();
}
function barKey(e) {
  e.stopPropagation();
  if (e.isComposing) return;
  if (e.key === 'Escape') { e.preventDefault(); closeBar(); return; }
  if (e.key === 'Enter') { e.preventDefault(); const kind = st.bar.kind, v = U.input.value; closeBar(); if (v.trim()) { st.hist.push(kind + v); st.histI = -1; } kind === '/' ? searchRun(v.trim()) : command(v.trim()); return; }
  if (e.key === 'Backspace' && !U.input.value) { e.preventDefault(); closeBar(); return; }
  if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
    e.preventDefault();
    const mine = st.hist.filter(x => x[0] === st.bar.kind); if (!mine.length) return;
    st.histI = e.key === 'ArrowUp' ? Math.min(mine.length - 1, st.histI + 1) : Math.max(-1, st.histI - 1);
    U.input.value = st.histI < 0 ? '' : mine[mine.length - 1 - st.histI].slice(1); return;
  }
  if (e.key === 'Tab' && st.bar.kind === ':') {
    e.preventDefault();
    const v = U.input.value; if (/\s/.test(v)) return;
    const names = [...new Set([...Object.keys(LOCAL), ...slashNames])].sort(), hits = names.filter(n => n.startsWith(v));
    if (hits.length) U.input.value = (hits.length === 1 ? hits[0] + ' ' : hits.reduce((a, b) => { let i = 0; while (a[i] && a[i] === b[i]) i++; return a.slice(0, i); }));
  }
}
let slashNames = ['needs', 'status', 'plan', 'stats', 'offhours', 'pins', 'settings', 'help', 'approve', 'now', 'hold', 'release', 'add'];
fetch('/api/slash', { cache: 'no-store' }).then(r => r.json()).then(j => { if (j && j.commands) slashNames = j.commands.map(c => c.name); }).catch(() => {});
// the commands that are the page's own (a page, a view, a setting, or a task's button the slash menu has no word for);
// everything else is one of the dashboard's slash commands, run through /api/slash as the chat's / menu does
const needTask = (f) => (rest) => { const m = /^#?(\d+)\s*(.*)$/.exec(rest); if (!m) return msg('Which task? e.g. :drop 357', true); return f(Number(m[1]), m[2].trim()); };
const byId = (act, text) => needTask(async (id, words) => {
  const t = taskById(id); if (!t) return msg(`No #${id} on the board`, true);
  if (text && !words) return msg(`:${act} ${id} needs your words`, true);
  if (await GF.actText(act, id, text ? words : '')) { if (page.after) await page.after(); paint(); }
});
const LOCAL = {
  home: () => openPage('#home-btn'), queue: () => goQueue(), schedule: () => openPage('#schedule-btn'), schedules: () => openPage('#schedules-btn', schedules),
  stats: () => openPage('#stats-btn'), people: () => openPage('#people-btn'), lists: () => openPage('#lists-btn'), pins: () => openPage('#pins-btn'), settings: () => openPage('#settings-btn'),
  needs: () => side('needs'), finished: () => side('finished'), problems: () => side('problems'),
  '3d': () => view('3d'), '2d': () => view('2d'), text: () => view('text'),
  keys: () => sheet(true), help: () => sheet(true), q: () => escStep(), quit: () => escStep(),
  set: (rest) => {
    const m = /^keys\s*(?:=\s*)?(vim|off)$/i.exec(rest);
    if (!m) return msg(':set keys off  (or vim; also Settings › Appearance › Keyboard)', true);
    GF.post('/api/settings', { change: { KEYS: m[1].toLowerCase() } }).then(j => {
      if (!j.ok) return toast(j.error || 'Not saved', true);
      if (m[1].toLowerCase() === 'off') { setting('off'); toast('Keys off. Settings › Appearance › Keyboard turns them back on.'); } else msg('Keys are on');
    });
  },
  drop: byId('drop'), decline: byId('decline'), go: byId('go'), ok: byId('ok'), redo: byId('redo', true), revise: byId('revise', true),
  priority: needTask(async (id, w) => { if (!/^P?[0-4]$/i.test(w)) return msg(':priority 357 P1  (P0 urgent … P4 someday)', true); if (await GF.actText('priority', id, 'P' + w.replace(/^P/i, ''))) { if (page.after) await page.after(); paint(); } }),
  seen: needTask(async (id) => { await GF.seen([id]); if (page.after) page.after(); msg(`#${id}: marked seen`); }),
};
function view(v) {
  const now = page.view && page.view();
  if (v === now) return msg(`Already in the ${v.toUpperCase()} view`);
  if (v === 'text') location.href = '/text';
  else if (now === '3d' || now === '2d') { const b = document.querySelector(`#view-sw [data-view="${v}"]`); if (b) b.click(); }
  else location.href = '/' + v;
}
async function command(line) {
  line = line.replace(/^:+/, '').trim();
  if (!line) return;
  if (/^#?\d+$/.test(line)) return jumpTo(Number(line.replace('#', '')));
  const m = /^(\S+)\s*([\s\S]*)$/.exec(line), name = m[1].toLowerCase(), rest = m[2].trim();
  if (LOCAL[name]) return LOCAL[name](rest);
  let j;
  try { j = await GF.post('/api/slash', { text: '/' + line }); } catch (e) { return msg('Could not reach the PC', true); }
  if (j.pass) return msg(`Not a command: ${name}  (? lists the keys, :help the commands)`, true);
  const r = j.row || {}, out = String(r.out || (j.ok ? 'Done' : j.error || 'That did not work')).replace(/\s+/g, ' ');
  msg(trim(out, 200), !j.ok);
  if (j.ok && page.after) page.after();
  const go = j.open;
  if (go) {
    if (go.what === 'settings') openPage('#settings-btn');
    else if (go.what === 'pins') openPage('#pins-btn');
    else if (go.what === 'stats') openPage('#stats-btn');
    else if (go.what === 'task' && page.openTask) page.openTask(go.id, go.at);
  }
}

// ── the cheat sheet, written from TABLE ─────────────────────────────────────────────────────────────────────────────────
const GROUPS = ['Move', 'The task under the cursor', 'Pages', 'Modes & lists'];
function sheet(open) {
  let d = document.querySelector('dialog.vim-sheet');
  if (d && (open === false || (open == null && d.open))) { d.close(); return; }
  css();
  if (!d) {
    d = h('dialog', { class: 'vim-sheet', 'aria-label': 'Keys' });
    d.addEventListener('close', () => { paint(); });
    document.body.append(d);
  }
  const kbds = (row) => row.split(' ').map(k => h('kbd', {}, k));
  d.replaceChildren(
    h('div', { class: 'vs-hd' }, h('b', {}, 'Keys'), h('span', {}, 'NORMAL mode · ? or Esc closes · off in Settings › Appearance › Keyboard')),
    h('div', { class: 'vs-cols' }, GROUPS.map(g => h('section', { class: 'vs-grp' }, h('h4', {}, g),
      TABLE.filter(e => e.group === g).map(e => h('div', { class: 'vs-row', 'data-keys': e.keys.join('|') }, h('span', { class: 'vs-k' }, kbds(e.row)), h('span', {}, e.words)))))),
    h('div', { class: 'vs-ft' }, h('b', {}, ': '), 'runs the chat\'s / commands (:approve 357 note, :hold 357, :now 357, :plan 357, :add words …) and a few local ones: ',
      Object.keys(LOCAL).filter(k => !/^(q|quit|help)$/.test(k)).map(k => ':' + k).join(' '), '. Tab completes, ↑ brings back the last one.'));
  if (!d.open) d.showModal();
  show(); paint();
}

// ── the table ───────────────────────────────────────────────────────────────────────────────────────────────────────────
// group · row (how the sheet writes it) · words · keys (the sequences, space between the keys of a sequence; C-d is ctrl-d)
// · run(ctx) · act (the task actions it presses) · page (the tool bar buttons it opens). Entries with no keys only document.
const n1 = (ctx) => ctx.n || 1;
const TABLE = [
  { group: 'Move', row: 'j k', words: 'next / previous task', keys: ['j', 'k'], run: (c) => { if (c.rep && glide.holding(c.seq)) return; const L = layer(); if (L.kind === 'sheet') return glide.press(glide.pick(L), c.seq === 'j' ? 1 : -1, 1, c.seq, c.rep); if (L.kind === 'board') return moveBy((c.seq === 'j' ? 1 : -1) * n1(c)); pageMove(L, c.seq === 'j' ? 1 : -1, n1(c), c); } },
  { group: 'Move', row: 'h l', words: 'lane left / right', keys: ['h', 'l'], run: (c) => { if (layer().kind === 'board') moveLane(c.seq === 'l' ? 1 : -1, n1(c)); } },
  { group: 'Move', row: 'gg G', words: 'first / last', keys: ['g g', 'G'], run: (c) => {
    const L = layer(), last = c.seq === 'G';
    if (L.kind !== 'board') return pageEnds(L, last);
    if (c.n && last) return jumpTo(c.n);
    const ts = targets(); if (!ts.length) return; show(); setCur(ts, c.n ? c.n - 1 : last ? ts.length - 1 : 0); } },
  { group: 'Move', row: '357G', words: 'task #357', keys: [], run: null },
  { group: 'Move', row: '⌃d ⌃u', words: 'half a page down / up', keys: ['C-d', 'C-u'], run: (c) => { const L = layer(), d = c.seq === 'C-d' ? 1 : -1; if (L.kind === 'board') return moveBy(d * 5 * n1(c)); pageHalf(L, d); } },
  { group: 'Move', row: '/ n N', words: 'search, next, previous', keys: ['/', 'n', 'N'], run: (c) => { if (c.seq === '/') openBar('/'); else searchNext(c.seq === 'n' ? 1 : -1); } },
  { group: 'Move', row: '5j', words: 'any move takes a count', keys: [], run: null },
  { group: 'The task under the cursor', row: '⏎ o', words: 'open its pane', keys: ['Enter', 'o'], run: () => openCur() },
  { group: 'The task under the cursor', row: 'a', words: 'its main button (Approve, Plan now, Run now, OK, Answer; Approve done asks first)', keys: ['a'], act: ['approve', 'now', 'ok', 'answer', 'done-approve'], run: () => doKey('a') },
  { group: 'The task under the cursor', row: 'A', words: 'its next button (Just do it, Approve the steps, Redo, Send back)', keys: ['A'], act: ['go', 'redo', 'approve', 'send-back'], run: () => doKey('A') },
  { group: 'The task under the cursor', row: 'c', words: 'change the plan', keys: ['c'], act: ['revise'], run: () => doKey('c') },
  { group: 'The task under the cursor', row: 's', words: 'plan / start it now', keys: ['s'], act: ['now'], run: () => doKey('s') },
  { group: 'The task under the cursor', row: 'p P', words: 'hold / release', keys: ['p', 'P'], act: ['hold', 'release'], run: (c) => simple(c.seq === 'p' ? 'hold' : 'release') },
  { group: 'The task under the cursor', row: '+ -', words: 'priority up / down', keys: ['+', '-'], act: ['priority'], run: (c) => prio(c.seq === '+' ? 1 : -1) },
  { group: 'The task under the cursor', row: 'dd', words: 'drop (asks first)', keys: ['d d'], act: ['drop'], run: () => doAsk('dd', 'DROP') },
  { group: 'The task under the cursor', row: 'X', words: 'decline the plan (asks first)', keys: ['X'], act: ['decline'], run: () => doAsk('X', 'DECLINE') },
  { group: 'The task under the cursor', row: 'x', words: 'tick the Lists lane row under the cursor (5 s Undo)', keys: ['x'], run: () => tickCur() },
  { group: 'The task under the cursor', row: 'yy', words: 'copy "#N title"', keys: ['y y'], run: () => copyCur() },
  { group: 'The task under the cursor', row: 'm u', words: 'mark seen / undo it', keys: ['m', 'u'], act: ['seen'], run: (c) => seenCur(c.seq === 'u') },
  { group: 'Pages', row: 'gh gq', words: 'Home · Queue', keys: ['g h', 'g q'], page: ['#home-btn', '#queue-btn'], run: (c) => c.seq === 'g h' ? openPage('#home-btn') : goQueue() },
  { group: 'Pages', row: 'gs gw', words: 'Schedule · Schedules', keys: ['g s', 'g w'], page: ['#schedule-btn', '#schedules-btn'], run: (c) => c.seq === 'g s' ? openPage('#schedule-btn') : openPage('#schedules-btn', schedules) },
  { group: 'Pages', row: 'gi gp', words: 'Stats · People', keys: ['g i', 'g p'], page: ['#stats-btn', '#people-btn'], run: (c) => openPage(c.seq === 'g i' ? '#stats-btn' : '#people-btn') },
  { group: 'Pages', row: 'gl gc', words: 'Lists · Settings', keys: ['g l', 'g c'], page: ['#lists-btn', '#settings-btn'], run: (c) => openPage(c.seq === 'g l' ? '#lists-btn' : '#settings-btn') },
  { group: 'Pages', row: 'gb', words: 'Pins (links you open often)', keys: ['g b'], page: ['#pins-btn'], run: () => openPage('#pins-btn') },
  { group: 'Pages', row: 'gn gf ge', words: 'Needs you · Finished · Problems', keys: ['g n', 'g f', 'g e'], run: (c) => side({ 'g n': 'needs', 'g f': 'finished', 'g e': 'problems' }[c.seq]) },
  { group: 'Pages', row: 'gv', words: 'next view: 3D, 2D, text', keys: ['g v'], run: () => cycleView() },
  { group: 'Pages', row: 'gt gT', words: 'next / previous tab in a pane', keys: ['g t', 'g T'], run: (c) => tabs(c.seq === 'g t' ? 1 : -1) },
  { group: 'Pages', row: 'zz', words: 'reset the 3D view', keys: ['z z'], run: () => resetView() },
  { group: 'Modes & lists', row: 'i I', words: "Varys chat, centred · the task's box", keys: ['i', 'I'], page: ['.gfc-big, .gf-dock'], run: (c) => c.seq === 'i' ? chatBox() : taskBox() },
  { group: 'Modes & lists', row: ':', words: 'command line', keys: [':'], run: () => openBar(':') },
  { group: 'Modes & lists', row: 'Esc', words: 'back to NORMAL, then closes the layer', keys: ['Escape'], run: null },
  { group: 'Modes & lists', row: '?', words: 'this sheet', keys: ['?'], run: () => sheet() },
];
const BY = new Map(), PREFIX = new Set();
for (const e of TABLE) for (const k of e.keys) { BY.set(k, e); const p = k.split(' '); for (let i = 1; i < p.length; i++) PREFIX.add(p.slice(0, i).join(' ')); }

// ── the keys ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
function haveCursor() {
  const L = layer();
  if (L.kind === 'board') return st.shown && !!st.cur;
  return !!st.item && itemsOf(L.el).includes(st.item);
}
addEventListener('pointerdown', () => { st.own = true; }, true);  // you clicked somewhere: Enter belongs to what you clicked
document.addEventListener('keydown', (e) => { if (e.key === 'Tab') st.own = true; }, true);
const MOD_ONLY = new Set(['Shift', 'Control', 'Alt', 'Meta', 'CapsLock', 'AltGraph', 'Dead']);
function token(e) { return e.ctrlKey ? 'C-' + e.key.toLowerCase() : e.key; }
function reset() { st.count = ''; st.pend = []; }
function escStep() {  // one step back: confirm, the bar, the half-typed keys, the sheet, a pane or page (their own Esc), the drawer, Home
  if (st.confirm) { st.confirm = null; paint(); return true; }
  if (st.bar) { closeBar(); return true; }
  if (st.count || st.pend.length) { reset(); paint(); return true; }
  const L = layer();
  if (L.kind === 'sheet' || L.kind === 'pane' || (L.el && L.el.tagName === 'DIALOG')) { L.el.close(); return true; }
  if (L.el && L.el.id === 'drawer') { const x = document.getElementById('drawer-close'); if (x) x.click(); return true; }
  if (L.el && (L.el.id === 'home-over' || L.el.id === 'home-host')) { goQueue(); return true; }
  if (st.msg) { clearMsg(); paint(); return true; }
  return false;
}
function onEsc(e) {
  if (e.defaultPrevented) return;  // a handler that already took it (the reply bar, a menu, Play) wins
  const t = e.target;
  if (typing(t)) { e.preventDefault(); t.blur(); paint(); return; }  // INSERT → NORMAL: the words stay in the box; the next Esc closes the layer
  const menu = document.getElementById('app-menu'); if (menu && !menu.hidden) return;  // its own listener closes it
  if (st.confirm || st.bar || st.count || st.pend.length || st.msg && !layer().el) { e.preventDefault(); escStep(); }
}
function onKey(e) {
  if (!on) return;
  if (e.isComposing || e.keyCode === 229) return;
  if (e.key === 'Escape') return onEsc(e);
  if ((e.defaultPrevented && !mine.has(e)) || MOD_ONLY.has(e.key)) return;
  if (typing(e.target)) return;
  if (e.metaKey || e.altKey) return;
  if (e.ctrlKey && !((e.key === 'd' || e.key === 'u') && !e.shiftKey)) return;
  if (owns(e.target)) return;
  if (!document.body) return;
  const tok = token(e);
  if (st.confirm) {  // only y confirms; any other key cancels
    e.preventDefault();
    const c = st.confirm; st.confirm = null; paint();
    if (e.key === 'y' || e.key === 'Y') c.run(); else msg('Cancelled');
    return;
  }
  if (tok.length > 1 && !tok.startsWith('C-') && tok !== 'Enter') return;  // Tab, arrows, F-keys, Backspace …: not ours
  // Enter on a button or a link clicks it, when you Tabbed or clicked to it; once the keys moved the cursor, Enter opens what it is on
  if (tok === 'Enter' && interactive(e.target) && e.target !== document.body && (st.own || !haveCursor())) return;
  if (tok === ' ') return;
  if (!st.pend.length && (/^[1-9]$/.test(tok) || (st.count && tok === '0'))) { e.preventDefault(); st.count += tok; show(); paint(); return; }
  clearMsg(); st.own = false;
  const seq = st.pend.concat(tok).join(' '), ent = BY.get(seq);
  if (ent && ent.run) {
    e.preventDefault();
    const n = st.count ? Number(st.count) : 0;
    // dd and X ask first and ignore counts: 3dd drops one task and asks
    reset(); show();
    ent.run({ n: /^(d d|X)$/.test(seq) ? 0 : n, seq, rep: e.repeat });
    if (!(e.repeat && glide.busy())) paint();  // (a held key's repeats: the glide paints once, at its end)
    return;
  }
  if (PREFIX.has(seq)) { e.preventDefault(); st.pend.push(tok); show(); paint(); return; }
  const had = st.pend.length > 0;
  reset();
  if (had) { e.preventDefault(); paint(); }  // a half-typed sequence that went nowhere ends here
}
document.addEventListener('keydown', onKey);
// ctrl-d / ctrl-u in NORMAL are the browser's bookmark and view-source: caught first, in the capture phase
const mine = new WeakSet();  // the events this layer prevented itself (onKey must not mistake them for another handler's)
document.addEventListener('keydown', (e) => {
  if (on && e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && (e.key === 'd' || e.key === 'u') && !typing(e.target) && !e.isComposing) { mine.add(e); e.preventDefault(); }
}, true);

// ── the page's side ──────────────────────────────────────────────────────────────────────────────────────────────────────
function setting(v) {
  const now = v !== 'off';
  if (now === on) return;
  on = now;
  if (!on) {
    closeBar(false); st.confirm = null; reset(); clearInterval(tick); st.shown = false;
    document.documentElement.classList.remove('vim-on');
    for (const el of [U.ui, U.ring, U.tag]) if (el) el.hidden = true;
    for (const el of document.querySelectorAll('[data-vkey]')) delete el.dataset.vkey;
    for (const el of document.querySelectorAll('.vim-cur')) el.classList.remove('vim-cur');
    const d = document.querySelector('dialog.vim-sheet'); if (d && d.open) d.close();
  }
}
GF.keys = {
  table: TABLE, get enabled() { return on; }, setting,
  mount(o) { page = o || {}; GF.keyTargets = page.targets; },
  repaint() { if (st.shown) paint(); },
  state: () => ({ mode: modeNow(), count: st.count, pending: st.pend.join(' '), cursor: st.cur, shown: st.shown, confirm: !!st.confirm, bar: st.bar && st.bar.kind, layer: layer().kind, msg: st.msg }),
  actionFor, buttonsOf, KEY_OF, LOCAL: Object.keys(LOCAL),
};
})();
