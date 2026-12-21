import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// phone_fit_ui.mjs — #310 at 360, 390 and 412 px (an Android phone: touch, its user agent): nothing cut off or spilling
// out of its box (tests/phone_env.cjs clipped(): text its box cuts with no title, a child past its box's edge, anything
// past the screen's) on every view of the phone app: the table's bar and chips, the 2D page, the chat, the lists and an
// item, ⋯, the decisions, a lane, a pile, the new items (Home's tiles), the task pane's three tabs; with a busy queue and
// a day's words. The type scale (the operator asked for it, and at 09:05 again "I
// think font too big"): body 14 px, secondary 12, labels 13, titles 15, headings 17, every box you type in 16 (an
// iPhone zooms in on less), and no other size on any view (the task pane and the chat's bubbles too); every target
// 44 px. The chat's box (09:05: "on the chat where I type it's still overflowing"), with the keyboard up, a long line,
// a reply and a picture (and his screenshot at 09:14: "Message Varys" wrapped and cut off in the pill, a scrollbar
// at rest, the pill and buttons too big): at rest one line, 40 px, no scrollbar, the placeholder on one line; it grows
// to five lines with no scroll, then scrolls; its words never over its round edge (its inner space is its border);
// nothing cut off; the mic aside while there are words; its buttons 44 px targets. A page drawn by an older build (an app kept in the
// background across an install) reloads itself, but not while there are words in a box. The chat box (the operator, 27 Nov): Enter starts a new line, only Send sends, and the box keeps the
// focus after Send (the keyboard stays up); at the desk Enter still sends (chat_send_ui.mjs). The full dashboard too, as
// the phone opens it from ⋯ (the scene, Schedule with its rules and its pick-up order, Stats, Settings, the classic
// view's Home): nothing cut off (its tool row ran off the left edge; Schedule's four rules and eight-column rows
// overlapped).
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/phone_fit_ui.mjs   (in tests/sandbox.sh: it starts tmux)
// PHONE_SHOTS=<dir> keeps a screenshot of each view at each width.
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness, fullDay, clipped, S } = require('./phone_env.cjs');

const E = await setup('phone-fit');
fullDay(E);
const { check, waitFor, sleep, fails } = harness();
const shots = process.env.PHONE_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
// a busy queue (#310: the 2D rows squashed only once the page had more than a screen of them), the lists, new items
busy(E);
E.py(`import subprocess, sys
subprocess.run([sys.executable, ${JSON.stringify(join(S, 'tests/lists_sample.py'))}], capture_output=True, text=True, check=True)`);
E.py(`import opq, opq_monitor as mon
c = opq.db()
for name, grp in (("Bug sheet: new rows from the field team's weekly form", "Region A"), ("Pull nudge", "Repos")):
    m = mon.set_status(c, mon.add(c, name, "command", "x", kind="inbox", group=grp, when="every 15m")["id"], "on")["id"]
    for k in range(4):
        c.execute("INSERT INTO monitor_items(monitor_id, key, at, found_at, text, who) VALUES (?,?,?,?,?,?)",
                  (m, f"{name}{k}", time.time() - 600 * k, time.time(), f"Row {k}: the attendance sheet for the third school in the district has a blank column again", "Tester"))
c.commit()`);

function busy(E) {
  E.py(`import opq
con = opq.db(); t = time.time() - 7200
def task(title, status, prio=2, **kw):
    con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, size, prio, started_at, finished_at, progress, session, session_account) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (title, title, status, t, t, "M", prio, kw.get("started"), kw.get("finished"), kw.get("progress"), kw.get("session"), kw.get("acct")))
for i in range(22): task(f"Up next {i}: move the weekly attendance export to the new bucket and keep a week of copies", "ready", prio=i % 4)
for i in range(5): task(f"Inbox {i}: a thing someone asked for in passing", "inbox")
for i in range(3): task(f"Planning {i}", "planning", session="p", acct="main")
for i in range(4): task(f"Running {i}", "running", started=t, progress=f"step {i} of the long migration, checking the copies", session="w", acct="main")
for i in range(30): task(f"Done {i}", "done", finished=time.time() - i * 20000)
con.commit()`);
}

const UA = 'Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36';
const closeAll = (page) => page.evaluate(() => { for (const d of document.querySelectorAll('dialog[open]')) d.close(); });
const tiny = (page, roots) => page.evaluate((roots) => {
  const out = [];
  for (const r of roots) for (const el of document.querySelectorAll(`${r} button, ${r} a[href], ${r} textarea, ${r} [role=checkbox]`)) {
    if (el.closest('#scene, #chat-log, [hidden], .tp-body, .tp-side, .tp-now')) continue;  // the pane's insides are the desk's own
    if (el.id === 'chat-input') continue;  // the chat's pill: its target is its row (checked by a tap beside it)
    const b = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (!b.width || !b.height || cs.visibility === 'hidden' || b.bottom < 0 || b.top > innerHeight) continue;
    if (b.width < 43.5 || b.height < 43.5) out.push(`${el.tagName.toLowerCase()}.${el.className} "${(el.getAttribute('aria-label') || el.textContent).trim().slice(0, 24)}" ${Math.round(b.width)}×${Math.round(b.height)}`);
  }
  return out;
}, roots);
// #310: the phone's one scale; 16 only in a box you type in, the reply bar's × a glyph
const SCALE = [12, 13, 14, 15, 17];
const offScale = (page, roots) => page.evaluate(({ roots, SCALE }) => {
  const out = new Set();
  for (const r of roots) for (const el of document.querySelectorAll(`${r}, ${r} *`)) {
    if (el.closest('#scene, svg, [hidden], .rq-x, .att-x') || !el.getClientRects().length) continue;  // × marks: glyphs
    const box = el.matches('textarea, input');
    if (!box && ![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const f = parseFloat(getComputedStyle(el).fontSize);
    if (box ? f !== 16 : !SCALE.includes(f)) out.add(`${el.tagName.toLowerCase()}.${typeof el.className === 'string' ? el.className.trim().split(/\s+/)[0] : ''} ${f}px "${(el.value || el.textContent).trim().slice(0, 20)}"`);
  }
  return [...out];
}, { roots, SCALE });
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');
const LONG = 'Can you check whether the nightly backup finished, then move the weekly attendance export to the new bucket and keep '
  + 'a week of copies? The link: https://example.com/a/very/long/link/that/does/not/break/anywhere/at/all/because/it/has/no/spaces';
const browser = await chromium.launch({ channel: 'chromium' });
try {
  for (const [w, hgt] of [[390, 844], [360, 780], [412, 915]]) {
    const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, deviceScaleFactor: 2.6, isMobile: true, hasTouch: true, userAgent: UA });
    const page = await ctx.newPage();
    const errors = []; page.on('pageerror', e => errors.push(String(e)));
    const sweep = async (label, roots) => {
      await sleep(250);
      await shot(page, `${label}-${w}`);
      const c = await clipped(page, roots);
      check(`${w}: ${label}: nothing cut off or spilling out`, !c.length, c);
      const t = await tiny(page, roots);
      check(`${w}: ${label}: every target 44 px`, !t.length, t);
      const o = await offScale(page, roots);
      check(`${w}: ${label}: every text on the phone's scale (12, 13, 14, 15, 17; boxes 16)`, !o.length, o);
    };
    const sz = {};
    await page.goto(E.base + '/m');
    await waitFor(() => page.evaluate(() => window.GFM && GFM.state() && document.querySelector('#scene .blk')));
    await sweep('table', ['#p-home .m-top', '#p-home .m-chips', '#p-home .m-bottom']);
    // the 2D page, its lanes and piles
    await page.tap('#p-home .m-sw [data-view="2d"]');
    await waitFor(() => page.evaluate(() => GFM.page() === 'flat' && document.querySelectorAll('#fl-body .fl-b').length > 10));
    await sweep('2d', ['#p-flat']);
    await page.evaluate(() => { const b = document.getElementById('fl-body'); b.scrollTop = b.scrollHeight; });
    await sweep('2d-end', ['#p-flat']);
    await page.evaluate(() => { document.getElementById('fl-body').scrollTop = 0; });
    await page.tap('#fl-body .fl-row[data-lane="ready"] .fl-name');
    await waitFor(() => page.evaluate(() => !!document.querySelector('#m-list[open]')));
    await sweep('lane', ['#m-list']);
    Object.assign(sz, await page.evaluate(() => ({ row: parseFloat(getComputedStyle(document.querySelector('#m-list .m-row .t')).fontSize),
      rowSub: parseFloat(getComputedStyle(document.querySelector('#m-list .m-row .s')).fontSize), sheetHead: parseFloat(getComputedStyle(document.querySelector('#m-list .sh-hd h2')).fontSize) })));
    await closeAll(page);
    await page.evaluate(() => document.querySelector('#fl-body .fl-pile[data-pile="today"]').scrollIntoView());
    await page.tap('#fl-body .fl-pile[data-pile="today"]');
    await waitFor(() => page.evaluate(() => !!document.querySelector('#m-list[open]')));
    await sweep('pile', ['#m-list']);
    await closeAll(page);
    // the decisions
    await page.evaluate(() => GFM.openDecisions());
    await waitFor(() => page.evaluate(() => !!document.querySelector('#m-needs[open] .dc')));
    await sweep('decisions', ['#m-needs']);
    Object.assign(sz, await page.evaluate(() => ({ body: parseFloat(getComputedStyle(document.body).fontSize),
      decTitle: parseFloat(getComputedStyle(document.querySelector('#m-needs .dc .t')).fontSize), decWords: parseFloat(getComputedStyle(document.querySelector('#m-needs .dc .w')).fontSize) })));
    await closeAll(page);
    // the task pane, each tab
    await page.evaluate(() => GF.openTaskPane(GFM.state().tasks.find(t => t.status === 'running').id));
    await waitFor(() => page.evaluate(() => !!document.querySelector('dialog.task-pane[open]')));
    for (const tab of ['now', 'history', 'details']) {
      await page.evaluate((tab) => { const b = document.querySelector(`dialog.task-pane [data-tab="${tab}"], dialog.task-pane .tp-tabs button[data-t="${tab}"]`); if (b) b.click(); }, tab);
      await sweep(`pane-${tab}`, ['dialog.task-pane']);
    }
    sz.paneBox = await page.evaluate(() => parseFloat(getComputedStyle(document.querySelector('dialog.task-pane textarea')).fontSize));
    await closeAll(page);
    // ⋯ and the new items
    await page.evaluate(() => GFM.show('flat'));
    await page.tap('#p-flat .m-hd .m-ib');  // ‹ back to the table
    await waitFor(() => page.evaluate(() => GFM.page() === 'home'));
    await page.tap('#p-home .m-top [aria-label="This phone"]');
    await waitFor(() => page.evaluate(() => !!document.querySelector('#m-sheet[open] #m-made')));
    await sleep(400);
    await sweep('more', ['#m-sheet']);
    await closeAll(page);
    await page.evaluate(() => GFM.refresh());
    await waitFor(() => page.evaluate(() => !document.getElementById('m-newchip').hidden));
    await page.tap('#m-newchip');
    await waitFor(() => page.evaluate(() => !!document.querySelector('#m-new[open] .sh-body > *')));
    await sweep('new', ['#m-new']);
    await closeAll(page);
    // the lists and an item
    await page.tap('#m-lists-btn');
    await waitFor(() => page.evaluate(() => GFM.page() === 'lists' && document.querySelector('#ls-body .ls-r')));
    await sweep('lists', ['#p-lists']);
    Object.assign(sz, await page.evaluate(() => ({ lsItem: parseFloat(getComputedStyle(document.querySelector('.ls-t .tx')).fontSize) })));
    await page.tap('#ls-body .ls-r .ls-t');
    await waitFor(() => page.evaluate(() => !!document.querySelector('#m-ls-item[open]')));
    await sweep('list-item', ['#m-ls-item']);
    await closeAll(page);
    // the chat
    await page.evaluate(() => GFM.show('chat'));
    await waitFor(() => page.evaluate(() => GFM.page() === 'chat' && document.querySelectorAll('#chat-log .cl-turn').length > 4));
    await sweep('chat', ['#p-chat']);
    Object.assign(sz, await page.evaluate(() => ({ bubble: parseFloat(getComputedStyle(document.querySelector('#chat-log .cl-turn .cl-body')).fontSize),
      input: parseFloat(getComputedStyle(document.getElementById('chat-input')).fontSize), title: parseFloat(getComputedStyle(document.querySelector('#p-chat .m-who b')).fontSize),
      sub: parseFloat(getComputedStyle(document.querySelector('#p-chat .m-who small')).fontSize) })));
    // the chat's box with the keyboard up (Android shrinks the page for it: interactive-widget=resizes-content)
    await page.tap('#chat-input');
    await page.setViewportSize({ width: w, height: Math.round(hgt * 0.5) });
    await sleep(300);
    const box = () => page.evaluate(() => { const t = document.getElementById('chat-input'), f = document.getElementById('chat-form'), cs = getComputedStyle(t);
      const mic = document.querySelector('#chat-form .mic');
      return { h: t.clientHeight, sh: t.scrollHeight, oh: t.offsetHeight, oy: cs.overflowY, lines: Math.round(t.scrollHeight / parseFloat(cs.lineHeight)),
        w: t.getBoundingClientRect().width, inner: innerWidth, place: t.placeholder,
        edge: [parseFloat(cs.borderTopWidth), parseFloat(cs.paddingTop)], right: Math.round(f.getBoundingClientRect().right), formSW: f.scrollWidth, formCW: f.clientWidth,
        mic: !!mic.getClientRects().length, plainEdge: cs.borderTopColor === cs.backgroundColor }; });
    const b0 = await box();
    check(`${w}: box at rest: one line, 40 px, the placeholder on one line, no scrollbar, the mic beside it`,
      b0.lines === 1 && b0.sh <= b0.h && b0.oh === 40 && b0.oy === 'hidden' && b0.mic, b0);
    const bt = await tiny(page, ['#chat-form']);
    check(`${w}: box: its buttons are 44 px targets`, !bt.length, bt);
    const row = await page.evaluate(() => { const f = document.getElementById('chat-form').getBoundingClientRect(), t = document.getElementById('chat-input').getBoundingClientRect();
      return { h: Math.round(f.height), x: t.left + t.width / 2, y: t.bottom + 1 }; });  // just under the pill, on the row's own space
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    await page.touchscreen.tap(row.x, row.y);
    await sleep(200);
    check(`${w}: box: its target is the whole row (${row.h} px): a tap beside the pill puts the cursor in it`,
      row.h >= 44 && await page.evaluate(() => document.activeElement && document.activeElement.id === 'chat-input'), row);
    await page.keyboard.type(LONG.slice(0, 90));
    await sleep(200);
    const b1 = await box();
    check(`${w}: box: the mic steps aside while there are words, the box takes the room`, !b1.mic && b1.w >= b1.inner * 0.6, b1);
    check(`${w}: box: focused, its edge is the thin ring, not a thick coloured border`, b1.plainEdge, b1);
    check(`${w}: box: a few lines show whole, no scroll and no scrollbar (its border counted)`, b1.lines >= 2 && b1.lines <= 5 && b1.sh <= b1.h && b1.oy === 'hidden', b1);
    await page.keyboard.type(LONG.slice(90));
    await page.evaluate(() => { const m = document.querySelector('#chat-log .cl-turn.gf .cl-r .cl-rb'); if (m) m.click(); });  // a reply over it
    await page.setInputFiles('#chat-form input[type=file]', { name: 'a-very-long-file-name-for-the-screenshot-of-the-bug.png', mimeType: 'image/png', buffer: PNG });
    await sleep(600);
    await shot(page, `composer-${w}`);
    const b2 = await box();
    check(`${w}: box: past five lines it stops growing and scrolls, its words 9 px inside the round edge (the inner space is its border)`,
      b2.sh > b2.h && b2.oh <= 130 && b2.oy === 'auto' && b2.edge[0] >= 9 && b2.edge[1] === 0, b2);
    check(`${w}: box: the composer fits the screen`, b2.right <= b2.inner && b2.formSW <= b2.formCW, b2);
    const cc = await clipped(page, ['#p-chat']);
    check(`${w}: box: keyboard up, a long line, a reply, a picture: nothing cut off`, !cc.length, cc);
    const co = await offScale(page, ['#p-chat']);
    check(`${w}: box: … and on the scale`, !co.length, co);
    await page.evaluate(() => { const i = document.getElementById('chat-input'); i.value = ''; i.dispatchEvent(new Event('input')); const x = document.querySelector('#chat-form .rq-x'); if (x) x.click();
      const a = document.querySelector('#chat-form .att-chip button'); if (a) a.click(); });
    await page.setViewportSize({ width: w, height: hgt });
    await sleep(300);
    if (w === 390) {
      // the type scale: body 14, secondary 12, titles 15, headings 17, the boxes 16
      check('type: body text 14 px', sz.body === 14, sz);
      check('type: chat bubbles 14 px', sz.bubble === 14, sz);
      check('type: rows, decisions\' words and list items 13 to 14 px', [sz.row, sz.decWords, sz.lsItem].every(v => v >= 13 && v <= 14), sz);
      check('type: titles and headings 15 to 17 px', [sz.title, sz.sheetHead, sz.decTitle].every(v => v >= 15 && v <= 17), sz);
      check('type: secondary 12 px', [sz.sub, sz.rowSub].every(v => v === 12), sz);
      check('type: the boxes you type in stay 16 px (no zoom on an iPhone)', sz.input === 16 && sz.paneBox === 16, sz);
      // Enter starts a new line; only Send sends; the box keeps the focus (the keyboard stays up)
      const posts = []; page.on('request', r => { if (r.method() === 'POST' && new URL(r.url()).pathname === '/api/chat') posts.push(r.postData()); });
      await page.tap('#chat-input');
      await page.keyboard.type('first line');
      await page.keyboard.press('Enter');
      await page.keyboard.type('second line');
      await sleep(400);
      check('chat: Enter starts a new line on the phone', await page.inputValue('#chat-input') === 'first line\nsecond line', await page.inputValue('#chat-input'));
      check('chat: Enter sent nothing', posts.length === 0, posts);
      check('chat: the box grew to two lines', await page.evaluate(() => document.getElementById('chat-input').clientHeight === 44));
      await page.tap('#chat-form button.go');
      await waitFor(() => posts.length === 1);
      check('chat: Send sends both lines', posts.length === 1 && JSON.parse(posts[0]).text === 'first line\nsecond line', posts);
      await sleep(300);
      check('chat: the box keeps the focus after Send (the keyboard stays up)', await page.evaluate(() => document.activeElement && document.activeElement.id === 'chat-input'),
        await page.evaluate(() => document.activeElement && (document.activeElement.id || document.activeElement.className)));
      check('chat: the box is empty and one line high again', await page.evaluate(() => { const i = document.getElementById('chat-input'); return i.value === '' && i.clientHeight < 50; }));
      check('chat: the keyboard offers Enter, not Send', await page.getAttribute('#chat-input', 'enterkeyhint') !== 'send');
      await page.keyboard.type('third');
      await page.tap('#chat-form button.go');
      await waitFor(() => posts.length === 2);
      check('chat: a second message goes from the same focus', posts.length === 2 && await page.evaluate(() => document.activeElement.id === 'chat-input'));
      // an app kept in the background across an install: drawn by an older build, it reloads itself when the dashboard
      // says so (hello, the stream's hello), once; not while there are words in a box
      const now = await page.evaluate(() => GFM.build());
      check('build: the page carries the build it was drawn with', /^\d+\.\d+\.\d+-[0-9a-f]{10}$/.test(now), now);
      const octx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: true, hasTouch: true, userAgent: UA, serviceWorkers: 'block' });
      const old = await octx.newPage();
      await old.route('**/m', async (r) => { const res = await r.fetch(); const body = (await res.text()).replace(/name="gf-build" content="[^"]*"/, 'name="gf-build" content="0.0.0-oldbuild00"');
        await r.fulfill({ response: res, body }); }, { times: 1 });
      await old.route('**/api/chat/stream*', (r) => r.abort(), { times: 1 });  // no stream yet: the check comes when it's asked for
      let loads = 0; old.on('load', () => loads++);
      await old.goto(E.base + '/m#chat');
      await waitFor(() => old.evaluate(() => window.GFM && GFM.page() === 'chat'));
      check('build: the test page is drawn by an "older" build', await old.evaluate(() => GFM.build()) === '0.0.0-oldbuild00');
      await old.fill('#chat-input', 'half a thought');
      await old.evaluate(() => GFM.checkBuild());
      await sleep(800);
      check('build: words in the box: no reload', loads === 1 && await old.inputValue('#chat-input') === 'half a thought', loads);
      await old.fill('#chat-input', '');
      await old.evaluate(() => GFM.checkBuild());
      await waitFor(() => loads === 2 && old.evaluate(() => window.GFM && GFM.build() !== '0.0.0-oldbuild00'));
      check('build: the box empty: the page reloads itself onto the build served now', loads === 2 && await old.evaluate(() => GFM.build()) === now, [loads, await old.evaluate(() => window.GFM && GFM.build())]);
      await sleep(2500);
      check('build: … once (the stream\'s hello agrees now)', loads === 2, loads);
      await octx.close();
    }
    // the full dashboard, as the phone opens it from ⋯ (its own sizes: only nothing cut off is asked of it)
    const desk = await ctx.newPage();
    desk.on('pageerror', e => errors.push('desk: ' + String(e)));
    for (const [label, path, open, low] of [['desk', '/3d'], ['desk-schedule', '/3d', '#schedule-btn'], ['desk-schedule-line', '/3d', '#schedule-btn', true],
      ['desk-stats', '/3d', '#stats-btn'], ['desk-settings', '/3d', '#settings-btn'], ['desk-home', '/#home']]) {
      await desk.goto(E.base + path, { waitUntil: 'domcontentloaded' });
      await waitFor(() => desk.evaluate(() => !!document.querySelector('.tools-row, header nav')));
      await sleep(1500);
      if (open) { await desk.evaluate((s) => document.querySelector(s).click(), open); await sleep(1500); }
      if (low) { await desk.evaluate(() => document.getElementById('sc-line').scrollIntoView()); await sleep(300); }
      if (shots) await desk.screenshot({ path: join(shots, `${label}-${w}.png`) });
      const c = await clipped(desk, ['body']);
      check(`${w}: ${label}: nothing cut off or spilling out`, !c.length, c);
    }
    check(`${w}: no page errors`, !errors.length, errors);
    await ctx.close();
  }
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `${fails()} FAILED` : 'all ok');
process.exit(fails() ? 1 : 0);
