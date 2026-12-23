import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_climb_ui.mjs — task #38, The Climb: the operator's goals as mountains, on the real lists (tests/climb_sample.py).
// The Docket's strip (next step per goal, what is due today) opens the full view; a tick by mouse, by keyboard or on the
// trail moves the marker and reaches q list; a tick made elsewhere moves it too; Undo; camps and the top; adding a goal and
// a dated step; plain lists as they were; an empty start; reduced motion; dark and light; 1440 and 390 px.
// SHOTS=<folder> also saves screenshots.
//
//   tests/run-ui.sh v_climb      PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-climb-ui-'));
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const fails = [];
let n = 0;
const check = (name, ok, got) => { n++; if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };
// a dashboard of its own on a queue of its own
function dash(name, port, extra = {}) {
  const d = join(T, name); mkdirSync(d);
  writeFileSync(join(d, 'config'), `UI_PORT=${port}\nPRESET=engineer\nACCOUNTS=main=${d}/main\n`);
  const env = { ...process.env, OPQ_DB: join(d, 'q.db'), OPQ_STATE: join(d, 'state'), OPQ_CONFIG: join(d, 'config'), OPQ_DATA: d, OPQ_NO_KICK: '1', ...extra };
  for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
  execFileSync('python3', [join(S, 'tests', 'climb_sample.py')], { env });
  const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' }), base = `http://localhost:${port}`;
  return { srv, base, up: () => until(async () => (await fetch(base + '/api/state')).ok, 15000),
    q: (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env: { ...env, OPQ_ROLE: 'godfather' }, encoding: 'utf8' }),
    goals: async () => (await (await fetch(base + '/api/lists')).json()).lists.find(l => l.slug === 'goals') };
}
const A = dash('a', 8861, { CLIMB_TASKS: '1' }), B = dash('b', 8862, { CLIMB_EMPTY: '1' });
const css = readFileSync(join(S, 'ui', 'climb.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
check('climb.css has no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css), css.match(/#[0-9a-fA-F]{3,8}\b/g));
let browser;
try {
  await Promise.all([A.up(), B.up()]);
  browser = await chromium.launch();
  const errs = globalThis.errs0 = [];
  const open = async (d, hash, o = {}, theme = 'dark') => {
    const p = await browser.newPage({ viewport: { width: 1440, height: 900 }, ...o });
    p.setDefaultTimeout(6000); p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
    await p.goto(`${d.base}/?theme=${theme}${hash}`, { waitUntil: 'load' });
    return p;
  };
  const it = async (n) => (await A.goals()).items.find(i => i.n === n);
  const byText = async (t) => (await A.goals()).items.find(i => i.text === t);
  const marker = (p) => p.$eval('.climb-scene .me', m => m.getAttribute('transform').match(/[\d.]+/g).slice(0, 2).map(Number));
  const say = (p) => p.textContent('.climb-say');
  const shot = async (p, f, full) => { if (SHOTS) { await p.waitForTimeout(350); await p.screenshot({ path: join(SHOTS, f), fullPage: !!full }); } };
  const wide = (p) => p.evaluate(() => document.documentElement.scrollWidth - innerWidth);

  // ---- the Docket's strip ----
  const p = await open(A, '#/');
  await p.waitForSelector('.climb-strip .climb-chip');
  const chips = await p.$$eval('.climb-chip', cs => cs.map(c => c.textContent));
  check('the strip has a chip a goal, the nearest end first', chips.length === 4 && chips[0].includes('Spring fair') && chips[3].includes('Case study'), chips);
  check('… with the count and the next step', chips[0].includes('2 of 7') && chips[0].includes('Price list') && chips[0].includes('Today'), chips[0]);
  check('… a step past its day says so', /late/.test(chips[1]), chips[1]);
  check('… and what is due today', /Due today: Price list/.test(await p.textContent('.climb-strip')), await p.textContent('.climb-strip'));
  check('the strip sits above the lanes', await p.evaluate(() => document.querySelector('.climb-strip').getBoundingClientRect().bottom <= document.querySelector('.board').getBoundingClientRect().top));
  check('the strip is compact', await p.$eval('.climb-strip', s => s.offsetHeight) <= 130, await p.$eval('.climb-strip', s => s.offsetHeight));
  await shot(p, 'docket-desk-dark.png');
  await p.fill('.docket-q', 'export');
  check('a search takes the strip away', await until(async () => !(await p.isVisible('.climb-strip'))));
  await p.fill('.docket-q', '');
  await p.click('.climb-chip >> nth=1');
  await p.waitForSelector('.climb-scene svg');
  check('a chip opens its own mountain', (await p.textContent('.climb-peak[aria-pressed="true"]')).includes('Garden plot form'));

  // ---- the full view: ticks ----
  await p.click('.climb-peak >> nth=0');
  await p.waitForSelector('.climb-steps input');
  const drill = await byText('Price list'), papers = await byText('Trial runs done');
  check('steps are in date order, camps marked', (await p.$$eval('.climb-steps .climb-t', x => x.map(e => e.textContent))).join('|') ===
    'Print the stall sign|Trial run, timed|Price list|Trial runs done|List what is missing|Pack the bag|Open the stall' && (await p.$$('.climb-steps li.camp')).length === 2);
  check('two tents on the mountain', (await p.$$('.climb-scene .tent')).length === 2);
  check('no camp is lit yet', (await p.$$('.climb-scene .tent.lit')).length === 0);
  await p.waitForTimeout(300);
  await shot(p, 'climb-desk-dark.png');
  const m0 = await marker(p);
  await p.click(`.climb-steps input[data-n="${drill.n}"]`);
  check('a tick reaches the list', await until(async () => (await it(drill.n)).status === 'done'));
  check('… says so', await until(async () => (await say(p)) === 'One step up Spring fair. Four to go.'), await say(p));
  check('… and the marker walks up', await until(async () => (await marker(p))[1] < m0[1] - 5), [m0, await marker(p)]);
  check('q list has it too', A.q('list', 'show', 'goals', '--all').includes('✓ Price list'));
  // keyboard: the box keeps the focus, Space ticks the next
  check('the focus stays on the box', await p.evaluate(n => document.activeElement.dataset.n === String(n), drill.n));
  for (let i = 0; i < 4 && !(await p.evaluate(n => document.activeElement.dataset.n === String(n) && document.activeElement.type === 'checkbox', papers.n)); i++) await p.keyboard.press('Tab');
  await p.keyboard.press('Space');
  check('Tab and Space tick the next one: a camp', await until(async () => /^Camp reached: Trial runs done\. Three to the top\.$/.test(await say(p))), await say(p));
  check('… its lamp comes on', await until(async () => (await p.$$('.climb-scene .tent.lit')).length === 1));
  check('… with a small word on the picture', await until(() => p.isVisible('.climb-cheer')));
  await shot(p, 'climb-desk-camp.png');
  await p.click('.climb-undo');
  check('Undo takes the camp back', await until(async () => (await it(papers.n)).status === 'open' && (await p.$$('.climb-scene .tent.lit')).length === 0));
  await p.click('.climb-undo');
  check('… and the step before it', await until(async () => (await it(drill.n)).status === 'open'));
  check('… then there is nothing to undo', await until(() => p.isDisabled('.climb-undo')));
  // the trail: the next dot
  await p.waitForTimeout(900);
  await p.click('.climb-node[data-i="2"]');
  check('a tap on the next dot ticks it', await until(async () => (await it(drill.n)).status === 'done'));

  // ---- both ways: a tick in the chat, a step a task finishes ----
  await p.waitForTimeout(900);
  const m1 = await marker(p);
  A.q('list', 'tick', 'goals', String(papers.n));
  await p.evaluate(() => V.refresh());
  check('a tick by Varys moves the marker here', await until(async () => (await marker(p))[1] < m1[1] - 3 && await p.isChecked(`.climb-steps input[data-n="${papers.n}"]`)));
  const weak = await byText('List what is missing');
  await p.click(`.climb-dots[data-n="${weak.n}"]`);
  await p.click('.climb-edit button:has-text("Make a task")');
  check('Make a task links the step', await until(async () => (await it(weak.n)).status === 'task'));
  const tid = (await it(weak.n)).task_id;
  check('… and the step shows its task', await until(async () => (await p.textContent('.climb-steps')).includes(`#${tid}`)));
  A.q('drop', String(tid), 'not needed');
  await p.evaluate(() => V.refresh());
  check('a dropped task leaves the step open', await until(async () => (await it(weak.n)).status === 'open' && !(await p.textContent('.climb-steps')).includes(`#${tid}`)));

  // ---- dates and camps from the page; a new step ----
  const iso = (d) => { const x = new Date(Date.now() + d * 864e5); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`; };
  await p.click(`.climb-dots[data-n="${weak.n}"]`);
  await p.fill('.climb-edit input[type=date]', iso(1));
  await p.check('.climb-edit input[type=checkbox]');
  await p.click('.climb-edit button:has-text("Save")');
  check('a step gets a day and a camp', await until(async () => { const x = await it(weak.n); return x.due === iso(1) && x.milestone; }), await it(weak.n));
  check('… and the mountain a tent', await until(async () => (await p.$$('.climb-scene .tent')).length === 3));
  await p.fill('.climb-add input[type=text]', 'Sleep early <b>x</b>');
  await p.fill('.climb-add input[type=date]', iso(3));
  await p.press('.climb-add input[type=text]', 'Enter');
  check('a new step goes under this goal', await until(async () => { const x = await byText('Sleep early <b>x</b>'); return x && x.due === iso(3) && x.parent === 1; }));
  check('… as words, never as markup', await until(async () => (await p.textContent('.climb-steps')).includes('<b>x</b>')) && (await p.$$('.climb b b')).length === 0);

  // ---- the top ----
  await p.click('.climb-peak:has-text("Case study")');
  await until(async () => (await p.$$('.climb-steps li')).length === 3);
  for (const t of ['Pick the story', 'Write the draft', 'Post it']) { await p.click(`.climb-steps label:has-text("${t}")`); await until(async () => (await byText(t)).status === 'done'); }
  check('the last step is the top', await until(async () => /^Top of Case study posted\.$/.test(await say(p))), await say(p));
  check('… the flag opens', await until(async () => !!(await p.$('.climb-scene svg.top1'))));
  check('… and the goal itself is done', (await byText('Case study posted')).status === 'done');
  await p.waitForTimeout(1800);
  await shot(p, 'climb-desk-top.png');
  await p.click('.climb-undo');
  check('Undo from the top reopens the goal', await until(async () => (await byText('Case study posted')).status === 'open' && (await byText('Post it')).status === 'open'));

  // ---- a goal: add, change, drop ----
  await p.click('.climb-new');
  await p.fill('.climb-goalform input[type=text]', 'Learn to swim');
  await p.fill('.climb-goalform input[type=date]', iso(90));
  await p.press('.climb-goalform input[type=text]', 'Enter');
  check('Add a goal', await until(async () => { const g = await byText('Learn to swim'); return g && g.due === iso(90) && g.depth === 0; }));
  check('… opens on its mountain, asking for the first step', await until(async () => (await p.textContent('.climb-peak[aria-pressed="true"]')).includes('Learn to swim') && /first step/i.test(await p.textContent('.climb-steps'))));
  check('… drawn with no steps', !!(await p.$('.climb-scene .me')));
  await p.click('.climb-goaledit');
  await p.click('.climb-edit button:has-text("Drop the goal")');
  check('a goal can be dropped', await until(async () => (await byText('Learn to swim')).status === 'dropped' && !(await p.textContent('.climb-peaks')).includes('Learn to swim')));
  await p.click('.climb-undo');
  check('… and undone', await until(async () => (await byText('Learn to swim')).status === 'open' && (await p.textContent('.climb-peaks')).includes('Learn to swim')));

  // ---- plain lists are as they were; a goal list can be read as one ----
  await p.click('.climb-aslist');
  check('a goal list also reads as a list', await until(async () => (await p.$$('.lists-main .lists-row')).length > 5 && !(await p.$('.climb-scene'))));
  check('… its days in the rows', /due /.test(await p.textContent('.lists-items')));
  await p.click('.lists-li[data-list="errands"]');
  check('a plain list looks as before', await until(async () => (await p.textContent('.lists-ht h2')) === 'Errands' && !(await p.$('.climb')) && (await p.$$('.lists-main .lists-row')).length === 2 && !(await p.$('.climb-aslist'))));
  check('nothing is wider than the desk', (await wide(p)) <= 0, await wide(p));
  // a long climb (12 weekly camps): the other mountains stay right under the picture, as wide as it is
  const swim = await byText('Learn to swim');
  for (let i = 0; i < 12; i++) A.q('list', 'add', 'goals', `Week ${i + 1}: swim one length more than last week`, '--under', String(swim.n), '--due', iso(7 * i + 7), '--milestone');
  await p.goto(`${A.base}/?long=1#/lists/goals/${swim.n}`); await p.waitForFunction(() => document.querySelectorAll('.climb-steps li').length === 12);
  const box = await p.evaluate(() => { const r = s => document.querySelector(s).getBoundingClientRect(), c = r('.climb-scene'), k = r('.climb-peaks'); return { gap: k.top - c.bottom, over: k.right - c.right, h: c.height }; });
  check('a long climb keeps the other mountains under the picture', box.gap >= 0 && box.gap <= 24 && box.over <= 1 && box.h === 400, box);
  check('… and draws its camps', (await p.$$('.climb-scene .tent')).length === 11); await shot(p, 'climb-desk-long.png');

  // ---- light; reduced motion ----
  const L = await open(A, '#/lists/goals/1', {}, 'light');
  await L.waitForSelector('.climb-scene .me'); await shot(L, 'climb-desk-light.png');
  check('light: the sky is light', await L.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sky-1').trim() !== '') && (await L.evaluate(() => document.documentElement.dataset.theme)) === 'light');
  await L.goto(A.base + '/#/'); await L.waitForSelector('.climb-chip'); await shot(L, 'docket-desk-light.png'); await L.close();
  const R = await open(A, '#/lists/goals/1', { reducedMotion: 'reduce' });
  await R.waitForSelector('.climb-scene .me'); await R.waitForTimeout(300);
  await R.click('.climb-peak:has-text("Back to running")');
  await R.waitForFunction(() => document.querySelector('.climb-steps').textContent.includes('First easy run'));
  const r0 = await marker(R);
  await R.evaluate(() => { window.__walked = false; new MutationObserver(ms => { if (document.querySelector('.climb-scene .walk')) window.__walked = true; }).observe(document.querySelector('.climb-scene'), { subtree: true, attributes: true }); });
  await R.click('.climb-steps label:has-text("First easy run")');
  check('reduced motion: the marker is there without walking', await until(async () => (await marker(R))[1] < r0[1] - 5) && !(await R.evaluate(() => window.__walked)));
  await R.click('.climb-undo'); await until(async () => (await byText('First easy run')).status === 'open'); await R.close();

  // ---- the phone, 390 px ----
  for (const theme of ['dark', 'light']) {
    const m = await open(A, '#/', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }, theme);
    await m.waitForSelector('.climb-chip');
    check(`phone ${theme}: the Docket is not wider than the screen`, (await wide(m)) <= 0, await wide(m));
    check(`phone ${theme}: the lanes' tabs still show`, await m.evaluate(() => document.querySelector('.lanetabs').getBoundingClientRect().bottom < 700), await m.evaluate(() => document.querySelector('.lanetabs').getBoundingClientRect().bottom));
    await shot(m, `docket-phone-${theme}.png`);
    await m.tap('.climb-chip >> nth=0');
    await m.waitForSelector('.climb-scene .me');
    check(`phone ${theme}: the climb is not wider than the screen`, (await wide(m)) <= 0, await wide(m));
    check(`phone ${theme}: rows are thumb-sized`, await m.$eval('.climb-steps label', l => l.offsetHeight >= 44));
    await shot(m, `climb-phone-${theme}.png`, true);
    if (theme === 'dark') {
      const run = await byText('First easy run');
      await m.tap('.climb-peak:has-text("Back to running")');
      await m.tap(`.climb-steps label:has-text("First easy run")`);
      check('a tick on the phone reaches the list', await until(async () => (await it(run.n)).status === 'done'));
      check('… Undo is in sight', await m.evaluate(() => { const r = document.querySelector('.climb-undo').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }));
      await m.tap('.climb-undo');
      check('… and works', await until(async () => (await it(run.n)).status === 'open'));
    }
    await m.close();
  }

  // ---- an empty start ----
  const e = await open(B, '#/');
  await e.waitForSelector('.climb-strip');
  check('no goals: one line and Add a goal', /No goals yet/.test(await e.textContent('.climb-strip')) && (await e.$$('.climb-strip .btn')).length === 1 && !(await e.$('.climb-chip')), await e.textContent('.climb-strip'));
  await shot(e, 'docket-desk-empty.png');
  await e.click('.climb-strip .btn');
  await e.waitForSelector('.climb-goalform input[type=text]');
  check('… opens the form, ready to type', await until(() => e.evaluate(() => document.activeElement.closest('.climb-goalform') !== null)));
  await e.fill('.climb-goalform input[type=text]', 'First goal');
  await e.press('.climb-goalform input[type=text]', 'Enter');
  check('the first goal makes the list', await until(async () => { const g = await B.goals(); return g && g.goals && g.items.length === 1; }));
  check('… and its mountain', await until(async () => !!(await e.$('.climb-scene .me')) && (await e.textContent('.climb-peaks')).includes('First goal')));
  check('no page errors', errs.length === 0, errs);
} catch (x) { fails.push(`stopped: ${String(x.stack || x).replace(/\s+/g, " ").slice(0, 700)}`); if (globalThis.errs0) fails.push("page errors: " + globalThis.errs0.join(" | ")); } finally {
  if (browser) await browser.close();
  A.srv.kill(); B.srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error(`FAIL v_climb_ui (${n} checks):\n  FAIL ` + fails.join('\n  FAIL ')); process.exit(1); }
console.log(`ok v_climb_ui: ${n} checks`);
