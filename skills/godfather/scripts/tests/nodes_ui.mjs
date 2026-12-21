import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// nodes_ui.mjs — #263 step 1 on a throwaway dashboard: with no other computer nothing changes (the Computers panel stays
// hidden); with one, the panel lists this PC and it; the Nodes page (/#nodes) shows a card per computer with its
// accounts' bars and what runs there, makes a join code for a new one, pauses one, offers "Move here" for a task waiting
// on a quiet one, and fits a phone; the phone's ⋯ sheet has a Computers line that opens its own sheet.
// SHOTS=<folder> also saves screenshots.
//
//   node tests/nodes_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'nodes-ui-'));
const PORT = 8791;
const HOME = join(T, 'home'), PROJ = join(HOME, 'work', 'app');
mkdirSync(join(HOME, '.config', 'remote-sessions'), { recursive: true }); mkdirSync(PROJ, { recursive: true });
writeFileSync(join(HOME, '.config', 'remote-sessions', 'config'), `PROJECT_DIR=${PROJ}\n`);
const CFG = join(T, 'config'), DB = join(T, 'q.db');
writeFileSync(CFG, `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${HOME}/.claude\nWORKSPACE_NAME=app\nOPQ_USAGE_URL=http://127.0.0.1:9/\n`);
const env = { ...process.env, HOME, OPQ_DB: DB, OPQ_STATE: join(T, 'state'), OPQ_CONFIG: CFG, OPQ_DATA: join(T, 'data'), OPQ_NO_KICK: '1',
  OPQ_USAGE_URL: 'http://127.0.0.1:9/' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const sql = (s) => execFileSync('python3', ['-c', `import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.executescript(sys.argv[2]); c.commit()`, DB, s], { env });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

q('add', 'a task here', '--go');
q('node', 'ls');  // makes the tables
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
  check('no other computer: the Computers panel stays hidden (as today)', await p.$eval('#nodes-panel', e => e.hidden));

  // two computers join (one online, one quiet for an hour with a task waiting on it)
  const now = Date.now() / 1000;
  const info = (accts, mem) => JSON.stringify({ health: { mem_pct: mem, mem_gb: 48 }, accounts: accts, workspaces: ['app'], sessions: [], slots: 3 }).replace(/'/g, "''");
  sql(`INSERT INTO nodes(name, key_hash, os, version, joined_at, last_seen, info) VALUES
    ('mac-mini', 'x', 'macOS', '0.8.0', ${now - 86400}, ${now - 20}, '${info([{ name: 'seat-2', kind: 'token', five_hour: 10, seven_day: 22 }, { name: 'seat-3', kind: 'token', five_hour: 44, seven_day: 70 }], 48)}'),
    ('old-laptop', 'y', 'Linux', '0.8.0', ${now - 86400}, ${now - 3600}, '${info([{ name: 'seat-4', kind: 'token', five_hour: null, seven_day: 5 }], 30)}');`);
  q('add', 'Speed up the image resizer', '--go', '--node', 'old-laptop');
  sql(`UPDATE tasks SET status='running', session='q2-speed-up', started_at=${now - 4000} WHERE title LIKE 'Speed up%';`);
  await p.reload({ waitUntil: 'domcontentloaded' });
  await until(async () => !(await p.$eval('#nodes-panel', e => e.hidden)), 8000);
  const rows = await p.$$eval('#nodes [data-node]', els => els.map(e => e.innerText.replace(/\s+/g, ' ')));
  check('the Computers panel: this PC, then each computer with its state', rows.length === 3 && /this PC.*hub/.test(rows[0])
    && /mac-mini.*running.*memory 48%/.test(rows[1]) && /old-laptop.*offline since/.test(rows[2]), rows);

  // the Nodes page
  await p.click('#nodes-open');
  await p.waitForSelector('#nd-page[open]');
  const cards = await p.$$eval('#nd-page .nd-card[data-node]', els => els.map(e => ({ n: e.dataset.node, t: e.innerText.replace(/\s+/g, ' ') })));
  check('a card per computer, this PC first', cards.map(c => c.n).join() === 'here,mac-mini,old-laptop', cards.map(c => c.n));
  const mac = (cards.find(c => c.n === 'mac-mini') || {}).t || '';
  check('…its accounts with their kind, and its health', /seat-2/.test(mac) && /1-year token/.test(mac) && /macOS/.test(mac) && /memory 48%/.test(mac) && /online/.test(mac), mac);
  const old = (cards.find(c => c.n === 'old-laptop') || {}).t || '';
  check('…a quiet one says so, with what waits on it and Move here', /offline/.test(old) && /Speed up the image resizer/.test(old) && /Move here/.test(old), old);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'nodes-desk.png'), fullPage: true });

  // + Computer: a join code on this screen
  await p.fill('#nd-page input[aria-label="Name"]', 'laptop');
  await p.click('#nd-page button:has-text("Make a join code")');
  await p.waitForSelector('#nd-page .nd-code');
  const code = await p.$eval('#nd-page .nd-code', e => e.textContent);
  const cmd = await p.$eval('#nd-page .nd-cmd', e => e.textContent);
  check('+ Computer: a join code (four parts) and the commands to run there', /^[A-Z]+-[A-Z]+-\d\d-[A-Z]+$/.test(code)
    && cmd.includes(`q node join`) && cmd.includes(code) && cmd.includes('--name laptop') && cmd.includes('./setup.sh --node'), { code, cmd });
  check('…and the hub has it waiting', /a join code for laptop/.test(q('node', 'ls')));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'nodes-code.png') });

  // Pause, then Move here
  await p.click('#nd-page .nd-card[data-node="mac-mini"] button:has-text("Pause")');
  check('Pause: nothing new goes to it', await until(() => /mac-mini\s+paused/.test(q('node', 'ls')), 6000), q('node', 'ls'));
  await p.waitForTimeout(600);
  await p.click('#nd-page .nd-card[data-node="old-laptop"] button:has-text("Move here")');
  check('Move here: the task waiting on a quiet computer starts fresh on this PC',
    await until(() => /node:\s*$|^#2 .*ready/m.test(q('show', '2')) && !/old-laptop/.test(q('show', '2').split('── body')[0]), 6000), q('show', '2').slice(0, 400));

  // a phone's width
  await p.setViewportSize({ width: 390, height: 844 });
  await p.waitForTimeout(400);
  const fit = await p.$eval('#nd-page', e => ({ w: e.scrollWidth, cw: e.clientWidth }));
  check('the page fits a phone (no sideways scroll)', fit.w <= fit.cw + 1, fit);
  await p.keyboard.press('Escape');

  // the phone app: ⋯ › Computers
  const m = await browser.newPage({ viewport: { width: 390, height: 844 } });
  m.on('pageerror', e => errors.push('phone: ' + String(e)));
  await m.goto(`http://localhost:${PORT}/m`, { waitUntil: 'domcontentloaded' });
  await m.waitForTimeout(1800);
  const more = await m.$('[aria-label="More"], #m-more, button[aria-label="This phone"], .m-more');
  if (more) await more.click();
  const line = await until(async () => (await m.$('#m-sheet')) && /Computers/.test(await m.$eval('#m-sheet', e => e.innerText)), 6000);
  check('phone: the ⋯ sheet has a Computers line', line);
  if (line) {
    await m.click('#m-sheet .line:has-text("Computers") button');
    await m.waitForSelector('#m-computers[open]');
    const t = await m.$eval('#m-computers', e => e.innerText.replace(/\s+/g, ' '));
    check('…its sheet: each computer, its accounts\' week, Pause/Resume, no Revoke', /mac-mini/.test(t) && /seat-2/.test(t) && /week 22%/.test(t)
      && /Resume|Pause/.test(t) && !/Revoke/.test(t), t);
    if (SHOTS) await m.screenshot({ path: join(SHOTS, 'nodes-phone.png') });
  }
  check('no page errors', errors.length === 0, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
}
if (fails.length) { console.log('FAIL\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('nodes ui ok');
