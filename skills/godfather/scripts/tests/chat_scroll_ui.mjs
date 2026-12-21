import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_scroll_ui.mjs — the chat never moves under a reader, and its box never grows past a few lines (#418). The operator,
// 4 Dec: "if godfather is typing in the chat and i am reading the chat above it keeps scrolling. it should stay fixed so i
// can read easily. and the typing box keeps getting larger as well. It should remain static beyond a bit of length", and
// "on vim if i press i to insert it scrolls the godfather chat all the way to the bottom. it shouldn't".
// On the desk (2D and 3D, the side chat and the large one), with /api/chat stubbed:
//   at the bottom: new messages are followed; scrolled up (even a little): the view does not move on the poll, a new line or
//     a live reply, and a "new messages" pill appears; the pill jumps to the newest and goes
//   the box: grows to six lines, then scrolls inside; once sent it is back to its rows; while it grows the thread above
//     stays where it is
//   vim i: the box takes the focus and the thread stays where it was (side → large, large → large)
//
//   node tests/chat_scroll_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, appendFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'chat-scroll-'));
const PORT = 8851;
mkdirSync(join(T, 'run/godfather'), { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', XDG_RUNTIME_DIR: join(T, 'run') };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const LIVE = join(T, 'run/godfather/live.jsonl');
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); else console.log('ok  ', name); };

let n = 0;
const lines = [];
const add = (role, text) => lines.push({ id: `l${++n}`, role, text, at: new Date(Date.now() - (400 - n) * 60e3).toISOString() });
for (let i = 0; i < 40; i++) { add('you', `question number ${i}: how is the thing going`); add('godfather', `Answer ${i}. It is going fine; the second part lands after lunch, and nothing waits on you.`); }
const CHAT = { state: 'idle', context: { pct: 12 }, links: {}, office: [], queued: [], outbox: [], shutdown: false, draft: false };
const posts = [];

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 80)); } return false; };
const gap = (p) => p.evaluate(() => { const l = document.getElementById('chat-log'); return Math.round(l.scrollHeight - l.scrollTop - l.clientHeight); });
const top = (p) => p.evaluate(() => Math.round(document.getElementById('chat-log').scrollTop));
const pillOn = (p) => p.evaluate(() => { const b = document.querySelector('#chat-log .cl-pill'); return !!b && !b.hidden && b.getBoundingClientRect().height > 0 ? b.textContent : null; });
const topMsg = (p) => p.evaluate(() => {
  const log = document.getElementById('chat-log'), t = log.getBoundingClientRect().top;
  const c = [...log.children].find(x => !x.classList.contains('cl-pillwrap') && x.getBoundingClientRect().bottom > t + 1);
  return c ? { text: c.textContent.slice(0, 60), dy: Math.round(c.getBoundingClientRect().top - t) } : null;
});
const refresh = (p) => p.evaluate(() => chatUI.chat.refresh());
const wheelUp = async (p, dy) => { const b = await p.locator('#chat-log').boundingBox(); await p.mouse.move(b.x + b.width / 2, b.y + b.height / 2); await p.mouse.wheel(0, -dy); await p.waitForTimeout(250); };
const where = (p) => p.evaluate(() => {
  const d = document.getElementById('gf-chat'), log = document.getElementById('chat-log'), box = document.getElementById('chat-input');
  return { large: d.open && d.contains(log), side: !d.open && document.getElementById('gf-dock-host').contains(log), focus: document.activeElement && document.activeElement.id };
});
const boxInfo = (p) => p.evaluate(() => { const t = document.getElementById('chat-input'), cs = getComputedStyle(t);
  return { h: Math.round(t.getBoundingClientRect().height), lh: parseFloat(cs.lineHeight), pad: parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom), scroll: cs.overflowY, over: t.scrollHeight > t.clientHeight + 1 }; });

let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  for (const view of ['2d', '3d']) {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    await p.route(/\/api\/chat(\?.*)?$/, (r) => { if (r.request().method() === 'GET') return r.fulfill({ json: { ...CHAT, lines: lines.slice(-150) } }); posts.push(r.request().postData()); return r.fulfill({ json: { ok: true } }); });
    await p.route(/\/api\/wake$/, (r) => r.fulfill({ json: { ok: true } }));
    await p.goto(`http://localhost:${PORT}/${view}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await until(() => p.evaluate(() => document.querySelectorAll('#chat-log .cl-turn').length > 40), 20000);
    await p.waitForTimeout(1200);
    const V = (s) => `${view}: ${s}`;
    posts.length = 0;

    // ── 1: at the bottom it follows; a little up (under the old 60 px) it lets go ──
    check(V('starts at the bottom, no pill'), (await gap(p)) < 6 && !(await pillOn(p)), [await gap(p), await pillOn(p)]);
    add('godfather', 'A fresh answer while you are at the bottom.'); await refresh(p);
    check(V('at the bottom: a new message is followed'), await until(async () => (await gap(p)) < 6) && !(await pillOn(p)), await gap(p));
    await wheelUp(p, 40);
    const g0 = await gap(p), t0 = await top(p);
    check(V('a small wheel up (40 px) leaves the bottom'), g0 > 20 && g0 < 60, g0);
    add('godfather', 'Second answer, arrives while you read a little above.'); await refresh(p);
    await p.waitForTimeout(500);
    check(V('… a new message does not pull you down'), (await top(p)) === t0, [t0, await top(p)]);
    check(V('… and the pill says there is one'), /1 new|New message/i.test(await pillOn(p) || ''), await pillOn(p));
    // far up
    await p.evaluate(() => { const l = document.getElementById('chat-log'); l.scrollTop = Math.round(l.scrollHeight * 0.4); });
    await wheelUp(p, 10);
    const m0 = await topMsg(p), t1 = await top(p);
    for (let i = 0; i < 3; i++) { add('godfather', `More ${i}: Varys keeps writing.`); await refresh(p); await p.waitForTimeout(200); }
    await p.waitForTimeout(2800);  // the poll as well
    check(V('scrolled far up: still the same place after three messages and the polls'), (await top(p)) === t1 && JSON.stringify(await topMsg(p)) === JSON.stringify(m0), [m0, await topMsg(p)]);
    check(V('… the pill counts them'), /\d+ new messages/.test(await pillOn(p) || ''), await pillOn(p));
    // a live reply
    writeFileSync(LIVE, '');
    const piece = (idx, delta, final = false) => appendFileSync(LIVE, JSON.stringify({ mid: 'm9', idx, final, delta, at: Date.now() / 1000 }) + '\n');
    CHAT.state = 'busy'; await refresh(p);
    piece(0, 'Writing a long reply.\n'); piece(1, 'Line two.\nLine three.\nLine four.\n');
    await until(() => p.evaluate(() => !!document.querySelector('#chat-log .cl-wr')));
    await p.waitForTimeout(600);
    check(V('a reply streaming in does not move the view'), (await top(p)) === t1, [t1, await top(p)]);
    // the pill jumps down
    await p.click('#chat-log .cl-pill');
    check(V('the pill jumps to the newest'), await until(async () => (await gap(p)) < 6), await gap(p));
    check(V('… and goes'), await until(async () => !(await pillOn(p))), await pillOn(p));
    add('godfather', 'Done.'); CHAT.state = 'idle'; await refresh(p);
    check(V('… and it follows again from there'), await until(async () => (await gap(p)) < 6), await gap(p));

    // ── 2: the box ──
    const box0 = await boxInfo(p);
    const rows6 = Math.round(box0.lh * 6 + box0.pad + 2);
    await p.evaluate(() => { const l = document.getElementById('chat-log'); l.scrollTop = Math.round(l.scrollHeight * 0.4); });
    await wheelUp(p, 10);
    const t2 = await top(p), m2 = await topMsg(p);
    await p.click('#chat-input');
    await p.keyboard.type('one');
    for (let i = 2; i <= 14; i++) { await p.keyboard.press('Shift+Enter'); await p.keyboard.type(`line ${i}`); }
    await p.waitForTimeout(150);
    const bx = await boxInfo(p);
    check(V('the box stops at about six lines'), bx.h <= rows6 + 3 && bx.h > box0.h, { box0: box0.h, now: bx.h, six: rows6 });
    check(V('… and scrolls inside past that'), bx.scroll === 'auto' && bx.over, bx);
    check(V('… the thread above did not move while it grew'), (await top(p)) === t2 && JSON.stringify(await topMsg(p)) === JSON.stringify(m2), [t2, await top(p), m2, await topMsg(p)]);
    await p.keyboard.type(' and more');
    await p.waitForTimeout(100);
    check(V('… more words, the same height'), (await boxInfo(p)).h === bx.h, [bx.h, (await boxInfo(p)).h]);
    await p.keyboard.press('Enter');
    check(V('sent: the words went to Varys'), await until(() => posts.some(x => /line 14/.test(x || ''))), posts.map(x => String(x).slice(0, 80)));
    await p.waitForTimeout(200);
    const after = await boxInfo(p);
    check(V('… and the box is back to its rows'), after.h === box0.h && after.scroll !== 'auto' || after.h <= box0.h + 1, { box0: box0.h, after: after.h });
    // a fresh start in the window: the box was left empty and the thread follows your own message
    check(V('… your message is shown at the bottom'), await until(async () => (await gap(p)) < 6), await gap(p));

    // ── 3: vim i ──
    await p.evaluate(() => document.activeElement && document.activeElement.blur());
    await p.evaluate(() => { const l = document.getElementById('chat-log'); l.scrollTop = Math.round(l.scrollHeight * 0.4); });
    await wheelUp(p, 10);
    const before = await topMsg(p), gb = await gap(p);
    check(V('(the thread is scrolled back, side)'), (await where(p)).side && gb > 200, [await where(p), gb]);
    await p.keyboard.press('i');
    check(V('i opens the large chat with the box focused'), await until(async () => { const w = await where(p); return w.large && w.focus === 'chat-input'; }), await where(p));
    await p.waitForTimeout(500);
    const mid = await topMsg(p);
    check(V('… the thread has not jumped to the bottom'), (await gap(p)) > 150, await gap(p));
    check(V('… the same message at the top'), mid && before && mid.text === before.text && Math.abs(mid.dy - before.dy) <= 2, { before, mid });
    // Esc leaves the box, then i again, in the large chat: nothing moves
    await p.keyboard.press('Escape');
    await p.waitForTimeout(150);
    const w2 = await where(p);
    if (w2.large) {
      const b2 = await topMsg(p);
      await p.keyboard.press('i');
      await p.waitForTimeout(400);
      const a2 = await topMsg(p);
      check(V('i again in the large chat: the box has the focus, the thread has not moved'), (await where(p)).focus === 'chat-input' && a2 && b2 && a2.text === b2.text && Math.abs(a2.dy - b2.dy) <= 2 && (await gap(p)) > 150, { b2, a2, g: await gap(p) });
    } else check(V('(Esc put the chat back in the side)'), true);
    // at the bottom, i still shows the newest
    await p.keyboard.press('Escape'); await p.keyboard.press('Escape');
    await until(async () => (await where(p)).side);
    await p.evaluate(() => { document.activeElement && document.activeElement.blur(); const l = document.getElementById('chat-log'); l.scrollTop = l.scrollHeight; });
    await p.waitForTimeout(250);
    await p.keyboard.press('i');
    await until(async () => (await where(p)).large);
    await p.waitForTimeout(400);
    check(V('from the bottom, i shows the newest'), (await gap(p)) < 6, await gap(p));
    check(V('no page errors'), errors.length === 0, errors.slice(0, 3));
    await ctx.close();
  }
} catch (e) {
  fails.push(String(e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL ' + fails.join('\nFAIL ')); process.exit(1); }
console.log('chat_scroll_ui: ok');
