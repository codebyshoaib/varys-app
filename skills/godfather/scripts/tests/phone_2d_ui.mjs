import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// phone_2d_ui.mjs — #310: the phone's 2D page on a busy day,
// at 360, 390 and 412 px (an Android phone: touch, its user agent), against a throwaway dashboard (phone_env.cjs):
//   squashed   with more lanes than the screen holds, no row shrinks to fit: rows never overlap, each holds its blocks,
//              the page scrolls (before, a row squashed to its min-height drew its blocks over the next lane)
//   ticks      a worker's steps (a running task's progress, its updated_at: the stream's "queue" event) and Varys going
//              idle ↔ working leave every lane's row the same node: nothing drawn again, no scroll set by hand (before,
//              the whole page was rebuilt on every one, every few seconds on a busy day)
//   a change   a task that moves lane redraws those two rows only, in their place; the scroll stays
//   jumps      the account bars keep their width when Varys's word changes ("idle", "working · 47%")
//   scroll     where the page was scrolled to survives the chat and back, Lists and back, a task pane opened and closed
//   rotation   landscape and back: nothing wider than the screen, no row overlapping
//   keyboard   the page asks Android to shrink it for the keyboard (interactive-widget=resizes-content), and at the
//              shrunk height the rows still don't overlap and the chat's box sits on the bottom edge
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/phone_2d_ui.mjs   (in tests/sandbox.sh: it starts tmux)
// PHONE_SHOTS=<dir> keeps screenshots; PHONE_VIDEO=<dir> records the 390 px run.
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness, fullDay, clipped } = require('./phone_env.cjs');

const E = await setup('phone-2d');
fullDay(E);
const { check, waitFor, sleep, fails } = harness();
const shots = process.env.PHONE_SHOTS, video = process.env.PHONE_VIDEO;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
E.py(`import opq
con = opq.db(); t = time.time() - 7200
def task(title, status, prio=2, **kw):
    con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, size, prio, started_at, finished_at, progress, session, session_account) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (title, title, status, t, t, "M", prio, kw.get("started"), kw.get("finished"), kw.get("progress"), kw.get("session"), kw.get("acct")))
for i in range(22): task(f"Up next {i}: move the weekly attendance export to the new bucket", "ready", prio=i % 4)
for i in range(12): task(f"Inbox {i}", "inbox")
for i in range(3): task(f"Planning {i}", "planning", session="p", acct="main")
for i in range(4): task(f"Running {i}", "running", started=t, progress=f"step {i}", session="w", acct="main")
for i in range(30): task(f"Done {i}", "done", finished=time.time() - i * 20000)
task("Finished, waits for the OK", "done_check", session="w", acct="main")
import opq_lists as L  # #392: the first row is your lists
L.new_list(con, "Lane demo", slug="lane", who="godfather")
for i in range(7): L.add_item(con, "lane", f"List item {i}: a thing to do", who="you", actor="operator")
L.wait(con, "lane", 3, "you", who="godfather")
con.commit()`);
// a worker's step: its progress and updated_at change (the stream's "queue" event), nothing the 2D page draws
const step = (k) => E.py(`import opq
con = opq.db(); r = con.execute("SELECT id FROM tasks WHERE status='running' ORDER BY id LIMIT 1").fetchone()[0]
con.execute("UPDATE tasks SET updated_at=?, progress=? WHERE id=?", (time.time(), "step ${k}: copying the files", r)); con.commit()`);
// Varys's session, busy or idle (its status file, as Claude Code writes it)
const gfIs = (status) => E.py(`import glob, json
for f in glob.glob(${JSON.stringify(E.T + '/main/sessions/*.json')}):
    d = json.load(open(f)); d["status"] = ${JSON.stringify(status)}; json.dump(d, open(f, "w"))`);

const UA = 'Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36';
// rows in order, none over the next, each holding what it draws
const rowsOk = (page) => page.evaluate(() => {
  const rows = [...document.querySelectorAll('#fl-body > *')], out = [];
  rows.forEach((r, i) => {
    const b = r.getBoundingClientRect();
    if (r.scrollHeight > r.clientHeight + 1) out.push(`${r.dataset.part || r.className}: its content ${r.scrollHeight} px in ${r.clientHeight}`);
    const n = rows[i + 1]; if (n && n.getBoundingClientRect().top < b.bottom - 0.5) out.push(`${r.dataset.part} overlaps ${n.dataset.part}`);
  });
  return out.length ? out : true;
});
const fits = (page) => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 && innerWidth <= screen.width + 1);
// the rows as nodes, to tell a row drawn again from one left alone
const mark = (page) => page.evaluate(() => { window.__rows = new Map([...document.querySelectorAll('#fl-body > *')].map(r => [r.dataset.lane || 'inst', r])); window.__scrolls = 0;
  document.getElementById('fl-body').addEventListener('scroll', () => window.__scrolls++); });
const redrawn = (page) => page.evaluate(() => [...document.querySelectorAll('#fl-body > *')].filter(r => window.__rows.get(r.dataset.lane || 'inst') !== r).map(r => r.dataset.lane || 'inst'));
const scrolled = (page) => page.evaluate(() => document.getElementById('fl-body').scrollTop);

const browser = await chromium.launch({ channel: 'chromium' });
try {
  for (const [w, hgt] of [[390, 844], [360, 780], [412, 915]]) {
    const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, deviceScaleFactor: 2.6, isMobile: true, hasTouch: true, userAgent: UA,
      ...(video && w === 390 ? { recordVideo: { dir: video, size: { width: w, height: hgt } } } : {}) });
    const page = await ctx.newPage();
    const errors = []; page.on('pageerror', e => errors.push(String(e)));
    await page.goto(E.base + '/m');
    await waitFor(() => page.evaluate(() => window.GFM && GFM.state()));
    if (await page.evaluate(() => GFM.page() === 'home')) await page.tap('#p-home .m-sw [data-view="2d"]');  // the phone opens on 2D from then on
    await waitFor(() => page.evaluate(() => GFM.page() === 'flat' && document.querySelectorAll('#fl-body .fl-b').length > 30));
    await sleep(300);
    await shot(page, `2d-${w}`);
    // squashed
    check(`${w}: rows don't overlap and each holds its blocks`, await rowsOk(page) === true, await rowsOk(page));
    check(`${w}: the page scrolls (more lanes than the screen)`, await page.evaluate(() => { const b = document.getElementById('fl-body'); return b.scrollHeight > b.clientHeight + 40; }));
    check(`${w}: nothing cut off or spilling out`, !(await clipped(page, ['#p-flat'])).length, await clipped(page, ['#p-flat']));
    check(`${w}: nothing wider than the screen`, await fits(page));
    // ticks: a worker's steps, scrolled half way
    const at = await page.evaluate(() => { const b = document.getElementById('fl-body'); b.scrollTop = Math.floor((b.scrollHeight - b.clientHeight) / 2); return b.scrollTop; });
    check(`${w}: scrolled half way (${at} px)`, at >= 40, at);
    await sleep(200);
    await mark(page);
    for (let k = 0; k < 3; k++) { step(k); await sleep(2700); }  // the stream looks every 2 s; the refresh comes 0.4 s after
    check(`${w}: a worker's steps redraw nothing on the 2D page`, (await redrawn(page)).length === 0, await redrawn(page));
    check(`${w}: … and set no scroll`, await page.evaluate(() => window.__scrolls) === 0 && await scrolled(page) === at, [await page.evaluate(() => window.__scrolls), await scrolled(page), at]);
    // jumps: Varys idle ↔ working
    const bars = () => page.evaluate(() => [...document.querySelectorAll('.fl-inst > *')].map(e => Math.round(e.getBoundingClientRect().width)));
    const before = await bars();
    gfIs('busy');
    await waitFor(() => page.evaluate(() => /working/.test(document.querySelector('.fl-gf small').textContent)), 8000);
    check(`${w}: Varys's word changed on the page`, await page.evaluate(() => /working/.test(document.querySelector('.fl-gf small').textContent)));
    check(`${w}: the account bars keep their width when it does`, JSON.stringify(await bars()) === JSON.stringify(before), [before, await bars()]);
    check(`${w}: … and only the instruments were drawn again`, JSON.stringify(await redrawn(page)) === '["inst"]', await redrawn(page));
    gfIs('idle');
    await waitFor(() => page.evaluate(() => !/working/.test(document.querySelector('.fl-gf small').textContent)), 8000);
    // a change: a task moves from Up next to Running
    await mark(page);
    E.py(`import opq
con = opq.db(); r = con.execute("SELECT id FROM tasks WHERE status='ready' ORDER BY id LIMIT 1").fetchone()[0]
con.execute("UPDATE tasks SET status='running', updated_at=?, session='w2', session_account='main', started_at=? WHERE id=?", (time.time(), time.time(), r)); con.commit()`);
    await waitFor(() => page.evaluate(() => [...document.querySelectorAll('#fl-body > *')].some(r => window.__rows.get(r.dataset.part) !== r)), 8000);
    await sleep(300);
    check(`${w}: a task that moves lane redraws its two lanes only`, JSON.stringify((await redrawn(page)).sort()) === '["ready","running"]', await redrawn(page));
    const order = await page.evaluate(() => [...document.querySelectorAll('#fl-body > *')].map(r => r.dataset.lane || 'inst').join());
    check(`${w}: … in their place, the scroll where it was`, order === 'inst,lists,planning,plan_ready,ready,running,parked,done_check,done' && await scrolled(page) === at, [order, await scrolled(page), at]);
    // #392: the first row is your lists (the top four, real 44 px ticks, Undo), Inbox's tasks wait in Planning, Done? stands before Done
    const ls = await page.evaluate(() => { const r = document.querySelector('#fl-body .fl-row[data-lane="lists"]');
      return { tks: [...r.querySelectorAll('.fl-tk')].map(b => { const x = b.getBoundingClientRect(); return [Math.round(x.width), Math.round(x.height)]; }),
        you: [...r.querySelectorAll('.fl-li')].map(e => e.classList.contains('you')), more: r.querySelector('.fl-lmore').textContent, name: r.querySelector('.fl-name').textContent }; });
    check(`${w}: the LISTS row shows four items, each with a real 44 px tick`, ls.tks.length === 4 && ls.tks.every(([a, b]) => a >= 44 && b >= 44), ls);
    check(`${w}: … what waits on you first, then "+N more · Open Lists ›"`, ls.you[0] === true && /^\+\d+ more · Open Lists/.test(ls.more) && /^Lists\s*\d+$/i.test(ls.name.replace(/\s+/g, ' ')), ls);
    const pl = await page.evaluate(() => [...document.querySelectorAll('#fl-body .fl-row[data-lane="planning"] .fl-b')].map(b => b.className));
    check(`${w}: Planning holds the inbox cubes (pale) and the planner's own (dark)`, pl.length === 15 && pl.filter(c => /queued/.test(c)).length === 12 && pl.filter(c => /work/.test(c)).length === 3, pl);
    const dqr = await page.evaluate(() => { const r = [...document.querySelectorAll('#fl-body > *')], i = r.findIndex(e => e.dataset.lane === 'done_check'); return { before: r[i + 1] && r[i + 1].dataset.lane, n: document.querySelectorAll('#fl-body .fl-dq .fl-b.dq').length, inYou: !!document.querySelector('#fl-body .fl-row[data-lane="plan_ready"] .fl-b.dq') }; });
    check(`${w}: Done? is a row of its own just before Done, not in Your call`, dqr.before === 'done' && dqr.n === 1 && !dqr.inYou, dqr);
    await page.tap('#fl-body .fl-lists .fl-li .fl-tk');
    check(`${w}: a tick shows at once, struck through, with an Undo`, await page.evaluate(() => !!document.querySelector('#fl-body .fl-li.ticked .fl-undo')));
    await page.tap('#fl-body .fl-li.ticked .fl-undo');
    check(`${w}: Undo takes it back (nothing was written)`, await page.evaluate(() => !document.querySelector('#fl-body .fl-li.ticked')));
    await page.evaluate((a) => { document.getElementById('fl-body').scrollTop = a; }, at);  // the taps scrolled it into view: back to where the next checks expect it
    await sleep(200);
    // scroll: the chat and back, Lists and back, a task pane
    await page.tap('.m-gfbar');
    await waitFor(() => page.evaluate(() => GFM.page() === 'chat'));
    await sleep(300);
    await page.tap('#m-back');
    await waitFor(() => page.evaluate(() => GFM.page() === 'flat'));
    await sleep(200);
    check(`${w}: the scroll survives the chat and back`, await scrolled(page) === at, [await scrolled(page), at]);
    await page.evaluate(() => GFM.show('lists'));
    await waitFor(() => page.evaluate(() => GFM.page() === 'lists'));
    await page.evaluate(() => history.back());
    await waitFor(() => page.evaluate(() => GFM.page() === 'flat'));
    check(`${w}: … and Lists and back`, await scrolled(page) === at, [await scrolled(page), at]);
    await page.tap('#fl-body .fl-row[data-lane="running"] .fl-b');
    await waitFor(() => page.evaluate(() => !!document.querySelector('dialog.task-pane[open]')));
    await sleep(300);
    await shot(page, `pane-${w}`);
    await page.keyboard.press('Escape');  // a phone's back closes a dialog (a close request)
    await waitFor(() => page.evaluate(() => !document.querySelector('dialog[open]')));
    check(`${w}: … and a task pane opened and closed`, await page.evaluate(() => GFM.page()) === 'flat' && await scrolled(page) === at, [await scrolled(page), at]);
    // rotation
    await page.setViewportSize({ width: hgt, height: w });
    await sleep(500);
    await shot(page, `landscape-${w}`);
    check(`${w}: landscape: nothing wider than the screen`, await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    check(`${w}: landscape: rows don't overlap`, await rowsOk(page) === true, await rowsOk(page));
    await page.setViewportSize({ width: w, height: hgt });
    await sleep(500);
    check(`${w}: portrait again: rows don't overlap, nothing wider`, await rowsOk(page) === true && await fits(page));
    // the keyboard: Android shrinks the page for it (as an iPhone does); at that height nothing overlaps
    check(`${w}: the page asks Android to shrink it for the keyboard`, /interactive-widget=resizes-content/.test(await page.getAttribute('meta[name=viewport]', 'content')));
    await page.setViewportSize({ width: w, height: Math.round(hgt * 0.55) });
    await sleep(500);
    check(`${w}: keyboard up: 2D rows don't overlap`, await rowsOk(page) === true, await rowsOk(page));
    await page.evaluate(() => GFM.show('chat'));
    await waitFor(() => page.evaluate(() => GFM.page() === 'chat'));
    await sleep(400);
    await shot(page, `keyboard-chat-${w}`);
    check(`${w}: keyboard up: the chat's box sits on the bottom edge`, await page.evaluate(() => Math.abs(document.getElementById('chat-form').getBoundingClientRect().bottom - innerHeight) <= 1));
    check(`${w}: keyboard up: the newest message shows above the box`, await page.evaluate(() => { const l = document.getElementById('chat-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 60; }));
    await page.setViewportSize({ width: w, height: hgt });
    check(`${w}: no page errors`, !errors.length, errors);
    await ctx.close();
  }
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `${fails()} FAILED` : 'all ok');
process.exit(fails() ? 1 : 0);
