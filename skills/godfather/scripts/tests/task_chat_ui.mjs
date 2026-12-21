import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// task_chat_ui.mjs — a task's own chat on the dashboard, end to end. A throwaway dashboard on its own
// port with a temporary queue, two fake accounts and made-up planner and worker transcripts
// (OPQ_NO_KICK: nothing is ever launched). In both views: a running task's pane (#64) shows its chat as the
// main area, read-only (the box below goes to Varys), with one header per session, the queue's brief
// folded, replies labelled Planner / Worker, the queue's later prompts tagged, secrets masked, and new lines
// arriving while it's open; Esc closes the pane; a task with no session says so; another task's chat shows
// only its own; on a phone the pane fills the screen, the chat on its Now tab.
//
//   node tests/task_chat_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, appendFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'task-chat-ui-'));
const PORT = 8798;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

q('add', 'alpha: being worked on', '--go');   // #1 planner, then a live worker
q('add', 'beta: not picked up yet');            // #2 no session
q('add', 'gamma: being planned');               // #3 a planner only
const now = Date.now() / 1000;
py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)})
c.execute("update tasks set status='running', session='q1-alpha', session_account='second' where id=1")
c.execute("update tasks set status='planning', session='p3-gamma', session_account='main' where id=3")
for tid, at, kind, text in ((1, ${now} - 7200, 'planner-started', 'p1-alpha on main (opus)'), (1, ${now} - 3600, 'worker-started', 'q1-alpha on second (opus)'),
                            (3, ${now} - 600, 'planner-started', 'p3-gamma on main (opus)')):
    c.execute("insert into events(task_id, at, kind, actor, text) values (?,?,?,?,?)", (tid, at, kind, 'dispatcher', text))
c.commit()`);

const WORK = '/srv/x/workspace';
const iso = (agoMin) => new Date(Date.now() - agoMin * 60000).toISOString();
const KEY = 'sk-or-v1-0123456789abcdef0123456789abcdef';
function transcript(acct, sid, title, rows) {
  const d = join(T, acct, 'projects', WORK.replace(/[^A-Za-z0-9]/g, '-'));
  mkdirSync(d, { recursive: true });
  const out = [{ type: 'custom-title', customTitle: title, sessionId: sid }];
  rows.forEach(([kind, ago, content], i) => {
    const base = { uuid: `${sid}-${i}`, timestamp: iso(ago), sessionId: sid, isSidechain: false };
    if (kind === 'user') out.push({ ...base, type: 'user', message: { role: 'user', content } });
    if (kind === 'said') out.push({ ...base, type: 'assistant', message: { role: 'assistant', content: [{ type: 'text', text: content }] } });
    if (kind === 'ran') out.push({ ...base, type: 'assistant', message: { role: 'assistant', content: [{ type: 'tool_use', name: 'Bash', input: { command: content } }] } });
  });
  const f = join(d, `${sid}.jsonl`);
  writeFileSync(f, out.map(r => JSON.stringify(r)).join('\n') + '\n');
  return f;
}
transcript('main', 'plan-1', 'p1-alpha', [
  ['user', 119, '[Queue task #1 · PLANNING] You are an unattended planner. ' + 'Read the code. '.repeat(80)],
  ['ran', 118, 'bd show bd-xyz'],
  ['said', 110, 'PLANNER-SAID: the plan has two phases.'],
]);
const work = transcript('second', 'work-1', 'q1-alpha', [
  ['user', 59, '[Queue task #1 · build · size M · solo] You are an unattended worker. Carry out the plan.'],
  ['said', 50, 'WORKER-SAID: phase 1 is done.'],
  ['ran', 45, `OPENROUTER_API_KEY=${KEY} python3 replay.py`],
  ['user', 20, 'The operator approved these steps: go ahead with OpenRouter.'],
  ['said', 15, 'WORKER-LATEST: the replay passed, cut-off rate unchanged.'],
]);
transcript('main', 'plan-3', 'p3-gamma', [
  ['user', 9, '[Queue task #3 · PLANNING] You are an unattended planner.'],
  ['said', 5, 'GAMMA-ONLY: looking at the scheduler.'],
]);
const sleeper = spawn('sleep', ['600'], { stdio: 'ignore' });
mkdirSync(join(T, 'second', 'sessions'), { recursive: true });
writeFileSync(join(T, 'second', 'sessions', `${sleeper.pid}.json`),
  JSON.stringify({ pid: sleeper.pid, sessionId: 'work-1', cwd: WORK, name: 'q1-alpha', status: 'busy' }));

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/task/1`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  for (const [view, path] of [['classic', '/text'], ['3d', '/3d']]) {
    const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(1500);
    await p.evaluate(() => openTask(1)); await p.waitForTimeout(1500);
    const r = await p.evaluate(() => {
      const d = document.querySelector('dialog.task-pane[open]');
      if (!d) return null;
      const log = d.querySelector('.tp-chat-log'), lr = log.getBoundingClientRect();
      if (!log.getClientRects().length) return null;
      const turns = [...log.querySelectorAll('.cl-turn.gf')], last = turns[turns.length - 1], nr = last && last.getBoundingClientRect();
      return {
        title: d.querySelector('.tp-id').textContent + ' ' + d.querySelector('.tp-title').textContent,
        heads: [...log.querySelectorAll('.cl-sess .cl-sess-hd b')].map(b => b.textContent),
        workerLive: (log.querySelectorAll('.cl-sess')[1] || {}).textContent || '',
        briefs: [...log.querySelectorAll('.cl-brief')].map(b => ({ open: b.open, sum: b.querySelector('summary').textContent })),
        who: turns.map(t => t.querySelector('.cl-who b').textContent),
        tags: [...log.querySelectorAll('.cl-cause .cl-tag')].map(t => t.textContent),
        typing: (log.querySelector('.cl-typing') || {}).textContent || '',
        ro: (d.querySelector('.tp-chat-hd') || {}).textContent || '', box: (d.querySelector('.tp-box textarea') || {}).placeholder || '',
        popup: !!document.querySelector('#task-chat, .tc-open'),
        text: log.textContent + ' ' + [...log.querySelectorAll('[title]')].map(e => e.title).join(' '),
        newestVisible: !!last && /WORKER-LATEST/.test(last.textContent) && nr.bottom <= lr.bottom + 2 && nr.top >= lr.top - 2,
      };
    });
    if (!r) { fails.push(`${view}: a running task's pane doesn't show its chat`); await p.close(); continue; }
    check(`${view}: titled with the task`, r.title === '#1 alpha: being worked on', r.title);
    check(`${view}: one header per session, oldest first`, JSON.stringify(r.heads) === '["Planner","Worker"]', r.heads);
    check(`${view}: the live worker says it's working`, /working now/.test(r.workerLive) && /on second/.test(r.workerLive), r.workerLive);
    check(`${view}: each session's brief is folded`, r.briefs.length === 2 && r.briefs.every(b => !b.open && /Brief/.test(b.sum)), r.briefs);
    check(`${view}: replies are labelled planner and worker`, r.who.includes('Planner') && r.who.includes('Worker') && !r.who.includes('Varys'), r.who);
    check(`${view}: the queue's later prompt is tagged Queue`, r.tags.includes('Queue') && !r.tags.includes('Timer'), r.tags);
    check(`${view}: shows that it's working`, /Working/.test(r.typing), r.typing);
    check(`${view}: read only; the box below goes to Varys, and no second popup`, /read only/.test(r.ro) && /Varys/.test(r.box) && !r.popup, [r.ro, r.box, r.popup]);
    check(`${view}: the API key is masked`, !r.text.includes('sk-or-v1-0123') && /OPENROUTER_API_KEY=•••/.test(r.text));
    check(`${view}: opens at the newest line`, r.newestVisible);
    check(`${view}: nothing from another task`, !/GAMMA-ONLY/.test(r.text));
    // #418: the box under the chat stops at six lines (then scrolls inside) and is back to its rows once emptied
    const taBox = await p.evaluate(() => { const t = document.querySelector('.task-pane .tp-box textarea'); const h0 = t.getBoundingClientRect().height;
      t.value = Array.from({ length: 20 }, (_, i) => 'line ' + i).join('\n'); t.dispatchEvent(new Event('input', { bubbles: true }));
      const cs = getComputedStyle(t), lh = parseFloat(cs.lineHeight), h1 = t.getBoundingClientRect().height, six = lh * 6 + parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) + 2, scroll = cs.overflowY, over = t.scrollHeight > t.clientHeight + 1;
      t.value = ''; t.dispatchEvent(new Event('input', { bubbles: true })); return { h0, h1, six, scroll, over, h2: t.getBoundingClientRect().height }; });
    check(`${view}: the task box stops at six lines and scrolls inside, then shrinks back`, taBox.h1 > taBox.h0 && taBox.h1 <= taBox.six + 3 && taBox.scroll === 'auto' && taBox.over && taBox.h2 === taBox.h0, taBox);
    const tag = `LIVE-${view}`;
    appendFileSync(work, JSON.stringify({ uuid: `live-${view}`, timestamp: new Date().toISOString(), type: 'assistant', isSidechain: false,
      message: { role: 'assistant', content: [{ type: 'text', text: `${tag}: phase 2 started.` }] } }) + '\n');
    check(`${view}: a new line shows up while it's open`, await until(() => p.evaluate((t) => document.querySelector('.task-pane .tp-chat-log').textContent.includes(t), tag)));
    await p.click('.task-pane .tp-chat-log .cl-brief summary'); await p.waitForTimeout(300);
    check(`${view}: the brief opens`, await p.evaluate(() => document.querySelector('.task-pane .tp-chat-log .cl-brief').open && /Read the code/.test(document.querySelector('.task-pane .tp-chat-log .cl-brief-body').textContent)));
    await p.evaluate(() => openTask(2)); await p.waitForTimeout(700);
    check(`${view}: a task with no session says so`, await p.evaluate(() => !document.querySelector('.task-pane .tp-chat:not([hidden])') && /No chat yet/.test((document.querySelector('.task-pane .tc-none') || {}).textContent || '')));
    await p.evaluate(() => openTask(3)); await p.waitForTimeout(1500);
    const g = await p.evaluate(() => document.querySelector('.task-pane .tp-chat-log').textContent);
    check(`${view}: another task's chat shows only its own`, /GAMMA-ONLY/.test(g) && !/WORKER-SAID|PLANNER-SAID/.test(g), g.slice(0, 200));
    await p.keyboard.press('Escape'); await p.waitForTimeout(400);
    check(`${view}: Esc closes the pane`, await p.evaluate(() => !document.querySelector('dialog.task-pane[open]')));
    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(300);
    await p.evaluate(() => openTask(1)); await p.waitForTimeout(1500);
    const phone = await p.evaluate(() => { const d = document.querySelector('dialog.task-pane[open]'); if (!d) return null; const b = d.getBoundingClientRect(), log = d.querySelector('.tp-chat-log');
      return [Math.round(b.width), Math.round(b.height), !!log.getClientRects().length && /WORKER-LATEST/.test(log.textContent)]; });
    check(`${view}: on a phone the pane fills the screen, the chat on its Now tab`, phone && phone[0] >= 386 && phone[1] >= 800 && phone[2], phone);
    check(`${view}: no page errors`, !errors.length, errors);
    await p.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill(); sleeper.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('task chat ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('task chat ui ok (classic + 3d pane: the main area, sessions, brief folded, labelled, masked, live, read-only, Esc, empty, per task, phone)');
