import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_home_ui.mjs: the new interface's Home and Pins (/v#/home, /v#/home/pins), desk and phone, on a throwaway dashboard filled by
// tests/home_sample.py (every monitor state) and three pins. Home: the pins strip, the morning line, a row per monitor by
// group with the red ones marked, the draft the only signal tag (Approve turns it on), a monitor opened in place with its
// readings (Pause), Quiet for today on a red one, what came in (Dismiss, Mark seen). Pins: pin an address, rename, move,
// unpin. Each change reaches the server (POST /api/mon, /api/pins). page-home.css has no hex colour; at 390 px dark the
// phone's top shows Varys's state and nothing is wider than the phone. SHOTS=<folder> also saves screenshots.
//
//   tests/run-ui.sh v_home      PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-home-ui-'));
const PORT = 8863, BASE = `http://localhost:${PORT}`;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nMONITOR_ENV=${T}/monitors.env\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const d = new Date(); const NOW = Math.floor(new Date(d.getFullYear(), d.getMonth(), d.getDate(), 13, 2, 0).getTime() / 1000);
execFileSync('python3', [join(S, 'tests', 'home_sample.py'), '--now', String(NOW), '--sheet'], { env, encoding: 'utf8' });
const qpin = (...a) => execFileSync('python3', [join(S, 'q'), 'pin', ...a], { env, encoding: 'utf8' });
qpin('add', 'https://example.org/dashboards/weekly', '--title', 'Weekly dashboard');
qpin('add', 'https://claude.ai/artifact/dc-home-demo', '--title', 'DC home');
qpin('add', 'https://docs.example.org/handbook', '--title', 'Handbook');
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const get = async (path) => (await fetch(BASE + path)).json();
const mine = (errs) => errs.filter(e => !/^SyntaxError/.test(e) || /page-home/.test(e));

const css = readFileSync(join(S, 'ui', 'page-home.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
check('page-home.css has no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css), css.match(/#[0-9a-fA-F]{3,8}\b/g));

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `${BASE}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  const H0 = await get('/api/home');
  const tiles = H0.groups.flatMap(g => g.tiles);
  const draft = tiles.find(t => t.status === 'draft'), red = H0.red[0], normal = tiles.find(t => t.status === 'on' && t.kind === 'number' && t.cls === 'normal');
  check('the sample has a draft, a red one and an inbox', draft && red && H0.inbox_count > 0, { draft: !!draft, red: !!red, inbox: H0.inbox_count });
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`${BASE}/v#/home`, { waitUntil: 'load' });
  await p.waitForSelector('.home-tile');

  check('the pins strip shows the pins', (await p.$$eval('.home-pin', as => as.map(a => a.textContent))).join('|') === 'Weekly dashboard|DC home|Handbook', await p.$$eval('.home-pin', as => as.map(a => a.textContent)));
  check('a pin opens in a new tab', (await p.getAttribute('.home-pin', 'target')) === '_blank');
  check('the morning line shows', (await p.textContent('.home-morning p')) === H0.morning.text);
  check('a row per monitor', (await p.$$('.home-tile')).length === tiles.length, [(await p.$$('.home-tile')).length, tiles.length]);
  check('a group per group', (await p.$$('.home-group')).length === H0.groups.length);
  check('the red ones are marked', (await p.$$('.home-tile.red .home-dot.red')).length === tiles.filter(t => t.cls === 'red').length);
  check('the red one comes first in its group', await p.$eval(`.home-group[data-group="${red.group}"] .home-tile`, r => r.classList.contains('red')));
  check('the draft is the only signal tag', (await p.$$eval('.tag', ts => ts.map(t => t.textContent))).join() === 'Approve to start', await p.$$eval('.tag', ts => ts.map(t => t.textContent)));
  check('what came in shows, a block per monitor', (await p.$$('.home-block')).length === H0.inbox_blocks.length && (await p.$$('.home-item')).length > 0);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'home-desk-dark.png') });

  // the draft: Approve turns it on
  await p.click(`.home-tile[data-id="${draft.id}"] .home-draft .btn.primary`);
  check('Approve turns the draft on', await until(async () => (await get(`/api/mon/${draft.id}`)).tile.status === 'on'), (await get(`/api/mon/${draft.id}`)).tile.status);
  check('… and its tag goes', await until(async () => (await p.$$('.tag')).length === 0));

  // a monitor opened in place: its readings, Pause
  await p.click(`.home-tile[data-id="${normal.id}"] .home-tname`);
  await p.waitForSelector(`.home-tile[data-id="${normal.id}"] .home-kv`);
  check('an opened monitor shows its readings', (await p.$$(`.home-tile[data-id="${normal.id}"] .home-read`)).length > 0);
  await p.click(`.home-tile[data-id="${normal.id}"] .home-detail button:has-text("Pause")`);
  check('Pause reaches the server', await until(async () => (await get(`/api/mon/${normal.id}`)).tile.status === 'paused'));
  check('… and the opened monitor offers Resume', await until(async () => !!(await p.$(`.home-tile[data-id="${normal.id}"] .home-detail button:has-text("Resume")`))));

  // Quiet for today on a red one
  await p.click(`.home-tile[data-id="${red.id}"] .home-redacts button:has-text("Quiet for today")`);
  check('Quiet for today reaches the server', await until(async () => (await get('/api/home')).red.find(t => t.id === red.id).quiet === true));

  // came in: Dismiss one, Mark seen a block
  const n0 = (await get('/api/home')).inbox_count;
  const first = await p.getAttribute('.home-item', 'data-item');
  await p.hover(`.home-item[data-item="${first}"]`);
  await p.click(`.home-item[data-item="${first}"] button:has-text("Dismiss")`);
  check('Dismiss takes it out of what came in', await until(async () => (await get('/api/home')).inbox_count === n0 - 1), [(await get('/api/home')).inbox_count, n0]);
  const blk = await p.getAttribute('.home-block', 'data-mon');
  await p.click(`.home-block[data-mon="${blk}"] .home-bh button:has-text("Mark seen")`);
  check('Mark seen clears its block', await until(async () => !(await get('/api/home')).inbox_blocks.some(b => String(b.id) === blk)));
  check('no page errors on Home', mine(errors).length === 0, errors);

  // Pins: add, rename, move, unpin
  await p.click('.home-tab[href="#/home/pins"]');
  await p.waitForSelector('.home-prow');
  check('Pins lists every pin', (await p.$$('.home-prow[data-id]')).length === 3);
  await p.fill('.home-url', 'https://example.org/reports/q4');
  await p.fill('.home-title', 'Q4 report');
  await p.click('.home-padd button[type=submit]');
  check('a pinned address reaches the server', await until(async () => (await get('/api/pins')).pins.some(x => x.title === 'Q4 report')));
  check('… and shows, the form emptied', await until(async () => (await p.$$('.home-prow[data-id]')).length === 4 && (await p.inputValue('.home-url')) === ''));
  const q4 = (await get('/api/pins')).pins.find(x => x.title === 'Q4 report');
  await p.click(`.home-prow[data-id="${q4.id}"] button[aria-label="Rename"]`);
  await p.fill(`.home-prow[data-id="${q4.id}"] .home-ren input`, 'Quarterly report');
  await p.press(`.home-prow[data-id="${q4.id}"] .home-ren input`, 'Enter');
  check('Rename reaches the server', await until(async () => (await get('/api/pins')).pins.find(x => x.id === q4.id).title === 'Quarterly report'));
  await p.click(`.home-prow[data-id="${q4.id}"] button[aria-label="Move up"]`);
  check('Move up reaches the server', await until(async () => (await get('/api/pins')).pins.findIndex(x => x.id === q4.id) === 2));
  const dc = (await get('/api/pins')).pins.find(x => x.title === 'DC home');
  await p.click(`.home-prow[data-id="${dc.id}"] button[aria-label="Unpin"]`);
  check('Unpin reaches the server', await until(async () => !(await get('/api/pins')).pins.some(x => x.id === dc.id)));
  check('… and the row goes', await until(async () => !(await p.$(`.home-prow[data-id="${dc.id}"]`))));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'pins-desk-dark.png') });
  check('no page errors on Pins', mine(errors).length === 0, errors);

  if (SHOTS) { const l = await browser.newPage({ viewport: { width: 1440, height: 900 } }); await l.goto(`${BASE}/v?theme=light#/home`); await l.waitForSelector('.home-tile'); await l.screenshot({ path: join(SHOTS, 'home-desk-light.png') });
    await l.goto(`${BASE}/v?theme=light#/home/pins`); await l.waitForSelector('.home-prow'); await l.screenshot({ path: join(SHOTS, 'pins-desk-light.png') }); await l.close(); }

  // the phone, dark: Varys's state on top, nothing wider than the screen, on Home and on Pins
  const m = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: 'dark' });
  const merr = []; m.on('pageerror', e => merr.push(String(e)));
  await m.goto(`${BASE}/v?theme=dark#/home`, { waitUntil: 'load' });
  await m.waitForSelector('.home-tile');
  await until(async () => m.isVisible('.home-now'));
  check('the phone starts with Varys\'s state', await m.isVisible('.home-now'));
  check('the desk hides it', !(await p.evaluate(() => { const e = document.querySelector('.home-now'); return e && getComputedStyle(e).display !== 'none'; })));
  check('nothing is wider than the phone (Home)', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
  if (SHOTS) await m.screenshot({ path: join(SHOTS, 'home-phone-dark.png'), fullPage: true });
  await m.goto(`${BASE}/v?theme=dark#/home/pins`);
  await m.waitForSelector('.home-prow');
  check('nothing is wider than the phone (Pins)', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
  if (SHOTS) await m.screenshot({ path: join(SHOTS, 'pins-phone-dark.png'), fullPage: true });
  check('no page errors on the phone', mine(merr).length === 0, merr);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_home_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_home_ui');
