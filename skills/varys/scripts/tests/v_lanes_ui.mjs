import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_lanes_ui.mjs — task #22: the Docket as lanes (option C, chosen by the operator 22 Dec). Four lanes side by side on
// the desk: Needs you (the decision rows, each with its #id and the whole title, no "Done?" said twice), Running (the
// latest step), Up next (in the dispatcher's order; Move up puts a task first with q line) and Closed today. On the
// phone the lanes are tabs, one lane at a time, and a decision card swipes: right runs its main action, left its
// Send back.
//
//   node tests/v_lanes_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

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
seen = [dict(t) for t in con.execute("SELECT id, finished_at FROM tasks WHERE status='done' AND COALESCE(finished_at,0) >= ?", (day0,)) if t["id"] not in aw]
print(json.dumps([i["id"] for i in sorted(list(away) + seen, key=lambda i: -(i["finished_at"] or 0))]))`));

const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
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
  const lineIds = await p.$$eval('.lane-next .card', cs => cs.map(c => Number(c.dataset.id)));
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
  check('nothing is wider than the phone', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
  check('no phone page errors', merr.length === 0, merr);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_lanes_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_lanes_ui');
