import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// replay_ui.mjs — Stats' Play: the range played back on a stage (#42, GF-32; the operator asked for it). It replaces the first replay, a board of seven lanes (GF-30), and keeps what that promised.
// A Play button in the Stats bar opens a full-screen stage: one platform with an area per state (Inbox, Planning, Your
// call, Up next, Running on each account, Parked, Done). At any moment each task stands in the area of its state then
// (from /api/stats: the spans and the account each running span names; nothing worked out here); a task not yet added
// isn't there, and when the clock reaches its birth it drops in from the top; a move is a hop; reaching Done bursts;
// a dropped task falls off. A clock and counters (created, done, hours of work) run with it; play / pause, 1× 2× 4×, a
// scrubber; it stops at the end and shows the totals; Esc or Close leaves Play (Stats stays open) and stops everything.
// Reduced motion is the calm version: the same places, no drop, hop, burst or fall. A phone fits, upright and on its
// side; light and dark.
//
//   node tests/replay_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const pw = () => { for (const m of [process.env.PLAYWRIGHT_CORE, 'playwright-core', 'playwright-core']) {
  if (!m) continue; try { return require(m); } catch (e) { /* the next */ } } throw new Error('playwright-core not found: set PLAYWRIGHT_CORE'); };
const { chromium } = pw();

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'replay-ui-'));
const PORT = 8797;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\nOFF_HOURS=19:00-07:00\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8', cwd: S });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

const N = Date.now() / 1000;
mkdirSync(join(T, 'state'), { recursive: true });
for (const a of ['main', 'second']) mkdirSync(join(T, a, 'projects', '-work'), { recursive: true });
py(`import sys; sys.path.insert(0, '.'); import opq
N = ${N}
c = opq.db()
def task(i, title, st, created):
    c.execute("INSERT INTO tasks(id, title, status, hands, stake, size, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)", (i, title, st, 'solo', 'build', 'M', N - created * 3600, N))
task(1, 'Alpha', 'running', 6); task(2, 'Beta', 'parked', 9); task(3, 'Gamma', 'done', 20); task(4, 'Delta', 'plan_ready', 3); task(5, 'Epsilon', 'dropped', 10)
c.execute("DELETE FROM transitions")
def ev(tid, h, kind, text='', actor='dispatcher'):
    c.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,?,?,?)", (tid, N - h * 3600, kind, actor, text))
ev(1, 6, 'added', '[just do it] Alpha', 'godfather'); ev(1, 5.5, 'worker-started', 'q1-alpha on main (opus)')
ev(2, 9, 'added', 'Beta', 'godfather'); ev(2, 8.9, 'planner-started', 'p2-beta on second (opus)'); ev(2, 8.5, 'planned', 'What: beta', 'planner#2')
ev(2, 7, 'approved-plan', '', 'godfather'); ev(2, 6.8, 'worker-started', 'q2-beta on second (opus)'); ev(2, 5, 'parked', 'which branch?', 'worker#2')
ev(3, 20, 'added', '[just do it] Gamma', 'godfather'); ev(3, 19.8, 'worker-started', 'q3-gamma on main (opus)'); ev(3, 4, 'done', 'shipped', 'worker#3')
ev(4, 3, 'added', 'Delta', 'godfather'); ev(4, 2.9, 'planner-started', 'p4-delta on second (opus)'); ev(4, 2.5, 'planned', 'What: delta', 'planner#4')
ev(5, 10, 'added', 'Epsilon', 'godfather'); ev(5, 9.5, 'dropped', 'not needed', 'godfather')
c.execute("UPDATE tasks SET session='q1-alpha', session_account='main', started_at=? WHERE id=1", (N - 5.5 * 3600,))
c.commit()`);

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };
let browser;
const at = (h) => N - h * 3600;
const IDS = [1, 2, 3, 4, 5];
// scrub to a moment; where each task stands then: its area, or '' when it isn't on the stage
const zonesAt = (p, ts) => p.evaluate(({ ts, ids }) => { const sc = document.querySelector('.pl-scrub'); sc.value = String(ts); sc.dispatchEvent(new Event('input', { bubbles: true }));
  return new Promise(r => setTimeout(() => r(ids.map(id => { const b = document.querySelector(`.pl-blk[data-id="${id}"]`); return b && b.checkVisibility() ? b.dataset.zone : ''; })), 80)); }, { ts, ids: IDS });
// every block on the stage stands in its own area, on the platform (after the moves settle)
const inPlace = (p) => p.evaluate(() => new Promise(r => setTimeout(() => r([...document.querySelectorAll('.pl-blk')].filter(b => b.checkVisibility()).filter(b => {
  const z = document.querySelector(`.pl-zone[data-zone="${b.dataset.zone}"] .pl-pile`)?.getBoundingClientRect(), k = b.getBoundingClientRect(), cx = (k.left + k.right) / 2;
  return !z || cx < z.left || cx > z.right || k.bottom > z.bottom + 1 || k.top < z.top - 1; }).map(b => `#${b.dataset.id} ${b.dataset.zone}`)), 450)));
const counters = (p) => p.evaluate(() => ({ created: document.querySelector('.pl-n-created').textContent.trim(), done: document.querySelector('.pl-n-done').textContent.trim(),
  work: Number(document.querySelector('.pl-n-work').dataset.sec) }));
const animOn = (p, id, name) => p.evaluate(({ id, name }) => { const b = document.querySelector(`.pl-blk[data-id="${id}"]`);
  return !!b && (b.getAnimations({ subtree: true }).some(a => a.id === name) || (name === 'burst' && !!document.querySelector('.pl-burst'))); }, { id, name });
// play from a moment at a speed until a task shows an animation (or the time runs out), then pause
async function playUntil(p, ts, speed, id, name, ms = 4000) {
  await zonesAt(p, ts);
  await p.click(`.pl-speed [data-speed="${speed}"]`);
  await p.click('.pl-toggle');
  const ok = await until(() => animOn(p, id, name), ms);
  if (await p.evaluate(() => document.querySelector('.pl-toggle').getAttribute('aria-pressed') === 'true')) await p.click('.pl-toggle');
  return ok;
}
async function openPlay(p) {
  await p.evaluate(() => GF.openStats());
  await until(() => p.evaluate(() => !!document.querySelector('.st-play-btn') && !document.querySelector('.st-loading')));
  await p.waitForTimeout(500);
  await p.click('.st-play-btn');
  const up = await until(() => p.evaluate(() => { const el = document.querySelector('.pl'); return !!el && !el.hidden && document.querySelectorAll('.pl-zone').length >= 8 && !!document.querySelector('.pl-scrub').max; }));
  // it starts playing from the start of the range by itself; the checks below pause it and scrub
  const auto = await p.evaluate(() => { const sc = document.querySelector('.pl-scrub'); return { on: document.querySelector('.pl-toggle').getAttribute('aria-pressed'),
    early: (Number(sc.value) - Number(sc.min)) / (Number(sc.max) - Number(sc.min)) }; });
  if (auto.on === 'true') await p.click('.pl-toggle');
  return up && auto.on === 'true' && auto.early < .2 ? true : (fails.push(`Play opens and plays from the start (got ${JSON.stringify({ up, ...auto })})`), true);
}
const NAMES = 'Inbox|Planning|Your call|Up next|Running · main|Running · second|Parked|Done';
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  const api = JSON.parse(execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/stats?since=24h`], { encoding: 'utf8' }));
  for (const view of ['/3d', '/text']) {
    const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errs = []; p.on('pageerror', e => errs.push(String(e)));
    await p.goto(`http://localhost:${PORT}${view}`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(1500);
    const opened = await openPlay(p);
    const shape = await p.evaluate(() => ({ old: !!document.querySelector('.st-replay-btn, .rp-board'), names: [...document.querySelectorAll('.pl-zone .pl-zone-name')].map(x => x.textContent.trim()).join('|'),
      full: (() => { const r = document.querySelector('.pl').getBoundingClientRect(); return r.width >= innerWidth - 1 && r.height >= innerHeight - 1; })() }));
    check(`${view}: Play opens a full-screen stage with an area per state, running on each account`, opened && shape.names === NAMES && shape.full, shape);
    check(`${view}: the old board is gone (Play replaces it)`, !shape.old, shape);
    check(`${view}: 9.8 hours ago: Gamma running on main, Epsilon in the inbox, the rest not added yet`,
      JSON.stringify(await zonesAt(p, at(9.8))) === '["","","run-main","","inbox"]', await zonesAt(p, at(9.8)));
    check(`${view}: 8.7 hours ago: Beta planning, Gamma running, Epsilon dropped off the stage`,
      JSON.stringify(await zonesAt(p, at(8.7))) === '["","planning","run-main","",""]', await zonesAt(p, at(8.7)));
    const c87 = await counters(p);
    check(`${view}: the counters 8.7 hours ago: 3 created, none done, 11.1 hours of work (Gamma's)`, c87.created === '3' && c87.done === '0' && Math.abs(c87.work - 11.1 * 3600) < 120, c87);
    check(`${view}: 5.9 hours ago: Alpha up next, Beta running on second, Gamma on main`,
      JSON.stringify(await zonesAt(p, at(5.9))) === '["ready","run-second","run-main","",""]', await zonesAt(p, at(5.9)));
    check(`${view}: 3.5 hours ago: Alpha running on main, Beta parked, Gamma done, Delta not yet`,
      JSON.stringify(await zonesAt(p, at(3.5))) === '["run-main","parked","done","",""]', await zonesAt(p, at(3.5)));
    const off = await inPlace(p);
    check(`${view}: every block on the stage stands in its own area, on the platform`, !off.length, off);
    const z27 = await zonesAt(p, at(2.7)), z20 = await zonesAt(p, at(2));
    check(`${view}: 2.7 hours ago: Delta being planned; 2 hours ago: its plan waits for you`, z27[3] === 'planning' && z20[3] === 'plan_ready', [z27, z20]);
    const park = await p.evaluate(() => !!document.querySelector('.pl-blk[data-id="2"] .pl-q'));
    check(`${view}: a parked task wears a question mark`, park, park);
    check(`${view}: a task is born by dropping in from the top`, await playUntil(p, at(6.03), 1, 1, 'drop'));
    check(`${view}: a task that changes area hops there`, await playUntil(p, at(5.53), 1, 1, 'hop'));
    check(`${view}: landing in Done bursts`, await playUntil(p, at(4.03), 1, 3, 'burst'));
    check(`${view}: a dropped task falls off`, await playUntil(p, at(9.53), 1, 5, 'fall'));
    // play runs the clock, pause stops it
    await zonesAt(p, at(20));
    const clock0 = await p.evaluate(() => document.querySelector('.pl-clock').textContent);
    await p.click('.pl-speed [data-speed="4"]');
    await p.click('.pl-toggle');
    await p.waitForTimeout(900);
    const playing = await p.evaluate(() => ({ clock: document.querySelector('.pl-clock').textContent, on: document.querySelector('.pl-toggle').getAttribute('aria-pressed'),
      t: Number(document.querySelector('.pl-scrub').value) }));
    check(`${view}: Play runs the clock`, playing.on === 'true' && playing.t > at(20) + 600 && playing.clock !== clock0, playing);
    await p.click('.pl-toggle');
    const paused = await p.evaluate(async () => { const a = Number(document.querySelector('.pl-scrub').value); await new Promise(r => setTimeout(r, 500));
      return { a, b: Number(document.querySelector('.pl-scrub').value), on: document.querySelector('.pl-toggle').getAttribute('aria-pressed') }; });
    check(`${view}: Pause stops it`, paused.a === paused.b && paused.on === 'false', paused);
    const speeds = await p.evaluate(() => [...document.querySelectorAll('.pl-speed [data-speed]')].map(b => b.dataset.speed).join(','));
    check(`${view}: speeds 1×, 2×, 4×`, speeds === '1,2,4', speeds);
    // the end: it stops by itself and shows the totals
    await p.evaluate(() => { const sc = document.querySelector('.pl-scrub'); sc.value = String(Number(sc.max) - 60); sc.dispatchEvent(new Event('input', { bubbles: true })); });
    await p.click('.pl-toggle');
    const ended = await until(() => p.evaluate(() => document.querySelector('.pl-toggle').getAttribute('aria-pressed') === 'false' && !document.querySelector('.pl-end').hidden), 5000);
    const fin = await counters(p);
    check(`${view}: at the end it stops and shows the totals`, ended, ended);
    check(`${view}: the totals: 5 created, 1 done, the hours of work /api/stats counts`, fin.created === '5' && fin.done === '1' && Math.abs(fin.work - api.totals.running) < 120,
      { fin, running: api.totals.running });
    const endText = await p.evaluate(() => document.querySelector('.pl-end').textContent);
    check(`${view}: the end card says it in words`, /5\b[^0-9]*created|created[^0-9]*5\b/i.test(endText) && /1\b[^0-9]*done|done[^0-9]*1\b/i.test(endText), endText);
    // the range switch inside Play: 3 days, played from its start
    await p.click('.pl-range button:nth-child(2)');
    const three = await until(() => p.evaluate(() => { const sc = document.querySelector('.pl-scrub'); return !document.querySelector('.pl.pl-loading') &&
      Math.abs((sc.max - sc.min) / 3600 - 72) < 1 && document.querySelector('.pl-range button:nth-child(2)').getAttribute('aria-pressed') === 'true'; }), 10000);
    check(`${view}: 3 days from inside Play loads that range and plays it`, three);
    if (await p.evaluate(() => document.querySelector('.pl-toggle').getAttribute('aria-pressed') === 'true')) await p.click('.pl-toggle');
    await p.click('.pl-range button:nth-child(1)');
    await until(() => p.evaluate(() => { const sc = document.querySelector('.pl-scrub'); return Math.abs((sc.max - sc.min) / 3600 - 24) < 1; }), 10000);
    // Esc leaves Play, Stats stays; nothing is left running
    await p.keyboard.press('Escape');
    await p.waitForTimeout(400);
    const rest = await p.evaluate(() => ({ play: !!document.querySelector('.pl:not([hidden])'), stats: !!document.querySelector('dialog.gf-stats-dlg[open]'),
      anim: document.getAnimations().filter(a => a.playState === 'running' && a.effect?.target?.closest?.('.pl')).length }));
    check(`${view}: Esc leaves Play, Stats stays open, nothing left running`, !rest.play && rest.stats && rest.anim === 0, rest);
    await p.click('.st-play-btn');
    await until(() => p.evaluate(() => !!document.querySelector('.pl:not([hidden])')));
    await p.click('.pl-close');
    await p.waitForTimeout(300);
    check(`${view}: Close leaves Play too`, await p.evaluate(() => !document.querySelector('.pl:not([hidden])') && !!document.querySelector('dialog.gf-stats-dlg[open]')));
    check(`${view}: no page errors`, !errs.length, errs);
    await p.close();
  }
  // reduced motion: the calm version, the same places
  const calm = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
  await calm.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await calm.waitForTimeout(1500);
  // Play pressed before the Stats data has come opens when it does
  await calm.route('**/api/stats*', async (r) => { await new Promise(res => setTimeout(res, 1500)); await r.continue(); });
  await calm.evaluate(() => GF.openStats());
  await calm.waitForSelector('.st-play-btn');
  await calm.click('.st-play-btn');
  const early = await until(() => calm.evaluate(() => { const el = document.querySelector('.pl'); return !!el && !el.hidden && !!document.querySelector('.pl-scrub').max; }), 8000);
  check('Play pressed before the data came opens when it does', early);
  await calm.unroute('**/api/stats*');
  if (await calm.evaluate(() => document.querySelector('.pl-toggle')?.getAttribute('aria-pressed') === 'true')) await calm.click('.pl-toggle');
  const calmZones = await zonesAt(calm, at(3.5));
  const lively = [];
  for (const [ts, id, name] of [[at(6.03), 1, 'drop'], [at(5.53), 1, 'hop'], [at(4.03), 3, 'burst'], [at(9.53), 5, 'fall']]) if (await playUntil(calm, ts, 1, id, name, 1500)) lively.push(name);
  check('reduced motion: the same places', JSON.stringify(calmZones) === '["run-main","parked","done","",""]', calmZones);
  check('reduced motion: no drop, hop, burst or fall', !lively.length, lively);
  await calm.close();
  // a phone, upright and on its side; dark
  for (const [w, hh, scheme] of [[390, 844, 'light'], [844, 390, 'dark']]) {
    const ph = await browser.newPage({ viewport: { width: w, height: hh }, colorScheme: scheme, hasTouch: true, isMobile: true });
    await ph.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await ph.waitForTimeout(1500);
    await openPlay(ph);
    await zonesAt(ph, at(3.5));
    const fit = await ph.evaluate(() => { const pl = document.querySelector('.pl'); const out = [...document.querySelectorAll('.pl-zone, .pl-toggle, .pl-scrub, .pl-close, .pl-n-done')]
      .filter(el => { const r = el.getBoundingClientRect(); return r.left < -1 || r.right > innerWidth + 1 || r.bottom > innerHeight + 1 || r.top < -1; }).map(el => el.className);
      const st = document.querySelector('.pl-stage').getBoundingClientRect();
      const bg = getComputedStyle(pl).backgroundColor.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number);
      return { wide: [pl.scrollWidth, pl.clientWidth], out, stageH: Math.round(st.height), lum: (0.2126 * bg[0] + 0.7152 * bg[1] + 0.0722 * bg[2]) / 255 }; });
    check(`phone ${w}×${hh}: everything on screen, no sideways scroll, room for the stage`, fit.wide[0] <= fit.wide[1] + 1 && !fit.out.length && fit.stageH >= 140, fit);
    check(`phone ${w}×${hh}: ${scheme} colours`, scheme === 'dark' ? fit.lum < 0.25 : fit.lum > 0.8, fit.lum);
    await ph.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('replay ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('replay ui ok (both views: Play opens a full-screen stage, an area per state and per account, each task where it stood at the scrubbed moment, born by a drop, hops, a burst in Done, a dropped task falls, counters, play / pause / speeds, stops at the end with the totals, Esc and Close leave Play only, nothing left running; reduced motion calm; phone upright and on its side; light and dark)');
