import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// copy_hover_ui.mjs — #462 (and, 0.10.6, selecting text: a Copy button near the selection) on a throwaway dashboard: in the chat, a link, a file path or command in `code`, a code block and a link card
// show a small copy button while the pointer is over them (desk); it copies the raw address / the text and says "Copied"; it goes away
// when the pointer leaves; the message itself is not touched. On a touch screen (the phone's chat, and the desk's on a touch
// device) a long press copies and does not open the link; a short tap still opens it. Varys's reply comes through a stand-in
// session (phone_env.cjs). Every name and address is made up.
//
//   node tests/copy_hover_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh: it starts tmux)
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness } = require('./phone_env.cjs');

const E = await setup('copy-ui');
const shots = process.env.SHOTS;  // SHOTS=<folder> also saves screenshots
const shot = async (p, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await p.screenshot({ path: join(shots, name + '.png') }); } };
const { check, waitFor, sleep, fails } = harness();
const URL1 = 'https://example.org/report?id=7&x=1', PATH1 = '/home/op/out/smoke-focus-report.png', CMD = 'git status -sb', URL2 = 'https://github.com/o/r/pull/9';
E.say(`Here is [the report](${URL1}) and the picture ${'`' + PATH1 + '`'} (run ${'`' + CMD + '`'} to see it).\n\n${'```'}\nline one\n  line two\n${'```'}\n\nAlso ${URL2}`);
const browser = await chromium.launch({ channel: 'chromium' });
const outside = (ctx) => ctx.route(/^https?:\/\/(?!localhost)/, r => r.fulfill({ status: 200, contentType: 'text/html', body: '<title>outside</title>' }));
const clip = (p) => p.evaluate(() => navigator.clipboard.readText());
const btn = (p) => p.locator('button.gf-cp');
const visible = async (p) => (await btn(p).count()) > 0 && await btn(p).isVisible();
const logText = (p, sel) => p.evaluate((sel) => document.querySelector(sel).innerText, sel);
try {
  // ── at the desk, a mouse ──
  for (const path of ['/3d', '/text']) {
    const view = path.slice(1);
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: E.base });
    await outside(ctx);
    const p = await ctx.newPage();
    const errors = []; p.on('pageerror', e => errors.push(String(e)));
    await p.goto(E.base + path, { waitUntil: 'domcontentloaded' });
    const L = view === 'text' ? 'dialog[open] .gfc-log' : '.gfc-log';  // the text view keeps the chat in a popup
    if (view === 'text') { await p.locator('.gf-dock').waitFor({ timeout: 20000 }); await p.click('.gf-dock'); }
    check(`${view}: the reply is in the chat`, await waitFor(async () => (await p.locator(L + ' a.gf-link').count()) >= 2, 30000));
    const before = await logText(p, L);
    check(`${view}: no copy button until the pointer is over something`, !(await visible(p)));

    // a link: the raw address, not its label
    await p.locator(L + ' a.gf-link', { hasText: 'the report' }).hover();
    check(`${view}: hovering a link shows the copy button`, await waitFor(() => visible(p), 3000));
    const lb = await p.locator(L + ' a.gf-link', { hasText: 'the report' }).boundingBox(), bb = await btn(p).boundingBox();
    check(`${view}: … beside it, in the window`, bb && lb && Math.abs(bb.x + bb.width / 2 - (lb.x + lb.width)) < 40 && Math.abs(bb.y - lb.y) < 40 && bb.x >= 0 && bb.y >= 0, [bb, lb]);
    await shot(p, `desk-${view}-link`);
    await p.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2);  // the pointer travels onto the button: it stays
    await sleep(450);
    check(`${view}: … and stays while the pointer is on it`, await visible(p));
    await btn(p).click();
    check(`${view}: a click copies the raw address`, await waitFor(async () => (await clip(p)) === URL1), await clip(p));
    check(`${view}: … and says Copied`, await waitFor(() => p.evaluate(() => /Copied/.test(document.body.innerText)), 3000));
    check(`${view}: … and the link did not open (no tab, no outside call)`, ctx.pages().length === 1);

    // a path and a command in code
    await p.locator(L + ' code', { hasText: 'smoke-focus' }).hover();
    check(`${view}: hovering a file path shows it`, await waitFor(() => visible(p), 3000));
    await btn(p).click();
    check(`${view}: … it copies the path`, await waitFor(async () => (await clip(p)) === PATH1), await clip(p));
    await p.locator(L + ' code', { hasText: 'git status' }).hover();
    await sleep(100);
    await btn(p).click();
    check(`${view}: a command copies as typed`, await waitFor(async () => (await clip(p)) === CMD), await clip(p));

    // a code block: one button, the whole block
    await p.locator(L + ' pre').hover();
    check(`${view}: hovering a code block shows it`, await waitFor(() => visible(p), 3000));
    await shot(p, `desk-${view}-block`);
    await btn(p).click();
    check(`${view}: … it copies the block (no trailing newline, the indent kept)`, await waitFor(async () => (await clip(p)) === 'line one\n  line two'), JSON.stringify(await clip(p)));

    // a bare address
    await p.locator(L + ' a.gf-link', { hasText: 'PR #9' }).hover();
    await sleep(100);
    await btn(p).click();
    check(`${view}: a bare address copies too`, await waitFor(async () => (await clip(p)) === URL2), await clip(p));

    // selecting text: the same button near the selection, copying exactly it
    await p.mouse.move(5, 5);
    await waitFor(async () => !(await visible(p)), 3000);
    const para = p.locator(L + ' .md p', { hasText: 'Here is' }).first();
    const pb = await para.boundingBox();
    await p.mouse.move(pb.x + 3, pb.y + 9);
    await p.mouse.down();
    await p.mouse.move(pb.x + 120, pb.y + 9, { steps: 6 });
    await sleep(400);
    check(`${view}: no button while the drag is still going`, !(await visible(p)));
    await p.mouse.up();
    check(`${view}: selecting text shows the button when the mouse is let go`, await waitFor(() => visible(p), 3000));
    const picked = await p.evaluate(() => window.getSelection().toString());
    const sb = await btn(p).boundingBox(), sr = await p.evaluate(() => { const r = window.getSelection().getRangeAt(0).getClientRects(); const l = r[r.length - 1]; return { right: l.right, bottom: l.bottom }; });
    check(`${view}: … just right of the end of the selection, not over its text`, sb && sb.x >= sr.right && sb.x - sr.right < 20 && Math.abs(sb.y + sb.height / 2 - (sr.bottom - 11)) < 14, [sb, sr]);
    await shot(p, `desk-${view}-selection`);
    await btn(p).click();
    check(`${view}: a click copies exactly the selection`, picked.length > 3 && await waitFor(async () => (await clip(p)) === picked), [picked, await clip(p)]);
    check(`${view}: … the selection is still there`, (await p.evaluate(() => window.getSelection().toString())) === picked);
    await p.mouse.move(5, 5);  // (the pointer was over the next line's code: that would show the hover button, rightly)
    await p.evaluate(() => getSelection().removeAllRanges());
    check(`${view}: the button goes with the selection`, await waitFor(async () => !(await visible(p)), 3000));
    // a selection made by the page (the keyboard's shift-arrows do the same), made of a word and a bit of a link
    await p.evaluate(() => { const pe = [...document.querySelectorAll('.gfc-log .md p, dialog[open] .gfc-log .md p')].find(e => e.textContent.includes('Here is')); const r = document.createRange(); r.setStart(pe.firstChild, 0); r.setEnd(pe.firstChild, 7); const s = getSelection(); s.removeAllRanges(); s.addRange(r); });
    check(`${view}: a selection made without the mouse shows it too`, await waitFor(() => visible(p), 3000));
    await btn(p).click();
    await p.mouse.move(5, 5);
    check(`${view}: … and copies those seven characters, exactly`, await waitFor(async () => (await clip(p)) === 'Here is'), JSON.stringify(await clip(p)));
    if (view === '3d') {  // (in the text view Esc also closes the popup)
      await p.keyboard.press('Escape');
      check(`${view}: Esc puts the button away`, await waitFor(async () => !(await visible(p)), 3000));
    }
    // a selection that strays outside the chat gets none
    await p.evaluate(() => { const c = document.getElementById('outside-sel') || Object.assign(document.createElement('p'), { id: 'outside-sel', textContent: 'outside words here' }); c.style.cssText = 'position:fixed;left:20px;top:60px;z-index:9999;background:#fff;color:#000'; (document.querySelector('dialog[open]') || document.body).append(c);
      const r = document.createRange(); r.selectNodeContents(c); const s = getSelection(); s.removeAllRanges(); s.addRange(r); });
    await sleep(500);
    check(`${view}: words selected outside the chat get no button`, !(await visible(p)));
    await p.evaluate(() => { const lg = document.querySelector('.gfc-log') && [...document.querySelectorAll('.gfc-log')].find(e => e.offsetParent); const o = document.getElementById('outside-sel'); const r = document.createRange(); r.setStart(o.firstChild, 3); r.setEnd(lg.querySelector('.md p').firstChild, 6); const s = getSelection(); s.removeAllRanges(); s.addRange(r); });
    await sleep(500);
    check(`${view}: nor does a selection running from outside into the chat`, !(await visible(p)));
    await p.evaluate(() => getSelection().removeAllRanges());
    // words typed in the box are the box's
    await p.fill('#chat-input', 'some words typed here');
    await p.evaluate(() => { const i = document.querySelector('#chat-input'); i.focus(); i.setSelectionRange(0, 9); });
    await sleep(500);
    check(`${view}: words selected in the message box get no button`, !(await visible(p)));
    await p.fill('#chat-input', '');

    // a task's window: its text too
    if (view === '3d') {
      await p.evaluate((id) => window.GF.openTaskPane(id), E.ids.plan);
      await p.locator('dialog.task-pane[open]').waitFor({ timeout: 20000 });
      await sleep(800);
      const sel = await p.evaluate(() => { const d = document.querySelector('dialog.task-pane[open]');
        const w = document.createTreeWalker(d, NodeFilter.SHOW_TEXT, { acceptNode: n => n.textContent.trim().length > 12 && n.parentElement.offsetParent && !n.parentElement.closest('textarea,input,script,style') ? 1 : 3 });
        const n = w.nextNode(); const r = document.createRange(); r.setStart(n, 0); r.setEnd(n, Math.min(n.textContent.length, 12)); const s = getSelection(); s.removeAllRanges(); s.addRange(r); return s.toString(); });
      check(`${view}: selecting words in a task's window shows the button`, sel.length > 3 && await waitFor(() => visible(p), 3000), sel);
      await btn(p).click();
      check(`${view}: … and copies them`, await waitFor(async () => (await clip(p)) === sel), [sel, await clip(p)]);
      await p.evaluate(() => getSelection().removeAllRanges());
      await p.keyboard.press('Escape');
    }

    // away it goes
    await p.mouse.move(5, 5);
    check(`${view}: the button goes when the pointer leaves`, await waitFor(async () => !(await visible(p)), 3000));
    check(`${view}: the message reads the same (nothing was added to it)`, (await logText(p, L)) === before);

    // outside the chat: nothing
    await p.mouse.move(640, 20);
    const outsideCode = await p.evaluate(() => { const c = document.createElement('code'); c.id = 'outside-code'; c.textContent = 'not in the chat'; c.style.cssText = 'position:fixed;left:20px;top:20px;z-index:9999;background:#fff;color:#000'; (document.querySelector('dialog[open]') || document.body).append(c); return true; });
    await p.locator('#outside-code').hover();
    await sleep(500);
    check(`${view}: code outside the chat gets no button`, outsideCode && !(await visible(p)));
    check(`${view}: no script errors`, !errors.length, errors);
    await ctx.close();
  }

  // ── a touch screen: the phone's chat ──
  {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: E.base });
    await outside(ctx);
    const p = await ctx.newPage();
    const errors = []; p.on('pageerror', e => errors.push(String(e)));
    await p.goto(E.base + '/m', { waitUntil: 'domcontentloaded' });
    await p.locator('#m-gf').click();
    check('phone: the reply is in the chat', await waitFor(async () => (await p.locator('#chat-log a.gf-link').count()) >= 2, 30000));
    // a finger on an element: touchstart, wait, touchend, then the click a browser sends after a touch; returns whether that click was cancelled
    const press = (sel, text, ms) => p.evaluate(async ([sel, text, ms]) => {
      const el = [...document.querySelectorAll(sel)].find(e => e.textContent.includes(text));
      const r = el.getBoundingClientRect(), x = r.left + 4, y = r.top + r.height / 2;
      const t = new Touch({ identifier: 7, target: el, clientX: x, clientY: y });
      el.dispatchEvent(new TouchEvent('touchstart', { touches: [t], targetTouches: [t], changedTouches: [t], bubbles: true, cancelable: true }));
      await new Promise(r => setTimeout(r, ms));
      el.dispatchEvent(new TouchEvent('touchend', { touches: [], targetTouches: [], changedTouches: [t], bubbles: true, cancelable: true }));
      const click = new MouseEvent('click', { bubbles: true, cancelable: true, clientX: x, clientY: y, view: window });
      el.dispatchEvent(click);
      return click.defaultPrevented;
    }, [sel, text, ms]);
    await p.evaluate(() => navigator.clipboard.writeText('untouched'));
    const tap = await press('#chat-log a.gf-link', 'the report', 120);
    check('phone: a short tap copies nothing', (await clip(p)) === 'untouched', await clip(p));
    check('phone: … and its click is left alone (the link opens as ever)', tap === false, tap);
    await sleep(600);
    check('phone: … the tap opened the link in a tab, as ever', ctx.pages().length === 2, ctx.pages().length);
    const tabs = ctx.pages().length;
    const lp = await press('#chat-log a.gf-link', 'the report', 800);
    check('phone: a long press on a link copies the raw address', await waitFor(async () => (await clip(p)) === URL1), await clip(p));
    check('phone: … says Copied', await waitFor(() => p.evaluate(() => /Copied/.test(document.body.innerText)), 3000));
    check('phone: … and the click after it is cancelled (the link does not open)', lp === true && ctx.pages().length === tabs, [lp, ctx.pages().length, tabs]);
    await press('#chat-log code', 'smoke-focus', 800);
    check('phone: a long press on a path copies it', await waitFor(async () => (await clip(p)) === PATH1), await clip(p));
    await press('#chat-log pre', 'line one', 800);
    check('phone: … a code block', await waitFor(async () => (await clip(p)) === 'line one\n  line two'), JSON.stringify(await clip(p)));
    // a finger that moves is a scroll, not a press
    await p.evaluate(() => navigator.clipboard.writeText('untouched'));
    await p.evaluate(async () => {
      const el = [...document.querySelectorAll('#chat-log code')].find(e => e.textContent.includes('git status'));
      const r = el.getBoundingClientRect();
      const a = new Touch({ identifier: 8, target: el, clientX: r.left + 3, clientY: r.top + 3 }), b = new Touch({ identifier: 8, target: el, clientX: r.left + 3, clientY: r.top + 40 });
      el.dispatchEvent(new TouchEvent('touchstart', { touches: [a], targetTouches: [a], changedTouches: [a], bubbles: true }));
      await new Promise(r => setTimeout(r, 100));
      el.dispatchEvent(new TouchEvent('touchmove', { touches: [b], targetTouches: [b], changedTouches: [b], bubbles: true }));
      await new Promise(r => setTimeout(r, 800));
      el.dispatchEvent(new TouchEvent('touchend', { touches: [], targetTouches: [], changedTouches: [b], bubbles: true }));
    });
    check('phone: a finger that moves (a scroll) copies nothing', (await clip(p)) === 'untouched', await clip(p));
    check('phone: no hover button on a touch screen', !(await visible(p)));
    // selecting text on a touch screen: the same button, above the selection
    await p.evaluate(() => { const pe = [...document.querySelectorAll('#chat-log .md p')].find(e => e.textContent.includes('Here is')); const r = document.createRange(); r.setStart(pe.firstChild, 0); r.setEnd(pe.firstChild, 7); const s = getSelection(); s.removeAllRanges(); s.addRange(r); });
    check('phone: selecting words shows the button (after a short wait)', await waitFor(() => visible(p), 4000));
    const sb2 = await btn(p).boundingBox(), sr2 = await p.evaluate(() => { const r = getSelection().getRangeAt(0).getClientRects()[0]; return { top: r.top, left: r.left }; });
    check('phone: … above the selection, where the phone\'s own handles are not', sb2 && sb2.y + sb2.height <= sr2.top + 2, [sb2, sr2]);
    await btn(p).tap();
    check('phone: a tap copies exactly the selection', await waitFor(async () => (await clip(p)) === 'Here is'), JSON.stringify(await clip(p)));
    await p.evaluate(() => getSelection().removeAllRanges());
    check('phone: the button goes with the selection', await waitFor(async () => !(await visible(p)), 4000));

    check('phone: no script errors', !errors.length, errors);
    await ctx.close();
  }
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `${fails()} failure(s)` : 'all ok');
process.exit(fails() ? 1 : 0);
