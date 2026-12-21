import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// schedules_ui.mjs — #43 Phase 4 on a throwaway dashboard: the Schedules page (a button on the classic view's tool bar,
// or /#schedules) lists the schedules, a task's wake-up and the Slack-check setting in one table; a new schedule is
// made from the form (a refusal says why); Pause / Resume, Run now and Delete work; the old Schedule panel is now
// "Schedule" (#137); the page fits a phone. SHOTS=<folder> also saves screenshots.
//
//   node tests/schedules_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'sched-ui-'));
const PORT = 8788;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', `import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); ${code}`], { encoding: 'utf8' }).trim();
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

q('add', 'the PR #48 CI run', '--go');
q('sched', 'add', 'Check the error rate', '--kind', 'check', '--action', 'Is the error rate above 2%?', '--when', 'every 10m');
q('sched', 'add', 'Remind me: the weekly report', '--kind', 'reminder', '--action', 'send the weekly report', '--when', 'in 3h');
q('add', 'waits for a reply'); q('hold', '2', 'until they reply'); q('wake', '2', '--in', '5h');
const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  p.on('dialog', d => d.accept());
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p.waitForTimeout(1500);
  check('the pick-up order is the Schedule (#137), not to be mixed up with Schedules', /^Schedule\b/.test(await p.textContent('#sched-h')) && /^Schedules$/.test((await p.textContent('#schedules-btn')).trim()),
    [await p.textContent('#sched-h'), await p.textContent('#schedules-btn')]);
  await p.click('#schedules-btn');
  await p.waitForSelector('#sch-page[open]');
  const rows = await p.$$eval('#sch-page tbody tr', trs => trs.map(t => ({ src: t.dataset.src, text: t.innerText })));
  check('the page lists the schedules', rows.filter(r => r.src === 'schedule').length === 2, rows);
  check('… a task\'s wake-up', rows.some(r => r.src === 'wake' && /Wake #2/.test(r.text)), rows);
  check('… and the Slack-check setting', rows.some(r => r.src === 'service' && /every 30 min/.test(r.text)), rows);
  check('a check tells when something\'s new', rows.some(r => /Check the error rate/.test(r.text) && /something's new/.test(r.text) && /every 10 min/.test(r.text)), rows);
  check('a one-off reminder says once', rows.some(r => /weekly report/.test(r.text) && /\bonce\b/.test(r.text)), rows);

  // a new one, from the form
  await p.fill('#sch-page input[aria-label="What"]', 'Too often');
  await p.click('#sch-page .ws-seg[data-k="kind"] button:has-text("Cheap check")');
  await p.fill('#sch-page input[aria-label="Action"]', 'anything new?');
  await p.fill('#sch-page input[aria-label="When"]', 'every 1m');
  await p.click('#sch-page button.primary');
  check('a refusal says why', await until(async () => /5 minutes/.test(await p.textContent('#sch-page .sch-err'))), await p.textContent('#sch-page .sch-err'));
  await p.fill('#sch-page input[aria-label="What"]', 'Check Slack for the design lead');
  await p.click('#sch-page .ws-seg[data-k="kind"] button:has-text("Slack watch")');
  await p.fill('#sch-page input[aria-label="Action"]', 'Design Lead|the mockups');
  await p.fill('#sch-page input[aria-label="When"]', 'every 10m');
  await p.fill('#sch-page input[aria-label="Until"]', '2030-11-13');
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'schedules-desk.png') });
  await p.click('#sch-page button.primary');
  check('Save makes it', await until(() => py("print(c.execute(\"select count(*) from schedules where what='Check Slack for the design lead' and kind='slack'\").fetchone()[0])") === '1'));
  check('… and the page lists it', await until(async () => /Check Slack for the design lead/.test(await p.textContent('#sch-page tbody'))));
  const id = py("print(c.execute(\"select id from schedules where what='Check Slack for the design lead'\").fetchone()[0])");
  await p.click(`#sch-page tr[data-id="${id}"] button:has-text("Pause")`);
  check('Pause', await until(() => py(`print(c.execute('select status from schedules where id=${id}').fetchone()[0])`) === 'paused'));
  await p.waitForSelector(`#sch-page tr[data-id="${id}"] button:has-text("Resume")`);
  await p.click(`#sch-page tr[data-id="${id}"] button:has-text("Resume")`);
  check('Resume', await until(() => py(`print(c.execute('select status from schedules where id=${id}').fetchone()[0])`) === 'on'));
  await p.waitForTimeout(500);
  await p.click(`#sch-page tr[data-id="${id}"] button:has-text("Run now")`);
  check('Run now: due on the next tick', await until(() => Number(py(`import time; print(c.execute('select next_at from schedules where id=${id}').fetchone()[0] - time.time())`)) < 5));
  await p.waitForTimeout(500);
  await p.click(`#sch-page tr[data-id="${id}"] button:has-text("Delete")`);
  check('Delete', await until(() => py(`print(c.execute('select status from schedules where id=${id}').fetchone()[0])`) === 'removed'));

  // on a phone
  await p.setViewportSize({ width: 375, height: 812 }); await p.waitForTimeout(500);
  const over = await p.evaluate(() => { const d = document.getElementById('sch-page'); return [d.scrollWidth - d.clientWidth, document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth]; });
  check('phone: the page fits', over[0] <= 1 && over[1] <= 1, over);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'schedules-phone.png') });
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('schedules ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('schedules ui ok (one list: schedules, wake-ups, the Slack check; the form with refusals; pause, resume, run now, delete; Schedule vs Schedules; phone)');
