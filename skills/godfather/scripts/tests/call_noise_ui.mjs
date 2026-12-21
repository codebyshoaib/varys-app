import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// call_noise_ui.mjs — #307 (30 Nov bugs): a call in a noisy room, with Groq's ears and the phone's own voice, at 390 × 844.
//   a reply written live (the hook's pieces) is spoken by the phone's voice while Groq hears
//   steady background noise is never sent as your words (no clip goes to Groq, or what comes back is dropped)
//   a noise burst while it speaks does not lose the reply
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/call_noise_ui.mjs   (through tests/run-ui.sh)
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync, readFileSync, chmodSync, mkdtempSync, appendFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const run = join(tmpdir(), `call-noise-run-${process.pid}`);
mkdirSync(join(run, 'godfather'), { recursive: true });
process.env.XDG_RUNTIME_DIR = run;
const { setup, harness, S } = require('./phone_env.cjs');

const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const V = mkdtempSync(join(tmpdir(), 'voice-'));
const fake = spawn('python3', [join(S, 'tests/fake_voice.py'), String(port), V], { stdio: 'ignore' });
const keys = join(V, 'voice.env');
writeFileSync(keys, 'GROQ_API_KEY=gsk_ui_test_key\n');
chmodSync(keys, 0o600);
Object.assign(process.env, { OPQ_VOICE_ENV: keys, OPQ_GROQ_API: `http://127.0.0.1:${port}/openai/v1` });
const E = await setup('call-noise', 'CALL_PAUSE=0.6\nCALL_CUE=0.8\n');
const { check, waitFor, sleep, fails } = harness();
const LIVE = join(run, 'godfather/live.jsonl');
let mid = 'a', idx = 0;
const piece = (delta, final = false) => appendFileSync(LIVE, JSON.stringify({ mid, idx: idx++, final, delta, at: Date.now() / 1000 }) + '\n');
const reply = (m) => { mid = m; idx = 0; };
const flog = () => { try { return readFileSync(join(V, 'log.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)); } catch { return []; } };
const hears = (...items) => writeFileSync(join(V, 'hear.json'), JSON.stringify(items.map(t => typeof t === 'string' ? { text: t, language: 'english' } : t)));
const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });

const FAKES = () => {
  const log = window.__call = { spoken: [], cancels: 0, gain: null, holdSpeech: false, voices: [{ name: 'English', lang: 'en-US' }, { name: 'Urdu', lang: 'ur-PK' }] };
  const synth = { getVoices: () => log.voices, onvoiceschanged: null,
    speak(u) { log.spoken.push({ text: u.text, lang: u.lang, volume: u.volume }); u.onstart && u.onstart(); if (log.holdSpeech && u.volume !== 0) { log.held = u; return; } setTimeout(() => u.onend && u.onend(), 40); },
    cancel() { log.cancels++; log.held = null; } };
  Object.defineProperty(window, 'speechSynthesis', { value: synth, configurable: true });
  window.SpeechSynthesisUtterance = class { constructor(t) { this.text = t; } };
  // the mic: a tone the test turns up (you talk), or a noise it turns up (the room)
  navigator.mediaDevices.getUserMedia = async () => {
    const ac = new AudioContext(), o = ac.createOscillator(), g = ac.createGain(), d = ac.createMediaStreamDestination();
    o.frequency.value = 220; g.gain.value = 0; o.connect(g); g.connect(d); o.start(); log.gain = g;
    return d.stream;
  };
  Object.defineProperty(navigator, 'wakeLock', { value: { request: async () => ({ release: async () => {} }) }, configurable: true });
};

try {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  await ctx.addInitScript(FAKES);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  const C = () => page.evaluate(() => ({ ...(window.GFCall && window.GFCall.debug() || {}), spoken: window.__call.spoken.filter(s => s.volume !== 0), cancels: window.__call.cancels }));
  const said = async () => (await C()).spoken.map(s => s.text);
  const hearCalls = () => flog().filter(l => l.path.endsWith('/audio/transcriptions'));
  await page.goto(E.base + '/#/call');
  await page.getByRole('button', { name: 'Start the call' }).waitFor({ timeout: 20000 });
  await page.waitForFunction(() => window.V && window.V.phone && window.V.state());
  reply('old');
  piece('An old reply from before the call.', true);  // the stream hands the newest reply over at once when a call opens
  await page.getByRole('button', { name: 'Start the call' }).click();
  await page.locator('#gf-call').waitFor({ timeout: 10000 });
  check('✆: Groq hears, the phone speaks', await waitFor(async () => { const c = await C(); return c.ears === 'groq' && c.mic && c.state === 'listening'; }), await C());
  await sleep(2500);
  check('a reply from before the call is not read out when it opens', (await said()).length === 0, await said());

  // a reply written live, in a call where Groq hears
  reply('a');
  piece('Four things need you.\n');
  piece('The CDN move waits.', true);
  check('a live reply is spoken by the phone while Groq hears', await waitFor(async () => (await said()).join('|') === 'Four things need you.|The CDN move waits.', 8000), await said());
  E.say('Four things need you.\nThe CDN move waits.');
  check('… then your turn again', await waitFor(async () => (await C()).state === 'listening', 8000), await C());

  const gain = (v) => page.evaluate((x) => { window.__call.gain.gain.value = x; }, v);
  const sent = (text) => E.got().some(g => g.text === text);
  const nSent = () => E.got().filter(g => g.text && g.text.startsWith('[voice')).length;

  // steady noise (a fan, a street): it is the room, not you: no clip goes to Groq, no [voice] to Varys, and one line says so
  const sent0 = nSent(), h0 = hearCalls().length;
  await gain(0.12);
  check('steady noise for 9 s: dropped as the room (nothing reaches Groq or Varys)', await waitFor(async () => (await C()).noisy >= 1, 12000), await C());
  await sleep(4000);
  check('… it keeps ignoring it (the noise became the floor): no clip, nothing sent', hearCalls().length === h0 && nSent() === sent0 && !(await C()).recording, { h: hearCalls().length - h0, c: await C() });
  check('… one line says so', /background noise/.test((await C()).note), (await C()).note);
  await gain(0);
  await sleep(600);
  hears("what's the status");
  E.plan("[voice] what's the status", { do: 'turn' });
  await gain(0.5); await sleep(1000); await gain(0);
  check('then you talk, over the quiet again: heard and sent', await waitFor(() => sent("[voice] what's the status"), 9000), { got: E.got().slice(-2), c: await C() });
  await waitFor(async () => (await C()).state === 'working', 5000);
  E.say('Done.');
  await waitFor(async () => (await C()).state === 'listening', 10000);

  // what Whisper makes of a noise burst: dropped by the computer, never sent
  const s1 = nSent();
  hears({ text: 'Approved 16 EFGD a model of a model of a model of a model', language: 'english', segments: [{ text: 'x', no_speech_prob: 0.7, avg_logprob: -1.4, compression_ratio: 2.9 }] });
  await gain(0.5); await sleep(900); await gain(0);
  check('words Groq made from noise (poor, looping): dropped, not sent as yours', await waitFor(async () => (await C()).noiseDrops >= 1, 8000) && nSent() === s1, { c: await C(), got: E.got().slice(-2) });
  check('… your turn goes on', await waitFor(async () => (await C()).state === 'listening', 5000), await C());

  // a noise burst while it speaks: the reply is given back, not lost
  await page.evaluate(() => { window.__call.spoken = []; window.__call.holdSpeech = true; });
  reply('b');
  piece('Here is a long answer.\nIt keeps going for a while.\n');
  check('(it speaks)', await waitFor(async () => (await C()).state === 'speaking' && (await said()).length >= 1, 8000), await C());
  await sleep(1200);  // past the first moments of a reply
  hears({ text: 'Thank you for the music', language: 'english', segments: [{ text: 'x', no_speech_prob: 0.8, avg_logprob: -1.2, compression_ratio: 1.1 }] });
  await gain(0.5); await sleep(700); await gain(0);
  check('a noise burst cuts in (it stops)', await waitFor(async () => (await C()).barged >= 1, 6000), await C());
  check('… it was not you: the reply is said again from where it was cut', await waitFor(async () => (await said()).filter(t => t === 'Here is a long answer.').length >= 2, 12000), await said());
  check('… nothing was sent as yours', nSent() === s1, E.got().slice(-2));
  await page.evaluate(() => { window.__call.holdSpeech = false; if (window.__call.held) { const u = window.__call.held; window.__call.held = null; u.onend && u.onend(); } });
  piece('The end.', true);
  E.say('Here is a long answer.\nIt keeps going for a while.\nThe end.');
  await waitFor(async () => (await C()).state === 'listening', 12000);

  // the phone's own voice heard through the mic (the echo cancelling doesn't know it): a steady level is Varys, not you
  await page.evaluate(() => { window.__call.spoken = []; window.__call.holdSpeech = true; });
  const b0 = (await C()).barged;
  reply('c');
  piece('A long reply again.\nIt goes on and on.\n');
  await waitFor(async () => (await C()).state === 'speaking' && (await said()).length >= 1, 8000);
  await gain(0.1);  // its own voice at the mic, from the first moments
  await sleep(3000);
  check('its own voice at a steady level never cuts in', (await C()).barged === b0 && (await C()).state === 'speaking', await C());
  hears("stop");
  await gain(0.6); await sleep(1100); await gain(0);
  check('you, clearly louder than it: cut in', await waitFor(async () => (await C()).barged > b0, 6000), await C());
  await page.evaluate(() => { window.__call.holdSpeech = false; });

  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  check('no script errors', !errors.length, errors);
  await ctx.close();
} finally {
  await browser.close();
  E.stop();
  fake.kill();
}
console.log(fails() ? `call noise ui ${fails()} failure(s)` : 'call noise ui ok');
process.exit(fails() ? 1 : 0);
