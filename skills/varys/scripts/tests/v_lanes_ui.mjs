import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_lanes_ui.mjs — task #22: the Docket as lanes (option C, chosen by the operator 22 Dec). Four lanes side by side on
// the desk: Needs you (the decision rows, each with its #id and the whole title, no "Done?" said twice), Running (the
// latest step), Up next (in the dispatcher's order; Move up puts a task first with q line) and Closed today. On the
// phone the lanes are tabs, one lane at a time, and a decision card swipes: right runs its main action, left its
// Send back.
// Task #35: the Docket is the only list of tasks. A tap anywhere on a card opens its task: beside the board at 1000 px
// and wider (Esc, Close or Back returns to the same place), a full page on a phone. The buttons, a swipe, a drag and
// selected text don't open it. The search box reaches open and closed tasks, Closed today ends with the older ones,
// a stuck card says why, and every open task is on the board. #/tasks lands here; #/task/<id> opens the full page.
//
//   node tests/v_lanes_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const SHOTS = process.env.SHOTS;
const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-lanes-ui-'));
const PORT = 8846;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };
const py = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq; con = opq.db()\n${code}`], { env, encoding: 'utf8' }).trim();
const status = (id) => py(`print(con.execute("SELECT status FROM tasks WHERE id=${id}").fetchone()[0])`);
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });

// one running task with a step, two waiting in line
for (const t of ['Fix the export button', 'Translate the help page', 'Tidy old branches']) q('add', t, '--go');
const idOf = (title) => Number(py(`print(con.execute("SELECT id FROM tasks WHERE title=?", (${JSON.stringify(title)},)).fetchone()[0])`));
const RUN = idOf('Fix the export button'), N1 = idOf('Translate the help page'), N2 = idOf('Tidy old branches');
py(`con.execute("UPDATE tasks SET status='running', progress='Wrote the failing test; fixing the handler next', started_at=strftime('%s','now')-600 WHERE id=${RUN}"); con.commit()`);

// #30: mixed times, so the server's order (priority first, oldest first) is not already newest first. Needs you sorts
// on the time on the card (a task's updated_at, a need's created_at), Running on started_at (a stuck task: when it
// stopped), Closed today on finished_at, the unseen and the seen ones together. Up next keeps the run line.
const FAIL = (q('add', 'Import the old visit sheets', '--go'), idOf('Import the old visit sheets'));
py(`import random
now = int(__import__('time').time()); rnd = random.Random(30)
con.execute("UPDATE tasks SET status='failed', park_reason='The sheet has no header row' WHERE id=${FAIL}")
ids = [r[0] for r in con.execute("SELECT id FROM tasks ORDER BY id")]
for i, t in zip(rnd.sample(range(1, len(ids) + 1), len(ids)), ids):
    con.execute("UPDATE tasks SET updated_at=?, started_at=CASE WHEN status IN ('running','planning') THEN ? ELSE started_at END WHERE id=?",
                (now - 3000 * i - 7, now - 2900 * i - 11, t))
nids = [r[0] for r in con.execute("SELECT id FROM needs ORDER BY id")]
for i, n in zip(rnd.sample(range(1, len(nids) + 1), len(nids)), nids):
    con.execute("UPDATE needs SET created_at=? WHERE id=?", (now - 2950 * i - 13, n))
# Closed today: #8 (unseen, the sample's) and four more, two seen, two not, finished minutes apart
for title, mins, seen in (('Unseen older', 9, 0), ('Seen middle', 6, 1), ('Unseen newer', 3, 0), ('Seen newest', 1, 1)):
    cur = con.execute("INSERT INTO tasks(title, status, created_at, finished_at, updated_at, seen_at) VALUES (?, 'done', ?, ?, ?, ?)",
                      (title, now - 900, now - 60 * mins, now - 60 * mins, now if seen else None))
con.execute("UPDATE tasks SET finished_at=?, updated_at=? WHERE id=8", (now - 60 * 7, now - 60 * 7))
con.commit()`);
// #35: older closed tasks (yesterday, this week, long ago; one dropped), one dropped today, one parked on someone else,
// one running on an account that is signed out, and enough in line that Up next is cut
py(`import json
now = int(__import__('time').time()); day = 86400
def add(title, status, fin=None, **kw):
    cur = con.execute("INSERT INTO tasks(title, status, created_at, updated_at, finished_at, seen_at) VALUES (?, ?, ?, ?, ?, ?)", (title, status, now - 40 * day if fin else now, fin or now, fin, (fin + 1) if fin else None))
    for k, v in kw.items(): con.execute(f"UPDATE tasks SET {k}=? WHERE id=?", (v, cur.lastrowid))
    return cur.lastrowid
midnight = int(__import__('time').mktime(__import__('time').localtime()[:3] + (0, 0, 0, 0, 0, -1)))
add('Closed yesterday', 'done', midnight - 3600, report='Yesterday outcome line')
add('Dropped last week', 'dropped', midnight - 4 * day)
for i in range(24): add(f'Archive filler {i}', 'done', midnight - (20 + i) * day)
TODAY_DROP = add('Dropped just now', 'ready')
con.execute("UPDATE tasks SET status='dropped', seen_at=? WHERE id=?", (now + 1, TODAY_DROP))  # as q drop does: no finished_at
add('Zebra crossing survey', 'done', midnight - 60 * day, report='The survey is filed')
add('Waits on a colleague', 'parked', None, park_reason='Waiting for the lead to reply', wake=json.dumps({"slack": {"from": "Sam", "about": "the sheet", "until": now + 3 * day}}))
add('Signed out worker', 'running', None, started_at=now - 90, session_account='second')
for i in range(9): add(f'Line filler {i}', 'ready', None)
con.commit()`);
// account second's sign-in ran out: its login file has no tokens left
mkdirSync(join(T, 'second'), { recursive: true });
writeFileSync(join(T, 'second', '.credentials.json'), JSON.stringify({ claudeAiOauth: { accessToken: '', refreshToken: '', refreshTokenExpiresAt: Date.now() - 86400000 } }));
const idAny = (title) => Number(py(`print(con.execute("SELECT id FROM tasks WHERE title=?", (${JSON.stringify(title)},)).fetchone()[0])`));
const expectNeeds = () => JSON.parse(py(`import json
rows = opq.needs_view(con)["rows"]
print(json.dumps({"server": [r["key"] for r in rows], "newest": [r["key"] for r in sorted(rows, key=lambda r: -(r["updated_at"] or 0))]}))`));
const expectRun = () => JSON.parse(py(`import json
ts = con.execute("SELECT id, status, started_at, updated_at FROM tasks WHERE status IN ('running','planning','failed','stuck','blocked')").fetchall()
key = lambda t: -((t["updated_at"] if t["status"] in ('failed','stuck','blocked') else t["started_at"] or t["updated_at"]) or 0)
print(json.dumps([t["id"] for t in sorted(ts, key=key)]))`));
const expectDone = () => JSON.parse(py(`import json, time
day0 = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
away = opq.away_view(con)["items"]; aw = {i["id"] for i in away}
seen = [dict(t) for t in con.execute("SELECT id, COALESCE(finished_at, updated_at) AS finished_at FROM tasks WHERE status IN ('done','dropped') AND COALESCE(finished_at, updated_at) >= ?", (day0,)) if t["id"] not in aw]
print(json.dumps([i["id"] for i in sorted(list(away) + seen, key=lambda i: -(i["finished_at"] or 0))]))`));

const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const shot = async (pg, name) => { if (SHOTS) await pg.screenshot({ path: join(SHOTS, name + '.png') }); };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/v`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`http://localhost:${PORT}/v`, { waitUntil: 'load' });
  await p.waitForSelector('.board .lane');

  // four lanes, side by side
  const lanes = await p.$$eval('.board .lane', ls => ls.map(l => ({ cls: l.className, h: l.querySelector('h2').textContent, box: l.getBoundingClientRect().toJSON() })));
  check('four lanes in order', JSON.stringify(lanes.map(l => l.h)) === JSON.stringify(['Needs you', 'Running', 'Up next', 'Closed today']), lanes.map(l => l.h));
  check('the lanes sit side by side', lanes.length === 4 && lanes.every((l, i) => i === 0 || (l.box.x > lanes[i - 1].box.x && Math.abs(l.box.y - lanes[0].box.y) < 2)), lanes.map(l => [l.box.x, l.box.y]));
  check('the board uses the width', lanes.length === 4 && lanes[3].box.x + lanes[3].box.width > 1100, lanes.map(l => l.box.x + l.box.width));

  // Needs you: every decision row, with its #id, the title whole, no "Done?" twice
  const rows = await p.$$eval('.row', rs => rs.map(r => ({ key: r.dataset.key, inNeeds: !!r.closest('.lane-needs'), title: r.querySelector('h3').textContent,
    id: (r.querySelector('.id') || {}).textContent || '', ws: getComputedStyle(r.querySelector('h3')).whiteSpace })));
  check('every decision is in the Needs you lane', rows.length >= 8 && rows.every(r => r.inNeeds), rows.map(r => r.key));
  check('the lane counts them', (await p.textContent('.lane-needs .lanehead .n')) === String(rows.length), await p.textContent('.lane-needs .lanehead .n'));
  check('no title says Done? again', rows.every(r => !/^Done\?/.test(r.title)), rows.map(r => r.title));
  check('a task row shows its #id', rows.filter(r => r.key.startsWith('t')).every(r => r.id === '#' + r.key.slice(1)), rows.map(r => [r.key, r.id]));
  check('titles wrap instead of cutting', rows.every(r => r.ws !== 'nowrap'), rows.map(r => r.ws));

  // #30: Needs you, Running and Closed today list the newest first; the server's own order is left for q needs
  const en = expectNeeds();
  const needKeys = await p.$$eval('.lane-needs .row', rs => rs.map(r => r.dataset.key));
  check('the fixture mixes the times (server order is not newest first)', JSON.stringify(en.server) !== JSON.stringify(en.newest), en);
  check('Needs you lists the newest first', JSON.stringify(needKeys) === JSON.stringify(en.newest), { got: needKeys, want: en.newest });
  const runIds = await p.$$eval('.lane-run .card', cs => cs.map(c => Number(c.dataset.id)));
  const er = expectRun();
  check('Running lists the newest first, a stuck one by when it stopped', JSON.stringify(runIds) === JSON.stringify(er), { got: runIds, want: er });
  check('the stuck card says its time', /^Failed · .*ago$/.test(await p.textContent(`.lane-run .card[data-id="${FAIL}"] .when`)), await p.textContent(`.lane-run .card[data-id="${FAIL}"] .when`));
  const doneIds = await p.$$eval('.lane-done .line .id', xs => xs.map(x => Number(x.textContent.slice(1))));
  const ed = expectDone();
  check('Closed today lists the newest first, unseen and seen together', JSON.stringify(doneIds) === JSON.stringify(ed), { got: doneIds, want: ed });
  check('Closed today still marks the unseen ones', (await p.$$eval('.lane-done .line', ls => ls.filter(l => l.querySelector('.mark.done')).length)) === 3);
  const lineIds = await p.$$eval('.lane-next .card', cs => cs.filter(c => c.querySelector('.place')).map(c => Number(c.dataset.id)));
  const places = await p.$$eval('.lane-next .card .place', xs => xs.map(x => x.textContent));
  const st = await p.evaluate(() => fetch('/api/state', { credentials: 'same-origin' }).then(r => r.json()));
  const NEXT = ['inbox', 'ready', 'queued', 'approved'], inNeeds = new Set(st.needs_view.rows.map(r => r.task));
  const ep = st.tasks.filter(t => NEXT.includes(t.status) && !inNeeds.has(t.id))
    .sort((a, b) => (!!a.held - !!b.held) || ((a.pick ?? 1e9) - (b.pick ?? 1e9)) || (a.id - b.id)).map(t => t.id).slice(0, 8);
  check('Up next keeps the run line (pick), not the time', lineIds.length > 1 && JSON.stringify(lineIds) === JSON.stringify(ep)
    && places.join() === lineIds.map((_, i) => i + 1).join(), { got: lineIds, want: ep, places });

  // Running: the latest step
  const run = await p.textContent('.lane-run');
  check('Running shows the running task and its step', run.includes(`#${RUN}`) && run.includes('Fix the export button') && run.includes('fixing the handler next'), run);

  // Up next: in the dispatcher's order; Move up puts the second first (q line)
  const nextIds = async () => p.$$eval('.lane-next .card', cs => cs.map(c => Number(c.dataset.id)));
  let nx = await nextIds();
  check('Up next lists the waiting tasks', nx.includes(N1) && nx.includes(N2), nx);
  const second = nx[1];
  await p.click(`.lane-next .card[data-id="${second}"] button:has-text("Move up")`);
  await until(async () => (await nextIds())[0] === second);
  nx = await nextIds();
  check('Move up puts it first', nx[0] === second, nx);
  check('q line set its place', py(`print(opq.priority_ranks(con).get(${second}))`) === '1', py(`print(opq.priority_ranks(con))`));

  // Run now: q now on that task
  const nf = (id) => py(`print(con.execute("SELECT COALESCE(now_flag,0) FROM tasks WHERE id=${id}").fetchone()[0])`);
  const other = nx.find(id => id !== second);
  await p.click(`.lane-next .card[data-id="${other}"] button:has-text("Run now")`);
  await until(async () => nf(other) === '1');
  check('Run now asks q to start it now', nf(other) === '1', nf(other));

  // Closed today: #8 finished today
  const closed = await p.textContent('.lane-done');
  check('Closed today lists what finished today', closed.includes('#8'), closed);
  check('no page errors', errors.length === 0, errors);

  // ---- #35: one page. Every open task is on the board, and nothing the Tasks page had is lost ----
  const hash = (pg) => pg.evaluate(() => location.hash);
  const ZEBRA = idAny('Zebra crossing survey'), YDAY = idAny('Closed yesterday'), DROPPED = idAny('Dropped last week');
  const WAITS = idAny('Waits on a colleague'), OUT = idAny('Signed out worker');
  const navs = await p.$$eval('.mainnav .navitem .lbl', xs => xs.map(x => x.textContent));
  check('Tasks is not in the sidebar', !navs.includes('Tasks') && navs[0] === 'Docket', navs);
  check('a stuck card says why', /no header row/.test(await p.textContent(`.lane-run .card[data-task="${FAIL}"]`)), await p.textContent(`.lane-run .card[data-task="${FAIL}"]`));
  check('a task on a signed-out account waits for a login', /Waits for a login/.test(await p.textContent(`.lane-run .card[data-task="${OUT}"]`)), await p.textContent(`.lane-run .card[data-task="${OUT}"]`));
  const nStuck = (await p.$$('.lane-run .runcard.stuck')).length;
  check('Running counts what is stuck', nStuck >= 2 && (await p.textContent('.lane-run .lanestuck')) === `${nStuck} stuck`, [nStuck, await p.textContent('.lane-run .lanehead')]);
  const quietCard = `.lane-next .card[data-task="${WAITS}"]`;
  check('a task waiting on someone else sits in Up next, with no place number', /Sam/.test(await p.textContent(quietCard)) && !(await p.$(quietCard + ' .place')) && !(await p.$(quietCard + ' button')), await p.textContent(quietCard));
  await p.click('.lane-next .lanemore');
  const onBoard = async () => p.$$eval('.board [data-task]', xs => xs.map(x => Number(x.dataset.task)));
  const openIds = (await p.evaluate(() => V.state().tasks.filter(t => !['done', 'dropped'].includes(t.status)).map(t => t.id)));
  const board1 = await onBoard();
  check('"and N more" opens the rest in place; every open task is on the board', openIds.every(id => board1.includes(id)) && await hash(p) !== '#/tasks', openIds.filter(id => !board1.includes(id)));
  await shot(p, 'desk-board');

  // a tap on a card, in each lane, opens its task beside the board
  const paneId = async (pg = p) => pg.evaluate(() => { const e = document.querySelector('.taskpane:not([hidden])'); return e ? Number(e.dataset.id) : null; });
  const closePane = async () => { await p.click('.taskpane button:has-text("Close")'); await p.waitForSelector('.taskpane', { state: 'hidden' }); };
  for (const [lane, sel] of [['Needs you', '.lane-needs .row[data-task="4"] .tag'], ['Running', `.lane-run .card[data-task="${RUN}"] .cstep`], ['Up next', '.lane-next .card .cstep'], ['Closed today', '.lane-done .line[data-task="8"] .when']]) {
    const id = await p.$eval(sel, e => Number(e.closest('[data-task]').dataset.task));
    await p.click(sel);
    await until(async () => (await paneId()) === id && !!(await p.$('.taskpane .task-title')));
    check(`${lane}: a tap on the card opens its task in the panel`, await paneId() === id && await hash(p) === `#/task/${id}` && await p.isVisible('.board'), [id, await paneId(), await hash(p)]);
    const box = await p.$eval('.taskpane', e => e.getBoundingClientRect().toJSON());
    check(`${lane}: the panel is 660 px at the right`, Math.round(box.width) === 660 && box.x + box.width <= 1440, box);
    await closePane();
    check(`${lane}: Close returns to the board`, !/task/.test(await hash(p)) && await p.isVisible('.board'), await hash(p));
  }
  await p.click('.row[data-task="4"] h3 a');
  await until(async () => (await paneId()) === 4);
  check('the title link opens the panel too, and the menu marks Docket', await paneId() === 4 && (await p.textContent('.navitem[aria-current="page"] .lbl')) === 'Docket');
  check('the open card is marked', await p.$eval('.row[data-task="4"]', e => e.classList.contains('shown')));

  // another card swaps the task; Esc closes in one go; a tab adds no Back step
  await p.click(`.row[data-task="5"] .tag`);
  await until(async () => (await paneId()) === 5);
  check('another card swaps the task', await paneId() === 5, await paneId());
  await shot(p, 'desk-panel');
  await p.click('.taskpane .task-tab:has-text("Session log")');
  await until(async () => await hash(p) === '#/task/5/log');
  check('a tab stays in the panel', await paneId() === 5 && await hash(p) === '#/task/5/log', await hash(p));
  await p.goBack();
  await p.waitForSelector('.taskpane', { state: 'hidden' });
  check('one Back closes the panel after a swap and a tab', !/task/.test(await hash(p)) && await p.isVisible('.board'), await hash(p));
  await p.click('.row[data-task="5"] button:has-text("Read plan")');
  await until(async () => (await paneId()) === 5);
  check('Read plan opens the same details', await paneId() === 5 && !(await p.$('.row[data-task="5"] .detail')));
  await p.waitForSelector('.taskpane .task-say textarea');
  await p.fill('.taskpane .task-say textarea', 'half a thought');
  await p.keyboard.press('Escape');
  await p.waitForTimeout(300);
  check('Esc does nothing while a text box holds words', await paneId() === 5 && (await p.inputValue('.taskpane .task-say textarea')) === 'half a thought');
  await p.click('.row[data-task="4"] .tag');
  await p.waitForTimeout(300);
  check('another card does not throw the words away', await paneId() === 5 && (await p.inputValue('.taskpane .task-say textarea')) === 'half a thought', await paneId());
  await p.fill('.taskpane .task-say textarea', '');
  await p.keyboard.press('Escape');
  await p.keyboard.press('Escape');  // a second press must not leave the dashboard
  await p.waitForSelector('.taskpane', { state: 'hidden' });
  await p.waitForTimeout(300);
  check('Esc closes the panel, twice pressed stays on the board', await p.isVisible('.board') && !/task/.test(await hash(p)), await hash(p));

  // the place on the board is kept, and a redraw leaves an open panel alone
  await p.setViewportSize({ width: 1440, height: 500 });
  await p.$eval('.panel', e => { e.scrollTop = 420; });
  const at0 = await p.$eval('.panel', e => e.scrollTop);
  const vis = await p.evaluate(() => { const c = [...document.querySelectorAll('.lane-needs .row')].find(r => { const b = r.querySelector('.tag').getBoundingClientRect(); return b.top > 60 && b.bottom < 440; }); return Number(c.dataset.task); });
  await p.click(`.row[data-task="${vis}"] .tag`);
  await p.waitForSelector('.taskpane .task-title');
  await p.$eval('.taskpane-body', e => { e.scrollTop = 90; });
  const inner = await p.$eval('.taskpane-body', e => e.scrollTop);
  await p.evaluate(() => V.refresh());
  await p.waitForTimeout(300);
  check('a redraw leaves the open panel as it was', await paneId() === vis && (await p.$eval('.taskpane-body', e => e.scrollTop)) === inner && inner > 0, inner);
  await p.keyboard.press('Escape');
  await p.waitForSelector('.taskpane', { state: 'hidden' });
  check('the board is where it was', at0 > 100 && (await p.$eval('.panel', e => e.scrollTop)) === at0, [at0, await p.$eval('.panel', e => e.scrollTop)]);
  await p.click(`.row[data-task="${vis}"] .tag`);
  await p.click('.taskpane button:has-text("Open full page")');
  await p.waitForSelector('#main .task-crumb');
  check('Open full page shows the task page', await paneId() === null && await hash(p) === `#/task/${vis}` && /Docket/.test(await p.textContent('#main .task-crumb')) && !(await p.$('.board')), await hash(p));
  await p.goBack();
  await p.waitForSelector('.board');
  check('Back from the full page returns to the same place', (await p.$eval('.panel', e => e.scrollTop)) === at0, [at0, await p.$eval('.panel', e => e.scrollTop)]);
  await p.setViewportSize({ width: 1440, height: 1000 });
  await p.$eval('.panel', e => { e.scrollTop = 0; });

  // what doesn't open a task: a card's buttons, selected text, a Ctrl-click on the title (a new tab, the browser's own)
  await p.click('.row[data-task="5"] button:has-text("Send back")');
  await p.click('.row[data-task="5"] .words textarea');
  await p.click('.row[data-task="5"] .words button:has-text("Cancel")');
  check('Send back, its words box and Cancel do not open the task', await paneId() === null);
  await p.click('.row[data-task="1"] .btn.primary');
  check('Approve does not open the task', await paneId() === null && status(1) === 'parked', status(1));
  const why = await p.$eval('.row[data-task="4"] .why', e => e.getBoundingClientRect().toJSON());
  await p.mouse.move(why.x + 2, why.y + 8); await p.mouse.down(); await p.mouse.move(why.x + 90, why.y + 8, { steps: 5 }); await p.mouse.up();
  await p.waitForTimeout(200);
  check('selecting text does not open the task', await paneId() === null && (await p.evaluate(() => String(getSelection()).length)) > 3);
  await p.dblclick('.row[data-task="4"] .why');
  await p.evaluate(() => getSelection().removeAllRanges());
  if (await paneId() !== null) { await p.keyboard.press('Escape'); await p.waitForSelector('.taskpane', { state: 'hidden' }); }
  const [tab] = await Promise.all([p.context().waitForEvent('page'), p.click('.row[data-task="4"] h3 a', { modifiers: ['Control'] })]);
  await tab.waitForSelector('#main .task-title');
  check('Ctrl-click opens the full page in a new tab', await paneId() === null && await tab.evaluate(() => location.hash) === '#/task/4' && !(await tab.$('.board')));
  await tab.close();
  const need = await p.$('.lane-needs .row:not([data-task])');
  if (need) check('a step with no task has its details inside the card', !!(await need.$('button:has-text("Details")')));

  // Earlier: the older closed tasks, 20 at a time, dropped ones too
  check('a task dropped today is in Closed today', /Dropped/.test(await p.textContent(`.lane-done .line[data-task="${idAny('Dropped just now')}"]`)));
  const early = await p.textContent('.lane-done .laneearlier');
  check('Closed today ends with the older ones, counted', /^Earlier: 27 more$/.test(early.trim()), early);
  await p.click('.lane-done .laneearlier');
  await p.waitForSelector('.lane-done .laneday');
  const days = await p.$$eval('.lane-done .laneday', xs => xs.map(x => x.textContent));
  check('Earlier groups them: Yesterday, Past 7 days, Earlier', days.join() === 'Yesterday,Past 7 days,Earlier', days);
  check('a dropped one says so', /Dropped/.test(await p.textContent(`.lane-done .line[data-task="${DROPPED}"]`)) && !!(await p.$(`.lane-done .line[data-task="${YDAY}"]`)));
  check('20 at a time', (await p.$$('.lane-done .older .line')).length === 20 && !(await p.$(`.lane-done .line[data-task="${ZEBRA}"]`)), (await p.$$('.lane-done .older .line')).length);
  await shot(p, 'desk-earlier');
  await p.click('.lane-done button:has-text("Show 7 more")');
  check('… then the rest', (await p.$$('.lane-done .older .line')).length === 27 && !!(await p.$(`.lane-done .line[data-task="${ZEBRA}"]`)));
  await p.click('.lane-done button:has-text("Hide earlier")');
  check('Hide earlier folds them away', !(await p.$('.lane-done .laneday')));

  // search: open tasks and closed ones, however old; Esc brings the lanes back
  await p.click('.row[data-task="5"] button:has-text("Send back")');
  await p.fill('.row[data-task="5"] .words textarea', 'shorter lists');
  await p.fill('.docket-q', 'zebra');
  await p.waitForSelector(`.tasks-ln[data-task="${ZEBRA}"]`);
  check('search finds a task closed 60 days ago, and hides the lanes', !(await p.$('.board')) && /The survey is filed/.test(await p.textContent(`.tasks-ln[data-task="${ZEBRA}"]`)), await p.textContent('.docket-body'));
  await p.evaluate(() => V.refresh());
  await p.waitForTimeout(300);
  check('a redraw keeps the box, its words and the cursor in it', await p.evaluate(() => document.activeElement.className === 'docket-q' && document.activeElement.value === 'zebra'));
  await p.click(`.tasks-ln[data-task="${ZEBRA}"]`);
  await until(async () => (await paneId()) === ZEBRA && !!(await p.$('.taskpane .task-title')));
  check('a match opens in the panel, over the matches', await paneId() === ZEBRA && !!(await p.$('.tasks-ln')));
  await shot(p, 'desk-search');
  await closePane();
  await p.fill('.docket-q', 'export');
  await until(async () => (await p.$$('.tasks-ln')).length >= 2);
  const grp = await p.$$eval('.tasks-group', gs => gs.map(g => g.dataset.group));
  check('open and closed matches, in their groups', grp.includes('running') && grp.includes('finished'), grp);
  await p.fill('.docket-q', 'zzz-nothing');
  check('no match says so', /No task matches/.test(await p.textContent('.docket-body')));
  await p.focus('.docket-q'); await p.keyboard.press('Escape');
  await p.waitForSelector('.board');
  check('Esc empties the box and brings the lanes back', (await p.inputValue('.docket-q')) === '');
  check('words typed on a card outlive a search', (await p.inputValue('.row[data-task="5"] .words textarea').catch(() => '')) === 'shorter lists');
  await p.click('.row[data-task="5"] .words button:has-text("Cancel")');
  check('New task is beside the box', (await p.getAttribute('.docket-new', 'href')) === '#/chat');

  // the old addresses, and a link from elsewhere
  await p.goto(`http://localhost:${PORT}/v#/tasks`);
  await p.waitForSelector('.board');
  check('#/tasks lands on the Docket', await hash(p) === '#/', await hash(p));
  await p.goto(`http://localhost:${PORT}/#queue`);
  await p.waitForSelector('.board');
  check('#queue lands on the Docket', await hash(p) === '#/', await hash(p));
  await p.goto('about:blank');
  await p.goto(`http://localhost:${PORT}/v#/task/4`);
  await p.waitForSelector('#main .task-title');
  check('a link from Slack or chat opens the full page', await paneId() === null && !(await p.$('.board')));
  check('no page errors after #35', errors.length === 0, errors);

  // the phone: lanes are tabs; a card swipes
  const m = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: 'dark' });
  m.setDefaultTimeout(8000);
  const merr = [];
  m.on('pageerror', e => merr.push(String(e)));
  await m.goto(`http://localhost:${PORT}/v`, { waitUntil: 'load' });
  await m.waitForSelector('.board .lane');
  check('the phone has lane tabs', await m.isVisible('.lanetabs'), await m.$$eval('.lanetabs button', b => b.length));
  check('one lane at a time: Needs you first', await m.isVisible('.lane-needs') && !(await m.isVisible('.lane-run')));
  await m.click('.lanetabs button:has-text("Running")');
  check('the Running tab shows Running', await m.isVisible('.lane-run') && !(await m.isVisible('.lane-needs')));
  await m.click('.lanetabs button:has-text("Needs you")');
  const swipe = async (sel, dx) => {
    const b = await m.$eval(sel, e => { e.scrollIntoView({ block: 'center' }); return e.getBoundingClientRect().toJSON(); });
    const y = b.y + 20, x0 = dx > 0 ? b.x + 30 : b.x + b.width - 30;
    await m.mouse.move(x0, y); await m.mouse.down();
    for (let i = 1; i <= 10; i++) await m.mouse.move(x0 + dx * i / 10, y + 1);
    await m.mouse.up();
  };
  await swipe('.row[data-key="t6"]', 260);
  await until(async () => status(6) === 'done');
  check('a swipe right approves a Done?', status(6) === 'done', status(6));
  await m.waitForSelector('.row[data-key="t5"]');
  await swipe('.row[data-key="t5"]', -260);
  await until(async () => !!(await m.$('.row[data-key="t5"] .words textarea')));
  check('a swipe left asks for the Send back words', !!(await m.$('.row[data-key="t5"] .words textarea')) && status(5) !== 'ready', status(5));

  // #35, the phone: three tabs; a tap opens the full page; Back returns to the same lane and place
  check('three tabs: Docket, Chat, More', (await m.$$eval('.tabbar .tab', ts => ts.map(t => t.textContent.replace(/\d+$/, '')))).join() === 'Docket,Chat,More', await m.$$eval('.tabbar .tab', ts => ts.map(t => t.textContent)));
  check('the swipes opened nothing', !/task/.test(await hash(m)), await hash(m));
  await shot(m, 'phone-board');
  await m.click('.lanetabs button:has-text("Up next")');
  await m.evaluate(() => window.scrollTo(0, 300));
  const y0 = await m.evaluate(() => window.scrollY);
  const pick = await m.evaluate(() => { const c = [...document.querySelectorAll('.lane-next .card')].find(r => { const b = r.querySelector('.cstep').getBoundingClientRect(); return b.top > 80 && b.bottom < 700; }); return Number(c.dataset.task); });
  await m.click(`.lane-next .card[data-task="${pick}"] .cstep`);
  await m.waitForSelector('#main .task-title');
  check('a tap opens the full page on a phone', await paneId(m) === null && await hash(m) === `#/task/${pick}` && !(await m.$('.board')), await hash(m));
  check('the task page marks Docket in the tab bar', /^Docket/.test(await m.textContent('.tabbar .tab[aria-current="page"]')));
  await m.click('.task-tab:has-text("Session log")');
  await until(async () => await hash(m) === `#/task/${pick}/log`);
  await m.goBack();
  await m.waitForSelector('.board');
  await m.waitForTimeout(200);
  check('Back returns to the same lane and place', await m.isVisible('.lane-next') && y0 > 100 && Math.abs(await m.evaluate(() => window.scrollY) - y0) <= 2, [y0, await m.evaluate(() => window.scrollY)]);
  await m.evaluate(() => window.scrollTo(0, 0));
  await m.click('.lanetabs button:has-text("Closed")');
  await m.click('.lane-done .laneearlier');
  await m.waitForSelector('.lane-done .laneday');
  await shot(m, 'phone-earlier');
  await m.fill('.docket-q', 'zebra');
  await m.waitForSelector(`.tasks-ln[data-task="${ZEBRA}"]`);
  await shot(m, 'phone-search');
  check('search on the phone is no wider than it', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
  await m.fill('.docket-q', '');
  check('nothing is wider than the phone', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
  check('no phone page errors', merr.length === 0, merr);
} catch (e) {
  if (browser) for (const pg of browser.contexts().flatMap(c => c.pages())) await shot(pg, `stopped-${pg.viewportSize().width}`).catch(() => {});
  fails.push(`stopped: ${String(e.stack || e).split('\n').filter(l => /Error|waiting|_ui\.mjs/.test(l)).join(' ').slice(0, 400)}`);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_lanes_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_lanes_ui');
