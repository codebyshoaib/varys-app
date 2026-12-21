import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// who_ui.mjs — #59 on a throwaway dashboard that was never asked "Who are you?" (no PRESET; OPERATOR.md as setup
// writes it): both views open the first-open dialog; Not now hides it for a day (in both views); picking a preset
// saves it, changes the theme and the dashboard's words ("Dispatch on" → "Working on your list", Needs you, While
// you were away, the task window folding a report's Details); Personalise's "Who you are" row and Language change
// them again; at 375 px nothing scrolls sideways. SHOTS=<folder> also saves screenshots.
//
//   node tests/who_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'who-ui-'));
const PORT = 8797;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\nDONE_APPROVAL=off\n`);
mkdirSync(join(T, 'godfather'));
// OPERATOR.md as this version's setup writes it: its manner section points at the generated block (so: asked)
const tpl = readFileSync(join(S, 'godfather-OPERATOR.md'), 'utf8');
const block = execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq; print(opq.TALK_LINES["block"])`], { encoding: 'utf8' }).trim();
writeFileSync(join(T, 'godfather', 'OPERATOR.md'), tpl.replace('@@DATE@@', '2026-11-07').replace('@@NAME@@', 'Sam').replace('@@PERSONA@@', block));
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const q = (args, extra) => execFileSync('python3', [join(S, 'q'), ...args], { env: { ...env, ...(extra || {}) }, encoding: 'utf8' });
const W = (id) => ({ OPQ_ROLE: 'worker', OPQ_TASK: String(id), OPQ_SESSION: `q${id}-x` });
const py = (code) => execFileSync('python3', ['-c', `import sqlite3,time,json; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); ${code}; c.commit()`], { encoding: 'utf8' }).trim();
const maxId = () => Number(py(`print(c.execute('select max(id) from tasks').fetchone()[0])`));
const cfg = () => readFileSync(join(T, 'config'), 'utf8');
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

// the sample task of the mockups: a finished one (#134: its card in plain words, the technical record in its details)
// and a step to go live
q(['add', 'Add CSV export to reports', '--go']);
const done = maxId();
q(['done', String(done), '--outcome', 'Reports now have a Download button that saves a spreadsheet.',
  '--note', 'Nothing is wrong. It goes live when you say yes.',
  '--report', 'Details: branch q7-csv-export, PR #412 on staging, 14 tests green; EXPORT_CSV makes it reversible.', '--live', 'branch'], W(done));
q(['add', 'Put spreadsheet download live', '--go']);
const live = maxId();
q(['need', String(live), 'merge PR #412 and deploy to prod', '--category', 'production', '--ask', 'Let everyone download reports as spreadsheets?',
  '--risk', 'contained', '--touches', 'everyone who uses Reports', '--yes', 'the Download button appears for everyone', '--undo', 'we switch it off'], W(live));
q(['done', String(live), '--outcome', 'Ready; the step waits on you', '--report', 'ready; the step waits'], W(live));

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
const errors = [];
const page = async (path, width = 1440) => {
  const p = await browser.newPage({ viewport: { width, height: width < 500 ? 812 : 960 }, colorScheme: 'light' });
  p.setDefaultTimeout(8000);
  p.on('pageerror', e => errors.push(`${path}: ${e}`));
  await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  return p;
};
const dlgOpen = (p) => p.evaluate(() => !!document.querySelector('#who-dlg[open]'));
const bg = (p) => p.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim());
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();

  // ── the 3D view asks first; Not now there hides it everywhere for a day ──
  let d = await page('/3d');
  check('3D: never asked, so the dialog opens', await until(() => dlgOpen(d), 8000));
  const cards3 = await d.$$eval('#who-dlg .who-opt', cs => cs.map(c => c.dataset.preset));
  check('3D: three presets, each with a sample line', JSON.stringify(cards3) === '["engineer","product","productivity"]'
    && (await d.$$eval('#who-dlg .who-sample', xs => xs.filter(x => x.textContent.trim()).length)) === 3, cards3);
  if (SHOTS) await d.screenshot({ path: join(SHOTS, 'who-3d-dialog.png') });
  await d.click('#who-dlg .who-later');
  check('3D: Not now closes it', await until(async () => !(await dlgOpen(d))));
  const st = JSON.parse(execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`], { encoding: 'utf8' })).who;
  check('Not now: asked again in a day', st.ask === false && st.preset === null && st.snooze_until - Date.now() / 1000 > 23 * 3600, st);
  await d.close();
  let p = await page('/text');
  await p.waitForTimeout(2000);
  check('classic: snoozed, so no dialog', !(await dlgOpen(p)));
  check('never asked: plain words meanwhile ("Queue running")', (await p.textContent('#dispatch-state')) === 'Queue running', await p.textContent('#dispatch-state'));
  await p.close();

  // ── a day later: the classic view asks; on a phone the cards stack and nothing scrolls sideways ──
  py(`c.execute("UPDATE kv SET v=? WHERE k='who_snooze_until'", (time.time() - 1,))`);
  p = await page('/text', 375);
  check('classic (phone): the dialog opens again after the day', await until(() => dlgOpen(p), 8000));
  const over = await p.evaluate(() => { const x = document.getElementById('who-dlg'); return [x.scrollWidth - x.clientWidth, x.getBoundingClientRect().width, innerWidth]; });
  check('phone: the dialog fits 375 px', over[0] <= 1 && over[1] <= over[2], over);
  const stacked = await p.$$eval('#who-dlg .who-opt', cs => cs.map(c => Math.round(c.getBoundingClientRect().left)));
  check('phone: the cards stack', new Set(stacked).size === 1, stacked);
  check('the default pick is Product person', (await p.textContent('#who-dlg .who-go')) === 'Use Product person');
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'who-phone-dialog.png') });
  await p.click('#who-dlg .who-opt[data-preset="productivity"]');
  check('picking a card names it on the button', (await p.textContent('#who-dlg .who-go')) === 'Use Productivity');
  await p.click('#who-dlg .who-go');
  check('Use: the dialog closes', await until(async () => !(await dlgOpen(p))));
  check('… saved: Productivity, Saffron, warm, plainest', await until(() => /^PRESET=productivity$/m.test(cfg()) && /^THEME=saffron$/m.test(cfg())
    && /^VOICE=warm$/m.test(cfg()) && /^REGISTER=plainest$/m.test(cfg())), cfg());
  check('… the page takes the Saffron theme', await until(async () => (await bg(p)) === '#f7f2e8'), await bg(p));
  check('… and its words: "Working on your list"', await until(async () => (await p.textContent('#dispatch-state')) === 'Working on your list'), await p.textContent('#dispatch-state'));
  const pover = await p.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth);
  check('phone: the page doesn\'t scroll sideways', pover <= 1, pover);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'who-phone-productivity.png'), fullPage: false });
  await p.close();

  // ── the words, desk: Needs you, Finished (#132: both open from the side's buttons), the machine; the task window folds Details ──
  p = await page('/text');
  await p.waitForTimeout(1500);
  check('desk: no dialog once answered', !(await dlgOpen(p)));
  await p.click('#side-btns [data-side="needs"]');
  await p.waitForSelector(`#needs .nd[data-task="${live}"]`);
  const nd = await p.$eval(`#needs .nd[data-task="${live}"]`, el => el.innerText);
  check('Needs you: "goes live", "safe, can be undone"', /goes live/.test(nd) && /safe, can be undone/.test(nd) && !/production|contained/i.test(nd), nd);
  await p.click(`#needs .nd[data-task="${live}"] .nd-main`);
  // #134: the drawer is the need's card, its labels in the level's words
  const facts = await p.$eval(`#needs .nd[data-task="${live}"] .cd-need`, el => el.innerText);
  check('Needs you: "Who it reaches", "If you say yes", "To undo"', /Who it reaches/.test(facts) && /If you say yes/.test(facts) && /To undo/.test(facts), facts);
  check('Needs you: the commands fold is "Technical details"', /Technical details/.test(await p.$eval(`#needs .nd[data-task="${live}"] .cd-need .cd-fold summary`, el => el.textContent)));
  await p.keyboard.press('Escape');
  await p.click('#side-btns [data-side="finished"]');
  await p.waitForSelector(`#away .aw[data-task="${done}"]`);
  const aw = await p.$eval(`#away .aw[data-task="${done}"]`, el => el.innerText);
  check('Finished: "Saved, not live yet", the plain line, no Details', /Saved, not live yet/.test(aw) && /Download button/.test(aw) && !/Details|branch/.test(aw), aw);
  check('Finished: its line in the plainest words, ✓ Read', /When you close this, they count as read/.test(await p.textContent('.gf-sl-hint')) && /✓ Read/.test(aw),
    [await p.textContent('.gf-sl-hint'), aw]);
  // #57's Machine panel names the swap by kind (zram or disk), each with its plain word, and shows it only when there is swap
  const swapLbl = await p.$eval('#machine', m => { const s = m.querySelector('.meter[data-k="swap"] .lbl span'); return s ? s.textContent : null; });
  check('the machine: "Restarts if frozen", and swap in plain words', /Restarts if frozen/.test(await p.textContent('#machine'))
    && (swapLbl === null || /^(Memory on disk|Compressed memory)$/.test(swapLbl)), swapLbl);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'who-desk-productivity.png') });
  await p.click(`#away .aw[data-task="${done}"] .tt`);
  await p.waitForSelector('#tl-report');
  // #134: the report card in plain words; the technical record folded as the full report
  const rep = await p.$eval('#tl-report', el => ({ text: el.innerText, folded: !el.querySelector('.cd-report .cd-fold').open, sum: el.querySelector('.cd-report .cd-fold summary').textContent }));
  check('the task window: the card in plain words, the record folded as the full report', /Download button/.test(rep.text) && rep.folded && /Full report/.test(rep.sum)
    && !/PR #412/.test(rep.text.split('Full report')[0]), rep);
  await p.keyboard.press('Escape');  // the task window
  await p.keyboard.press('Escape');  // the Finished list

  // ── Settings › Appearance (#58, merged in 0.3.0): the Who you are row; Engineer is today's words; one Language edit
  // makes it your own ──
  const WR = '#settings-page [data-row="who"]';
  await p.click('#settings-btn');
  await p.waitForSelector(`#settings-page[open] ${WR.replace('#settings-page ', '')} .who-row`);
  const row = await p.$$eval(`${WR} .who-card`, cs => cs.map(c => [c.dataset.preset, c.getAttribute('aria-checked')]));
  check('Who you are: four cards, Productivity checked', JSON.stringify(row) === '[["engineer","false"],["product","false"],["productivity","true"],["own","false"]]', row);
  check('… the Language row on Plainest', (await p.$eval(`${WR} .ws-seg[data-k="register"] [aria-checked="true"]`, b => b.textContent)) === 'Plainest');
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'who-personalise-desk.png') });
  await p.click(`${WR} .who-card[data-preset="engineer"]`);
  check('Engineer: today\'s words ("Dispatch on")', await until(async () => (await p.textContent('#dispatch-state')) === 'Dispatch on'), await p.textContent('#dispatch-state'));
  check('… Paper again', await until(async () => (await bg(p)) === '#f6f5f2'), await bg(p));
  check('… the row follows', await until(async () => (await p.$eval(`${WR} .who-card[data-preset="engineer"]`, c => c.getAttribute('aria-checked'))) === 'true'));
  await p.click(`${WR} .ws-seg[data-k="register"] button:text-is("Plain")`);
  check('Language → Plain: "Queue running", and it is your own now', await until(async () => (await p.textContent('#dispatch-state')) === 'Queue running'
    && /^PRESET=own$/m.test(cfg()) && /^REGISTER=plain$/m.test(cfg())), [await p.textContent('#dispatch-state'), cfg()]);
  check('… the Your own card checked', await until(async () => (await p.$eval(`${WR} .who-card[data-preset="own"]`, c => c.getAttribute('aria-checked'))) === 'true'));
  const op = readFileSync(join(T, 'godfather', 'OPERATOR.md'), 'utf8');
  check('OPERATOR.md: the block\'s Language line is Plain, the rest kept', /- Language: Plain:/.test(op) && /## Their rules/.test(op), op.slice(-900));
  const msg = py(`print(c.execute("select text from messages where source='personalise' order by id desc limit 1").fetchone()[0])`);
  check('the running Varys is told to read it again', /OPERATOR\.md/.test(msg) && /language Plain/.test(msg), msg);
  await p.setViewportSize({ width: 375, height: 812 }); await p.waitForTimeout(400);
  const pp = await p.evaluate(() => { const x = document.getElementById('settings-page'); return [x.scrollWidth - x.clientWidth, document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth]; });
  check('phone: Settings fits', pp[0] <= 1 && pp[1] <= 1, pp);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'who-personalise-phone.png') });
  await p.close();

  // ── the 3D view reads the same words ──
  d = await page('/3d');
  await d.waitForTimeout(2000);
  check('3D: answered, no dialog', !(await dlgOpen(d)));
  await d.click('#side-btns [data-side="needs"]');
  await d.waitForSelector(`#needs .nd[data-task="${live}"]`);
  const nd3 = await d.$eval(`#needs .nd[data-task="${live}"]`, el => el.innerText);
  check('3D: Needs you in plain words', /goes live/.test(nd3) && /can be undone/.test(nd3), nd3);
  await d.close();
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('who ui ok (both views ask once; Not now waits a day; a preset changes the theme and the words; Details folded; Personalise row and Language; phone)');
