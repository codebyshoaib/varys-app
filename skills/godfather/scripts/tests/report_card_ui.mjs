import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// report_card_ui.mjs — #134: a finished task's report is a card, in both views: the outcome, where it is on the
// workspace's stages, at most three changes, what's worth knowing, follow-ups to queue (the operator's tap is the add),
// the evidence as chips, and the full report one tap away, drawn as Markdown. A report from before #134: its first line,
// the rest folded. Finished rows show the card's outcome and the stage track. A parked question's answers are buttons
// (the first is the recommendation) and one tap answers; a plan is a card with its needs as chips.
//
//   node tests/report_card_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'report-card-ui-'));
const PORT = 8822;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\nDONE_APPROVAL=off\n`);  // #374: these test the finished-task flow as it was
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };
const sql = (q) => py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); print(*[" | ".join(map(str, r)) for r in c.execute(${JSON.stringify(q)})], sep="\\n")`).trim();

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/task/1`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  for (const [view, path] of [['classic', '/text'], ['3d', '/3d']]) {
    py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); c.execute("update tasks set seen_at=NULL"); c.commit()`);
    const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    p.on('dialog', d => d.accept());
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(1500);
    // Finished rows (before any task is opened: opening one marks it seen): the card's outcome and the stage track
    await p.click('#side-btns [data-side="finished"]'); await p.waitForSelector('#away .aw');  // #132: Finished opens from its button
    const aw = await p.evaluate(() => { const r = document.querySelector('#away .aw[data-task="6"]');
      return r && { oc: (r.querySelector('.oc') || {}).textContent, trk: [...r.querySelectorAll('.cd-trk span.on')].map(s => s.textContent) }; });
    check(`${view}: a Finished row shows the card's outcome and where`, aw && aw.oc === 'Monitors and a Home page are built; your monitors wait on keys'
      && JSON.stringify(aw.trk) === JSON.stringify(['sandbox', 'staging']), aw);
    await p.keyboard.press('Escape'); await p.waitForTimeout(200);
    const report = (id) => p.evaluate(async (id) => {
      await openTask(id); await new Promise(r => setTimeout(r, 400));
      const c = document.querySelector('dialog.task-pane[open] .tp-main .cd-report');
      if (!c) return null;
      const lab = (txt) => [...c.querySelectorAll('.cd-lbl, .cd-wk > b')].find(x => x.textContent === txt);
      const fold = c.querySelector('.cd-fold');
      return { outcome: (c.querySelector('.cd-oc') || {}).textContent, stages: [...c.querySelectorAll('.cd-trk span')].map(s => s.textContent + (s.classList.contains('on') ? '*' : '')),
        changed: lab('What changed') ? [...lab('What changed').parentElement.querySelectorAll('li')].map(x => x.textContent) : [],
        note: c.querySelector('.cd-wk') ? [...c.querySelectorAll('.cd-wk li')].map(x => x.textContent) : [],
        chips: [...c.querySelectorAll('.cd-chips .cd-ch')].map(x => x.className.replace('cd-ch', '').trim() + ':' + x.textContent),
        next: [...c.querySelectorAll('.cd-btns button')].map(b => b.textContent),
        fold: fold ? fold.querySelector('summary').textContent : '', old: c.classList.contains('cd-old') };
    }, id);

    const r6 = await report(6);
    check(`${view} #6: the outcome leads`, r6 && r6.outcome === 'Monitors and a Home page are built; your monitors wait on keys', r6);
    check(`${view} #6: where, on the workspace's stages`, r6 && JSON.stringify(r6.stages) === JSON.stringify(['sandbox*', 'staging*', 'production']), r6 && r6.stages);
    check(`${view} #6: three changes`, r6 && r6.changed.length === 3, r6 && r6.changed);
    check(`${view} #6: worth knowing, on its own`, r6 && r6.note.length === 2 && /stopped the live dashboard/.test(r6.note[0]), r6 && r6.note);
    check(`${view} #6: evidence as chips: a check, a warning, a page, a PR`, r6 && r6.chips.includes('ok:unit 41/41') && r6.chips.includes('warn:browser 28/29, same as main')
      && r6.chips.includes('pg:Home mockups') && r6.chips.includes('pr:#4851'), r6 && r6.chips);
    check(`${view} #6: a follow-up to queue`, r6 && r6.next.includes('Queue “Retire the old feedback watcher”'), r6 && r6.next);
    check(`${view} #6: the full report one tap away, with its length`, r6 && /Full report · \d+ words/.test(r6.fold), r6 && r6.fold);
    const md = await p.evaluate(async () => { const f = document.querySelector('dialog.task-pane[open] .cd-report .cd-fold'); f.open = true;
      await new Promise(r => setTimeout(r, 100)); return [!!f.querySelector('.md h3'), f.textContent.includes('unit 41/41')]; });
    check(`${view} #6: … drawn as Markdown`, md[0] && md[1], md);

    const r8 = await report(8);
    check(`${view} #8: a report from before #134: its first line, the rest folded`, r8 && r8.old && /^LIVE ON PRODUCTION\. Plan #16/.test(r8.outcome)
      && r8.outcome.split(/\s+/).length <= 17 && /Full report · \d+ words/.test(r8.fold), r8);

    const r1 = await report(1);
    check(`${view} #1: done except a step: the report card under the need`, r1 && /The switch is ready/.test(r1.outcome) && JSON.stringify(r1.stages) === JSON.stringify(['sandbox', 'staging*', 'production']), r1);

    // a parked question: its answers are buttons
    const qc = await p.evaluate(async () => {
      await openTask(4); await new Promise(r => setTimeout(r, 400));
      const c = document.querySelector('dialog.task-pane[open] .tp-main .cd-question');
      return c && { ask: c.querySelector('.cd-ask').textContent, why: (c.querySelector('.cd-why') || {}).textContent || '',
        opts: [...c.querySelectorAll('button.cd-opt')].map(b => b.textContent + (b.classList.contains('r') ? '*' : '')),
        buttons: [...c.querySelectorAll('.cd-btns button')].map(b => b.textContent), fold: (c.querySelector('.cd-fold summary') || {}).textContent || '',
        chips: [...c.querySelectorAll('.cd-ch')].map(x => x.textContent) };
    });
    check(`${view} #4: the question card asks it in a line, with why`, qc && qc.ask === 'Send the lead a note that the manual matches?' && /I fixed the manual/.test(qc.why), qc);
    check(`${view} #4: each answer is a button, the first recommended`, qc && JSON.stringify(qc.opts) === JSON.stringify(['Send the note*', 'Skip it, close the task', 'Wait for their review first']), qc && qc.opts);
    check(`${view} #4: Other… for a typed answer`, qc && qc.buttons.includes('Other…'), qc && qc.buttons);
    check(`${view} #4: the full context one tap away`, qc && /Full context · \d+ words/.test(qc.fold), qc && qc.fold);

    // a plan
    const pc = await p.evaluate(async () => {
      await openTask(5); await new Promise(r => setTimeout(r, 400));
      const c = document.querySelector('dialog.task-pane[open] .tp-main .cd-plan');
      return c && { what: c.querySelector('.cd-ask').textContent, why: (c.querySelector('.cd-yes') || {}).textContent || '',
        chips: [...c.querySelectorAll('.cd-ch')].map(x => x.textContent), buttons: [...c.querySelectorAll('.cd-btns button')].map(b => b.textContent) };
    });
    check(`${view} #5: the plan card: what, why, what it needs from you`, pc && /count buttons/.test(pc.what) && /^Why:/.test(pc.why)
      && pc.chips.includes('pick A, B or C') && pc.chips.includes('merge after 0.4.0'), pc);
    check(`${view} #5: … its size and mockups, and the buttons`, pc && pc.chips.includes('size L') && pc.chips.includes('mockups')
      && JSON.stringify(pc.buttons) === JSON.stringify(['Approve', 'Change…', 'Read the plan', 'Decline']), pc);
    await p.keyboard.press('Escape'); await p.waitForTimeout(300);

    // Needs you: a question's answers are buttons in its drawer too
    await p.click('#side-btns [data-side="needs"]'); await p.waitForSelector('#needs > .nd');
    const nq = await p.evaluate(async () => { const row = document.querySelector('#needs .nd[data-task="4"] .nd-main'); if (!row) return null;
      row.click(); await new Promise(r => setTimeout(r, 200));
      return [...document.querySelectorAll('#needs .nd[data-task="4"] .nd-drawer button.cd-opt')].map(b => b.textContent); });
    check(`${view}: Needs you's question has its answers as buttons`, nq && nq.length === 3, nq);
    await p.keyboard.press('Escape'); await p.waitForTimeout(200);
    check(`${view}: no page errors`, !errors.length, errors);

    if (view === 'classic') {  // Queue it: the operator's tap adds the follow-up, in the same workspace
      await p.evaluate(() => openTask(6)); await p.waitForTimeout(500);
      await p.click('dialog.task-pane[open] .cd-report button:has-text("Queue “Retire")'); await p.waitForTimeout(900);
      const t = sql("select title, workspace, source from tasks where title like 'Retire the old feedback watcher%'");
      check('classic: Queue … adds the follow-up as a task', /^Retire the old feedback watcher \(follow-up of #6\) \| 1 \| /.test(t), t);
      await p.keyboard.press('Escape');
    } else {  // one tap answers a question
      await p.evaluate(() => openTask(4)); await p.waitForTimeout(500);
      await p.click('dialog.task-pane[open] .cd-question button:has-text("Skip it, close the task")'); await p.waitForTimeout(900);
      const t = sql('select status, resume_prompt from tasks where id=4');
      check('3d: one tap on an answer answers the question', /^ready \| .*Skip it, close the task/s.test(t), t);
    }
    await p.close();
  }
} catch (e) {
  fails.push('crashed: ' + (e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL report_card_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('report_card_ui: ok');
