import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// phone_app_ui.mjs — the phone app (#197; redrawn by #215) at phone size, against a throwaway dashboard and a stand-in
// Varys (phone_env.cjs):
//   at the desk (/m on localhost): the first screen is the 3D table (the desk's own scene) with how Varys is, "N need
//     you", the Varys button and the call; the Varys button opens the chat (full height: the message box on the
//     bottom edge, nothing blank under it), a message goes out and the reply comes in through the stream, ‹ comes back;
//     a block opens its task, Varys's block the chat; the decisions, one tap each: a plan approved by its button after
//     its Undo window (and Undo keeps it from going), a question answered by its option; 3D | 2D opens the portrait 2D page
//     (a row per stage, 44 px blocks, no sideways scroll) and the phone opens on it next time; ⋯ (no "null" in it);
//     typed offline, it waits on the phone, says so, and goes when the connection is back; the monitors' new items (#225):
//     no chip while nothing is new, then a calm "N new · M monitors" chip that opens a sheet with a block per monitor (3
//     items each, "N more from" it), Home's item window on Open, a block's mark seen clearing only its monitor, mark all
//     seen, the chip following; the sheet in the phone's dark theme
//   a full day (10 decisions with real-length words, a long chat) at 390 × 844 and 360 × 780: nothing wider than the
//     phone, nothing blank under the chat, no text under 12 px (#310: the phone's secondary size), no target under 44 px; the first load ≤ 300 KB
//     transferred and a refresh of the state ≤ 30 KB
//   through the link (the made-up tailnet name mapped to 127.0.0.1, the login header the link would add): the owner's
//     login is the key, so the app opens on the first visit with no code and the browser gets its own cookie; the set-up
//     card asks for notifications and the fingerprint; the fingerprint is set up (Chromium's virtual authenticator) and a
//     production step approved from the phone asks for it (428), then goes through; a monitor's new items marked seen from
//     the phone's sheet; another login gets nothing;
//     Settings › Phone lists the phone, with no "Pair a phone" and no code
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/phone_app_ui.mjs
// Starts its own dashboard and tmux session: run it through tests/run-ui.sh. PHONE_SHOTS=<dir> keeps screenshots.
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness, fullDay } = require('./phone_env.cjs');

const E = await setup('phone-app');
const { check, waitFor, sleep, fails } = harness();
const shots = process.env.PHONE_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
// nothing wider than the phone: measured against the screen, not innerWidth (#215: a too-wide column makes the phone lay the
// page out wider, 439 px for 390, and zoom out to fit it: innerWidth grows with it, so comparing to it always passed)
const fits = (page) => page.evaluate(() => innerWidth <= screen.width + 1 && document.documentElement.scrollWidth <= screen.width + 1);
// nothing blank under the chat: the message box ends at the bottom of the screen (#215: zoomed out, the app ended 107 px short)
const noGap = (page) => page.evaluate(() => { const f = document.getElementById('chat-form').getBoundingClientRect();
  return innerHeight <= screen.height + 1 && Math.abs(f.bottom - innerHeight) <= 1 ? true : { innerWidth, innerHeight, screen: [screen.width, screen.height], form: f.bottom }; });
// text under 12 px (#310: the phone's secondary size; times and the table's own labels aside: a block is tapped, not read) and targets under 44 px, on what shows
const small = (page) => page.evaluate(() => {
  const out = [];
  for (const el of document.querySelectorAll('#app *, dialog.m-sheet *, dialog.m-dec *')) {
    if (el.closest('#scene, time, .cl-who, svg, [hidden]')) continue;
    if (![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const b = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (!b.width || !b.height || cs.visibility === 'hidden' || b.bottom < 0 || b.top > innerHeight) continue;
    if (parseFloat(cs.fontSize) < 11.95) out.push(`${el.tagName.toLowerCase()}.${el.className} "${el.textContent.trim().slice(0, 24)}" ${cs.fontSize}`);
  }
  return out;
});
const tiny = (page) => page.evaluate(() => {
  const out = [];
  for (const el of document.querySelectorAll('#app button, #app a[href], #app [role=button], #app textarea, dialog.m-sheet button, dialog.m-sheet a[href], dialog.m-dec button, dialog.m-dec textarea')) {
    if (el.closest('#scene, #chat-log, [hidden]')) continue;
    if (el.id === 'chat-input') continue;  // #310: the chat's 40 px pill: its target is its row (phone_fit_ui.mjs taps beside it)
    const b = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (!b.width || !b.height || cs.visibility === 'hidden' || b.bottom < 0 || b.top > innerHeight) continue;
    if (b.width < 43.5 || b.height < 43.5) out.push(`${el.tagName.toLowerCase()}.${el.className} "${(el.getAttribute('aria-label') || el.textContent).trim().slice(0, 24)}" ${Math.round(b.width)}×${Math.round(b.height)}`);
  }
  return out;
});
// a press on the table (as the stage hears a tap: pointerdown, pointerup on the same spot)
const press = (page, sel) => page.evaluate((s) => { const el = document.querySelector(s); const r = el.getBoundingClientRect(),
  o = { bubbles: true, button: 0, pointerId: 1, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 };
  el.dispatchEvent(new PointerEvent('pointerdown', o)); el.dispatchEvent(new PointerEvent('pointerup', o)); return true; }, sel);
const shown = (page) => page.evaluate(() => window.GFM && GFM.page());
const db1 = (sql) => E.py(`import opq; r = opq.db().execute(${JSON.stringify(sql)}).fetchone(); print(r[0] if r else '')`).trim();
// #225: new items in two inbox monitors ([monitor, key, seconds ago, text]); their ids
const seedNew = (rows) => JSON.parse(E.py(`import opq, opq_monitor as mon
c = opq.db()
def m(name, grp):
    r = c.execute("SELECT id FROM monitors WHERE name=?", (name,)).fetchone()
    return r[0] if r else mon.set_status(c, mon.add(c, name, "command", "x", kind="inbox", group=grp, when="every 15m")["id"], "on")["id"]
ids = {"A": m("Bug sheet: new rows", "Region A"), "B": m("Pull nudge", "Repos")}
for k, key, ago, text in ${JSON.stringify(rows)}:
    c.execute("INSERT INTO monitor_items(monitor_id, key, at, found_at, text, who) VALUES (?,?,?,?,?,?)", (ids[k], key, time.time() - ago, time.time(), text, "Tester"))
c.commit()
print(json.dumps(ids))`).trim().split('\n').pop());
const newOf = (id) => Number(db1(`SELECT count(*) FROM monitor_items WHERE status='new'${id ? ' AND monitor_id=' + id : ''}`));
const lum = (c) => { const [r, g, b] = (c.match(/[\d.]+/g) || [0, 0, 0]).map(Number); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
// the full Chromium build: its headless shell ignores the flag that lets the plain-http stand-in for the link count as secure
// (needed for the service worker and the fingerprint)
const browser = await chromium.launch({ channel: 'chromium', args: [`--host-resolver-rules=MAP ${E.HOST} 127.0.0.1`, `--unsafely-treat-insecure-origin-as-secure=${E.remoteBase}`] });
const phone = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
  userAgent: 'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Mobile Safari/537.36' };

try {
  // ── at the desk ──
  const ctx = await browser.newContext(phone);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.goto(E.base + '/m');
  await page.locator('#p-home').waitFor({ timeout: 20000 });
  check('the first screen is the 3D table: the desk’s scene, every task a block', await waitFor(async () => await shown(page) === 'home'
    && await page.locator('#stage .board .blk[data-id]').count() === 4 && await page.locator('#stage .gf[data-kind="gf"]').count() === 1),
    [await shown(page), await page.locator('#stage .blk').count()]);
  check('… how Varys is, over the table', await waitFor(async () => /idle/.test(await page.locator('#m-status').innerText()) && /1 working/.test(await page.locator('#m-status').innerText())),
    await page.locator('#m-status').innerText());
  check('… "3 need you"', await waitFor(async () => (await page.locator('#m-needchip').innerText()).trim() === '3 need you'), await page.locator('#m-needchip').innerText());
  check('… the Varys button and the call', await page.locator('#m-gf').isVisible() && await page.locator('#m-call').isVisible());
  check('at 390 px nothing is wider than the phone (the table)', await fits(page));
  await shot(page, 'home');

  // the Varys button opens the chat
  await page.locator('#m-gf').click();
  check('the Varys button opens the chat', await waitFor(async () => await shown(page) === 'chat' && await page.locator('#chat-log').isVisible()));
  check('the chat shows the conversation', await waitFor(async () => /Two tasks are running/.test(await page.locator('#chat-log').innerText())));
  const gap = await noGap(page);
  check('the chat’s message box touches the bottom: nothing blank under it', gap === true, gap);
  check('at 390 px nothing is wider than the phone (the chat)', await fits(page));
  await shot(page, 'chat');
  E.plan('how is the backup going', { do: 'turn', reply: 'It is checking last night’s files; about ten minutes left.' });
  await page.locator('#chat-input').fill('how is the backup going');
  await page.locator('#chat-form .go').tap();  // #310: on the phone Enter is a new line; Send sends
  check('a message goes to Varys', await waitFor(() => E.got().some(g => g.text === 'how is the backup going'), 10000), E.got());
  check('… and its reply shows (the stream)', await waitFor(async () => /about ten minutes left/.test(await page.locator('#chat-log').innerText()), 8000));
  // the theme's accent, as a colour (#310: the send button's circle is a gradient, so it no longer has a background colour)
  await page.evaluate(() => { window.accent = () => { const p = document.createElement('i'); p.style.background = 'var(--accent)'; document.body.append(p);
    const c = getComputedStyle(p).backgroundColor; p.remove(); return c; }; });
  check('… as bubbles: yours on the right in the theme’s accent', await waitFor(() => page.evaluate(() => { const b = [...document.querySelectorAll('#chat-log .cl-turn.you:not(.pending):not(.queued)')].pop();
    const r = b.getBoundingClientRect(); return r.right > innerWidth - 20 && r.left > 30
      && getComputedStyle(b.querySelector('.cl-body')).backgroundColor === accent(); })),
    await page.evaluate(() => { const b = [...document.querySelectorAll('#chat-log .cl-turn.you')].pop(); return [b.className, getComputedStyle(b.querySelector('.cl-body')).backgroundColor,
      accent()]; }));
  await page.locator('#m-back').click();
  check('‹ goes back to the table', await waitFor(async () => await shown(page) === 'home'));

  // the table: a block opens its task, Varys's block the chat
  await press(page, `#stage .blk[data-id="${E.ids.running}"]`);
  check('a block on the table opens its task', await waitFor(async () => /Nightly backup check/.test(await page.locator('dialog.task-pane[open]').innerText().catch(() => ''))));
  await page.keyboard.press('Escape'); await sleep(300);
  await press(page, '#stage .gf[data-kind="gf"]');
  check('Varys’s block on the table opens the chat too', await waitFor(async () => await shown(page) === 'chat'));
  await page.goBack();
  check('the phone’s back comes home', await waitFor(async () => await shown(page) === 'home'));

  // the decisions: one tap, with an Undo
  await page.locator('#m-needchip').click();
  check('"3 need you" opens the decisions: a card each', await waitFor(async () => await page.locator('#m-needs .dc').count() === 3), await page.locator('#m-needs').innerText().catch(() => ''));
  check('… the question’s answers are its buttons, the first the recommendation', await page.locator(`#m-needs .dc[data-task="${E.ids.question}"] .m-btn.primary`).innerText() === 'Skip until fixed'
    && await page.locator(`#m-needs .dc[data-task="${E.ids.question}"] .m-btn`, { hasText: 'Keep blocking' }).count() === 1);
  check('… a plan: Approve, Change…, Decline', await page.locator(`#m-needs .dc[data-task="${E.ids.plan}"] .m-btn`).allInnerTexts()
    .then(t => ['Approve', 'Change…', 'Decline'].every(w => t.includes(w))));
  await shot(page, 'needs');
  check('nothing under 12 px, no target under 44 px (the decisions)', !(await small(page)).length && !(await tiny(page)).length, [...await small(page), ...await tiny(page)]);
  let dialogs = 0; page.on('dialog', d => { dialogs++; d.dismiss(); });
  await page.locator(`#m-needs .dc[data-task="${E.ids.plan}"] .m-btn.primary`).click();
  check('Approve: no pop-up asking again, an Undo instead', await waitFor(async () => /Approved/.test(await page.locator(`#m-needs .dc[data-task="${E.ids.plan}"]`).innerText())
    && await page.locator(`#m-needs .dc[data-task="${E.ids.plan}"] .m-btn`, { hasText: 'Undo' }).count() === 1) && dialogs === 0);
  await page.locator(`#m-needs .dc[data-task="${E.ids.plan}"] .m-btn`, { hasText: 'Undo' }).click();
  await sleep(6000);
  check('… Undo keeps it from going (still a plan to approve after 6 s)', db1(`SELECT status FROM tasks WHERE id=${E.ids.plan}`) === 'plan_ready');
  await page.locator(`#m-needs .dc[data-task="${E.ids.plan}"] .m-btn.primary`).click();
  check('… and without Undo it goes (q approve)', await waitFor(() => db1(`SELECT status FROM tasks WHERE id=${E.ids.plan}`) === 'ready', 12000));
  // a typed answer: a refresh of the state never wipes it
  await page.locator(`#m-needs .dc[data-task="${E.ids.question}"] .m-btn`, { hasText: 'Other…' }).click();
  await page.locator(`#m-needs .dc[data-task="${E.ids.question}"] .say textarea`).fill('keep it for now');
  await page.evaluate(() => GFM.refresh()); await sleep(500);
  check('a half-typed answer survives a refresh of the state', await page.locator(`#m-needs .dc[data-task="${E.ids.question}"] .say textarea`).inputValue().catch(() => '') === 'keep it for now');
  await page.locator(`#m-needs .dc[data-task="${E.ids.question}"] .say .m-btn`, { hasText: 'Cancel' }).click();
  await page.locator(`#m-needs .dc[data-task="${E.ids.question}"] .m-btn.primary`).click();
  check('a question answered by its option (q answer)', await waitFor(() => db1(`SELECT text FROM events WHERE task_id=${E.ids.question} AND kind='answered'`) === 'Skip until fixed', 12000),
    db1(`SELECT text FROM events WHERE task_id=${E.ids.question} AND kind='answered'`));
  check('… the decisions left: one', await waitFor(async () => await page.locator('#m-needs .dc:not(.done)').count() === 1, 8000));
  check('… and the chip says so', await waitFor(async () => (await page.locator('#m-needchip').innerText()).trim() === '1 needs you'));
  await page.keyboard.press('Escape'); await sleep(300);

  // 2D: its own page, in portrait
  await page.locator('#p-home .m-sw button[data-view="2d"]').click();
  check('3D | 2D opens the portrait 2D page', await waitFor(async () => await shown(page) === 'flat' && await page.locator('#fl-body .fl-row').count() === 7));
  const flat = await page.evaluate(() => { const b = document.getElementById('fl-body'); return { w: b.scrollWidth <= b.clientWidth + 1,
    blocks: [...b.querySelectorAll('.fl-b')].map(x => { const r = x.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; }),
    lanes: [...b.querySelectorAll('.fl-row')].map(r => r.dataset.lane) }; });
  check('… a row per stage in the table’s order, Done’s piles last', JSON.stringify(flat.lanes) === JSON.stringify(['inbox', 'planning', 'plan_ready', 'ready', 'running', 'parked', 'done']), flat.lanes);
  check('… no sideways scroll, and every block at least 44 px', flat.w && flat.blocks.length >= 4 && flat.blocks.every(([w, hh]) => w >= 44 && hh >= 44), flat);
  check('at 390 px nothing is wider than the phone (2D)', await fits(page));
  await shot(page, 'flat');
  await page.locator(`#fl-body .fl-b[data-id="${E.ids.running}"]`).click();
  check('a block in 2D opens its task', await waitFor(async () => /Nightly backup check/.test(await page.locator('dialog.task-pane[open]').innerText().catch(() => ''))));
  await page.keyboard.press('Escape'); await sleep(300);
  await page.reload();
  check('the phone remembers 2D: it opens there next time', await waitFor(async () => await shown(page) === 'flat', 15000), await shown(page));
  await page.locator('#p-flat .m-sw button[data-view="3d"]').click();
  check('… and 3D brings the table back', await waitFor(async () => await shown(page) === 'home'));

  // #225: the monitors' new items: a calm chip over the table, a sheet with a block per monitor
  check('nothing new in the monitors: no chip', await page.locator('#m-newchip').isHidden());
  const MON = seedNew([['A', 'r1', 60, 'The quiz timer keeps running after the last answer.'], ['A', 'r2', 120, 'Library button shows for a role that can’t use it.'],
    ['A', 'r3', 180, 'Attendance saves twice when the network drops.'], ['A', 'r4', 240, 'The class list is empty after switching schools.'],
    ['B', 'p1', 3600, '412 commits to pull · 30 Oct–23 Nov']]);
  await page.evaluate(() => GFM.refresh());
  check('new items: a chip, "5 new · 2 monitors"', await waitFor(async () => (await page.locator('#m-newchip').innerText().catch(() => '')).trim() === '5 new · 2 monitors'),
    await page.locator('#m-newchip').innerText().catch(() => ''));
  const chipBg = await page.evaluate(() => ['m-newchip', 'm-needchip'].map(i => getComputedStyle(document.getElementById(i)).backgroundColor));
  check('… calm: not the orange of "needs you"', chipBg[0] !== chipBg[1], chipBg);
  await shot(page, 'new-chip');
  await page.locator('#m-newchip').click();
  check('the chip opens a sheet: New since you looked, a block per monitor', await waitFor(async () => await page.locator('#m-new .hm-block').count() === 2)
    && /New since you looked/.test(await page.locator('#m-new .sh-hd').innerText()), await page.locator('#m-new').innerText().catch(() => 'no sheet'));
  const blk = await page.$$eval('#m-new .hm-block', els => els.map(e => [Number(e.dataset.mon), e.querySelector('.hm-bn').textContent, e.querySelectorAll('.hm-item').length,
    (e.querySelector('.hm-more') || {}).textContent || '', (e.querySelector('.hm-grp') || {}).textContent || '']));
  check('… the newest item’s monitor first; its group and exact count; 3 items, then "1 more from" it', JSON.stringify(blk) === JSON.stringify([
    [MON.A, '4 new', 3, '1 more from Bug sheet: new rows', 'Region A'], [MON.B, '1 new', 1, '', 'Repos']]), blk);
  check('… the total and mark all seen on top', /5 new from 2 monitors/.test(await page.locator('#m-new .hm-newtop').innerText()) && await page.locator('#m-new .hm-seen-all').isVisible());
  check('at 390 px nothing is wider than the phone, nothing under 12 px, no target under 44 px (the new items)', await fits(page) && !(await small(page)).length && !(await tiny(page)).length,
    [...await small(page), ...await tiny(page)]);
  await shot(page, 'new-sheet');
  await page.locator('#m-new .hm-more').click();
  check('"1 more from" opens that block', await waitFor(async () => await page.locator(`#m-new .hm-block[data-mon="${MON.A}"] .hm-item`).count() === 4));
  await page.locator(`#m-new .hm-block[data-mon="${MON.A}"] .hm-item >> nth=0 >> button:has-text("Open")`).click();
  check('Open: Home’s item window, over the sheet', await waitFor(async () => /quiz timer/.test(await page.locator('#hm-dlg[open]').innerText().catch(() => ''))));
  check('… and the item is seen', await waitFor(() => newOf(MON.A) === 3));
  await page.locator('#hm-dlg button:has-text("Close")').click();
  check('… its block says so', await waitFor(async () => (await page.locator(`#m-new .hm-block[data-mon="${MON.A}"] .hm-bn`).innerText()) === '3 new'));
  await page.locator(`#m-new .hm-block[data-mon="${MON.B}"] .hm-seen`).click();
  check('a block’s mark seen clears only its monitor', await waitFor(() => newOf(MON.B) === 0) && newOf(MON.A) === 3);
  check('… its block goes, and the chip follows: "3 new · 1 monitor"', await waitFor(async () => await page.locator('#m-new .hm-block').count() === 1
    && (await page.locator('#m-newchip').innerText()).trim() === '3 new · 1 monitor'), await page.locator('#m-newchip').innerText());
  await page.locator('#m-new .hm-seen-all').click();
  check('mark all seen: nothing new, and no chip', await waitFor(() => newOf() === 0) && await waitFor(async () => await page.locator('#m-newchip').isHidden()
    && /Nothing new since you looked/.test(await page.locator('#m-new').innerText())));
  await page.locator('#m-new').getByRole('button', { name: 'Close' }).click();
  check('… the sheet closes', await waitFor(async () => await page.locator('#m-new').count() === 0));
  // in the phone's dark theme: light words on a dark strip
  seedNew([['A', 'r5', 30, 'Voice note plays at double speed on older phones.'], ['B', 'p2', 90, 'Lesson 12’s slide 3 is missing its picture.']]);
  const dctx0 = await browser.newContext({ ...phone, colorScheme: 'dark' });
  const dk = await dctx0.newPage();
  dk.on('pageerror', (e) => errors.push(String(e)));
  await dk.goto(E.base + '/m');
  await dk.locator('#p-home').waitFor({ timeout: 20000 });
  await waitFor(async () => await dk.locator('#m-newchip').isVisible());
  await dk.locator('#m-newchip').click();
  await waitFor(async () => await dk.locator('#m-new .hm-block').count() === 2);
  const dark = await dk.evaluate(() => { const g = (q, k) => getComputedStyle(document.querySelector(q))[k];
    return { strip: g('#m-new .hm-bh', 'backgroundColor'), name: g('#m-new .hm-bname', 'color'), sheet: g('#m-new', 'backgroundColor'), item: g('#m-new .hm-item .txt', 'color') }; });
  check('dark: light words on the dark sheet and strips', lum(dark.name) > lum(dark.strip) + 80 && lum(dark.item) > lum(dark.sheet) + 80 && lum(dark.sheet) < 60, dark);
  await shot(dk, 'new-sheet-dark');
  await dctx0.close();
  E.py(`import opq, opq_monitor as mon; mon.mark_seen(opq.db())`);
  await page.evaluate(() => GFM.refresh());

  // ⋯
  await page.locator('#p-home [aria-label="This phone"]').click();
  await waitFor(async () => /Monthly report/.test(await page.locator('#m-sheet').innerText()));
  const sheet = await page.locator('#m-sheet').innerText();
  check('⋯: the call language, the motion, what tasks made lately, the full dashboard', ['Call language', 'Motion', 'Made lately', 'Monthly report', 'The full dashboard'].every(w => sheet.includes(w))
    && !/Unpair|Forget this phone/.test(sheet), sheet);
  check('⋯: no "null" where the desk has no row', !/null/.test(sheet), sheet);
  await page.locator('#m-sheet').getByRole('button', { name: 'Close' }).click();

  // offline: it waits, says so, and goes when back
  await page.locator('#m-gf').click();
  await waitFor(async () => await shown(page) === 'chat');
  await ctx.setOffline(true);
  await page.evaluate(() => dispatchEvent(new Event('offline')));
  check('offline: the page says so', await waitFor(async () => await page.locator('#p-chat .m-note.off').isVisible()));
  await page.locator('#chat-input').fill('typed in the tunnel');
  await page.locator('#chat-form .go').click();
  check('offline: the message waits on the phone, and says it does', await waitFor(async () => /1 message waits for the connection/.test(await page.locator('#m-wait').innerText())),
    await page.locator('#m-wait').innerText());
  check('offline: … it hasn’t gone', !E.got().some(g => g.text === 'typed in the tunnel'));
  const offlineState = await page.evaluate(async () => { const r = await fetch('/api/m/state'); return { ok: r.ok, off: r.headers.get('X-Varys-Offline') }; });
  check('offline: the last state comes from the phone (marked)', offlineState.ok && offlineState.off === '1', offlineState);
  await shot(page, 'offline');
  await ctx.setOffline(false);
  await page.evaluate(() => dispatchEvent(new Event('online')));
  check('back online: it goes, and the note clears', await waitFor(() => E.got().some(g => g.text === 'typed in the tunnel'), 10000)
    && await waitFor(async () => await page.locator('#m-wait').isHidden()), E.got().map(g => g.text));
  check('no script errors at the desk', !errors.length, errors);
  await ctx.close();

  // ── a full day (#215): 10 decisions with real-length words, a long chat, at 390 × 844 and 360 × 780 ──
  fullDay(E);
  for (const [w, hgt] of [[390, 844], [360, 780]]) {
    const fctx = await browser.newContext({ ...phone, viewport: { width: w, height: hgt } });
    const fp = await fctx.newPage();
    const ferr = []; fp.on('pageerror', (e) => ferr.push(String(e)));
    await fp.goto(E.base + '/m');
    await fp.locator('#p-home').waitFor({ timeout: 20000 });
    await waitFor(async () => Number((/(\d+) need/.exec(await fp.locator('#m-needchip').innerText().catch(() => '')) || [])[1]) >= 8);
    await sleep(1500);
    if (w === 390) {  // the first load, as the phone fetched it (compressed); the stream is still open, so not counted
      const kb = await fp.evaluate(() => Math.round([performance.getEntriesByType('navigation')[0], ...performance.getEntriesByType('resource')]
        .reduce((a, e) => a + (e.transferSize || 0), 0) / 1024));
      check(`the first load is at most 300 KB transferred (${kb} KB)`, kb > 0 && kb <= 300, kb);
      const rk = await fp.evaluate(async () => { const r = await fetch('/api/m/state', { cache: 'no-store' });  // its size on the wire (compressed)
        return r.headers.get('Content-Encoding') === 'gzip' ? Math.round(Number(r.headers.get('Content-Length')) / 102.4) / 10 : -1; });
      check(`a refresh of the state is at most 30 KB (${rk} KB)`, rk > 0 && rk <= 30, rk);
    }
    check(`a full day at ${w} × ${hgt}: nothing is wider than the phone (the table)`, await fits(fp), await fp.evaluate(() => [innerWidth, screen.width, document.documentElement.scrollWidth]));
    check(`a full day at ${w} × ${hgt}: nothing under 12 px, no target under 44 px (the table)`, !(await small(fp)).length && !(await tiny(fp)).length, [...await small(fp), ...await tiny(fp)]);
    await shot(fp, `full-day-home-${w}`);
    await fp.locator('#m-gf').click();
    await waitFor(async () => await shown(fp) === 'chat');
    await sleep(800);
    const g = await noGap(fp);
    check(`a full day at ${w} × ${hgt}: nothing blank under the chat`, g === true, g);
    check(`a full day at ${w} × ${hgt}: nothing is wider than the phone (the chat)`, await fits(fp));
    check(`a full day at ${w} × ${hgt}: nothing under 12 px but times, no target under 44 px (the chat)`, !(await small(fp)).length && !(await tiny(fp)).length, [...await small(fp), ...await tiny(fp)]);
    await shot(fp, `full-day-chat-${w}`);
    await fp.locator('#m-back').click();
    await fp.locator('#m-needchip').click();
    await waitFor(async () => await fp.locator('#m-needs .dc').count() >= 8);
    check(`a full day at ${w} × ${hgt}: the decisions fit, nothing small`, await fits(fp) && !(await small(fp)).length && !(await tiny(fp)).length, [...await small(fp), ...await tiny(fp)]);
    await shot(fp, `full-day-needs-${w}`);
    await fp.keyboard.press('Escape'); await sleep(300);
    await fp.locator('#p-home .m-sw button[data-view="2d"]').click();
    await waitFor(async () => await shown(fp) === 'flat');
    const fl = await fp.evaluate(() => { const b = document.getElementById('fl-body'); return b.scrollWidth <= b.clientWidth + 1; });
    check(`a full day at ${w} × ${hgt}: the 2D page has no sideways scroll, nothing small`, fl && await fits(fp) && !(await small(fp)).length && !(await tiny(fp)).length,
      [fl, ...await small(fp), ...await tiny(fp)]);
    await shot(fp, `full-day-flat-${w}`);
    check(`a full day at ${w} × ${hgt}: no script errors`, !ferr.length, ferr);
    await fctx.close();
  }

  // ── through the link ──
  const rctx = await browser.newContext({ ...phone, extraHTTPHeaders: { 'Tailscale-User-Login': E.USER } });
  const rp = await rctx.newPage();
  const rerr = [];
  rp.on('pageerror', (e) => rerr.push(String(e)));
  await rp.goto(E.remoteBase + '/');
  check('the owner’s login opens the app on the first visit: no code, no pairing screen', await waitFor(async () => await rp.locator('#p-home').isVisible(), 15000)
    && rp.url().endsWith('/m') && await rp.locator('#pair, #pair-code, #m-nocookie').count() === 0, await rp.locator('body').innerText());
  const ck = (await rctx.cookies()).find(c => c.name === 'gf_device');
  check('… this browser got its own cookie (HttpOnly, SameSite=Strict)', !!ck && ck.httpOnly && ck.sameSite === 'Strict', ck);
  check('at 390 px nothing is wider than the phone (first visit)', await fits(rp));
  const st = await rp.evaluate(async () => (await fetch('/api/m/state')).status);
  check('… and the API answers it', st === 200, st);
  await rp.locator('#m-gf').click();
  check('… and the set-up card (in the chat) asks for notifications and the fingerprint', await waitFor(async () => await rp.locator('#m-setup').isVisible()
    && await rp.locator('#m-push-on').count() === 1 && await rp.locator('#m-fp-on').count() === 1));
  await shot(rp, 'setup');
  // the fingerprint: Chromium's virtual authenticator, with the person verified
  const cdp = await rctx.newCDPSession(rp);
  await cdp.send('WebAuthn.enable');
  await cdp.send('WebAuthn.addVirtualAuthenticator', { options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true,
    hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } });
  await rp.locator('#m-fp-on').click();
  const keyOn = await waitFor(() => E.py(`import opq, opq_webauthn as W; print(len(W.keys_of(opq.db(), 1)) if opq.db().execute("SELECT 1 FROM devices WHERE id=1").fetchone() else -1)`).trim() !== '0', 10000);
  check('the fingerprint is set up on the phone', keyOn, await rp.evaluate(() => document.getElementById('toast').textContent));
  await rp.locator('#m-back').click();
  // a production step from the phone: the fingerprint is the confirmation (no Undo wait), 428, then through
  await rp.evaluate(() => GFM.refresh());
  await rp.locator('#m-needchip').click();
  const needCard = rp.locator(`#m-needs .dc[data-task="${E.ids.need}"]`);
  await needCard.waitFor({ timeout: 10000 });
  check('… its Approve shows the fingerprint', await needCard.locator('.m-btn.primary svg').count() === 1);
  await needCard.locator('.m-btn.primary').click();
  check('a production step from the phone goes through with the fingerprint', await waitFor(() => db1(`SELECT status FROM needs WHERE task_id=${E.ids.need}`) === 'approved', 15000));
  check('… and the dashboard recorded the fingerprint', db1("SELECT count(*) FROM events WHERE kind='fingerprint' AND text LIKE 'approve:%'") === '1');
  // #225: a monitor's new items, marked seen from the phone through the link
  await rp.keyboard.press('Escape'); await sleep(300);
  const MON2 = seedNew([['A', 'r9', 30, 'Search finds nothing for names with an apostrophe.'], ['B', 'p9', 60, 'A new branch to pull.']]);
  await rp.evaluate(() => GFM.refresh());
  await waitFor(async () => await rp.locator('#m-newchip').isVisible());
  await rp.locator('#m-newchip').click();
  await waitFor(async () => await rp.locator('#m-new .hm-block').count() === 2);
  await rp.locator(`#m-new .hm-block[data-mon="${MON2.A}"] .hm-seen`).click();
  check('through the link: a block’s mark seen clears its monitor', await waitFor(() => newOf(MON2.A) === 0) && newOf(MON2.B) === 1, [newOf(MON2.A), newOf(MON2.B)]);
  check('… and the chip follows', await waitFor(async () => (await rp.locator('#m-newchip').innerText()).trim() === '1 new · 1 monitor'));
  check('no script errors through the link', !rerr.length, rerr);
  await rctx.close();
  const octx = await browser.newContext({ ...phone, extraHTTPHeaders: { 'Tailscale-User-Login': 'someone@example.org' } });
  const op = await octx.newPage();
  const ores = await op.goto(E.remoteBase + '/m');
  check('another login on the tailnet gets nothing (403), and no cookie', ores.status() === 403 && !(await octx.cookies()).some(c => c.name === 'gf_device'), ores.status());
  await octx.close();

  // Settings › Phone at the desk lists it
  const dctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const dp = await dctx.newPage();
  await dp.goto(E.base + '/2d#settings-phone');
  check('Settings › Phone lists the phone, with its fingerprint', await waitFor(async () => /Pixel 9/.test(await dp.locator('[data-devices]').innerText().catch(() => ''))
    && /fingerprint set up/.test(await dp.locator('[data-devices]').innerText()), 20000), await dp.locator('[data-devices]').innerText().catch(() => 'no editor'));
  const devText = await dp.locator('[data-devices]').innerText();
  check('… with no “Pair a phone” and no code: Forget instead', !/Pair a phone|Unpair/.test(devText) && /Forget/.test(devText), devText);
  await dctx.close();
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `phone app ui ${fails()} failure(s)` : 'phone app ui ok');
process.exit(fails() ? 1 : 0);
