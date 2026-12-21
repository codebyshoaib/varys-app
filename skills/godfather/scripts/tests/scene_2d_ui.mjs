import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// scene_2d_ui.mjs — the flat 2D scene (#136, option A: the plan view). For the same queue it shows what the 3D scene
// shows: the seven lanes and their counts, the bands P0 (back, the top) … P4 (front), every task on the same slot, its
// state's colour, its account's lid, the "+N" tiles, Done's three piles. Tasks hop between lanes and file onto Today's
// pile; pressing a task opens its pane, pressing Varys the large chat (#201); a task that needs you glows under Smooth, ticks under
// Light and keeps still under Still or reduced motion; the first load fades in. Nothing on the page uses a 3D transform,
// perspective or preserve-3d, and the 3D renderer is never loaded. A queue with no monitors has no console (#139: the
// console has its own test, scene_monitors_ui.mjs).
//
//   node tests/scene_2d_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'scene-2d-'));
const PORT = 8813;
mkdirSync(join(T, 'main')); mkdirSync(join(T, 'second'));
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const sql = (q) => py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); c.executescript(${JSON.stringify(q)}); c.commit()`);
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); else console.log('ok  ', name); };
const press = `(el) => { const r = el.getBoundingClientRect(), o = { bubbles: true, button: 0, pointerId: 1, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 };
  el.dispatchEvent(new PointerEvent('pointerdown', o)); el.dispatchEvent(new PointerEvent('pointerup', o)); }`;
// every element: no 3D transform, no perspective, no preserve-3d (and none in the individual transform properties)
const NO_3D = `(() => { const bad = [];
  for (const el of [document.documentElement, ...document.querySelectorAll('*')]) {
    for (const pseudo of [null, '::before', '::after']) {
      const cs = getComputedStyle(el, pseudo), id = el.id || el.className || el.tagName;
      if (cs.transform.startsWith('matrix3d')) bad.push(id + (pseudo || '') + ' transform ' + cs.transform.slice(0, 40));
      if (cs.transformStyle === 'preserve-3d') bad.push(id + ' preserve-3d');
      if (cs.perspective !== 'none') bad.push(id + ' perspective');
      if (cs.translate !== 'none' && cs.translate.split(' ').length > 2) bad.push(id + ' translate ' + cs.translate);
      if (cs.scale !== 'none' && cs.scale.split(' ').length > 2) bad.push(id + ' scale ' + cs.scale);
      if (cs.rotate !== 'none' && /[xyz]|\\d\\s+\\d/.test(cs.rotate)) bad.push(id + ' rotate ' + cs.rotate);
    }
  }
  for (const a of document.getAnimations()) for (const k of (a.effect && a.effect.getKeyframes ? a.effect.getKeyframes() : []))
    for (const p of ['transform', 'translate', 'scale', 'rotate']) if (k[p] && /3d|rotate[XY]|translateZ|perspective|scaleZ/.test(k[p])) bad.push('animation ' + p + ' ' + k[p]);
  return bad; })()`;
// where each task stands: its id → [x, y] from the inline transform (translate3d in 3D, translate in 2D)
const SLOTS = (sel) => `(() => Object.fromEntries([...document.querySelectorAll(${JSON.stringify(sel)})].map(el => {
  const m = /translate(?:3d)?\\(([-\\d.]+)px, ([-\\d.]+)px/.exec(el.style.transform) || [];
  return [el.dataset.id, [Number(m[1]), Number(m[2])]]; })))()`;
const LANE_COUNTS = (sel) => `(() => [...document.querySelectorAll(${JSON.stringify(sel)})].map(m => (m.querySelector('.long') || m).textContent.trim() + ':' + (m.querySelector('b') || {}).textContent))()`;

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const p = await ctx.newPage();
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  const scripts = [];
  p.on('request', r => { if (/\/scene[23]d\.js/.test(r.url())) scripts.push(new URL(r.url()).pathname); });  // the renderers (/scene.js, the shared layout, loads either way: #215)
  await p.goto(`http://localhost:${PORT}/2d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  check('the first load fades the tiles in', await until(() => p.evaluate(() => document.getAnimations().some(a => a.id === 'fade')), 4000));
  await p.waitForTimeout(2500);
  check('/2d shows the 2D scene', await p.evaluate(() => document.getElementById('stage').dataset.view), '2d');
  check('…and only the 2D renderer was loaded', JSON.stringify(scripts) === JSON.stringify(['/scene2d.js']), scripts);
  check('…no 3D styles on the page', await p.evaluate(() => !document.getElementById('gf-scene3d-css') && !document.querySelector('.board, .obj, .box')));
  check('no Auto note when 2D was asked for', await p.evaluate(() => document.getElementById('view-note').hidden));
  check('no monitors: no console, the plan as deep as the table (640)', await p.evaluate(() => !document.querySelector('.mcon') && document.getElementById('plan').offsetHeight === 640));
  let bad = await p.evaluate(NO_3D);
  check('nothing on the page uses a 3D transform, perspective or preserve-3d', bad.length === 0, bad.slice(0, 5));

  // the same counts, slots and piles as the 3D scene, for the same queue
  const c2 = await p.evaluate(LANE_COUNTS('.p2-mark'));
  const slots2 = await p.evaluate(SLOTS('.t2[data-id]'));
  const piles2 = await p.evaluate(() => [...document.querySelectorAll('.pile2')].map(e => e.dataset.pile + ':' + e.querySelector('b').textContent));
  const p3 = await ctx.newPage();
  await p3.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p3.waitForTimeout(3500);
  const c3 = await p3.evaluate(LANE_COUNTS('.lane + .mark, .mark:not([data-acct])'));
  const slots3 = await p3.evaluate(SLOTS('.blk[data-id]'));
  const piles3 = await p3.evaluate(() => [...document.querySelectorAll('.pile')].map(e => e.dataset.pile + ':' + e.querySelector('b').textContent));
  await p3.close();
  check('seven lanes with their counts, the same as 3D', c2.length === 7 && JSON.stringify(c2) === JSON.stringify(c3.slice(0, 7)), { c2, c3 });
  check('the counts are the queue\'s', JSON.stringify(c2) === JSON.stringify(['Lists:', 'Planning:6', 'Your call:3', 'Up next:5', 'Running:1', 'Parked:6', 'Done:62']), c2);
  check('every task on the same slot as in 3D', Object.keys(slots2).length === 21 && JSON.stringify(slots2) === JSON.stringify(slots3), { n: Object.keys(slots2).length });
  check('the same piles: today 12, past 7 days 20, earlier 30', JSON.stringify(piles2) === JSON.stringify(piles3) && piles2.join() === 'today:12,week:20,earlier:30', { piles2, piles3 });

  // bands: P0 at the back (the top) to P4 at the front, shaded darker the higher the step
  const bands = await p.evaluate(() => [...document.querySelectorAll('.p2-pl')].map(e => [e.textContent, e.getBoundingClientRect().top]));
  check('five bands, P0 at the top to P4 at the bottom', bands.map(b => b[0]).join() === 'P0,P1,P2,P3,P4' && bands.every((b, i) => !i || b[1] > bands[i - 1][1]), bands);
  const bandBg = await p.evaluate(() => getComputedStyle(document.querySelector('.p2-bands')).backgroundImage);
  check('…drawn as shaded stripes', /linear-gradient/.test(bandBg), bandBg.slice(0, 60));
  const prio = await p.evaluate(() => { const y = (id) => document.querySelector(`.t2[data-id="${id}"]`).getBoundingClientRect().top; return { p0: y(10), p1: y(12), p2: y(14) }; });
  check('a P0 task stands above a P1, a P1 above a P2 (Up next)', prio.p0 < prio.p1 && prio.p1 < prio.p2, prio);

  // colours by state, the account's lid, faded P3–P4, the shadow as size
  const look = await p.evaluate(() => {
    const rgb = (v) => { const d = document.createElement('i'); d.style.color = v; document.body.append(d); const c = getComputedStyle(d).color; d.remove(); return c; };
    const t = (id) => document.querySelector(`.t2[data-id="${id}"]`), bg = (id) => getComputedStyle(t(id)).backgroundColor;
    return { you: bg(7), youVar: rgb('var(--you)'), work: bg(15), workVar: rgb('var(--work)'), queued: bg(1), blkVar: rgb('var(--blk)'),
      lid15: t(15).dataset.acct, lid6: t(6).dataset.acct, lid1: t(1).dataset.acct || null, ring15: getComputedStyle(t(15)).boxShadow, mainHue: rgb('var(--a-main)'),
      faded: t(5).classList.contains('faded') && t(21).classList.contains('faded'), notFaded: !t(1).classList.contains('faded'),
      shS: getComputedStyle(t(2)).getPropertyValue('--d').trim(), shL: getComputedStyle(t(4)).getPropertyValue('--d').trim() };
  });
  check('a task that needs you is orange', look.you === look.youVar, look);
  check('a working task is ink', look.work === look.workVar, look);
  check('a queued task is pale', look.queued === look.blkVar, look);
  check('a running task carries its account\'s lid (main, second)', look.lid15 === 'main' && look.lid6 === 'second' && !look.lid1, look);
  check('…a ring in the account\'s hue', look.ring15.includes(look.mainHue), look.ring15);
  check('P3 and P4 are faded', look.faded && look.notFaded);
  check('height shows as the shadow: an L deeper than an S', parseFloat(look.shL) > parseFloat(look.shS), [look.shS, look.shL]);

  // the bars lie flat with the hard cap dashed; Varys in the middle
  const bars = await p.evaluate(() => [...document.querySelectorAll('.b2')].map(b => [b.dataset.acct, b.dataset.win, getComputedStyle(b.querySelector('.bc')).borderLeftStyle]));
  check('each account\'s two bars, the hard cap dashed', bars.length === 4 && bars.every(b => b[2] === 'dashed'), bars);
  check('Varys is on the table', await p.evaluate(() => !!document.querySelector('.gf2[data-kind="gf"]')));

  // motion: a task that needs you glows (Smooth), ticks (Light), keeps still (Still)
  const glow = () => p.evaluate(() => { const cs = getComputedStyle(document.querySelector('.t2.you:not(.faded)'), '::after'); return [cs.animationName, cs.animationTimingFunction]; });
  check('Smooth: the glow runs in small steps', (await glow()).join() === 'glow2,steps(14)', await glow());
  await p.click('#motion [data-motion="light"]');
  check('Light: a tick', (await glow()).join() === 'glow2,steps(2)', await glow());
  await p.click('#motion [data-motion="still"]');
  check('Still: no glow motion', (await glow())[0] === 'none', await glow());
  await p.click('#motion [data-motion="smooth"]');
  check('a faded task that needs you keeps still', await p.evaluate(() => getComputedStyle(document.querySelector('.t2.you.faded'), '::after').animationName) === 'none');

  // press: a task opens its pane; Varys the chat; a pile the archive
  await p.evaluate(`(${press})(document.querySelector('.t2[data-id="12"]'))`);
  check('pressing a task springs it', await p.evaluate(() => document.getAnimations().some(a => a.id === 'boing')));
  check('…and opens its pane', await until(() => p.evaluate(() => GF.taskPaneOpen() && document.getElementById('tp-title').textContent.includes('12'))));
  await p.keyboard.press('Escape'); await p.waitForTimeout(300);
  await p.evaluate(`(${press})(document.querySelector('.pile2[data-pile="week"]'))`);
  check('pressing a pile opens the archive', await until(() => p.evaluate(() => !document.getElementById('drawer').hidden && document.getElementById('drawer-title').textContent.includes('Archive'))));
  await p.click('#drawer-close');
  await p.evaluate(`(${press})(document.querySelector('.gf2'))`);
  // #201: the large chat (the dialog ⤢ opens), with the conversation and its box in it; scene_gf_chat_ui.mjs has the rest
  check('pressing Varys opens the large chat', await until(() => p.evaluate(() => { const d = document.getElementById('gf-chat');
    return d.open && d.contains(document.getElementById('chat-log')) && d.contains(document.getElementById('chat-input')); })));
  await p.evaluate(() => { const d = document.getElementById('gf-chat'); if (d.open) d.close(); document.activeElement && document.activeElement.blur(); });
  await p.hover('.t2[data-id="16"]');
  check('the hover tip names the task', await until(() => p.evaluate(() => !document.getElementById('tip').hidden && document.getElementById('tip').textContent.includes('#16'))));

  // a task hops to its new lane; one that finishes files onto Today's pile; more than a band holds: "+N"
  sql(`update tasks set status='ready' where id=1; update tasks set status='done', finished_at=strftime('%s','now'), session=null where id=15;`);
  await p.evaluate(() => loadState());
  check('a task that changed lane hops', await until(() => p.evaluate(() => document.getAnimations().some(a => a.id === 'hop' && a.effect.target.dataset.id === '1')), 3000));
  check('…a finished one files onto Today\'s pile', await until(() => p.evaluate(() => document.getAnimations().some(a => a.effect.target.dataset && a.effect.target.dataset.id === '15')), 3000));
  await p.waitForTimeout(1400);
  const after = await p.evaluate(() => ({ x1: Number(/translate\(([-\d.]+)px/.exec(document.querySelector('.t2[data-id="1"]').style.transform)[1]),
    upNextX: document.querySelector('[data-lane-mark="ready"]').offsetLeft, gone15: !document.querySelector('.t2[data-id="15"]'),
    today: document.querySelector('.pile2[data-pile="today"] b').textContent }));
  check('…it stands in Up next now', after.x1 >= after.upNextX - 14 && after.x1 < after.upNextX + 110, after);
  check('…and the finished one is gone from the lanes, Today 13', after.gone15 && after.today === '13', after);
  bad = await p.evaluate(NO_3D);
  check('…moving, still no 3D transform anywhere', bad.length === 0, bad.slice(0, 5));
  sql(Array.from({ length: 10 }, (_, i) => `insert into tasks(title, body, status, prio, size, created_at, updated_at, source, hands, stake) values ('Extra ${i + 1}', 'x', 'inbox', 1, 'S', strftime('%s','now'), strftime('%s','now'), 'operator', 'solo', 'build');`).join('\n'));
  await p.evaluate(() => loadState());
  await p.waitForTimeout(600);
  const more = await p.evaluate(() => { const m = document.querySelector('.t2.more[data-lane="planning"]'); return m && { text: m.textContent, mark: document.querySelector('[data-lane-mark="planning"]').textContent }; });
  check('more P1 work than the band holds: a "+N" tile', more && /^\+\d+$/.test(more.text) && /more/.test(more.mark), more);
  await p.evaluate(`(${press})(document.querySelector('.t2.more[data-lane="planning"]'))`);
  check('…which opens the lane\'s list', await until(() => p.evaluate(() => !document.getElementById('drawer').hidden && /Planning/.test(document.getElementById('drawer-title').textContent))));
  await p.click('#drawer-close');

  // #392: the first lane is your lists, a sheet; tick it with an Undo; Inbox's tasks wait in Planning; the stairs start there; Done? stands in Done
  sql("update tasks set status='done_check' where id in (select id from tasks where status='ready' order by id limit 1);");
  py(`import sys; sys.path.insert(0, ${JSON.stringify(S)}); sys.argv=['x']; import opq, opq_lists as L
c = opq.db(); L.new_list(c, 'Lane demo', slug='lane', who='godfather')
for t in ('Open one', 'Open two', 'Open three', 'Open four', 'Open five', 'Open six', 'Open seven'): L.add_item(c, 'lane', t, who='you', actor='operator')
L.wait(c, 'lane', 3, 'you', who='godfather'); L.wait(c, 'lane', 6, 'a lead', who='godfather')`);
  await p.evaluate(() => loadState());
  await p.waitForTimeout(900);
  const sheet = await p.evaluate(() => {
    const lanes = [...document.querySelectorAll('.p2-lane')].map(e => e.getBoundingClientRect()), sh = document.querySelector('.lsheet'), r = sh.getBoundingClientRect();
    const rows = [...sh.querySelectorAll('[data-kind="lrow"]')];
    return { inLane0: r.left >= lanes[0].left - 1 && r.right <= lanes[0].right + 1, rows: rows.length, you: rows.map(e => e.classList.contains('you')),
      head: sh.querySelector('.lsh-h').textContent, foot: sh.querySelector('.lsh-f').textContent, tasksIn0: [...document.querySelectorAll('.t2[data-id]')].filter(e => { const b = e.getBoundingClientRect(); return b.left > lanes[0].left && b.right < lanes[0].right; }).length,
      mark: document.querySelector('[data-lane-mark="lists"]').textContent };
  });
  check('the first lane holds a sheet of your lists (no tasks), six rows in 2D', sheet.inLane0 && sheet.rows === 6 && sheet.tasksIn0 === 0, sheet);
  check('…what waits on you first (orange), then the open ones', sheet.you[0] === true && sheet.you.slice(1).every((y, i, a) => !y || a.slice(0, i).every(Boolean)), sheet.you);
  check('…the header says how many wait on you and how many are open, with +N more and Open Lists', /1 waits? on you · \d+ open/.test(sheet.head) && /\+\d+ more/.test(sheet.foot) && /Open Lists/.test(sheet.foot), [sheet.head, sheet.foot]);
  check('…and the lane is named Lists, counting open items', /^Lists\d+/i.test(sheet.mark.replace(/\s/g, '')) || /Lists/.test(sheet.mark), sheet.mark);
  const geo = await p.evaluate(() => {
    const lanes = [...document.querySelectorAll('.p2-lane')].map(e => e.getBoundingClientRect()), bands = document.querySelector('.p2-bands').getBoundingClientRect();
    const inb = [...document.querySelectorAll('.t2.queued[data-id]')].map(e => { const b = e.getBoundingClientRect(), i = lanes.findIndex(l => b.left >= l.left - 1 && b.right <= l.right + 1); return i; });
    return { bandsLeft: bands.left, lane1Left: lanes[1].left, lane0Right: lanes[0].right, planningQueued: inb.filter(i => i === 1).length, dark: [...document.querySelectorAll('.t2.work[data-id]')].filter(e => { const b = e.getBoundingClientRect(); return b.left >= lanes[1].left - 1 && b.right <= lanes[1].right + 1; }).length };
  });
  check('the stairs start at Planning (the Lists lane is flat), not at the first lane', geo.bandsLeft > geo.lane0Right - 40 && geo.bandsLeft < geo.lane1Left, geo);
  check('the tasks that were in Inbox stand in Planning as pale cubes, beside the dark one being planned', geo.planningQueued >= 5 && geo.dark === 1, geo);
  const dq = await p.evaluate(() => {
    const done = document.querySelectorAll('.p2-lane')[6].getBoundingClientRect(), your = document.querySelectorAll('.p2-lane')[2].getBoundingClientRect();
    const els = [...document.querySelectorAll('.t2[data-dq]')], r = els.map(e => e.getBoundingClientRect());
    return { n: els.length, inDone: r.every(b => b.left >= done.left && b.right <= done.right), notYourCall: r.every(b => b.right < your.left || b.left > your.right), pale: els.every(e => e.classList.contains('dq') && !e.classList.contains('you')),
      label: document.querySelector('.p2-dql').textContent, glow: els.some(e => getComputedStyle(e, '::after').content !== 'none' && getComputedStyle(e, '::after').animationName !== 'none') };
  });
  check('a finished task waiting for your OK stands at the Done? step in the Done lane: pale, dashed, labelled, not in Your call', dq.n === 1 && dq.inDone && dq.notYourCall && dq.pale && /^Done\?\s*1/.test(dq.label), dq);
  check('…and it is still counted as waiting on you (the side button)', await p.evaluate(() => /Needs you/.test(document.body.textContent)), null);
  // tick: the box ticks after 5 s; Undo takes it back
  const first = await p.evaluate(() => { const r = document.querySelector('.lsheet [data-kind="lrow"]'); return { list: r.dataset.list, n: r.dataset.n, text: r.querySelector('.lsh-t').textContent }; });
  const status = async () => JSON.parse(py(`import sqlite3, json; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); print(json.dumps(c.execute("select i.status from list_items i join lists l on l.id=i.list_id where l.slug=? and i.n=?", (${JSON.stringify(first.list)}, ${first.n})).fetchone()[0]))`));
  await p.click('.lsheet [data-kind="lrow"] [data-kind="lbox"]');
  check('a tick shows at once: struck through, with an Undo where its words were', await p.evaluate(() => { const r = document.querySelector('.lsheet [data-kind="lrow"]'); return r.classList.contains('ticked') && !!r.querySelector('[data-kind="lundo"]'); }));
  await p.click('.lsheet [data-kind="lundo"]');
  await p.waitForTimeout(5600);
  check('Undo within 5 s: nothing was written', (await status()) !== 'done' && await p.evaluate(() => !document.querySelector('.lsheet .ticked')), await status());
  await p.click('.lsheet [data-kind="lrow"] [data-kind="lbox"]');
  await p.waitForTimeout(5800);
  check('left alone for 5 s, the tick is written (the Lists page and q see it)', (await status()) === 'done', await status());
  check('…and the row leaves the sheet', await until(() => p.evaluate((t) => !([...document.querySelectorAll('.lsheet .lsh-t')].some(e => e.textContent.startsWith(t))), first.text), 4000));
  await p.click('.lsheet [data-kind="lrow"] .lsh-t');
  check('a click on an item\'s words opens the Lists page', await until(() => p.evaluate(() => !!document.querySelector('#lists-page[open]')), 6000));
  await p.keyboard.press('Escape');

  check('no errors on the page', errors.length === 0, errors.slice(0, 3));

  // reduced motion: Still from the start, no fade-in, no hops
  const calm = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
  const q2 = await calm.newPage();
  await q2.goto(`http://localhost:${PORT}/2d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await q2.waitForTimeout(1500);
  const rm = await q2.evaluate(() => ({ motion: document.getElementById('stage').dataset.motion, anims: document.getAnimations().map(a => a.id || a.animationName).filter(Boolean),
    glow: getComputedStyle(document.querySelector('.t2.you:not(.faded)'), '::after').animationName }));
  check('reduced motion: Still, nothing fades in or glows', rm.motion === 'still' && rm.glow === 'none' && !rm.anims.includes('fade'), rm);
  await calm.close();

  // a narrow window doesn't break: the plan fits inside the stage
  await p.setViewportSize({ width: 820, height: 900 });
  await p.waitForTimeout(500);
  const fitN = await p.evaluate(() => { const s = document.getElementById('stage').getBoundingClientRect(), r = document.getElementById('plan').getBoundingClientRect();
    return { inside: r.left >= s.left - 1 && r.right <= s.right + 1 && r.bottom <= s.bottom + 1, w: Math.round(r.width) }; });
  check('a narrow window: the plan still fits the stage', fitN.inside && fitN.w > 200, fitN);
} catch (e) {
  fails.push('crashed: ' + (e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('scene_2d_ui: all ok');
