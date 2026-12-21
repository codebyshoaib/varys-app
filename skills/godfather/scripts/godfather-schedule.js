// godfather-schedule.js — Schedule (#137), both views: the rules in force now, then every waiting task in the order the
// dispatcher will start it. Served at /schedule.js and loaded the first time it opens (GF.openSchedule in
// godfather-common.js). Everything on it comes from /api/schedule, which runs opq.pickup(): the same function the tick
// launches from, so the green rows are exactly what starts at the next look. Nothing here sorts tasks.
// A move (↑ ↓, drag, or the arrow keys on a row's handle) puts that task and every task above it in your order
// (q order …): the row moves at once, then the server's answer redraws it; Undo puts the order back. × takes a task out
// of your order; Clear ends it. A follower ("after #M") sits under its task and moves with it.
(function () {
  const GF = window.GF;
  const { h, post, toast } = GF;
  const STYLE = `
dialog.sc-page { --s-acc: var(--accent, var(--ink)); --s-chip: var(--chip, color-mix(in srgb, var(--ink) 7%, var(--panel)));
  border: 1px solid var(--line); border-radius: 14px; background: var(--bg); color: var(--ink); padding: 0;
  width: min(1180px, calc(100vw - 24px)); height: min(900px, calc(100dvh - 32px)); max-width: none; max-height: none; overflow: hidden; }
dialog.sc-page[open] { display: grid; grid-template-rows: auto minmax(0, 1fr); }
dialog.sc-page::backdrop { background: rgba(0, 0, 0, .4); }
.sc-page :where(button) { font: inherit; font-size: 12.5px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--ink);
  padding: 4px 10px; cursor: pointer; }
.sc-page :where(button:hover:not(:disabled)) { border-color: var(--ink); }
.sc-page :where(button:focus-visible, [tabindex]:focus-visible) { outline: 2px solid var(--s-acc); outline-offset: 1px; }
.sc-page button:disabled { opacity: .3; cursor: default; }
.sc-hd { display: flex; align-items: baseline; gap: 6px 14px; padding: 14px 20px; border-bottom: 1px solid var(--line); background: var(--panel); flex-wrap: wrap; }
.sc-hd b { font-size: 17px; }
.sc-hd .when { color: var(--muted); font-size: 13px; flex: 1; min-width: 0; }
.sc-link { border: 0 !important; background: none !important; padding: 0 2px !important; text-decoration: underline; text-underline-offset: 2px; font-size: 13px !important; }
.sc-body { overflow: auto; min-height: 0; }
.sc-rules { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; padding: 16px 20px; border-bottom: 1px solid var(--line); }
/* #310: on a phone's width the four rules stack (two a row on a small tablet): squeezed four abreast, their words overlapped */
@media (max-width: 820px) { .sc-rules { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 520px) { .sc-rules { grid-template-columns: minmax(0, 1fr); padding: 12px; } }
.sc-card { border: 1px solid var(--line); border-radius: 12px; background: var(--panel); padding: 12px 14px; min-width: 0; font-size: 13px; line-height: 1.45; }
.sc-card h3 { margin: 0 0 8px; font-size: 11px; letter-spacing: .1em; text-transform: uppercase; color: var(--muted); font-weight: 600; display: flex; align-items: center; gap: 7px; }
.sc-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); flex: none; display: inline-block; }
.sc-dot.ok { background: var(--ok); } .sc-dot.warn { background: var(--warn); } .sc-dot.bad { background: var(--bad); }
.sc-big { font-size: 15px; font-weight: 600; margin-bottom: 4px; }
.sc-mut { color: var(--muted); }
.sc-card .oh-wk { margin: 8px 0 6px; } .sc-card .oh-wk-note { display: none; }
.sc-acct { display: grid; grid-template-columns: 5.5em minmax(0, 1fr); gap: 2px 8px; align-items: center; margin-bottom: 8px; }
.sc-acct .nm { display: flex; align-items: center; gap: 6px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sc-acct .nm i { width: 8px; height: 8px; border-radius: 2px; flex: none; }
.sc-bars { display: flex; flex-direction: column; gap: 4px; }
.sc-bar { display: grid; grid-template-columns: 2.4em minmax(0, 1fr) 2.7em; gap: 6px; align-items: center; font-size: 11.5px; color: var(--muted); }
.sc-bar .tr { position: relative; height: 7px; border-radius: 4px; background: var(--s-chip); }
.sc-bar .tr > u { position: absolute; inset: 0 auto 0 0; border-radius: 4px; background: var(--ink); }
.sc-bar .tr > s { position: absolute; top: -2px; bottom: -2px; width: 1.5px; background: var(--muted); }
.sc-bar.over .tr > u { background: var(--bad); } .sc-bar.over b { color: var(--bad); }
.sc-bar b { font-weight: 500; color: var(--ink); text-align: right; font-variant-numeric: tabular-nums; }
.sc-acct .room { grid-column: 2; font-size: 12px; color: var(--muted); }
.sc-acct .room b { color: var(--ink); } .sc-acct .room.no { color: var(--bad); }
.sc-ml { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 4px 8px; align-items: center; }
.sc-ml .r { color: var(--muted); font-size: 12px; text-align: right; }
.sc-order { display: flex; flex-wrap: wrap; gap: 4px 3px; align-items: center; margin-bottom: 8px; }
.sc-order span.st { font-size: 12px; border-radius: 6px; padding: 2px 7px; background: var(--s-chip); white-space: nowrap; }
.sc-order span.st.on { background: var(--ink); color: var(--bg); }
.sc-order span.st small { opacity: .6; margin-right: 3px; }
.sc-order .gt { color: var(--muted); font-size: 11px; }
.sc-line { padding: 16px 20px 8px; }
.sc-lh { display: flex; align-items: baseline; gap: 6px 12px; flex-wrap: wrap; }
.sc-lh b { font-size: 15px; } .sc-lh .n { color: var(--muted); font-size: 13px; flex: 1; }
.sc-lh .sc-tools { color: var(--muted); font-size: 12.5px; display: flex; gap: 8px; align-items: baseline; }
.sc-hold { margin: 10px 0 0; padding: 8px 12px; border-radius: 10px; border: 1px solid color-mix(in srgb, var(--warn) 50%, var(--line));
  background: color-mix(in srgb, var(--warn) 9%, var(--panel)); font-size: 13px; }
.sc-blk { margin: 16px 0 4px; font: 600 11px/1 var(--mono, ui-monospace, monospace); letter-spacing: .12em; text-transform: uppercase; color: var(--muted);
  display: flex; align-items: center; gap: 10px; }
.sc-blk::after { content: ""; flex: 1; border-top: 1px solid var(--line); }
.sc-ol { list-style: none; margin: 0; padding: 0; }
.sc-r { display: grid; grid-template-columns: 22px 28px 40px minmax(0, 1fr) minmax(90px, auto) minmax(150px, auto) 52px 64px; gap: 8px; align-items: center;
  padding: 7px 8px; border-top: 1px solid var(--line); font-size: 13.5px; border-radius: 0; }
.sc-r:first-child { border-top: 0; }
.sc-r.next { background: color-mix(in srgb, var(--ok) 10%, var(--panel)); border-radius: 8px; }
.sc-r.over { box-shadow: inset 0 2px 0 var(--s-acc); }
.sc-r.dragging { opacity: .45; }
.sc-r.flash { animation: sc-flash 1s ease-out; }
@keyframes sc-flash { from { background: color-mix(in srgb, var(--s-acc) 22%, var(--panel)); } }
.sc-r .sc-hdl { color: var(--muted); cursor: grab; text-align: center; user-select: none; letter-spacing: -2px; border-radius: 4px; }
.sc-r .sc-hdl.off { visibility: hidden; }
.sc-r .ps { text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }
.sc-r .tt { min-width: 0; text-align: left; border: 0 !important; background: none !important; padding: 0 !important; font-size: 13.5px !important;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--ink); }
.sc-r .tt:hover { text-decoration: underline; }
.sc-r .tt .id { font-family: var(--mono, ui-monospace, monospace); font-size: 12px; color: var(--muted); margin-right: 6px; }
.sc-r .tt .br { color: var(--muted); margin-right: 6px; }
.sc-r .cs { display: flex; flex-wrap: wrap; gap: 4px; min-width: 0; }
.sc-c { font-size: 12px; border-radius: 6px; padding: 1px 7px; white-space: nowrap; background: var(--s-chip); color: var(--muted); border: 1px solid transparent; }
.sc-c.yours { background: var(--ink); color: var(--bg); font-weight: 600; }
.sc-c.go { color: var(--ok); border-color: color-mix(in srgb, var(--ok) 60%, transparent); background: transparent; font-weight: 600; }
.sc-c.wait { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 60%, transparent); background: transparent; }
.sc-c.dep { color: var(--ink); border-color: var(--line); background: transparent; }
.sc-c.acct { color: var(--on-acct, #fff); }
.sc-r .mv { display: flex; gap: 3px; justify-content: flex-end; }
.sc-r .mv button { width: 26px; height: 24px; padding: 0; font-size: 12px; }
.sc-r .xx { visibility: hidden; } .sc-r .xx.on { visibility: visible; }
.sc-next { margin: 6px 0 0; font-size: 12.5px; color: var(--ok); }
.sc-next.none { color: var(--muted); }
.sc-empty { color: var(--muted); font-size: 13px; padding: 10px 8px; }
.sc-folds { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; padding: 12px 20px 24px; }
.sc-fold { border: 1px solid var(--line); border-radius: 12px; background: var(--panel); padding: 10px 14px; min-width: 0; }
.sc-fold summary { cursor: pointer; font-weight: 600; font-size: 13.5px; padding: 2px 0 6px; }
.sc-fold summary span { color: var(--muted); font-weight: 400; margin-left: 6px; }
.sc-fr { display: grid; grid-template-columns: 40px minmax(0, 1fr) auto auto; gap: 8px; align-items: center; padding: 6px 0; border-top: 1px solid var(--line); font-size: 13px; }
.sc-fr .tt { font-size: 13px !important; }
.sc-toast { position: sticky; bottom: 14px; margin: 0 auto 10px; width: max-content; max-width: calc(100% - 40px); display: flex; gap: 12px; align-items: center;
  background: var(--ink); color: var(--bg); border-radius: 10px; padding: 8px 10px 8px 14px; font-size: 13px; box-shadow: 0 4px 18px rgba(0,0,0,.18); }
.sc-toast[hidden] { display: none; }
.sc-toast button { background: transparent !important; color: var(--bg) !important; border-color: color-mix(in srgb, var(--bg) 45%, transparent) !important; }
/* #310: a phone's width: a task in line keeps its title and arrows on the first line and its chips under the title (eight
   columns abreast needed 500 px before the title got any); a running or held one, its chip under its title */
@media (max-width: 640px) {
  .sc-r { grid-template-columns: 22px 28px 40px minmax(0, 1fr) auto; row-gap: 4px; }
  .sc-r > .mv { grid-column: 5; grid-row: 1; }
  .sc-r > .cs { grid-column: 4 / -1; } .sc-r > .cs:empty { display: none; }
  .sc-fr { grid-template-columns: 40px minmax(0, 1fr) auto; row-gap: 4px; }
  .sc-fr > :nth-child(3) { grid-column: 2 / -1; justify-self: start; } .sc-fr > :nth-child(4) { grid-column: 3; grid-row: 1; }
  .sc-fr .sc-c, .sc-r .sc-c { white-space: normal; overflow-wrap: anywhere; }
  .sc-folds { grid-template-columns: minmax(0, 1fr); padding: 12px; }
  .sc-r .tt { white-space: normal !important; overflow-wrap: anywhere; }
}
`;
  const DAY = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  let dlg = null, P = null, opts = {}, timer = null, undo = null, flash = null, busy = false, focusId = null, pend = null, first = true;
  const RULE_NAME = { free_pause: 'Memory', stall_pause: 'Stalls', free_hold: 'Memory', stall_hold: 'Stalls', cpu: 'CPU', disk: 'Disk', pool: 'Queue' };

  const ord = (n) => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' })[n % 10] || 'th');
  const hm = (ts) => new Date(ts * 1000).toTimeString().slice(0, 5);
  const resets = (iso) => { if (!iso) return ''; const d = new Date(iso); return isNaN(d) ? '' : `${DAY[(d.getDay() + 6) % 7]} ${d.toTimeString().slice(0, 5)}`; };
  const dur = (s) => { s = Math.max(0, s | 0); const H = Math.floor(s / 3600), M = Math.floor(s % 3600 / 60); return H ? `${H} h ${M} m` : `${M} m`; };
  const acctVar = (n) => `var(--a-${String(n).replace(/[^\w-]/g, '')}, var(--muted))`;
  const chip = (cls, text, title) => h('span', { class: 'sc-c ' + (cls || ''), title: title || null }, text);
  const WAIT_CLS = { go: 'go', dep: 'dep', approval: 'wait', window: 'wait', account: 'wait', slot: 'wait', tick: 'wait', machine: 'wait', paused: 'wait' };

  function styles() {
    if (!document.getElementById('gf-schedule-css')) document.head.append(h('style', { id: 'gf-schedule-css' }, STYLE));
  }

  // ── the rules ──────────────────────────────────────────────────────────────────────────────
  function whenCard(r) {
    const w = r.when;
    const dot = w.on ? 'ok' : 'warn';
    const big = w.always ? 'Off-hours all the time' : w.on ? 'Off-hours now' : 'On-hours now';
    const line = w.always ? 'Work starts by itself any time'
      : w.on ? h('span', {}, 'Work starts by itself until ', h('b', {}, w.until))
        : h('span', {}, 'Work starts by itself ', h('b', {}, w.opens), ' → ', h('b', {}, w.then));
    return h('section', { class: 'sc-card', id: 'sc-when' }, h('h3', {}, h('span', { class: 'sc-dot ' + dot }), 'When'),
      h('div', { class: 'sc-big' }, big), h('div', { class: 'sc-mut', style: 'margin:-2px 0 4px' }, w.label), h('div', {}, line),
      GF.ohWeekBar ? GF.ohWeekBar(w) : null,
      h('div', { class: 'sc-mut' }, 'Plans: any time · Work: off-hours, or your ', h('b', { style: 'color:var(--ink)' }, 'Now')),
      w.dates_label ? h('div', { class: 'sc-mut' }, 'Dates off ' + w.dates_label) : null);
  }
  function bar(label, pct, cap) {
    const p = Math.max(0, Math.min(100, pct || 0));
    return h('div', { class: 'sc-bar' + (cap && p >= cap.launch ? ' over' : ''), title: cap ? `${label}: no new work from ${cap.launch}%, the queue pauses at ${cap.hard}%` : label },
      h('span', {}, label), h('span', { class: 'tr' }, h('u', { style: `width:${p}%` }),
        cap ? h('s', { style: `left:${cap.launch}%` }) : null, cap ? h('s', { style: `left:${cap.hard}%` }) : null),
      h('b', {}, `${Math.round(p)}%`));
  }
  function acctCard(r) {
    const A = r.accounts;
    const dot = A.some(a => a.launch && a.free > 0) ? 'ok' : A.some(a => a.launch) ? 'warn' : 'bad';
    return h('section', { class: 'sc-card', id: 'sc-accounts' }, h('h3', {}, h('span', { class: 'sc-dot ' + dot }), 'Accounts',
      h('span', { style: 'margin-left:auto;letter-spacing:0;text-transform:none' }, '5 h · week')),
      A.map(a => {
        const u = a.usage || {};
        const c5 = a.caps.five_hour || {}, cw = a.caps.seven_day || {};
        const full = u.ok && u.seven_day >= cw.launch ? `week over ${cw.launch}%` + (u.seven_day_resets ? ` until ${resets(u.seven_day_resets)}` : '')
          : u.ok && u.five_hour >= c5.launch ? `5 h over ${c5.launch}%` + (u.five_hour_resets ? ` until ${resets(u.five_hour_resets)}` : '') : (a.why || a.short);
        const room = !a.launch
          ? h('div', { class: 'room no' }, h('b', { style: 'color:inherit' }, 'No new work'), ' · ' + full)
          : h('div', { class: 'room' }, h('b', {}, `${a.free} free`), ` of ${a.target} · ${a.queue} queue` + (a.busy_other ? ` + ${a.busy_other} yours busy` : ''));
        return h('div', { class: 'sc-acct', 'data-acct': a.name },
          h('span', { class: 'nm' }, h('i', { style: `background:${acctVar(a.name)}` }), a.name),
          u.ok ? h('div', { class: 'sc-bars' }, bar('5 h', u.five_hour, a.caps.five_hour), bar('week', u.seven_day, a.caps.seven_day))
            : h('div', { class: 'sc-mut', style: 'font-size:12px' }, u.login ? 'login needed' : 'usage unknown: at most 1 at a time'),
          room);
      }),
      h('div', { class: 'sc-mut', style: 'font-size:12px' }, 'Ticks: new work stops · queue pauses'));
  }
  function machineCard(r) {
    const M = r.machine;
    const lines = M.lines.filter(x => x.group === 'hold' || x.fired);
    return h('section', { class: 'sc-card', id: 'sc-machine' }, h('h3', {}, h('span', { class: 'sc-dot ' + (M.level === 'ok' ? 'ok' : M.level === 'tight' ? 'warn' : 'bad') }), 'Machine'),
      h('div', { class: 'sc-ml' }, lines.flatMap(x => [h('span', { class: 'sc-dot ' + (x.fired ? (x.group === 'pause' ? 'bad' : 'warn') : 'ok') }),
        h('span', { title: x.text }, h('b', { style: 'font-weight:500' }, (RULE_NAME[x.key] || x.key) + ' '), String(x.now || '').replace(/\s*\([^)]*\)/g, '').replace(/ · .*/, '')),
        h('span', { class: 'r', title: x.text }, (x.group === 'pause' ? 'pauses ' : 'holds ') + String(x.short || '').replace(/^(Free memory|CPU load|Disk|Stalls|One more would pass)\s*/, ''))])),
      h('div', { class: 'sc-mut', style: 'margin-top:8px' }, 'P0 and Now go past CPU and stalls'));
  }
  function orderCard(r, yours) {
    const steps = r.order.steps;
    return h('section', { class: 'sc-card', id: 'sc-order' }, h('h3', {}, 'Order'),
      h('div', { class: 'sc-order' }, steps.flatMap((s, i) => [i ? h('span', { class: 'gt' }, '›') : null,
        h('span', { class: 'st' + (s === 'Your order' && yours ? ' on' : '') }, h('small', {}, String(i + 1)), s)])),
      h('div', { class: 'sc-mut' }, `After #N waits for #N · ${r.order.per_tick} start${r.order.per_tick === 1 ? '' : 's'} a look at most · a look every ${Math.round(P.every / 60)} min`));
  }

  // ── the line ───────────────────────────────────────────────────────────────────────────────
  // blocks of top-level rows by their group (now, plans, work); a follower stays with its task, wherever that is
  function blocks(line) {
    const out = [];
    for (const r of line) {
      const g = r.depth ? null : (r.group === 'now' ? 'now' : r.group === 'plan' ? 'plan' : 'work');
      if (g && (!out.length || out[out.length - 1].g !== g)) out.push({ g, rows: [] });
      if (!out.length) out.push({ g: 'work', rows: [] });
      out[out.length - 1].rows.push(r);
    }
    return out;
  }
  const units = (b) => b.rows.filter(r => !r.depth && r.movable);
  function blkTitle(g, w) {
    if (g === 'now') return 'Now · as soon as there is room';
    if (g === 'plan') return 'Plans · any time';
    return 'Work · ' + (w.always || w.on ? 'off-hours now, as slots free' : `from ${w.opens}, as slots free`);
  }
  function row(r, b) {
    const us = units(b), u = us.indexOf(r), mov = u >= 0;
    const waits = (r.waits || []).map(w => chip(WAIT_CLS[w.k] || 'wait', (w.k === 'go' ? '▶ ' : '') + w.text, w.title));
    const li = h('li', { class: 'sc-r' + (r.next ? ' next' : '') + (r.id === flash ? ' flash' : ''), 'data-id': r.id, 'data-place': r.place },
      h('span', { class: 'sc-hdl' + (mov ? '' : ' off'), draggable: mov ? 'true' : null, tabindex: mov ? '0' : null, role: mov ? 'button' : null,
        'aria-label': mov ? `Move #${r.id}: arrow keys or drag` : null, title: mov ? 'Drag, or the arrow keys, to move' : null }, '⋮⋮'),
      h('span', { class: 'ps' }, String(r.place)), GF.prioBadge(r.prio),
      h('button', { type: 'button', class: 'tt', 'data-vim-item': '', title: r.title, onclick: () => openTask(r.id) },
        r.depth ? h('span', { class: 'br', 'aria-hidden': 'true' }, '└') : null, h('span', { class: 'id' }, '#' + r.id), r.title),
      h('span', { class: 'cs' }, r.yours ? chip('yours', 'yours ' + r.yours, 'Your place: it goes before the tasks by priority') : chip('', r.why)),
      h('span', { class: 'cs' }, waits),
      h('span', { class: 'cs' }, chip('', r.step)),
      h('span', { class: 'mv' }, mov ? [
        h('button', { type: 'button', class: 'up', 'aria-label': `Move #${r.id} earlier`, disabled: u === 0, onclick: () => move(b, u, u - 1) }, '↑'),
        h('button', { type: 'button', class: 'down', 'aria-label': `Move #${r.id} later`, disabled: u === us.length - 1, onclick: () => move(b, u, u + 1) }, '↓'),
        h('button', { type: 'button', class: 'xx' + (r.yours ? ' on' : ''), 'aria-label': `Take #${r.id} out of your order`, title: 'Out of your order: back to its priority',
          onclick: () => leave(r) }, '×')] : []));
    if (mov) {
      const hd = li.querySelector('.sc-hdl');
      hd.addEventListener('dragstart', (e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', `${b.g}:${u}`); li.classList.add('dragging'); });
      hd.addEventListener('dragend', () => li.classList.remove('dragging'));
      hd.addEventListener('keydown', (e) => {
        if (e.key === 'ArrowUp' && u > 0) { e.preventDefault(); move(b, u, u - 1); }
        if (e.key === 'ArrowDown' && u < us.length - 1) { e.preventDefault(); move(b, u, u + 1); }
      });
      li.addEventListener('dragover', (e) => { e.preventDefault(); li.classList.add('over'); });
      li.addEventListener('dragleave', () => li.classList.remove('over'));
      li.addEventListener('drop', (e) => {
        e.preventDefault(); li.classList.remove('over');
        const [g, from] = String(e.dataTransfer.getData('text/plain')).split(':');
        if (g === b.g && Number(from) !== u && !Number.isNaN(Number(from))) move(b, Number(from), u);
      });
    }
    return li;
  }

  // ── moving ─────────────────────────────────────────────────────────────────────────────────
  // the order as `q order` takes it: every pinned top-level row, plans then work, first to last
  const pinned = (line) => line.filter(r => !r.depth && r.movable && r.yours).sort((a, b) => a.yours - b.yours).map(r => r.id);
  async function send(text, msg, before) {
    busy = true;
    let j;
    try { j = await post('/api/act', { action: 'order', id: '', text }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
    busy = false;
    if (!j.ok) { toast(j.out || j.error || 'That did not work', true); undo = null; }
    else if (before) { undo = before; showToast(msg); }
    await load();
    if (opts.after) opts.after();
  }
  function move(b, from, to) {
    const us = units(b);
    const before = pinned(P.line);
    const [m] = us.splice(from, 1); us.splice(to, 0, m);
    const last = Math.max(to, ...us.map((r, i) => (r.yours ? i : -1)));
    const mine = us.slice(0, last + 1).map(r => r.id);
    // the other block keeps its pins; this one's are the moved row and everything above it
    const others = P.line.filter(r => !r.depth && r.movable && r.yours && !us.includes(r)).sort((x, y) => x.yours - y.yours).map(r => r.id);
    const ids = b.g === 'plan' ? [...mine, ...others] : [...others, ...mine];
    // at once: the rows in their new places, "yours n" on the pinned ones; the server's answer redraws them
    const local = JSON.parse(JSON.stringify(P));
    const byId = Object.fromEntries(local.line.map(r => [r.id, r]));
    const rank = Object.fromEntries(ids.map((id, i) => [id, i + 1]));
    for (const r of local.line) r.yours = r.depth ? r.yours : (rank[r.id] || null);
    const blk = blocks(local.line).find(x => x.g === b.g && x.rows.some(r => r.id === m.id));
    if (blk) {
      const order = us.map(r => r.id), seen = new Set(), outRows = [];
      const kids = (id) => local.line.filter(r => r.under === id);
      const emit = (r) => { if (seen.has(r.id)) return; seen.add(r.id); outRows.push(r); kids(r.id).forEach(emit); };
      for (const r of blk.rows) if (!r.depth && !order.includes(r.id)) emit(r);  // a resume (fixed) stays first
      order.forEach(id => emit(byId[id]));
      const start = local.line.indexOf(blk.rows[0]);
      local.line.splice(start, blk.rows.length, ...outRows);
      local.line.forEach((r, i) => { r.place = i + 1; });
    }
    flash = m.id; focusId = m.id; P = local; draw();
    setTimeout(() => { flash = null; }, 1000);
    const at = us.findIndex(r => r.id === m.id) + 1;
    send(ids.join(' '), `Moved #${m.id} to ${ord(at)} in ${b.g === 'plan' ? 'plans' : 'work'}`, before);
  }
  async function leave(r) {
    const before = pinned(P.line);
    busy = true;
    let j;
    try { j = await post('/api/act', { action: 'line', id: String(r.id), text: 'auto' }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
    busy = false;
    if (!j.ok) toast(j.out || j.error || 'That did not work', true);
    else { undo = before; showToast(`#${r.id} out of your order: by priority`); }
    await load();
    if (opts.after) opts.after();
  }
  function clearOrder() {
    const before = pinned(P.line);
    if (!before.length) return;
    send('none', 'Your order cleared: all by priority', before);
  }
  function showToast(msg) {
    const t = dlg.querySelector('.sc-toast');
    t.querySelector('span').textContent = msg;
    t.hidden = false;
    clearTimeout(showToast.t); showToast.t = setTimeout(() => { t.hidden = true; }, 8000);
  }
  async function doUndo() {
    const t = dlg.querySelector('.sc-toast'); t.hidden = true;
    if (!undo) return;
    const back = undo; undo = null;
    await send(back.length ? back.join(' ') : 'none', '', null);
    toast('Order put back');
  }
  function openTask(id) {
    if (opts.open) opts.open(id);
  }

  // ── drawing ────────────────────────────────────────────────────────────────────────────────
  function draw() {
    if (!dlg || !P) return;
    const r = P.rules, w = r.when;
    const top = dlg.querySelector('.sc-hd .when');
    const next = P.next_look ? Math.max(0, Math.round((P.next_look - P.now) / 60)) : null;
    top.textContent = `${DAY[(new Date(P.now * 1000).getDay() + 6) % 7]} ${hm(P.now)}` + (r.shutdown ? ' · shut down' : r.paused ? ' · paused'
      : next == null ? '' : next <= 0 ? ' · next look any moment' : ` · next look in ${next} min`);
    const body = dlg.querySelector('.sc-body'), keep = body.scrollTop;
    const yours = P.line.some(x => x.yours);
    const B = blocks(P.line);
    const go = P.line.filter(x => x.next);
    // why nothing starts: what holds the first task whose turn it is, else the window
    const turn = P.line.find(x => x.go), hold0 = turn && (turn.waits || []).find(x => x.k !== 'dep' && x.k !== 'go');
    const why0 = r.hold ? '' : hold0 ? hold0.text : P.line.some(x => !x.after.length && x.status !== 'plan_ready') && !w.on && !w.always ? `work waits for ${w.opens}` : '';
    const openFolds = new Set([...body.querySelectorAll('details[open]')].map(d => d.id));
    const fresh = first;
    first = false;
    body.replaceChildren(
      h('div', { class: 'sc-rules' }, whenCard(r), acctCard(r), machineCard(r), orderCard(r, yours)),
      h('div', { class: 'sc-line', id: 'sc-line' },
        h('div', { class: 'sc-lh' }, h('b', {}, 'Pick-up order'), h('span', { class: 'n' }, `${P.line.length} waiting`),
          h('span', { class: 'sc-tools' }, 'Drag or ↑ ↓ ·', h('button', { type: 'button', class: 'sc-link sc-clear', disabled: !yours, onclick: clearOrder }, 'Clear your order'))),
        r.hold ? h('div', { class: 'sc-hold' }, 'Nothing new starts: ' + r.hold) : null,
        P.line.length ? h('div', { class: 'sc-next' + (go.length ? '' : ' none') }, go.length
          ? 'Starts at the next look: ' + go.map(x => `#${x.id} on ${x.next}`).join(', ')
          : 'Nothing starts at the next look' + (why0 ? ': ' + why0 : '')) : null,
        P.line.length ? B.flatMap(b => [h('div', { class: 'sc-blk' }, blkTitle(b.g, w)), h('ol', { class: 'sc-ol', 'data-block': b.g }, b.rows.map(x => row(x, b)))])
          : h('div', { class: 'sc-empty' }, 'Nothing waiting. New tasks get a plan first, any time.')),
      h('div', { class: 'sc-folds' },
        h('details', { class: 'sc-fold', id: 'sc-running', open: fresh || openFolds.has('sc-running') },
          h('summary', {}, 'Running now', h('span', {}, String(P.running.length))),
          P.running.length ? P.running.map(x => h('div', { class: 'sc-fr', 'data-id': x.id }, GF.prioBadge(x.prio),
            h('button', { type: 'button', class: 'tt sc-link', title: x.title, style: 'text-decoration:none;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap', onclick: () => openTask(x.id) },
              h('span', { class: 'sc-mut', style: 'font-family:var(--mono, monospace);font-size:12px;margin-right:6px' }, '#' + x.id), x.title),
            x.account ? chip('acct', x.account) : h('span'),
            chip('', (x.step === 'plan' ? 'plan · ' : '') + (x.started_at ? dur(P.now - x.started_at) : '') + (x.resumed ? ' · resumed' : ''))))
            : h('div', { class: 'sc-empty' }, 'Nothing running.')),
        h('details', { class: 'sc-fold', id: 'sc-out', open: fresh || openFolds.has('sc-out') },
          h('summary', {}, 'Not in line', h('span', {}, String(P.not_in_line.length))),
          P.not_in_line.length ? P.not_in_line.map(x => h('div', { class: 'sc-fr', 'data-id': x.id }, GF.prioBadge(x.prio),
            h('button', { type: 'button', class: 'tt sc-link', title: x.title, style: 'text-decoration:none;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap', onclick: () => openTask(x.id) },
              h('span', { class: 'sc-mut', style: 'font-family:var(--mono, monospace);font-size:12px;margin-right:6px' }, '#' + x.id), x.title),
            chip(x.kind === 'you' ? 'wait' : '', x.text),
            x.action === 'open' ? h('button', { type: 'button', onclick: () => openTask(x.id) }, 'Open')
              : h('button', { type: 'button', class: 'sc-release', 'aria-label': `Release #${x.id}`, onclick: () => release(x) }, 'Release')))
            : h('div', { class: 'sc-empty' }, 'Everything waiting is in line.'))),
      h('div', { class: 'sc-toast', role: 'status', hidden: true }, h('span', {}), h('button', { type: 'button', onclick: doUndo }, 'Undo')));
    // the account chips take the account's hue
    for (const c of body.querySelectorAll('.sc-c.acct')) c.style.background = acctVar(c.textContent);
    if (!fresh) body.scrollTop = keep;
    if (undo && pend) { showToast(pend); }
    if (focusId != null) {
      const hd = body.querySelector(`.sc-r[data-id="${focusId}"] .sc-hdl`);
      if (hd) hd.focus({ preventScroll: true });
    }
  }
  async function release(x) {
    let j;
    try { j = await post('/api/act', { action: 'release', id: String(x.id), text: '' }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
    toast(j.out || j.error || (j.ok ? 'Released' : 'That did not work'), !j.ok);
    await load();
    if (opts.after) opts.after();
  }
  async function load() {
    let j;
    try { j = await (await fetch('/api/schedule', { cache: 'no-store' })).json(); } catch (e) { j = { error: 'Could not reach the PC' }; }
    if (j.error) { if (!P) dlg.querySelector('.sc-body').replaceChildren(h('div', { class: 'sc-empty', style: 'padding:24px' }, j.error)); return; }
    const t = dlg.querySelector('.sc-toast');
    pend = t && !t.hidden ? t.querySelector('span').textContent : null;
    P = j;
    draw();
    focusId = null;
  }

  function open(o) {
    opts = o || {};
    styles();
    if (!dlg) {
      dlg = h('dialog', { class: 'sc-page', id: 'gf-schedule', 'aria-label': 'Schedule' },
        h('header', { class: 'sc-hd' }, h('b', {}, 'Schedule'), h('span', { class: 'when' }, ''),
          h('button', { type: 'button', class: 'sc-link', onclick: () => GF.openSettings(null, { at: 'schedule', after: load }) }, 'Change the rules in Settings'),
          h('button', { type: 'button', class: 'sc-close', onclick: () => dlg.close() }, 'Close')),
        h('div', { class: 'sc-body' }), h('div', { class: 'toast gf-toast', role: 'status' }));
      dlg.addEventListener('close', () => {
        if (dlg.open) return;  // opened again before this (queued) close event ran: keep the new one
        clearInterval(timer); timer = null; P = null; undo = null;
        dlg.querySelector('.sc-body').replaceChildren();
        if (location.hash === '#schedule') history.replaceState(null, '', location.pathname + location.search);
      });
      document.body.append(dlg);
    }
    if (!dlg.open) {
      first = true;
      dlg.querySelector('.sc-body').replaceChildren(h('div', { class: 'sc-empty', style: 'padding:24px' }, 'Reading the schedule…'));
      dlg.showModal();
    }
    if (location.hash !== '#schedule') history.replaceState(null, '', location.pathname + location.search + '#schedule');
    clearInterval(timer);
    timer = setInterval(() => { if (!document.hidden && !busy && !dlg.querySelector('.dragging') && !GF.taskPaneOpen()) load(); }, 10000);
    return load();
  }

  GF.scheduleView = { open, isOpen: () => !!(dlg && dlg.open), reload: () => (dlg && dlg.open ? load() : null) };
})();
