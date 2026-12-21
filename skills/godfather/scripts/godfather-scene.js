// godfather-scene.js — the scene's layout (#136), served at /scene.js and loaded by every page that draws the table: the
// desk's scene (godfather-3d.html, 3D or 2D) and the phone app (godfather-m.html, #215). #215 moved it here from the desk
// page unchanged, so the phone can stand the same table up: where every task stands (layout), the monitors' console
// (layConsole, drawConsole; its look stays with the desk page, the phone draws no console), the accounts' hues and caps.
// The renderers (/scene3d.js, /scene2d.js) register on window.SCENE when they load; the page makes the one it shows.
// Needs window.GF (common.js) first.
(function () {
const GF = window.GF, { h } = GF;
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;

// ── the scene's layout: one for both renderers (#136) ─────────────────────────────────────────
// The table is 1000 x 640 board pixels. At the back (the top, seen from above) a dais for Varys and the usage bars;
// then one lane per stage, left to right; in the five working lanes the bands P0 (back) … P4 (front), two tasks to a row;
// Lists (#392: the first lane, flat: a sheet of your running lists, where Inbox stood) and Done (three piles, and the Done? step
// before them) are flat. The 3D renderer (/scene3d.js) stands it up as a model with a staircase, the 2D one (/scene2d.js)
// draws it flat, so both show the same counts, bands, slots, "+N" tiles and piles for the same queue.
const BW = 1000, BD = 640;
const LANES = [['lists', 'Lists', 'Lists'], ['planning', 'Planning', 'Plan'], ['plan_ready', 'Your call', 'You'], ['ready', 'Up next', 'Next'],
  ['running', 'Running', 'Run'], ['parked', 'Parked', 'Park'], ['done', 'Done', 'Done']];
const LANE_W = 124, LANE_GAP = 8, LANE_X0 = 42, LANE_Y0 = 200, LANE_D = 410;
const COL_X = [14, 66], CUBE = 44;
const HEIGHT = { S: 22, M: 34, L: 50 };
// the bands (the 3D staircase's steps): a step's rise; they run from the lanes' back edge to the labels' strip in front
const RISE = 14, STAIR_X0 = LANE_X0 + (LANE_W + LANE_GAP) - 20, STAIR_X1 = LANE_X0 + 6 * (LANE_W + LANE_GAP) - LANE_GAP, STAIR_FRONT = 552, PITCH = 54, PITCH_MIN = 46;
const YOU = new Set(['plan_ready', 'parked', 'done_check']), WORK = new Set(['running', 'planning']);
// the accounts in the settings (the page is served with their names). #333: every account gets a pair of bars on the dais
// (3D: up to 6, in these places by order; 2D and the phone: see acctSlots2d); a token seat is an account like any other
const ACCT_NAMES = (() => {
  try { const n = JSON.parse(document.querySelector('meta[name=gf-accounts]').content); if (Array.isArray(n) && n.length) return n; } catch (e) { /* served without */ }
  return ['main', 'second'];
})();
const ACCT_SLOTS_3D = [150, 756, 260, 646, 40, 866];  // x of each account's pair of bars: main and second beside Varys, then outward
const ACCT_MAX_3D = ACCT_SLOTS_3D.length;
// 2D: two accounts get wide bars (96, 604); three or four get narrower ones (class sm) in four places either side of Varys
const ACCT_MAX_2D = 4;
const acctSlots2d = (n) => n <= 2 ? { sm: false, x: [96, 604] } : { sm: true, x: [230, 570, 20, 780] };
// the archive: finished work filed into three piles in the Done lane, by when it finished
const DONE_X = LANE_X0 + 6 * (LANE_W + LANE_GAP), PILE_W = 88, PILE_D = 62;
const PILES = [['today', 'Today', 'today', 382], ['week', 'Past 7 days', '7 days', 294], ['earlier', 'Earlier', 'earlier', 206]];
// #392: the Lists lane's sheet (flat, in the first lane, clear of the stairs' labels), and the Done? step: a finished task waiting
// for your OK stands at the front of the Done lane, just before the piles' way out (the piles are tall in 3D and would hide it at the
// back): one label, then two rows of two (a "+N" tile takes the last slot)
const SHEET = { x: LANE_X0 + 4, y: LANE_Y0 + 8, w: 104, d: LANE_D - 52 };
const DQ = { x: DONE_X, y: LANE_Y0 + 278, rows: 2, pitch: 48 };
// write only what changed: in 3D any write inside the table makes the browser recomposite all of it
const setText = (el, v) => { if (el.textContent !== v) el.textContent = v; };
// an account's hue: a token per account name (--a-main, --a-second), muted for one without
const acctVar = (name) => `var(--a-${String(name).replace(/[^\w-]/g, '')}, var(--muted))`;
// an account's caps for one window (five_hour / seven_day), and the words for them
const capsOf = (a, k) => (a.caps || {})[k] || { launch: a.launch_cap, hard: a.hard_cap };
function capLine(a) {
  const c5 = capsOf(a, 'five_hour'), c7 = capsOf(a, 'seven_day');
  return c5.launch === c7.launch && c5.hard === c7.hard ? `new work stops at ${c5.launch}%, queue work pauses at ${c5.hard}%`
    : `${GF.say('limits.5h')}: new work stops at ${c5.launch}%, pauses at ${c5.hard}% · ${GF.say('limits.week').toLowerCase()}: ${c7.launch}% and ${c7.hard}%`;
}
// #374: a finished task waiting for your OK (done_check), marked ✓?. #392: it stands at the Done? step, at the front of the Done lane
// (still counted as waiting on you; only where it stands moved), and an inbox task waits in Planning (pale: not planned yet).
// laneOf is where a task stands: a lane's key, or 'done_check' for the step
const laneOf = (t) => t.status === 'done_check' ? 'done_check' : t.status === 'inbox' ? 'planning' : t.status;
const isDoneQ = (t) => t.status === 'done_check';
const LANE_NAMES = Object.fromEntries([...LANES.map(([k, n]) => [k, n]), ['done_check', 'Done?']]);
function kindOf(t) { return t.status === 'done_check' ? 'dq' : YOU.has(t.status) ? 'you' : WORK.has(t.status) ? 'work' : t.status === 'done' ? 'done' : 'queued'; }
const taskLabel = (t, acct) => `Task ${t.id}, P${t.prio ?? 2} ${GF.PRIOS[t.prio ?? 2]}: ${t.title} (${isDoneQ(t) ? 'done? waits for your OK' : t.status.replace('_', ' ')})${acct ? ', on ' + acct : ''}`;
// the bands, back to front: P0 … P3 on the steps, P4 on the ground. Each holds a row of two per lane, more rows
// when a lane has more of one priority; spare depth is shared out. Returns each band's front edge and rows.
function layBands(rows) {
  let pitch = PITCH;
  const avail = STAIR_FRONT - LANE_Y0;
  while (rows.reduce((a, b) => a + b, 0) * PITCH_MIN > avail) rows[rows.indexOf(Math.max(...rows))]--;  // what won't fit is counted, not drawn
  const n = rows.reduce((a, b) => a + b, 0);
  pitch = Math.min(PITCH, avail / n);
  const spare = (avail - n * pitch) / 5, front = [];
  let y = LANE_Y0;
  for (let p = 0; p < 5; p++) { y += rows[p] * pitch + spare; front.push(y); }
  front[4] = STAIR_FRONT;
  return { front, rows, pitch };
}
// the queue → where everything stands: each task's slot (x, y on the table; p its band), the "+N" tiles, each lane's
// count, how many it can't show and whether it is waiting on you, and the piles' counts
function layout(S) {
  const by = Object.fromEntries([...LANES.map(([k]) => [k, []]), ['done_check', []]]);
  for (const t of S.tasks) if (by[laneOf(t)]) by[laneOf(t)].push(t);
  by.done.sort((a, b) => (b.finished_at || b.updated_at) - (a.finished_at || a.updated_at));
  by.ready.sort(GF.byPlace);  // Up next stands in the order it will be picked up: its place in the server's line (#137)
  by.done_check.sort((a, b) => (a.prio ?? 2) - (b.prio ?? 2) || (a.id - b.id));
  for (const k of ['planning', 'plan_ready', 'running', 'parked'])  // the most important at the front
    by[k].sort((a, b) => (b.now_flag - a.now_flag) || ((a.prio ?? 2) - (b.prio ?? 2)) || ((a.status === 'inbox') - (b.status === 'inbox')) || (b.score - a.score) || (a.id - b.id));  // #392: in Planning a planner's own come before the waiting ones
  // how deep each band is, from the most tasks of one priority in any lane
  const rows = [0, 1, 2, 3, 4].map(p => Math.max(1, ...LANES.slice(1, 6).map(([k]) => Math.ceil(by[k].filter(t => (t.prio ?? 2) === p).length / 2))));
  const bands = layBands(rows), items = [], mores = [], lanes = {}, archive = S.archive || {};
  const lists = { you: 0, open: 0, top: [], total: 0, ...(S.lists || {}) };
  LANES.forEach(([k], li) => {
    const list = by[k], hot = YOU.has(k) && list.length > 0;
    if (k === 'lists') {  // #392: a sheet of your lists lies here, not tasks; the lane counts the open items
      lanes[k] = { count: lists.open, hidden: 0, hot: lists.you > 0 };
      return;
    }
    if (k === 'done') {  // filed, not laid out: the piles show it, and the lane counts the whole archive
      lanes[k] = { count: (archive.today || 0) + (archive.week || 0) + (archive.earlier || 0), hidden: 0, hot: false };
      // the Done? step, at the back of this lane: up to two rows of two, flat (p 4: no step); the last slot is a "+N" tile
      const dq = by.done_check, cap = DQ.rows * 2, fit = dq.length > cap ? cap - 1 : dq.length;
      const dslot = (j) => [DQ.x + COL_X[j % 2], DQ.y + Math.floor(j / 2) * DQ.pitch];
      dq.forEach((t, j) => { if (j < fit) { const [x, y] = dslot(j); items.push({ t, p: 4, li, k: 'done_check', x, y }); } });
      if (dq.length > fit) { const [x, y] = dslot(fit); mores.push({ k: 'done_check', p: 4, li, n: dq.length - fit, x, y }); }
      lanes.done_check = { count: dq.length, hidden: Math.max(0, dq.length - fit), hot: false };
      return;
    }
    // each task in its priority's band, two to a row, the first at the front of its band. A band with more than it
    // holds keeps its last slot for a "+N" tile that opens the whole lane (#64: every task one press away)
    let hidden = 0;
    const slot = (p, j) => [LANE_X0 + li * (LANE_W + LANE_GAP) + COL_X[j % 2],
      Math.round(bands.front[p] - Math.floor(j / 2) * bands.pitch - bands.pitch + (bands.pitch - CUBE) / 2)];
    for (let p = 0; p < 5; p++) {
      const group = list.filter(t => (t.prio ?? 2) === p), cap = bands.rows[p] * 2;
      const fit = group.length > cap ? cap - 1 : group.length;
      group.forEach((t, j) => {
        if (j >= fit) { hidden++; return; }
        const [x, y] = slot(p, j);
        items.push({ t, p, li, k, x, y });
      });
      const [x, y] = slot(p, fit);
      mores.push({ k, p, li, n: group.length - fit, x, y });
    }
    lanes[k] = { count: list.length, hidden, hot };
  });
  return { by, bands, items, mores, lanes, archive, lists, console: layConsole((S.monitors || {}).lamps) };
}

// ── the console (#139): the monitors along the front of the table ─────────────────────────────
// A strip in front of the lanes (in 3D a panel sloped toward you): a section per group in Home's order, a lamp per
// monitor with its number (an inbox: its new count), "Home ›" at the end. Up to ~17 lamps fit in one row; more take two.
// Past two rows a group over its share folds its normal lamps into "+N ok": red, high or low, learning, draft, failed,
// paused and an inbox with new items keep their own. Board pixels, x from the console's left, so both renderers draw the
// same cells; null with no monitors, and the table is as it was. The board grows by its depth.
const CON = { X0: 14, X1: BW - 14, HOME: 62, PAD: 10, CW: 46, MAXCW: 58, HEAD: 20, ROW: 44, EDGE: 6 };
const foldable = (l) => l.cls === 'normal' || (l.cls === 'inbox' && !l.new);
// a group's line, beside its name: what is red, high or low, failed, new, drafts; else ok (or learning, paused)
function groupSum(ls) {
  const n = (f) => ls.filter(f).length, out = [];
  const red = n(l => l.cls === 'red'), low = n(l => l.cls === 'amber' && /^low/.test(l.state)), high = n(l => l.cls === 'amber') - low;
  const failed = n(l => l.cls === 'error'), drafts = n(l => l.cls === 'draft'), news = ls.reduce((a, l) => a + (l.cls === 'inbox' ? l.new || 0 : 0), 0);
  if (red) out.push([red + ' red', 'bad']);
  if (high) out.push([high + ' high', 'warn']);
  if (low) out.push([low + ' low', 'warn']);
  if (failed) out.push([failed + ' failed', '']);
  if (news) out.push([news + ' new', '']);
  if (drafts) out.push([drafts + (drafts > 1 ? ' drafts' : ' draft'), '']);
  if (!out.length) out.push(ls.some(l => l.cls === 'normal' || l.cls === 'inbox') ? ['ok', 'ok'] : ls.every(l => l.cls === 'paused') ? ['paused', ''] : ['learning', '']);
  return out;
}
function layConsole(lamps) {
  if (!lamps || !lamps.length) return null;
  const AW = CON.X1 - CON.X0 - CON.HOME, MAXG = Math.floor(AW / (CON.CW + 2 * CON.PAD));
  let groups = [];
  for (const l of lamps) {  // they come in Home's order, a group's together
    let g = groups[groups.length - 1];
    if (!g || g.name !== (l.group || 'Other')) groups.push(g = { name: l.group || 'Other', lamps: [] });
    g.lamps.push(l);
  }
  // more groups than sections fit: the last section is "+N groups", one cell that opens Home (and says what is red there)
  if (groups.length > MAXG) {
    const rest = groups.splice(MAXG - 1);
    groups.push({ name: `+${rest.length} groups`, lamps: rest.flatMap(g => g.lamps), more: true });
  }
  // a section's name and line want this much room (11px mono capitals, ~8px each, a 7px gap between the words), up to 150
  const headW = (name, sum) => Math.ceil(8 * (name.length + sum.reduce((a, p) => a + p[0].length, 0)) + 7 * sum.length + 2);
  for (const g of groups) { g.sum = groupSum(g.lamps); g.head = Math.min(150, headW(g.name, g.sum)); }
  const width = (g, c, head, cw = CON.CW) => Math.max(c * cw, head ? g.head : 0) + 2 * CON.PAD;
  const total = (cols, head, cw) => groups.reduce((a, g, i) => a + width(g, cols[i], head, cw), 0);
  let rows = 1, head = true, cols = groups.map(g => g.more ? 1 : g.lamps.length);
  if (total(cols, head) > AW) {
    rows = 2;
    cols = groups.map(g => g.more ? 1 : Math.ceil(g.lamps.length / 2));
    if (total(cols, head) > AW) {
      // fold: each group starts from what it can't fold (its own lamps and one "+N"), then the room left goes, a column
      // at a time, to the group hiding the most
      const need = (g) => { if (g.more) return 1; const keep = g.lamps.filter(l => !foldable(l)).length; return g.lamps.length - keep > 1 ? keep + 1 : g.lamps.length; };
      cols = groups.map(g => Math.max(1, Math.ceil(need(g) / 2)));
      if (total(cols, head) > AW) head = false;  // the names give way first (they end in "…"; the hover has them whole)
      while (total(cols, head) > AW && cols.some(c => c > 1)) cols[cols.indexOf(Math.max(...cols))]--;
      for (;;) {
        let best = -1, most = 0;
        groups.forEach((g, i) => {
          const hid = g.more ? 0 : g.lamps.length - 2 * cols[i];
          if (hid > most) { const c2 = cols.slice(); c2[i]++; if (total(c2, head) <= AW) { best = i; most = hid; } }
        });
        if (best < 0) break;
        cols[best]++;
      }
    }
  }
  let cw = CON.MAXCW;  // room to spare: the lamps spread a little; the rest stays at the end, before Home
  while (cw > CON.CW && total(cols, head, cw) > AW) cw--;
  const sections = [], cells = [];
  let x = 0;
  groups.forEach((g, i) => {
    const c = cols[i], cap = rows * c, w = width(g, c, head, cw);
    let shown = g.lamps, folded = [];
    if (g.more) { shown = []; folded = g.lamps; }
    else if (g.lamps.length > cap) {
      const keep = new Set(g.lamps.filter(l => !foldable(l)).slice(0, cap - 1).map(l => l.id));
      for (const l of g.lamps) if (keep.size < cap - 1) keep.add(l.id);
      shown = g.lamps.filter(l => keep.has(l.id)); folded = g.lamps.filter(l => !keep.has(l.id));
    }
    const list = shown.map(l => ({ kind: 'mon', id: l.id, l }));
    if (folded.length) list.push({ kind: 'fold', n: folded.length, ok: folded.every(foldable), red: folded.some(l => l.cls === 'red'), more: !!g.more });
    list.forEach((it, j) => cells.push({ ...it, group: g.name, x: Math.round(x + CON.PAD + (j % c) * cw), y: CON.HEAD + Math.floor(j / c) * CON.ROW, w: Math.round(cw) }));
    // a narrow section keeps its name and its worst news (red comes first): the rest of its line gives way (the hover has it)
    const sum = g.sum.slice();
    while (sum.length > 1 && headW(g.name, sum) > w - 2 * CON.PAD) sum.pop();
    sections.push({ name: g.name, sum, all: g.sum, x: Math.round(x), w: Math.round(w), n: g.lamps.length, more: !!g.more });
    x += w;
  });
  const face = CON.HEAD + rows * CON.ROW;
  return { x0: CON.X0, w: CON.X1 - CON.X0, home: AW, rows, face, depth: face + 2 * CON.EDGE, sections, cells };
}
const CLS_WORD = { red: 'red', amber: '', normal: '', learning: '', draft: 'draft', paused: '', error: '', inbox: '' };
const monLabel = (l) => `Monitor ${l.group} · ${l.name}: ${l.value}, ${CLS_WORD[l.cls] && !l.state.startsWith(CLS_WORD[l.cls]) ? CLS_WORD[l.cls] + ', ' : ''}${l.state}${l.quiet ? ', quiet for today' : ''}. Open its readings`;
// the console's sections, lamps and "Home ›", drawn into host (the 3D panel or the 2D strip); returns each lamp's element
function drawConsole(host, C) {
  const els = new Map(), kids = [];
  for (const s of C.sections) {
    const words = s.all.map(p => p[0]).join(', ');
    kids.push(h('i', { class: 'mc-sec', style: `left:${s.x}px;width:${s.w}px` }),
      h('div', { class: 'mc-head', role: 'button', tabindex: 0, style: `left:${s.x + CON.PAD}px;width:${s.w - 2 * CON.PAD}px`,
        ...(s.more ? { 'data-kind': 'home', 'aria-label': `${s.name}: ${words}. Open Home` } : { 'data-kind': 'mgrp', 'data-group': s.name, 'aria-label': `${s.name}: ${s.n} monitor${s.n === 1 ? '' : 's'}, ${words}. Open Home at this group` }) },
        h('span', { class: 'mc-name' }, s.name), ...s.sum.map(([t, c]) => h('b', { class: c }, t))));
  }
  for (const c of C.cells) {
    const at = `left:${c.x}px;top:${c.y}px;width:${c.w}px`;
    if (c.kind === 'mon') {
      const l = c.l, inbox = l.cls === 'inbox';
      const el = h('div', { class: 'ml' + (l.quiet ? ' quiet' : '') + (inbox && !l.new ? ' none' : ''), 'data-kind': 'mon', 'data-mon': l.id, 'data-cls': l.cls,
        role: 'button', tabindex: 0, 'aria-label': monLabel(l), style: at },
        h('i', { class: 'ld' }, inbox ? String(l.new) : l.cls === 'error' ? '!' : ''), h('span', { class: 'lv' }, inbox ? 'new' : l.short));
      els.set(l.id, el); kids.push(el);
    } else {
      kids.push(h('div', { class: 'ml fold' + (c.red ? ' red' : ''), role: 'button', tabindex: 0, style: at,
        ...(c.more ? { 'data-kind': 'home', 'aria-label': `${c.n} more monitors in other groups. Open Home` }
          : { 'data-kind': 'mgrp', 'data-group': c.group, 'aria-label': `${c.n} more in ${c.group}${c.ok ? ', all ok' : ''}. Open Home at this group` }) },
        h('i', { class: 'ld' }, '+' + c.n), h('span', { class: 'lv' }, c.ok ? 'ok' : 'more')));
    }
  }
  kids.push(h('div', { class: 'mc-home', 'data-kind': 'home', role: 'button', tabindex: 0, 'aria-label': 'Home: every monitor', style: `left:${C.home}px;width:${C.w - C.home}px` }, 'Home ›'));
  host.replaceChildren(...kids);
  return els;
}
// a lamp that just turned red springs once and sends out three rings, all inside 2 seconds, then glows steadily. Nothing
// loops; Still motion and reduced motion skip it (the lamp is red at once).
const LAMP_SPRING = [{ scale: '1' }, { scale: '1.6', offset: .25 }, { scale: '.9', offset: .55 }, { scale: '1' }];
function flare(els, ids) {
  if (REDUCED || (document.getElementById('stage') || { dataset: {} }).dataset.motion === 'still') return;
  for (const id of ids) {
    const el = els.get(id); if (!el || !el.isConnected) continue;
    const dot = el.querySelector('.ld'), host = el.parentNode;
    dot.animate(LAMP_SPRING, { duration: 560, easing: 'ease-out', id: 'flare' });
    const cx = el.offsetLeft + dot.offsetLeft + dot.offsetWidth / 2, cy = el.offsetTop + dot.offsetTop + dot.offsetHeight / 2;
    for (let i = 0; i < 3; i++) {
      const r = h('i', { class: 'mc-ring', style: `left:${cx - 8}px;top:${cy - 8}px` });
      host.append(r);
      r.animate([{ transform: 'scale(1)', opacity: .9 }, { transform: 'scale(4.5)', opacity: 0 }], { duration: 900, delay: i * 400, easing: 'cubic-bezier(.2, .7, .3, 1)', id: 'mon-ring' })
        .onfinish = () => r.remove();
    }
  }
}
// ── the Lists lane (#392): your running lists, a sheet in the first lane ───────────────────────────
// lists.top (the server's lane(): what waits on you first, then what is open) drawn as a sheet: "N wait on you · M open", the
// first rows with a box each (what waits on you in orange), "+N more" and Open Lists ›. A box ticks the item after 5 s (Undo
// stands where its words were): the same POST the Lists page makes. The words open the Lists page at that item. Both
// renderers lay the same sheet (3D: flat on the lane, 2D: flat), so it is made here; the phone's 2D rows use tickLater too.
const TICK_MS = 5000;
const tickWait = new Map(), tickHear = new Set();  // 'list/n' → { timer, run, it }; who to tell when a tick starts, undoes or lands
const tickKey = (it) => it.list + '/' + it.n;
const tickTell = () => tickHear.forEach(f => f());
const hooks = { after: null, open: null };  // the page's: after() reads the state again; open(list, item id): the Lists page
async function tickNow(p) {
  tickWait.delete(tickKey(p.it));
  let j;
  try { j = await GF.post('/api/lists/item', { action: 'tick', list: p.it.list, n: p.it.n }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
  if (!j.ok) GF.toast(j.error || 'That did not work', true);
  if (hooks.after) await hooks.after();
  tickTell();
}
function tickLater(it) {
  if (tickWait.has(tickKey(it))) return;
  const p = { it, timer: 0, run: () => { clearTimeout(p.timer); return tickNow(p); } };
  p.timer = setTimeout(p.run, TICK_MS);
  tickWait.set(tickKey(it), p);
  tickTell();
}
function tickUndo(it) {
  const p = tickWait.get(tickKey(it));
  if (!p) return;
  clearTimeout(p.timer); tickWait.delete(tickKey(it)); tickTell();
}
addEventListener('pagehide', () => { for (const p of [...tickWait.values()]) p.run(); });
const youWords = (L) => `${L.you} wait${L.you === 1 ? 's' : ''} on you · ${L.open} open`;
const SHEET_CSS = `
.lsheet { position: absolute; display: flex; flex-direction: column; gap: 2px; font: 500 10.5px/1.2 var(--sans); color: var(--ink); overflow: hidden; }
.lsheet .lsh-h { font: 600 9.5px/1.25 var(--mono); letter-spacing: .02em; color: var(--muted); padding: 0 1px 3px; white-space: normal; }
.lsheet .lsh-h.hot { color: var(--you); }
.lsheet .lsh-r { display: grid; grid-template-columns: 12px minmax(0, 1fr); gap: 5px; align-items: start; padding: 3px 4px 3px 3px; border-radius: 4px; background: color-mix(in oklab, var(--floor), transparent 25%);
  box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--line), transparent 30%); }
.lsheet .lsh-r.you { background: color-mix(in oklab, var(--you) 16%, var(--floor)); box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--you), transparent 55%); }
.lsheet .lsh-bx { width: 12px; height: 12px; margin-top: 1px; padding: 0; border-radius: 3px; border: 1.5px solid var(--muted); background: var(--floor); cursor: pointer; display: grid; place-items: center; color: #fff; font: 700 9px/1 var(--sans); }
.lsheet .lsh-r.you .lsh-bx { border-color: var(--you); }
.lsheet .lsh-r.ticked .lsh-bx { background: var(--ok); border-color: var(--ok); }
.lsheet .lsh-r.ticked .lsh-bx::before { content: "✓"; }
.lsheet .lsh-t { all: unset; box-sizing: border-box; cursor: pointer; min-width: 0; display: block; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; word-break: break-word; }
.lsheet .lsh-t small { display: block; font: 500 8.5px/1.2 var(--mono); color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lsheet .lsh-r.ticked .lsh-t { text-decoration: line-through; color: var(--muted); }
.lsheet .lsh-u { all: unset; cursor: pointer; font: 700 9.5px/1.2 var(--mono); text-decoration: underline; color: var(--ink); }
.lsheet .lsh-f { display: flex; flex-wrap: wrap; gap: 2px 8px; align-items: baseline; padding: 2px 1px 0; font: 600 9.5px/1.25 var(--mono); color: var(--muted); }
.lsheet .lsh-o { all: unset; cursor: pointer; font: 700 9.5px/1.25 var(--mono); color: var(--ink); text-decoration: underline; }
.lsheet :is(.lsh-bx, .lsh-t, .lsh-u, .lsh-o):focus-visible { outline: 2px solid var(--ink); outline-offset: 1px; }
.lsheet .lsh-none { padding: 4px 2px; color: var(--muted); font: 500 10.5px/1.3 var(--sans); }`;
// makeSheet({ rows, w, d }) → { el, update(lists) }: the sheet for the first lane. Pages put el where they draw the lane.
function makeSheet(o) {
  if (!document.getElementById('gf-sheet-css')) document.head.append(h('style', { id: 'gf-sheet-css' }, SHEET_CSS));
  const head = h('div', { class: 'lsh-h' }), body = h('div', { class: 'lsh-b', style: 'display:flex;flex-direction:column;gap:2px' }), foot = h('div', { class: 'lsh-f' });
  const el = h('div', { class: 'lsheet', 'data-kind': 'lsheet', role: 'group', 'aria-label': 'Lists', style: `width:${o.w}px;height:${o.d}px` }, head, body, foot);
  let sig = '', last = null;
  const openLists = (e, list, item) => { e.stopPropagation(); if (hooks.open) hooks.open(list, item); };
  function update(L) {
    last = L || last;
    L = last || { you: 0, open: 0, top: [], total: 0 };
    const rows = (L.top || []).slice(0, o.rows), sg = JSON.stringify([L.you, L.open, L.total, rows, [...tickWait.keys()]]);
    if (sg === sig) return;
    sig = sg;
    head.className = 'lsh-h' + (L.you ? ' hot' : '');
    setText(head, L.open ? youWords(L) : 'Nothing open');
    body.replaceChildren(...rows.map(it => {
      const wait = tickWait.has(tickKey(it));
      return h('div', { class: 'lsh-r' + (it.you ? ' you' : '') + (wait ? ' ticked' : ''), 'data-kind': 'lrow', 'data-list': it.list, 'data-n': it.n, 'data-item': it.id },
        h('button', { type: 'button', class: 'lsh-bx', 'data-kind': 'lbox', 'aria-label': (wait ? 'Ticked, tap to undo: ' : 'Tick: ') + it.text,
          onclick: (e) => { e.stopPropagation(); wait ? tickUndo(it) : tickLater(it); } }),
        wait ? h('span', { class: 'lsh-t' }, it.text, h('small', {}, h('button', { type: 'button', class: 'lsh-u', 'data-kind': 'lundo', onclick: (e) => { e.stopPropagation(); tickUndo(it); } }, 'Undo'))) :
          h('button', { type: 'button', class: 'lsh-t', 'data-kind': 'ltext', title: `${it.title}${it.wait ? ' · waiting on ' + it.wait : ''}`, onclick: (e) => openLists(e, it.list, it.id) },
            it.text, h('small', {}, it.you ? 'waits on you' : it.title)));
    }));
    if (!L.open) body.replaceChildren(h('div', { class: 'lsh-none' }, 'Nothing open'));
    const more = Math.max(0, (L.total || 0) - rows.length);
    foot.replaceChildren(more ? h('span', {}, `+${more} more`) : null,
      h('button', { type: 'button', class: 'lsh-o', 'data-kind': 'lopen', onclick: (e) => openLists(e, null, null) }, 'Open Lists ›'));
  }
  tickHear.add(() => { sig = ''; update(); });
  return { el, update };
}
// pressing a lamp, a group's name or Home ›: the lamp springs (the page opens what it is)
function springLamp(el) { if (!REDUCED) (el.querySelector('.ld') || el).animate(LAMP_SPRING, { duration: 480, easing: 'ease-out', id: 'boing' }); }
// the renderers register here when their script loads; the page makes the one it shows
const SCENE = window.SCENE = { BW, BD, LANES, LANE_NAMES, SHEET, DQ, makeSheet, tickLater, tickUndo, tickWait, tickHear, hooks, youWords, LANE_W, LANE_GAP, LANE_X0, LANE_Y0, LANE_D, COL_X, CUBE, HEIGHT, RISE, STAIR_X0, STAIR_X1, STAIR_FRONT,
  YOU, WORK, ACCT_NAMES, ACCT_SLOTS_3D, ACCT_MAX_3D, ACCT_MAX_2D, acctSlots2d, DONE_X, PILE_W, PILE_D, PILES, CON, setText, acctVar, capsOf, capLine, kindOf, laneOf, isDoneQ, taskLabel, layout, layConsole, groupSum, drawConsole,
  flare, springLamp,
  makers: {}, register(name, make) { this.makers[name] = make; } };
})();
