import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// slash_ui.mjs — slash commands in Varys's chat (#80). Against a throwaway dashboard and a stand-in Varys in a tmux
// pane named godfather (fake_godfather.py), in both views (/text and /3d) at desk width, and the 3D view at 375 px:
//   1. "/" opens the menu (a listbox, the box a combobox): Look and Do, every command, "Anything else … as text";
//   2. "/ap" narrows it to /approve; Enter fills "/approve " and lists only what an Approve button would approve now,
//      by title; ↓ and Enter fill in a number; the header says "Enter runs it"; Enter runs it: a Dashboard row with
//      "q approve N" and q's words, the task approved — and nothing typed into Varys;
//   3. /approve on a production step: a confirm card, nothing approved; its button approves it; the card says so;
//   4. "/feedback or /bug, did we…": the menu says it isn't a command; Enter sends it; the stand-in receives
//      "[chat] /feedback …", never "/feedback …", and your bubble shows your words without the tag;
//   5. Esc on "/needs" sends it as plain text ("[chat] /needs");
//   6. a reload (and another device) shows the Dashboard rows where they happened;
//   7. a task's box: "/" offers that task's commands; /approve approves that task; the answer shows above the box;
//   8. the classic view's box under the card runs a command too (the chat opens with its answer);
//   9. at 375 px: the menu fits the screen, its lines are tap targets (44 px), a tap picks one, nothing scrolls sideways.
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/slash_ui.mjs
// Starts its own dashboard and tmux session: run it through tests/run-ui.sh (a sandbox: its own HOME and tmux server).
// SLASH_SHOTS=<dir> keeps screenshots of the states.
import { createRequire } from 'node:module';
import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, rmSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const S = join(dirname(fileURLToPath(import.meta.url)), '..');

const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const T = mkdtempSync(join(tmpdir(), 'slash-ui-'));
const GF = join(T, 'godfather'), CTL = join(T, 'ctl');
const TX_DIR = join(T, 'main/projects', GF.replace(/[^A-Za-z0-9]/g, '-'));
const TX = join(TX_DIR, 'S1.jsonl');
for (const d of [join(T, 'main/sessions'), GF, join(CTL, 'jobs'), TX_DIR]) mkdirSync(d, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${port}\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\nPRESET=engineer\nOFF_HOURS=19:00-07:00\n`);
const env = { ...process.env, OPQ_DB: `${T}/q.db`, OPQ_STATE: `${T}/state`, OPQ_CONFIG: `${T}/config`, OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const py = (code) => execFileSync('python3', ['-c', `import sys, time, json; sys.path.insert(0, ${JSON.stringify(S)}); sys.path.insert(0, ${JSON.stringify(join(S, 'tests'))}); import opq; import cc_rows as cc\ncon = opq.db()\n${code}`], { env }).toString();
const q = (...args) => execFileSync('python3', [join(S, 'q'), ...args], { env }).toString();

// the queue: plans, a production step, a running task, one up next, a step on the machine
const TITLES = ['Migrate images to the CDN', 'Push release 2.4 to main', 'Search speed', 'Rename the staging bucket', 'Restart the Slack watcher',
  'Tidy the docs folder', 'Move the backups', 'Eight', 'Nine', 'Ten', 'Eleven', 'Plan the archive'];
for (const t of TITLES) q('add', t);
const need = (task, cat, ask, risk, extra = '') => py(`cols = {r[1] for r in con.execute("PRAGMA table_info(needs)")}
kw = {k: v for k, v in dict(ask=${JSON.stringify(ask)}, risk=${JSON.stringify(risk)}${extra}).items() if k in cols}
names = ["task_id", "category", "action", "status", "created_at", *kw]
con.execute(f"INSERT INTO needs({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", (${task}, ${JSON.stringify(cat)}, ${JSON.stringify(cat + ': ' + ask)}, "open", opq.now(), *kw.values()))
con.commit()`);
// each view starts from the same queue: #1 #6 #7 #12 plans to approve (#8–#11 new), #2 a production push, #3 running, #4 up next, #5 a machine step
const reset = () => py(`con.execute("UPDATE tasks SET status='plan_ready', plan_summary='What: '||title, plan_path=NULL, held=0, now_flag=0 WHERE id IN (1, 6, 7, 12)")
con.execute("UPDATE tasks SET status='parked', park_reason=NULL WHERE id IN (2, 5)")
con.execute("UPDATE tasks SET status='running', session='q3-search', session_account='main' WHERE id=3")
con.execute("UPDATE tasks SET status='ready', held=0, now_flag=0 WHERE id=4")
con.execute("DELETE FROM needs")
con.commit()`) + need(2, 'production', 'Push release 2.4 to main', 'wide', ', touches="everyone who uses it", undo="revert the merge and push again"')
  + need(5, 'machine', 'Restart the Slack watcher', 'low');
const status = (id) => py(`print(con.execute("SELECT status FROM tasks WHERE id=?", (${id},)).fetchone()[0])`).trim();
const needStatus = (task) => py(`print(",".join(r[0] for r in con.execute("SELECT status FROM needs WHERE task_id=? ORDER BY id", (${task},))))`).trim();

// what Varys said before; the stand-in takes what is typed into it
py(`t = time.time() - 300
cc.append(${JSON.stringify(TX)}, cc.user_turn("morning", t, ${JSON.stringify(GF)}), cc.said("Morning. #1's plan and #2's push wait on you.", t + 5, ${JSON.stringify(GF)}))`);
execFileSync('tmux', ['new-session', '-d', '-s', 'godfather', '-x', '160', '-y', '40', `python3 ${join(S, 'tests/fake_godfather.py')} ${TX} ${CTL} ${GF}`]);
const pane = execFileSync('tmux', ['list-panes', '-t', '=varys', '-F', '#{pane_pid}']).toString().trim();
writeFileSync(join(T, 'main/sessions', `${pane}.json`), JSON.stringify({ pid: Number(pane), sessionId: 'S1', cwd: GF, status: 'idle' }));
const got = () => { try { return readFileSync(join(CTL, 'got.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l).text); } catch { return []; } };

const ui = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const base = `http://localhost:${port}`;
for (let i = 0; i < 60; i++) { try { if ((await fetch(base + '/api/health')).ok) break; } catch {} await new Promise(r => setTimeout(r, 250)); }

let fails = 0;
const check = (name, ok, got) => { if (ok) console.log('ok  ', name); else { fails++; console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 400)); } };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch {} await sleep(150); } return false; };
const shots = process.env.SLASH_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
const browser = await chromium.launch();

const openChat = async (page) => {
  await page.locator('.gf-dock, #chat-input').first().waitFor({ timeout: 20000 });
  if (await page.locator('.gf-dock').count()) {
    await page.locator('.gf-dock').first().click();
    await page.locator('#gf-chat').waitFor({ state: 'visible' });
  } else await page.locator('#chat-input').scrollIntoViewIfNeeded();
  await page.locator('#chat-input').focus();
};
const menuText = async (page, box = '#chat-input') => page.evaluate((b) => { const ta = document.querySelector(b); const m = ta && document.getElementById(ta.getAttribute('aria-controls')); return m && !m.hidden ? m.innerText : ''; }, box);
const options = async (page, box = '#chat-input') => page.evaluate((b) => { const ta = document.querySelector(b); const m = document.getElementById(ta.getAttribute('aria-controls')); return m.hidden ? [] : [...m.querySelectorAll('[role=option]')].map(o => o.innerText.replace(/\s+/g, ' ').trim()); }, box);
const dashRows = (page) => page.locator('#chat-log .cl-dash');
const lastDash = (page) => dashRows(page).last();
const typeIn = async (page, text, box = '#chat-input') => { await page.locator(box).fill(''); await page.locator(box).focus(); await page.keyboard.type(text, { delay: 15 }); };

const views = [['classic', '/text', { width: 1280, height: 900 }], ['3d', '/3d', { width: 1280, height: 900 }], ['3d-375', '/3d', { width: 375, height: 760 }]];
for (const [view, path, vp] of views) {
  reset();
  const phone = vp.width < 500;
  const ctx = await browser.newContext({ viewport: vp, ...(phone ? { isMobile: true, hasTouch: true } : {}) });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(base + path, { waitUntil: 'domcontentloaded' });
  await openChat(page);
  const sentBefore = got().length;

  // 1. "/" opens the menu
  await typeIn(page, '/');
  check(`${view}: "/" opens the menu`, await waitFor(async () => (await options(page)).length >= 12), await options(page));
  const ta = page.locator('#chat-input');
  check(`${view}: the box is a combobox, expanded, pointing at a listbox`, await ta.getAttribute('role') === 'combobox' && await ta.getAttribute('aria-expanded') === 'true'
    && await page.evaluate(() => document.getElementById(document.querySelector('#chat-input').getAttribute('aria-controls')).getAttribute('role')) === 'listbox');
  const mt = await menuText(page);
  check(`${view}: Look and Do, and every command`, /Look/i.test(mt) && /\bDo\b/i.test(mt) && ['/needs', '/status', '/plan', '/stats', '/offhours', '/settings', '/help', '/approve', '/now', '/hold', '/release', '/add'].every(c => mt.includes(c)), mt);
  check(`${view}: "anything else goes to Varys as text"`, /Anything else goes to Varys as text/.test(mt), mt);
  await shot(page, `${view}-menu`);
  if (phone) {
    const box = await page.evaluate(() => { const m = document.getElementById(document.querySelector('#chat-input').getAttribute('aria-controls')); const r = m.getBoundingClientRect(); return { x: r.x, w: r.width, top: r.top }; });
    check(`${view}: the menu fits the screen`, box.x >= 0 && box.x + box.w <= 375 && box.top >= 0, box);
    const hts = await page.evaluate(() => [...document.querySelectorAll('[role=option]')].filter(o => o.offsetParent).map(o => o.getBoundingClientRect().height));
    check(`${view}: each line is a tap target (44 px)`, hts.length && hts.every(x => x >= 43.5), hts);
  }

  // 2. "/ap" → /approve; Enter fills it; the tasks an Approve would approve, by title; ↓ Enter fills a number; Enter runs
  await page.keyboard.type('ap', { delay: 15 });
  check(`${view}: "/ap" narrows to /approve`, await waitFor(async () => { const o = await options(page); return o.length === 2 && /^\/approve/.test(o[0]) && /Send “\/ap” to Varys as text/.test(o[1]); }), await options(page));
  if (phone) await page.locator('[role=option]', { hasText: '/approve' }).first().tap();
  else await page.keyboard.press('Enter');
  check(`${view}: ${phone ? 'a tap' : 'Enter'} fills in "/approve "`, await waitFor(async () => (await ta.inputValue()) === '/approve '), await ta.inputValue());
  const cands = await options(page);
  check(`${view}: it lists what waits on an approval, by title`, cands.some(o => /#1 Migrate images to the CDN/.test(o)) && cands.some(o => /#2 Push release 2.4/.test(o))
    && cands.some(o => /#5 Restart the Slack watcher/.test(o)) && !cands.some(o => /#3 |#4 /.test(o)), cands);
  await shot(page, `${view}-approve-list`);
  const i1 = cands.findIndex(o => /#1 Migrate/.test(o));
  if (phone) await page.locator('[role=option]', { hasText: 'Migrate images' }).first().tap();
  else { for (let i = 0; i < i1; i++) await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter'); }
  check(`${view}: picking #1 fills in its number`, await waitFor(async () => (await ta.inputValue()).trim() === '/approve 1'), await ta.inputValue());
  check(`${view}: … and shows its title before it runs`, await waitFor(async () => (phone ? /Send runs it/ : /Enter runs it/).test(await menuText(page)) && /Migrate images to the CDN/.test(await menuText(page))), await menuText(page));
  await ta.press('Enter');
  check(`${view}: /approve 1 runs: a Dashboard row with q's words`, await waitFor(async () => /q approve 1/.test(await lastDash(page).innerText()) && /#1 plan approved/.test(await lastDash(page).innerText())),
    await lastDash(page).innerText().catch(() => ''));
  check(`${view}: … #1 is approved, as its button would`, status(1) === 'ready', status(1));
  check(`${view}: … your words show as a bubble`, await page.locator('#chat-log .cl-turn.you.slash', { hasText: '/approve 1' }).count() >= 1);
  check(`${view}: … and the menu closed`, (await menuText(page)) === '');
  await shot(page, `${view}-approved`);

  // 3. a production step asks first
  await typeIn(page, '/approve 2');
  await ta.press('Enter');
  const card = page.locator('#chat-log .cl-dash', { hasText: "Approve #2's production step?" }).last();
  check(`${view}: /approve 2: a confirm card`, await waitFor(async () => await card.count() > 0), await lastDash(page).innerText().catch(() => ''));
  check(`${view}: … nothing approved yet`, needStatus(2) === 'open', needStatus(2));
  check(`${view}: … who it reaches and the undo`, /everyone who uses it/.test(await card.innerText()) && /revert the merge/.test(await card.innerText()), await card.innerText());
  await shot(page, `${view}-confirm`);
  await card.locator('button', { hasText: 'Approve the step' }).click();
  check(`${view}: its button approves the step`, await waitFor(async () => needStatus(2) === 'approved'), needStatus(2));
  check(`${view}: … the card says so`, await waitFor(async () => /You approved it/.test(await card.innerText())), await card.innerText());
  check(`${view}: … and q's words follow`, await waitFor(async () => /#2 approved/.test(await lastDash(page).innerText())), await lastDash(page).innerText());

  // a number typed in part: "/approve 1" once #1 is approved, with #12 offered: Enter fills #12, never runs "/approve 1"
  if (!phone) {
    const rowsBefore = await dashRows(page).count();
    await typeIn(page, '/approve 1');
    check(`${view}: a part number lists the tasks it starts`, await waitFor(async () => /#12 Plan the archive/.test((await options(page)).join('|'))), await options(page));
    await ta.press('Enter');
    check(`${view}: … Enter fills in #12 and runs nothing`, await waitFor(async () => (await ta.inputValue()).trim() === '/approve 12') && await dashRows(page).count() === rowsBefore,
      [await ta.inputValue(), await dashRows(page).count(), rowsBefore]);
    await ta.fill('');
  }
  // a refusal, in q's words
  await typeIn(page, '/approve 3');
  await ta.press('Enter');
  check(`${view}: /approve 3 (running): refused in q's words`, await waitFor(async () => /#3 isn't waiting on an approval \(it's running\)\. Nothing changed\./.test(await lastDash(page).innerText())),
    await lastDash(page).innerText());

  // 4. /feedback goes to Varys as words, never as Claude Code's command
  const FB = `/feedback or /bug, did we make an artifact on how that looks? (${view})`;
  await typeIn(page, FB);
  check(`${view}: the menu says /feedback isn't a command`, await waitFor(async () => /No Varys command called \/feedback/.test(await menuText(page))), await menuText(page));
  await shot(page, `${view}-feedback`);
  await ta.press('Enter');
  check(`${view}: the stand-in received it tagged`, await waitFor(async () => got().includes('[chat] ' + FB)), got().slice(-3));
  check(`${view}: … never with a first /`, !got().some(t => t.trimStart().startsWith('/')), got());
  check(`${view}: your bubble shows your words, without the tag`, await waitFor(async () =>
    await page.locator('#chat-log .cl-turn.you:not(.pending):not(.slash)', { hasText: FB }).count() === 1
    && !(await page.locator('#chat-log').innerText()).includes('[chat]')), await page.locator('#chat-log').innerText().then(t => t.slice(-300)));

  // 5. Esc: plain text
  await typeIn(page, '/needs');
  await waitFor(async () => (await menuText(page)) !== '');
  await page.keyboard.press('Escape');
  check(`${view}: Esc closes the menu`, (await menuText(page)) === '' && await page.locator('#chat-input').isVisible());
  await ta.press('Enter');
  check(`${view}: … and Enter then sends "/needs" to Varys as text`, await waitFor(async () => got().filter(t => t === '[chat] /needs').length === views.findIndex(v => v[0] === view) + 1), got().slice(-3));

  // /needs, run: the rows with their buttons
  await typeIn(page, '/needs');
  await ta.press('Enter');
  check(`${view}: /needs: the Needs rows, with buttons`, await waitFor(async () => /wait(s)? on you/.test(await lastDash(page).innerText()) && await lastDash(page).locator('.cl-dn button.primary').count() >= 2),
    await lastDash(page).innerText().catch(() => ''));
  check(`${view}: nothing but /feedback and the Esc'd /needs went to Varys`, got().slice(sentBefore).every(t => t.startsWith('[chat] ')) && got().slice(sentBefore).length === 2, got().slice(sentBefore));

  // 6. a reload shows the rows where they happened
  await page.reload({ waitUntil: 'domcontentloaded' });
  await openChat(page);
  check(`${view}: after a reload the Dashboard rows are there`, await waitFor(async () => { const t = await page.locator('#chat-log').innerText(); return /q approve 1/.test(t) && /#3 isn't waiting/.test(t) && /You approved it/.test(t); }),
    await page.locator('#chat-log').innerText().then(t => t.slice(-400)));
  if (phone) {
    const sw = await page.evaluate(() => document.documentElement.scrollWidth);
    check(`${view}: nothing scrolls sideways`, sw <= 375, sw);
  }

  // 7. a task's box: #6's plan
  await page.evaluate(() => GF.openTaskPane(6, {}));
  const tbox = page.locator('#task-pane .tp-box textarea');
  await tbox.waitFor({ state: 'visible', timeout: 10000 });
  await typeIn(page, '/', '#task-pane .tp-box textarea');
  const topts = await options(page, '#task-pane .tp-box textarea');
  check(`${view}: in #6's box "/" offers its own commands`, topts.some(o => /^\/approve/.test(o)) && topts.some(o => /^\/hold/.test(o)) && topts.some(o => /^\/plan/.test(o)) && !topts.some(o => /^\/needs|^\/add/.test(o)), topts);
  check(`${view}: … for #6`, /For #6/.test(await menuText(page, '#task-pane .tp-box textarea')), await menuText(page, '#task-pane .tp-box textarea'));
  await shot(page, `${view}-task-box`);
  await page.keyboard.type('approve', { delay: 15 });
  await tbox.press('Enter');
  check(`${view}: /approve in #6's box approves #6`, await waitFor(async () => status(6) === 'ready'), status(6));
  check(`${view}: … the answer shows above the box`, await waitFor(async () => /#6 plan approved/.test(await page.locator('#task-pane .tp-slash').innerText())), await page.locator('#task-pane .tp-slash').innerText().catch(() => ''));
  await page.keyboard.press('Escape');  // #359: leaves the box (INSERT → NORMAL) ...
  await page.keyboard.press('Escape');  // ... and the next one closes the pane
  await page.locator('#task-pane').waitFor({ state: 'hidden', timeout: 5000 }).catch(() => {});

  // 8. the classic view's box under the card
  if (await page.locator('#dock-input').count()) {
    if (await page.locator('#gf-chat[open]').count()) await page.locator('#gf-chat .gfc-x').last().click();
    await typeIn(page, '/st', '#dock-input');
    check(`${view}: the box under the card has the menu`, await waitFor(async () => /\/status/.test(await menuText(page, '#dock-input'))), await menuText(page, '#dock-input'));
    await page.keyboard.press('ArrowDown');  // /stats → /status? the list: /status, /stats
    await page.keyboard.press('ArrowUp');
    await page.keyboard.press('Enter');
    check(`${view}: … Enter runs it and the chat opens with the answer`, await waitFor(async () => await page.locator('#gf-chat[open]').count() === 1 && /q status/.test(await lastDash(page).innerText())),
      await lastDash(page).innerText().catch(() => ''));
  }
  check(`${view}: no errors on the page`, errors.length === 0, errors);
  await ctx.close();
}

// 6b. another device sees the same rows
const other = await (await browser.newContext({ viewport: { width: 375, height: 760 }, isMobile: true })).newPage();
await other.goto(base + '/3d', { waitUntil: 'domcontentloaded' });
await openChat(other);
check('another device shows the Dashboard rows', await waitFor(async () => /q approve 1/.test(await other.locator('#chat-log').innerText())));
await shot(other, 'phone-rows');

await browser.close();
ui.kill();
try { execFileSync('tmux', ['kill-session', '-t', '=varys'], { stdio: 'ignore' }); } catch {}
rmSync(T, { recursive: true, force: true });
console.log(fails ? `slash ui ${fails} failure(s)` : 'slash ui ok');
process.exit(fails ? 1 : 0);
