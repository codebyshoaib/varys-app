import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// memory_ui.mjs — #57 on a throwaway dashboard: the Machine panel's line ("memory: 11.2 of 31 GB free (36%)"), the two
// guard lines as ticks (raised by half while swap is full), swap labelled zram, the queue's shared slice as a bar, the
// Session caps badge; "Edit memory" (six numbers, each with its GB here, checked as you type, saved with an audit line);
// the Sessions table's cap column and pool footer; then a computer that can't cap sessions. At 1280 px and at 390 px.
// #70: the guard's rules (Pause a session when / Hold new sessions when), each with where it stands and the one that
// fired, the queue's own stalls left out, the sessions their own cap slows, and the pause order; shorter on a phone,
// where the swap bar moves into "Edit memory".
// The machine is a stand-in (/proc/meminfo, /proc/swaps, a cgroup tree); the sessions are real tmux sessions in the
// sandbox's private tmux server. SHOTS=<folder> also saves screenshots.
//
//   node tests/memory_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'memory-ui-'));
const PORT = 8785;
const CFG = join(T, 'config');
const GIB = 1024 ** 3;
writeFileSync(CFG, `# mine\nUI_PORT=${PORT}\nACCOUNTS=main=${T}/main\nPRESET=engineer\n`);  // #59: answered, technical words
// 31 GB, 11.2 free, 8 GB of zram swap 99% full
writeFileSync(join(T, 'meminfo'), 'MemTotal:       32529620 kB\nMemFree:         1000000 kB\nMemAvailable:   11744051 kB\nSwapTotal:       8388604 kB\nSwapFree:          65536 kB\n');
writeFileSync(join(T, 'swaps'), 'Filename\tType\tSize\tUsed\tPriority\n/dev/zram0                              partition\t8388604\t8323068\t100\n');
// #70: the machine stalls 30% (full, 10 s), 29% of it the queue's own; the CPU is busy (load far over 1.5 a core)
writeFileSync(join(T, 'psi'), 'some avg10=45.00 avg60=52.50 avg300=16.00 total=1\nfull avg10=30.00 avg60=21.00 avg300=6.00 total=1\n');
const UM = '/user.slice/user-1000.slice/user@1000.service';
const CG = join(T, 'cg'), PROC = join(T, 'proc');
const cgroup = (path, files) => { const d = join(CG, path); mkdirSync(d, { recursive: true }); for (const [k, v] of Object.entries(files)) writeFileSync(join(d, k), v + '\n'); };
mkdirSync(join(PROC, 'self'), { recursive: true });
writeFileSync(join(PROC, 'self', 'cgroup'), `0::${UM}/app.slice/varys-ui.service\n`);
const capped = (gb, events) => ({ 'memory.current': String(Math.round(gb * GIB)), 'memory.high': String(3276 * 1048576), 'memory.max': String(5242 * 1048576),
  'memory.swap.max': String(1638 * 1048576), 'memory.stat': 'anon 1\ninactive_file 0', 'memory.events': events });
cgroup(`${UM}/varys.slice/varys-queue.slice`, { 'memory.current': String(Math.round(6.19 * GIB)), 'memory.high': String(19060 * 1048576),
  'memory.max': String(22237 * 1048576), 'memory.stat': 'inactive_file 0',
  'memory.pressure': 'some avg10=40.00 avg60=50.50 avg300=17.60 total=1\nfull avg10=29.00 avg60=20.00 avg300=6.00 total=1' });
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: CFG, OPQ_DATA: T, OPQ_NO_KICK: '1',
  OPQ_MEMINFO: join(T, 'meminfo'), OPQ_SWAPS: join(T, 'swaps'), OPQ_CAPS: 'on', OPQ_CGROUP_ROOT: CG, OPQ_CGROUP_PROC: PROC,
  OPQ_PSI: join(T, 'psi'), OPQ_LOADAVG: '1000' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

// the sessions: real tmux sessions; each pane's cgroup is told through the stand-in /proc
const sessions = { godfather: `${UM}/app.slice/tmux-spawn-1.scope`, notes: `${UM}/app.slice/tmux-spawn-2.scope`,
  'q61-report-pdfs': `${UM}/varys.slice/varys-queue.slice/vyq-q61-report-pdfs.scope`,
  'p64-export-quiz': `${UM}/varys.slice/varys-queue.slice/vyq-p64-export-quiz.scope` };
for (const name of Object.keys(sessions)) execFileSync('tmux', ['new-session', '-d', '-s', name, 'sleep 600']);
for (const [name, path] of Object.entries(sessions)) {
  const pid = execFileSync('tmux', ['display-message', '-p', '-t', `=${name}:`, '#{pane_pid}'], { encoding: 'utf8' }).trim();
  mkdirSync(join(PROC, pid), { recursive: true });
  writeFileSync(join(PROC, pid, 'cgroup'), `0::${path}\n`);
}
// #73: the P0 worker weighs 400 for the CPU, the P2 planner the usual 100
cgroup(sessions['q61-report-pdfs'], { ...capped(2.95, 'low 0\nhigh 40\nmax 0\noom 0\noom_kill 0'), 'cpu.weight': '400', 'cpu.max': 'max 100000',
  'memory.pressure': 'some avg10=55.00 avg60=40.00 avg300=20.00 total=1\nfull avg10=41.00 avg60=30.00 avg300=10.00 total=1' });
cgroup(sessions['p64-export-quiz'], { ...capped(0.38, 'low 0\nhigh 0\nmax 2\noom 1\noom_kill 1'), 'cpu.weight': '100' });
cgroup(sessions.godfather, { 'memory.current': '1000', 'memory.high': 'max', 'memory.max': 'max' });
cgroup(sessions.notes, { 'memory.current': '1000', 'memory.high': 'max', 'memory.max': 'max' });

// #70: their tasks, for the pause order: #61 P0 (a worker), #64 P2 (a planner)
execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq, time
con = opq.db(); t = time.time()
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, prio, session, session_account, started_at, run_started_at, created_at, updated_at) VALUES (61, 'report pdfs', 'running', 'fire', 'solo', 'M', 0, 'q61-report-pdfs', 'main', %f, %f, %f, %f)" % (t - 4000, t - 4000, t - 9000, t))
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, prio, session, session_account, started_at, run_started_at, created_at, updated_at) VALUES (64, 'export quiz', 'planning', 'build', 'solo', 'S', 2, 'p64-export-quiz', 'main', %f, %f, %f, %f)" % (t - 600, t - 600, t - 9000, t))`],
  { env, stdio: 'inherit' });

const start = (extra = {}) => spawn('python3', [join(S, 'godfather-ui')], { env: { ...env, ...extra }, stdio: 'ignore' });
const up = () => until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
let srv = start(), browser;
try {
  await up();
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await until(async () => (await p.$('#machine .machline')) !== null, 10000);

  // ── the Machine panel ──
  const mach = await p.$eval('#machine', e => e.innerText);
  check('the machine line', /memory: 11\.2 of 31 GB free \(36%\)/.test(mach), mach);
  check('the lines, raised: swap is full', /new work held under 27% free · paused under 18%/.test(mach) && /Swap is full, so the lines are raised by half \(usually 18% and 12%\)/.test(mach), mach);
  const ticks = await p.$$eval('#machine .meter[data-k="mem"] .tick', t => t.map(x => x.style.left));
  check('two ticks on the memory bar, at 73% and 82% used', JSON.stringify(ticks) === JSON.stringify(['calc(73% - 1px)', 'calc(82% - 1px)']), ticks);
  check('swap says it is zram, in RAM, and full', /Swap · zram, in RAM/.test(mach) && /full · 7\.9 of 8 GB/.test(mach), mach);
  check('the queue sessions together, against their shared line', /Queue sessions together/.test(mach) && /6\.2 of 18\.6 GB \(60% of RAM\)/.test(mach)
    && /slowed at 18\.6 GB · biggest process stopped at 21\.7 GB/.test(mach), mach);
  const badge = await p.$eval('#machine .badge[data-k="caps"]', b => ({ t: b.textContent, title: b.title, cls: b.className }));
  check('the Session caps badge (#70: 16% and 24% by default)', /Session caps/.test(badge.t) && /on/.test(badge.cls) && /slows at 16% of RAM .* stopped at 24%/.test(badge.title), badge);

  // ── #70: the guard's rules, each with where it stands; the one that fired; the queue's own stalls left out ──
  const rules = await p.$$eval('#machine .rules .rule', rs => rs.map(r => ({ k: r.dataset.k, t: r.querySelector('.rt').innerText, now: r.querySelector('.now').innerText,
    st: r.querySelector('.st').textContent, fired: r.classList.contains('fired') })));
  const R = Object.fromEntries(rules.map(x => [x.k, x]));
  check('the rules, in two groups', /Pause a session when/i.test(mach) && /Hold new sessions when/i.test(mach), mach);
  check('seven rules here (the slice too: sessions are capped)', JSON.stringify(rules.map(x => x.k)) === JSON.stringify(['free_pause', 'stall_pause', 'free_hold', 'stall_hold', 'cpu', 'disk', 'pool']), rules);
  check('the pause line, raised, and where memory stands', R.free_pause && R.free_pause.t === 'Free memory is under 18%' && R.free_pause.now === '36% free' && R.free_pause.st === 'no', R.free_pause);
  check("the stall rule leaves the queue's own out", R.stall_pause && R.stall_pause.t === 'The machine stalls 25%+ and free memory is under 27%'
    && R.stall_pause.now === "stalls 1% (the queue's own 29% left out) · 36% free" && !R.stall_pause.fired, R.stall_pause);
  check('CPU load fired: holding, bold, and who goes past it', R.cpu && R.cpu.fired && R.cpu.st === 'holding' && /P0 and "now" still start/.test(R.cpu.now), R.cpu);
  check('the rest did not fire', rules.filter(x => x.fired).length === 1, rules);
  check('the slice rule: one more session against its line', R.pool && R.pool.t === "One more session would pass the queue's 18.6 GB" && R.pool.now === '6.2 + 5.0 GB = 11.2 GB', R.pool);
  check('the level: tight, not critical', /tight/.test(await p.textContent('#mach-level')));
  check("today's pressure row and grey line are gone", !/Memory pressure/.test(mach) && !/new sessions wait; at/.test(mach), mach);
  const own = await p.$eval('#machine .own', e => e.innerText).catch(() => '');
  check('the sessions their own cap slows, and why it is no emergency', /Slowed by their own caps/.test(own) && /q61-report-pdfs \(#61 P0\) at 3\.2 GB/.test(own)
    && /not a machine emergency/.test(own), own);
  const order = await p.$eval('#machine .order', e => e.innerText.replace(/\s+/g, ' ')).catch(() => '');
  check('the pause order: lower work first, P0 only then', /If memory runs short, paused first/.test(order) && /#64 P2 → only then #61 P0/.test(order), order);
  if (SHOTS) await (await p.$('#machine')).screenshot({ path: join(SHOTS, 'memory-desk-rules.png') });
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'memory-desk.png') });

  // ── the Sessions table: each session against its cap; the pool in the footer ──
  const rows = await p.$$eval('#sessions tbody tr', rs => Object.fromEntries(rs.map(r => [r.cells[0].firstChild.textContent, r.cells[r.cells.length - 1].innerText.replace(/\s+/g, ' ')])));
  check('the column says cap (#73: and CPU)', /Memory · CPU · cap/.test(await p.$eval('#sessions thead', e => e.innerText)));
  check('a worker its cap holds back: "slowed by its cap", with its stalls', /of 3\.2 GB/.test(rows['q61-report-pdfs'] || '') && /slowed by its cap · stalled 41%/.test(rows['q61-report-pdfs'] || ''), rows);
  check('a planner whose process was stopped', /0\.38 of 3\.2 GB/.test(rows['p64-export-quiz'] || '') && /1 process stopped/.test(rows['p64-export-quiz'] || ''), rows);
  check('Varys: no cap', /no cap \(Varys\)/.test(rows.godfather || ''), rows);
  check('yours: no cap', /no cap \(yours\)/.test(rows.notes || ''), rows);
  check('a bar for a capped session', (await p.$$('#sessions tbody .mini')).length === 2);
  const foot = await p.$eval('#sessions tfoot', e => e.innerText.replace(/\s+/g, ' ')).catch(() => '');
  check('the pool footer', /Queue sessions together/.test(foot) && /6\.19 of 18\.6 GB/.test(foot), foot);
  // #73, option A: each queue session's limits in its memory cell: its priority, and what it gets over the usual
  const lim = await p.$$eval('#sessions tbody tr', rs => Object.fromEntries(rs.map(r => [r.cells[0].firstChild.textContent,
    (r.querySelector('.memcell .lim') || {}).innerText || null])));
  check('a P0 worker: "P0 memory ×1.5 · CPU first"', (lim['q61-report-pdfs'] || '').replace(/\s+/g, ' ') === 'P0 memory ×1.5 · CPU first', lim);
  check('a P2 planner: "P2 usual"', (lim['p64-export-quiz'] || '').replace(/\s+/g, ' ') === 'P2 usual', lim);
  check('Varys and yours: no chip', lim.godfather === null && lim.notes === null, lim);
  check('… the badge is the priority badge', await p.$eval('#sessions tr .memcell .lim .pb.p0', e => e.textContent === 'P0').catch(() => false));
  const tip = await p.$eval('#sessions tbody tr .memcell .lim.first', e => e.closest('.memcell').title).catch(() => '');
  check('the hover: the exact lines and the live CPU share', /^P0 work: slowed at 7\.4 GB \(24% of RAM, 1\.5× the usual 16%\), its biggest process stopped at 11\.2 GB/.test(tip)
    && /CPU weight 400 \(usual 100\): when the CPU is busy it gets 80% of what the queue gets/.test(tip) && /All queue sessions together still stop at 21\.7 GB/.test(tip), tip);
  const cb = await p.$eval('#machine .badge[data-k="caps"]', b => b.title);
  check('the Machine panel\'s caps badge: P0 too, and the CPU', /P0 and "now": ×1\.5/.test(cb) && /CPU by priority: P0 and "now" 400 · P1 200 · P2 100 · P3 50 · P4 25/.test(cb), cb);
  if (SHOTS) await (await p.$('#sessions')).screenshot({ path: join(SHOTS, 'memory-desk-sessions.png') });

  // ── Edit memory ──
  await p.click('#mach-edit');
  const ed = '#machine .mem-ed';
  const val = async (f) => p.$eval(`${ed} input[data-f="${f}"]`, x => x.value);
  check('the editor shows the six settings', JSON.stringify(await Promise.all(['hold', 'pause', 'session_high', 'session_max', 'pool_high', 'pool_max'].map(val))) === JSON.stringify(['18', '12', '16', '24', '60', '70']));
  const gbs = await p.$$eval(`${ed} .gb`, g => g.map(x => x.textContent));
  check('… each with what it is here', JSON.stringify(gbs) === JSON.stringify(['5.6 GB', '3.7 GB', '5 GB', '7.4 GB', '18.6 GB', '21.7 GB']), gbs);
  await p.fill(`${ed} input[data-f="pause"]`, '20');
  const e1 = await p.$eval(ed, e => ({ msg: e.querySelector('.mem-err').textContent, save: e.querySelector('button.primary').disabled, bad: [...e.querySelectorAll('input.err')].map(x => x.dataset.f) }));
  check('pause over hold is refused, with the reason', /"Pause a session" has to be under "hold new sessions" \(18%\)/.test(e1.msg) && e1.save && e1.bad.includes('pause'), e1);
  check('… and its GB follows as you type', (await p.$$eval(`${ed} .gb`, g => g[1].textContent)) === '6.2 GB');
  await p.fill(`${ed} input[data-f="pause"]`, '12');
  await p.fill(`${ed} input[data-f="session_max"]`, '8');
  check('a session stop line under its slow line is refused', /has to be above "slow it down" \(16%\)/.test(await p.$eval(`${ed} .mem-err`, e => e.textContent)));
  await p.fill(`${ed} input[data-f="session_max"]`, '24');
  await p.fill(`${ed} input[data-f="hold"]`, '20');
  check('a good edit can be saved', !(await p.$eval(`${ed} button.primary`, b => b.disabled)));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'memory-desk-editing.png') });
  await p.click(`${ed} button.primary`);
  check('Save writes the settings file', await until(() => /\nMEM_LAUNCH_PCT=20\n/.test(readFileSync(CFG, 'utf8'))), readFileSync(CFG, 'utf8'));
  check('… keeping its own lines', readFileSync(CFG, 'utf8').startsWith('# mine\n'));
  check('the editor closes', await until(async () => !(await p.$(ed))));
  check('the Limits panel lists the change', await until(async () => /you: memory · hold new sessions under 18% → 20%/.test(await p.$eval('#limits .lim-audit', e => e.innerText))));
  check('the machine panel follows (raised: 30%)', await until(async () => /new work held under 30% free/.test(await p.$eval('#machine', e => e.innerText))));

  // ── at phone width ──
  await p.setViewportSize({ width: 390, height: 844 });
  await p.waitForTimeout(400);
  const sw = await p.evaluate(() => document.scrollingElement.scrollWidth);
  check('no sideways scroll at 390 px', sw <= 390, sw);
  const capCol = await p.$eval('#sessions tbody tr td.r', e => { const r = e.getBoundingClientRect(); return { r: r.right, vis: getComputedStyle(e).display }; });
  check('the cap column shows whole at 390 px', capCol.r <= 390 && capCol.vis !== 'none', capCol);
  const chip = await p.$eval('#sessions tbody tr .memcell .lim.first', e => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, t: e.innerText.replace(/\s+/g, ' ') }; }).catch(() => null);
  check('#73 phone: the P0 chip shows whole in the cell', chip && chip.r <= 390 && chip.l >= 0 && chip.t === 'P0 memory ×1.5 · CPU first', chip);
  check('… beside the session, the other columns folded away', (await p.$$eval('#sessions tbody tr:first-child td', ts => ts.filter(t => getComputedStyle(t).display !== 'none').length)) === 2);
  // #70 on the phone: the rules in short words, the chips beside them, the swap bar moved into Edit memory
  const ph = await p.$eval('#machine', e => e.innerText);
  check('phone: the rules in their short words', /Stalls 25%\+ and free under 30%/.test(ph) && /CPU load over 1\.5 a core/.test(ph) && !/The machine stalls 25%\+ and free memory/.test(ph), ph);
  const fit = await p.$$eval('#machine .rule', rs => rs.map(r => { const b = r.getBoundingClientRect(), c = r.querySelector('.st').getBoundingClientRect(); return b.right <= 390 && c.right <= 390 && c.left >= 0; }));
  check('phone: every rule and its chip fit', fit.length === 7 && fit.every(Boolean), fit);
  check('phone: the pause order fits', await p.$eval('#machine .order', e => e.getBoundingClientRect().right <= 390).catch(() => false));
  check('phone: the swap bar is not on the panel', await p.$eval('#machine .meter[data-k="swap"]', e => getComputedStyle(e).display === 'none').catch(() => true));
  if (SHOTS) { await p.$eval('#machine', e => e.scrollIntoView()); await p.screenshot({ path: join(SHOTS, 'memory-phone-rules.png') }); }
  await p.click('#mach-edit');
  check('phone: … it is in Edit memory', await p.$eval('#machine .meter[data-k="swap"]', e => getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().right <= 390).catch(() => false));
  const box = await p.$eval('#machine .mem-ed', e => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right }; });
  check('the editor fits a phone', box.l >= 0 && box.r <= 390, box);
  if (SHOTS) { await p.$eval('#machine', e => e.scrollIntoView()); await p.screenshot({ path: join(SHOTS, 'memory-phone-editing.png') }); }
  await p.click('#machine .mem-ed button.cancel');
  if (SHOTS) { await p.$eval('#sessions', e => e.scrollIntoView()); await p.screenshot({ path: join(SHOTS, 'memory-phone-sessions.png') }); }
  check('no page errors', !errors.length, errors);

  // ── a computer that can't cap sessions (macOS, or no systemd user manager) ──
  srv.kill();
  await new Promise(r => setTimeout(r, 500));
  srv = start({ OPQ_CAPS: 'off' });
  await up();
  await p.setViewportSize({ width: 1280, height: 1000 });
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await until(async () => (await p.$('#machine .machline')) !== null, 10000);
  const nocap = await p.$eval('#machine', e => e.innerText);
  check('no caps here: the badge says so', /No session caps here/.test(nocap), nocap);
  check('… and the lines are its only protection', /can't cap each session's memory\. The two memory lines above are its only protection/.test(nocap), nocap);
  check('… no pool bar', !/Queue sessions together/.test(nocap), nocap);
  const rows2 = await p.$$eval('#sessions tbody tr', rs => Object.fromEntries(rs.map(r => [r.cells[0].firstChild.textContent, r.cells[r.cells.length - 1].innerText.replace(/\s+/g, ' ')])));
  check('… sessions say no cap', /no cap/.test(rows2['q61-report-pdfs'] || ''), rows2);
  check('… no limits chip, and the column says cap', !(await p.$('#sessions .memcell .lim')) && /Memory · cap/.test(await p.$eval('#sessions thead', e => e.innerText)));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'memory-desk-nocaps.png') });
} finally {
  if (browser) await browser.close();
  srv.kill();
  try { execFileSync('tmux', ['kill-server']); } catch (e) { /* none */ }
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('memory ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('memory ui ok (the machine line, the lines as ticks, zram, the pool, Session caps; Edit memory checked and saved with an audit line; caps per session; phone width; a computer without caps)');
