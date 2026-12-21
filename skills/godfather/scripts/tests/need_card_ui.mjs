import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// need_card_ui.mjs — #134: a step that needs the operator is a card by its kind, in both views: the ask, the risk and
// the undo on one line, "Approve after …", what yes does, evidence as chips, the buttons, and the command and the
// details one tap away (the command with Copy). A production need written as 300 words (the sample's need 371) is a
// card of about 60 words. Two steps on a task share one Approve. A need from before #134 shows its words folded. The
// Needs you drawer is the same card. A throwaway dashboard on its own port, filled by cards_sample.py through q.
//
//   node tests/need_card_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'need-card-ui-'));
const PORT = 8821;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\nDONE_APPROVAL=off\n`);  // #374: these test the finished-task flow as it was
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };
const words = (s) => String(s || '').trim().split(/\s+/).filter(Boolean).length;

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
    const pane = (id) => p.evaluate(async (id) => {
      await openTask(id); await new Promise(r => setTimeout(r, 400));
      const main = document.querySelector('dialog.task-pane[open] .tp-main');
      return [...main.querySelectorAll('.cd-need')].map(c => {
        const fold = c.querySelector('.cd-fold');
        const shown = [...c.children].filter(x => !x.matches('.cd-fold, .cd-btns')).map(x => x.innerText).join(' ');
        return { kind: c.dataset.kind, badge: (c.querySelector('.cd-kb') || {}).textContent, ask: (c.querySelector('.cd-ask') || {}).textContent,
          rl: (c.querySelector('.cd-rl') || {}).innerText || '', risk: (c.querySelector('.cd-rk') || {}).textContent || '',
          after: (c.querySelector('.cd-after') || {}).innerText || '', covered: (c.querySelector('.cd-cover') || {}).innerText || '', yes: (c.querySelector('.cd-yes') || {}).innerText || '',
          quote: (c.querySelector('.cd-quote') || {}).innerText || '', chips: [...c.querySelectorAll('.cd-chips .cd-ch')].map(x => x.textContent),
          buttons: [...c.querySelectorAll('.cd-btns button')].map(b => b.textContent), shown,
          fold: fold ? fold.querySelector('summary').textContent : '', foldText: fold ? fold.textContent : '',
          cmd: fold && fold.querySelector('.cd-cmd pre') ? fold.querySelector('.cd-cmd pre').textContent : '',
          copy: !!(fold && fold.querySelector('.cd-cmd button')) };
      }).concat([{ group: [...main.querySelectorAll('.cd-group > .cd-btns button')].map(b => b.textContent), stopped: !!main.querySelector('.stopped'),
        mainText: main.innerText }]);
    }, id);

    const one = await pane(1), a = one[0], g1 = one[one.length - 1];
    check(`${view} #1: a production card`, a.kind === 'production' && /production/i.test(a.badge) && a.ask === 'Switch every reviewer to rubric v6 and the annex?', a);
    check(`${view} #1: risk, who it reaches and the undo on one line`, a.risk.toLowerCase() === 'wide' && /610 reviewer accounts/.test(a.rl) && /undo/.test(a.rl) && /one command/.test(a.rl), a.rl);
    check(`${view} #1: approve after, said on its own`, /Approve after/.test(a.after) && /program lead's OK/.test(a.after), a.after);
    check(`${view} #1: what yes does`, /^Yes:/.test(a.yes) && /v6/.test(a.yes), a.yes);
    check(`${view} #1: the evidence as chips`, a.chips.length === 3 && a.chips.includes('dry run 14 Nov'), a.chips);
    check(`${view} #1: Approve, Change…, Decline (it closes the task, and says so)`, JSON.stringify(a.buttons) === JSON.stringify(['Approve', 'Change…', 'Decline and close the task']), a.buttons);
    check(`${view} #1: about 60 words on the card, not the 300 of its details`, words(a.shown) <= 70, [words(a.shown), a.shown]);
    check(`${view} #1: the command and full detail are folded, with their length`, /Command and full detail · \d+ words/.test(a.fold), a.fold);
    check(`${view} #1: … the command with Copy`, /set_reviewer_switches\.js --apply/.test(a.cmd) && a.copy, a.cmd);
    check(`${view} #1: no "Where it stopped" wall`, !g1.stopped && !/Dry run done 14 Nov\. Who flips/.test(g1.mainText), g1.mainText.slice(0, 200));
    // the details file, read when the fold opens
    const det = await p.evaluate(async () => {
      const f = document.querySelector('dialog.task-pane[open] .tp-main .cd-need .cd-fold'); f.open = true;
      await new Promise(r => setTimeout(r, 600)); return f.innerText; });
    check(`${view} #1: opening the fold reads the details file, drawn as Markdown`, /Rollout notes/.test(det) && /every switch is read when a visit starts/.test(det), det.slice(0, 200));

    const two = await pane(2), g2 = two[two.length - 1];
    check(`${view} #2: a data write and a send, one card each`, two[0].kind === 'data' && two[1].kind === 'send', two.map(x => x.kind));
    check(`${view} #2: the send shows who it goes to and the draft in full`, /the program lead, Slack DM/.test(two[1].rl) && /4 observation steps/.test(two[1].quote), two[1]);
    check(`${view} #2: two steps share one row of buttons, "Approve all 2"`, !two[0].buttons.length && g2.group[0] === 'Approve all 2', [two[0].buttons, g2.group]);
    check(`${view} #2: a covered step says Varys can approve, with his words and where they are from`, /Varys can approve/.test(two[0].covered) && /his words: .Varys approves the lesson-list load/.test(two[0].covered) && /brief, 12 Nov/.test(two[0].covered) && !two[1].covered, [two[0].covered, two[1].covered]);
    check(`${view} #2: a PR in the evidence is a PR chip`, two[0].chips.includes('#4790'), two[0].chips);

    const three = await pane(3);
    check(`${view} #3: a credential says what it can do and where it goes`, three[0].kind === 'credential' && /can\s+read logs only/.test(three[0].rl) && /goes in\s+monitors\.env/.test(three[0].rl), three[0].rl);
    check(`${view} #3: a delete says what goes and whether it comes back`, three[1].kind === 'delete' && /what goes/.test(three[1].rl) && /comes back\?/.test(three[1].rl), three[1].rl);

    const old = await pane(7);
    const on = old.find(x => x.kind === 'production');
    check(`${view} #7: a need from before #134 keeps its words, folded`, on && on.ask === 'A step only you can approve' && /As it was written · \d+ words/.test(on.fold) && /Who flips/.test(on.foldText), on);
    check(`${view} #7: … so the card itself stays short`, on && words(on.shown) <= 15, on && on.shown);

    await p.keyboard.press('Escape'); await p.waitForTimeout(300);
    // Needs you: the drawer is the card (#132: the list opens from its button)
    await p.click('#side-btns [data-side="needs"]'); await p.waitForSelector('#needs > .nd');
    const drawer = await p.evaluate(async () => {
      const row = document.querySelector('#needs .nd[data-task="1"] .nd-main'); if (!row) return null;
      row.click(); await new Promise(r => setTimeout(r, 200));
      const d = document.querySelector('#needs .nd[data-task="1"] .nd-drawer');
      return { cards: d.querySelectorAll('.cd-need').length, facts: !!d.querySelector('.nd-facts'), after: (d.querySelector('.cd-after') || {}).textContent || '',
        open: (d.querySelector('button.ghost') || {}).textContent || '' };
    });
    check(`${view}: Needs you's drawer is the need card`, drawer && drawer.cards === 1 && !drawer.facts && /program lead/.test(drawer.after), drawer);
    check(`${view}: … with Open the task`, drawer && drawer.open === 'Open the task', drawer);
    await p.keyboard.press('Escape'); await p.waitForTimeout(200);

    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(300);
    await p.evaluate(() => openTask(1)); await p.waitForTimeout(500);
    const wide = await p.evaluate(() => { const b = document.querySelector('dialog.task-pane[open]'); return [b.scrollWidth, b.clientWidth, document.documentElement.scrollWidth, innerWidth]; });
    check(`${view}: on a phone the card fits`, wide[0] <= wide[1] + 1 && wide[2] <= wide[3] + 1, wide);
    await p.keyboard.press('Escape');
    if (view === '3d') {  // last, since it changes the queue: Approve on the card approves the task's step
      await p.setViewportSize({ width: 1440, height: 1000 });
      await p.evaluate(() => openTask(9)); await p.waitForTimeout(500);
      await p.click('dialog.task-pane[open] .tp-main .cd-need .cd-btns button:has-text("Approve")'); await p.waitForTimeout(900);
      const st = py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); print(c.execute("select status from tasks where id=9").fetchone()[0], c.execute("select status from needs where task_id=9").fetchone()[0])`).trim();
      check('3d: Approve on the card approves the step', st === 'ready approved', st);
    }
    check(`${view}: no page errors`, !errors.length, errors);
    await p.close();
  }
} catch (e) {
  fails.push('crashed: ' + (e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL need_card_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('need_card_ui: ok');
