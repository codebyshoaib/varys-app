import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// side_buttons_ui.mjs — #132 on a throwaway dashboard, both views, at the desk. The side's three lists (While you
// were away, Needs you, Misses) are one row of buttons with counts:
//   Needs you N      the decisions; opens the same rows and buttons as before
//   Finished N new   finished work not seen yet (the tab title keeps the count); closing the list marks every task it
//                    showed seen, with a 10 s Undo; ✓ marks one
//   Problems N       only while something is going on that isn't already a wait in Needs you (/api/misses' problems)
// A button opens its list over the 3D side (its drawer, under the buttons) or as a dialog (classic); the button again,
// Close or Esc shuts it. In the 3D view a lane's list taking the drawer counts as closing Finished.
//
//   node tests/side_buttons_ui.mjs        PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'side-ui-'));
const PORT = 8803;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\nDONE_APPROVAL=off\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const q = (args, extra) => execFileSync('python3', [join(S, 'q'), ...args], { env: { ...env, ...(extra || {}) }, encoding: 'utf8' });
const W = (id) => ({ OPQ_ROLE: 'worker', OPQ_TASK: String(id), OPQ_SESSION: `q${id}-x` });
const GFR = { OPQ_ROLE: 'godfather', OPQ_SESSION: 'godfather' };
const py = (code) => execFileSync('python3', ['-c', `import sqlite3,time,json; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); ${code}; c.commit()`], { encoding: 'utf8' }).trim();
const maxId = () => Number(py(`print(c.execute('select max(id) from tasks').fetchone()[0])`));
const add = (title, ...flags) => { q(['add', title, ...flags]); return maxId(); };
const seenAt = (id) => py(`print(c.execute('select seen_at from tasks where id=${id}').fetchone()[0])`);
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };

// ── the queue: two questions and a plan wait on the operator, a loose need too; three finished, one dropped ──
const ask1 = add('Pick the export format', '--go');
q(['park', String(ask1), 'CSV or XLSX?', '--ask', 'CSV or XLSX for the export?', '--option', 'CSV', '--option', 'XLSX'], W(ask1));  // #134: answers as buttons
const ask2 = add('Name the new page', '--go');
q(['park', String(ask2), 'Which name?', '--ask', 'Which name for the page?', '--open'], W(ask2));
const plan = add('Tidy the settings page');
py(`c.execute("update tasks set status='plan_ready', plan_summary='three sections', size='S' where id=${plan}")`);
py(`c.execute("insert into needs(task_id, session, category, action, created_at) values (NULL, 'godfather', 'send', 'post the summary', ?)", (time.time() - 600,))`);
const fins = [];
for (const [title, rep] of [['Speed up the build', 'Build 40% faster.'], ['Fix the login timeout', 'Fixed; tests added.'], ['Audit the logs', 'Two errors filed.']]) {
  const t = add(title, '--go'); q(['done', String(t), '--outcome', rep, '--report', rep], W(t)); fins.push(t);
}
const gone = add('Old idea', '--go');
q(['drop', String(gone), 'superseded'], GFR);
const shown = [...fins, gone];
const reset = () => py(`c.execute("update tasks set seen_at=NULL where id in (${shown.join(',')})"); c.execute("update needs set status='declined' where task_id=${gone} and status='open'")`);

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
const api = async (path) => (await (await fetch(`http://localhost:${PORT}${path}`)).json());
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  for (const view of ['classic', '3d']) {
    reset();
    const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    p.setDefaultTimeout(8000);
    const errors = []; p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`http://localhost:${PORT}/${view === '3d' ? '3d' : 'text'}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await p.waitForTimeout(2500);
    const reload = () => p.evaluate(() => (typeof load === 'function' ? load(true) : (needsSig = '', loadState())));
    const B = (k) => `#side-btns [data-side="${k}"]`;
    const count = (k) => p.$eval(`${B(k)} b`, b => b.textContent).catch(() => '');
    const expanded = () => p.$$eval('#side-btns .gf-sb', bs => bs.map(b => b.getAttribute('aria-expanded')));
    const listOpen = (sel) => p.isVisible(sel);

    // ── the buttons and their counts ──
    const st = await api('/api/state');
    check(`${view}: the side is the buttons, no lists`, await p.$('#needs') === null && await p.$('#away') === null && await p.$('#misses') === null);
    check(`${view}: Needs you counts the decisions`, await count('needs') === String(st.needs_view.rows.length) && st.needs_view.rows.length === 4, [await count('needs'), st.needs_view.rows.length]);
    check(`${view}: … in the "needs you" colour`, await p.$eval(B('needs'), b => b.classList.contains('you')));
    check(`${view}: Finished counts what's new`, await count('finished') === '3 new', await count('finished'));
    check(`${view}: … and so does the tab`, (await p.title()).startsWith('(3) '), await p.title());
    const m = await api('/api/misses?since=1d');
    check(`${view}: only waits on you are going on (the loose need)`, m.misses.some(x => x.live && x.kind === 'loose-need') && m.problems.length === 0, m.misses.map(x => [x.kind, x.live]));
    check(`${view}: … so Problems doesn't show`, !(await p.isVisible(B('problems'))));

    // ── Needs you: the button opens and shuts it; so do Close and Esc ──
    await p.click(B('needs'));
    check(`${view}: Needs you opens its list`, await until(() => listOpen('#needs .nd')), await p.$$eval('#needs .nd', x => x.length).catch(() => 0));
    check(`${view}: … one row per decision`, (await p.$$eval('#needs > .nd', x => x.length)) === 4);
    check(`${view}: … the button says it is open`, JSON.stringify(await expanded()) === '["true","false","false"]', await expanded());
    if (view === '3d') {
      check('3d: the list slides over the chat, under the buttons', await p.evaluate(() => {
        const d = document.getElementById('drawer').getBoundingClientRect(), s = document.getElementById('side-btns').getBoundingClientRect();
        return d.top >= s.bottom - 1 && d.height > 300; }));
      await p.click(B('needs'));  // the button again
    } else {
      await p.click('dialog.gf-sl-dlg .hd button');  // Close
    }
    check(`${view}: the button again / Close shuts it`, await until(async () => !(await listOpen('#needs'))));
    check(`${view}: … and says so`, JSON.stringify(await expanded()) === '["false","false","false"]', await expanded());
    await p.click(B('needs')); await p.waitForSelector('#needs .nd');
    await p.keyboard.press('Escape');
    check(`${view}: Esc shuts it`, await until(async () => !(await listOpen('#needs'))));

    // ── Finished: ✓ marks one; closing the list marks the rest it showed, with an Undo ──
    await p.click(B('finished'));
    await p.waitForSelector('#away .aw');
    const rows = await p.$$eval('#away .aw:not(.seen)', els => els.map(e => [Number(e.dataset.task), !!e.querySelector('.aw-tick')]));
    check(`${view}: Finished lists the new work, newest first, each with ✓`, JSON.stringify(rows) === JSON.stringify(fins.slice().reverse().map(i => [i, true])), rows);
    check(`${view}: … says closing marks them seen`, /Closing this list marks these seen/.test(await p.textContent('.gf-sl-hint')));
    check(`${view}: … and mentions the dropped one`, new RegExp(`dropped \\(#${gone}\\)`).test(await p.textContent('#away .aw-also')));
    await p.click(`#away .aw[data-task="${fins[0]}"] .aw-tick`);
    check(`${view}: ✓ marks that one seen`, await until(() => seenAt(fins[0]) !== 'None'), seenAt(fins[0]));
    check(`${view}: … only that one`, [fins[1], fins[2], gone].every(i => seenAt(i) === 'None'));
    check(`${view}: … it moves under Seen lately, the count follows`, await until(async () => (await p.$(`#away .aw.seen[data-task="${fins[0]}"]`)) && await count('finished') === '2 new'),
      await count('finished'));
    if (view === '3d') await p.click('#drawer-close'); else await p.keyboard.press('Escape');
    check(`${view}: closing it marks everything it showed seen`, await until(() => [fins[1], fins[2], gone].every(i => seenAt(i) !== 'None')), shown.map(seenAt));
    check(`${view}: … the count goes, from the tab too`, await until(async () => await count('finished') === '' && !(await p.title()).startsWith('(')), [await count('finished'), await p.title()]);
    check(`${view}: … with an Undo`, await until(() => p.isVisible('.gf-undo')) && /Marked 3 seen/.test(await p.textContent('.gf-undo')), await p.textContent('.gf-undo').catch(() => ''));
    await p.click('.gf-undo button');
    check(`${view}: Undo brings back what closing marked, not the ✓`, await until(() => [fins[1], fins[2], gone].every(i => seenAt(i) === 'None')) && seenAt(fins[0]) !== 'None',
      shown.map(seenAt));
    check(`${view}: … and the count`, await until(async () => await count('finished') === '2 new'), await count('finished'));
    if (view === '3d') {
      // a lane's list taking the drawer closes Finished: what it showed is seen
      await p.click(B('finished')); await p.waitForSelector('#away .aw');
      await p.evaluate(() => openLane('parked'));
      check('3d: a lane\'s list in the drawer counts as closing Finished', await until(() => [fins[1], fins[2], gone].every(i => seenAt(i) !== 'None')), shown.map(seenAt));
      check('3d: … the lane is shown, no button open', /Parked/.test(await p.textContent('#drawer-title')) && JSON.stringify(await expanded()) === '["false","false","false"]',
        [await p.textContent('#drawer-title'), await expanded()]);
      await p.keyboard.press('Escape');
      check('3d: Esc shuts the lane\'s list', await until(async () => !(await p.isVisible('#drawer'))));
    }

    // ── Problems: shows while something is going on that Needs you doesn't show ──
    py(`c.execute("insert into needs(task_id, session, category, action, created_at) values (${gone}, 'q${gone}-x', 'production', 'deploy the old idea', ?)", (time.time() - 3600,))`);
    await p.evaluate(() => sideUI.load(true));
    const m2 = await api('/api/misses?since=1d');
    check(`${view}: an open step on a dropped task is a problem`, m2.problems.length === 1 && m2.problems[0].kind === 'orphan-need', m2.problems);
    check(`${view}: … Problems shows, red, with its count`, await until(() => p.isVisible(B('problems'))) && await count('problems') === '1'
      && await p.$eval(B('problems'), b => b.classList.contains('bad')), await count('problems'));
    await p.click(B('problems'));
    await p.waitForSelector('#problems .miss');
    check(`${view}: its list is the problem, with what to do`, JSON.stringify(await p.$$eval('#problems .miss', x => x.map(e => e.dataset.key))) === JSON.stringify(m2.problems.map(x => x.key))
      && /nobody will act on them/.test(await p.textContent('#problems')), await p.textContent('#problems'));
    check(`${view}: … and says where the rest went`, /Stats › What slipped/.test(await p.textContent(view === '3d' ? '#drawer-body' : 'dialog.gf-sl-dlg')));
    await p.keyboard.press('Escape');
    check(`${view}: Esc shuts it`, await until(async () => !(await listOpen('#problems'))));
    py(`c.execute("update needs set status='declined' where task_id=${gone} and status='open'")`);
    await p.evaluate(() => sideUI.load(true));
    check(`${view}: fixed: Problems goes`, await until(async () => !(await p.isVisible(B('problems')))));

    // ── a narrow window still fits ──
    await p.setViewportSize({ width: 800, height: 900 }); await p.waitForTimeout(500);
    const over = await p.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth);
    check(`${view} 800 px: nothing runs off the side`, over <= 1, over);
    check(`${view} 800 px: the buttons are on screen`, await p.isVisible(B('needs')) && await p.isVisible(B('finished')));
    check(`${view}: no page errors`, !errors.length, errors);
    await p.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('side buttons ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('side buttons ui ok (classic + 3d: Needs you / Finished / Problems counts; open and shut by the button, Close and Esc; ✓; closing Finished marks it seen with Undo; Problems only for a problem Needs you doesn\'t show)');
