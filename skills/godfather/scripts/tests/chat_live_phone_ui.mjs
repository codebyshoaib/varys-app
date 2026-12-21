import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_live_phone_ui.mjs — Varys's reply as it is written (#312), on the phone app at 390 × 844, through the app's own
// stream (the stand-in Varys of phone_env.cjs, a live file the test writes as godfather-live-hook would):
//   the chat is open: a reply being written is one bubble in place of the dots, it grows a line at a time, ends as the
//   finished reply (the row landing in the conversation file) with the live piece gone in the same render and the words
//   shown once; nothing is wider than the phone; the live text is at least 12 px like the rest of the chat
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/chat_live_phone_ui.mjs
import { createRequire } from 'node:module';
import { mkdirSync, appendFileSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { tmpdir } = require('node:os');
const run = join(tmpdir(), `chat-live-phone-run-${process.pid}`);
mkdirSync(join(run, 'godfather'), { recursive: true });
process.env.XDG_RUNTIME_DIR = run;
const { setup, harness } = require('./phone_env.cjs');

const E = await setup('chat-live-phone');
const { check, waitFor, sleep, fails } = harness();
const LIVE = join(run, 'godfather/live.jsonl');
let idx = 0;
const piece = (delta, final = false) => appendFileSync(LIVE, JSON.stringify({ mid: 'p1', idx: idx++, final, delta, at: Date.now() / 1000 }) + '\n');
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
  const live = () => page.evaluate(() => { const n = document.querySelector('#chat-log .cl-wr'); return n ? { kids: n.querySelector('.md').children.length, text: n.querySelector('.md').innerText, caret: !!n.querySelector('.cl-caret') } : null; });
  piece('Two plans wait for you.\n');
  check('the first line shows as a live bubble', await waitFor(async () => (await live()) && /Two plans/.test((await live()).text)));
  piece('The first is the weekly chart.\nThe second is the backup check.\n');
  check('it grows a line at a time', await waitFor(async () => ((await live()) || {}).kids === 3));
  check('… with a caret while it is written', (await live()).caret);
  check('nothing is wider than the phone', await page.evaluate(() => document.documentElement.scrollWidth <= screen.width + 1));
  const fs = await page.evaluate(() => { const e = document.querySelector('#chat-log .cl-wr .md > *'); return e && getComputedStyle(e).fontSize; });
  check('the live text is 12 px or more', parseFloat(fs) >= 12, fs);
  const full = 'Two plans wait for you.\nThe first is the weekly chart.\nThe second is the backup check.\nBoth can wait until noon.';
  piece('Both can wait until noon.', true);
  await sleep(300);
  E.say(full);  // the finished block reaches the conversation file
  check('the finished reply lands: the live bubble goes, the words are there once', await waitFor(() => page.evaluate((t) => {
    const l = document.getElementById('chat-log');
    return !l.querySelector('.cl-wr') && l.innerText.split('Both can wait until noon.').length === 2;
  }, full), 8000));
  check('no page errors', errors.length === 0, errors);
} catch (e) {
  console.log('FAIL', e && e.stack || e);
  process.exitCode = 1;
} finally {
  if (browser) await browser.close();
  E.stop();
}
process.exit(process.exitCode || (fails() ? 1 : 0));
