import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// schedule_ui.mjs — the Schedule (#137), end to end. Starts a throwaway dashboard on its own port with a temporary
// queue and config (OPQ_NO_KICK: nothing is ever launched), then in both views: the Schedule opens from the tool bar
// (and /#schedule); its top shows the rules in force (when, each account's 5 h and week with free slots, the machine's
// lines, the order rule); then the line, row for row what `q-dispatch --explain --json` says, the green rows exactly
// the ones it starts, chips for why and what holds each, a follower under its task; ↑ ↓, drag and the arrow keys move a
// task at once and persist (q order); Undo and Clear; × out of your order; Running and Not in line below, Release;
// the task window's After field (q after). The Up next lanes stand in the server's order (no byPick). Off-hours are
// still set in Settings › Schedule only, reached by "Change the rules in Settings". Desk only (the operator, 14 Nov).
// SHOTS=<folder> also saves screenshots.
//
//   node tests/schedule_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'sched-ui-'));
const PORT = 8797;
// on all the time (no weekday window), so approved work's turn is now and the green rows depend on slots only
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nOFF_HOURS=00:00-00:00\nOFF_DAYS=Sat,Sun\nOFF_DATES=2030-03-10..2030-03-12\n`
  + `ACCOUNTS=main=${T}/acct-main,second=${T}/acct-second\nTARGET_PRESENT=main=2,second=1\nTARGET_AWAY=main=2,second=1\nMAX_LAUNCH_PER_TICK=2\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const sql = (expr) => execFileSync('python3', ['-c', `import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); print(${expr})`], { encoding: 'utf8' }).trim();
const task = (id, col) => sql(`c.execute('select ${col} from tasks where id=${id}').fetchone()[0]`);
const yours = () => sql(`' '.join(str(r[0]) for r in c.execute('select id from tasks where sched_order is not null order by sched_order'))`);
const links = (id) => sql(`' '.join(str(r[0]) for r in c.execute('select on_id from task_deps where task_id=${id} and met_at is null order by on_id'))`);
const explain = () => JSON.parse(execFileSync('python3', [join(S, 'q-dispatch'), '--explain', '--json'], { env, encoding: 'utf8' }));
const offHours = () => (readFileSync(env.OPQ_CONFIG, 'utf8').match(/^OFF_HOURS=(.*)$/m) || [])[1];
const offDays = () => (readFileSync(env.OPQ_CONFIG, 'utf8').match(/^OFF_DAYS=(.*)$/m) || [])[1];
const pressed = (p, sel) => p.$$eval(`${sel} .oh-days button[aria-pressed="true"]`, els => els.map(e => e.textContent));
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const OH = '#settings-page [data-row="offhours"]';
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const SC = '#gf-schedule';

q('add', 'Export the weekly report as PDF', '--priority', 'P1');               // #1 a plan to write
q('add', 'Retry failed uploads', '--go', '--priority', 'P2');                  // #2
q('add', 'Fix the nightly sync', '--go', '--priority', 'P1');                  // #3
q('add', 'Search on the archive page', '--go', '--priority', 'P1');            // #4
q('add', 'Follow-up: filters for search', '--go', '--priority', 'P0', '--after', '4');  // #5 under #4, though P0
q('add', 'Release notes for the login fix', '--go', '--priority', 'P2');       // #6 after #8 (running), keeps its place
q('add', 'Clean old log files', '--go', '--priority', 'P3');                   // #7
q('add', 'Fix the login timeout', '--go', '--priority', 'P2');                 // #8 running
q('add', 'Move images to new storage', '--go', '--priority', 'P1');            // #9 parked on a step
q('add', 'Offline mode', '--go', '--priority', 'P3');                          // #10 on hold
q('add', 'Billing export', '--priority', 'P2');                                // #11 a plan to approve
q('after', '6', '8');
q('order', '2', '3');
q('hold', '10', 'maybe later');
execFileSync('python3', ['-c', `import sqlite3, time, json, os
c = sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); now = time.time()
c.execute("update tasks set status='running', session='q8-fix', session_account='main', started_at=?, run_started_at=? where id=8", (now - 4320, now - 4320))
c.execute("update tasks set status='parked', park_reason='a step' where id=9")
c.execute("insert into needs(task_id, category, action, status, created_at) values (9, 'production', 'move it', 'open', ?)", (now,))
c.execute("update tasks set status='plan_ready', plan_summary='Export billing as CSV' where id=11")
c.commit()
os.makedirs(${JSON.stringify(join(T, 'state'))}, exist_ok=True)
iso = lambda t: time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(t))
for n, f, w in (('main', 41, 70), ('second', 17, 86)):  # the accounts' usage, fresh for a day: no network
    json.dump({'ok': True, 'at': now + 86400, 'five_hour': f, 'seven_day': w, 'five_hour_resets': iso(now + 7200), 'seven_day_resets': iso(now + 3 * 86400)},
              open(${JSON.stringify(join(T, 'state'))} + f'/usage-acct-{n}.json', 'w'))`]);

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const rowIds = (p, sel = `${SC} .sc-r`) => p.$$eval(sel, els => els.map(e => Number(e.dataset.id)));
const workIds = (p) => rowIds(p, `${SC} .sc-ol[data-block="work"] .sc-r`);
const lineOf = (j) => j.line.map(r => r.id);
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const errors = [];

  // ── classic ──
  let p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  p.on('pageerror', e => errors.push('classic: ' + e));
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(2000);
  check('classic: no Tonight anywhere', !(await p.evaluate(() => document.body.innerText.includes('Tonight'))));
  check('classic: the panel is Schedule', /^Schedule\b/.test(await p.textContent('#sched-h')), await p.textContent('#sched-h'));
  let j = explain();
  const first = j.line[0];
  const nx = (await p.textContent('#sched .nx')).trim();
  check('classic: the panel is one line, the next task and the way in', nx.startsWith(`Next: #${first.id} ${first.title}`) && /Open schedule$/.test((await p.textContent('#sched')).trim()), nx);
  const upNext = await p.evaluate(() => { const lane = [...document.querySelectorAll('.lane')].find(l => /Up next/.test(l.querySelector('h3').textContent));
    return lane ? [...lane.querySelectorAll('.card .id')].map(x => Number(x.textContent.slice(1))) : null; });
  const inLine = new Set(lineOf(j));  // (a held card stays in the lane, after the ones in line)
  check('classic: Up next stands in the server\'s order', JSON.stringify(upNext.filter(i => inLine.has(i))) === JSON.stringify(j.line.filter(r => r.status === 'ready').map(r => r.id))
    && upNext.indexOf(10) === upNext.length - 1, [upNext, lineOf(j)]);
  await p.click('#sched-open');
  await p.waitForSelector(`${SC}[open] .sc-r`);
  check('classic: Open schedule opens it, at /#schedule', await p.evaluate(() => location.hash) === '#schedule');
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'schedule-classic-desk.png') });

  // the rules
  const rules = await p.evaluate(() => {
    const t = (s) => (document.querySelector(s) || {}).innerText || '';
    return { when: t('#sc-when'), accts: [...document.querySelectorAll('#sc-accounts .sc-acct')].map(a => a.innerText.replace(/\s+/g, ' ')),
      machine: t('#sc-machine'), order: [...document.querySelectorAll('#sc-order .st')].map(x => x.textContent), dots: document.querySelectorAll('.sc-card h3 .sc-dot').length,
      cards: [...document.querySelectorAll('.sc-rules > .sc-card')].map(c => c.id) };
  });
  check('rules: four cards, rules first', JSON.stringify(rules.cards) === '["sc-when","sc-accounts","sc-machine","sc-order"]', rules.cards);
  check('rules: three of them with a status dot', rules.dots === 3, rules.dots);
  check('rules: when work may start', /Off-hours/.test(rules.when) && /Plans: any time/.test(rules.when), rules.when);
  check('rules: each account, its 5 h and week, its room', rules.accts.length === 2 && /main.*41%.*70%.*1 free of 2/.test(rules.accts[0]) && /second.*86%.*No new work.*week over 85%/.test(rules.accts[1]), rules.accts);
  check('rules: the machine\'s lines', /Memory/.test(rules.machine) && /Disk/.test(rules.machine) && /P0 and Now go past/.test(rules.machine), rules.machine);
  check('rules: the order rule', ['Now', 'Plans', 'Paused work', 'Your order', 'P0 → P4'].every((s, i) => rules.order[i].endsWith(s)), rules.order);

  // the line: the dispatcher's, row for row
  j = explain();
  check('line: row for row what q-dispatch --explain --json says', JSON.stringify(await rowIds(p)) === JSON.stringify(lineOf(j)), [await rowIds(p), lineOf(j)]);
  check('line: places 1…n', JSON.stringify(await p.$$eval(`${SC} .sc-r .ps`, els => els.map(e => Number(e.textContent)))) === JSON.stringify(j.line.map(r => r.place)));
  const green = await rowIds(p, `${SC} .sc-r.next`);
  check('line: the green rows are exactly the ones it starts', JSON.stringify(green) === JSON.stringify(j.line.filter(r => r.next).map(r => r.id)) && green.length > 0, [green, j.line.filter(r => r.next).map(r => r.id)]);
  check('line: plans first, then work', JSON.stringify(await rowIds(p, `${SC} .sc-ol[data-block="plan"] .sc-r`)) === '[1]', await rowIds(p, `${SC} .sc-ol[data-block="plan"] .sc-r`));
  const chips = await p.evaluate(() => Object.fromEntries([...document.querySelectorAll('#gf-schedule .sc-r')].map(r => [r.dataset.id, [...r.querySelectorAll('.sc-c')].map(c => c.textContent)])));
  check('line: yours 1 and 2', chips[2].includes('yours 1') && chips[3].includes('yours 2'), [chips[2], chips[3]]);
  check('line: a follower sits under its task and says so', (await workIds(p)).indexOf(5) === (await workIds(p)).indexOf(4) + 1 && chips[5].includes('after #4'), [await workIds(p), chips[5]]);
  check('line: a follower whose task is running keeps its place and says ▶', chips[6].includes('after #8 ▶'), chips[6]);
  check('line: a plan waiting for your OK', chips[11].includes('your OK on the plan'), chips[11]);
  check('line: the green ones say where they start', green.every(id => chips[id].some(c => /^▶ next look · (main|second)$/.test(c))), green.map(id => chips[id]));
  check('line: a waiting one says what holds it', Object.entries(chips).some(([id, c]) => !green.includes(Number(id)) && c.some(x => /no free slot|starts a look|second: /.test(x))), chips);
  check('line: a follower has no handle and no ↑ ↓', await p.$eval(`${SC} .sc-r[data-id="5"]`, r => r.querySelector('.sc-hdl.off') && !r.querySelector('.mv button')));

  // Running and Not in line, below the order
  const folds = await p.evaluate(() => ({ run: [...document.querySelectorAll('#sc-running .sc-fr')].map(r => Number(r.dataset.id)),
    out: [...document.querySelectorAll('#sc-out .sc-fr')].map(r => [Number(r.dataset.id), r.innerText.replace(/\s+/g, ' ')]),
    below: document.querySelector('#sc-running').getBoundingClientRect().top > document.querySelector('#sc-line').getBoundingClientRect().bottom - 2 }));
  check('folds: running', JSON.stringify(folds.run) === '[8]', folds.run);
  check('folds: not in line, you first, then on hold', JSON.stringify(folds.out.map(x => x[0])) === '[9,10]' && /your OK on a step/.test(folds.out[0][1]) && /held: maybe later/.test(folds.out[1][1]), folds.out);
  check('folds: below the order', folds.below);

  // moving: ↑ at once and persisted; Undo
  const before = await workIds(p);
  await p.click(`${SC} .sc-r[data-id="4"] .mv .up`);
  const quick = await workIds(p);  // drawn at once, before the server's answer
  const want4 = before.slice(); want4.splice(want4.indexOf(4), 1); want4.splice(want4.indexOf(3), 0, 4);  // above #3; its follower with it
  want4.splice(want4.indexOf(5), 1); want4.splice(want4.indexOf(4) + 1, 0, 5);
  check('↑: the row moves at once, its follower with it', JSON.stringify(quick) === JSON.stringify(want4), [before, quick, want4]);
  check('↑: persisted as your order (the task and every task above it; pins below stay)', await until(() => yours() === '2 4 3'), yours());
  await until(async () => JSON.stringify(await rowIds(p)) === JSON.stringify(lineOf(explain())));
  check('↑: the server\'s redraw agrees with --explain', JSON.stringify(await rowIds(p)) === JSON.stringify(lineOf(explain())), [await rowIds(p), lineOf(explain())]);
  check('↑: a toast with Undo', await until(() => p.isVisible(`${SC} .sc-toast button`), 3000),
    await p.evaluate(() => { const t = document.querySelector('#gf-schedule .sc-toast'); return t ? [t.outerHTML, getComputedStyle(t).display, t.getBoundingClientRect().toJSON()] : 'none'; }));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'schedule-moved-classic-desk.png') });
  await p.click(`${SC} .sc-toast button`);
  check('Undo puts your order back', await until(() => yours() === '2 3'), yours());
  await p.waitForTimeout(600);

  // ↓
  await p.click(`${SC} .sc-r[data-id="2"] .mv .down`);
  check('↓: #2 below #3', await until(() => yours() === '3 2'), yours());
  await p.waitForTimeout(600);
  // the arrow keys on a row's handle
  await p.focus(`${SC} .sc-r[data-id="7"] .sc-hdl`);
  await p.keyboard.press('ArrowUp');
  check('arrow up on the handle: #7 pinned one place higher', await until(() => yours().endsWith('7') && yours().split(' ').length >= 3), yours());
  await p.waitForTimeout(800);
  const focused = await p.evaluate(() => document.activeElement && document.activeElement.closest('.sc-r') && document.activeElement.closest('.sc-r').dataset.id);
  check('arrow keys: the moved row keeps the focus', focused === '7', focused);
  // drag: #6 onto #3's row
  await p.dragAndDrop(`${SC} .sc-r[data-id="6"] .sc-hdl`, `${SC} .sc-r[data-id="3"]`);
  check('drag: #6 takes #3\'s place', await until(() => yours().split(' ')[0] === '6'), yours());
  await p.waitForTimeout(600);
  // × and Clear, with Undo
  await p.click(`${SC} .sc-r[data-id="6"] .mv .xx`);
  check('×: #6 out of your order', await until(() => !yours().split(' ').includes('6')), yours());
  await p.waitForTimeout(600);
  const kept = yours();
  await p.click(`${SC} .sc-clear`);
  check('Clear ends your order', await until(() => yours() === ''), yours());
  await p.waitForTimeout(400);
  await p.click(`${SC} .sc-toast button`);
  check('…and Undo brings it back', await until(() => yours() === kept), [yours(), kept]);
  await p.waitForTimeout(600);
  // plans move too (#137: run_key honours your order for plans)
  q('add', 'Tidy the settings page', '--priority', 'P0');                       // #12: a P0 plan goes first among plans
  await until(async () => (await rowIds(p, `${SC} .sc-ol[data-block="plan"] .sc-r`)).length === 2, 15000);
  check('plans: by priority first', JSON.stringify(await rowIds(p, `${SC} .sc-ol[data-block="plan"] .sc-r`)) === '[12,1]', await rowIds(p, `${SC} .sc-ol[data-block="plan"] .sc-r`));
  await p.click(`${SC} .sc-r[data-id="1"] .mv .up`);
  check('plans: ↑ puts #1 first, keeping the work order', await until(() => yours() === `1 ${kept}`), [yours(), kept]);
  await until(async () => JSON.stringify(await rowIds(p, `${SC} .sc-ol[data-block="plan"] .sc-r`)) === '[1,12]');
  check('plans: drawn in the new order', JSON.stringify(await rowIds(p, `${SC} .sc-ol[data-block="plan"] .sc-r`)) === '[1,12]', await rowIds(p, `${SC} .sc-ol[data-block="plan"] .sc-r`));
  // Release from Not in line
  await p.click(`${SC} #sc-out .sc-fr[data-id="10"] .sc-release`);
  check('Release: #10 off hold, into the line', await until(() => task(10, 'held') === '0'), task(10, 'held'));
  check('…and the sheet shows it in line', await until(async () => (await rowIds(p)).includes(10)), await rowIds(p));
  // the rules' link opens Settings › Schedule, the one place off-hours are set
  await p.click(`${SC} .sc-hd .sc-link`);
  await p.waitForSelector(`${OH} .oh`);
  check('Change the rules in Settings: Settings › Schedule', await until(() => p.$eval('#settings-page .set-nav button[data-g="schedule"]', b => b.getAttribute('aria-current') === 'true')));
  check('settings: the chips show the saved days off', JSON.stringify(await pressed(p, OH)) === '["Sat","Sun"]', await pressed(p, OH));
  await p.fill(`${OH} .oh-start`, '20:00'); await p.fill(`${OH} .oh-end`, '07:00');
  await p.click(`${OH} .oh-save`);
  check('settings: the window is saved to the config', await until(() => offHours() === '20:00-07:00' && offDays() === 'Sat,Sun'), [offHours(), offDays()]);
  await p.waitForTimeout(800);
  await p.click('#settings-page .set-close');
  check('back in the Schedule, the When card shows what Settings saved', await until(async () => /20:00/.test(await p.textContent('#sc-when'))), await p.textContent('#sc-when').catch(() => ''));
  await p.click(`${SC} .sc-close`);
  check('Close: the sheet closes, the address forgets #schedule', await until(async () => !(await p.$(`${SC}[open]`)) && (await p.evaluate(() => location.hash)) === ''));

  // the task window's After field
  await p.evaluate(() => openTask(7)); await p.waitForTimeout(700);
  await p.click('.task-pane .tp-sidetabs [data-side="details"]');
  await p.fill('.task-pane .af input', '3');
  await p.click('.task-pane .af > button');
  check('After: #7 now waits for #3', await until(() => links(7) === '3'), links(7));
  check('After: the field shows it', await until(async () => /after #3/.test(await p.textContent('.task-pane .af'))), await p.textContent('.task-pane .af').catch(() => ''));
  await p.click('.task-pane .af .af-chip button');
  check('After: × drops it', await until(() => links(7) === ''), links(7));
  await p.keyboard.press('Escape'); await p.waitForTimeout(300);
  await p.close();

  // ── 3d ──
  p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  p.setDefaultTimeout(8000);
  p.on('pageerror', e => errors.push('3d: ' + e));
  await p.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(2500);
  check('3d: no Tonight anywhere', !(await p.evaluate(() => document.body.innerText.includes('Tonight'))));
  const tb = await p.evaluate(() => { const s = document.getElementById('schedule-btn'); return { text: s.textContent.trim(), label: s.getAttribute('aria-label'), n: (s.querySelector('.sb-n') || {}).textContent }; });
  j = explain();
  check('3d: the tool bar button is Schedule, with the line\'s count', /^Schedule/.test(tb.text) && tb.label === 'Schedule' && tb.n === String(j.line.length), [tb, j.line.length]);
  await p.click('#schedule-btn');
  await p.waitForSelector(`${SC}[open] .sc-r`);
  check('3d: the same sheet, row for row', JSON.stringify(await rowIds(p)) === JSON.stringify(lineOf(explain())), [await rowIds(p), lineOf(explain())]);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'schedule-3d-desk.png') });
  const y0 = yours();
  const w0 = await workIds(p);
  const mv = w0.find((id, i) => i > 0 && [2, 3, 4, 6, 7, 10].includes(id) && [2, 3, 4, 6, 7, 10].includes(w0[i - 1]));
  await p.click(`${SC} .sc-r[data-id="${mv}"] .mv .up`);
  check('3d: ↑ moves and persists', await until(() => yours() !== y0 && yours().split(' ').includes(String(mv))), [y0, yours(), mv]);
  await p.keyboard.press('Escape');
  check('3d: Esc closes it, and the address forgets #schedule', await until(async () => !(await p.$(`${SC}[open]`)) && (await p.evaluate(() => location.hash)) === ''));
  await p.goto(`http://localhost:${PORT}/3d#schedule`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  check('3d: /3d#schedule opens it', await until(async () => !!(await p.$(`${SC}[open] .sc-r`)), 10000),
    await p.evaluate(() => [location.href, !!document.querySelector('#gf-schedule[open]')]));
  await p.close();
  check('no page errors', errors.length === 0, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('schedule ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('schedule ui ok (classic + 3d: the Schedule opens from the tool bar and /#schedule; rules first; the line row for row as q-dispatch --explain --json, green = what starts; chips; a follower under its task; ↑ ↓, drag, arrow keys, Undo, ×, Clear; plans move too; Running and Not in line, Release; Settings › Schedule; the After field)');
