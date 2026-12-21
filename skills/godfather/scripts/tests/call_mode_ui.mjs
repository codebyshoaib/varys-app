import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// call_mode_ui.mjs — the phone app's call mode (#197) at 390 × 844, against a throwaway dashboard and a stand-in Varys
// (phone_env.cjs). The phone's own speech is stood in for in the page: a recogniser the test speaks into, voices that log
// what they say, a mic whose level the test turns up, a wake lock that counts. CALL_PAUSE=0.6 and CALL_CUE=0.8 here.
//   ✆ opens the call: screen on, the mic open (en-US), "your turn"
//   your words show as you speak; the pause sends them, tagged [voice]; no button
//   while Varys works: the cue after CALL_CUE, again while it works
//   its reply is spoken sentence by sentence as the block lands, the mic closed meanwhile, then your turn again
//   what is spoken has no Markdown, links or "#212" (task 212, "the link on your screen")
//   barge-in: your voice over it stops the speech and opens the mic
//   "stop" alone stops Varys's turn (an Escape into its session), sends nothing; "wait" holds the mic open
//   Mute, Type (the chat opens and the call goes on behind a bar), End (the screen may sleep again, the mic off)
//   #215: dark like a phone call, three 66 px buttons with drawn icons, nothing wider than the phone
//   Urdu: ur-PK in and out, [voice ur]; with no Urdu voice on the phone it says so
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/call_mode_ui.mjs   (through tests/run-ui.sh)
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness } = require('./phone_env.cjs');

const E = await setup('call-mode', 'CALL_PAUSE=0.6\nCALL_CUE=0.8\n');
const { check, waitFor, sleep, fails } = harness();
const shots = process.env.PHONE_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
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
    speak(u) { log.spoken.push({ text: u.text, lang: u.lang, voice: u.voice ? u.voice.name : null, srOn: !!log.active, volume: u.volume });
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
  const C = () => page.evaluate(() => ({ ...(window.GFCall && window.GFCall.debug() || {}), active: !!window.__call.active, lang: window.__call.active && window.__call.active.lang,
    spoken: window.__call.spoken.filter(s => s.volume !== 0), cancels: window.__call.cancels, locks: window.__call.locks, released: window.__call.released }));
  const say = (text, final = true) => page.evaluate(([t, f]) => window.__call.say(t, f), [text, final]);
  const sent = (text) => E.got().some(g => g.text === text);
  await page.goto(E.base + '/#/call');
  await page.getByRole('button', { name: 'Start the call' }).waitFor({ timeout: 20000 });
  await page.waitForFunction(() => window.V && window.V.phone && window.V.state());

  // ── ✆ ──
  await page.getByRole('button', { name: 'Start the call' }).click();
  await page.locator('#gf-call').waitFor({ timeout: 10000 });
  check('✆ opens the call: your turn, the mic open in English, the screen kept on', await waitFor(async () => { const c = await C(); return c.state === 'listening' && c.active && c.lang === 'en-US' && c.locks === 1; }), await C());
  check('at 390 px the call fits (measured against the screen, #215)', await page.evaluate(() => innerWidth <= screen.width + 1 && document.documentElement.scrollWidth <= screen.width + 1));
  check('… dark, with three 66 px buttons and drawn icons (no text symbols)', await page.evaluate(() => {
    const d = document.getElementById('gf-call'), bg = getComputedStyle(d).backgroundColor.match(/\d+/g).map(Number);
    const bs = [...d.querySelectorAll('.gc-btns button .i')].map(i => i.getBoundingClientRect());
    return bg.slice(0, 3).every(v => v < 50) && bs.length === 3 && bs.every(r => Math.round(r.width) >= 66 && Math.round(r.height) >= 66)
      && d.querySelectorAll('.gc-btns svg').length === 3 && !/[🔇💬✕◉🎙]/u.test(d.textContent); }));
  await say("what's the", false);
  check('your words show as you speak', await waitFor(async () => /what's the/.test(await page.locator('#gf-call .you').innerText())));
  check('… nothing sent yet', !E.got().length);
  E.plan("[voice] what's the status", { do: 'turn' });
  await say("what's the status");
  check('the pause sends them, tagged [voice], no button', await waitFor(() => sent("[voice] what's the status"), 6000), E.got());
  check('… then it works: the screen says so', await waitFor(async () => (await C()).state === 'working'));
  check('… and the cue comes after CALL_CUE', await waitFor(async () => (await C()).cues >= 1, 4000), await C());
  await shot(page, 'call-working');
  E.say('Three things: staging, a plan, and limits. First, the CDN move waits for your OK. Next?');
  check('its reply is spoken as it lands, a sentence at a time', await waitFor(async () => (await C()).spoken.map(s => s.text).join('|')
    === 'Three things: staging, a plan, and limits.|First, the CDN move waits for your OK.|Next?', 8000), (await C()).spoken);
  check('… with the mic closed meanwhile (half-duplex)', (await C()).spoken.every(s => !s.srOn), (await C()).spoken);
  check('… in the English voice', (await C()).spoken.every(s => s.lang === 'en-US' && s.voice === 'English'));
  check('then your turn again, the mic open', await waitFor(async () => { const c = await C(); return c.state === 'listening' && c.active; }));
  check('the captions show the last sentence', /Next\?/.test(await page.locator('#gf-call .now').innerText()));
  await shot(page, 'call-listening');

  // what is spoken: for the ear
  const n0 = (await C()).spoken.length;
  E.say('**Done.** The PR is at https://github.com/acme/web/pull/3 for #212.');
  check('spoken without Markdown, links or "#": task 212, the link on your screen', await waitFor(async () => {
    const s = (await C()).spoken.slice(n0).map(x => x.text).join(' ');
    return /Done\./.test(s) && /task 212/.test(s) && /the link on your screen/.test(s) && !/[*#]|https?:/.test(s); }, 8000), (await C()).spoken.slice(n0));
  check('a long block: three sentences, then "the rest is in the chat"', await page.evaluate(() =>
    JSON.stringify(window.GFCall.sentences('One. Two. Three. Four. Five.')) === JSON.stringify(['One.', 'Two.', 'Three.', 'The rest is in the chat.'])));
  await waitFor(async () => (await C()).state === 'listening');

  // barge-in
  await page.evaluate(() => { window.__call.holdSpeech = true; });
  E.say('Here is a long answer that goes on. It keeps going for a while.');
  check('(it speaks)', await waitFor(async () => (await C()).state === 'speaking', 8000));
  const c0 = (await C()).cancels;
  await waitFor(async () => page.evaluate(() => !!window.__call.gain), 3000);
  await page.evaluate(() => { window.__call.gain.gain.value = 0.6; });
  check('barge-in: your voice over it stops the speech and opens the mic', await waitFor(async () => { const c = await C(); return c.cancels > c0 && c.state === 'listening' && c.active && c.barged >= 1; }, 6000), await C());
  await page.evaluate(() => { window.__call.holdSpeech = false; if (window.__call.gain) window.__call.gain.gain.value = 0; });

  // "stop" and "wait"
  const before = E.got().length;
  await say('stop');
  check('"stop" alone stops Varys’s turn (an Escape into its session)', await waitFor(() => E.got().some(g => g.interrupt), 6000), E.got().slice(before));
  check('… and sends nothing', !E.got().slice(before).some(g => g.text), E.got().slice(before));
  await say('wait');
  check('"wait" holds the mic open', await waitFor(async () => (await C()).held === true));
  await sleep(1200);
  check('… nothing goes in the pause', !E.got().slice(before).some(g => g.text));
  await say('approve the staging one');
  check('… then what you say next goes, alone', await waitFor(() => sent('[voice] approve the staging one'), 6000), E.got().slice(before));

  // Mute, Chat, End
  await waitFor(async () => (await C()).state === 'working');
  await page.locator('#gf-call').getByRole('button', { name: 'Mute' }).click();
  check('Mute: the mic is off', await waitFor(async () => { const c = await C(); return c.muted && c.state === 'muted' && !c.active; }), await C());
  await page.locator('#gf-call').getByRole('button', { name: 'Unmute' }).click();
  check('Unmute: the mic again', await waitFor(async () => { const c = await C(); return !c.muted && c.active; }));
  await page.locator('#gf-call').getByRole('button', { name: 'Type' }).click();
  check('Type: the chat opens, the call goes on behind a bar', await waitFor(async () => await page.locator('#gc-mini').isVisible()) && await page.evaluate(() => window.GFCall.active())
    && await page.evaluate(() => location.hash) === '#/chat');
  await page.locator('#gc-mini').click();
  check('… the bar brings it back', await page.locator('#gf-call').isVisible());
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  check('End: the call is gone, the mic off, the screen may sleep', await waitFor(async () => { const c = await C(); return !(await page.evaluate(() => window.GFCall.active()))
    && !c.active && c.released === 1 && await page.locator('#gf-call').count() === 0; }), await C());

  // Urdu
  await page.evaluate(() => { localStorage.setItem('gf-call-lang', JSON.stringify('ur-PK')); window.__call.spoken = []; });
  await page.evaluate(() => { location.hash = '#/call'; }); await page.getByRole('button', { name: 'Start the call' }).click();
  check('Urdu: the mic listens in ur-PK', await waitFor(async () => { const c = await C(); return c.active && c.lang === 'ur-PK'; }), await C());
  E.plan('[voice ur] سٹیٹس کیا ہے', { do: 'turn', reply: 'تین چیزیں ہیں۔ پہلی، سٹیجنگ آپ کا انتظار کر رہی ہے۔' });
  await say('سٹیٹس کیا ہے');
  check('Urdu: sent tagged [voice ur]', await waitFor(() => sent('[voice ur] سٹیٹس کیا ہے'), 6000), E.got().slice(-2));
  check('Urdu: the reply is spoken in the Urdu voice, a sentence at a time', await waitFor(async () => { const s = (await C()).spoken;
    return s.length === 2 && s.every(x => x.lang === 'ur-PK' && x.voice === 'Urdu') && s[0].text === 'تین چیزیں ہیں۔'; }, 8000), (await C()).spoken);
  await shot(page, 'call-urdu');
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  await page.evaluate(() => { window.__call.voices = [{ name: 'English', lang: 'en-US' }]; });
  await page.evaluate(() => { location.hash = '#/call'; }); await page.getByRole('button', { name: 'Start the call' }).click();
  check('Urdu with no Urdu voice on the phone: it says so', await waitFor(async () => /No Urdu voice/.test(await page.locator('#gf-call .gc-note').innerText().catch(() => ''))));
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  check('no script errors', !errors.length, errors);
  await ctx.close();
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `call mode ui ${fails()} failure(s)` : 'call mode ui ok');
process.exit(fails() ? 1 : 0);
