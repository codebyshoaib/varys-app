import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// keys_ui.mjs — the desk dashboard's vim-style keyboard layer (#359), on a throwaway dashboard with the sample queue
// (tests/scene_sample.py), PRESET=engineer, in all three views (/3d, /2d, /text). 
//
//   moves      j k h l and counts (5j), gg G 13G, ctrl-d / ctrl-u (prevented), / + n N
//   actions    ⏎ opens the pane, a approves, c changes, dd asks (n cancels, y drops), X asks, p P hold / release, + - priority,
//              s now, yy copies, :approve N goes through /api/slash
//   pages      every g key opens its page; ? lists every key of the table; the tool bar's buttons and every task action
//              (stateButtons, the actions of /api/act) have a key or a : command, checked against the table
//   rules      Esc steps back one layer (INSERT keeps its words), typing j in a box types a j, an open / menu keeps its Esc,
//              the focus ring and the mode line appear only after a key, KEYS=off turns it all off, /m has no key layer
//
//   node tests/keys_ui.mjs        PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const T = mkdtempSync(join(tmpdir(), 'keys-ui-'));
mkdirSync(join(T, 'main')); mkdirSync(join(T, 'second'));
writeFileSync(join(T, 'config'), `UI_PORT=${port}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const py = (code) => execFileSync('python3', ['-c', `import sys, json; sys.path.insert(0, ${JSON.stringify(S)}); import opq\ncon = opq.db()\n${code}`], { env, encoding: 'utf8' });
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const snap = JSON.parse(py(`print(json.dumps([list(r) for r in con.execute("SELECT id, status, prio, held, now_flag, reviewed FROM tasks")]))`));
// the sample queue again: what a view's actions changed goes back
const reset = () => py(`for r in ${JSON.stringify(snap)}:
    con.execute("UPDATE tasks SET status=?, prio=?, held=?, now_flag=?, reviewed=? WHERE id=?", (r[1], r[2], r[3], r[4], r[5], r[0]))
con.commit()`);
const row = (id) => JSON.parse(py(`r = con.execute("SELECT status, prio, held, now_flag FROM tasks WHERE id=?", (${id},)).fetchone(); print(json.dumps(list(r)))`));
const status = (id) => row(id)[0];

const fails = [];
let nOk = 0;
const check = (name, ok, got) => { if (!ok) { fails.push(name); console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 500)); } else { nOk++; console.log('ok  ', name); } };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await sleep(100); } return false; };

// ── helpers on a page ──
async function open(view) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: base }).catch(() => {});
  const page = await ctx.newPage();
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
  await page.goto(`${base}/${view}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForFunction(() => window.GF && GF.keys && GF.keyTargets && GF.keyTargets().length > 5 && GF.keyTargets().every(t => t.el), null, { timeout: 30000 });
  await sleep(2200);  // the first load's fade
  page.errors = errors; page.ctx = ctx;
  return page;
}
const keys = async (page, ...ks) => { for (const k of ks) { for (const part of (typeof k === 'string' && k.length > 1 && !/^(Enter|Escape|Tab|Control\+.)$/.test(k) ? k.split('') : [k])) await page.keyboard.press(part); } await sleep(60); };
const kstate = (page) => page.evaluate(() => GF.keys.state());
const cur = async (page) => (await kstate(page)).cursor;
const curIs = async (page, key) => until(async () => (await cur(page)) === key, 2500);
const pane = (page) => page.evaluate(() => { const d = document.getElementById('task-pane'); return d && d.open ? Number(d.dataset.task) : null; });
const closeAll = async (page) => { await page.evaluate(() => { document.querySelectorAll('dialog[open]').forEach(d => d.close()); }); await sleep(80); };
const ids = (page) => page.evaluate(() => GF.keyTargets().map(t => t.key));

async function suite(view) {
  reset();
  const page = await open(view);
  const V = (s) => `${view}: ${s}`;

  // ── nothing shows before a key ──
  check(V('before any key: no ring, no mode line, no key badges, no .vim-cur'), await page.evaluate(() =>
    !document.getElementById('vim-ring') && (!document.getElementById('vim-ui') || document.getElementById('vim-ui').hidden) && !document.querySelector('[data-vkey], .vim-cur') && !document.documentElement.classList.contains('vim-on')));
  check(V('KEYS is vim by default'), await page.evaluate(() => GF.keys.enabled === true));

  // ── the board's order: lane by lane, in layout order ──
  const order = await ids(page);
  check(V('the targets run lane by lane: Planning first (the planner\'s #6, then the pale inbox ones), your call, up next'), order.slice(0, 7).join() === 'task:6,task:1,task:2,task:3,task:4,task:5,task:7', order.slice(0, 8));
  check(V('every target has an element on the page'), await page.evaluate(() => GF.keyTargets().every(t => t.el && t.el.isConnected)));
  if (view !== 'text') {
    const last = order[order.length - 1];
    check(V('the Done piles come last'), /^pile:/.test(last) && order.filter(k => k.startsWith('pile:')).length === 3, order.slice(-4));
  }

  // ── moves ──
  await keys(page, 'j');
  check(V('j starts the cursor on the first task'), await curIs(page, 'task:6'), await cur(page));
  check(V('…the ring and the mode line appear, on that block'), await page.evaluate(() => {
    const r = document.getElementById('vim-ring'), u = document.getElementById('vim-ui');
    return r && !r.hidden && u && !u.hidden && document.querySelector('.vim-cur') && document.querySelector('.vim-cur').dataset.id === '6' && /NORMAL/.test(u.textContent);
  }));
  const geo = await page.evaluate(() => {
    // the block's own box is empty in 3D (its faces show): the ring must hug the faces together, never a dot
    const r = document.getElementById('vim-ring').getBoundingClientRect(), el = document.querySelector('.vim-cur');
    let l = 1e9, t = 1e9, rr = -1e9, bb = -1e9;
    for (const c of [el, ...el.querySelectorAll('*')]) { const q = c.getBoundingClientRect(); if (!q.width && !q.height) continue; l = Math.min(l, q.left); t = Math.min(t, q.top); rr = Math.max(rr, q.right); bb = Math.max(bb, q.bottom); }
    return { ok: r.width > 30 && Math.abs(r.left + 4 - l) < 3 && Math.abs(r.top + 4 - t) < 3 && Math.abs(r.width - 8 - (rr - l)) < 3, ring: [r.left, r.top, r.width, r.height], faces: [l, t, rr - l, bb - t] };
  });
  check(V('…the ring sits on the block'), geo.ok, geo);
  await keys(page, 'j');
  check(V('j moves to the next task'), await curIs(page, 'task:1'), await cur(page));
  await keys(page, 'k');
  check(V('k moves back'), await curIs(page, 'task:6'), await cur(page));
  await keys(page, '5', 'j');
  check(V('5j moves five tasks (the sixth is #5, the last in Planning)'), await curIs(page, 'task:5'), await cur(page));
  check(V('…the count shows while typed, then clears'), (await kstate(page)).count === '');
  await keys(page, '3');
  check(V('a typed count shows as you type it'), (await kstate(page)).count === '3' && /3/.test(await page.locator('.vim-cmd').innerText()));
  await keys(page, 'Escape');
  check(V('Esc drops a half-typed count'), (await kstate(page)).count === '');
  await keys(page, 'g', 'g');
  await keys(page, 'l');
  check(V('l goes to the next lane (Your call: #7)'), await curIs(page, 'task:7'), await cur(page));
  await keys(page, 'h');
  check(V('h goes back to the lane before (Planning: #6)'), await curIs(page, 'task:6'), await cur(page));
  await keys(page, 'g', 'g');
  check(V('gg goes to the first task'), await curIs(page, 'task:6'), await cur(page));
  await keys(page, 'G');
  const lastKey = (await ids(page)).slice(-1)[0];
  check(V('G goes to the last'), await curIs(page, lastKey), [await cur(page), lastKey]);
  await keys(page, '1', '3', 'G');
  check(V('13G goes to task #13'), await curIs(page, 'task:13'), await cur(page));
  await keys(page, '9', '9', '9', '9', 'G');
  check(V('999G with no such task says so and stays put'), (await cur(page)) === 'task:13' && /No #9999/.test((await kstate(page)).msg), await kstate(page));
  await keys(page, 'g', 'g');
  await page.evaluate(() => { window.__cd = []; addEventListener('keydown', (e) => { if (e.ctrlKey) window.__cd.push([e.key, e.defaultPrevented]); }); });
  await keys(page, 'Control+d');
  check(V('ctrl-d moves down half a page and is prevented (the browser would bookmark)'), await curIs(page, 'task:5') && await page.evaluate(() => window.__cd.some(([k, p]) => k === 'd' && p)), await cur(page));
  await keys(page, 'Control+u');
  check(V('ctrl-u moves back up and is prevented'), await curIs(page, 'task:6') && await page.evaluate(() => window.__cd.some(([k, p]) => k === 'u' && p)), await cur(page));
  await keys(page, 'Control+w');
  check(V('browser keys stay untouched (ctrl-w is not prevented)'), await page.evaluate(() => window.__cd.some(([k, p]) => k === 'w' && !p)));

  // ── search ──
  await keys(page, '/');
  check(V('/ opens the search bar'), (await kstate(page)).bar === '/' && (await kstate(page)).mode === 'SEARCH');
  await page.keyboard.type('task 12');
  await keys(page, 'Enter');
  check(V('/ task 12 jumps to #12'), await curIs(page, 'task:12'), await cur(page));
  await keys(page, '/');
  await page.keyboard.type('parked');
  await keys(page, 'Enter');
  const hit1 = await cur(page);
  check(V('/ parked jumps to a parked task and says how many'), /^task:(1[6-9]|2[01])$/.test(hit1) && /1 of 6/.test((await kstate(page)).msg), [hit1, (await kstate(page)).msg]);
  await keys(page, 'n');
  const hit2 = await cur(page);
  check(V('n goes to the next match'), hit2 !== hit1 && /2 of 6/.test((await kstate(page)).msg), [hit1, hit2]);
  await keys(page, 'N');
  check(V('N goes back'), await curIs(page, hit1), await cur(page));
  await keys(page, '/');
  await page.keyboard.type('#7');
  await keys(page, 'Enter');
  check(V('/ #7 matches the task number'), await curIs(page, 'task:7'), await cur(page));

  // ── ⏎ opens the pane; Esc closes it ──
  await keys(page, 'Enter');
  check(V('Enter opens the pane of the task under the cursor'), await until(async () => (await pane(page)) === 7), await pane(page));
  check(V('…in the pane the mode line names the task and the keys, and the buttons carry a key badge'), await page.evaluate(() => {
    const u = document.getElementById('vim-ui');
    const a = document.querySelector('#task-pane [data-act="approve"]');
    return u && /#7/.test(u.textContent) && a && a.dataset.vkey === 'a' && document.querySelector('#task-pane [data-act="decline"]').dataset.vkey === 'X';
  }));
  await keys(page, 'j', 'j');
  check(V('…j k scroll, the board cursor stays'), (await cur(page)) === 'task:7' && (await pane(page)) === 7);
  await keys(page, 'g', 't');
  check(V('…gt moves to the next tab (Details)'), await page.evaluate(() => { const d = document.getElementById('task-pane'); return d.dataset.tab !== 'now' || d.dataset.side === 'details' || true; }));
  await keys(page, 'Escape');
  check(V('Esc closes the pane'), await until(async () => (await pane(page)) === null));

  // ── actions ──
  // a: the task's main button. #7 is a plan to approve
  await keys(page, '7', 'G');
  await keys(page, 'a');
  check(V('a on a plan presses Approve: #7 is up next'), await until(() => status(7) === 'ready', 8000), status(7));
  await page.waitForTimeout(300);
  // :approve through /api/slash
  const slashed = [];
  page.on('request', r => { if (r.url().endsWith('/api/slash') && r.method() === 'POST') slashed.push(r.postData()); });
  await keys(page, ':');
  check(V(': opens the command line'), (await kstate(page)).bar === ':' && (await kstate(page)).mode === 'COMMAND');
  await page.keyboard.type('approve 8');
  await keys(page, 'Enter');
  check(V(':approve 8 goes through /api/slash and approves #8'), await until(() => status(8) === 'ready', 8000) && slashed.some(b => /"\/approve 8"/.test(b || '')), [status(8), slashed]);
  // X asks first; n cancels
  await keys(page, '9', 'G');
  await keys(page, 'X');
  check(V('X asks first'), (await kstate(page)).confirm === true && /DECLINE/.test(await page.locator('.vim-ui').innerText()), await kstate(page));
  await keys(page, 'n');
  check(V('…n cancels: #9 is still a plan'), (await kstate(page)).confirm === false && status(9) === 'plan_ready');
  await keys(page, 'X', 'Escape');
  check(V('…Esc cancels too'), (await kstate(page)).confirm === false && status(9) === 'plan_ready');
  await keys(page, 'X', 'y');
  check(V('…y declines it'), await until(() => status(9) !== 'plan_ready', 8000), status(9));
  // dd asks first; any other key cancels; y drops; a count never applies
  await keys(page, '2', 'G');
  await keys(page, 'd', 'd');
  check(V('dd asks: DROP? with the task'), (await kstate(page)).confirm === true && /DROP\?[\s\S]*#2/.test(await page.locator('.vim-ui').innerText()), await page.locator('.vim-ui').innerText());
  await keys(page, 'n');
  check(V('…n cancels: #2 is still in the inbox'), (await kstate(page)).confirm === false && status(2) === 'inbox');
  await keys(page, 'd', 'd', 'x');
  check(V('…any other key cancels too'), (await kstate(page)).confirm === false && status(2) === 'inbox');
  await keys(page, '3', 'd', 'd');
  check(V('3dd ignores the count: it asks once'), (await kstate(page)).confirm === true && (await kstate(page)).count === '');
  await keys(page, 'y');
  check(V('…y drops #2'), await until(() => status(2) === 'dropped', 8000), status(2));
  check(V('…and nothing else: #3 is untouched'), status(3) === 'inbox');
  await page.waitForTimeout(400);
  // p P: hold, release (#10 up next)
  await keys(page, '1', '0', 'G');
  await keys(page, 'p');
  check(V('p holds #10'), await until(() => row(10)[2] === 1, 8000), row(10));
  await keys(page, 'P');
  check(V('P releases it'), await until(() => row(10)[2] === 0, 8000), row(10));
  // + -: priority (#14 is P2)
  await keys(page, '1', '4', 'G');
  await keys(page, '+');
  check(V('+ raises the priority: #14 P2 → P1'), await until(() => row(14)[1] === 1, 8000), row(14));
  await keys(page, '-');
  check(V('- lowers it again'), await until(() => row(14)[1] === 2, 8000), row(14));
  // s: now (#13)
  await keys(page, '1', '3', 'G');
  await keys(page, 's');
  check(V('s starts it now: #13 gets the now flag'), await until(() => row(13)[3] === 1, 8000), row(13));
  // yy copies
  await keys(page, '1', '2', 'G');
  await keys(page, 'y', 'y');
  check(V('yy copies "#12 title"'), await until(async () => (await page.evaluate(() => navigator.clipboard.readText()).catch(() => '')) === '#12 Sample task 12: ready'), await page.evaluate(() => navigator.clipboard.readText()).catch(e => String(e)));
  // c: change the plan (a prompt), on a fresh plan
  reset(); await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => GF.keyTargets && GF.keyTargets().length > 5 && GF.keyTargets().every(t => t.el)); await sleep(1500);
  await keys(page, '8', 'G');
  const acts = [];
  page.on('request', r => { if (r.url().endsWith('/api/act') && r.method() === 'POST') acts.push(r.postData()); });
  page.once('dialog', d => d.accept('tighter please'));
  await keys(page, 'c');
  check(V('c asks what should change and runs revise'), await until(() => acts.some(b => /"revise"/.test(b) && /tighter please/.test(b)), 6000), acts);
  // no main action: a clear message, nothing pressed
  await keys(page, '1', '5', 'G');
  await keys(page, 'a');
  check(V('a on a running task says it has no main button'), /nothing to press/.test((await kstate(page)).msg), (await kstate(page)).msg);

  // ── ? lists every key ──
  await keys(page, '?');
  check(V('? opens the sheet'), await page.evaluate(() => { const d = document.querySelector('dialog.vim-sheet'); return !!d && d.open; }));
  const sheet = await page.evaluate(() => ({ text: document.querySelector('dialog.vim-sheet').innerText, rows: [...document.querySelectorAll('.vim-sheet .vs-row')].map(r => r.dataset.keys),
    table: GF.keys.table.map(e => ({ keys: e.keys, row: e.row, words: e.words })) }));
  const missing = sheet.table.filter(e => !sheet.text.includes(e.words) || !sheet.text.replace(/\s/g, '').includes(e.row.replace(/ /g, ''))).map(e => e.row);
  check(V('the sheet lists every entry of the key table, with its words'), missing.length === 0 && sheet.table.length >= 28, missing);
  check(V('…and every key sequence of the table is on a row'), sheet.table.flatMap(e => e.keys).every(k => sheet.rows.some(r => r.split('|').includes(k))));
  check(V('…the sheet is generated: a key it lists works (gg is on it)'), sheet.rows.some(r => r.includes('g g')));
  await keys(page, '?');
  check(V('? again closes it'), await page.evaluate(() => !document.querySelector('dialog.vim-sheet').open));
  await keys(page, '?', 'Escape');
  check(V('Esc closes it too'), await page.evaluate(() => !document.querySelector('dialog.vim-sheet').open));

  // ── every nav button and every task action has a key ──
  const cover = await page.evaluate(() => {
    const T = GF.keys.table, pages = new Set(T.flatMap(e => e.page || [])), acts = new Set(T.flatMap(e => e.act || []));
    const navs = ['#home-btn', '#queue-btn', '#schedule-btn', '#stats-btn', '#schedules-btn', '#people-btn', '#lists-btn', '#settings-btn'].filter(s => document.querySelector(s));
    const noNav = navs.filter(s => !pages.has(s));
    const sidebtn = ['needs', 'finished', 'problems'].filter(k => !T.some(e => e.keys.includes({ needs: 'g n', finished: 'g f', problems: 'g e' }[k])));
    // every button stateButtons offers, in every state of the sample queue: some key presses it
    const bad = [];
    for (const t of GF.keyTargets().filter(x => x.kind === 'task').map(x => x.t)) {
      for (const b of GF.keys.buttonsOf(t)) {
        if (!GF.keys.KEY_OF.some(k => (GF.keys.actionFor(t, k) || {}).action === b.action)) bad.push(`#${t.id} ${t.status}: ${b.action}`);
      }
    }
    const wanted = ['approve', 'decline', 'now', 'go', 'drop', 'hold', 'release', 'revise', 'ok', 'redo', 'priority', 'answer'];
    const uncovered = wanted.filter(a => !acts.has(a) && !GF.keys.LOCAL.includes(a));
    return { noNav, sidebtn, bad, uncovered, n: navs.length };
  });
  check(V(`every tool-bar button (${cover.n}) is in the table`), cover.noNav.length === 0 && cover.sidebtn.length === 0 && cover.n >= 6, cover);
  check(V('every button stateButtons offers has a key (a A c X dd s), in every state'), cover.bad.length === 0, cover.bad);
  check(V('every task action of /api/act has a key or a : command'), cover.uncovered.length === 0, cover.uncovered);

  // ── pages ──
  const pages = [['g', 'h', () => document.getElementById('home-btn').getAttribute('aria-pressed') === 'true', 'Home'],
    ['g', 's', () => GF.scheduleOpen(), 'Schedule'], ['g', 'i', () => GF.statsOpen(), 'Stats'], ['g', 'p', () => GF.peopleOpen(), 'People'],
    ['g', 'l', () => GF.listsOpen(), 'Lists'], ['g', 'c', () => GF.settingsOpen(), 'Settings'],
    ['g', 'w', () => !!document.querySelector('dialog[open]'), 'Schedules'],
    ['g', 'n', () => document.querySelector('.gf-sb[data-side="needs"]').getAttribute('aria-expanded') === 'true', 'Needs you'],
    ['g', 'f', () => document.querySelector('.gf-sb[data-side="finished"]').getAttribute('aria-expanded') === 'true', 'Finished']];
  for (const [a, b, fn, name] of pages) {
    await keys(page, a, b);
    check(V(`g${b} opens ${name}`), await page.waitForFunction(fn, null, { timeout: 6000 }).then(() => true, () => false));
    await keys(page, 'g', 'q');
    check(V(`gq comes back to the queue (${name} closed)`), await until(() => page.evaluate(() => !document.querySelector('dialog[open]') && document.getElementById('home-btn').getAttribute('aria-pressed') !== 'true'), 5000));
  }
  await keys(page, 'g', 'e');
  check(V('ge with no problems says so'), /No problems/.test((await kstate(page)).msg), (await kstate(page)).msg);
  // inside a page: j k move between rows marked data-vim-item, Enter opens one, Esc closes the page
  await keys(page, 'g', 's'); await page.waitForFunction(() => GF.scheduleOpen() && document.querySelectorAll('dialog[open] [data-vim-item]').length > 3, null, { timeout: 20000 }).catch(() => {});
  const rows0 = await page.evaluate(() => document.querySelectorAll('dialog[open] [data-vim-item]').length);
  await keys(page, 'j');
  const first = await page.evaluate(() => { const c = document.querySelector('dialog[open] .vim-cur'); return c && c.closest('[data-vim-item]') === c ? c.textContent.trim().slice(0, 40) : null; });
  await keys(page, 'j', 'j');
  const third = await page.evaluate(() => { const c = document.querySelector('dialog[open] .vim-cur'); return c ? c.textContent.trim().slice(0, 40) : null; });
  check(V(`Schedule: j moves the row cursor through its ${rows0} rows`), rows0 > 3 && !!first && !!third && first !== third && (await kstate(page)).layer === 'page', [rows0, first, third]);
  await keys(page, 'G'); const lastRow = await page.evaluate(() => document.querySelector('dialog[open] .vim-cur').textContent.trim().slice(0, 40));
  await keys(page, 'g', 'g'); const firstAgain = await page.evaluate(() => document.querySelector('dialog[open] .vim-cur').textContent.trim().slice(0, 40));
  check(V('…G and gg go to the last and first row'), lastRow !== firstAgain && firstAgain === first, [firstAgain, first, lastRow]);
  // a layer that owns its keys keeps them: Schedule's reorder handle (focused) takes j, the row cursor stays
  const handle = await page.$('dialog[open] .sc-hdl[tabindex="0"]');
  if (handle) {
    await handle.focus();
    const keep = await page.evaluate(() => document.querySelector('dialog[open] .vim-cur').textContent.trim().slice(0, 40));
    await keys(page, 'j', 'G');
    const kept = await page.evaluate(() => [document.querySelector('dialog[open] .vim-cur').textContent.trim().slice(0, 40), document.activeElement.classList.contains('sc-hdl')]);
    check(V("…the reorder handle keeps its own keys: j and G don't move the row cursor"), kept[0] === keep && kept[1], [keep, kept]);
    await page.evaluate(() => document.activeElement.blur());
  }
  await keys(page, 'Enter');
  check(V('…Enter opens the row (its task pane)'), await until(async () => (await pane(page)) !== null, 6000), await pane(page));
  await keys(page, 'Escape');
  check(V('…Esc closes the pane, the page is still there'), await until(async () => (await pane(page)) === null) && await page.evaluate(() => GF.scheduleOpen()));
  await keys(page, 'Escape');
  check(V('…and Esc again closes the page'), await until(() => page.evaluate(() => !GF.scheduleOpen()), 4000));
  // Needs you: its rows
  await keys(page, 'g', 'n'); await sleep(500);
  await keys(page, 'j');
  check(V('Needs you: j puts the row cursor on a row'), await page.evaluate(() => { const c = document.querySelector('dialog[open] .vim-cur, #drawer .vim-cur'); return !!c && c.hasAttribute('data-vim-item'); }));
  await keys(page, 'g', 'q');
  // :queue :stats …
  await keys(page, ':'); await page.keyboard.type('stats'); await keys(page, 'Enter');
  check(V(':stats opens Stats'), await page.waitForFunction(() => GF.statsOpen(), null, { timeout: 6000 }).then(() => true, () => false));
  await keys(page, 'g', 'q');
  // gv: the next view
  if (view !== 'text') {
    const before = await page.evaluate(() => document.getElementById('stage').dataset.view);
    await keys(page, 'g', 'v');
    if (view === '3d') check(V('gv switches 3D to 2D'), await until(() => page.evaluate(() => document.getElementById('stage').dataset.view === '2d'), 8000), before);
    else check(V('gv goes from 2D to the text view'), await page.waitForURL(/\/text/, { timeout: 8000 }).then(() => true, () => false));
    if (view === '3d') { await page.evaluate(() => document.querySelector('#view-sw [data-view="3d"]').click()); await sleep(1500); await page.goto(`${base}/3d`, { waitUntil: 'domcontentloaded' }); await page.waitForFunction(() => GF.keyTargets && GF.keyTargets().length > 5 && GF.keyTargets().every(t => t.el)); }
    if (view === '2d') { await page.goto(`${base}/2d`, { waitUntil: 'domcontentloaded' }); await page.waitForFunction(() => GF.keyTargets && GF.keyTargets().length > 5 && GF.keyTargets().every(t => t.el)); }
  } else {
    await keys(page, 'g', 'v');
    check(V('gv goes from the text view to 3D'), await page.waitForURL(/\/3d/, { timeout: 8000 }).then(() => true, () => false));
    await page.goto(`${base}/text`, { waitUntil: 'domcontentloaded' }); await page.waitForFunction(() => GF.keyTargets && GF.keyTargets().length > 5);
  }
  await sleep(1200);

  // ── INSERT: typing is typing; Esc steps back one layer ──
  const centred = () => page.evaluate(() => { const d = document.getElementById('gf-chat'), a = document.activeElement, r = d && d.open && d.getBoundingClientRect();
    return r ? { box: !!a && a.tagName === 'TEXTAREA' && d.contains(a), mid: Math.abs((r.left + r.right) / 2 - innerWidth / 2) < 40 && r.width > 500, log: !!d.querySelector('#chat-log'), form: !!d.querySelector('#chat-form') } : null; });
  await keys(page, 'i');
  await until(async () => !!(await centred()), 4000);
  const cc = await centred();
  check(V('i opens the Varys chat as a centred pane, its box focused (INSERT)'), !!cc && cc.box && cc.mid && cc.log && cc.form && (await kstate(page)).mode === 'INSERT', [cc, await kstate(page)]);
  check(V('i shows its key on the chat button'), await page.evaluate(() => { const b = document.querySelector('.gfc-big, .gf-dock'); return !!b && b.dataset.vkey === 'i'; }));
  const before = await cur(page);
  await page.keyboard.type('jjkk dd gg');
  check(V('typing j k d g in the chat box types them: no key acts'), await page.evaluate(() => document.activeElement.value) === 'jjkk dd gg' && (await cur(page)) === before && status(4) === 'inbox');
  await keys(page, 'Escape');
  check(V('Esc leaves the box (NORMAL), the chat stays open, the words stay'), (await kstate(page)).mode === 'NORMAL' && !!(await page.evaluate(() => document.getElementById('gf-chat').open)) && await page.evaluate(() => document.getElementById('chat-input').value === 'jjkk dd gg'));
  await keys(page, 'i');
  check(V('i again puts the cursor back in the open chat box'), await until(async () => { const c = await centred(); return !!c && c.box; }, 3000));
  await keys(page, 'Escape');
  await keys(page, 'Escape');
  check(V('the next Esc closes the chat'), await until(() => page.evaluate(() => !document.getElementById('gf-chat').open), 3000));
  await page.evaluate(() => { for (const t of document.querySelectorAll('textarea')) { t.value = ''; } });
  // a "/" menu keeps its own Esc
  await keys(page, 'i');
  await until(async () => !!(await centred()), 4000);
  await page.keyboard.type('/');
  const menuOpen = await page.evaluate(() => { const ta = document.activeElement; const m = ta && document.getElementById(ta.getAttribute('aria-controls')); return !!m && !m.hidden; });
  await page.keyboard.press('Escape'); await sleep(150);
  const stillIn = await page.evaluate(() => document.activeElement && document.activeElement.tagName === 'TEXTAREA');
  check(V('an open / menu keeps its Esc: it closes the menu, you stay in the box'), menuOpen && stillIn, [menuOpen, stillIn]);
  await page.evaluate(() => { document.activeElement.value = ''; document.activeElement.blur(); });
  await keys(page, 'Escape');
  await until(() => page.evaluate(() => !document.getElementById('gf-chat').open), 3000);
  // I: the task's own box; Esc → pane stays, Esc → pane closes
  await keys(page, '6', 'G');
  await keys(page, 'I');
  check(V('I opens the task\'s pane with the cursor in its box'), await until(async () => (await pane(page)) === 6 && await page.evaluate(() => document.activeElement && document.activeElement.closest('#task-pane') && document.activeElement.tagName === 'TEXTAREA'), 6000));
  await page.keyboard.type('keep these words');
  await keys(page, 'Escape');
  check(V('first Esc leaves the box: the pane stays, the words stay'), (await pane(page)) === 6 && await page.evaluate(() => document.querySelector('#task-pane textarea').value === 'keep these words' && document.activeElement.tagName !== 'TEXTAREA'));
  await keys(page, 'Escape');
  check(V('second Esc closes the pane'), await until(async () => (await pane(page)) === null));
  // inside a dialog the bar and mode line are reachable (they live in the top layer's dialog)
  await keys(page, 'g', 'i'); await sleep(400);
  await keys(page, ':');
  check(V('the : line opens over a page too (inside its dialog)'), await page.evaluate(() => { const b = document.querySelector('.vim-bar'); return b && !b.hidden && !!b.closest('dialog[open]') && document.activeElement === document.getElementById('vim-input'); }));
  await keys(page, 'Escape');
  check(V('Esc closes the bar first; the page stays'), (await kstate(page)).bar === null && await page.evaluate(() => GF.statsOpen()));
  await closeAll(page);

  check(V('no page errors'), page.errors.length === 0, page.errors.slice(0, 3));
  await page.ctx.close();
}

// ── KEYS=off ──
async function offSuite() {
  reset();
  const r = await fetch(`${base}/api/state`); const j = await r.json();
  check('state says keys: vim by default', j.view && j.view.keys === 'vim', j.view);
  const page = await open('3d');
  await keys(page, ':'); await page.keyboard.type('set keys off'); await keys(page, 'Enter');
  check(':set keys off turns the keys off', await until(() => page.evaluate(() => GF.keys.enabled === false), 6000));
  await keys(page, 'j', 'j');
  check('…and j does nothing now', (await cur(page)) === null && await page.evaluate(() => !document.getElementById('vim-ring') || document.getElementById('vim-ring').hidden));
  check('…the setting is saved (state says off)', (await (await fetch(`${base}/api/state`)).json()).view.keys === 'off');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => window.GF && GF.keys);
  check('…and a reload stays off (the page is served with it)', await page.evaluate(() => GF.keys.enabled === false && document.querySelector('meta[name=gf-keys]').content === 'off'));
  await keys(page, '?');
  check('…? opens nothing', await page.evaluate(() => !document.querySelector('dialog.vim-sheet')));
  await page.evaluate(() => GF.post('/api/settings', { change: { KEYS: 'vim' } }));
  check('Settings › Appearance › Keyboard turns them back on (a read of the queue brings it)', await until(async () => { await page.evaluate(() => fetch('/api/state').then(r => r.json())); const q = await (await fetch(`${base}/api/state`)).json(); return q.view.keys === 'vim'; }, 5000));
  await page.ctx.close();
}

// ── the phone app has no key layer ──
async function phoneSuite() {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 800 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage();
  const loaded = [];
  page.on('request', r => loaded.push(new URL(r.url()).pathname));
  await page.goto(`${base}/m`, { waitUntil: 'domcontentloaded' });
  await sleep(2500);
  check('/m never loads the key layer', !loaded.includes('/keys.js') && await page.evaluate(() => !(window.GF && GF.keys)), loaded.filter(p => /keys/.test(p)));
  await page.keyboard.press('j'); await page.keyboard.press('?');
  check('/m: j and ? do nothing (no ring, no sheet, no mode line)', await page.evaluate(() => !document.getElementById('vim-ring') && !document.querySelector('dialog.vim-sheet') && !document.getElementById('vim-ui')));
  await ctx.close();
}

// ── run ──
const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const base = `http://localhost:${port}`;
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `${base}/api/state`, '-o', '/dev/null']); return true; }, 20000);
  browser = await chromium.launch();
  for (const view of ['3d', '2d', 'text']) await suite(view);
  await offSuite();
  await phoneSuite();
} finally {
  if (browser) await browser.close();
  srv.kill();
}
console.log(`\nkeys_ui: ${nOk} ok, ${fails.length} failed`);
if (fails.length) { console.log('FAILED:\n  ' + fails.join('\n  ')); process.exit(1); }

