import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_docket_ui.mjs — varys-eyf.6.2: the new interface's Morning docket (/v), desk and phone. Every decision in
// needs_view is a row with its kind on the tag and one primary button; a plan is approved or sent back with words, a
// question answered by one of its options, a step turned down, a finished task approved; each one settles (the row
// folds away and the count goes down) and runs the same q command as the old page's buttons. Pages load tokens.css,
// app.css uses no hex colour, the dark theme applies, and nothing is wider than a phone.
//
//   node tests/v_docket_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-docket-ui-'));
const PORT = 8841;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };
const py = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq; con = opq.db()\n${code}`], { env, encoding: 'utf8' }).trim();
const status = (id) => py(`print(con.execute("SELECT status FROM tasks WHERE id=${id}").fetchone()[0])`);

// the page CSS has no colour of its own: every colour is a token
const css = readFileSync(join(S, 'ui', 'app.css'), 'utf8');
check('app.css has no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css.replace(/\/\*[\s\S]*?\*\//g, '')), css.match(/#[0-9a-fA-F]{3,8}\b/g));

const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/v`, '-o', '/dev/null']); return true; }, 10000);
  for (const bad of ['/v/../varys-ui', '/v/%2e%2e/opq.py', '/v/app.py', '/v/fonts/../tokens.css'])
    check(`${bad} is refused`, execFileSync('curl', ['-s', '--path-as-is', '-o', '/dev/null', '-w', '%{http_code}', `http://localhost:${PORT}${bad}`], { encoding: 'utf8' }) === '404');
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`http://localhost:${PORT}/v`, { waitUntil: 'load' });
  await p.waitForSelector('.row');
  const rows = async () => p.$$eval('.row', rs => rs.map(r => ({ key: r.dataset.key, tag: r.querySelector('.tag').textContent,
    title: r.querySelector('h3').textContent, buttons: [...r.querySelectorAll('.actions button')].map(b => b.textContent),
    primary: (r.querySelector('.actions .btn.primary') || {}).textContent })));
  let rs = await rows();
  const N = rs.length;  // the sample's decisions (8 or 9: whether #11's plan is ready depends on the clock)
  check('one row per decision', N >= 8 && ['t1', 't4', 't5', 't6', 't9'].every(k => rs.some(r => r.key === k)), rs.map(r => r.key + ' ' + r.tag));
  check('every row has one primary button', rs.every(r => r.primary), rs.filter(r => !r.primary).map(r => r.key));
  check('a plan says so on its tag', rs.find(r => r.key === 't5').tag === 'Plan to approve', rs.find(r => r.key === 't5'));
  check('a production step says it goes live', rs.find(r => r.key === 't1').tag === 'Goes live');
  check('a question offers its options', ['Send the note', 'Skip it, close the task'].every(o => rs.find(r => r.key === 't4').buttons.includes(o)), rs.find(r => r.key === 't4').buttons);
  check('the band counts the decisions', (await p.textContent('.count.you b')) === String(N));
  check('the nav count is the same', (await p.textContent('.navitem[aria-current="page"] .navcount')) === String(N));
  check('tokens.css is loaded', await p.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--signal').trim().toUpperCase() === '#FFD23F'));
  check('the morning line is one sentence or two', /^[A-Z][a-z]+ things wait for you\./.test(await p.textContent('.band .line1')), await p.textContent('.band .line1'));

  // Read plan opens the task beside the board, with the plan (#35)
  await p.click('.row[data-key="t5"] button:has-text("Read plan")');
  await p.waitForSelector('.taskpane .task-plansec');
  check('Read plan shows the plan', /The plan in full/.test(await p.textContent('.taskpane .task-plansec')));
  await p.keyboard.press('Escape');
  await p.waitForSelector('.taskpane', { state: 'hidden' });

  // approve a step: the row folds away, the count goes down, q approved it
  await p.click('.row[data-key="t9"] .btn.primary');
  await until(async () => !(await p.$('.row[data-key="t9"]')));
  check('the approved step leaves the docket', !(await p.$('.row[data-key="t9"]')));
  check('q approved #9', status(9) !== 'parked', status(9));
  await until(async () => (await p.textContent('.count.you b')) === String(N - 1));
  check('the count goes down', (await p.textContent('.count.you b')) === String(N - 1), await p.textContent('.count.you b'));

  // send a plan back with words
  await p.click('.row[data-key="t5"] button:has-text("Send back")');
  await p.click('.row[data-key="t5"] .words .btn.primary');  // empty: nothing is sent
  check('Send back needs words', !!(await p.$('.row[data-key="t5"] .words')));
  await p.fill('.row[data-key="t5"] .words textarea', 'Keep the lists, just shorter.');
  await p.click('.row[data-key="t5"] .words .btn.primary');
  await until(async () => !(await p.$('.row[data-key="t5"]')));
  check('the plan sent back leaves the docket', !(await p.$('.row[data-key="t5"]')));
  check('q has the words', py(`print(any("Keep the lists, just shorter." in (e["text"] or "") for e in con.execute("SELECT text FROM events WHERE task_id=5")))`) === 'True');

  // answer a question with one of its options
  await p.click('.row[data-key="t4"] button:has-text("Wait for their review first")');
  await until(async () => !(await p.$('.row[data-key="t4"]')));
  check('the answered question leaves the docket', !(await p.$('.row[data-key="t4"]')));
  check('q has the answer', py(`print(any("Wait for their review first" in (e["text"] or "") for e in con.execute("SELECT text FROM events WHERE task_id=4")))`) === 'True');

  // skip a parked step: q decline closes it and the task waits at Done? without it (the same row, now Done?)
  await p.click('.row[data-key="t2"] button:has-text("Skip this step")');
  await until(async () => (await p.textContent('.row[data-key="t2"] .tag')) === 'Done?');
  check('the skipped step leaves its task at Done?', (await p.textContent('.row[data-key="t2"] .tag')) === 'Done?' && status(2) === 'done_check', status(2));

  // a step that reaches many people asks once more
  await p.click('.row[data-key="t1"] .btn.primary');
  await p.waitForTimeout(300);
  check('a wide step asks before it goes', !!(await p.$('.row[data-key="t1"]')) && status(1) === 'parked', status(1));
  const why1 = await p.textContent('.row[data-key="t1"] .err'); check('it says why', /reaches many people/i.test(why1), why1 + ' / ' + await p.textContent('.row[data-key="t1"] .btn.primary'));
  await p.click('.row[data-key="t1"] .btn.primary');
  await until(async () => !(await p.$('.row[data-key="t1"]')));
  check('the second press approves it', !(await p.$('.row[data-key="t1"]')));

  // a finished task at Done?
  await p.click('.row[data-key="t6"] .btn.primary');
  await until(async () => !(await p.$('.row[data-key="t6"]')));
  check('Approve done settles #6', status(6) === 'done', status(6));

  // finished while away: mark seen
  await p.click('button:has-text("Mark all seen")');
  await until(async () => !(await p.$('.line .mark.done')));
  check('Mark all seen empties the list', !(await p.$('.line .mark.done')));
  check('no page errors', errors.length === 0, errors);

  // dark, at phone width: the tokens switch, the tab bar shows, nothing is wider than the screen
  const m = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: 'dark' });
  await m.goto(`http://localhost:${PORT}/v`, { waitUntil: 'load' });
  await m.waitForSelector('.row');
  check('dark tokens apply', await m.evaluate(() => getComputedStyle(document.body).backgroundColor) === 'rgb(23, 24, 27)', await m.evaluate(() => getComputedStyle(document.body).backgroundColor));
  check('the phone has the tab bar', await m.isVisible('.tabbar'));
  check('the desk nav is hidden on the phone', !(await m.isVisible('.mainnav')));
  check('nothing is wider than the phone', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_docket_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_docket_ui');
