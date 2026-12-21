import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_weight.mjs — how heavy is the side chat while you type? (#201)
// A throwaway dashboard (2D scene, 1440×900) whose /api/chat is stubbed with one fixed conversation the size of a
// long day's (≈20 turns, 110 steps, 200 back-office rows; the words invented). Four runs: idle and working (each
// chat read brings one new line, as while Varys works), at normal speed and with the CPU 4× slower. In each, it
// types steadily into the side chat's box (never sending) and reports:
//   keys     key press → the next frame (p50 / p95 / worst, ms)
//   change   how long the page is blocked drawing one change of the chat (p50 / worst, ms) and how many changes
//   long     main-thread tasks over 50 ms (count, total, worst)
//   polls    chat reads in the window
//   enter    Enter → your "sending…" bubble in the chat (ms; the stub's read takes GET_MS, its send POST_MS)
// Budget (normal speed), looser than what it measures (~6 ms a change, ~6 ms to the bubble) so a busy PC doesn't fail it,
// tight enough that drawing the whole conversation again (~100 ms) or reading the chat before showing the bubble
// (~140 ms) does: a change draws in under 25 ms (p50), the bubble shows within 50 ms of Enter, and while Varys works
// 95% of keys reach their frame within 40 ms. --no-budget only reports (to weigh an older version).
//
//   node tests/chat_weight.mjs [--window 30] [--cpu 1,4] [--modes idle,busy] [--no-budget] [--json] [--css '<rules on top>'] [--profile <file>]
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf('--' + n); return i >= 0 ? args[i + 1] : d; };
const WINDOW = Number(opt('window', 12)), CPUS = opt('cpu', '1,4').split(',').map(Number), MODES = opt('modes', 'idle,busy').split(',');
const BUDGET = !args.includes('--no-budget'), JSON_OUT = args.includes('--json');
const GET_MS = 50, POST_MS = 300;  // the stub's answers: a warm chat read on this PC is 30–50 ms; a send types into the session

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'chat-weight-'));
const PORT = 8841;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });

// ── the conversation: fixed, invented, as big as a long day's ──
const T0 = Date.now() - 26 * 3600e3;
const at = (min) => new Date(T0 + min * 60e3).toISOString();
const TOOLS = ['Bash: git status --short', 'Read: /srv/app/server.py', 'Edit: /srv/app/server.py', 'Grep: def handle_',
  'Bash: python3 -m pytest tests -q', 'Write: /srv/app/notes.md', 'WebFetch: https://example.org/docs/api', 'Bash: q list --json'];
const ASKS = ['how is the backup going', 'what is left on the report layout', 'park the slow one until Monday', 'did the build pass on staging',
  'show me what the worker changed', 'make the tile darker in dark mode', 'who is waiting on me', 'try the other account for that one',
  'what broke last night', 'can you summarise the day', 'is the sync still stuck', 'add a test for the empty case',
  'ship it to sandbox only', 'why did it retry three times', 'what did the planner suggest', 'drop the old branch',
  'how much of the limit is left', 'open a task for the docs', 'check the monitor again', 'thanks, that is all for now'];
const REPLY = (i) => i % 3 === 0
  ? `Here is where it stands:\n\n- **Task ${100 + i}** is running on the second account; about ${5 + i} minutes left.\n- The tests passed (\`212/212\`), and the page is at https://claude.ai/code/artifact/${'a'.repeat(7)}${i}\n- One thing waits on you: the release note.\n\nI'll tell you when it lands.`
  : i % 3 === 1 ? `Done. I moved task ${100 + i} to Up next and told its worker why. Nothing else changed; the board is quiet otherwise.`
  : `Short answer: yes. Longer: the retry came from a timeout on the first read (\`read timed out after 30 s\`); the second try went through, and the fix is on https://github.com/example/app/pull/${40 + i}.`;
const LINES = [];
let n = 0;
const line = (role, text, min, extra = {}) => LINES.push({ id: `l${++n}`, role, text, at: at(min), ...extra });
for (let i = 0; i < 20; i++) {
  const m = i * 70;
  line('you', ASKS[i], m);
  if (i % 4 === 2) line('queue', `[queue] tick: task ${200 + i} finished; nothing waits on you`, m + 1);
  for (let k = 0; k < (i === 19 ? 2 : 5 + (i % 3)); k++) line('tool', TOOLS[(i + k) % TOOLS.length], m + 2 + k);
  line('godfather', REPLY(i), m + 10);
  if (i % 5 === 1) line('godfather', 'Also: the nightly check is green again.', m + 11);
}
const OFFICE = [];
for (let i = 0; i < 200; i++) OFFICE.push({ id: `bo-${i + 1}`, at: at(i * 7 + 3), text: `handled: ${['a Slack check', 'a review', 'a scheduled check'][i % 3]} for task ${300 + i}`,
  what: ['slack-watch', 'review', 'schedule'][i % 3], task: 300 + i });
const LINKS = Object.fromEntries([...Array(20)].map((_, i) => [`https://claude.ai/code/artifact/${'a'.repeat(7)}${i}`, { title: `Report ${i}`, source: 'published in this chat' }]));
const steps = LINES.filter(l => l.role === 'tool').length;

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };
const q = (a, p) => { const s = [...a].sort((x, y) => x - y); return s.length ? +s[Math.min(s.length - 1, Math.floor(p * s.length))].toFixed(1) : null; };
const results = [], fails = [];
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch({ args: ['--enable-gpu', '--ignore-gpu-blocklist', '--use-angle=gl-egl'] });
  for (const mode of MODES) for (const cpu of CPUS) {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await ctx.newPage();
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    // the stub: the fixed conversation; working, each read brings one new line (a step, every fourth a few words)
    const conv = { lines: LINES.slice(), state: mode === 'busy' ? 'busy' : 'idle', k: 0, sent: [], grow: false };
    await page.route(/\/api\/chat(\?.*)?$/, async (route) => {
      const req = route.request();
      if (req.method() === 'POST') {
        const b = JSON.parse(req.postData() || '{}');
        await new Promise(r => setTimeout(r, POST_MS));
        conv.sent.push(b.text);
        setTimeout(() => conv.lines.push({ id: `s${conv.sent.length}`, role: 'you', text: b.text, at: new Date().toISOString() }), 800);
        return route.fulfill({ json: { ok: true, at: new Date().toISOString(), text: b.text } });
      }
      if (conv.grow) {
        conv.k++;
        conv.lines.push(conv.k % 4 ? { id: `w${conv.k}`, role: 'tool', text: TOOLS[conv.k % TOOLS.length], at: new Date().toISOString() }
          : { id: `w${conv.k}`, role: 'godfather', text: `Step ${conv.k}: the **second** half is next; see https://github.com/example/app/pull/${conv.k}.`, at: new Date().toISOString() });
      }
      await new Promise(r => setTimeout(r, GET_MS));
      return route.fulfill({ json: { state: conv.state, context: { pct: 41 }, lines: conv.lines.slice(-150), links: LINKS, office: OFFICE, queued: [],
        outbox: [], shutdown: false, draft: false } });
    });
    if (cpu > 1) { const c = await ctx.newCDPSession(page); await c.send('Emulation.setCPUThrottlingRate', { rate: cpu }); }
    await page.addInitScript(() => {
      const W = window.__w = { long: [], keys: [], changes: [], polls: 0, on: false };
      new PerformanceObserver(l => { for (const e of l.getEntries()) if (W.on) W.long.push(e.duration); }).observe({ type: 'longtask', buffered: true });
      // one chat read: from its answer being read to the end of the task that draws it (the drawing runs right after
      // the answer is parsed, before any other task), and whether the log changed
      let muts = 0;
      const json = Response.prototype.json;
      Response.prototype.json = async function () {
        const v = await json.call(this);
        if (W.on && /\/api\/chat(\?|$)/.test(this.url)) {
          W.polls++;
          const t0 = performance.now(), m0 = muts;
          setTimeout(() => { if (muts > m0) W.changes.push(performance.now() - t0); }, 0);
        }
        return v;
      };
      const watch = () => { const log = document.getElementById('chat-log'); if (!log) return setTimeout(watch, 100);
        new MutationObserver(r => { muts += r.length; }).observe(log, { childList: true, subtree: true, characterData: true, attributes: true }); };
      addEventListener('DOMContentLoaded', watch);
      addEventListener('keydown', (e) => { if (!W.on) return; const t0 = e.timeStamp; requestAnimationFrame(() => setTimeout(() => W.keys.push(performance.now() - t0), 0)); }, true);
    });
    await page.goto(`http://localhost:${PORT}/2d`, { waitUntil: 'load' });
    if (opt('css', null)) await page.addStyleTag({ content: opt('css', null) });  // an experiment: styles on top
    await until(() => page.evaluate(() => document.querySelectorAll('#chat-log .cl-turn').length > 15), 30000);
    await page.waitForTimeout(3000);
    const size = await page.evaluate(() => ({ nodes: document.querySelectorAll('#chat-log *').length, px: document.getElementById('chat-log').scrollHeight,
      turns: document.querySelectorAll('#chat-log .cl-turn').length }));
    conv.grow = mode === 'busy';
    await page.click('#chat-input');
    const prof = opt('profile', null) ? await ctx.newCDPSession(page) : null;
    if (prof) { await prof.send('Profiler.enable'); await prof.send('Profiler.start'); }
    await page.evaluate(() => { window.__w.on = true; });
    const start = Date.now();
    while (Date.now() - start < WINDOW * 1000) { await page.keyboard.type('the quick brown fox jumps over the lazy dog ', { delay: 70 }); await page.waitForTimeout(800); }
    await page.evaluate(() => { window.__w.on = false; });
    const w = await page.evaluate(() => window.__w);
    if (prof) { const { profile } = await prof.send('Profiler.stop'); writeFileSync(opt('profile', null), JSON.stringify(profile)); }
    // Enter: your bubble, timed from the key to its node in the chat
    await page.fill('#chat-input', 'one more thing');
    await page.evaluate(() => {
      const log = document.getElementById('chat-log'), W = window.__w;
      document.getElementById('chat-input').addEventListener('keydown', (e) => {
        if (e.key !== 'Enter') return;
        const t0 = performance.now();
        const mo = new MutationObserver(() => { if (log.querySelector('[data-pending]')) { W.enter = performance.now() - t0; mo.disconnect(); } });
        mo.observe(log, { childList: true, subtree: true });
      }, { capture: true, once: true });
    });
    await page.press('#chat-input', 'Enter');
    await until(() => page.evaluate(() => window.__w.enter != null), 5000);
    const enter = await page.evaluate(() => window.__w.enter);
    const r = { mode, cpu, size, keys: { n: w.keys.length, p50: q(w.keys, .5), p95: q(w.keys, .95), worst: q(w.keys, 1) },
      change: { n: w.changes.length, p50: q(w.changes, .5), worst: q(w.changes, 1) },
      long: { n: w.long.length, total: Math.round(w.long.reduce((s, x) => s + x, 0)), worst: Math.round(Math.max(0, ...w.long)) },
      polls: w.polls, enter: enter == null ? null : +enter.toFixed(1), errors: errors.slice(0, 3) };
    results.push(r);
    if (!JSON_OUT) console.log(`${mode.padEnd(4)} cpu ${cpu}×  keys p50 ${r.keys.p50} p95 ${r.keys.p95} worst ${r.keys.worst} (n ${r.keys.n})`
      + ` · change p50 ${r.change.p50} worst ${r.change.worst} (n ${r.change.n}) · long ${r.long.n}/${r.long.total} ms worst ${r.long.worst}`
      + ` · polls ${r.polls} · enter ${r.enter} ms · log ${size.nodes} nodes ${size.px} px`);
    if (errors.length) fails.push(`${mode} ${cpu}×: page errors ${errors.slice(0, 2).join(' | ')}`);
    if (BUDGET && cpu === 1) {
      if (mode === 'busy' && !(r.change.n >= 3)) fails.push(`${mode} ${cpu}×: too few changes drawn (${r.change.n})`);
      if (r.change.n && r.change.p50 > 25) fails.push(`${mode} ${cpu}×: a change draws in ${r.change.p50} ms (budget 25)`);
      if (!(r.enter != null && r.enter < 50)) fails.push(`${mode} ${cpu}×: the bubble shows ${r.enter} ms after Enter (budget 50)`);
      if (mode === 'busy' && r.keys.p95 > 40) fails.push(`${mode} ${cpu}×: 5% of keys waited over ${r.keys.p95} ms for their frame while working (budget 40)`);
    }
    await ctx.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (JSON_OUT) console.log(JSON.stringify({ conversation: { lines: LINES.length, steps, turns: 20, office: OFFICE.length }, getMs: GET_MS, postMs: POST_MS, window: WINDOW, results }, null, 1));
else console.log(`conversation: ${LINES.length} lines (${steps} steps, 20 turns), ${OFFICE.length} back-office rows; window ${WINDOW} s; stub read ${GET_MS} ms, send ${POST_MS} ms`);
if (fails.length) { console.log('FAIL ' + fails.join('\nFAIL ')); process.exit(1); }
console.log('chat_weight: ok');
