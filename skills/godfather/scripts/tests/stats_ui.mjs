import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// stats_ui.mjs — the Stats view (#29) in both dashboard views, on a throwaway dashboard (its own port, a temporary
// queue; OPQ_NO_KICK: nothing is launched). A Stats button opens one time axis: the range (24 hours / 3 days / week),
// the brush, each account's usage, the queue's sessions, CPU and memory, one lane per task with its markers, and the
// totals; a lane opens how that task went (q perf), sub-agent tokens apart. It draws exactly what /api/stats says,
// moves only a little (segments ease in once, a running lane breathes, the now line glides), nothing under reduced
// motion, fits a phone with no sideways scroll, has its own dark colours, and asks no other host for anything.
//
//   node tests/stats_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core (else require('playwright-core'))
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core')); }
catch (e) { console.error('stats_ui: playwright-core not found; set PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core'); process.exit(2); }

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'stats-ui-'));
const PORT = 8792;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\nOFF_HOURS=19:00-07:00\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8', cwd: S });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

// a queue with a running task (sub-agents), a parked one, a finished one with a nudge, a failed launch and a redo, a plan
const N = Date.now() / 1000;
mkdirSync(join(T, 'state'), { recursive: true });
for (const a of ['main', 'second']) mkdirSync(join(T, a, 'projects', '-work'), { recursive: true });
py(`import sys, json, os, time; sys.path.insert(0, '.'); import opq
N = ${N}; T = ${JSON.stringify(T)}
c = opq.db()
def task(i, title, st, created, fin=None):
    c.execute("INSERT INTO tasks(id, title, status, hands, stake, size, created_at, updated_at, finished_at, reviewed) VALUES (?,?,?,?,?,?,?,?,?,?)",
              (i, title, st, 'solo', 'build', 'M', N - created * 3600, N - (fin or created) * 3600, N - fin * 3600 if fin else None, 1 if st == 'done' else 0))
task(1, 'Alpha: running with scouts', 'running', 6)
task(2, 'Beta: parked on a question', 'parked', 9)
task(3, 'Gamma: finished after a redo', 'done', 20, 4)
task(4, 'Delta: a plan to approve', 'plan_ready', 3)
c.execute("DELETE FROM transitions")
def ev(tid, h, kind, text='', actor='dispatcher'):
    c.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,?,?,?)", (tid, N - h * 3600, kind, actor, text))
ev(1, 6, 'added', '[just do it] Alpha', 'godfather'); ev(1, 5.9, 'launch-failed', 'launch on main failed: command too long'); ev(1, 5.5, 'worker-started', 'q1-alpha-running-with on main (opus)')
ev(2, 9, 'added', 'Beta', 'godfather'); ev(2, 8.9, 'planner-started', 'p2-beta-parked-on-a-q on second (opus)'); ev(2, 8.5, 'planned', 'What: beta', 'planner#2')
ev(2, 7, 'approved-plan', '', 'godfather'); ev(2, 6.8, 'worker-started', 'q2-beta-parked-on-a-q on second (opus)'); ev(2, 5, 'parked', 'which branch?', 'worker#2')
ev(3, 20, 'added', '[just do it] Gamma', 'godfather'); ev(3, 19.8, 'worker-started', 'q3-gamma-finished-af on main (opus)'); ev(3, 18, 'nudged', 'idle 20m without reporting')
ev(3, 12, 'done', 'shipped', 'worker#3'); ev(3, 10, 'redo', 'add the chart', 'godfather'); ev(3, 9.5, 'worker-resumed', 'q3-gamma-finished-af on second (opus)'); ev(3, 4, 'done', 'with the chart', 'worker#3')
ev(4, 3, 'added', 'Delta', 'godfather'); ev(4, 2.9, 'planner-started', 'p4-delta-a-plan-to-ap on second (opus)'); ev(4, 2.5, 'planned', 'What: delta', 'planner#4')
c.execute("UPDATE tasks SET report='REPORT-GAMMA: shipped with the chart.' WHERE id=3")
c.execute("UPDATE tasks SET session='q1-alpha-running-with', session_account='main', started_at=? WHERE id=1", (N - 5.5 * 3600,))
c.commit()
iso = lambda ts: time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(ts))
def reply(ts, mid, out, side=False):
    d = {'type': 'assistant', 'timestamp': iso(ts), 'message': {'id': mid, 'usage': {'input_tokens': 5, 'output_tokens': out, 'cache_read_input_tokens': 1000}}}
    if side: d['isSidechain'] = True
    return json.dumps(d)
p = os.path.join(T, 'main', 'projects', '-work', 's1.jsonl')
open(p, 'w').write('\\n'.join([json.dumps({'type': 'custom-title', 'customTitle': 'q1-alpha-running-with', 'sessionId': 's1'}), reply(N - 5 * 3600, 'm1', 4000), reply(N - 3600, 'm2', 6000)]) + '\\n')
os.makedirs(os.path.join(T, 'main', 'projects', '-work', 's1', 'subagents'))
for i, (desc, out) in enumerate((('Scout one', 30000), ('Scout two', 50000))):
    open(os.path.join(T, 'main', 'projects', '-work', 's1', 'subagents', f'agent-{i}.jsonl'), 'w').write(reply(N - 2 * 3600, f'a{i}', out, True) + '\\n')
    open(os.path.join(T, 'main', 'projects', '-work', 's1', 'subagents', f'agent-{i}.meta.json'), 'w').write(json.dumps({'description': desc}))
with open(os.path.join(T, 'state', 'samples.jsonl'), 'w') as f:
    for k in range(120):
        ts = N - 6 * 3600 + k * 180
        f.write(json.dumps({'at': ts, 'load': 2 + (k % 20) / 4, 'cores': 8, 'mem_avail_gb': 9 - (k % 30) / 10, 'mem_total_gb': 16, 'level': 'tight' if k % 37 == 0 else 'ok',
                            'accounts': {'main': {'five_hour': 20 + k / 3, 'seven_day': 55 + k / 20, 'sessions': 4, 'busy': 1, 'queue': 1},
                                         'second': {'five_hour': 10, 'seven_day': 30, 'sessions': 2, 'busy': 1, 'queue': 1}}}) + '\\n')
`);

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const api = async (q) => (await fetch(`http://localhost:${PORT}/api/stats?since=${q}`)).json();
let browser;
try {
  await until(async () => (await fetch(`http://localhost:${PORT}/api/stats`)).ok, 15000);
  const A24 = await api('24h'), A3 = await api('3d');
  check('api: four tasks in 3 days', A3.tasks.map(t => t.id).sort().join() === '1,2,3,4', A3.tasks.map(t => t.id));
  check('api: sub-agents counted for #1', (A24.tasks.find(t => t.id === 1) || {}).tokens?.subagents_output === 80000, A24.tasks.find(t => t.id === 1)?.tokens);
  browser = await chromium.launch();

  for (const [view, path] of [['classic', '/text'], ['3d', '/3d']]) {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const p = await ctx.newPage();
    p.setDefaultTimeout(8000);
    const errors = [], foreign = [], statsCalls = [];
    p.on('pageerror', e => errors.push(String(e)));
    p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    p.on('request', r => { const u = new URL(r.url()); if (u.hostname !== 'localhost' && !/fonts\.(googleapis|gstatic)\.com$/.test(u.hostname)) foreign.push(r.url());
      if (u.pathname === '/api/stats') statsCalls.push(u.search); });
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await p.waitForTimeout(1200);
    check(`${view}: a Stats button`, await p.locator('#stats-btn').isVisible());
    await p.click('#stats-btn');
    check(`${view}: Stats opens`, await until(() => p.evaluate(() => !!document.querySelector('.gf-stats-dlg[open] .st-lane'))));
    const hash = await p.evaluate(() => location.hash);
    check(`${view}: #stats in the address`, hash === '#stats', hash);
    check(`${view}: the page behind stops moving and polling`, await p.evaluate(() => document.documentElement.classList.contains('gf-stats-open') && GF.statsOpen()));
    // what it draws is what /api/stats says
    const lanes = await p.evaluate(() => [...document.querySelectorAll('.st-lane')].map(x => +x.dataset.task));
    check(`${view}: one lane per task in the range`, lanes.slice().sort().join(), A24.tasks.map(t => t.id).sort().join());
    const tileV = (await p.textContent('.st-tile .v')).trim(), wantV = (A24.totals.tokens.output / 1000).toFixed(A24.totals.tokens.output >= 1e4 ? 0 : 1) + 'k';
    check(`${view}: the output tile`, tileV === wantV, [tileV, wantV]);
    check(`${view}: bands for each account, sessions, CPU, memory`, await p.evaluate(() => [...document.querySelectorAll('.st-main svg text.ink')].map(t => t.textContent).filter(t => /usage|sessions|CPU|memory/i.test(t)).length >= 5));
    check(`${view}: off-hours shaded`, await p.evaluate(() => [...document.querySelectorAll('.st-main svg rect')].some(r => r.getAttribute('fill') === 'var(--st-off)')));
    check(`${view}: #2 waits on you (orange, words inside)`, await p.evaluate(() => /parked · on you/.test(document.querySelector('.st-lane[data-task="2"]').textContent)));
    const kinds = await p.evaluate(() => [...document.querySelectorAll('.st-lane[data-task="1"] .st-glyph, .st-lane[data-task="2"] .st-glyph, .st-lane[data-task="3"] .st-glyph')].length);
    const want = A24.tasks.filter(t => [1, 2, 3].includes(t.id)).reduce((n, t) => n + t.markers.length, 0);
    check(`${view}: a marker for each approval, park, nudge, redo, failed launch`, kinds === want && want >= 3, [kinds, want]);
    check(`${view}: the legend names six states and six markers`, await p.evaluate(() => document.querySelectorAll('.st-legend span').length >= 13));
    // motion: the intro eases in and ends; the running lane breathes; the now line sits in the plot
    const anims = await p.evaluate(() => document.getAnimations().map(a => a.animationName));
    check(`${view}: segments ease in`, anims.includes('st-grow'), anims.slice(0, 6));
    await p.waitForTimeout(2800);
    const left = await p.evaluate(() => document.getAnimations().filter(a => a.playState === 'running').map(a => a.animationName));
    check(`${view}: after the intro only the running lane breathes`, left.length >= 1 && left.every(n => n === 'st-breathe'), left);
    const glows = await p.evaluate(() => document.querySelectorAll('.st-glow').length);
    check(`${view}: the breathing lane is #1, the running one`, glows === 1, glows);
    const nowX = await p.evaluate(() => { const n = document.querySelector('.st-main .st-now'); const m = /translateX\(([\d.]+)px/.exec(n.style.transform); return [m && +m[1], n.parentElement.clientWidth, getComputedStyle(n).display]; });
    check(`${view}: the now line inside the plot`, nowX[0] > nowX[1] * 0.5 && nowX[0] < nowX[1] && nowX[2] === 'block', nowX);
    // the range
    await p.click('.st-range button:nth-child(2)');
    check(`${view}: 3 days asks for 3 days`, await until(() => statsCalls.some(q => q.includes('since=3d'))));
    await until(() => p.evaluate(() => document.querySelectorAll('.st-lane').length === 4));
    const ids3 = await p.evaluate(() => [...document.querySelectorAll('.st-lane')].map(x => +x.dataset.task).sort().join());
    check(`${view}: 3 days: every task`, ids3 === '1,2,3,4', ids3);
    // the brush: drag to zoom, then the whole range again
    let bb = null;
    await until(async () => (bb = await p.locator('.st-brush rect').first().boundingBox()) && bb.width > 100);
    await p.mouse.move(bb.x + bb.width * 0.6, bb.y + bb.height / 2); await p.mouse.down();
    await p.mouse.move(bb.x + bb.width * 0.9, bb.y + bb.height / 2, { steps: 10 }); await p.mouse.up();
    await p.waitForTimeout(200);
    check(`${view}: the brush zooms`, await p.evaluate(() => /showing/.test(document.querySelector('.st-sub').textContent) && !document.querySelector('.st-bar button.st-btn[hidden]')));
    const sub1 = await p.textContent('.st-bar .st-sub');
    // drag the chart to move the window
    const lb = await p.locator('.st-lane[data-task="2"] .st-lanehit').boundingBox();  // drag across a lane: it pans, it doesn't open the task
    await p.mouse.move(lb.x + lb.width * 0.6, lb.y + lb.height / 2); await p.mouse.down(); await p.mouse.move(lb.x + lb.width * 0.8, lb.y + lb.height / 2, { steps: 6 }); await p.mouse.up();
    await p.waitForTimeout(200);
    check(`${view}: dragging the chart pans`, (await p.textContent('.st-bar .st-sub')) !== sub1);
    check(`${view}: … and a drag is not a tap`, /Tap a task/.test(await p.textContent('.st-detail')));
    await p.click('text=Show the whole range');
    check(`${view}: back to the whole range`, await p.evaluate(() => !/showing/.test(document.querySelector('.st-sub').textContent)));
    // a lane: how that task went
    await p.click('.st-lane[data-task="1"] .st-lanehit');
    check(`${view}: a lane opens how it went`, await until(() => p.evaluate(() => /Output tokens/.test(document.querySelector('.st-detail').textContent))));
    const det = await p.textContent('.st-detail');
    check(`${view}: … sub-agents apart, by name`, /90,000/.test(det) && /10,000 main thread/.test(det) && /80,000 by 2 sub-agents/.test(det) && /Scout two/.test(det), det.slice(0, 300));
    check(`${view}: … launches and the failed one`, /2 tries · 1 started · 1 failed/.test(det), det.slice(0, 400));
    check(`${view}: … no stray "null" for a part it lacks (#1 has no plan, no report)`, !/null/.test(det), det.slice(-200));
    await p.click('.st-lane[data-task="3"] .st-lanehit');
    await until(() => p.evaluate(() => /REPORT-GAMMA/.test(document.querySelector('.st-detail').textContent)));
    check(`${view}: … its report`, /REPORT-GAMMA/.test(await p.textContent('.st-detail')));
    check(`${view}: … its redo`, /add the chart/.test(await p.textContent('.st-detail')));
    // totals and the table
    check(`${view}: tokens per task, sub-agents apart`, await p.evaluate(() => [...document.querySelectorAll('.st-hrow')].some(r => /#1 Alpha/.test(r.textContent) && r.querySelectorAll('.b span').length === 2)));
    check(`${view}: per day`, await p.evaluate(() => document.querySelectorAll('.st-col').length >= 1));
    const rowsN = await p.evaluate(() => document.querySelectorAll('.st-table tbody tr').length);
    check(`${view}: a table of every task`, rowsN === 4, rowsN);
    // the task window from Stats, then Esc closes Stats
    await p.click('text=Open the task window');
    const opened = () => p.evaluate(() => GF.taskPaneOpen());  // the task pane (#64), both views
    check(`${view}: Open the task window shows the task, Stats closed`, await until(opened) && !(await p.evaluate(() => GF.statsOpen())));
    const hash2 = await p.evaluate(() => location.hash);
    check(`${view}: closing Stats takes #stats off the address`, hash2 === '', hash2);
    await p.evaluate(() => GF.openStats({}));
    await until(() => p.evaluate(() => !!document.querySelector('.gf-stats-dlg[open] .st-lane')));
    await p.keyboard.press('Escape');
    check(`${view}: Esc closes Stats`, await until(() => p.evaluate(() => !GF.statsOpen() && !document.documentElement.classList.contains('gf-stats-open'))));
    check(`${view}: nothing from another host`, foreign.length === 0, foreign);
    check(`${view}: no errors`, errors.length === 0, errors);
    await ctx.close();
  }

  // /#stats opens it on load; a phone: no sideways scroll, a 16px gutter, labels above the lanes; dark colours of its own
  for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, colorScheme: scheme, hasTouch: true, isMobile: true });
    const p = await ctx.newPage();
    const errors = []; p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`http://localhost:${PORT}/text#stats`, { waitUntil: 'domcontentloaded' });
    check(`phone ${scheme}: /#stats opens Stats`, await until(() => p.evaluate(() => !!document.querySelector('.gf-stats-dlg[open] .st-lane'))));
    await p.waitForTimeout(500);
    const w = await p.evaluate(() => { const sc = document.querySelector('.st-scroll'); return [document.documentElement.scrollWidth, innerWidth, sc.scrollWidth, sc.clientWidth,
      getComputedStyle(document.querySelector('.st-wrap')).paddingLeft]; });
    check(`phone ${scheme}: no sideways scroll`, w[0] <= w[1] && w[2] <= w[3], w);
    check(`phone ${scheme}: a 16px gutter`, w[4] === '16px', w[4]);
    check(`phone ${scheme}: lane labels above the bars`, await p.evaluate(() => { const l = document.querySelector('.st-lane[data-task="1"]'); return l.querySelector('text').getBBox().x < 2; }));
    const run = await p.evaluate(() => getComputedStyle(document.querySelector('.gf-stats-dlg')).getPropertyValue('--st-run').trim());
    check(`phone ${scheme}: its own colours`, run === (scheme === 'dark' ? '#33a874' : '#2e9466'), run);
    await p.tap('.st-lane[data-task="2"] .st-lanehit');
    check(`phone ${scheme}: a tap opens the task`, await until(() => p.evaluate(() => /Waiting on you/.test(document.querySelector('.st-detail').textContent))));
    await p.evaluate(() => document.querySelector('.st-scroll').scrollTo(0, 1e6));  // from the bottom, a lane above: not hidden under the sticky bar
    await p.tap('.st-lane[data-task="1"] .st-lanehit', { timeout: 5000 }).catch(e => check(`phone ${scheme}: a lane scrolled back to is tappable`, false, e.message.split('\n')[0]));
    check(`phone ${scheme}: … and opens`, await until(() => p.evaluate(() => /#1 ·/.test(document.querySelector('.st-detail').textContent))));
    check(`phone ${scheme}: no errors`, errors.length === 0, errors);
    await ctx.close();
  }

  // reduced motion: nothing moves
  {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: 'reduce' });
    const p = await ctx.newPage();
    await p.goto(`http://localhost:${PORT}/3d#stats`, { waitUntil: 'domcontentloaded' });
    await until(() => p.evaluate(() => !!document.querySelector('.gf-stats-dlg[open] .st-lane')));
    await p.waitForTimeout(400);
    const a = await p.evaluate(() => document.getAnimations().filter(x => x.playState === 'running' && document.querySelector('.gf-stats-dlg').contains(x.effect && x.effect.target)).map(x => x.animationName || 'transition'));
    check('reduced motion: nothing in Stats moves', a.length === 0, a);
    check('reduced motion: no breathing layer shown', await p.evaluate(() => [...document.querySelectorAll('.st-glow')].every(g => getComputedStyle(g).display === 'none')));
    await ctx.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log(fails.map(f => 'FAIL ' + f).join('\n')); console.log(`${fails.length} failure(s)`); process.exit(1); }
console.log('stats ui ok');
