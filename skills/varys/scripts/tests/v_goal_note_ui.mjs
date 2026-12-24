import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_goal_note_ui.mjs — task #47: "Open note" on a goal in The Climb, and Varys Canvas on the other end. With a stand-in for
// Canvas: no button for someone without one (or with an old one), the button once one that can open goals answers, grey with
// the reason when it stops, back by itself. With VCANVAS_BIN=<a built vcanvas>, both real apps together as well: the button
// makes the goal's note once, a tick on either side shows on the other within 5 s at 1280 and 390 px, and a step with open
// items asks on both. Every goal is made up (tests/climb_sample.py). SHOTS=<folder> also saves screenshots.
//
//   VCANVAS_BIN=/path/to/vcanvas tests/run-ui.sh v_goal_note      PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { createServer } from 'node:http';
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdtempSync, mkdirSync, readFileSync, readdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-goal-note-ui-'));
const SHOTS = process.env.SHOTS, BIN = process.env.VCANVAS_BIN;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const UI = 8863, CANVAS = 8864;
const GOAL = 'Garden plot form';  // made up, in climb_sample.py
const fails = [], errs = [];
let n = 0, browser, canvas, fake;
const check = (name, ok, got) => { n++; if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };

const D = join(T, 'varys'); mkdirSync(D);
writeFileSync(join(D, 'config'), `UI_PORT=${UI}\nCANVAS_PORT=${CANVAS}\nPRESET=engineer\nACCOUNTS=main=${D}/main\n`);
const env = { ...process.env, OPQ_DB: join(D, 'q.db'), OPQ_STATE: join(D, 'state'), OPQ_CONFIG: join(D, 'config'), OPQ_DATA: D, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
execFileSync('python3', [join(S, 'tests', 'climb_sample.py')], { env });
const q = (...a) => execFileSync('python3', [join(S, 'q'), 'list', ...a], { env: { ...env, OPQ_ROLE: 'godfather' }, encoding: 'utf8' });
const base = `http://localhost:${UI}`;
const goals = async () => (await (await fetch(base + '/api/lists')).json()).lists.find(l => l.slug === 'goals');
const item = async (t) => (await goals()).items.find(i => i.text === t);
const startUi = async () => { const s = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' }); await until(async () => (await fetch(base + '/api/build')).ok, 15000); return s; };
let ui = await startUi();
try {
  browser = await chromium.launch();
  const open = async (url, o = {}, theme = 'light') => {
    const p = await browser.newPage({ viewport: { width: 1280, height: 860 }, colorScheme: theme, ...o });
    p.setDefaultTimeout(8000); p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
    await p.goto(url, { waitUntil: 'load' });
    return p;
  };
  const shot = async (p, f) => { if (SHOTS) { await p.waitForTimeout(300); await p.screenshot({ path: join(SHOTS, f) }); } };
  const g = (await item(GOAL)).n;
  const climbUrl = (theme = 'light') => `${base}/?theme=${theme}#/lists/goals/${g}`;

  // ---- the button, with a stand-in for Canvas ----
  let old = true;
  const up = () => new Promise(ok => { fake = createServer((q, r) => { const yes = q.url === '/api/goals' && !old; r.writeHead(yes ? 200 : 404); r.end(yes ? '{"goals":true}' : 'not found'); }); fake.listen(CANVAS, '127.0.0.1', ok); });
  const down = () => new Promise(ok => { const f = fake; fake = null; f.close(ok); f.closeAllConnections(); });
  const p = await open(climbUrl());
  await p.waitForSelector('.climb-ghead h3');
  await p.waitForTimeout(700);
  check('no Canvas: no button, no word of it', !(await p.$('.climb-note')) && !(await p.$('.climb-nonote')));
  await up();
  await p.waitForTimeout(6000);
  check('an old Canvas: no button either', !(await p.$('.climb-note')));
  old = false;
  await p.waitForSelector('a.climb-note', { timeout: 12000 });
  check('a Canvas that can open goals: Open note, with no key in its address', (await p.getAttribute('a.climb-note', 'href')) === `http://127.0.0.1:${CANVAS}/#/?goal=goals/${g}`, await p.getAttribute('a.climb-note', 'href'));
  const [a, b] = await p.$$eval('.climb-note, .climb-goaledit', x => x.map(e => e.getBoundingClientRect()).map(r => [r.left, r.top]));
  check('… beside Change', a[0] < b[0] && Math.abs(a[1] - b[1]) < 3, [a, b]);
  await p.click('.climb-goaledit');
  await p.fill('.climb-ghead .climb-edit input[type=date]', '2099-01-01');
  await down();
  await p.waitForTimeout(9000);
  check('a day being changed stays under the fingers', (await p.inputValue('.climb-ghead .climb-edit input[type=date]')) === '2099-01-01');
  await p.click('.climb-ghead .climb-edit .btn:has-text("Close")');
  await p.waitForSelector('button.climb-note[disabled]');
  check('it stopped: grey, and it says why', /Notes open when Varys Canvas is running/.test(await p.textContent('.climb-nonote')));
  await shot(p, 'canvas-off-desk.png');
  ui.kill(); ui = await startUi();
  await p.reload();
  check('… also after the dashboard starts again', await until(async () => !!(await p.$('button.climb-note[disabled]'))));
  const m0 = await open(climbUrl('dark'), { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }, 'dark');
  await m0.waitForSelector('.climb-nonote');
  check('phone: not wider than the screen', (await m0.evaluate(() => document.documentElement.scrollWidth - innerWidth)) <= 0);
  await m0.close();

  // ---- both real apps ----
  if (!BIN || !existsSync(BIN)) console.log('   (no VCANVAS_BIN: the two apps were not tried together)');
  else {
    const root = join(T, 'canvases');
    canvas = spawn(BIN, ['--root', root, 'serve', '--port', String(CANVAS)], { stdio: 'ignore', env: { ...process.env, VCANVAS_VARYS: join(D, 'canvas-link.json'), VCANVAS_STATE: join(T, 'cstate'), VCANVAS_COMMIT_IDLE_SECS: '1' } });
    await p.waitForSelector('a.climb-note', { timeout: 15000 });
    await shot(p, 'climb-desk.png');
    await p.click('a.climb-note');  // the desk hands it to the default browser (#462): the sandbox's xdg-open writes it down
    const sent = () => (readFileSync(join(process.env.SANDBOX, 'calls.log'), 'utf8').match(/open (http\S+goal=\S+)/) || [])[1];
    check('the click opens it in the browser', await until(() => sent()) && sent() === (await p.getAttribute('a.climb-note', 'href')), sent());
    const note = await open(sent());
    await note.waitForSelector('.goal header');
    check('Open note makes the goal’s note', (await note.evaluate(() => location.hash)) === '#/Goals/' + encodeURIComponent(GOAL) + '.md', await note.evaluate(() => location.hash));
    check('… with its steps', /1 of 6/.test(await note.textContent('.goal header')), await note.textContent('.goal header'));
    check('… and the way back to The Climb', (await note.getAttribute('.goal header a', 'href')) === `${base}/#/lists/goals/${g}`);
    await shot(note, 'note-new-desk.png');
    const again = await open(await p.getAttribute('a.climb-note', 'href'));
    await again.waitForSelector('.goal header');
    check('a second click opens the same one', readdirSync(join(root, 'Goals')).filter(f => f.endsWith('.md')).length === 1, readdirSync(join(root, 'Goals')));
    await again.close();

    const both = async (what, climb, page, tap) => {
      const press = (x, s) => (tap ? x.tap(s) : x.click(s));
      let t0 = Date.now();
      await press(page, '.goal li:has-text("Draft the letter") input');
      check(`${what}: a tick in the note is in the list`, await until(async () => (await item('Draft the letter')).closed));
      check(`${what}: … and in The Climb within 5 s`, await until(async () => !!(await climb.$('.climb-steps li.closed:has-text("Draft the letter")')), 5000 - (Date.now() - t0)), Date.now() - t0);
      const undoAt = Date.now();
      await press(page, '.goal-said .link');
      check(`${what}: Undo there shows here too`, await until(async () => !(await climb.$('.climb-steps li.closed:has-text("Draft the letter")')), 5000 - (Date.now() - undoAt)));
      t0 = Date.now();
      await press(climb, '.climb-steps label:has-text("Submit it")');
      check(`${what}: a tick in The Climb is in the note within 5 s`, await until(async () => !(await page.$('.goal li:not(.closed):has-text("Submit it")')), 5000), Date.now() - t0);
      await press(climb, '.climb-undo');
      check(`${what}: … and back`, await until(async () => !!(await page.$('.goal li:not(.closed):has-text("Submit it")')), 5000));
    };
    await both('1280', p, note);

    q('add', 'goals', 'The front', '--under', String((await item('Scan the papers')).n));
    q('add', 'goals', 'The back', '--under', String((await item('Scan the papers')).n));
    await note.click('.goal li:has-text("Scan the papers") input');
    await note.waitForSelector('.goal-ask');
    check('open items under a step: the note asks', /2 items under it are still open/.test(await note.textContent('.goal-ask')) && !(await item('Scan the papers')).closed);
    await shot(note, 'note-asks-desk.png');
    await p.click('.climb-steps label:has-text("Scan the papers")');
    check('… and The Climb asks', await until(async () => !!(await p.$('.climb-ask'))) && !(await item('Scan the papers')).closed);
    await note.click('.goal-ask .btn');
    check('… Tick them too takes all of them', await until(async () => { const x = (await goals()).items; return ['Scan the papers', 'The front', 'The back'].every(t => x.find(i => i.text === t).closed); }));
    await note.click('.goal-said .link');
    check('… and Undo brings all of them back', await until(async () => { const x = (await goals()).items; return ['Scan the papers', 'The front', 'The back'].every(t => !x.find(i => i.text === t).closed); }));

    for (const theme of ['light', 'dark']) {
      const phone = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
      const mc = await open(climbUrl(theme), phone, theme), mn = await open(`http://127.0.0.1:${CANVAS}/#/?goal=goals/${g}`, phone, theme);
      await mc.waitForSelector('a.climb-note'); await mn.waitForSelector('.goal header');
      check(`390 ${theme}: neither is wider than the screen`, (await mc.evaluate(() => document.documentElement.scrollWidth - innerWidth)) <= 0 && (await mn.evaluate(() => document.documentElement.scrollWidth - innerWidth)) <= 0);
      check(`390 ${theme}: the button is thumb-sized`, (await mc.$eval('.climb-note', e => e.offsetHeight)) >= 36);
      await mc.$eval('.climb-ghead', e => e.scrollIntoView({ block: 'center' }));
      await shot(mc, `climb-phone-${theme}.png`); await shot(mn, `note-phone-${theme}.png`);
      if (theme === 'light') await both('390', mc, mn, true);
      await mc.close(); await mn.close();
    }
    const dark = await open(`http://127.0.0.1:${CANVAS}/#/?goal=goals/${g}`, {}, 'dark');
    await dark.waitForSelector('.goal header'); await shot(dark, 'note-desk-dark.png'); await dark.close();
    const run = (await item('Back to running')).n;
    for (const s of ['First easy run', 'Four runs in a week', 'Run 5 km']) q('drop', 'goals', String((await item(s)).n));
    const none = await open(`http://127.0.0.1:${CANVAS}/#/?goal=goals/${run}`);
    await none.waitForSelector('.goal header');
    check('a goal with no steps', /None yet/.test(await none.textContent('.goal header')));
    await shot(none, 'note-none-desk.png'); await none.close();

    ui.kill();
    check('Varys stops: the note says so', await until(async () => /isn’t answering/.test(await note.textContent('.goal')), 7000));
    await shot(note, 'varys-off-desk.png');
    await note.click('.ProseMirror > h2');
    await note.keyboard.press('End'); await note.keyboard.press('Enter'); await note.keyboard.type('Room to think.');
    check('… and still saves', await until(() => readFileSync(join(root, `Goals/${GOAL}.md`), 'utf8').includes('Room to think.')));
    ui = await startUi();
    check('… and the steps come back by themselves', await until(async () => /1 of 6/.test(await note.textContent('.goal header')), 8000));

    await new Promise(r => setTimeout(r, 2500)); // its history is written
    const kept = execFileSync('sh', ['-c', `cat "${root}"/Goals/*.md; git -C "${root}" log -p | cat`], { encoding: 'utf8' });
    const key = JSON.parse(readFileSync(join(D, 'canvas-link.json'), 'utf8')).key;
    check('no step and no key in a note or its history', kept.includes('goal: "goals/') && !['Scan the papers', 'Draft the letter', 'First easy run', key].some(w => kept.includes(w)));
    check('no key in either page', !(await p.content()).includes(key) && !(await note.content()).includes(key));
  }
  check('no page errors', errs.length === 0, errs);
} catch (x) { fails.push(`stopped: ${String(x.stack || x).replace(/\s+/g, ' ').slice(0, 700)}`); if (errs.length) fails.push('page errors: ' + errs.join(' | ')); } finally {
  if (browser) await browser.close();
  ui.kill(); canvas?.kill(); fake?.close();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error(`FAIL v_goal_note_ui (${n} checks):\n  FAIL ` + fails.join('\n  FAIL ')); process.exit(1); }
console.log(`ok v_goal_note_ui: ${n} checks`);
