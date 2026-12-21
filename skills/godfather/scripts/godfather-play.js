// godfather-play.js — Stats' Play (#42): the range played back on a stage. Served at /play.js and loaded the first time
// Play is pressed in the Stats view (godfather-stats.js), in both views.
//
// 
//
//   stage     one platform with an area per state: Inbox, Planning, Your call, Up next, Running on each account, Parked,
//             Done. A task stands in the area of its state at the clock's time, piled from the platform up in the order
//             it got there. When the clock reaches its birth it drops in from the top and lands with a squash; a move is
//             a hop; reaching Done bursts; a parked task wears a question mark; your approval or answer pops a tick; a
//             dropped task falls off the platform. Tasks already there when the range starts drop in as it opens.
//   header    the clock, and counters that run with it: created, done, hours of work (time running, every task summed)
//   controls  play / pause, 1× 2× 4× (24 hours in a minute at 1×, 3 days in 1½, a week in 2), a scrubber over the
//             range's activity (off-hours shaded, each finish ticked); a feed of the last few things that happened
//   end       the totals, Play again, Close. Esc or Close leaves Play; Stats stays open.
//
// Data: the /api/stats the Stats view already holds (each task's spans, the account each running span names, approval
// markers); nothing else is fetched. Plain DOM and the Web Animations API, no library. It draws only while it plays:
// a frame loop runs from Play to Pause, the end or Close; every animation is finite. prefers-reduced-motion is the calm
// version: the same places and counters, tasks fade where they go, no drop, hop, burst, fall or pop.
(function () {
  const { h } = GF;
  const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

  const CSS = `
.gf-stats-dlg { --pl-slab: #e2dfd7; --pl-slab-top: #f0eee8; --pl-slab-ink: #5f625f; --pl-glow: rgba(46, 148, 102, .22); }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .gf-stats-dlg { --pl-slab: #25272c; --pl-slab-top: #30333a; --pl-slab-ink: #a3a7ae; --pl-glow: rgba(51, 168, 116, .28); } }
:root[data-theme="dark"] .gf-stats-dlg { --pl-slab: #25272c; --pl-slab-top: #30333a; --pl-slab-ink: #a3a7ae; --pl-glow: rgba(51, 168, 116, .28); }
.gf-stats-dlg.pl-on .st-scroll { visibility: hidden; }
.pl { position: fixed; inset: 0; z-index: 20; display: grid; grid-template-rows: auto minmax(0, 1fr) auto; background: var(--bg, #f6f5f2); color: var(--st-ink);
  font: 14px/1.35 system-ui, -apple-system, "Segoe UI", sans-serif; overflow: hidden; outline: none;
  padding: env(safe-area-inset-top, 0) env(safe-area-inset-right, 0) env(safe-area-inset-bottom, 0) env(safe-area-inset-left, 0); }
.pl[hidden], .pl [hidden] { display: none !important; }
.pl button { font: inherit; }
.pl-top { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr) auto; grid-template-areas: "title clock counts close"; align-items: center; gap: 8px 14px; padding: 12px 16px 4px; }
.pl-title { grid-area: title; display: flex; align-items: center; gap: 10px; min-width: 0; flex-wrap: wrap; }
.pl-title h2 { margin: 0; font-size: 18px; letter-spacing: -.01em; display: flex; align-items: center; gap: 7px; }
.pl-title h2 svg { width: 16px; height: 16px; fill: var(--st-run); }
.pl-clock { grid-area: clock; text-align: center; font-variant-numeric: tabular-nums; line-height: 1.1; }
.pl-clock .d { font-size: 12px; color: var(--st-muted); letter-spacing: .02em; white-space: nowrap; }
.pl-clock .t { font: 600 30px/1.05 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; letter-spacing: -.03em; white-space: nowrap; }
.pl-counts { grid-area: counts; justify-self: end; display: grid; grid-template-columns: repeat(3, auto); gap: 6px; min-width: 0; }
.pl-count { background: var(--st-surface); border: 1px solid var(--st-line); border-radius: 10px; padding: 4px 11px 5px; min-width: 0; }
.pl-count .k { font-size: 11px; color: var(--st-muted); white-space: nowrap; }
.pl-count .k .s { display: none; }
.pl-count .v { font: 600 21px/1.15 system-ui, -apple-system, "Segoe UI", sans-serif; font-variant-numeric: tabular-nums; white-space: nowrap; transform-origin: 0 60%; }
.pl-count.done .v { color: var(--st-run); }
.pl-close { grid-area: close; width: 36px; height: 36px; border-radius: 50%; border: 1px solid var(--st-line); background: var(--st-surface); color: var(--st-ink);
  font-size: 20px; line-height: 1; cursor: pointer; display: grid; place-items: center; padding: 0; }
.pl-close:hover { border-color: var(--st-muted); }
.pl-stage { position: relative; margin: 6px 16px 0; min-height: 0; }
.pl-zones { position: absolute; inset: 0; display: grid; grid-template-columns: var(--pl-cols, repeat(8, minmax(0, 1fr))); grid-auto-rows: minmax(0, 1fr); column-gap: 0; row-gap: 14px; }
.pl-zone { position: relative; display: flex; flex-direction: column; min-width: 0; min-height: 0; --zc: var(--st-ink); }
.pl-zone[data-you] { --zc: var(--st-parked); }
.pl-pile { flex: 1 1 auto; min-height: 0; margin: 0 3px; border-radius: 12px 12px 0 0;
  background: linear-gradient(to top, color-mix(in oklab, var(--zc) 7%, transparent), transparent 55%); }
.pl-zone[data-you] .pl-pile { background: linear-gradient(to top, color-mix(in oklab, var(--zc) 10%, transparent), transparent 60%); }
.pl-pad { position: relative; flex: 0 0 auto; height: 40px; box-sizing: border-box; background: var(--pl-slab); border-top: 5px solid var(--pl-slab-top);
  display: flex; align-items: center; justify-content: center; gap: 5px; padding: 0 6px; color: var(--pl-slab-ink); font-size: 12px;
  box-shadow: 0 10px 14px -10px rgba(0, 0, 0, .35); }
.pl-zone + .pl-zone .pl-pad::before { content: ''; position: absolute; left: 0; top: 6px; bottom: 6px; border-left: 1px solid color-mix(in oklab, var(--pl-slab-ink) 22%, transparent); }
.pl-zone.first .pl-pad { border-radius: 0 0 0 10px; } .pl-zone.last .pl-pad { border-radius: 0 0 10px 0; }
.pl-zone-name { font-weight: 600; letter-spacing: .02em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
.pl-zone[data-you] .pl-zone-name, .pl-zone[data-you] .pl-n { color: var(--st-parked); }
.pl-zone[data-acct] .pl-zone-name, .pl-zone[data-acct] .pl-n { color: var(--zc); }
.pl-zone[data-zone="done"] .pl-zone-name, .pl-zone[data-zone="done"] .pl-n { color: var(--st-run); }
.pl-n { font-variant-numeric: tabular-nums; opacity: .8; }
.pl-layer { position: absolute; inset: 0; pointer-events: none; z-index: 2; }
.pl-blk { position: absolute; left: 0; top: 0; width: var(--s, 28px); height: var(--s, 28px); box-sizing: border-box; border-radius: calc(var(--s, 28px) * .24);
  background: var(--bc, var(--st-ready)); color: var(--bt, #fff); display: grid; place-items: center; pointer-events: auto; cursor: default; user-select: none;
  font: 600 calc(var(--s, 28px) * .38)/1 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; letter-spacing: -.03em;
  box-shadow: inset 0 calc(var(--s, 28px) * -.13) 0 rgba(0, 0, 0, .2), inset 0 1px 0 rgba(255, 255, 255, .25), 0 1px 2px rgba(0, 0, 0, .18);
  transform-origin: 50% 100%; will-change: transform; }
.pl-blk.tiny { font-size: 0; }
.pl-blk[data-zone="inbox"] { --bc: var(--st-inbox); --bt: var(--st-ink); } .pl-blk[data-zone="planning"] { --bc: var(--st-plan); }
.pl-blk[data-zone="plan_ready"] { --bc: var(--st-planready); } .pl-blk[data-zone="ready"] { --bc: var(--st-ready); }
.pl-blk[data-zone="parked"] { --bc: var(--st-parked); } .pl-blk[data-zone="gone"] { --bc: var(--st-done); --bt: var(--st-ink); }
.pl-blk[data-zone="done"] { --bc: color-mix(in oklab, var(--st-run) 26%, var(--st-surface)); --bt: color-mix(in oklab, var(--st-run) 70%, var(--st-ink)); }
.pl-q { position: absolute; top: -6px; right: -6px; width: 14px; height: 14px; border-radius: 50%; background: var(--st-surface); color: var(--st-parked);
  font: 700 10px/14px system-ui, sans-serif; text-align: center; box-shadow: 0 0 0 1.5px var(--st-parked); letter-spacing: 0; }
.pl-blk.tiny .pl-q { top: -4px; right: -4px; width: 9px; height: 9px; font-size: 0; }
.pl-burst { position: absolute; width: 0; height: 0; pointer-events: none; z-index: 3; }
.pl-burst i { position: absolute; left: -3px; top: -3px; width: 6px; height: 6px; border-radius: 2px; opacity: 0; background: var(--c, var(--st-run)); }
.pl-burst b { position: absolute; left: -14px; top: -14px; width: 28px; height: 28px; border-radius: 50%; border: 2px solid var(--st-run); opacity: 0; box-sizing: border-box; }
.pl-ok { position: absolute; width: 16px; height: 16px; margin-left: -8px; border-radius: 50%; background: var(--st-run); color: #fff; font: 700 11px/16px system-ui, sans-serif;
  text-align: center; pointer-events: none; z-index: 3; opacity: 0; }
.pl-feed { position: absolute; left: 6px; top: 0; z-index: 1; margin: 0; padding: 0; list-style: none; max-width: min(460px, 62%); pointer-events: none; }
.pl-feed li { display: flex; align-items: baseline; gap: 7px; font-size: 12.5px; line-height: 1.5; white-space: nowrap; overflow: hidden; color: var(--st-ink); }
.pl-feed li:nth-child(2) { opacity: .72; } .pl-feed li:nth-child(3) { opacity: .5; } .pl-feed li:nth-child(4) { opacity: .3; }
.pl-feed time { font: 500 11.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; color: var(--st-muted); flex: none; }
.pl-feed i { flex: none; width: 8px; height: 8px; border-radius: 2px; background: var(--fc, var(--st-muted)); align-self: center; }
.pl-feed .tt { color: var(--st-muted); overflow: hidden; text-overflow: ellipsis; min-width: 0; }
.pl-feed li.in { animation: pl-in .32s cubic-bezier(.2, .8, .2, 1) both; }
@keyframes pl-in { from { transform: translateY(-7px); opacity: 0; } }
.pl-tip { position: absolute; z-index: 4; max-width: min(300px, calc(100% - 12px)); background: var(--st-surface); color: var(--st-ink); border: 1px solid var(--st-line);
  border-radius: 10px; box-shadow: 0 6px 20px rgba(0, 0, 0, .16); padding: 7px 10px; font-size: 12.5px; line-height: 1.4; pointer-events: none; }
.pl-tip[hidden] { display: none; }
.pl-tip b { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-weight: 600; }
.pl-tip span { display: block; color: var(--st-muted); font-size: 11.5px; }
.pl-end { position: absolute; left: 50%; top: 42%; transform: translate(-50%, -50%); z-index: 5; width: max-content; max-width: calc(100% - 24px); box-sizing: border-box;
  background: var(--st-surface); border: 1px solid var(--st-line); border-radius: 16px; box-shadow: 0 16px 50px rgba(0, 0, 0, .18); padding: 18px 24px 16px; text-align: center; }
.pl-end[hidden] { display: none; }
.pl-end h3 { margin: 0 0 6px; font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: var(--st-muted); font-weight: 600; }
.pl-end .n { display: flex; flex-wrap: wrap; justify-content: center; gap: 4px 18px; font-size: 15px; color: var(--st-muted); }
.pl-end .n b { display: block; font-size: 30px; line-height: 1.1; color: var(--st-ink); letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
.pl-end .n .done b { color: var(--st-run); }
.pl-end .sub { margin: 8px 0 0; font-size: 12.5px; color: var(--st-muted); }
.pl-end .row { display: flex; gap: 8px; justify-content: center; margin-top: 14px; }
.pl-end.in { animation: pl-pop .45s cubic-bezier(.2, .9, .3, 1.2) both; }
@keyframes pl-pop { from { transform: translate(-50%, -46%) scale(.94); opacity: 0; } }
.pl-ctl { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; padding: 12px 16px 14px; }
.pl-toggle { flex: none; width: 46px; height: 46px; border-radius: 50%; border: 0; background: var(--st-ink); color: var(--st-surface); cursor: pointer;
  display: grid; place-items: center; padding: 0; box-shadow: 0 2px 8px rgba(0, 0, 0, .16); }
.pl-toggle svg { width: 18px; height: 18px; fill: currentColor; }
.pl-toggle:focus-visible, .pl-close:focus-visible, .pl-ctl .st-range button:focus-visible, .pl-end button:focus-visible { outline: 2px solid var(--st-data); outline-offset: 2px; }
.pl-trackbox { flex: 1 1 240px; min-width: 0; }
.pl-track { position: relative; height: 38px; border-radius: 8px; background: var(--st-surface); border: 1px solid var(--st-line); overflow: hidden; }
.pl-track svg { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
.pl-scrub { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; background: transparent; -webkit-appearance: none; appearance: none; cursor: pointer; touch-action: none; }
.pl-scrub::-webkit-slider-runnable-track { height: 100%; background: transparent; }
.pl-scrub::-webkit-slider-thumb { -webkit-appearance: none; appearance: none; width: 4px; height: 38px; border-radius: 2px; background: var(--st-ink); box-shadow: 0 0 0 2px var(--st-surface); }
.pl-scrub::-moz-range-track { height: 100%; background: transparent; }
.pl-scrub::-moz-range-thumb { width: 4px; height: 36px; border: 0; border-radius: 2px; background: var(--st-ink); box-shadow: 0 0 0 2px var(--st-surface); }
.pl-scrub:focus-visible { outline: 2px solid var(--st-data); outline-offset: 2px; }
.pl-tlabels { display: flex; justify-content: space-between; gap: 8px; font-size: 11px; color: var(--st-muted); margin-top: 3px; font-variant-numeric: tabular-nums; }
.pl-loading .pl-layer, .pl-loading .pl-feed { opacity: .35; transition: opacity .2s; }
@media (max-width: 760px) {
  .pl-top { grid-template-columns: auto minmax(0, 1fr) auto; grid-template-areas: "title title close" "clock counts counts"; padding: 10px 16px 2px; }
  .pl-clock { text-align: left; } .pl-clock .t { font-size: 24px; }
  .pl-count { padding: 3px 8px 4px; } .pl-count .v { font-size: 16px; }
  .pl-count .k .l { display: none; } .pl-count .k .s { display: inline; }
}
@media (max-width: 560px) and (orientation: portrait) {
  .pl-zones { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .pl-zone.c0 .pl-pad { border-radius: 0 0 0 10px; } .pl-zone.c3 .pl-pad { border-radius: 0 0 10px 0; }
  .pl-zone.c0 .pl-pad::before { display: none; }
  .pl-pad { height: 32px; font-size: 10.5px; } .pl-n { display: none; }
  .pl-feed { max-width: 100%; } .pl-feed li:nth-child(n+3) { display: none; }
  .pl-ctl { gap: 8px 10px; }
}
@media (max-width: 760px) { .pl-zone-name { font-size: 0; } .pl-zone-name::after { content: attr(data-short); font-size: 11px; } }
@media (max-height: 520px) and (orientation: landscape) {
  .pl-top { grid-template-columns: auto auto minmax(0, 1fr) auto; grid-template-areas: "title clock counts close"; padding: 6px 16px 0; }
  .pl-title h2 { display: none; } .pl-clock { text-align: left; } .pl-clock .d { font-size: 10.5px; } .pl-clock .t { font-size: 20px; }
  .pl-count { padding: 2px 8px 3px; } .pl-count .v { font-size: 15px; } .pl-count .k { font-size: 10px; }
  .pl-close { width: 32px; height: 32px; }
  .pl-stage { margin-top: 2px; } .pl-pad { height: 28px; border-top-width: 4px; font-size: 10.5px; } .pl-n { display: none; }
  .pl-feed li:nth-child(n+3) { display: none; }
  .pl-ctl { padding: 6px 16px 8px; flex-wrap: nowrap; } .pl-toggle { width: 38px; height: 38px; } .pl-track { height: 30px; } .pl-scrub::-webkit-slider-thumb { height: 30px; }
  .pl-tlabels { display: none; }
}
@media (prefers-reduced-motion: reduce) { .pl *, .pl *::before, .pl *::after { animation: none !important; transition: none !important; } }`;

  // ── words and numbers ──
  const dur = (sec) => { sec = Math.max(0, Math.round(sec || 0)); if (sec < 60) return sec ? '<1m' : '0m'; let m = Math.floor(sec / 60); if (m < 60) return m + 'm';
    let hh = Math.floor(m / 60); m %= 60; if (hh < 100) return hh + 'h ' + String(m).padStart(2, '0') + 'm'; return hh + 'h'; };
  const hm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  const day = (ts) => new Date(ts * 1000).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
  const acctVar = (n) => n === 'main' ? 'var(--st-am)' : n === 'second' ? 'var(--st-as)' : `var(--a-${String(n).replace(/[^\w-]/g, '')}, var(--st-muted))`;
  const zoneColour = (z) => z && z.startsWith('run-') ? acctVar(z.slice(4)) : ({ inbox: 'var(--st-ready)', planning: 'var(--st-plan)', plan_ready: 'var(--st-planready)',
    ready: 'var(--st-ready)', parked: 'var(--st-parked)', done: 'var(--st-run)', gone: 'var(--st-muted)' })[z] || 'var(--st-muted)';
  const RANGE_WORDS = { '24h': 'the last 24 hours', '3d': 'the last 3 days', '7d': 'the last week' };
  const PLAY_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.6v10.8c0 .5.5.8.9.5l8.4-5.4a.6.6 0 0 0 0-1L4.9 2.1c-.4-.3-.9 0-.9.5z"/></svg>';
  const PAUSE_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="3.5" y="2.5" width="3.2" height="11" rx="1"/><rect x="9.3" y="2.5" width="3.2" height="11" rx="1"/></svg>';
  const AGAIN_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.5a5.5 5.5 0 1 0 5.4 6.6.9.9 0 0 0-1.8-.3A3.7 3.7 0 1 1 8 4.3c1 0 1.9.4 2.6 1.1L9.3 6.7h4V2.7L11.9 4A5.5 5.5 0 0 0 8 2.5z"/></svg>';
  const NS = 'http://www.w3.org/2000/svg';
  const svg = (tag, attrs) => { const el = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); return el; };
  const tf = (x, y, extra) => `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)${extra ? ' ' + extra : ''}`;

  function open(host, opts = {}) {
    if (!document.getElementById('gf-play-css')) document.head.append(h('style', { id: 'gf-play-css' }, CSS));
    let RD = null, range = opts.range || '24h', tasks = [], events = [], zones = [], t = 0, tPrev = 0, playing = false, raf = 0, last = 0, speed = 1;
    let pending = null, ended = false, feedIdx = -2, rects = {}, B = 28, lastDone = 0, tipTimer = 0, escAt = 0, shown = false;
    const blocks = new Map();
    const zoneEls = {};

    // ── the page ──
    const rangeBox = h('div', { class: 'st-range pl-range', role: 'group', 'aria-label': 'Time range' });
    const clockD = h('div', { class: 'd' }), clockT = h('div', { class: 't' });
    const nCreated = h('div', { class: 'v pl-n-created' }, '0'), nDone = h('div', { class: 'v pl-n-done' }, '0'), nWork = h('div', { class: 'v pl-n-work', 'data-sec': '0' }, '0m');
    const tile = (cls, long, short, v) => h('div', { class: 'pl-count ' + cls }, h('div', { class: 'k' }, h('span', { class: 'l' }, long), h('span', { class: 's' }, short)), v);
    const closeBtn = h('button', { class: 'pl-close', type: 'button', 'aria-label': 'Close Play', title: 'Close (Esc)', onclick: () => close() }, '×');
    const title = h('h2', {}, '');
    title.innerHTML = PLAY_ICON; title.append('Play');
    const top = h('header', { class: 'pl-top' }, h('div', { class: 'pl-title' }, title, rangeBox), h('div', { class: 'pl-clock' }, clockD, clockT),
      h('div', { class: 'pl-counts' }, tile('created', 'Created', 'Created', nCreated), tile('done', 'Done', 'Done', nDone), tile('work', 'Hours of work', 'Work', nWork)), closeBtn);
    const zonesBox = h('div', { class: 'pl-zones' });
    const layer = h('div', { class: 'pl-layer' });
    const feed = h('ol', { class: 'pl-feed', 'aria-label': 'What happened last' });
    const tip = h('div', { class: 'pl-tip', hidden: true });
    const endCard = h('div', { class: 'pl-end', hidden: true, role: 'status' });
    const stage = h('div', { class: 'pl-stage' }, zonesBox, feed, layer, tip, endCard);
    const toggle = h('button', { class: 'pl-toggle', type: 'button', 'aria-pressed': 'false', 'aria-label': 'Play' });
    const speedBox = h('div', { class: 'st-range pl-speed', role: 'group', 'aria-label': 'Speed' },
      [1, 2, 4].map(n => h('button', { type: 'button', 'data-speed': n, 'aria-pressed': String(n === speed), onclick: () => setSpeed(n) }, n + '×')));
    const trackSvg = svg('svg', { viewBox: '0 0 1000 40', preserveAspectRatio: 'none', 'aria-hidden': 'true' });
    const progress = svg('rect', { x: 0, y: 0, width: 0, height: 40, fill: 'var(--st-data)', opacity: '.1' });
    const scrub = h('input', { type: 'range', class: 'pl-scrub', 'aria-label': 'Time in the range', step: '1' });
    const tStart = h('span'), tEnd = h('span');
    const ctl = h('footer', { class: 'pl-ctl' }, toggle, speedBox, h('div', { class: 'pl-trackbox' }, h('div', { class: 'pl-track' }, trackSvg, scrub), h('div', { class: 'pl-tlabels' }, tStart, tEnd)));
    const root = h('section', { class: 'pl', role: 'region', 'aria-label': 'Play: the range played back', tabindex: '-1', hidden: true }, top, stage, ctl);
    host.append(root);

    // ── the data: each task's places in order (merged by area), its birth, its running time, your approvals ──
    function prep(D) {
      const accts = (D.accounts || []).map(a => a.name);
      if (!accts.length) accts.push('main');
      const runKey = (a) => 'run-' + (accts.includes(a) ? a : accts[0]);
      const zoneOf = (sp) => sp.state === 'running' ? runKey(sp.account) : sp.state === 'dropped' ? 'gone' : sp.state === 'done_check' ? 'plan_ready' : sp.state;  // #374: Done? stands in Your call
      zones = [['inbox', 'Inbox', 'Inbox'], ['planning', 'Planning', 'Plan'], ['plan_ready', 'Your call', 'Yours', 'you'], ['ready', 'Up next', 'Next'],
        ...accts.map(a => ['run-' + a, 'Running · ' + a, 'Run · ' + a, null, a]), ['parked', 'Parked', 'Parked', 'you'], ['done', 'Done', 'Done']]
        .map(([key, name, short, you, acct]) => ({ key, name, short, you: !!you, acct, fr: key === 'done' ? 1.45 : acct ? 1.15 : key === 'ready' ? 1.1 : 1 }));
      const known = new Set(zones.map(z => z.key));
      const out = [];
      for (const tk of D.tasks || []) {
        const segs = [];
        for (const sp of tk.spans || []) {
          let z = zoneOf(sp);
          if (!known.has(z) && z !== 'gone') z = 'ready';
          const L = segs[segs.length - 1];
          if (L && L.zone === z) L.end = Math.max(L.end, sp.end);
          else segs.push({ zone: z, start: sp.start, end: sp.end });
        }
        if (!segs.length) continue;
        out.push({ id: tk.id, title: tk.title || '', born: tk.created > D.since + 1 ? tk.created : null, segs, z: null, enter: 0,
          runs: (tk.spans || []).filter(s => s.state === 'running' && s.end > s.start).map(s => [s.start, s.end, runKey(s.account).slice(4)]),
          approvals: (tk.markers || []).filter(m => m.kind === 'approval').map(m => m.at).sort((a, b) => a - b) });
      }
      out.sort((a, b) => (a.born ?? D.since) - (b.born ?? D.since) || a.id - b.id);
      const ev = [];
      const byId = new Map(out.map(x => [x.id, x]));
      for (const T of out) {
        if (T.born != null) ev.push({ at: T.born, id: T.id, born: true, to: T.segs[0].zone });
        for (let i = 1; i < T.segs.length; i++) ev.push({ at: T.segs[i].start, id: T.id, from: T.segs[i - 1].zone, to: T.segs[i].zone });
      }
      ev.sort((a, b) => a.at - b.at || a.id - b.id);
      return { since: D.since, until: D.until, tasks: out, events: ev, byId, off: D.off_hours || [] };
    }
    // where a task stands at ts: null before its birth, else the area of the last place it reached (and since when)
    function placeAt(T, ts) {
      if (T.born != null && ts < T.born) return null;
      let z = T.segs[0].zone, enter = T.born ?? T.segs[0].start;
      for (const sg of T.segs) { if (sg.start <= ts) { if (sg.zone !== z) enter = sg.start; z = sg.zone; } else break; }
      return { z, enter };
    }

    // ── the stage: areas from the data, measured; each task's block placed on its area's pile ──
    function buildZones() {
      zonesBox.style.setProperty('--pl-cols', zones.map(z => `minmax(0, ${z.fr}fr)`).join(' '));
      zonesBox.replaceChildren(...zones.map((z, i) => {
        const n = h('span', { class: 'pl-n' }, '');
        const pile = h('div', { class: 'pl-pile' });
        const el = h('div', { class: `pl-zone c${i % 4}` + (i === 0 ? ' first' : '') + (i === zones.length - 1 ? ' last' : ''), 'data-zone': z.key,
          'data-you': z.you ? '' : null, 'data-acct': z.acct || null, style: z.acct ? `--zc:${acctVar(z.acct)}` : null },
          pile, h('div', { class: 'pl-pad' }, h('span', { class: 'pl-zone-name', 'data-short': z.short }, z.name), n));
        zoneEls[z.key] = { el, pile, n };
        return el;
      }));
    }
    function measure() {
      const sr = stage.getBoundingClientRect();
      for (const z of zones) {
        const r = zoneEls[z.key].pile.getBoundingClientRect();
        rects[z.key] = { x: r.left - sr.left, y: r.top - sr.top, w: r.width, h: r.height };
      }
      const narrow = Math.min(...zones.map(z => rects[z.key].w));
      B = Math.max(14, Math.min(50, Math.floor((narrow - 12) / 2.5), Math.floor(sr.height / 7)));
      rects.H = sr.height; rects.y0 = sr.top - root.getBoundingClientRect().top;
    }
    function fit(n, r) {
      for (let s = B; ; s--) {
        const g = Math.max(2, Math.round(s * .2));
        const per = Math.max(1, Math.floor((r.w - 10 + g) / (s + g)));
        const rows = Math.max(1, Math.floor((r.h - 8 + g) / (s + g)));
        if (per * rows >= n || s <= 8) return { s, g, per };
      }
    }
    function blockOf(T) {
      let b = blocks.get(T.id);
      if (!b) {
        const el = h('div', { class: 'pl-blk', 'data-id': T.id, hidden: true, title: `#${T.id} ${T.title}` }, String(T.id));
        el.addEventListener('click', () => showTip(T, b));
        layer.append(el);
        b = { el, zone: null, x: 0, y: 0, s: 0 };
        blocks.set(T.id, b);
      }
      return b;
    }
    const moving = (b) => b.el.getAnimations().some(a => a.playState === 'running' || a.playState === 'pending');
    const fromTf = (b) => moving(b) ? getComputedStyle(b.el).transform : tf(b.x, b.y);
    function settle(b) { for (const a of b.el.getAnimations()) a.cancel(); }
    function place(b, x, y) { b.x = x; b.y = y; b.el.style.transform = tf(x, y); }

    // mode: 'play' (the clock running: drops, hops, bursts, falls), 'jump' (scrubbed: slides and fades), 'intro' (opening:
    // the tasks already there drop in), 'still' (a resize, new data: no motion)
    function update(mode) {
      if (!RD) return;
      const calm = reduced();
      const by = new Map(zones.map(z => [z.key, []]));
      for (const T of tasks) {
        const p = placeAt(T, t);
        T.z = p ? p.z : null; T.enter = p ? p.enter : 0;
        if (p && by.has(p.z)) by.get(p.z).push(T);
      }
      let order = 0;
      for (const z of zones) {
        const list = by.get(z.key), r = rects[z.key];
        zoneEls[z.key].n.textContent = list.length ? String(list.length) : '';
        if (!r) continue;
        list.sort((a, b) => a.enter - b.enter || a.id - b.id);
        const { s, g, per } = fit(list.length, r);
        list.forEach((T, i) => {
          const row = Math.floor(i / per), inRow = Math.min(per, list.length - row * per), col = i % per;
          const x = r.x + (r.w - (inRow * (s + g) - g)) / 2 + col * (s + g), y = r.y + r.h - 3 - (row + 1) * s - row * g;
          T.slot = { x, y, s }; T.order = order++;
        });
      }
      for (const T of tasks) {
        const b = blockOf(T), was = b.zone, z = T.z;
        if (!z) { if (was) { settle(b); b.el.hidden = true; b.zone = null; } continue; }
        if (z === 'gone') {
          if (was && was !== 'gone' && !b.el.hidden) {
            b.zone = 'gone'; b.el.dataset.zone = 'gone'; b.el.querySelector('.pl-q')?.remove();
            if (mode === 'play' && !calm) fall(b);
            else { settle(b); b.el.hidden = true; }
          } else { b.zone = 'gone'; b.el.hidden = true; }
          continue;
        }
        const { x, y, s } = T.slot;
        if (b.s !== s) { b.s = s; b.el.style.setProperty('--s', s + 'px'); b.el.classList.toggle('tiny', s < 15); }
        if (b.el.dataset.zone !== z) {  // its colour and badge follow its area (written only when it changes)
          b.el.dataset.zone = z;
          if (z.startsWith('run-')) b.el.style.setProperty('--bc', acctVar(z.slice(4))); else b.el.style.removeProperty('--bc');
          const q = b.el.querySelector('.pl-q');
          if (z === 'parked' && !q) b.el.append(h('span', { class: 'pl-q', 'aria-hidden': 'true' }, '?'));
          else if (z !== 'parked' && q) q.remove();
        }
        if (!was || was === 'gone') {  // it appears
          const wasHidden = b.el.hidden;
          b.el.hidden = false; b.zone = z;
          const born = T.born != null && T.born > tPrev - 1 && T.born <= t;
          settle(b); place(b, x, y);
          if (calm) { if (mode !== 'still') b.el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 260, id: 'fade' }); }
          else if ((mode === 'play' && born) || mode === 'intro') drop(b, x, y, s, mode === 'intro' ? Math.min(900, T.order * 28) : 0);
          else if (mode !== 'still' && wasHidden) b.el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220, id: 'fade' });
          continue;
        }
        if (was !== z) {  // it moves to another area
          b.zone = z;
          if (calm) { settle(b); place(b, x, y); if (mode !== 'still') b.el.animate([{ opacity: .25 }, { opacity: 1 }], { duration: 260, id: 'fade' }); }
          else if (mode === 'play') hop(b, x, y, z === 'done');
          else if (mode === 'jump') slide(b, x, y);
          else { settle(b); place(b, x, y); }
          continue;
        }
        if (Math.abs(b.x - x) > .5 || Math.abs(b.y - y) > .5) {  // the pile shifted
          if (!calm && (mode === 'play' || mode === 'jump')) slide(b, x, y);
          else if (!moving(b)) place(b, x, y);
          else { b.x = x; b.y = y; b.el.style.transform = tf(x, y); }
        }
      }
      if (mode === 'play' && !calm) ticks();
      counters(mode === 'play' && !calm);
      drawFeed(mode === 'play' && !calm);
      clockD.textContent = day(t); clockT.textContent = hm(t);
      if (Number(scrub.value) !== Math.round(t)) scrub.value = String(Math.round(t));
      progress.setAttribute('width', String(Math.max(0, 1000 * (t - RD.since) / (RD.until - RD.since || 1)).toFixed(1)));
    }

    // ── the motion: every animation finite, named (tests read the names) ──
    function drop(b, x, y, s, delay) {
      settle(b);
      const fromY = -s - 12 - (rects.y0 || 0), d = y - fromY;
      const time = Math.min(900, 420 + d * .45);
      b.el.animate([
        { transform: tf(x, fromY), opacity: 0, easing: 'cubic-bezier(.5, 0, .95, .5)' },
        { transform: tf(x, fromY + d * .15), opacity: 1, offset: .12, easing: 'cubic-bezier(.5, 0, .95, .5)' },
        { transform: tf(x, y, 'scale(1.18, .78)'), offset: .72, easing: 'cubic-bezier(.2, .7, .4, 1)' },
        { transform: tf(x, y - s * .28, 'scale(.95, 1.06)'), offset: .86, easing: 'cubic-bezier(.5, 0, .7, .4)' },
        { transform: tf(x, y) }], { duration: time, delay, fill: 'backwards', id: 'drop' });
    }
    function hop(b, x, y, toDone) {
      const from = fromTf(b), x0 = b.x, y0 = b.y;
      settle(b); place(b, x, y);
      const lift = Math.min(170, 46 + Math.abs(x - x0) * .16), top = Math.min(y0, y) - lift;
      b.el.animate([
        { transform: from, easing: 'cubic-bezier(.2, .6, .4, 1)' },
        { transform: tf((x0 + x) / 2, top, 'scale(1.08)'), offset: .46, easing: 'cubic-bezier(.6, 0, .8, .4)' },
        { transform: tf(x, y, 'scale(1.14, .84)'), offset: .86, easing: 'ease-out' },
        { transform: tf(x, y) }], { duration: 640, id: 'hop' });
      if (toDone) burst(x + b.s / 2, y + b.s / 2, 540);
    }
    function slide(b, x, y) {
      const from = fromTf(b);
      settle(b); place(b, x, y);
      b.el.animate([{ transform: from }, { transform: tf(x, y) }], { duration: 300, easing: 'cubic-bezier(.2, .7, .3, 1)', id: 'slide' });
    }
    function fall(b) {
      const from = fromTf(b), x = b.x, y = b.y;
      settle(b);
      const a = b.el.animate([
        { transform: from, opacity: 1, easing: 'cubic-bezier(.2, .6, .4, 1)' },
        { transform: tf(x + 10, y - 26, 'rotate(-10deg)'), opacity: 1, offset: .22, easing: 'cubic-bezier(.55, 0, 1, .45)' },
        { transform: tf(x + 46, rects.H + 90, 'rotate(70deg)'), opacity: 0 }], { duration: 950, id: 'fall', fill: 'forwards' });
      a.finished.then(() => { if (b.zone === 'gone') { b.el.hidden = true; a.cancel(); } }, () => {});
    }
    const BURST_COLOURS = ['var(--st-run)', 'var(--st-am)', 'var(--st-as)', 'var(--st-planready)', 'var(--st-run)'];
    function burst(cx, cy, delay) {
      const el = h('div', { class: 'pl-burst', style: `left:${cx.toFixed(1)}px;top:${cy.toFixed(1)}px` });
      const ring = h('b');
      el.append(ring);
      const n = 10, all = [];
      all.push(ring.animate([{ transform: 'scale(.3)', opacity: .9 }, { transform: 'scale(2.1)', opacity: 0 }], { duration: 560, delay, easing: 'cubic-bezier(.2, .7, .3, 1)', id: 'burst' }));
      for (let i = 0; i < n; i++) {
        const ang = (i / n) * Math.PI * 2 + Math.random() * .4, dist = 22 + Math.random() * 18;
        const dot = h('i', { style: `--c:${BURST_COLOURS[i % BURST_COLOURS.length]}` });
        el.append(dot);
        all.push(dot.animate([{ transform: 'translate(0, 0) rotate(0deg) scale(1)', opacity: 1 },
          { transform: `translate(${(Math.cos(ang) * dist).toFixed(1)}px, ${(Math.sin(ang) * dist - 8).toFixed(1)}px) rotate(${Math.round(Math.random() * 180)}deg) scale(.4)`, opacity: 0 }],
          { duration: 620, delay, easing: 'cubic-bezier(.15, .7, .3, 1)', id: 'burst' }));
      }
      layer.append(el);
      Promise.all(all.map(a => a.finished)).then(() => el.remove(), () => el.remove());
    }
    function okPop(b) {
      const el = h('div', { class: 'pl-ok', style: `left:${(b.x + b.s / 2).toFixed(1)}px;top:${(b.y - 18).toFixed(1)}px`, 'aria-hidden': 'true' }, '✓');
      layer.append(el);
      el.animate([{ transform: 'translateY(6px) scale(.6)', opacity: 0 }, { transform: 'translateY(0) scale(1)', opacity: 1, offset: .25 }, { transform: 'translateY(-14px)', opacity: 0 }],
        { duration: 900, easing: 'ease-out', id: 'ok' }).finished.then(() => el.remove(), () => el.remove());
    }
    // your approvals and answers as the clock passes them: a tick over the task
    function ticks() {
      for (const T of tasks) for (const a of T.approvals) if (a > tPrev && a <= t) { const b = blocks.get(T.id); if (b && !b.el.hidden) okPop(b); }
    }

    // ── counters, the feed, the track ──
    function counters(pop) {
      let created = 0, done = 0, work = 0;
      const per = {};
      for (const T of tasks) {
        if (T.born != null && T.born <= t) created++;
        if (T.z === 'done') done++;
        for (const [a, e, acct] of T.runs) if (a < t) { const w = Math.min(t, e) - a; work += w; per[acct] = (per[acct] || 0) + w; }
      }
      if (nCreated.textContent !== String(created)) nCreated.textContent = String(created);
      if (nDone.textContent !== String(done)) {
        nDone.textContent = String(done);
        if (pop && done > lastDone) nDone.animate([{ transform: 'scale(1)' }, { transform: 'scale(1.35)', offset: .3 }, { transform: 'scale(1)' }], { duration: 420, easing: 'ease-out', id: 'pop' });
      }
      lastDone = done;
      const w = dur(work);
      if (nWork.textContent !== w) nWork.textContent = w;
      nWork.dataset.sec = String(Math.round(work));
      return { created, done, work, per };
    }
    function phrase(e) {
      const z = e.to, f = e.from || '';
      if (e.born) return 'added';
      if (z === 'planning') return 'being planned';
      if (z === 'plan_ready') return 'plan ready for you';
      if (z === 'ready') return f === 'plan_ready' ? 'you approved it' : f === 'parked' ? 'answered, back in line' : f.startsWith('run-') ? 'paused, back in line' : 'up next';
      if (z.startsWith('run-')) return (f.startsWith('run-') ? 'moved to ' : 'started on ') + z.slice(4);
      if (z === 'parked') return 'parked: needs you';
      if (z === 'done') return 'done ✓';
      if (z === 'gone') return 'dropped';
      if (z === 'inbox') return 'back to the planner';
      return z;
    }
    function lastEventAt(ts) {  // index of the last event at or before ts
      let lo = 0, hi = events.length - 1, ans = -1;
      while (lo <= hi) { const m = (lo + hi) >> 1; if (events[m].at <= ts) { ans = m; lo = m + 1; } else hi = m - 1; }
      return ans;
    }
    function drawFeed(animate) {
      const i = lastEventAt(t);
      if (i === feedIdx) return;
      const fresh = animate && i > feedIdx && feedIdx >= -1 ? i - feedIdx : 0;
      feedIdx = i;
      const items = [];
      for (let k = i; k >= 0 && k > i - 4; k--) {
        const e = events[k], T = RD.byId.get(e.id);
        items.push(h('li', { class: i - k < fresh ? 'in' : null },
          h('time', {}, hm(e.at)), h('i', { style: `--fc:${zoneColour(e.to)}` }), h('b', {}, '#' + e.id), ' ' + phrase(e) + ' ', h('span', { class: 'tt' }, '· ' + (T ? T.title : ''))));
      }
      feed.replaceChildren(...items);
    }
    function drawTrack() {
      const span = RD.until - RD.since || 1, X = (ts) => 1000 * (ts - RD.since) / span;
      const kids = [];
      for (const [a, b] of RD.off) { const x0 = Math.max(0, X(a)), x1 = Math.min(1000, X(b)); if (x1 > x0) kids.push(svg('rect', { x: x0, y: 0, width: x1 - x0, height: 40, fill: 'var(--st-off)' })); }
      const N = 100, bins = new Array(N).fill(0);
      for (const e of events) { const k = Math.min(N - 1, Math.max(0, Math.floor(N * (e.at - RD.since) / span))); bins[k]++; }
      const mx = Math.max(1, ...bins);
      bins.forEach((c, k) => { if (!c) return; const hh = 4 + 26 * Math.sqrt(c / mx); kids.push(svg('rect', { x: k * 10 + 1.5, y: 40 - hh, width: 7, height: hh, rx: 1, fill: 'var(--st-data)', opacity: '.32' })); });
      for (const e of events) if (e.to === 'done') kids.push(svg('rect', { x: X(e.at) - 1.5, y: 2, width: 3, height: 7, rx: 1, fill: 'var(--st-run)' }));
      trackSvg.replaceChildren(progress, ...kids);
      tStart.textContent = `${day(RD.since)} ${hm(RD.since)}`;
      tEnd.textContent = Math.abs(RD.until - Date.now() / 1000) < 600 ? 'now' : `${day(RD.until)} ${hm(RD.until)}`;
    }
    function showTip(T, b) {
      const z = zones.find(x => x.key === b.zone);
      tip.replaceChildren(h('b', {}, '#' + T.id), ' ' + T.title, h('span', {}, (z ? z.name : b.zone === 'gone' ? 'Dropped' : '') + (T.enter ? ' since ' + hm(T.enter) : '')));
      tip.hidden = false;
      const W = stage.clientWidth, tw = Math.min(300, W - 12);
      tip.style.left = Math.max(6, Math.min(W - tw - 6, b.x + b.s / 2 - tw / 2)) + 'px';
      tip.style.top = Math.max(0, b.y - 58) + 'px';
      clearTimeout(tipTimer); tipTimer = setTimeout(() => { tip.hidden = true; }, 3200);
    }
    function showEnd() {
      const c = counters(false);
      const words = RANGE_WORDS[range] || 'this range';
      endCard.replaceChildren(h('h3', {}, words.charAt(0).toUpperCase() + words.slice(1)),
        h('div', { class: 'n' }, h('span', {}, h('b', {}, String(c.created)), ' created'), h('span', { class: 'done' }, h('b', {}, String(c.done)), ' done'),
          h('span', {}, h('b', {}, dur(c.work)), ' of work')),
        h('p', { class: 'sub' }, [`${tasks.length} task${tasks.length === 1 ? '' : 's'} on the stage, ${events.length} moves`,
          ...Object.entries(c.per).filter(([, w]) => w >= 60).sort((a, b) => b[1] - a[1]).map(([a, w]) => `${dur(w)} on ${a}`)].join(' · ')),
        h('div', { class: 'row' }, h('button', { class: 'st-btn', type: 'button', onclick: () => { restart(); } }, 'Play again'),
          h('button', { class: 'st-btn', type: 'button', onclick: () => close() }, 'Close')));
      endCard.hidden = false;
      endCard.classList.remove('in'); void endCard.offsetWidth; endCard.classList.add('in');
    }

    // ── the clock ──
    const runSeconds = () => { const days = (RD.until - RD.since) / 86400; return days <= 1.5 ? 60 : days <= 4 ? 90 : 120; };
    function setToggle() {
      toggle.setAttribute('aria-pressed', String(playing));
      toggle.setAttribute('aria-label', playing ? 'Pause' : ended ? 'Play again' : 'Play');
      toggle.title = playing ? 'Pause (space)' : ended ? 'Play again' : 'Play (space)';
      toggle.innerHTML = playing ? PAUSE_ICON : ended ? AGAIN_ICON : PLAY_ICON;
    }
    function frame(now) {
      const dt = Math.min(.1, Math.max(0, (now - last) / 1000)); last = now;
      tPrev = t;
      t = Math.min(RD.until, t + dt * speed * (RD.until - RD.since) / runSeconds());
      update('play');
      if (t >= RD.until) { finish(); return; }
      raf = requestAnimationFrame(frame);
    }
    function start() {
      if (!RD || playing) return;
      if (t >= RD.until - 1) { restart(); return; }
      ended = false; endCard.hidden = true;
      playing = true; setToggle();
      tPrev = t; last = performance.now(); raf = requestAnimationFrame(frame);
    }
    function stop() {
      playing = false; cancelAnimationFrame(raf); raf = 0; setToggle();
      if (pending) { const d = pending; pending = null; apply(d, false); }
    }
    function finish() { stop(); ended = true; setToggle(); showEnd(); }
    function restart() {
      stop(); ended = false; endCard.hidden = true;
      t = tPrev = RD.since; feedIdx = -2; lastDone = 0;
      for (const b of blocks.values()) { settle(b); b.el.hidden = true; b.zone = null; }
      update('intro');
      start();
    }
    function setSpeed(n) { speed = n; for (const b of speedBox.children) b.setAttribute('aria-pressed', String(Number(b.dataset.speed) === n)); }
    function jumpTo(ts) {
      if (!RD) return;
      tPrev = t = Math.max(RD.since, Math.min(RD.until, ts));
      if (ended && t < RD.until - 1) { ended = false; endCard.hidden = true; setToggle(); }
      update('jump');
    }
    toggle.addEventListener('click', () => (playing ? stop() : start()));
    scrub.addEventListener('input', () => jumpTo(Number(scrub.value)));

    // ── new data: another range starts over; the same range refreshed waits while it plays ──
    function apply(D, fresh) {
      const was = RD;
      RD = prep(D); tasks = RD.tasks; events = RD.events;
      if (fresh || !was || zones.map(z => z.key).join() !== [...zonesBox.children].map(e => e.dataset.zone).join()) {
        for (const b of blocks.values()) b.el.remove();
        blocks.clear();
        buildZones();
      }
      for (const [id, b] of blocks) if (!RD.byId.has(id)) { b.el.remove(); blocks.delete(id); }
      scrub.min = String(Math.floor(RD.since)); scrub.max = String(Math.ceil(RD.until));
      measure(); drawTrack();
      rangeBox.replaceChildren(...(opts.ranges || []).map(([k, label]) => h('button', { type: 'button', 'aria-pressed': String(k === range),
        onclick: () => { if (k !== range && opts.setRange) { stop(); root.classList.add('pl-loading'); opts.setRange(k); } } }, label)));
      root.classList.remove('pl-loading');
      if (fresh) restart();
      else { t = Math.max(RD.since, Math.min(RD.until, t)); feedIdx = -2; update('still'); }
    }
    function onResize() { if (!RD || root.hidden) return; measure(); update('still'); }
    const ro = new ResizeObserver(onResize);
    function onKey(e) {
      if (root.hidden) return;
      const tag = e.target && e.target.tagName;
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); escAt = performance.now(); close(); return; }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === ' ' && !/^(BUTTON|INPUT|SELECT|TEXTAREA|A)$/.test(tag)) { e.preventDefault(); playing ? stop() : start(); }
      else if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && tag !== 'INPUT' && RD) { e.preventDefault(); jumpTo(t + (e.key === 'ArrowLeft' ? -1 : 1) * (RD.until - RD.since) / 48); }
      else if ((e.key === '1' || e.key === '2' || e.key === '4') && tag !== 'INPUT') setSpeed(Number(e.key));
    }
    // the Stats dialog closes on Esc: while Play is up, Esc leaves Play only
    function onCancel(e) { if (!root.hidden || performance.now() - escAt < 400) { e.preventDefault(); if (!root.hidden) close(); } }
    host.addEventListener('cancel', onCancel);

    function show(D, r) {
      range = r || range;
      root.hidden = false; shown = true;
      host.classList.add('pl-on');
      addEventListener('keydown', onKey, true);
      ro.observe(stage);
      apply(D, true);
      toggle.focus({ preventScroll: true });
    }
    function close() {
      if (root.hidden) return;
      stop(); ended = false;
      for (const b of blocks.values()) settle(b);
      layer.querySelectorAll('.pl-burst, .pl-ok').forEach(el => el.remove());
      document.getAnimations().forEach(a => { const tg = a.effect && a.effect.target; if (tg && root.contains(tg)) a.cancel(); });
      tip.hidden = true; clearTimeout(tipTimer);
      root.hidden = true; shown = false;
      host.classList.remove('pl-on');
      removeEventListener('keydown', onKey, true);
      ro.disconnect();
      if (opts.onClose) opts.onClose();
    }
    const ctrl = {
      show,
      close,
      isOpen: () => shown,
      // a new load of the Stats data: another range starts over; the same one refreshed is taken in when it isn't playing
      data(D, r) { if (!shown) return; if (r && r !== range) { range = r; apply(D, true); } else if (playing) pending = D; else apply(D, false); },
      destroy() { close(); host.removeEventListener('cancel', onCancel); root.remove(); },
    };
    show(opts.data, range);
    return ctrl;
  }

  GF.playView = { open };
})();
