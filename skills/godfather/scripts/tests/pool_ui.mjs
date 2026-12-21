import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// pool_ui.mjs — #163 stage B on a throwaway dashboard: the Limits panel is the pool, one row per account in tonight's
// order (the most spare week per hour until it resets first): whose seat, its mode and kind, the week's spare up to its
// no-new-work line with what's kept back hatched, and when its sign-in or token ends. A row opens to today's bars, its
// 7-day line (samples.jsonl) and hand over / take back; Edit still opens the limits editor. Stand-in usage readings in
// the state folder; no network. SHOTS=<folder> saves screenshots.
//
//   node tests/pool_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir, homedir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'pool-ui-'));
const HOME = homedir();  // the sandbox's own home
const PORT = 8791, DAY = 86400e3, NOW = Date.now();
const DIRS = { main: '.claude', second: '.claude2', third: '.claude3', fifth: '.claude5' };
const login = (days) => JSON.stringify({ claudeAiOauth: { accessToken: 'x', refreshToken: 'y', expiresAt: 9999999999999, refreshTokenExpiresAt: NOW + days * DAY } });
for (const [n, d] of Object.entries(DIRS)) mkdirSync(join(HOME, d), { recursive: true });
writeFileSync(join(HOME, '.claude', '.credentials.json'), login(26));
writeFileSync(join(HOME, '.claude2', '.credentials.json'), login(4));
writeFileSync(join(HOME, '.claude5', '.credentials.json'), login(20));
const tok = 'sk-' + 'ant-oat01-' + 'P'.repeat(95);
writeFileSync(join(HOME, '.claude3', 'settings.json'), JSON.stringify({ env: { CLAUDE_CODE_OAUTH_TOKEN: tok } }));
writeFileSync(join(HOME, '.claude3', '.oauth-token.json'), JSON.stringify({ minted_at: NOW / 1000, expires_at: NOW / 1000 + 365 * 86400 }));
const STATE = join(T, 'state'); mkdirSync(STATE, { recursive: true });
const iso = (h) => new Date(NOW + h * 3600e3).toISOString();
const U = { main: [34, 88, 24], second: [21, 27, 120], third: [4, 12, 9], fifth: [2, 5, 30] };
for (const [n, [f, w, h]] of Object.entries(U)) writeFileSync(join(STATE, `usage-${DIRS[n]}.json`), JSON.stringify({
  ok: true, at: NOW / 1000, ttl: 99999, five_hour: f, seven_day: w, five_hour_resets: iso(3), seven_day_resets: iso(h), ...(n === 'third' ? { via: 'probe', kind: 'token' } : {}) }));
// a week of ticks: third idle until today, the others busy
const lines = [];
for (let t = NOW - 7 * DAY; t < NOW; t += 3 * 3600e3) {
  const k = (t - (NOW - 7 * DAY)) / (7 * DAY);
  lines.push(JSON.stringify({ at: t / 1000, accounts: { main: { five_hour: 40, seven_day: 20 + 68 * k, queue: 2 }, second: { five_hour: 20, seven_day: 27 * k, queue: 1 },
    third: { five_hour: 0, seven_day: 12 * k, queue: 0 }, fifth: { five_hour: 0, seven_day: 5, queue: 0 } } }));
}
writeFileSync(join(STATE, 'samples.jsonl'), lines.join('\n') + '\n');
const CFG = join(T, 'config');
writeFileSync(CFG, `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=${Object.entries(DIRS).map(([n, d]) => `${n}=${HOME}/${d}`).join(',')}\n`
  + 'TARGET_PRESENT=main=1,second=2,third=2,fifth=2\nACCOUNT_OWNERS=third=Spare seat,fifth=Content team\nACCOUNT_MODES=fifth=handed\n');
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: STATE, OPQ_CONFIG: CFG, OPQ_DATA: T, OPQ_NO_KICK: '1' };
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
  await p.waitForSelector('#limits .acct.pool');
  const rows = await p.$$eval('#limits .acct.pool', rs => rs.map(r => ({ name: r.dataset.acct, rank: r.querySelector('.pool-rank').textContent,
    sub: r.querySelector('.pool-name .sub').textContent, week: r.querySelector('.pool-week').textContent, sign: r.querySelector('.pool-sign').textContent })));
  check('the panel is the pool', /Accounts · the pool/.test(await p.textContent('#limits')
    .then(() => p.$eval('#limits', e => e.closest('section').querySelector('h2').textContent))));
  check('rows in tonight\'s order: third, second, then the rest', rows.map(r => r.name).join() === 'third,second,main,fifth', rows.map(r => r.name));
  const by = Object.fromEntries(rows.map(r => [r.name, r]));
  check('third: 1st, Spare seat, a 1-year token, 73 of 85 left, use it or lose it, until next year', by.third.rank === '1' && /Spare seat · 1-year token/.test(by.third.sub)
    && /73 of 85 left/.test(by.third.week) && /use it or lose it/.test(by.third.week) && /until/.test(by.third.sign) && /20\d\d/.test(by.third.sign), by.third);
  check('second: 2nd, 58 of 85 left, 4 days left in amber', by.second.rank === '2' && /58 of 85 left/.test(by.second.week) && /4 days left/.test(by.second.sign), by.second);
  check('main: not filled, none (88% used), your last 10%, yours', by.main.rank === '–' && /none \(88% used\)/.test(by.main.week) && /your last 10% stays yours/.test(by.main.week)
    && /Yours/.test(by.main.sub), by.main);
  check('fifth: handed over to the content team, its owner\'s now, Take back', by.fifth.rank === '–' && /Content team · handed over/.test(by.fifth.sub)
    && /its owner's now/.test(by.fifth.week) && /Take back/.test(by.fifth.sign), by.fifth);
  check('the order is explained', /Fill order: the most spare week per hour until it resets gets queue work first \(third: 73 points in/.test(await p.textContent('#limits .pool-foot')));
  if (SHOTS) await p.$eval('#limits', e => e.closest('section').scrollIntoView());
  if (SHOTS) await (await p.$('#limits')).screenshot({ path: join(SHOTS, 'pool-1-table.png') });
  // a row opens
  await p.click('#limits .acct[data-acct="third"] .pool-row');
  check('a row opens to its bars and its 7-day line', await until(async () => !!(await p.$('#limits .acct[data-acct="third"] .pool-more:not([hidden]) .meter'))
    && !!(await p.$('#limits .acct[data-acct="third"] svg.pool-line polyline')), 10000));
  const idle = await p.textContent('#limits .acct[data-acct="third"] .pool-linebox');
  check('… which says how idle it sat', /100% of the last 7 days with no queue work here/.test(idle), idle);
  check('… and its credential line', /1-year token/.test(await p.textContent('#limits .acct[data-acct="third"] .cred')));
  // hand third over: nights only, 35% theirs
  await p.click('#limits .acct[data-acct="third"] button:has-text("Hand over…")');
  await p.fill('#limits [data-hand="third"] input[aria-label="Owner"]', 'Field team');
  check('the form says the caps', /stops at 60% of the week and pauses at 65%/.test(await p.textContent('#limits [data-hand="third"]')));
  if (SHOTS) await (await p.$('#limits')).screenshot({ path: join(SHOTS, 'pool-2-hand.png') });
  await p.click('#limits [data-hand="third"] button.primary');
  check('handed: third is the field team\'s, nights only, owner keeps 35%', await until(async () => {
    const t = await p.textContent('#limits .acct[data-acct="third"]'); return /Field team · nights only/.test(t) && /owner keeps 35%/.test(t); }, 10000),
    await p.textContent('#limits .acct[data-acct="third"]'));
  const cfg = readFileSync(CFG, 'utf8');
  check('… in the settings', /ACCOUNT_MODES=.*third=nights/.test(cfg) && /LAUNCH_CAP_7D=.*third=60/.test(cfg) && /HARD_CAP_7D=.*third=65/.test(cfg), cfg);
  // take fifth back
  await p.click('#limits .acct[data-acct="fifth"] .pool-sign button');
  check('Take back: fifth is in the pool again', await until(async () => (await p.getAttribute('#limits .acct[data-acct="fifth"]', 'data-mode')) === 'pool', 10000));
  // Edit still opens the editor
  await p.click('#limits .acct[data-acct="second"] .lim-edit');
  check('Edit opens the limits editor in the row', await until(async () => !!(await p.$('#limits .acct[data-acct="second"] .lim-ed'))));
  // phone width
  const m = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await m.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await m.waitForSelector('#limits .acct.pool');
  check('phone: no sideways scroll', await m.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
  if (SHOTS) { await m.$eval('#limits', e => e.scrollIntoView()); await (await m.$('#limits')).screenshot({ path: join(SHOTS, 'pool-3-phone.png') }); }
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log(fails.map(f => 'FAIL ' + f).join('\n')); process.exit(1); }
console.log('pool ui ok');
