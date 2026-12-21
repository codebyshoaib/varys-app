import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_render_ui.mjs — the chat draws only what changed (#201), and draws the same as drawing it all afresh.
// The desk's side chat on the 2D scene, its /api/chat stubbed and changed step by step as Varys's conversation
// changes: a step, a reply with a link, a back-office row, "working" on and off, a timer's fold growing, the 150-line
// window sliding, the links' titles arriving, a message sent and read. After each change the log's HTML is what a full
// redraw draws; folds you opened stay open (the same nodes, untouched when something else changed); the chat stays on
// the newest message, or where you scrolled to; ↩ Reply still works on a message drawn many changes ago. Sending shows
// your bubble at once, before any read of the chat or the send's answer.
//
//   node tests/chat_render_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'chat-render-'));
const PORT = 8843;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); else console.log('ok  ', name); };

// the conversation (invented): turns over two days, steps, a timer's short replies (a fold), back-office rows
const DAY = 86400e3, t0 = Date.now() - DAY - 3 * 3600e3;
let clock = 0;
const at = () => new Date(t0 + (clock += 7 * 60e3)).toISOString();
let n = 0;
const L = (role, text) => ({ id: `l${++n}`, role, text, at: at() });
const lines = [];
for (let i = 0; i < 12; i++) {
  lines.push(L('you', `question ${i}: how is task ${40 + i} going`), L('tool', 'Bash: q list'), L('tool', 'Read: /srv/app/notes.md'),
    L('godfather', `Task ${40 + i} is **on track**; the tests passed.\n\n- one\n- two`));
  if (i % 4 === 1) for (let k = 0; k < 3; k++) lines.push(L('queue', '[queue] tick: nothing new'), L('godfather', 'Nothing new.'));
}
const office = [];
const OF = () => ({ id: `bo-${office.length + 1}`, at: at(), text: 'handled: a Slack check', what: 'slack-watch', task: 7 });
for (let k = 0; k < 4; k++) office.push({ ...OF(), at: lines[10 + k].at.replace(/Z$/, '') + 'Z' });
const CHAT = { state: 'idle', context: { pct: 20 }, links: {}, queued: [], outbox: [], shutdown: false, draft: false };
const state = { gets: 0, postDelay: 1000 };

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 50)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const p = await ctx.newPage();
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  await p.route(/\/api\/chat(\?.*)?$/, async (r) => {
    if (r.request().method() === 'POST') {
      const b = JSON.parse(r.request().postData() || '{}');
      await new Promise(res => setTimeout(res, state.postDelay));
      return r.fulfill({ json: { ok: true, at: new Date().toISOString(), text: b.text } });
    }
    state.gets++;
    return r.fulfill({ json: { ...CHAT, lines: lines.slice(-150), office } });
  });
  await p.goto(`http://localhost:${PORT}/2d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await until(() => p.evaluate(() => document.querySelectorAll('#chat-log .cl-turn').length > 10), 20000);
  await p.waitForTimeout(800);
  const poll = () => p.evaluate(() => chatUI.chat.refresh());
  // the log as drawn, against the same data drawn afresh (the redraw then stays: later changes start from it)
  const same = async (label) => {
    const r = await p.evaluate(() => {
      const log = document.getElementById('chat-log'), a = log.innerHTML;
      chatUI.chat.redraw();
      const b = log.innerHTML;
      let i = 0; while (i < a.length && a[i] === b[i]) i++;
      return { same: a === b, at: a === b ? null : [a.slice(Math.max(0, i - 120), i + 120), b.slice(Math.max(0, i - 120), i + 120)] };
    });
    check(`${label}: the log is what a full redraw draws`, r.same, r.at);
  };
  const pinned = () => p.evaluate(() => { const l = document.getElementById('chat-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 4; });

  await same('the first draw');
  // open the back office's fold and the timer's; mark them to see they are left alone
  const opened = await p.evaluate(() => {
    const fs = [...document.querySelectorAll('#chat-log details.cl-office, #chat-log details.cl-fold:not(.cl-office)')].slice(0, 2);
    for (const f of fs) { f.querySelector('summary').click(); f.__mark = true; }
    return fs.length;
  });
  check('two folds to open (a back office one, a timer one)', opened === 2, opened);
  await p.evaluate(() => { const l = document.getElementById('chat-log'); l.scrollTop = l.scrollHeight; l.dispatchEvent(new Event('scroll')); });
  await p.waitForTimeout(100);
  const folds = () => p.evaluate(() => [...document.querySelectorAll('#chat-log details[open]')].filter(d => d.__mark).length);

  lines.push(L('you', 'and the release?'), L('tool', 'Bash: git log -3'));
  await poll();
  lines.push(L('tool', 'Bash: q show 41'));
  await poll();
  check('a new step: the folds opened earlier are the same nodes, still open', await folds() === 2, await folds());
  check('… the chat stays on the newest message', await pinned());
  await same('a new step');
  check('… the folds still open after a full redraw too', await p.evaluate(() => document.querySelectorAll('#chat-log details[open]').length) === 2);
  await p.evaluate(() => { for (const d of document.querySelectorAll('#chat-log details[open]')) d.__mark = true; });

  lines.push(L('godfather', 'The release is ready: https://example.org/releases/7 and the notes at https://claude.ai/code/artifact/abcdef12-0000-1111-2222-333344445555'));
  await poll();
  await same('a reply with links');
  await p.evaluate(() => { for (const d of document.querySelectorAll('#chat-log details[open]')) d.__mark = true; });

  office.push(OF());
  await poll();
  check('a back-office row: the opened folds untouched', await folds() === 2, await folds());
  await same('a back-office row');

  CHAT.state = 'busy'; await poll();
  check('working: "Varys is working" shows', await p.evaluate(() => !!document.querySelector('#chat-log .cl-typing')));
  await same('working');
  CHAT.state = 'idle'; await poll();
  await same('not working');
  CHAT.state = 'busy'; await poll();

  // several changes with no redraw between: a timer's fold appears and grows, a day line, a step
  lines.push(L('queue', '[queue] tick: one finished'), L('godfather', 'Noted.'));
  await poll();
  lines.push(L('queue', '[queue] tick: one finished'), L('godfather', 'Noted again.'));
  await poll();
  await p.evaluate(() => { const f = [...document.querySelectorAll('#chat-log details.cl-fold')].pop(); f.querySelector('summary').click(); });
  lines.push(L('queue', '[queue] tick: one finished'), L('godfather', 'Noted, third.'));
  await poll();
  check('a timer fold that grows stays open', await p.evaluate(() => [...document.querySelectorAll('#chat-log details.cl-fold')].pop().open));
  clock += DAY;  // the next day
  lines.push(L('you', 'morning'), L('tool', 'Bash: q list'));
  await poll();
  await same('a fold growing, a new day');

  // the window slides: the oldest lines drop off the front
  const firstBefore = await p.evaluate(() => document.querySelector('#chat-log .cl-turn').textContent.slice(0, 40));
  for (let i = 0; i < 100; i++) lines.push(L('tool', `Bash: echo ${i}`));
  lines.push(L('godfather', 'Done with the batch.'));
  await poll();
  const firstAfter = await p.evaluate(() => document.querySelector('#chat-log .cl-turn').textContent.slice(0, 40));
  check('the window slid (the first turn shown changed)', firstBefore !== firstAfter, [firstBefore, firstAfter]);
  check('… the chat stays on the newest message', await pinned());
  await same('the window sliding');

  // the links' titles arrive: every piece is drawn afresh with them
  CHAT.links = { 'https://claude.ai/code/artifact/abcdef12-0000-1111-2222-333344445555': { title: 'Release notes', source: 'published in this chat' } };
  await poll();
  check('a link\'s title shows', await p.evaluate(() => document.getElementById('chat-log').textContent.includes('Release notes')));
  await same('the links\' titles');

  // scrolled back to read: a new line leaves the reader where they are (#418: the same message at the same place on screen, even
  // when the window slides and older turns go from the top: the scroll number may then change by what went)
  const seen = () => p.evaluate(() => { const l = document.getElementById('chat-log'), t = l.getBoundingClientRect().top;
    const c = [...l.children].find(x => !x.classList.contains('cl-pillwrap') && x.getBoundingClientRect().bottom > t + 1);
    return c ? { text: c.textContent.slice(0, 60), dy: Math.round(c.getBoundingClientRect().top - t) } : null; });
  await p.evaluate(() => { const l = document.getElementById('chat-log'); l.scrollTop = 300; l.dispatchEvent(new Event('scroll')); });
  await p.waitForTimeout(100);
  const seenBefore = await seen();
  lines.push(L('tool', 'Bash: q show 52'));
  await poll();
  const seenAfter = await seen();
  check('scrolled back: a new line leaves the view where it was', seenBefore && seenAfter && seenBefore.text === seenAfter.text && Math.abs(seenBefore.dy - seenAfter.dy) <= 1, [seenBefore, seenAfter]);

  // ↩ Reply on a message drawn many changes ago
  await p.evaluate(() => { const b = document.querySelector('#chat-log .cl-turn.you .cl-rb'); b.click(); });
  check('↩ Reply on a message kept from many changes ago: the box answers it', await until(() => p.evaluate(() => {
    const bar = document.querySelector('#chat-form .cl-replybar'); return bar && bar.offsetParent && /question/.test(bar.textContent); })));
  await p.evaluate(() => { const x = document.querySelector('#chat-form .cl-replybar .rq-x'); if (x) x.click(); });

  // sending: the bubble at once, before any read and before the send's answer (it takes a second here)
  await p.fill('#chat-input', 'ship it');
  const g0 = state.gets;
  const t = await p.evaluate(() => new Promise((res) => {
    const log = document.getElementById('chat-log'), t1 = performance.now();
    const mo = new MutationObserver(() => { if (log.querySelector('[data-pending]')) { mo.disconnect(); res(performance.now() - t1); } });
    mo.observe(log, { childList: true, subtree: true });
    document.getElementById('chat-input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
  }));
  check('Enter: your bubble shows at once (no read first, the send still on its way)', t < 50 && state.gets === g0, { ms: t, reads: state.gets - g0 });
  check('… pinned to it', await pinned());
  await same('a message on its way');
  await p.waitForTimeout(1200);
  lines.push({ id: 'sent1', role: 'you', text: 'ship it', at: new Date().toISOString() });
  await poll();
  check('read: the bubble gives way to the message itself', await until(() => p.evaluate(() => !document.querySelector('#chat-log [data-pending]')
    && [...document.querySelectorAll('#chat-log .cl-turn.you')].pop().textContent.includes('ship it'))));
  await same('the message read');
  check('no page errors', errors.length === 0, errors.slice(0, 3));
  await ctx.close();
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL ' + fails.join('\nFAIL ')); process.exit(1); }
console.log('chat_render_ui: ok');
