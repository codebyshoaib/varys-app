import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// call_screen_ui.mjs — #307: the call screen explains itself (the operator asked for it; which text is his and which is Varys's; no "talk any time" line; "the mic is blocked" only as a pop-up when
// it really is). At 390 × 844 against a throwaway dashboard and a stand-in Varys (phone_env.cjs), the phone's own
// engines stood in for (as call_mode_ui.mjs does):
//   the state big and coloured: Listening, Thinking, Speaking (one lit), with one line on what happens now
//   the talk as bubbles: You (right, green) and Varys (left, blue), each labelled; only the current one highlighted,
//     only the sentence being said bright; your words live as you speak
//   what hears and speaks at the top; the mic level moves when you talk; the words to say as chips; no "talk any time"
//   a refusal from the recogniser with the mic allowed: no pop-up, it listens again; the mic denied: the pop-up, and
//     Try again closes it and listens; End is one tap
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/call_screen_ui.mjs   (through tests/run-ui.sh)
//   PHONE_SHOTS=<dir>: the screens as pictures
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness } = require('./phone_env.cjs');

const E = await setup('call-screen', 'CALL_PAUSE=0.6\nCALL_CUE=0.8\nCALL_LEAD_MS=100\n');
const { check, waitFor, sleep, fails } = harness();
const shots = process.env.PHONE_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });

const FAKES = () => {
  const log = window.__call = { srs: [], spoken: [], gain: null, holdSpeech: false, perm: 'granted' };
  class FakeSR {
    constructor() { this.started = false; log.srs.push(this); }
    start() { this.started = true; log.active = this; }
    stop() { this._end(); }
    abort() { this._end(); }
    _end() { if (!this.started) return; this.started = false; if (log.active === this) log.active = null; setTimeout(() => this.onend && this.onend(), 0); }
  }
  window.SpeechRecognition = FakeSR; window.webkitSpeechRecognition = FakeSR;
  log.say = (text, final = true) => { const r = log.active; if (!r || !r.onresult) return false; r.onsoundstart && r.onsoundstart(); const res = [{ transcript: text }]; res.isFinal = final; r.onresult({ resultIndex: 0, results: [res] }); return true; };
  log.refuse = () => { const r = log.active; if (!r) return false; r.onerror && r.onerror({ error: 'not-allowed' }); r._end(); return true; };
  const synth = { getVoices: () => [{ name: 'English', lang: 'en-US' }], onvoiceschanged: null,
    speak(u) { log.spoken.push({ text: u.text, volume: u.volume }); if (log.holdSpeech && u.volume !== 0) { log.held = u; return; } setTimeout(() => u.onend && u.onend(), 40); },
    cancel() { log.held = null; } };
  Object.defineProperty(window, 'speechSynthesis', { value: synth, configurable: true });
  window.SpeechSynthesisUtterance = class { constructor(t) { this.text = t; } };
  navigator.mediaDevices.getUserMedia = async () => {
    const ac = new AudioContext(), o = ac.createOscillator(), g = ac.createGain(), d = ac.createMediaStreamDestination();
    g.gain.value = 0; o.connect(g); g.connect(d); o.start(); log.gain = g;
    return d.stream;
  };
  Object.defineProperty(navigator, 'permissions', { value: { query: async () => ({ state: log.perm }) }, configurable: true });
  Object.defineProperty(navigator, 'wakeLock', { value: { request: async () => ({ release: async () => {} }) }, configurable: true });
};

try {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  await ctx.addInitScript(FAKES);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  const S = () => page.evaluate(() => {
    const d = document.getElementById('gf-call');
    if (!d) return null;
    const q = (x) => d.querySelector(x), qa = (x) => [...d.querySelectorAll(x)];
    return { s: d.dataset.s, on: qa('.gc-step.on').map(x => x.textContent.trim()), sub: (q('.gc-sub') || {}).textContent || '',
      eng: (q('.gc-eng') || {}).textContent || '', lvl: parseFloat((q('.gc-lvl i') || { style: {} }).style.width) || 0,
      say: qa('.gc-say span').map(x => x.textContent), text: d.innerText,
      bubbles: qa('.gc-b').map(b => ({ who: b.querySelector('small').textContent, me: b.classList.contains('me'), cur: b.classList.contains('cur'),
        text: b.textContent.replace(/^(You|Varys)/, '').trim(), x: Math.round(b.getBoundingClientRect().left), r: Math.round(innerWidth - b.getBoundingClientRect().right) })),
      nows: qa('.now').map(x => x.textContent), yous: qa('.you').map(x => x.textContent),
      pop: !!q('.gc-pop') && !q('.gc-pop').hidden, popText: (q('.gc-pop') || {}).innerText || '' };
  });
  const say = (t, f = true) => page.evaluate(([a, b]) => window.__call.say(a, b), [t, f]);
  await page.goto(E.base + '/#/call');
  await page.getByRole('button', { name: 'Start the call' }).waitFor({ timeout: 20000 });
  await page.waitForFunction(() => window.V && window.V.phone && window.V.state());

  await page.getByRole('button', { name: 'Start the call' }).click();
  await page.locator('#gf-call').waitFor({ timeout: 10000 });
  check('Listening: one state lit, big, with what happens now', await waitFor(async () => { const s = await S(); return s.s === 'listening' && s.on.join() === 'Listening' && /Talk now · it sends when you pause \(0\.6 s\)/.test(s.sub); }), await S());
  let s = await S();
  check('what hears and speaks, at the top', /Hears: the phone · Voice: the phone/.test(s.eng), s.eng);
  check('the words to say as chips: wait, stop, next, repeat', s.say.join() === 'wait,stop,next,repeat', s.say);
  check('no "talk any time to cut in" line, no "mic is blocked" text', !/talk any time|cut in\.|mic is blocked/i.test(s.text), s.text);
  check('the mic level is still while nobody talks', s.lvl < 10, s.lvl);

  // you talk: your words live in a You bubble, on the right; the mic level moves
  await say("what's the", false);
  check('your words show live, in a bubble labelled You, on the right, highlighted', await waitFor(async () => { const s = await S(); const b = s.bubbles.slice(-1)[0];
    return b && b.who === 'You' && b.me && b.cur && /what's the/.test(b.text) && b.x > b.r; }), await S());
  check('… the mic level moves while you talk', (await S()).lvl > 20, (await S()).lvl);
  await shot(page, 'screen-listening');
  E.plan("[voice] what's the status", { do: 'turn' });
  await say("what's the status");
  check('Thinking: lit, with its line', await waitFor(async () => { const s = await S(); return s.s === 'working' && s.on.join() === 'Thinking' && /working on it/.test(s.sub); }, 6000), await S());
  check('… your bubble keeps what you said', (await S()).bubbles.slice(-1)[0].text === "what's the status", (await S()).bubbles);
  await shot(page, 'screen-thinking');

  // Varys speaks: a Varys bubble on the left, only the sentence being said bright
  await page.evaluate(() => { window.__call.holdSpeech = true; });
  E.say('Three things wait: staging, a plan, and limits. First, the CDN move. Next?');
  check('Speaking: lit; a bubble labelled Varys on the left, the current one', await waitFor(async () => { const s = await S(); const b = s.bubbles.slice(-1)[0];
    return s.s === 'speaking' && s.on.join() === 'Speaking' && b && b.who === 'Varys' && !b.me && b.cur && b.x < b.r; }, 8000), await S());
  s = await S();
  check('… only one bubble highlighted, and only the sentence being said bright', s.bubbles.filter(b => b.cur).length === 1 && s.nows.join('|') === 'Three things wait: staging, a plan, and limits.', s);
  await shot(page, 'screen-speaking');
  await page.evaluate(() => { const L = window.__call; L.holdSpeech = false; const u = L.held; L.held = null; u && u.onend && u.onend(); });
  check('the next sentence takes the brightness, in the same bubble', await waitFor(async () => { const s = await S(); return s.nows.join() === 'First, the CDN move.' && s.bubbles.filter(b => b.who === 'Varys').length === 1; }, 6000), await S());
  check('then your turn again: Listening', await waitFor(async () => (await S()).s === 'listening', 8000));
  check('… and your next words start a new You bubble below Varys’s', await say('and the plan', false).then(() => waitFor(async () => { const s = await S(); const b = s.bubbles.slice(-1)[0];
    return b.who === 'You' && b.cur && /and the plan/.test(b.text) && s.yous.length === 1; })), await S());
  await say('');

  // a refusal from the recogniser with the mic allowed: no pop-up, it listens again
  await page.evaluate(() => { window.__call.perm = 'granted'; window.__call.refuse(); });
  await sleep(700);
  check('a passing refusal (the mic allowed): no pop-up, and it listens again', await waitFor(async () => { const s = await S(); return !s.pop && await page.evaluate(() => !!window.__call.active); }, 4000), await S());
  // the mic denied: the pop-up
  await page.evaluate(() => { window.__call.perm = 'denied'; window.__call.refuse(); });
  check('the mic denied: a pop-up says so', await waitFor(async () => { const s = await S(); return s.pop && /The mic is blocked/.test(s.popText); }, 4000), await S());
  await shot(page, 'screen-blocked');
  await page.evaluate(() => { window.__call.perm = 'granted'; });
  await page.locator('#gf-call .gc-pop').getByRole('button', { name: 'Try again' }).click();
  check('… Try again closes it and listens', await waitFor(async () => { const s = await S(); return !s.pop && s.s === 'listening' && await page.evaluate(() => !!window.__call.active); }, 4000), await S());

  check('at 390 px nothing is wider than the phone', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1
    && [...document.querySelectorAll('#gf-call *')].every(x => x.getBoundingClientRect().right <= innerWidth + 1)));
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  check('End: one tap', await waitFor(async () => !(await page.evaluate(() => window.GFCall.active())), 3000));
  check('no script errors', !errors.length, errors);
  await ctx.close();
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `call screen ui ${fails()} failure(s)` : 'call screen ui ok');
process.exit(fails() ? 1 : 0);
