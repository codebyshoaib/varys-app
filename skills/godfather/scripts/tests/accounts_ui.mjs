import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// accounts_ui.mjs — #43 Phase 5 on a throwaway dashboard with the stand-in claude in the sandbox's tmux: Limits → Add
// account offers the next name and folder, opens Claude's sign-in and shows the whole link; a wrong code is refused;
// the right one logs in and lists what was set up; the new account appears under Limits with its colour; Rename and
// Remove sit in its editor (remove keeps the folder). SHOTS=<folder> also saves screenshots.
//
//   node tests/accounts_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, existsSync, rmSync } from 'node:fs';
import { tmpdir, homedir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const FAKE = join(S, '..', '..', '..', 'tests', 'fakes', 'claude');
const T = mkdtempSync(join(tmpdir(), 'acct-ui-'));
const HOME = homedir();  // the sandbox's own home
const PORT = 8787;
for (const d of ['.claude', '.claude2']) { mkdirSync(join(HOME, d), { recursive: true });
  writeFileSync(join(HOME, d, '.credentials.json'), JSON.stringify({ claudeAiOauth: { accessToken: 'x', refreshToken: 'y', expiresAt: 9999999999999 } })); }
const CFG = join(T, 'config');
writeFileSync(CFG, `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${HOME}/.claude,second=${HOME}/.claude2\nCLAUDE_BIN=${FAKE}\nTARGET_PRESENT=main=1,second=2\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: CFG, OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_LOGIN_WAIT: '8' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(20000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  p.on('dialog', d => d.accept(d.type() === 'prompt' ? 'spare' : undefined));
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p.waitForTimeout(1500);
  await p.click('#add-account');
  await p.waitForSelector('#acc-page[open] input[aria-label="Name"]');
  const first = await p.$eval('#acc-page', d => ({ name: d.querySelector('input[aria-label="Name"]').value, dir: d.querySelector('input[aria-label="Folder"]').value }));
  check('the next name and folder are offered', first.name === 'third' && first.dir === '~/.claude3', first);
  await p.check('#acc-page input[name="acc-kind"][value="login"]');  // #163: a token seat is the default; this one signs in
  await p.click('#acc-page button.primary');
  await p.waitForSelector('#acc-url', { timeout: 30000 });
  const url = await p.$eval('#acc-url', a => [a.getAttribute('href'), a.target]);
  check('Claude\'s whole sign-in link is shown, opening in a new tab', /^https:\/\/claude\.ai\/oauth\/authorize\?code=true&client_id=fake-client.*state=fake-state-1234567890$/.test(url[0]) && url[1] === '_blank', url);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'account-login-desk.png') });
  await p.fill('#acc-page input[aria-label="Code"]', 'wrongcode');
  await p.click('#acc-page button.primary');
  check('a wrong code is refused', await until(async () => /didn't log in/.test(await p.textContent('#acc-page .lim-err')), 20000), await p.textContent('#acc-page .lim-err'));
  await p.fill('#acc-page input[aria-label="Code"]', 'FAKE-CODE-123#abcd');
  await p.click('#acc-page button.primary');
  check('the right code logs in and lists what was set up', await until(async () => /Logged in: third/.test(await p.textContent('#acc-page')), 25000), await p.textContent('#acc-page'));
  const lines = await p.$$eval('#acc-page .ws-checks div', ds => ds.map(d => d.textContent));
  check('… the gate, the queue, the trust, the usage', lines.some(l => /gate hook/.test(l)) && lines.some(l => /Added to the queue/.test(l)) && lines.some(l => /trusted/.test(l)) && lines.some(l => /Usage/.test(l)), lines);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'account-done-desk.png') });
  await p.click('#acc-page .btns button.primary');
  check('the account shows under Limits', await until(async () => (await p.$$eval('#limits .acct', a => a.map(x => x.dataset.acct))).includes('third')));
  check('… with a colour of its own', await until(async () => (await p.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--a-third').trim())) !== ''));
  // rename, then remove: the folder stays
  await p.click('#limits .acct[data-acct="third"] .lim-edit');
  await p.click('#limits .lim-ed[data-acct="third"] button:has-text("Rename")');
  check('Rename', await until(async () => (await p.$$eval('#limits .acct', a => a.map(x => x.dataset.acct))).includes('spare')), await p.$$eval('#limits .acct', a => a.map(x => x.dataset.acct)));
  await p.click('#limits .acct[data-acct="spare"] .lim-edit');
  await p.click('#limits .lim-ed[data-acct="spare"] button:has-text("Remove from the queue")');
  check('Remove', await until(async () => !(await p.$$eval('#limits .acct', a => a.map(x => x.dataset.acct))).includes('spare')));
  check('… its folder and login stay', existsSync(join(HOME, '.claude3', '.credentials.json')));
  check('the first account can\'t be removed', await (async () => { await p.click('#limits .acct[data-acct="main"] .lim-edit'); return !(await p.$('#limits .lim-ed[data-acct="main"] button:has-text("Remove from the queue")')); })());
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  try { execFileSync('tmux', ['kill-server']); } catch (e) { /* none */ }
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('accounts ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('accounts ui ok (Add account: next name and folder, the whole sign-in link, wrong code refused, set up with checks; colour; rename; remove keeps the folder)');
