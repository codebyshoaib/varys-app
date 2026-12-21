import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// settings_ui.mjs — #58 on a throwaway dashboard: one Settings button, in the same corner of the classic view and the 3D
// view at 1280 and 375 px, opening the same surface: every group (Appearance, Accounts, Machine, Schedule, Workspaces,
// Queue, Set in the file, Recent changes), each row with its line and its keys; the editors mounted (account cards
// without their sessions grid, theme cards, off-hours); Find; an edit checked as you type, saved to the config and listed
// in Recent changes; a bad memory pair blocking Save; sessions at once saved through the limits editor's endpoint; the
// hash links; no sideways scroll on a phone. SHOTS=<folder> also saves screenshots.
//
//   node tests/settings_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'set-ui-'));
const PORT = 8784;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nACCOUNTS=main=${T}/main,second=${T}/second\nTARGET_PRESENT=main=1,second=1\nTARGET_AWAY=main=2,second=2\n`);
mkdirSync(join(T, 'godfather'));
writeFileSync(join(T, 'godfather', 'OPERATOR.md'), '# The operator: standing rules\n');
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const cfg = () => readFileSync(join(T, 'config'), 'utf8');
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const GROUPS = ['appearance', 'accounts', 'machine', 'schedule', 'phone', 'workspaces', 'queue', 'file', 'changes'];  // #197: Phone

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const errors = [];
  const page = async (path, w, hgt) => {
    const p = await browser.newPage({ viewport: { width: w, height: hgt }, colorScheme: 'light' });
    p.setDefaultTimeout(8000);
    p.on('pageerror', e => errors.push(`${path} ${w}: ${e}`));
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await p.waitForTimeout(1500);
    return p;
  };
  // where the gear sits: its distance from the top and from the right edge of the window
  const corner = (p) => p.$eval('#settings-btn', b => { const r = b.getBoundingClientRect(); return { top: Math.round(r.top), right: Math.round(innerWidth - r.right), w: Math.round(r.width), visible: r.width > 0 && getComputedStyle(b).visibility !== 'hidden' }; });
  const open = async (p) => { await p.click('#settings-btn'); await p.waitForSelector('#settings-page[open] .set-row'); };
  const groups = (p) => p.$$eval('#settings-page .set-grp', ss => ss.map(s => s.dataset.g));
  const over = (p) => p.evaluate(() => { const d = document.getElementById('settings-page'), c = d && d.querySelector('.set-content');
    return [d ? d.scrollWidth - d.clientWidth : 0, c ? c.scrollWidth - c.clientWidth : 0, document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth]; });

  // ── classic, desk ──
  const c = await page('/text', 1280, 900);
  check('classic: no Personalise button any more', !(await c.$('#personalise-btn')));
  const navOrder = await c.$$eval('header nav > *', xs => xs.filter(x => getComputedStyle(x).display !== 'none').map(x => x.id || x.textContent.trim()));
  check('classic: Settings is the last button of the tool bar', navOrder[navOrder.length - 1] === 'settings-btn' && navOrder.includes('stats-btn') && navOrder.includes('schedules-btn'), navOrder);
  const cDesk = await corner(c);
  check('classic desk: the gear is in the top-right corner', cDesk.visible && cDesk.top < 60 && cDesk.right < 40, cDesk);
  await open(c);
  check('classic: every group, then Recent changes', JSON.stringify(await groups(c)) === JSON.stringify(GROUPS), await groups(c));
  const rows = await c.$$eval('#settings-page .set-row', rs => rs.map(r => ({ id: r.dataset.row, lab: (r.querySelector('.lab') || {}).textContent, help: (r.querySelector('.help') || {}).textContent,
    keys: [...r.querySelectorAll('.keys code')].map(x => x.textContent) })));
  check('every row has a label and a line on what it does', rows.length > 30 && rows.every(r => r.lab && r.help), rows.filter(r => !r.lab || !r.help));
  const allKeys = rows.flatMap(r => r.keys);
  // #57 (merged in 0.3.0): the memory lines are % of RAM; the older GB row hides once the % key exists
  check('the older GB memory row is hidden', !allKeys.includes('MEM_LAUNCH_GB'), allKeys.filter(x => x.startsWith('MEM_')));
  for (const k of ['LOAD_LAUNCH', 'MEM_LAUNCH_PCT', 'SESSION_MEM_HIGH_PCT', 'QUEUE_MEM_MAX_PCT', 'OFF_DAYS', 'OFF_DATES', 'TARGET_PRESENT', 'LAUNCH_CAP', 'THEME', 'OFF_HOURS', 'PLANNER_MODEL', 'WORKER_MODEL', 'GATE_DB_CLIENTS', 'TRUST_DIRS', 'UI_PORT'])
    check(`the key ${k} shows once`, allKeys.filter(x => x === k).length === 1, allKeys.filter(x => x === k).length);
  check('the account cards are the limits editor, one per account, without the sessions grid',
    JSON.stringify(await c.$$eval('#settings-page .set-acc', xs => xs.map(x => x.dataset.acct))) === '["main","second"]'
    && (await c.$$('#settings-page .set-acc .lim-ed')).length === 2 && !(await c.$('#settings-page .set-acc input[aria-label="Sessions while you\'re here"]')));
  check('the theme cards are mounted', (await c.$$('#settings-page [data-row="theme"] .th-card')).length === 6);
  check('the persona form is mounted', !!(await c.$('#settings-page [data-row="persona"] input[aria-label="Name"]')));
  check('off-hours is mounted', !!(await c.$('#settings-page [data-row="offhours"] .oh input.oh-start')));
  // the merged release (0.3.0): #53's days and dates off are in that same control; #57's memory editor is mounted once for
  // its three rows, drawn from the page's machine state, and saves through /api/memory
  check("off-hours carries #53's days off and dates off", (await c.$$('#settings-page [data-row="offhours"] .oh-days button')).length === 7
    && !!(await c.$('#settings-page [data-row="offhours"] .oh-dates')));
  check('no editor failed to draw', !/didn't draw/.test(await c.textContent('#settings-page .set-content')), await c.$$eval('#settings-page .set-row .rc > .err', xs => xs.map(x => x.textContent)));
  check("#57's memory editor is mounted once, in the memory lines row", (await c.$$('#settings-page .mem-ed')).length === 1
    && !!(await c.$('#settings-page [data-row="mem_pct"] .mem-ed input[data-f="hold"]')) && !(await c.$('#settings-page [data-row="session_mem"]')));
  if (await c.$('#settings-page .mem-ed input[data-f="hold"]')) {
    check('… with the lines this config has', (await c.inputValue('#settings-page .mem-ed input[data-f="hold"]')) === '18', await c.inputValue('#settings-page .mem-ed input[data-f="hold"]'));
    await c.fill('#settings-page .mem-ed input[data-f="hold"]', '20');
    await c.click('#settings-page .mem-ed button.primary');
    check('the memory editor saves through /api/memory', await until(() => /^MEM_LAUNCH_PCT=20$/m.test(cfg())), cfg());
    check('… listed in Recent changes', await until(async () => /memory/i.test(await c.textContent('#settings-page #set-g-changes')) && /20/.test(await c.textContent('#settings-page #set-g-changes'))));
    check('… and drawn again from the new state', await until(async () => (await c.inputValue('#settings-page .mem-ed input[data-f="hold"]')) === '20'));
  }
  check('gate keys are read-only', !!(await c.$('#settings-page [data-row="gate_db"] .set-pill.lock')) && !(await c.$('#settings-page [data-row="gate_db"] input')));
  if (SHOTS) await c.screenshot({ path: join(SHOTS, 'settings-classic-desk.png') });

  // Find
  await c.fill('#settings-page .set-find', 'load');
  const vis = () => c.$$eval('#settings-page .set-row', rs => rs.filter(r => !r.hidden).map(r => r.dataset.row));
  check('Find narrows the rows', (await vis()).includes('load') && !(await vis()).includes('theme'), await vis());
  check('Find dims the groups with nothing', await c.$eval('#settings-page .set-nav button[data-g="appearance"]', b => b.classList.contains('none')));
  await c.fill('#settings-page .set-find', 'WORKER_MODEL');
  check('Find takes a key', JSON.stringify(await vis()) === '["worker_model"]', await vis());
  await c.fill('#settings-page .set-find', '');
  check('cleared, every row is back', (await vis()).length === rows.length, (await vis()).length);

  // an edit: checked, written, in Recent changes (#134: a row nobody changed is under its group's More)
  await c.click('#settings-page #set-g-machine .set-more > summary');
  await c.fill('#settings-page input[data-key="LOAD_LAUNCH"]', '40');
  check('out of range: the row says why and Save is off', /from 0\.1 to 16/.test(await c.textContent('#settings-page [data-row="load"] .err'))
    && await c.$eval('#settings-page .set-save', b => b.disabled));
  await c.fill('#settings-page input[data-key="LOAD_LAUNCH"]', '2.5');
  check('the save bar counts the change', /1 change/.test(await c.textContent('#settings-page .set-bar')) && !(await c.$eval('#settings-page .set-bar', b => b.hidden)));
  check('the row says edited', await c.$eval('#settings-page [data-row="load"]', r => r.classList.contains('dirty')));
  await c.click('#settings-page .set-save');
  check('saved to the config', await until(() => /^LOAD_LAUNCH=2\.5$/m.test(cfg())), cfg());
  check('Recent changes lists it', await until(async () => /Machine · CPU load 1\.5 → 2\.5 per core/.test(await c.textContent('#settings-page #set-g-changes'))));
  check('the save bar goes', await until(() => c.$eval('#settings-page .set-bar', b => b.hidden)));
  // a bad memory pair blocks Save (the GB lines until #57; its percentages after, while they are plain rows)
  const memKey = (await c.$('#settings-page input[data-key="MEM_CRITICAL_GB"]')) ? 'MEM_CRITICAL_GB' : (await c.$('#settings-page input[data-key="MEM_CRITICAL_PCT"]')) ? 'MEM_CRITICAL_PCT' : null;
  if (memKey) {
    const before = await c.inputValue(`#settings-page input[data-key="${memKey}"]`);
    await c.fill(`#settings-page input[data-key="${memKey}"]`, memKey.endsWith('GB') ? '5' : '30');
    const pair = await c.textContent(`#settings-page [data-row="${memKey.endsWith('GB') ? 'mem_gb' : 'mem_pct'}"] .err`);
    check('pause above hold: said in the row', /below Hold/.test(pair), pair);
    check('… and Save is off', await c.$eval('#settings-page .set-save', b => b.disabled));
    if (SHOTS) await c.screenshot({ path: join(SHOTS, 'settings-classic-desk-check.png') });
    await c.click('#settings-page .set-discard');
    check('Discard puts it back', (await c.inputValue(`#settings-page input[data-key="${memKey}"]`)) === before && await c.$eval('#settings-page .set-bar', b => b.hidden));
  }
  // a choice
  await c.click('#settings-page [data-key="PLANNER_MODEL"] button[data-v="sonnet"]');
  await c.click('#settings-page .set-save');
  check('a model choice saves', await until(() => /^PLANNER_MODEL=sonnet$/m.test(cfg())), cfg());
  check('… with its audit line', await until(async () => /Queue · Planner model opus → sonnet/.test(await c.textContent('#settings-page #set-g-changes'))));
  // #198: the heartbeat in view; quiet hours, a window field checked as you type (empty: none), under Schedule's More
  check('the Heartbeat row stays in view, its switch and gap', await c.$eval('#settings-page [data-row="heartbeat"]', r => !r.closest('.set-more')
    && !!r.querySelector('input[data-key="HEARTBEAT"]') && r.querySelector('input[data-key="HEARTBEAT_MIN"]').value === '8'));
  await c.click('#settings-page #set-g-schedule .set-more > summary');
  const qh = '#settings-page input[data-key="HEARTBEAT_QUIET"]';
  check('quiet hours: empty, with a hint', (await c.inputValue(qh)) === '' && (await c.getAttribute(qh, 'placeholder')) === '23:00-07:00');
  await c.fill(qh, 'nights');
  check('quiet hours: words are refused in the row, Save off', /a window such as 23:00-07:00/.test(await c.textContent('#settings-page [data-row="quiet_hours"] .err'))
    && await c.$eval('#settings-page .set-save', b => b.disabled), await c.textContent('#settings-page [data-row="quiet_hours"] .err'));
  await c.fill(qh, '23:00 - 7:00');
  await c.click('#settings-page .set-save');
  check('quiet hours: saved as a window', await until(() => /^HEARTBEAT_QUIET=23:00-07:00$/m.test(cfg())), cfg());
  check('… with its audit line', await until(async () => /Schedule · Quiet hours none → 23:00-07:00/.test(await c.textContent('#settings-page #set-g-changes'))));
  check('… shown as saved, nothing left to save', await until(async () => (await c.inputValue(qh)) === '23:00-07:00'
    && await c.$eval('#settings-page .set-bar', b => b.hidden)), await c.inputValue(qh));
  // sessions at once, through the limits editor's endpoint
  await c.fill('#settings-page input[data-ses="away"][data-acct="second"]', '0');
  check('sessions: away fewer than here is refused', /can't be fewer/.test(await c.textContent('#settings-page [data-row="sessions"]'))
    && await c.$eval('#settings-page [data-row="sessions"] button.primary', b => b.disabled));
  await c.fill('#settings-page input[data-ses="away"][data-acct="second"]', '3');
  await c.click('#settings-page [data-row="sessions"] button.primary');
  check('sessions: saved per account', await until(() => /^TARGET_AWAY=main=2,second=3$/m.test(cfg())), cfg());
  check('sessions: its audit line', await until(async () => /second · sessions while you're away 2 → 3/.test(await c.textContent('#settings-page #set-g-changes'))));
  // an account card's caps
  await c.fill('#settings-page .set-acc[data-acct="second"] input[data-f="five_hour.launch"]', '80');
  await c.click('#settings-page .set-acc[data-acct="second"] button.primary');
  check('an account card saves its caps', await until(() => /^LAUNCH_CAP=.*second=80/m.test(cfg())), cfg());
  // a theme card, while a plain edit waits in the save bar
  await c.fill('#settings-page input[data-key="AWAY_AFTER_MIN"]', '90');
  await c.click('#settings-page [data-row="theme"] .th-card[data-theme-key="harbour"]');
  check('a theme card applies at once', await until(async () => (await c.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim())) === '#e8eef3'));
  check('Recent changes: the theme under Appearance', await until(async () => /Appearance · theme paper → harbour/.test(await c.textContent('#settings-page #set-g-changes'))));
  check('an editor\'s save keeps the edit waiting in the save bar', (await c.inputValue('#settings-page input[data-key="AWAY_AFTER_MIN"]')) === '90'
    && /1 change/.test(await c.textContent('#settings-page .set-bar')), await c.inputValue('#settings-page input[data-key="AWAY_AFTER_MIN"]'));
  await c.click('#settings-page .set-discard');
  // the rail follows: a click scrolls to the group and marks it
  await c.click('#settings-page .set-nav button[data-g="queue"]');
  check('the rail jumps to a group', await until(() => c.$eval('#settings-page .set-nav button[data-g="queue"]', b => b.getAttribute('aria-current') === 'true')));
  check('… and the address names it', await until(() => c.evaluate(() => location.hash === '#settings-queue')));
  await c.click('#settings-page .set-close');
  check('Close closes, and the address forgets it', await until(async () => !(await c.$('#settings-page[open]')) && (await c.evaluate(() => location.hash)) === ''));
  await c.close();

  // hash links
  const hm = await page('/#settings-machine', 1280, 900);
  check('/#settings-machine opens Settings at Machine', await until(async () => !!(await hm.$('#settings-page[open]'))
    && await hm.$eval('#settings-page .set-nav button[data-g="machine"]', b => b.getAttribute('aria-current') === 'true')));
  await hm.close();
  const hp = await page('/#personalise', 1280, 900);
  check('/#personalise (the old link) opens Settings at Appearance', await until(async () => !!(await hp.$('#settings-page[open]'))
    && await hp.$eval('#settings-page .set-nav button[data-g="appearance"]', b => b.getAttribute('aria-current') === 'true')));
  await hp.close();

  // ── 3D, desk ──
  const d = await page('/3d', 1280, 900);
  const last = await d.$eval('nav.tools', n => [...n.children].filter(x => getComputedStyle(x).display !== 'none').pop().id);
  check('3D: Settings is the last button of the tool bar', last === 'settings-btn', last);
  const dDesk = await corner(d);
  check('3D desk: the gear in the top right of the table', dDesk.visible && dDesk.top < 60, dDesk);
  await open(d);
  check('3D: the same surface, every group', JSON.stringify(await groups(d)) === JSON.stringify(GROUPS), await groups(d));
  check('3D: the editors mount here too', (await d.$$('#settings-page .set-acc .lim-ed')).length === 2 && !!(await d.$('#settings-page [data-row="offhours"] .oh')));
  check('3D: it shows what the classic view saved', (await d.inputValue('#settings-page input[data-key="LOAD_LAUNCH"]')) === '2.5');
  await d.click('#settings-page #set-g-machine .set-more > summary');
  await d.fill('#settings-page input[data-key="DISK_MIN_GB"]', '20');
  await d.click('#settings-page .set-save');
  check('3D: an edit saves', await until(() => /^DISK_MIN_GB=20$/m.test(cfg())), cfg());
  if (SHOTS) await d.screenshot({ path: join(SHOTS, 'settings-3d-desk.png') });
  await d.close();

  // ── phones: the gear in the same corner of both views, the surface fits ──
  for (const [path, name] of [['/text', 'classic'], ['/3d', '3d']]) {
    const p = await page(path, 375, 812);
    const g = await corner(p);
    check(`${name} 375: the gear in the top-right corner`, g.visible && g.top < 40 && g.right < 30 && g.w <= 44, g);
    if (SHOTS) await p.screenshot({ path: join(SHOTS, `settings-${name}-phone-button.png`) });
    await open(p);
    const o = await over(p);
    check(`${name} 375: no sideways scroll`, o.every(x => x <= 1), o);
    check(`${name} 375: Settings fills the screen`, await p.$eval('#settings-page', x => { const r = x.getBoundingClientRect(); return r.width >= 370 && r.left <= 2; }));
    check(`${name} 375: the groups are a row of chips`, await p.$eval('#settings-page .set-nav', n => getComputedStyle(n).flexDirection === 'row'));
    await p.click('#settings-page .set-nav button[data-g="machine"]');
    await p.waitForTimeout(500);
    if (SHOTS) await p.screenshot({ path: join(SHOTS, `settings-${name}-phone.png`) });
    await p.click('#settings-page #set-g-machine .set-more > summary');
    await p.fill('#settings-page input[data-key="PSI_CRITICAL"]', '5');
    check(`${name} 375: a bad pair blocks Save here too`, await p.$eval('#settings-page .set-save', b => b.disabled));
    const o2 = await over(p);
    check(`${name} 375: still no sideways scroll with the save bar`, o2.every(x => x <= 1), o2);
    await p.close();
  }
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('settings ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('settings ui ok (one gear in the same corner of both views at 1280 and 375; every group; editors mounted; Find; checks; saves and Recent changes; hash links; phone fits)');
