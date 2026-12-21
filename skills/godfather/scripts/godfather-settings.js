// godfather-settings.js — Settings (#58), both views: every setting in one place. Served at /settings.js and loaded the
// first time Settings opens (GF.openSettings in godfather-common.js), so the first load of either view stays as light.
//
// One page with sections (option A): a rail of the groups on a desk, a row of chips on a phone, Find, and a save bar for
// the plain rows. Every row shows its value, one line on what it does and the config keys it writes (opq.SETTINGS, read
// from /api/settings). The editors that already exist are mounted, not rebuilt: the account cards (GF.limitsEditor), the
// theme cards, the persona form and #52's lock screen (GF.personaliseParts), off-hours (GF.offHoursControl), #57's memory editor when there is
// one (GF.memoryEditor); Workspaces, Schedules and Add account open on top. Those save through their own endpoints; the
// plain rows save through /api/settings (opq.set_settings: checked, an audit line each). Recent changes lists them all.
(function () {
  const GF = window.GF;
  const { h, post } = GF;
  const STYLE = `
dialog.gf-set { --s-acc: var(--accent, var(--ink)); --s-acc-ink: var(--accent-ink, var(--bg)); --s-chip: var(--chip, color-mix(in srgb, var(--ink) 7%, var(--panel)));
  border: 1px solid var(--line); border-radius: 14px; background: var(--panel); color: var(--ink); padding: 0;
  width: min(1000px, calc(100vw - 24px)); height: min(800px, calc(100dvh - 32px)); max-width: none; max-height: none; overflow: hidden; }
dialog.gf-set[open] { display: grid; grid-template-rows: auto minmax(0, 1fr) auto; }
dialog.gf-set::backdrop { background: rgba(0, 0, 0, .4); }
.gf-set :where(button) { font: inherit; font-size: 12.5px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); padding: 4px 10px; cursor: pointer; }
.gf-set :where(button:hover) { border-color: var(--s-acc); }
.gf-set :where(button.primary, .btn.primary) { background: var(--s-acc); border-color: var(--s-acc); color: var(--s-acc-ink); }
.gf-set :where(button.danger) { color: var(--bad); }
.gf-set :where(button:disabled) { opacity: .5; cursor: default; }
.gf-set :where(button:focus-visible, input:focus-visible) { outline: 2px solid var(--s-acc); outline-offset: 1px; }
.set-hd { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 12px 16px; border-bottom: 1px solid var(--line); min-width: 0; }
.set-hd b { font-size: 16px; }
.set-find { flex: 1 1 220px; max-width: 380px; margin-left: 12px; font: inherit; font-size: 13px; border: 1px solid var(--line); border-radius: 8px; padding: 5px 9px;
  background: var(--panel); color: var(--ink); min-width: 0; }
.set-hd .sp { flex: 1; }
.set-body { display: grid; grid-template-columns: 196px minmax(0, 1fr); min-height: 0; min-width: 0; }
.set-nav { position: relative; border-right: 1px solid var(--line); padding: 10px 8px; overflow: auto; display: flex; flex-direction: column; gap: 2px; }
.gf-set .set-nav button { text-align: left; display: flex; justify-content: space-between; gap: 8px; padding: 7px 10px; border-radius: 8px; border: 0; background: none;
  font-size: 13.5px; color: var(--ink); }
.gf-set .set-nav button small { color: var(--muted); font-variant-numeric: tabular-nums; }
.gf-set .set-nav button:hover { background: color-mix(in srgb, var(--s-chip) 60%, transparent); }
.gf-set .set-nav button[aria-current="true"] { background: var(--s-chip); font-weight: 600; }
.gf-set .set-nav button.none { opacity: .4; }
.set-nav .sep { border-top: 1px solid var(--line); margin: 6px 4px; }
.set-content { position: relative; overflow: auto; padding: 0 22px 28px; min-width: 0; overscroll-behavior: contain; }
.set-grp { padding-top: 18px; }
.set-grp[hidden] { display: none; }
.set-grp > h3 { font-size: 12px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); margin: 0; font-weight: 650; }
.set-grp > .gsum { font-size: 13px; color: var(--muted); margin: 2px 0 8px; max-width: 70ch; }
.set-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 4px 22px; padding: 12px 0; border-top: 1px solid var(--line); align-items: start; min-width: 0; }
.set-row[hidden] { display: none; }
.set-row.wide { grid-template-columns: minmax(0, 1fr); }
.set-row .lab { font-weight: 600; font-size: 13.5px; display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; }
.set-row.dirty .lab::after { content: "edited"; font-weight: 500; font-size: 11px; color: var(--s-acc); border: 1px solid var(--s-acc); border-radius: 999px; padding: 0 6px; }
.set-row .help { font-size: 12.5px; color: var(--muted); max-width: 60ch; }
.set-row .keys { margin-top: 4px; display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: center; }
.set-dev { display: flex; flex-direction: column; gap: 10px; max-width: 680px; }
.set-dev .p, .set-dev .sum { font-size: 12.5px; color: var(--muted); }
.set-dev-code { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 14px; border: 1px solid var(--s-acc); border-radius: 10px; padding: 10px 14px; }
.set-dev-code[hidden] { display: none; }
.set-dev-code b { font: 600 15px/1.35 var(--mono, ui-monospace, monospace); overflow-wrap: anywhere; user-select: all; }
.set-dev-code span { font-size: 12.5px; color: var(--muted); }
.set-dev-list { display: flex; flex-direction: column; }
.set-dev-row { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 8px 0; border-top: 1px solid var(--line); flex-wrap: wrap; }
.set-dev-row .b { display: flex; gap: 6px; }
.set-row code { font: 11.5px/1.5 var(--mono, ui-monospace, monospace); color: var(--ink); background: var(--s-chip); border-radius: 5px; padding: 0 5px; overflow-wrap: anywhere; }
.set-row .def, .set-row .how, .set-row .note { font-size: 11.5px; color: var(--muted); }
.set-row .note { color: var(--warn); }
/* #136: a notice that stays in view (the Text view row), the in-place ask before a switch like it turns on, which view this window shows */
.set-warn { grid-column: 1 / -1; max-width: 640px; font-size: 12.5px; line-height: 1.45; color: var(--ink); border-radius: 8px; padding: 7px 10px;
  border: 1px solid color-mix(in srgb, var(--warn) 45%, var(--line)); background: color-mix(in srgb, var(--warn) 13%, var(--panel)); }
.set-warn b { color: var(--warn); }
.set-ask { grid-column: 1 / -1; max-width: 640px; display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; font-size: 13px; border-radius: 8px;
  padding: 8px 10px; border: 1px solid var(--warn); background: var(--panel); }
.set-ask > span:first-child { flex: 1 1 260px; min-width: 0; } .set-ask .btns { display: flex; gap: 6px; }
.set-now { font-size: 12px; color: var(--muted); white-space: nowrap; }
.set-pill { font-size: 10.5px; border: 1px solid var(--line); border-radius: 999px; padding: 0 7px; color: var(--muted); white-space: nowrap; }
.set-pill.lock { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 50%, var(--line)); }
.set-row .rc { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; justify-content: flex-end; min-width: 0; }
.set-row.wide .rc { justify-content: flex-start; margin-top: 6px; display: block; }
.set-row.stack { grid-template-columns: minmax(0, 1fr); } .set-row.stack .rc { justify-content: flex-start; margin-top: 6px; }
.set-row .err { grid-column: 1 / -1; color: var(--bad); font-size: 12.5px; }
.set-row .err:empty { display: none; }
.set-inp { font: inherit; font-size: 13px; border: 1px solid var(--line); border-radius: 8px; padding: 4px 8px; background: var(--panel); color: var(--ink); min-width: 0; }
.set-inp[type=number] { width: 78px; text-align: right; font-variant-numeric: tabular-nums; }
.set-inp.set-win { width: 116px; font-variant-numeric: tabular-nums; }
.set-inp.bad { border-color: var(--bad); box-shadow: 0 0 0 1px var(--bad); }
.set-nf { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; white-space: nowrap; }
.set-nf .pre, .set-nf .unit { color: var(--muted); }
.set-seg { display: inline-flex; flex-wrap: wrap; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; max-width: 100%; }
.gf-set .set-seg button { border: 0; border-left: 1px solid var(--line); border-radius: 0; padding: 4px 11px; font-size: 12.5px; background: none; color: var(--ink); }
.gf-set .set-seg button:first-child { border-left: 0; }
.gf-set .set-seg button[aria-checked="true"] { background: var(--s-acc); color: var(--s-acc-ink); }
.set-sw { display: inline-flex; align-items: center; gap: 8px; cursor: pointer; font-size: 13px; }
.set-sw input { appearance: none; width: 34px; height: 20px; border-radius: 999px; background: var(--bar, var(--line)); border: 1px solid var(--line); position: relative; margin: 0; cursor: pointer; }
.set-sw input::after { content: ""; position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; border-radius: 50%; background: var(--muted); transition: transform .15s; }
.set-sw input:checked { background: var(--s-acc); border-color: var(--s-acc); }
.set-sw input:checked::after { transform: translateX(14px); background: var(--s-acc-ink); }
.set-ro { font-size: 13px; text-align: right; overflow-wrap: anywhere; max-width: 320px; }
.set-link { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: 13px; }
.set-link .sum { color: var(--muted); }
.set-acc { border: 1px solid var(--line); border-left: 3px solid var(--acct, var(--muted)); border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; min-width: 0; }
.set-acc-hd { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 13px; }
.set-acc-hd b { font-size: 14px; } .set-acc-hd .use { margin-left: auto; color: var(--muted); font-size: 12.5px; font-variant-numeric: tabular-nums; }
.set-ses { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 6px 14px; align-items: center; font-size: 12.5px; max-width: 460px; }
.set-ses .hd { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .05em; }
.set-ses .an { display: inline-flex; align-items: center; gap: 7px; } .set-ses .an i { width: 8px; height: 8px; border-radius: 50%; background: var(--acct, var(--muted)); }
.set-ses .tot { color: var(--muted); font-variant-numeric: tabular-nums; text-align: right; padding-right: 8px; }
.set-ses-ft { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 8px; font-size: 12px; color: var(--muted); }
.set-ses-err { color: var(--bad); font-size: 12.5px; margin-top: 6px; } .set-ses-err:empty { display: none; }
.set-mem { width: 100%; max-width: 560px; font-size: 12.5px; }
.set-mem .lbl { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; color: var(--muted); margin-bottom: 4px; }
.set-mem .lbl b { color: var(--ink); font-weight: 500; }
.set-mem .track { position: relative; height: 10px; border-radius: 999px; background: var(--bar, var(--line)); }
.set-mem .fill { height: 100%; border-radius: 999px; background: var(--ok); max-width: 100%; }
.set-mem .tick { position: absolute; top: -3px; width: 2px; height: 16px; border-radius: 1px; }
.set-mem .tick.h { background: var(--warn); } .set-mem .tick.p { background: var(--bad); }
.set-wsl { display: flex; flex-direction: column; margin-bottom: 8px; }
.set-wsl > div { display: grid; grid-template-columns: 12px minmax(0, 1fr); gap: 2px 10px; padding: 6px 0; border-top: 1px solid var(--line); font-size: 13px; }
.set-wsl > div:first-child { border-top: 0; }
.set-wsl i { width: 10px; height: 10px; border-radius: 50%; margin-top: 5px; background: var(--ws, var(--muted)); }
.set-wsl .p { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
.set-wsl .bo { opacity: .6; }  /* #389: a back-office monitor, greyed */
.set-wsl .bo b { font-weight: 600; }
.set-aud { display: flex; flex-direction: column; font-size: 12.5px; }
.set-aud > div { padding: 7px 0; border-top: 1px solid var(--line); display: grid; grid-template-columns: 92px minmax(0, 1fr); gap: 10px; }
.set-aud > div:first-child { border-top: 0; }
.set-aud .w { font: 11.5px/1.6 var(--mono, ui-monospace, monospace); color: var(--muted); }
.set-none { color: var(--muted); font-size: 13px; padding: 18px 0; }
.set-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 10px; padding: 10px 16px; border-top: 1px solid var(--line); background: var(--panel); font-size: 13px; }
.set-bar[hidden] { display: none; }
.set-bar .n { font-weight: 600; } .set-bar .e { color: var(--bad); font-size: 12.5px; } .set-bar .t { color: var(--muted); font-size: 12px; }
.set-bar .sp { flex: 1; }
.gf-set .gf-toast { z-index: 3; }
/* #134: one line a row (label, control, a tag, an (i)); the help, keys, default and notes under the (i); untouched rows under More */
.set-row.s1 { grid-template-columns: minmax(140px, 220px) minmax(0, 1fr) 24px; gap: 4px 14px; padding: 8px 0; align-items: center; }
.set-row.s1 .rt { min-width: 0; }
.set-row.s1 .lab small { display: block; flex-basis: 100%; font-weight: 400; color: var(--muted); font-size: 12px; }
.set-row.s1 .rc { justify-content: flex-start; }
.set-row.s1.wide, .set-row.s1.stack { grid-template-columns: minmax(0, 1fr) 24px; }
.set-row.s1.wide .rc, .set-row.s1.stack .rc { grid-column: 1 / -1; margin-top: 2px; }
.set-row.s1 .set-ro { text-align: left; max-width: none; color: var(--muted); }
.gf-set .set-i { width: 22px; height: 22px; padding: 0; border-radius: 50%; border: 1px solid var(--line); color: var(--muted); background: none;
  font: italic 600 12px/20px Georgia, serif; text-align: center; justify-self: end; }
.gf-set .set-i[aria-expanded="true"] { border-color: var(--s-acc); color: var(--s-acc); }
.set-iexp { grid-column: 1 / -1; font-size: 12.5px; color: var(--muted); background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 7px 10px;
  display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.set-iexp[hidden] { display: none; }
.set-iexp .help { color: var(--ink); max-width: 70ch; }
.set-tag { font-size: 11px; color: var(--warn); border: 1px solid color-mix(in srgb, var(--warn) 45%, var(--line)); border-radius: 999px; padding: 0 7px; white-space: nowrap; }
.set-more { border-top: 1px solid var(--line); padding: 8px 0 2px; }
.set-more > summary { cursor: pointer; font-size: 13px; color: var(--ink); list-style: none; }
.set-more > summary::-webkit-details-marker { display: none; }
.set-more > summary::before { content: "▸ "; color: var(--muted); } .set-more[open] > summary::before { content: "▾ "; }
.set-more > summary small { color: var(--muted); }
.set-more[open] > summary { margin-bottom: 4px; }
.gf-set [data-row="offhours"] .oh-note { display: none; }  /* said in its (i) */
.set-row .per-theme, .set-row .per-persona { max-width: 640px; }
.set-row .lim-ed { margin-top: 8px; }
@media (max-width: 560px) {
  dialog.gf-set { width: 100vw; height: 100dvh; max-width: 100vw; max-height: 100dvh; margin: 0; border: 0; border-radius: 0; }
  .set-hd { padding: 10px 12px; }
  .set-find { order: 3; flex-basis: 100%; max-width: none; margin-left: 0; }
  .set-body { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr); }
  .set-nav { flex-direction: row; overflow-x: auto; border-right: 0; border-bottom: 1px solid var(--line); padding: 8px 12px; gap: 6px; scrollbar-width: none; }
  .gf-set .set-nav button { flex: none; border: 1px solid var(--line); border-radius: 999px; padding: 4px 11px; font-size: 12.5px; }
  .gf-set .set-nav button[aria-current="true"] { border-color: var(--s-acc); }
  .gf-set .set-nav button small, .set-nav .sep { display: none; }
  .set-content { padding: 0 12px 24px; }
  .set-row, .set-row.wide { grid-template-columns: minmax(0, 1fr); }
  .set-row.s1, .set-row.s1.wide, .set-row.s1.stack { grid-template-columns: minmax(0, 1fr) 24px; }
  .set-row.s1 .rc { grid-column: 1 / -1; }
  .set-row .rc { justify-content: flex-start; }
  .set-ro { text-align: left; max-width: none; }
  .set-aud > div { grid-template-columns: minmax(0, 1fr); gap: 0; }
}`;
  const reduce = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const cap = (x) => x ? x[0].toUpperCase() + x.slice(1) : x;
  const MODEL = /^[A-Za-z0-9][A-Za-z0-9._[\]-]{0,63}$/;
  const WIN = /^([01]?\d|2[0-3]):[0-5]\d\s*[-–]\s*([01]?\d|2[0-3]):[0-5]\d$/;  // #198: a window, HH:MM-HH:MM
  let dlg = null, st = null;  // st: { S, V, opts, base: Map key → value }

  function shell() {
    if (!document.getElementById('gf-set-css')) document.head.append(h('style', { id: 'gf-set-css' }, STYLE));
    if (dlg) return dlg;
    dlg = h('dialog', { class: 'gf-set', id: 'settings-page', 'aria-label': 'Settings' });
    const find = h('input', { type: 'search', class: 'set-find', placeholder: 'Find a setting: a word or a key', 'aria-label': 'Find a setting' });
    find.addEventListener('input', () => filter());
    dlg.append(h('div', { class: 'set-hd' }, h('b', {}, 'Settings'), find, h('span', { class: 'sp' }),
      h('button', { type: 'button', class: 'set-close', onclick: () => close() }, 'Close')),
      h('div', { class: 'set-body' }, h('nav', { class: 'set-nav', 'aria-label': 'Groups' }), h('div', { class: 'set-content' })),
      h('div', { class: 'set-bar', hidden: true, role: 'region', 'aria-label': 'Unsaved changes' }),
      h('div', { class: 'toast gf-toast', role: 'status' }));
    dlg.querySelector('.set-content').addEventListener('scroll', spy, { passive: true });
    dlg.addEventListener('cancel', (e) => { if (!confirmLeave()) e.preventDefault(); });
    dlg.addEventListener('close', () => {
      if (/^#(settings|personalise)/.test(location.hash)) history.replaceState(null, '', location.pathname + location.search);
    });
    document.body.append(dlg);
    return dlg;
  }
  function confirmLeave() {
    const n = dirtyKeys().length;
    return !n || window.confirm(`Leave Settings without saving ${n} change${n === 1 ? '' : 's'}?`);
  }
  function close() { if (confirmLeave()) dlg.close(); }
  const say = (msg, bad) => GF.toast(msg, bad);

  async function open(S, opts = {}) {
    shell();
    st = { S, V: null, opts, base: new Map() };
    const content = dlg.querySelector('.set-content');
    content.replaceChildren(h('div', { class: 'set-none' }, 'Reading the settings…'));
    dlg.querySelector('.set-find').value = '';
    if (!dlg.open) dlg.showModal();
    try { st.V = await readView(); } catch (e) { content.replaceChildren(h('div', { class: 'set-none' }, 'Could not read the settings: ' + e.message)); return; }
    render();
    if (opts.at) jump(opts.at, false);
    hash(opts.at);
  }
  async function readView() {
    const j = await (await fetch('/api/settings', { cache: 'no-store' })).json();
    if (j.error) throw new Error(j.error);
    return j;
  }
  // after any save: the page's state and the settings again, drawn where you were
  async function refresh(msg, saved) {
    try {
      const [S, V] = await Promise.all([fetch('/api/state', { cache: 'no-store' }).then(r => r.json()), readView()]);
      if (!S.error) st.S = S;
      st.V = V;
    } catch (e) { say('Could not read the settings again', true); return; }
    const c = dlg.querySelector('.set-content'), top = c.scrollTop;
    // an editor's save redraws everything: edits waiting in the save bar come along (not the ones just saved: the server's
    // form of them stands, e.g. #198's "23:00 - 7:00" saved as 23:00-07:00)
    const keep = dirtyKeys().filter(k => !(saved && saved.has(k))).map(k => [k, valueOf(keyEl(k))]);
    st.moreOpen = new Set([...dlg.querySelectorAll('.set-more')].filter(m => m.dataset.user === '1').map(m => m.dataset.g));  // #134: More stays as you left it
    render();
    for (const [k, v] of keep) { const x = keyEl(k); if (x) setVal(x, v); }
    if (keep.length) recalc();
    c.scrollTop = top;
    if (msg) say(msg);
    if (st.opts.after) st.opts.after();
  }
  function hash(at) { history.replaceState(null, '', location.pathname + location.search + (at ? '#settings-' + at : '#settings')); }

  // ── the rows ──
  function field(f) {
    const label = f.label || f.key;
    if (f.kind === 'number') {
      const x = h('input', { type: 'number', class: 'set-inp', value: f.value, min: f.min, max: f.max, step: f.step, inputmode: 'decimal',
        'data-key': f.key, 'aria-label': cap(label) });
      x.addEventListener('input', recalc);
      return h('label', { class: 'set-nf' }, f.pre ? h('span', { class: 'pre' }, f.pre) : null, x, f.unit ? h('span', { class: 'unit' }, f.unit) : null);
    }
    if (f.kind === 'window') {  // #198: HH:MM-HH:MM, or empty for none
      const x = h('input', { type: 'text', class: 'set-inp set-win', value: f.value, placeholder: f.hint || '23:00-07:00', spellcheck: 'false',
        autocomplete: 'off', 'data-key': f.key, 'data-win': '1', 'aria-label': cap(label) });
      x.addEventListener('input', recalc);
      return h('label', { class: 'set-nf' }, f.pre ? h('span', { class: 'pre' }, f.pre) : null, x, h('span', { class: 'unit' }, 'empty: none'));
    }
    if (f.kind === 'toggle' && f.now) return nowToggle(f, label);
    if (f.kind === 'toggle') {
      const x = h('input', { type: 'checkbox', role: 'switch', checked: f.value === 'on' || null, 'data-key': f.key, 'aria-label': cap(label) });
      const l = h('span', {}, f.value === 'on' ? 'On' : 'Off');
      x.addEventListener('change', () => { l.textContent = x.checked ? 'On' : 'Off'; recalc(); });
      return h('label', { class: 'set-sw' }, x, l);
    }
    const opts = (f.choices || []).slice();
    if (f.kind === 'model' && f.value && !opts.some(c => c[0] === f.value)) opts.push([f.value, f.value]);
    const seg = h('span', { class: 'set-seg', role: 'radiogroup', 'aria-label': cap(label), 'data-key': f.key },
      opts.map(([v, l]) => h('button', { type: 'button', role: 'radio', 'data-v': v, 'aria-checked': String(v === f.value),
        onclick: (e) => { seg.querySelectorAll('button').forEach(b => b.setAttribute('aria-checked', String(b === e.currentTarget))); recalc(); } }, l)));
    return f.pre ? h('span', { class: 'set-nf' }, h('span', { class: 'pre' }, f.pre), seg) : seg;
  }
  // #136: a switch that saves at once (not through the save bar); with f.ask, turning it on asks first, in place
  function nowToggle(f, label) {
    const x = h('input', { type: 'checkbox', role: 'switch', checked: f.value === 'on' || null, 'data-now-key': f.key, 'aria-label': cap(label) });
    const l = h('span', {}, f.value === 'on' ? 'On' : 'Off');
    const save = async (v) => {
      x.disabled = true;
      let j; try { j = await post('/api/settings', { change: { [f.key]: v } }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      x.disabled = false;
      if (!j.ok) { x.checked = v !== 'on'; l.textContent = x.checked ? 'On' : 'Off'; say(j.error || 'Not saved', true); return; }
      refresh((j.changes || []).length ? `Saved: ${j.changes.join('; ')}` : 'Nothing changed');
    };
    x.addEventListener('change', () => {
      const row = x.closest('.set-row'), was = row && row.querySelector('.set-ask');
      if (was) was.remove();
      if (x.checked && f.ask && row) {
        x.checked = false;  // not yet: it asks first
        const ask = h('div', { class: 'set-ask', role: 'alertdialog', 'aria-label': cap(label) + ': are you sure?' }, h('span', {}, f.ask),
          h('span', { class: 'btns' },
            h('button', { type: 'button', class: 'primary', onclick: () => { ask.remove(); x.checked = true; l.textContent = 'On'; save('on'); } }, 'Turn it on'),
            h('button', { type: 'button', onclick: () => { ask.remove(); x.focus(); } }, 'Keep it off')));
        row.append(ask);
        ask.querySelector('button').focus();
        return;
      }
      l.textContent = x.checked ? 'On' : 'Off';
      save(x.checked ? 'on' : 'off');
    });
    return h('label', { class: 'set-sw' }, x, l);
  }
  function valueOf(el) {
    if (el.getAttribute('role') === 'radiogroup') { const b = el.querySelector('[aria-checked="true"]'); return b ? b.dataset.v : ''; }
    if (el.type === 'checkbox') return el.checked ? 'on' : 'off';
    return String(el.value).trim();
  }
  function setVal(el, v) {
    if (el.getAttribute('role') === 'radiogroup') el.querySelectorAll('[data-v]').forEach(b => b.setAttribute('aria-checked', String(b.dataset.v === v)));
    else if (el.type === 'checkbox') { el.checked = v === 'on'; if (el.nextSibling) el.nextSibling.textContent = el.checked ? 'On' : 'Off'; }
    else el.value = v;
  }
  const keyEl = (k) => dlg.querySelector(`.set-content [data-key="${CSS.escape(k)}"]`);
  const same = (el, v, base) => el.type === 'number' ? v !== '' && Number(v) === Number(base) : v === base;
  const S = () => st.S;
  const accts = () => (S().accounts || []).filter(a => a.limits);
  const acctVar = (name) => `var(--a-${String(name).replace(/[^\w-]/g, '')}, var(--muted))`;
  const memoryMount = () => typeof GF.memoryEditor === 'function';

  const EDITORS = {
    theme() { const p = st.parts || (st.parts = GF.personaliseParts(S(), () => refresh('Saved'), null)); return [p.theme, p.own]; },
    persona() { const p = st.parts || (st.parts = GF.personaliseParts(S(), () => refresh('Saved'), null)); return p.persona; },
    lock() { const p = st.parts || (st.parts = GF.personaliseParts(S(), () => refresh('Saved'), null)); return p.lock; },  // #52
    // #59: a preset moves the theme, the voice and the words together, so the theme file is read again and the page
    // redrawn (refresh calls the page's after(), which applies the new language level)
    who() {
      return GF.whoParts(S(), async (b) => {
        let j; try { j = await post('/api/personalise', b); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
        if (!j.ok) { say(j.error || 'Not saved', true); return j; }
        const css = document.querySelector('link[href^="/theme.css"]'); if (css) css.href = '/theme.css?' + Date.now();
        refresh(j.out || 'Saved');
        return j;
      }, null);
    },
    accounts() {
      GF.applyAccountColours(S().accounts);
      return accts().map(a => {
        const u = a.usage || {};
        const card = h('div', { class: 'set-acc', 'data-acct': a.name, style: `--acct:${acctVar(a.name)}` },
          h('div', { class: 'set-acc-hd' }, h('b', {}, a.name), a.limits.first ? h('span', { class: 'set-pill' }, 'your own · Varys runs here') : null,
            h('span', { class: 'use' }, u.ok ? `now: 5-hour ${Math.round(u.five_hour || 0)}% · week ${Math.round(u.seven_day || 0)}%` : 'usage unknown right now'),
            GF.credLine(a, () => refresh())));  // #163: sign-in or token, whose, when it ends
        const draw = () => card.replaceChildren(card.firstChild, GF.limitsEditor(a, { sessions: false, after: () => refresh('Saved'), cancel: draw, cancelLabel: 'Discard' }));
        draw();
        return card;
      });
    },
    addaccount() {
      return h('div', { class: 'set-link' }, h('button', { type: 'button', class: 'primary', onclick: () => GF.openAddAccount(() => refresh()) }, '+ Add account'),
        h('span', { class: 'sum' }, `${accts().length} now: ${accts().map(a => a.name).join(', ')}`));
    },
    memline() {
      const m = S().machine || {};
      const box = h('div', { class: 'set-mem', 'data-mem': '1' }, h('div', { class: 'lbl' }, h('span', {}, h('b', {}, `${m.mem_avail_gb} of ${m.mem_total_gb} GB free`),
        m.swap_total_gb ? ` · swap ${m.swap_used_pct}% of ${m.swap_total_gb} GB` : ''), h('span', { class: 'lines' })),
        h('div', { class: 'track' }, h('div', { class: 'fill', style: `width:${Math.max(0, Math.min(100, 100 * (1 - m.mem_avail_gb / (m.mem_total_gb || 1))))}%` }),
          h('div', { class: 'tick h', title: 'hold new sessions' }), h('div', { class: 'tick p', title: 'pause a session, lowest priority first' })));
      return box;
    },
    sessions() {
      const inp = (a, k) => { const x = h('input', { type: 'number', class: 'set-inp', min: 0, max: 8, step: 1, value: a.limits[k], 'data-ses': k, 'data-acct': a.name,
        'aria-label': `${a.name}: sessions while you're ${k === 'present' ? 'here' : 'away'}` }); x.addEventListener('input', check); return x; };
      const tot = { present: h('span', { class: 'tot' }), away: h('span', { class: 'tot' }) };
      const err = h('div', { class: 'set-ses-err', role: 'alert' });
      const save = h('button', { type: 'button', class: 'primary', disabled: true }, 'Save');
      const grid = h('div', { class: 'set-ses' }, h('span', { class: 'hd' }, 'Account'), h('span', { class: 'hd' }, "You're here"), h('span', { class: 'hd' }, "You're away"),
        accts().flatMap(a => [h('span', { class: 'an', style: `--acct:${acctVar(a.name)}` }, h('i'), a.name), inp(a, 'present'), inp(a, 'away')]),
        h('span', { class: 'hd' }, 'All accounts'), tot.present, tot.away);
      function rowsOf() {
        return accts().map(a => {
          const g = (k) => grid.querySelector(`[data-ses="${k}"][data-acct="${a.name}"]`);
          return { a, p: g('present'), w: g('away') };
        });
      }
      function check() {
        const e = [];
        let changed = false;
        for (const { a, p, w } of rowsOf()) {
          for (const x of [p, w]) { const ok = x.value.trim() !== '' && Number.isInteger(+x.value) && +x.value >= 0 && +x.value <= 8; x.classList.toggle('bad', !ok); if (!ok) e.push(`${a.name}: sessions are a whole number from 0 to 8.`); }
          if (!p.classList.contains('bad') && !w.classList.contains('bad') && +w.value < +p.value) { w.classList.add('bad'); e.push(`${a.name}: sessions while you're away can't be fewer than while you're here (${p.value}).`); }
          if (+p.value !== a.limits.present || +w.value !== a.limits.away) changed = true;
        }
        for (const k of ['present', 'away']) tot[k].textContent = String(rowsOf().reduce((n, r) => n + (+(k === 'present' ? r.p : r.w).value || 0), 0));
        err.textContent = [...new Set(e)].join(' ');
        save.disabled = !changed || e.length > 0;
        return e;
      }
      save.addEventListener('click', async () => {
        if (check().length) return;
        save.disabled = true;
        const out = [];
        for (const { a, p, w } of rowsOf()) {
          if (+p.value === a.limits.present && +w.value === a.limits.away) continue;
          let j; try { j = await post('/api/limits', { name: a.name, present: +p.value, away: +w.value }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
          if (!j.ok) { err.textContent = j.error || 'Not saved'; save.disabled = false; return; }
          out.push(...(j.changes || []));
        }
        refresh(out.length ? 'Saved: ' + out.join('; ') : 'Nothing changed');
      });
      check();
      return [grid, err, h('div', { class: 'set-ses-ft' }, save, h('span', {}, 'Per account, through the limits editor: the next tick uses it (within 3 min).'))];
    },
    offhours() { return GF.offHoursControl(S().off_hours, () => refresh('Saved')); },
    // #57's editor takes the machine state and { after, cancel }; Cancel here draws it again from the saved values
    memory() {
      const box = h('div', { class: 'set-memed' });
      const draw = () => box.replaceChildren(GF.memoryEditor(S().machine || {}, { after: () => refresh('Saved'), cancel: draw }));
      draw();
      return box;
    },
    schedules() {
      const t = S().timed || [], sch = t.filter(r => r.source === 'schedule'), paused = sch.filter(r => r.status !== 'on').length, wakes = t.filter(r => r.source === 'wake').length;
      return h('div', { class: 'set-link' }, h('span', { class: 'sum' }, `${sch.length} schedule${sch.length === 1 ? '' : 's'}${paused ? `, ${paused} paused` : ''} · ${wakes} wake-up${wakes === 1 ? '' : 's'}`
        + (t.some(r => r.source === 'service') ? ' · the Slack watcher' : '')),
        h('button', { type: 'button', onclick: () => GF.openSchedules(S(), () => refresh()) }, 'Open Schedules'));
    },
    // #197: the phone link (on by default; the owner's own login on the private network is the key, no code) and the phones
    // that opened it (notifications, fingerprint, a test, forget)
    devices(r) {
      const box = h('div', { class: 'set-dev', 'data-devices': '1' });
      const when = (ts) => ts ? new Date(ts * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '–';
      const atDesk = ['localhost', '127.0.0.1'].includes(location.hostname);
      // the first drawing from the settings themselves (no shift under a jump); after an action, from /api/devices
      const first = r.link ? { link: r.link, devices: r.devices || [], here: atDesk ? 'local' : 'remote', me: null } : null;
      async function draw(msg, v) {
        if (!v) {
          try { v = await (await fetch('/api/devices', { cache: 'no-store' })).json(); } catch (e) { box.replaceChildren(h('div', { class: 'err' }, 'Could not reach the PC')); return; }
        }
        const L = v.link || {}, desk = v.here === 'local';
        const open = L.state === 'up' && L.url ? h('div', { class: 'set-dev-code', role: 'status' },
          h('b', { 'data-url': L.url }, L.url), h('span', {}, L.open || '')) : null;
        const rows = (v.devices || []).map(d => h('div', { class: 'set-dev-row', 'data-device': d.id },
          h('div', {}, h('b', {}, d.name), v.me === d.id ? h('span', { class: 'set-pill', style: 'margin-left:6px' }, 'this phone') : null,
            h('div', { class: 'p' }, [`first opened ${when(d.created_at)}`, `seen ${when(d.last_seen)}`, d.push ? 'notifications on' : 'notifications off',
              d.key ? 'fingerprint set up' : 'no fingerprint'].join(' · '))),
          h('div', { class: 'b' }, d.push ? h('button', { type: 'button', onclick: async () => { const j = await post('/api/devices', { action: 'test', id: d.id }); say(j.out || j.error, !j.ok); } }, 'Send a test') : null,
            desk || v.me === d.id ? h('button', { type: 'button', class: 'danger', onclick: async () => {
              if (!confirm(`Forget ${d.name}? Its notifications and fingerprint go. Still on your private network, it comes back as a new phone next time.`)) return;
              const j = await post('/api/devices', { action: 'unpair', id: d.id });
              say(j.out || j.error, !j.ok); draw();
            } }, 'Forget') : null)));
        box.replaceChildren(...[
          h('div', { class: 'set-dev-link' }, h('b', {}, L.line || ''), L.next && L.state !== 'up' ? h('div', { class: 'p' }, 'Next: ', L.next) : null,
            h('div', { class: 'p' }, L.kind === 'off' ? 'Off by your choice. It changes this computer’s network forward, so it is a command: '
              : 'On by default. It changes this computer’s network forward, so turning it off is a command: ',
              h('code', {}, L.kind === 'off' ? 'q remote on' : 'q remote off'), '.')), open,
          rows.length ? h('div', { class: 'set-dev-list' }, rows) : h('div', { class: 'sum' }, 'No phone has opened it yet.'),
          msg ? h('div', { class: 'sum' }, msg) : null].filter(Boolean));
      }
      draw(null, first);
      return box;
    },
    // #307: what a call uses now (who hears, whose voice; or the phone and why), the Groq key found (never the key), this
    // week's spend, and a test of the Piper voice played here
    callvoice() {
      const box = h('div', { class: 'set-dev', 'data-callvoice': '1' });
      const E = { groq: 'Groq', piper: 'Piper (this PC)', phone: 'the phone' };
      async function test() {
        let r; try { r = await fetch('/api/call/say', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Varys-Token': GF.TOKEN },
          body: JSON.stringify({ text: 'Varys here. Claude Code finished task 307, and the tests are green.', lang: 'en', test: true }) }); }
        catch (e) { say('Could not reach the PC', true); return; }
        if (!r.ok) { const j = await r.json().catch(() => ({})); say(j.error || 'No voice', true); return; }
        const rate = +r.headers.get('X-Audio-Rate') || 22050, buf = new Int16Array(await r.arrayBuffer());
        const ac = new (window.AudioContext || window.webkitAudioContext)(), ab = ac.createBuffer(1, buf.length || 1, rate), ch = ab.getChannelData(0);
        for (let i = 0; i < buf.length; i++) ch[i] = buf[i] / 32768;
        const src = ac.createBufferSource(); src.buffer = ab; src.connect(ac.destination); src.onended = () => ac.close(); src.start();
        say(`Piper: ${(buf.length / rate).toFixed(1)} s`);
      }
      async function draw() {
        let v; try { v = await (await fetch('/api/call/status', { cache: 'no-store' })).json(); } catch (e) { box.replaceChildren(h('div', { class: 'err' }, 'Could not reach the PC')); return; }
        const line = (word, picked, now, why) => h('div', { class: 'set-dev-row', 'data-engine': word },
          h('div', {}, h('b', {}, word), h('div', { class: 'p' }, now === picked ? E[now] : `${E[picked]} → ${E[now]}: ${why || ''}`)));
        const k = v.keys || {}, w = v.week || {};
        const keyWord = { ok: `${k.file}: only you can read it`, missing: `${k.file}: not there yet`, open: `${k.file}: others can read it, so it isn't used (chmod 600 it)` }[k.state] || '';
        box.replaceChildren(
          line('Hears', v.picked.ears, v.ears, v.why.ears),
          line('Voice', v.picked.voice.en, v.voice.en, v.why.en),
          h('div', { class: 'sum' }, keyWord, ' · ', `GROQ_API_KEY ${k.groq ? 'found' : 'missing'}`),
          h('div', { class: 'sum', 'data-spend': '1' }, `This week: $${(+v.spend || 0).toFixed(2)} of $${v.cap}${v.capped ? ' (used up: the phone hears until Monday)' : ''} · ${w.turns || 0} heard`),
          v.piper ? h('div', { class: 'set-link' }, h('button', { type: 'button', onclick: test }, 'Test the Piper voice'))
            : h('div', { class: 'sum' }, 'Piper isn’t on this computer: ', h('code', {}, 'q call setup'), ' puts it there (about 270 MB, free).'));
      }
      draw();
      return box;
    },
    // #389: every monitor, the back-office ones greyed and marked; read-only (Varys changes one: q mon change <id> --visible)
    monitors() {
      const ms = S().monitor_list || [];
      if (!ms.length) return h('div', { class: 'set-ro' }, 'No monitors yet. Ask Varys to set one up.');
      const bo = ms.filter(m => m.back_office).length;
      return [h('div', { class: 'set-wsl', 'data-monitors': String(ms.length) }, ms.map(m => h('div', { 'data-mon': m.id, class: m.back_office ? 'bo' : '', style: '--ws: var(--muted)' }, h('i'),
        h('div', {}, h('b', {}, m.group ? `${m.group} · ${m.name}` : m.name), m.back_office ? h('span', { class: 'set-pill', style: 'margin-left:6px' }, 'back office') : null,
          m.status !== 'on' ? h('span', { class: 'set-pill', style: 'margin-left:6px' }, m.status) : null,
          h('div', { class: 'p' }, [m.back_office ? 'Varys only: not on Home' : 'on Home', m.kind === 'inbox' ? `${m.new || 0} new` : m.state, m.when, m.source].join(' · ')))))),
        h('div', { class: 'set-link' }, h('span', { class: 'sum' }, `${ms.length} monitor${ms.length === 1 ? '' : 's'}${bo ? `, ${bo} back office` : ''}`))];
    },
    workspaces() {
      const ws = S().workspaces || [];
      return [h('div', { class: 'set-wsl' }, ws.map(w => h('div', { 'data-ws': w.id, style: `--ws:${w.colour}` }, h('i'),
        h('div', {}, h('b', {}, w.name), w.is_default ? h('span', { class: 'set-pill', style: 'margin-left:6px' }, 'default') : null,
          h('div', { class: 'p' }, [w.folder, w.changes === 'worktree' ? 'a worktree per task' : w.changes === 'branch' ? 'a branch per task' : 'in place',
            `tracker ${w.tracker}`, `${w.open || 0} open`].join(' · ')))))),
      h('div', { class: 'set-link' }, h('button', { type: 'button', onclick: () => GF.openWorkspaces(S(), () => refresh()) }, 'Open Workspaces'))];
    },
  };
  function rowEl(r, g) {
    const fields = r.fields || [];
    const mounted = r.editor || (r.mount === 'memory' && memoryMount() ? 'memory' : null);
    const wide = !!mounted && !['addaccount', 'schedules'].includes(mounted);
    // fields with long words, or many of them, go under the text instead of squeezing it
    const stack = !mounted && !r.ro && (fields.length > 2 || fields.reduce((n, f) => n + (f.pre || '').length + (f.unit || '').length, 0) > 36);
    const q = [r.label, r.help, ...(r.keys || []), g.name, r.value || '', r.note || '', ...fields.map(f => f.pre || '')].join(' ').toLowerCase();
    const keys = h('div', { class: 'keys' }, (r.keys || []).map(k => h('code', {}, k)), r.store ? h('span', { class: 'def' }, r.store) : null,
      fields.length && fields.some(f => f.default !== '' && f.default != null) ? h('span', { class: 'def' }, 'default ' + fields.map(f => (f.pre && fields.length > 1 && f.pre.length <= 6 ? f.pre + ' ' : '')
        + (f.default === '' ? ((f.choices || []).find(c => c[0] === '') || [0, 'none'])[1] : f.default)).join(' · ')) : null,
      r.ro ? h('span', { class: 'set-pill lock', title: 'Shown, not changed here' }, 'read-only') : null);
    // #134: the label (and at most one short line), the control with its tag, an (i) for the rest
    const last = r.last ? `Last changed ${when(r.last.at)} by ${who(r.last.actor)}.` : 'Not changed here yet.';
    const exp = h('div', { class: 'set-iexp', id: 'set-i-' + r.id, hidden: true }, h('div', { class: 'help' }, r.help), keys,
      r.note ? h('div', { class: 'note' }, r.note) : null, r.ro && r.how ? h('div', { class: 'how' }, r.how) : null, h('div', { class: 'last' }, last));
    const ib = h('button', { type: 'button', class: 'set-i', 'aria-expanded': 'false', 'aria-controls': 'set-i-' + r.id, 'aria-label': 'About ' + r.label, title: 'About this setting',
      onclick: () => { exp.hidden = !exp.hidden; ib.setAttribute('aria-expanded', String(!exp.hidden)); } }, 'i');
    const el = h('div', { class: 's1 set-row' + (wide ? ' wide' : stack ? ' stack' : ''), 'data-row': r.id, 'data-g': g.id, 'data-q': q + ' ' + (r.short || '') + ' ' + (r.tag || '') },
      h('div', { class: 'rt' }, h('div', { class: 'lab' }, r.label, r.short ? h('small', {}, r.short) : null)));
    let ctl = null;
    if (mounted && EDITORS[mounted]) {
      try { ctl = EDITORS[mounted](r); } catch (e) { ctl = h('div', { class: 'err' }, `This editor didn't draw: ${e.message}`); }
    } else if (r.ro) ctl = h('div', { class: 'set-ro' }, r.value);
    else ctl = fields.map(field);
    const rc = h('div', { class: 'rc' }, ctl, r.tag ? h('span', { class: 'set-tag' }, r.tag) : null,
      r.id === 'view' && typeof GF.viewNow === 'function' && GF.viewNow() ? h('span', { class: 'set-now' }, 'This window: ' + GF.viewNow()) : null);  // #136
    if (wide || stack) el.append(ib, rc, exp, h('div', { class: 'err', role: 'alert' }));
    else el.append(rc, ib, exp, h('div', { class: 'err', role: 'alert' }));
    if (r.warn) {  // #136: said in full, always in view (not under the (i))
      const i = r.warn.indexOf('. ');
      el.append(h('div', { class: 'set-warn', role: 'note' }, i > 0 ? [h('b', {}, r.warn.slice(0, i + 1)), r.warn.slice(i + 1)] : r.warn));
    }
    return el;
  }
  const when = (ts) => { const d = new Date(ts * 1000), t = new Date(); const hm = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
    return d.toDateString() === t.toDateString() ? hm : d.toLocaleDateString([], { day: 'numeric', month: 'short' }) + ' ' + hm; };
  const who = (a) => a === 'operator' ? 'you' : a === 'godfather' ? 'Varys (you asked)' : a;

  function render() {
    const V = st.V, content = dlg.querySelector('.set-content'), nav = dlg.querySelector('.set-nav');
    st.parts = null;
    st.base = new Map();
    let memDone = false;
    // #57's editor covers all three memory rows: it mounts in the first, which shows (and Find matches) all six keys
    const memKeys = V.groups.flatMap(g => g.rows).filter(r => r.mount === 'memory').flatMap(r => r.keys || []);
    const secs = [];
    for (const g of V.groups) {
      const rows = g.rows.filter(r => {
        if (r.mount === 'memory' && memoryMount()) { if (memDone) return false; memDone = true; }
        return true;
      }).map(r => r.mount === 'memory' && memoryMount() ? { ...r, keys: memKeys } : r);
      // #134: rows at their default that nobody changed in 30 days (and the read-only ones) fold under More; Find opens it
      const shownRows = rows.filter(r => !r.fold), folded = rows.filter(r => r.fold);
      // its own state (dataset.user) is what the operator opened; Find opens and closes it without touching that
      const more = folded.length ? h('details', { class: 'set-more', 'data-g': g.id, 'data-user': st.moreOpen && st.moreOpen.has(g.id) ? '1' : '',
        open: st.moreOpen && st.moreOpen.has(g.id) ? true : null },
        h('summary', { onclick: (e) => { const d = e.currentTarget.parentElement; d.dataset.user = d.open ? '' : '1'; } }, h('b', {}, shownRows.length ? 'More' : 'Show them'), h('small', {}, ` · ${folded.length} ${shownRows.length ? 'at their default' + (g.id === 'file' ? '' : ' and untouched in 30 days') : ''}: ${folded.map(r => r.label).join(', ')}`)),
        folded.map(r => rowEl(r, g))) : null;
      secs.push(h('section', { class: 'set-grp', id: 'set-g-' + g.id, 'data-g': g.id, 'aria-labelledby': 'set-h-' + g.id },
        h('h3', { id: 'set-h-' + g.id }, g.name), g.id === 'file' ? h('p', { class: 'gsum' }, `${g.sum.replace(/the settings file\.$/, '')}${V.config_file}.`) : null,
        shownRows.map(r => rowEl(r, g)), more));
    }
    const au = V.audit || [];
    secs.push(h('section', { class: 'set-grp', id: 'set-g-changes', 'data-g': 'changes', 'aria-labelledby': 'set-h-changes' },
      h('h3', { id: 'set-h-changes' }, 'Recent changes'),
      h('p', { class: 'gsum' }, 'Every saved change, newest first.'),
      au.length ? h('div', { class: 'set-aud' }, au.map(e => h('div', {}, h('span', { class: 'w' }, when(e.at)), h('span', {}, `${who(e.actor)}: ${e.text}`))))
        : h('div', { class: 'set-none' }, 'Nothing changed yet.')));
    secs.push(h('div', { class: 'set-none nomatch', hidden: true }, 'No setting matches. Try a key, such as LOAD_LAUNCH, or a word, such as memory.'));
    content.replaceChildren(...secs);
    nav.replaceChildren(...V.groups.map(g => navBtn(g.id, g.name, (g.rows || []).length)), h('div', { class: 'sep' }), navBtn('changes', 'Recent changes', au.length));
    for (const el of content.querySelectorAll('[data-key]')) st.base.set(el.dataset.key, valueOf(el));
    filter();
    recalc();
    spy();
  }
  function navBtn(id, name, n) {
    return h('button', { type: 'button', 'data-g': id, onclick: () => { jump(id, true); hash(id); } }, h('span', {}, name), h('small', {}, String(n)));
  }
  function jump(id, smooth) {
    const sec = dlg.querySelector('#set-g-' + id), c = dlg.querySelector('.set-content');
    const row = !sec && dlg.querySelector(`.set-row[data-row="${CSS.escape(id)}"]`);  // #136: a row of its own (the text view's strip opens its row)
    if (!sec && !row) return;
    const top = sec ? sec.offsetTop - 4 : c.scrollTop + row.getBoundingClientRect().top - c.getBoundingClientRect().top - 12;
    c.scrollTo({ top, behavior: smooth && !reduce() ? 'smooth' : 'auto' });
    mark(sec ? id : row.dataset.g);
  }
  function mark(id) {
    const nav = dlg.querySelector('.set-nav');
    nav.querySelectorAll('button').forEach(b => b.setAttribute('aria-current', String(b.dataset.g === id)));
    const b = nav.querySelector(`button[data-g="${id}"]`);  // a phone's row of chips: keep the current one in view
    if (b && getComputedStyle(nav).flexDirection === 'row') nav.scrollLeft = Math.max(0, b.offsetLeft - nav.clientWidth / 2 + b.offsetWidth / 2);
  }
  function spy() {
    const c = dlg.querySelector('.set-content');
    let cur = null;
    for (const s of c.querySelectorAll('.set-grp:not([hidden])')) { if (s.offsetTop - 40 <= c.scrollTop) cur = s.dataset.g; else break; }
    if (c.scrollTop + c.clientHeight >= c.scrollHeight - 4) { const all = c.querySelectorAll('.set-grp:not([hidden])'); if (all.length) cur = all[all.length - 1].dataset.g; }
    if (!cur) { const f = c.querySelector('.set-grp:not([hidden])'); cur = f && f.dataset.g; }
    if (cur) mark(cur);
  }
  // Find: every word in the row's label, line, keys or group
  function filter() {
    const words = dlg.querySelector('.set-find').value.toLowerCase().split(/\s+/).filter(Boolean);
    let any = false;
    for (const m of dlg.querySelectorAll('.set-more')) {  // Find opens More where a folded row matches; clearing it puts it back
      const hit = words.length && [...m.querySelectorAll('.set-row')].some(r => words.every(w => r.dataset.q.includes(w)));
      m.open = words.length ? !!hit : m.dataset.user === '1';
      m.hidden = words.length > 0 && !hit;
    }
    for (const sec of dlg.querySelectorAll('.set-grp')) {
      let n = 0;
      for (const r of sec.querySelectorAll('.set-row')) { const on = words.every(w => r.dataset.q.includes(w)); r.hidden = !on; if (on) n++; }
      const isAudit = sec.dataset.g === 'changes';
      sec.hidden = words.length > 0 && (isAudit || n === 0);
      if (!sec.hidden) any = true;
      const b = dlg.querySelector(`.set-nav button[data-g="${sec.dataset.g}"]`);
      if (b) { b.classList.toggle('none', sec.hidden); if (!isAudit) b.querySelector('small').textContent = String(n); }
    }
    dlg.querySelector('.nomatch').hidden = any;
    spy();
  }

  // ── the plain rows: what changed, the checks (the same rules opq checks on save), the save bar ──
  function dirtyKeys() {
    if (!dlg || !st) return [];
    return [...dlg.querySelectorAll('.set-content [data-key]')].filter(el => !same(el, valueOf(el), st.base.get(el.dataset.key))).map(el => el.dataset.key);
  }
  function rules() {
    const errs = [];
    const el = (k) => dlg.querySelector(`.set-content [data-key="${CSS.escape(k)}"]`);
    for (const x of dlg.querySelectorAll('.set-content input[type=number][data-key]')) {
      const v = x.value.trim(), n = Number(v), lo = Number(x.min), hi = Number(x.max), whole = Number(x.step) === Math.round(Number(x.step));
      if (v === '' || Number.isNaN(n) || n < lo || n > hi || (whole && !Number.isInteger(n))) errs.push([x.dataset.key, `${x.getAttribute('aria-label')}: ${whole ? 'a whole number' : 'a number'} from ${lo} to ${hi}.`]);
    }
    for (const x of dlg.querySelectorAll('.set-content [role=radiogroup][data-key]')) {
      const v = valueOf(x);
      if (x.querySelector('[data-v]') && !MODEL.test(v) && v !== '' && /MODEL$/.test(x.dataset.key)) errs.push([x.dataset.key, `${x.getAttribute('aria-label')}: a model name.`]);
    }
    for (const x of dlg.querySelectorAll('.set-content input[data-win][data-key]')) {
      const v = x.value.trim();
      if (v && !WIN.test(v)) errs.push([x.dataset.key, `${x.getAttribute('aria-label')}: a window such as ${x.placeholder}, or empty for none.`]);
    }
    const bad = new Set(errs.map(e => e[0])), dirty = new Set(dirtyKeys());
    for (const p of st.V.pairs || []) {
      const a = el(p.a), b = el(p.b);
      if (!a || !b || bad.has(p.a) || bad.has(p.b) || !(dirty.has(p.a) || dirty.has(p.b))) continue;
      const av = Number(a.value), bv = Number(b.value);
      if (!(p.rule === 'lt' ? av < bv : av <= bv)) errs.push([dirty.has(p.a) ? p.a : p.b, p.why.replace('{a}', av).replace('{b}', bv) + '.']);
    }
    return errs;
  }
  function recalc() {
    if (!st || !st.V) return;
    const content = dlg.querySelector('.set-content');
    content.querySelectorAll('.set-row.dirty').forEach(r => r.classList.remove('dirty'));
    const dirty = dirtyKeys();
    for (const k of dirty) { const r = content.querySelector(`[data-key="${CSS.escape(k)}"]`).closest('.set-row'); if (r) r.classList.add('dirty'); }
    content.querySelectorAll('.set-row > .err').forEach(e => { e.textContent = ''; });
    content.querySelectorAll('.set-inp.bad[data-key]').forEach(e => e.classList.remove('bad'));
    const errs = rules();
    for (const [k, msg] of errs) {
      const x = content.querySelector(`[data-key="${CSS.escape(k)}"]`); if (!x) continue;
      x.classList.add('bad');
      const er = x.closest('.set-row').querySelector(':scope > .err');
      if (!er.textContent.includes(msg)) er.textContent += (er.textContent ? ' ' : '') + msg;
    }
    memLines();
    const bar = dlg.querySelector('.set-bar');
    bar.hidden = dirty.length === 0;
    bar.replaceChildren(h('span', { class: 'n' }, `${dirty.length} change${dirty.length === 1 ? '' : 's'}`),
      errs.length ? h('span', { class: 'e' }, 'Fix the line in red to save') : h('span', { class: 't' }, 'Checked; the next tick uses it (within 3 min)'),
      h('span', { class: 'sp' }),
      h('button', { type: 'button', class: 'set-discard', onclick: () => { render(); say('Discarded'); } }, 'Discard'),
      h('button', { type: 'button', class: 'primary set-save', disabled: errs.length ? true : null, onclick: save }, 'Save'));
  }
  function memLines() {
    const box = dlg.querySelector('[data-mem]');
    if (!box) return;
    const m = S().machine || {}, total = m.mem_total_gb || 1;
    const v = (k) => { const x = dlg.querySelector(`[data-key="${k}"]`); return x ? Number(x.value) : null; };
    let hold = v('MEM_LAUNCH_GB'), pause = v('MEM_CRITICAL_GB'), unit = ' GB';
    if (hold == null && v('MEM_LAUNCH_PCT') != null) { hold = total * v('MEM_LAUNCH_PCT') / 100; pause = total * v('MEM_CRITICAL_PCT') / 100; unit = ' GB'; }
    if (hold == null || Number.isNaN(hold)) { box.querySelector('.lines').textContent = ''; return; }
    const at = (gb) => `calc(${Math.max(0, Math.min(100, 100 * (1 - gb / total)))}% - 1px)`;
    box.querySelector('.tick.h').style.left = at(hold);
    box.querySelector('.tick.p').style.left = at(pause);
    box.querySelector('.lines').textContent = `hold under ${+hold.toFixed(1)}${unit} · pause under ${+pause.toFixed(1)}${unit}`;
  }
  async function save() {
    const errs = rules();
    if (errs.length) { recalc(); return; }
    const change = {};
    for (const k of dirtyKeys()) change[k] = valueOf(dlg.querySelector(`.set-content [data-key="${CSS.escape(k)}"]`));
    const btn = dlg.querySelector('.set-save'); if (btn) btn.disabled = true;
    let j; try { j = await post('/api/settings', { change }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
    if (!j.ok) {
      for (const [k, msg] of Object.entries(j.errors || {})) {
        const x = dlg.querySelector(`.set-content [data-key="${CSS.escape(k)}"]`);
        if (x) { x.classList.add('bad'); x.closest('.set-row').querySelector(':scope > .err').textContent = msg; }
      }
      say(j.error || 'Not saved', true);
      if (btn) btn.disabled = false;
      return;
    }
    refresh((j.changes || []).length ? `Saved: ${j.changes.join('; ')}` : 'Nothing changed', new Set(Object.keys(change)));
  }

  GF.settingsView = { open, refresh: () => refresh(), dirty: () => dirtyKeys() };
})();
