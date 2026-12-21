import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// archive_3d.mjs — the 3D view keeps finished work and asks for attention (GF-23).
// A throwaway dashboard on its own port with a temporary queue (OPQ_NO_KICK: nothing is launched).
// Finished tasks are filed into three piles in the Done lane (Today, Past 7 days, Earlier): one striped
// box each, taller per task, its count on top, nothing lost after 48 hours. A pile opens the archive: every
// finished task, newest first, by pile, each opening its timeline; dropped ones in their own group. A task
// that finishes hops onto its pile. Tasks that need you turn slowly and float up and down, without end, with
// their number kept upright: smoothly by default (GF-24; 24 changes a second or more since the staircase, 5 Nov), and a motion
// control in the tool bar picks Smooth / Light (a slow tick) / Still, remembered, arrow keys move it, its
// thumb slides to the pick. Smooth eases to Light while the machine is under load. Reduced motion starts
// Still, and a pick made here still wins. The floor (lanes and their labels) is one painted layer. Light
// stays within the 15% weight budget; Smooth within its stated price, 35% of a core.
//
//   node tests/archive_3d.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'archive-3d-'));
const PORT = 8793;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

for (const t of ['TODAY-A finished this morning', 'TODAY-B finished, not reviewed', 'WEEK-A finished 3 days ago', 'OLD-A finished in October',
  'OLD-B finished long ago', 'DROPPED-A dropped', 'PARKED-A waits on you', 'PLAN-A plan to approve', 'RUN-A running']) q('add', t);
const now = Date.now() / 1000;
const midnight = new Date(); midnight.setHours(0, 0, 0, 0);
const today = Math.max(midnight.getTime() / 1000 + 60, now - 3600);  // earlier today, never yesterday
py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); N=${now}
for tid, st, fin, rev in ((1, 'done', ${today}, 1), (2, 'done', ${today}, 0), (3, 'done', N - 3 * 86400, 1), (4, 'done', N - 20 * 86400, 1),
                          (5, 'done', N - 60 * 86400, 1), (6, 'dropped', N - 2 * 86400, 0)):
    c.execute("update tasks set status=?, finished_at=?, updated_at=?, reviewed=?, report='REPORT: it shipped' where id=?", (st, fin, fin, rev, tid))
c.execute("update tasks set status='parked', park_reason='which branch?' where id=7")
c.execute("update tasks set status='plan_ready', plan_summary='What: a plan.' where id=8")
c.execute("update tasks set status='running', session='q9-run', session_account='main' where id=9")
c.commit()`);

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
let browser, weightLine = '';
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 10000);
  const st = JSON.parse(execFileSync('curl', ['-s', `http://localhost:${PORT}/api/state`], { encoding: 'utf8' }));
  const ar = st.archive || {};
  check('the state counts the piles, old work included', ar.today === 2 && ar.week === 1 && ar.earlier === 2, ar);
  check('… with the latest titles for a hover', (ar.recent?.today || []).length === 2 && /TODAY/.test(ar.recent.today[0].title), ar.recent);
  const list = JSON.parse(execFileSync('curl', ['-s', `http://localhost:${PORT}/api/archive`], { encoding: 'utf8' }));
  check('the archive lists every finished task, newest first, and the dropped one', list.tasks && list.tasks.length === 6 &&
    list.tasks[0].pile === 'today' && list.tasks.find(t => t.id === 6).status === 'dropped' && list.tasks.find(t => t.id === 5).pile === 'earlier',
    list.tasks && list.tasks.map(t => [t.id, t.pile, t.status]));

  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  await p.addInitScript(() => {  // how many times a second each endless animation of a block that needs you changes
    window.__rate = () => [...document.querySelectorAll('.blk.you')].map(el => el.getAnimations({ subtree: true })
      .filter(a => a.effect.getComputedTiming().iterations === Infinity).map(a => {
        const n = Number((getComputedStyle(a.effect.target).animationTimingFunction.match(/steps\((\d+)/) || [])[1] || 0);
        return n ? Math.round(n * Math.max(1, a.effect.getKeyframes().length - 1) / (a.effect.getComputedTiming().duration / 1000)) : 60;
      }));
  });
  // the page eases Smooth to Light while this PC is under load; the state it reads is this PC's, so the test
  // says the machine is ok (5 Nov: a busy machine failed 'smooth by default'). Easing has its own check below.
  await p.addInitScript(() => { const f = window.fetch; window.fetch = async (...a) => { const r = await f(...a);
    if (String(a[0]).startsWith('/api/state')) { const j = await r.clone().json(); if (j.machine) j.machine.level = 'ok';
      return new Response(JSON.stringify(j), { status: r.status, headers: r.headers }); } return r; }; });
  await p.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(2500);

  const b = await p.evaluate(() => {
    const piles = [...document.querySelectorAll('.pile')].map(x => ({ k: x.dataset.pile, n: x.querySelector('.f.top').textContent,
      h: parseFloat(getComputedStyle(x.querySelector('.box')).getPropertyValue('--h')) }));
    const anim = (sel) => [...document.querySelectorAll(sel)].map(el => el.getAnimations({ subtree: true })
      .filter(a => a.effect.getComputedTiming().iterations === Infinity).map(a => a.effect.target.className || a.effect.target.tagName));

    return { piles, doneTiles: document.querySelectorAll('.blk.done').length, you: anim('.blk.you'), others: anim('.blk:not(.you)'), rate: __rate(),
      floor: document.querySelectorAll('.slab .f.top .lane').length + '/' + document.querySelectorAll('.slab .f.top .mark, .dais .f.top .mark').length,  // the account names are painted on the dais (5 Nov)
      gfAnim: document.querySelector('.gf').getAnimations({ subtree: true }).filter(a => a.effect.getComputedTiming().iterations === Infinity).length };
  });
  const pile = (k) => b.piles.find(x => x.k === k) || {};
  check('three piles in the Done lane', b.piles.map(x => x.k).join() === 'today,week,earlier', b.piles);
  check('… each with its count on top', /2/.test(pile('today').n) && /1/.test(pile('week').n) && /2/.test(pile('earlier').n), b.piles);
  check('… taller with more tasks', pile('today').h > pile('week').h && pile('earlier').h === pile('today').h, b.piles);
  check('finished tasks are filed, not left as tiles', b.doneTiles === 0, b.doneTiles);
  check('each task that needs you turns and floats without end', b.you.length === 2 && b.you.every(a => a.length >= 2), b.you);
  check('… its number kept upright as it turns', b.you.every(a => a.some(c => /SPAN|label/i.test(c) || c === '')), b.you);
  check('nothing else moves without end', b.others.every(a => a.length === 0) && b.gfAnim === 0, [b.others, b.gfAnim]);
  check('… and by default the motion is smooth (24 changes a second or more: film rate, under half a pixel each)', b.rate.length === 2 && b.rate.flat().every(r => r >= 24), b.rate);
  check('the floor is one painted layer: every lane and label is drawn into the table top', b.floor === '7/9', b.floor);
  const fitsTurn = await p.evaluate(() => {  // two blocks side by side turn on one clock: their corners must never meet
    const w = [...document.querySelectorAll('.blk.you .spin > .box')]  /* the block that turns, not the stool under it */.map(x => parseFloat(getComputedStyle(x).getPropertyValue('--w')));
    const gap = Math.min(SCENE.COL_X[1] - SCENE.COL_X[0], R.ROW_Y[0] - R.ROW_Y[1]);  // the 3D renderer's (#136); the layout is SCENE's (#215)
    return { w, gap, ok: w.length > 0 && w.every(v => v * Math.SQRT2 <= gap) };
  });
  check('a turning block clears its neighbours: its diagonal fits the spacing', fitsTurn.ok, fitsTurn);

  // the motion control: Smooth / Light / Still, in the tool bar
  const mc = () => p.evaluate(() => {
    const g = document.querySelector('.tools [role="radiogroup"]'), r = g ? [...g.querySelectorAll('[role="radio"]')] : [];
    const on = r.find(x => x.getAttribute('aria-checked') === 'true'), th = g && g.querySelector('.mo-thumb');
    return { names: r.map(x => x.dataset.motion).join(), on: on && on.dataset.motion, label: g && g.getAttribute('aria-label'), title: g && g.title,
      thumb: th && on ? Math.round(th.getBoundingClientRect().left - on.getBoundingClientRect().left) : null, rate: __rate(),
      moving: document.querySelectorAll('.blk.you').length && [...document.querySelectorAll('.blk.you')].every(el => el.getAnimations({ subtree: true }).some(a => a.effect.getComputedTiming().iterations === Infinity)) };
  });
  let m0 = await mc();
  check('a motion control in the tool bar: Smooth, Light, Still', m0.names === 'smooth,light,still' && /motion/i.test(m0.label || ''), m0);
  check('… Smooth picked by default, the thumb under it', m0.on === 'smooth' && m0.thumb !== null && Math.abs(m0.thumb) <= 2, m0);
  await p.click('.tools [data-motion="light"]'); await p.waitForTimeout(400);
  let m1 = await mc();
  check('Light: they still turn and float, in a slow tick (4 changes a second at most)', m1.on === 'light' && m1.moving && m1.rate.flat().every(r => r <= 4), m1);
  check('… and the thumb slides to it', m1.thumb !== null && Math.abs(m1.thumb) <= 2, m1.thumb);
  await p.click('.tools [data-motion="still"]'); await p.waitForTimeout(400);
  let m2 = await mc();
  check('Still: nothing moves', m2.on === 'still' && !m2.moving && m2.rate.flat().length === 0, m2);
  await p.reload({ waitUntil: 'domcontentloaded' }); await p.waitForTimeout(2500);
  m2 = await mc();
  check('the pick is remembered', m2.on === 'still' && !m2.moving, m2);
  await p.focus('.tools [data-motion="still"]'); await p.keyboard.press('ArrowLeft'); await p.waitForTimeout(300);
  m2 = await mc();
  check('arrow keys move the pick', m2.on === 'light', m2.on);
  await p.click('.tools [data-motion="smooth"]'); await p.waitForTimeout(300);
  const busy = await p.evaluate(() => { S.machine.level = 'tight'; applyMotion(); return { rate: __rate(), title: document.querySelector('.tools [role="radiogroup"]').title }; });
  check('Smooth eases to Light while the machine is under load, and says so', busy.rate.flat().length > 0 && busy.rate.flat().every(r => r <= 4) && /load|busy/i.test(busy.title), busy);
  const calmAgain = await p.evaluate(() => { S.machine.level = 'ok'; applyMotion(); return __rate(); });
  check('… and is smooth again once it recovers', calmAgain.flat().length > 0 && calmAgain.flat().every(r => r >= 24), calmAgain);

  const tip = await p.evaluate(() => { hover({ target: document.querySelector('.pile[data-pile="today"]'), clientX: 100, clientY: 100 }); return document.getElementById('tip').textContent; });
  check('hovering a pile names it, its count and the latest', /Today/.test(tip) && /2/.test(tip) && /TODAY-/.test(tip), tip);

  await p.evaluate(() => openArchive('today')); await p.waitForTimeout(800);
  const a = await p.evaluate(() => {
    const body = document.getElementById('drawer-body');
    return { title: document.getElementById('drawer-title').textContent, groups: [...body.querySelectorAll('h4')].map(x => x.textContent),
      lines: [...body.querySelectorAll('.ar-line')].map(x => x.textContent), open: !document.getElementById('drawer').hidden };
  });
  check('a pile opens the archive', a.open && /Archive/.test(a.title), a.title);
  check('… grouped by pile, then dropped', a.groups.join('|').startsWith('Today') && /Past 7 days/.test(a.groups.join()) && /Earlier/.test(a.groups.join()) && /Dropped/.test(a.groups.join()), a.groups);
  check('… every finished task, the unreviewed one marked', a.lines.length === 6 && a.lines.some(x => /TODAY-B/.test(x) && /review/i.test(x)), a.lines);
  await p.evaluate(() => [...document.querySelectorAll('#drawer-body .ar-line')].find(x => /WEEK-A/.test(x.textContent)).click()); await p.waitForTimeout(800);
  const w = await p.evaluate(() => { const d = document.querySelector('dialog.task-pane[open]');  // the task pane, over the archive (#64)
    return d ? d.querySelector('.tp-title').textContent + ' | ' + !!d.querySelector('.tp-hist .tl') + ' | ' + !document.getElementById('drawer').hidden : 'no pane'; });
  check('… and a line opens that task\'s pane, its timeline in it, over the archive', /WEEK-A/.test(w) && / \| true \| true$/.test(w), w);
  await p.evaluate(() => { document.querySelector('dialog.task-pane').close(); document.getElementById('drawer').hidden = true; });

  // a task finishes: its block hops onto today's pile
  py(`import sqlite3, time; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); c.execute("update tasks set status='done', finished_at=?, updated_at=?, reviewed=1 where id=9", (time.time(), time.time())); c.commit()`);
  const hop = await p.evaluate(async () => {
    const el = document.querySelector('.blk[data-id="9"]');
    await loadState();
    const moving = el ? el.getAnimations().length : -1;
    await new Promise(r => setTimeout(r, 1600));
    return { moving, gone: !document.querySelector('.blk[data-id="9"]'), n: document.querySelector('.pile[data-pile="today"] .f.top').textContent };
  });
  check('a task that finishes hops onto its pile, then is filed', hop.moving > 0 && hop.gone && /3/.test(hop.n), hop);

  await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(500);
  const wide = await p.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  check('on a phone nothing runs off the side', wide[0] <= wide[1] + 1, wide);
  check('no page errors', !errors.length, errors);
  await p.close();

  const calm = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
  await calm.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await calm.waitForTimeout(2000);
  const still = await calm.evaluate(() => document.getAnimations().filter(a => a.effect.getComputedTiming().iterations === Infinity).length);
  check('reduced motion: nothing moves without end', still === 0, still);
  const calmOn = await calm.evaluate(() => (document.querySelector('.tools [role="radio"][aria-checked="true"]') || {}).dataset?.motion);
  check('… the control shows Still', calmOn === 'still', calmOn);
  await calm.click('.tools [data-motion="smooth"]'); await calm.waitForTimeout(400);
  const chosen = await calm.evaluate(() => document.getAnimations().filter(a => a.effect.getComputedTiming().iterations === Infinity).length);
  check('… and a pick made here still wins', chosen >= 4, chosen);
  await calm.close();

  // the weight, with the two attention blocks moving (its own browser, all processes counted): Light within
  // the 15% budget, Smooth (the default) within its stated price
  const weigh = (q, budget) => {
    let w = '';
    try { w = execFileSync('node', [join(S, 'tests', 'ui_weight.mjs'), `http://localhost:${PORT}/3d${q}`, '--window', '15', '--budget', String(budget), '--machine-ok'], { encoding: 'utf8', timeout: 120000 }); }
    catch (e) { w = String(e.stdout || e); }
    return { ok: /within budget/.test(w), pct: (w.match(/"browser_cpu_pct_of_core":\s*([\d.]+)/) || [])[1], tail: w.slice(-300) };
  };
  // Smooth's price: 30% until the lanes became a staircase and the back a dais (5 Nov, asked for); 35% since, at 24 a second
  const wl = weigh('?motion=light', 15), ws = weigh('', 35);
  check(`Light stays within the 15% budget while they move (${wl.pct}% of a core)`, wl.ok, wl.tail);
  check(`Smooth stays within its 35% price (${ws.pct}% of a core)`, ws.ok, ws.tail);
  weightLine = `light ${wl.pct}%, smooth ${ws.pct}%`;
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('archive 3d FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log(`archive 3d ok (piles by when, counts, heights, archive list by pile, opens timelines, hop onto the pile, attention turns and floats smoothly, motion control, load eases it, reduced motion, phone, weight: ${weightLine})`);
