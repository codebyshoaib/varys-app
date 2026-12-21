import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// reply_ui.mjs — a reply to a message, like WhatsApp's (#297). Against a throwaway dashboard and a stand-in Varys in
// a tmux pane named godfather (fake_godfather.py), with a conversation that has Varys's message, a heartbeat line and
// a task whose worker has spoken:
//   the desk (/3d and the classic /text)  ↩ Reply shows on hover; a click puts the quote over the box ("Replying to
//       Varys"); sent, Varys gets the header on the line before the words, exactly as opq_chat writes it; the
//       bubble shows the quote, not the header, and a click on the quote shows the message it answers; Alt+↑ picks the
//       newest message, again one further back, Alt+↓ forward, past the newest none; your own message is "my message";
//       Esc drops the reply and leaves the chat open
//   the phone (/m at 390 px, touch)  a tap shows ↩ Reply; a message pulled right answers it, one pulled a little doesn't;
//       × drops it; sent, the header goes; the quote in your bubble is in the bubble's own ink; nothing wider than the phone
//   a task's chat  ↩ Reply on the worker's line puts it over the task's box (Ask Varys); sent, Varys's list has
//       "[replying to the worker …]" before the words
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/reply_ui.mjs   (through tests/run-ui.sh: a sandbox)
// REPLY_SHOTS=<dir> keeps screenshots of each state (the mockups on the task's page).
import { createRequire } from 'node:module';
import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, mkdirSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const S = join(dirname(fileURLToPath(import.meta.url)), '..');

const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const T = mkdtempSync(join(tmpdir(), 'reply-ui-'));
const GF = join(T, 'godfather'), CTL = join(T, 'ctl');
const TX_DIR = join(T, 'main/projects', GF.replace(/[^A-Za-z0-9]/g, '-'));
const TX = join(TX_DIR, 'S1.jsonl');
for (const d of [join(T, 'main/sessions'), GF, join(CTL, 'jobs'), TX_DIR]) mkdirSync(d, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${port}\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\nPRESET=engineer\n`);
const env = { ...process.env, OPQ_DB: `${T}/q.db`, OPQ_STATE: `${T}/state`, OPQ_CONFIG: `${T}/config`, OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_NO_PUSH: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const py = (code) => execFileSync('python3', ['-c', `import sys, time, json; sys.path.insert(0, ${JSON.stringify(join(S, 'tests'))}); sys.path.insert(0, ${JSON.stringify(S)}); import cc_rows as cc\n${code}`], { env }).toString();

// the conversation so far: a message, Varys's answer, a heartbeat line and its short answer (folded on the desk)
const t0 = Date.now() / 1000;
const PLANS = 'Two plans wait for you: #12 and #14. #12 moves the CDN; #14 fixes the export.';
const HB = '#46 is live and checked.';
const at = { plans: t0 - 600, hb: t0 - 300 };
py(`cc.append(${JSON.stringify(TX)}, cc.user_turn("morning", ${t0 - 660}, ${JSON.stringify(GF)}), cc.said(${JSON.stringify(PLANS)}, ${at.plans}, ${JSON.stringify(GF)}),
          cc.user_turn("[queue] heartbeat: 1 new for the operator: #46 is live and checked", ${at.hb - 2}, ${JSON.stringify(GF)}),
          cc.said(${JSON.stringify(HB)}, ${at.hb}, ${JSON.stringify(GF)}))`);
execFileSync('tmux', ['new-session', '-d', '-s', 'godfather', '-x', '160', '-y', '40', `python3 ${join(S, 'tests/fake_godfather.py')} ${TX} ${CTL} ${GF}`]);
const pane = execFileSync('tmux', ['list-panes', '-t', '=varys', '-F', '#{pane_pid}']).toString().trim();
writeFileSync(join(T, 'main/sessions', `${pane}.json`), JSON.stringify({ pid: Number(pane), sessionId: 'S1', cwd: GF, status: 'idle' }));
// a task whose worker has spoken (its chat in the task's pane)
execFileSync('python3', [join(S, 'q'), 'add', 'fix the export', '--go'], { env });
const WORK = '/srv/x/workspace';
const WORKER = 'WORKER-LATEST: I can keep the old export or drop it; keeping it costs a day.';
{
  const d = join(T, 'main', 'projects', WORK.replace(/[^A-Za-z0-9]/g, '-'));
  mkdirSync(d, { recursive: true });
  const isoAgo = (m) => new Date(Date.now() - m * 60000).toISOString();
  const rows = [{ type: 'custom-title', customTitle: 'q1-fix', sessionId: 'w1' },
    { uuid: 'w1-0', timestamp: isoAgo(30), sessionId: 'w1', isSidechain: false, type: 'user', message: { role: 'user', content: '[Queue task #1 · build] You are an unattended worker.' } },
    { uuid: 'w1-1', timestamp: isoAgo(5), sessionId: 'w1', isSidechain: false, type: 'assistant', message: { role: 'assistant', content: [{ type: 'text', text: WORKER }] } }];
  writeFileSync(join(d, 'w1.jsonl'), rows.map(r => JSON.stringify(r)).join('\n') + '\n');
  py(`import sqlite3; c = sqlite3.connect(${JSON.stringify(env.OPQ_DB)})
c.execute("update tasks set status='running', session='q1-fix', session_account='main' where id=1")
c.execute("insert into events(task_id, at, kind, actor, text) values (1, ?, 'worker-started', 'dispatcher', 'q1-fix on main (opus)')", (${t0 - 1900},))
c.commit()`);
}

// the exact text Varys should get: the PC's own header (opq_chat), so the page, the server and the session agree
const withReply = (words, reply) => py(`import opq_chat; print(opq_chat.with_reply(${JSON.stringify(words)}, json.loads(${JSON.stringify(JSON.stringify(reply))})), end="")`);
const isoOf = (ts) => new Date(ts * 1000).toISOString();
const plan = (text, ...jobs) => writeFileSync(join(CTL, 'jobs', createHash('sha1').update(text.replace(/\s+/g, ' ').trim()).digest('hex') + '.json'), JSON.stringify(jobs));
const got = () => { try { return readFileSync(join(CTL, 'got.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)).filter(g => g.text); } catch { return []; } };

const ui = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const base = `http://localhost:${port}`;
for (let i = 0; i < 60; i++) { try { if ((await fetch(base + '/api/health')).ok) break; } catch {} await new Promise(r => setTimeout(r, 250)); }

let fails = 0;
const check = (name, ok, gotv) => { if (ok) console.log('ok  ', name); else { fails++; console.log('FAIL', name, gotv === undefined ? '' : JSON.stringify(gotv).slice(0, 500)); } };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch {} await sleep(200); } return false; };
const shots = process.env.REPLY_SHOTS;
const shot = async (page, name, el) => { if (!shots) return; mkdirSync(shots, { recursive: true }); await (el || page).screenshot({ path: join(shots, name + '.png') }); };
const browser = await chromium.launch();
// the chat redraws when something changes (a poll): an element found a moment ago may be a new one by now
const again = async (fn, n = 6) => { let last; for (let i = 0; i < n; i++) { try { return await fn(); } catch (e) { last = e; await sleep(250); } } throw last; };
const barText = (page, scope = '') => page.locator(`${scope} .cl-replybar:not([hidden])`).innerText().catch(() => '');
const gfBody = (page, text) => page.locator('#chat-log .cl-r', { hasText: text }).first();
const sentBubble = (page, text) => page.locator('#chat-log .cl-turn.you:not(.pending):not(.queued):not(.unconf)', { hasText: text });

try {
  // ── the desk ──
  let n = 0;
  for (const [view, path] of [['3d', '/3d'], ['classic', '/text']]) {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    await page.goto(base + path, { waitUntil: 'domcontentloaded' });
    await page.locator('.gf-dock, #side #chat-input').first().waitFor({ timeout: 20000 });
    if (await page.locator('.gf-dock').count()) { await page.locator('.gf-dock').first().click(); await page.locator('#gf-chat').waitFor({ state: 'visible' }); }
    check(`${view}: the conversation shows`, await waitFor(async () => (await gfBody(page, 'Two plans wait').count()) > 0), await page.locator('#chat-log').innerText().catch(() => ''));

    // ↩ Reply on hover; a click quotes it over the box
    const msg = gfBody(page, 'Two plans wait');
    const rb = msg.locator('.cl-rb');
    check(`${view}: ↩ Reply hidden until the pointer is on the message`, await rb.evaluate(b => getComputedStyle(b).opacity) === '0');
    await again(() => msg.hover());
    check(`${view}: … and shown on hover`, await waitFor(async () => await rb.evaluate(b => getComputedStyle(b).opacity) === '1', 2000));
    await shot(page, `desk-${view}-hover`);
    await again(() => rb.click());
    const bar1 = await barText(page);
    check(`${view}: a click quotes it over the box: who and its words`, /Replying to\s*Varys/.test(bar1) && bar1.includes('Two plans wait for you'), bar1);
    check(`${view}: … the box has the focus`, await page.evaluate(() => document.activeElement && document.activeElement.id === 'chat-input'));
    check(`${view}: … and the message is marked`, await msg.evaluate(e => e.classList.contains('cl-picked')));
    await page.locator('#chat-input').fill(`approve the first (${view})`);
    await shot(page, `desk-${view}-bar`);

    const words = `approve the first (${view})`;
    const want = withReply(words, { role: 'godfather', at: isoOf(at.plans), text: PLANS });
    plan(want, { do: 'turn', reply: `Approved #12 (${view}).` });
    const before = got().length;
    await page.locator('#chat-input').press('Enter');
    check(`${view}: the bar goes once it is sent`, await waitFor(async () => !(await barText(page)), 3000));
    check(`${view}: Varys gets the header on the line before the words`, await waitFor(() => got().length > before && got()[got().length - 1].text === want), [got().slice(-1)[0], want]);
    check(`${view}: … the header names it and quotes it whole`, /^\[replying to Varys \d{1,2}:\d{2}: "Two plans wait for you: #12 and #14\. #12 moves the CDN; #14 fixes the export\."\]\n/.test(want), want);
    const sent = sentBubble(page, words);
    check(`${view}: the bubble shows the quote above the words`, await waitFor(async () => await sent.count() === 1 && /Varys/.test(await sent.locator('.cl-q').innerText()) && /Two plans wait/.test(await sent.locator('.cl-q').innerText())),
      await page.locator('#chat-log .cl-turn.you').allInnerTexts());
    check(`${view}: … never the header itself`, !/\[replying to/.test(await page.locator('#chat-log').innerText()));
    await shot(page, `desk-${view}-sent`);
    await again(() => sent.locator('.cl-q').click());
    check(`${view}: a click on the quote shows the message it answers`, await waitFor(() => msg.evaluate(e => e.classList.contains('cl-flash')), 2000));
    check(`${view}: Varys's answer came`, await waitFor(async () => (await gfBody(page, `Approved #12 (${view})`).count()) > 0));

    // Alt+↑ / Alt+↓ in the box: the messages on show, newest first
    const box = page.locator('#chat-input');
    const onShow = () => page.evaluate(() => [...document.querySelectorAll('#chat-log .cl-r')].filter(n => n.getClientRects().length)
      .map(n => n.dataset.rk).filter((k, i, a) => a.indexOf(k) === i).reverse());
    const picked = () => page.evaluate(() => (document.querySelector('#chat-log .cl-picked') || {}).dataset?.rk || null);
    const order = await onShow();
    await box.focus();
    await box.press('Alt+ArrowUp');
    check(`${view}: Alt+↑ picks the newest message`, /Approved #12/.test(await barText(page)) && await picked() === order[0], [await barText(page), await picked(), order.slice(0, 3)]);
    await box.press('Alt+ArrowUp');
    const own = await barText(page);
    check(`${view}: Alt+↑ again, the one before it: yours`, /Replying to\s*You/.test(own) && own.includes(words) && !own.includes('[replying') && await picked() === order[1], own);
    await box.press('Alt+ArrowUp');
    check(`${view}: … again, the one before that`, await picked() === order[2], [await picked(), order.slice(0, 3)]);
    await box.press('Alt+ArrowDown');
    check(`${view}: Alt+↓ goes forward`, (await barText(page)).includes(words), await barText(page));
    await box.press('Alt+ArrowDown'); await box.press('Alt+ArrowDown');
    check(`${view}: … past the newest, no reply`, !(await barText(page)));
    await box.press('Alt+ArrowUp'); await box.press('Alt+ArrowUp');
    const w2 = `me again (${view})`;
    const want2 = withReply(w2, { role: 'you', at: isoOf(Date.now() / 1000), text: words });
    // the operator's own message: "my message" (its time is when it was read, so check the shape, not the minute)
    const before2 = got().length;
    await box.fill(w2); await box.press('Enter');
    check(`${view}: a reply to your own message: "my message"`, await waitFor(() => got().length > before2), got().slice(-1));
    const g2 = (got().slice(-1)[0] || {}).text || '';
    check(`${view}: … quoting your words, not the header they had`, g2.startsWith('[replying to my message ') && g2.endsWith(`: "${words}"]\n${w2}`), [g2, want2]);

    if (view === 'classic') {  // the popup: Esc drops the reply first, the chat stays open
      await box.press('Alt+ArrowUp');
      check(`${view}: a reply is being written`, !!(await barText(page)));
      await box.press('Escape');
      check(`${view}: Esc drops it`, !(await barText(page)));
      check(`${view}: … and the chat stays open`, await page.locator('#gf-chat').isVisible());
    }
    // the heartbeat line (folded on the desk) answered by its ↩ Reply
    const hb = gfBody(page, HB);
    await again(async () => { await hb.hover(); await hb.locator('.cl-rb').click({ timeout: 3000 }); });
    check(`${view}: a heartbeat line's answer can be replied to`, (await barText(page)).includes(HB), await barText(page));
    check(`${view}: … and its fold didn't open or close for it`, await page.evaluate(() => [...document.querySelectorAll('#chat-log details.cl-fold')].every(d => !d.open)));
    await page.locator('.cl-replybar .rq-x').click();
    check(`${view}: × drops the reply`, !(await barText(page)));
    check(`${view}: no page errors`, errors.length === 0, errors);
    n++;
    await ctx.close();
  }

  // ── a task's chat: the reply goes with the task's box ──
  {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    await page.goto(base + '/3d', { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => typeof openTask === 'function', null, { timeout: 20000 });
    await page.evaluate(() => openTask(1));
    const line = page.locator('.task-pane .tp-chat-log .cl-r', { hasText: 'WORKER-LATEST' }).first();
    check('task: its worker\'s line shows', await waitFor(async () => await line.count() === 1));
    await again(async () => { await line.hover(); await line.locator('.cl-rb').click({ timeout: 3000 }); });
    const pb = await barText(page, '.task-pane');
    check('task: ↩ Reply puts the worker\'s line over the task\'s box', /Replying to\s*Worker/.test(pb) && pb.includes('I can keep the old export'), pb);
    check('task: … the box is Ask Varys, with the focus', await page.evaluate(() => document.activeElement && document.activeElement.closest('.tp-box') !== null));
    await page.locator('.task-pane .tp-box textarea').fill('keep the old one');
    await shot(page, 'desk-task-bar');
    await page.locator('.task-pane .tp-box textarea').press('Enter');
    const front = () => JSON.parse(py(`import opq; print(json.dumps([m["text"] for m in opq.front_pending(opq.db()) if m["task_id"] == 1]))`));
    check('task: Varys\'s list has what it answers before the words', await waitFor(() => front().some(t => /^message via task #1: \[replying to the worker \d{1,2}:\d{2}: "WORKER-LATEST: I can keep the old export/.test(t) && t.endsWith('"] keep the old one'))), front());
    check('task: the bar goes once it is sent', !(await barText(page, '.task-pane')));
    check('task: what you told Varys shows the words, marked as a reply', await waitFor(async () => /↩ keep the old one/.test(await page.locator('.task-pane .tp-talk').innerText())),
      await page.locator('.task-pane .tp-talk').innerText().catch(() => ''));
    await ctx.close();
  }

  // ── the phone ──
  for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: scheme });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    await page.goto(base + '/m#chat', { waitUntil: 'domcontentloaded' });
    const msg = gfBody(page, 'Two plans wait');
    check(`phone ${scheme}: the chat shows`, await waitFor(async () => await msg.count() === 1 && await msg.isVisible(), 20000));
    await again(() => msg.scrollIntoViewIfNeeded());
    if (scheme === 'light') {
      // a tap shows ↩ Reply; a tap on it quotes the message
      await again(() => msg.tap());
      check('phone: a tap shows ↩ Reply', await waitFor(async () => await msg.evaluate(e => e.classList.contains('cl-act')) && await msg.locator('.cl-rb').evaluate(b => getComputedStyle(b).opacity) === '1', 2000));
      await shot(page, 'phone-tap');
      await again(() => msg.locator('.cl-rb').tap());
      check('phone: … its tap quotes the message over the box', /Replying to\s*Varys/.test(await barText(page)));
      await page.locator('.cl-replybar .rq-x').tap();
      check('phone: × drops it', !(await barText(page)));
    }
    // a message pulled right answers it; a little doesn't
    const pull = (dx, end = true) => msg.evaluate((el, [dx, end]) => {
      const r = el.getBoundingClientRect(), x = r.left + 40, y = r.top + r.height / 2;
      const t = (cx) => new Touch({ identifier: 7, target: el, clientX: cx, clientY: y });
      const fire = (type, touch, list) => el.dispatchEvent(new TouchEvent(type, { bubbles: true, cancelable: true, touches: list, targetTouches: list, changedTouches: [touch] }));
      fire('touchstart', t(x), [t(x)]);
      for (let i = 1; i <= 6; i++) fire('touchmove', t(x + dx * i / 6), [t(x + dx * i / 6)]);
      if (end) fire('touchend', t(x + dx), []);
    }, [dx, end]);
    await again(() => pull(30));
    check(`phone ${scheme}: pulled a little, nothing`, !(await barText(page)));
    await again(() => pull(90, false));
    await shot(page, `phone-${scheme}-swipe`);
    await msg.evaluate((el) => { const t = new Touch({ identifier: 7, target: el, clientX: 200, clientY: 300 }); el.dispatchEvent(new TouchEvent('touchend', { bubbles: true, touches: [], changedTouches: [t] })); });
    check(`phone ${scheme}: pulled right, it is answered`, /Replying to\s*Varys/.test(await barText(page)), await barText(page));
    check(`phone ${scheme}: … and it springs back`, await waitFor(() => msg.evaluate(e => !(e.closest('.cl-turn') || e).style.transform), 2000));
    const words = `from the phone (${scheme})`;
    const want = withReply(words, { role: 'godfather', at: isoOf(at.plans), text: PLANS });
    await page.locator('#chat-input').fill(words);
    await shot(page, `phone-${scheme}-bar`);
    const before = got().length;
    await page.locator('#chat-form .go').tap();
    check(`phone ${scheme}: Varys gets the header`, await waitFor(() => got().length > before && got()[got().length - 1].text === want), [got().slice(-1)[0], want]);
    const sent = sentBubble(page, words);
    check(`phone ${scheme}: the bubble shows the quote`, await waitFor(async () => await sent.count() === 1 && await sent.locator('.cl-q').count() === 1));
    const ink = await sent.evaluate(b => [getComputedStyle(b.querySelector('.cl-q b')).color, getComputedStyle(b.querySelector('.cl-body')).color]);
    check(`phone ${scheme}: … in the bubble's own ink`, ink[0] === ink[1], ink);
    await again(() => sent.scrollIntoViewIfNeeded());
    await shot(page, `phone-${scheme}-sent`);
    check(`phone ${scheme}: nothing wider than the phone`, await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.querySelector('#chat-log').scrollWidth <= document.querySelector('#chat-log').clientWidth));
    check(`phone ${scheme}: no page errors`, errors.length === 0, errors);
    await ctx.close();
  }
} catch (e) {
  fails++;
  console.log('FAIL', String(e.stack || e).split('\n').slice(0, 3).join(' '));
} finally {
  await browser.close();
  ui.kill();
  try { execFileSync('tmux', ['kill-session', '-t', '=varys']); } catch {}
}
if (fails) { console.log(`${fails} check(s) failed`); process.exit(1); }
console.log('reply ok');
