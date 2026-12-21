import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_settings_ui.mjs — the new interface's Settings page (/v#/settings), desk and phone. Each section draws the sandbox's
// data; safe changes persist through the API (an account's cap, the memory lines, the off-hours window and days, a
// plain setting, a new schedule paused, a workspace's description, forgetting a phone, pausing and resuming the queue);
// what can't be taken back (sign in, shut down, run a schedule now) only shows its confirmation here and is never sent.
// The theme switches live; no page errors; nothing is wider than a 390 px phone.
//
//   node tests/v_settings_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (SHOTS=<folder> saves screenshots)
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-settings-ui-'));
const PORT = 8856;
const URL = `http://localhost:${PORT}`;
mkdirSync(join(T, 'proj'));
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq; con = opq.db()\n${code}`], { env, encoding: 'utf8' }).trim();
// a phone that opened the app once (no notifications, so no test push can be sent)
py(`import opq_remote as R; R.register(con, agent="Mozilla/5.0 (Linux; Android 14; Pixel 8) Mobile")`);
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

// the page CSS has no colour of its own: every colour is a token
for (const f of ['page-settings.css', 'page-settings.js']) {
  const src = readFileSync(join(S, 'ui', f), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  check(`${f} has no hex colour`, !/#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b(?![\w-])/.test(src.replace(/["'`]#\/[^"'`]*["'`]/g, '')), src.match(/#[0-9a-fA-F]{3,8}\b/g));
}

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `${URL}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  const get = (path) => p.evaluate(async (u) => (await fetch(u)).json(), path);
  const open = async (sec) => { await p.goto(`${URL}/v#/settings${sec ? '/' + sec : ''}`, { waitUntil: 'load' }); await p.waitForSelector(`.settings-body[data-sec="${sec || 'accounts'}"]`); };
  const shot = async (pg, name) => { if (SHOTS) await pg.screenshot({ path: join(SHOTS, name), fullPage: true }); };

  // ---- accounts and limits ----
  await open(null);
  check('seven sections in the list', (await p.$$('.settings-navitem')).length === 7);
  check('the first section opens by default', (await p.getAttribute('.settings-navitem[data-sec="accounts"]', 'aria-current')) === 'page');
  const accts = await p.$$eval('.settings-accts .settings-tr[data-acct]', rs => rs.map(r => r.dataset.acct));
  check('a row per account', JSON.stringify(accts) === '["main","second"]', accts);
  check('a sign-in that is missing says so', /no sign-in/.test(await p.textContent('.settings-tr[data-acct="main"]')), await p.textContent('.settings-tr[data-acct="main"]'));
  await shot(p, 'settings-accounts-desk-dark.png');
  await p.click('.settings-tr[data-acct="main"] [data-act="edit"]');
  const ed = '.settings-ed[data-ed="main"]';
  await p.fill(`${ed} input[data-f="five_hour.launch"]`, '101');
  check('a cap over 100 is refused as you type', /1 to 100/.test(await p.textContent(`${ed} .err`)) && await p.isDisabled(`${ed} .btn.primary`));
  await p.fill(`${ed} input[data-f="five_hour.launch"]`, '80');
  check('a good cap can be saved', !(await p.isDisabled(`${ed} .btn.primary`)), await p.textContent(`${ed} .err`));
  await p.click(`${ed} .btn.primary`);
  await until(async () => !(await p.$(ed)));
  const lim = JSON.parse(py(`import json; print(json.dumps([x for x in opq.limits() if x['name']=='main'][0]))`));
  check('the 5-hour cap is saved', lim.five_hour.launch === 80, lim);
  check('the table shows it', /80% · 90%/.test(await p.textContent('.settings-tr[data-acct="main"]')), await p.textContent('.settings-tr[data-acct="main"]'));
  // memory lines
  await p.fill('input[data-f="hold"]', '20');
  await p.click('[data-act="save-memory"]');
  check('a memory line is saved', await until(async () => ((await get('/api/state')).machine.memory.settings.hold === 20)), (await get('/api/state')).machine.memory.settings);
  await p.fill('input[data-f="pause"]', '30');
  check('pause above hold is refused as you type', await p.isDisabled('[data-act="save-memory"]'));
  // adding an account and signing one in again only open their first step here: nothing is started
  await p.click('[data-act="add-account"]');
  await p.waitForSelector('.settings-panel[data-panel="account"] [data-act="start"]');
  check('Add account asks for a name first', !!(await p.$('.settings-panel[data-panel="account"] input[aria-label="Name"]')));
  await p.click('.settings-panel[data-panel="account"] .btn.text');
  check('Cancel closes it', !(await p.$('.settings-panel[data-panel="account"]')));
  const renew = await p.$('.settings-tr[data-acct="second"] [data-act="renew"]');
  if (renew) { await renew.click(); check('Sign in again explains before it starts', /Sign second in again/.test(await p.textContent('.settings-panel[data-panel="account"]'))); }

  // ---- schedule ----
  await p.click('.settings-navitem[data-sec="schedule"]');
  await p.waitForSelector('.settings-body[data-sec="schedule"] .settings-wk');
  check('the week has seven days of 24 hours', (await p.$$('.settings-wkcells')).length === 7 && (await p.$$('.settings-wkcells[data-day="Mon"] i')).length === 24);
  check('off-hours are drawn', (await p.$$('.settings-wkcells i.on')).length > 0);
  await p.waitForSelector('.settings-oline, .settings-line .settings-empty');
  await shot(p, 'settings-schedule-desk-dark.png');
  await p.fill('input[data-f="start"]', '22:00');
  await p.click('.settings-chip[data-day="Sat"]');
  check('Save waits for a change', !(await p.isDisabled('[data-act="save-offhours"]')));
  await p.click('[data-act="save-offhours"]');
  const oh = async () => (await get('/api/state')).off_hours;
  check('the off-hours window is saved', await until(async () => (await oh()).start === '22:00'), await oh());
  check('a whole day off is saved', ((await oh()).days || []).map(d => String(d).toLowerCase().slice(0, 3)).includes('sat'), await oh());
  await p.waitForSelector('.settings-body[data-sec="schedule"] .settings-item[data-row="away"] input');
  await p.fill('.settings-item[data-row="away"] input', '45');
  await p.press('.settings-item[data-row="away"] input', 'Enter');
  const away = async () => (await get('/api/settings')).groups.flatMap(g => g.rows).find(r => r.id === 'away').fields[0].value;
  check('a plain setting is saved', await until(async () => (await away()) === '45'), await away());
  await p.click('[data-act="new-schedule"]');
  await p.fill('.settings-panel[data-panel="schedule"] input[data-f="what"]', 'Stretch');
  await p.fill('.settings-panel[data-panel="schedule"] input[data-f="do"]', 'stand up and stretch');
  await p.fill('.settings-panel[data-panel="schedule"] input[data-f="when"]', 'daily 10:07');
  await p.click('[data-act="save-schedule"]');
  const mine = async () => ((await get('/api/state')).timed || []).find(r => r.source === 'schedule' && r.what === 'Stretch');
  check('a new schedule is saved', await until(async () => !!(await mine())), (await get('/api/state')).timed);
  await p.waitForSelector('.settings-titem[data-src="schedule"] [data-act="pause"]');
  await p.click('.settings-titem[data-src="schedule"] [data-act="pause"]');
  check('a schedule pauses', await until(async () => (await mine()).status === 'paused'), await mine());
  await p.waitForSelector('.settings-titem[data-src="schedule"] [data-act="resume"]');  // drawn again after Pause
  await p.click('.settings-titem[data-src="schedule"] [data-act="run"]');
  check('Run now asks first', /Run "Stretch"/.test(await p.textContent('.settings-confirm')));
  await p.click('.settings-confirm .btn.text');
  check('and nothing ran', (await mine()).status === 'paused');

  // ---- permission gate ----
  await p.click('.settings-navitem[data-sec="gate"]');
  await p.waitForSelector('.settings-gate');
  check('the gate lists its kinds of step', (await p.$$('.settings-gate .settings-tr[data-kind]')).length === 8);
  check('the file-only rules show', !!(await p.$('.settings-item[data-row="gate_db"]')));
  check('steps waiting at the gate are listed', (await p.$$('.settings-stop')).length >= 2, (await p.$$('.settings-stop')).length);
  await shot(p, 'settings-gate-desk-dark.png');

  // ---- workspaces ----
  await p.click('.settings-navitem[data-sec="workspaces"]');
  await p.waitForSelector('.settings-wsrow');
  check('the workspace shows', /home/.test(await p.textContent('.settings-wsrow')));
  await p.click('.settings-wsrow [data-act="edit"]');
  await p.fill('.settings-ed input[data-f="about"]', 'Everything for now');
  await p.click('[data-act="save-ws"]');
  check("a workspace's description is saved", await until(async () => (await get('/api/state')).workspaces[0].about === 'Everything for now'), (await get('/api/state')).workspaces[0]);
  await p.click('[data-act="add-workspace"]');
  await p.fill('.settings-panel[data-panel="workspace"] input[data-f="folder"]', join(T, 'proj'));
  await p.waitForSelector('.settings-checks p.ok');
  check('a folder is checked as you type', /exists/.test(await p.textContent('.settings-checks')), await p.textContent('.settings-checks'));
  await shot(p, 'settings-workspaces-desk-dark.png');

  // ---- phone and notifications ----
  await p.click('.settings-navitem[data-sec="phone"]');
  await p.waitForSelector('.settings-dev');
  check('the phone shows', /Pixel|phone/i.test(await p.textContent('.settings-dev')), await p.textContent('.settings-dev'));
  check('no test push without notifications', !(await p.$('.settings-dev [data-act="test"]')));
  check('notification rows show', !!(await p.$('.settings-item[data-row="push"] .settings-switch')));
  await shot(p, 'settings-phone-desk-dark.png');
  await p.click('.settings-dev [data-act="forget"]');
  check('Forget asks first', /Forget/.test(await p.textContent('.settings-confirm')));
  await p.click('.settings-confirm .btn.primary');
  check('the phone is forgotten', await until(async () => (await get('/api/devices')).devices.length === 0), (await get('/api/devices')).devices);

  // ---- appearance ----
  await p.click('.settings-navitem[data-sec="appearance"]');
  await p.waitForSelector('.settings-theme');
  check('dark by default', (await p.getAttribute('.settings-theme[data-theme-pick="dark"]', 'aria-checked')) === 'true');
  await p.click('.settings-theme[data-theme-pick="light"]');
  check('light applies at once', await p.evaluate(() => document.documentElement.dataset.theme === 'light' && localStorage.getItem('varys-theme') === 'light'));
  check('light tokens apply', await p.evaluate(() => getComputedStyle(document.body).backgroundColor) !== 'rgb(18, 19, 21)', await p.evaluate(() => getComputedStyle(document.body).backgroundColor));
  await shot(p, 'settings-appearance-desk-light.png');
  await p.reload({ waitUntil: 'load' });
  await p.waitForSelector('.settings-theme');
  check('light is kept', await p.evaluate(() => document.documentElement.dataset.theme === 'light'));
  await open('accounts'); await shot(p, 'settings-accounts-desk-light.png');
  await open('schedule'); await p.waitForSelector('.settings-oline, .settings-line .settings-empty'); await shot(p, 'settings-schedule-desk-light.png');
  await open('appearance');
  await p.click('.settings-theme[data-theme-pick="dark"]');
  check('dark again', await p.evaluate(() => document.documentElement.dataset.theme === 'dark'));
  await shot(p, 'settings-appearance-desk-dark.png');

  // ---- pause and shut down ----
  await p.click('.settings-navitem[data-sec="pause"]');
  await p.waitForSelector('[data-act="pause"]');
  await p.click('[data-act="pause"]');
  check('Pause asks first', /Pause the queue/.test(await p.textContent('.settings-confirm')));
  await p.click('.settings-confirm .btn.primary');
  check('the queue pauses', await until(async () => (await get('/api/health')).paused === true), await get('/api/health'));
  await p.waitForSelector('[data-act="resume"]');
  await p.click('[data-act="resume"]');
  check('and resumes', await until(async () => (await get('/api/health')).paused === false), await get('/api/health'));
  await p.waitForSelector('[data-act="pause"]');  // drawn again after Resume
  await p.click('[data-act="shutdown"]');
  check('Shut down asks first', /Shut Varys down/.test(await p.textContent('.settings-confirm')));
  await shot(p, 'settings-pause-desk-dark.png');
  await p.click('.settings-confirm .btn.text');
  check('and nothing shut down', !(await get('/api/health')).shutdown);
  check('no page errors on the desk', errors.length === 0, errors);

  // ---- the phone: a list to tap into, nothing wider than the screen ----
  const m = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: 'dark' });
  const merr = []; m.on('pageerror', e => merr.push(String(e)));
  await m.goto(`${URL}/v#/settings`, { waitUntil: 'load' });
  await m.waitForSelector('.settings.index .settings-navitem');
  check('the phone shows the list first', await m.isVisible('.settings-navitem[data-sec="schedule"] .settings-sum') && !(await m.isVisible('.settings-body')));
  check('each section has its summary', /Off-hours 22:00/.test(await m.textContent('.settings-navitem[data-sec="schedule"] .settings-sum')), await m.textContent('.settings-navitem[data-sec="schedule"] .settings-sum'));
  check('dark tokens apply on the phone', await m.evaluate(() => getComputedStyle(document.body).backgroundColor) === 'rgb(23, 24, 27)', await m.evaluate(() => getComputedStyle(document.body).backgroundColor));
  await shot(m, 'settings-index-phone-dark.png');
  const wide = [];
  if (await m.evaluate(() => document.documentElement.scrollWidth > 390)) wide.push('index');
  await m.click('.settings-navitem[data-sec="schedule"]');
  await m.waitForSelector('.settings.open .settings-body[data-sec="schedule"]');
  check('a tap opens the section, with the way back', await m.isVisible('.settings-back') && !(await m.isVisible('.settings-nav')));
  await m.waitForSelector('.settings-oline, .settings-line .settings-empty');
  await shot(m, 'settings-schedule-phone-dark.png');
  for (const sec of ['accounts', 'schedule', 'gate', 'workspaces', 'phone', 'appearance', 'pause']) {
    await m.goto(`${URL}/v#/settings/${sec}`, { waitUntil: 'load' });
    await m.waitForSelector(`.settings-body[data-sec="${sec}"]`);
    if (sec === 'accounts') { await m.click('.settings-tr[data-acct="main"] [data-act="edit"]'); await m.waitForSelector('.settings-ed'); await shot(m, 'settings-accounts-phone-dark.png'); }
    if (sec === 'workspaces') { await m.click('[data-act="add-workspace"]'); await m.click('.settings-wsrow [data-act="edit"]'); }
    if (sec === 'schedule') { await m.click('[data-act="new-schedule"]'); }
    await m.waitForTimeout(150);
    const w = await m.evaluate(() => document.documentElement.scrollWidth);
    if (w > 390) wide.push(`${sec} ${w}`);
  }
  check('nothing is wider than the phone', wide.length === 0, wide);
  check('no page errors on the phone', merr.length === 0, merr);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_settings_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_settings_ui');
