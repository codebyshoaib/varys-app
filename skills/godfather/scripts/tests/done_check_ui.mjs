import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// done_check_ui.mjs — #374: a finished task waits for the operator's OK ("Done?") instead of closing itself.
//   the board: a white ✓? cube in Your call, in 3D and 2D (a plan's cube has no mark); the lane's list holds it
//   the task pane: "Done? · waiting on you", where it landed on the stages (production missing, in red), what is left and who
//     declined a step, the back office's check; Send back: ship to production… (its words filled in) comes first, then Approve done,
//     then Send back…; Approve done closes it (reviewed); Send back resumes it (Up next, with the words)
//   Needs you (text view): a Done? row with its button; the phone's sheet: a Done? chip and card, Approve done there
//   the chat: /done-approve N and a typed `q done-approve N` / `q send-back N "…"` run as the operator, with no model
//   Varys's own q done-approve is refused
//
//   node tests/done_check_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'done-check-ui-'));
const PORT = 8834;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
const sql = (q) => py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); print(*[" | ".join(map(str, r)) for r in c.execute(${JSON.stringify(q)})], sep="\\n")`).trim();
execFileSync('python3', [join(S, 'tests', 'done_check_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
const post = (p, path, body) => p.evaluate(([path, body]) => GF.post(path, body), [path, body]);  // with the page's token
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/task/1`, '-o', '/dev/null']); return true; }, 10000);
  check('the sample: #1 and #2 wait at Done?', sql("select group_concat(id) from tasks where status='done_check'") === '1,2', sql('select id, status from tasks'));
  browser = await chromium.launch();

  // ── the board: 3D and 2D ──
  for (const [view, path] of [['3d', '/3d'], ['2d', '/2d']]) {
    const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(2000);
    const marks = await p.evaluate(() => {
      const one = (id) => { const el = document.querySelector(`[data-id="${id}"]`); return el ? { dq: !!(el.querySelector('.dq') || el.hasAttribute('data-dq')), you: el.classList.contains('you'), label: el.getAttribute('aria-label') } : null; };
      return { 1: one(1), 2: one(2), 3: one(3), 4: one(4) };
    });
    check(`${view}: #1 and #2 stand in Your call, white, marked ✓?`, marks[1] && marks[1].dq && marks[1].you && marks[2] && marks[2].dq && marks[2].you, marks);
    check(`${view}: a plan's cube has no mark, a running one is not white`, marks[3] && !marks[3].dq && marks[3].you && marks[4] && !marks[4].dq && !marks[4].you, marks);
    check(`${view}: the label says what it waits for`, marks[1] && /done\? waits for your OK/.test(marks[1].label), marks[1]);
    const lane = await p.evaluate(() => { const S = window.S || null; return S ? S.tasks.filter(t => SCENE.laneOf(t) === 'plan_ready').map(t => t.id).sort() : null; });
    if (lane) check(`${view}: Your call holds the plan, the question's neighbour and both Done? tasks`, JSON.stringify(lane) === JSON.stringify([1, 2, 3]), lane);
    check(`${view}: no page errors`, errors.length === 0, errors);
    await p.close();
  }

  // ── the task pane (3D page) ──
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  let dialogs = [];
  p.on('dialog', d => { dialogs.push({ msg: d.message(), def: d.defaultValue() }); d.accept(d.defaultValue()); });
  await p.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(1500);
  const card = (id) => p.evaluate(async (id) => {
    await openTask(id); await new Promise(r => setTimeout(r, 500));
    const c = document.querySelector('dialog.task-pane[open] .tp-main .cd-dq');
    if (!c) return null;
    return { head: (c.querySelector('.cd-dqh') || {}).textContent, outcome: (c.querySelector('.cd-oc') || {}).textContent,
      stages: [...c.querySelectorAll('.cd-trk span')].map(s => s.textContent + (s.classList.contains('on') ? '*' : '')),
      miss: (c.querySelector('.cd-miss') || {}).textContent || null, ok: (c.querySelector('.cd-dq > .cd-ok, .cd-ok') || {}).textContent || null,
      left: [...c.querySelectorAll('.cd-left li')].map(x => x.textContent), chk: (c.querySelector('.cd-chk') || {}).textContent,
      btns: [...c.querySelectorAll('.cd-btns button')].map(b => b.textContent),
      st: (document.querySelector('dialog.task-pane[open] .tp-st') || {}).textContent };
  }, id);
  const c1 = await card(1);
  check('#1: the pane says Done? · waiting on you', c1 && c1.head === 'Done? · waiting on you' && /done\? waiting on you/.test(c1.st), c1);
  check('#1: the outcome leads', c1 && /live on staging with its switch on; production waits/.test(c1.outcome), c1 && c1.outcome);
  check('#1: where: sandbox and staging, not production', c1 && JSON.stringify(c1.stages) === JSON.stringify(['sandbox*', 'staging*', 'production']), c1 && c1.stages);
  check('#1: production is missing, said in words', c1 && /Not on production/.test(c1.miss || ''), c1 && c1.miss);
  check('#1: what is left: the follow-up and the declined step, by Varys', c1 && c1.left.length === 2 && /Android phone/.test(c1.left[0])
    && /production step declined by godfather/.test(c1.left[1]), c1 && c1.left);
  check('#1: checked by the back office', c1 && /Checked by the back office: PR merged, deploy ok/.test(c1.chk), c1 && c1.chk);
  check('#1: buttons: ship to production first, Approve done, Send back…', c1 && JSON.stringify(c1.btns) === JSON.stringify(['Send back: ship to production…', 'Approve done', 'Send back…']), c1 && c1.btns);
  const c2 = await card(2);
  check('#2: on production: every stage is done, nothing left', c2 && !c2.miss && /every stage is done/.test(c2.ok || '') && c2.left.length === 0, c2);
  check('#2: buttons: Approve done, Send back…', c2 && JSON.stringify(c2.btns) === JSON.stringify(['Approve done', 'Send back…']), c2 && c2.btns);

  // the timeline's node
  const tl = await p.evaluate(async () => { await openTask(1); await new Promise(r => setTimeout(r, 400));
    const d = document.querySelector('dialog.task-pane[open]'); d.querySelector('[role=tab][data-tab="history"]').click(); await new Promise(r => setTimeout(r, 300));
    return d.querySelector('.tp-hist, .tp-history, [data-side]') ? d.innerText : ''; });
  check('#1: its history has a "Waiting on you: done?" node', /Waiting on you: done\?/.test(tl), tl.slice(-400));

  // Send back: ship to production… asks with its words filled in, and the task resumes
  await p.evaluate(async () => { await openTask(1); await new Promise(r => setTimeout(r, 500)); });
  dialogs = [];
  await p.evaluate(() => document.querySelector('dialog.task-pane[open] .cd-dq .cd-btns button').click());
  await until(() => sql("select status from tasks where id=1") === 'ready', 6000);
  check('Send back: the prompt came filled in with the production words', dialogs.length === 1 && /Re-file the production step and park on it/.test(dialogs[0].def), dialogs);
  check('Send back: #1 is ready again, resumed with the words', sql("select status || '|' || resume_prompt from tasks where id=1").includes('ready|The operator sent this back from Done?: Re-file the production step'), sql('select status from tasks where id=1'));
  check('Send back: an event by the operator', sql("select actor from events where task_id=1 and kind='sent-back'") === 'operator', sql("select kind, actor from events where task_id=1 order by id desc limit 3"));

  // Approve done closes #2, reviewed
  await p.evaluate(async () => { await openTask(2); await new Promise(r => setTimeout(r, 500)); });
  await p.evaluate(() => [...document.querySelectorAll('dialog.task-pane[open] .cd-dq .cd-btns button')].find(b => b.textContent === 'Approve done').click());
  await until(() => sql("select status from tasks where id=2") === 'done', 6000);
  check('Approve done: #2 is done and reviewed', sql("select status || reviewed from tasks where id=2") === 'done1', sql('select status, reviewed from tasks where id=2'));
  check('Approve done: event done-approved by the operator', sql("select actor from events where task_id=2 and kind='done-approved'") === 'operator');
  check('no page errors in the pane', errors.length === 0, errors);
  await p.close();

} catch (e) {
  fails.push('crashed: ' + (e && e.stack || e));
}
// the rest runs against a fresh sample, so the first part's changes don't leak in
try {
  py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); c.execute("update tasks set status='done_check', session=NULL, resume_prompt=NULL where id in (1,2)"); c.commit()`);
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  p.on('dialog', d => d.accept(d.defaultValue()));
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(1800);
  await p.click('#side-btns [data-side="needs"]'); await p.waitForSelector('#needs > .nd');
  const rows = await p.evaluate(() => [...document.querySelectorAll('#needs .nd[data-kind="done"]')].map(r => ({ task: r.dataset.task, ask: r.querySelector('.nd-ask').textContent,
    go: (r.querySelector('.nd-go') || {}).textContent })));
  check('Needs you has a Done? row per waiting task, with its button', rows.length === 2 && rows.every(r => r.go === 'Approve done') && /Done\?/.test(rows[0].ask), rows);

  // the chat's commands, run as the operator with no model
  const sl = await post(p, '/api/slash', { text: '/done-approve 2' });
  check('/done-approve 2 runs and answers', sl.ok && sql('select status from tasks where id=2') === 'done', sl);
  const sl2 = await post(p, '/api/slash', { text: 'q send-back 1 "ship it to production, park on the step"' });
  check('a typed q send-back 1 "…" runs as /send-back', sl2.ok && sql('select status from tasks where id=1') === 'ready', sl2);
  check('…with the words, quotes off', /ship it to production, park on the step/.test(sql('select resume_prompt from tasks where id=1')), sql('select resume_prompt from tasks where id=1'));
  const sl3 = await post(p, '/api/slash', { text: '/done-approve 4' });
  check('/done-approve of a task that is not at Done? says so and changes nothing', !sl3.ok && sql('select status from tasks where id=4') === 'running', sl3);
  const sl4 = await post(p, '/api/slash', { text: '/send-back 5' });
  check('/send-back with no words asks for them', !sl4.ok && /needs your words/.test(JSON.stringify(sl4)), sl4);
  check('the slash menu lists both', await p.evaluate(async () => { const j = await (await fetch('/api/slash')).json(); const n = (j.commands || []).map(c => c.name); return n.includes('done-approve') && n.includes('send-back'); }));

  // Varys's own is refused
  let refused = false;
  try { execFileSync('python3', [join(S, 'q'), 'done-approve', '2'], { env: { ...env, OPQ_ROLE: 'godfather' }, encoding: 'utf8', stdio: 'pipe' }); } catch (e) { refused = /only the operator/.test(String(e.stderr)); }
  check('Varys running q done-approve is refused', refused);
  check('no page errors in the text view', errors.length === 0, errors);
  await p.close();

  // ── the phone's sheet ──
  py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); c.execute("update tasks set status='done_check', resume_prompt=NULL where id in (1,2)"); c.commit()`);
  const ph = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true });
  ph.setDefaultTimeout(8000);
  const perr = [];
  ph.on('pageerror', e => perr.push(String(e)));
  await ph.goto(`http://localhost:${PORT}/m`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await ph.waitForTimeout(2500);
  await ph.evaluate(() => { const b = [...document.querySelectorAll('button')].find(x => /need/i.test(x.textContent) && /\d/.test(x.textContent)); if (b) b.click(); });
  await ph.waitForTimeout(800);
  const sheet = await ph.evaluate(() => { const d = document.querySelector('dialog.m-dec[open]'); if (!d) return null;
    return { chips: [...d.querySelectorAll('.dc-chips button')].map(b => b.textContent), cards: [...d.querySelectorAll('.dc[data-kind="done"]')].map(c => ({ task: c.dataset.task, text: c.innerText })) }; });
  check('the phone sheet has a Done? chip counting both', sheet && sheet.chips.some(c => /^Done\? 2$/.test(c)), sheet);
  check('…and a Done? card each, with Approve done and Send back', sheet && sheet.cards.length === 2 && sheet.cards.every(c => /Approve done/.test(c.text) && /Send back/.test(c.text)), sheet);
  check('…production missing on #1 reads in words and as the button', sheet && sheet.cards.some(c => /Not on production/.test(c.text) && /ship to production/.test(c.text)), sheet && sheet.cards.map(c => c.text));
  check('no page errors on the phone', perr.length === 0, perr);
  await ph.close();
} catch (e) {
  fails.push('crashed (second part): ' + (e && e.stack || e));
}
if (browser) await browser.close();
srv.kill();
if (fails.length) { console.log('FAILED:\n' + fails.map(f => ' - ' + f).join('\n')); process.exit(1); }
console.log('done_check_ui: all ok');
