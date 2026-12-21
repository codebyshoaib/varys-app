import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// since_ui.mjs — #196 on a throwaway dashboard, both views, at the desk and on a phone. Under the side's buttons, one small line:
//   Since you last wrote (19:55, 3h ago): 2 finished · 1 went live · 1 needs you
// from /api/state's `since` (opq_since.brief); "nothing new" when nothing happened; no line before any message is on
// record. It follows the state as it changes, and never pushes the page wider than a phone. SHOTS=<folder> also saves
// screenshots.
//
//   node tests/since_ui.mjs        PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'since-ui-'));
const PORT = 8836;
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDONE_APPROVAL=off\nVIEW=2d\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const q = (args, extra) => execFileSync('python3', [join(S, 'q'), ...args], { env: { ...env, ...(extra || {}) }, encoding: 'utf8' });
const W = (id) => ({ OPQ_ROLE: 'worker', OPQ_TASK: String(id), OPQ_SESSION: `q${id}-x` });
const py = (code) => execFileSync('python3', ['-c', `import sqlite3,time,json; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); ${code}; c.commit()`], { encoding: 'utf8' }).trim();
const maxId = () => Number(py(`print(c.execute('select max(id) from tasks').fetchone()[0])`));
const add = (title, ...flags) => { q(['add', title, ...flags]); return maxId(); };
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };

// the queue: nothing the operator wrote is on record yet; a task already finished
const old = add('Old work', '--go');
q(['done', String(old), '--outcome', 'Done before.'], W(old));
const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
const api = async (path) => (await (await fetch(`http://localhost:${PORT}${path}`)).json());
const mark = (sec) => py(`c.execute("insert into kv(k, v) values ('operator_writes', ?) on conflict(k) do update set v=excluded.v", (json.dumps([[time.time() - ${sec}, 'chat']]),))`);
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  check('no message on record: no since in the state', (await api('/api/state')).since === null);
  for (const [view, path, width] of [['text', '/text', 1440], ['2d', '/2d', 1440], ['2d phone', '/2d', 390], ['text phone', '/text', 390]]) {
    mark(3 * 3600 + 60);
    py(`c.execute("delete from transitions where at > ?", (time.time() - 3 * 3600,))`);
    const p = await browser.newPage({ viewport: { width, height: width < 600 ? 844 : 1000 } });
    p.setDefaultTimeout(8000);
    const errors = []; p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await p.waitForTimeout(2000);
    const line = () => p.$eval('#side-btns .gf-since', el => (el.hidden ? '' : el.textContent)).catch(() => '');
    const reload = () => p.evaluate(() => (typeof load === 'function' ? load(true) : (needsSig = '', loadState())));
    check(`${view}: the line under the side's buttons, with the time and how long ago`,
      await until(async () => /^Since you last wrote \(\d\d:\d\d, 3h ago\): nothing new$/.test(await line())), await line());
    // work moves in the window: one finishes live, one asks a question, one starts
    const a = add(`Ship it (${view})`, '--go'), b = add(`Pick one (${view})`, '--go'), c = add(`Build it (${view})`, '--go');
    q(['done', String(a), '--outcome', 'Shipped.', '--live', 'production'], W(a));
    q(['park', String(b), 'Which one?', '--ask', 'CSV or XLSX?', '--option', 'CSV', '--option', 'XLSX'], W(b));
    py(`c.execute("update tasks set status='running', started_at=?, updated_at=? where id=${c}", (time.time(), time.time()))`);
    await reload();
    const st = await api('/api/state');
    check(`${view}: the state counts them`, JSON.stringify(st.since.counts) === JSON.stringify({ finished: 1, live: 1, started: 1, needs: 1, sends: 0, dropped: 0, lists: 0 }), st.since);  // #276: list changes too
    check(`${view}: … and the line says so`, await until(async () => (await line()).endsWith('): 1 finished · 1 went live · 1 started · 1 needs you')), await line());
    if (SHOTS) await p.screenshot({ path: join(SHOTS, `since-${view.replace(' ', '-')}.png`) });
    check(`${view}: the time is bold, the counts plain`, await p.$eval('#side-btns .gf-since b', el => el.textContent).catch(() => '') === (await line()).split(': ')[0] + ':');
    const box = await p.$eval('#side-btns .gf-since', el => { const r = el.getBoundingClientRect(), s = el.parentElement.getBoundingClientRect(),
      bt = el.parentElement.querySelector('.gf-sb').getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, btn: bt.bottom, pr: s.right }; });
    check(`${view}: it sits under the buttons, inside the side`, box.top >= box.btn - 1 && box.right <= box.pr + 1, box);
    if (width < 600) {
      const wide = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      check(`${view}: no sideways scroll on a phone`, wide <= 1, wide);
    }
    // they write again, after those moves (made an hour ago here): the line starts over
    py(`c.execute("update transitions set at = at - 3600 where at > ?", (time.time() - 600,))`);
    mark(20 * 60);
    await reload();
    check(`${view}: they wrote 20 min ago: since then, nothing new`, await until(async () => /^Since you last wrote \(\d\d:\d\d, 20 min ago\): nothing new$/.test(await line())), await line());
    check(`${view}: no page errors`, errors.length === 0, errors);
    await p.close();
  }
} catch (e) {
  fails.push(`crashed: ${e && e.stack || e}`);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log(fails.map(f => 'FAIL ' + f).join('\n')); process.exit(1); }
console.log('since ui ok');
