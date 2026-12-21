import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_stats_ui.mjs — the new interface's Stats page (/v#/stats), desk and phone, on a throwaway dashboard (its own port,
// a temporary queue; OPQ_NO_KICK: nothing is launched). Each account shows its 5-hour and weekly use as /api/state has
// it, with the stop line; an account whose login ran out says so and offers Sign in again. Work through the range is
// drawn from /api/stats' sessions, stacked by account, night work outlined. The numbers match /api/perf, /api/stats and
// /api/misses; the range switch (24 hours, 7 days, 30 days) changes the route and the numbers. No page errors, no hex
// colour in page-stats.css, the dark theme applies, and nothing is wider than a phone.
//
//   node tests/v_stats_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
//   SHOTS=/some/dir                      also saves desk (dark, light) and phone screenshots there
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-stats-ui-'));
const PORT = 8855;
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second,third=${T}/third\nGODFATHER_ACCOUNT=main\nOFF_HOURS=19:00-07:00\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED', 'CLAUDE_CODE_OAUTH_TOKEN']) delete env[k];
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8', cwd: S });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };

// a queue: a running task, a parked one (the gate stopped it), one finished 4 hours ago, one finished 2.5 days ago, a plan
const N = Date.now() / 1000;
mkdirSync(join(T, 'state'), { recursive: true });
for (const a of ['main', 'second', 'third']) mkdirSync(join(T, a, 'projects', '-work'), { recursive: true });
// usage readings, kept fresh: main and second read, third's login ran out
const iso = (hrs) => new Date((N + hrs * 3600) * 1000).toISOString();
const U = { main: [34, 52, 2.5, 70], second: [62, 38, 1.5, 100] };
for (const [n, [f, w, r5, r7]] of Object.entries(U)) writeFileSync(join(T, 'state', `usage-${n}.json`), JSON.stringify({
  ok: true, at: N, ttl: 99999, five_hour: f, seven_day: w, five_hour_resets: iso(r5), seven_day_resets: iso(r7) }));
writeFileSync(join(T, 'state', 'usage-third.json'), JSON.stringify({ ok: false, at: N, ttl: 99999, auth: 'refresh-expired',
  error: 'login expired: its refresh token ran out 3 hours ago' }));
py(`import sys, json, os, time; sys.path.insert(0, '.'); import opq
N = ${N}; T = ${JSON.stringify(T)}
c = opq.db()
def task(i, title, st, created, fin=None):
    c.execute("INSERT INTO tasks(id, title, status, hands, stake, size, created_at, updated_at, finished_at, reviewed) VALUES (?,?,?,?,?,?,?,?,?,?)",
              (i, title, st, 'solo', 'build', 'M', N - created * 3600, N - (fin or created) * 3600, N - fin * 3600 if fin else None, 1 if st == 'done' else 0))
task(1, 'Alpha: running with scouts', 'running', 6)
task(2, 'Beta: parked at the gate', 'parked', 9)
task(3, 'Gamma: finished after a redo', 'done', 20, 4)
task(4, 'Delta: a plan to approve', 'plan_ready', 3)
task(5, 'Epsilon: finished days ago', 'done', 70, 60)
c.execute("DELETE FROM transitions")
def ev(tid, h, kind, text='', actor='dispatcher'):
    c.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,?,?,?)", (tid, N - h * 3600, kind, actor, text))
ev(1, 6, 'added', '[just do it] Alpha', 'godfather'); ev(1, 5.5, 'worker-started', 'q1-alpha-running-with on main (opus)')
ev(2, 9, 'added', 'Beta', 'godfather'); ev(2, 8.9, 'planner-started', 'p2-beta-parked-at-the on second (opus)'); ev(2, 8.5, 'planned', 'What: beta', 'planner#2')
ev(2, 7, 'approved-plan', '', 'godfather'); ev(2, 6.8, 'worker-started', 'q2-beta-parked-at-the on second (opus)')
ev(2, 5, 'parked', 'which branch?', 'worker#2')
open(os.path.join(T, 'state', 'gate.jsonl'), 'w').write(json.dumps({'at': N - 5.2 * 3600, 'decision': 'deny', 'task': 2, 'session': 'q2-beta-parked-at-the', 'category': 'production', 'reason': 'pushes to main', 'what': 'git push origin main'}) + '\\n')
ev(3, 20, 'added', '[just do it] Gamma', 'godfather'); ev(3, 19.8, 'worker-started', 'q3-gamma-finished-af on main (opus)'); ev(3, 18, 'nudged', 'idle 20m without reporting')
ev(3, 12, 'done', 'shipped', 'worker#3'); ev(3, 10, 'redo', 'add the chart', 'godfather'); ev(3, 9.5, 'worker-resumed', 'q3-gamma-finished-af on second (opus)'); ev(3, 4, 'done', 'with the chart', 'worker#3')
ev(4, 3, 'added', 'Delta', 'godfather'); ev(4, 2.9, 'planner-started', 'p4-delta-a-plan-to-ap on second (opus)'); ev(4, 2.5, 'planned', 'What: delta', 'planner#4')
ev(5, 70, 'added', '[just do it] Epsilon', 'godfather'); ev(5, 69, 'worker-started', 'q5-epsilon-finished on main (opus)'); ev(5, 60, 'done', 'done', 'worker#5')
c.execute("UPDATE tasks SET session='q1-alpha-running-with', session_account='main', started_at=? WHERE id=1", (N - 5.5 * 3600,))
c.commit()
isoz = lambda ts: time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(ts))
def reply(ts, mid, out):
    return json.dumps({'type': 'assistant', 'timestamp': isoz(ts), 'message': {'id': mid, 'usage': {'input_tokens': 5, 'output_tokens': out, 'cache_read_input_tokens': 1000}}})
p = os.path.join(T, 'main', 'projects', '-work', 's1.jsonl')
open(p, 'w').write('\\n'.join([json.dumps({'type': 'custom-title', 'customTitle': 'q1-alpha-running-with', 'sessionId': 's1'}), reply(N - 5 * 3600, 'm1', 400000), reply(N - 3600, 'm2', 800000)]) + '\\n')
with open(os.path.join(T, 'state', 'samples.jsonl'), 'w') as f:
    for k in range(7 * 8):
        ts = N - 7 * 86400 + k * 3 * 3600
        f.write(json.dumps({'at': ts, 'load': 2.5, 'cores': 8, 'mem_avail_gb': 6, 'mem_total_gb': 16, 'level': 'ok',
                            'accounts': {'main': {'five_hour': 30, 'seven_day': 10 + k * 0.75, 'sessions': 2, 'busy': 1, 'queue': 1},
                                         'second': {'five_hour': 20, 'seven_day': 5 + k * 0.6, 'sessions': 1, 'busy': 1, 'queue': 1}}}) + '\\n')
`);

const css = readFileSync(join(S, 'ui', 'page-stats.css'), 'utf8');
check('page-stats.css has no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css.replace(/\/\*[\s\S]*?\*\//g, '')), css.match(/#[0-9a-fA-F]{3,8}\b/g));
const js = readFileSync(join(S, 'ui', 'page-stats.js'), 'utf8');
check('page-stats.js builds no HTML strings and uses no signal', !/innerHTML|insertAdjacentHTML|--signal/.test(js));

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
const compact = (n) => { n = +n || 0; const a = Math.abs(n); for (const [d, u] of [[1e9, 'B'], [1e6, 'M'], [1e3, 'k']]) if (a >= d) return (n / d).toFixed(a >= d * 10 ? 0 : 1) + u; return String(Math.round(n)); };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/v`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  // the other pages are built by others, in parallel: serve them empty so one of theirs mid-edit can't fail this test
  const only = async (pg) => { await pg.route(/\/v\/page-(?!stats)[a-z]+\.js/, r => r.fulfill({ status: 200, contentType: 'text/javascript', body: '' })); return pg; };
  const p = await only(await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark' }));
  p.setDefaultTimeout(10000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  p.on('console', m => { if (m.type() === 'error' && !/EventSource|stream|Failed to load resource/i.test(m.text())) errors.push(m.text()); });
  await p.goto(`http://localhost:${PORT}/v#/stats`, { waitUntil: 'load' });
  await p.waitForSelector('.stats-acct');
  await p.waitForSelector('.stats-kv[data-k="finished"]');
  await p.waitForSelector('.stats-svg');
  const get = (path) => p.evaluate(async (u) => (await fetch(u)).json(), path);
  check('the nav marks Stats', (await p.textContent('.navitem[aria-current="page"]')).includes('Stats'));

  // accounts: as /api/state says
  const st = await get('/api/state');
  const acct = async (n) => p.$eval(`.stats-acct[data-account="${n}"]`, el => ({
    five: el.querySelector('.stats-meter.five .v').textContent, week: el.querySelector('.stats-meter.week .v').textContent,
    chip: el.querySelector('.stats-chip').textContent, tick: el.querySelector('.stats-meter.five .stats-tick')?.style.left,
    fill: el.querySelector('.stats-meter.five .stats-track i')?.style.width, under: el.querySelector('.stats-meter.five .stats-under')?.textContent,
    sign: !!el.querySelector('a.btn[href="#/settings"]'), dead: el.classList.contains('dead') }));
  check('one block per account', (await p.$$('.stats-acct')).length === st.accounts.length && st.accounts.length === 3, st.accounts.map(a => a.name));
  for (const a of st.accounts.filter(a => a.usage.ok)) {
    const g = await acct(a.name);
    check(`${a.name}: the 5-hour % is the API's`, g.five === `${Math.round(a.usage.five_hour)}%`, [g.five, a.usage.five_hour]);
    check(`${a.name}: the week % is the API's`, g.week === `${Math.round(a.usage.seven_day)}%`, [g.week, a.usage.seven_day]);
    check(`${a.name}: the bar is that long`, parseFloat(g.fill) === a.usage.five_hour, g.fill);
    check(`${a.name}: the stop line is at its cap`, parseFloat(g.tick) === a.caps.five_hour.launch, g.tick);
    check(`${a.name}: it says when it resets`, /^resets \d\d:\d\d$/.test(g.under || ''), g.under);
  }
  check('main is running #1', (await acct('main')).chip === 'Running #1', (await acct('main')).chip);
  const third = await acct('third');
  check('third says its login expired', third.chip === 'Login expired' && third.dead && third.five === 'unknown', third);
  check('third offers Sign in again', third.sign);
  check('the stop line is explained', /past 85%/.test(await p.textContent('.stats-accounts .stats-note')));
  await until(async () => (await p.$$('.stats-weekline')).length >= 2, 5000);
  check("the week's line comes from /api/pool", (await p.$$('.stats-weekline')).length >= 2);

  // the numbers: as the API's
  const numbers = async () => Object.fromEntries(await p.$$eval('.stats-kv', rs => rs.map(r => [r.dataset.k, r.querySelector('.v').textContent])));
  const expect = async (since) => {
    const [D, perf, ms] = await Promise.all([get(`/api/stats?since=${since}`), get(`/api/perf?since=${since}`), get(`/api/misses?since=${since}`)]);
    return { D, finished: String(perf.filter(x => x.status === 'done' && x.end >= D.since).length), tokens: compact(D.totals.tokens.output),
      gates: D.tasks.flatMap(t => t.markers.filter(m => m.kind === 'gate')).length, misses: ms.count,
      run: Object.values(D.sessions).some(pts => pts.some(x => x[1] > 0)) };
  };
  let e = await expect('24h'), n = await numbers();
  check('24 h: tasks finished is /api/perf\'s', n.finished === e.finished && e.finished === '1', [n.finished, e.finished]);
  check('24 h: tokens are /api/stats\'', n.tokens.startsWith(e.tokens) && e.tokens === '1.2M', [n.tokens, e.tokens]);
  check('24 h: gate stops are counted, still waiting on you', n.gates.startsWith(`${e.gates},`) && /waiting on you/.test(n.gates), [n.gates, e.gates]);
  check('24 h: misses are /api/misses\'', e.misses ? n.misses.startsWith(String(e.misses)) : n.misses === 'none', [n.misses, e.misses]);
  check('24 h: waiting on you is an average', /\d+ (min|h)/.test(n.waited), n.waited);
  // the chart: bars as the sessions say, a legend, night outlined
  check('the work chart has bars', e.run && (await p.$$('.stats-svg .stats-bar rect')).length > 0, e.run);
  check('the legend names the accounts', /Account main/.test(await p.textContent('.stats-legend')));
  check('night work is outlined', (await p.$$('.stats-svg .stats-night')).length >= 1);
  check('24 hours is pressed', (await p.getAttribute('.stats-range button[data-range="24h"]', 'aria-pressed')) === 'true');
  // this computer
  check('this computer shows memory and disk', /of [\d.]+ GB/.test(await p.textContent('.stats-comp')) && /GB free/.test(await p.textContent('.stats-comp')));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'desk-stats-dark.png'), fullPage: true });

  // the range switch: 7 days
  await p.click('.stats-range button[data-range="7d"]');
  await until(async () => (await p.evaluate(() => location.hash)) === '#/stats/week');
  await p.waitForSelector('.stats-range button[data-range="7d"][aria-pressed="true"]');
  await until(async () => (await p.$('.stats-kv[data-k="finished"]')) && (await p.textContent('.stats-work h2')) === 'Work through the week');
  await until(async () => (await numbers()).finished === '2', 10000);
  e = await expect('7d'); n = await numbers();
  check('7 days: the route says week', (await p.evaluate(() => location.hash)) === '#/stats/week');
  check('7 days: tasks finished is /api/perf\'s, and more than in 24 h', n.finished === e.finished && e.finished === '2', [n.finished, e.finished]);
  check('7 days: the head says so', /last 7 days/i.test(await p.textContent('.stats-line')), await p.textContent('.stats-line'));
  check('7 days: the numbers heading says week', (await p.textContent('.stats-numbers h2')) === 'The week in numbers');
  // 30 days
  await p.click('.stats-range button[data-range="30d"]');
  await p.waitForSelector('.stats-range button[data-range="30d"][aria-pressed="true"]');
  await until(async () => (await p.$('.stats-svg')) && (await p.textContent('.stats-work h2')) === 'Work through the month');
  check('30 days: a bar a day', (await p.$$('.stats-svg .stats-bar')).length >= 30, (await p.$$('.stats-svg .stats-bar')).length);
  await p.click('.stats-range button[data-range="24h"]');
  await until(async () => (await p.evaluate(() => location.hash)) === '#/stats');
  check('back to 24 hours', await until(async () => (await p.getAttribute('.stats-range button[data-range="24h"]', 'aria-pressed')) === 'true'));
  check('no page errors', errors.length === 0, errors);

  if (SHOTS) {
    const l = await only(await browser.newPage({ viewport: { width: 1440, height: 900 } }));
    await l.goto(`http://localhost:${PORT}/v?theme=light#/stats`, { waitUntil: 'load' });
    await l.waitForSelector('.stats-svg'); await l.waitForTimeout(600);
    await l.screenshot({ path: join(SHOTS, 'desk-stats-light.png'), fullPage: true });
    const w = await only(await browser.newPage({ viewport: { width: 1920, height: 1080 }, colorScheme: 'dark' }));
    await w.goto(`http://localhost:${PORT}/v?theme=dark#/stats/week`, { waitUntil: 'load' });
    await w.waitForSelector('.stats-svg'); await w.waitForTimeout(600);
    await w.screenshot({ path: join(SHOTS, 'desk-stats-1920-week.png'), fullPage: true });
  }

  // dark, at phone width: nothing is wider than the screen
  const m = await only(await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: 'dark' }));
  const merr = [];
  m.on('pageerror', e => merr.push(String(e)));
  await m.goto(`http://localhost:${PORT}/v?theme=dark#/stats`, { waitUntil: 'load' });
  await m.waitForSelector('.stats-acct');
  await m.waitForSelector('.stats-svg');
  await m.waitForTimeout(600);
  check('phone: dark tokens apply', await m.evaluate(() => getComputedStyle(document.body).backgroundColor) === 'rgb(23, 24, 27)');
  check('phone: the range switch shows', await m.isVisible('.stats-range'));
  check('phone: nothing is wider than the phone', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
  check('phone: the chart and its labels fit', await m.evaluate(() => [...document.querySelectorAll('.stats-svg, .stats-svg text')].every(el => el.getBoundingClientRect().right <= 390)));
  check('phone: no stray null text', !(await m.textContent('main')).includes('null'));
  check('phone: no page errors', merr.length === 0, merr);
  if (SHOTS) await m.screenshot({ path: join(SHOTS, 'phone-stats-dark.png'), fullPage: true });
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_stats_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_stats_ui');
