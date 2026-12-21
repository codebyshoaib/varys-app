// godfather-stats.js — the dashboard's Stats view (#29): what the queue records, on ONE time axis.
// Served at /stats.js and loaded the first time Stats opens (GF.openStats in godfather-common.js), in both views.
//
//   top (sticky)  range (24h / 3 days / week) · the brush: the whole range in small, a window to zoom into · the axis
//   bands         each account's 5-hour and weekly % · the queue's sessions per account · CPU load per core · free memory
//   lanes         one row per task, coloured by state; waiting on you in orange; markers for approvals, nudges,
//                 gate blocks, parks, redos and failed launches; tap one for how it went (q perf), its report, its plan
//   totals        output tokens per task (sub-agents apart), per account, per day; task time running, waiting on you,
//                 queued, held by the machine; a table of every task
//
// Data: /api/stats (opq_perf.stats) and, for one task, /api/perf/<id> and /api/task/<id>: no numbers are worked out here
// that the queue doesn't already give. Plain SVG and DOM, no library. Motion is small and cheap: segments ease in once per
// range, a running task's lane breathes (an opacity layer the compositor draws, not a repaint), the now line glides; the
// rest of the page's animation pauses while Stats is open; prefers-reduced-motion turns all of it off.
//   play          (#42) the Play button beside
//                 the range plays the range back on a full-screen stage: godfather-play.js (/play.js, loaded on first
//                 press). It replaces the first replay, a board of seven lanes (GF-30).
(function () {
  const { h, mdLite } = GF;
  const NS = 'http://www.w3.org/2000/svg';
  function s(tag, attrs, ...kids) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'style') el.style.cssText = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

  const CSS = `
.gf-stats-dlg { --st-inbox: #dcd8cf; --st-ready: #b3ad9f; --st-plan: #4f7fd0; --st-planready: #f2905f; --st-run: #2e9466; --st-parked: #e0441c;
  --st-done: #cfcac0; --st-off: rgba(40, 44, 60, .055); --st-data: #3f6fc4; --st-sub: #9db7e6; --st-machine: #a0522d; --st-grid: rgba(30, 30, 30, .08);
  --st-surface: var(--panel, #fff); --st-ink: var(--ink, #1d1f24); --st-muted: var(--muted, #6b7079); --st-line: var(--line, #e4e2dc);
  --st-am: var(--a-main, #1689c4); --st-as: var(--a-second, #8e4fd8); }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .gf-stats-dlg {
  --st-inbox: #3a3c42; --st-ready: #5d5f66; --st-plan: #5f8ee0; --st-planready: #9c4a2a; --st-run: #33a874; --st-parked: #f0602c;
  --st-done: #4a4c52; --st-off: rgba(255, 255, 255, .045); --st-data: #7aa2ff; --st-sub: #3e5a94; --st-machine: #d98a5f; --st-grid: rgba(255, 255, 255, .07); } }
:root[data-theme="dark"] .gf-stats-dlg {
  --st-inbox: #3a3c42; --st-ready: #5d5f66; --st-plan: #5f8ee0; --st-planready: #9c4a2a; --st-run: #33a874; --st-parked: #f0602c;
  --st-done: #4a4c52; --st-off: rgba(255, 255, 255, .045); --st-data: #7aa2ff; --st-sub: #3e5a94; --st-machine: #d98a5f; --st-grid: rgba(255, 255, 255, .07); }
.gf-stats-dlg { position: fixed; inset: 0; width: 100vw; height: 100dvh; max-width: none; max-height: none; margin: 0; padding: 0; border: 0;
  background: var(--bg, #f6f5f2); color: var(--st-ink); overflow: hidden; }
.gf-stats-dlg::backdrop { background: transparent; }
html.gf-stats-open body > :not(.gf-stats-dlg), html.gf-stats-open body > :not(.gf-stats-dlg) * { animation-play-state: paused !important; }
.st-scroll { position: absolute; inset: 0; overflow-y: auto; overflow-x: hidden; overscroll-behavior: contain;
  scroll-padding-top: calc(var(--st-toph, 54px) + 84px); }  /* a lane scrolled to never lands under the sticky bar and axis */
.st-wrap { max-width: 1680px; margin: 0 auto; padding: 0 16px 40px; }
.st-top { position: sticky; top: 0; z-index: 4; background: var(--bg, #f6f5f2); padding-top: 12px; }
.st-svgbox.st-axis { position: sticky; top: var(--st-toph, 54px); z-index: 3; background: var(--st-surface); margin: -10px -12px 0; padding: 10px 12px 4px; border-radius: 12px 12px 0 0;
  box-shadow: 0 1px 0 var(--st-line); }
.st-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; padding-bottom: 10px; }
.st-bar h2 { margin: 0; font-size: 18px; letter-spacing: -.01em; }
.st-range { display: inline-flex; gap: 2px; padding: 2px; border: 1px solid var(--st-line); border-radius: 10px; background: var(--st-surface); }
.st-range button, .st-btn { font: inherit; font-size: 13px; border: 0; background: transparent; color: var(--st-muted); padding: 4px 11px; border-radius: 8px; cursor: pointer; min-height: 30px; }
.st-range button[aria-pressed="true"] { background: var(--st-ink); color: var(--st-surface); }
.st-btn { border: 1px solid var(--st-line); background: var(--st-surface); color: var(--st-ink); }
.st-btn[aria-pressed="true"] { background: var(--st-ink); color: var(--st-surface); border-color: var(--st-ink); }
.st-btn[aria-pressed="true"]:hover { color: var(--st-surface); }
.st-play-btn { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; color: #fff; border-color: transparent;
  background: color-mix(in oklab, var(--st-run) 82%, #000); }
.st-play-btn:hover { color: #fff; filter: brightness(1.08); }
.st-play-btn svg { width: 11px; height: 11px; fill: currentColor; }
.st-play-btn[disabled] { opacity: .6; cursor: progress; }
.st-btn:hover, .st-range button:hover { color: var(--st-ink); } .st-range button[aria-pressed="true"]:hover { color: var(--st-surface); }
.st-btn:focus-visible, .st-range button:focus-visible { outline: 2px solid var(--st-data); outline-offset: 2px; }
.st-brush:focus, .st-lanehit:focus { outline: none; } .st-brush:focus-visible > rect:first-child, .st-lanehit:focus-visible { stroke: var(--st-data); stroke-width: 2; }
.st-sub { color: var(--st-muted); font-size: 12.5px; }
.st-close { margin-left: auto; }
.st-tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 2px 0 12px; }
@media (max-width: 760px) { .st-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.st-tile { background: var(--st-surface); border: 1px solid var(--st-line); border-radius: 12px; padding: 10px 12px; min-width: 0; }
.st-tile .k { font-size: 12px; color: var(--st-muted); }
.st-tile .v { font-size: 22px; font-weight: 600; letter-spacing: -.01em; margin-top: 2px; }
.st-tile .d { font-size: 12px; color: var(--st-muted); margin-top: 2px; overflow-wrap: anywhere; }
.st-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; align-items: start; }
@media (min-width: 1180px) { .st-grid { grid-template-columns: minmax(0, 1fr) 380px; } .st-side { position: sticky; top: calc(var(--st-toph, 54px) + 4px); max-height: calc(100dvh - var(--st-toph, 54px) - 20px); overflow-y: auto; } }
.st-card { background: var(--st-surface); border: 1px solid var(--st-line); border-radius: 12px; padding: 10px 12px 12px; min-width: 0; }
.st-card h3 { margin: 4px 0 8px; font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--st-muted); font-weight: 600;
  display: flex; justify-content: space-between; gap: 8px; align-items: baseline; flex-wrap: wrap; }
.st-card h3 span { text-transform: none; letter-spacing: 0; font-weight: 400; }
.st-svgbox { position: relative; }
.st-svgbox svg { display: block; width: 100%; overflow: visible; font: 11.5px system-ui, -apple-system, "Segoe UI", sans-serif; }
.st-svgbox svg text { fill: var(--st-muted); }
.st-svgbox svg text.ink { fill: var(--st-ink); }
.st-main svg { touch-action: pan-y; cursor: default; }
.st-main.zoomed svg { cursor: grab; }
.st-brush { touch-action: none; cursor: crosshair; }
.st-ovl { position: absolute; inset: 0; pointer-events: none; overflow: hidden; }
.st-now { position: absolute; top: 0; bottom: 0; left: 0; width: 0; border-left: 1.5px solid var(--st-ink); opacity: .75; will-change: transform; transition: transform 1s linear; }
.st-now b { position: absolute; top: 0; left: -14px; font: 600 10px/14px system-ui, sans-serif; padding: 0 5px; border-radius: 7px; background: var(--st-ink); color: var(--st-surface); }
.st-cross { position: absolute; top: 0; bottom: 0; left: 0; border-left: 1px solid var(--st-muted); opacity: .6; display: none; }
.st-glow { position: absolute; border-radius: 4px; background: var(--st-run); opacity: 0; will-change: opacity; animation: st-breathe 3.6s ease-in-out infinite; }
@keyframes st-breathe { 0%, 100% { opacity: 0; } 50% { opacity: .38; } }
.st-intro .st-grow { transform-box: fill-box; transform-origin: 0 50%; animation: st-grow .8s cubic-bezier(.2, .8, .2, 1) both; }
.st-intro .st-band { transform-box: view-box; animation: st-grow .9s cubic-bezier(.2, .8, .2, 1) both; }
.st-intro .st-mk { animation: st-fade .5s ease-out both; animation-delay: .55s; }
@keyframes st-grow { from { transform: scaleX(0); } to { transform: scaleX(1); } }
@keyframes st-fade { from { opacity: 0; } to { opacity: 1; } }
.st-loading { opacity: .55; transition: opacity .2s; }
.st-lanehit { cursor: pointer; }
.st-lane.sel .st-lanebg { fill: color-mix(in srgb, var(--st-data) 10%, transparent); }
.st-tip { position: fixed; z-index: 10; pointer-events: none; max-width: min(340px, calc(100vw - 24px)); background: var(--st-surface); color: var(--st-ink);
  border: 1px solid var(--st-line); border-radius: 10px; box-shadow: 0 6px 20px rgba(0,0,0,.14); padding: 8px 10px; font-size: 12.5px; line-height: 1.4; display: none; }
.st-tip .t { color: var(--st-muted); font-size: 11.5px; margin-bottom: 3px; }
.st-tip .r { display: grid; grid-template-columns: 14px minmax(0, 1fr) auto; gap: 1px 6px; align-items: center; }
.st-tip .r i { display: block; width: 12px; height: 2px; border-radius: 2px; }
.st-tip .r b { font-weight: 600; text-align: right; font-variant-numeric: tabular-nums; }
.st-tip .w { color: var(--st-muted); overflow-wrap: anywhere; }
.st-legend { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 12px; color: var(--st-muted); margin-top: 10px; align-items: center; }
.st-legend span { display: inline-flex; align-items: center; gap: 6px; }
.st-legend i { display: inline-block; width: 12px; height: 10px; border-radius: 3px; }
.st-legend svg { width: 14px; height: 14px; overflow: visible; }
.st-note { font-size: 12px; color: var(--st-muted); margin: 6px 0 0; }
.st-detail .hd { display: flex; justify-content: space-between; gap: 8px; align-items: start; }
.st-detail .id { font: 500 12px var(--mono, ui-monospace, monospace); color: var(--st-muted); }
.st-detail .tt { font-weight: 600; font-size: 15px; margin-top: 2px; overflow-wrap: anywhere; }
.st-sbar { display: flex; height: 12px; border-radius: 999px; overflow: hidden; background: var(--st-line); margin: 10px 0 8px; gap: 2px; }
.st-sbar span { display: block; height: 100%; min-width: 2px; }
.st-leg2 { display: grid; grid-template-columns: 12px minmax(0, 1fr) auto auto; gap: 3px 8px; font-size: 12.5px; align-items: center; }
.st-leg2 i { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
.st-leg2 .r { text-align: right; color: var(--st-muted); font-variant-numeric: tabular-nums; }
.st-facts { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 4px 12px; font-size: 12.5px; margin: 10px 0 0; }
.st-facts dt { color: var(--st-muted); } .st-facts dd { margin: 0; overflow-wrap: anywhere; }
.st-facts ul { margin: 0; padding-left: 16px; }
.st-fold { margin-top: 10px; border-top: 1px solid var(--st-line); padding-top: 6px; }
.st-slipped { margin-top: 14px; }
.st-slipped details { border-top: 1px solid var(--st-line); padding: 7px 0; font-size: 13px; }
.st-slipped details:first-of-type { border-top: 0; }
.st-slipped summary { cursor: pointer; padding: 2px 0; } .st-slipped summary small { color: var(--st-muted); }
.st-slipped .misses { margin: 6px 0 2px 18px; }
.st-fold > summary { cursor: pointer; font-size: 13px; padding: 4px 0; }
.st-fold .md { font-size: 13px; max-height: 50vh; overflow: auto; }
.st-totals { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: 14px; margin-top: 14px; }
.st-hbar { display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; }
.st-hrow { display: grid; grid-template-columns: minmax(0, 11em) minmax(0, 1fr) auto; gap: 8px; align-items: center; font-size: 12.5px; }
.st-hrow .n { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.st-hrow .b { display: flex; height: 10px; gap: 2px; }
.st-hrow .b span { display: block; height: 100%; border-radius: 0 3px 3px 0; min-width: 2px; }
.st-hrow .b span:first-child:not(:last-child) { border-radius: 0; }
.st-hrow .v { color: var(--st-muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
.st-cols { display: flex; align-items: flex-end; gap: 10px; height: 140px; padding-top: 18px; }
.st-col { flex: 1 1 0; max-width: 64px; display: flex; flex-direction: column; align-items: stretch; gap: 2px; position: relative; height: 100%; justify-content: flex-end; }
.st-col span { display: block; min-height: 1px; }
.st-col span:first-child { border-radius: 4px 4px 0 0; }
.st-col .cap { position: absolute; left: -10px; right: -10px; text-align: center; font-size: 11.5px; color: var(--st-muted); }
.st-col .lab { position: absolute; bottom: -18px; left: -10px; right: -10px; text-align: center; font-size: 11.5px; color: var(--st-muted); white-space: nowrap; }
.st-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.st-table th, .st-table td { text-align: left; padding: 4px 6px; border-top: 1px solid var(--st-line); white-space: nowrap; }
.st-table th { color: var(--st-muted); font-weight: 500; border-top: 0; } .st-table td.r, .st-table th.r { text-align: right; font-variant-numeric: tabular-nums; }
.st-table td.t { white-space: normal; overflow-wrap: anywhere; min-width: 10em; }
.st-tablebox { overflow-x: auto; }
@media (prefers-reduced-motion: reduce) {
  .gf-stats-dlg *, .gf-stats-dlg *::before { animation: none !important; transition: none !important; }
  .st-glow { display: none; }
}`;

  // ── words and numbers ──
  const dur = (sec) => { sec = Math.max(0, Math.round(sec || 0)); if (sec < 60) return sec + 's'; let m = Math.floor(sec / 60); if (m < 60) return m + 'm';
    let hh = Math.floor(m / 60); m %= 60; if (hh < 48) return hh + 'h' + (m ? ' ' + String(m).padStart(2, '0') + 'm' : ''); const d = Math.floor(hh / 24); hh %= 24; return d + 'd' + (hh ? ' ' + hh + 'h' : ''); };
  const compact = (n) => { n = +n || 0; const a = Math.abs(n); if (a >= 1e9) return (n / 1e9).toFixed(a >= 1e10 ? 0 : 1) + 'B'; if (a >= 1e6) return (n / 1e6).toFixed(a >= 1e7 ? 0 : 1) + 'M';
    if (a >= 1e3) return (n / 1e3).toFixed(a >= 1e4 ? 0 : 1) + 'k'; return String(Math.round(n)); };
  const full = (n) => (+n || 0).toLocaleString();
  const hm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  const dayHm = (ts) => { const d = new Date(ts * 1000); return `${d.toLocaleDateString([], { weekday: 'short' })} ${d.getDate()} ${hm(ts)}`; };
  const STATE = {
    inbox: ['Waiting for a planner', 'var(--st-inbox)'], planning: ['Planning', 'var(--st-plan)'], plan_ready: ['Plan waiting for you', 'var(--st-planready)'],
    ready: ['Approved, waiting to start', 'var(--st-ready)'], running: ['Running', 'var(--st-run)'], parked: ['Parked: waiting on you', 'var(--st-parked)'],
    done: ['Done', 'var(--st-done)'], dropped: ['Dropped', 'var(--st-done)'] };
  const ON_YOU = new Set(['plan_ready', 'parked']);
  const LIVE = new Set(['running', 'planning']);
  const MARK = { approval: ['You approved or answered', 'var(--st-run)'], nudge: ['Nudged: it went quiet', 'var(--st-muted)'], gate: ['The gate stopped a step', 'var(--bad, #c0392b)'],
    park: ['Parked', 'var(--st-parked)'], redo: ['Sent back for a redo', 'var(--warn, #b7791f)'], 'launch-failed': ["Couldn't start", 'var(--bad, #c0392b)'] };
  const acctVar = (n) => n === 'main' ? 'var(--st-am)' : n === 'second' ? 'var(--st-as)' : `var(--a-${String(n).replace(/[^\w-]/g, '')}, var(--st-muted))`;
  const RANGES = [['24h', '24 hours'], ['3d', '3 days'], ['7d', 'Week']];

  // a marker's mark: a shape (never colour alone), with a 2px ring of the surface so it reads over a bar
  function glyph(kind, x, y) {
    const c = MARK[kind] ? MARK[kind][1] : 'var(--st-muted)';
    const g = s('g', { class: 'st-glyph', transform: `translate(${x.toFixed(1)},${y.toFixed(1)})` });
    g.append(s('circle', { r: 6.5, fill: 'var(--st-surface)' }));
    if (kind === 'approval') g.append(s('path', { d: 'M-3.6 0.2 L-1 2.8 L3.8 -2.6', fill: 'none', stroke: c, 'stroke-width': 2.2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
    else if (kind === 'nudge') g.append(s('circle', { r: 3.4, fill: 'none', stroke: c, 'stroke-width': 1.8 }));
    else if (kind === 'gate') g.append(s('rect', { x: -3.6, y: -3.6, width: 7.2, height: 7.2, rx: 1.2, fill: c }));
    else if (kind === 'park') g.append(s('path', { d: 'M-2 -3.6 V3.6 M2 -3.6 V3.6', stroke: c, 'stroke-width': 2.2, 'stroke-linecap': 'round' }));
    else if (kind === 'redo') g.append(s('path', { d: 'M3.4 -0.6 A3.6 3.6 0 1 1 1.6 -3.2 M1.2 -5.4 L1.8 -3 L4.2 -3.6', fill: 'none', stroke: c, 'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
    else g.append(s('path', { d: 'M-3.2 -3.2 L3.2 3.2 M3.2 -3.2 L-3.2 3.2', stroke: c, 'stroke-width': 2.2, 'stroke-linecap': 'round' }));
    return g;
  }
  const legendGlyph = (kind) => { const sv = s('svg', { viewBox: '-7 -7 14 14', 'aria-hidden': 'true' }); sv.append(glyph(kind, 0, 0)); return sv; };

  // ── the view ──
  function mount(host, opts = {}) {
    if (!document.getElementById('gf-stats-css')) document.head.append(h('style', { id: 'gf-stats-css' }, CSS));
    let range = '24h';
    try { const v = localStorage.getItem('gf-stats-range'); if (RANGES.some(r => r[0] === v)) range = v; } catch (e) { /* private window */ }
    let D = null, view = null, sel = null, timer = null, nowTimer = null, intro = true, lastW = 0, busy = false, again = false;
    const tip = h('div', { class: 'st-tip', role: 'tooltip' });
    const rangeBox = h('div', { class: 'st-range', role: 'group', 'aria-label': 'Time range' });
    const resetBtn = h('button', { class: 'st-btn', type: 'button', hidden: true, onclick: () => { view = null; draw(); } }, 'Show the whole range');
    const sub = h('span', { class: 'st-sub' });
    const closeBtn = h('button', { class: 'st-btn st-close', type: 'button', onclick: () => opts.close && opts.close() }, 'Close');
    const playBtn = h('button', { class: 'st-btn st-play-btn', type: 'button', title: 'Play the range: every task, born to done', 'aria-label': 'Play the range' });
    playBtn.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.6v10.8c0 .5.5.8.9.5l8.4-5.4a.6.6 0 0 0 0-1L4.9 2.1c-.4-.3-.9 0-.9.5z"/></svg>';
    playBtn.append('Play');
    const tiles = h('div', { class: 'st-tiles' });
    const topBox = h('div', { class: 'st-svgbox' });
    const mainBox = h('div', { class: 'st-svgbox st-main' });
    const legend = h('div', { class: 'st-legend' });
    const note = h('p', { class: 'st-note' });
    const side = h('div', { class: 'st-side' });
    const totals = h('div', { class: 'st-totals' });
    const slipped = h('section', { class: 'st-card st-slipped', id: 'st-slipped' });  // #132: Misses' history
    topBox.classList.add('st-axis');
    const chartCard = h('section', { class: 'st-card st-chart', 'aria-label': 'The time axis' }, topBox, mainBox, legend, note);
    const topBar = h('div', { class: 'st-top' }, h('div', { class: 'st-bar' }, h('h2', {}, 'Stats'), rangeBox, playBtn, resetBtn, sub, closeBtn));
    const root = h('div', { class: 'st-scroll' }, h('div', { class: 'st-wrap' },
      topBar,
      tiles,
      h('div', { class: 'st-grid' }, chartCard, side),
      totals, slipped), tip);
    host.replaceChildren(root);
    const barRo = new ResizeObserver(() => root.style.setProperty('--st-toph', Math.round(topBar.getBoundingClientRect().height) + 'px'));
    barRo.observe(topBar);

    function setRange(r) {
      range = r; view = null; intro = true;
      try { localStorage.setItem('gf-stats-range', r); } catch (e) { /* */ }
      load(true);
    }
    function drawRange() {
      rangeBox.replaceChildren(...RANGES.map(([k, label]) => h('button', { type: 'button', 'aria-pressed': String(k === range), onclick: () => setRange(k) }, label)));
    }

    async function load(force) {
      if (busy) { if (force) again = true; return; }  // a range switch during a refresh runs right after it
      busy = true;
      drawRange();
      if (D) mainBox.classList.add('st-loading');
      try {
        const r = await fetch('/api/stats?since=' + range, { cache: 'no-store' });
        const next = await r.json();
        if (next.error) throw new Error(next.error);
        D = prep(next);
        draw();
        if (play) play.data(D, range);
        if (wantPlay) { wantPlay = false; playBtn.disabled = false; playBtn.click(); }
        if (sel != null && !D.tasks.some(t => t.id === sel)) { sel = null; drawSide(); }
        loadSlipped(force);
      } catch (e) {
        sub.textContent = "Couldn't read the stats: " + e.message;
        if (wantPlay) { wantPlay = false; playBtn.disabled = false; }
      } finally {
        busy = false;
        mainBox.classList.remove('st-loading');
        if (again) { again = false; load(true); }
      }
    }

    function prep(d) {
      const pad = Math.max(600, (d.until - d.since) * 0.025);  // a little room past now, so the now line isn't on the edge
      d.end = d.until + pad;
      for (const t of d.tasks) {
        t.segs = [];
        for (const sp of t.spans) {
          const last = t.segs[t.segs.length - 1];
          if (last && last.state === sp.state && !!last.held === !!sp.held && Math.abs(last.end - sp.start) < 2) { last.end = sp.end; last.parts.push(sp); }
          else t.segs.push({ state: sp.state, held: !!sp.held, start: sp.start, end: sp.end, parts: [sp] });
        }
      }
      d.tasks.sort((a, b) => a.created - b.created || a.id - b.id);
      d.acctNames = d.accounts.map(a => a.name);
      const first = d.samples.length ? d.samples[0].at : null;
      d.firstSample = first;
      return d;
    }

    // ── layout: one x mapping for the brush, the axis, the bands and the lanes ──
    function geom() {
      const W = Math.max(280, Math.round(mainBox.clientWidth || host.clientWidth || 800));
      const phone = W < 640;
      const L = phone ? 0 : Math.min(230, Math.round(W * 0.21));
      const R = 12;
      const [d0, d1] = view || [D.since, D.end];
      const x = (t) => L + (t - d0) / (d1 - d0) * (W - L - R);
      const t = (px) => d0 + (px - L) / (W - L - R) * (d1 - d0);
      return { W, phone, L, R, d0, d1, x, t, plotW: W - L - R };
    }

    function ticks(d0, d1, phone) {
      const span = d1 - d0, H = 3600;
      const steps = [H, 2 * H, 3 * H, 6 * H, 12 * H, 24 * H, 48 * H];
      const want = phone ? 5 : 9;
      const step = steps.find(st => span / st <= want) || 48 * H;
      const out = [];
      const tz = new Date(d0 * 1000).getTimezoneOffset() * 60;  // seconds west of UTC: local = utc - tz
      const t0 = Math.ceil((d0 - tz) / step) * step + tz;      // on the local hour, day
      for (let tt = t0; tt <= d1; tt += step) out.push(tt);
      return { out, step };
    }

    // ── draw ──
    function draw() {
      if (!D) return;
      const G = geom();
      lastW = G.W;
      resetBtn.hidden = !view;
      mainBox.classList.toggle('zoomed', !!view);
      const span = D.until - D.since;
      sub.textContent = `${dayHm(D.since)} → now · off-hours ${D.off_label || D.off_window} shaded` + (view ? ` · showing ${dayHm(G.d0)} → ${dayHm(Math.min(G.d1, D.now))}` : '');
      drawTiles();
      drawTop(G);
      drawMain(G);
      drawLegend();
      drawSide();
      drawTotals();
      if (intro && !reduced()) {
        mainBox.classList.add('st-intro');
        clearTimeout(draw.t);
        draw.t = setTimeout(() => mainBox.classList.remove('st-intro'), 2400);
      }
      intro = false;
      moveNow();
    }

    function drawTiles() {
      const T = D.totals, tk = T.tokens;
      const ba = T.busiest_account;
      const share = ba && tk.output ? Math.round(100 * T.by_account[ba].output / tk.output) : 0;
      const tasksRunning = D.tasks.filter(t => t.running > 0).length;
      const mw = Object.entries(T.machine_why || {}).sort((a, b) => b[1] - a[1])[0];
      const tile = (k, v, d, title) => h('div', { class: 'st-tile', title: title || '' }, h('div', { class: 'k' }, k), h('div', { class: 'v' }, v), h('div', { class: 'd' }, d));
      const label = RANGES.find(r => r[0] === range)[1].toLowerCase();
      tiles.replaceChildren(
        tile('Output tokens', compact(tk.output), (tk.subagents_output ? `${compact(tk.subagents_output)} by sub-agents · ` : '') + (ba ? `busiest: ${ba} ${share}%` : 'nothing yet'),
          `${full(tk.output)} output, ${full(tk.input + tk.cache_read + tk.cache_write)} input (${full(tk.cache_read)} from cache) in the last ${label}`),
        tile('Running', dur(T.running), `task time · ${tasksRunning} task${tasksRunning === 1 ? '' : 's'}`),
        tile('Waiting on you', dur(T.on_you), 'plans to approve and parked tasks'),
        tile('Machine held work', dur(T.machine_waits), mw ? `mostly ${mw[0]}` : 'never held anything up'));
    }

    // the brush (the whole range, small) and the axis: sticky under the range buttons
    function drawTop(G) {
      const BH = G.phone ? 34 : 28, AH = 22, H = BH + 6 + AH;
      const full = { x: (t) => G.L + (t - D.since) / (D.end - D.since) * G.plotW };
      const svg = s('svg', { width: G.W, height: H, viewBox: `0 0 ${G.W} ${H}`, 'aria-hidden': 'true' });
      // brush: off-hours, the queue's sessions in small, the window
      const bg = s('g', { class: 'st-brush', tabindex: '0', role: 'slider', 'aria-label': 'Zoom window: drag to choose, arrows to move' });
      bg.append(s('rect', { x: G.L, y: 0, width: G.plotW, height: BH, rx: 6, fill: 'var(--st-surface)', stroke: 'var(--st-line)' }));
      for (const [a, b] of D.off_hours) bg.append(s('rect', { x: full.x(a), y: 1, width: Math.max(0, full.x(b) - full.x(a)), height: BH - 2, fill: 'var(--st-off)' }));
      // overview: how many tasks were running or planning, a small area
      const pts = sessionsTotal();
      const mx = Math.max(2, ...pts.map(p => p[1]));
      let d = `M${full.x(D.since)},${BH - 3}`;
      for (let i = 0; i < pts.length; i++) {
        const [ts, n] = pts[i];
        const y = BH - 3 - (BH - 8) * n / mx;
        d += `L${full.x(ts)},${i ? (BH - 3 - (BH - 8) * pts[i - 1][1] / mx) : BH - 3}L${full.x(ts)},${y}`;
      }
      d += `L${full.x(D.until)},${BH - 3 - (BH - 8) * (pts.length ? pts[pts.length - 1][1] : 0) / mx}L${full.x(D.until)},${BH - 3}Z`;
      bg.append(s('path', { d, fill: 'var(--st-run)', opacity: .35 }));
      const [w0, w1] = view || [D.since, D.end];
      const win = s('rect', { x: full.x(w0), y: 1, width: Math.max(4, full.x(w1) - full.x(w0)), height: BH - 2, rx: 5, fill: 'color-mix(in srgb, var(--st-data) 12%, transparent)',
        stroke: 'var(--st-data)', 'stroke-width': view ? 1.5 : 0 });
      bg.append(win);
      if (view) for (const xx of [full.x(w0), full.x(w1)]) bg.append(s('rect', { x: xx - 2, y: BH / 2 - 7, width: 4, height: 14, rx: 2, fill: 'var(--st-data)' }));
      svg.append(bg);
      // axis
      const ax = s('g', { transform: `translate(0,${BH + 6})` });
      ax.append(s('line', { x1: G.L, x2: G.W - G.R, y1: AH - 0.5, y2: AH - 0.5, stroke: 'var(--st-line)' }));
      const { out, step } = ticks(G.d0, G.d1, G.phone);
      for (const tt of out) {
        const xx = G.x(tt);
        if (xx < G.L + 2 || xx > G.W - G.R - 2) continue;
        const dt = new Date(tt * 1000), midnight = dt.getHours() === 0 && dt.getMinutes() === 0;
        const label = midnight || step >= 86400 ? dt.toLocaleDateString([], { weekday: 'short', day: 'numeric' }) : hm(tt);
        ax.append(s('line', { x1: xx, x2: xx, y1: AH - 5, y2: AH, stroke: 'var(--st-muted)' }));
        ax.append(s('text', { x: xx, y: AH - 8, 'text-anchor': 'middle', class: midnight ? 'ink' : '' }, label));
      }
      if (!G.phone) ax.append(s('text', { x: 0, y: AH - 8 }, view ? 'zoomed in' : ''));
      svg.append(ax);
      const ovl = h('div', { class: 'st-ovl' }, h('div', { class: 'st-now', 'data-now': 'top', style: `top:${BH + 6}px` }, h('b', {}, 'now')));
      const refocus = document.activeElement && document.activeElement.closest && document.activeElement.closest('.st-brush');
      topBox.replaceChildren(svg, ovl);
      if (refocus) bg.focus({ preventScroll: true });
    }

    function sessionsTotal() {
      const ev = [];
      for (const [, pts] of Object.entries(D.sessions || {})) {
        let prev = 0;
        for (const [ts, n] of pts) { ev.push([ts, n - prev]); prev = n; }
      }
      ev.sort((a, b) => a[0] - b[0]);
      const out = []; let n = 0;
      for (const [ts, dn] of ev) { n += dn; if (out.length && Math.abs(out[out.length - 1][0] - ts) < 1) out[out.length - 1][1] = n; else out.push([ts, n]); }
      return out;
    }

    // the brush, wired once on its box (each draw replaces the SVG, so a drag must not live on it)
    const clampWin = (a, b) => { const minSpan = Math.min(3600, (D.end - D.since) / 2); if (b - a < minSpan) b = a + minSpan;
      if (a < D.since) { b += D.since - a; a = D.since; } if (b > D.end) { a -= b - D.end; b = D.end; } return [Math.max(D.since, a), Math.min(D.end, b)]; };
    function wireBrush() {
      let drag = null;
      const pos = (e) => { const G = geom(), r = topBox.getBoundingClientRect(), px = e.clientX - r.left;
        return { px, t: D.since + (px - G.L) / G.plotW * (D.end - D.since), fx: (t) => G.L + (t - D.since) / (D.end - D.since) * G.plotW }; };
      topBox.addEventListener('pointerdown', (e) => {
        if (!D || !(e.target.closest && e.target.closest('.st-brush'))) return;
        const { px, t, fx } = pos(e);
        const [w0, w1] = view || [D.since, D.end];
        const x0 = fx(w0), x1 = fx(w1);
        const mode = view && Math.abs(px - x0) < 12 ? 'l' : view && Math.abs(px - x1) < 12 ? 'r' : view && px > x0 && px < x1 ? 'move' : 'new';
        drag = { mode, start: t, w0, w1, px0: px, moved: false };
        topBox.setPointerCapture(e.pointerId);
        e.preventDefault();
      });
      topBox.addEventListener('pointermove', (e) => {
        if (!drag) return;
        const { px, t } = pos(e);
        if (Math.abs(px - drag.px0) > 3) drag.moved = true;
        if (!drag.moved) return;
        if (drag.mode === 'new') view = clampWin(Math.min(drag.start, t), Math.max(drag.start, t));
        else if (drag.mode === 'move') view = clampWin(drag.w0 + (t - drag.start), drag.w1 + (t - drag.start));
        else if (drag.mode === 'l') view = clampWin(Math.min(t, drag.w1 - 600), drag.w1);
        else view = clampWin(drag.w0, Math.max(t, drag.w0 + 600));
        if (view[0] <= D.since + 1 && view[1] >= D.end - 1) view = null;
        drawFast();
      });
      topBox.addEventListener('pointerup', () => {
        if (drag && !drag.moved && drag.mode === 'new') {  // a tap: a window a sixth of the range wide, centred there
          const w = (D.end - D.since) / 6;
          view = clampWin(drag.start - w / 2, drag.start + w / 2);
          drawFast();
        }
        drag = null;
      });
      topBox.addEventListener('pointercancel', () => { drag = null; });
      topBox.addEventListener('dblclick', (e) => { if (e.target.closest && e.target.closest('.st-brush')) { view = null; draw(); } });
      topBox.addEventListener('keydown', (e) => {
        if (!D || !(e.target.closest && e.target.closest('.st-brush'))) return;
        const [w0, w1] = view || [D.since, D.end], st = (w1 - w0) / 6;
        if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { view = clampWin(w0 + (e.key === 'ArrowLeft' ? -st : st), w1 + (e.key === 'ArrowLeft' ? -st : st)); }
        else if (e.key === '+' || e.key === '=') view = clampWin(w0 + st, w1 - st);
        else if (e.key === '-') { view = clampWin(w0 - st, w1 + st); if (view[0] <= D.since && view[1] >= D.end) view = null; }
        else if (e.key === 'Escape' && view) { view = null; e.stopPropagation(); }
        else return;
        e.preventDefault();
        drawFast();
      });
    }
    let raf = 0;
    function drawFast() {  // while dragging: at most one redraw a frame, no intro motion
      if (raf) return;
      raf = requestAnimationFrame(() => { raf = 0; intro = false; draw(); });
    }

    // ── the bands and the lanes ──
    function drawMain(G) {
      const rows = [];
      const BAND = G.phone ? 40 : 46, TITLE = G.phone ? 16 : 0, GAP = 10;
      for (const a of D.acctNames) rows.push({ kind: 'acct', name: a, h: TITLE + BAND + GAP });
      rows.push({ kind: 'sess', h: TITLE + BAND + GAP });
      rows.push({ kind: 'cpu', h: TITLE + BAND + GAP });
      rows.push({ kind: 'mem', h: TITLE + BAND + GAP });
      rows.push({ kind: 'head', h: 26 });
      const LANE = G.phone ? 34 : 24;
      D.tasks.forEach((t, i) => rows.push({ kind: 'lane', task: t, h: LANE, idx: i * 0.035 }));
      if (!D.tasks.length) rows.push({ kind: 'empty', h: 30 });
      let y = 4;
      for (const r of rows) { r.y = y; y += r.h; }
      const H = y + 6;
      const svg = s('svg', { width: G.W, height: H, viewBox: `0 0 ${G.W} ${H}`, role: 'img', 'aria-label': `Utilisation and ${D.tasks.length} tasks over time` });
      const defs = s('defs');
      defs.append(s('clipPath', { id: 'st-clip' }, s('rect', { x: G.L, y: 0, width: G.plotW, height: H })));
      svg.append(defs);
      // off-hours, behind everything; day lines
      const back = s('g', { 'clip-path': 'url(#st-clip)' });
      for (const [a, b] of D.off_hours) back.append(s('rect', { x: G.x(a), y: 0, width: Math.max(0, G.x(b) - G.x(a)), height: H, fill: 'var(--st-off)' }));
      const { out } = ticks(G.d0, G.d1, G.phone);
      for (const tt of out) { const dt = new Date(tt * 1000); if (dt.getHours() === 0 && dt.getMinutes() === 0) back.append(s('line', { x1: G.x(tt), x2: G.x(tt), y1: 0, y2: H, stroke: 'var(--st-grid)' })); }
      svg.append(back);
      const glows = [];
      for (const r of rows) {
        if (r.kind === 'acct') svg.append(bandAcct(G, r, TITLE, BAND));
        else if (r.kind === 'sess') svg.append(bandSessions(G, r, TITLE, BAND));
        else if (r.kind === 'cpu') svg.append(bandCpu(G, r, TITLE, BAND));
        else if (r.kind === 'mem') svg.append(bandMem(G, r, TITLE, BAND));
        else if (r.kind === 'head') svg.append(s('g', {}, s('line', { x1: 0, x2: G.W, y1: r.y + 6.5, y2: r.y + 6.5, stroke: 'var(--st-line)' }),
          s('text', { x: 0, y: r.y + 21, class: 'ink', 'font-weight': '600' }, `Tasks (${D.tasks.length})`),
          s('text', { x: G.W - G.R, y: r.y + 21, 'text-anchor': 'end' }, G.phone ? 'tap one for how it went' : 'tap a task for how it went')));
        else if (r.kind === 'lane') svg.append(lane(G, r, glows));
        else if (r.kind === 'empty') svg.append(s('text', { x: G.L, y: r.y + 20 }, 'No task was alive in this range.'));
      }
      const ovl = h('div', { class: 'st-ovl' }, h('div', { class: 'st-now', 'data-now': 'main' }), h('div', { class: 'st-cross' }),
        ...glows.map(g => h('div', { class: 'st-glow', style: `left:${g.x}px;top:${g.y}px;width:${g.w}px;height:${g.h}px;animation-delay:${g.delay}s` })));
      const focused = document.activeElement && document.activeElement.classList && document.activeElement.classList.contains('st-lanehit')
        ? document.activeElement.closest('.st-lane').dataset.task : null;
      mainBox.replaceChildren(svg, ovl);
      mainBox._rows = rows;
      mainBox._G = G;
      if (focused) { const el = mainBox.querySelector(`.st-lane[data-task="${focused}"] .st-lanehit`); if (el) el.focus({ preventScroll: true }); }
    }

    function bandTitle(G, r, TITLE, text, note) {
      const g = s('g');
      if (G.phone) {
        g.append(s('text', { x: 0, y: r.y + 11, class: 'ink' }, text, note ? s('tspan', { dx: 6, style: 'fill:var(--st-muted)' }, note) : null));
      } else {
        g.append(s('text', { x: 0, y: r.y + 16, class: 'ink' }, text));
        if (note) g.append(s('text', { x: 0, y: r.y + 31 }, note));
      }
      return g;
    }
    // a step line through [[t, v]] (v null = a gap), and its area down to the baseline
    function stepPaths(G, pts, yOf, base) {
      let line = '', area = '', open = false, lastX = 0, lastY = 0, areaStart = 0;
      const close = () => { if (open) { line += `L${lastX.toFixed(1)},${lastY.toFixed(1)}`; area += `L${lastX.toFixed(1)},${lastY.toFixed(1)}L${lastX.toFixed(1)},${base}L${areaStart.toFixed(1)},${base}Z`; open = false; } };
      for (let i = 0; i < pts.length; i++) {
        const [t, v] = pts[i];
        if (v == null) { close(); continue; }
        const xx = G.x(t), yy = yOf(v);
        if (!open) { line += `M${xx.toFixed(1)},${yy.toFixed(1)}`; area += `M${xx.toFixed(1)},${base}L${xx.toFixed(1)},${yy.toFixed(1)}`; areaStart = xx; open = true; }
        else { line += `L${xx.toFixed(1)},${yy.toFixed(1)}`; area += `L${xx.toFixed(1)},${yy.toFixed(1)}`; }
        lastX = xx; lastY = yy;
      }
      close();
      return { line, area };
    }
    // samples are 3 minutes apart: a gap of more than 3 ticks is drawn as a gap (the PC was asleep, or the tick stopped)
    function series(get) {
      const out = [];
      let prev = null;
      for (const p of D.samples) {
        if (prev && p.at - prev.at > 12 * 60 + (D.until - D.since) / 700) out.push([prev.at + 180, null]);
        const v = get(p);
        out.push([p.at, v == null ? null : v]);
        prev = p;
      }
      return out;
    }
    function bandFrame(G, r, TITLE, BAND, ticksAt, fmt) {
      const g = s('g');
      const y0 = r.y + TITLE, y1 = y0 + BAND;
      g.append(s('line', { x1: G.L, x2: G.W - G.R, y1: y1 + 0.5, y2: y1 + 0.5, stroke: 'var(--st-line)' }));
      for (const v of ticksAt) { const yy = fmt.y(v); g.append(s('line', { x1: G.L, x2: G.W - G.R, y1: yy + 0.5, y2: yy + 0.5, stroke: 'var(--st-grid)' }));
        g.append(s('text', { x: G.W - G.R - 2, y: yy + 10, 'text-anchor': 'end', 'font-size': 10 }, fmt.label(v))); }
      return { g, y0, y1 };
    }
    function bandAcct(G, r, TITLE, BAND) {
      const name = r.name, hue = acctVar(name);
      const caps = (D.accounts.find(a => a.name === name) || {}).caps || {};
      const y0 = r.y + TITLE, y1 = y0 + BAND;
      const y = (v) => y1 - (BAND - 4) * Math.max(0, Math.min(100, v)) / 100;
      const { g } = bandFrame(G, r, TITLE, BAND, [50, 100], { y, label: (v) => v + '%' });
      const lc = (caps.five_hour || [])[0];
      if (lc && lc < 100) g.append(s('line', { x1: G.L, x2: G.W - G.R, y1: y(lc) + 0.5, y2: y(lc) + 0.5, stroke: 'var(--warn, #b7791f)', 'stroke-opacity': .45 }));
      const data = s('g', { class: 'st-band', 'clip-path': 'url(#st-clip)', style: `transform-origin:${G.L}px 0` });
      // before the samples: each tick's busiest window, from the tick log (a thin line)
      const bf = D.backfill.filter(p => p.worst && p.worst[name] != null).map(p => [p.at, p.worst[name]]);
      if (bf.length) data.append(s('path', { d: stepPaths(G, bf, y, y1).line, fill: 'none', stroke: hue, 'stroke-width': 1, 'stroke-opacity': .55 }));
      const f5 = stepPaths(G, series(p => (p.accounts[name] || {}).five_hour), y, y1);
      const f7 = stepPaths(G, series(p => (p.accounts[name] || {}).seven_day), y, y1);
      data.append(s('path', { d: f5.area, fill: hue, 'fill-opacity': .12 }));
      data.append(s('path', { d: f7.line, fill: 'none', stroke: hue, 'stroke-width': 1.25, 'stroke-opacity': .7, 'stroke-linejoin': 'round' }));
      data.append(s('path', { d: f5.line, fill: 'none', stroke: hue, 'stroke-width': 2, 'stroke-linejoin': 'round' }));
      g.append(data);
      g.append(bandTitle(G, r, TITLE, `${name}: usage`, G.phone ? '5-hour (fill) and week (line)' : '5-hour fill · week line'));
      return g;
    }
    function bandSessions(G, r, TITLE, BAND) {
      const y0 = r.y + TITLE, y1 = y0 + BAND;
      const names = D.acctNames;
      // stacked: main at the bottom
      const times = [...new Set(Object.values(D.sessions).flatMap(p => p.map(x => x[0])))].sort((a, b) => a - b);
      const at = (name, ts) => { let n = 0; for (const [x, v] of D.sessions[name] || []) { if (x <= ts) n = v; else break; } return n; };
      let mx = 2;
      for (const ts of times) mx = Math.max(mx, names.reduce((n, a) => n + at(a, ts), 0));
      const y = (v) => y1 - (BAND - 4) * v / mx;
      const { g } = bandFrame(G, r, TITLE, BAND, [mx], { y, label: (v) => String(v) });
      const data = s('g', { class: 'st-band', 'clip-path': 'url(#st-clip)', style: `transform-origin:${G.L}px 0` });
      const stack = times.map(ts => [ts, 0]);
      for (const name of names) {
        let top = '', bottom = '';
        stack.forEach(([ts, base], i) => {
          const v = at(name, ts), nx = i + 1 < stack.length ? stack[i + 1][0] : D.until;
          const x0 = G.x(ts), x1 = G.x(nx);
          top += `${i ? 'L' : 'M'}${x0.toFixed(1)},${y(base + v).toFixed(1)}L${x1.toFixed(1)},${y(base + v).toFixed(1)}`;
          bottom = `L${x1.toFixed(1)},${y(base).toFixed(1)}L${x0.toFixed(1)},${y(base).toFixed(1)}` + bottom;
          stack[i][1] = base + v;
        });
        if (top) data.append(s('path', { d: top + bottom + 'Z', fill: acctVar(name), 'fill-opacity': .5, stroke: acctVar(name), 'stroke-width': 1 }));
      }
      g.append(data);
      g.append(bandTitle(G, r, TITLE, 'Queue sessions', 'planners and workers, per account'));
      return g;
    }
    function bandCpu(G, r, TITLE, BAND) {
      const y0 = r.y + TITLE, y1 = y0 + BAND;
      const pts = series(p => p.load != null && p.cores ? p.load / p.cores : null);
      const bfp = D.backfill.filter(p => p.load != null && p.cores);
      const held = (D.machine || {}).load_launch;
      const mx = Math.max(1.5, ...pts.map(p => p[1] || 0), ...bfp.map(p => p.load / p.cores));
      const y = (v) => y1 - (BAND - 4) * Math.min(v, mx) / mx;
      const { g } = bandFrame(G, r, TITLE, BAND, [1, Math.round(mx * 10) / 10].filter((v, i, a) => a.indexOf(v) === i), { y, label: (v) => v + '×' });
      if (held) g.append(s('line', { x1: G.L, x2: G.W - G.R, y1: y(held) + 0.5, y2: y(held) + 0.5, stroke: 'var(--st-machine)', 'stroke-opacity': .5 }));
      const data = s('g', { class: 'st-band', 'clip-path': 'url(#st-clip)', style: `transform-origin:${G.L}px 0` });
      // when the machine held work: a strip along the bottom
      for (const p of [...D.samples, ...D.backfill]) if (p.level && p.level !== 'ok') {
        const w = Math.max(2, G.x(p.at + 180) - G.x(p.at));
        data.append(s('rect', { x: G.x(p.at), y: y1 - 3, width: w, height: 3, fill: p.level === 'critical' ? 'var(--bad, #c0392b)' : 'var(--st-machine)', 'fill-opacity': .8 }));
      }
      for (const p of bfp) data.append(s('circle', { cx: G.x(p.at), cy: y(p.load / p.cores), r: 2.2, fill: 'var(--st-machine)', 'fill-opacity': .7 }));
      const f = stepPaths(G, pts, y, y1);
      data.append(s('path', { d: f.area, fill: 'var(--st-data)', 'fill-opacity': .1 }));
      data.append(s('path', { d: f.line, fill: 'none', stroke: 'var(--st-data)', 'stroke-width': 2, 'stroke-linejoin': 'round' }));
      g.append(data);
      g.append(bandTitle(G, r, TITLE, 'CPU load per core', held ? `work is held above ${held}×` : 'strip: work held'));
      return g;
    }
    function bandMem(G, r, TITLE, BAND) {
      const y0 = r.y + TITLE, y1 = y0 + BAND;
      const pts = series(p => p.mem_avail_gb);
      const total = Math.max((D.machine || {}).mem_total_gb || 0, ...D.samples.map(p => p.mem_total_gb || 0), ...D.backfill.map(p => p.mem_avail_gb || 0), 4);
      const y = (v) => y1 - (BAND - 4) * Math.min(v, total) / total;
      const { g } = bandFrame(G, r, TITLE, BAND, [Math.round(total)], { y, label: (v) => v + ' GB' });
      const data = s('g', { class: 'st-band', 'clip-path': 'url(#st-clip)', style: `transform-origin:${G.L}px 0` });
      for (const p of D.backfill) if (p.mem_avail_gb != null) data.append(s('circle', { cx: G.x(p.at), cy: y(p.mem_avail_gb), r: 2.2, fill: 'var(--st-machine)', 'fill-opacity': .7 }));
      const f = stepPaths(G, pts, y, y1);
      data.append(s('path', { d: f.area, fill: 'var(--st-data)', 'fill-opacity': .1 }));
      data.append(s('path', { d: f.line, fill: 'none', stroke: 'var(--st-data)', 'stroke-width': 2, 'stroke-linejoin': 'round' }));
      g.append(data);
      const ml = (D.machine || {}).mem_launch_gb;
      if (ml) g.append(s('line', { x1: G.L, x2: G.W - G.R, y1: y(ml) + 0.5, y2: y(ml) + 0.5, stroke: 'var(--st-machine)', 'stroke-opacity': .5 }));
      const mp = (D.machine || {}).mem_launch_pct;  // #57: the line is a share of RAM
      g.append(bandTitle(G, r, TITLE, 'Free memory', ml ? `work is held below ${mp != null ? mp + '% (' + ml + ' GB)' : ml + ' GB'}` : null));
      return g;
    }

    function lane(G, r, glows) {
      const t = r.task;
      const g = s('g', { class: 'st-lane' + (t.id === sel ? ' sel' : ''), 'data-task': t.id });
      const barY = G.phone ? r.y + 17 : r.y + 6, barH = 12;
      g.append(s('rect', { class: 'st-lanebg', x: 0, y: r.y, width: G.W, height: r.h, fill: 'transparent', rx: 4 }));
      const label = `#${t.id} ${t.title}`;
      const maxCh = G.phone ? Math.floor(G.W / 6.6) : Math.floor((G.L - 10) / 6.4);
      const cut = label.length > maxCh ? label.slice(0, Math.max(4, maxCh - 1)).trimEnd() + '…' : label;
      g.append(s('text', { x: 0, y: G.phone ? r.y + 12 : r.y + 16, class: 'ink' }, s('tspan', { 'font-weight': 600 }, `#${t.id}`), ' ' + cut.slice(String(t.id).length + 2)));
      const bars = s('g', { class: 'st-grow', 'clip-path': 'url(#st-clip)', style: `animation-delay:${Math.min(0.7, r.idx || 0)}s` });
      for (const sg of t.segs) {
        const x0 = G.x(sg.start), x1 = G.x(sg.end);
        if (x1 < G.L - 2 || x0 > G.W) continue;
        const done = sg.state === 'done' || sg.state === 'dropped';
        let w = Math.max(done ? 2 : 1.5, x1 - x0 - 2);  // the 2px surface gap between neighbours
        const vx = Math.max(x0, G.L), vw = Math.min(x0 + w, G.W - G.R) - vx;  // the part in view, for words
        const fill = (STATE[sg.state] || [0, 'var(--st-muted)'])[1];
        if (done) { bars.append(s('rect', { x: x0, y: barY + barH / 2 - 1, width: Math.max(2, x1 - x0), height: 2, fill })); continue; }
        bars.append(s('rect', { x: x0, y: barY, width: w, height: barH, rx: Math.min(3, w / 2), fill, 'fill-opacity': sg.held ? .55 : 1 }));
        if (ON_YOU.has(sg.state)) {  // waiting on you: a bracket over it, and the words inside when they fit
          bars.append(s('rect', { x: x0, y: barY - 3.5, width: w, height: 1.5, rx: .75, fill: 'var(--st-parked)' }));
          const words = (sg.state === 'parked' ? 'parked · on you · ' : 'plan · on you · ') + dur(sg.end - sg.start);
          const lead = t.markers.some(m => Math.abs(G.x(m.at) - vx) < 10) ? 14 : 6;
          if (vw > words.length * 6 + 10 + lead) bars.append(s('text', { x: vx + lead, y: barY + 9.5, 'font-size': 10.5, style: `fill:${sg.state === 'parked' ? '#fff' : 'var(--st-ink)'}` }, words));
        } else if (sg.state === 'running' && vw > 70) {
          const words = 'running · ' + dur(sg.end - sg.start);
          const lead = t.markers.some(m => Math.abs(G.x(m.at) - vx) < 10) ? 14 : 6;
          if (vw > words.length * 6 + 10 + lead && !t.markers.some(m => G.x(m.at) > vx + lead - 8 && G.x(m.at) < vx + lead + words.length * 6 + 8))
            bars.append(s('text', { x: vx + lead, y: barY + 9.5, 'font-size': 10.5, style: 'fill:#fff' }, words));
        }
        if (LIVE.has(sg.state) && t.ongoing && sg === t.segs[t.segs.length - 1] && D.until - sg.end < 600) {
          glows.push({ x: Math.max(G.L, x0), y: barY - 2, w: Math.max(4, Math.min(G.W - G.R, x0 + w) - Math.max(G.L, x0)), h: barH + 4, delay: -(t.id % 7) * 0.5 });
        }
      }
      g.append(bars);
      const mk = s('g', { class: 'st-mk', 'clip-path': 'url(#st-clip)' });
      for (const m of t.markers) mk.append(glyph(m.kind, G.x(m.at), barY + barH / 2));
      g.append(mk);
      g.append(s('rect', { class: 'st-lanehit', x: 0, y: r.y, width: G.W, height: r.h, fill: 'transparent', tabindex: '0', role: 'button',
        'aria-label': `#${t.id} ${t.title}: ${dur(t.running)} running, ${dur(t.on_you)} waiting on you. Open how it went`,
        onclick: () => select(t.id), onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); select(t.id); } } }));
      return g;
    }

    // ── pointer: tooltips, crosshair, pan, pinch-zoom with ctrl + wheel ──
    function wireMain() {
      const at = (e) => { const r = mainBox.getBoundingClientRect(); return { px: e.clientX - r.left, py: e.clientY - r.top }; };
      const cross = () => mainBox.querySelector('.st-cross');
      let pan = null, suppress = false;  // the click the browser fires as a drag ends is not a tap
      mainBox.addEventListener('pointermove', (e) => {
        if (!D || !mainBox._G) return;
        const G = mainBox._G, { px, py } = at(e);
        if (pan) {
          if (!pan.moved && Math.abs(px - pan.px) > 5) { pan.moved = true; try { mainBox.setPointerCapture(e.pointerId); } catch (x) { /* gone */ } }
          if (pan.moved) {
            const dt = (px - pan.px) / G.plotW * (pan.w1 - pan.w0);
            let a = pan.w0 - dt, b = pan.w1 - dt;
            if (a < D.since) { b += D.since - a; a = D.since; }
            if (b > D.end) { a -= b - D.end; b = D.end; }
            view = [a, b];
            hideTip();
            drawFast();
          }
          return;
        }
        hover(G, mainBox._rows, px, py, e);
      });
      mainBox.addEventListener('pointerleave', () => { hideTip(); const c = cross(); if (c) c.style.display = 'none'; });
      mainBox.addEventListener('pointerdown', (e) => {
        if (!view || e.pointerType === 'touch' || e.button !== 0) return;
        pan = { px: at(e).px, w0: view[0], w1: view[1], moved: false };
      });
      const endPan = () => {
        if (pan && pan.moved) { suppress = true; setTimeout(() => { suppress = false; }, 0); }  // that click comes in this same task
        pan = null;
      };
      mainBox.addEventListener('pointerup', endPan);
      mainBox.addEventListener('pointercancel', () => { pan = null; });
      mainBox.addEventListener('click', (e) => { if (suppress) { e.stopPropagation(); e.preventDefault(); suppress = false; } }, true);
      mainBox.addEventListener('wheel', (e) => {
        if (!D || !mainBox._G || !(e.ctrlKey || e.metaKey)) return;  // a plain wheel scrolls the page; a pinch (or ctrl + wheel) zooms
        e.preventDefault();
        const G = mainBox._G, { px } = at(e);
        const [w0, w1] = view || [D.since, D.end];
        const tt = G.t(px), k = Math.exp(e.deltaY * 0.01);
        let a = tt - (tt - w0) * k, b = tt + (w1 - tt) * k;
        if (b - a >= D.end - D.since) { view = null; drawFast(); return; }
        if (b - a < 1800) return;
        if (a < D.since) { b += D.since - a; a = D.since; }
        if (b > D.end) { a -= b - D.end; b = D.end; }
        view = [a, b];
        drawFast();
      }, { passive: false });
    }
    function hover(G, rows, px, py, e) {
      const r = rows.find(x => py >= x.y && py < x.y + x.h);
      const cross = mainBox.querySelector('.st-cross');
      if (!r || px < G.L) { hideTip(); if (cross) cross.style.display = 'none'; return; }
      const tt = G.t(px);
      if (['acct', 'sess', 'cpu', 'mem'].includes(r.kind)) {
        if (cross) { cross.style.display = 'block'; cross.style.transform = `translateX(${px}px)`; }
        return showTip(e, utilTip(tt));
      }
      if (cross) cross.style.display = 'none';
      if (r.kind !== 'lane') return hideTip();
      const t = r.task;
      const barMid = (G.phone ? r.y + 17 : r.y + 6) + 6;
      const near = t.markers.map(m => [m, Math.hypot(G.x(m.at) - px, barMid - py)]).filter(x => x[1] < 12).sort((a, b) => a[1] - b[1])[0];
      if (near) return showTip(e, [h('div', { class: 't' }, `#${t.id} · ${dayHm(near[0].at)}`), h('div', {}, h('b', {}, MARK[near[0].kind][0])), h('div', { class: 'w' }, near[0].text)]);
      const sg = t.segs.find(x => tt >= x.start && tt <= x.end);
      if (!sg) return showTip(e, [h('div', { class: 't' }, `#${t.id}`), h('div', {}, t.title)]);
      const part = sg.parts.find(x => tt >= x.start && tt <= x.end) || sg.parts[0];
      showTip(e, [h('div', { class: 't' }, `#${t.id} ${t.title.slice(0, 60)}`),
        h('div', {}, h('b', {}, (STATE[sg.state] || [sg.state])[0]), ` · ${dur(sg.end - sg.start)}`),
        h('div', { class: 'w' }, `${dayHm(sg.start)} → ${t.ongoing && D.until - sg.end < 600 ? 'now' : dayHm(sg.end)}`),
        part && part.why ? h('div', { class: 'w' }, 'why: ' + part.why) : null,
        sg.held ? h('div', { class: 'w' }, 'on hold') : null]);
    }
    function nearest(list, tt, maxGap) {
      let best = null, bd = Infinity;
      for (const p of list) { const d = Math.abs(p.at - tt); if (d < bd) { bd = d; best = p; } }
      return best && bd <= maxGap ? best : null;
    }
    function utilTip(tt) {
      const gap = Math.max(400, (D.until - D.since) / 600);
      const p = nearest(D.samples, tt, gap), b = !p ? nearest(D.backfill, tt, Math.max(gap, 900)) : null;
      const row = (color, label, value) => h('div', { class: 'r' }, h('i', { style: `background:${color}` }), h('span', {}, label), h('b', {}, value));
      const out = [h('div', { class: 't' }, dayHm(tt) + (D.off_hours.some(([a, z]) => tt >= a && tt < z) ? ' · off-hours' : ''))];
      for (const a of D.acctNames) {
        const u = p && p.accounts[a];
        if (u) out.push(row(acctVar(a), `${a} · 5-hour / week`, `${u.five_hour == null ? '?' : Math.round(u.five_hour) + '%'} / ${u.seven_day == null ? '?' : Math.round(u.seven_day) + '%'}`));
        else if (b && b.worst && b.worst[a] != null) out.push(row(acctVar(a), `${a} · busiest window (tick log)`, Math.round(b.worst[a]) + '%'));
      }
      for (const a of D.acctNames) {
        let n = 0; for (const [x, v] of D.sessions[a] || []) { if (x <= tt) n = v; else break; }
        const all = p && p.accounts[a] ? ` of ${p.accounts[a].sessions} open` : '';
        out.push(row(acctVar(a), `${a} · queue sessions`, `${n}${all}`));
      }
      const m = p || b;
      if (m && m.load != null) out.push(row('var(--st-data)', 'CPU load', `${(+m.load).toFixed(1)} on ${m.cores} cores`));
      if (m && m.mem_avail_gb != null) out.push(row('var(--st-data)', 'Free memory', `${(+m.mem_avail_gb).toFixed(1)} GB`
        + (m.mem_total_gb ? ` (${Math.floor(100 * m.mem_avail_gb / m.mem_total_gb)}%)` : '')));
      if (m && m.level && m.level !== 'ok') out.push(h('div', { class: 'w' }, `machine ${m.level}: new work held`));
      if (!p && !b) out.push(h('div', { class: 'w' }, D.firstSample ? 'no sample here (the PC asleep, or before recording began)' : 'not recorded yet: a sample is taken each tick from now on'));
      return out;
    }
    function showTip(e, kids) {
      tip.replaceChildren(...kids.filter(Boolean));
      tip.style.display = 'block';
      const r = tip.getBoundingClientRect();
      let x = e.clientX + 14, y = e.clientY + 14;
      if (x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
      if (x < 8) x = 8;
      if (y + r.height > innerHeight - 8) y = e.clientY - r.height - 14;
      tip.style.left = x + 'px'; tip.style.top = Math.max(8, y) + 'px';
    }
    function hideTip() { tip.style.display = 'none'; }

    function moveNow() {
      if (!D) return;
      const G = geom();
      const now = Date.now() / 1000;
      const xx = G.x(Math.min(now, D.end));
      for (const el of host.querySelectorAll('.st-now')) {
        el.style.display = xx < G.L || xx > G.W - G.R ? 'none' : 'block';
        el.style.transform = `translateX(${xx.toFixed(1)}px)`;
      }
    }

    function drawLegend() {
      const sw = (c) => h('i', { style: `background:${c}` });
      legend.replaceChildren(
        ...['inbox', 'planning', 'plan_ready', 'ready', 'running', 'parked'].map(k => h('span', {}, sw(STATE[k][1]), STATE[k][0])),
        h('span', {}, h('i', { style: 'background:var(--st-off);outline:1px solid var(--st-line)' }), `Off-hours ${D.off_label || D.off_window}`),
        ...Object.keys(MARK).map(k => h('span', {}, legendGlyph(k), MARK[k][0])));
      const recFrom = D.firstSample;
      note.textContent = (recFrom ? `Usage, CPU and memory are sampled every tick (3 minutes) since ${dayHm(recFrom)}` : 'Usage, CPU and memory are sampled every tick from now on')
        + (D.backfill.length ? '; before that, the thin lines and dots are what the tick log kept: each account’s busiest window, and the load or free memory whenever the machine held work.' : '.')
        + ' Sessions come from the tasks’ own history. Drag the strip at the top (or pinch, or ctrl + scroll) to zoom; drag the chart to move.';
    }

    // ── one task: q perf, its report and plan ──
    async function select(id) {
      sel = sel === id ? null : id;
      for (const el of mainBox.querySelectorAll('.st-lane')) el.classList.toggle('sel', +el.dataset.task === sel);
      await drawSide();
      if (sel != null && innerWidth < 1180) side.scrollIntoView({ behavior: reduced() ? 'auto' : 'smooth', block: 'start' });
    }
    async function drawSide() {
      if (sel == null) {
        side.replaceChildren(h('section', { class: 'st-card st-detail' }, h('h3', {}, 'A task'),
          h('p', { class: 'st-sub', style: 'margin:0' }, 'Tap a task’s lane to see how it went: time in each state, why it waited, launches, tokens, its report and plan.')));
        return;
      }
      const id = sel;
      const card = h('section', { class: 'st-card st-detail', 'aria-live': 'polite' }, h('div', { class: 'st-sub' }, `Reading #${id}…`));
      side.replaceChildren(card);
      let p, t;
      try {
        [p, t] = await Promise.all([fetch('/api/perf/' + id, { cache: 'no-store' }).then(r => r.json()), fetch('/api/task/' + id, { cache: 'no-store' }).then(r => r.json())]);
        if (p.error) throw new Error(p.error);
      } catch (e) { card.replaceChildren(h('div', { class: 'st-sub' }, `Couldn't read #${id}: ${e.message}`)); return; }
      if (sel !== id) return;
      const wall = p.wall || 1, lt = p.launches || {}, tk = p.tokens || null;
      const order = ['inbox', 'planning', 'plan_ready', 'ready', 'running', 'parked', 'done', 'dropped'];
      const bar = h('div', { class: 'st-sbar', role: 'img', 'aria-label': 'time in each state' },
        p.spans.filter(x => x.secs > 0).map(x => h('span', { style: `flex:${x.secs} 0 0;background:${(STATE[x.state] || [0, 'var(--st-muted)'])[1]}`, title: `${(STATE[x.state] || [x.state])[0]} · ${dur(x.secs)}` })));
      const leg = h('div', { class: 'st-leg2' });
      for (const st of order) { const v = p.totals[st] || 0; if (v < 1) continue;
        leg.append(h('i', { style: `background:${STATE[st][1]}` }), h('span', {}, STATE[st][0] + (ON_YOU.has(st) ? ' ◂' : '')), h('span', { class: 'r' }, dur(v)), h('span', { class: 'r' }, Math.round(100 * v / wall) + '%')); }
      const list = (xs, f) => (xs || []).length ? h('ul', {}, xs.map(x => h('li', {}, f(x)))) : '0';
      const fb = Object.entries(lt.failed_by || {}).map(([k, n]) => `${n} ${k.replace('-', ' ')}`).join(', ');
      const sa = tk && tk.subagents || {};
      const facts = h('dl', { class: 'st-facts' },
        h('dt', {}, 'Waiting on you'), h('dd', {}, dur(p.waiting_on_operator)),
        h('dt', {}, 'Launches'), h('dd', {}, `${lt.tries || 0} tries · ${lt.started || 0} started · ${lt.failed || 0} failed${fb ? ' (' + fb + ')' : ''}`),
        h('dt', {}, 'Nudges'), h('dd', {}, String((p.nudges || []).length)),
        h('dt', {}, 'Parks'), h('dd', {}, list(p.parks, x => `${dayHm(x.at)}: ${x.why}`)),
        h('dt', {}, 'Gate blocks'), h('dd', {}, list(p.gate_blocks, x => `${dayHm(x.at)} (${x.category}): ${String(x.reason).slice(0, 90)}`)),
        h('dt', {}, 'Redos'), h('dd', {}, list(p.redos, x => `${dayHm(x.at)}: ${x.text}`)),
        h('dt', {}, 'Accounts'), h('dd', {}, (p.accounts || []).join(', ') || '–'),
        tk ? h('dt', {}, 'Output tokens') : null,
        tk ? h('dd', {}, `${full(tk.output)}` + (sa.replies ? ` (${full(tk.main.output)} main thread, ${full(sa.output)} by ${sa.count} sub-agent${sa.count === 1 ? '' : 's'})` : '')) : null,
        tk && sa.agents && sa.agents.length ? h('dt', {}, 'Sub-agents') : null,
        tk && sa.agents && sa.agents.length ? h('dd', {}, list(sa.agents, a => `${a.name}: ${full(a.output)} output`)) : null,
        tk ? h('dt', {}, 'Input tokens') : null,
        tk ? h('dd', {}, `${full(tk.input + tk.cache_read + tk.cache_write)} (${full(tk.cache_read)} read from cache, ${full(tk.cache_write)} written to it, ${full(tk.input)} fresh)`) : null,
        tk ? h('dt', {}, 'Replies') : null, tk ? h('dd', {}, `${full(tk.replies)} in ${tk.sessions} session file${tk.sessions === 1 ? '' : 's'}`) : null,
        tk ? h('dt', {}, 'API errors') : null, tk ? h('dd', {}, list(tk.api_errors, e => `${e[0] ? dayHm(e[0]) + ': ' : ''}${String(e[1]).slice(0, 100)}`)) : null,
        h('dt', {}, 'Outcome'), h('dd', {}, p.outcome));
      const waits = (p.waits_grouped || []).length ? h('div', {}, h('div', { class: 'st-sub', style: 'margin-top:8px' }, 'Approved but not started, why:'),
        h('ul', { class: 'st-facts', style: 'display:block;padding-left:18px;margin-top:2px' }, p.waits_grouped.map(([w, sec, n]) => h('li', {}, `${dur(sec)} · ${w}${n > 1 ? ` (${n} readings)` : ''}`)))) : null;
      const fold = (title, md, open) => md ? h('details', { class: 'st-fold', open: open || null }, h('summary', {}, title), h('div', { class: 'md' }, mdLite(md))) : null;
      card.replaceChildren(...[  // replaceChildren would write a missing part as the word "null": leave them out
        h('div', { class: 'hd' }, h('div', {}, h('div', { class: 'id' }, `#${p.id} · ${String(p.status).replace('_', ' ')} · ${dur(p.wall)}${p.ongoing ? ' so far' : ''}`), h('div', { class: 'tt' }, p.title)),
          h('button', { class: 'st-btn', type: 'button', 'aria-label': 'Close this task', onclick: () => select(id) }, '×')),
        bar, leg, waits, facts,
        fold('Its report', t && t.report, false),
        fold('The plan', t && t.plan, false),
        opts.open ? h('div', { style: 'margin-top:12px' }, h('button', { class: 'st-btn', type: 'button', onclick: () => opts.open(id) }, 'Open the task window (timeline, steps, chat)')) : null,
      ].filter(Boolean));
    }

    // ── totals ──
    function drawTotals() {
      const T = D.totals, tk = T.tokens;
      const label = RANGES.find(r => r[0] === range)[1].toLowerCase();
      // time: running, waiting on you, queued, held by the machine
      const parts = [['Running', T.running, 'var(--st-run)'], ['Waiting on you', T.on_you, 'var(--st-parked)'], ['Queued (slots, off-hours, holds)', T.queue_waits, 'var(--st-ready)'],
        ['Held by the machine', T.machine_waits, 'var(--st-machine)']];
      const sumT = parts.reduce((n, p) => n + p[1], 0) || 1;
      const time = h('section', { class: 'st-card' }, h('h3', {}, 'Task time', h('span', {}, `last ${label}, every task's hours added up`)),
        h('div', { class: 'st-sbar' }, parts.filter(p => p[1] > 0).map(p => h('span', { style: `flex:${p[1]} 0 0;background:${p[2]}`, title: `${p[0]} · ${dur(p[1])}` }))),
        h('div', { class: 'st-leg2' }, parts.flatMap(p => [h('i', { style: `background:${p[2]}` }), h('span', {}, p[0]), h('span', { class: 'r' }, dur(p[1])), h('span', { class: 'r' }, Math.round(100 * p[1] / sumT) + '%')])));
      // tokens per task, sub-agents apart
      const rows = T.by_task.filter(x => x.output > 0);
      const mx = Math.max(1, ...rows.map(x => x.output));
      const hrow = (x) => h('div', { class: 'st-hrow', title: `${full(x.output)} output${x.subagents_output ? ` (${full(x.subagents_output)} by sub-agents)` : ''} · ${full(x.input + x.cache_read + x.cache_write)} input` },
        h('span', { class: 'n' }, x.id === 'godfather' ? 'Varys' : `#${x.id} ${x.title}`),
        h('span', { class: 'b' }, h('span', { style: `width:${100 * (x.output - x.subagents_output) / mx}%;background:var(--st-data)` }),
          x.subagents_output ? h('span', { style: `width:${100 * x.subagents_output / mx}%;background:var(--st-sub)` }) : null),
        h('span', { class: 'v' }, compact(x.output)));
      const top = rows.slice(0, 10), rest = rows.slice(10);
      const perTask = h('section', { class: 'st-card' }, h('h3', {}, 'Output tokens per task', h('span', {}, `${full(tk.output)} in the last ${label}`)),
        h('div', { class: 'st-hbar' }, top.map(hrow)),
        rest.length ? h('details', { class: 'st-fold' }, h('summary', {}, `${rest.length} more`), h('div', { class: 'st-hbar' }, rest.map(hrow))) : null,
        h('div', { class: 'st-legend' }, h('span', {}, h('i', { style: 'background:var(--st-data)' }), 'main thread'), h('span', {}, h('i', { style: 'background:var(--st-sub)' }), 'sub-agents')),
        !rows.length ? h('div', { class: 'st-sub' }, 'No tokens in this range.') : null);
      // per account
      const accts = Object.entries(T.by_account).sort((a, b) => b[1].output - a[1].output);
      const am = Math.max(1, ...accts.map(([, v]) => v.output));
      const perAcct = h('section', { class: 'st-card' }, h('h3', {}, 'Per account', h('span', {}, 'queue work and Varys')),
        h('div', { class: 'st-hbar' }, accts.map(([n, v]) => h('div', { class: 'st-hrow', title: `${full(v.output)} output · ${full(v.input + v.cache_read + v.cache_write)} input` },
          h('span', { class: 'n' }, n), h('span', { class: 'b' }, h('span', { style: `width:${100 * v.output / am}%;background:${acctVar(n)}` })),
          h('span', { class: 'v' }, `${compact(v.output)} · ${Math.round(100 * v.output / (tk.output || 1))}%`)))),
        !accts.length ? h('div', { class: 'st-sub' }, 'Nothing yet.') : null);
      // per day: columns stacked by account
      const days = T.by_day;
      const dm = Math.max(1, ...days.map(d => d.output));
      const perDay = h('section', { class: 'st-card' }, h('h3', {}, 'Per day', h('span', {}, 'output tokens')),
        h('div', { class: 'st-cols', style: 'margin-bottom:20px' }, days.map(d => h('div', { class: 'st-col', title: `${d.label}: ${full(d.output)} output` },
          h('span', { class: 'cap', style: `bottom:calc(${100 * d.output / dm}% + 2px)` }, compact(d.output)),
          ...D.acctNames.slice().reverse().filter(a => d.by_account[a]).map(a => h('span', { style: `height:${100 * d.by_account[a] / dm}%;background:${acctVar(a)}` })),
          h('span', { class: 'lab' }, d.label.replace(/ \w+$/, ''))))),
        h('div', { class: 'st-legend' }, D.acctNames.map(a => h('span', {}, h('i', { style: `background:${acctVar(a)}` }), a))),
        !days.length ? h('div', { class: 'st-sub' }, 'Nothing yet.') : null);
      // the table view: every task, every number
      const tb = h('tbody', {}, D.tasks.map(t => h('tr', {}, h('td', { class: 'r' }, '#' + t.id), h('td', { class: 't' }, t.title), h('td', {}, String(t.status).replace('_', ' ')),
        h('td', { class: 'r' }, dur(t.running)), h('td', { class: 'r' }, dur(t.on_you)), h('td', { class: 'r' }, full(t.tokens.output)), h('td', { class: 'r' }, full(t.tokens.subagents_output)))));
      const table = h('section', { class: 'st-card', style: 'grid-column:1/-1' }, h('details', {}, h('summary', { style: 'cursor:pointer;font-size:13px' }, `Table: every task in the last ${label}`),
        h('div', { class: 'st-tablebox' }, h('table', { class: 'st-table' }, h('thead', {}, h('tr', {}, h('th', { class: 'r' }, 'Task'), h('th', {}, 'Title'), h('th', {}, 'Now'),
          h('th', { class: 'r' }, 'Running'), h('th', { class: 'r' }, 'On you'), h('th', { class: 'r' }, 'Output'), h('th', { class: 'r' }, 'Sub-agents'))), tb))));
      totals.replaceChildren(time, perTask, perAcct, perDay, table);
    }

    // ── What slipped (#132): what q misses found in the range, grouped. The side shows only Problems going on now;
    // this is the history: what broke (the back office looks at each one still going on), the routine (nudges, redos)
    // and what waited on you (the same as Needs you, so it isn't repeated on the side) ──
    let slipAt = 0, slipRange = null, slipFirst = opts.at === 'slipped';
    const SLIP = [['broke', true], ['routine', false], ['waited', false]];
    async function loadSlipped(force) {
      if (!force && slipRange === range && Date.now() - slipAt < 60000) return;
      slipAt = Date.now(); slipRange = range;
      let d;
      try { const r = await fetch('/api/misses?since=' + range, { cache: 'no-store' }); d = await r.json(); if (d.error) throw new Error(d.error); }
      catch (e) { slipped.replaceChildren(h('h3', {}, GF.say('slipped')), h('div', { class: 'st-sub' }, "Couldn't read what slipped: " + e.message)); return; }
      if (!host.isConnected) return;
      const label = RANGES.find(r => r[0] === range)[1].toLowerCase();
      const by = (g) => d.misses.filter(m => (m.group || 'broke') === g);
      const NAME = { nudge: ['nudge', 'nudges'], redo: ['redo', 'redos'], 'brief-twice': ['brief sent twice', 'briefs sent twice'],
        'ready-stall': ['held by the limits', 'held by the limits'] };
      const kinds = (list) => Object.entries(list.reduce((a, m) => ({ ...a, [m.kind]: (a[m.kind] || 0) + 1 }), {}))
        .sort((a, b) => b[1] - a[1]).map(([k, n]) => `${n} ${(NAME[k] || [k, k])[n === 1 ? 0 : 1]}`).join(', ');
      const what = { broke: (l) => `${l.filter(m => m.live).length} still going on; the back office looks at each`,
        routine: (l) => kinds(l), waited: (l) => `the same as ${GF.say('side.needs')}; ${l.filter(m => m.live).length} still waiting` };
      const open = opts.open ? (id) => opts.open(id) : null;
      slipped.replaceChildren(...[h('h3', {}, GF.say('slipped'), h('span', {}, `last ${label} · ${d.count}`)),
        ...SLIP.map(([g, first]) => {
          const list = by(g);
          return h('details', { class: 'st-slip', 'data-group': g, open: first && list.length ? '' : null },
            h('summary', {}, h('b', {}, GF.say('slipped.' + g)), h('small', {}, ` · ${list.length}${list.length ? ': ' + what[g](list) : ''}`)),
            list.length ? h('div', { class: 'misses' }, list.map(m => GF.missRow(m, open))) : null);
        }),
        d.count ? null : h('div', { class: 'st-sub' }, 'Nothing slipped in this range.')].filter(Boolean));
      if (slipFirst) { slipFirst = false; slipped.scrollIntoView({ block: 'start' }); }
    }

    // ── Play (#42): the range played back on a stage; its code (/play.js, godfather-play.js) loads on the first press ──
    let play = null, playJs = null, wantPlay = false;  // wantPlay: pressed before the data came; it opens when it does
    function loadPlayJs() {
      if (GF.playView) return Promise.resolve();
      return playJs || (playJs = new Promise((resolve, reject) => {
        const sc = document.createElement('script');
        sc.src = '/play.js';
        sc.onload = resolve;
        sc.onerror = () => { playJs = null; reject(new Error("couldn't load Play")); };
        document.head.append(sc);
      }));
    }
    playBtn.addEventListener('click', async () => {
      if (!D) { wantPlay = true; playBtn.disabled = true; return; }
      playBtn.disabled = true;
      try { await loadPlayJs(); }
      catch (e) { sub.textContent = e.message; return; }
      finally { playBtn.disabled = false; }
      if (!host.isConnected || !D) return;
      if (play) play.show(D, range);
      else play = GF.playView.open(host, { data: D, range, ranges: RANGES, setRange, onClose: () => playBtn.focus({ preventScroll: true }) });
    });

    // ── live: the now line glides every 10 s, the data refreshes every minute while the page is in view ──
    const ro = new ResizeObserver(() => { const w = Math.round(mainBox.clientWidth); if (D && Math.abs(w - lastW) > 1) { intro = false; draw(); } });
    ro.observe(mainBox);
    wireBrush();
    wireMain();
    nowTimer = setInterval(() => { if (!document.hidden) moveNow(); }, 10000);
    timer = setInterval(() => { if (!document.hidden && !busy) load(false); }, 60000);
    load(true);
    return {
      reload: () => load(true),
      destroy() { clearInterval(timer); clearInterval(nowTimer); ro.disconnect(); barRo.disconnect(); hideTip(); if (play) play.destroy(); },
    };
  }

  GF.statsView = { mount };
})();
