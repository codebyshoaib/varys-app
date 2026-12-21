import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// needs_misses_ui.mjs — #20 in both dashboard views, on a throwaway dashboard (OPQ_NO_KICK: nothing is
// launched or typed into). A loose need (one with no task: Varys's, or a session of the operator's
// while they were away) has Approve and Close buttons that run `q approve --need` / `q decline --need`.
// #132: the Misses panel left the side. A red Problems button shows exactly /api/misses' problems (going on, and
// not a wait already in Needs you) and only while there are some; its list matches them; Stats › What slipped
// lists every miss of the range in its three groups. In the 3D view the chat fills the side under the buttons.
//
//   node tests/needs_misses_ui.mjs        PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'needs-ui-'));
const PORT = 8799;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION; delete env.OPQ_UNATTENDED;
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', `import sqlite3,time; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); ${code}; c.commit()`], { encoding: 'utf8' }).trim();
const needStatus = (id) => py(`print(c.execute('select status from needs where id=${id}').fetchone()[0])`);
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };

q('add', 'alpha: queued work');
q('add', 'beta: dropped with a step left', '--go');
q('drop', '2', 'not needed');
const now = Date.now() / 1000;
py(`c.execute("insert into needs(task_id, session, category, action, created_at) values (NULL, 'godfather', 'production', 'railway up --service bot', ${now - 3600})")`);   // 1
py(`c.execute("insert into needs(task_id, session, category, action, created_at) values (NULL, 'workspace', 'send', 'post the digest to #ops', ${now - 7200})")`); // 2
py(`c.execute("insert into needs(task_id, session, category, action, created_at) values (NULL, 'godfather', 'delete', 'rm -f ~/.local/state/x', ${now - 600})")`); // 3
py(`c.execute("insert into needs(task_id, session, category, action, created_at) values (NULL, 'godfather', 'production', 'q ok 7', ${now - 300})")`); // 4
py(`c.execute("insert into needs(task_id, session, category, action, created_at) values (2, 'q2-beta', 'production', 'git push origin main', ${now - 9000})")`); // 5

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
const missesApi = async (since) => (await (await fetch(`http://localhost:${PORT}/api/misses?since=${since}`)).json());
const looseCards = (p, sel) => p.$$eval(sel, els => els.map(e => ({ id: Number(e.dataset.need || 0), text: e.innerText,
  buttons: [...e.querySelectorAll('button')].map(b => b.textContent.trim()) })));
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  const errors = [];
  for (const view of ['classic', '3d']) {
    const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    p.setDefaultTimeout(8000);
    p.on('pageerror', e => errors.push(`${view}: ${e}`));
    p.on('dialog', d => d.accept(view === 'classic' ? 'done by hand' : 'superseded'));
    await p.goto(`http://localhost:${PORT}/${view === '3d' ? '3d' : 'text'}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await p.waitForTimeout(2500);
    await p.click('#side-btns [data-side="needs"]');  // #132: Needs you opens from its button
    await p.waitForSelector('#needs .nd');
    const sel = '#needs .nd.loose';  // #43: one row per need with no task
    let cards = await looseCards(p, sel);
    const open = Number(py(`print(c.execute("select count(*) from needs where status='open' and task_id is null").fetchone()[0])`));
    check(`${view}: every open loose need has a card`, cards.length === open, cards.length);
    check(`${view}: each card names its need and session`, cards.every(c => /need \d+/i.test(c.text) && /godfather|workspace/i.test(c.text)), cards.map(c => c.text.slice(0, 60)));
    check(`${view}: each has Approve and Close`, cards.length > 0 && cards.every(c => c.buttons.includes('Approve') && c.buttons.some(b => /^Close/.test(b))), cards.map(c => c.buttons));
    const [a, b] = view === 'classic' ? [1, 2] : [3, 4];
    await p.click(`${sel}[data-need="${a}"] button.primary`);
    check(`${view}: Approve runs q approve --need`, await until(() => needStatus(a) === 'approved'), needStatus(a));
    check(`${view}: …and the session may do it for 3 hours`, Number(py(`print(c.execute("select count(*) from session_approvals where need_id=${a} and expires_at>?", (time.time()+10700,)).fetchone()[0])`)) === 1);
    await p.waitForTimeout(800);
    await p.click(`${sel}[data-need="${b}"] .nd-main`);  // the row opens: Close… is behind the tap
    await p.click(`${sel}[data-need="${b}"] .nd-drawer button.danger`);
    check(`${view}: Close runs q decline --need with the words`, await until(() => needStatus(b) === 'declined'), needStatus(b));
    const ev = py(`print(c.execute("select text from events where kind='need-declined' order by id desc").fetchone()[0])`);
    check(`${view}: …the words are kept`, ev.includes(view === 'classic' ? 'done by hand' : 'superseded'), ev);
    await p.waitForTimeout(1200);
    cards = await looseCards(p, sel);
    check(`${view}: decided needs leave the list`, !cards.some(c => [a, b].includes(c.id)), cards.map(c => c.id));
    await p.keyboard.press('Escape');
    // #132: no Misses panel on the side; Problems shows /api/misses' problems, only while there are some
    check(`${view}: no Misses panel`, await p.$('#misses') === null && await p.$('#miss-h') === null);
    const api = await missesApi('1d');
    const probBtn = `#side-btns [data-side="problems"]`;
    // (the first pass still has loose needs waiting; by the second, both views have decided them)
    check(`${view}: the test has a problem going on${view === 'classic' ? ' and waits that repeat Needs you' : ''}`,
      api.problems.length >= 1 && (view !== 'classic' || api.misses.some(m => m.live && m.group === 'waited')), api.problems.map(m => m.kind));
    check(`${view}: … Problems shows with their count`, await p.isVisible(probBtn) && (await p.textContent(`${probBtn} b`)) === String(api.problems.length),
      [await p.isVisible(probBtn), await p.textContent(`${probBtn} b`).catch(() => '')]);
    await p.click(probBtn);
    await p.waitForSelector('#problems .miss');
    const shown = await p.$$eval('#problems .miss', els => els.map(e => e.dataset.key));
    check(`${view}: its list is exactly the problems`, JSON.stringify(shown) === JSON.stringify(api.problems.map(m => m.key)), [shown, api.problems.map(m => m.key)]);
    check(`${view}: … never a wait that is in Needs you`, !api.problems.some(m => m.group === 'waited'), api.problems);
    await p.keyboard.press('Escape');
    // Stats › What slipped: every miss of the range, by group
    await p.click('#stats-btn');
    await p.waitForSelector('#st-slipped details', { timeout: 15000 });
    const card = await p.$$eval('#st-slipped details', ds => ds.map(d => { d.open = true; return [d.dataset.group, [...d.querySelectorAll('.miss')].map(m => m.dataset.key)]; }));
    const want = ['broke', 'routine', 'waited'].map(g => [g, api.misses.filter(m => m.group === g).map(m => m.key)]);
    check(`${view}: Stats › What slipped lists /api/misses in Broke, Routine, Waited on you`, JSON.stringify(card) === JSON.stringify(want), { card, want });
    await p.keyboard.press('Escape');
    if (view === '3d') {
      const lay = await p.evaluate(() => { const side = document.getElementById('side'), r = side.getBoundingClientRect();
        const log = document.querySelector('#gf-dock-host #chat-log').getBoundingClientRect();
        return { first: side.firstElementChild.id, logShare: log.height / r.height }; });
      check('3d: the buttons sit at the top of the side', lay.first === 'side-btns', lay);
      check('3d: the chat fills the side under them', lay.logShare > 0.5, lay);
      await p.setViewportSize({ width: 390, height: 844 });
      await p.waitForTimeout(800);
      const sx = await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
      check('3d narrow: no sideways scroll', sx);
    }
    await p.close();
  }
  check('no page errors', errors.length === 0, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('needs/misses ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('needs/misses ui ok (classic + 3d: loose needs approved and closed from their cards; Problems and Stats › What slipped match /api/misses in both; the chat fills the 3D side)');
