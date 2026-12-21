import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// priority_ui.mjs — every task has a priority, P0–P4, and both views show it (GF-27); approved and
// answered work waits in Up next (GF-28).
// Classic: a P chip on every card (P0 red, P1 amber), P3–P4 cards faded; lanes and "Needs you" sorted by
// priority; the Up next lane in pick order (your order first, then by priority); the task window sets it.
// 3D: the floor of the lanes is a staircase, four steps up from the ground (5 Nov, the operator: "the steps need
// to be on the ground of the section. Like staircase … 4 steps for each priority", after flags and then a stool
// under each block): P4 on the ground at the front, P3, P2, P1 on the steps, P0 on the top step at the back. A
// block stands on its priority's step. P3–P4 blocks are faded, and a P3–P4 block that needs you keeps still (only the
// ones that matter move); lanes and "Needs you" by priority, a P badge on each card; the task pane sets it, and a
// raised task starts moving. The Schedule (#137) lists your order, then the rest by priority.
//
//   node tests/priority_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'prio-ui-'));
const PORT = 8795;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
const prio = (id) => Number(py(`import sqlite3; print(sqlite3.connect(${JSON.stringify(env.OPQ_DB)}).execute("select prio from tasks where id=${id}").fetchone()[0])`).trim());
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

for (const t of ['PARK-P0 waits on you, urgent', 'PLAN-P3 plan to approve, low', 'RUN-P1 running, high', 'READY-P4 approved, someday',
  'READY-P0 approved, urgent', 'PARK-P2 waits on you, normal', 'READY-P2 approved, first in your order']) q('add', t);
py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)})
for tid, st, p, extra in ((1, 'parked', 0, "park_reason='which branch?'"), (2, 'plan_ready', 3, "plan_summary='What: a plan.'"),
                          (3, 'running', 1, "session='q3-run', session_account='main'"), (4, 'ready', 4, "hands='solo'"),
                          (5, 'ready', 0, "hands='solo'"), (6, 'parked', 2, "park_reason='which file?'"), (7, 'ready', 2, "hands='solo', sched_order=1")):
    c.execute(f"update tasks set status=?, prio=?, {extra} where id=?", (st, p, tid))
c.commit()`);

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 10000);
  const st = JSON.parse(execFileSync('curl', ['-s', `http://localhost:${PORT}/api/state`], { encoding: 'utf8' }));
  check('the state carries each task\'s priority', JSON.stringify(st.tasks.map(t => [t.id, t.prio]).sort((a, b) => a[0] - b[0])) === '[[1,0],[2,3],[3,1],[4,4],[5,0],[6,2],[7,2]]',
    st.tasks.map(t => [t.id, t.prio]));
  browser = await chromium.launch();

  // ── classic ──
  const c = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const cerr = []; c.on('pageerror', e => cerr.push(String(e)));
  await c.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await c.waitForTimeout(1500);
  await c.click('#side-btns [data-side="needs"]'); await c.waitForSelector('#needs .nd');  // #132: Needs you opens from its button
  const cl = await c.evaluate(() => {
    const rgb = (v) => { const d = document.createElement('i'); d.style.color = v; document.body.append(d); const x = getComputedStyle(d).color; d.remove(); return x; };
    const cards = [...document.querySelectorAll('.lane .card')].map(el => ({ id: Number(el.querySelector('.id').textContent.slice(1)),
      chip: (el.querySelector('.chip.prio') || {}).textContent || '', bg: el.querySelector('.chip.prio') ? getComputedStyle(el.querySelector('.chip.prio')).backgroundColor : '',
      op: Number(getComputedStyle(el).opacity), lane: el.closest('.lane').querySelector('h3 span').textContent }));
    const needs = [...document.querySelectorAll('#needs .nd')].map(el => Number(el.dataset.task)).filter(Boolean);
    return { cards, needs, bad: rgb('var(--bad)'), warn: rgb('var(--warn)'), lanes: [...document.querySelectorAll('.lane h3 span:first-child')].map(x => x.textContent) };
  });
  const card = (id) => cl.cards.find(x => x.id === id) || {};
  check('classic: every open card has its P chip', [1, 2, 3, 4, 5, 6, 7].every(i => card(i).chip === 'P' + [0, 3, 1, 4, 0, 2, 2][i - 1]), cl.cards.map(x => [x.id, x.chip]));
  check('classic: P0 is red, P1 amber', card(1).bg === cl.bad && card(3).bg === cl.warn, [card(1).bg, card(3).bg]);
  check('classic: P3 and P4 are faded, the rest not', card(2).op < 1 && card(4).op < 1 && card(1).op === 1 && card(6).op === 1, cl.cards.map(x => [x.id, x.op]));
  check('classic: the Approved lane is now Up next', cl.lanes.includes('Up next') && !cl.lanes.includes('Approved'), cl.lanes);
  const upNext = cl.cards.filter(x => x.lane === 'Up next').map(x => x.id);
  check('classic: Up next in pick order: your order, then by priority', JSON.stringify(upNext) === '[7,5,4]', upNext);
  const parked = cl.cards.filter(x => x.lane === 'Parked').map(x => x.id);
  check('classic: a lane is sorted by priority', JSON.stringify(parked) === '[1,6]', parked);
  check('classic: Needs you by priority', JSON.stringify(cl.needs.slice(0, 3)) === '[1,6,2]', cl.needs);
  await c.keyboard.press('Escape'); await c.waitForTimeout(300);
  await c.evaluate(() => openTask(4)); await c.waitForTimeout(800);
  const ctl = await c.evaluate(() => [...document.querySelectorAll('.task-pane .prio-ctl [data-p]')].map(b => b.dataset.p + (b.getAttribute('aria-checked') === 'true' ? '*' : '')).join(' '));
  check('classic: the task pane shows its priority (Details)', ctl === '0 1 2 3 4*', ctl);
  await c.click('.task-pane .tp-sidetabs [data-side="details"]');
  await c.click('.task-pane .prio-ctl [data-p="1"]');
  check('classic: and sets it', await until(() => prio(4) === 1), prio(4));
  check('no page errors (classic)', !cerr.length, cerr);
  await c.close();

  // ── 3D ──
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errs = []; p.on('pageerror', e => errs.push(String(e)));
  await p.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(3500);
  await p.click('#side-btns [data-side="needs"]'); await p.waitForSelector('#needs .nd');
  const d = await p.evaluate(() => {
    const b = (id) => document.querySelector(`.blk[data-id="${id}"]`);
    const moving = (id) => b(id).getAnimations({ subtree: true }).filter(a => a.effect.getComputedTiming().iterations === Infinity).length;
    return {
      flags: document.querySelectorAll('.flag').length,
      stairs: document.querySelectorAll('.stairs .step').length, stools: document.querySelectorAll('.stool').length,
      labels: [...document.querySelectorAll('.stairs .step-l, .slab .step-l')].map(x => x.textContent).sort().join(' '),
      // where each block stands: its height above the ground, and the top of its priority's step
      z: [1, 2, 3, 4, 5, 6, 7].map(id => new DOMMatrix(b(id).style.transform).m43),
      stepZ: [1, 2, 3, 4, 5, 6, 7].map(id => (4 - R.tasks.get(id).t.prio) * SCENE.RISE),
      y: Object.fromEntries([1, 4, 5, 6, 7].map(id => [id, R.tasks.get(id).y])),
      faded: [1, 2, 3, 4, 5, 6, 7].filter(id => b(id).classList.contains('faded')),
      moving: [1, 2, 6].map(moving),
      marks: [...document.querySelectorAll('.slab .mark .long')].map(x => x.textContent),
      ready: [7, 5, 4].map(id => { const o = R.tasks.get(id); return [o.y, o.x]; }),
      needs: [...document.querySelectorAll('#needs .nd')].map(el => [Number(el.dataset.task), (el.querySelector('.pb') || {}).textContent || '']),
      legend: document.querySelector('.legend').textContent,
      sched: null,
    };
  });
  check('3d: no flags', d.flags === 0, d.flags);
  check('3d: the lanes\' floor is a staircase of four steps, no stools', d.stairs === 4 && d.stools === 0, [d.stairs, d.stools]);
  check('3d: each step says its priority (P4 on the ground)', d.labels === 'P0 P1 P2 P3 P4', d.labels);
  check('3d: each block stands on its priority\'s step (P4 on the ground … P0 four steps up)', d.z.every((z, i) => Math.abs(z - d.stepZ[i]) < 0.5) && d.z[0] > 0, [d.z, d.stepZ]);
  check('3d: P3 and P4 blocks are faded', JSON.stringify(d.faded) === '[2]', d.faded);  // #4 is P1 now (set in the classic view)
  check('3d: a P3 block that needs you keeps still; the important ones move', d.moving[0] > 0 && d.moving[1] === 0 && d.moving[2] > 0, d.moving);
  check('3d: the Approved lane is now Up next', d.marks.includes('Up next') && !d.marks.includes('Approved'), d.marks);
  // #4 was raised to P1 in the classic view: Up next holds #5 P0, #4 P1, #7 P2
  check('3d: a lane climbs by priority: P0 at the back, then P1, then P2 in front', d.y[5] < d.y[4] && d.y[4] < d.y[7] && d.y[1] < d.y[6], d.y);
  check('3d: Needs you by priority, each with its badge', JSON.stringify(d.needs.slice(0, 3)) === JSON.stringify([[1, 'P0'], [6, 'P2'], [2, 'P3']]), d.needs);
  check('3d: the legend explains the steps', /P0/.test(d.legend) && /step/i.test(d.legend) && !/flag/i.test(d.legend), d.legend);
  await p.evaluate(() => openTask(2)); await p.waitForTimeout(800);
  const ctl3 = await p.evaluate(() => [...document.querySelectorAll('.task-pane .prio-ctl [data-p]')].map(b => b.dataset.p + (b.getAttribute('aria-checked') === 'true' ? '*' : '')).join(' '));
  check('3d: the task pane shows its priority (Details)', ctl3 === '0 1 2 3* 4', ctl3);
  await p.click('.task-pane .tp-sidetabs [data-side="details"]');
  await p.click('.task-pane .prio-ctl [data-p="1"]');
  check('3d: and sets it', await until(() => prio(2) === 1), prio(2));
  const raised = await until(() => p.evaluate(() => { const el = document.querySelector('.blk[data-id="2"]');
    return !el.classList.contains('faded') && el.getAnimations({ subtree: true }).some(a => a.effect.getComputedTiming().iterations === Infinity)
      && Math.abs(new DOMMatrix(el.style.transform).m43 - 3 * SCENE.RISE) < 0.5; }));
  check('3d: raised to P1, it climbs to the P1 step and starts moving', raised);
  const tip = await p.evaluate(() => { const el = document.querySelector('.blk[data-id="1"] .f.top'), r = el.getBoundingClientRect();
    el.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 })); return document.getElementById('tip').textContent; });
  check('3d: the hover says the priority', /P0 urgent/.test(tip), tip);
  await p.keyboard.press('Escape'); await p.waitForTimeout(300);
  await p.evaluate(() => GF.openSchedule());
  await p.waitForSelector('#gf-schedule .sc-r', { timeout: 15000 }).catch(() => {});
  // #137: the Schedule's line is the server's; #2 is P1 now, #4 P1 (raised in the classic view): yours first, then P0, then P1
  const sc = await p.evaluate(() => ({ ids: [...document.querySelectorAll('#gf-schedule .sc-ol[data-block="work"] .sc-r')].map(r => Number(r.dataset.id)),
    steps: [...document.querySelectorAll('#gf-schedule #sc-order .st')].map(x => x.textContent.replace(/^\d/, '')) }));
  check('3d: the Schedule lists your order, then the rest by priority (P1s by id)', JSON.stringify(sc.ids) === '[7,5,2,4]', sc.ids);
  check('3d: …and says so in its Order rule', sc.steps.includes('Your order') && sc.steps.includes('P0 → P4'), sc.steps);
  check('no page errors (3d)', !errs.length, errs);
  await p.close();
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('priority ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('priority ui ok (classic + 3d: P chips and badges, P0 red / P1 amber, faded P3–P4, lanes and needs by priority, Up next in pick order, set from the task, a staircase in each lane, a block on its priority’s step, still low-priority needs, hover, the Schedule by priority)');
