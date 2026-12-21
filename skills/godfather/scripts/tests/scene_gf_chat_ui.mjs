import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// scene_gf_chat_ui.mjs — pressing Varys on the scene opens the large chat (#201). In the 2D and the 3D scene, a click,
// Enter or Space on Varys opens the chat large (the dialog ⤢ opens), not only the cursor in the side's box. × or Esc
// puts it back in the side with what was half-typed and the reader's place (the same message at the top). The other
// ways in stay as they were: ⤢ opens it large; "Ask Varys…" (GF.chatDraft) puts the words in the side's box; the
// app window (?open=1) waits with the cursor in the side's box.
//
//   node tests/scene_gf_chat_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'scene-gf-chat-'));
const PORT = 8842;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); else console.log('ok  ', name); };
const press = `(el) => { const r = el.getBoundingClientRect(), o = { bubbles: true, button: 0, pointerId: 1, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 };
  el.dispatchEvent(new PointerEvent('pointerdown', o)); el.dispatchEvent(new PointerEvent('pointerup', o)); }`;
// a conversation long enough to scroll (invented)
const LINES = [];
for (let i = 0; i < 40; i++) {
  const at = new Date(Date.now() - (40 - i) * 600e3).toISOString();
  LINES.push({ id: `y${i}`, role: 'you', text: `question number ${i}: how is the thing going`, at });
  LINES.push({ id: `t${i}`, role: 'tool', text: 'Bash: q list', at });
  LINES.push({ id: `g${i}`, role: 'godfather', text: `Answer ${i}. It is going fine; the second part lands after lunch, and nothing waits on you.`, at });
}
const CHAT = { state: 'idle', context: { pct: 12 }, lines: LINES, links: {}, office: [], queued: [], outbox: [], shutdown: false, draft: false };

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };
const where = (p) => p.evaluate(() => {
  const d = document.getElementById('gf-chat'), log = document.getElementById('chat-log'), box = document.getElementById('chat-input');
  return { large: d.open && d.contains(log) && d.contains(box), side: !d.open && document.getElementById('gf-dock-host').contains(log) && document.getElementById('gf-dock-host').contains(box),
    focus: document.activeElement && document.activeElement.id, draft: box.value };
});
// the message at the top of the log's view, and how far it sits below the top
const topMsg = (p) => p.evaluate(() => {
  const log = document.getElementById('chat-log'), top = log.getBoundingClientRect().top;
  const n = [...log.children].find(c => c.getBoundingClientRect().bottom > top + 1);
  return n ? { text: n.textContent.slice(0, 60), dy: Math.round(n.getBoundingClientRect().top - top), bottom: log.scrollHeight - log.scrollTop - log.clientHeight } : null;
});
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
    await p.route(/\/api\/chat(\?.*)?$/, (r) => r.request().method() === 'GET' ? r.fulfill({ json: CHAT }) : r.fulfill({ json: { ok: true } }));
    await p.route(/\/api\/wake$/, (r) => r.fulfill({ json: { ok: true } }));
    await p.goto(`http://localhost:${PORT}/${view}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await until(() => p.evaluate(() => document.querySelectorAll('#chat-log .cl-turn').length > 40), 20000);
    await p.waitForTimeout(1500);
    check(`${view}: the chat starts in the side`, (await where(p)).side, await where(p));
    const gf = `document.querySelector('#stage [data-kind="gf"]')`;
    check(`${view}: Varys is on the scene`, await p.evaluate(`!!${gf}`));

    // a click opens the large chat, with the cursor in its box from the moment it shows (not its × first: a Space typed
    // straight away pressed ×, and the chat closed again)
    await p.evaluate(() => { const d = document.getElementById('gf-chat'), so = d.showModal.bind(d);
      d.showModal = () => { so(); queueMicrotask(() => { window.__focusAtOpen = document.activeElement && document.activeElement.id; }); }; });
    await p.evaluate(`(${press})(${gf})`);
    check(`${view}: pressing Varys opens the large chat`, await until(async () => (await where(p)).large), await where(p));
    check(`${view}: … the cursor in its box as it opens`, await p.evaluate(() => window.__focusAtOpen) === 'chat-input', await p.evaluate(() => window.__focusAtOpen));
    await p.keyboard.type('a b');
    check(`${view}: … so typing straight away (a Space too) goes into the box`, await until(async () => { const w = await where(p); return w.large && w.draft === 'a b'; }), await where(p));
    await p.fill('#chat-input', '');
    check(`${view}: … showing the newest message`, await until(async () => (await topMsg(p)).bottom < 4), await topMsg(p));
    // half-typed, scrolled back: Esc puts it back in the side with both
    await p.keyboard.type('half-typed words');
    await p.evaluate(() => { const log = document.getElementById('chat-log'); log.scrollTop = Math.round(log.scrollHeight * 0.4); log.dispatchEvent(new Event('scroll')); });
    await p.waitForTimeout(150);
    const before = await topMsg(p);
    await p.keyboard.press('Escape'); await p.keyboard.press('Escape');  // #359: the first Esc leaves the box (words stay), the second puts the chat back
    check(`${view}: Esc puts it back in the side`, await until(async () => (await where(p)).side), await where(p));
    check(`${view}: … with the half-typed words`, (await where(p)).draft === 'half-typed words', await where(p));
    await p.waitForTimeout(150);
    const after = await topMsg(p);
    check(`${view}: … and the reader's place (the same message at the top)`, after && before && after.text === before.text && Math.abs(after.dy - before.dy) <= 2 && after.bottom > 50, { before, after });
    await p.evaluate(() => document.getElementById('chat-input').blur());

    // Enter and Space on Varys (from the keyboard) do the same; × puts it back
    for (const key of ['Enter', ' ']) {
      await p.evaluate(`${gf}.focus()`);
      await p.keyboard.press(key);
      check(`${view}: ${key === ' ' ? 'Space' : key} on Varys opens the large chat`, await until(async () => (await where(p)).large), await where(p));
      await p.click('#gf-chat .gfc-x:not(.gfc-big)');
      check(`${view}: … × puts it back in the side, the words still there`, await until(async () => { const w = await where(p); return w.side && w.draft === 'half-typed words'; }), await where(p));
    }

    // the other ways in, as before
    await p.click('#gf-dock-host .gfc-big');
    check(`${view}: ⤢ still opens it large`, await until(async () => (await where(p)).large), await where(p));
    await p.keyboard.press('Escape'); await p.keyboard.press('Escape');  // #359: leave the box, then close
    await until(async () => (await where(p)).side);
    await p.evaluate(() => GF.chatDraft('Set up a monitor for '));
    await p.waitForTimeout(400);
    const w = await where(p);
    check(`${view}: "Ask Varys…" puts the words in the side's box (not the large chat)`, w.side && w.draft === 'Set up a monitor for ' && w.focus === 'chat-input', w);
    check(`${view}: no page errors`, errors.length === 0, errors.slice(0, 3));
    await ctx.close();
  }

  // the app window: the cursor waits in the side's box
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const p = await ctx.newPage();
  await p.route(/\/api\/chat(\?.*)?$/, (r) => r.fulfill({ json: CHAT }));
  await p.route(/\/api\/wake$/, (r) => r.fulfill({ json: { ok: true } }));
  await p.goto(`http://localhost:${PORT}/2d?open=1`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  check('the app window (?open=1): the cursor in the side\'s box, the chat not large', await until(async () => { const w = await where(p); return w.side && w.focus === 'chat-input'; }), await where(p));
  await ctx.close();
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL ' + fails.join('\nFAIL ')); process.exit(1); }
console.log('scene_gf_chat_ui: ok');
