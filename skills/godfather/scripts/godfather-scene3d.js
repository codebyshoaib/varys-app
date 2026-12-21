// godfather-scene3d.js — the scene in 3D (served at /scene3d.js; #136 moved it out of godfather-3d.html, which now draws
// either this or the flat 2D plan, godfather-scene2d.js, from one layout: window.SCENE). The page loads it only when 3D is
// shown, so a PC on the 2D scene never builds a 3D table.
//
// Varys's table: an architectural model of the queue, drawn with CSS 3D (no WebGL, no library, nothing running at
// rest). The back row holds the instruments: Varys's block (filling with context), and each account's 5-hour and
// weekly bars under a dashed ceiling at the hard cap. Along the front edge, a sloped console of the monitors' lamps (#139).
// The front holds one lane per stage; every task is a block whose
// height is its size. Orange = waiting on you, ink = working, pale = queued. Finished work is filed into the Done lane's
// three piles (today, the past 7 days, earlier), which open the archive. Blocks hop lanes when their stage changes, and
// onto a pile when they finish. Every animation is finite except the slow turn and float of a task that needs you (asked
// for, 4 Nov): smooth by default, or Light or Still from the motion control in the tool bar; at rest nothing else draws
// (tests/ui_weight.mjs and archive_3d.mjs measure it). Each account has a hue (its bars, its name, the lid of every task
// running on it); Varys is a black box in a tuxedo with a glowing border; pressing a thing springs it and rings the
// floor, a block squashes when it lands, the first load drops the blocks in: all finite, all skipped under reduced motion
// (tests/colour_3d.mjs).
(function () {
  const SCENE = window.SCENE, GF = window.GF, { h } = GF;
  const CSS = `
@property --spin { syntax: '<angle>'; inherits: true; initial-value: 0deg; }
@property --tilt { syntax: '<angle>'; inherits: true; initial-value: 0deg; }
.fit { position: absolute; left: 50%; top: 50%; width: 1000px; height: 640px; margin: -320px 0 0 -500px;
  perspective: 2600px; transform: translate(var(--dx, 0px), var(--dy, 0px)) scale(var(--k, .7)); transition: transform .8s cubic-bezier(.2, .75, .2, 1); }
.board { position: absolute; inset: 0; transform-style: preserve-3d; transform: rotateX(var(--tilt)) rotateZ(var(--spin));
  transition: --tilt 1.3s cubic-bezier(.2, .75, .2, 1), --spin 1.3s cubic-bezier(.2, .75, .2, 1); }
.board.live { transition: none; }
.obj { position: absolute; left: 0; top: 0; transform-style: preserve-3d; }
.stage[data-view="3d"] { cursor: grab; } .stage[data-view="3d"].drag { cursor: grabbing; }

/* a box: four faces, shaded as if lit from the north-west; --c is its colour */
.box { position: absolute; left: 0; top: 0; width: var(--w); height: var(--d); transform-style: preserve-3d; }
.box > .f { position: absolute; display: block; backface-visibility: hidden; }
.f.top { left: 0; top: 0; width: var(--w); height: var(--d); transform: translateZ(var(--h)); background: var(--c);
  display: grid; place-items: center; }
.f.top > span { transform: rotate(calc(-1 * var(--spin))); font: 500 15px/1 var(--mono); }
.f.s { left: 0; top: calc(var(--d) - var(--h)); width: var(--w); height: var(--h); transform-origin: 50% 100%; transform: rotateX(-90deg);
  background: color-mix(in oklab, var(--c), #000 13%); }
.f.w { left: 0; top: 0; width: var(--h); height: var(--d); transform-origin: 0 50%; transform: rotateY(-90deg); background: color-mix(in oklab, var(--c), #000 27%); }
.f.e { left: calc(var(--w) - var(--h)); top: 0; width: var(--h); height: var(--d); transform-origin: 100% 50%; transform: rotateY(90deg);
  background: color-mix(in oklab, var(--c), #000 21%); }
.sh { position: absolute; left: 5px; top: 7px; width: var(--sw); height: var(--sd); background: var(--shade); border-radius: 3px;
  box-shadow: 0 0 10px 3px var(--shade); transform: translateZ(.4px); }

.slab { --c: var(--floor); }
.slab > .box > .f.top { background: radial-gradient(circle, var(--line) 1px, transparent 1.4px) 0 0 / 32px 32px, var(--floor); }
.lane { position: absolute; border-radius: 10px; background: var(--lane); transition: background .6s; }
.lane.hot { background: color-mix(in oklab, var(--you) 13%, var(--floor)); }
.mark { position: absolute; white-space: nowrap;
  font: 600 13px/1 var(--mono); letter-spacing: .16em; text-transform: uppercase; color: var(--muted); }
.mark b { margin-left: 8px; color: var(--ink); font-weight: 600; letter-spacing: .04em; }
.mark small { display: block; margin-top: 6px; font: 500 12.5px/1 var(--mono); letter-spacing: .02em; text-transform: none; }
.mark.hot { color: var(--you); }
.mark[data-acct] { color: var(--acct); }
.mark[data-acct]::before { content: ""; display: inline-block; width: 10px; height: 10px; margin-right: 8px; border-radius: 3px; vertical-align: 0; background: var(--acct); }
.mark[data-acct] small { color: var(--muted); } .mark small b { margin: 0; color: var(--ink); font-weight: 500; letter-spacing: .02em; }
.mark small b.warn { color: var(--warn); } .mark small b.bad { color: var(--bad); }
.mark .short { display: none; }
.stage.narrow .mark .long { display: none; } .stage.narrow .mark .short { display: inline; }
.stage.narrow .mark { letter-spacing: .06em; } .stage.narrow .mark b { margin-left: 10px; }

/* Varys: a black box in a tuxedo, with a glowing border so it's easy to find. Its front:
   a white shirt between satin lapels, a bow tie, studs; its lamp (idle / working / down) is a lapel pin, and its
   context a thin bar along the hem. A gold line and halo round every face; all of it painted, nothing moves. */
.gf { cursor: pointer; }
.gf > .box { transform-origin: 50% 100% 0; }  /* it bows from its front edge */
.gf > .box > .f { box-shadow: 0 0 0 1.5px var(--glow), 0 0 18px 2px color-mix(in oklab, var(--glow), transparent 50%); }
.gf > .box > .f.top { background: linear-gradient(135deg, var(--tux-satin), var(--tux) 70%); }
.gf > .box > .f.w { background: #08080a; } .gf > .box > .f.e { background: #0e0e12; }
.gf > .box > .f.s { display: flex; flex-direction: column; justify-content: flex-end; padding: 10px 12px 15px; gap: 3px; background: var(--tux);
  color: #ece9e2; font: 700 11.5px/1 var(--mono); letter-spacing: .18em; text-transform: uppercase; }
.gf .f.s small { font: 500 10.5px/1.2 var(--mono); letter-spacing: .04em; text-transform: none; opacity: .75; }
.gf .tux { position: absolute; inset: 0; pointer-events: none; }
.gf .tux > i { position: absolute; display: block; }
.gf .tux .shirt { left: 35px; top: 0; width: 40px; height: 50px; background: var(--shirt); clip-path: polygon(0 0, 100% 0, 50% 100%); }
.gf .tux .lapel { top: 0; width: 38px; height: 56px; background: linear-gradient(100deg, var(--tux-satin), #3a3a44 45%, var(--tux-satin)); }
.gf .tux .lapel.l { left: 15px; clip-path: polygon(0 0, 48% 0, 100% 86%, 82% 100%, 22% 42%); }
.gf .tux .lapel.r { right: 15px; clip-path: polygon(100% 0, 52% 0, 0 86%, 18% 100%, 78% 42%); }
.gf .tux .bow { left: 41px; top: 4px; width: 28px; height: 13px; background:
  radial-gradient(circle at 50% 50%, #2a2a31 0 3px, transparent 3.5px),
  conic-gradient(from 90deg at 50% 50%, #050506 0 25%, transparent 0 50%, #050506 0 75%, transparent 0); clip-path: polygon(0 0, 50% 40%, 100% 0, 100% 100%, 50% 60%, 0 100%); }
.gf .tux .stud { left: 53.5px; width: 3px; height: 3px; border-radius: 50%; background: #1b1b20; }
.gf .gf-ctx { position: absolute; left: 12px; right: 12px; bottom: 7px; height: 3px; border-radius: 2px; background: rgba(255, 255, 255, .14); overflow: hidden; }
.gf .gf-ctx > i { display: block; height: 100%; width: var(--ctx, 0%); background: var(--glow); }
.lamp { display: block; width: 18px; height: 18px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 0 5px color-mix(in oklab, var(--ok), transparent 75%); }
.gf .f.s .lamp { position: absolute; top: 20px; left: 22px; width: 8px; height: 8px; box-shadow: 0 0 0 2px color-mix(in oklab, var(--ok), transparent 60%), 0 0 6px var(--ok); }
.gf.busy .lamp { background: var(--warn); box-shadow: 0 0 0 2px color-mix(in oklab, var(--warn), transparent 55%), 0 0 6px var(--warn); animation: pulse 1.4s ease-in-out 3; }
.gf.down > .box > .f { box-shadow: 0 0 0 1.5px color-mix(in oklab, var(--glow), transparent 55%); } .gf.down .f.s { color: var(--muted); }
.gf.down .lamp { background: var(--bad); box-shadow: 0 0 0 2px color-mix(in oklab, var(--bad), transparent 55%); }
@keyframes pulse { 50% { opacity: .35; } }

/* account bars: built full height, scaled to the usage (a compositor-only transition) */
.bar { --c: var(--acct, var(--blk)); transition: transform 1.2s cubic-bezier(.2, .8, .2, 1); }
.bar.warn { --c: var(--warn); } .bar.bad { --c: var(--bad); }
.bar .f.top > span { font-size: 13px; color: var(--on-acct); }
.bar.warn .f.top > span, .bar.bad .f.top > span { color: #fff; }
.tube { pointer-events: none; }
.tube .f { background: none; box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--muted), transparent 55%); }
.tube .f.top { background: color-mix(in oklab, var(--floor), transparent 75%); }
.tube { --zones: transparent calc(var(--launch, var(--cap)) - 1px), var(--warn) calc(var(--launch, var(--cap)) - 1px) calc(var(--launch, var(--cap)) + 1px),
    color-mix(in oklab, var(--warn), transparent 84%) calc(var(--launch, var(--cap)) + 1px) calc(var(--cap) - 1px),
    var(--bad) calc(var(--cap) - 1px) calc(var(--cap) + 1px), color-mix(in oklab, var(--bad), transparent 84%) calc(var(--cap) + 1px); }
.tube .f.s { background: linear-gradient(to top, var(--zones)); }
.tube .f.w { background: linear-gradient(to right, var(--zones)); }
.tube .f.e { background: linear-gradient(to left, var(--zones)); }

/* tasks */
.blk { cursor: pointer; outline: none; }
.blk .dq { font-style: normal; font-size: .72em; font-weight: 700; }  /* #374: finished, waits for your OK */
/* #64: more tasks of one priority than a lane's band holds: the last slot is a "+N" tile that opens the lane's list */
.more { cursor: pointer; outline: none; --c: var(--lane); }
.more .f.top { box-shadow: inset 0 0 0 1.5px var(--ink); }
.more .f.top > span { font: 600 14px/1 var(--mono); color: var(--ink); }
.more:hover .f.top, .more:focus-visible .f.top { box-shadow: inset 0 0 0 2.5px var(--ink); }
.mark[data-kind="lane"] { cursor: pointer; }
.mark .more-l:empty { display: none; }
.blk .bob { position: absolute; left: 0; top: 0; transform-style: preserve-3d; transition: transform .25s; }
.blk:hover .bob, .blk:focus-visible .bob { transform: translateZ(7px); }
.blk:focus-visible .spin .f.top { box-shadow: inset 0 0 0 2px var(--ink); }
.blk.queued { --c: var(--blk); } .blk.queued .spin .f.top { box-shadow: inset 0 0 0 1px var(--line); }
/* #392: finished, waiting for your OK: a low, pale, dashed block at the Done? step (on its way to Done, not there yet) */
.blk.dq { --c: color-mix(in oklab, var(--blk), var(--floor) 40%); } .blk.dq .spin .f.top { box-shadow: inset 0 0 0 2px var(--muted); background-image: repeating-linear-gradient(90deg, var(--c) 0 5px, transparent 5px 8px); }
.blk.dq .spin .f.top > span { color: var(--ink); }
.dqz { position: absolute; border-radius: 8px; border: 1.5px dashed color-mix(in oklab, var(--muted), transparent 35%); pointer-events: none; }
.dql { position: absolute; font: 600 12px/1 var(--mono); letter-spacing: .06em; color: var(--muted); white-space: nowrap; }
.dql b { margin-left: 6px; color: var(--ink); }
.blk.work { --c: var(--work); } .blk.work .f.top > span { color: var(--bg); }
.blk.you { --c: var(--you); } .blk.you .f.top > span { color: var(--you-ink); }
/* the account a task runs on: a coloured lid (a ring round its top, a band round the top of its sides) */
.blk[data-acct] .spin .f.top { box-shadow: inset 0 0 0 3px var(--acct); }
.blk[data-acct] .spin .f.s { background-image: linear-gradient(to bottom, var(--acct) 0 5px, transparent 5px); }
.blk[data-acct] .spin .f.e { background-image: linear-gradient(to right, var(--acct) 0 5px, transparent 5px); }
.blk[data-acct] .spin .f.w { background-image: linear-gradient(to left, var(--acct) 0 5px, transparent 5px); }
.blk[data-acct]:focus-visible .spin .f.top { box-shadow: inset 0 0 0 3px var(--acct), inset 0 0 0 5px var(--ink); }
/* a ring on the floor where something was pressed */
.ripple { position: absolute; border-radius: 50%; border: 3px solid var(--rc); pointer-events: none; opacity: 0; }
/* A task that needs you turns slowly and floats, without end, until you act on it (the operator asked
   for this, 4 Nov, and for it smooth); its number turns back the other way so it stays upright. Any change
   inside the 3D table makes the browser redraw all of it, about 0.8% of a core per frame a second on this
   laptop's GPU, so the motion control (data-motion on the stage) sets the frame rate:
     Smooth (default)  24 changes a second (film rate), under half a pixel each: reads as continuous. It was 30
                       (~20% of a core) until the lanes became a staircase and the back a dais (5 Nov): those
                       faces cost about a third more per frame, so 24 keeps it near ~25% (60 would be ~50%).
                       Eased to Light while the machine is under load.
     Light             3 a second, a slow tick. ~9%, inside the 15% budget.
     Still             nothing moves. ~1%.
   Every block changes on the same clock (upsert sets the delay), so more of them add no frames. Reduced
   motion starts Still; a pick made on the control still wins. tests/archive_3d.mjs weighs Smooth and Light. */
.stage { --mo-turn: steps(384); --mo-float: steps(17); }
.stage[data-motion="light"] { --mo-turn: steps(48); --mo-float: steps(2); }
.blk .spin { position: absolute; left: 0; top: 0; transform-style: preserve-3d; transform-origin: 22px 22px 0; }
.blk.you .bob { animation: beckon-float 5.6s var(--mo-float) infinite alternate; }
.blk.you .spin { animation: beckon-turn 16s var(--mo-turn) infinite; }
.blk.you .f.top > span { animation: beckon-upright 16s var(--mo-turn) infinite; }
.stage[data-motion="still"] .blk.you .bob, .stage[data-motion="still"] .blk.you .spin, .stage[data-motion="still"] .blk.you .f.top > span { animation: none; }
/* Priority (5 Nov: "difficult to focus on the more important ones first"). The floor of the working lanes is a
   staircase, four steps up from the ground (the operator: "the steps need to be on the ground of the section.
   Like staircase … 4 steps for each priority", after flags, then a stool under each block, were hard to read):
   P4 on the ground at the front, then P3, P2, P1, and P0 on the top step at the back. A block stands on its
   priority's step, so a lane reads front to back, least to most important, and nothing tall hides another.
   The staircase is one set of four steps across the six working lanes (Done stays flat for its piles), with the
   lanes painted up it: 16 faces in all, where a step per lane would be 112. P3 and P4 step back too, faded, and
   one that needs you keeps still. */
.dais { --c: var(--floor); }
.dais > .box > .f.top { background: radial-gradient(circle, var(--line) 1px, transparent 1.4px) 0 0 / 32px 32px, var(--floor); }
.dais > .box > .f.s { background: color-mix(in oklab, var(--floor), #000 18%); }
.stairs .step { --c: var(--floor); }
.stairs .step > .f.top { background: var(--lanes), var(--floor); display: block; }
.stairs .step > .f.s { background: var(--risers), color-mix(in oklab, var(--floor), #000 18%); }
.step-l { position: absolute; font: 700 13px/1 var(--mono); letter-spacing: .02em; color: var(--muted); white-space: nowrap; }
.stairs .step-l { left: 5px; bottom: 9px; }
.step-l.p0 { color: var(--bad); } .step-l.p1 { color: var(--warn); }
.stage.narrow .step-l { font-size: 20px; }
.blk.faded.work { --c: color-mix(in oklab, var(--work), var(--floor) 58%); }
.blk.faded.you { --c: color-mix(in oklab, var(--you), var(--floor) 52%); }
.blk.faded.queued .f.top > span, .blk.faded .f.top > span { opacity: .7; }
.blk.you.faded .bob, .blk.you.faded .spin, .blk.you.faded .f.top > span { animation: none; }
.legend .lg-steps { width: 16px; height: 12px; border-radius: 0; vertical-align: -2px;
  background: linear-gradient(var(--muted), var(--muted)) 0 100% / 4px 3px no-repeat, linear-gradient(var(--muted), var(--muted)) 4px 100% / 4px 6px no-repeat,
              linear-gradient(var(--muted), var(--muted)) 8px 100% / 4px 9px no-repeat, linear-gradient(var(--bad), var(--bad)) 12px 100% / 4px 12px no-repeat; }
.stage.narrow .legend .lg-p { display: none; }
/* the float eases in and out: half a cosine from 3px to 17px in eight straight pieces, each stepped */
@keyframes beckon-float { 0% { transform: translateZ(3px); } 12.5% { transform: translateZ(3.53px); } 25% { transform: translateZ(5.05px); }
  37.5% { transform: translateZ(7.32px); } 50% { transform: translateZ(10px); } 62.5% { transform: translateZ(12.68px); }
  75% { transform: translateZ(14.95px); } 87.5% { transform: translateZ(16.47px); } 100% { transform: translateZ(17px); } }
@keyframes beckon-turn { to { transform: rotateZ(360deg); } }
@keyframes beckon-upright { from { transform: rotate(calc(-1 * var(--spin))); } to { transform: rotate(calc(-1 * var(--spin) - 360deg)); } }

/* the archive: finished work filed into three piles in the Done lane, by when it finished (today, the
   past 7 days, earlier). One box a pile, 3px a task, its sides striped like a stack of records. */
.pile { --c: color-mix(in oklab, var(--blk), var(--floor) 30%); cursor: pointer; outline: none; }
.pile .f.s { background: repeating-linear-gradient(to top, color-mix(in oklab, var(--c), #000 13%) 0 2px, var(--line) 2px 3px); }
.pile .f.w { background: repeating-linear-gradient(to right, color-mix(in oklab, var(--c), #000 27%) 0 2px, var(--line) 2px 3px); }
.pile .f.e { background: repeating-linear-gradient(to left, color-mix(in oklab, var(--c), #000 21%) 0 2px, var(--line) 2px 3px); }
.pile .f.top { box-shadow: inset 0 0 0 1px var(--line); }
.pile .f.top > span { display: flex; flex-direction: column; align-items: center; gap: 5px; }
.pile .f.top b { font: 600 19px/1 var(--mono); }
.pile .f.top small { font: 500 9.5px/1 var(--mono); letter-spacing: .12em; text-transform: uppercase; color: var(--muted); }
.pile.empty .f.top { background: transparent; } .pile.empty .f.top b { color: var(--muted); font-weight: 500; }
.pile:hover .f.top, .pile:focus-visible .f.top { box-shadow: inset 0 0 0 2px var(--ink); }

/* the console (#139): a panel along the front edge, sloped toward you (its sections and lamps, the page's .mcon, are
   painted on it: one layer, never animated at rest), and its left end, a wedge; the slab grows under it */
.con3 { transform-origin: 50% 100%; backface-visibility: hidden; }
.con3-end { position: absolute; left: 0; top: 0; transform-origin: 0 0; clip-path: polygon(0 0, 100% 0, 0 100%);
  background: color-mix(in oklab, var(--lane), #000 24%); }

/* narrow screens: everything on the table reads bigger */
.stage.narrow .mark { font-size: 26px; } .stage.narrow .mark small { font-size: 22px; }
.stage.narrow .f.top > span { font-size: 22px; }
.stage.narrow .gf .f.s { font-size: 12px; letter-spacing: .08em; padding: 8px 8px 13px; } .stage.narrow .gf .f.s small { font-size: 12px; }
@media (prefers-reduced-motion: reduce) {  /* the attention motion starts Still here (the page), and a pick on the control wins; the
  drop-in, the springs, the rings, the landing squash and Varys's bow and hop are skipped (script) */
  .board, .fit, .bar, .lane, .blk .bob { transition: none !important; }
  .gf.busy .lamp { animation: none !important; }
}`;

  SCENE.register('3d', function make(ctx) {
    const { stage, REDUCED } = ctx;
    const { BW, BD, LANES, LANE_NAMES, SHEET, DQ, LANE_W, LANE_GAP, LANE_X0, LANE_Y0, LANE_D, COL_X, CUBE, HEIGHT, RISE, STAIR_X0, STAIR_X1, STAIR_FRONT,
      YOU, DONE_X, PILE_W, PILE_D, PILES, ACCT_NAMES, ACCT_SLOTS_3D, ACCT_MAX_3D, acctVar, capsOf, kindOf, setText } = SCENE;
    if (!document.getElementById('gf-scene3d-css')) document.head.append(h('style', { id: 'gf-scene3d-css' }, CSS));
    const PERSP = 2600, TALL = 150, DAIS = 5 * RISE, PER_TASK = 3, PILE_MAX = 40;
    const ROW_Y = [510, 456];
    // a block that needs you turns, so it is a little smaller: its diagonal must fit the spacing, or two of them
    // side by side (one clock, one angle) cut into each other around 45 degrees
    const TURN_CUBE = Math.floor(Math.min(COL_X[1] - COL_X[0], ROW_Y[0] - ROW_Y[1]) / Math.SQRT2);
    const ACCT_X = Object.fromEntries(ACCT_NAMES.slice(0, ACCT_MAX_3D).map((n, i) => [n, ACCT_SLOTS_3D[i]])), ACCT_Y = 52, BAR = 40, BAR_GAP = 14;

    const fitEl = h('div', { class: 'fit', id: 'fit' }), board = h('div', { class: 'board', id: 'board' });
    fitEl.append(board);
    // write only what changed: any write inside the 3D table makes the browser recomposite all of it
    const place = (el, x, y, z = 0) => { el.style.transform = `translate3d(${x}px, ${y}px, ${z}px)`; return el; };
    function box(w, d, hgt, faces = {}) {
      return h('div', { class: 'box', style: `--w:${w}px;--d:${d}px;--h:${hgt}px` },
        h('i', { class: 'f top' }, faces.top || null), h('i', { class: 'f s' }, faces.s || null),
        h('i', { class: 'f e' }), h('i', { class: 'f w' }));
    }
    const shadow = (w, d) => h('i', { class: 'sh', style: `--sw:${w}px;--sd:${d}px` });

    // the table, its lanes and the instruments: built once. The lanes and every label are painted into the
    // table top, one layer, not layers of their own: each layer in the 3D table is redrawn on every frame of
    // motion, and these flat ones were a fifth of that cost (GF-24).
    const slab = place(h('div', { class: 'obj slab' }, box(BW, BD, 16)), 0, 0, -16);
    board.append(slab);
    const slabBox = slab.firstChild;
    const floor = slab.querySelector('.f.top');
    const onFloor = (el, x, y) => { el.style.left = x + 'px'; el.style.top = y + 'px'; floor.append(el); return el; };
    const laneEls = {};
    LANES.forEach(([k, name, short], i) => {
      const x = LANE_X0 + i * (LANE_W + LANE_GAP);
      const lane = onFloor(h('div', { class: 'lane', style: `width:${LANE_W}px;height:${LANE_D}px` }), x, LANE_Y0);
      const count = h('b'), more = h('small', { class: 'more-l' });  // more: "10 more", when the lane can't show them all (#64)
      const mark = onFloor(h('div', { class: 'mark' }, h('span', { class: 'long' }, name), h('span', { class: 'short' }, short), count, more), x + 14, LANE_Y0 + LANE_D - 32);
      laneEls[k] = { lane, mark, count, more };
    });
    // #392: the Lists lane's sheet lies flat on its lane; the Done? step marks the front of the Done lane
    const sheet = SCENE.makeSheet({ rows: 5, w: SHEET.w, d: SHEET.d });
    onFloor(sheet.el, SHEET.x, SHEET.y);
    onFloor(h('div', { class: 'dqz', style: `width:${LANE_W - 8}px;height:${DQ.rows * DQ.pitch + 8}px` }), DQ.x + 4, DQ.y - 6);
    const dqCount = h('b');
    onFloor(h('div', { class: 'dql', 'data-kind': 'dqlabel' }, 'Done?', dqCount), DQ.x + 8, DQ.y - 22);
    // the back of the table is a dais, one step above P0: Varys and the usage bars stand on it, so the
    // staircase climbs to them instead of hiding them
    const dais = place(h('div', { class: 'obj dais' }, box(BW, LANE_Y0, DAIS)), 0, 0, 0);
    board.append(dais);
    const daisTop = dais.querySelector('.f.top');
    const onDais = (el, x, y) => { el.style.left = x + 'px'; el.style.top = y + 'px'; daisTop.append(el); return el; };
    // the staircase: four steps (P3 … P0) across the six working lanes, sized each render by how many tasks a band
    // holds. Each step is only as deep as its own band and stands from the ground (a slab under every step above it
    // would draw the same tops four times over)
    const stairs = place(h('div', { class: 'obj stairs' }), STAIR_X0, LANE_Y0, 0);
    const stepEls = [1, 2, 3, 4].map(k => {
      const el = box(STAIR_X1 - STAIR_X0, 54, k * RISE, { top: h('span', { class: 'step-l p' + (4 - k) }, 'P' + (4 - k)) });
      el.classList.add('step');
      return el;
    });
    stairs.append(...stepEls);
    board.append(stairs);
    const groundL = onFloor(h('div', { class: 'step-l p4' }, 'P4'), STAIR_X0 + 5, STAIR_FRONT - 22);
    // the lanes painted up the steps (their colour per lane: a lane with work waiting on you is warm)
    const laneStops = (shade) => 'linear-gradient(to right, ' + LANES.slice(1, 6).map((_, i) => {
      const a = LANE_X0 - STAIR_X0 + (i + 1) * (LANE_W + LANE_GAP), c = shade ? `color-mix(in oklab, var(--l${i}), #000 ${shade}%)` : `var(--l${i})`;
      return `transparent ${a}px, ${c} ${a}px ${a + LANE_W}px, transparent ${a + LANE_W}px`;
    }).join(', ') + ')';
    stairs.style.setProperty('--lanes', laneStops(0)); stairs.style.setProperty('--risers', laneStops(18));
    let stairSig = '';
    // the archive: finished work filed into three piles in the Done lane, by when it finished
    const piles = {};
    for (const [k, name, short, y] of PILES) {
      const n = h('b', {}, '0'), x = DONE_X + (LANE_W - PILE_W) / 2;
      const bx = box(PILE_W, PILE_D, PER_TASK, { top: h('span', {}, n, h('small', {}, short)) });
      const el = place(h('div', { class: 'obj pile empty', 'data-kind': 'pile', 'data-pile': k, tabindex: 0, role: 'button', 'aria-label': `${name}: finished tasks` },
        bx), x, y);  // no shadow: a lane covers it (as it does a task's), so it would only cost a layer
      board.append(el);
      piles[k] = { el, n, bx, x, y, name, count: null };
    }
    const pileH = (n) => Math.max(PER_TASK, Math.min(n, PILE_MAX) * PER_TASK);
    function renderPiles(a) {
      for (const [k, P] of Object.entries(piles)) {
        const n = a[k] || 0;
        if (P.count === n) continue;
        P.count = n;
        setText(P.n, String(n));
        P.el.classList.toggle('empty', !n);
        P.bx.style.setProperty('--h', pileH(n) + 'px');
        P.el.setAttribute('aria-label', `${P.name}: ${n} finished task${n === 1 ? '' : 's'}`);
      }
    }
    // a task that just finished hops onto today's pile and flattens into it, then is gone from the table
    function fileAway(o) {
      const P = piles.today, x = P.x + (PILE_W - CUBE) / 2, y = P.y + (PILE_D - CUBE) / 2, z = pileH(P.count || 0);
      o.el.style.pointerEvents = 'none';
      const a = o.el.animate([{ transform: `translate3d(${o.x}px, ${o.y}px, ${o.z || 0}px)` },
        { transform: `translate3d(${(o.x + x) / 2}px, ${(o.y + y) / 2}px, 120px)`, offset: .5 },
        { transform: `translate3d(${x}px, ${y}px, ${z}px) scale3d(.95, .95, .06)` }], { duration: 1100, easing: 'cubic-bezier(.3, .7, .3, 1)', fill: 'forwards' });
      a.onfinish = () => o.el.remove();
    }
    const gfState = h('small', {}, '');
    const tux = h('div', { class: 'tux', 'aria-hidden': 'true' }, h('i', { class: 'lapel l' }), h('i', { class: 'lapel r' }), h('i', { class: 'shirt' }),
      h('i', { class: 'bow' }), ...[21, 30, 39].map(y => h('i', { class: 'stud', style: `top:${y}px` })));
    const gf = place(h('div', { class: 'obj gf', 'data-kind': 'gf', tabindex: 0, role: 'button', 'aria-label': 'Varys: talk to it' },
      shadow(110, 110), box(110, 110, 120, { s: [tux, h('i', { class: 'lamp' }), h('span', {}, 'Varys'), gfState, h('span', { class: 'gf-ctx' }, h('i'))] })), 445, 40, DAIS);
    board.append(gf);
    const GF_TOP = 120;  // its top, for fitting the view
    const gfBox = gf.querySelector(':scope > .box');
    const accts = {};
    for (const [name, x] of Object.entries(ACCT_X)) {
      const bars = {};
      ['five_hour', 'seven_day'].forEach((k, i) => {
        const label = h('span', {}, '');
        const el = h('div', { class: 'obj bar', 'data-kind': 'acct', 'data-press': '', 'data-acct': name, style: `--acct:${acctVar(name)}` }, box(BAR, BAR, TALL, { top: label }));
        const bx = x + i * (BAR + BAR_GAP);
        const tube = place(h('div', { class: 'obj tube', style: '--cap:90%' }, box(BAR + 6, BAR + 6, TALL)), bx - 3, ACCT_Y - 3, DAIS);
        board.append(place(h('div', { class: 'obj' }, shadow(BAR, BAR)), bx, ACCT_Y, DAIS), el, tube);
        bars[k] = { el, label, x: bx, tube };
        el.style.transform = `translate3d(${bx}px, ${ACCT_Y}px, ${DAIS}px) scaleZ(.02)`;
      });
      const mark = onDais(h('div', { class: 'mark', 'data-kind': 'acct', 'data-acct': name, style: `--acct:${acctVar(name)}` }, name, h('small', {}, '')), x - 6, ACCT_Y + BAR + 22);
      accts[name] = { bars, mark, x };
    }

    // ── the view: tilt and spin, fitted to the stage with plain projection maths ──────────────────
    // a page may give its own camera, padding and place to keep the view (#215: the phone, portrait, spin -65 fills it best)
    const NARROW = () => stage.clientWidth < 600;
    const HOME = () => ctx.home || (NARROW() ? { tilt: 50, spin: -10 } : { tilt: 55, spin: -26 });
    const VIEW_KEY = ctx.viewKey || 'gf3d-view';
    let view = HOME();
    try { const v = JSON.parse(localStorage.getItem(VIEW_KEY) || 'null'); if (v && isFinite(v.tilt) && isFinite(v.spin)) view = v; } catch (e) { /* no storage */ }
    function project(x, y, z, v) {
      const s = v.spin * Math.PI / 180, t = v.tilt * Math.PI / 180;
      x -= BW / 2; y -= BD / 2;
      const x1 = x * Math.cos(s) - y * Math.sin(s), y1 = x * Math.sin(s) + y * Math.cos(s);
      const y2 = y1 * Math.cos(t) - z * Math.sin(t), z2 = y1 * Math.sin(t) + z * Math.cos(t);
      const f = PERSP / (PERSP - z2);
      return [x1 * f, y2 * f];
    }
    function fit() {
      const W = stage.clientWidth, H = stage.clientHeight;
      const pad = ctx.pad ? ctx.pad() : NARROW() ? { t: 74, b: 26, l: 6, r: 6 } : { t: Math.max(104, ctx.top()), b: 40, l: 24, r: 24 };
      const pts = [], front = BD + conDepth;  // the console (#139) makes the table deeper
      for (const [x, y] of [[0, 0], [BW, 0], [0, front], [BW, front]]) pts.push(project(x, y, 0, view), project(x, y, -16, view));
      for (const [x, y] of [[100, 20], [900, 20], [100, 190], [900, 190]]) pts.push(project(x, y, DAIS + TALL, view));
      pts.push(project(500, 95, DAIS + GF_TOP, view));
      const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
      const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
      const k = Math.min((W - pad.l - pad.r) / (maxX - minX), (H - pad.t - pad.b) / (maxY - minY));
      fitEl.style.setProperty('--k', k.toFixed(4));
      fitEl.style.setProperty('--dx', ((pad.l - pad.r) / 2 - k * (minX + maxX) / 2).toFixed(1) + 'px');
      fitEl.style.setProperty('--dy', ((pad.t - pad.b) / 2 - k * (minY + maxY) / 2).toFixed(1) + 'px');
    }
    function setView(v, save) {
      view = { tilt: Math.max(20, Math.min(78, v.tilt)), spin: Math.max(-70, Math.min(70, v.spin)) };
      board.style.setProperty('--tilt', view.tilt + 'deg'); board.style.setProperty('--spin', view.spin + 'deg');
      if (save) try { localStorage.setItem(VIEW_KEY, JSON.stringify(view)); } catch (e) { /* no storage */ }
    }
    // start flat and seen from above; the table tilts up once the first state is in
    board.style.setProperty('--tilt', '0deg'); board.style.setProperty('--spin', '0deg');
    // drag to turn (only touches two custom properties; nothing else runs)
    let turnFrom = null;
    const turn = {
      start() { turnFrom = { ...view }; board.classList.add('live'); },
      move(dx, dy) { if (turnFrom) setView({ tilt: turnFrom.tilt - dy * .18, spin: turnFrom.spin + dx * .22 }); },
      end() { board.classList.remove('live'); if (turnFrom) setView(view, true); turnFrom = null; },
    };
    function reset() { setView(HOME(), true); fit(); }

    // ── contact: every one of these is finite and runs once; reduced motion skips them ──────────────
    const SPRING = [{ scale: '1 1 1' }, { scale: '1.12 1.12 .7', offset: .22 }, { scale: '.95 .95 1.12', offset: .52 }, { scale: '1.02 1.02 .97', offset: .8 }, { scale: '1 1 1' }];
    const SQUASH = [{ scale: '1 1 1' }, { scale: '1.1 1.1 .76', offset: .3 }, { scale: '.97 .97 1.06', offset: .66 }, { scale: '1 1 1' }];
    const boxOf = (el) => el.querySelector('.spin > .box') || el.querySelector(':scope .box') || el;  // the block itself
    function ripple(x, y, size, color, ms = 700, z = 0) {
      if (REDUCED) return;
      const r = h('div', { class: 'obj ripple', style: `--rc:${color};width:${size}px;height:${size}px;left:${-size / 2}px;top:${-size / 2}px` });
      board.append(r);
      r.animate([{ transform: `translate3d(${x}px, ${y}px, ${z + 1}px) scale(.5)`, opacity: .95 }, { transform: `translate3d(${x}px, ${y}px, ${z + 1}px) scale(1.9)`, opacity: 0 }],
        { duration: ms, easing: 'cubic-bezier(.2, .7, .3, 1)', id: 'ripple' }).onfinish = () => r.remove();
    }
    function contact(el) {
      if (REDUCED) return;
      if (el.dataset.kind === 'gf') { bowGf(); return; }
      if (el.closest('.mcon')) { SCENE.springLamp(el); return; }
      boxOf(el).animate(SPRING, { duration: 520, easing: 'ease-out', id: 'boing' });
      if (el.dataset.id) {
        const o = tasks.get(Number(el.dataset.id)); if (!o) return;
        ripple(o.x + CUBE / 2, o.y + CUBE / 2, 64, o.acct ? acctVar(o.acct) : o.key.startsWith('you') ? 'var(--you)' : 'var(--ink)', 700, o.z || 0);
      } else if (el.dataset.kind === 'pile') {
        const P = piles[el.dataset.pile]; ripple(P.x + PILE_W / 2, P.y + PILE_D / 2, 110, 'var(--muted)');
      } else if (el.classList.contains('bar')) {
        const b = Object.values(accts[el.dataset.acct].bars).find(x => x.el === el); ripple(b.x + BAR / 2, ACCT_Y + BAR / 2, 70, acctVar(el.dataset.acct), 700, DAIS);
      }
    }
    // a block that lands squashes, and a little dust rings out
    function land(o, dust = true) {
      if (REDUCED || !o.el.isConnected) return;
      boxOf(o.el).animate(SQUASH, { duration: 380, easing: 'ease-out', id: 'land' });
      if (dust) ripple(o.x + CUBE / 2, o.y + CUBE / 2, 52, 'color-mix(in oklab, var(--muted), transparent 40%)', 520, o.z || 0);
    }
    // Varys bows when pressed (then the chat opens), and gives a little hop when it starts working
    function bowGf() {
      if (REDUCED) return;
      gfBox.animate([{ transform: 'none' }, { transform: 'rotateX(-13deg)', offset: .32, easing: 'cubic-bezier(.4, 0, .6, 1)' },
        { transform: 'rotateX(-9deg)', offset: .58 }, { transform: 'rotateX(1.5deg)', offset: .86 }, { transform: 'none' }],
        { duration: 950, easing: 'cubic-bezier(.3, .7, .3, 1)', id: 'bow' });
    }
    function hopGf() {
      if (REDUCED) return;
      gfBox.animate([{ transform: 'none' }, { transform: 'translateZ(16px) scale3d(.97, .97, 1.04)', offset: .4 },
        { transform: 'translateZ(0) scale3d(1.04, 1.04, .9)', offset: .75 }, { transform: 'none' }], { duration: 620, easing: 'ease-out', id: 'hop' });
    }

    // ── the console (#139): the monitors on a panel along the front edge ──────────────────────────────
    // One panel, sloped toward you (24°; less with two rows, so its back edge never rises over the lanes' names), and its
    // left end; written again only when what it shows changes. A lamp that turned red flares once (the page's flare).
    const CON_RISE = 27;
    const conEl = h('div', { class: 'mcon con3', 'aria-label': 'Monitors' }), conEnd = h('i', { class: 'con3-end', 'aria-hidden': 'true' });
    let conSig = '', conDepth = 0, conEls = new Map();
    function renderConsole(C, flips) {
      const sig = C ? JSON.stringify(C) : '';
      if (sig !== conSig) {
        conSig = sig;
        if (!C) { conEl.remove(); conEnd.remove(); conEls = new Map(); }
        else {
          const a = Math.min(24 * Math.PI / 180, Math.asin(Math.min(1, CON_RISE / C.face)));
          const fp = C.face * Math.cos(a), rise = C.face * Math.sin(a), yBack = BD + (C.depth - fp) / 2;
          conEl.style.cssText = `width:${C.w}px;height:${C.face}px;transform:translate3d(${C.x0}px, ${(yBack + fp - C.face).toFixed(1)}px, .6px) rotateX(${(-a * 180 / Math.PI).toFixed(2)}deg)`;
          conEnd.style.cssText = `width:${rise.toFixed(1)}px;height:${fp.toFixed(1)}px;transform:translate3d(${C.x0}px, ${yBack.toFixed(1)}px, 0px) rotateY(-90deg)`;
          conEls = SCENE.drawConsole(conEl, C);
          if (!conEl.isConnected) board.append(conEnd, conEl);
        }
        const d = C ? C.depth : 0;
        if (d !== conDepth) { conDepth = d; slabBox.style.setProperty('--d', (BD + d) + 'px'); if (!firstFit) fit(); }
      }
      if (C && flips && flips.length) SCENE.flare(conEls, flips);
    }

    // ── state → the table ─────────────────────────────────────────────────────────────────────────
    const tasks = new Map();
    let first = !ctx.quiet, firstFit = true, dropN = 0;
    // "+N": the tasks of one priority a lane has no room for (#64); pressing it opens the lane's whole list
    const mores = new Map();
    function moreTile(k, p, n, [x, y, z], li) {
      const key = k + p;
      let o = mores.get(key);
      if (n <= 0) { if (o) { o.el.remove(); mores.delete(key); } return; }
      const name = LANE_NAMES[k];
      if (!o) {
        o = { el: h('div', { class: 'obj more', 'data-kind': 'more', 'data-lane': k, 'data-p': p, tabindex: 0, role: 'button' }) };
        board.append(o.el); mores.set(key, o);
      }
      if (o.n !== n) {
        o.el.replaceChildren(box(CUBE, CUBE, HEIGHT.M, { top: h('span', {}, '+' + n) }));  // a block's height: seen over its neighbours
        o.el.setAttribute('aria-label', `${n} more ${k === 'done_check' ? '' : 'P' + p + ' '}task${n === 1 ? '' : 's'} in ${name}: open the lane's list`);
        o.n = n;
      }
      const to = `translate3d(${x}px, ${y}px, ${z}px)`;
      if (o.tf !== to) { o.el.style.transform = to; o.tf = to; }
    }
    function upsert(t, x, y, z = 0) {
      let o = tasks.get(t.id);
      if (!o) {
        o = { el: h('div', { class: 'obj blk', 'data-id': t.id, tabindex: 0, role: 'button' }), fresh: !first };
        board.append(o.el); tasks.set(t.id, o);
      }
      const kind = kindOf(t), hgt = kind === 'done' ? 6 : kind === 'dq' ? 14 : (HEIGHT[t.size] || 30), pr = t.prio ?? 2, dq = SCENE.isDoneQ(t), key = kind + hgt + 'p' + pr + (dq ? 'q' : '');
      if (o.key !== key) {
        o.el.className = 'obj blk ' + kind + (pr >= 3 && kind !== 'done' ? ' faded' : '');
        // one clock for every block that asks for you: they change together, so more of them add no frames.
        // No shadow: the lane covers it.
        const turnD = `animation-delay:-${(Date.now() % 16000) / 1000}s`, float = `animation-delay:-${(Date.now() % 11200) / 1000}s`;
        const side = kind === 'you' ? TURN_CUBE : CUBE;
        const b = box(side, side, hgt, { top: h('span', { style: turnD }, String(t.id), dq ? h('i', { class: 'dq' }, ' ✓?') : null) });
        if (side !== CUBE) { b.style.left = b.style.top = (CUBE - side) / 2 + 'px'; }  // centred in its cell, on the turning axis
        o.el.replaceChildren(h('div', { class: 'bob', style: float }, h('div', { class: 'spin', style: turnD }, b)));
        o.key = key;
      }
      o.t = t;
      const acct = t.session && t.session_account || '';  // the account it runs on: the lid's colour
      if (o.acct !== acct) {
        if (acct) { o.el.dataset.acct = acct; o.el.style.setProperty('--acct', acctVar(acct)); }
        else { delete o.el.dataset.acct; o.el.style.removeProperty('--acct'); }
        o.acct = acct;
      }
      const al = SCENE.taskLabel(t, acct);
      if (o.el.getAttribute('aria-label') !== al) o.el.setAttribute('aria-label', al);
      const to = `translate3d(${x}px, ${y}px, ${z}px)`;
      if (!REDUCED && o.x != null && (o.x !== x || o.y !== y || o.z !== z)) {
        const lift = Math.abs(o.x - x) > LANE_W / 2 ? 90 : 24;  // a real hop between lanes, a shuffle (or a climb) within one
        o.el.animate([{ transform: `translate3d(${o.x}px, ${o.y}px, ${o.z}px)` },
          { transform: `translate3d(${(o.x + x) / 2}px, ${(o.y + y) / 2}px, ${Math.max(o.z, z) + lift}px)`, offset: .45 }, { transform: to }],
          { duration: lift > 30 ? 950 : 500, easing: 'cubic-bezier(.3, .7, .3, 1)', id: 'hop' }).onfinish = () => land(o, lift > 30);
      } else if (!REDUCED && o.x == null && o.fresh) {
        o.el.animate([{ transform: `translate3d(${x}px, ${y}px, ${z + 220}px)` }, { transform: to }], { duration: 700, easing: 'cubic-bezier(.25, .9, .35, 1.15)' }).onfinish = () => land(o);
      } else if (!REDUCED && o.x == null && first) {  // the first load: the blocks drop in, one after another
        const up = `translate3d(${x}px, ${y}px, ${z + 260}px)`;
        o.el.animate([{ transform: up, opacity: 0 }, { transform: up, opacity: 1, offset: .02 }, { transform: to }],
          { duration: 620, delay: 250 + dropN++ * 55, easing: 'cubic-bezier(.55, 0, .8, .35)', fill: 'backwards', id: 'drop' }).onfinish = () => land(o);
      }
      if (o.tf !== to) { o.el.style.transform = to; o.tf = to; } o.x = x; o.y = y; o.z = z;
    }
    function render(S, L) {
      const seen = new Set();
      // the staircase: how deep each band is, from the most tasks of one priority in any lane
      const bands = L.bands;
      const sig = JSON.stringify(bands.front.map(Math.round));
      if (sig !== stairSig) {
        stairSig = sig;
        stepEls.forEach((el, i) => {  // step k = i + 1 holds P(4-k): from the band behind it to its own front
          const p = 3 - i, back = p ? bands.front[p - 1] : LANE_Y0;
          el.style.setProperty('--d', Math.round(bands.front[p] - back) + 'px');
          el.style.transform = `translateY(${Math.round(back - LANE_Y0)}px)`;
        });
        groundL.style.top = Math.round(STAIR_FRONT - 22) + 'px';
      }
      LANES.slice(1, 6).forEach(([k], i) => {
        const c = L.lanes[k].hot ? 'color-mix(in oklab, var(--you) 13%, var(--floor))' : 'var(--lane)';
        if (stairs.style.getPropertyValue('--l' + i) !== c) stairs.style.setProperty('--l' + i, c);
      });
      // each block on its priority's step, two to a row, the first at the front of its band. A band with more than it
      // holds keeps its last slot for a "+N" tile that opens the whole lane (#64: every task one press away)
      for (const it of L.items) { seen.add(it.t.id); upsert(it.t, it.x, it.y, (4 - it.p) * RISE); }
      for (const m of L.mores) moreTile(m.k, m.p, m.n, [m.x, m.y, (4 - m.p) * RISE], m.li);
      LANES.forEach(([k]) => {
        const ln = L.lanes[k], E = laneEls[k];
        E.lane.classList.toggle('hot', ln.hot); E.mark.classList.toggle('hot', ln.hot);
        setText(E.count, ln.count ? String(ln.count) : '');
        if (k === 'done') return;  // filed, not laid out: the piles show it, and the lane counts the whole archive
        setText(E.more, ln.hidden ? `${ln.hidden} more` : '');
        const over = ln.hidden > 0;  // the lane's name opens its list too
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

      // Varys
      const g = S.godfather.session, c = S.godfather.context;
      setGf(g ? g.state : 'down', c && c.pct);

      // accounts
      for (const [name, A] of Object.entries(accts)) {
        const a = S.accounts.find(x => x.name === name);
        A.mark.hidden = !a;
        for (const [k, b] of Object.entries(A.bars)) {
          b.el.hidden = !a; b.tube.hidden = !a; if (!a) continue;
          const c = capsOf(a, k);  // each window its own caps (the weekly one can differ)
          if (b.cap !== c.hard) { b.tube.style.setProperty('--cap', c.hard + '%'); b.cap = c.hard; }
          if (b.launch !== c.launch) { b.tube.style.setProperty('--launch', Math.min(c.launch, c.hard) + '%'); b.launch = c.launch; }
          const u = a.usage || {}, pct = u[k];
          const p = pct == null ? 0 : Math.max(0, Math.min(100, pct));
          b.el.classList.toggle('bad', pct != null && pct >= c.hard);
          b.el.classList.toggle('warn', pct != null && pct >= c.launch && pct < c.hard);
          const tf = `translate3d(${b.x}px, ${ACCT_Y}px, ${DAIS}px) scaleZ(${Math.max(.02, p / 100).toFixed(3)})`;
          if (b.tf !== tf) { b.el.style.transform = tf; b.tf = tf; }
          setText(b.label, pct == null ? '?' : String(Math.round(pct)));
        }
        if (!a) continue;
        const u = a.usage || {}, lvl = (k) => { const c = capsOf(a, k), v = u[k]; return v == null ? '' : v >= c.hard ? 'bad' : v >= c.launch ? 'warn' : ''; };
        const sg = JSON.stringify([u.five_hour, u.seven_day, lvl('five_hour'), lvl('seven_day')]);
        if (A.sig !== sg) {
          A.sig = sg;
          A.mark.lastChild.replaceChildren('5h ', h('b', { class: lvl('five_hour') }, `${u.five_hour ?? '?'}%`), ' · week ', h('b', { class: lvl('seven_day') }, `${u.seven_day ?? '?'}%`));
        }
      }
      renderConsole(L.console, L.flips);
      first = false;
      if (firstFit) {  // the table tilts up once the first state is in
        firstFit = false;
        requestAnimationFrame(() => requestAnimationFrame(() => { setView(view); fit(); }));
      }
    }
    let gfWas = null;
    function setGf(state, pct) {
      if (gfWas && gfWas !== 'busy' && state === 'busy') hopGf();
      gfWas = state;
      gf.classList.toggle('busy', state === 'busy'); gf.classList.toggle('down', state === 'down');
      if (pct != null && gf.dataset.ctx !== String(pct)) { gf.style.setProperty('--ctx', Math.max(0, Math.min(100, pct)) + '%'); gf.dataset.ctx = pct; }
      setText(gfState, (state === 'busy' ? 'working' : state === 'down' ? 'not running' : state) + (pct != null ? ` · context ${pct}%` : ''));
    }
    const legend = [
      h('span', { class: 'lg-p', title: 'Every task has a priority, P0 urgent to P4 someday: set it in its details. Each lane is a staircase: P4 on the ground, P0 on the top step' },
        h('i', { class: 'lg-steps' }), 'steps: P4 ground … P0 top · faded: P3–P4'),
      h('span', { class: 'hint' }, '· drag to turn the table · height = size')];
    return {
      name: '3d', legend, fit, setGf, contact, turn, reset, render, tasks, laneEls, ROW_Y, TURN_CUBE, conEl,  // the last five for the tests
      mount(host) { host.append(fitEl); fit(); },
      unmount() { fitEl.remove(); },
    };
  });
})();
