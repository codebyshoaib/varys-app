import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// app_ui.mjs — the desktop app on the dashboard (#51), on the text view (/text; the scene's own app line, ⋯ and wake are in
// view_default_ui.mjs, #136): opened as the app (?open=1) it asks once to start what's
// down (one POST /api/wake, none on a reload), drops ?open=1, puts the cursor in the chat box and says once that
// closing the window stops nothing; the line under the header in each state (starting with its steps, online for a
// moment, paused + Resume, didn't start + why + Try again, shut down + Start); a message to a stopped Varys waits
// in the chat with Cancel; the ⋯ menu's Stop Varys dialog (pause or shut down, the working sessions); the App
// card; all of it at 375 px without sideways scrolling.
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/app_ui.mjs
// Starts its own throwaway dashboard (a temp queue, a free port); run it through tests/run-ui.sh (a sandbox: its own
// HOME and tmux server).
import { createRequire } from 'node:module';
import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync, mkdirSync, existsSync } from 'node:fs';
import { tmpdir, homedir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const S = join(dirname(fileURLToPath(import.meta.url)), '..');

const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const T = mkdtempSync(join(tmpdir(), 'app-'));
mkdirSync(join(T, 'main/sessions'), { recursive: true });
mkdirSync(join(T, 'godfather'), { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${port}\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\nPRESET=engineer\n`);  // #59: answered
const env = { ...process.env, OPQ_DB: `${T}/q.db`, OPQ_STATE: `${T}/state`, OPQ_CONFIG: `${T}/config`, OPQ_DATA: T, OPQ_NO_KICK: '1' };
const ui = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const base = `http://localhost:${port}`;
for (let i = 0; i < 60; i++) { try { if ((await fetch(base + '/api/health')).ok) break; } catch {} await new Promise(r => setTimeout(r, 250)); }
const py = (code) => execFileSync('python3', ['-c', `import sys, time, json; sys.path.insert(0, ${JSON.stringify(S)}); import opq, opq_app; c = opq.db()\n${code}`], { env }).toString();

let fails = 0;
const check = (name, ok, got) => { if (ok) console.log('ok  ', name); else { fails++; console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 300)); } };
const browser = await chromium.launch();
const text = (page, sel) => page.locator(sel).innerText().catch(() => '');
const line = (page) => text(page, '#app-line-host');
const waitFor = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await fn()) return true; await new Promise(r => setTimeout(r, 200)); } return false; };

// ── opened as the app ──
{
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const wakes = [];
  page.on('request', r => { if (r.url().endsWith('/api/wake') && r.method() === 'POST') wakes.push(r.url()); });
  await page.goto(base + '/text?open=1#needs', { waitUntil: 'domcontentloaded' });
  await waitFor(async () => (await line(page)).length > 0);
  check('opened as the app: it asks once to start what is down', wakes.length === 1, wakes);
  check('…and drops ?open=1 (a reload doesn\'t ask again), keeping the #', page.url() === base + '/text#needs', page.url());
  check('…the cursor waits in the chat box', await page.evaluate(() => document.activeElement && document.activeElement.id) === 'dock-input');
  check('starting: the line says so', /Starting Varys/.test(await line(page)), await line(page));
  check('…with the step still to come', /Varys session/.test(await line(page)) && /◌/.test(await line(page)), await line(page));
  check('…and the dashboard done', /✓ Dashboard/.test(await line(page)), await line(page));
  check('first open: closing the window stops nothing, said once', /Closing this window doesn't stop Varys/.test(await line(page)));
  await page.locator('#app-hint button', { hasText: 'Got it' }).click();
  check('…Got it hides it', !/Closing this window/.test(await line(page)));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(1500);
  check('a reload asks nothing again', wakes.length === 1, wakes);
  check('…and the hint stays gone', !/Closing this window/.test(await line(page)));

  // a message while Varys is down waits, with Cancel
  await page.locator('#dock-input').fill('what needs me?');
  await page.locator('#dock-input').press('Enter');
  check('sending from the box opens the chat', await waitFor(() => page.locator('#gf-chat').isVisible()));
  check('…the message waits, marked', await waitFor(async () => /waiting to send/i.test(await text(page, '#chat-log'))), await text(page, '#chat-log'));
  check('…it is in the outbox', JSON.parse(py("print(json.dumps([m['text'] for m in opq_app.outbox_list(c)]))")).includes('what needs me?'));
  await page.locator('#chat-log .cl-cancel').first().click();
  check('Cancel takes it back', await waitFor(async () => !/waiting to send/i.test(await text(page, '#chat-log'))));
  check('…the outbox is empty', py("print(len(opq_app.outbox_list(c)))").trim() === '0');
  await page.locator('#gf-chat .gfc-x').click();

  // didn't start: the reason and Try again
  py("opq.kv_set(c, 'wake_at', time.time() - 400)\nopen(opq.STATE_DIR / 'dispatch.log', 'a').write(time.strftime('%F %T', time.localtime(time.time() - 300)) + ' godfather failed to start: the stand-in has no rc-new\\n')");
  await page.reload({ waitUntil: 'domcontentloaded' });
  check('didn\'t start: says so, with the reason', await waitFor(async () => /didn't start/.test(await line(page)) && /no rc-new/.test(await line(page))), await line(page));
  check('…and offers Try again', await page.locator('#app-line button', { hasText: 'Try again' }).count() === 1);

  // the ⋯ menu → Stop Varys? → Shut down
  py("opq.kv_set(c, 'wake_at', 0)\nnow = time.time()\nc.execute(\"INSERT INTO tasks(title, status, session, session_account, created_at, updated_at, started_at) VALUES ('a worker', 'running', 'q77-w', 'main', ?, ?, ?)\", (now, now, now))");
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(800);
  await page.locator('#more-btn').click();
  check('⋯ opens a menu', await page.locator('#app-menu').isVisible());
  check('…with pause, shut down and the app', /Pause the queue/.test(await text(page, '#app-menu')) && /Shut down Varys/.test(await text(page, '#app-menu')) && /App/.test(await text(page, '#app-menu')));
  await page.locator('#app-menu button', { hasText: 'Shut down Varys' }).click();
  const dlg = page.locator('#app-sd');
  check('Stop Varys? offers pause or shut down', await dlg.isVisible() && /Pause the queue/.test(await dlg.innerText()) && /Shut down/.test(await dlg.innerText()));
  check('…shut down is the one picked', await dlg.locator('input[value=shutdown]').isChecked());
  check('…the working session is named, and they finish by default', /#\d+/.test(await dlg.innerText()) && await dlg.locator('input[value=finish]').isChecked(), await dlg.innerText());
  await dlg.locator('input[value=pause]').check();
  check('…picking pause changes the button', (await dlg.locator('button[value=go]').innerText()).trim() === 'Pause');
  await dlg.locator('input[value=shutdown]').check();
  await dlg.locator('button[value=go]').click();
  check('shut down: the line says so, with Start', await waitFor(async () => /shut down/.test(await line(page)) && /Start Varys/.test(await line(page))), await line(page));
  check('…and the queue knows', py("print(bool(opq_app.shutdown_state(c)))").trim() === 'True');
  // a message now waits until it's started
  await page.locator('#dock-input').fill('are you there?');
  await page.locator('#dock-input').press('Enter');
  check('a message while shut down says it waits for a start', await waitFor(async () => /shut down; it goes out once you start it/.test(await text(page, '#chat-log'))), await text(page, '#chat-log'));
  await page.locator('#gf-chat .gfc-x').click();
  await page.locator('#app-line button', { hasText: 'Start Varys' }).click();
  check('Start clears it', await waitFor(async () => !/is shut down/.test(await line(page))), await line(page));
  check('…in the queue too', py("print(bool(opq_app.shutdown_state(c)))").trim() === 'False');
  py("c.execute(\"UPDATE outbox SET cancelled_at=1\")\nc.execute(\"DELETE FROM tasks\")");
  await ctx.close();
}

// ── online, and paused ──
{
  execFileSync('tmux', ['new-session', '-d', '-s', 'godfather', 'sleep 600']);
  const pane = execFileSync('tmux', ['list-panes', '-t', '=varys', '-F', '#{pane_pid}']).toString().trim();
  writeFileSync(join(T, 'main/sessions', `${pane}.json`), JSON.stringify({ pid: Number(pane), sessionId: 'S1', cwd: join(T, 'godfather'), status: 'idle' }));
  py("opq.kv_set(c, 'wake_at', time.time())");
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  await page.goto(base + '/text?open=1', { waitUntil: 'domcontentloaded' });
  check('online: says so for a moment', await waitFor(async () => /Online\./.test(await line(page))), await line(page));
  check('…then it goes', await waitFor(async () => !/Online\./.test(await line(page)), 9000), await line(page));
  py("opq.kv_set(c, 'paused', '1')\nopq.kv_set(c, 'paused_at', time.time())");
  await page.reload({ waitUntil: 'domcontentloaded' });
  check('paused: online, queue paused, since when', await waitFor(async () => /queue paused since \d/.test(await line(page))), await line(page));
  await page.locator('#app-line button', { hasText: 'Resume' }).click();
  check('Resume turns it on', await waitFor(async () => py("print(opq.kv_get(c, 'paused'))").trim() === '0'));
  check('…and the line goes', await waitFor(async () => !/paused/.test(await line(page))), await line(page));

  // the App card
  await page.locator('#more-btn').click();
  await page.locator('#app-menu button', { hasText: 'App' }).click();
  const card = page.locator('#app-card');
  await waitFor(() => card.isVisible());
  check('App card: the icon and the window at login', await card.isVisible() && /app launcher|Applications/.test(await card.innerText()) && /log in/.test(await card.innerText()), await card.innerText().catch(() => ''));
  await card.locator('#app-icon').check();
  check('…switching the icon on writes it', await waitFor(async () => (await (await fetch(base + '/api/app')).json()).icon === true));
  check('…and keeps it in the settings', await waitFor(async () => /APP_ICON=on/.test(execFileSync('cat', [join(T, 'config')]).toString())));
  await card.locator('#app-icon').uncheck();
  check('…and off removes it', await waitFor(async () => (await (await fetch(base + '/api/app')).json()).icon === false));
  await card.locator('button', { hasText: 'Done' }).click();
  await ctx.close();
}

// ── a phone: 375 px ──
{
  py("opq.kv_set(c, 'wake_at', time.time())\nopq.kv_set(c, 'paused', '0')");
  execFileSync('tmux', ['kill-session', '-t', '=varys']);
  const ctx = await browser.newContext({ viewport: { width: 375, height: 760 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage();
  await page.goto(base + '/text', { waitUntil: 'domcontentloaded' });
  await waitFor(async () => /Starting/.test(await line(page)));
  const sw = await page.evaluate(() => document.documentElement.scrollWidth);
  check('375 px: the starting line shows', /Starting Varys/.test(await line(page)), await line(page));
  check('375 px: nothing scrolls sideways', sw <= 375, sw);
  const box = await page.locator('#app-line').boundingBox();
  check('375 px: the line fits the screen', box && box.x >= 0 && box.x + box.width <= 375, box);
  await page.locator('#more-btn').click();
  const mb = await page.locator('#app-menu').boundingBox();
  check('375 px: the menu fits the screen', mb && mb.x >= 0 && mb.x + mb.width <= 375, mb);
  await page.locator('#app-menu button', { hasText: 'Shut down Varys' }).click();
  const db = await page.locator('#app-sd').boundingBox();
  check('375 px: the dialog fits the screen', db && db.x >= 0 && db.x + db.width <= 375, db);
  await page.screenshot({ path: join(T, 'app-375.png') });
  await ctx.close();
}

await browser.close();
ui.kill();
try { execFileSync('tmux', ['kill-session', '-t', '=varys'], { stdio: 'ignore' }); } catch {}
if (process.env.APP_UI_SHOTS) { try { execFileSync('cp', [join(T, 'app-375.png'), process.env.APP_UI_SHOTS]); } catch {} }
rmSync(T, { recursive: true, force: true });
console.log(fails ? `app ui ${fails} failure(s)` : 'app ui ok');
process.exit(fails ? 1 : 0);
