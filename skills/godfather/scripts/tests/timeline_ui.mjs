import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// timeline_ui.mjs — a task's history is its timeline (the work-log principle), in both views' task pane (#64).
// A throwaway dashboard on its own port with a temporary queue (OPQ_NO_KICK: nothing is launched).
// The pane opens with the premise and what the task made (cards); its history column has one short line per step
// with day headings, every line (it scrolls on its own), the running task's latest line marked now; a task waiting
// on you ends with "Your turn", and the main area holds what it needs with its buttons (a parked task's "Where it
// stopped", a plan's Approve). The detail sits in Details: the plan (open until approved; a Plan link on its line
// opens it), your request, every raw event, the wake-up; a finished task's report is the main area. Secrets never
// reach the page.
//
//   node tests/timeline_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'timeline-ui-'));
const PORT = 8794;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const qAs = (task, role, ...a) => execFileSync('python3', [join(S, 'q'), ...a], { env: { ...env, OPQ_TASK: String(task), OPQ_ROLE: role }, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

const KEY = 'sk-or-v1-0123456789abcdef0123456789abcdef';
q('add', 'alpha: running, a long history');   // #1
q('add', 'beta: parked on a question');       // #2
q('add', 'gamma: a plan to approve');         // #3
q('add', 'delta: finished');                  // #4
const plan = join(T, 'plan.md');
writeFileSync(plan, '# Plan\n\nPLAN-BODY: three phases.\n');
const now = Date.now() / 1000;
py(`import sqlite3, json; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); N=${now}
ev = lambda tid, m, k, a, t='': c.execute("insert into events(task_id, at, kind, actor, text) values (?,?,?,?,?)", (tid, N - m * 60, k, a, t))
for m, k, a, t in ((900, 'planned', 'planner#1', 'What: ALPHA-PREMISE is what this is for. More.'), (880, 'revise', 'operator', 'make it smaller please'),
                   (870, 'planned', 'planner#1', 'v2'), (860, 'approved-plan', 'operator', ''), (859, 'dashboard', 'operator', 'DASHBOARD-NOISE'),
                   (858, 'launch-failed', 'dispatcher', 'command too long'), (855, 'launch-failed', 'dispatcher', 'command too long'),
                   (850, 'worker-started', 'dispatcher', 'q1 on main'), (840, 'progress', 'worker#1', 'P1 open · CI running OPENROUTER_API_KEY=${KEY} · next: P2'),
                   (830, 'need', 'worker#1', 'production: merge P1 to sandbox'), (820, 'parked', 'worker#1', 'done except 1 operator-only step(s)'),
                   (700, 'approved', 'operator', '1 step(s)'), (699, 'worker-resumed', 'dispatcher', 'q1'),
                   (690, 'progress', 'worker#1', 'LEGACY-NOTE wrote the sheet · https://claude.ai/artifact/LegacyDoc1 · next: share it'),
                   (600, 'note', 'operator', 'keep it on sandbox'), (500, 'answered', 'godfather', 'The operator chose option (b).'),
                   (499, 'worker-resumed', 'dispatcher', 'q1')):
    ev(1, m, k, a, t)
c.execute("update tasks set status='running', plan_path=?, plan_summary='What: ALPHA-PREMISE is what this is for. More.' where id=1", (${JSON.stringify(plan)},))
c.execute("update tasks set status='parked', park_reason='PARK-REASON: which branch?', report='BETA-REPORT', finished_at=? where id=2", (N - 600,))
c.execute("insert into needs(task_id, session, category, action, created_at) values (2, 'q', 'production', 'BETA-STEP: merge it', ?)", (N - 700,))
ev(2, 30, 'parked', 'worker#2', 'PARK-REASON: which branch?')
c.execute("update tasks set status='plan_ready', plan_path=?, plan_summary='What: GAMMA-PREMISE. More.' where id=3", (${JSON.stringify(plan)},))
ev(3, 20, 'planned', 'planner#3', 'What: GAMMA-PREMISE. More.')
c.execute("update tasks set status='done', report='REPORT-BODY-4: it shipped to staging.' where id=4")
ev(4, 50, 'worker-started', 'dispatcher', 'q4'); ev(4, 10, 'done', 'worker#4', 'REPORT-BODY-4: it shipped to staging.')
c.execute("update events set at=? where kind='added'", (N - 1000 * 60,))  # q add stamps now; the story starts with the ask
c.commit()`);
q('wake', '2', '--slack-from', 'Sam', '--about', 'WAKE-ABOUT her sandbox test', '--in', '6h');
qAs(1, 'worker', 'step', 'Opened the P2 PR', '--why', 'to sandbox, tests green', '--doc', 'https://github.com/o/r/pull/42');
qAs(1, 'worker', 'step', 'Checked P2 on sandbox', '--why', 'NOW-WHY: live, deploy green');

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
    p.on('dialog', dl => dl.accept());
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(1500);
    const win = (id) => p.evaluate(async (id) => {
      await openTask(id); await new Promise(r => setTimeout(r, 300));
      const body = document.querySelector('dialog.task-pane[open]'), hist = body.querySelector('.tp-hist'), det = body.querySelector('.tp-details');
      const tl = hist.querySelector('.tl'), lastOl = tl ? [...tl.querySelectorAll(':scope > ol')].pop() : null;
      const lastLi = lastOl ? lastOl.lastElementChild : null;
      const earlier = hist.querySelector('.tl-earlier');
      const fold = (id) => { const f = document.getElementById('tl-' + id); return f ? f.open : null; };
      const main = body.querySelector('.tp-main');
      return {
        premise: (body.querySelector('.tp-intro .tl-premise') || {}).textContent || '',
        made: [...body.querySelectorAll('.tp-cards a.tp-card')].map(a => [a.querySelector('.t').textContent, a.getAttribute('href'), a.getAttribute('target')]),
        earlier: earlier ? [earlier.open, earlier.querySelector('summary').textContent] : null,
        shown: lastOl ? lastOl.querySelectorAll('.tl-e:not(.wait)').length : 0,
        days: hist.querySelectorAll('.tl-day').length,
        now: [...hist.querySelectorAll('.tl-e.now')].map(x => x.textContent),
        kinds: [...hist.querySelectorAll('.tl-e')].map(x => x.className),
        titles: [...hist.querySelectorAll('.tl-e .tl-b > b')].map(x => x.textContent),
        legacyHover: ([...hist.querySelectorAll('.tl-e')].find(x => /LEGACY-NOTE/.test(x.textContent)) || { title: '' }).title,
        lastClass: lastLi ? lastLi.className : '', lastText: lastLi ? lastLi.textContent : '',
        lastButtons: lastLi ? [...lastLi.querySelectorAll('button')].map(b => b.textContent) : [],
        mainText: main.textContent, mainButtons: [...main.querySelectorAll('button')].map(b => b.textContent),
        stopped: (main.querySelector('.cd-stack') || {}).textContent || '',  // #134: where it stopped, as cards
        actions: [...det.querySelectorAll('.btns button')].map(b => b.textContent),
        wake: (det.querySelector('.tl-wake') || {}).textContent || '',
        plan: fold('plan'), raw: fold('raw'), request: fold('request'), report: (main.querySelector('#tl-report') || {}).textContent || '',
        html: body.innerHTML, text: body.textContent, histText: hist.textContent,
      };
    }, id);

    const a = await win(1);
    check(`${view} #1: a running task's Drop is in Details, not on top`, a.actions.includes('Drop') && !a.mainButtons.includes('Drop'), [a.actions, a.mainButtons]);
    check(`${view} #1: the premise, from the plan's What`, a.premise === 'ALPHA-PREMISE is what this is for.', a.premise);
    check(`${view} #1: what it made: the PR and the doc, each a card that opens a tab`,
      JSON.stringify(a.made) === JSON.stringify([['Doc', 'https://claude.ai/artifact/LegacyDoc1', '_blank'], ['PR #42', 'https://github.com/o/r/pull/42', '_blank']]), a.made);
    check(`${view} #1: every line is in the history column (it scrolls), none folded away`, !a.earlier && a.shown > 10, [a.earlier, a.shown]);
    check(`${view} #1: lines sit under day headings`, a.days >= 1, a.days);
    check(`${view} #1: one line is now: the latest step`, a.now.length === 1 && /Checked P2 on sandbox/.test(a.now[0]) && /NOW-WHY/.test(a.now[0]) && /now/.test(a.now[0]), a.now);
    check(`${view} #1: your lines, the worker's and the queue's look different`,
      ['you', 'work', 'queue'].every(k => a.kinds.some(c => c.split(' ').includes(k))), a.kinds);
    check(`${view} #1: failed launches are one line`, a.titles.filter(x => /^Couldn't start/.test(x)).join() === "Couldn't start (2 tries)", a.titles);
    check(`${view} #1: dashboard clicks don't show`, !/DASHBOARD-NOISE/.test(a.histText));
    check(`${view} #1: an old note keeps its whole text for a hover`, /next: share it/.test(a.legacyHover), a.legacyHover);
    check(`${view} #1: no secret reaches the page, raw events included`, !a.html.includes(KEY) && !a.html.includes('sk-or-v1-0123'));
    check(`${view} #1: the plan, the request and the raw events are folded`, a.plan === false && a.request === false && a.raw === false, [a.plan, a.request, a.raw]);
    const opened = await p.evaluate(() => {
      const link = [...document.querySelectorAll('.task-pane .tp-hist a.tl-doc')].find(x => x.textContent === 'Plan');
      if (!link) return 'no Plan link';
      link.click();
      const f = document.getElementById('tl-plan');
      return f.open && f.getClientRects().length > 0;
    });
    check(`${view} #1: the Plan link on its line opens the plan, in Details`, opened === true, opened);

    const b = await win(2);
    check(`${view} #2: a parked task's history ends with your turn`, /wait/.test(b.lastClass) && /Your turn/.test(b.lastText) && !b.lastButtons.length, [b.lastClass, b.lastText.slice(0, 120)]);
    check(`${view} #2: … and the main area is where it stopped, with its buttons`, /PARK-REASON/.test(b.stopped)
      && b.mainButtons.some(x => /^Answer/.test(x)) && b.mainButtons.some(x => /^Approve/.test(x)), [b.stopped.slice(0, 120), b.mainButtons]);
    check(`${view} #2: its wake-up shows in Details, in words, with a way to forget it`,
      /Sam/.test(b.wake) && /WAKE-ABOUT/.test(b.wake) && /at \w{3} \d+ \w{3} \d\d:\d\d/.test(b.wake) && /Forget/.test(b.wake), b.wake);
    check(`${view} #1: no wake-up, no line`, !a.wake, a.wake);
    const c = await win(3);
    check(`${view} #3: a plan to approve: the history ends with your turn, the main area has Approve`, /wait/.test(c.lastClass) && /Your turn/.test(c.lastText)
      && c.mainButtons.some(x => /Approve/.test(x)), [c.lastClass, c.mainButtons]);
    check(`${view} #3: … and the plan is open in Details`, c.plan === true && /PLAN-BODY/.test(c.text), c.plan);
    check(`${view} #3: its premise is the plan's What`, c.premise === 'GAMMA-PREMISE.', c.premise);

    const d = await win(4);
    check(`${view} #4: a finished task ends with Finished and a link to the report`, d.titles[d.titles.length - 1] === 'Finished' && /Report/.test(d.lastText), [d.titles, d.lastText]);
    check(`${view} #4: … and its report is the main area`, /REPORT-BODY-4/.test(d.report), d.report.slice(0, 80));

    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(300);
    await p.evaluate(() => openTask(1)); await p.waitForTimeout(500);
    const wide = await p.evaluate(() => { const b = document.querySelector('dialog.task-pane[open]'); return [b.scrollWidth, b.clientWidth, document.documentElement.scrollWidth, innerWidth]; });
    check(`${view}: on a phone nothing in the pane runs off the side`, wide[0] <= wide[1] + 1 && wide[2] <= wide[3] + 1, wide);
    check(`${view}: no page errors`, !errors.length, errors);

    if (view === '3d') {  // last, since it changes the queue: Approve on the plan's own line approves it
      await p.setViewportSize({ width: 1440, height: 1000 });
      await p.evaluate(() => openTask(3)); await p.waitForTimeout(400);
      const btn = await p.$('.task-pane .tp-main button:has-text("Approve")');
      if (btn) { await btn.click(); await p.waitForTimeout(800); }
      const st = py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); print(c.execute("select status from tasks where id=3").fetchone()[0])`).trim();
      check('3d: Approve in the main area approves the plan', st === 'ready', st);
      await p.evaluate(() => openTask(2)); await p.waitForTimeout(400);
      await p.click('.task-pane .tp-sidetabs [data-side="details"]');
      const forget = await p.$('.task-pane .tp-details .tl-wake button');
      if (forget) { await forget.click(); await p.waitForTimeout(900); }
      const wk = py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); print(c.execute("select wake from tasks where id=2").fetchone()[0])`).trim();
      const after = await p.evaluate(() => (document.querySelector('.task-pane .tp-details .tl-wake') || {}).textContent || '');
      check('3d: Forget removes the wake-up, and the window redraws without it', wk === 'None' && !after, [wk, after]);
    }
    await p.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('timeline ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('timeline ui ok (classic + 3d pane: premise, made cards, every line, now, kinds, your turn, what it needs in the main area, Details folds, plan link, masking, phone)');
