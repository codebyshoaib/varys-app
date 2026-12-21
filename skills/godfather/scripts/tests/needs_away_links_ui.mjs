import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// needs_away_links_ui.mjs — #43 Phase 1 on a throwaway dashboard, both views, at the desk (1440) and on a phone (375):
//   Needs you   30+ stacked steps show as at most one row per task: the ask, a kind, a risk word, one button; a tap
//               opens the facts (touches, what yes does, see it, undo) and the other choices; steps on dropped tasks
//               and older versions never reach it; scratch cleanups are kept, one tap away; a Slack wait is "waiting
//               on others". On the phone nothing runs off the side and the button fills the row.
//   Finished    (While you were away until #132; Needs you and Finished open from the side's buttons) a finished task
//               is new until the operator opens it, clicks one of its links, ✓s it or closes the list (undo for 10 s);
//               the count is on the tab and the button; with nothing new the list is one line.
//   Links       in Varys's chat and a task's chat every http(s) address is a link that opens in a new tab,
//               labelled with the page's title or its kind; artifacts, PRs, Google files and videos get a card
//               (3 at most, then "+n more links"); javascript: and other schemes never link.
// SHOTS=<folder> also saves screenshots of each view at both widths.
//
//   node tests/needs_away_links_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'nal-ui-'));
const PORT = 8791;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\nDONE_APPROVAL=off\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const q = (args, extra) => execFileSync('python3', [join(S, 'q'), ...args], { env: { ...env, ...(extra || {}) }, encoding: 'utf8' });
const W = (id) => ({ OPQ_ROLE: 'worker', OPQ_TASK: String(id), OPQ_SESSION: `q${id}-x` });
const GFR = { OPQ_ROLE: 'godfather', OPQ_SESSION: 'godfather' };
const py = (code) => execFileSync('python3', ['-c', `import sqlite3,time,json; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); ${code}; c.commit()`], { encoding: 'utf8' }).trim();
const maxId = () => Number(py(`print(c.execute('select max(id) from tasks').fetchone()[0])`));
const seenAt = (id) => py(`print(c.execute('select seen_at from tasks where id=${id}').fetchone()[0])`);
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const add = (title, ...flags) => { q(['add', title, ...flags]); return maxId(); };
// #134: every need carries --ask and --risk, and what its kind needs; the test fills any it leaves out
const FILL = { production: ['--touches', "the app's users", '--yes', 'it goes live', '--undo', 'revert it'],
  send: ['--to', 'the reviewer, Slack DM', '--draft', 'the words to send'], delete: ['--undo', 'none: our scratch'] };
const need = (t, text, cat, ...more) => {
  cat = cat || 'production';
  const a = [...more];
  if (!a.includes('--ask')) a.push('--ask', text.split(/\s+/).slice(0, 8).join(' '));
  if (!a.includes('--risk')) a.push('--risk', 'contained');
  const f = FILL[cat] || [];
  for (let i = 0; i < f.length; i += 2) if (!a.includes(f[i])) a.push(f[i], f[i + 1]);
  if (cat === 'delete' && !a.includes('--what')) a.push('--what', text.split(/\s+/).pop());
  return q(['need', String(t), text, '--category', cat, ...a], W(t));
};

// ── the queue: the 5 Nov peak, rewritten ────────────────────────────────────────────────────
const lead = add("Team lead's Calendar + Review", '--go');
for (let i = 0; i < 6; i++) need(lead, `step ${i}: merge PR ${i} into staging; commands: git merge feature-${i}`);
need(lead, 'push main once staging is checked', 'production', '--ask', 'Calendar + Review: staging, then main', '--risk', 'wide',
  '--touches', 'one team on the pilot app', '--yes', 'merges to staging now; main after the check', '--preview', 'https://claude.ai/artifact/MockupsAbc123',
  '--undo', 'a per-team switch turns it off');
q(['done', String(lead), '--outcome', 'built; steps wait', '--report', 'built; steps wait'], W(lead));
for (let d = 0; d < 2; d++) {
  const t = add(`dropped task ${d}`, '--go');
  for (let i = 0; i < 5; i++) need(t, `deploy ${d}.${i}`);
  q(['done', String(t), '--outcome', 'x', '--report', 'x'], W(t)); q(['drop', String(t), 'superseded'], GFR);
}
const clean = add('tidy scratch', '--go');
for (let i = 0; i < 6; i++) need(clean, `rm -rf ${T}/work/${clean}/tmp${i}`, 'delete');
q(['done', String(clean), '--outcome', 'x', '--report', 'x'], W(clean));
const share = add('Share the review page', '--go');
need(share, 'Slack DM the review page to the reviewer', 'send', '--kind', 'share', '--ask', 'Share the review page with the reviewer', '--risk', 'low');
q(['done', String(share), '--outcome', 'x', '--report', 'x'], W(share));
const ask = add('Which goes first', '--go');
q(['park', String(ask), "The developer's PR or the books sync first? Long context …", '--ask', "The developer's PR first, or books first?",
  '--option', "The developer's PR first", '--option', 'Books first'], W(ask));
const wait = add("The reviewer's doc review", '--go');
q(['park', String(wait), "Waiting for the reviewer's comments", '--ask', "Wait for the reviewer's comments?", '--open'], W(wait));
q(['wake', String(wait), '--slack-from', 'Rev Iewer', '--about', 'the doc review']);
const send = add('Reply to the outside developer', '--go');
need(send, 'Reply: the region column is in', 'send', '--ask', 'Reply to the outside developer: mock fixed', '--risk', 'low');
need(send, 'Reply (v2): the region column is in; your mock now passes', 'send', '--ask', 'Reply to the outside developer: mock fixed', '--risk', 'low',
  '--replaces', py(`print(c.execute('select max(id) from needs').fetchone()[0])`));
q(['done', String(send), '--outcome', 'x', '--report', 'x'], W(send));
const todo = add('Report example lines', '--go');
need(todo, 'Ask the reviewer for 7 example lines', 'operator-only', '--kind', 'to-do', '--ask', 'Ask the reviewer for 7 example lines', '--risk', 'none');
q(['done', String(todo), '--outcome', 'x', '--report', 'x'], W(todo));
need(ask, 'push the books once the order is settled', 'production');
need(lead, 'push main (v2): after the team lead checks staging', 'production', '--ask', 'Calendar + Review: staging, then main', '--risk', 'wide',
  '--touches', 'one team on the pilot app', '--yes', 'merges to staging now; main after the check', '--preview', 'https://claude.ai/artifact/MockupsAbc123',
  '--undo', 'a per-team switch turns it off', '--replaces', py(`print(c.execute("select max(id) from needs where task_id=${lead}").fetchone()[0])`));
py(`c.execute("insert into needs(task_id, session, category, action, created_at) values (NULL, 'godfather', 'production', 'railway up --service bot', ?)", (time.time(),))`);
const plan = add('Limit main merges to a mergers team');
py(`c.execute("update tasks set status='plan_ready', plan_summary='a team that may merge', size='M' where id=${plan}")`);
const totalSteps = Number(py(`print(c.execute('select count(*) from needs').fetchone()[0])`));

// finished work, not yet seen
const fin = add('Migrate images to the CDN', '--go');
q(['step', String(fin), 'Opened the move PR', '--why', 'on staging', '--doc', 'https://github.com/example-org/web/pull/47'], W(fin));
q(['done', String(fin), '--outcome', '2,400 images moved; old links redirect.', '--report', '2,400 images moved; old links redirect.', '--live', 'production'], W(fin));
const fin2 = add('Fix flaky checkout test', '--go');
q(['done', String(fin2), '--outcome', 'A test clock was the cause; green in 20 of 20 runs.', '--report', 'A test clock was the cause; green in 20 of 20 runs.', '--live', 'staging'], W(fin2));
const fin3 = add('Dark mode for settings', '--go');
q(['done', String(fin3), '--outcome', 'Both themes done; two screens left.', '--report', 'Both themes done; two screens left.', '--live', 'branch'], W(fin3));

// ── the chats: Varys's, and #fin's worker ────────────────────────────────────────────────
const iso = (agoMin) => new Date(Date.now() - agoMin * 60000).toISOString();
const page = join(T, 'report.html');
writeFileSync(page, '<!doctype html><html><head><title>CDN move: staging report</title></head><body></body></html>');
const mangle = (p) => p.replace(/[^A-Za-z0-9]/g, '-');
function jsonl(dir, name, rows) { mkdirSync(dir, { recursive: true }); writeFileSync(join(dir, name), rows.map(r => JSON.stringify(r)).join('\n') + '\n'); }
const said = (uuid, ago, text) => ({ type: 'assistant', uuid, timestamp: iso(ago), message: { content: [{ type: 'text', text }] } });
const MANY = ['https://claude.ai/artifact/One111', 'https://claude.ai/artifact/Two222', 'https://github.com/example-org/web/pull/48',
  'https://docs.google.com/document/d/abc/edit', 'https://example.com/films/demo.mp4'];
jsonl(join(T, 'main', 'projects', mangle(join(T, 'godfather'))), 'gf.jsonl', [
  { type: 'user', uuid: 'u0', timestamp: iso(30), message: { content: 'check it against https://docs.google.com/document/d/abc/edit before staging' } },
  { type: 'assistant', uuid: 'a1', timestamp: iso(29), message: { content: [{ type: 'tool_use', id: 'tu1', name: 'Artifact', input: { action: 'publish', file_path: page } }] } },
  { type: 'user', uuid: 'u1', timestamp: iso(29), message: { content: [{ type: 'tool_result', tool_use_id: 'tu1', content: `Published ${page} at https://claude.ai/artifact/FakePm8sQ2wE5rT1 (Version 1)` }] } },
  said('a2', 28, '#12 is on staging. PR: https://github.com/example-org/web/pull/47, report: https://claude.ai/artifact/FakePm8sQ2wE5rT1.'),
  said('a3', 27, 'Not a link: javascript:alert(1) and ftp://example.com/x stay text.'),
  said('a4', 26, 'Five at once: ' + MANY.join(' ')),
]);
py(`c.execute("insert into events(task_id, at, kind, actor, text) values (${fin}, ?, 'worker-started', 'dispatcher', 'q${fin}-cdn on main (opus)')", (time.time() - 3600,))`);
jsonl(join(T, 'main', 'projects', '-srv-x'), 'w.jsonl', [
  { type: 'custom-title', customTitle: `q${fin}-cdn`, sessionId: 'w' },
  { type: 'user', uuid: 'w0', timestamp: iso(60), message: { content: `[Queue task #${fin}] You are an unattended worker. Plan: https://claude.ai/artifact/PlanXyz` } },
  said('w1', 50, 'Opened https://github.com/example-org/web/pull/47 for the move.'),
]);

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: join(SHOTS, name + '.png'), fullPage: false }); };
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  check('the test set has 30+ steps', totalSteps >= 30, totalSteps);
  browser = await chromium.launch();
  for (const view of ['classic', '3d']) {
    const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    p.setDefaultTimeout(8000);
    const errors = []; p.on('pageerror', e => errors.push(String(e)));
    p.on('dialog', d => d.accept('fine'));
    const url = `http://localhost:${PORT}/${view === '3d' ? '3d' : 'text'}`;
    await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await p.waitForTimeout(2500);

    // ── Needs you: behind its button (#132) ──
    const btnText = (k) => p.$eval(`#side-btns [data-side="${k}"]`, b => [b.firstChild.textContent, (b.querySelector('b') || {}).textContent].filter(Boolean).join(' '));
    check(`${view}: the Needs you button counts the decisions`, await btnText('needs') === 'Needs you 7', await btnText('needs'));
    check(`${view}: the list waits behind it`, await p.$('#needs') === null);
    await p.click('#side-btns [data-side="needs"]');
    await p.waitForSelector('#needs > .nd');
    const rows = await p.$$eval('#needs > .nd', els => els.map(e => ({ task: Number(e.dataset.task || 0), need: Number(e.dataset.need || 0), kind: e.dataset.kind,
      ask: e.querySelector('.nd-ask')?.innerText || '', risk: e.querySelector('.nd-risk')?.innerText || '', go: e.querySelector('.nd-row > .nd-go')?.innerText || '' })));
    const perTask = {}; rows.filter(r => r.task).forEach(r => { perTask[r.task] = (perTask[r.task] || 0) + 1; });
    check(`${view}: at most one row per task`, Object.values(perTask).every(n => n === 1), perTask);
    check(`${view}: one row per decision`, JSON.stringify(Object.keys(perTask).map(Number).sort((a, b) => a - b)) === JSON.stringify([lead, share, ask, plan, send, todo].sort((a, b) => a - b)), Object.keys(perTask));
    check(`${view}: a need with no task is a row of its own`, rows.some(x => x.need && !x.task), rows.map(x => [x.task, x.need]));
    const r = Object.fromEntries(rows.map(x => [x.task, x]));
    check(`${view}: a send is sent, a to-do done`, r[send]?.go === 'Send' && r[todo]?.go === 'Done', [r[send]?.go, r[todo]?.go]);
    check(`${view}: a row is the short ask`, /Calendar \+ Review: staging, then main/.test(r[lead]?.ask || ''), r[lead]);
    check(`${view}: … with its risk word and one button`, /wide/i.test(r[lead]?.risk || '') && r[lead]?.go === 'Approve', r[lead]);
    check(`${view}: a share is shared, a question answered, a plan approved`, r[share]?.go === 'Share' && /^Answer/.test(r[ask]?.go || '') && r[plan]?.go === 'Approve',
      [r[share]?.go, r[ask]?.go, r[plan]?.go]);
    const hidden = await p.$eval(`#needs .nd[data-task="${lead}"] .nd-drawer`, d => d.hidden);
    check(`${view}: the facts wait behind a tap`, hidden === true, hidden);
    await p.click(`#needs .nd[data-task="${lead}"] .nd-main`);
    // #134: the drawer is the newest step's card (risk, who it reaches and undo on one line, what yes does, see it first),
    // the earlier steps folded under it, then the task's buttons
    const facts = await p.$eval(`#needs .nd[data-task="${lead}"] .nd-drawer`, d => { const g = d.querySelector('.cd-group'), c = g && g.querySelector(':scope > .cd-need');
      return { hidden: d.hidden, rl: c ? c.querySelector('.cd-rl').innerText : '', yes: c && c.querySelector('.cd-yes') ? c.querySelector('.cd-yes').innerText : '',
        card: c && c.querySelector('a.cd-ch') ? c.querySelector('a.cd-ch').getAttribute('href') : null, target: c && c.querySelector('a.cd-ch') ? c.querySelector('a.cd-ch').getAttribute('target') : null,
        earlier: g && g.querySelector(':scope > .cd-fold summary') ? g.querySelector(':scope > .cd-fold summary').textContent : '',
        btns: [...d.querySelectorAll(':scope > .cd-group > .cd-btns button, :scope > .cd-btns button')].map(b => b.textContent) }; });
    check(`${view}: a tap opens the newest step's card: who it reaches, undo, what yes does`, !facts.hidden && /one team on the pilot app/.test(facts.rl)
      && /a per-team switch turns it off/.test(facts.rl) && /merges to staging now/.test(facts.yes), facts);
    check(`${view}: … the preview is a chip that opens in a new tab`, facts.card === 'https://claude.ai/artifact/MockupsAbc123' && facts.target === '_blank', facts);
    check(`${view}: … the earlier steps folded under it`, /6 earlier steps/.test(facts.earlier), facts.earlier);
    check(`${view}: … with the other choices and the task one tap away`, facts.btns.some(b => /^Change/.test(b)) && facts.btns.some(b => /^Decline/.test(b)) && facts.btns.includes('Open the task'), facts.btns);
    const more = await p.$eval('#needs', n => [...n.querySelectorAll('.nd-more')].map(x => x.textContent).join(' | '));
    check(`${view}: a Slack wait is waiting on others`, more.includes('Waiting on others') && more.includes('#' + wait), more);
    check(`${view}: dropped tasks' steps, scratch cleanups and older versions are kept from you`, /Kept from you: 18 \(10 on dropped tasks, 6 scratch cleanups, 2 older versions\)/.test(more), more);
    check(`${view}: … one line per task and reason`, (more.match(/task dropped/g) || []).length === 2, more);
    await shot(p, `${view}-desk-needs`);
    await p.keyboard.press('Escape');
    check(`${view}: Esc closes it`, await until(async () => !(await p.isVisible('#needs'))), await p.isVisible('#needs'));

    // ── Finished ── (each view starts with all three new)
    py(`c.execute("update tasks set seen_at=NULL where id in (${fin}, ${fin2}, ${fin3})")`);
    await p.evaluate(() => (typeof load === 'function' ? load(true) : loadState())); await p.waitForTimeout(800);
    check(`${view}: the Finished button counts what's new`, await until(async () => await btnText('finished') === 'Finished 3 new'), await btnText('finished'));
    await p.click('#side-btns [data-side="finished"]');
    await p.waitForSelector('#away .aw');
    const aw = async () => p.$$eval('#away .aw:not(.seen)', els => els.map(e => Number(e.dataset.task)));
    let news = await aw();
    check(`${view}: finished work is new`, [fin, fin2, fin3].every(i => news.includes(i)), news);
    check(`${view}: the count is on the tab`, (await p.title()).startsWith('(3) '), await p.title());
    const row = await p.$eval(`#away .aw[data-task="${fin}"]`, e => ({ text: e.innerText, live: e.querySelector('.aw-live')?.innerText,
      link: e.querySelector('a.lcard')?.getAttribute('href'), label: e.querySelector('a.lcard .ti')?.innerText }));
    check(`${view}: a row has the outcome, where it's live and its links`, /2,400 images moved/.test(row.text) && /production/i.test(row.live || '')
      && row.link === 'https://github.com/example-org/web/pull/47' && row.label === 'PR #47', row);
    const also = await p.$eval('#away', e => e.querySelector('.aw-also')?.innerText || '');
    check(`${view}: also: what waits in Needs you`, /plan/.test(also) && /question/.test(also), also);
    await shot(p, `${view}-desk-away`);
    if (view === 'classic') {
      // opening the task counts as seen; Varys's own check does not
      q(['ok', String(fin2)], GFR);
      check(`${view}: Varys's check isn't "seen"`, seenAt(fin2) === 'None', seenAt(fin2));
      await p.evaluate((id) => openTask(id), fin);
      check(`${view}: opening the task marks it seen`, await until(() => seenAt(fin) !== 'None'), seenAt(fin));
      await p.evaluate(() => document.querySelector('dialog.task-pane').close());
      check(`${view}: … and it leaves the new list`, await until(async () => !(await aw()).includes(fin)), await aw());
      // clicking a link in a row marks that task seen (the link itself opens a new tab)
      await p.$eval(`#away .aw[data-task="${fin3}"]`, () => {});
      const ctx = p.context(); ctx.on('page', np => np.close().catch(() => {}));
      py(`c.execute("insert into events(task_id, at, kind, actor, text) values (${fin3}, ?, 'step', 'worker#${fin3}', ?)", (time.time(), json.dumps({"title": "Recorded the demo", "why": "", "doc": {"label": "Video", "url": "https://example.com/films/dark.mp4"}})))`);
      await p.evaluate(() => load(true)); await p.waitForTimeout(800);
      await p.click(`#away .aw[data-task="${fin3}"] a.lcard`);
      check(`${view}: clicking its link marks it seen`, await until(() => seenAt(fin3) !== 'None'), seenAt(fin3));
    } else {
      // closing the list marks what it showed seen, with an undo (#132: Mark all seen gave way to it)
      await p.click('#drawer-close');
      check(`${view}: closing Finished marks what it showed seen`, await until(() => [fin, fin2, fin3].every(i => seenAt(i) !== 'None')), [fin, fin2, fin3].map(seenAt));
      check(`${view}: the tab count goes`, await until(async () => !(await p.title()).startsWith('(')), await p.title());
      await p.click('#side-btns [data-side="finished"]');
      const quiet = await p.$eval('#away', e => e.innerText);
      check(`${view}: with nothing new the list says so`, /^Nothing new since \d\d:\d\d/.test(quiet.trim()), quiet);
      await p.click('#drawer-close');
      await p.click('.gf-undo button');
      check(`${view}: Undo brings them back`, await until(() => [fin, fin2, fin3].every(i => seenAt(i) === 'None')), [fin, fin2, fin3].map(seenAt));
      check(`${view}: … and the count`, await until(async () => await btnText('finished') === 'Finished 3 new'), await btnText('finished'));
    }

    // ── links in Varys's chat ── (the classic view's card opens it; the 3D side holds it, #132)
    if (view === 'classic') {
      await p.keyboard.press('Escape');  // the Finished list
      await p.click('#gf-dock-host .gf-dock');
    }
    await p.waitForSelector('#chat-log .cl-turn', { timeout: 8000 });
    await p.waitForTimeout(500);
    const chat = await p.$eval('#chat-log', log => {
      const as = [...log.querySelectorAll('a')];
      return { links: as.filter(a => a.classList.contains('gf-link')).map(a => ({ href: a.getAttribute('href'), text: a.textContent, target: a.target, rel: a.rel })),
        cards: [...log.querySelectorAll('.lcards')].map(t => [...t.querySelectorAll('a.lcard')].map(c => ({ href: c.getAttribute('href'), title: c.querySelector('.ti')?.textContent }))),
        more: [...log.querySelectorAll('.lmore')].map(x => x.textContent), hrefs: as.map(a => a.getAttribute('href')), text: log.innerText };
    });
    const L = (href) => chat.links.find(l => l.href === href) || {};
    check(`${view}: a bare address in a reply is a link to a new tab`, L('https://github.com/example-org/web/pull/47').target === '_blank' && /noopener/.test(L('https://github.com/example-org/web/pull/47').rel), chat.links);
    check(`${view}: … labelled short (PR #47), no trailing full stop`, L('https://github.com/example-org/web/pull/47').text === 'PR #47' && !chat.hrefs.some(h => /[.,]$/.test(h || '')), chat.links);
    check(`${view}: a page published in the chat is titled`, L('https://claude.ai/artifact/FakePm8sQ2wE5rT1').text === 'CDN move: staging report', chat.links);
    check(`${view}: your own message's link works too`, chat.links.some(l => l.href === 'https://docs.google.com/document/d/abc/edit' && l.text === 'Google Doc'), chat.links);
    check(`${view}: javascript: and other schemes never link`, !chat.hrefs.some(h => /^(javascript|ftp):/i.test(h || '')) && /javascript:alert\(1\)/.test(chat.text), chat.hrefs);
    const cardsOf = chat.cards.find(c => c.some(x => x.href === 'https://claude.ai/artifact/FakePm8sQ2wE5rT1')) || [];
    check(`${view}: artifacts and PRs get a titled card`, cardsOf.length === 2 && cardsOf.some(x => x.title === 'CDN move: staging report') && cardsOf.some(x => x.title === 'PR #47'), chat.cards);
    check(`${view}: three cards at most, then "+n more links"`, chat.cards.some(c => c.length === 3) && chat.more.includes('+2 more links') && chat.cards.every(c => c.length <= 3), [chat.cards.map(c => c.length), chat.more]);
    await shot(p, `${view}-desk-chat`);
    await p.keyboard.press('Escape'); await p.keyboard.press('Escape'); await p.waitForTimeout(300);  // #359: leave the box, then close the chat

    // ── links in a task's chat ──
    await p.evaluate((id) => openTask(id), fin); await p.waitForTimeout(700);
    await p.click('.task-pane .tp-chatln button:has-text("Read its chat")');  // a finished task: its report first, the chat a click away (#64)
    await p.waitForSelector('#task-chat-log .cl-turn', { timeout: 8000 }); await p.waitForTimeout(400);
    const tc = await p.$eval('#task-chat-log', log => ({ links: [...log.querySelectorAll('a.gf-link')].map(a => [a.getAttribute('href'), a.textContent, a.target]),
      cards: [...log.querySelectorAll('a.lcard')].map(a => a.getAttribute('href')) }));
    check(`${view}: a task's chat links too`, tc.links.some(([h, t, tg]) => h === 'https://github.com/example-org/web/pull/47' && t === 'PR #47' && tg === '_blank'), tc);
    check(`${view}: … in its brief as well`, tc.links.some(([h]) => h === 'https://claude.ai/artifact/PlanXyz'), tc);
    check(`${view}: … with a card for the PR`, tc.cards.includes('https://github.com/example-org/web/pull/47'), tc);
    await p.keyboard.press('Escape'); await p.waitForTimeout(200);

    // ── on a phone ── (Needs you opens from its button)
    await p.setViewportSize({ width: 375, height: 812 }); await p.waitForTimeout(600);
    if (view === 'classic') { await p.click('#side-btns [data-side="needs"]'); await p.waitForSelector('#needs > .nd'); }
    const ph = await p.evaluate(() => {
      const sc = document.scrollingElement;
      const row = document.querySelector('#needs > .nd'), go = row && row.querySelector('.nd-row > .nd-go');
      return { over: sc.scrollWidth - sc.clientWidth, rowW: row ? row.getBoundingClientRect().width : 0, goW: go ? go.getBoundingClientRect().width : 0,
        rowH: row ? row.getBoundingClientRect().height : 0 };
    });
    if (view === 'classic') {
      check(`${view} phone: nothing runs off the side`, ph.over <= 1, ph);
      check(`${view} phone: the button fills the row`, ph.goW > ph.rowW * 0.85, ph);
      check(`${view} phone: a row is about 90 px, so five fit`, ph.rowH > 40 && ph.rowH < 130, ph);
    }
    await shot(p, `${view}-phone`);
    if (SHOTS && view === 'classic') {
      await p.click('#gf-dock-host .gf-dock'); await p.waitForTimeout(800);
      await shot(p, `${view}-phone-chat`);
      await p.keyboard.press('Escape');
    }
    check(`${view}: no page errors`, !errors.length, errors);
    await p.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('needs/away/links ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('needs/away/links ui ok (classic + 3d, desk + phone: one row per task behind the Needs you button, facts behind a tap, kept and waiting lines; Finished new until seen, closing it marks it seen + undo, tab count; links and titled cards in both chats, no other schemes)');
