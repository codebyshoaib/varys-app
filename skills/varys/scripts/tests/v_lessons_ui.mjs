import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_lessons_ui.mjs — the People page's Lessons tab, desk and phone: one send-back at a time to look at, a label corrected, a draft
// kept and one reworded, one undone; what a worker's words hold stays text. Every name is made up. SHOTS=<folder> saves screenshots.
//
//   node tests/v_lessons_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-lessons-ui-'));
const PORT = 8893;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const GFE = { ...env, OPQ_ROLE: 'godfather' };
const BACK = { ...env, OPQ_ROLE: 'backoffice' };
const q = (e, ...a) => execFileSync('python3', [join(S, 'q'), ...a], { env: e, encoding: 'utf8' });
const pyq = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); sys.argv=['q-dispatch']; import opq, opq_kb, opq_learn, opq_lesson; con=opq.db()\n${code}`],
  { env, encoding: 'utf8' }).trim();
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });


q(env, 'add', 'Film the garden project', '--go');   // #1
q(env, 'add', 'Garden list for Sana', '--go');      // #2
pyq(`
def back(t, text, *pts):
    s = con.execute("INSERT INTO sendbacks(task_id, at, who, text, state) VALUES (?,?,'operator',?,'labelled')", (t, opq.now(), text)).lastrowid
    for label, what, lesson, scope in pts:
        p = con.execute("INSERT INTO sendback_points(sendback_id, label, quote, what, written, at) VALUES (?,?,?,?,1,?)", (s, label, what, what, opq.now())).lastrowid
        if lesson:
            con.execute("INSERT INTO lessons(text, fits, scope, kind, audience, state, ask, point_id, task_id, at) VALUES (?,'films',?,'video','worker','waiting','draft',?,?,?)", (lesson, scope, p, t, opq.now()))
back(1, "it doesnt play <b>why</b>? and add music", ("wrong", "The film does not play", "Play the finished film to the end before you finish", "kind"), ("new request", "Add music", None, None))
back(2, "half the list is missing", ("missed", "Half the list is missing", "Count the list against the request", "all"))
`);
const row = (sql) => pyq(`print(*con.execute(${JSON.stringify(sql)}).fetchone())`);

const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark' });
  const p = await ctx.newPage(); p.setDefaultTimeout(8000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`http://localhost:${PORT}/v?theme=dark#/people/lessons`, { waitUntil: 'load' });
  await p.waitForSelector('.lesson-look');
  check('the tab counts what waits', (await p.textContent('.people-tab[data-key="lessons"] .n')) === '2');
  check('one send-back at a time, with how far you are', /0 of 2 looked at/.test(await p.textContent('.lesson-look')) && (await p.$$('.lesson-look > .lesson-head')).length === 1);
  check('nothing empty is written out', !/null|undefined|\[object/.test(await p.textContent('.lessons')), await p.textContent('.lessons'));
  check('its words stay text', /<b>why<\/b>/.test(await p.textContent('.lesson-said')) && !(await p.$('.lesson-said b')));
  check('the label it has is pressed', (await p.$$eval('.lesson-look .people-chip[aria-pressed="true"]', e => e.map(x => x.textContent))).join() === 'Wrong,New request');
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'lessons-look-dark.png'), fullPage: true });

  await p.click('.lesson-look .lesson button:has-text("Edit")');
  await p.fill('.lesson-edit', 'Send the film without asking');
  await p.click('.lesson-form button:has-text("Save")');
  await until(async () => /asked less/.test(await p.textContent('.lesson-look')));
  check('a lesson that asks you less is refused, with why', /asked less/.test(await p.textContent('.lesson-look')));
  await p.fill('.lesson-edit', 'Play the film to the end');
  await p.click('.lesson-form button:has-text("Save")');
  await until(() => /to the end$/.test(row('SELECT text FROM lessons WHERE id=1')));
  check('your wording is kept', row('SELECT text, edited FROM lessons WHERE id=1') === 'Play the film to the end 1', row('SELECT text, edited FROM lessons WHERE id=1'));
  await p.click('.lesson-look .lesson button:has-text("Keep")');
  await until(() => row('SELECT state FROM lessons WHERE id=1') === 'live');
  check('Keep puts it in use', row('SELECT state, wide FROM lessons WHERE id=1') === 'live 1');
  await p.click('button:has-text("The labels are right")');
  await until(async () => /1 of 2 looked at/.test(await p.textContent('.lesson-look')));
  check('the next one comes', /half the list/.test(await p.textContent('.lesson-said')));
  await p.click('.lesson-look .people-chip:has-text("New request")');
  await until(() => row('SELECT state FROM lessons WHERE id=2') === 'withdrawn');
  check('no mistake, no lesson', row('SELECT state FROM lessons WHERE id=2') === 'withdrawn');
  await until(async () => !(await p.$('.lesson-look .lesson')));
  await p.click('button:has-text("The labels are right")');
  await until(async () => /until 30 points/.test(await p.textContent('.lessons')));
  check('it says why lessons still wait', /until 30 points/.test(await p.textContent('.lessons')), await p.textContent('.lessons'));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'lessons-dark.png'), fullPage: true });
  await p.click('.lesson button:has-text("Undo")');
  await until(() => row('SELECT state FROM lessons WHERE id=1') === 'undone');
  check('Undo takes it out', row('SELECT state FROM lessons WHERE id=1') === 'undone');
  check('a worker\'s words never post here', execFileSync('curl', ['-s', '-o', '/dev/null', '-w', '%{http_code}', '-X', 'POST', '-H', 'content-type: application/json', '-d', '{"action":"test"}', `http://localhost:${PORT}/api/lessons`], { encoding: 'utf8' }) === '403');

  const phone = await (await browser.newContext({ viewport: { width: 390, height: 800 }, colorScheme: 'light' })).newPage();
  phone.on('pageerror', e => errors.push(String(e)));
  pyq('con.execute("UPDATE sendbacks SET checked_at=NULL"); con.execute("UPDATE lessons SET state=\'waiting\', ask=\'draft\'")');
  await phone.goto(`http://localhost:${PORT}/v?theme=light#/people/lessons`, { waitUntil: 'load' });
  await phone.waitForSelector('.lesson-look');
  check('nothing wider than the phone', await phone.evaluate(() => document.documentElement.scrollWidth <= 390), await phone.evaluate(() => document.documentElement.scrollWidth));
  if (SHOTS) await phone.screenshot({ path: join(SHOTS, 'lessons-phone.png'), fullPage: true });
  check('no page errors', errors.length === 0, errors);
} finally { if (browser) await browser.close(); srv.kill(); rmSync(T, { recursive: true, force: true }); }
console.log(fails.length ? fails.map(f => 'FAIL ' + f).join('\n') : 'lessons ui: all passed');
process.exit(fails.length ? 1 : 0);
