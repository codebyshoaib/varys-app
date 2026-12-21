import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// call_lead_ui.mjs — #307: the first words of a spoken reply are never cut off. The operator, 27 Nov ~09:20, on a call:
// "the first few words that you try to speak get cut off ... you skip a few words and then the voice start coming in".
// The reply used to be spoken the moment it landed, while the phone's recogniser was still letting go of the mic, and
// the cut-in meter opened the mic again in the middle of the first sentence (each mic hand-over switches Android's audio
// route). Against a throwaway dashboard and a stand-in Varys (phone_env.cjs), the phone's own engines stood in for
// with a clock on every event, CALL_LEAD_MS=300:
//   ✆: a silent utterance wakes the phone's voice at once (in the tap), and inaudible output keeps the audio awake
//   a reply lands while the recogniser listens: it is stopped and its end awaited, the meter's mic is open, then 300 ms,
//     then a silent lead-in, then the first sentence, whole; the mic never opens again mid-sentence; nothing cancels
//   a slow recogniser and a slow mic are waited for
//   a second block landing just after the first finished is spoken (it used to be dropped), with no wait: no hand-over
//   Chromium's own fake mic (the real getUserMedia): the timeline measured and printed
//   End: the inaudible output stops
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/call_lead_ui.mjs   (through tests/run-ui.sh)
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness } = require('./phone_env.cjs');

const E = await setup('call-lead', 'CALL_PAUSE=0.6\nCALL_CUE=0.8\nCALL_LEAD_MS=300\n');
const { check, waitFor, sleep, fails } = harness();
const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });

// the phone's recogniser and voice stood in for, each event with its time; the mic real (fake device) or a stub
const FAKES = (stubMic) => {
  const log = window.__lead = { ev: [], srEndDelay: 120, gumDelay: 150, holdSpeech: false };
  const ev = (k, x) => log.ev.push({ k, t: performance.now(), ...(x || {}) });
  class FakeSR {
    constructor() { this.lang = ''; this.started = false; }
    start() { this.started = true; log.active = this; ev('sr-start'); }
    stop() { this._end(); }
    abort() { this._end(); }
    _end() {
      if (!this.started) return;
      this.started = false; if (log.active === this) log.active = null; ev('sr-abort');
      setTimeout(() => { ev('sr-end'); this.onend && this.onend(); }, log.srEndDelay);
    }
  }
  window.SpeechRecognition = FakeSR; window.webkitSpeechRecognition = FakeSR;
  log.say = (text) => { const r = log.active; if (!r || !r.onresult) return false; const res = [{ transcript: text }]; res.isFinal = true; r.onresult({ resultIndex: 0, results: [res] }); return true; };
  const synth = { getVoices: () => [{ name: 'English', lang: 'en-US' }], onvoiceschanged: null,
    speak(u) { ev('speak', { text: u.text, volume: u.volume }); if (log.holdSpeech && u.volume !== 0) { log.held = u; return; } setTimeout(() => u.onend && u.onend(), 60); },
    cancel() { ev('cancel'); } };
  Object.defineProperty(window, 'speechSynthesis', { value: synth, configurable: true });
  window.SpeechSynthesisUtterance = class { constructor(t) { this.text = t; } };
  const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async (c) => {
    ev('gum-ask');
    let s;
    if (stubMic) {
      await new Promise(r => setTimeout(r, log.gumDelay));
      const ac = new AudioContext(), o = ac.createOscillator(), g = ac.createGain(), d = ac.createMediaStreamDestination();
      g.gain.value = 0; o.connect(g); g.connect(d); o.start(); s = d.stream;
    } else s = await real(c);
    ev('gum-open');
    return s;
  };
  Object.defineProperty(navigator, 'wakeLock', { value: { request: async () => ({ release: async () => {} }) }, configurable: true });
};

const tl = (page) => page.evaluate(() => window.__lead.ev);
const C = (page) => page.evaluate(() => window.GFCall && window.GFCall.debug());
// the events of one reply: from the line landing (marked) to its first spoken sentence
function reply(ev, from, first) {
  const s = ev.filter(e => e.t >= from);
  const at = (k, f) => (s.find(e => e.k === k && (!f || f(e))) || {}).t;
  const firstAt = at('speak', e => e.text === first);
  return { s, srAbort: at('sr-abort'), srEnd: at('sr-end'), gumOpen: at('gum-open'), firstAt,
    silentBefore: s.some(e => e.k === 'speak' && e.volume === 0 && e.t <= firstAt),
    cancelBefore: s.some(e => e.k === 'cancel' && e.t <= firstAt),
    gumAfter: s.some(e => e.k === 'gum-ask' && e.t > firstAt) };
}
const mark = (page) => page.evaluate(() => { window.__lead.ev.push({ k: 'mark', t: performance.now() }); return performance.now(); });

try {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await ctx.addInitScript(FAKES, true);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.goto(E.base + '/#/call');
  await page.getByRole('button', { name: 'Start the call' }).waitFor({ timeout: 20000 });
  await page.waitForFunction(() => window.V && window.V.phone && window.V.state());

  // ── ✆ ──
  const t0 = await page.evaluate(() => performance.now());
  await page.getByRole('button', { name: 'Start the call' }).click();
  await page.locator('#gf-call').waitFor({ timeout: 10000 });
  check('✆: the call reads the phone’s voice here (no keys)', await waitFor(async () => { const c = await C(page); return c && c.voices.en === 'phone' && c.state === 'listening'; }), await C(page));
  const ev0 = await tl(page);
  const warm = ev0.find(e => e.k === 'speak' && e.volume === 0);
  check('a silent utterance wakes the phone’s voice in the tap, before the mic opens', !!warm && warm.t - t0 < 1500 && warm.t < (ev0.find(e => e.k === 'sr-start') || { t: Infinity }).t, ev0);
  check('inaudible output keeps the audio awake, the audio running', await waitFor(async () => { const c = await C(page); return c.awake && c.ac === 'running'; }), await C(page));
  check('the lead is CALL_LEAD_MS (300)', (await C(page)).leadMs === 300);

  // ── a reply while the recogniser listens ──
  E.plan("[voice] what's the status", { do: 'turn' });
  await page.evaluate(() => window.__lead.say("what's the status"));
  await waitFor(() => E.got().some(g => g.text === "[voice] what's the status"), 6000);
  await waitFor(async () => (await C(page)).state === 'working');
  check('(the recogniser is on while it works)', await page.evaluate(() => !!window.__lead.active));
  let m = await mark(page);
  E.say('Three things: staging, a plan, and limits. First, the CDN move. Next?');
  check('the first sentence is spoken', await waitFor(async () => (await tl(page)).some(e => e.k === 'speak' && e.text === 'Three things: staging, a plan, and limits.' && e.t > m), 10000), (await tl(page)).filter(e => e.t > m));
  let r = reply(await tl(page), m, 'Three things: staging, a plan, and limits.');
  check('the recogniser is stopped and its end awaited before a word', r.srAbort && r.srEnd && r.srEnd <= r.firstAt, r.s);
  check('… the meter’s mic is open before a word', r.gumOpen && r.gumOpen <= r.firstAt, r.s);
  check('… then CALL_LEAD_MS (300 ms) for the route to settle', r.firstAt - Math.max(r.srEnd, r.gumOpen) >= 290, { gap: r.firstAt - Math.max(r.srEnd, r.gumOpen) });
  check('… a silent lead-in just before it', r.silentBefore, r.s);
  check('… nothing cancelled before it', !r.cancelBefore, r.s);
  check('… and the mic never opens again mid-sentence', await sleep(400).then(async () => !reply(await tl(page), m, 'Three things: staging, a plan, and limits.').gumAfter), r.s);
  check('the rest follows, whole and in order', await waitFor(async () => (await C(page)).said.join('|') === 'Three things: staging, a plan, and limits.|First, the CDN move.|Next?', 8000), (await C(page)).said);
  const L1 = (await C(page)).leads.slice(-1)[0];
  console.log('     timeline (stub mic, the recogniser 120 ms to let go, the mic 150 ms to open):', JSON.stringify(L1));

  // ── a second block just after the first finished: spoken, no wait (no hand-over) ──
  await waitFor(async () => (await C(page)).state === 'listening', 8000);
  await page.evaluate(() => { window.__lead.holdSpeech = true; });
  E.say('Held sentence.');
  check('(a sentence held while it speaks)', await waitFor(async () => !!(await page.evaluate(() => window.__lead.held && window.__lead.held.text === 'Held sentence.')), 10000));
  m = await mark(page);
  await page.evaluate(() => {  // it ends; 100 ms later (inside the 0.6 s before your turn) the next block lands
    const L = window.__lead, u = L.held; L.holdSpeech = false; L.held = null; u.onend && u.onend();
    setTimeout(() => dispatchEvent(new CustomEvent('gf-line', { detail: { role: 'godfather', text: 'Also, the backup check finished.' } })), 100);
  });
  check('a second block landing right after the first finished is spoken (it used to be dropped)', await waitFor(async () => (await tl(page)).some(e => e.k === 'speak' && e.text === 'Also, the backup check finished.' && e.t > m), 6000), (await tl(page)).filter(e => e.t > m));
  r = reply(await tl(page), m, 'Also, the backup check finished.');
  check('… at once, with no silent lead-in: the mic didn’t change hands', !r.silentBefore && !r.srAbort && !r.gumOpen && r.firstAt - m < 400, r.s);
  check('then your turn again', await waitFor(async () => (await C(page)).state === 'listening', 8000));

  // ── a slow recogniser and a slow mic are waited for ──
  await page.evaluate(() => { window.__lead.srEndDelay = 500; window.__lead.gumDelay = 700; });
  m = await mark(page);
  E.say('Slow phone. Still whole.');
  check('a slow phone: still waited for', await waitFor(async () => (await tl(page)).some(e => e.k === 'speak' && e.text === 'Slow phone.'), 10000));
  r = reply(await tl(page), m, 'Slow phone.');
  check('… the recogniser’s end (500 ms) and the mic (700 ms) come first, then the lead', r.srEnd <= r.firstAt && r.gumOpen <= r.firstAt && r.firstAt - Math.max(r.srEnd, r.gumOpen) >= 290, r.s);
  await page.evaluate(() => { window.__lead.srEndDelay = 120; window.__lead.gumDelay = 150; });
  await waitFor(async () => (await C(page)).state === 'listening', 8000);

  // ── End ──
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  check('End: the inaudible output stops with the call', await waitFor(async () => !(await page.evaluate(() => window.GFCall.active()))));
  check('no script errors', !errors.length, errors);
  await ctx.close();

  // ── Chromium's own fake mic: the real getUserMedia, measured ──
  const b2 = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  try {
    const ctx2 = await b2.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, permissions: ['microphone'] });
    await ctx2.addInitScript(FAKES, false);
    const p2 = await ctx2.newPage();
    await p2.goto(E.base + '/#/call');
    await p2.getByRole('button', { name: 'Start the call' }).waitFor({ timeout: 20000 });
    await p2.waitForFunction(() => window.V && window.V.phone && window.V.state());
    await p2.getByRole('button', { name: 'Start the call' }).click();
    await waitFor(async () => { const c = await C(p2); return c && c.state === 'listening'; }, 10000);
    E.plan('[voice] and the plan', { do: 'turn' });
    await p2.evaluate(() => window.__lead.say('and the plan'));
    await waitFor(() => E.got().some(g => g.text === '[voice] and the plan'), 6000);
    await waitFor(async () => (await C(p2)).state === 'working');
    m = await mark(p2);
    E.say('The plan waits for you. Next?');
    check('the real mic: the first sentence spoken', await waitFor(async () => (await tl(p2)).some(e => e.k === 'speak' && e.text === 'The plan waits for you.'), 10000), (await tl(p2)).filter(e => e.t > m));
    r = reply(await tl(p2), m, 'The plan waits for you.');
    check('… the real mic is open before a word, then the lead', r.gumOpen && r.gumOpen <= r.firstAt && r.firstAt - Math.max(r.srEnd, r.gumOpen) >= 290, r.s);
    const L2 = (await C(p2)).leads.slice(-1)[0];
    console.log('     timeline (Chromium’s own fake mic):', JSON.stringify(L2));
    await ctx2.close();
  } finally { await b2.close(); }
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `call lead ui ${fails()} failure(s)` : 'call lead ui ok');
process.exit(fails() ? 1 : 0);
