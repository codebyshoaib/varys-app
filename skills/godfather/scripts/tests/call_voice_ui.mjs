import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// call_voice_ui.mjs — #307: the call heard and spoken through this computer, at 390 × 844, against a throwaway dashboard,
// a stand-in Varys (phone_env.cjs), a stand-in for Groq (fake_voice.py) and for Piper (fake_piper.py).
// The mic is the test's: a tone whose level it turns up and down (through the app's real AudioWorklet tap); one part
// uses Chromium's own fake mic playing a WAV file. CALL_PAUSE=0.6 here.
//   ✆: Groq hears (the app owns the mic); with CALL_VOICE=piper, Piper speaks English, the phone Urdu (/api/call/status)
//   you talk, then pause: the clip (16 kHz WAV, the 300 ms before you started) goes to Groq; the words go as [voice]
//   the reply plays through Web Audio, a sentence at a time (never the phone's voice); an Urdu sentence: the phone's Urdu voice
//   barge-in: your voice over it stops the sound, and what you said is heard and sent
//   "stop" and "wait", as Groq heard them
//   Piper failing on one sentence: the phone reads that one, one line says so; Groq failing: the phone listens from then on
//   the week's cap: Groq gives way to the phone, Piper (free) still speaks English
//   the default voice (the operator's word): the phone's own reads the replies; Piper is never asked
//   ⋯ › Calls: what hears and speaks, the keys found, this week's spend; a picker writes the setting
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/call_voice_ui.mjs   (through tests/run-ui.sh)
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync, readFileSync, chmodSync, mkdtempSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness, S } = require('./phone_env.cjs');

// the stand-ins and the key file, before the dashboard starts (it reads these from its environment)
const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const V = mkdtempSync(join(tmpdir(), 'voice-'));
const fake = spawn('python3', [join(S, 'tests/fake_voice.py'), String(port), V], { stdio: 'ignore' });
const keys = join(V, 'voice.env');
writeFileSync(keys, 'GROQ_API_KEY=gsk_ui_test_key\n');
chmodSync(keys, 0o600);
Object.assign(process.env, { OPQ_VOICE_ENV: keys, OPQ_GROQ_API: `http://127.0.0.1:${port}/openai/v1`,
  OPQ_PIPER_CMD: `python3 ${join(S, 'tests/fake_piper.py')}`, FAKE_PIPER_LOG: join(V, 'piper.jsonl'), FAKE_PIPER_SECS: '1.5' });
const E = await setup('call-voice', 'CALL_PAUSE=0.6\nCALL_CUE=0.8\nCALL_VOICE=piper\n');
const { check, waitFor, sleep, fails } = harness();
const shots = process.env.PHONE_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
const flog = () => { try { return readFileSync(join(V, 'log.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)); } catch { return []; } };
const plog = () => { try { return readFileSync(join(V, 'piper.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)); } catch { return []; } };
const hears = (...items) => writeFileSync(join(V, 'hear.json'), JSON.stringify(items.map(t => typeof t === 'string' ? { text: t, language: 'english' } : t)));
const failing = (o) => writeFileSync(join(V, 'fail.json'), JSON.stringify(o || {}));
const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });

// the phone's own speech, stood in for as call_mode_ui.mjs does; the mic: a tone the test turns up (you talk) and down
const FAKES = () => {
  const log = window.__call = { srs: [], spoken: [], cancels: 0, locks: 0, released: 0, gain: null, voices: [{ name: 'English', lang: 'en-US' }, { name: 'Urdu', lang: 'ur-PK' }] };
  class FakeSR {
    constructor() { this.lang = ''; this.started = false; log.srs.push(this); }
    start() { this.started = true; log.active = this; }
    stop() { this._end(); }
    abort() { this._end(); }
    _end() { if (!this.started) return; this.started = false; if (log.active === this) log.active = null; setTimeout(() => this.onend && this.onend(), 0); }
  }
  window.SpeechRecognition = FakeSR; window.webkitSpeechRecognition = FakeSR;
  log.say = (text) => { const r = log.active; if (!r || !r.onresult) return false; const res = [{ transcript: text }]; res.isFinal = true; r.onresult({ resultIndex: 0, results: [res] }); return true; };
  const synth = { getVoices: () => log.voices, onvoiceschanged: null,
    speak(u) { log.spoken.push({ text: u.text, lang: u.lang, volume: u.volume }); setTimeout(() => u.onend && u.onend(), 40); }, cancel() { log.cancels++; } };
  Object.defineProperty(window, 'speechSynthesis', { value: synth, configurable: true });
  window.SpeechSynthesisUtterance = class { constructor(t) { this.text = t; } };
  navigator.mediaDevices.getUserMedia = async () => {
    const ac = new AudioContext(), o = ac.createOscillator(), g = ac.createGain(), d = ac.createMediaStreamDestination();
    o.frequency.value = 220; g.gain.value = 0; o.connect(g); g.connect(d); o.start(); log.gain = g; log.gets = (log.gets || 0) + 1;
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
  const C = () => page.evaluate(() => ({ ...(window.GFCall && window.GFCall.debug() || {}), sr: !!window.__call.active, spoken: window.__call.spoken.filter(s => s.volume !== 0) }));
  const talk = async (ms) => { await page.evaluate(() => { window.__call.gain.gain.value = 0.5; }); await sleep(ms); await page.evaluate(() => { window.__call.gain.gain.value = 0; }); };
  const sent = (text) => E.got().some(g => g.text === text);
  const hearCalls = () => flog().filter(l => l.path.endsWith('/audio/transcriptions'));
  await page.goto(E.base + '/m');
  await page.locator('#p-home').waitFor({ timeout: 20000 });
  await page.waitForFunction(() => window.GFM && window.GFM.state());

  // ── ✆: Groq hears, Piper and Soniox speak ──
  await page.locator('#m-call').click();
  await page.locator('#gf-call').waitFor({ timeout: 10000 });
  check('✆: Groq hears (the app owns the mic, not the phone’s recogniser), Piper speaks English, the phone Urdu', await waitFor(async () => {
    const c = await C(); return c.ears === 'groq' && c.mic && !c.sr && c.voices.en === 'piper' && c.voices.ur === 'phone' && c.state === 'listening'; }), await C());

  // you talk, then pause
  hears("what's the status");
  E.plan("[voice] what's the status", { do: 'turn' });
  await talk(1000);
  check('you talk, then pause: the clip goes to Groq, the words as [voice]', await waitFor(() => sent("[voice] what's the status"), 8000), { got: E.got(), log: hearCalls() });
  const h1 = hearCalls()[0] || {};
  check('… a 16 kHz WAV, about a second and the 300 ms before it, with sound in it', h1.rate === 16000 && h1.seconds >= 1.0 && h1.seconds <= 2.4 && h1.peak > 1000, h1);
  check('… English, with the vocabulary prompt (Varys, Claude Code, the open tasks)', h1.fields && h1.fields.language === 'en'
    && /Varys/.test(h1.fields.prompt) && /Claude Code/.test(h1.fields.prompt) && /Nightly backup check/.test(h1.fields.prompt), h1.fields);
  check('… then it works', await waitFor(async () => (await C()).state === 'working'));

  // the reply through Piper, a sentence at a time, never the phone's voice
  E.say('Three things wait. First, the CDN move. Next?');
  check('the reply plays through Web Audio: Piper made each sentence', await waitFor(() => plog().map(p => p.text).filter(t => t !== 'Ready.').sort().join('|') === 'First, the CDN move.|Next?|Three things wait.', 12000), plog());
  check('… played in order, a sentence at a time', await waitFor(async () => (await C()).said.join('|') === 'Three things wait.|First, the CDN move.|Next?', 12000), (await C()).said);
  check('… sound came (first sound measured), the phone’s voice unused', await waitFor(async () => { const c = await C(); return c.firstSound !== null && !c.spoken.length; }), await C());
  check('… then your turn again', await waitFor(async () => (await C()).state === 'listening', 15000), await C());
  await shot(page, 'call-voice-listening');

  // an Urdu sentence: the phone's Urdu voice (no paid voice), in an English call too
  const p0 = plog().length;
  E.say('ٹاسک تین سو سات مکمل ہو گیا ہے۔');
  check('an Urdu sentence: the phone’s Urdu voice, Piper not asked', await waitFor(async () => (await C()).spoken.some(s => s.lang === 'ur-PK' && /ٹاسک/.test(s.text)), 8000)
    && plog().length === p0, { spoken: (await C()).spoken, piper: plog().slice(p0) });
  check('… then your turn again', await waitFor(async () => (await C()).state === 'listening', 10000));

  // barge-in: your voice over it stops the sound; what you said goes
  E.say('Here is a long answer. It goes on for a while. And then some more. Still going.');
  check('(it speaks)', await waitFor(async () => { const c = await C(); return c.state === 'speaking' && c.playing > 0; }, 8000), await C());
  hears('approve the staging one');
  E.plan('[voice] approve the staging one', { do: 'turn' });
  await talk(1100);
  check('barge-in: your voice stops the sound', await waitFor(async () => { const c = await C(); return c.barged >= 1 && c.playing === 0 && c.state !== 'speaking'; }, 6000), await C());
  check('… and what you said is heard and sent', await waitFor(() => sent('[voice] approve the staging one'), 8000), E.got().slice(-3));
  await waitFor(async () => (await C()).state === 'working');
  E.say('Done.');
  await waitFor(async () => (await C()).state === 'listening', 10000);

  // its own voice coming back (the echo cancelling missed it): a cut-in that is mostly what it just said is never sent
  E.say('The backup check finished at six. All forty files are there. Nothing failed overnight.');
  check('(it speaks again)', await waitFor(async () => { const c = await C(); return c.state === 'speaking' && c.playing > 0; }, 8000), await C());
  const e0 = E.got().length;
  hears('The backup check finished at six.');
  await talk(1100);
  check('its own voice heard back after a cut-in: dropped, not sent as yours', await waitFor(async () => (await C()).echoes === 1, 8000)
    && !E.got().slice(e0).some(g => g.text), { c: await C(), got: E.got().slice(e0) });
  check('… one line says so', /my own voice/.test((await C()).note), (await C()).note);
  await waitFor(async () => (await C()).state === 'listening', 8000);

  // "stop" and "wait", as Groq heard them
  const before = E.got().length;
  hears('Stop.');
  await talk(700);
  check('"stop" (as Groq heard it) stops Varys’s turn, sends nothing', await waitFor(() => E.got().slice(before).some(g => g.interrupt), 8000)
    && !E.got().slice(before).some(g => g.text), E.got().slice(before));
  hears('wait');
  await talk(700);
  check('"wait" holds the mic open', await waitFor(async () => (await C()).held === true, 8000), await C());

  // Piper failing on one sentence: the phone reads it, one line says so; the call goes on
  hears('next');
  E.plan('[voice] next', { do: 'turn' });
  await talk(700);
  await waitFor(() => sent('[voice] next'), 8000);
  E.say('PIPERFAIL on this sentence.');
  check('Piper failing: the phone reads that sentence', await waitFor(async () => (await C()).spoken.some(s => /PIPERFAIL/.test(s.text)), 8000), await C());
  check('… and one line says so', /Piper didn’t answer/.test((await C()).note), (await C()).note);
  check('… the call goes on: your turn', await waitFor(async () => (await C()).state === 'listening', 8000));

  // Groq failing: the phone listens for the rest of the call
  failing({ hear: 500 });
  await talk(700);
  check('Groq failing: one line, and the phone’s recogniser listens from then on', await waitFor(async () => { const c = await C(); return c.ears === 'phone' && c.sr && /Groq couldn’t hear that/.test(c.note); }, 8000), await C());
  failing({});
  E.plan('[voice] and the backup', { do: 'turn' });
  await page.evaluate(() => window.__call.say('and the backup'));
  check('… and what you say then still goes', await waitFor(() => sent('[voice] and the backup'), 6000), E.got().slice(-2));
  await shot(page, 'call-voice-fallback');
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  check('End: the mic off, the call gone', await waitFor(async () => !(await page.evaluate(() => window.GFCall.active()))));

  // the week's cap: Groq and Soniox give way, Piper (free) still speaks
  await E.desk('/api/settings', { change: { CALL_WEEK_USD: '0' } });
  await page.locator('.m-call:visible').first().click();
  check('at the cap: the phone hears, English stays Piper (free)', await waitFor(async () => { const c = await C(); return c.ears === 'phone' && c.sr && c.voices.en === 'piper'; }), await C());
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  await E.desk('/api/settings', { change: { CALL_WEEK_USD: '1' } });

  // the default voice: the phone's own
  await E.desk('/api/settings', { change: { CALL_VOICE: 'phone' } });
  await page.evaluate(() => { window.__call.spoken = []; });
  await page.locator('.m-call:visible').first().click();
  check('CALL_VOICE=phone: Groq hears, the phone’s voice reads', await waitFor(async () => { const c = await C(); return c.ears === 'groq' && c.voices.en === 'phone' && c.state === 'listening'; }), await C());
  const p1 = plog().length;
  E.say('Two things wait for you. Next?');
  check('… the reply in the phone’s English voice, Piper never asked', await waitFor(async () => (await C()).spoken.map(s => s.text).join('|') === 'Two things wait for you.|Next?', 8000)
    && plog().length === p1, { spoken: (await C()).spoken, piper: plog().slice(p1) });
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  await E.desk('/api/settings', { change: { CALL_VOICE: 'piper' } });

  // ⋯ › Calls
  await page.locator('#p-home [aria-label="This phone"]').click();
  await page.locator('#m-sheet').waitFor({ timeout: 5000 });
  check('⋯: a Calls line says what hears and speaks, and this week’s spend', /Hears: Groq · speaks: Piper · \$0\.\d\d of \$1 this week/.test(await page.locator('#m-sheet').innerText()), await page.locator('#m-sheet').innerText());
  await page.locator('#m-sheet').getByRole('button', { name: 'Set up' }).click();
  await page.locator('#m-calls').waitFor({ timeout: 5000 });
  const sheet = await page.locator('#m-calls').innerText();
  check('⋯ › Calls: hears, the voice (now), this week, the key found; no paid voice offered', /Hears you/.test(sheet) && /Voice/.test(sheet) && /Urdu: the phone/.test(sheet)
    && /Groq key found/.test(sheet) && !/gsk_ui_test_key/.test(sheet) && !/Soniox|xAI|Orpheus/.test(sheet), sheet);
  check('… at 390 px it fits', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 && document.getElementById('m-calls').scrollWidth <= innerWidth + 1));
  await shot(page, 'call-voice-settings');
  await page.locator('#m-calls').getByRole('button', { name: 'The phone' }).first().click();
  check('… a picker writes the setting (CALL_EARS=phone)', await waitFor(() => /CALL_EARS=phone/.test(readFileSync(join(E.T, 'config'), 'utf8'))));
  await page.locator('#m-calls').waitFor({ timeout: 5000 });
  check('… and the sheet shows it', await waitFor(async () => await page.locator('#m-calls').getByRole('button', { name: 'The phone' }).first().getAttribute('aria-pressed') === 'true', 6000));
  check('no script errors', !errors.length, errors);
  await ctx.close();
  await E.desk('/api/settings', { change: { CALL_EARS: 'groq' } });

  // ── Chromium's own fake mic, playing a WAV: speech-like bursts, then silence (the real capture path, no stub) ──
  const wav = join(V, 'mic.wav'), rate = 48000, secs = 4, n = rate * secs, buf = Buffer.alloc(44 + n * 2);
  buf.write('RIFF', 0); buf.writeUInt32LE(36 + n * 2, 4); buf.write('WAVE', 8); buf.write('fmt ', 12); buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(1, 22); buf.writeUInt32LE(rate, 24); buf.writeUInt32LE(rate * 2, 28); buf.writeUInt16LE(2, 32); buf.writeUInt16LE(16, 34);
  buf.write('data', 36); buf.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) {
    const t = i / rate, on = t > 0.3 && t < 1.6;
    const v = on ? (0.5 + 0.5 * Math.sin(2 * Math.PI * 4 * t)) * (Math.sin(2 * Math.PI * 180 * t) + 0.5 * Math.sin(2 * Math.PI * 360 * t) + 0.3 * Math.sin(2 * Math.PI * 720 * t)) * 0.3 : 0;
    buf.writeInt16LE(Math.max(-32767, Math.min(32767, Math.round(v * 32767))), 44 + i * 2);
  }
  writeFileSync(wav, buf);
  const b2 = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`] });
  try {
    const ctx2 = await b2.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, permissions: ['microphone'] });
    await ctx2.addInitScript(() => { Object.defineProperty(navigator, 'wakeLock', { value: { request: async () => ({ release: async () => {} }) }, configurable: true }); });
    const p2 = await ctx2.newPage();
    await p2.goto(E.base + '/m');
    await p2.locator('#p-home').waitFor({ timeout: 20000 });
    const k0 = hearCalls().length;
    hears('the real mic works', 'the real mic works', 'the real mic works');
    E.plan('[voice] the real mic works', { do: 'turn' });
    await p2.locator('#m-call').click();
    check('Chromium’s fake mic (a WAV file): a clip reaches Groq through the real capture path', await waitFor(() => hearCalls().length > k0, 15000), hearCalls().slice(k0));
    const h2 = hearCalls()[k0] || {};
    check('… 16 kHz, with sound, about the burst’s length', h2.rate === 16000 && h2.peak > 500 && h2.seconds >= 0.8 && h2.seconds <= 3.5, h2);
    check('… and its words go as [voice]', await waitFor(() => sent('[voice] the real mic works'), 8000));
    await ctx2.close();
  } finally { await b2.close(); }
} finally {
  await browser.close();
  E.stop();
  fake.kill();
}
console.log(fails() ? `call voice ui ${fails()} failure(s)` : 'call voice ui ok');
process.exit(fails() ? 1 : 0);
