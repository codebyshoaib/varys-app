import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// call_live_ui.mjs — a call speaks a reply while it is written (#312), on the phone app at 390 × 844, through the app's own
// stream (the stand-in Varys of phone_env.cjs, a live file the test writes as godfather-live-hook would). The phone's
// speech is stood in for as in call_mode_ui.mjs.
//   the first finished line is spoken while the rest is still being written (before the reply's row exists)
//   a sentence at a time, each once: the row that lands after is not spoken again, not even when it lands before the last piece
//   a long reply: three sentences as they come, then (when the whole reply is in) "The rest is in the chat."; a reply of four
//     sentences or fewer is all spoken, as before
//   between two pieces the call keeps its turn (the mic stays closed: no "your turn" in the middle of a reply)
//   cutting in marks the reply as cut: none of the rest of it is spoken, nor its row; the next reply is spoken
//   no live events: the block is spoken as it always was (call_mode_ui.mjs)
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/call_live_ui.mjs   (through tests/run-ui.sh)
import { createRequire } from 'node:module';
import { mkdirSync, appendFileSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const run = join(tmpdir(), `call-live-run-${process.pid}`);
mkdirSync(join(run, 'godfather'), { recursive: true });
process.env.XDG_RUNTIME_DIR = run;
const { setup, harness } = require('./phone_env.cjs');

const E = await setup('call-live', 'CALL_PAUSE=0.6\nCALL_CUE=0.8\n');
const { check, waitFor, sleep, fails } = harness();
const LIVE = join(run, 'godfather/live.jsonl');
let mid = 'a', idx = 0;
const piece = (delta, final = false) => appendFileSync(LIVE, JSON.stringify({ mid, idx: idx++, final, delta, at: Date.now() / 1000 }) + '\n');
const reply = (m) => { mid = m; idx = 0; };
const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });

const FAKES = () => {
  const log = window.__call = { srs: [], spoken: [], cancels: 0, locks: 0, released: 0, holdSpeech: false, gain: null,
    voices: [{ name: 'English', lang: 'en-US' }, { name: 'Urdu', lang: 'ur-PK' }] };
  class FakeSR {
    constructor() { this.lang = ''; this.started = false; log.srs.push(this); }
    start() { this.started = true; log.active = this; }
    stop() { this._end(); }
    abort() { this._end(); }
    _end() { if (!this.started) return; this.started = false; if (log.active === this) log.active = null; setTimeout(() => this.onend && this.onend(), 0); }
  }
  window.SpeechRecognition = FakeSR; window.webkitSpeechRecognition = FakeSR;
  log.say = (text, final = true) => {
    const r = log.active;
    if (!r || !r.onresult) return false;
    const res = [{ transcript: text }]; res.isFinal = final;
    r.onresult({ resultIndex: 0, results: [res] });
    return true;
  };
  const synth = { getVoices: () => log.voices, onvoiceschanged: null,
    speak(u) { log.spoken.push({ text: u.text, lang: u.lang, voice: u.voice ? u.voice.name : null, srOn: !!log.active });
      if (log.holdSpeech) { log.held = u; return; }
      setTimeout(() => u.onend && u.onend(), 40); },
    cancel() { log.cancels++; log.held = null; } };
  Object.defineProperty(window, 'speechSynthesis', { value: synth, configurable: true });
  window.SpeechSynthesisUtterance = class { constructor(t) { this.text = t; } };
  navigator.mediaDevices.getUserMedia = async () => {
    const ac = new AudioContext(), o = ac.createOscillator(), g = ac.createGain(), d = ac.createMediaStreamDestination();
    g.gain.value = 0; o.connect(g); g.connect(d); o.start(); log.gain = g;
    return d.stream;
  };
  Object.defineProperty(navigator, 'wakeLock', { value: { request: async () => { log.locks++; return { release: async () => { log.released++; } }; } }, configurable: true });
};

try {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  await ctx.addInitScript(FAKES);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  const C = () => page.evaluate(() => ({ ...(window.GFCall && window.GFCall.debug() || {}), active: !!window.__call.active, spoken: window.__call.spoken, cancels: window.__call.cancels }));
  const said = async () => (await C()).spoken.map(s => s.text).filter(t => t !== 'Hmm.');  // (the silent lead-in is "Hmm." at volume 0)
  const say = (text, final = true) => page.evaluate(([t, f]) => window.__call.say(t, f), [text, final]);
  await page.goto(E.base + '/#/call');
  await page.getByRole('button', { name: 'Start the call' }).waitFor({ timeout: 20000 });
  await page.waitForFunction(() => window.V && window.V.phone && window.V.state());
  await page.getByRole('button', { name: 'Start the call' }).click();
  await page.locator('#gf-call').waitFor({ timeout: 10000 });
  check('the call is open, your turn', await waitFor(async () => { const c = await C(); return c.state === 'listening' && c.active; }));
  await sleep(1500);  // the stream is open

  // a long reply, written line by line
  reply('a');
  piece('Four things need you.\n');
  check('the first finished line is spoken while the reply is still being written', await waitFor(async () => (await said()).join('|') === 'Four things need you.', 6000), await said());
  check('… no row exists yet', !E.got().some(g => g.text && /Four things/.test(g.text)));
  await sleep(1500);
  const mid1 = await C();
  check('between two pieces the call keeps its turn (not "your turn", the mic closed)', mid1.state === 'speaking' && !mid1.active, [mid1.state, mid1.active]);
  piece('First, the CDN move waits.\nSecond, a plan is ready.\n');
  check('the next lines follow, a sentence at a time', await waitFor(async () => (await said()).join('|') === 'Four things need you.|First, the CDN move waits.|Second, a plan is ready.', 6000), await said());
  piece('Third, a flaky test.\nFourth, the limits.\n');
  await sleep(1500);
  check('after three sentences it waits for the whole reply', (await said()).length === 3, await said());
  piece('Fifth, a note.', true);
  check('the whole reply is in: "The rest is in the chat."', await waitFor(async () => (await said()).join('|').endsWith('Second, a plan is ready.|The rest is in the chat.'), 6000), await said());
  E.say('Four things need you.\nFirst, the CDN move waits.\nSecond, a plan is ready.\nThird, a flaky test.\nFourth, the limits.\nFifth, a note.');
  await sleep(2500);
  check('its row lands: nothing is spoken twice', (await said()).length === 4 && new Set(await said()).size === 4, await said());
  check('then your turn again', await waitFor(async () => { const c = await C(); return c.state === 'listening' && c.active; }, 6000));

  // a short reply: all of it, once
  await page.evaluate(() => { window.__call.spoken = []; });
  reply('b');
  piece('Done.\nThe PR is merged.\n');
  check('a short reply: spoken as it comes', await waitFor(async () => (await said()).join('|') === 'Done.|The PR is merged.', 6000), await said());
  piece('Next?', true);
  check('… all of it, with its last line', await waitFor(async () => (await said()).join('|') === 'Done.|The PR is merged.|Next?', 6000), await said());
  E.say('Done.\nThe PR is merged.\nNext?');
  await sleep(2000);
  check('… and its row is not spoken again', (await said()).length === 3, await said());
  await waitFor(async () => (await C()).state === 'listening', 6000);

  // the row before the last piece
  await page.evaluate(() => { window.__call.spoken = []; });
  reply('c');
  piece('One thing.\n');
  await waitFor(async () => (await said()).length === 1, 6000);
  E.say('One thing.\nIt is small.');
  await sleep(1200);
  piece('It is small.', true);
  await sleep(2500);
  check('a row that lands before the last piece: each sentence once', (await said()).join('|') === 'One thing.|It is small.', await said());
  await waitFor(async () => (await C()).state === 'listening', 6000);

  // cutting in
  await page.evaluate(() => { window.__call.spoken = []; window.__call.holdSpeech = true; });
  reply('d');
  piece('Here is a long answer.\nIt keeps going for a while.\n');
  check('(it speaks)', await waitFor(async () => (await C()).state === 'speaking', 6000));
  const c0 = (await C()).cancels;
  await waitFor(async () => page.evaluate(() => !!window.__call.gain), 3000);
  await page.evaluate(() => { window.__call.gain.gain.value = 0.6; });
  check('you cut in: it stops and the mic opens', await waitFor(async () => { const c = await C(); return c.cancels > c0 && c.state === 'listening' && c.active && c.barged >= 1; }, 6000), await C());
  await page.evaluate(() => { window.__call.holdSpeech = false; window.__call.gain.gain.value = 0; window.__call.spoken = []; });
  piece('And then a third thing.\nAnd a fourth.\n');
  piece('The end.', true);
  E.say('Here is a long answer.\nIt keeps going for a while.\nAnd then a third thing.\nAnd a fourth.\nThe end.');
  await sleep(2500);
  check('the rest of that reply is never spoken, nor its row', (await said()).length === 0, await said());
  check('… your turn stays', (await C()).state === 'listening');
  reply('e');
  piece('A new answer.', true);
  E.say('A new answer.');
  check('the next reply is spoken', await waitFor(async () => (await said()).join('|') === 'A new answer.', 8000), await said());
  await waitFor(async () => (await C()).state === 'listening', 6000);

  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  check('no script errors', !errors.length, errors);
  await ctx.close();
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `call live ui ${fails()} failure(s)` : 'call live ui ok');
process.exit(fails() ? 1 : 0);
