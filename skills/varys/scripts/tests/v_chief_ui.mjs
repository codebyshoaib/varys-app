import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_chief_ui.mjs — the chief of staff's page, desk and phone: the brief, commitments kept, removed and put back, a draft changed and approved (it is copied, never
// sent), a message moved, the week, and personal things folded until they are asked for. Every name is made up. SHOTS=<folder> saves screenshots.
//
//   node tests/v_chief_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { readFileSync, mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-chief-ui-'));
const PORT = 8897;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nCOS=on\nCOS_ME=Pat Operator\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', SLACK_TOKEN_FILE: join(T, 'slack.env') };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const pyq = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); sys.argv=['q-dispatch']; import opq, opq_commit as com, opq_brief, opq_focus, opq_wall; con=opq.db()\n${code}`],
  { env, encoding: 'utf8' }).trim();
const fails = []; let n = 0;
const check = (name, ok, got) => { n++; if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

pyq(`
import opq_lists as L
t = opq.now(); day = com.today()
com.add(con, "mine", "send the budget sheet", "Sam Example", day, "work", "kept")
com.add(con, "theirs", "share the test results", "Kim Example", None, "work", "kept")
com.add(con, "mine", "book the training room", "Sam Example", None, "work", "spotted", "slack", "https://example.slack.com/archives/C1/p1", "I'll book the <b>room</b> for the training.")
com.add(con, "mine", "find a printer for the posters", "Kim Example", None, "work", "spotted", "slack", "https://example.slack.com/archives/C1/p2", "I think I can find a printer.", unsure=True)
com.add(con, "mine", "buy the zebrafish tank", "Ann Friend", day, "personal", "kept")
L.add_goal(con, "Zebrafish course", due="2027-09-01")
com.add(con, "theirs", "Repair the meeting-room screen.", "Kim & Lee Team", None, "work", "untaken", com.HUDDLE, "https://example.com/notes/1", noted=True)
def draft(via, who, side, text, about, **k):
    con.execute("INSERT INTO cos_drafts(kind, ref, via, who, link, side, text, about, missing, careful, promise, at, changed_at) VALUES ('reply',?,?,?,?,?,?,?,?,?,?,?,?)", (k.get("ref"), via, who, "https://example.slack.com/archives/D1/p3", side, text, about, k.get("missing"), k.get("careful"), k.get("promise"), t, t))
draft("slack", "Sam Example", "work", "Five schools is fine. I will send the list by Friday.", "asks if five schools are fine", missing="which five", promise="send the list of schools", ref="M1")
draft("mail", "Ann Friend", "personal", "See you at the zebrafish party", "the zebrafish party")
for i, (who, about, grp, side) in enumerate([("Sam Example", "asks if five schools are fine", "reply", "work"), ("Lee Client", "wants the price list updated", "do", "work"), ("Kim Example", "the office is closed on Monday", "know", "work"), ("Ann Friend", "zebrafish news", "reply", "personal")]):
    con.execute("INSERT INTO incoming(key, source, who, place, link, about, grp, side, at) VALUES (?,?,?,?,?,?,?,?,?)", (f"k{i}", "slack", who, "DM", "https://example.slack.com/archives/D1/p3", about, grp, side, t))
con.execute("INSERT INTO openings(key, kind, what, why, step, link, place, side, score, at) VALUES ('o','manual','Two teams copy the same numbers by hand each week.','You built the import they copy from.','Ask one of them to show you.','https://example.slack.com/archives/C1/p4','#general','work',5,?)", (t,))
opq_focus.propose(con)
opq_brief.build(con, "evening")
`);
const row = (sql) => pyq(`print(*con.execute(${JSON.stringify(sql)}).fetchone())`);
const PRIVATE = /zebrafish|Ann Friend/i;

const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark' });
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: `http://localhost:${PORT}` });
  await ctx.route(/example\.slack\.com/, r => r.fulfill({ status: 200, body: 'slack' }));
  const p = await ctx.newPage(); p.setDefaultTimeout(8000);
  const errors = [], posts = []; p.on('pageerror', e => errors.push(String(e)));
  p.on('request', r => { if (r.method() === 'POST') posts.push(new URL(r.url()).pathname); });
  const go = async (tab, wait) => { await p.goto(`http://localhost:${PORT}/?theme=dark#/chief${tab ? '/' + tab : ''}`, { waitUntil: 'load' }); await p.reload({ waitUntil: 'load' }); await p.waitForSelector(wait); };
  const shot = async (name) => { if (SHOTS) await p.screenshot({ path: join(SHOTS, name + '.png'), fullPage: true }); };
  const text = () => p.textContent('.chief');

  await go('', '.chief-part');
  check('it is in the menu while it is on', await p.$('.mainnav a[href="#/chief"]'));
  check('the evening close is there, with what was found and its one sentence', /Evening close/.test(await text()) && /Keep, already done, or remove/.test(await text()) && /book the/.test(await text()));
  check('a quote stays text', !(await p.$('.chief-quote b')));
  check('nothing personal on the page, only a count', !PRIVATE.test(await p.content()) && /Personal: \d+ items/.test(await text()), await text());
  check('nothing empty is written out', !/null|undefined|\[object|NaN/.test(await text()), await text());
  await shot('chief-brief-dark');
  await p.click('.chief-wall button:has-text("Show")');
  await until(async () => PRIVATE.test(await text()));
  check('pressed, they are there, each marked', PRIVATE.test(await text()) && (await p.$$('.chief-side')).length > 0);
  await p.reload({ waitUntil: 'load' }); await p.waitForSelector('.chief-part');
  check('after a refresh they are folded again', !PRIVATE.test(await p.content()));
  await p.click('.chief-wall button:has-text("Show")'); await until(async () => PRIVATE.test(await text()));
  await p.click('.mainnav a[href="#/lists"]'); await p.waitForTimeout(300); await p.click('.mainnav a[href="#/chief"]'); await p.waitForSelector('.chief-part');
  check('… and after another page', !PRIVATE.test(await text()));

  await p.click('.people-tab[data-key="commitments"]'); await p.waitForSelector('[data-ref="C3"]');
  await shot('chief-commitments-dark');
  await p.click('[data-ref="C3"] button:has-text("Keep")');
  await until(() => row('SELECT state FROM commitments WHERE id=3') === 'kept');
  check('Keep', row('SELECT state FROM commitments WHERE id=3') === 'kept');
  await p.click('[data-ref="C4"] button:has-text("Remove")');
  await until(async () => /Removed/.test(await p.textContent('.chief-said')));
  check('Remove takes the quote with it', row('SELECT state, quote FROM commitments WHERE id=4') === 'removed None');
  await p.click('.chief-said button:has-text("Undo")');
  await until(() => row('SELECT state FROM commitments WHERE id=4') === 'kept');
  check('Undo puts it back', row('SELECT state FROM commitments WHERE id=4') === 'kept');
  pyq(`con.execute("UPDATE commitments SET state='spotted', judged_at=NULL WHERE id=4")`); await p.reload({ waitUntil: 'load' });
  await p.waitForSelector('[data-ref="C4"] button:has-text("Already done")');
  await p.click('[data-ref="C4"] button:has-text("Already done")');
  await until(() => row('SELECT state FROM commitments WHERE id=4') === 'closed');
  check('Already done closes a found one, as a real one', row('SELECT state, judged_at IS NOT NULL FROM commitments WHERE id=4') === 'closed 1');
  await p.click('.chief-said button:has-text("Undo")');
  await until(() => row('SELECT state FROM commitments WHERE id=4') === 'kept');
  check('a kept one has Done, not Already done', await p.locator('[data-ref="C4"] button:has-text("Already done")').count() === 0);
  check("nobody's: what the notes say, apart from the promises", /From meetings: nobody has taken it/.test(await text()) && /the notes say Kim & Lee Team/.test(await text()));
  await p.click('[data-ref="C6"] button:has-text("Leave it")');
  await until(() => row('SELECT state FROM commitments WHERE id=6') === 'left');
  await p.click('.chief-said button:has-text("Undo")'); await p.waitForSelector('[data-ref="C6"]');
  check('left, and back again', row('SELECT state FROM commitments WHERE id=6') === 'untaken');
  await p.click('[data-ref="C6"] button:has-text("I\'ll do it")');
  await until(() => row('SELECT state, dir FROM commitments WHERE id=6') === 'kept mine');
  check("taken: it is the operator's", row('SELECT state, dir FROM commitments WHERE id=6') === 'kept mine');
  await p.click('[data-ref="C1"] button:has-text("Edit")');
  await p.fill('[data-ref="C1"] input[aria-label="What"]', 'send the new budget sheet');
  await p.fill('[data-ref="C1"] input[type="date"]', '2027-12-24');
  await p.click('[data-ref="C1"] .chief-edit button:has-text("Save")');
  await until(() => /2027-12-24/.test(row('SELECT what, due FROM commitments WHERE id=1')));
  check('words and day changed', row('SELECT what, due FROM commitments WHERE id=1') === 'send the new budget sheet 2027-12-24');
  await p.fill('.chief-add input[aria-label="What"]', ''); await p.click('.chief-add button:has-text("Add")');
  await until(async () => /say what/.test(await p.textContent('.chief-add .err')));
  check('an empty one is refused, with why', /say what/.test(await p.textContent('.chief-add .err')));
  await p.fill('.chief-add input[aria-label="What"]', 'call the school'); await p.fill('.chief-add input[aria-label="Who"]', 'Sam Example'); await p.check('#chief-missed');
  await p.click('.chief-add button:has-text("Add")');
  await until(() => row("SELECT count(*) FROM commitments WHERE source='missed'") === '1');
  check('one it missed is added, and counted as missed', row("SELECT source, side FROM commitments WHERE what='call the school'") === 'missed work');

  await p.click('.people-tab[data-key="messages"]'); await p.waitForSelector('[data-ref="D1"]');
  check('a draft says what is missing and what it promises', /which five/.test(await text()) && /It commits you to: send the list/.test(await text()));
  await shot('chief-messages-dark');
  await p.fill('[data-ref="D1"] textarea', 'Five is fine, Sam.');
  const [popup] = await Promise.all([ctx.waitForEvent('page'), p.click('[data-ref="D1"] button:has-text("Copy and open")')]);
  await popup.close();
  check('approved as changed', row('SELECT state, text FROM cos_drafts WHERE id=1') === 'approved Five is fine, Sam.', row('SELECT state, text FROM cos_drafts WHERE id=1'));
  check('its words are on the clipboard', await p.evaluate(() => navigator.clipboard.readText()) === 'Five is fine, Sam.');
  check('no request but to this page\'s own address', posts.every(x => x === '/api/chief'), posts);
  await until(async () => /yours to send/.test(await p.textContent('[data-ref="D1"]')));
  await p.click('[data-ref="D1"] button:has-text("It\'s sent")');
  await until(() => row('SELECT state FROM incoming WHERE id=1') === 'answered');
  check('sent by the operator: the message is answered', row('SELECT state FROM incoming WHERE id=1') === 'answered');
  await p.selectOption('[data-ref="M2"] select', 'know');
  await until(() => row('SELECT grp, was FROM incoming WHERE id=2') === 'know do');
  check('a message moved', row('SELECT grp, was FROM incoming WHERE id=2') === 'know do');

  await p.click('.people-tab[data-key="openings"]'); await p.waitForSelector('[data-ref="O1"]');
  await shot('chief-openings-dark');
  await p.click('.chief-row.proposed button:has-text("Pick")');
  await until(() => row("SELECT count(*) FROM focus WHERE state='chosen'") === '1');
  await p.click('[data-ref="O1"] button:has-text("Put in this week")');
  await until(() => row('SELECT state FROM openings WHERE id=1') === 'taken');
  check('the week: one picked, one from an opening', row("SELECT count(*) FROM focus WHERE state='chosen'") === '2', row("SELECT count(*) FROM focus WHERE state='chosen'"));

  await p.click('.people-tab[data-key="setup"]'); await p.waitForSelector('.chief-body textarea');
  await p.fill('.chief-body textarea', 'Pat builds small tools.'); await p.click('.chief-add button:has-text("Save")');
  const whoBox = '.chief-body textarea', saved = () => row("SELECT v FROM kv WHERE k='cos_profile'");
  await until(() => saved() === 'Pat builds small tools.');
  check('what they do is saved', saved() === 'Pat builds small tools.', saved());
  await p.reload({ waitUntil: 'load' }); await p.waitForSelector(whoBox);
  await until(async () => await p.inputValue(whoBox) !== '');
  check('and is in the box when the page is opened again', await p.inputValue(whoBox) === 'Pat builds small tools.', await p.inputValue(whoBox));
  await p.fill(whoBox, 'Pat builds small tools. And a half-writ');
  await p.click('.chief-wall button'); await p.waitForSelector('button:has-text("work")');
  check('words not saved yet stay through a refresh', await p.inputValue(whoBox) === 'Pat builds small tools. And a half-writ', await p.inputValue(whoBox));
  await p.click('.chief-wall button');
  await p.fill(whoBox, ''); await p.click('.chief-add button:has-text("Save")');
  await until(async () => /an empty box changes nothing/.test(await text()));
  check('an empty box does not wipe what is saved', /an empty box changes nothing/.test(await text()) && saved() === 'Pat builds small tools.', saved());
  await p.fill(whoBox, 'Pat builds small tools.'); await p.click('.chief-add button:has-text("Save")');
  await until(async () => await p.inputValue(whoBox) === 'Pat builds small tools.');
  await p.click('.chief-wall button'); await p.waitForSelector('button:has-text("work")');
  await shot('chief-setup-dark');
  // its switch is on the Schedule page, where the guide says it is
  await p.goto(`http://localhost:${PORT}/?theme=dark#/settings/schedule`, { waitUntil: 'load' }); await p.reload({ waitUntil: 'load' });
  await p.waitForSelector('.settings-item[data-row="cos"]');
  check('the chief of staff is under Settings, Schedule: its switch, its limit and the rest', (await p.$$('[aria-label="Chief of staff"] .settings-item')).length === 4);
  await shot('chief-settings-dark');
  const cosOn = () => /^COS=on$/m.test(readFileSync(join(T, 'config'), 'utf8'));
  await p.click('.settings-item[data-row="cos"] .settings-switch');
  check('switched off there, it is off', await until(() => !cosOn()));
  check('… and it leaves the menu', await until(async () => !(await p.$('.mainnav a[href="#/chief"]'))), await p.evaluate(async () => (await (await fetch('/api/state')).json()).cos));
  await p.click('.settings-item[data-row="cos"] .settings-switch');
  check('… and on again', await until(cosOn) && await until(async () => !!(await p.$('.mainnav a[href="#/chief"]'))));
  check('a worker\'s words never post here', execFileSync('curl', ['-s', '-o', '/dev/null', '-w', '%{http_code}', '-X', 'POST', '-H', 'content-type: application/json', '-d', '{"action":"keep","id":3}', `http://localhost:${PORT}/api/chief`], { encoding: 'utf8' }) === '403');

  const phone = await (await browser.newContext({ viewport: { width: 390, height: 800 }, colorScheme: 'light' })).newPage();
  phone.on('pageerror', e => errors.push(String(e)));
  for (const t of ['', 'commitments', 'messages', 'openings', 'setup']) {
    await phone.goto(`http://localhost:${PORT}/?theme=light#/chief/${t}`, { waitUntil: 'load' }); await phone.reload({ waitUntil: 'load' });
    await phone.waitForSelector('.chief-body');
    const w = await phone.evaluate(() => document.documentElement.scrollWidth);
    check(`nothing wider than the phone (${t || 'brief'})`, w <= 390, w);
    if (SHOTS) await phone.screenshot({ path: join(SHOTS, `chief-${t || 'brief'}-phone.png`), fullPage: true });
  }
  check('no page errors', errors.length === 0, errors);
} catch (e) { fails.push('stopped: ' + String(e).slice(0, 500)); } finally { if (browser) await browser.close(); srv.kill(); rmSync(T, { recursive: true, force: true }); }
console.log(fails.length ? fails.map(f => 'FAIL ' + f).join('\n') : `chief ui: all ${n} passed`);
process.exit(fails.length ? 1 : 0);
