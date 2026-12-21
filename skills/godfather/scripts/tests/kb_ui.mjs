import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// kb_ui.mjs — #69 Phase 2 on a throwaway dashboard: the People page (a button beside Schedules on the classic view, in
// /3d's tools, or /#people/<slug>) lists people, projects and decisions from the knowledge base; a person's page shows
// each fact with who, when and its source, the operator's words apart, "not confirmed" and "stale?"; Forget hides a
// fact from the page, Varys's snapshot and the briefs; Confirm marks it; a task's window has a "Who and what" row;
// light and dark at 1100 px and a phone at 390 px; nothing from it reaches /api/state (the lock screen's source).
// Every name is made up. SHOTS=<folder> also saves screenshots.
//
//   node tests/kb_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'kb-ui-'));
const PORT = 8801;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const GFE = { ...env, OPQ_ROLE: 'godfather' };
const q = (e, ...a) => execFileSync('python3', [join(S, 'q'), ...a], { env: e, encoding: 'utf8' });
const pyq = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); sys.argv=['q-dispatch']; import opq, opq_kb; con=opq.db()\n${code}`],
  { env, encoding: 'utf8' }).trim();
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

// the queue: two tasks naming the region and its contact, a decision, a page per person and project
q(env, 'add', 'North Valley: finalize the region; tell Sana the date', '--go');  // #1
q(env, 'add', 'Billing screens: the step counter for Omar', '--go');     // #2
q(env, 'drop', '2', 'done by hand');                                  // Omar's only task is over: Sana ranks first
q(GFE, 'kb', 'add', 'person', 'Sana Ilyas', '--alias', 'Sana', '--about', 'Point of contact, North Valley · Hillside Trust');
q(GFE, 'kb', 'add', 'person', 'Omar Farooq', '--alias', 'Omar', '--about', 'Billing product owner; tests on sandbox');
q(GFE, 'kb', 'add', 'project', 'North Valley rollout', '--alias', 'North Valley', '--alias', 'NV', '--about', 'The region on the partner\'s number');
q({ ...env, OPQ_ROLE: 'planner', OPQ_TASK: '41' }, 'kb', 'note', 'Sana', 'Point of contact for the region since 29 Oct; takes over from the earlier coordinator.',
  '--source', '/srv/work/41/HANDOFF.md');
q(GFE, 'kb', 'note', 'Sana', 'The operator wants her told once the prod check is green', '--said', 'once done, we figure out how to inform her', '--source', 'chat');
q(GFE, 'kb', 'note', 'Sana', 'Prefers one message with the date and what changes for teachers', '--source', 'chat');
q({ ...env, OPQ_ROLE: 'worker', OPQ_TASK: '1' }, 'kb', 'note', 'NV', 'Three gaps block go-live: sign-up, billing, reports.');
q({ ...env, OPQ_ROLE: 'worker', OPQ_TASK: '1' }, 'kb', 'now', 'NV', '3 gaps block go-live; 2 running');
pyq(`f = opq_kb.note(con, 'Omar Farooq', 'Was on leave in early October', who='godfather', source='chat')
con.execute('UPDATE kb_facts SET at=? WHERE id=?', (opq.now() - 40 * 86400, f['id']))
opq.event(con, 1, 'approved-plan', "Operator 9 Nov ~12:40: 'Lets continue?' Old number: point people to the new one, behind an off switch.", 'godfather')
print(opq_kb.tick(con))`);
const SECRET_FACT = 'Prefers one message with the date and what changes for teachers';
const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1100, height: 900 }, colorScheme: 'light' });
  const p = await ctx.newPage();
  p.setDefaultTimeout(8000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  p.on('dialog', d => d.accept());
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p.waitForTimeout(1200);

  // the button, beside Schedules
  const nav = await p.$$eval('header nav > *', els => els.map(e => e.id || e.textContent.trim()));
  check('People sits right after Schedules in the header', nav.indexOf('people-btn') === nav.indexOf('schedules-btn') + 1, nav);
  await p.click('#people-btn');
  await p.waitForSelector('#kb-page[open]');
  check('the page says what it holds', await until(async () => /2 people · 1 project · \d+ decision/.test(await p.textContent('#kb-page .kb-hd'))), await p.textContent('#kb-page .kb-hd'));
  const people = await p.$$eval('#kb-page .kb-item', els => els.map(e => e.innerText));
  check('People lists both, the one with a live task first', people.length === 2 && /Sana Ilyas/.test(people[0]), people);
  check('… a stale fact is flagged on the list', people.some(t => /Omar Farooq/.test(t) && /stale\?/.test(t)), people);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'kb-list-light.png') });

  // a person's page
  await p.click('#kb-page .kb-item[data-slug="sana-ilyas"]');
  await p.waitForSelector('#kb-page .kb-main h2');
  check('the address follows the page', await until(async () => (await p.evaluate(() => location.hash)) === '#people/sana-ilyas'), await p.evaluate(() => location.hash));
  const main = await p.textContent('#kb-page .kb-main');
  check('a person\'s page: name and one line', /Sana Ilyas/.test(main) && /Point of contact, North Valley/.test(main), main.slice(0, 300));
  check('… each fact with who and when', /planner #41/.test(main) && /Varys/.test(main), main);
  check('… its source (the hand-off file)', /HANDOFF\.md/.test(main), main);
  check('… the operator\'s words apart', await p.$$eval('#kb-page .kb-said', els => els.some(e => /once done, we figure out how to inform her/.test(e.textContent) && /the operator/.test(e.textContent))));
  check('… a fact from chat says not confirmed', /not confirmed/.test(main), main);
  check('… the tasks that mention them', /#1 North Valley: finalize/.test(main), main);
  check('… the related project', await p.$$eval('#kb-page .kb-main .kb-links button', els => els.some(e => /North Valley rollout/.test(e.textContent))));
  check('… the decisions of their tasks', /Lets continue\?/.test(main), main);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'kb-person-light.png') });

  // Confirm, Forget
  const fid = pyq(`print(con.execute("SELECT id FROM kb_facts WHERE text LIKE 'Prefers one message%'").fetchone()[0])`);
  const cid = pyq(`print(con.execute("SELECT id FROM kb_facts WHERE text LIKE 'The operator wants her told%'").fetchone()[0])`);
  await p.click(`#kb-page .kb-fact[data-fact="${cid}"] button:has-text("Confirm")`);
  check('Confirm marks it', await until(() => pyq(`print(con.execute('SELECT confirmed FROM kb_facts WHERE id=${cid}').fetchone()[0])`) === '1'));
  check('… and the page says so', await until(async () => /confirmed/.test(await p.textContent(`#kb-page .kb-fact[data-fact="${cid}"]`))));
  await p.click(`#kb-page .kb-fact[data-fact="${fid}"] button:has-text("Forget")`);
  check('Forget hides it in the queue', await until(() => pyq(`print(con.execute('SELECT forgotten FROM kb_facts WHERE id=${fid}').fetchone()[0])`) === '1'));
  check('… from the page', await until(async () => !(await p.textContent('#kb-page .kb-main')).includes(SECRET_FACT) && /1 forgotten fact is hidden/.test(await p.textContent('#kb-page .kb-main'))));
  check('… from Varys\'s snapshot', !q(env, 'snapshot').includes(SECRET_FACT));
  const brief = pyq(`from importlib.machinery import SourceFileLoader
qd = SourceFileLoader('qd', ${JSON.stringify(join(S, 'q-dispatch'))}).load_module()
print(qd.fill('worker-brief.md', opq.get_task(con, 1), con))`);
  check('… and from the briefs (which still carry the contact)', !brief.includes(SECRET_FACT) && /Sana Ilyas/.test(brief) && /WHAT GODFATHER KNOWS/.test(brief), brief.slice(0, 600));

  // the search finds facts, the other tabs
  await p.fill('#kb-page .kb-find', 'prod check');
  check('the search finds a page by its facts', await until(async () => { const t = await p.$$eval('#kb-page .kb-item', els => els.map(e => e.dataset.slug)); return t.length === 1 && t[0] === 'sana-ilyas'; }));
  await p.fill('#kb-page .kb-find', '');
  await p.click('#kb-page .kb-tabs button[data-tab="projects"]');
  check('Projects: the state line', await until(async () => /3 gaps block go-live/.test(await p.textContent('#kb-page .kb-list'))));
  await p.click('#kb-page .kb-item[data-slug="north-valley-rollout"]');
  check('a project\'s page: State, its people', await until(async () => { const t = await p.textContent('#kb-page .kb-main'); return /State/.test(t) && /3 gaps block go-live/.test(t) && /Sana Ilyas/.test(t); }));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'kb-project-light.png') });
  await p.click('#kb-page .kb-tabs button[data-tab="decisions"]');
  check('Decisions: the operator\'s words', await until(async () => /Lets continue\?/.test(await p.textContent('#kb-page .kb-list'))));

  // dark
  await p.click('#kb-page .kb-tabs button[data-tab="people"]');
  await p.click('#kb-page .kb-item[data-slug="sana-ilyas"]');
  await p.emulateMedia({ colorScheme: 'dark' }); await p.waitForTimeout(300);
  const lum = await p.evaluate(() => {
    const L = (c) => { const m = c.match(/[\d.]+/g).map(Number); const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(m[0]) + .7152 * f(m[1]) + .0722 * f(m[2]); };
    const d = document.getElementById('kb-page'), cs = getComputedStyle(d), t = getComputedStyle(d.querySelector('.kb-fact .t'));
    const bg = L(cs.backgroundColor), ink = L(t.color);
    return { bg, ink, ratio: (Math.max(bg, ink) + .05) / (Math.min(bg, ink) + .05) };
  });
  check('dark: a dark page with light text, readable', lum.bg < .1 && lum.ink > .5 && lum.ratio >= 4.5, lum);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'kb-person-dark.png') });
  await p.emulateMedia({ colorScheme: 'light' });
  await p.click('#kb-page .kb-hd button:has-text("Close")');

  // the task pane (#64): who and what
  await p.evaluate(() => openTask(1)); await p.waitForSelector('dialog.task-pane[open] .kb-who');
  const who = await p.textContent('.task-pane .kb-who');
  check('a task\'s window: Who and what', /Who and what/.test(who) && /North Valley rollout/.test(who) && /Sana Ilyas/.test(who) && /1 decision/.test(who), who);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'kb-task-who.png') });
  await p.click('.task-pane .kb-who button:has-text("Sana Ilyas")');
  check('… a chip opens that page', await until(async () => (await p.evaluate(() => location.hash)) === '#people/sana-ilyas' && /Point of contact/.test(await p.textContent('#kb-page .kb-main'))));
  await p.click('#kb-page .kb-main .kb-links button:has-text("#1 ")');
  check('… and its task chips open the task pane', await until(async () => !(await p.evaluate(() => document.getElementById('kb-page').open)) && await p.evaluate(() => GF.taskPaneOpen())));
  await p.evaluate(() => document.querySelector('dialog.task-pane').close());

  // nothing from it on the lock screen's source
  const st = execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`], { encoding: 'utf8' });
  check('/api/state carries no knowledge base facts (the lock screen reads it)', !/Point of contact|HANDOFF|Three gaps|inform her|Prefers one message/.test(st),
    (st.match(/.{60}(Point of contact|HANDOFF|Three gaps|inform her|Prefers one message).{60}/) || [])[0]);

  // a deep link, and /3d
  const p2 = await ctx.newPage(); p2.on('pageerror', e => errors.push(String(e)));
  await p2.goto(`http://localhost:${PORT}/text#people/north-valley-rollout`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  check('/#people/<slug> opens at that page', await until(async () => /3 gaps block go-live/.test(await p2.textContent('#kb-page .kb-main'))), null);
  await p2.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p2.waitForTimeout(800);
  await p2.click('#people-btn');
  check('/3d: People in its tools', await until(async () => p2.evaluate(() => !!document.querySelector('#kb-page[open]'))));
  await p2.close();

  // a phone, 390 px
  const ph = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  ph.on('pageerror', e => errors.push(String(e)));
  await ph.goto(`http://localhost:${PORT}/text#people`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await ph.waitForSelector('#kb-page[open] .kb-item');
  const over = await ph.evaluate(() => { const d = document.getElementById('kb-page'); return [d.scrollWidth - d.clientWidth, document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth]; });
  check('phone: the list fits', over[0] <= 1 && over[1] <= 1, over);
  await ph.click('#kb-page .kb-tabs button[data-tab="decisions"]');
  if (SHOTS) await ph.screenshot({ path: join(SHOTS, 'kb-phone-decisions.png') });
  await ph.click('#kb-page .kb-tabs button[data-tab="people"]');
  await ph.click('#kb-page .kb-item[data-slug="sana-ilyas"]');
  check('phone: a tap opens the page in place of the list', await until(async () => ph.evaluate(() => getComputedStyle(document.querySelector('#kb-page .kb-side')).display === 'none'
    && getComputedStyle(document.querySelector('#kb-page .kb-main')).display !== 'none')));
  const over2 = await ph.evaluate(() => { const m = document.querySelector('#kb-page .kb-main'); return m.scrollWidth - m.clientWidth; });
  check('phone: the page fits', over2 <= 1, over2);
  if (SHOTS) await ph.screenshot({ path: join(SHOTS, 'kb-phone-person.png') });
  await ph.click('#kb-page .kb-back');
  check('phone: back to the list', await until(async () => ph.evaluate(() => getComputedStyle(document.querySelector('#kb-page .kb-side')).display !== 'none')));
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('kb ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('kb ui ok (People beside Schedules and in /3d; lists, a person, a project, decisions; Confirm, Forget out of page, snapshot and briefs; search; Who and what; dark; phone; nothing in /api/state)');
