import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// call_desk_ui.mjs — #307: the phone's voice features on the DESK dashboard. At 1280 × 800
// against a throwaway dashboard, a stand-in Varys (phone_env.cjs) and a stand-in Groq (fake_voice.py):
//   2D (/text) and 3D (/3d): a mic button in the chat box and a ✆ call button
//   dictation: with no Groq key the browser's speech fills the box; with the key, Chromium's own fake mic (a WAV) goes to
//     Groq and its words fill the box after what was there; a second click ends it
//   the call: the same screen as the phone (Listening / Thinking / Speaking, You and Varys bubbles), a centred panel
//     not the whole window; a reply comes through its own stream; the mic-blocked pop-up only when it really is; End
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/call_desk_ui.mjs   (through tests/run-ui.sh)
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync, chmodSync, mkdtempSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness, S } = require('./phone_env.cjs');

const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const V = mkdtempSync(join(tmpdir(), 'voice-'));
const fake = spawn('python3', [join(S, 'tests/fake_voice.py'), String(port), V], { stdio: 'ignore' });
const keys = join(V, 'voice.env');
Object.assign(process.env, { OPQ_VOICE_ENV: keys, OPQ_GROQ_API: `http://127.0.0.1:${port}/openai/v1` });
const E = await setup('call-desk', 'CALL_PAUSE=0.6\nCALL_CUE=0.8\nCALL_LEAD_MS=100\n');
const { check, waitFor, sleep, fails } = harness();
const shots = process.env.PHONE_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
const hears = (...t) => writeFileSync(join(V, 'hear.json'), JSON.stringify(t.map(x => ({ text: x, language: 'english' }))));

// a 3 s WAV for Chromium's fake mic: a burst of speech-like sound, then silence
const wav = join(V, 'mic.wav'), rate = 48000, n = rate * 6, buf = Buffer.alloc(44 + n * 2);
buf.write('RIFF', 0); buf.writeUInt32LE(36 + n * 2, 4); buf.write('WAVE', 8); buf.write('fmt ', 12); buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20);
buf.writeUInt16LE(1, 22); buf.writeUInt32LE(rate, 24); buf.writeUInt32LE(rate * 2, 28); buf.writeUInt16LE(2, 32); buf.writeUInt16LE(16, 34);
buf.write('data', 36); buf.writeUInt32LE(n * 2, 40);
for (let i = 0; i < n; i++) { const t = i / rate, on = t > 0.4 && t < 1.8;
  const v = on ? (0.5 + 0.5 * Math.sin(2 * Math.PI * 4 * t)) * (Math.sin(2 * Math.PI * 180 * t) + 0.5 * Math.sin(2 * Math.PI * 360 * t)) * 0.3 : 0;
  buf.writeInt16LE(Math.max(-32767, Math.min(32767, Math.round(v * 32767))), 44 + i * 2); }
writeFileSync(wav, buf);

const FAKES = () => {  // the browser's speech and voice stood in for; the mic itself is Chromium's fake device
  const log = window.__d = { spoken: [], perm: 'granted' };
  class FakeSR { constructor() { this.started = false; } start() { this.started = true; log.active = this; log.started = (log.started || 0) + 1; }
    stop() { if (!this.started) return; this.started = false; log.active = null; setTimeout(() => this.onend && this.onend(), 0); } abort() { this.stop(); } }
  window.SpeechRecognition = FakeSR; window.webkitSpeechRecognition = FakeSR;
  log.say = (t) => { const r = log.active; if (!r) return false; const res = [{ transcript: t }]; res.isFinal = true; r.onresult({ resultIndex: 0, results: [res] }); r.stop(); return true; };
  const synth = { getVoices: () => [{ name: 'English', lang: 'en-US' }], onvoiceschanged: null,
    speak(u) { log.spoken.push({ text: u.text, volume: u.volume }); setTimeout(() => u.onend && u.onend(), 40); }, cancel() {} };
  Object.defineProperty(window, 'speechSynthesis', { value: synth, configurable: true });
  window.SpeechSynthesisUtterance = class { constructor(t) { this.text = t; } };
  Object.defineProperty(navigator, 'permissions', { value: { query: async () => ({ state: log.perm }) }, configurable: true });
  Object.defineProperty(navigator, 'wakeLock', { value: { request: async () => ({ release: async () => {} }) }, configurable: true });
};

const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`] });
try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, permissions: ['microphone'] });
  await ctx.addInitScript(FAKES);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  const D = () => page.evaluate(() => { const d = document.getElementById('gf-call'); if (!d) return null; const r = d.getBoundingClientRect();
    return { s: d.dataset.s, on: [...d.querySelectorAll('.gc-step.on')].map(x => x.textContent.trim()).join(), w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.left),
      bubbles: [...d.querySelectorAll('.gc-b')].map(b => ({ who: b.querySelector('small').textContent, text: b.textContent.replace(/^(You|Varys)/, '').trim() })),
      pop: !!d.querySelector('.gc-pop') && !d.querySelector('.gc-pop').hidden }; });

  // ── 2D (/text): the inline box ──
  await page.goto(E.base + '/text');
  await page.locator('#dock-input').waitFor({ timeout: 20000 });
  check('2D: a mic and a ✆ beside the chat box', await page.locator('#dock-form .gfc-mic').count() === 1 && await page.locator('#dock-form .gfc-call').count() === 1);
  // no Groq key: the browser's speech
  await page.locator('#dock-input').fill('Please');
  await page.locator('#dock-form .gfc-mic').click();
  check('dictation without a key: the browser’s speech listens, the button shows it', await waitFor(async () => await page.evaluate(() => !!window.__d.active)
    && await page.locator('#dock-form .gfc-mic').getAttribute('aria-pressed') === 'true'));
  await page.evaluate(() => window.__d.say('check the backup'));
  check('… its words go after what was in the box', await waitFor(async () => (await page.locator('#dock-input').inputValue()) === 'Please check the backup', 3000), await page.locator('#dock-input').inputValue());
  check('… and the button is up again', await page.locator('#dock-form .gfc-mic').getAttribute('aria-pressed') === 'false');

  // the Groq key in: Chromium's fake mic through the real capture path, heard by Groq
  writeFileSync(keys, 'GROQ_API_KEY=gsk_desk_test_key\n'); chmodSync(keys, 0o600);
  await page.locator('#dock-input').fill('');
  hears('and what about the plan');
  await page.locator('#dock-form .gfc-mic').click();
  check('dictation with the key: the fake mic’s clip is heard by Groq and fills the box', await waitFor(async () => (await page.locator('#dock-input').inputValue()) === 'and what about the plan', 15000), await page.locator('#dock-input').inputValue());
  check('… the button is up again', await waitFor(async () => await page.locator('#dock-form .gfc-mic').getAttribute('aria-pressed') === 'false'));
  await page.locator('#dock-input').fill('');

  // ── the call from the 2D page: the same screen, a panel ──
  await page.locator('#dock-form .gfc-call').click();
  await page.locator('#gf-call').waitFor({ timeout: 10000 });
  check('✆: the call screen opens as a centred panel, not the whole window', await waitFor(async () => { const d = await D(); return d && d.s === 'listening' && d.w <= 520 && d.h <= 820 && d.x > 300; }), await D());
  check('… Listening lit, with Groq hearing', await waitFor(async () => /Listening/.test((await D()).on) && /Hears: Groq/.test(await page.locator('#gf-call .gc-eng').innerText())));
  await shot(page, 'desk-call-listening');
  // a reply comes through the call's own stream, as You / Varys bubbles
  hears('what is the status');
  E.plan('[voice] what is the status', { do: 'turn' });
  check('the fake mic’s words are sent as [voice], in a You bubble', await waitFor(async () => E.got().some(g => g.text === '[voice] what is the status')
    && (await D()).bubbles.some(b => b.who === 'You' && /what is the status/.test(b.text)), 20000), { got: E.got().slice(-2), d: await D() });
  E.say('Two things wait. Next?');
  check('Varys’s reply: Speaking lit, a Varys bubble', await waitFor(async () => { const d = await D(); return d.bubbles.some(b => b.who === 'Varys' && /Two things wait/.test(b.text)); }, 12000), await D());
  await shot(page, 'desk-call-speaking');
  check('a refusal with the mic allowed: no pop-up', !(await D()).pop);
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  check('End: one click', await waitFor(async () => !(await page.evaluate(() => window.GFCall.active()))));
  check('2D: no page errors', !errors.length, errors);

  // ── 3D (/3d): the chat in the side ──
  await page.goto(E.base + '/3d');
  await page.locator('#gf-dock-host .gfc-send').waitFor({ timeout: 25000 });
  check('3D: a mic in the chat box and a ✆ in its header', await page.locator('#gf-dock-host .gfc-send .gfc-mic').count() === 1 && await page.locator('#gf-dock-host .gfc-hd .gfc-call').count() === 1);
  await page.locator('#gf-dock-host .gfc-hd .gfc-call').click();
  await page.locator('#gf-call').waitFor({ timeout: 10000 });
  check('3D: the call opens the same way', await waitFor(async () => { const d = await D(); return d && d.s === 'listening' && d.w <= 520; }), await D());
  await page.locator('#gf-call').getByRole('button', { name: 'End' }).click();
  check('… and ends', await waitFor(async () => !(await page.evaluate(() => window.GFCall.active()))));
  check('3D: no page errors', !errors.length, errors);
  await ctx.close();

  // ── the mic really blocked: the pop-up, nothing else ──
  const b2 = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });
  try {
    const c2 = await b2.newContext({ viewport: { width: 1280, height: 800 } });
    await c2.addInitScript(FAKES);
    await c2.addInitScript(() => { window.__d.perm = 'denied'; navigator.mediaDevices.getUserMedia = async () => { throw Object.assign(new Error('denied'), { name: 'NotAllowedError' }); }; });
    const p2 = await c2.newPage();
    await p2.goto(E.base + '/text');
    await p2.locator('#dock-form .gfc-call').waitFor({ timeout: 20000 });
    await p2.locator('#dock-form .gfc-call').click();
    await p2.locator('#gf-call').waitFor({ timeout: 10000 });
    check('mic denied: the pop-up says so', await waitFor(async () => /The mic is blocked/.test(await p2.locator('#gf-call .gc-pop').innerText().catch(() => '')) && await p2.locator('#gf-call .gc-pop').isVisible(), 8000));
    await shot(p2, 'desk-call-blocked');
    check('… and the screen has no standing "blocked" text', !/mic is blocked/i.test(await p2.evaluate(() => [...document.querySelectorAll('#gf-call .gc-note, #gf-call .gc-sub')].map(x => x.textContent).join(' '))));
    await c2.close();
  } finally { await b2.close(); }
} finally {
  await browser.close();
  E.stop();
  fake.kill();
}
console.log(fails() ? `call desk ui ${fails()} failure(s)` : 'call desk ui ok');
process.exit(fails() ? 1 : 0);
