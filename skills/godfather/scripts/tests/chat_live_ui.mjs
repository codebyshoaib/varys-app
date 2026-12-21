import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_live_ui.mjs — Varys's reply as it is written (#312), on the desk's side chat, against a throwaway dashboard whose
// live file the test writes (what godfather-live-hook would write) and whose /api/chat is stubbed:
//   no live events: the chat is what it was (dots while Varys works, nothing else)
//   a reply being written: one bubble in place of the dots, "writing…", a caret; it grows a line at a time; lines already
//     drawn are the same nodes, untouched; the newest line wipes in (and doesn't, under "reduce motion")
//   the scroll: follows the newest line while you are at the bottom, never moves you when you have scrolled up
//   a continuation: when Varys's turn already has a block, the live piece joins it (no second name)
//   it ends as the finished reply: the row landing and the live piece going are one render; the log is what a full redraw
//     draws; the page doesn't jump; the live text is not drawn twice
//   a reply that is already final the first time it is seen is not drawn (its row is on its way); a late event for a reply
//     that has landed is ignored
//   the text it shows is masked (the dashboard masks before it sends)
//
//   node tests/chat_live_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, appendFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'chat-live-'));
const PORT = 8847;
mkdirSync(join(T, 'run/godfather'), { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1',
  XDG_RUNTIME_DIR: join(T, 'run') };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const LIVE = join(T, 'run/godfather/live.jsonl');
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); else console.log('ok  ', name); };
let idx = 0, mid = 'm1';
const sent = [];
const piece = (delta, final = false) => (sent.push(delta), appendFileSync(LIVE, JSON.stringify({ mid, idx: idx++, final, delta, at: Date.now() / 1000 }) + '\n'));

let n = 0, clock = 0;
const t0 = Date.now() - 3600e3;
const at = () => new Date(t0 + (clock += 60e3)).toISOString();
const L = (role, text) => ({ id: `l${++n}`, role, text, at: at() });
const lines = [];
for (let i = 0; i < 25; i++) lines.push(L('you', `question ${i}`), L('godfather', `Answer ${i}: all is well.\n\nNothing to do.`));
lines.push(L('you', 'what changed overnight?'));
const CHAT = { state: 'busy', context: { pct: 20 }, links: {}, queued: [], outbox: [], shutdown: false, draft: false };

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
  await p.route(/\/api\/chat(\?.*)?$/, (r) => r.request().method() === 'POST' ? r.fulfill({ json: { ok: true } })
    : r.fulfill({ json: { ...CHAT, lines: lines.slice(-150), office: [] } }));
  await p.goto(`http://localhost:${PORT}/2d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await until(() => p.evaluate(() => document.querySelectorAll('#chat-log .cl-turn').length >= 30), 20000);
  await p.waitForTimeout(1500);
  const log = (f, ...a) => p.evaluate(f, ...a);
  const live = () => log(() => { const n = document.querySelector('#chat-log .cl-wr'); return n ? { text: n.querySelector('.md').innerText, kids: n.querySelector('.md').children.length, who: !!n.querySelector('.cl-who'), writing: (n.querySelector('.cl-who time') || {}).textContent || null, caret: !!n.querySelector('.cl-caret'), cont: n.classList.contains('cl-cont') } : null; });
  const dots = () => log(() => !!document.querySelector('#chat-log .cl-typing'));

  check('no live event: the dots while Varys works, no live bubble', (await dots()) && !(await live()));

  // the first lines
  piece('Three things changed overnight.\n');
  check('the first line: a bubble in place of the dots', await until(async () => (await live()) && !(await dots())));
  let v = await live();
  check('… the same bubble (a name, "writing…", a caret), with the words', v.who && v.writing === 'writing…' && v.caret && /Three things changed/.test(v.text), v);
  await log(() => { for (const x of document.querySelectorAll('#chat-log .cl-wr .md > *')) x.__mine = true; });
  await log(() => { window.__in = []; new MutationObserver((ms) => { for (const m of ms) for (const a of m.addedNodes) if (a.nodeType === 1) for (const e of [a, ...a.querySelectorAll('.cl-in')]) if (e.classList.contains('cl-in')) window.__in.push(e.textContent.trim().slice(0, 30)); }).observe(document.getElementById('chat-log'), { subtree: true, childList: true }); });
  piece('First, the CDN move is done.\nSecond, the exam fix is live.\n');
  check('two more lines: they are added', await until(async () => ((await live()) || {}).kids === 3));
  check('… the line drawn before is the same node', await log(() => document.querySelector('#chat-log .cl-wr .md > *').__mine === true));
  check('… the newest lines wipe in', (await log(() => window.__in)).some(t => /CDN|exam/.test(t)), await log(() => window.__in));
  const anim = await log(() => getComputedStyle(document.querySelector('#chat-log .cl-wr .md > p:last-child')).animationName);
  check('… with the wipe animation on the line', /cl-wipe/.test(anim) || (await log(() => window.__in)).length > 0, anim);

  // a list grows: the new item wipes in, the number stays
  piece('1. Deploy the fix\n2. Tell the team\n');
  check('a list: the items come as a list', await until(async () => await log(() => document.querySelectorAll('#chat-log .cl-wr ol li').length === 2)));
  check('… the live text has no second "writing…" bubble', await log(() => document.querySelectorAll('#chat-log .cl-wr').length === 1));

  // scroll: at the bottom it follows; scrolled up it stays
  await log(() => { const l = document.getElementById('chat-log'); l.scrollTop = l.scrollHeight; l.dispatchEvent(new Event('scroll')); });
  piece('Third, the release notes went out.\n');
  await until(async () => /release notes/.test(((await live()) || {}).text || ''));
  await p.waitForTimeout(150);
  check('at the bottom: it follows the newest line', await log(() => { const l = document.getElementById('chat-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 6; }));
  await log(() => { const l = document.getElementById('chat-log'); l.scrollTop = 100; l.dispatchEvent(new Event('scroll')); });
  piece('Fourth, nothing else needs you.\n');
  await until(async () => /Fourth/.test(((await live()) || {}).text || ''));
  await p.waitForTimeout(1300);
  check('scrolled up: it does not move you (not on the stream, not on the poll)', await log(() => document.getElementById('chat-log').scrollTop) === 100);
  await log(() => { const l = document.getElementById('chat-log'); l.scrollTop = l.scrollHeight; l.dispatchEvent(new Event('scroll')); });

  // secrets arrive masked (the dashboard masks them before sending)
  piece('The token is OPENAI_API_KEY=sk-proj-abcdefghijklmnop1234 ok.\n');
  await until(async () => /token is/.test(((await live()) || {}).text || ''));
  check('a secret in the text is masked on the page', !(await log(() => document.getElementById('chat-log').innerText)).includes('abcdefghijklmnop1234'));

  // the end: the last piece (final), then the finished row lands
  piece('Done.', true);
  check('final: "writing…" turns into the time, the caret goes', await until(async () => { const x = await live(); return x && x.writing && x.writing !== 'writing…' && !x.caret; }), await live());
  const before = await log(() => { const l = document.getElementById('chat-log'); return { h: l.scrollHeight, k: l.querySelectorAll('.cl-turn.gf:not(.cl-wr)').length, text: document.querySelector('#chat-log .cl-wr .md').innerText.replace(/\s+/g, ' ').trim() }; });
  lines.push({ id: 'l-final', role: 'godfather', text: sent.join('').replace('sk-proj-abcdefghijklmnop1234', '•••').trim(), at: new Date().toISOString() });
  CHAT.state = 'idle';
  await log(() => chatUI.chat.refresh());
  check('the row lands: the live bubble is gone in the same render', !(await live()) && await log(() => document.querySelectorAll('#chat-log .cl-wr').length === 0));
  const after = await log(() => { const l = document.getElementById('chat-log'); const t = [...l.querySelectorAll('.cl-turn.gf')].pop(); return { h: l.scrollHeight, text: t.querySelector('.md').innerText.replace(/\s+/g, ' ').trim(), n: l.querySelectorAll('.cl-turn.gf').length }; });
  check('… the words are shown once, the same words', after.text === before.text && after.n === before.k + 1, [after.text, before.text, after.n, before.k]);
  check('… the page does not jump (its height within 30 px)', Math.abs(after.h - before.h) <= 30, [before.h, after.h]);
  const same = await log(() => { const l = document.getElementById('chat-log'), a = l.innerHTML; chatUI.chat.redraw(); return a === l.innerHTML; });
  check('… the log is what a full redraw draws', same);
  check('… at the bottom still', await log(() => { const l = document.getElementById('chat-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 6; }));

  // a late event for the reply that has landed is ignored; a reply already final when first seen is not drawn
  await p.evaluate(() => dispatchEvent(new CustomEvent('gf-live', { detail: { mid: 'm1', text: 'Three things changed overnight.\nDone.', final: false } })));
  await p.waitForTimeout(200);
  check('a late event for a reply that has landed is ignored', !(await live()));
  mid = 'm2'; idx = 0;
  piece('One line, already done.', true);
  await p.waitForTimeout(1200);
  check('a reply first seen already final is not drawn', !(await live()));

  // a continuation: Varys's turn already has a block (a step and some words), more is on its way
  lines.push(L('you', 'and the release?'), L('tool', 'Bash: q show 41'), L('godfather', 'Checking the release now.'));
  CHAT.state = 'busy';
  await log(() => chatUI.chat.refresh());
  mid = 'm3'; idx = 0;
  piece('The release is ready.\n');
  check('a turn that has a block: the live piece joins it (no second name)', await until(async () => { const x = await live(); return x && x.cont && !x.who; }), await live());
  piece('It goes out at noon.\n', true);
  lines.push({ id: 'l-r3', role: 'godfather', text: 'The release is ready.\nIt goes out at noon.', at: new Date().toISOString() });
  CHAT.state = 'idle';
  await log(() => chatUI.chat.refresh());
  check('… and when the row lands it is in that block, once', !(await live()) && await log(() => { const t = [...document.querySelectorAll('#chat-log .cl-turn.gf')].pop(); return t.querySelectorAll('.cl-body').length === 2 && /It goes out at noon/.test(t.textContent) && document.querySelectorAll('#chat-log .cl-wr').length === 0; }));

  // reduce motion: no wipe
  const rm = await ctx.newPage();
  await rm.emulateMedia({ reducedMotion: 'reduce' });
  await rm.route(/\/api\/chat(\?.*)?$/, (r) => r.fulfill({ json: { ...CHAT, state: 'busy', lines: lines.slice(0, 3), office: [] } }));
  await rm.goto(`http://localhost:${PORT}/2d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await until(() => rm.evaluate(() => document.querySelectorAll('#chat-log .cl-turn').length >= 3), 20000);
  await rm.waitForTimeout(1200);
  mid = 'm4'; idx = 0;
  piece('A line under reduced motion.\n');
  await until(() => rm.evaluate(() => !!document.querySelector('#chat-log .cl-wr')));
  const ani = await rm.evaluate(() => { const e = document.querySelector('#chat-log .cl-wr .md > *'); return getComputedStyle(e).animationName; });
  check('reduce motion: the line just appears (no animation)', ani === 'none', ani);
  check('no page errors', errors.length === 0, errors);
} catch (e) {
  fails.push(String(e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
}
if (fails.length) { console.log('\nFAILED:\n - ' + fails.join('\n - ')); process.exit(1); }
console.log('chat live ui ok');
