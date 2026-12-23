import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_prompt_ui.mjs: a session's prompt as a card in the app (#43), desk and phone, against a throwaway dashboard and stand-in
// prompts in tmux panes (fake_prompt.py: "No" first, no numbers, digits do nothing, as the real one was on 24 Dec):
//   the chat      a card over the box: what it wants to do, Yes and No (never "don't ask again"), "n more like this" with the
//                 list, "Yes to all n" only under that list; typed yes answers; another message waits and says so; an unclear
//                 yes says "Pick one above" and the words stay in the box; a prompt nobody can read shows its last lines
//   a worker      the same card first under Needs you, a line on its Running card, and the card on its task page
//   the phone     390 wide: the card over the box, whole on the screen, buttons a thumb can press, nothing sideways
//   node tests/v_prompt_ui.mjs   PLAYWRIGHT_CORE=… (in tests/sandbox.sh). V_PROMPT_SHOTS=<dir> keeps screenshots.
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, existsSync, rmSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-prompt-ui-'));
const PORT = 8857, W = 'q7-tidy-pages', GF = join(T, 'godfather');
for (const d of [join(T, 'main/sessions'), GF, join(T, 'run/godfather'), join(T, 'state')]) mkdirSync(d, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_NO_PUSH: '1', XDG_RUNTIME_DIR: join(T, 'run') };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
writeFileSync(join(T, 'state', 'usage-main.json'), JSON.stringify({ ok: true, at: Date.now() / 1000, ttl: 99999, five_hour: 14, seven_day: 25 }));
const fails = [];
const check = (name, ok, got) => { if (!ok) { fails.push(name); console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 500)); } else console.log('ok  ', name); };
const q = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq; con = opq.db(); now = opq.now()\n${code}\ncon.commit()`], { env, encoding: 'utf8' }).trim();
const until = async (f, ms = 9000) => { const end = Date.now() + ms; for (;;) { try { if (await f()) return true; } catch { /* again */ } if (Date.now() > end) return false; await new Promise(r => setTimeout(r, 120)); } };
const css = readFileSync(join(S, 'ui', 'prompt.css'), 'utf8');
check('prompt.css has no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css.replace(/\/\*[\s\S]*?\*\//g, '')));

q(`con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, created_at, updated_at, session, session_account, attempts, started_at) VALUES (7,'Tidy the planning pages','running','build','solo','S',?,?,'${W}','main',1,?)", (now, now, now - 3600))
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, created_at, updated_at) VALUES (8,'Weekly numbers','ready','build','solo','S',?,?)", (now, now))`);

// a session on prompts: calls [{name, input, options, at, question, head, raw}]
let n = 0;
const DEL = (title) => ({ name: 'mcp__pages__delete_page', input: { slug: 'x' + title.length, title }, options: ['No', 'Yes'], question: 'Do you want to proceed?',
  head: ` Tool use\n pages — Delete this page Tool: (MCP)\n${'╌'.repeat(100)}\n slug: "x${title.length}"\n title: "${title}"\n${'╌'.repeat(100)}\n About the pages — Delete this page Tool:\n │ Permanently delete a page. This cannot be undone.` });
function up(name, prompts, gap = 0.3) {
  const k = ++n, cwd = name === 'varys' ? GF : '/srv/p7', sid = `SID${k}`, log = join(T, `log${k}`), spec = join(T, `spec${k}.json`);
  const dir = join(T, 'main/projects', cwd.replace(/[^A-Za-z0-9]/g, '-')); mkdirSync(dir, { recursive: true });
  const tx = join(dir, sid + '.jsonl'), at = new Date().toISOString();
  const calls = prompts.map((p, i) => ({ ...p, id: p.name ? `c${k}_${i}` : null }));
  writeFileSync(tx, [{ type: 'user', timestamp: at, uuid: `u${k}`, message: { role: 'user', content: 'Tidy up the planning pages: keep the current plan, remove the old drafts.' } },
    { type: 'assistant', timestamp: at, uuid: `t${k}`, message: { role: 'assistant', content: [{ type: 'text', text: 'I found the old drafts. Removing them now.' }] } },
    ...calls.filter(c => c.id).map((c, i) => ({ type: 'assistant', uuid: `a${k}${i}`, timestamp: at, message: { role: 'assistant', content: [{ type: 'tool_use', id: c.id, name: c.name, input: c.input }] } }))]
    .map(r => JSON.stringify(r) + '\n').join(''));
  writeFileSync(spec, JSON.stringify({ name, session: join(T, 'main/sessions/PID.json'), sid, cwd, tx, gap, prompts: calls.map(c => ({ ...c, name: undefined })) }));
  try { execFileSync('tmux', ['kill-session', '-t', '=' + name], { stdio: 'ignore' }); } catch { /* none */ }
  execFileSync('tmux', ['new-session', '-d', '-s', name, '-x', '110', '-y', '45', `python3 ${join(S, 'tests/fake_prompt.py')} ${spec} ${log}`]);
  return () => (existsSync(log) ? readFileSync(log, 'utf8').trim().split('\n') : []);
}
const BASH = { name: 'Bash', input: { command: 'rm -rf build && make', description: 'Rebuild from scratch' }, head: ' Bash command\n\n   rm -rf build && make\n   Rebuild from scratch', question: 'Do you want to proceed?',
  numbered: true, options: ['Yes', "Yes, and don't ask again for make commands in /srv/p7", 'No'] };

const ui = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
let b;
const SHOTS = process.env.V_PROMPT_SHOTS;
try {
  let vlog = up('varys', [DEL('Kitchen plan v04'), DEL('Kitchen plan v03'), DEL('Old roadmap')]);
  check('the dashboard answers', await until(async () => (await fetch(`http://localhost:${PORT}/api/state`)).ok, 15000));
  b = await chromium.launch();
  const open = async (w, h, scheme, hash, extra = {}) => { const c = await b.newContext({ viewport: { width: w, height: h }, colorScheme: scheme, ...extra }); const p = await c.newPage();
    p.on('pageerror', e => { fails.push('page error: ' + e.message); console.log('FAIL page error', e.message); });
    await p.goto(`http://localhost:${PORT}/${hash}`); return p; };
  const shot = async (p, name) => { if (SHOTS) { mkdirSync(SHOTS, { recursive: true }); await p.waitForTimeout(250); await p.screenshot({ path: join(SHOTS, name + '.png') }); } };
  const card = (p, scope = '.chat-ask') => p.locator(`${scope} .pcard`);
  const txt = (p, scope) => card(p, scope).innerText();

  // ---- the chat, desk ----
  let p = await open(1280, 820, 'light', '#/chat');
  check('chat: the card says what it wants to do, by name', await until(async () => /Delete the page “Kitchen plan v04” from pages/.test(await txt(p)) && /can.t be undone/i.test(await txt(p))), await txt(p).catch(() => ''));
  check('… Yes and No, whatever order the terminal has', JSON.stringify(await p.locator('.chat-ask .pcard-acts [data-answer]').allInnerTexts()) === '["Yes","No"]', await p.locator('.chat-ask [data-answer]').allInnerTexts());
  check('… it sits right over the box', await p.evaluate(() => { const a = document.querySelector('.chat-ask').getBoundingClientRect(), f = document.querySelector('.chat-form').getBoundingClientRect(); return a.bottom <= f.top && f.top - a.bottom < 40; }));
  check('… 2 more like this; the list and "Yes to all" are folded', /2 more like this/.test(await txt(p)) && !(await p.locator('.chat-ask [data-opt="all"]').isVisible()));
  await shot(p, '1-chat-desk');
  await p.click('.pcard-more');
  check('… opened: every page by name, then Yes to all 3', (await p.locator('.pcard-list li').count()) === 3 && await p.locator('.chat-ask [data-opt="all"]').isVisible() && /Old roadmap/.test(await txt(p)));
  await shot(p, '2-chat-desk-list');
  await p.fill('.chat-box textarea', 'yes'); await p.press('.chat-box textarea', 'Enter');
  check('typed yes answers the first one, by its Yes', await until(() => vlog()[0] === '0 Yes'), vlog());
  check('… the box is empty and "yes" is no message', await p.inputValue('.chat-box textarea') === '' && await until(async () => (await p.locator('.chat-pending').count()) === 0));
  check('… the card is now the next page', await until(async () => /Kitchen plan v03/.test(await txt(p)) && /1 more like this/.test(await txt(p))), await txt(p).catch(() => ''));
  await p.click('.pcard-more'); await p.click('.chat-ask [data-opt="all"]');
  check('Yes to all: the rest, each on its own prompt', await until(() => vlog().filter(x => / Yes$/.test(x)).length === 3), vlog());
  check('… then the card goes', await until(async () => !(await p.locator('.chat-ask').isVisible())));

  vlog = up('varys', [BASH]);
  check('a command: shown word for word, "don\'t ask again" is not offered', await until(async () => /rm -rf build && make/.test(await txt(p)) && (await p.locator('.chat-ask .pcard-acts [data-answer]').count()) === 2 && !/ask again/.test(await txt(p))), await txt(p).catch(() => ''));
  await p.fill('.chat-box textarea', 'keep the docs folder'); await p.press('.chat-box textarea', 'Enter');
  check('another message waits, and says for what', await until(async () => /waiting on your answer below/.test(await p.innerText('.chat-log')) && /keep the docs folder/.test(await p.innerText('.chat-log'))));
  await shot(p, '3-chat-desk-command');
  await p.click('.chat-ask [data-role="no"]');
  check('No presses No', await until(() => vlog()[0] === '0 No'), vlog());
  check('… the message goes right after', await until(() => vlog().some(x => /typed: .*keep the docs folder/.test(x)), 12000), vlog());

  vlog = up('varys', [{ head: ' ☐ Account', question: 'Which account should the planner use?', options: ['main', 'second'], numbered: true }]);
  check('a question: its answers as buttons', await until(async () => /Which account/.test(await txt(p)) && (await p.locator('.chat-ask [data-opt="2"]').count()) === 1), await txt(p).catch(() => ''));
  await p.fill('.chat-box textarea', 'yes'); await p.press('.chat-box textarea', 'Enter');
  check('an unclear yes: "Pick one above", and the word stays in the box', await until(async () => /Pick one above/.test(await txt(p))) && await p.inputValue('.chat-box textarea') === 'yes', await txt(p));
  await p.fill('.chat-box textarea', '');
  await p.click('.chat-ask [data-opt="2"]');
  check('… a press takes that answer', await until(() => vlog()[0] === '0 second'), vlog());

  execFileSync('tmux', ['kill-session', '-t', '=varys']);
  const odd = join(T, 'odd.py');
  writeFileSync(odd, `import json, os, time\nf = ${JSON.stringify(join(T, 'main/sessions/'))} + str(os.getpid()) + ".json"\njson.dump({"pid": os.getpid(), "sessionId": "ODD", "cwd": ${JSON.stringify(GF)}, "status": "waiting", "waitingFor": "input needed", "statusUpdatedAt": int(time.time()*1000)}, open(f, "w"))\nprint("A new kind of question\\n\\n  <<  left   |   right  >>\\n\\n  token sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789"); time.sleep(600)\n`);
  execFileSync('tmux', ['new-session', '-d', '-s', 'varys', '-x', '110', '-y', '30', `python3 ${odd}`]);
  check('a prompt nobody can read: says so, with its last lines, masked', await until(async () => /Varys is waiting on something in the terminal/.test(await txt(p)) && /A new kind of question/.test(await txt(p)) && !/abcdefghijklmnop/.test(await txt(p)), 15000), await txt(p).catch(() => ''));
  await shot(p, '4-chat-desk-unknown');

  // ---- a worker: Needs you, its card, its page ----
  let wlog = up(W, [DEL('CV drafts'), DEL('Garden plan')]);
  await p.goto(`http://localhost:${PORT}/#/`);
  const row = `.lane-needs [data-key="p${W}"]`;
  check('Needs you: the worker\'s prompt, with its task', await until(async () => /CV drafts/.test(await p.innerText(row)) && /#7/.test(await p.innerText(row)) && /Tidy the planning pages/.test(await p.innerText(row))), await p.locator('.lane-needs').innerText().catch(() => ''));
  check('… its Running card says it waits', /Waits for your answer: Delete the page/.test(await p.innerText('.lane-run [data-id="7"]')), await p.innerText('.lane-run').catch(() => ''));
  await shot(p, '5-docket-desk');
  await p.click(`${row} [data-role="yes"]`);
  check('… answered there', await until(() => wlog()[0] === '0 Yes'), wlog());
  await p.goto(`http://localhost:${PORT}/#/task/7`);
  check('the task page: the same card', await until(async () => /Garden plan/.test(await txt(p, '.task-prompt'))), await p.innerText('main').catch(() => ''));
  await shot(p, '6-task-desk');
  await p.click('.task-prompt [data-role="no"]');
  check('… answered there', await until(() => wlog()[1] === '1 No'), wlog());
  check('… and it goes', await until(async () => !(await p.locator('.task-prompt').isVisible())));
  await p.fill('.task-say textarea', 'also check the archive');
  await until(() => wlog().some(x => /typed: .*said No/.test(x)));  // the session hears what was refused, then gets on
  check('… the session is told what was refused', wlog().some(x => /typed: \[queue\] The operator said No to: Delete the page “Garden plan”/.test(x)), wlog());
  wlog = up(W, [DEL('Notes 2025')]);
  check('it shows while someone types on the page', await until(async () => /Notes 2025/.test(await txt(p, '.task-prompt'))) && await p.inputValue('.task-say textarea') === 'also check the archive');
  await p.fill('.task-say textarea', 'Yes.'); await p.click('.task-say button');
  check('typed yes there answers it', await until(() => wlog()[0] === '0 Yes'), wlog());
  await p.context().close();

  // ---- the phone ----
  vlog = up('varys', [DEL('Kitchen plan v04'), DEL('Kitchen plan v03'), DEL('Old roadmap')]);
  wlog = up(W, [BASH]);
  p = await open(390, 844, 'dark', '#/chat', { hasTouch: true, isMobile: true });
  check('phone chat: the card', await until(async () => /Kitchen plan v04/.test(await txt(p))));
  const fits = () => p.evaluate(() => { const c = document.querySelector('.pcard'), r = c.getBoundingClientRect(), bs = [...c.querySelectorAll('[data-role]')].map(x => x.getBoundingClientRect());
    return { side: document.documentElement.scrollWidth <= innerWidth, whole: r.top >= 0 && r.bottom <= innerHeight, thumb: bs.length > 1 && bs.every(x => x.height >= 40 && x.right <= innerWidth) }; });
  let f = await fits();
  check('… whole, thumb-size, nothing sideways', f.side && f.whole && f.thumb, f);
  check('… over the box, which is over the tab bar', await p.evaluate(() => { const y = (s) => document.querySelector(s).getBoundingClientRect(); return y('.chat-ask').bottom <= y('.chat-form').top && y('.chat-form').bottom <= y('.tabbar').top; }));
  await shot(p, '7-chat-phone');
  await p.tap('.pcard-more'); await shot(p, '8-chat-phone-list');
  await p.tap('.pcard-acts [data-role="yes"]');
  check('… a tap on Yes answers', await until(() => vlog()[0] === '0 Yes'), vlog());
  await p.goto(`http://localhost:${PORT}/#/`);
  await p.tap('.lanetab.lt-needs');
  check('phone docket: both, first in the lane', await until(async () => (await p.locator('.lane-needs .prow').count()) === 2));
  f = await fits();
  check('… thumb-size, nothing sideways', f.side && f.thumb, f);
  await shot(p, '9-docket-phone');
  await p.tap(`${row} [data-role="no"]`);
  check('… a tap on No answers', await until(() => wlog()[0] === '0 No'), wlog());
  await p.context().close();
} catch (e) { fails.push(String(e)); console.log('FAIL', e.stack || e); }
finally {
  if (b) await b.close();
  ui.kill();
  for (const s of ['varys', W]) try { execFileSync('tmux', ['kill-session', '-t', '=' + s], { stdio: 'ignore' }); } catch { /* gone */ }
  rmSync(T, { recursive: true, force: true });
}
console.log(fails.length ? `${fails.length} FAILED` : 'all ok');
process.exit(fails.length ? 1 : 0);
