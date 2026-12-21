import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// workspaces_ui.mjs — #43 Phase 3 on a throwaway dashboard: with one workspace the dashboard looks as it does today
// (no chips, no filter); the Workspaces page (/#workspaces) adds one, checking the folder as you type (exists and
// yours, git, CLAUDE.md, trusted on every account; "/" refused); with two, a chip on each card, Needs you and While
// you were away rows, and a filter over the queue that this device remembers; the page fits a phone.
// SHOTS=<folder> also saves screenshots.
//
//   node tests/workspaces_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'ws-ui-'));
const PORT = 8789;
const HOME = join(T, 'home'), PROJ = join(HOME, 'work', 'agent-home'), PKG = join(HOME, 'src', 'pkg');
mkdirSync(join(HOME, '.config', 'remote-sessions'), { recursive: true }); mkdirSync(PROJ, { recursive: true }); mkdirSync(PKG, { recursive: true });
writeFileSync(join(HOME, '.config', 'remote-sessions', 'config'), `PROJECT_DIR=${PROJ}\n`);
execFileSync('git', ['init', '-q', '-b', 'main', PKG]);
execFileSync('git', ['-C', PKG, 'remote', 'add', 'origin', 'https://github.com/example-org/pkg.git']);
const CFG = join(T, 'config');
writeFileSync(CFG, `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${HOME}/.claude,second=${HOME}/.claude2\nWORKSPACE_NAME=Agent home\nTRUST_DIRS=${PROJ}\n`);
const env = { ...process.env, HOME, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: CFG, OPQ_DATA: join(T, 'data'), OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

q('add', 'a home task', '--go');
q('add', 'another home task');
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
  await p.waitForTimeout(1800);
  const one = await p.evaluate(() => ({ chips: document.querySelectorAll('.ws').length, bar: document.getElementById('ws-bar-host').children.length,
    cards: document.querySelectorAll('#board .card').length }));
  check('one workspace: no chips, no filter (as today)', one.chips === 0 && one.bar === 0 && one.cards === 2, one);

  // the Workspaces page, checking the folder as you type
  await p.goto(`http://localhost:${PORT}/text#workspaces`, { waitUntil: 'domcontentloaded' });
  await p.waitForSelector('#ws-page[open]', { timeout: 8000 });
  const rows = await p.$$eval('#ws-page .ws-row', els => els.map(e => e.innerText));
  check('the page lists the default', rows.length === 1 && /Agent home/.test(rows[0]) && /default/.test(rows[0]), rows);
  await p.fill('#ws-page input[aria-label="Name"]', 'Pkg');
  await p.fill('#ws-page input[aria-label="Folder"]', '/');
  await p.waitForTimeout(900);
  const bad = await p.$eval('#ws-page', d => ({ checks: d.querySelector('.ws-checks').innerText, add: d.querySelector('button.primary').disabled }));
  check('"/" is refused, Add stays off', /whole computer/.test(bad.checks) && bad.add, bad);
  await p.fill('#ws-page input[aria-label="Folder"]', PKG);
  await p.waitForTimeout(900);
  const good = await p.$eval('#ws-page', d => ({ checks: d.querySelector('.ws-checks').innerText, add: d.querySelector('button.primary').disabled }));
  check('the checks: yours, git, no CLAUDE.md, trusted on each account', /exists and you own it/.test(good.checks) && /git repo: on main, origin example-org\/pkg/.test(good.checks)
    && /No CLAUDE\.md/.test(good.checks) && /Trusted on main/.test(good.checks) && /Trusted on second/.test(good.checks) && !good.add, good);
  await p.fill('#ws-page input[aria-label="What goes here"]', 'the package: the queue and the dashboard');
  await p.click('#ws-page .ws-seg[data-k="changes"] button:has-text("A branch")');
  await p.click('#ws-page .ws-seg[data-k="account"] button:has-text("second")');
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'workspaces-add-desk.png') });
  await p.click('#ws-page button.primary');
  const ws = () => JSON.parse(execFileSync('python3', ['-c', `import sys,json; sys.path.insert(0, ${JSON.stringify(S)}); import opq; print(json.dumps(opq.workspaces(opq.db())))`], { env, encoding: 'utf8' }));
  check('Add stores it with its defaults', await until(() => ws().some(w => w.name === 'Pkg' && w.changes === 'branch' && w.account === 'second' && w.about.startsWith('the package'))), ws());
  check('… and trusts it on every account', readFileSync(CFG, 'utf8').includes(PKG), readFileSync(CFG, 'utf8'));
  check('… and lists it', await until(async () => (await p.$$eval('#ws-page .ws-row', els => els.length)) === 2));
  await p.click('#ws-page .hd button');

  // two workspaces: chips and a filter
  q('add', 'fix the package dashboard', '--go', '--workspace', 'Pkg');
  await p.evaluate(() => load(true)); await p.waitForTimeout(800);
  const two = await p.evaluate(() => ({ cards: [...document.querySelectorAll('#board .card')].map(c => (c.querySelector('.ws') || {}).textContent || ''),
    bar: [...document.querySelectorAll('#ws-bar-host .f')].map(b => b.textContent) }));
  check('two workspaces: a chip on every card', two.cards.length === 3 && two.cards.every(Boolean) && two.cards.filter(x => x === 'Pkg').length === 1, two.cards);
  check('… and a filter with the open counts', JSON.stringify(two.bar) === JSON.stringify(['All 3', 'Agent home 2', 'Pkg 1', '+ Workspace']), two.bar);
  await p.click('#ws-bar-host .f[data-ws]:has-text("Pkg")');
  await p.waitForTimeout(500);
  const only = await p.$$eval('#board .card', cs => cs.map(c => c.querySelector('.t').textContent));
  check('the filter shows only that workspace', only.length === 1 && /package dashboard/.test(only[0]), only);
  await p.reload({ waitUntil: 'domcontentloaded' }); await p.waitForTimeout(1500);
  const kept = await p.$$eval('#board .card', cs => cs.length);
  check('… and this device remembers it', kept === 1, kept);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'workspaces-desk-filter.png') });
  await p.click('#ws-bar-host .f:has-text("All")'); await p.waitForTimeout(400);

  // Needs you and Finished carry the chip (#132: Needs you opens from its button)
  const id = Number(q('ls', '--all').split('\n').find(l => /package dashboard/.test(l)).match(/#(\d+)/)[1]);
  execFileSync('python3', [join(S, 'q'), 'park', String(id), 'Which colour for the chips?', '--ask', 'Which colour for the chips?', '--open'], { env: { ...env, OPQ_ROLE: 'worker', OPQ_TASK: String(id) } });
  await p.evaluate(() => load(true)); await p.waitForTimeout(800);
  await p.click('#side-btns [data-side="needs"]'); await p.waitForSelector(`#needs .nd[data-task="${id}"]`);
  const nd = await p.$eval(`#needs .nd[data-task="${id}"]`, e => (e.querySelector('.ws') || {}).textContent || '');
  check('a Needs you row carries its workspace', nd === 'Pkg', nd);
  await p.keyboard.press('Escape'); await p.waitForTimeout(300);

  // on a phone
  await p.setViewportSize({ width: 375, height: 812 }); await p.waitForTimeout(400);
  await p.evaluate(() => GF.openWorkspaces(S, () => load(true))); await p.waitForTimeout(500);
  const over = await p.evaluate(() => { const d = document.getElementById('ws-page'); return [d.scrollWidth - d.clientWidth, document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth]; });
  check('phone: the page fits', over[0] <= 1 && over[1] <= 1, over);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'workspaces-phone.png') });
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('workspaces ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('workspaces ui ok (one workspace looks as today; the page adds one with live checks; chips, a remembered filter, needs rows; phone)');
