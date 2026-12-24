import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_tasks_ui.mjs — a task's page (/v#/task/<id>) and the Docket's search, desk and phone. #/tasks is gone (#35) and lands
// on the Docket, whose search groups the matches by state (needs you, running, queued, closed). A task's page: a plan approved from its header, a question answered by one of its options,
// a new task dropped (Drop asks twice), a finished task opened on its Report and approved as done, its Files tab showing
// the task's page and its report with line numbers, and a running task's Session log (one header per session, the
// brief folded, tool steps as rows) that grows while it is open; the box under it goes to Varys tagged with the task.
// No page errors, page-tasks.css has no hex colour, and nothing is wider than a phone in the dark theme.
//
//   node tests/v_tasks_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (SHOTS=<dir> for screenshots)
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, appendFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-tasks-ui-'));
const PORT = 8852;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };
const py = (code) => execFileSync('python3', ['-c', `import sys, time; sys.path.insert(0, ${JSON.stringify(S)}); import opq; con = opq.db()\n${code}`], { env, encoding: 'utf8' }).trim();
const status = (id) => py(`print(con.execute("SELECT status FROM tasks WHERE id=${id}").fetchone()[0])`);

// #10 runs on account main with a live worker (a planner before it); #11 is new, in the inbox
q('add', 'Teacher attendance, October against November', '--go');
q('add', 'Weekly usage numbers for the field app');
py(`now = time.time()
con.execute("UPDATE tasks SET status='running', session='q10-attend', session_account='main', started_at=?, progress='checking holidays' WHERE id=10", (now - 1100,))
for at, kind, text in ((now - 1500, 'planner-started', 'p10-attend on main (opus)'), (now - 1100, 'worker-started', 'q10-attend on main (opus)')):
    con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (10, ?, ?, 'dispatcher', ?)", (at, kind, text))
con.commit()`);
// #12 is parked on a question with a long title and long options: the options once took the title's row
// and squeezed the title into a column one letter wide (#23)
const LONG_TITLE = 'Photo library clean-up, part one of two: show the picks, then upload and archive the old ones';
const LONG_OPTS = ['Varys: resume with --chrome (exact cmd in details)', 'I typed /chrome in the pane: retry', "I'll upload and archive by hand"];
q('add', LONG_TITLE);
py(`con.execute("UPDATE tasks SET status='running', session='q12-photos', session_account='main' WHERE id=12")
con.commit()`);
execFileSync('python3', [join(S, 'q'), 'park', 'Chrome is not connected in this session, so I cannot reach the upload page.', '--ask', 'How should I reach the upload page?',
  ...LONG_OPTS.flatMap(o => ['--option', o])], { env: { ...env, OPQ_ROLE: 'worker', OPQ_TASK: '12', OPQ_SESSION: 'q12-photos' }, encoding: 'utf8' });
const pageDir = join(T, 'attendance-page');
mkdirSync(pageDir); writeFileSync(join(pageDir, 'index.html'), '<!doctype html><title>Attendance</title><h1>Attendance</h1>');
execFileSync('python3', [join(S, 'q'), 'page', pageDir, '--title', 'Attendance chart'], { env: { ...env, OPQ_ROLE: 'worker', OPQ_TASK: '10', OPQ_SESSION: 'q10-attend' }, encoding: 'utf8' });
const WORK = '/srv/x/attendance';
const iso = (agoMin) => new Date(Date.now() - agoMin * 60000).toISOString();
const txDir = join(T, 'main', 'projects', WORK.replace(/[^A-Za-z0-9]/g, '-'));
mkdirSync(txDir, { recursive: true });
const txRow = (sid, i, [kind, ago, content]) => {
  const base = { uuid: `${sid}-${i}`, timestamp: iso(ago), sessionId: sid, isSidechain: false };
  if (kind === 'user') return { ...base, type: 'user', message: { role: 'user', content } };
  if (kind === 'said') return { ...base, type: 'assistant', message: { role: 'assistant', content: [{ type: 'text', text: content }] } };
  return { ...base, type: 'assistant', message: { role: 'assistant', content: [{ type: 'tool_use', name: kind, input: content }] } };
};
function transcript(sid, title, rows) {
  const f = join(txDir, `${sid}.jsonl`);
  writeFileSync(f, [{ type: 'custom-title', customTitle: title, sessionId: sid }, ...rows.map((r, i) => txRow(sid, i, r))].map(r => JSON.stringify(r)).join('\n') + '\n');
  return f;
}
transcript('plan-10', 'p10-attend', [
  ['user', 25, '[Queue task #10 · PLANNING] You are an unattended planner. Compare teacher attendance, October against November.'],
  ['said', 22, 'PLANNER-SAID: four steps, about forty minutes.'],
]);
const work = transcript('work-10', 'q10-attend', [
  ['user', 18, '[Queue task #10 · explore · size M · solo] You are an unattended worker. BRIEF-TEXT: pull daily attendance, find schools that fell.'],
  ['Bash', 17, { command: 'bq query attendance_daily district=Eastvale' }],
  ['said', 12, 'November has three fewer school days, so I compare rates, not counts.'],
  ['Write', 10, { file_path: 'work/10/attendance.py' }],
  ['Read', 9, { file_path: 'sync/client.py' }],
  ['said', 4, 'WORKER-SAID: seven schools fell more than ten points.'],
]);
const sleeper = spawn('sleep', ['600'], { stdio: 'ignore' });
mkdirSync(join(T, 'main', 'sessions'), { recursive: true });
writeFileSync(join(T, 'main', 'sessions', `${sleeper.pid}.json`), JSON.stringify({ pid: sleeper.pid, sessionId: 'work-10', cwd: WORK, name: 'q10-attend', status: 'busy' }));

// the page's CSS has no colour of its own
const css = readFileSync(join(S, 'ui', 'page-tasks.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
check('page-tasks.css has no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css), css.match(/#[0-9a-fA-F]{3,8}\b/g));
const js = readFileSync(join(S, 'ui', 'page-tasks.js'), 'utf8');
check('page-tasks.js never writes HTML strings', !/\.innerHTML\s*=|insertAdjacentHTML|outerHTML\s*=/.test(js));

const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const shot = async (p, name, full = false) => { if (SHOTS) await p.screenshot({ path: join(SHOTS, name + '.png'), fullPage: full }); };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/v`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  // the other pages are built alongside this one: their scripts are left out, so one half-written can't fail this test
  const only = (c) => c.route(/\/v\/page-(?!tasks\.)[a-z]+\.js/, r => r.fulfill({ body: '', contentType: 'application/javascript' }));
  await only(ctx);
  const p = await ctx.newPage();
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource|EventSource|chat\/stream/.test(m.text())) errors.push(m.text()); });
  await p.goto(`http://localhost:${PORT}/v?theme=dark#/tasks`, { waitUntil: 'load' });
  await p.waitForSelector('.board');

  // ---- the Docket's search is the list of tasks now (#35): grouped by state, open and closed ----
  const groups = async () => p.$$eval('.tasks-group', gs => Object.fromEntries(gs.map(g => [g.dataset.group, [...g.querySelectorAll('.tasks-ln')].map(l => +l.dataset.id)])));
  const find = async (words) => { await p.fill('.docket-q', words); await p.waitForTimeout(400); return groups(); };
  check('the old address lands on the Docket', await p.evaluate(() => location.hash) === '#/', await p.evaluate(() => location.hash));
  check('the nav marks Docket and has no Tasks', (await p.textContent('.navitem[aria-current="page"] .lbl')) === 'Docket' && !(await p.$('.navitem[href="#/tasks"]')));
  let g = await find('#');  // every line has its #id, so this lists them all
  check('needs you holds the decisions', [1, 4, 5, 6].every(id => (g.needs || []).includes(id)), g);
  check('running holds #10', JSON.stringify(g.running) === '[10]', g.running);
  check('queued holds #11', (g.queued || []).includes(11), g.queued);
  check('closed holds #8', (g.finished || []).includes(8), g.finished);
  const l5 = await p.$eval('.tasks-ln[data-id="5"]', l => ({ href: l.getAttribute('href'), tag: (l.querySelector('.tag') || {}).textContent, title: l.querySelector('.tasks-tt').textContent }));
  check('a line links to its task', l5.href === '#/task/5', l5);
  check('a plan line says so on its tag', l5.tag === 'Plan to approve' && l5.title === 'Dashboard sidebar declutter', l5);
  check('a running line has a green state', await p.$eval('.tasks-ln[data-id="10"] .tasks-state', e => e.textContent === 'Running' && !!e.querySelector('.dot.run')));
  // Canvases: right after Lists, opens the Varys Canvas app in its own tab (the operator, 22 Dec, #23)
  const navOf = (pg) => pg.$$eval('.mainnav .navitem', as => as.map(a => ({ l: a.querySelector('.lbl').textContent, href: a.getAttribute('href'), target: a.getAttribute('target'), rel: a.getAttribute('rel') })));
  let nav = await navOf(p);
  const li = nav.findIndex(n => n.l === 'Lists');
  check('the nav has Canvases right after Lists', li >= 0 && nav[li + 1] && nav[li + 1].l === 'Canvases', nav.map(n => n.l));
  const cv = nav.find(n => n.l === 'Canvases') || {};
  check('on this computer, Canvases opens http://127.0.0.1:8776/ in its own tab', cv.href === 'http://127.0.0.1:8776/' && cv.target === '_blank' && /noopener/.test(cv.rel || ''), cv);
  {
    // varys.tailnet.test stands in for the tailnet name (tailscale serve: / and /canvas); its requests are answered by this dashboard
    const tp = await ctx.newPage();
    await tp.route(/^http:\/\/varys\.tailnet\.test:\d+\//, async r => /\/stream\b/.test(r.request().url()) ? r.abort()
      : r.fulfill({ response: await r.fetch({ url: r.request().url().replace('varys.tailnet.test', 'localhost') }) }));
    await tp.goto(`http://varys.tailnet.test:${PORT}/v#/tasks`, { waitUntil: 'load' });
    await tp.waitForSelector('.mainnav .navitem');
    const tcv = (await navOf(tp)).find(n => n.l === 'Canvases') || {};
    check('on the tailnet, Canvases opens /canvas/ in its own tab', tcv.href === '/canvas/' && tcv.target === '_blank', tcv);
    await tp.close();
  }
  {
    // the link's port and whether there is one are settings (CANVAS_PORT, CANVAS), for a Canvas elsewhere or none
    const conf = readFileSync(join(T, 'config'), 'utf8');
    const cp = await ctx.newPage();
    const link = async (extra) => {
      writeFileSync(join(T, 'config'), conf + extra);
      await cp.goto('about:blank'); await cp.goto(`http://localhost:${PORT}/v#/`, { waitUntil: 'load' });
      await cp.waitForSelector('.board');
      return (await navOf(cp)).find(n => n.l === 'Canvases');
    };
    const other = await link('CANVAS_PORT=9001\n'), none = await link('CANVAS=off\n'), back = await link('');
    check('CANVAS_PORT moves the Canvases link', other && other.href === 'http://127.0.0.1:9001/', other);
    check('CANVAS=off takes the Canvases link away', none === undefined, none);
    check('without either it is 8776 again', back && back.href === 'http://127.0.0.1:8776/', back);
    await cp.close();
  }
  await shot(p, 'desk-tasks-dark');
  g = await find('urdu');
  check('search finds by title', JSON.stringify(Object.values(g).flat()) === '[9]', g);
  check('the foot counts the matches', /1 task matches/.test(await p.textContent('.tasks-foot')), await p.textContent('.tasks-foot'));
  await find('zzz-nothing');
  check('no match says so', /No task matches/.test(await p.textContent('.docket-body')));
  await p.fill('.docket-q', '');
  await p.waitForSelector('.board');

  // ---- a plan: its full page, approved from the header (the panel over the board: v_lanes_ui) ----
  await p.goto(`http://localhost:${PORT}/v#/task/5`);
  await p.waitForSelector('.task-title');
  check('the task page has its title', (await p.textContent('.task-title')) === 'Dashboard sidebar declutter');
  check('the hash is #/task/5', await p.evaluate(() => location.hash) === '#/task/5');
  check('a plan opens on Overview', (await p.textContent('.task-tab[aria-current="page"]')).startsWith('Overview'));
  check('the decision waits in a box with its tag', (await p.textContent('.task-dec .tag')) === 'Plan to approve');
  check('the plan is shown', /The plan in full/.test(await p.textContent('.task-plansec')));
  check('the plan card says what and why', /count buttons/.test(await p.textContent('.task-dec')) && /pick A, B or C/.test(await p.textContent('.task-dec')));
  check('the timeline is on the side', (await p.$$('.task-tl li')).length >= 2);
  await shot(p, 'desk-task-plan-dark');
  await p.click('.task-acts button:has-text("Send back")');
  check('Send back asks for words', !!(await p.$('.task-words .words textarea')));
  await p.click('.task-words .btn.text:has-text("Cancel")');
  await p.click('.task-acts .btn.primary');
  await until(() => status(5) === 'ready');
  check('Approve approves the plan', status(5) === 'ready', status(5));
  await until(async () => !(await p.$('.task-dec')));
  check('the decision leaves the page once settled', !(await p.$('.task-dec')));

  // ---- a question: answer it with an option ----
  await p.goto(`http://localhost:${PORT}/v#/task/4`);
  await p.waitForSelector('.task-dec');
  await until(async () => /Send the lead a note/.test(await p.textContent('.task-dec')));
  check('the question is shown', /Send the lead a note/.test(await p.textContent('.task-dec')), [await p.textContent('.task-dec'), await p.evaluate(() => V.state().needs_view.rows.map(r => r.key))]);
  const opts = await p.$$eval('.task-acts button', bs => bs.map(b => b.textContent));
  check('its options are the buttons', ['Send the note', 'Skip it, close the task', 'Wait for their review first'].every(o => opts.includes(o)), opts);
  await p.click('.task-acts button:has-text("Wait for their review first")');
  await until(() => py(`print(any("Wait for their review first" in (e["text"] or "") for e in con.execute("SELECT text FROM events WHERE task_id=4")))`) === 'True');
  check('q has the answer', py(`print(any("Wait for their review first" in (e["text"] or "") for e in con.execute("SELECT text FROM events WHERE task_id=4")))`) === 'True');

  // ---- a question with long options: the title keeps its own full line, the options sit under the question (#23) ----
  const headCheck = async (pg) => pg.evaluate((opts) => {
    const box = (e) => e.getBoundingClientRect();
    const title = document.querySelector('.task-title'), head = document.querySelector('.task-head');
    const btns = [...document.querySelectorAll('button')].filter(b => opts.includes(b.textContent));
    const row = document.querySelector('.task-headrow');
    const tb = box(title), sub = document.querySelector('.task-sub');
    return {
      gap: Math.round(box(row).bottom - box(sub).bottom),   // empty space under the title's lines, inside its row
      titleW: Math.round(tb.width), headW: Math.round(box(head).width), titleH: Math.round(tb.height),
      lineH: parseFloat(getComputedStyle(title).lineHeight),
      btns: btns.length, inRow: btns.filter(b => row.contains(b)).length, inCard: btns.filter(b => b.closest('.task-dec')).length,
      below: btns.every(b => box(b).top >= tb.bottom), inside: btns.every(b => box(b).right <= document.documentElement.clientWidth + 0.5 && box(b).left >= 0),
      afterAsk: (() => { const ask = document.querySelector('.task-dec .task-ask'); return !!ask && btns.every(b => box(b).top >= box(ask).bottom); })(),
    };
  }, LONG_OPTS);
  await p.goto(`http://localhost:${PORT}/v#/task/12`);
  await p.waitForSelector('.task-dec');
  await until(async () => (await p.$$('.task-dec button')).length >= 3);
  let hc = await headCheck(p);
  check('#12: the title keeps the full width of the page', hc.titleW >= hc.headW * 0.9, hc);
  check('#12: the title is a line or two, not a column of letters', hc.titleH <= hc.lineH * 2.5, hc);
  check('#12: its options are buttons in the question card, under the question', hc.btns === 3 && hc.inCard === 3 && hc.inRow === 0 && hc.below && hc.afterAsk, hc);
  await shot(p, 'desk-task-question-long-dark');
  await p.goto(`http://localhost:${PORT}/v#/task/12/log`);
  await p.waitForSelector('.task-tab[aria-current="page"]');
  await until(async () => (await p.$$('.task-head button')).length >= 3);
  hc = await headCheck(p);
  check('#12 off Overview: the title keeps the full width', hc.titleW >= hc.headW * 0.9 && hc.titleH <= hc.lineH * 2.5, hc);
  check('#12 off Overview: the options sit on their own row under the title', hc.btns === 3 && hc.inRow === 0 && hc.below, hc);
  await shot(p, 'desk-task-question-long-log-dark');
  await p.setViewportSize({ width: 760, height: 900 });
  await p.goto(`http://localhost:${PORT}/v#/task/12`);
  await until(async () => (await p.$$('.task-dec button')).length >= 3);
  hc = await headCheck(p);
  check('#12 narrow: the title keeps its width and the options wrap inside the page', hc.titleW >= hc.headW * 0.9 && hc.titleH <= hc.lineH * 3.5 && hc.inside && hc.below, hc);
  await p.setViewportSize({ width: 1440, height: 900 });

  // ---- a parked step: its need card with the facts and the details file ----
  await p.goto(`http://localhost:${PORT}/v#/task/1`);
  await p.waitForSelector('.task-need');
  check('a wide step says it reaches many people', /Reaches many people/.test(await p.textContent('.task-head')));
  check('the step shows its facts', /610 reviewer accounts/.test(await p.textContent('.task-need')));
  await p.click('.task-need button:has-text("Details")');
  await until(async () => /Rollout notes/.test(await p.textContent('.task-needmore')));
  check('Details reads the need file', /Rollout notes/.test(await p.textContent('.task-needmore')));
  await p.click('.task-acts .btn.primary');
  check('a wide step asks before it goes', status(1) === 'parked' && /reaches many people/i.test(await p.textContent('.task-head .err')), status(1));

  // ---- a new task: Drop asks twice ----
  await p.goto(`http://localhost:${PORT}/v#/task/11`);
  await p.waitForSelector('.task-acts');
  await p.click('.task-acts button:has-text("Drop")');
  await p.waitForTimeout(300);
  check('Drop asks first', status(11) === 'inbox', status(11));
  await p.click('.task-acts button:has-text("Yes, drop")');
  await until(() => status(11) === 'dropped');
  check('the second press drops it', status(11) === 'dropped', status(11));

  // ---- a finished task: Report first, then Files ----
  await p.goto(`http://localhost:${PORT}/v#/task/6`);
  await p.waitForSelector('.task-doc');
  check('a finished task opens on Report', (await p.textContent('.task-tab[aria-current="page"]')).startsWith('Report'));
  check('the report states its outcome', (await p.textContent('.task-doct')) === 'Monitors and a Home page are built; your monitors wait on keys');
  check('the report lists what changed', /Monitors run on the timer/.test(await p.textContent('.task-doc')));
  check('the full report is drawn', /Checks/.test(await p.textContent('.task-report')));
  await shot(p, 'desk-task-report-dark');
  await p.click('.task-tab:has-text("Files")');
  await p.waitForSelector('.task-fitem');
  const files = await p.$$eval('.task-fitem b', bs => bs.map(b => b.textContent));
  check('Files lists the report and the page', files.includes('report.md') && files.includes('index.html'), files);
  check('report.md reads as a page (#55)', !!(await p.$('.task-mdfile')));
  await p.click('.task-fbar button:has-text("Source")');
  check('… and Source shows it with line numbers', (await p.$$('.task-cl')).length > 3 && (await p.textContent('.task-cl .task-cn')) === '1');
  await shot(p, 'desk-task-files-dark');
  await p.click('.task-fitem:has-text("index.html")');
  await p.waitForSelector('iframe.task-frame');
  check('the page opens sandboxed', await p.$eval('iframe.task-frame', f => f.getAttribute('src') === '/pages/6/home-mockups/index.html' && f.getAttribute('sandbox') === 'allow-scripts'));
  await p.click('.task-tab:has-text("Report")');
  await p.waitForSelector('.task-doc');
  await p.click('.task-acts .btn.primary');
  await until(() => status(6) === 'done');
  check('Approve done settles #6', status(6) === 'done', status(6));

  // ---- a running task: the session log, live ----
  await p.goto(`http://localhost:${PORT}/v#/task/10/log`);
  await p.waitForSelector('.task-sesshd');
  const log = await p.evaluate(() => ({
    heads: [...document.querySelectorAll('.task-sesshd b')].map(b => b.textContent),
    live: [...document.querySelectorAll('.task-sesshd')].map(s => s.querySelector('.tasks-state').textContent),
    brief: [...document.querySelectorAll('.task-brief')].map(d => ({ open: d.open, sum: d.querySelector('summary').textContent })),
    tools: [...document.querySelectorAll('.task-tool b')].map(b => b.textContent),
    text: document.querySelector('.task-log').textContent,
    tabs: [...document.querySelectorAll('.task-tab')].map(t => t.textContent),
  }));
  check('one header per session, oldest first', JSON.stringify(log.heads) === '["p10-attend","q10-attend"]', log.heads);
  check('the live worker says so', log.live[1] === 'Live', log.live);
  check('the briefs are folded', log.brief.length === 2 && log.brief.every(b => !b.open && /Varys briefed the/.test(b.sum)), log.brief);
  check('tool steps are rows', ['Ran', 'Wrote', 'Read'].every(v => log.tools.includes(v)), log.tools);
  check('the worker\'s words are there', /WORKER-SAID/.test(log.text) && /PLANNER-SAID/.test(log.text));
  check('the tab counts sessions', log.tabs.some(t => t === 'Session log2'), log.tabs);
  check('it follows live', !!(await p.$('.task-follow')));
  await shot(p, 'desk-task-log-dark');
  appendFileSync(work, JSON.stringify(txRow('work-10', 99, ['said', 0, 'WORKER-NEW: the three primaries were closed for a local holiday.'])) + '\n');
  await until(async () => /WORKER-NEW/.test(await p.textContent('.task-log')), 10000);
  check('a new line arrives while it is open', /WORKER-NEW/.test(await p.textContent('.task-log')));
  // the same log beside the board (#35): following the end scrolls the panel, not the board behind it
  {
    const b = await ctx.newPage();
    b.on('pageerror', e => errors.push(String(e)));
    await b.setViewportSize({ width: 1200, height: 420 });
    await b.goto(`http://localhost:${PORT}/v#/`, { waitUntil: 'load' });
    await b.click('.lane-run .card[data-task="10"] .cstep');
    await b.click('.taskpane .task-tab:has-text("Session log")');
    await b.waitForSelector('.taskpane .task-sesshd');
    const at = () => b.evaluate(() => { const e = document.querySelector('.taskpane-body'); return { top: e.scrollTop, gap: e.scrollHeight - e.clientHeight - e.scrollTop, board: document.querySelector('.panel').scrollTop }; });
    await until(async () => (await at()).gap < 3 && (await at()).top > 0);
    const a0 = await at();
    appendFileSync(work, JSON.stringify(txRow('work-10', 100, ['said', 0, 'WORKER-PANEL: a line that arrives in the panel. '.repeat(12)])) + '\n');
    await until(async () => /WORKER-PANEL/.test(await b.textContent('.taskpane .task-log')), 10000);
    await b.waitForTimeout(200);
    const a1 = await at();
    check('the log in the panel follows its end; the board stays put', a0.top > 0 && a1.top > a0.top && a1.gap < 3 && a1.board === a0.board, { a0, a1 });
    await b.$eval('.taskpane-body', e => { e.scrollTop = 0; });
    await until(async () => /Paused/.test(await b.textContent('.taskpane .task-follow')));
    check('scrolling up in the panel pauses it', /Paused/.test(await b.textContent('.taskpane .task-follow')));
    await b.reload({ waitUntil: 'load' });
    await b.waitForSelector('.taskpane .task-sesshd');
    await b.waitForSelector('.board');  // drawn once /api/state is read, after the panel perhaps
    check('a reload keeps the panel over the board', await b.isVisible('.board') && await b.evaluate(() => location.hash) === '#/task/10/log');
    await b.setViewportSize({ width: 900, height: 700 });
    await b.waitForSelector('#main .task-sesshd');
    check('under 1000 px the task takes the page', !(await b.isVisible('.taskpane')) && !(await b.$('.board')));
    await b.setViewportSize({ width: 1200, height: 700 });
    await b.waitForSelector('.taskpane .task-sesshd');
    await b.goBack();
    await b.waitForSelector('.taskpane', { state: 'hidden' });
    check('… and back over 1000 px it is the panel again; Back closes it', await b.isVisible('.board'));
    await b.close();
  }
  await p.fill('.task-say textarea', 'Also cover Northvale, please.');
  await p.click('.task-say button[type="submit"]');
  await until(() => py(`print(any("Also cover Northvale" in (e["text"] or "") for e in con.execute("SELECT text FROM events WHERE task_id=10 AND kind='to-godfather'")))`) === 'True');
  check('the box goes to Varys, tagged with the task', py(`print(any("Also cover Northvale" in (e["text"] or "") for e in con.execute("SELECT text FROM events WHERE task_id=10 AND kind='to-godfather'")))`) === 'True');
  await p.click('.task-tab:has-text("Overview")');
  await p.waitForSelector('.task-now');
  check('Overview says what it is doing now', /checking holidays/.test(await p.textContent('.task-now')));
  // the side: Sessions and Files first, then Details and Links, the timeline last, newest step at the top (the operator, 22 and 23 Dec)
  const aside = await p.evaluate(async () => ({
    heads: [...document.querySelectorAll('.task-aside .task-sh')].map(h => h.textContent),
    shown: [...document.querySelectorAll('.task-aside .task-tl li .task-tlx > span:first-child')].map(s => s.textContent),
    api: ((await (await fetch('/api/task/10')).json()).timeline.entries).map(e => e.title),
  }));
  check('the side reads Sessions, Files, Details, Links, then Timeline', aside.heads.join() === ['Sessions', 'Files', 'Details', 'Links', 'Timeline'].filter(x => aside.heads.includes(x)).join()
    && ['Sessions', 'Files', 'Details', 'Timeline'].every(x => aside.heads.includes(x)), aside.heads);
  // the same order in the panel and in one column: Sessions and Files come before the long texts, by where they are on the screen
  const flow = async (pg, root) => pg.evaluate((root) => [...document.querySelectorAll(`${root} .task-grid :is(.task-now, .task-dec, .task-side, .task-saywrap, .task-doc, .sec)`)]
    .map(e => ({ n: e.matches('.task-side, .sec') ? e.querySelector('.task-sh, h2').textContent : e.className.split(' ')[0], y: e.getBoundingClientRect().top })).sort((a, b) => a.y - b.y).map(x => x.n), root);
  const inOrder = (got, want) => want.every(x => got.includes(x)) && JSON.stringify(got.filter(x => want.includes(x))) === JSON.stringify(want);
  {
    const b = await ctx.newPage();
    await b.goto(`http://localhost:${PORT}/v#/`, { waitUntil: 'load' });
    await b.click('.lane-run .card[data-task="10"] .cstep');
    await b.waitForSelector('.taskpane .task-side[data-side="sessions"]');
    const f = await flow(b, '.taskpane');
    check('the panel: now, Sessions, Files, the box, Details, Timeline', inOrder(f, ['task-now', 'Sessions', 'Files', 'task-saywrap', 'Details', 'Timeline']), f);
    check('a long answer stays inside its card on the board', await b.$$eval('.lane-needs .row', rs => rs.every(r => [...r.querySelectorAll('.btn')].every(x => x.getBoundingClientRect().right <= r.getBoundingClientRect().right - 4))));
    await shot(b, 'desk-panel-overview-dark');
    await b.goto('about:blank');
    await b.goto(`http://localhost:${PORT}/v#/task/6/report`, { waitUntil: 'load' });
    await b.waitForSelector('.task-doc');
    check('Files shows a page by its title', /Home mockups/.test(await b.textContent('.task-side[data-side="files"]')), await b.textContent('.task-side[data-side="files"]'));
    await b.setViewportSize({ width: 390, height: 844 });
    const r = await flow(b, '#main');
    check('one column, a report: Files before the report, the Timeline last', inOrder(r, ['Files', 'task-doc', 'Timeline']), r);
    await b.close();
  }
  check('the timeline shows the newest step first', aside.shown.length >= 2 && JSON.stringify(aside.shown) === JSON.stringify(aside.api.slice().reverse()), aside);
  await shot(p, 'desk-task-overview-dark');
  check('a missing task says so', await (async () => { await p.goto(`http://localhost:${PORT}/v#/task/999`); return until(async () => /no task #999/i.test(await p.textContent('#main'))); })());

  // light theme screenshots
  if (SHOTS) {
    const lp = await ctx.newPage();
    await lp.goto(`http://localhost:${PORT}/v?theme=light#/`, { waitUntil: 'load' }); await lp.waitForSelector('.board');
    await shot(lp, 'desk-docket-light');
    await lp.goto(`http://localhost:${PORT}/v?theme=light#/task/10/log`); await lp.waitForSelector('.task-sesshd');
    await shot(lp, 'desk-task-log-light');
    await lp.goto(`http://localhost:${PORT}/v?theme=light#/task/2`); await lp.waitForSelector('.task-dec');
    await shot(lp, 'desk-task-parked-light');
    await lp.close();
  }
  check('no page errors', errors.length === 0, errors);

  // ---- the phone, dark: nothing wider than the screen ----
  const mctx = await browser.newContext({ viewport: { width: 390, height: 844 }, colorScheme: 'dark', isMobile: true, hasTouch: true });
  await only(mctx);
  const m = await mctx.newPage();
  const merr = [];
  m.on('pageerror', e => merr.push(String(e)));
  for (const [hash, sel, name] of [['#/tasks', '.board', 'phone-docket-dark'], ['#/task/2', '.task-dec', 'phone-task-parked-dark'],
    ['#/task/10/log', '.task-sesshd', 'phone-task-log-dark'], ['#/task/6', '.task-doc', 'phone-task-report-dark'], ['#/task/6/files', '.task-fitem', 'phone-task-files-dark'], ['#/task/12', '.task-dec', 'phone-task-question-long-dark']]) {
    await m.goto(`http://localhost:${PORT}/v?theme=dark${hash}`, { waitUntil: 'load' });
    await m.waitForSelector(sel);
    await m.waitForTimeout(300);
    const w = await m.evaluate(() => document.documentElement.scrollWidth);
    check(`${hash}: nothing is wider than the phone`, w <= 390, w);
    await shot(m, name);
  }
  hc = await headCheck(m);
  check('#12 on the phone: the title keeps its width; the options wrap under the question', hc.titleW >= hc.headW * 0.9 && hc.btns === 3 && hc.inCard === 3 && hc.inside && hc.below && hc.gap < 40, hc);
  await m.goto(`http://localhost:${PORT}/v?theme=dark#/more`, { waitUntil: 'load' });
  await m.waitForSelector('.morelink');
  const more = await m.$$eval('.morelink', as => as.map(a => ({ t: a.textContent, href: a.getAttribute('href'), target: a.getAttribute('target') })));
  const mi = more.findIndex(x => /^Lists/.test(x.t));
  check('the phone\'s More has Canvases after Lists, in its own tab', mi >= 0 && more[mi + 1] && /^Canvases/.test(more[mi + 1].t) && more[mi + 1].target === '_blank' && more[mi + 1].href === 'http://127.0.0.1:8776/', more);
  await shot(m, 'phone-more-dark');
  check('dark tokens apply on the phone', await m.evaluate(() => getComputedStyle(document.body).backgroundColor) === 'rgb(23, 24, 27)', await m.evaluate(() => getComputedStyle(document.body).backgroundColor));
  check('the phone has the tab bar', await m.isVisible('.tabbar'));
  check('no page errors on the phone', merr.length === 0, merr);
} finally {
  if (browser) await browser.close();
  srv.kill(); sleeper.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_tasks_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_tasks_ui');
