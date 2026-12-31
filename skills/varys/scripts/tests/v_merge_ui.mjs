import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_merge_ui.mjs — #102: "Merge into main?" as the operator sees it, on real throwaway repos: the card on Home with its numbers and its
// two answers; Merge merges and the task goes to Done?; a conflict is said, main stays; Keep the branch; the task's page with the commits
// and files; beside another step it has its own answers; nothing is wider than a phone.
//
//   node tests/v_merge_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh)
// SHOTS=<dir> keeps screenshots (desk, page, phone).
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync, mkdirSync, realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = realpathSync(mkdtempSync(join(tmpdir(), 'v-merge-ui-')));
const PORT = 8881;
for (const d of ['main/sessions', 'godfather', 'run', 'state/made', 'src/recipes']) mkdirSync(join(T, d), { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\nWORKTREE_CLEAN=on\n`);
writeFileSync(join(process.env.HOME, '.gitconfig'), '[user]\n name = t\n email = t@t\n[init]\n defaultBranch = main\n');
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', XDG_RUNTIME_DIR: join(T, 'run') };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const py = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq; con = opq.db()\n${code}`], { env, encoding: 'utf8' }).trim();
const R = join(T, 'src/recipes');
const git = (at, ...a) => execFileSync('git', ['-C', at, ...a], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
const commit = (at, f, text) => { writeFileSync(join(at, f), text); git(at, 'add', f); git(at, 'commit', '-qm', `Add ${f}`); };
git(R, 'init', '-q'); commit(R, 'app.txt', 'one\n');
const finish = (id, title, branch, files, step) => {
  const wt = `${R}-wt-${branch}`;
  py(`con.execute("INSERT INTO tasks(id,title,status,created_at,updated_at) VALUES (${id},?,'running',?,?)", (${JSON.stringify(title)}, opq.now(), opq.now()))`);
  git(R, 'worktree', 'add', '-q', '-b', branch, wt);
  for (const [f, text] of files) commit(wt, f, text);
  writeFileSync(join(T, 'state/made', `${id}.json`), JSON.stringify({ paths: [wt], branches: [branch] }));
  const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env: { ...env, OPQ_ROLE: 'worker', OPQ_TASK: String(id) }, encoding: 'utf8' });
  if (step) q('need', String(id), 'Installs it; nothing else changes.', '--ask', step, '--risk', 'low');
  q('done', String(id), '--outcome', 'It works on the phone');
};
finish(204, 'Recipe app: shopping list', 'list', [['a.txt', 'a'], ['b.txt', 'b'], ['c.txt', 'c']]);
finish(205, 'Recipe app: new title', 'title', [['app.txt', 'mine\n']]);
finish(206, 'Recipe app: dark mode', 'dark', [['dark.txt', 'd']]);
finish(207, 'Recipe app: installer', 'inst', [['inst.txt', 'i']], 'Install the app');
commit(R, 'app.txt', 'theirs\n');
const st = (id) => py(`print(con.execute("SELECT status FROM tasks WHERE id=${id}").fetchone()[0])`);

const shots = process.env.SHOTS;
const shot = async (loc, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await loc.screenshot({ path: join(shots, `merge-${name}.png`) }); } };
const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/health`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const errors = [], open = async (hash, opts, theme) => { const p = await browser.newPage(opts); p.setDefaultTimeout(8000); p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`http://localhost:${PORT}/v?theme=${theme}${hash}`, { waitUntil: 'load' }); return p; };
  const p = await open('', { viewport: { width: 1440, height: 1000 } }, 'light');
  const row = (pg, id) => pg.locator(`.row[data-task="${id}"]`);
  const toast = (pg, re) => until(async () => re.test((await pg.locator('body').textContent()) || ''));
  await row(p, 204).waitFor();
  check('the card: its tag, question and line', await row(p, 204).locator('.tag').first().textContent() === 'Merge' && await row(p, 204).locator('h3').textContent() === 'Merge into main?'
    && await row(p, 204).locator('.why').textContent() === 'Recipe app: shopping list. 3 commits, 3 files, no conflicts.', await row(p, 204).textContent());
  check('… its answers', JSON.stringify(await row(p, 204).locator('.actions button').allTextContents()) === JSON.stringify(['Merge', 'Keep the branch', 'Details']), await row(p, 204).locator('.actions button').allTextContents());
  await shot(row(p, 204), 'desk');

  const t = await open('#/task/204', { viewport: { width: 1440, height: 1000 } }, 'light');
  await t.locator('.task-need').waitFor();
  await t.locator('.task-need button', { hasText: 'Details' }).click();
  await t.locator('.task-needmore', { hasText: 'Add c.txt' }).waitFor();
  check('the task\'s page: one pair of answers, the commits and files under Details', await t.locator('button', { hasText: /^Keep the branch$/ }).count() === 1 && await t.locator('button', { hasText: /^Merge$/ }).count() === 1
    && /b\.txt/.test(await t.locator('.task-needmore').textContent()), await t.locator('.task-need').textContent());
  await shot(t.locator('main').first(), 'page');

  const m = await open('', { viewport: { width: 390, height: 844 } }, 'dark');
  await row(m, 204).waitFor();
  check('nothing is wider than a phone', await m.evaluate(() => document.documentElement.scrollWidth <= 390), await m.evaluate(() => document.documentElement.scrollWidth));
  await shot(row(m, 204), 'phone');

  await row(p, 204).locator('button', { hasText: /^Merge$/ }).click();
  check('Merge: merged, and the task waits at Done?', await until(() => st(204) === 'done_check') && git(R, 'log', '-1', '--format=%s', 'main') === 'Merge list: Recipe app: shopping list (#204)', [st(204), git(R, 'log', '-1', '--format=%s', 'main')]);
  check('… and the app says so', await toast(p, /merged list into main\./i));
  const main = git(R, 'rev-parse', 'main');
  await row(p, 205).locator('button', { hasText: /^Merge$/ }).click();
  check('a conflict: the app says so, main stays, the worker goes on', await toast(p, /not merged: a conflict in app\.txt/i) && await until(() => st(205) === 'ready') && git(R, 'rev-parse', 'main') === main, [st(205)]);
  await row(p, 206).locator('button', { hasText: 'Keep the branch' }).click();
  check('Keep the branch: nothing merged, the task waits at Done?', await until(() => st(206) === 'done_check') && git(R, 'rev-parse', 'main') === main, st(206));

  const b = await open('#/task/207', { viewport: { width: 1440, height: 1000 } }, 'light');
  await b.locator('.sheet-edit-a').waitFor();
  check('beside another step: its own answers, inside its card', JSON.stringify(await b.locator('.sheet-edit-a button').allTextContents()) === JSON.stringify(['Merge', 'Keep the branch']), await b.locator('.sheet-edit-a button').allTextContents());
  await b.locator('.sheet-edit-a .btn.primary').click();
  check('… merged there, the other step still waits', await until(() => git(R, 'rev-parse', 'main') !== main) && st(207) === 'parked', st(207));
  check('no page errors', errors.length === 0, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_merge_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_merge_ui');
