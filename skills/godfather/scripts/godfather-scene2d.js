// godfather-scene2d.js — the scene drawn flat (#136, option A: the plan view). Served at /scene2d.js; the page
// (godfather-3d.html) loads it for 2D: picked in Settings › Appearance or the tool bar's 3D | 2D switch, or by Auto on a
// PC that draws 3D slowly (no 3D in this browser, no graphics acceleration, or under 20 frames a second).
//
// The same table as the 3D scene, seen straight from above, from the same layout (window.SCENE.layout): the lanes left
// to right with their counts, P0 at the back (the top) to P4 at the front, each band shaded darker the higher its step,
// P3–P4 faded; the colours by state; the account's hue as a lid (a ring) on a task running on it; "+N" tiles; Done's
// three piles; Varys in the middle of the back, the usage bars lying flat beside it with the hard cap dashed; the
// monitors' console (#139) as a strip under the lanes, the same cells as the 3D panel. A
// tile's height becomes its shadow. Tasks hop between lanes and file onto Today's pile; pressing springs a thing and
// rings the floor; the first load fades in. A task that needs you glows: slowly under Smooth, in a tick under Light,
// still under Still. Nothing uses a 3D transform, perspective or preserve-3d, and nothing draws at rest but that glow
// (tests/scene_2d_ui.mjs; tests/ui_weight.mjs /2d --software stays under 5% of a core).
(function () {
  const SCENE = window.SCENE, GF = window.GF, { h } = GF;
  const CSS = `
/* the board itself, by its id: a bare .plan also matched the task pane's PLAN badge (.tp-card .k.plan), which became an
   invisible 1000 × 640 box over the pane and swallowed clicks on its cards (21 Nov, #211) */
#plan.plan { position: absolute; left: 0; top: 0; width: 1000px; height: 640px; transform-origin: 0 0; }
.plan .p2-floor { position: absolute; inset: 0; border-radius: 16px; background: var(--floor); box-shadow: inset 0 0 0 1px var(--line); }
.plan .p2-dais { position: absolute; left: 10px; top: 10px; width: 980px; height: 178px; border-radius: 12px;
  background: color-mix(in oklab, var(--floor), #000 calc(var(--band-k) * 4%)); }
.plan .p2-lane { position: absolute; top: 0; border-radius: 10px; background: var(--lane); transition: background .6s; }
.plan .p2-lane.hot { background: color-mix(in oklab, var(--you) 13%, var(--floor)); }
.plan .p2-bands { position: absolute; pointer-events: none; border-radius: 8px; background: var(--bands, none); }
.plan .p2-pl { position: absolute; font: 700 12px/1 var(--mono); letter-spacing: .02em; color: var(--muted); white-space: nowrap; }
.plan .p2-pl.p0 { color: var(--bad); } .plan .p2-pl.p1 { color: var(--warn); }
.plan .p2-mark { position: absolute; white-space: nowrap; font: 600 13px/1 var(--mono); letter-spacing: .16em; text-transform: uppercase; color: var(--muted); }
.plan .p2-mark b { margin-left: 8px; color: var(--ink); font-weight: 600; letter-spacing: .04em; }
.plan .p2-mark small { display: block; margin-top: 6px; font: 500 12.5px/1 var(--mono); letter-spacing: .02em; text-transform: none; }
.plan .p2-mark small:empty { display: none; }
.plan .p2-mark.hot { color: var(--you); }
.plan .p2-mark[data-kind="lane"] { cursor: pointer; }
.plan .p2-mark .short { display: none; }
.stage.narrow .plan .p2-mark .long { display: none; } .stage.narrow .plan .p2-mark .short { display: inline; }

/* a task: a tile, its height as its shadow (S, M, L), its state as its colour, its account as a ring (the lid) */
.plan .t2 { position: absolute; left: 0; top: 0; width: 44px; height: 44px; border-radius: 7px; display: grid; place-items: center; cursor: pointer;
  --c: var(--blk); --d: 3px; --ring: 0 0 0 0 transparent; background: var(--c); color: var(--ink); font: 500 15px/1 var(--mono);
  box-shadow: var(--ring), var(--d) var(--d) 0 0 color-mix(in oklab, var(--c), #000 24%), calc(var(--d) + 1px) calc(var(--d) + 2px) 6px var(--shade); }
.plan .t2.queued { --ring: inset 0 0 0 1px var(--line); }
.plan .t2.work { --c: var(--work); color: var(--bg); }
.plan .t2.you { --c: var(--you); color: var(--you-ink); }
/* #392: finished, waiting for your OK: pale and dashed, at the Done? step: on its way to Done, not there yet */
.plan .t2.dq { --c: color-mix(in oklab, var(--blk), var(--floor) 40%); --d: 0px; --ring: none; box-shadow: none; outline: 2px dashed var(--muted); outline-offset: -2px; }
.plan .p2-dqz { position: absolute; border-radius: 8px; border: 1.5px dashed color-mix(in oklab, var(--muted), transparent 35%); pointer-events: none; }
.plan .p2-dql { position: absolute; font: 600 12px/1 var(--mono); letter-spacing: .06em; color: var(--muted); white-space: nowrap; }
.plan .p2-dql b { margin-left: 6px; color: var(--ink); }
.plan .t2[data-dq] > span::after { content: ' ✓?'; font-size: 10px; font-weight: 700; }  /* #374: finished, waiting for your OK */
.plan .t2[data-acct] { --ring: inset 0 0 0 3px var(--acct); }
.plan .t2.faded.work { --c: color-mix(in oklab, var(--work), var(--floor) 58%); }
.plan .t2.faded.you { --c: color-mix(in oklab, var(--you), var(--floor) 52%); }
.plan .t2.faded > span { opacity: .7; }
.plan .t2:hover, .plan .t2:focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; }
.plan .t2.more { --c: var(--lane); --d: 2px; --ring: inset 0 0 0 1.5px var(--ink); font-weight: 600; font-size: 14px; }
/* A task that needs you glows, until you act on it (the 3D scene turns and floats it). The glow is one layer whose
   opacity changes: the compositor's work only, nothing repainted, every glow on one clock. Smooth: 5 small changes a
   second (each a frame the compositor draws: ~3% of a core drawn in software, where 3D takes several cores); Light: a
   tick, under one a second; Still (and P3–P4): a steady ring, and nothing draws at all. */
.plan .t2.you::after { content: ""; position: absolute; inset: -6px; border-radius: 12px; pointer-events: none; opacity: .55;
  box-shadow: 0 0 0 2px color-mix(in oklab, var(--you), transparent 40%), 0 0 16px 4px color-mix(in oklab, var(--you), transparent 45%);
  animation: glow2 2.8s steps(14) infinite alternate; animation-delay: var(--glow-at, 0s); will-change: opacity; }
.stage[data-motion="light"] .plan .t2.you::after { animation: glow2 2.8s steps(2) infinite alternate; animation-delay: var(--glow-at, 0s); }
.stage[data-motion="still"] .plan .t2.you::after, .plan .t2.you.faded::after { animation: none; }
@keyframes glow2 { from { opacity: .18; } to { opacity: 1; } }
/* a ring on the floor where something was pressed */
.plan .r2 { position: absolute; left: 0; top: 0; border-radius: 50%; border: 3px solid var(--rc); pointer-events: none; opacity: 0; }

/* Done's piles: a card each, its count, and as many edges behind it as the pile is high */
.plan .pile2 { position: absolute; left: 0; top: 0; width: 88px; height: 62px; border-radius: 8px; cursor: pointer; outline: none;
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 5px;
  background: color-mix(in oklab, var(--blk), var(--floor) 30%); box-shadow: inset 0 0 0 1px var(--line), var(--stack, 0 0 0 0 transparent); }
.plan .pile2 b { font: 600 19px/1 var(--mono); }
.plan .pile2 small { font: 500 9.5px/1 var(--mono); letter-spacing: .12em; text-transform: uppercase; color: var(--muted); }
.plan .pile2.empty { background: transparent; box-shadow: inset 0 0 0 1px var(--line); } .plan .pile2.empty b { color: var(--muted); font-weight: 500; }
.plan .pile2:hover, .plan .pile2:focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; }

/* Varys, from above: the tuxedo's front on a black tile with a glowing border */
.plan .gf2 { position: absolute; left: 445px; top: 34px; width: 110px; height: 120px; border-radius: 10px; cursor: pointer; overflow: hidden;
  background: var(--tux); color: #ece9e2; box-shadow: 0 0 0 1.5px var(--glow), 0 0 18px 2px color-mix(in oklab, var(--glow), transparent 50%), 4px 6px 10px var(--shade);
  display: flex; flex-direction: column; justify-content: flex-end; padding: 10px 10px 14px; gap: 4px;
  font: 700 11px/1 var(--mono); letter-spacing: .18em; text-transform: uppercase; }
.plan .gf2 small { font: 500 10px/1.2 var(--mono); letter-spacing: .04em; text-transform: none; opacity: .75; }
.plan .gf2 .tux { position: absolute; inset: 0; pointer-events: none; }
.plan .gf2 .tux > i { position: absolute; display: block; }
.plan .gf2 .tux .shirt { left: 35px; top: 0; width: 40px; height: 50px; background: var(--shirt); clip-path: polygon(0 0, 100% 0, 50% 100%); }
.plan .gf2 .tux .lapel { top: 0; width: 38px; height: 56px; background: linear-gradient(100deg, var(--tux-satin), #3a3a44 45%, var(--tux-satin)); }
.plan .gf2 .tux .lapel.l { left: 15px; clip-path: polygon(0 0, 48% 0, 100% 86%, 82% 100%, 22% 42%); }
.plan .gf2 .tux .lapel.r { right: 15px; clip-path: polygon(100% 0, 52% 0, 0 86%, 18% 100%, 78% 42%); }
.plan .gf2 .tux .bow { left: 41px; top: 4px; width: 28px; height: 13px; background:
  radial-gradient(circle at 50% 50%, #2a2a31 0 3px, transparent 3.5px),
  conic-gradient(from 90deg at 50% 50%, #050506 0 25%, transparent 0 50%, #050506 0 75%, transparent 0); clip-path: polygon(0 0, 50% 40%, 100% 0, 100% 100%, 50% 60%, 0 100%); }
.plan .gf2 .tux .stud { left: 53.5px; width: 3px; height: 3px; border-radius: 50%; background: #1b1b20; }
.plan .gf2 .lamp2 { position: absolute; top: 22px; left: 20px; width: 8px; height: 8px; border-radius: 50%; background: var(--ok);
  box-shadow: 0 0 0 2px color-mix(in oklab, var(--ok), transparent 60%), 0 0 6px var(--ok); }
.plan .gf2.busy .lamp2 { background: var(--warn); box-shadow: 0 0 0 2px color-mix(in oklab, var(--warn), transparent 55%), 0 0 6px var(--warn); animation: pulse2 1.4s ease-in-out 3; }
.plan .gf2.down { box-shadow: 0 0 0 1.5px color-mix(in oklab, var(--glow), transparent 55%), 4px 6px 10px var(--shade); color: var(--muted); }
.plan .gf2.down .lamp2 { background: var(--bad); box-shadow: 0 0 0 2px color-mix(in oklab, var(--bad), transparent 55%); }
.plan .gf2 .ctx2 { position: absolute; left: 10px; right: 10px; bottom: 7px; height: 3px; border-radius: 2px; background: rgba(255, 255, 255, .14); overflow: hidden; }
.plan .gf2 .ctx2 > i { display: block; height: 100%; width: var(--ctx, 0%); background: var(--glow); }
.plan .gf2:focus-visible { outline: 2px solid var(--ink); outline-offset: 3px; }
@keyframes pulse2 { 50% { opacity: .35; } }

/* an account's bars, lying flat: the 5-hour and the weekly window, the launch line amber, the hard cap dashed red */
.plan .acct2 { position: absolute; width: 300px; }
.plan .acct2 .an { font: 600 13px/1 var(--mono); letter-spacing: .1em; color: var(--acct); margin-bottom: 10px; display: flex; align-items: center; gap: 8px; }
.plan .acct2 .an::before { content: ""; width: 10px; height: 10px; border-radius: 3px; background: var(--acct); }
.plan .b2 { position: relative; display: grid; grid-template-columns: 44px 200px 48px; align-items: center; gap: 8px; height: 26px; margin-bottom: 10px; cursor: pointer; }
.plan .acct2.sm { width: 200px; }
.plan .acct2.sm .b2 { grid-template-columns: 34px 112px 40px; gap: 6px; }
.plan .b2 .bl { font: 500 11.5px/1 var(--mono); color: var(--muted); text-align: right; }
.plan .b2 .bt { position: relative; height: 22px; border-radius: 5px; background: color-mix(in oklab, var(--floor), transparent 10%); box-shadow: inset 0 0 0 1px var(--line); overflow: hidden; }
.plan .b2 .bf { position: absolute; inset: 0; border-radius: 5px; background: var(--acct); transform-origin: 0 50%; transform: scaleX(var(--p, 0));
  transition: transform 1.2s cubic-bezier(.2, .8, .2, 1); }
.plan .b2.warn .bf { background: var(--warn); } .plan .b2.bad .bf { background: var(--bad); }
.plan .b2 .bc { position: absolute; top: -3px; bottom: -3px; left: calc(var(--cap, 90) * 1%); border-left: 2px dashed var(--bad); }
.plan .b2 .bln { position: absolute; top: 0; bottom: 0; left: calc(var(--launch, 85) * 1%); border-left: 2px solid color-mix(in oklab, var(--warn), transparent 30%); }
.plan .b2 .bp { font: 500 12px/1 var(--mono); color: var(--ink); } .plan .b2.warn .bp { color: var(--warn); } .plan .b2.bad .bp { color: var(--bad); }

/* narrow screens: what's on the table reads bigger */
.stage.narrow .plan .t2 { font-size: 21px; } .stage.narrow .plan .p2-mark { font-size: 24px; letter-spacing: .06em; } .stage.narrow .plan .p2-mark small { font-size: 20px; }
.stage.narrow .plan .p2-pl { font-size: 20px; }
@media (prefers-reduced-motion: reduce) { .plan .b2 .bf, .plan .p2-lane { transition: none !important; } .plan .gf2.busy .lamp2 { animation: none !important; } }
.legend .lg-sh { width: 12px; height: 12px; background: var(--blk); box-shadow: inset 0 0 0 1px var(--line), 2px 2px 0 0 color-mix(in oklab, var(--blk), #000 24%); }
.legend .lg-bands { width: 12px; height: 12px; border-radius: 2px; background: linear-gradient(color-mix(in oklab, var(--lane), #000 16%) 0 33%, color-mix(in oklab, var(--lane), #000 8%) 0 66%, var(--lane) 0); box-shadow: inset 0 0 0 1px var(--line); }`;

  SCENE.register('2d', function make(ctx) {
    const { stage, REDUCED } = ctx;
    const { BW, BD, LANES, LANE_NAMES, SHEET, DQ, LANE_W, LANE_GAP, LANE_X0, LANE_Y0, LANE_D, CUBE, STAIR_X0, STAIR_X1, STAIR_FRONT,
      DONE_X, PILE_W, PILE_D, PILES, ACCT_NAMES, ACCT_MAX_2D, acctSlots2d, CON, acctVar, capsOf, kindOf, setText } = SCENE;
    if (!document.getElementById('gf-scene2d-css')) document.head.append(h('style', { id: 'gf-scene2d-css' }, CSS));
    const SH = { S: 2, M: 3.5, L: 5.5 };  // a tile's height, shown as the depth of its shadow
    const at = (el, x, y) => { el.style.transform = `translate(${x}px, ${y}px)`; return el; };
    const plan = h('div', { class: 'plan', id: 'plan', 'aria-hidden': 'false' });
    const add = (el, x, y) => { el.style.left = x + 'px'; el.style.top = y + 'px'; plan.append(el); return el; };
    plan.append(h('div', { class: 'p2-floor' }), h('div', { class: 'p2-dais' }));

    // the lanes, each a column; the bands are one shaded layer over the six working lanes, sized each render
    const laneEls = {};
    LANES.forEach(([k, name, short], i) => {
      const x = LANE_X0 + i * (LANE_W + LANE_GAP);
      const lane = add(h('div', { class: 'p2-lane', style: `width:${LANE_W}px;height:${LANE_D}px` }), x, LANE_Y0);
      const count = h('b'), more = h('small', { class: 'more-l' });
      const mark = add(h('div', { class: 'p2-mark', 'data-lane-mark': k }, h('span', { class: 'long' }, name), h('span', { class: 'short' }, short), count, more), x + 14, LANE_Y0 + LANE_D - 32);
      laneEls[k] = { lane, mark, count, more };
    });
    // #392: the Lists lane's sheet, and the Done? step at the front of the Done lane
    const sheet = SCENE.makeSheet({ rows: 6, w: SHEET.w, d: SHEET.d });
    add(sheet.el, SHEET.x, SHEET.y);
    const dqCount = h('b');
    add(h('div', { class: 'p2-dqz', style: `width:${LANE_W - 8}px;height:${DQ.rows * DQ.pitch + 8}px` }), DQ.x + 4, DQ.y - 6);
    add(h('div', { class: 'p2-dql', 'data-kind': 'dqlabel' }, 'Done?', dqCount), DQ.x + 8, DQ.y - 22);
    const bandsEl = add(h('div', { class: 'p2-bands', style: `width:${STAIR_X1 - STAIR_X0}px;height:${STAIR_FRONT - LANE_Y0}px` }), STAIR_X0, LANE_Y0);
    const pls = [0, 1, 2, 3, 4].map(p => add(h('div', { class: 'p2-pl p' + p }, 'P' + p), STAIR_X0 + 3, LANE_Y0 + 6));
    let bandSig = '';
    function drawBands(front) {
      const sig = JSON.stringify(front.map(Math.round));
      if (sig === bandSig) return;
      bandSig = sig;
      // P0 the darkest (the top step), P4 the ground: a stripe each, a hairline between them
      const stops = [], k = [10, 7.5, 5, 2.5, 0];
      let y = 0;
      for (let p = 0; p < 5; p++) {
        const y2 = Math.round(front[p] - LANE_Y0), c = `color-mix(in oklab, #000 calc(var(--band-k) * ${k[p]}%), transparent)`;
        stops.push(`${c} ${y}px ${y2 - 1}px`, `color-mix(in oklab, var(--line), transparent 30%) ${y2 - 1}px ${y2}px`);
        pls[p].style.top = (LANE_Y0 + y + 6) + 'px';
        y = y2;
      }
      bandsEl.style.setProperty('--bands', `linear-gradient(to bottom, ${stops.join(', ')})`);
    }

    // Done's piles
    const piles = {};
    for (const [k, name, short, y] of PILES) {
      const n = h('b', {}, '0'), x = DONE_X + (LANE_W - PILE_W) / 2;
      const el = at(h('div', { class: 'pile2 empty', 'data-kind': 'pile', 'data-pile': k, tabindex: 0, role: 'button', 'aria-label': `${name}: finished tasks` },
        n, h('small', {}, short)), x, y);
      plan.append(el);
      piles[k] = { el, n, x, y, name, count: null };
    }
    function renderPiles(a) {
      for (const P of Object.values(piles)) {
        const n = a[P.el.dataset.pile] || 0;
        if (P.count === n) continue;
        P.count = n;
        setText(P.n, String(n));
        P.el.classList.toggle('empty', !n);
        const edges = n ? Math.min(4, 1 + Math.floor(Math.log2(1 + n / 4))) : 0, out = [];  // more edges behind a higher pile
        for (let i = 1; i <= edges; i++) out.push(`${3 * i}px ${3 * i}px 0 -1px color-mix(in oklab, var(--blk), var(--floor) 30%)`, `${3 * i}px ${3 * i}px 0 0 var(--line)`);
        P.el.style.setProperty('--stack', out.length ? out.join(', ') : '0 0 0 0 transparent');
        P.el.setAttribute('aria-label', `${P.name}: ${n} finished task${n === 1 ? '' : 's'}`);
      }
    }

    // Varys
    const gfState = h('small', {}, '');
    const tux = h('div', { class: 'tux', 'aria-hidden': 'true' }, h('i', { class: 'lapel l' }), h('i', { class: 'lapel r' }), h('i', { class: 'shirt' }),
      h('i', { class: 'bow' }), ...[21, 30, 39].map(y => h('i', { class: 'stud', style: `top:${y}px` })));
    const gf = h('div', { class: 'gf2', 'data-kind': 'gf', tabindex: 0, role: 'button', 'aria-label': 'Varys: talk to it' },
      tux, h('i', { class: 'lamp2' }), h('span', {}, 'Varys'), gfState, h('span', { class: 'ctx2' }, h('i')));
    plan.append(gf);

    // the accounts' bars, lying flat either side of Varys
    const accts = {};
    const A2 = ACCT_NAMES.slice(0, ACCT_MAX_2D), SL = acctSlots2d(A2.length);
    A2.forEach((name, i) => {
      const x = SL.x[i], bars = {};
      const box = add(h('div', { class: 'acct2' + (SL.sm ? ' sm' : ''), 'data-acct': name, style: `--acct:${acctVar(name)}` },
        h('div', { class: 'an', 'data-kind': 'acct', 'data-acct': name }, name)), x, 52);
      [['five_hour', '5h'], ['seven_day', 'week']].forEach(([k, word]) => {
        const fill = h('i', { class: 'bf' }), pct = h('span', { class: 'bp' }, '?');
        const el = h('div', { class: 'b2', 'data-kind': 'acct', 'data-press': '', 'data-acct': name, 'data-win': k },
          h('span', { class: 'bl' }, word), h('span', { class: 'bt' }, fill, h('i', { class: 'bln' }), h('i', { class: 'bc' })), pct);
        box.append(el);
        bars[k] = { el, fill, pct };
      });
      accts[name] = { box, bars };
    });

    // ── fitted to the stage: one 2D scale and move, nothing else ──────────────────────────────────────
    function fit() {
      const W = stage.clientWidth, H = stage.clientHeight, narrow = W < 600, D = BD + conDepth;  // the console makes it deeper (#139)
      const pad = narrow ? { t: 74, b: 26, l: 6, r: 6 } : { t: Math.max(96, ctx.top()), b: 40, l: 22, r: 22 };
      const k = Math.max(.1, Math.min((W - pad.l - pad.r) / BW, (H - pad.t - pad.b) / D));
      const x = pad.l + (W - pad.l - pad.r - k * BW) / 2, y = pad.t + Math.max(0, (H - pad.t - pad.b - k * D) / 2);
      const tf = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) scale(${k.toFixed(4)})`;
      if (plan.style.transform !== tf) plan.style.transform = tf;
    }

    // ── contact: a spring, a ring on the floor; finite, skipped under reduced motion ─────────────────
    const SPRING = [{ scale: '1' }, { scale: '1.14', offset: .22 }, { scale: '.94', offset: .52 }, { scale: '1.03', offset: .8 }, { scale: '1' }];
    const SETTLE = [{ scale: '1' }, { scale: '1.08 .9', offset: .3 }, { scale: '.97 1.04', offset: .66 }, { scale: '1' }];
    function ripple(x, y, size, color, ms = 700) {
      if (REDUCED) return;
      const r = h('div', { class: 'r2', style: `--rc:${color};width:${size}px;height:${size}px` });
      plan.append(r);
      r.animate([{ transform: `translate(${x - size / 2}px, ${y - size / 2}px) scale(.5)`, opacity: .95 },
        { transform: `translate(${x - size / 2}px, ${y - size / 2}px) scale(1.9)`, opacity: 0 }], { duration: ms, easing: 'cubic-bezier(.2, .7, .3, 1)', id: 'ripple' })
        .onfinish = () => r.remove();
    }
    function contact(el) {
      if (REDUCED) return;
      if (el.closest('.mcon')) { SCENE.springLamp(el); return; }
      el.animate(SPRING, { duration: 520, easing: 'ease-out', id: 'boing' });
      if (el.dataset.id) {
        const o = tasks.get(Number(el.dataset.id)); if (!o) return;
        ripple(o.x + CUBE / 2, o.y + CUBE / 2, 64, o.acct ? acctVar(o.acct) : o.kind === 'you' ? 'var(--you)' : 'var(--ink)');
      } else if (el.dataset.kind === 'pile') {
        const P = piles[el.dataset.pile]; ripple(P.x + PILE_W / 2, P.y + PILE_D / 2, 110, 'var(--muted)');
      } else if (el.dataset.kind === 'gf') ripple(500, 94, 150, 'var(--glow)', 800);
    }
    function settle(o) { if (!REDUCED && o.el.isConnected) o.el.animate(SETTLE, { duration: 380, easing: 'ease-out', id: 'land' }); }

    // ── the console (#139): the monitors in a strip under the lanes; the plan grows by its depth ────────
    const conEl = h('div', { class: 'mcon con2', 'aria-label': 'Monitors' });
    let conSig = '', conDepth = 0, conEls = new Map();
    function renderConsole(C, flips) {
      const sig = C ? JSON.stringify(C) : '';
      if (sig !== conSig) {
        conSig = sig;
        if (!C) { conEl.remove(); conEls = new Map(); }
        else {
          conEl.style.cssText = `left:${C.x0}px;top:${BD + CON.EDGE}px;width:${C.w}px;height:${C.face}px`;
          conEls = SCENE.drawConsole(conEl, C);
          if (!conEl.isConnected) plan.append(conEl);
        }
        const d = C ? C.depth : 0;
        if (d !== conDepth) { conDepth = d; plan.style.height = (BD + d) + 'px'; fit(); }
      }
      if (C && flips && flips.length) SCENE.flare(conEls, flips);
    }

    // ── state → the plan ───────────────────────────────────────────────────────────────────────────
    const tasks = new Map(), mores = new Map();
    let first = !ctx.quiet, fadeN = 0;
    function upsert(t, x, y) {
      let o = tasks.get(t.id);
      if (!o) {
        o = { el: h('div', { class: 't2', 'data-id': t.id, tabindex: 0, role: 'button' }, h('span', {}, String(t.id))), fresh: !first };
        plan.append(o.el); tasks.set(t.id, o);
      }
      const kind = kindOf(t), pr = t.prio ?? 2, key = kind + (t.size || '') + 'p' + pr + (SCENE.isDoneQ(t) ? 'q' : '');
      if (o.key !== key) {
        o.el.className = 't2 ' + kind + (pr >= 3 && kind !== 'done' ? ' faded' : '');
        if (kind === 'you') o.el.style.setProperty('--glow-at', `-${(Date.now() % 5600) / 1000}s`);  // one clock for every glow: more of them add no frames
        o.el.style.setProperty('--d', (SH[t.size] || 3) + 'px');
        o.el.toggleAttribute('data-dq', SCENE.isDoneQ(t));  // #374: the ✓? mark
        o.key = key; o.kind = kind;
      }
      o.t = t;
      const acct = t.session && t.session_account || '';
      if (o.acct !== acct) {
        if (acct) { o.el.dataset.acct = acct; o.el.style.setProperty('--acct', acctVar(acct)); }
        else { delete o.el.dataset.acct; o.el.style.removeProperty('--acct'); }
        o.acct = acct;
      }
      const al = SCENE.taskLabel(t, acct);
      if (o.el.getAttribute('aria-label') !== al) o.el.setAttribute('aria-label', al);
      const to = `translate(${x}px, ${y}px)`;
      if (!REDUCED && o.x != null && (o.x !== x || o.y !== y)) {
        const far = Math.abs(o.x - x) > LANE_W / 2;  // a hop between lanes; a shuffle within one
        o.el.animate([{ transform: `translate(${o.x}px, ${o.y}px)` }, { transform: `translate(${(o.x + x) / 2}px, ${(o.y + y) / 2 - (far ? 30 : 8)}px) scale(${far ? 1.18 : 1.06})`, offset: .45 },
          { transform: to }], { duration: far ? 950 : 500, easing: 'cubic-bezier(.3, .7, .3, 1)', id: 'hop' }).onfinish = () => settle(o);
      } else if (!REDUCED && o.x == null && o.fresh) {
        o.el.animate([{ transform: `${to} scale(.6)`, opacity: 0 }, { transform: to, opacity: 1 }], { duration: 500, easing: 'cubic-bezier(.25, .9, .35, 1.15)' });
      } else if (!REDUCED && o.x == null && first) {  // the first load: the tiles fade in, one after another
        o.el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 420, delay: 120 + fadeN++ * 30, easing: 'ease-out', fill: 'backwards', id: 'fade' });
      }
      if (o.tf !== to) { o.el.style.transform = to; o.tf = to; } o.x = x; o.y = y;
    }
    function moreTile(m) {
      const key = m.k + m.p;
      let o = mores.get(key);
      if (m.n <= 0) { if (o) { o.el.remove(); mores.delete(key); } return; }
      if (!o) {
        o = { el: h('div', { class: 't2 more', 'data-kind': 'more', 'data-lane': m.k, 'data-p': m.p, tabindex: 0, role: 'button' }, h('span')) };
        plan.append(o.el); mores.set(key, o);
      }
      if (o.n !== m.n) {
        setText(o.el.firstChild, '+' + m.n);
        o.el.setAttribute('aria-label', `${m.n} more ${m.k === 'done_check' ? '' : 'P' + m.p + ' '}task${m.n === 1 ? '' : 's'} in ${LANE_NAMES[m.k]}: open the lane's list`);
        o.n = m.n;
      }
      const to = `translate(${m.x}px, ${m.y}px)`;
      if (o.tf !== to) { o.el.style.transform = to; o.tf = to; }
    }
    // a task that just finished slides onto Today's pile and is gone
    function fileAway(o) {
      const P = piles.today, x = P.x + (PILE_W - CUBE) / 2, y = P.y + (PILE_D - CUBE) / 2;
      o.el.style.pointerEvents = 'none';
      o.el.animate([{ transform: `translate(${o.x}px, ${o.y}px)`, opacity: 1 }, { transform: `translate(${(o.x + x) / 2}px, ${(o.y + y) / 2 - 40}px) scale(1.12)`, opacity: 1, offset: .5 },
        { transform: `translate(${x}px, ${y}px) scale(.55)`, opacity: 0 }], { duration: 1100, easing: 'cubic-bezier(.3, .7, .3, 1)', fill: 'forwards' })
        .onfinish = () => o.el.remove();
    }
    function render(S, L) {
      drawBands(L.bands.front);
      const seen = new Set();
      for (const it of L.items) { seen.add(it.t.id); upsert(it.t, it.x, it.y); }
      for (const m of L.mores) moreTile(m);
      LANES.forEach(([k]) => {
        const ln = L.lanes[k], E = laneEls[k];
        E.lane.classList.toggle('hot', ln.hot); E.mark.classList.toggle('hot', ln.hot);
        setText(E.count, ln.count ? String(ln.count) : '');
        if (k === 'done') return;
        setText(E.more, ln.hidden ? `${ln.hidden} more` : '');
        const over = ln.hidden > 0;
        if (over !== (E.mark.dataset.kind === 'lane')) {
          if (over) { Object.assign(E.mark.dataset, { kind: 'lane', lane: k }); E.mark.title = `${ln.count} tasks; ${ln.hidden} more than the board has room for: press for them all`; }
          else { delete E.mark.dataset.kind; delete E.mark.dataset.lane; E.mark.removeAttribute('title'); }
        }
      });
      renderPiles(L.archive);
      sheet.update(L.lists);
      setText(dqCount, L.lanes.done_check && L.lanes.done_check.count ? String(L.lanes.done_check.count) : '');
      for (const [id, o] of tasks) if (!seen.has(id)) {
        tasks.delete(id);
        const now = S.tasks.find(t => t.id === id);
        if (now && now.status === 'done' && !REDUCED && o.x != null) fileAway(o); else o.el.remove();
      }
      renderConsole(L.console, L.flips);
      const g = S.godfather.session, c = S.godfather.context;
      setGf(g ? g.state : 'down', c && c.pct);
      for (const [name, A] of Object.entries(accts)) {
        const a = S.accounts.find(x => x.name === name);
        A.box.hidden = !a;
        if (!a) continue;
        for (const [k, b] of Object.entries(A.bars)) {
          const c = capsOf(a, k), u = a.usage || {}, pct = u[k];
          const p = pct == null ? 0 : Math.max(0, Math.min(100, pct));
          const sg = [p, c.hard, c.launch].join();
          if (b.sig === sg) continue;
          b.sig = sg;
          b.el.style.setProperty('--cap', String(c.hard)); b.el.style.setProperty('--launch', String(Math.min(c.launch, c.hard)));
          b.fill.style.setProperty('--p', (p / 100).toFixed(3));
          b.el.classList.toggle('bad', pct != null && pct >= c.hard);
          b.el.classList.toggle('warn', pct != null && pct >= c.launch && pct < c.hard);
          setText(b.pct, pct == null ? '?' : Math.round(pct) + '%');
        }
      }
      first = false;
    }
    let gfWas = null;
    function setGf(state, pct) {
      if (gfWas && gfWas !== 'busy' && state === 'busy' && !REDUCED) gf.animate(SETTLE, { duration: 500, easing: 'ease-out' });
      gfWas = state;
      gf.classList.toggle('busy', state === 'busy'); gf.classList.toggle('down', state === 'down');
      if (pct != null && gf.dataset.ctx !== String(pct)) { gf.style.setProperty('--ctx', Math.max(0, Math.min(100, pct)) + '%'); gf.dataset.ctx = pct; }
      setText(gfState, (state === 'busy' ? 'working' : state === 'down' ? 'not running' : state) + (pct != null ? ` · context ${pct}%` : ''));
    }
    const legend = [
      h('span', { title: "A tile's shadow shows its size: S, M or L" }, h('i', { class: 'lg-sh' }), 'shadow = size'),
      h('span', { class: 'lg-p', title: 'Every task has a priority, P0 urgent to P4 someday: set it in its details. P0 at the back (the top), P4 at the front' },
        h('i', { class: 'lg-bands' }), 'bands: P0 back … P4 front · faded: P3–P4')];
    return {
      name: '2d', legend, fit, setGf, contact, render, conEl,
      mount(host) { host.append(plan); fit(); },
      unmount() { plan.remove(); },
    };
  });
})();
