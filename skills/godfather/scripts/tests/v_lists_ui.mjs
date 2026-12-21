import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_lists_ui.mjs: the new interface's Lists page (/v#/lists), desk and phone, on a throwaway dashboard filled by
// tests/lists_sample.py. The rail has every open list with its "waiting on you" count and the archived one; a list shows its
// open items, the signal tag only on what waits on the operator; a tick and an untick, an add, Waiting on…, Make a task, a
// parent ticked with open work under it (asks, then ticks all), Waiting on you across lists, a search; every change reaches
// the server as POST /api/lists/item. page-lists.css has no hex colour; at 390 px dark nothing is wider than the phone.
// SHOTS=<folder> also saves screenshots.
//
//   tests/run-ui.sh v_lists      PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-lists-ui-'));
const PORT = 8853, BASE = `http://localhost:${PORT}`;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
execFileSync('python3', [join(S, 'tests', 'lists_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const lists = async () => (await (await fetch(BASE + '/api/lists')).json()).lists;
const item = async (slug, n) => (await lists()).find(l => l.slug === slug).items.find(i => i.n === n);
// errors from this page (another page's script still being written is not this test's business)
const mine = (errs) => errs.filter(e => !/^SyntaxError/.test(e) || /page-lists/.test(e));

const css = readFileSync(join(S, 'ui', 'page-lists.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
check('page-lists.css has no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css), css.match(/#[0-9a-fA-F]{3,8}\b/g));

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `${BASE}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  const L0 = await lists();
  const tue = L0.find(l => l.slug === 'tuesday');
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`${BASE}/v#/lists`, { waitUntil: 'load' });
  await p.waitForSelector('.lists-row');

  // the rail: each open list with its count, the archived one under "Archived", the first list chosen
  const rail = await p.$$eval('.lists-rail .lists-li[data-list]', as => as.map(a => ({ slug: a.dataset.list, you: (a.querySelector('.navcount') || {}).textContent || '', cur: a.getAttribute('aria-current') })));
  check('the rail has every list', rail.length === L0.length && L0.every(l => rail.some(r => r.slug === l.slug)), rail.map(r => r.slug));
  check('the rail counts what waits on you', L0.filter(l => l.counts.you).every(l => rail.find(r => r.slug === l.slug).you === String(l.counts.you)), rail);
  check('the archived list sits under Archived', (await p.textContent('.lists-sub')) === 'Archived');
  check('the first open list is chosen', rail.find(r => r.cur === 'true').slug === 'tuesday', rail.find(r => r.cur === 'true'));
  check('the list says how many are open', (await p.textContent('.lists-about')).startsWith(`${tue.counts.open} open, ${tue.counts.you} need your decision.`), await p.textContent('.lists-about'));
  const rows = await p.$$('.lists-main .lists-row');
  check('Open shows the open items', rows.length === tue.counts.open, rows.length);
  check('the signal tag is only on what waits on you', (await p.$$('.lists-main .tag')).length === tue.counts.you, (await p.$$('.lists-main .tag')).length);
  check('an item made a task links to it', (await p.getAttribute('.lists-row[data-n="1"] a.lists-task', 'href')) === `#/task/${tue.items[0].task_id}`);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'lists-desk-dark.png') });

  // tick, then untick
  await p.click('.lists-row[data-n="3"] .lists-tick');
  check('a tick reaches the server', await until(async () => (await item('tuesday', 3)).status === 'done'), (await item('tuesday', 3)).status);
  check('… and the ticked item leaves Open', await until(async () => !(await p.$('.lists-main .lists-row[data-n="3"]'))));
  await p.click('.lists-f[data-filter="closed"]');
  await p.click('.lists-row[data-n="3"] .lists-tick');
  check('an untick reopens it', await until(async () => (await item('tuesday', 3)).status === 'open'), (await item('tuesday', 3)).status);
  await p.click('.lists-f[data-filter="open"]');

  // add one
  await p.fill('.lists-addin', 'Ask the trainers about the new rubric');
  await p.press('.lists-addin', 'Enter');
  check('an added item reaches the server', await until(async () => (await lists()).find(l => l.slug === 'tuesday').items.some(i => i.text === 'Ask the trainers about the new rubric' && i.added_by === 'you')));
  check('… and shows in the list', await until(async () => (await p.textContent('.lists-items')).includes('Ask the trainers about the new rubric')));

  // ⋯: the full item, Waiting on…, Make a task
  await p.click('.lists-row[data-n="4"] .lists-dots');
  await p.waitForSelector('.lists-row[data-n="4"] .lists-more');
  check('an opened item shows its history', (await p.textContent('.lists-row[data-n="4"] .lists-hist')).includes('added'));
  await p.click('.lists-row[data-n="4"] button:has-text("Waiting on…")');
  await p.fill('.lists-row[data-n="4"] .words input', 'data lead');
  await p.press('.lists-row[data-n="4"] .words input', 'Enter');
  check('Waiting on… reaches the server', await until(async () => (await item('tuesday', 4)).waiting_on === 'data lead'), await item('tuesday', 4));
  await until(async () => (await p.textContent('.lists-row[data-n="4"] .lists-right')).includes('Waiting on data lead'));
  check('… and the row says who', (await p.textContent('.lists-row[data-n="4"] .lists-right')).includes('Waiting on data lead'));
  await p.click('.lists-row[data-n="5"] .lists-txt');
  await p.click('.lists-row[data-n="5"] button:has-text("Make a task")');
  check('Make a task links a new task', await until(async () => { const i = await item('tuesday', 5); return i.status === 'task' && i.task_id; }), await item('tuesday', 5));

  // a parent with open work under it asks first, then ticks all
  await p.click('.lists-li[data-list="platform"]');
  await until(async () => (await p.textContent('.lists-ht h2')) === 'Platform clean-up');
  const d7 = await p.$eval('.lists-row[data-n="7"]', r => r.style.getPropertyValue('--d').trim() + '/' + parseFloat(getComputedStyle(r).paddingLeft)); check('sub-items sit under their parent', d7.startsWith('1/') && parseFloat(d7.split('/')[1]) > 25, d7);
  await p.click('.lists-row[data-n="6"] .lists-tick');
  await p.waitForSelector('.lists-row[data-n="6"] .lists-ask');
  check('the parent is not ticked yet', (await item('platform', 6)).status === 'open');
  await p.click('.lists-row[data-n="6"] [data-ask="all"]');
  check('Tick all closes the parent and what is under it', await until(async () => (await item('platform', 6)).closed && (await item('platform', 7)).closed && (await item('platform', 8)).closed));

  // Waiting on you, across every list; a search
  await p.goto(`${BASE}/v#/lists/you`); await p.reload();
  await p.waitForSelector('.lists-group');
  const youNow = (await (await fetch(BASE + '/api/lists')).json()).you;
  check('Waiting on you gathers every list', (await p.$$('.lists-main .lists-row')).length === youNow && (await p.$$('.lists-group')).length >= 2, [(await p.$$('.lists-main .lists-row')).length, youNow]);
  await p.fill('.lists-search', 'rubric');
  check('a search looks through every list', await until(async () => (await p.textContent('.lists-ht h2')) === 'Search' && (await p.$$('.lists-main .lists-row')).length >= 2));
  check('no page errors', mine(errors).length === 0, errors);

  // light, then the phone in the dark: the list first, the other lists under it, nothing wider than the screen
  if (SHOTS) { const l = await browser.newPage({ viewport: { width: 1440, height: 900 } }); await l.goto(`${BASE}/v?theme=light#/lists`); await l.waitForSelector('.lists-row'); await l.screenshot({ path: join(SHOTS, 'lists-desk-light.png') }); await l.close(); }
  const m = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: 'dark' });
  const merr = []; m.on('pageerror', e => merr.push(String(e)));
  await m.goto(`${BASE}/v?theme=dark#/lists/follow-ups`, { waitUntil: 'load' });
  await m.waitForSelector('.lists-row');
  check('the phone shows the list before the rail', await m.evaluate(() => document.querySelector('.lists-main').getBoundingClientRect().top < document.querySelector('.lists-rail').getBoundingClientRect().top));
  check('the phone shows the chosen list', (await m.textContent('.lists-ht h2')) === "Today's follow-ups");
  check('nothing is wider than the phone', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
  await m.click('.lists-row[data-n="2"] .lists-tick');
  check('a tick on the phone reaches the server', await until(async () => (await item('follow-ups', 2)).status === 'done'));
  if (SHOTS) await m.screenshot({ path: join(SHOTS, 'lists-phone-dark.png'), fullPage: true });
  check('no page errors on the phone', mine(merr).length === 0, merr);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_lists_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_lists_ui');
