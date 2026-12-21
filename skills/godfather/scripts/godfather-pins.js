// godfather-pins.js — Pins (#390), both desk views: the links the operator opens often (opq_pins.py, /api/pins).
// 
// Served at /pins.js and loaded the first time it opens (GF.openPins in godfather-common.js); it brings its own styles.
// A page over the board with its own address (/#pins), a key (`gb`), a slash command (/pins) and a Pins button.
//   the list     one row per pin in the order he set: its number (the keys 1 to 9 open it), what it is (ARTIFACT, PR, PAGE,
//                TASK, LINK), its title and where it goes; ↑ ↓ move it, ✎ renames it, ✕ unpins it
//   open         an address opens in a new tab, a task opens its window, a page a task made opens in a new tab; each open is counted
//   pin a link   a box for an address (or #task), with an optional title; a star on any task page pins it too
//   frequent     links he opened three times or more that are not pinned, most opened first: Pin or Not this; never pinned for him
(function () {
  const GF = window.GF;
  const { h, post, toast } = GF;
  const STYLE = `
dialog.pn-page { --p-acc: var(--accent, var(--ink)); --p-acc-ink: var(--accent-ink, var(--bg)); --p-chip: color-mix(in srgb, var(--ink) 6%, var(--panel));
  border: 1px solid var(--line); border-radius: 14px; background: var(--panel); color: var(--ink); padding: 0; font: 14px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif;
  width: min(760px, calc(100vw - 24px)); height: min(640px, calc(100dvh - 32px)); max-width: none; max-height: none; overflow: hidden; }
dialog.pn-page[open] { display: grid; grid-template-rows: auto auto minmax(0, 1fr); }
dialog.pn-page::backdrop { background: rgba(0, 0, 0, .4); }
.pn-page :where(button) { font: inherit; font-size: 12.5px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); padding: 4px 10px; cursor: pointer; }
.pn-page :where(button:hover) { border-color: var(--p-acc); }
.pn-page :where(button:focus-visible, input:focus-visible, a:focus-visible) { outline: 2px solid var(--p-acc); outline-offset: 1px; }
.pn-page button.primary { background: var(--p-acc); border-color: var(--p-acc); color: var(--p-acc-ink); }
.pn-page input[type=text] { font: inherit; font-size: 13px; border: 1px solid var(--line); border-radius: 8px; padding: 6px 10px; background: var(--panel); color: var(--ink); min-width: 0; }
.pn-hd { display: flex; align-items: center; gap: 10px 12px; padding: 12px 16px; border-bottom: 1px solid var(--line); }
.pn-hd .ttl { flex: 1 1 auto; min-width: 0; } .pn-hd .ttl b { display: block; font-size: 17px; } .pn-hd .ttl small { display: block; color: var(--muted); font-size: 12.5px; }
.pn-hd .x { font-size: 15px; line-height: 1; padding: 5px 9px; }
.pn-add { display: flex; flex-wrap: wrap; gap: 8px; padding: 10px 16px; border-bottom: 1px solid var(--line); }
.pn-add input[name=url] { flex: 2 1 240px; } .pn-add input[name=title] { flex: 1 1 140px; }
.pn-body { overflow: auto; padding: 6px 8px 14px; min-height: 0; }
.pn-sub { padding: 14px 10px 4px; font-size: 11px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); font-weight: 600; }
.pn-empty { padding: 28px 14px; color: var(--muted); text-align: center; font-size: 13.5px; }
.pn-row { display: grid; grid-template-columns: 22px auto minmax(0, 1fr) auto; gap: 8px; align-items: center; padding: 6px 8px; border-radius: 10px; }
.pn-row:hover, .pn-row:focus-within { background: var(--p-chip); }
.pn-row .no { color: var(--muted); font: 600 12px/1 ui-monospace, monospace; text-align: right; }
.pn-row .k { font: 700 10px/1 ui-monospace, monospace; letter-spacing: .06em; padding: 5px 6px; border-radius: 6px; background: var(--p-chip); color: var(--muted); }
.pn-row .k.artifact { background: color-mix(in srgb, var(--p-acc) 14%, transparent); color: var(--p-acc); }
.pn-row .k.pr { background: color-mix(in srgb, var(--ok, #2a9d5c) 15%, transparent); color: var(--ok, #2a9d5c); }
.pn-open { display: grid; text-align: left; min-width: 0; border: 1px solid transparent !important; background: transparent !important; padding: 2px 4px !important; }
.pn-open b { font-weight: 600; font-size: 13.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pn-open small { color: var(--muted); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pn-open[aria-current="true"] { outline: 2px solid var(--p-acc); outline-offset: 1px; }
.pn-acts { display: flex; gap: 4px; } .pn-acts button { padding: 2px 8px; min-width: 28px; }
.pn-acts button:disabled { opacity: .4; cursor: default; }
.pn-ren { display: flex; gap: 6px; grid-column: 3 / -1; } .pn-ren input { flex: 1 1 auto; }
@media (max-width: 560px) { .pn-row { grid-template-columns: 18px auto minmax(0, 1fr); } .pn-acts { grid-column: 3; } }
`;
  let dlg = null, opts = {}, data = { pins: [], suggestions: [] }, renaming = null, off = null;
  const css = () => { if (!document.getElementById('gf-pins-css')) document.head.append(h('style', { id: 'gf-pins-css' }, STYLE)); };
  const host = (u) => { try { return new URL(u, location.href).host.replace(/^www\./, ''); } catch (e) { return u; } };
  const where = (p) => p.kind === 'task' ? 'opens its window' : p.url.startsWith('/pages/') ? 'a page of a task' : host(p.url);
  const KIND = { artifact: 'ARTIFACT', pr: 'PR', page: 'PAGE', task: 'TASK', link: 'LINK' };

  // open one: a task's window, or the address in a new tab; counted either way
  function openPin(p) {
    GF.pinNote(p.url, p.title);
    if (p.kind === 'task') {
      const id = Number(p.url.slice(5));
      if (opts.open) { dlg.close(); opts.open(id); } else toast('Open #' + id + ' from the board');
    } else GF.openLink(p.url);
  }
  async function change(body) {
    let j;
    try { j = await post('/api/pins', body); } catch (e) { j = { ok: false, error: 'Could not reach the dashboard' }; }
    if (!j.ok) { toast(j.error || 'Not saved', true); return null; }
    toast(j.out || 'Done');
    data = { pins: j.pins, suggestions: j.suggestions };
    GF.pinsSet(j.pins);
    return j;
  }
  function row(p, i, n) {
    const open = h('button', { type: 'button', class: 'pn-open', 'data-vim-item': '', title: p.url, onclick: () => openPin(p) }, h('b', { dir: 'auto' }, p.title),
      h('small', {}, where(p) + (p.opens ? ` · opened ${p.opens} time${p.opens === 1 ? '' : 's'}` : '')));
    if (renaming === p.id) {
      const inp = h('input', { type: 'text', value: p.title, 'aria-label': 'Title', maxlength: 80 });
      const save = async () => { const t = inp.value.trim(); renaming = null; if (t && t !== p.title) await change({ action: 'rename', id: p.id, title: t }); render(); };
      inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); save(); } else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); renaming = null; render(); } });
      setTimeout(() => { inp.focus(); inp.select(); }, 0);
      return h('li', { class: 'pn-row', 'data-id': p.id }, h('span', { class: 'no' }, String(i + 1)), h('span', { class: 'k ' + p.kind }, KIND[p.kind] || 'LINK'),
        h('div', { class: 'pn-ren' }, inp, h('button', { type: 'button', class: 'primary', onclick: save }, 'Save'),
          h('button', { type: 'button', onclick: () => { renaming = null; render(); } }, 'Cancel')));
    }
    const btn = (label, aria, run, dis) => h('button', { type: 'button', 'aria-label': aria, title: aria, disabled: dis || null, onclick: run }, label);
    return h('li', { class: 'pn-row', 'data-id': p.id },
      h('span', { class: 'no', title: i < 9 ? `key ${i + 1} opens it` : '' }, String(i + 1)), h('span', { class: 'k ' + p.kind }, KIND[p.kind] || 'LINK'), open,
      h('div', { class: 'pn-acts' },
        btn('↑', 'Move up', async () => { await change({ action: 'move', id: p.id, to: 'up' }); render(); focusRow(p.id, 'up'); }, i === 0),
        btn('↓', 'Move down', async () => { await change({ action: 'move', id: p.id, to: 'down' }); render(); focusRow(p.id, 'down'); }, i === n - 1),
        btn('✎', 'Rename', () => { renaming = p.id; render(); }),
        btn('✕', 'Unpin', async () => { await change({ action: 'rm', id: p.id }); render(); })));
  }
  // after a move the button that was pressed stays under the cursor in its new place
  function focusRow(id, which) {
    const b = dlg.querySelector(`.pn-row[data-id="${id}"] .pn-acts button[aria-label="${which === 'up' ? 'Move up' : 'Move down'}"]`) || dlg.querySelector(`.pn-row[data-id="${id}"] .pn-open`);
    if (b && !b.disabled) b.focus(); else { const o = dlg.querySelector(`.pn-row[data-id="${id}"] .pn-open`); if (o) o.focus(); }
  }
  function suggestion(s) {
    return h('li', { class: 'pn-row sg' }, h('span', { class: 'no' }, '+'), h('span', { class: 'k ' + s.kind }, KIND[s.kind] || 'LINK'),
      h('button', { type: 'button', class: 'pn-open', 'data-vim-item': '', title: s.url, onclick: () => { GF.pinNote(s.url, s.title); GF.openLink(s.url); } },
        h('b', { dir: 'auto' }, s.title), h('small', {}, `${host(s.url)} · opened ${s.opens} times`)),
      h('div', { class: 'pn-acts' },
        h('button', { type: 'button', class: 'primary', onclick: async () => { await change({ action: 'add', url: s.url, title: s.title }); render(); } }, 'Pin'),
        h('button', { type: 'button', title: 'Do not offer it again', onclick: async () => { await change({ action: 'dismiss', url: s.url }); render(); } }, 'Not this')));
  }
  function render() {
    const body = dlg.querySelector('.pn-body'), keep = body.scrollTop;
    const ps = data.pins || [], sg = data.suggestions || [];
    body.replaceChildren(
      ps.length ? h('ol', { class: 'pn-list', style: 'list-style:none;margin:0;padding:0' }, ps.map((p, i) => row(p, i, ps.length)))
        : h('div', { class: 'pn-empty' }, 'Nothing pinned yet. Star a link on a task’s page (☆), or paste one above.'),
      sg.length ? h('div', { class: 'pn-sub' }, 'You open these often') : null,
      sg.length ? h('ol', { class: 'pn-list', style: 'list-style:none;margin:0;padding:0' }, sg.map(suggestion)) : null);
    body.scrollTop = keep;
  }
  function build() {
    const url = h('input', { type: 'text', name: 'url', placeholder: 'Paste an address, or #390 for a task…', 'aria-label': 'Address to pin', autocomplete: 'off' });
    const title = h('input', { type: 'text', name: 'title', placeholder: 'Title (optional)', 'aria-label': 'Title', maxlength: 80, autocomplete: 'off' });
    const form = h('form', { class: 'pn-add' }, url, title, h('button', { type: 'submit', class: 'primary' }, 'Pin it'));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const u = url.value.trim(); if (!u) { url.focus(); return; }
      const j = await change({ action: 'add', url: u, title: title.value.trim(), top: false });
      if (j) { url.value = ''; title.value = ''; render(); }
    });
    dlg.replaceChildren(
      h('header', { class: 'pn-hd' },
        h('div', { class: 'ttl' }, h('b', {}, 'Pins'), h('small', {}, 'The links you open often. Keys 1–9 open one; ☆ on a task’s page pins it')),
        h('button', { type: 'button', class: 'x', 'aria-label': 'Close', onclick: () => dlg.close() }, '✕')),
      form, h('div', { class: 'pn-body' }));
    // 1–9 open the nth pin, while nothing is being typed
    dlg.addEventListener('keydown', (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey || !/^[1-9]$/.test(e.key)) return;
      const t = e.target; if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
      const p = (data.pins || [])[Number(e.key) - 1]; if (p) { e.preventDefault(); e.stopPropagation(); openPin(p); }
    });
  }
  async function load() {
    const j = await (await fetch(GF.phone ? '/api/m/pins' : '/api/pins', { cache: 'no-store' })).json();
    data = { pins: j.pins || [], suggestions: j.suggestions || [] };
    GF.pinsSet(data.pins);
  }
  async function open(o) {
    opts = { ...opts, ...(o || {}) };
    css();
    if (!dlg) {
      dlg = h('dialog', { class: 'pn-page', id: 'pins-page', 'aria-label': 'Pins' });
      document.body.append(dlg);
      build();
      dlg.addEventListener('close', () => { renaming = null; if (off) { off(); off = null; } if (location.hash === '#pins') history.replaceState(null, '', location.pathname + location.search); });
    }
    try { await load(); } catch (e) { toast('Couldn’t read the pins: ' + e.message, true); return; }
    renaming = null;
    render();
    if (!dlg.open) dlg.showModal();
    if (location.hash !== '#pins') history.replaceState(null, '', location.pathname + location.search + '#pins');
    // a star pressed elsewhere, or a phone, shows here without a reload
    if (!off) off = GF.onPins((list) => { if (dlg.open && JSON.stringify((data.pins || []).map(p => p.id)) !== JSON.stringify(list.map(p => p.id))) { load().then(render).catch(() => {}); } });
  }
  GF.pinsView = { open, reload: async () => { await load(); render(); } };
})();
