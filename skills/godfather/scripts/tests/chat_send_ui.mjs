import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_send_ui.mjs — a message sent from the dashboard chat never hangs on "sending…" (#65). Against a throwaway
// dashboard and a stand-in Varys in a tmux pane named godfather (fake_godfather.py), marked busy, that writes the
// rows Claude Code writes for what is typed into it. In both views (/ and /3d):
//   1. sent while Varys works: "sending…" with its time, then "queued" while Claude Code holds it, then read —
//      in the history where Varys read it (after the step it was busy with, before its reply), marked "read
//      while working", and still there after a reload;
//   2. it clears with 15 steps after it (more than the 12 lines the chat used to look at);
//   3. it clears when Claude Code wrapped it in <pasted_content> tags;
//   4. it clears when it holds something the dashboard masks (a key);
//   5. it clears when 160 steps came after it (a tab hidden a long while: more than the lines the chat gets);
//   6. no trace after 20 s (Playwright's clock): "Not confirmed" with Resend · Copy · Dismiss; Copy copies it,
//      Resend goes back to "sending…" and clears once it shows, Dismiss removes it; at 375 px it fits.
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/chat_send_ui.mjs
// Starts its own dashboard and tmux session: run it through tests/run-ui.sh (a sandbox: its own HOME and tmux server).
// CHAT_SEND_SHOTS=<dir> keeps screenshots of the states.
import { createRequire } from 'node:module';
import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, rmSync, mkdirSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const S = join(dirname(fileURLToPath(import.meta.url)), '..');

const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const T = mkdtempSync(join(tmpdir(), 'chat-send-'));
const GF = join(T, 'godfather'), CTL = join(T, 'ctl');
const TX_DIR = join(T, 'main/projects', GF.replace(/[^A-Za-z0-9]/g, '-'));
const TX = join(TX_DIR, 'S1.jsonl');
for (const d of [join(T, 'main/sessions'), GF, join(CTL, 'jobs'), TX_DIR]) mkdirSync(d, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${port}\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\nPRESET=engineer\n`);
const env = { ...process.env, OPQ_DB: `${T}/q.db`, OPQ_STATE: `${T}/state`, OPQ_CONFIG: `${T}/config`, OPQ_DATA: T, OPQ_NO_KICK: '1' };
const py = (code) => execFileSync('python3', ['-c', `import sys, time, json; sys.path.insert(0, ${JSON.stringify(join(S, 'tests'))}); import cc_rows as cc\n${code}`], { env }).toString();

// what Varys said before: a reply, then a step it is still busy with
py(`t = time.time() - 120
cc.append(${JSON.stringify(TX)}, cc.user_turn("morning", t, ${JSON.stringify(GF)}), cc.said("Morning. Two tasks are running.", t + 5, ${JSON.stringify(GF)}),
          cc.queue_op("enqueue", "review #52", t + 30), cc.queue_op("dequeue", None, t + 30), cc.user_turn("review #52", t + 30, ${JSON.stringify(GF)}),
          cc.tool_use("q review 52 --run-tests", t + 40, ${JSON.stringify(GF)}))`);
execFileSync('tmux', ['new-session', '-d', '-s', 'godfather', '-x', '160', '-y', '40', `python3 ${join(S, 'tests/fake_godfather.py')} ${TX} ${CTL} ${GF}`]);
const pane = execFileSync('tmux', ['list-panes', '-t', '=varys', '-F', '#{pane_pid}']).toString().trim();
writeFileSync(join(T, 'main/sessions', `${pane}.json`), JSON.stringify({ pid: Number(pane), sessionId: 'S1', cwd: GF, status: 'busy' }));
// what the stand-in does with a message, keyed by its text (fake_godfather.py): one job per arrival
const plan = (text, ...jobs) => writeFileSync(join(CTL, 'jobs', createHash('sha1').update(text.replace(/\s+/g, ' ').trim()).digest('hex') + '.json'), JSON.stringify(jobs));
// how many times the stand-in got (and finished with) this message
const received = (text) => { try { return readFileSync(join(CTL, 'got.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)).filter(g => g.text === text).length; } catch { return 0; } };
const release = () => writeFileSync(join(CTL, 'release'), '');

const ui = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const base = `http://localhost:${port}`;
for (let i = 0; i < 60; i++) { try { if ((await fetch(base + '/api/health')).ok) break; } catch {} await new Promise(r => setTimeout(r, 250)); }

let fails = 0;
const check = (name, ok, got) => { if (ok) console.log('ok  ', name); else { fails++; console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 400)); } };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await fn()) return true; await sleep(200); } return false; };
const shots = process.env.CHAT_SEND_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
const browser = await chromium.launch();

// the classic view opens the chat from its Varys card; the 3D side holds the conversation itself (#132)
const openChat = async (page) => {
  await page.locator('.gf-dock, #side #chat-input').first().waitFor({ timeout: 20000 });
  if (await page.locator('.gf-dock').count()) {
    await page.locator('.gf-dock').first().click();
    await page.locator('#gf-chat').waitFor({ state: 'visible' });
  } else await page.locator('#chat-input').scrollIntoViewIfNeeded();
};
const send = async (page, text) => { await page.locator('#chat-input').fill(text); await page.locator('#chat-input').press('Enter'); };
const pendings = (page) => page.locator('#chat-log .cl-turn.you.pending, #chat-log .cl-turn.you.queued, #chat-log .cl-turn.you.unconf');
const bubble = (page, text) => page.locator('#chat-log .cl-turn.you', { hasText: text });
const sentBubble = (page, text) => page.locator('#chat-log .cl-turn.you:not(.pending):not(.queued):not(.unconf)', { hasText: text });
const turnsText = (page) => page.locator('#chat-log .cl-turn').allInnerTexts();
// what the log and the stand-in say, for a failure's report
const why = async (page) => ({ log: (await page.locator('#chat-log').innerText().catch(() => '')).slice(-300),
  got: (() => { try { return execFileSync('tail', ['-n', '4', join(CTL, 'got.jsonl')]).toString(); } catch { return ''; } })(),
  api: await fetch(base + '/api/chat').then(r => r.json()).then(j => ({ state: j.state, outbox: j.outbox, queued: j.queued })).catch(e => String(e)),
  tmux: (() => { try { execFileSync('tmux', ['has-session', '-t', '=varys']); return 'up'; } catch { return 'gone'; } })() });
const tap = async (loc, name) => { try { await loc.click({ timeout: 5000 }); } catch (e) { check(name, false, String(e).split('\n')[0]); } };
const busyStep = (cmd) => py(`cc.append(${JSON.stringify(TX)}, cc.tool_use(${JSON.stringify(cmd)}, None, ${JSON.stringify(GF)}))`);  // Varys is mid-step

const only = process.env.CHAT_SEND_ONLY;  // 'unconf': only part 6 (while working on it)
for (const [view, path] of only === 'unconf' ? [] : [['classic', '/text'], ['3d', '/3d']]) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(base + path, { waitUntil: 'domcontentloaded' });
  await openChat(page);
  check(`${view}: Varys shows busy`, await waitFor(async () => /busy/.test(await page.locator('#chat-state').innerText())), await page.locator('#chat-state').innerText());

  // 1. sent while it works: sending → queued → read, where it was read
  busyStep(`q review 52 --run-tests  # ${view}`);
  const A = `[${view}] That's great. Log these as improvements, lower priority:\n\nThe lock screen should work on a Mac too.`;
  const REPLY = `Logged as #63 (${view}), low priority: the lock screen on a Mac.`;
  plan(A, { do: 'mid', wrap: true, hold: true, reply: REPLY });
  await send(page, A);
  check(`${view}: at once, "sending…" with its time`, await waitFor(async () => /sending…\s*\d{1,2}:\d{2}/.test(await pendings(page).first().innerText().catch(() => '')), 3000),
    await pendings(page).allInnerTexts());
  check(`${view}: Claude Code holds it: "queued", and what that means`, await waitFor(async () => {
    const t = await page.locator('#chat-log .cl-turn.you.queued').first().innerText().catch(() => '');
    return /queued · \d{1,2}:\d{2}/.test(t) && /Varys has this; it reads it after its current step/.test(t);
  }), await pendings(page).allInnerTexts());
  await shot(page, `${view}-queued`);
  release();
  check(`${view}: read mid-turn: the bubble clears`, await waitFor(async () => await pendings(page).count() === 0), await pendings(page).allInnerTexts());
  check(`${view}: …and it is in the history`, await sentBubble(page, 'The lock screen should work on a Mac too').count() === 1, await turnsText(page));
  check(`${view}: …marked "read while working"`, /read while working/.test(await sentBubble(page, 'The lock screen should work on a Mac too').innerText().catch(() => '')),
    await sentBubble(page, 'The lock screen should work on a Mac too').innerText().catch(() => ''));
  check(`${view}: …without the paste tags`, !/pasted_content/.test(await page.locator('#chat-log').innerText()));
  await waitFor(async () => (await turnsText(page)).some(t => t.includes(REPLY)));
  {
    const ts = await turnsText(page);
    const mine = ts.findIndex(t => t.includes('The lock screen should work on a Mac too') && /read while working/.test(t));
    const reply = ts.findIndex(t => t.includes(REPLY));
    check(`${view}: …where Varys read it: after the step it was busy with, before its reply`,
      mine > 0 && /^Varys[\s\S]*Ran \d+ shell command/.test(ts[mine - 1]) && mine < reply, { mine, reply, before: ts[mine - 1], ts: ts.slice(-4) });
  }
  await shot(page, `${view}-read`);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await openChat(page);
  check(`${view}: after a reload it is still there, marked`, await waitFor(async () => /read while working/.test(await sentBubble(page, 'The lock screen should work on a Mac too').innerText().catch(() => ''))));

  // 2. 15 steps after it
  const B = `[${view}] what is waiting on me?`;
  plan(B, { do: 'turn', tools: 15 });
  await send(page, B);
  check(`${view}: with 15 steps after it, the bubble clears`, await waitFor(async () => await pendings(page).count() === 0 && await sentBubble(page, B).count() === 1),
    await pendings(page).allInnerTexts());

  // 3. wrapped in <pasted_content> tags, read as a new turn
  const C = `[${view}] one more thing:\nopen a task as a centred floating pane.`;
  plan(C, { do: 'turn', wrap: true });
  await send(page, C);
  check(`${view}: wrapped in paste tags, the bubble clears`, await waitFor(async () => await pendings(page).count() === 0 && await sentBubble(page, 'open a task as a centred floating pane').count() === 1),
    await pendings(page).allInnerTexts());

  // 4. something the dashboard masks
  const D = `[${view}] the key is OPENAI_API_KEY=sk-test0123456789abcdefghij for the replay`;
  plan(D, { do: 'turn' });
  await send(page, D);
  check(`${view}: with a key in it, the bubble clears`, await waitFor(async () => await pendings(page).count() === 0 && await sentBubble(page, `[${view}] the key is`).count() === 1),
    await pendings(page).allInnerTexts());
  check(`${view}: …and the key is masked`, !/sk-test0123456789/.test(await page.locator('#chat-log').innerText()));

  // 5. many steps after it (a tab hidden a long while): further back than the lines the chat gets
  const E = `[${view}] run the long check`;
  plan(E, { do: 'turn', tools: 160 });
  await send(page, E);
  check(`${view}: with 160 steps after it, the bubble still clears`,
    await waitFor(async () => received(E) === 1 && await pendings(page).count() === 0 && await page.locator('#chat-log .cl-turn.waiting').count() === 0, 15000),
    { got: received(E), log: await pendings(page).allInnerTexts() });
  check(`${view}: no page errors`, errors.length === 0, errors);
  await ctx.close();
}

// 6. no trace: Not confirmed after 20 s; Copy, Resend, Dismiss. Classic at desk width, 3D at phone width.
for (const [view, path, vp] of [['classic', '/text', { width: 1280, height: 900 }], ['3d', '/3d', { width: 375, height: 760 }]]) {
  const phone = vp.width < 500;
  const ctx = await browser.newContext({ viewport: vp, ...(phone ? { isMobile: true, hasTouch: true } : {}), permissions: ['clipboard-read', 'clipboard-write'] });
  const page = await ctx.newPage();
  await page.clock.install();
  await page.goto(base + path, { waitUntil: 'domcontentloaded' });
  await openChat(page);
  const N = `[${view}] did this arrive?`;
  plan(N, { do: 'none' }, { do: 'turn' });
  await send(page, N);
  check(`${view}: a send with no trace waits as "sending…"`, await waitFor(async () => /sending…/.test(await pendings(page).first().innerText().catch(() => '')), 3000));
  await sleep(2500);  // the POST is back
  check(`${view}: …not "Not confirmed" before 20 s`, !/Not confirmed/.test(await page.locator('#chat-log').innerText()));
  await page.clock.fastForward(21000);
  const unconf = page.locator('#chat-log .cl-turn.you.unconf');
  check(`${view}: after 20 s: "Not confirmed" with Resend · Copy · Dismiss`, await waitFor(async () => {
    const t = await unconf.first().innerText().catch(() => '');
    return /Not confirmed: Varys hasn't shown this after 20\s+s/.test(t) && /Resend/.test(t) && /Copy/.test(t) && /Dismiss/.test(t);
  }), await why(page));
  await shot(page, `${view}-not-confirmed${phone ? '-375' : ''}`);
  if (phone) {
    const sw = await page.evaluate(() => document.documentElement.scrollWidth);
    check(`${view} 375 px: nothing scrolls sideways`, sw <= 375, sw);
    const box = await unconf.first().boundingBox({ timeout: 5000 }).catch(() => null);
    check(`${view} 375 px: the bubble fits the screen`, box && box.x >= 0 && box.x + box.width <= 375, box);
  }
  await tap(unconf.locator('button', { hasText: 'Copy' }), `${view}: Copy is there`);
  check(`${view}: Copy puts the message on the clipboard`, await waitFor(async () => (await page.evaluate(() => navigator.clipboard.readText()).catch(() => '')) === N, 3000));
  await tap(unconf.locator('button', { hasText: 'Resend' }), `${view}: Resend is there`);
  check(`${view}: Resend: back to "sending…"`, await waitFor(async () => /sending…/.test(await pendings(page).first().innerText().catch(() => '')), 3000), await pendings(page).allInnerTexts());
  check(`${view}: …and it clears once it shows`, await waitFor(async () => received(N) === 2 && await pendings(page).count() === 0 && await sentBubble(page, N).count() === 1),
    { got: received(N), log: await pendings(page).allInnerTexts() });

  const M = `[${view}] lost in a menu`;
  plan(M, { do: 'none' });
  await send(page, M);
  await sleep(2500);
  await page.clock.fastForward(21000);
  check(`${view}: another one, not confirmed`, await waitFor(async () => await unconf.count() === 1));
  await tap(unconf.locator('button', { hasText: 'Dismiss' }), `${view}: Dismiss is there`);
  check(`${view}: Dismiss removes it`, await waitFor(async () => await pendings(page).count() === 0 && await bubble(page, M).count() === 0));
  await ctx.close();
}

await browser.close();
ui.kill();
try { execFileSync('tmux', ['kill-session', '-t', '=varys'], { stdio: 'ignore' }); } catch {}
rmSync(T, { recursive: true, force: true });
console.log(fails ? `chat send ui ${fails} failure(s)` : 'chat send ui ok');
process.exit(fails ? 1 : 0);
