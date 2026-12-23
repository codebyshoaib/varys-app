import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_chat_ui.mjs — the new interface's chat page (/v#/chat), desk and phone, against a throwaway dashboard and a stand-in
// Varys in a tmux pane named varys (fake_varys.py: it writes the rows Claude Code writes for what is typed into it,
// so no message ever reaches a real Claude session):
//   the history: yesterday's and today's messages under day lines, yours apart from Varys's, a task Varys names as a card
//     that opens #/task/<id>, the tasks named in the chat on the side
//   send: Enter sends (Shift+Enter is a new line); "sending…" at once, then the message in the history, then Varys's reply
//   a slash command: "/" opens the menu, a pick fills the box, Enter runs it on /api/slash and its answer shows
//   a card's Approve plan approves the task (q)
//   busy: the step it is in with Stop; Stop sends Escape to the session (an interrupt)
//   the reply as it is written (the stream's "live"): a bubble that grows, "writing…", then the reply
//   a dialog Varys waits on (stubbed /api/chat stuck): Yes and No as buttons (never "don't ask again"), a press POSTs {sig, n}
//     to /api/prompt/answer (the card itself: v_prompt_ui.mjs)
//   the scroll: follows at the bottom; scrolled up it stays put and a pill says there is more
//   the limits (#25, concept 3): two rings left of Send for Varys's account, 5-hour then week; grey, amber from 70%, red
//     from its stop line; hover (or a tap) opens the numbers and when they reset; no reading, no rings
//   the phone (390, dark): no sideways overflow, the box above the tab bar; page-chat.css has no hex colour
//
//   node tests/v_chat_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh)
// V_CHAT_SHOTS=<dir> keeps screenshots (desk dark and light, phone dark).
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, rmSync, mkdirSync, appendFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-chat-ui-'));
const PORT = 8851;
const GF = join(T, 'godfather'), CTL = join(T, 'ctl');
const TX_DIR = join(T, 'main/projects', GF.replace(/[^A-Za-z0-9]/g, '-'));
const TX = join(TX_DIR, 'S1.jsonl');
for (const d of [join(T, 'main/sessions'), GF, join(CTL, 'jobs'), TX_DIR, join(T, 'run/godfather')]) mkdirSync(d, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1',
  XDG_RUNTIME_DIR: join(T, 'run') };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
// #25: the account's usage reading (what q accounts shows), kept fresh so nothing probes the real endpoint
mkdirSync(join(T, 'state'), { recursive: true });
const usage = (f, w, extra = {}) => { const N = Date.now() / 1000, iso = (h) => new Date((N + h * 3600) * 1000).toISOString();
  writeFileSync(join(T, 'state', 'usage-main.json'), JSON.stringify({ ok: true, at: N, ttl: 99999, five_hour: f, seven_day: w,
    five_hour_resets: iso(3.5), seven_day_resets: iso(83.5), ...extra })); };
usage(14, 25);
const fails = [];
const check = (name, ok, got) => { if (!ok) { fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); console.log('FAIL', name); } else console.log('ok  ', name); };
const q = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq; con = opq.db()\n${code}`], { env, encoding: 'utf8' }).trim();
const status = (id) => q(`print(con.execute("SELECT status FROM tasks WHERE id=${id}").fetchone()[0])`);
const cc = (code) => execFileSync('python3', ['-c', `import sys, time; sys.path.insert(0, ${JSON.stringify(join(S, 'tests'))}); import cc_rows as cc\nTX = ${JSON.stringify(TX)}; GF = ${JSON.stringify(GF)}\n${code}`], { env, encoding: 'utf8' });

// the colours come from the tokens
const css = readFileSync(join(S, 'ui', 'page-chat.css'), 'utf8');
const tokens = readFileSync(join(S, 'ui', 'tokens.css'), 'utf8');
check('tokens.css has --warn in light and both darks', (tokens.match(/--warn:\s*#[0-9A-Fa-f]{6}/g) || []).length === 3, tokens.match(/--warn:[^;]*/g));
check('page-chat.css has no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css.replace(/\/\*[\s\S]*?\*\//g, '')), css.match(/#[0-9a-fA-F]{3,8}\b/g));

// what was said before: yesterday, then this morning (a plan for #5, a reply naming #9), and enough to scroll
cc(`import datetime
mid = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
y = mid - 12 * 3600  # yesterday noon, whatever the hour now
t = max(time.time() - 3600, mid + 60)  # this morning, still today just after midnight
rows = [cc.user_turn("did the overnight run finish?", y, GF), cc.said("Yes. Everything finished; nothing waits.", y + 5, GF)]
for i in range(14):
    rows += [cc.user_turn(f"question {i}", t + i * 60, GF), cc.said(f"Answer {i}: all is well.\\n\\n- one\\n- two", t + i * 60 + 5, GF)]
rows += [cc.user_turn("can you tidy the dashboard sidebar", t + 1000, GF), cc.tool_use("q add 'Dashboard sidebar declutter'", t + 1002, GF),
         cc.said("I made it task #5 and planned it: three steps, about 20 minutes.", t + 1010, GF)]
cc.append(TX, *rows)`);
execFileSync('tmux', ['new-session', '-d', '-s', 'varys', '-x', '160', '-y', '40', `python3 ${join(S, 'tests/fake_varys.py')} ${TX} ${CTL} ${GF}`]);
const pane = execFileSync('tmux', ['list-panes', '-t', '=varys', '-F', '#{pane_pid}']).toString().trim();
const sessionState = (st) => writeFileSync(join(T, 'main/sessions', `${pane}.json`), JSON.stringify({ pid: Number(pane), sessionId: 'S1', cwd: GF, status: st }));
sessionState('idle');
const plan = (text, ...jobs) => writeFileSync(join(CTL, 'jobs', createHash('sha1').update(text.replace(/\s+/g, ' ').trim()).digest('hex') + '.json'), JSON.stringify(jobs));
const got = () => { try { return readFileSync(join(CTL, 'got.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)); } catch { return []; } };
const LIVE = join(T, 'run/godfather/live.jsonl');
let idx = 0;
const piece = (mid, delta, final = false) => appendFileSync(LIVE, JSON.stringify({ mid, idx: idx++, final, delta, at: Date.now() / 1000 }) + '\n');

const shots = process.env.V_CHAT_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
let browser;
// the other pages' scripts are left out: this test is about the chat, and their errors are theirs
const onlyChat = (pg) => pg.route(/\/v\/page-(?!chat\.)[a-z]+\.js(\?.*)?$/, (r) => r.fulfill({ contentType: 'text/javascript', body: '' }));
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/health`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  p.setDefaultTimeout(10000);
  await onlyChat(p);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`http://localhost:${PORT}/v?theme=dark#/chat`, { waitUntil: 'load' });
  await p.waitForSelector('.chat-msg.varys');
  check('the history shows', await until(async () => (await p.locator('.chat-msg.varys').count()) >= 15), await p.locator('.chat-msg').count());
  const days = await p.locator('.chat-day').allInnerTexts();
  check('day lines: yesterday and today', days.includes('Yesterday') && days.includes('Today'), days);
  check('yours and Varys\'s are told apart', await p.locator('.chat-msg.you', { hasText: 'can you tidy the dashboard sidebar' }).count() === 1
    && await p.locator('.chat-msg.varys', { hasText: 'I made it task #5' }).count() === 1);
  check('a step is a quiet line', /Ran 1 shell command/.test(await p.locator('.chat-steps').last().innerText()), await p.locator('.chat-sys').allInnerTexts());
  const card = p.locator('.chat-msg.varys', { hasText: 'I made it task #5' }).locator('.chat-card[data-task="5"]');
  await until(async () => (await card.count()) === 1);
  check('the task it names is a card, waiting on you', /Plan to approve/.test(await card.innerText()) && /Dashboard sidebar declutter/.test(await card.innerText()), await card.innerText().catch(() => ''));
  check('… that opens the task', await card.locator('a[href="#/task/5"]').count() >= 1);
  check('the side lists the tasks named', await p.locator('.chat-side a[href="#/task/5"]').count() === 1);
  check('it opens at the bottom', await p.evaluate(() => { const l = document.querySelector('.chat-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 6; }));
  await p.waitForTimeout(1500);
  check('… and stays there: no "new message" pill', !(await p.isVisible('.chat-pill')) && await p.evaluate(() => { const l = document.querySelector('.chat-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 6; }));
  check('the state says idle', /^Idle, listening$/.test(await p.innerText('.chat-status')), await p.innerText('.chat-status'));

  // #25: the limits, as two rings left of Send
  const use = p.locator('.chat-box .chat-use');
  check('limits: the rings show', await until(() => use.isVisible()), await p.locator('.chat-box').innerHTML());
  check('… left of the mic and Send (#36)', await p.evaluate(() => { const u = document.querySelector('.chat-use'), m = u && u.nextElementSibling; return !!m && m.classList.contains('chat-mic') && m.nextElementSibling === document.querySelector('.chat-send'); }));
  check('… two rings, 5-hour then week, both quiet under 70%', JSON.stringify(await p.locator('.chat-use .chat-ring').evaluateAll(rs => rs.map(r => [r.dataset.win, r.dataset.level])))
    === JSON.stringify([['five', 'ok'], ['week', 'ok']]), await p.locator('.chat-use .chat-ring').evaluateAll(rs => rs.map(r => [r.dataset.win, r.dataset.level])));
  check('… the arc is that long', await p.evaluate(() => [...document.querySelectorAll('.chat-ring .arc')].map(a => a.getAttribute('stroke-dasharray').split(' ')[0]).join()) === '14,25',
    await p.evaluate(() => [...document.querySelectorAll('.chat-ring .arc')].map(a => a.getAttribute('stroke-dasharray'))));
  check('… its name says the numbers', /5-hour window 14%.*week 25%/.test(await use.getAttribute('aria-label')), await use.getAttribute('aria-label'));
  check('the numbers are hidden until asked', !(await p.isVisible('.chat-use-card')));
  await use.hover();
  check('hover opens the numbers', await until(() => p.isVisible('.chat-use-card')));
  const card25 = await p.innerText('.chat-use-card').catch(() => '');
  check('… the account, both windows, when they reset, the stop line', /Account main/.test(card25) && /5-hour\s+14%\s+resets \d\d:\d\d/.test(card25)
    && /Week\s+25%\s+resets [A-Z][a-z]{2} \d\d:\d\d/.test(card25) && /new tasks stop on main at 85%/.test(card25), card25);
  await shot(p, 'desk-dark-limits');
  await p.mouse.move(10, 10);
  check('… and closes when the pointer leaves', await until(async () => !(await p.isVisible('.chat-use-card'))));
  usage(90, 72);
  await p.evaluate(() => window.V.refresh());
  check('at 90% and 72%: red past the stop line, amber from 70%', await until(async () => JSON.stringify(await p.locator('.chat-use .chat-ring').evaluateAll(rs => rs.map(r => r.dataset.level))) === '["stop","warn"]'),
    await p.locator('.chat-use .chat-ring').evaluateAll(rs => rs.map(r => r.dataset.level)));
  check('… the colours are the tokens', await p.evaluate(() => { const c = (s) => getComputedStyle(document.querySelector(s)).stroke, v = (n) => { const d = document.createElement('i'); d.style.color = `var(${n})`; document.body.append(d); const r = getComputedStyle(d).color; d.remove(); return r; };
    return c('.chat-ring[data-level="stop"] .arc') === v('--bad') && c('.chat-ring[data-level="warn"] .arc') === v('--warn'); }));
  await use.click();
  check('a click opens the numbers too (the phone\'s tap)', await until(() => p.isVisible('.chat-use-card')));
  check('… past the line it says new tasks wait', /past 85%: no new tasks on main/.test(await p.innerText('.chat-use-card').catch(() => '')), await p.innerText('.chat-use-card').catch(() => ''));
  await shot(p, 'desk-dark-limits-90');
  await p.keyboard.press('Escape');
  check('… Escape closes it', await until(async () => !(await p.isVisible('.chat-use-card'))));
  usage(0, 0, { ok: false, five_hour: null, seven_day: null, error: 'not read yet' });
  await p.evaluate(() => window.V.refresh());
  check('no reading: no rings', await until(async () => !(await use.isVisible())));
  usage(14, 25);
  await p.evaluate(() => window.V.refresh());
  check('… and back when it is read', await until(() => use.isVisible()));
  await shot(p, 'desk-dark');

  // Shift+Enter is a new line, Enter sends
  const A = 'what is next on the queue?';
  plan(A, { do: 'turn', tools: 1, reply: 'Next is #9, the Urdu font fix.' });
  await p.click('.chat-input');
  await p.keyboard.type('what is next');
  await p.keyboard.press('Shift+Enter');
  check('Shift+Enter adds a line, sends nothing', (await p.inputValue('.chat-input')) === 'what is next\n' && got().length === 0, await p.inputValue('.chat-input'));
  await p.fill('.chat-input', A);
  await p.press('.chat-input', 'Enter');
  check('sent: the box empties', (await p.inputValue('.chat-input')) === '');
  check('Varys got it (the stand-in)', await until(() => got().some(g => g.text === A)), got());
  check('… it is in the history, not "sending…"', await until(async () => (await p.locator('.chat-msg.you:not(.chat-pending)', { hasText: A }).count()) === 1 && (await p.locator('.chat-pending').count()) === 0),
    await p.locator('.chat-msg.you').allInnerTexts());
  check('… and Varys\'s reply follows', await until(async () => (await p.locator('.chat-msg.varys', { hasText: 'Next is #9' }).count()) === 1));
  check('… with a card for #9', await p.locator('.chat-msg.varys', { hasText: 'Next is #9' }).locator('.chat-card[data-task="9"]').count() === 1);

  // a slash command: the menu, a pick, the answer from this computer
  await p.fill('.chat-input', '');
  await p.type('.chat-input', '/he');
  check('"/" opens the commands', await until(async () => await p.isVisible('.chat-menu') && /\/help/.test(await p.innerText('.chat-menu'))), await p.innerText('.chat-menu').catch(() => ''));
  await p.press('.chat-input', 'Enter');
  check('Enter picks the command', (await p.inputValue('.chat-input')).trim() === '/help', await p.inputValue('.chat-input'));
  await p.press('.chat-input', 'Enter');
  check('the command runs here and its answer shows', await until(async () => /\/needs/.test(await p.locator('.chat-dash').last().innerText().catch(() => ''))), await p.locator('.chat-dash').allInnerTexts());
  check('… not sent to Varys', !got().some(g => g.text === '/help'));

  // the card's Approve plan approves the task
  const approve = p.locator('.chat-card[data-task="5"] .btn.primary').first();
  check('the plan card has its Approve button', /Approve/.test(await approve.innerText().catch(() => '')), await approve.innerText().catch(() => ''));
  await approve.click();
  check('Approve plan approves #5 (q)', await until(() => status(5) !== 'plan_ready'), status(5));

  // busy: the step and Stop; Stop is an interrupt (Escape in the session)
  sessionState('busy');
  cc(`cc.append(TX, cc.user_turn("check the exports", None, GF), cc.tool_use("q status --long", None, GF))`);
  check('busy: the line under the log says what it is doing, with Stop', await until(async () => await p.isVisible('.chat-now .chat-stopbtn')), await p.innerText('.chat-now').catch(() => ''));
  await p.click('.chat-now .chat-stopbtn');
  check('Stop interrupts Varys (Escape reached the session)', await until(() => got().some(g => g.interrupt)), got());

  // the reply as it is written
  piece('m1', 'Checking the exports now.\n');
  check('live: a bubble, "writing…"', await until(async () => /writing…/.test(await p.locator('.chat-live').innerText().catch(() => ''))), await p.locator('.chat-live').count());
  piece('m1', 'Both exports finished at 02:10.\n');
  check('… it grows', await until(async () => /02:10/.test(await p.locator('.chat-live').innerText().catch(() => ''))));
  check('… one bubble only', await p.locator('.chat-live').count() === 1);
  piece('m1', 'Nothing failed.', true);
  sessionState('idle');
  cc(`cc.append(TX, cc.tool_result("ok", None, GF), cc.said("Checking the exports now.\\nBoth exports finished at 02:10.\\nNothing failed.", None, GF))`);
  check('… then the reply lands and the live bubble goes', await until(async () => (await p.locator('.chat-live').count()) === 0
    && (await p.locator('.chat-msg.varys', { hasText: 'Nothing failed.' }).count()) === 1), await p.locator('.chat-msg.varys').last().innerText());

  // scrolled up: nothing moves; a pill says there is more
  await p.evaluate(() => { const l = document.querySelector('.chat-log'); l.dispatchEvent(new WheelEvent('wheel', { deltaY: -100 })); l.scrollTop = 40; l.dispatchEvent(new Event('scroll')); });
  cc(`cc.append(TX, cc.said("One more thing: #7 still waits on your answer.", None, GF))`);
  check('a new message while scrolled up shows the pill', await until(async () => await p.isVisible('.chat-pill')), await p.locator('.chat-msg.varys').count());
  check('… and does not move the reader', await p.evaluate(() => document.querySelector('.chat-log').scrollTop) === 40, await p.evaluate(() => document.querySelector('.chat-log').scrollTop));
  await p.click('.chat-pill');
  check('the pill goes to the bottom', await until(() => p.evaluate(() => { const l = document.querySelector('.chat-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 6; })));

  // a dialog Varys waits on (the screen can't be faked here: /api/chat's stuck is stubbed, the answer too)
  const answers = [];
  const W = { waiting: { sig: 'sig-1', kind: 'dialog', question: 'Do you want to proceed?', prompt: 'Bash command\n\n rm -rf build\n\nDo you want to proceed?',
    options: [{ n: 1, label: 'Yes', selected: true, role: 'yes' }, { n: 2, label: "Yes, and don't ask again", selected: false, forever: true }, { n: 3, label: 'No (esc)', selected: false, role: 'no' }],
    text: 'Do you want to proceed?', call: null, batch: [], more: 0,
    selected: 1, hint: 'Esc to cancel', keys: ['Enter', 'Escape'], since: 42 } };
  await p.route(/\/api\/chat(\?.*)?$/, async (r) => { if (r.request().method() !== 'GET') return r.continue(); const j = await (await r.fetch()).json(); j.stuck = W; j.state = 'busy'; return r.fulfill({ json: j }); });
  await p.route(/\/api\/prompt\/answer$/, (r) => { answers.push(JSON.parse(r.request().postData() || '{}')); return r.fulfill({ json: { ok: true, out: 'option 3' } }); });
  check('a dialog: Varys waits on you, the question, its options', await until(async () => await p.isVisible('.chat-ask') && /Do you want to proceed/.test(await p.innerText('.chat-ask'))
    && (await p.locator('.chat-ask button[data-opt]').count()) === 2), await p.innerText('.chat-ask').catch(() => ''));
  check('… the state says waiting on you', /Waiting on you/.test(await p.innerText('.chat-status')));
  await shot(p, 'desk-dark-ask');
  await p.click('.chat-ask button[data-opt="3"]');
  check('an option POSTs {sig, n} to /api/prompt/answer', await until(() => answers.length === 1) && answers[0].sig === 'sig-1' && answers[0].n === 3, answers);
  await p.unroute(/\/api\/prompt\/answer$/); await p.unroute(/\/api\/chat(\?.*)?$/);
  check('the dialog goes when the screen does', await until(async () => !(await p.isVisible('.chat-ask'))));

  // a card's link opens the task page
  await p.click('.chat-side a[href="#/task/5"]');
  check('the side link goes to #/task/5', await until(() => p.evaluate(() => location.hash === '#/task/5')));
  await p.goBack();
  await p.waitForSelector('.chat-msg.varys');
  check('back on the chat: it draws again, at the bottom', await until(() => p.evaluate(() => { const l = document.querySelector('.chat-log'); return l && l.scrollHeight - l.scrollTop - l.clientHeight < 6; })));
  check('no page errors (desk)', errors.length === 0, errors);

  // light
  const lp = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await onlyChat(lp);
  await lp.goto(`http://localhost:${PORT}/v?theme=light#/chat`, { waitUntil: 'load' });
  await lp.waitForSelector('.chat-msg.varys');
  await lp.waitForTimeout(600);
  await shot(lp, 'desk-light');
  await lp.goto(`http://localhost:${PORT}/v?theme=dark#/chat`, { waitUntil: 'load' });  // (the theme is kept: put it back)
  await lp.close();

  // the phone, dark
  const m = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: 'dark', hasTouch: true, isMobile: true });
  const merr = [];
  await onlyChat(m);
  m.on('pageerror', e => merr.push(String(e)));
  await m.goto(`http://localhost:${PORT}/v?theme=dark#/chat`, { waitUntil: 'load' });
  await m.waitForSelector('.chat-msg.varys');
  await m.waitForTimeout(600);
  check('phone: nothing is wider than the screen', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
  const fit = await m.evaluate(() => { const b = document.querySelector('.chat-box').getBoundingClientRect(), t = document.querySelector('.tabbar').getBoundingClientRect();
    return { box: Math.round(b.bottom), tab: Math.round(t.top), top: Math.round(b.top) }; });
  check('phone: the box sits just above the tab bar', fit.box <= fit.tab && fit.tab - fit.box < 40, fit);
  check('phone: the side is hidden', !(await m.isVisible('.chat-side')));
  check('phone: it opens at the bottom', await m.evaluate(() => { const l = document.querySelector('.chat-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 6; }));
  check('phone: the rings show by Send', await m.isVisible('.chat-box .chat-use'));
  await m.tap('.chat-use');
  check('phone: a tap opens the numbers', await until(() => m.isVisible('.chat-use-card')));
  check('phone: … within the screen', await m.evaluate(() => { const r = document.querySelector('.chat-use-card').getBoundingClientRect(); return r.left >= 0 && r.right <= 390 && r.top >= 0; }),
    await m.evaluate(() => JSON.stringify(document.querySelector('.chat-use-card').getBoundingClientRect())));
  await shot(m, 'phone-dark-limits');
  await m.tap('.chat-log');
  check('phone: a tap elsewhere closes it', await until(async () => !(await m.isVisible('.chat-use-card'))));
  await shot(m, 'phone-dark');
  check('no page errors (phone)', merr.length === 0, merr);
} finally {
  if (browser) await browser.close();
  srv.kill();
  try { execFileSync('tmux', ['kill-session', '-t', '=varys']); } catch (e) { /* gone */ }
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_chat_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_chat_ui');
