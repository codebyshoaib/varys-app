import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// task_pane_ui.mjs — #64, a task opens as a centred pane, in both views. A throwaway dashboard on its own port with a
// temporary queue, two fake accounts, a live worker transcript and a parked task (OPQ_NO_KICK: nothing is launched).
// At the desk (1440×900) the pane floats in the middle at 1160×820: the intro (title, state, priority, account, goal),
// what the task made as cards (a page still being published too), the main area (a running task's chat, live; a
// parked task's "Where it stopped" with its buttons), the history in a right-hand column that scrolls on its own,
// Details (priority, the request, every event) and a box at the bottom that goes to Varys tagged with the task
// (parked: Answer, which resumes it like the Answer button). Pictures: the attach button (and the chat with
// Varys has one too). It refreshes while open (running → parked flips the main area); Esc closes it; the page
// never scrolls sideways. On a phone (390×844) it is a full-screen sheet with Now · History · Details tabs and the box
// at the bottom of each. The 3D board: a lane with more tasks than fit says how many more, and a "+N" block opens the
// lane's full list, whose lines open the pane.
//
//   node tests/task_pane_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
//   SHOTS=<folder> also saves screenshots (both views, desk and phone, running and parked).
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'task-pane-ui-'));
const PORT = 8814;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', `import sqlite3, json, time\nc=sqlite3.connect(${JSON.stringify(env.OPQ_DB)})\n${code}`], { env, encoding: 'utf8' });
const fails = [];
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: join(SHOTS, `${name}.png`) }); };
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

q('add', 'alpha: search speed', '--go');      // #1 running, a live worker
q('add', 'beta: docs move');                  // #2 parked: a question and a step
q('add', 'gamma: finished');                  // #3 done
q('add', 'delta: plan ready');                // #4 a plan waiting
for (let i = 0; i < 15; i++) q('add', `inbox task ${i + 5}`);  // #5–#19: more than the 3D Inbox lane holds
const planFile = join(T, 'plan4.md');
writeFileSync(planFile, '# Delta\n\n## What\nMove the thing.\n');
const now = Date.now() / 1000;
py(`c.execute("update tasks set status='running', session='q1-alpha', session_account='second', started_at=? where id=1", (${now} - 3600,))
c.execute("update tasks set status='parked', session_account='main', park_reason='Three old links go to other sites. Keep a tiny page on the old host until March (a), or drop them (b)? I recommend (a).' where id=2")
c.execute("insert into needs(task_id, category, action, status, created_at) values (2, 'deploy', 'Point docs.example.org at the new host', 'open', ?)", (${now},))
c.execute("update tasks set status='done', report='All done: the docs moved.', finished_at=? where id=3", (${now} - 600,))
c.execute("update tasks set status='plan_ready', plan_path=?, plan_summary='Move the thing in two steps.' where id=4", (${JSON.stringify(planFile)},))
c.execute("insert into events(task_id, at, kind, actor, text) values (1, ?, 'premise', 'planner#1', 'Search takes 2 s on 40,000 products. Goal: under a second, same order.')", (${now} - 7000,))
c.execute("insert into events(task_id, at, kind, actor, text) values (1, ?, 'worker-started', 'dispatcher', 'q1-alpha on second (opus)')", (${now} - 3600,))
for i in range(30):
    d = {"title": f"Step number {i}", "why": "a line for the history"}
    if i == 10: d["doc"] = {"label": "Before / after timings", "url": "https://claude.ai/artifact/aaaa-1111"}
    if i == 20: d["doc"] = {"label": "PR #418", "url": "https://github.com/acme/shop/pull/418"}
    c.execute("insert into events(task_id, at, kind, actor, text) values (1, ?, 'step', 'worker#1', ?)", (${now} - 3500 + i * 60, json.dumps(d)))
c.execute("insert into artifacts(task_id, path, title, status, created_at) values (1, '/x/load.html', 'Load test results', 'pending', ?)", (${now},))
c.commit()`);

const WORK = '/srv/x/workspace';
const iso = (agoMin) => new Date(Date.now() - agoMin * 60000).toISOString();
function transcript(acct, sid, title, rows) {
  const d = join(T, acct, 'projects', WORK.replace(/[^A-Za-z0-9]/g, '-'));
  mkdirSync(d, { recursive: true });
  const out = [{ type: 'custom-title', customTitle: title, sessionId: sid }];
  rows.forEach(([kind, ago, content], i) => {
    const base = { uuid: `${sid}-${i}`, timestamp: iso(ago), sessionId: sid, isSidechain: false };
    if (kind === 'user') out.push({ ...base, type: 'user', message: { role: 'user', content } });
    if (kind === 'said') out.push({ ...base, type: 'assistant', message: { role: 'assistant', content: [{ type: 'text', text: content }] } });
  });
  writeFileSync(join(d, `${sid}.jsonl`), out.map(r => JSON.stringify(r)).join('\n') + '\n');
}
transcript('second', 'work-1', 'q1-alpha', [
  ['user', 59, '[Queue task #1 · build · size M · solo] You are an unattended worker.'],
  ['said', 50, 'WORKER-SAID: the slow part is a full scan.'],
  ['user', 20, '[from the operator, via Varys] keep the admin sort order — fold this in and keep going; nobody reads replies here; if it goes beyond the plan\'s spirit, q park.'],
  ['said', 15, 'WORKER-LATEST: noted, the admin page keeps its order.'],
]);
const sleeper = spawn('sleep', ['900'], { stdio: 'ignore' });
mkdirSync(join(T, 'second', 'sessions'), { recursive: true });
writeFileSync(join(T, 'second', 'sessions', `${sleeper.pid}.json`),
  JSON.stringify({ pid: sleeper.pid, sessionId: 'work-1', cwd: WORK, name: 'q1-alpha', status: 'busy' }));

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
// a real 4×4 PNG (red), made here: the page re-draws a picture before it sends it, so it has to decode
const crcT = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
const crc = (b) => { let c = 0xffffffff; for (const x of b) c = crcT[(c ^ x) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
const chunk = (kind, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const kd = Buffer.concat([Buffer.from(kind), data]);
  const c = Buffer.alloc(4); c.writeUInt32BE(crc(kd)); return Buffer.concat([len, kd, c]); };
const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(4, 0); ihdr.writeUInt32BE(4, 4); ihdr[8] = 8; ihdr[9] = 2;
const rows = Buffer.concat(Array.from({ length: 4 }, () => Buffer.from([0, 255, 0, 0, 255, 0, 0, 255, 0, 0, 255, 0, 0])));
const pngBuf = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr),
  chunk('IDAT', require('node:zlib').deflateSync(rows)), chunk('IEND', Buffer.alloc(0))]);
const pane = (p) => p.evaluate(() => {
  const d = document.querySelector('dialog.task-pane[open]');
  if (!d) return null;
  const r = d.getBoundingClientRect(), vis = (el) => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const q1 = (s) => d.querySelector(s), txt = (s) => (q1(s) || {}).textContent || '';
  const hist = q1('.tp-hist'), main = q1('.tp-main'), box = q1('.tp-box'), ta = q1('.tp-box textarea');
  return {
    x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height),
    title: txt('.tp-title'), st: txt('.tp-st'), prio: txt('.tp-hd .pb'), acct: txt('.tp-acct'), premise: txt('.tp-intro .tl-premise'),
    cards: [...d.querySelectorAll('.tp-card')].map(c => ({ t: c.textContent, pending: c.classList.contains('pending'), href: c.getAttribute('href') })),
    chat: vis(q1('.tp-main .chatv')) ? txt('.tp-main .chatv') : null, popupBtn: !!q1('.tc-open'),
    via: [...d.querySelectorAll('.tp-main .cl-cause .cl-tag')].map(t => t.textContent),
    // #134: where it stopped is a stack of cards (a question card, a card per step)
    stopped: vis(q1('.tp-main .cd-stack')) ? txt('.tp-main .cd-stack') : null,
    stoppedLabel: (q1('.tp-main .cd-stack') || { getAttribute: () => '' }).getAttribute('aria-label'),
    stoppedBtns: [...d.querySelectorAll('.tp-main .cd-stack button')].map(b => b.textContent),
    histVis: vis(hist), histScroll: hist ? [hist.scrollHeight, hist.clientHeight, getComputedStyle(hist).overflowY] : null,
    histLines: d.querySelectorAll('.tp-hist .tl-e').length,
    boxVis: vis(box), boxBottom: box ? Math.round(box.getBoundingClientRect().bottom) : null,
    ph: ta ? ta.placeholder : '', hint: txt('.tp-hint'),
    modes: [...d.querySelectorAll('.tp-modes [data-mode]')].map(b => b.dataset.mode + (b.getAttribute('aria-checked') === 'true' ? '*' : '')),
    talk: txt('.tp-talk'), tabsVis: vis(q1('.tp-tabs')),
    detailsVis: vis(q1('.tp-details')), prioVis: vis(q1('.tp-details .prio-ctl')), request: !!q1('.tp-details #tl-request'), raw: !!q1('.tp-details #tl-raw'),
    paneSideways: d.scrollWidth > d.clientWidth + 1,
    pageSideways: document.documentElement.scrollWidth > innerWidth + 1,
    att: d.querySelectorAll('.tp-box .att-chip img').length,
  };
});
const ev = (tid, kind) => JSON.parse(py(`print(json.dumps([r[0] for r in c.execute("select text from events where task_id=? and kind=? order by id", (${tid}, ${JSON.stringify(kind)}))]))`));
const status = (tid) => py(`print(c.execute("select status from tasks where id=${tid}").fetchone()[0])`).trim();
const REASON = 'Three old links go to other sites. Keep a tiny page on the old host until March (a), or drop them (b)? I recommend (a).';
const repark = () => py(`c.execute("update tasks set status='parked', resume_prompt=null, park_reason=? where id=2", (${JSON.stringify(REASON)},)); c.commit()`);

let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/task/1`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  for (const [view, path] of [['classic', '/text'], ['3d', '/3d']]) {
    const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(1800);

    // ── a running task, at the desk ──
    if (view === 'classic') await p.locator('.card', { has: p.locator('.id', { hasText: /^#1$/ }) }).locator('.t').click();  // its title, not a button on it
    else await p.evaluate(() => openTask(1));
    await until(async () => { const r = await pane(p); return r && r.chat && /WORKER-LATEST/.test(r.chat); });
    let r = await pane(p);
    if (!r) { fails.push(`${view}: clicking a task opens no pane`); await p.close(); continue; }
    check(`${view}: centred, 1160×820 at a 1440×900 desk`, Math.abs(r.w - 1160) <= 4 && Math.abs(r.h - 820) <= 4 && Math.abs(r.x - 140) <= 4 && Math.abs(r.y - 40) <= 4, [r.x, r.y, r.w, r.h]);
    check(`${view}: the intro: title, state, priority, account, goal`, r.title === 'alpha: search speed' && /running/i.test(r.st) && r.prio === 'P2'
      && /second/.test(r.acct) && /under a second/.test(r.premise), [r.title, r.st, r.prio, r.acct, r.premise]);
    const card = (re) => r.cards.find(c => re.test(c.t));
    check(`${view}: what it made, as cards`, card(/Before \/ after timings/) && card(/PR #418/) && card(/PR #418/).href === 'https://github.com/acme/shop/pull/418', r.cards);
    check(`${view}: … and a page still being published`, card(/Load test results/) && card(/Load test results/).pending && /being published/i.test(card(/Load test results/).t), r.cards);
    check(`${view}: running: the main area is its chat, live`, /WORKER-LATEST/.test(r.chat || '') && !r.popupBtn, [r.chat && r.chat.slice(0, 80), r.popupBtn]);
    check(`${view}: … the operator's words passed on are tagged`, r.via.some(t => /via Varys/i.test(t)), r.via);
    check(`${view}: the history: a right-hand column that scrolls on its own`, r.histVis && r.histScroll[0] > r.histScroll[1] + 40 && /auto|scroll/.test(r.histScroll[2]) && r.histLines >= 20, [r.histVis, r.histScroll, r.histLines]);
    const scrolled = await p.evaluate(() => { const hst = document.querySelector('.task-pane .tp-hist'), m = document.querySelector('.task-pane .tp-main');
      const m0 = m.scrollTop, pg = document.scrollingElement.scrollTop; hst.scrollTop = 200; return [hst.scrollTop > 0, m.scrollTop === m0, document.scrollingElement.scrollTop === pg]; });
    check(`${view}: … scrolling it moves nothing else`, scrolled.every(Boolean), scrolled);
    check(`${view}: a box to Varys, tagged with the task`, r.boxVis && /Tell Varys about #1/.test(r.ph) && /next step/.test(r.hint) && r.modes.length <= 1, [r.ph, r.hint, r.modes]);
    check(`${view}: no sideways scroll`, !r.pageSideways && !r.paneSideways, [r.pageSideways, r.paneSideways]);
    await p.fill('.task-pane .tp-box textarea', `KEEP-${view}: the admin sort order`);
    await p.press('.task-pane .tp-box textarea', 'Enter');
    check(`${view}: the box sends to Varys (a to-godfather event)`, await until(() => ev(1, 'to-godfather').some(t => t === `KEEP-${view}: the admin sort order`)), ev(1, 'to-godfather'));
    check(`${view}: … and the pane shows it above the box`, await until(async () => /KEEP-/.test((await pane(p)).talk)), (await pane(p)).talk);
    // a picture, from the attach button
    await p.setInputFiles('.task-pane .tp-box input[type=file]', { name: 'shot.png', mimeType: 'image/png', buffer: pngBuf });
    check(`${view}: an attached picture shows as a thumbnail`, await until(async () => (await pane(p)).att === 1), (await pane(p)).att);
    await p.fill('.task-pane .tp-box textarea', `PIC-${view}: see this`);
    await p.press('.task-pane .tp-box textarea', 'Enter');
    check(`${view}: … and goes with the message as a file Varys can Read`,
      await until(() => ev(1, 'to-godfather').some(t => t.startsWith(`PIC-${view}`) && /\[image: \/.*\/images\/[\w-]+\.png\]/.test(t))), ev(1, 'to-godfather').slice(-1));
    await shot(p, `${view}-desk-running`);
    // Details: priority, the request, every event
    await p.click('.task-pane .tp-sidetabs [data-side="details"]'); await p.waitForTimeout(300);
    r = await pane(p);
    check(`${view}: Details holds priority, the request and every event`, r.detailsVis && r.prioVis && r.request && r.raw && !r.histVis, [r.detailsVis, r.prioVis, r.request, r.raw, r.histVis]);
    await p.click('.task-pane .tp-sidetabs [data-side="history"]'); await p.waitForTimeout(200);
    // it refreshes while open: running → parked flips the main area
    py(`c.execute("update tasks set status='parked', park_reason='FLIP: which way?' where id=1"); c.commit()`);
    check(`${view}: it refreshes while open (running → parked)`, await until(async () => /FLIP/.test((await pane(p)).stopped || ''), 9000), (await pane(p)).stopped);
    py(`c.execute("update tasks set status='running', park_reason=null where id=1"); c.commit()`);
    await p.keyboard.press('Escape'); await p.waitForTimeout(400);
    check(`${view}: Esc closes the pane`, !(await pane(p)));

    // ── a parked task: what it needs, and the box answers it ──
    repark();
    await p.evaluate(() => openTask(2));
    await until(async () => { const x = await pane(p); return x && x.stopped; });
    r = await pane(p);
    check(`${view}: parked: the main area is where it stopped`, r.stoppedLabel === 'Where it stopped' && /tiny page/.test(r.stopped || ''), r.stopped);
    check(`${view}: … with its buttons`, r.stoppedBtns.some(b => /Answer/.test(b)) && r.stoppedBtns.some(b => /^Approve/.test(b)), r.stoppedBtns);
    check(`${view}: … and the box answers it by default (or asks Varys)`, r.modes.join() === 'answer*,say' && /answer/i.test(r.ph), [r.modes, r.ph]);
    await shot(p, `${view}-desk-parked`);
    if (SHOTS) { await p.emulateMedia({ colorScheme: 'dark' }); await p.waitForTimeout(300); await shot(p, `${view}-desk-parked-dark`); await p.emulateMedia({ colorScheme: 'light' }); }
    await p.fill('.task-pane .tp-box textarea', 'a, keep the small page until March');
    await p.press('.task-pane .tp-box textarea', 'Enter');
    check(`${view}: the answer resumes it: Up next, as with the Answer button`, await until(() => status(2) === 'ready'), status(2));
    check(`${view}: … and the pane follows it`, await until(async () => /up next/i.test((await pane(p)).st), 9000), (await pane(p)).st);
    await p.keyboard.press('Escape'); await p.waitForTimeout(300);
    repark();

    // ── the chat with Varys takes pictures too ──
    const chatAtt = await p.evaluate(() => !!document.querySelector('#chat-form .att-btn') && !!document.querySelector('#chat-form input[type=file]'));
    check(`${view}: the chat with Varys has an attach button`, chatAtt);

    // ── the phone ──
    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(400);
    await p.evaluate(() => openTask(1));
    await until(async () => { const x = await pane(p); return x && x.chat; });
    r = await pane(p);
    check(`${view}: phone: a full-screen sheet`, r && r.w >= 388 && r.h >= 840 && r.x <= 1 && r.y <= 1, r && [r.x, r.y, r.w, r.h]);
    check(`${view}: phone: Now · History · Details tabs; Now is the chat`, r.tabsVis && /WORKER-LATEST/.test(r.chat || '') && !r.histVis, [r.tabsVis, !!r.chat, r.histVis]);
    check(`${view}: phone: the box at the bottom`, r.boxVis && r.boxBottom <= 844 && r.boxBottom >= 760, [r.boxVis, r.boxBottom]);
    await shot(p, `${view}-phone-running`);
    await p.click('.task-pane .tp-tabs [data-tab="history"]'); await p.waitForTimeout(300);
    r = await pane(p);
    check(`${view}: phone: History scrolls, the box stays`, r.histVis && r.histScroll[0] > r.histScroll[1] && r.boxVis && !r.chat, [r.histVis, r.histScroll, r.boxVis]);
    await shot(p, `${view}-phone-history`);
    await p.click('.task-pane .tp-tabs [data-tab="details"]'); await p.waitForTimeout(300);
    r = await pane(p);
    check(`${view}: phone: Details`, r.detailsVis && r.prioVis && r.boxVis, [r.detailsVis, r.prioVis]);
    check(`${view}: phone: no sideways scroll`, !r.pageSideways && !r.paneSideways, [r.pageSideways, r.paneSideways]);
    await p.keyboard.press('Escape'); await p.waitForTimeout(300);
    check(`${view}: phone: Esc closes it`, !(await pane(p)));
    await p.evaluate(() => openTask(2));
    await until(async () => { const x = await pane(p); return x && x.stopped; });
    await shot(p, `${view}-phone-parked`);
    await p.keyboard.press('Escape'); await p.waitForTimeout(300);

    if (view === '3d') {
      // ── a lane with more than fits: the count says so, and a "+N" block opens the whole lane ──
      await p.setViewportSize({ width: 1440, height: 900 }); await p.waitForTimeout(800);
      const lane = await p.evaluate(() => {
        const more = document.querySelector('[data-kind="more"][data-lane="inbox"]');
        const shown = document.querySelectorAll('.blk[data-id]').length;
        return { count: R.laneEls.inbox.count.textContent + ' · ' + R.laneEls.inbox.more.textContent, more: more ? more.textContent : null, shown };
      });
      const m = /^15 · (\d+) more$/.exec(lane.count);
      check('3d: the lane count says how many more than fit', !!m, lane.count);
      check('3d: … and a "+N" block stands for them', m && new RegExp(`\\+${m[1]}`).test(lane.more || ''), lane.more);
      await p.evaluate(() => openLane('inbox')); await p.waitForTimeout(600);
      const list = await p.evaluate(() => ({ open: !document.getElementById('drawer').hidden, title: document.getElementById('drawer-title').textContent,
        lines: [...document.querySelectorAll('#drawer-body .ar-line')].map(x => x.textContent) }));
      check('3d: the "+N" block opens the lane\'s full list', list.open && /Inbox/.test(list.title) && list.lines.length === 15, [list.title, list.lines.length]);
      await p.evaluate(() => [...document.querySelectorAll('#drawer-body .ar-line')].find(x => /inbox task 19/.test(x.textContent)).click());
      check('3d: … whose lines open the pane on top', await until(async () => { const x = await pane(p); return x && /inbox task 19/.test(x.title); }));
      check('3d: … the list stays behind it', await p.evaluate(() => !document.getElementById('drawer').hidden));
      await p.keyboard.press('Escape'); await p.waitForTimeout(300);
      await shot(p, '3d-desk-lane');
    }
    check(`${view}: no page errors`, !errors.length, errors);
    await p.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill(); sleeper.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('task pane ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('task pane ui ok (classic + 3d, desk + phone: centred pane, intro, cards, chat or needs, history scrolls alone, Details, box to Varys, Answer, pictures, refresh, Esc, no sideways scroll; 3d lane overflow)');
