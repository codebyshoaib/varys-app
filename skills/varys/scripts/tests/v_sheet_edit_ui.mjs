import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_sheet_edit_ui.mjs — #51: an edit to a Google Sheet Varys didn't make, as the operator sees it: every cell now and after on Home, on the
// task's page and in the chat; the button says how many cells; Yes and No settle only that edit; the cells are never in /api/state;
// nothing is wider than a phone. The cells are made up and written straight to the private file: Google isn't asked.
//
//   node tests/v_sheet_edit_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh)
// V_SHEET_SHOTS=<dir> keeps screenshots (desk, chat, phone).
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, rmSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-sheet-ui-'));
const PORT = 8879, GF = join(T, 'godfather');
const TX = join(T, 'main/projects', GF.replace(/[^A-Za-z0-9]/g, '-'), 'S1.jsonl');
for (const d of [join(T, 'main/sessions'), GF, dirname(TX), join(T, 'run/godfather')]) mkdirSync(d, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', XDG_RUNTIME_DIR: join(T, 'run') };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const py = (code, more = {}) => execFileSync('python3', ['-c', `import sys, os, time; sys.path[:0] = [${JSON.stringify(S)}, ${JSON.stringify(join(S, 'tests'))}]; import opq, opq_edit as ed; con = opq.db()\n${code}`], { env: { ...env, ...more }, encoding: 'utf8' }).trim();
const edit = (cells, more = {}) => Number(py(`cells = ${JSON.stringify(cells)}
for x in cells: x.update(new={"stringValue": x["new_text"]}, old={"stringValue": x["old_text"]} if x["old_text"] else None)
print(ed._record(con, "F" * 44, "write", False, {"title": "Visit plan", "tab": "January", "gid": 0, "sheet": "F" * 44, "cells": cells}, "work")["n"])`, more));
const st = (n) => py(`print(con.execute("SELECT n.status FROM needs n JOIN google_edits e ON e.need_id=n.id WHERE e.n=${n}").fetchone()[0])`);
const three = [{ r: 3, c: 2, old_text: 'Tuesday 13 January', new_text: 'Thursday 15 January' }, { r: 3, c: 3, old_text: '', new_text: 'Confirmed <b>by</b> the zebra desk' }, { r: 4, c: 2, old_text: 'x', new_text: 'averyveryverylongwordwithnospaces'.repeat(4) }];
const A = edit(three), B = edit(Array.from({ length: 23 }, (_, i) => ({ r: i, c: 0, old_text: `old ${i}`, new_text: `new ${i}` })));
py('con.execute("UPDATE tasks SET status=\'parked\' WHERE id=9")');
const C = edit(three.slice(0, 1), { OPQ_TASK: '9', OPQ_SESSION: 'q9-x' });
py(`import cc_rows as cc
cc.append(${JSON.stringify(TX)}, cc.user_turn("move the visit to Thursday", time.time() - 60, ${JSON.stringify(GF)}), cc.said("Edit ${A} changes 3 cells in Visit plan. Shall I?", time.time() - 50, ${JSON.stringify(GF)}))`);
execFileSync('tmux', ['new-session', '-d', '-s', 'varys', '-x', '160', '-y', '40', `python3 ${join(S, 'tests/fake_varys.py')} ${TX} ${join(T, 'ctl')} ${GF}`]);
const pane = execFileSync('tmux', ['list-panes', '-t', '=varys', '-F', '#{pane_pid}']).toString().trim();
writeFileSync(join(T, 'main/sessions', `${pane}.json`), JSON.stringify({ pid: Number(pane), sessionId: 'S1', cwd: GF, status: 'idle' }));

const shots = process.env.V_SHEET_SHOTS;
const shot = async (loc, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await loc.screenshot({ path: join(shots, name + '.png') }); } };
const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const get = (path) => execFileSync('curl', ['-s', `http://localhost:${PORT}${path}`], { encoding: 'utf8', maxBuffer: 1 << 26 });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/health`, '-o', '/dev/null']); return true; }, 15000);
  const state = get('/api/state');
  check('the state has the card and none of its words', state.includes(`(edit ${A})`) && !/zebra|Visit plan|Thursday 15/.test(state));
  check('the cells have an address of their own', JSON.parse(get(`/api/sheet-edit/${A}`)).cells.length === 3 && !!JSON.parse(get('/api/sheet-edit/999')).error);
  browser = await chromium.launch();
  const errors = [], open = async (hash, opts, theme) => { const p = await browser.newPage(opts); p.setDefaultTimeout(8000); p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`http://localhost:${PORT}/v?theme=${theme}${hash}`, { waitUntil: 'load' }); return p; };

  const p = await open('', { viewport: { width: 1440, height: 1000 } }, 'light');
  const row = (pg, n) => pg.locator('.row', { has: pg.locator(`.sheet-edit[data-edit="${n}"]`) });
  await row(p, A).locator('tbody tr').first().waitFor();
  const cells = await row(p, A).locator('tbody tr').evaluateAll(rs => rs.map(r => [...r.children].map(c => c.textContent)));
  check('Home shows each cell, now and after; the sheet\'s words as text', cells.length === 3 && cells[0].join('|') === 'C4|Tuesday 13 January|Thursday 15 January' && cells[1].join('|') === 'D4|(empty)|Confirmed <b>by</b> the zebra desk', cells);
  check('… its tag and its two buttons', await row(p, A).locator('.tag').first().textContent() === 'Sheet edit' && JSON.stringify(await row(p, A).locator('.actions button').allTextContents()) === JSON.stringify(['Yes, change 3 cells', 'No', 'Details']),
    [await row(p, A).locator('.tag').first().textContent(), await row(p, A).locator('.actions button').allTextContents()]);
  check('… the sheet by name, a link', /spreadsheets\/d\/F{44}/.test(await row(p, A).locator('.sheet-edit a').getAttribute('href')));
  await shot(row(p, A), 'home');
  check('a long edit shows ten first', await row(p, B).locator('tbody tr').count() === 10);
  await row(p, B).locator('button', { hasText: 'Show all 23' }).click();
  check('… then all', await row(p, B).locator('tbody tr').count() === 23);
  await row(p, B).locator('button', { hasText: /^No$/ }).click();
  check('No turns that one down', await until(() => st(B) !== 'open') && st(B) !== 'approved' && st(A) === 'open', [st(B), st(A)]);

  const t = await open('#/task/9', { viewport: { width: 1440, height: 1000 } }, 'light');
  await t.locator(`.sheet-edit[data-edit="${C}"] tbody tr`).first().waitFor();
  check('the task\'s page shows them too', /Thursday 15 January/.test(await t.locator(`.sheet-edit[data-edit="${C}"]`).first().textContent()));

  check('… with its own Yes and No', JSON.stringify(await t.locator('.sheet-edit-a button').allTextContents()) === JSON.stringify(['Yes, change 1 cell', 'No']), await t.locator('.sheet-edit-a button').allTextContents());
  const others = py('print(con.execute("SELECT count(*) FROM needs WHERE task_id=9 AND status=\'open\'").fetchone()[0])');
  check('#9 has another step waiting beside its edit', Number(others) >= 2, others);
  await t.locator('.sheet-edit-a .btn.primary').click();
  check('Yes there: that edit, not the task\'s other step', await until(() => st(C) === 'approved') && py('print(con.execute("SELECT count(*) FROM needs WHERE task_id=9 AND status=\'open\'").fetchone()[0])') === String(others - 1), [st(C), others]);

  const m = await open('', { viewport: { width: 390, height: 844 } }, 'dark');
  await row(m, A).locator('tbody tr').first().waitFor();
  check('nothing is wider than a phone', await m.evaluate(() => document.documentElement.scrollWidth <= 390) && await row(m, A).locator('.sheet-edit-w').evaluate(e => e.scrollWidth <= e.clientWidth + 1), await m.evaluate(() => document.documentElement.scrollWidth));
  await shot(row(m, A), 'phone');

  const c = await open('#/chat', { viewport: { width: 1440, height: 900 } }, 'dark');
  const card = c.locator(`.chat-card[data-edit-card="${A}"]`);
  await card.locator('tbody tr').first().waitFor();
  check('the chat shows the edit Varys names', await card.locator('tbody tr').count() === 3 && JSON.stringify(await card.locator('.actions button').allTextContents()) === JSON.stringify(['Yes, change 3 cells', 'No']), await card.textContent());
  await shot(card, 'chat');
  await card.locator('.btn.primary').click();
  check('Yes there approves that edit', await until(() => st(A) === 'approved'), st(A));
  check('… and Varys is told the one command', py('print(con.execute("SELECT text FROM messages ORDER BY id DESC LIMIT 1").fetchone()[0])').includes(`q sheet apply ${A}`));
  check('no page errors', errors.length === 0, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  try { execFileSync('tmux', ['kill-session', '-t', '=varys']); } catch { /* gone */ }
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.error('FAIL v_sheet_edit_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('ok v_sheet_edit_ui');
