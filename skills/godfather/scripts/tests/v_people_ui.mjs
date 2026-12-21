import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_people_ui.mjs — the new interface's People page (/v#/people), desk and phone, on a throwaway dashboard: the four
// tabs (people, projects, decisions, docs) from /api/kb; a person's page beside the list with each fact, its source and
// day; Confirm and Forget (and Undo) on a fact change the knowledge base; a project's page; the decisions filtered by
// project; a doc opens in the reader with its Markdown turned into nodes (a script in it stays text); the search finds
// a fact's words and a doc's full text; no page errors; light and dark; nothing wider than a 390 px phone.
// Every name is made up. SHOTS=<folder> saves screenshots.
//
//   node tests/v_people_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-people-ui-'));
const PORT = 8854;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const GFE = { ...env, OPQ_ROLE: 'godfather' };
const BACK = { ...env, OPQ_ROLE: 'backoffice' };
const q = (e, ...a) => execFileSync('python3', [join(S, 'q'), ...a], { env: e, encoding: 'utf8' });
const pyq = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); sys.argv=['q-dispatch']; import opq, opq_kb, opq_docs; con=opq.db()\n${code}`],
  { env, encoding: 'utf8' }).trim();
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

// the page's CSS has no colour of its own
const css = readFileSync(join(S, 'ui', 'page-people.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
check('page-people.css has no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css), css.match(/#[0-9a-fA-F]{3,8}\b/g));
const js = readFileSync(join(S, 'ui', 'page-people.js'), 'utf8');
// other pages are built in parallel: a syntax error in one of theirs is theirs (node --check covers this one)
try { execFileSync('node', ['--check', join(S, 'ui', 'page-people.js')]); } catch (e) { check('page-people.js parses', false, String(e.stderr || e)); }
const mine = (e) => !/^SyntaxError/.test(String(e)) || /page-people/.test(e.stack || '');
check('page-people.js never sets innerHTML', !/innerHTML|insertAdjacentHTML|outerHTML/.test(js));

// the knowledge base: people, projects, tasks that name them, facts, decisions, docs
q(env, 'add', 'Sync service: retry the offline upload with backoff; ask Ayesha', '--go');   // #1
q(env, 'add', 'Attendance analysis: the November dip in Northvale for Sana', '--go');          // #2
q(env, 'add', 'Field app: the 4.2 release checklist with Bilal', '--go');                   // #3
q(env, 'drop', '3', 'done by hand');
q(GFE, 'kb', 'add', 'person', 'Ayesha Khan', '--alias', 'Ayesha', '--about', 'Field operations lead');
q(GFE, 'kb', 'add', 'person', 'Bilal Ahmed', '--alias', 'Bilal', '--about', 'Product, field app');
q(GFE, 'kb', 'add', 'person', 'Sana Malik', '--alias', 'Sana', '--about', 'Data team, warehouse');
q(GFE, 'kb', 'add', 'project', 'Sync service', '--about', 'The offline sync that field staff\' tablets use. Retries are flaky after network drops.');
q(GFE, 'kb', 'add', 'project', 'Attendance analysis', '--alias', 'Attendance', '--about', 'Monthly attendance dips by district for the programme team.');
q(GFE, 'kb', 'add', 'project', 'Field app', '--about', 'Android app for field staff; release 4.2 due 9 January.');
q(GFE, 'kb', 'note', 'Ayesha', 'Runs field operations for Northvale and Eastvale', '--source', 'chat');
q(GFE, 'kb', 'note', 'Ayesha', 'Wants attendance numbers by cluster, not by school', '--said', 'by cluster please, schools are too noisy', '--source', 'chat');
q(GFE, 'kb', 'note', 'Ayesha', 'Is on leave 26 Dec to 2 Jan', '--source', 'chat');
q({ ...env, OPQ_ROLE: 'worker', OPQ_TASK: '1' }, 'kb', 'note', 'Sync service', 'Two of three dropped uploads succeed on the second try.');
q({ ...env, OPQ_ROLE: 'worker', OPQ_TASK: '2' }, 'kb', 'now', 'Attendance', 'The November numbers are in; Northvale is down 6 points');
pyq(`opq.event(con, 1, 'approved-plan', "Operator: 'Retry with backoff, cap it at five tries.' Retry sync with backoff, capped at five tries", 'godfather')
opq.event(con, 2, 'approved-plan', "Operator: 'Count a day as attended at 60% present.' Count a school day as attended at 60% present", 'godfather')
print(opq_kb.tick(con))`);
const SRC = join(T, 'src'); mkdirSync(SRC);
writeFileSync(join(SRC, 'retry.md'), '# Sync retry design note\n\n## Why\n\nUploads drop when the tablet loses the network. The **backoff** doubles each time.\n\n'
  + '- First try at once\n- Then 2, 4, 8 and 16 seconds\n\n| Try | Wait |\n|---|---|\n| 1 | 0 |\n| 2 | 2 |\n\n<script>window.__pwned = 1</script>\n\n'
  + 'See [the tracker](https://example.com/tracker) and [a trap](javascript:alert(1)).\n');
q(GFE, 'doc', 'add', join(SRC, 'retry.md'), '--about', 'Sync service', '--by', 'Bilal Ahmed', '--task', '1');   // doc 1
writeFileSync(join(SRC, 'attendance.csv'), 'District,Attendance\nNorthvale,71\nEastvale,78\n');
q(GFE, 'doc', 'add', join(SRC, 'attendance.csv'), '--title', 'Attendance by district, Nov', '--about', 'Attendance', '--by', 'Sana Malik');  // doc 2
q(GFE, 'doc', 'add', 'https://acme-team.slack.com/files/U0FAKE1/F0FAKE2/board-pack.pdf', '--by', 'Bilal Ahmed');  // doc 3
q(BACK, 'doc', 'fail', '3', 'the Slack tool returned no file content');
const factId = (text) => pyq(`print(con.execute("SELECT id FROM kb_facts WHERE text=?", (${JSON.stringify(text)},)).fetchone()[0])`);
const fact = (id) => pyq(`r = con.execute("SELECT confirmed, forgotten FROM kb_facts WHERE id=${id}").fetchone(); print(r[0], r[1])`);
const LEAVE = factId('Is on leave 26 Dec to 2 Jan');

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  const kb = JSON.parse(execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/kb`], { encoding: 'utf8' }));
  check('the sample has people, projects, decisions and docs', kb.counts.person === 3 && kb.counts.project === 3 && kb.counts.decision >= 1 && kb.counts.doc === 3, kb.counts);

  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark' });
  const p = await ctx.newPage();
  p.setDefaultTimeout(8000);
  const errors = []; p.on('pageerror', e => { if (mine(e)) errors.push(String(e)); });
  await p.goto(`http://localhost:${PORT}/v?theme=dark#/people`, { waitUntil: 'load' });
  await p.waitForSelector('.people-row');

  // people: the list, the first person beside it
  const rows = await p.$$eval('.people-row .nm', els => els.map(e => e.textContent));
  check('People lists everyone', ['Ayesha Khan', 'Bilal Ahmed', 'Sana Malik'].every(n => rows.includes(n)), rows);
  check('the People nav item is current', (await p.textContent('.navitem[aria-current="page"]')).includes('People'));
  check('the tabs count from /api/kb', (await p.$$eval('.people-tab .n', els => els.map(e => e.textContent))).join(',') === `3,3,${kb.counts.decision},3`,
    await p.$$eval('.people-tab .n', els => els.map(e => e.textContent)));
  await p.waitForSelector('.people-first .people-ph h2');
  check('the first person shows beside the list', (await p.textContent('.people-first .people-ph h2')) === rows[0], await p.textContent('.people-first .people-ph h2'));

  // Ayesha's page: facts with their source, tasks
  await p.click('.people-row:has-text("Ayesha Khan")');
  await until(async () => (await p.evaluate(() => location.hash)) === '#/people/page/ayesha-khan');
  await p.waitForSelector('.people-detail:not(.people-first) .people-fact');
  const facts = await p.$$eval('.people-fact', els => els.map(e => e.innerText));
  check('Ayesha\'s facts show', facts.length === 3 && facts.some(t => /Is on leave 26 Dec/.test(t)), facts);
  check('a fact says where it came from', facts.every(t => /from /.test(t)), facts);
  check('your own words show apart', facts.some(t => /by cluster please/.test(t)), facts);
  check('the list stays beside her, her row current', (await p.getAttribute('.people-row[data-slug="ayesha-khan"]', 'aria-current')) === 'true');
  check('her tasks are listed', /#1/.test(await p.textContent('.people-detail')), await p.textContent('.people-detail'));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'desk-people-dark.png') });

  // Confirm writes to the knowledge base
  await p.click(`.people-fact[data-fact="${LEAVE}"] button:has-text("Confirm")`);
  await until(() => fact(LEAVE) === '1 0');
  check('Confirm marks the fact in the KB', fact(LEAVE) === '1 0', fact(LEAVE));
  await until(async () => /You confirmed/.test(await p.textContent(`.people-fact[data-fact="${LEAVE}"]`)));
  check('… and the page says so', /You confirmed/.test(await p.textContent(`.people-fact[data-fact="${LEAVE}"]`)));
  // Forget, then Undo
  await p.click(`.people-fact[data-fact="${LEAVE}"] button:has-text("Forget")`);
  await until(() => fact(LEAVE) === '1 1');
  check('Forget hides the fact in the KB', fact(LEAVE) === '1 1', fact(LEAVE));
  await p.click(`.people-fact[data-fact="${LEAVE}"] button:has-text("Undo")`);
  await until(() => fact(LEAVE) === '1 0');
  check('Undo brings it back', fact(LEAVE) === '1 0', fact(LEAVE));

  // projects
  await p.click('.people-tab[data-key="projects"]');
  await p.waitForSelector('.people-proj');
  const projs = await p.$$eval('.people-proj', els => els.map(e => e.innerText));
  check('Projects lists the three', projs.length === 3 && projs.some(t => /Sync service/.test(t) && /offline sync/.test(t)), projs);
  check('a project names its task and state', projs.some(t => /#1/.test(t)), projs);
  check('a project with nothing open says so', projs.some(t => /Field app/.test(t) && /Nothing open/.test(t)), projs);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'desk-projects-dark.png') });
  await p.click('.people-proj:has-text("Attendance analysis")');
  await p.waitForSelector('.people-detail .people-now');
  check('a project\'s page shows its state', /Northvale is down 6 points/.test(await p.textContent('.people-now')));
  check('… under the Projects tab', (await p.getAttribute('.people-tab[data-key="projects"]', 'aria-current')) === 'page');

  // decisions
  await p.click('.people-tab[data-key="decisions"]');
  await p.waitForSelector('.people-decs .people-dec');
  const decs = await p.$$eval('.people-decs .people-dec', els => els.map(e => e.innerText));
  check('Decisions lists what you decided', decs.length >= 1 && decs.some(t => /60% present|five tries/i.test(t)), decs);
  if (await p.$('.people-chip:has-text("Sync service")')) {
    await p.click('.people-chip:has-text("Sync service")');
    const only = await p.$$eval('.people-decs .people-dec', els => els.map(e => e.innerText));
    check('a project chip filters the decisions', only.length >= 1 && only.length < decs.length && only.every(t => !/60%/.test(t)), only);
    await p.click('.people-chip:has-text("All")');
  }
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'desk-decisions-dark.png') });

  // docs
  await p.click('.people-tab[data-key="docs"]');
  await p.waitForSelector('.people-docrow');
  const docs = await p.$$eval('.people-docrow', els => els.map(e => e.innerText));
  check('Docs lists the three', docs.length === 3, docs);
  check('a doc names its project', docs.some(t => /Sync retry design note/.test(t) && /Sync service/.test(t)), docs);
  check('a failed doc says so', docs.some(t => /Couldn't fetch/.test(t)), docs);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'desk-docs-dark.png') });
  await p.click('.people-docrow:has-text("Sync retry design note")');
  await p.waitForSelector('.people-md');
  check('the reader renders the Markdown as nodes', !!(await p.$('.people-md table td')) && !!(await p.$('.people-md li')) && !!(await p.$('.people-md strong')));
  check('a script in a doc stays text', !(await p.$('.people-md script')) && !(await p.evaluate(() => window.__pwned)));
  check('an http link is a link, a javascript: one is not', !!(await p.$('.people-md a[href="https://example.com/tracker"]')) && !(await p.$('.people-md a[href^="javascript"]')));
  // Fetch again: POST /api/docs/<n>/refresh with the token
  const refreshed = p.waitForResponse(r => /\/api\/docs\/1\/refresh$/.test(r.url()));
  await p.click('button:has-text("Fetch again")');
  check('Fetch again posts with the token', (await refreshed).status() === 200);

  // search: a fact's words, then a doc's full text
  await p.goto(`http://localhost:${PORT}/v?theme=dark#/people`, { waitUntil: 'load' });
  await p.waitForSelector('.people-row');
  await p.fill('.people-find', 'Eastvale');
  await until(async () => (await p.$$('.people-row')).length === 1);
  check('search finds a person by a fact', (await p.$$eval('.people-row .nm', els => els.map(e => e.textContent))).join() === 'Ayesha Khan',
    await p.$$eval('.people-row .nm', els => els.map(e => e.textContent)));
  await p.fill('.people-find', 'doubles each time');
  await until(async () => (await p.textContent('.people-tab[data-key="docs"] .n')) === '1');
  check('search counts a doc by its text', (await p.textContent('.people-tab[data-key="docs"] .n')) === '1', await p.textContent('.people-tab[data-key="docs"] .n'));
  await p.click('.people-tab[data-key="docs"]');
  await p.waitForSelector('.people-docrow');
  check('… and lists it with a snippet', /doubles each time/.test(await p.textContent('.people-docrow')), await p.textContent('.people-docrow'));
  await p.click('.people-docrow');
  await p.waitForSelector('.people-md mark');
  check('the reader marks the words', /doubles/i.test(await p.textContent('.people-md mark')));
  await p.fill('.people-find', '');

  check('no page errors', errors.length === 0, errors);

  // light at the desk
  if (SHOTS) {
    const l = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await l.goto(`http://localhost:${PORT}/v?theme=light#/people/page/ayesha-khan`, { waitUntil: 'load' });
    await l.waitForSelector('.people-fact');
    await l.screenshot({ path: join(SHOTS, 'desk-people-light.png') });
    await l.goto(`http://localhost:${PORT}/v?theme=light#/people/docs`, { waitUntil: 'load' });
    await l.waitForSelector('.people-docrow');
    await l.screenshot({ path: join(SHOTS, 'desk-docs-light.png') });
    await l.close();
  }

  // the phone: dark, the list alone, a page alone, nothing wider than the screen
  const m = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const merr = []; m.on('pageerror', e => { if (mine(e)) merr.push(String(e)); });
  await m.goto(`http://localhost:${PORT}/v?theme=dark#/people`, { waitUntil: 'load' });
  await m.waitForSelector('.people-row');
  await m.waitForTimeout(400);
  check('dark tokens apply', await m.evaluate(() => getComputedStyle(document.body).backgroundColor) === 'rgb(23, 24, 27)');
  check('the phone shows the list, not the first person', await m.isVisible('.people-row') && !(await m.isVisible('.people-first')));
  const wide = async () => m.evaluate(() => document.documentElement.scrollWidth);
  check('people: nothing wider than the phone', (await wide()) <= 390, await wide());
  if (SHOTS) await m.screenshot({ path: join(SHOTS, 'phone-people-dark.png') });
  await m.click('.people-row:has-text("Ayesha Khan")');
  await m.waitForSelector('.people-fact');
  check('a person\'s page alone on the phone', !(await m.isVisible('.people-list')) && await m.isVisible('.people-back'));
  check('person: nothing wider than the phone', (await wide()) <= 390, await wide());
  if (SHOTS) await m.screenshot({ path: join(SHOTS, 'phone-person-dark.png'), fullPage: true });
  for (const tab of ['projects', 'decisions', 'docs', 'docs/' + (kb.docs.find(d => d.id === 1) || {}).slug]) {
    await m.goto(`http://localhost:${PORT}/v?theme=dark#/people/${tab}`, { waitUntil: 'load' });
    await m.waitForSelector(tab.startsWith('docs/') ? '.people-md' : '.people-body > *');
    await m.waitForTimeout(300);
    check(`${tab}: nothing wider than the phone`, (await wide()) <= 390, await wide());
    if (SHOTS) await m.screenshot({ path: join(SHOTS, `phone-${tab.split('/')[0]}${tab.includes('/') ? '-reader' : ''}-dark.png`), fullPage: true });
  }
  check('no page errors on the phone', merr.length === 0, merr);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_people_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_people_ui');
