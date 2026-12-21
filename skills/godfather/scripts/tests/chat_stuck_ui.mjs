import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_stuck_ui.mjs — Varys stopped on a dialog, shown in the chat (#453), against a throwaway dashboard whose /api/chat and
// /api/chat/answer are stubbed:
//   nothing stuck: no banner
//   a dialog: "Varys is waiting on you", its question, the options as buttons (the marked one set apart), Esc, the whole
//     prompt folded; the dots ("working") are gone; the dock says "waiting on you"
//   a button POSTs {sig, n} to /api/chat/answer; a refusal says so in a toast; the buttons are not redrawn by a poll
//   the banner sticks to the top of the log while the thread is scrolled
//   a dialog with only Enter / Esc: those two buttons
//   a long step: "working: <tool> …" quietly, no buttons; it goes when the step does
//   a message waiting in the outbox says it waits for the prompt
//   the phone (2D page at phone size): the same banner, and the status pill says "waiting on you"
//
//   node tests/chat_stuck_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'chat-stuck-'));
const PORT = 8849;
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
const DIALOG = { waiting: { sig: 'sig-one', kind: 'dialog', question: 'Do you want to proceed?',
  prompt: 'Tool use\n\nmcp__claude-artifacts__read_all_comments(slug: "abc") (MCP)\n\nDo you want to proceed?',
  options: [{ n: 1, label: 'Yes', selected: true }, { n: 2, label: "Yes, and don't ask again for read_all_comments", selected: false }, { n: 3, label: 'No, and tell Claude what to do differently (esc)', selected: false }],
  selected: 1, hint: 'Esc to cancel · Tab to amend', keys: ['Escape'], since: 95 } };
const CHAT = { state: 'busy', context: { pct: 20 }, links: {}, queued: [], outbox: [], shutdown: false, draft: false, stuck: null };
const answers = [];
let answerReply = { ok: true, out: 'option 1: Yes' };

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
  await p.route(/\/api\/chat\/answer$/, (r) => { answers.push(JSON.parse(r.request().postData() || '{}')); return r.fulfill({ status: answerReply.ok ? 200 : 409, json: answerReply }); });
  await p.route(/\/api\/chat(\?.*)?$/, (r) => r.request().method() === 'POST' ? r.fulfill({ json: { ok: true } })
    : r.fulfill({ json: { ...CHAT, lines: lines.slice(-150), office: [] } }));
  await p.goto(`http://localhost:${PORT}/2d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await until(() => p.evaluate(() => document.querySelectorAll('#chat-log .cl-turn').length >= 30), 20000);
  await p.waitForTimeout(1200);
  const log = (f, ...a) => p.evaluate(f, ...a);
  const banner = () => log(() => { const b = document.querySelector('#chat-log .cl-stuck'); if (!b || b.hidden) return null;
    return { cls: b.className, text: b.innerText, buttons: [...b.querySelectorAll('.st-btns button')].map(x => ({ t: x.innerText.replace(/\s+/g, ' ').trim(), sel: x.classList.contains('sel'), dis: x.disabled })),
      pre: (b.querySelector('pre') || {}).textContent || null, top: b.getBoundingClientRect().top - document.getElementById('chat-log').getBoundingClientRect().top }; });
  const refresh = () => log(() => chatUI.chat.refresh());
  const dots = () => log(() => !!document.querySelector('#chat-log .cl-typing'));

  check('nothing stuck: no banner, the dots while it works', !(await banner()) && (await dots()));

  // a dialog
  CHAT.stuck = DIALOG;
  await refresh();
  let b = await banner();
  check('a dialog: the banner says Varys is waiting on you, with the question', b && /Varys is waiting on you/.test(b.text) && /Do you want to proceed\?/.test(b.text) && /wait/.test(b.cls), b);
  check('… and for how long it has stood', b && /for 1m/.test(b.text), b && b.text);
  check('… three option buttons with their numbers (option 3 says esc itself: no second Esc button); the marked one set apart', b && b.buttons.length === 3 && /^1\s?Yes$/.test(b.buttons[0].t) && b.buttons[0].sel && !b.buttons[1].sel && /^2\s?Yes, and/.test(b.buttons[1].t), b && b.buttons);
    check('… the whole prompt is there to open', b && /read_all_comments/.test(b.pre || ''), b && b.pre);
  check('… the dots are gone (it is not working: it is waiting)', !(await dots()));
  check('… the dock says waiting on you', await log(() => /waiting on you/.test(document.querySelector('.dk-hd, #gf-dock-host')?.innerText || document.body.innerText)));

  // the banner is not rebuilt by a poll
  await log(() => { document.querySelector('#chat-log .cl-stuck .st-btns button').__mine = true; });
  await refresh(); await refresh();
  check('a poll leaves the buttons as they are (same nodes)', await log(() => !!document.querySelector('#chat-log .cl-stuck .st-btns button').__mine));

  // sticky while the thread is scrolled
  await log(() => { const l = document.getElementById('chat-log'); l.scrollTop = 400; });
  await p.waitForTimeout(200);
  b = await banner();
  check('scrolled up the thread: the banner stays at the top of the log', b && Math.abs(b.top) < 4, b && b.top);
  await log(() => { const l = document.getElementById('chat-log'); l.scrollTop = l.scrollHeight; });

  // pressing a button
  await log(() => document.querySelector('#chat-log .cl-stuck .st-btns button:nth-child(2)').click());
  await until(() => answers.length === 1);
  check('a button POSTs {sig, n} to /api/chat/answer', answers.length === 1 && answers[0].sig === 'sig-one' && answers[0].n === 2, answers);
  answerReply = { ok: false, error: 'the prompt has changed: look at it again' };
  await p.waitForTimeout(400);
  await log(() => document.querySelector('#chat-log .cl-stuck .st-btns button').click());
  await until(() => answers.length === 2);
  check('a refusal comes back as a toast with the reason', await until(() => log(() => /the prompt has changed/.test(document.body.innerText)), 3000));
  check('… and the buttons work again', await until(async () => (await banner()).buttons.every(x => !x.dis), 3000), (await banner()).buttons);
  const esc = await log(() => [...document.querySelectorAll('#chat-log .cl-stuck .st-btns button')].find(x => /^Esc/.test(x.innerText)));
  if (esc !== undefined && esc !== null) {
    await log(() => [...document.querySelectorAll('#chat-log .cl-stuck .st-btns button')].find(x => /^Esc/.test(x.innerText)).click());
    await until(() => answers.length === 3);
    check('the Esc button POSTs {sig, key: Escape}', answers[2] && answers[2].key === 'Escape', answers[2]);
  }

  // a message waits for the prompt
  CHAT.outbox = [{ id: 'o1', text: 'and the other one?' }];
  await refresh();
  check('a message in the outbox says it waits for the prompt', await log(() => /waiting on you at a prompt/.test(document.querySelector('#chat-log [data-outbox]')?.innerText || '')));
  CHAT.outbox = [];

  // Enter / Esc only
  CHAT.stuck = { waiting: { sig: 'sig-two', kind: 'keys', question: 'Do you trust the files in this folder?', prompt: 'Do you trust the files in this folder?\n\n/srv/new', options: [], selected: null, hint: 'Enter to confirm · Esc to cancel', keys: ['Enter', 'Escape'], since: 3 } };
  await refresh();
  b = await banner();
  check('a confirm: an Enter button and an Esc button', b && b.buttons.length === 2 && /^Enter/.test(b.buttons[0].t) && /^Esc/.test(b.buttons[1].t), b && b.buttons);

  // a long step
  CHAT.stuck = { working: { doing: 'Reading v6 what-changed doc', secs: 427, tool_s: 90, turn_s: 427 } };
  await refresh();
  b = await banner();
  check('a long step: "working: …" with the step and the time, no buttons', b && /working:/.test(b.text) && /Reading v6/.test(b.text) && /7m/.test(b.text) && b.buttons.length === 0 && /work/.test(b.cls), b);
  check('… the dots are back (it is working)', await dots());
  CHAT.stuck = null;
  await refresh();
  check('it goes when the step does', !(await banner()));

  // the phone
  const ph = await browser.newContext({ viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true, serviceWorkers: 'block' });  // (a worker's own fetches skip page.route)
  const m = await ph.newPage();
  await m.route(/\/api\/m\/state$/, async (r) => { const j = await (await r.fetch()).json(); j.gf_stuck = DIALOG; j.godfather = { ...(j.godfather || {}), session: { state: 'busy' } }; return r.fulfill({ json: j }); });
  await m.route(/\/api\/chat\/answer$/, (r) => r.fulfill({ json: { ok: true, out: 'ok' } }));
  await m.route(/\/api\/chat(\?.*)?$/, (r) => r.request().method() === 'POST' ? r.fulfill({ json: { ok: true } })
    : r.fulfill({ json: { ...CHAT, stuck: DIALOG, lines: lines.slice(-40), office: [] } }));
  const merrs = []; m.on('pageerror', e => merrs.push(String(e))); m.on('console', c => { if (/chat refresh/.test(c.text())) merrs.push(c.text()); });
  await m.goto(`http://localhost:${PORT}/m`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await m.locator('#m-gf').click();
  const mb = await until(() => m.evaluate(() => { const b = document.querySelector('.cl-stuck'); return b && !b.hidden && /waiting on you/.test(b.innerText); }), 20000);
  check('the phone: the same banner in its chat', mb);
  if (mb) {
    const fit = await m.evaluate(() => { const bs = [...document.querySelectorAll('.cl-stuck .st-btns button')]; return bs.every(x => { const r = x.getBoundingClientRect(); return r.right <= innerWidth && r.height >= 40; }); });
    check('… its buttons fit the screen and are at least 40 px tall', fit);
  }
  check('the status pill says waiting on you (and not working)', await until(() => m.evaluate(() => /waiting on you/.test(document.querySelector('.m-pill')?.textContent || '') && !/working/.test(document.querySelector('.m-pill b')?.textContent || '')), 5000), await m.evaluate(() => document.querySelector('.m-pill')?.textContent));
  check('no page errors', errors.length === 0 && merrs.length === 0, [...errors, ...merrs]);
} catch (e) {
  fails.push(String(e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
}
if (fails.length) { console.log('\nFAILED:\n - ' + fails.join('\n - ')); process.exit(1); }
console.log('chat stuck ui ok');
