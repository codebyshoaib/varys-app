import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_activity_ui.mjs — the line under Varys's chat while it works (#453): the step it is in, in words, with how long it has
// run, in place of "Varys is working"; against a throwaway dashboard whose /api/chat is stubbed:
//   a step open: its label and a running time that ticks; "+1 more" when steps are open together
//   a new step: the words change; the log is not redrawn around them
//   no step open (it is thinking): the plain words, as before
//   idle: nothing; a dialog it is stopped on: the banner, no line
//   the phone: the same line
//
//   node tests/chat_activity_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'chat-activity-'));
const PORT = 8851;
mkdirSync(join(T, 'run/godfather'), { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1',
  XDG_RUNTIME_DIR: join(T, 'run') };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); else console.log('ok  ', name); };

let n = 0, clock = 0;
const t0 = Date.now() - 3600e3;
const at = () => new Date(t0 + (clock += 60e3)).toISOString();
const L = (role, text) => ({ id: `l${++n}`, role, text, at: at() });
const lines = [];
for (let i = 0; i < 25; i++) lines.push(L('you', `question ${i}`), L('godfather', `Answer ${i}: all is well.\n\nNothing to do.`));
lines.push(L('you', 'read the comments on that artifact'));
const CHAT = { state: 'busy', context: { pct: 20 }, links: {}, queued: [], outbox: [], shutdown: false, draft: false, stuck: null };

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
  const bgCalls = []; let bgReply = { ok: true, out: 'moved to the background' };
  await p.route(/\/api\/chat\/background$/, (r) => { bgCalls.push(1); return r.fulfill({ status: bgReply.ok ? 200 : 409, json: bgReply }); });
  await p.route(/\/api\/chat(\?.*)?$/, (r) => r.request().method() === 'POST' ? r.fulfill({ json: { ok: true } })
    : r.fulfill({ json: { ...CHAT, activity: CHAT.activity && { ...CHAT.activity, secs: CHAT.activity.secs + (Date.now() - CHAT.t0) / 1000 }, lines: lines.slice(-150), office: [] } }));
  await p.goto(`http://localhost:${PORT}/2d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await until(() => p.evaluate(() => document.querySelectorAll('#chat-log .cl-turn').length >= 30), 20000);
  await p.waitForTimeout(1200);
  const row = () => p.evaluate(() => { const n = document.querySelector('#chat-log .cl-typing'); return n ? { text: n.innerText.replace(/\s+/g, ' ').trim(), act: n.dataset.act, label: (n.querySelector('.cl-now') || {}).textContent || null, t: (n.querySelector('.cl-now-t') || {}).textContent || null, ellipsis: n.querySelector('.cl-now') ? getComputedStyle(n.querySelector('.cl-now')).textOverflow : null } : null; });
  const refresh = () => p.evaluate(() => chatUI.chat.refresh());

  check('busy, no step open: the plain words', (await row()).text === 'Varys is working' && !(await row()).act, await row());

  CHAT.activity = { label: 'Sending Ali a message', name: 'mcp__chat__send_message', secs: 12, n: 1 }; CHAT.t0 = Date.now();
  await refresh();
  let r = await row();
  check('a step open: its label, with how long it has run, in place of the plain words', r && r.label === 'Sending Ali a message' && /· 1[2-5]s$/.test(r.t) && !/Varys is working/.test(r.text), r);
  await p.evaluate(() => { document.querySelector('#chat-log .cl-typing').__mine = true; });
  await p.waitForTimeout(3300);
  const r2 = await row();
  check('… the time ticks each second without a poll', Number(r2.t.match(/(\d+)s/)[1]) >= Number(r.t.match(/(\d+)s/)[1]) + 2, [r.t, r2.t]);
  check('… and the row is the same node (not redrawn)', await p.evaluate(() => !!document.querySelector('#chat-log .cl-typing').__mine));
  check('a long label is cut with an ellipsis, not wrapped', r.ellipsis === 'ellipsis', r.ellipsis);

  check('no background offered by the screen: no button', await p.evaluate(() => !document.querySelector('#chat-log .cl-typing .cl-bg')));
  CHAT.activity = { label: 'Run the long export', name: 'Bash', secs: 20, n: 1, bg: true }; CHAT.t0 = Date.now();
  await refresh();
  const bgb = () => p.evaluate(() => { const b = document.querySelector('#chat-log .cl-typing .cl-bg'); if (!b) return null; const r = b.getBoundingClientRect(), t = document.querySelector('#chat-log .cl-typing').getBoundingClientRect(); return { text: b.innerText, dis: b.disabled, inside: r.right <= t.right + 1 && r.left >= t.left }; });
  let bb = await bgb();
  check('the screen offers "run in background": a "Move to background" button beside the line, inside the row', bb && bb.text === 'Move to background' && !bb.dis && bb.inside, bb);
  await p.evaluate(() => document.querySelector('#chat-log .cl-typing .cl-bg').click());
  await until(() => bgCalls.length === 1);
  check('pressing it POSTs /api/chat/background', bgCalls.length === 1);
  bgReply = { ok: false, error: 'nothing that is running can be moved to the background right now' };
  await until(async () => !(await bgb()).dis, 3000);
  await p.evaluate(() => document.querySelector('#chat-log .cl-typing .cl-bg').click());
  await until(() => bgCalls.length === 2);
  check('a refusal comes back as a toast; the button works again', await until(() => p.evaluate(() => /nothing that is running/.test(document.body.innerText)), 3000) && !(await bgb()).dis);
  CHAT.activity = { label: 'Reading notes.md', name: 'Read', secs: 1, n: 3 }; CHAT.t0 = Date.now();
  await refresh();
  r = await row();
  check('a new step: the words change; "+2 more" for steps open together; no time under 3 s', r.label === 'Reading notes.md' && /\+2 more/.test(r.text) && !r.t, r);

  CHAT.activity = { label: 'Run the long export', name: 'Bash', secs: 130, n: 1 }; CHAT.t0 = Date.now();
  await refresh();
  r = await row();
  check('a step past two minutes: minutes', /· 2m$/.test(r.t), r);

  CHAT.activity = null;
  await refresh();
  check('the step ends (still busy): the plain words again', (await row()).text === 'Varys is working');
  CHAT.state = 'idle';
  await refresh();
  check('idle: no line', (await row()) === null);

  // the phone
  const ph = await browser.newContext({ viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true, serviceWorkers: 'block' });
  const m = await ph.newPage();
  const merrs = []; m.on('pageerror', e => merrs.push(String(e)));
  CHAT.state = 'busy'; CHAT.activity = { label: 'Sending Ali a message', name: 'x', secs: 40, n: 1 };
  await m.route(/\/api\/chat(\?.*)?$/, (r) => r.request().method() === 'POST' ? r.fulfill({ json: { ok: true } })
    : r.fulfill({ json: { ...CHAT, lines: lines.slice(-40), office: [] } }));
  await m.goto(`http://localhost:${PORT}/m`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await m.locator('#m-gf').click();
  const ok = await until(() => m.evaluate(() => /Sending Ali a message/.test(document.querySelector('#chat-log .cl-typing')?.innerText || '')), 20000);
  check('the phone: the same line', ok);
  CHAT.activity = { label: 'Sending Ali a message', name: 'x', secs: 40, n: 1, bg: true };
  const okb = await until(() => m.evaluate(() => !!document.querySelector('#chat-log .cl-typing .cl-bg')), 8000);
  check('the phone: the button too', okb);
  if (okb) check('… at least 36 px tall, inside the screen, label still shown', await m.evaluate(() => { const b = document.querySelector('#chat-log .cl-typing .cl-bg').getBoundingClientRect(); return b.height >= 36 && b.right <= innerWidth && /Sending Ali/.test(document.querySelector('#chat-log .cl-typing .cl-now').textContent); }));
  if (ok) check('… and it fits the screen', await m.evaluate(() => { const n = document.querySelector('#chat-log .cl-typing'); return n.getBoundingClientRect().right <= innerWidth && document.documentElement.scrollWidth <= innerWidth + 1; }));
  check('no page errors', errors.length === 0 && merrs.length === 0, [...errors, ...merrs]);
} catch (e) {
  fails.push(String(e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
}
if (fails.length) { console.log('\nFAILED:\n - ' + fails.join('\n - ')); process.exit(1); }
console.log('chat activity ui ok');
