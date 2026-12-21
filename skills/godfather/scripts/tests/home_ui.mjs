import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// home_ui.mjs — #125 on a throwaway dashboard filled by home_sample.py (a week of readings through the real engine):
// Home is the first tab (on a desk the queue page stays the first page; on a phone Home is, HOME_FIRST=phone); the
// header counts the monitors and the Home tab says how many are red; Home shows the morning line, the red cards (silent
// with its "since"), the inbox in one block per monitor (#225: the newest item's monitor first; its name opens its tile;
// its group, an exact "N new", 5 items on a desk and "N more from" it, its own mark seen; phone numbers masked; Open, Make
// a task, Dismiss, mark all seen), the tiles by group in every state (normal, high, red, learning, couldn't read, draft,
// inbox) with Approve on a draft; a tile opens with its readings and Pause; Quiet for today and Make a task on a red card;
// + Set up a monitor puts the words in the chat; the Schedules page lists the monitors; on the scene page (the main
// dashboard) Home's headings keep a gap before their counts and the blocks' strips show; it fits a phone, 3 items a block.
// SHOTS=<folder> also saves screenshots.
//
//   node tests/home_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'home-ui-'));
const PORT = 8793;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nMONITOR_ENV=${T}/monitors.env\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const d = new Date(); const NOW = Math.floor(new Date(d.getFullYear(), d.getMonth(), d.getDate(), 13, 2, 0).getTime() / 1000);
const seeded = JSON.parse(execFileSync('python3', [join(S, 'tests', 'home_sample.py'), '--now', String(NOW), '--sheet'], { env, encoding: 'utf8' }).trim().split('\n').pop());
const py = (code) => execFileSync('python3', ['-c', `import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); ${code}`], { encoding: 'utf8' }).trim();
const one = (sql) => py(`r=c.execute(${JSON.stringify(sql)}).fetchone(); print(r[0] if r else '')`);
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 12000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
check('the sample has every kind of monitor', seeded.monitors >= 14 && seeded.counts.red >= 2 && seeded.counts.draft === 1, seeded);

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  p.setDefaultTimeout(15000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  p.on('dialog', dl => dl.accept());
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p.waitForSelector('#mon-line');
  check('desk: the queue page stays the first page', await p.isHidden('#home-host') && await p.isVisible('.grid'));
  check('the header counts the monitors', /14 monitors · \d+ red/.test(await p.textContent('#mon-line')), await p.textContent('#mon-line'));
  check('the Home tab says how many are red', /\d+ red/.test(await p.textContent('#home-red')), await p.textContent('#home-red'));
  check('Home is the first tab', (await p.$eval('header nav', n => n.firstElementChild.id)) === 'home-btn');

  await p.click('#home-btn');
  await p.waitForSelector('#home-host .hm-tile');
  check('Home: the queue page hides, the address says #home', await p.isHidden('.grid') && p.url().endsWith('#home'), p.url());
  check('the morning line', /Red now/.test(await p.textContent('.hm-morning')), await p.textContent('.hm-morning'));
  const reds = await p.$$eval('.hm-redcard', els => els.map(e => e.innerText));
  check('red cards: what is red', reds.length >= 2 && reds.some(r => /5xx answers/.test(r)), reds);
  check('… silent says since when', reds.some(r => /silent 4 h \(since 09:02\)/.test(r)), reds);
  // the inbox, one block per monitor (#225): the monitor with the newest item first
  const SHEET = Number(one("select id from monitors where name='Bug sheet: new rows'")), REPORTS = Number(one("select id from monitors where name='Reports'"));
  const blockInfo = () => p.$$eval('.hm-block', els => els.map(e => ({ id: Number(e.dataset.mon), name: e.querySelector('.hm-bname').textContent,
    grp: (e.querySelector('.hm-grp') || {}).textContent || '', n: e.querySelector('.hm-bn').textContent, items: [...e.querySelectorAll('.hm-item')].map(i => i.innerText),
    chips: e.querySelectorAll('.hm-item .hm-chip').length, more: (e.querySelector('.hm-more') || {}).textContent || '' })));
  const blocks = await blockInfo();
  check('the inbox: one block per monitor, the newest item\'s monitor first', blocks.map(b => b.id).join() === `${SHEET},${REPORTS}`, blocks.map(b => [b.id, b.name]));
  const [bs, br] = blocks.length === 2 ? blocks : [{ items: [] }, { items: [] }];
  check('… each block: its monitor, its group, exactly how many are new', bs.name === 'Bug sheet: new rows' && bs.grp === 'Region A' && bs.n === '8 new'
    && br.name === 'Reports' && br.grp === 'Reports' && br.n === '4 new', blocks.map(b => [b.name, b.grp, b.n]));
  check('… the total and mark all seen stay on top', /^12 · mark all seen$/.test((await p.textContent('.hm-inbox > h2 .count')).trim()), await p.textContent('.hm-inbox > h2 .count'));
  check('… newest first in a block: 5 on a desk, then "3 more from" it', bs.items.length === 5 && /quiz timer/.test(bs.items[0]) && /Library button/.test(bs.items[1])
    && bs.more === '3 more from Bug sheet: new rows', [bs.items.length, bs.items[0], bs.more]);
  check('… a block of 4 shows all 4, newest first, no "more"', br.items.length === 4 && /white/.test(br.items[0]) && /observe link/.test(br.items[3]) && !br.more, [br.items, br.more]);
  check('… an item no longer repeats its monitor\'s name', bs.chips === 0 && br.chips === 0 && !bs.items.some(t => t.includes('Bug sheet')), bs.items[0]);
  check('… phone numbers masked', br.items.some(t => /\[phone\]/.test(t)) && !br.items.some(t => /1234567/.test(t)), br.items);
  const gap = await p.$eval('.hm-inbox > h2', h2 => h2.querySelector('.count').getBoundingClientRect().left - h2.firstElementChild.getBoundingClientRect().right);
  check('… a gap before the heading\'s count', gap >= 6, gap);
  const cls = await p.$$eval('.hm-tile', els => els.map(e => e.className));
  for (const c of ['normal', 'amber', 'red', 'learning', 'error', 'draft', 'inbox']) check(`a ${c} tile`, cls.some(x => x.split(' ').includes(c)), cls);
  const groups = await p.$$eval('.hm-groups > section', els => els.map(e => e.dataset.group));
  check('tiles by group, in the order they were made', groups.join('|') === 'Region A|Region B|Bot|Reports', groups);
  check('a sparkline on number tiles', (await p.$$('.hm-tile.normal svg polyline')).length >= 5);
  check('an error tile says why', /couldn't read · 2 tries/.test(await p.textContent('.hm-tile.error')) && /refused the key/.test(await p.textContent('.hm-tile.error')),
    await p.textContent('.hm-tile.error'));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'home-desk.png'), fullPage: true });
  await p.click(`.hm-block[data-mon="${SHEET}"] .hm-more`);
  check('"3 more from" opens that block only', await until(async () => (await p.$$(`.hm-block[data-mon="${SHEET}"] .hm-item`)).length === 8)
    && (await p.$$(`.hm-block[data-mon="${REPORTS}"] .hm-item`)).length === 4 && !(await p.$(`.hm-block[data-mon="${SHEET}"] .hm-more`)));
  await p.click(`.hm-block[data-mon="${REPORTS}"] .hm-bname`);
  check('a block\'s name opens its monitor\'s tile', await until(async () => /Reports/.test(await p.textContent('#hm-dlg[open] .hd b')) && await p.isVisible('#hm-dlg .hm-kv')));
  await p.click('#hm-dlg button:has-text("Close")');

  // an item's buttons
  const R = `.hm-block[data-mon="${REPORTS}"] .hm-item`;
  const first = await p.getAttribute(`${R} >> nth=0`, 'data-item');
  await p.click(`${R} >> nth=0 >> button:has-text("Open")`);
  await p.waitForSelector('#hm-dlg[open]');
  check('Open: the whole report', /stays white/.test(await p.textContent('#hm-dlg')), await p.textContent('#hm-dlg'));
  check('… and it is seen', await until(() => one(`select status from monitor_items where id=${first}`) === 'seen'));
  await p.click('#hm-dlg button:has-text("Close")');
  check('… its block counts one fewer', await until(async () => (await p.$$(R)).length === 3 && /^3 new$/.test(await p.textContent(`.hm-block[data-mon="${REPORTS}"] .hm-bn`))));
  check('an opened block stays open after a refresh', (await p.$$(`.hm-block[data-mon="${SHEET}"] .hm-item`)).length === 8);
  const second = await p.getAttribute(`${R} >> nth=0`, 'data-item');
  await p.click(`${R} >> nth=0 >> button:has-text("Make a task")`);
  check('Make a task: a queued task with the report', await until(() => one(`select status from monitor_items where id=${second}`) === 'task'
    && /quiz show/.test(one('select body from tasks order by id desc limit 1'))), one('select body from tasks order by id desc limit 1'));
  await until(async () => (await p.$$(R)).length === 2);
  const third = await p.getAttribute(`${R} >> nth=0`, 'data-item');
  await p.click(`${R} >> nth=0 >> button:has-text("Dismiss")`);
  check('Dismiss', await until(() => one(`select status from monitor_items where id=${third}`) === 'dismissed'));
  await until(async () => (await p.$$(R)).length === 1);
  // a block's own mark seen: that monitor only
  await p.click(`.hm-block[data-mon="${SHEET}"] .hm-seen`);
  check('a block\'s mark seen clears only its monitor', await until(() => one(`select count(*) from monitor_items where monitor_id=${SHEET} and status='new'`) === '0')
    && one(`select count(*) from monitor_items where monitor_id=${REPORTS} and status='new'`) === '1');
  check('… its block goes, the other stays, the total follows', await until(async () => (await p.$$('.hm-block')).length === 1
    && /^1 ·/.test((await p.textContent('.hm-inbox > h2 .count')).trim())), await p.textContent('.hm-inbox > h2 .count'));
  await p.click('.hm-inbox h2 button:has-text("mark all seen")');
  check('mark all seen', await until(() => one("select count(*) from monitor_items where status='new'") === '0'));
  check('… then nothing new', await until(async () => /Nothing new since you looked/.test(await p.textContent('.hm-inbox'))));


  // a draft: Approve
  const draft = await p.getAttribute('.hm-tile.draft', 'data-id');
  await p.click('.hm-tile.draft button:has-text("Approve")');
  check('Approve a draft: it is on', await until(() => one(`select status from monitors where id=${draft}`) === 'on'));

  // a red card: Quiet for today, Make a task
  const red5xx = await p.getAttribute('.hm-redcard:has-text("5xx")', 'data-id');
  await p.click('.hm-redcard:has-text("5xx") button:has-text("Quiet for today")');
  check('Quiet for today', await until(() => Number(one(`select coalesce(quiet_until,0) from monitors where id=${red5xx}`)) > Date.now() / 1000));
  await p.click('.hm-redcard:has-text("5xx") button:has-text("Make a task")');
  check('Make a task from red: a P1 task saying what', await until(() => /^Monitor red: Bot · 5xx/.test(one('select title from tasks order by id desc limit 1'))
    && one('select prio from tasks order by id desc limit 1') === '1'), one('select title from tasks order by id desc limit 1'));

  // a tile opened
  await p.click('.hm-tile:has-text("Errors, last hour") .tname');
  await p.waitForSelector('#hm-dlg[open] .hm-reads');
  const rows = await p.$$('#hm-dlg .hm-reads tr');
  check('a tile opens with its readings', rows.length >= 12, rows.length);
  check('… what it reads and when it turns red', /Red when/.test(await p.textContent('#hm-dlg')) && /no model/.test(await p.textContent('#hm-dlg')));
  const opened = await p.$eval('#hm-dlg .hd b', b => b.textContent);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'home-tile.png') });
  // Pause refreshes the open tile; held back here so Close lands first: the late refresh must not reopen the window
  await p.route('**/api/mon/*', async (r) => { await new Promise(res => setTimeout(res, 1500)); await r.continue(); });
  await p.click('#hm-dlg button:has-text("Pause")');
  check('Pause from the tile', await until(() => py(`print(c.execute("select count(*) from monitors where status='paused'").fetchone()[0])`) === '1'), opened);
  await p.click('#hm-dlg button:has-text("Close")');
  await p.waitForTimeout(2500);
  check('a refresh that lands after Close never reopens the tile', !(await p.isVisible('#hm-dlg[open]')));
  await p.unroute('**/api/mon/*');
  if (await p.isVisible('#hm-dlg[open]')) await p.click('#hm-dlg button:has-text("Close")');  // so the rest still runs

  // + Set up a monitor: the words wait in the chat box
  await p.click('#hm-setup');
  check('Set up a monitor: the chat opens with the words', await until(async () => (await p.inputValue('#chat-input')) === 'Set up a monitor for '), await p.inputValue('#chat-input'));
  await p.keyboard.press('Escape'); await p.keyboard.press('Escape');  // #359: leave the box, then close the chat

  // the Schedules page lists them
  await p.click('#schedules-btn');
  await p.waitForSelector('#sch-page[open]');
  const mrows = await p.$$eval('#sch-page tbody tr[data-src="monitor"]', trs => trs.map(t => t.innerText));
  check('Schedules lists the monitors, no model', mrows.length >= 13 && mrows.every(r => /no model/.test(r)), mrows.slice(0, 2));
  await p.click('#sch-page .hd button:has-text("Close")');
  await p.click('#queue-btn');
  check('Queue: back to the queue page', await p.isVisible('.grid') && await p.isHidden('#home-host'));

  // the scene page, the main dashboard: Home over the table (#225: there its headings ran into their counts and its chips
  // had no fill, the page having none of the text view's panel styles)
  py(`c.execute("update monitor_items set status='new', done_at=null where monitor_id in (${SHEET}, ${REPORTS}) and status='seen'"); c.commit()`);
  const sc = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  sc.setDefaultTimeout(15000); sc.on('pageerror', e => errors.push(String(e)));
  await sc.goto(`http://localhost:${PORT}/3d#home`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  check('scene: Home over the table, a block per monitor', await until(async () => (await sc.$$('#home-over:not([hidden]) .hm-block')).length === 2, 20000));
  const gaps = await sc.$$eval('#home-host section > h2', hs => hs.filter(x => x.querySelector('.count')).map(x => [x.firstElementChild.textContent,
    Math.round(x.querySelector('.count').getBoundingClientRect().left - x.firstElementChild.getBoundingClientRect().right)]));
  check('scene: no heading runs into its count', gaps.length >= 5 && gaps.every(([, g]) => g >= 6), gaps);
  const fills = await sc.evaluate(() => ['.hm-bh', '.hm-grp'].map(q => getComputedStyle(document.querySelector(q)).backgroundColor));
  check('scene: the blocks\' strips and group chips have a fill', fills.every(c => c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent'), fills);
  if (SHOTS) {
    await sc.screenshot({ path: join(SHOTS, 'home-scene.png') });
    const dk = await browser.newPage({ viewport: { width: 1400, height: 1000 }, colorScheme: 'dark' });
    await dk.goto(`http://localhost:${PORT}/3d#home`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await until(async () => (await dk.$$('#home-over:not([hidden]) .hm-block')).length === 2, 20000);
    await dk.waitForTimeout(800);
    await dk.screenshot({ path: join(SHOTS, 'home-scene-dark.png') });
    await dk.close();
  }
  await sc.close();

  // on a phone: Home first, and it fits
  const ph = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  ph.setDefaultTimeout(15000); ph.on('pageerror', e => errors.push(String(e)));
  await ph.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  check('phone: Home is the first page', await until(async () => await ph.isVisible('#home-host .hm-tile'), 10000));
  const over = await ph.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth);
  check('phone: no sideways scroll', over <= 1, over);
  const cols = await ph.$eval('.hm-tiles', g => getComputedStyle(g).gridTemplateColumns.split(' ').length);
  check('phone: tiles two to a row', cols === 2, cols);
  const capped = await ph.$$eval('.hm-block', els => els.map(e => [e.querySelectorAll('.hm-item').length, (e.querySelector('.hm-more') || {}).textContent || '']));
  check('phone: 3 items a block, then "N more from" it', capped.length === 2 && capped[0][0] === 3 && capped[0][1] === '5 more from Bug sheet: new rows'
    && capped[1][0] === 2 && !capped[1][1], capped);
  const tooSmall = await ph.$$eval('#home-host button', bs => bs.filter(b => b.offsetParent && !b.classList.contains('tname') && b.getBoundingClientRect().height < 39).map(b => b.textContent));
  check('phone: buttons big enough to tap', tooSmall.length === 0, tooSmall);
  const spill = await ph.$$eval('.hm-tile', ts => ts.filter(t => t.scrollWidth > t.clientWidth + 1).map(t => t.innerText.slice(0, 30)));
  check('phone: nothing spills out of a tile', spill.length === 0, spill);
  if (SHOTS) await ph.screenshot({ path: join(SHOTS, 'home-phone.png'), fullPage: true });
  await ph.goto(`http://localhost:${PORT}/text#queue`, { waitUntil: 'domcontentloaded' });
  await ph.waitForSelector('#mon-line');
  await ph.waitForTimeout(600);
  check('phone: /#queue opens the queue', await ph.isHidden('#home-host'));
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
}
if (fails.length) { console.log(fails.map(f => 'FAIL ' + f).join('\n')); process.exit(1); }
console.log('ok: home');
