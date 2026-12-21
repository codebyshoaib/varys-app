import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// docs_ui.mjs — #91 on a throwaway dashboard: the People page gets a Docs tab (between Projects and Decisions) listing
// the document library (/api/kb's docs): each doc's kind, who shared it, what it's about; one being fetched by the back
// office and one that couldn't be; filters by source; a full-text search (/api/docs/search) with the matches marked in
// the reader; the reader renders the doc's text with the dashboard's Markdown, links its pages and tasks, and has Fetch
// again (POST /api/docs/<n>/refresh, with the token) and Copy path; /#people/docs/<slug> opens at a doc; a phone at
// 390 px shows the list and the reader as two screens; nothing from it reaches /api/state. Every name is made up.
// SHOTS=<folder> also saves screenshots.
//
//   node tests/docs_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'docs-ui-'));
const PORT = 8803;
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

// the queue: a task naming the project, its page, four docs (one fetching, one that failed)
q(env, 'add', 'Hillside rollout: the term calendar for the mentors', '--go');  // #1
q(GFE, 'kb', 'add', 'project', 'Hillside rollout', '--alias', 'Hillside', '--about', 'The region on the partner\'s number');
const SRC = join(T, 'src'); mkdirSync(SRC);
const GUIDE = join(SRC, 'guideline.md');
writeFileSync(GUIDE, '# New session 2027: guideline\n\n## 1. Dates\n\nClasses begin on Monday 3 August. The registration window opens 20 July and closes 31 July.\n\n'
  + '## 2. Before the first day\n\n- Heads confirm sections by 24 July\n- New teachers finish two short modules\n\n## 3. Timetable\n\n| Period | Minutes |\n|---|---|\n| 1 | 40 |\n'
  + Array.from({ length: 40 }, (_, i) => `\nParagraph ${i + 1}: more about the session plan, the mentors and the schools of the region.`).join('\n') + '\n');
q(GFE, 'doc', 'add', GUIDE, '--about', 'Hillside', '--by', 'Maya Karim', '--task', '1');            // doc 1
writeFileSync(join(SRC, 'rubric.csv'), 'Indicator,Weight\nQuestioning,3\nFeedback,2\n');
q(GFE, 'doc', 'add', join(SRC, 'rubric.csv'), '--title', 'Mentor review rubric', '--by', 'Sara Tariq');  // doc 2
q(GFE, 'doc', 'add', 'https://claude.ai/artifact/fakeRELEASE01', '--title', 'Release checklist');      // doc 3: fetching
q(GFE, 'doc', 'add', 'https://acme-team.slack.com/files/U0FAKE1/F0FAKE2/term-calendar.pdf', '--by', 'Bilal Shah');  // doc 4
q(BACK, 'doc', 'fail', '4', 'the Slack tool returned no file content');
const SLUG = pyq(`print(con.execute("SELECT slug FROM docs WHERE id=1").fetchone()[0])`);
const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  // the API
  const api = JSON.parse(execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/kb`], { encoding: 'utf8' }));
  check('/api/kb: docs and counts.doc, never the text', api.counts.doc === 4 && api.docs.length === 4 && !JSON.stringify(api.docs).includes('registration window'), api.counts);
  const one = JSON.parse(execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/docs/1`], { encoding: 'utf8' }));
  check('/api/docs/<n>: the text, without its header', /registration window opens/.test(one.text) && !one.text.startsWith('---') && one.title === 'New session 2027: guideline', one.title);
  const bySlug = JSON.parse(execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/docs/${SLUG}`], { encoding: 'utf8' }));
  check('… or by its slug', bySlug.id === 1);
  const sr = JSON.parse(execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/docs/search?q=registration%20window`], { encoding: 'utf8' }));
  check('/api/docs/search: the doc with a snippet', sr.results.length === 1 && /registration window/.test(sr.results[0].snippet), sr);
  const noTok = execFileSync('curl', ['-s', '-o', '/dev/null', '-w', '%{http_code}', '-X', 'POST', `http://localhost:${PORT}/api/docs/1/refresh`], { encoding: 'utf8' });
  check('POST /api/docs/<n>/refresh needs the token', noTok === '403', noTok);
  const st = execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`], { encoding: 'utf8' });
  check('/api/state carries nothing from the library (the lock screen reads it)', !/registration window|New session 2027|Mentor review rubric|Release checklist/.test(st),
    (st.match(/.{80}(registration window|New session 2027|Mentor review rubric|Release checklist).{40}/) || [])[0]);

  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1100, height: 900 }, colorScheme: 'light' });
  const p = await ctx.newPage();
  p.setDefaultTimeout(8000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p.waitForTimeout(1000);
  await p.click('#people-btn');
  await p.waitForSelector('#kb-page[open]');
  const tabs = await p.$$eval('#kb-page .kb-tabs button', els => els.map(e => e.dataset.tab + ':' + e.textContent.trim()));
  check('a Docs tab between Projects and Decisions, with its count', tabs.map(t => t.split(':')[0]).join(' ') === 'people projects docs decisions' && tabs[2] === 'docs:Docs4', tabs);
  check('the heading counts the docs', /1 project · 4 docs · \d+ decision/.test(await p.textContent('#kb-page .kb-hd')), await p.textContent('#kb-page .kb-hd'));
  await p.click('#kb-page .kb-tabs button[data-tab="docs"]');
  check('the address says Docs', await until(async () => (await p.evaluate(() => location.hash)) === '#people/docs'));
  const list = await p.$$eval('#kb-page .kb-item', els => els.map(e => e.innerText.replace(/\s+/g, ' ')));
  check('Docs lists all four', list.length === 4, list);
  check('… each with its kind and who shared it', list.some(t => /New session 2027: guideline/.test(t) && /Markdown/.test(t) && /Maya Karim/.test(t) && /Hillside rollout/.test(t)), list);
  check('… one being fetched by the back office', list.some(t => /Release checklist/.test(t) && /being fetched/i.test(t)), list);
  check('… one that couldn\'t be fetched, and why', list.some(t => /Slack file/.test(t) && /couldn.t fetch/i.test(t) && /no file content/.test(t)), list);
  const chips = await p.$$eval('#kb-page .kb-filters button', els => els.map(e => e.textContent.trim()));
  check('filters by source, with counts', chips.includes('All 4') && chips.includes('Files 2') && chips.includes('Pages 1') && chips.includes('Slack 1'), chips);
  await p.click('#kb-page .kb-filters button:has-text("Pages")');
  check('… a filter narrows the list', await until(async () => (await p.$$('#kb-page .kb-item')).length === 1 && /Release checklist/.test(await p.textContent('#kb-page .kb-list'))));
  await p.click('#kb-page .kb-filters button:has-text("All")');
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'docs-list-light.png') });

  // the reader
  await p.click('#kb-page .kb-item[data-doc="1"]');
  await p.waitForSelector('#kb-page .kb-main h2');
  check('the address follows the doc', await until(async () => (await p.evaluate(() => location.hash)) === `#people/docs/${SLUG}`), await p.evaluate(() => location.hash));
  const main = await p.textContent('#kb-page .kb-main');
  check('the reader: title, kind, who shared it', /New session 2027: guideline/.test(main) && /Markdown/.test(main) && /Maya Karim/.test(main), main.slice(0, 300));
  check('… saved when, by whom, its words', /Saved/.test(main) && /Varys/.test(main) && /words/.test(main), main.slice(0, 600));
  check('… the text, rendered (headings, list, table)', await p.$$eval('#kb-page .kb-doc-text h4', els => els.some(e => /1\. Dates/.test(e.textContent)))
    && await p.$$eval('#kb-page .kb-doc-text li', els => els.some(e => /Heads confirm sections/.test(e.textContent)))
    && await p.$$eval('#kb-page .kb-doc-text td', els => els.some(e => e.textContent.trim() === '40')));
  check('… Fetch again and Copy path', /Fetch again/.test(main) && /Copy path/.test(main));
  check('… the task it is about', await p.$$eval('#kb-page .kb-main .kb-links button', els => els.some(e => /#1 /.test(e.textContent))));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'docs-reader-light.png') });

  // Fetch again: the file changed
  writeFileSync(GUIDE, '# New session 2027: guideline\n\n## 1. Dates\n\nClasses begin on Tuesday 4 August.\n');
  await p.click('#kb-page .kb-main button:has-text("Fetch again")');
  check('Fetch again reads the source again and shows the new text', await until(async () => /Tuesday 4 August/.test(await p.textContent('#kb-page .kb-main'))));
  check('… the last copy is kept', pyq(`import os; print(os.path.isfile(os.path.join(str(opq_docs.ddir()), '${SLUG}.prev.md')))`) === 'True');
  writeFileSync(GUIDE, '# New session 2027: guideline\n\n## 1. Dates\n\nClasses begin on Monday 3 August. The registration window opens 20 July and closes 31 July.\n\n'
    + Array.from({ length: 40 }, (_, i) => `Paragraph ${i + 1}: more about the session plan.`).join('\n\n') + '\n\nThe window closes at noon.\n');
  await p.click('#kb-page .kb-main button:has-text("Fetch again")');
  await until(async () => /registration window/.test(await p.textContent('#kb-page .kb-main')));

  // the full-text search, marked in the reader
  await p.fill('#kb-page .kb-find', 'window');
  check('the search lists the doc with a snippet', await until(async () => { const t = await p.textContent('#kb-page .kb-list'); return (await p.$$('#kb-page .kb-item')).length === 1 && /registration window opens/.test(t); }));
  await p.click('#kb-page .kb-item[data-doc="1"]');
  check('… and the reader marks every match', await until(async () => (await p.$$eval('#kb-page .kb-doc-text mark', els => els.map(e => e.textContent.toLowerCase()))).filter(x => x === 'window').length === 2));
  check('… scrolled to the first', await until(async () => p.evaluate(() => { const m = document.querySelector('#kb-page .kb-doc-text mark'); const r = m.getBoundingClientRect(), mr = document.querySelector('#kb-page .kb-main').getBoundingClientRect(); return r.top >= mr.top - 2 && r.bottom <= mr.bottom + 2; })));
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'docs-search-light.png') });
  await p.fill('#kb-page .kb-find', '');

  // from the Projects tab, a search lists matching docs under the pages
  await p.click('#kb-page .kb-tabs button[data-tab="projects"]');
  await p.fill('#kb-page .kb-find', 'registration');
  check('searching Projects lists matching docs too', await until(async () => /New session 2027: guideline/.test(await p.textContent('#kb-page .kb-list'))));
  await p.fill('#kb-page .kb-find', '');

  // a project's page lists its docs
  await p.click('#kb-page .kb-item[data-slug="hillside-rollout"]');
  check('a page lists the docs about it', await until(async () => { const t = await p.textContent('#kb-page .kb-main'); return /Docs/.test(t) && /New session 2027: guideline/.test(t); }));
  await p.click('#kb-page .kb-main .kb-docs button:has-text("New session 2027")');
  check('… one click opens the doc', await until(async () => (await p.evaluate(() => location.hash)) === `#people/docs/${SLUG}`));

  // dark
  await p.emulateMedia({ colorScheme: 'dark' }); await p.waitForTimeout(300);
  const lum = await p.evaluate(() => {
    const L = (c) => { const m = c.match(/[\d.]+/g).map(Number); const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(m[0]) + .7152 * f(m[1]) + .0722 * f(m[2]); };
    const d = document.getElementById('kb-page'), t = getComputedStyle(d.querySelector('.kb-doc-text p'));
    const bg = L(getComputedStyle(d).backgroundColor), ink = L(t.color);
    return { bg, ink, ratio: (Math.max(bg, ink) + .05) / (Math.min(bg, ink) + .05) };
  });
  check('dark: the reader is readable', lum.ratio >= 4.5, lum);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'docs-reader-dark.png') });
  await p.emulateMedia({ colorScheme: 'light' });

  // a deep link
  const p2 = await ctx.newPage(); p2.on('pageerror', e => errors.push(String(e)));
  await p2.goto(`http://localhost:${PORT}/text#people/docs/${SLUG}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  check('/#people/docs/<slug> opens at that doc', await until(async () => /registration window opens/.test(await p2.textContent('#kb-page .kb-main'))));
  check('… on the Docs tab', await p2.evaluate(() => document.querySelector('#kb-page .kb-tabs button[data-tab="docs"]').getAttribute('aria-selected')) === 'true');
  await p2.close();

  // a phone, 390 px
  const ph = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  ph.on('pageerror', e => errors.push(String(e)));
  await ph.goto(`http://localhost:${PORT}/text#people/docs`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await ph.waitForSelector('#kb-page[open] .kb-item[data-doc]');
  const over = await ph.evaluate(() => { const d = document.getElementById('kb-page'); return [d.scrollWidth - d.clientWidth, document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth]; });
  check('phone: the Docs list fits', over[0] <= 1 && over[1] <= 1, over);
  if (SHOTS) await ph.screenshot({ path: join(SHOTS, 'docs-phone-list.png') });
  await ph.click('#kb-page .kb-item[data-doc="1"]');
  check('phone: a tap opens the doc in place of the list', await until(async () => ph.evaluate(() => getComputedStyle(document.querySelector('#kb-page .kb-side')).display === 'none'
    && getComputedStyle(document.querySelector('#kb-page .kb-main')).display !== 'none' && !!document.querySelector('#kb-page .kb-doc-text'))));
  const over2 = await ph.evaluate(() => { const m = document.querySelector('#kb-page .kb-main'); return m.scrollWidth - m.clientWidth; });
  check('phone: the reader fits (the table scrolls in its own box)', over2 <= 1, over2);
  if (SHOTS) await ph.screenshot({ path: join(SHOTS, 'docs-phone-reader.png') });
  await ph.click('#kb-page .kb-back');
  check('phone: back to the Docs list', await until(async () => ph.evaluate(() => getComputedStyle(document.querySelector('#kb-page .kb-side')).display !== 'none'
    && !!document.querySelector('#kb-page .kb-item[data-doc]'))));
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('docs ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('docs ui ok (the Docs tab: kinds, fetching, failed, filters; the reader: text, links, Fetch again, Copy path; search with marks; a page\'s docs; dark; deep link; phone; nothing in /api/state)');
