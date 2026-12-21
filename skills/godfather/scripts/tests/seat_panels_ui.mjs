import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// seat_panels_ui.mjs — #333 on a throwaway dashboard with a token seat as the third account (owner Amena, nights only,
// the owner keeps 35% of the week): every account shows on every screen, not just the first two. The 3D table and the 2D
// plan draw a pair of bars for each (and the legend names each), the phone's flat table has a box for each, the Limits pool
// panel and the Settings accounts say its kind, owner, mode and usage, the Computers page lists it under this PC with kind,
// owner and mode, and the phone's Computers sheet lists this PC's accounts. Stand-in usage in the state folder; no network.
// SHOTS=<folder> saves screenshots.
//
//   node tests/seat_panels_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir, homedir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'seat-panels-'));
const HOME = homedir();  // the sandbox's own home
const PORT = 8794, DAY = 86400e3, NOW = Date.now();
const DIRS = { main: '.claude', second: '.claude2', acme28: '.claude3' };
const login = (days) => JSON.stringify({ claudeAiOauth: { accessToken: 'x', refreshToken: 'y', expiresAt: 9999999999999, refreshTokenExpiresAt: NOW + days * DAY } });
for (const d of Object.values(DIRS)) mkdirSync(join(HOME, d), { recursive: true });
writeFileSync(join(HOME, '.claude', '.credentials.json'), login(26));
writeFileSync(join(HOME, '.claude2', '.credentials.json'), login(20));
const tok = 'sk-' + 'ant-oat01-' + 'P'.repeat(95);
writeFileSync(join(HOME, '.claude3', 'settings.json'), JSON.stringify({ env: { CLAUDE_CODE_OAUTH_TOKEN: tok } }));
writeFileSync(join(HOME, '.claude3', '.oauth-token.json'), JSON.stringify({ minted_at: NOW / 1000, expires_at: NOW / 1000 + 365 * 86400 }));
const STATE = join(T, 'state'); mkdirSync(STATE, { recursive: true });
const iso = (h) => new Date(NOW + h * 3600e3).toISOString();
const U = { main: [0, 91, 60], second: [33, 6, 140], acme28: [11, 54, 50] };
for (const [n, [f, w, h]] of Object.entries(U)) writeFileSync(join(STATE, `usage-${DIRS[n]}.json`), JSON.stringify({
  ok: true, at: NOW / 1000, ttl: 99999, five_hour: f, seven_day: w, five_hour_resets: iso(3), seven_day_resets: iso(h), ...(n === 'acme28' ? { via: 'probe', kind: 'token' } : {}) }));
const CFG = join(T, 'config'), DB = join(T, 'q.db');
writeFileSync(CFG, `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=${Object.entries(DIRS).map(([n, d]) => `${n}=${HOME}/${d}`).join(',')}\n`
  + 'TARGET_PRESENT=main=5,second=4,acme28=4\nTARGET_AWAY=main=5,second=4,acme28=4\nACCOUNT_OWNERS=acme28=Amena\nACCOUNT_MODES=acme28=nights\n'
  + 'LAUNCH_CAP_7D=acme28=60\nHARD_CAP_7D=acme28=65\nOPQ_USAGE_URL=http://127.0.0.1:9/\n');
const env = { ...process.env, OPQ_DB: DB, OPQ_STATE: STATE, OPQ_CONFIG: CFG, OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_USAGE_URL: 'http://127.0.0.1:9/' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED', 'CLAUDE_CODE_OAUTH_TOKEN']) delete env[k];
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const sql = (s) => execFileSync('python3', ['-c', 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.executescript(sys.argv[2]); c.commit()', DB, s], { env });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

q('add', 'a task here', '--go');
q('node', 'ls');  // makes the nodes tables
const now = Date.now() / 1000;
sql(`INSERT INTO nodes(name, key_hash, os, version, joined_at, last_seen, info) VALUES ('mac-mini', 'x', 'macOS', '0.9.0', ${now - 86400}, ${now - 20},
  '${JSON.stringify({ health: { mem_pct: 40, mem_gb: 48 }, accounts: [{ name: 'seat-2', kind: 'token', five_hour: 10, seven_day: 22 }], workspaces: [], sessions: [], slots: 3 })}');`);
const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
const NAMES = ['main', 'second', 'acme28'];
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  const st = JSON.parse(execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`], { encoding: 'utf8' }));
  check('/api/state lists all three', st.accounts.map(a => a.name).join() === NAMES.join(), st.accounts.map(a => a.name));
  const r = st.accounts.find(a => a.name === 'acme28') || {};
  check('… the token seat with its kind, owner and mode', r.credential && r.credential.kind === 'token' && r.owner === 'Amena' && r.mode === 'nights' && r.keeps === 35, [r.credential, r.owner, r.mode, r.keeps]);
  const ms = JSON.parse(execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/m/state`], { encoding: 'utf8' }));
  const mr = ms.accounts.find(a => a.name === 'acme28') || {};
  check('/api/m/state: the phone gets its kind, owner and mode', mr.kind === 'token' && mr.owner === 'Amena' && mr.mode === 'nights' && mr.keeps === 35, mr);

  browser = await chromium.launch();
  const errors = [];
  const open = async (path, vp) => { const pg = await browser.newPage({ viewport: vp }); pg.setDefaultTimeout(15000); pg.on('pageerror', e => errors.push(path + ': ' + e));
    await pg.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 }); return pg; };
  const accts = (pg, sel) => pg.$$eval(sel, es => [...new Set(es.map(e => e.dataset.acct))]);

  // the scenes
  for (const route of ['/3d', '/2d']) {
    const p = await open(route, { width: 1440, height: 900 });
    check(`${route}: bars for each of the three accounts`, await until(async () => (await accts(p, '[data-kind="acct"][data-acct]')).sort().join() === [...NAMES].sort().join()), await accts(p, '[data-kind="acct"][data-acct]'));
    await p.waitForTimeout(1200);
    const lg = await p.$$eval('#lg-acct [data-acct]', es => es.map(e => e.dataset.acct));
    check(`${route}: the legend names each`, lg.join() === NAMES.join(), lg);
    const fill = await p.$$eval('[data-kind="acct"][data-acct="acme28"]', es => es.map(e => e.textContent).join(' '));
    check(`${route}: the seat's bars carry its usage (11% five-hour, 54% week)`, /11/.test(fill) && /54/.test(fill), fill);
    const boxes = await p.$$eval('[data-kind="acct"][data-acct]', es => es.map(e => { const b = e.getBoundingClientRect(); return { a: e.dataset.acct, x: b.x, y: b.y, w: b.width, h: b.height }; }).filter(b => b.w > 0 && b.x >= 0 && b.x + b.w <= innerWidth + 1));
    check(`${route}: the seat's bars are on screen`, boxes.some(b => b.a === 'acme28'), boxes.filter(b => b.a === 'acme28'));
    if (SHOTS) await p.screenshot({ path: join(SHOTS, `seat-scene${route.replace('/', '-')}.png`) });
    await p.close();
  }

  // the desk's text view: the pool, Settings
  const p = await open('/text', { width: 1440, height: 1000 });
  await p.waitForSelector('#limits .acct.pool');
  const rows = await p.$$eval('#limits .acct.pool', rs => rs.map(r => ({ name: r.dataset.acct, t: r.innerText.replace(/\s+/g, ' ') })));
  check('Limits pool: a row for each account', rows.map(r => r.name).sort().join() === [...NAMES].sort().join(), rows.map(r => r.name));
  const rt = (rows.find(r => r.name === 'acme28') || {}).t || '';
  check('… the seat: kind, owner, nights only, what the owner keeps, usage', /Amena · nights only · 1-year token/.test(rt) && /owner keeps 35%/.test(rt) && /left/.test(rt), rt);
  await p.click('#settings-btn');
  await p.waitForSelector('dialog[open] .set-acc[data-acct="acme28"]');
  const sa = await p.$eval('dialog[open] .set-acc[data-acct="acme28"]', e => e.innerText.replace(/\s+/g, ' '));
  check('Settings › Accounts: a card for the seat with its usage and token line', /now: 5-hour 11% · week 54%/.test(sa) && /token/i.test(sa), sa);
  await p.keyboard.press('Escape');

  // the Computers page: this PC's accounts with kind, owner and mode
  await p.goto(`http://localhost:${PORT}/text#nodes`, { waitUntil: 'domcontentloaded' });
  await p.reload({ waitUntil: 'domcontentloaded' });
  await p.waitForSelector('#nd-page[open] .nd-card[data-node="here"]');
  const here = await p.$eval('#nd-page .nd-card[data-node="here"]', e => e.innerText.replace(/\s+/g, ' '));
  check('Computers page: this PC lists all three', NAMES.every(n => here.includes(n)), here);
  check('… the seat with its kind, owner and mode', /acme28 Amena · nights only, keeps 35%/.test(here) && /1-year token/.test(here), here);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'seat-nodes-desk.png') });
  await p.close();

  // the phone: the 3D scene, the flat table, the Computers sheet
  const m = await open('/m', { width: 390, height: 844 });
  check('phone 3D: bars for each', await until(async () => (await accts(m, '[data-kind="acct"][data-acct]')).sort().join() === [...NAMES].sort().join()), await accts(m, '[data-kind="acct"][data-acct]'));
  await m.click('text=2D');
  await m.waitForSelector('.fl-acct[data-acct="acme28"]');
  const flat = await m.$$eval('.fl-acct', es => es.map(e => ({ a: e.dataset.acct, t: e.innerText.replace(/\s+/g, ' ') })));
  check('phone 2D: a box for each account', flat.map(f => f.a).sort().join() === [...NAMES].sort().join(), flat.map(f => f.a));
  const ft = (flat.find(f => f.a === 'acme28') || {}).t || '';
  check('… the seat: its tag and its usage', /1-year token · Amena · nights only/.test(ft) && /11%/.test(ft) && /54%/.test(ft), ft);
  const over = await m.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  check('… no sideways scroll', over <= 1, over);
  if (SHOTS) await m.screenshot({ path: join(SHOTS, 'seat-phone-flat.png') });
  await m.close();
  const m2 = await open('/m', { width: 390, height: 844 });  // a fresh page: the 3D table with its ⋯ button
  await m2.waitForTimeout(1800);
  const more = await m2.$('[aria-label="This phone"]');
  if (more) await more.click();
  const line = await until(async () => (await m2.$('#m-sheet')) && /Computers/.test(await m2.$eval('#m-sheet', e => e.innerText)), 6000);
  if (line) {
    await m2.click('#m-sheet .line:has-text("Computers") button');
    await m2.waitForSelector('#m-computers[open]');
    const t = await m2.$eval('#m-computers [data-node="here"]', e => e.innerText.replace(/\s+/g, ' '));
    check('phone Computers sheet: this PC lists all three accounts', NAMES.every(n => t.includes(n)), t);
    check('… the seat: 1-year token, Amena, nights only, its week', /acme28 · 1-year token · Amena · nights only, owner keeps 35%/.test(t) && /week 54%/.test(t), t);
    if (SHOTS) await m2.screenshot({ path: join(SHOTS, 'seat-phone-computers.png') });
  } else check('phone: the ⋯ sheet has a Computers line', false);
  check('no page errors', errors.length === 0, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
}
if (fails.length) { console.log('FAIL\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('seat panels ui ok');
