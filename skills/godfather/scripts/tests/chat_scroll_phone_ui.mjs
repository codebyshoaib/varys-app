import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_scroll_phone_ui.mjs — on the phone app (390 × 844) the chat never moves under a reader, and its box stays at five lines (#418):
// scrolled up, a new message from Varys (the poll) leaves the view where it is and shows the "new messages" pill, which jumps to the
// newest; at the bottom the newest is followed; the box grows to five lines then scrolls inside, and is one line again once sent.
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/chat_scroll_phone_ui.mjs
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness, fullDay } = require('./phone_env.cjs');

const E = await setup('chat-scroll-phone');
fullDay(E);
const { check, waitFor, sleep, fails } = harness();
let browser;
try {
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(E.base + '/m', { waitUntil: 'domcontentloaded' });
  await page.locator('#m-gf').click();
  check('the chat is open', await waitFor(() => page.locator('#chat-log').isVisible()));
  await sleep(1500);
  const gap = () => page.evaluate(() => { const l = document.getElementById('chat-log'); return Math.round(l.scrollHeight - l.scrollTop - l.clientHeight); });
  const top = () => page.evaluate(() => Math.round(document.getElementById('chat-log').scrollTop));
  const pill = () => page.evaluate(() => { const b = document.querySelector('#chat-log .cl-pill'); return b && !b.hidden && b.getBoundingClientRect().height > 0 ? b.textContent : null; });
  check('it starts at the bottom, no pill', (await gap()) < 6 && !(await pill()), [await gap(), await pill()]);
  E.say('First new message while you are at the bottom.');
  check('at the bottom: the new message is followed', await waitFor(async () => (await page.evaluate(() => document.getElementById('chat-log').innerText.includes('First new message'))) && (await gap()) < 6, 9000), await gap());
  await page.evaluate(() => { const l = document.getElementById('chat-log'); l.scrollTop = Math.round(l.scrollHeight * 0.4); });
  await sleep(300);
  const t0 = await top();
  check('scrolled up: not at the bottom', (await gap()) > 200, await gap());
  E.say('Second new message while you read above.');
  check('the poll brings it', await waitFor(() => page.evaluate(() => document.getElementById('chat-log').innerText.includes('Second new message')), 9000));
  await sleep(500);
  check('… the view did not move', (await top()) === t0, [t0, await top()]);
  check('… the pill says so', /New message|new message/.test(await pill() || ''), await pill());
  await page.locator('#chat-log .cl-pill').click();
  check('the pill jumps to the newest', await waitFor(async () => (await gap()) < 6), await gap());
  check('… and goes', await waitFor(async () => !(await pill())));

  // the box: five lines, then it scrolls inside
  const bx = () => page.evaluate(() => { const t = document.getElementById('chat-input'), cs = getComputedStyle(t); return { h: Math.round(t.getBoundingClientRect().height), over: cs.overflowY, scrolls: t.scrollHeight > t.clientHeight + 1 }; });
  const one = await bx();
  await page.locator('#chat-input').click();
  await page.evaluate(() => { const t = document.getElementById('chat-input'); t.value = Array.from({ length: 14 }, (_, i) => 'line ' + (i + 1)).join('\n'); t.dispatchEvent(new Event('input', { bubbles: true })); });
  await sleep(200);
  const many = await bx();
  check('the box grows, then stops (five lines: about 22 px each, 18 px of border)', many.h > one.h && many.h <= 5 * 22 + 18 + 4, { one: one.h, many: many.h });
  check('… and scrolls inside', many.over === 'auto' && many.scrolls, many);
  check('no page errors', errors.length === 0, errors);
} catch (e) {
  console.log('FAIL', e && e.stack || e);
  process.exitCode = 1;
} finally {
  if (browser) await browser.close();
  E.stop();
}
process.exit(process.exitCode || (fails() ? 1 : 0));
