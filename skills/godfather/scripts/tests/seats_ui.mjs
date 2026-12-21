import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// seats_ui.mjs — #163 on a throwaway dashboard with the stand-in claude in the sandbox's tmux and a stand-in usage server:
// Add account offers a one-year token (queue work only) or a sign-in, and whose seat it is; the token kind hands over the
// sign-in link, takes the code, checks the token and lists what was set up, never showing it; the seat appears under
// Limits as a 1-year token with its owner and end date, its bars read off the probe. A sign-in 3 days from its end is a
// Needs you card ("Sign-in · 3 days left") whose button opens Sign in again on that account; Later hides it. When
// Varys's own account is signed out, a banner says so. At phone width the card fits. SHOTS=<folder> saves screenshots.
//
//   node tests/seats_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir, homedir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const FAKE = join(S, '..', '..', '..', 'tests', 'fakes', 'claude');
const T = mkdtempSync(join(tmpdir(), 'seats-ui-'));
const HOME = homedir();  // the sandbox's own home
const PORT = 8789, DAY = 86400e3;
const login = (days) => JSON.stringify({ claudeAiOauth: { accessToken: 'x', refreshToken: 'y', expiresAt: 9999999999999, refreshTokenExpiresAt: Date.now() + days * DAY } });
for (const d of ['.claude', '.claude2']) mkdirSync(join(HOME, d), { recursive: true });
writeFileSync(join(HOME, '.claude', '.credentials.json'), login(26));
writeFileSync(join(HOME, '.claude2', '.credentials.json'), login(3));
writeFileSync(join(HOME, '.claude', 'settings.json'), JSON.stringify({ skipDangerousModePermissionPrompt: true }));
// the stand-in API: a token seat's one-token request carries its usage as headers; a sign-in's usage endpoint answers JSON
const api = createServer((req, res) => {
  let body = ''; req.on('data', c => { body += c; }); req.on('end', () => {
    if (req.method === 'POST') {
      res.writeHead(200, { 'anthropic-ratelimit-unified-5h-utilization': '0.04', 'anthropic-ratelimit-unified-5h-reset': String(Math.floor(Date.now() / 1000) + 9000),
        'anthropic-ratelimit-unified-7d-utilization': '0.12', 'anthropic-ratelimit-unified-7d-reset': String(Math.floor(Date.now() / 1000) + 9 * 3600), 'content-type': 'application/json' });
      return res.end('{}');
    }
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ five_hour: { utilization: 21 }, seven_day: { utilization: 27, resets_at: new Date(Date.now() + 5 * DAY).toISOString() } }));
  });
});
await new Promise(r => api.listen(0, '127.0.0.1', r));
const APORT = api.address().port;
const CFG = join(T, 'config');
writeFileSync(CFG, `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${HOME}/.claude,second=${HOME}/.claude2\nCLAUDE_BIN=${FAKE}\nTARGET_PRESENT=main=1,second=2\nTRUST_DIRS=${T}\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: CFG, OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_LOGIN_WAIT: '8',
  OPQ_PROBE_URL: `http://127.0.0.1:${APORT}/v1/messages`, OPQ_USAGE_URL: `http://127.0.0.1:${APORT}/usage` };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED', 'CLAUDE_CODE_OAUTH_TOKEN']) delete env[k];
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
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p.waitForTimeout(1500);

  // ── the rows say what each account is ──
  const cred = async (n) => p.$eval(`#limits .cred[data-cred="${n}"]`, c => ({ text: c.textContent, cls: c.className, btn: (c.querySelector('button') || {}).textContent || '' }));
  const c2 = await cred('second');
  check('a sign-in 3 days from its end: amber, with Sign in again', /sign-in/.test(c2.text) && /ends in 3 days/.test(c2.text) && /warn/.test(c2.cls) && c2.btn === 'Sign in again', c2);
  const c1 = await cred('main');
  check('main: a sign-in, yours, ending in 26 days, no button', /sign-in/.test(c1.text) && /yours/.test(c1.text) && /sign-in ends/.test(c1.text) && !c1.btn, c1);

  // ── Add account: a one-year token ──
  await p.click('#add-account');
  await p.waitForSelector('#acc-page[open] input[aria-label="Name"]');
  const kinds = await p.$$eval('#acc-page .acc-kind', ls => ls.map(l => [l.querySelector('input').value, l.querySelector('input').checked, l.textContent]));
  check('two kinds, a one-year token first and picked', kinds.length === 2 && kinds[0][0] === 'token' && kinds[0][1] && /No Remote Control/.test(kinds[0][2]) && /Ends every 4 weeks/.test(kinds[1][2]), kinds);
  await p.fill('#acc-page input[aria-label="Name"]', 'fourth');
  await p.fill('#acc-page input[aria-label="Whose seat"]', 'Spare seat');
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'seat-1-kind.png') });
  await p.click('#acc-page button.primary');
  await p.waitForSelector('#acc-url', { timeout: 30000 });
  const step2 = await p.textContent('#acc-page');
  check('the token kind hands over the sign-in link, as the seat\'s account', /state=fake-token-state-123/.test(await p.$eval('#acc-url', a => a.href)) && /seat's account \(not yours\)/.test(step2), step2);
  check('… and offers a token file instead', /--token-file/.test(step2), step2);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'seat-2-link.png') });
  await p.fill('#acc-page input[aria-label="Code"]', 'FAKE-CODE-123#abcd');
  await p.click('#acc-page button.primary');
  check('the code makes, checks and pins the token', await until(async () => /fourth is in the pool/.test(await p.textContent('#acc-page')), 40000), await p.textContent('#acc-page'));
  const lines = await p.$$eval('#acc-page .ws-checks div', ds => ds.map(d => d.textContent));
  check('… the lines say it works, where it is kept and what it runs', lines.some(l => /token works/.test(l)) && lines.some(l => /settings\.json, readable only by you/.test(l))
    && lines.some(l => /never Varys/.test(l)), lines);
  const tok = JSON.parse(readFileSync(join(HOME, '.claude3', 'settings.json'), 'utf8')).env.CLAUDE_CODE_OAUTH_TOKEN;
  check('… and the token never reaches the page', !(await p.content()).includes(tok));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'seat-3-done.png') });
  await p.click('#acc-page .btns button.primary');
  check('fourth shows under Limits', await until(async () => (await p.$$eval('#limits .acct', a => a.map(x => x.dataset.acct))).includes('fourth')));
  const c4 = await cred('fourth');
  check('… as a 1-year token, Spare seat, good until next year', /1-year token/.test(c4.text) && /Spare seat/.test(c4.text) && /token good until/.test(c4.text) && !c4.btn, c4);
  check('… its bars read off a one-token request', await until(async () => /read off a one-token request/.test(await p.textContent('#limits .acct[data-acct="fourth"]'))), await p.textContent('#limits .acct[data-acct="fourth"]'));
  check('the token is not in /api/state', !execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`]).toString().includes(tok));

  // ── Needs you: the sign-in that ends in 3 days ──
  await p.click('#side-btns [data-side="needs"]');
  await p.waitForSelector('#needs .nd-acct');
  const card = await p.$eval('#needs .nd-acct[data-account="second"]', c => ({ head: c.querySelector('.nd-kind').textContent, ask: c.querySelector('.nd-ask').textContent,
    btns: [...c.querySelectorAll('button')].map(b => b.textContent) }));
  check('Needs you: a card for second\'s sign-in', /Sign-in · 3 days left/.test(card.head) && /second's sign-in ends/.test(card.ask) && card.btns.join() === 'Sign in again,Later', card);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'seat-4-needs.png') });
  await p.click('#needs .nd-acct[data-account="second"] button.primary');
  await p.waitForSelector('#acc-page[open] #acc-url', { timeout: 30000 });
  check('… Sign in again opens /login on that account, with its link', /Sign in again · second/.test(await p.textContent('#acc-page .hd')) && /fake-relogin-123/.test(await p.$eval('#acc-url', a => a.href)),
    await p.textContent('#acc-page'));
  await p.click('#acc-page .btns button:has-text("Cancel")');
  await p.waitForTimeout(500);
  await p.click('#side-btns [data-side="needs"]').catch(() => {});
  await p.waitForSelector('#needs .nd-acct[data-account="second"] button:has-text("Later")');
  await p.click('#needs .nd-acct[data-account="second"] button:has-text("Later")');
  check('… Later hides it until the next warning', await until(async () => !(await p.$('#needs .nd-acct[data-account="second"]')), 10000));

  // ── at phone width ──
  writeFileSync(join(HOME, '.claude2', '.credentials.json'), login(0.5));
  const m = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await m.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await m.waitForTimeout(1500);
  await m.click('#side-btns [data-side="needs"]').catch(() => {});
  check('phone: the 1-day card is there, urgent', await until(async () => /Sign-in · 12 hours left|Sign-in · 1 day left/.test(await m.textContent('#needs .nd-acct[data-account="second"] .nd-kind'))
    && !!(await m.$('#needs .nd-acct[data-account="second"] .nd-kind.urgent')), 10000));
  check('phone: no sideways scroll', await m.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
  if (SHOTS) await m.screenshot({ path: join(SHOTS, 'seat-5-phone.png') });

  // ── Varys's own account signed out: a banner ──
  writeFileSync(join(HOME, '.claude', '.credentials.json'), JSON.stringify({ claudeAiOauth: { accessToken: '', refreshToken: '', refreshTokenExpiresAt: Date.now() - DAY } }));
  await p.reload({ waitUntil: 'domcontentloaded' });
  check('Varys\'s account signed out: a banner says so, with Sign in again', await until(async () => /Varys's account \(main\) is signed out/.test(await p.textContent('#cred-banner'))
    && /Sign in again/.test(await p.textContent('#cred-banner button')), 15000));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'seat-6-banner.png') });
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill(); api.close();
  try { execFileSync('tmux', ['kill-server']); } catch (e) { /* none */ }
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log(fails.map(f => 'FAIL ' + f).join('\n')); process.exit(1); }
console.log('seats ui ok');
