import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// parked_ui.mjs — a parked task says where it stopped, on the dashboard, without asking Varys.
// A throwaway dashboard on its own port with a temporary queue (OPQ_NO_KICK: nothing is launched).
// In both views' task pane (#64): the main area is "Where it stopped" (the park reason, each open step,
// Answer / Approve / Decline-and-close) and the history ends with your turn; in Details the report so far comes
// before the old plan, which is folded away; a plan that's waiting for approval opens unfolded. The "Needs you" card leads with the park reason
// (not a step that hides it) and lists the steps under it; a reason that only repeats the steps
// (q done with open steps) isn't shown twice. The Parked card / hover tip says what it waits on,
// not the stale last progress note. Answer works on a parked question.
//
//   node tests/parked_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'parked-ui-'));
const PORT = 8797;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

q('add', 'alpha: a question and a stale step');   // #1
q('add', 'beta: one step to approve');             // #2  parked by q done: the reason only lists the step
q('add', 'gamma: a question only');                // #3
q('add', 'delta: a plan to approve');              // #4
const plan = join(T, 'plan.md'), plan4 = join(T, 'plan4.md');
writeFileSync(plan, '# Plan v4\n\nOLD-PLAN-BODY: three phases.\n' + '- a step of the old plan\n'.repeat(120));
writeFileSync(plan4, '# Plan\n\nDELTA-PLAN: read this before approving.\n');
const now = Date.now() / 1000;
py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)})
c.execute("update tasks set status='parked', plan_path=?, plan_summary='PLAN-SUMMARY: three phases', progress='STALE-PROGRESS: replay running', progress_at=?, park_reason='PARK-REASON: test it on sandbox, then tell me (a) promote or (b) fix.', report='REPORT-BODY: all three phases are on sandbox.', finished_at=? where id=1", (${JSON.stringify(plan)}, ${now} - 64000, ${now} - 3600))
c.execute("update tasks set status='parked', park_reason='Waiting on the operator to approve:\\n- send: SEND-STEP: DM Alex the draft', report='BETA-REPORT', finished_at=? where id=2", (${now} - 1800,))
c.execute("update tasks set status='parked', park_reason='QUESTION-ONLY: which branch should it go to?', finished_at=? where id=3", (${now} - 900,))
c.execute("update tasks set status='plan_ready', plan_path=?, plan_summary='DELTA-SUMMARY' where id=4", (${JSON.stringify(plan4)},))
for tid, cat, act in ((1, 'operator-only', 'operator-only: STALE-NEED: put a current key in .env'), (2, 'send', 'SEND-STEP: DM Alex the draft')):
    c.execute("insert into needs(task_id, session, category, action, created_at) values (?,?,?,?,?)", (tid, 'q', cat, act, ${now} - 4000))
c.commit()`);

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
    const win = (id) => p.evaluate(async (id) => {
      await openTask(id); await new Promise(r => setTimeout(r, 300));
      const body = document.querySelector('dialog.task-pane[open]'), det = body.querySelector('.tp-details'), main = body.querySelector('.tp-main');
      const kids = [...det.children];
      const at = (sel) => { const el = det.querySelector(sel); return el ? kids.findIndex(k => k === el || k.contains(el)) : -1; };
      const st = main.querySelector('.cd-stack'), fold = det.querySelector('details.plan-fold');  // #134: where it stopped, as cards
      const firstPlan = [...body.querySelectorAll('h4')].find(x => /^Plan/.test(x.textContent));
      const lastLi = [...body.querySelectorAll('.tp-hist .tl > ol')].pop();
      return {
        stopped: st ? st.textContent : '',
        endsYourTurn: !!(lastLi && lastLi.lastElementChild && lastLi.lastElementChild.matches('li.wait') && /Your turn/.test(lastLi.lastElementChild.textContent)),
        steps: st ? [...st.querySelectorAll('.cd-need')].map(x => x.textContent) : [],
        buttons: st ? [...st.querySelectorAll('button')].map(b => b.textContent) : [],
        reportAt: at('#tl-report'),
        foldAt: at('details.plan-fold'), foldOpen: fold ? fold.open : null, foldText: fold ? fold.textContent : '',
        planHeadOutside: !!firstPlan && !(fold && fold.contains(firstPlan)),
        mainText: main.textContent,
        text: body.textContent,
      };
    }, id);

    const a = await win(1);
    check(`${view} #1: the main area is where it stopped; the history ends with your turn`, !!a.stopped && a.endsYourTurn, [a.stopped.slice(0, 80), a.endsYourTurn]);
    check(`${view} #1: it says why it stopped`, /PARK-REASON/.test(a.stopped), a.stopped.slice(0, 200));
    check(`${view} #1: it lists the open step`, a.steps.length === 1 && /STALE-NEED/.test(a.steps[0]), a.steps);
    check(`${view} #1: a step that repeats its kind doesn't repeat it`, ((a.steps[0] || '').match(/operator-only/gi) || []).length <= 1, a.steps);
    check(`${view} #1: a question with a step can be answered`, a.buttons.some(b => /^Answer/.test(b)), a.buttons);
    check(`${view} #1: … or the step approved`, a.buttons.some(b => /^Approve/.test(b)), a.buttons);
    check(`${view} #1: Decline says it closes the task`, a.buttons.some(b => /Decline/.test(b) && /close/i.test(b)), a.buttons);
    check(`${view} #1: in Details, the report so far comes before the plan`, a.reportAt >= 0 && a.foldAt > a.reportAt, [a.reportAt, a.foldAt]);
    check(`${view} #1: the old plan is folded away`, a.foldOpen === false && /OLD-PLAN-BODY/.test(a.foldText) && /PLAN-SUMMARY/.test(a.foldText), [a.foldOpen, a.foldText.slice(0, 80)]);
    check(`${view} #1: no plan heading outside the fold`, !a.planHeadOutside);
    check(`${view} #1: what it needs doesn't lead with the stale progress note`, !/STALE-PROGRESS/.test(a.mainText), a.mainText.slice(0, 120));

    const b = await win(2);
    check(`${view} #2: a step-only park lists the step once`, (b.stopped.match(/SEND-STEP/g) || []).length === 1, b.stopped);
    check(`${view} #2: Approve (a send says Send), no Answer`, b.buttons.some(x => /^(Approve|Send)/.test(x)) && !b.buttons.some(x => /^Answer/.test(x)), b.buttons);

    const c = await win(3);
    check(`${view} #3: a question shows its question`, /QUESTION-ONLY/.test(c.stopped) && !c.steps.length, c.stopped);
    check(`${view} #3: Answer, no Approve`, c.buttons.some(x => /^Answer/.test(x)) && !c.buttons.some(x => /^Approve/.test(x)), c.buttons);

    const d = await win(4);
    check(`${view} #4: a plan to approve isn't folded`, /DELTA-PLAN/.test(d.text) && d.foldOpen !== false && !d.stopped, [d.foldOpen, d.stopped]);

    await p.keyboard.press('Escape'); await p.waitForTimeout(300);

    // #43: Needs you is one row per task: the ask on the row, the reason and the steps behind a tap (#132: behind its button)
    await p.click('#side-btns [data-side="needs"]'); await p.waitForSelector('#needs > .nd');
    const cards = await p.evaluate(() => [...document.querySelectorAll('#needs > .nd')].map(n => ({  // #134: the drawer is the card; the old words fold in it
      text: n.textContent, ask: (n.querySelector('.nd-ask') || {}).textContent || '', lead: (n.querySelector('.cd-question .cd-fold .md') || {}).textContent || '',
      buttons: [...n.querySelectorAll('button')].map(b => b.textContent) })));
    const c1 = cards.find(x => /alpha/.test(x.text)) || {}, c2 = cards.find(x => /beta/.test(x.text)) || {};
    check(`${view}: the Needs row's ask is the park reason`, /PARK-REASON/.test(c1.ask || ''), c1.ask);
    check(`${view}: … its details lead with the reason`, /^PARK-REASON/.test(c1.lead || ''), c1.lead);
    check(`${view}: … and still list the step`, /STALE-NEED/.test(c1.text || ''), c1.text);
    check(`${view}: … and it can be answered`, (c1.buttons || []).some(x => /^Answer/.test(x)), c1.buttons);
    check(`${view}: a step-only row asks the step once`, ((c2.ask || '').match(/SEND-STEP/g) || []).length === 1, c2.ask);
    await p.keyboard.press('Escape'); await p.waitForTimeout(300);

    if (view === 'classic') {
      const lane = await p.evaluate(() => { const c = [...document.querySelectorAll('#board .card')].find(x => /alpha/.test(x.textContent)); return c ? c.textContent : ''; });
      check('classic: the Parked card says what it waits on', /PARK-REASON/.test(lane), lane);
      check('classic: … not the stale progress note', !/STALE-PROGRESS/.test(lane), lane);
    } else {
      const tip = await p.evaluate(() => { hover({ target: document.querySelector('[data-id="1"]') }); return document.getElementById('tip').textContent; });
      check('3d: the hover tip says what it waits on', /PARK-REASON/.test(tip) && !/STALE-PROGRESS/.test(tip), tip);
    }

    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(300);
    await p.evaluate(() => openTask(1)); await p.waitForTimeout(500);
    const wide = await p.evaluate(() => { const b = document.querySelector('dialog.task-pane[open]'); return [b.scrollWidth, b.clientWidth, document.documentElement.scrollWidth, innerWidth]; });
    check(`${view}: on a phone nothing in the pane runs off the side`, wide[0] <= wide[1] + 1 && wide[2] <= wide[3] + 1, wide);
    check(`${view}: no page errors`, !errors.length, errors);

    if (view === '3d') {  // last, since it changes the queue: answering #3 from its window resumes it
      p.on('dialog', dl => dl.accept('ANSWER-TEXT: main'));
      await p.setViewportSize({ width: 1440, height: 1000 });
      await p.evaluate(() => openTask(3)); await p.waitForTimeout(400);
      const ans = await p.$('.task-pane .tp-main .cd-stack button:has-text("Answer")');
      if (ans) { await ans.click(); await p.waitForTimeout(800); }
      const row = py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); r=c.execute("select status, resume_prompt from tasks where id=3").fetchone(); print(r[0], '|', r[1])`);
      check('3d: Answer resumes the task with the answer', /^ready \|.*ANSWER-TEXT: main/s.test(row), row);
    }
    await p.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('parked ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('parked ui ok (classic + 3d: where it stopped at the end of the timeline, steps, answer/approve/decline, plan folded, needs card, lane card, tip, phone, answer)');
