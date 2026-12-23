import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_mic_ui.mjs — the mic beside Send (#36), against a throwaway dashboard, a stand-in Varys (fake_varys.py), a stand-in
// listening session (fake_ears.py) and a stand-in Whisper (fake_whisper.py): no mic, no Claude, no network.
//   this computer: idle; tap → the words live after what is typed → tap → a normal message (no [voice] tag); Enter and Alt+M
//     as the second tap; Escape and Cancel; fewer than three words; silence; broken halfway; another tab; another page and a
//     closed page let go of the mic; CHAT_EARS=whisper
//   the phone (390): the browser records (Chromium's fake mic), the clip goes to /api/call/hear, a normal message; Cancel;
//     a failure; the mic's track is stopped each time; nothing is asked of any other computer; one line in the box
//   node tests/v_mic_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh)
// V_MIC_SHOTS=<dir> keeps screenshots of every state.
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, rmSync, mkdirSync, existsSync, chmodSync, appendFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..'), TS = join(S, 'tests');
const T = mkdtempSync(join(tmpdir(), 'v-mic-ui-')), PORT = 8871, BASE = `http://localhost:${PORT}`;
const GF = join(T, 'godfather'), CTL = join(T, 'ctl'), EC = join(T, 'ears-ctl'), WH = join(T, 'wh'), BIN = join(T, 'bin');
const TX_DIR = join(T, 'main/projects', GF.replace(/[^A-Za-z0-9]/g, '-')), TX = join(TX_DIR, 'S1.jsonl');
for (const d of [join(T, 'main/sessions'), GF, join(CTL, 'jobs'), TX_DIR, EC, WH, BIN]) mkdirSync(d, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\n`);
writeFileSync(join(BIN, 'pactl'), `#!/bin/sh\nif [ -e ${EC}/mic ]; then echo '[{"index":1,"properties":{"application.process.id":"'$(cat ${EC}/mic)'"}}]'; else echo '[]'; fi\n`);
chmodSync(join(BIN, 'pactl'), 0o755);
const env = { ...process.env, PATH: `${BIN}:${process.env.PATH}`, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_NO_PUSH: '1',
  OPQ_EARS_CMD: `python3 ${TS}/fake_ears.py ${EC}`, OPQ_EARS_TIMES: 'gone=2,max=60,idle=600', OPQ_WHISPER_CMD: `python3 ${TS}/fake_whisper.py`, FAKE_WHISPER_DIR: WH };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
execFileSync('python3', [join(TS, 'cards_sample.py')], { env, encoding: 'utf8' });
mkdirSync(join(T, 'state'), { recursive: true });
{ const N = Date.now() / 1000, iso = (x) => new Date((N + x * 3600) * 1000).toISOString();
  writeFileSync(join(T, 'state', 'usage-main.json'), JSON.stringify({ ok: true, at: N, ttl: 99999, five_hour: 14, seven_day: 25, five_hour_resets: iso(3.5), seven_day_resets: iso(83.5) })); }
execFileSync('python3', ['-c', `import sys, time; sys.path.insert(0, ${JSON.stringify(TS)}); import cc_rows as cc
cc.append(${JSON.stringify(TX)}, cc.user_turn("morning", time.time() - 300, ${JSON.stringify(GF)}), cc.said("Two tasks are running and one plan is ready for you.", time.time() - 290, ${JSON.stringify(GF)}))`], { env });
execFileSync('tmux', ['new-session', '-d', '-s', 'varys', '-x', '160', '-y', '40', `python3 ${TS}/fake_varys.py ${TX} ${CTL} ${GF}`]);
const pane = execFileSync('tmux', ['list-panes', '-t', '=varys', '-F', '#{pane_pid}']).toString().trim();
writeFileSync(join(T, 'main/sessions', `${pane}.json`), JSON.stringify({ pid: Number(pane), sessionId: 'S1', cwd: GF, status: 'idle' }));

const fails = [];
const check = (name, ok, got) => { if (!ok) { fails.push(name); console.log('FAIL', name, got !== undefined ? JSON.stringify(got).slice(0, 300) : ''); } else console.log('ok  ', name); };
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 60)); } return false; };
const got = () => { try { return readFileSync(join(CTL, 'got.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)).map(j => j.text || ''); } catch { return []; } };
const say = (job) => writeFileSync(join(EC, 'say.json'), JSON.stringify(job));
const hear = (...a) => writeFileSync(join(WH, 'hear.json'), JSON.stringify(a));
const micOn = () => existsSync(join(EC, 'mic'));
const shots = process.env.V_MIC_SHOTS;
const shot = async (pg, name) => { if (!shots) return; mkdirSync(shots, { recursive: true }); const b = await pg.locator('.chat-foot').boundingBox(); const v = pg.viewportSize();
  await pg.screenshot({ path: join(shots, name + '.png'), ...(v.width > 720 ? { clip: { x: b.x, y: Math.max(0, b.y - 90), width: b.width, height: b.height + 90 } } : {}) }); };

const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `${BASE}/api/health`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  const ctx = await browser.newContext({ viewport: { width: 1100, height: 700 } });
  const p = await ctx.newPage(); p.setDefaultTimeout(8000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`${BASE}/?theme=dark#/chat`); await p.waitForSelector('.chat-msg.varys');
  const mic = p.locator('.chat-mic'), box = p.locator('.chat-input'), note = p.locator('.chat-mic-note');
  const val = () => box.inputValue(), cls = (c) => until(() => mic.evaluate((b, k) => b.classList.contains(k), c));

  // ── this computer ──
  check('the mic is just left of Send', await p.evaluate(() => document.querySelector('.chat-mic').nextElementSibling === document.querySelector('.chat-send')));
  check('the hint says Alt+M', /Alt\+M speaks/.test(await p.innerText('.chat-hint')));
  await shot(p, 'desk-1-idle');
  await box.fill('About #5:');
  say({ live: ['Move', 'Move the dashboard', 'Move the dashboard task to the top'], final: 'Move the dashboard task to the top of the queue.', after: 0.7 });
  await mic.click();
  check('tap: it listens', await cls('on'), await mic.getAttribute('class'));
  check('the words come as you speak, after what was typed', await until(async () => await val() === 'About #5: Move the dashboard task to the top'), await val());
  check('… the time, Cancel, and what to do', /^\d:\d\d$/.test(await p.innerText('.chat-mic-t')) && await p.isVisible('.chat-mic-x') && /this computer’s mic.*Alt\+M.*Esc/.test(await note.innerText()), await note.innerText());
  check('… the button says stop', /Stop and send/.test(await mic.getAttribute('aria-label')) && await mic.getAttribute('aria-pressed') === 'true');
  check('… and the box can’t be typed in', await box.evaluate(b => b.readOnly));
  await shot(p, 'desk-2-listening');
  await mic.click();
  check('tap again: turning into text', await cls('text') && /Turning into text/.test(await note.innerText()));
  await shot(p, 'desk-3-text');
  check('… and it is sent as a normal message', await until(() => got().includes('About #5: Move the dashboard task to the top of the queue.')), got());
  check('… no [voice] tag', !got().some(t => /\[voice/.test(t)));
  check('… it shows in the chat, the box is empty and idle', await until(async () => await p.locator('.chat-msg.you', { hasText: 'to the top of the queue.' }).count() === 1) && await val() === '' && await cls('off'));
  await shot(p, 'desk-4-sent');
  check('the mic is released', await until(() => !micOn(), 2000));

  say({ live: ['show me', 'show me the docket'] });
  await p.keyboard.press('Alt+m'); await cls('on'); await until(async () => await val() === 'show me the docket');
  await p.keyboard.press('Alt+m');
  check('Alt+M starts and sends', await until(() => got().includes('show me the docket')), got());
  await cls('off'); say({ live: ['enter sends', 'enter sends this too'] });
  await mic.click(); await cls('on'); await until(async () => await val() === 'enter sends this too');
  await box.press('Enter');
  check('Enter is the second tap', await until(() => got().includes('enter sends this too')), got());
  await cls('off');

  const n0 = got().length;
  await box.fill('keep me'); say({ live: ['drop', 'drop all of this'] });
  await mic.click(); await cls('on'); await until(async () => /drop all of this/.test(await val()));
  await p.keyboard.press('Escape');
  check('Escape: the words go, what was typed stays', await until(async () => await val() === 'keep me') && await cls('off'), await val());
  check('… and the mic is released', await until(() => !micOn(), 3000));
  say({ live: ['drop', 'drop this as well'] });
  await mic.click(); await cls('on'); await p.click('.chat-mic-x');
  check('Cancel does the same', await until(async () => await val() === 'keep me' && !micOn(), 3000), await val());
  await box.fill('');

  say({ live: ['yes', 'yes please'] });
  await mic.click(); await cls('on'); await until(async () => await val() === 'yes please'); await mic.click();
  check('fewer than three words wait in the box', await until(async () => /Fewer than three words/.test(await note.innerText())) && await val() === 'yes please', await note.innerText());
  await box.press('End'); await p.keyboard.type('!');
  check('… and the note goes when you type', await until(async () => !(await note.isVisible()) && await p.isVisible('.chat-hint')));
  await box.fill('');
  await mic.click(); await cls('on'); await p.waitForTimeout(300); await mic.click();
  check('silence: says so, nothing is sent', await cls('bad') && /Heard nothing, so nothing was sent/.test(await note.innerText()), await note.innerText());
  await shot(p, 'desk-5-nothing');
  say({ live: ['Move the', 'Move the dashboard task to the'], note: 'Dictation error: WebSocket error: closed', ends: true });
  await mic.click();
  check('broken halfway: the words are kept, why is said', await until(async () => /lost its connection.*kept and not sent/.test(await note.innerText())) && await val() === 'Move the dashboard task to the', [await note.innerText(), await val()]);
  await shot(p, 'desk-6-halfway');
  check('none of these was sent', got().length === n0, got().slice(n0));
  await box.fill('');

  say({ live: ['first tab', 'first tab speaks here'] });
  await mic.click(); await cls('on');
  const p2 = await ctx.newPage(); await p2.goto(`${BASE}/#/chat`); await p2.waitForSelector('.chat-msg.varys');
  await p2.click('.chat-mic');
  check('a second tab: another tab is listening', await until(async () => /Another tab is listening/.test(await p2.innerText('.chat-mic-note'))), await p2.innerText('.chat-mic-note'));
  await p2.close();
  check('… and the first goes on', micOn() && await cls('on'));
  await p.evaluate(() => { location.hash = '#/'; });
  check('another page of the dashboard: the mic is released', await until(() => !micOn(), 3000));
  await p.evaluate(() => { location.hash = '#/chat'; }); await p.waitForSelector('.chat-msg.varys');
  check('… and the mic is idle on return', await cls('off'));
  const p3 = await ctx.newPage(); await p3.goto(`${BASE}/#/chat`); await p3.waitForSelector('.chat-msg.varys');
  say({ live: ['closed tab', 'closed tab says this'] });
  await p3.click('.chat-mic'); await until(() => micOn()); await p3.waitForTimeout(300); await p3.close();
  check('a closed tab: the mic is released', await until(() => !micOn(), 5000));
  const p4 = await ctx.newPage(); await p4.goto(`${BASE}/#/chat`); await p4.waitForSelector('.chat-msg.varys');
  say({ live: ['left the page', 'left the page saying this'] });
  await p4.click('.chat-mic'); await until(() => micOn()); await p4.waitForTimeout(300); const tl = Date.now(); await p4.goto('about:blank');
  check('leaving the page tells the computer at once (not after its wait)', await until(() => !micOn(), 1500), Date.now() - tl);
  await p4.close();
  check('… nothing was sent', got().length === n0, got().slice(n0));

  // ── the phone: the page's address isn't this computer's, so /api/mic says Whisper ──
  const ph = await browser.newContext({ viewport: { width: 390, height: 780 }, isMobile: true, hasTouch: true, permissions: ['microphone'] });
  await ph.addInitScript(() => {
    window.__tracks = []; window.__sr = 0;
    const g = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (c) => { const s = await g(c); window.__tracks.push(...s.getTracks()); return s; };
    window.SpeechRecognition = window.webkitSpeechRecognition = class { constructor() { window.__sr++; } start() {} stop() {} };
  });
  const m = await ph.newPage(); m.setDefaultTimeout(8000); m.on('pageerror', e => errors.push(String(e)));
  const asked = []; m.on('request', r => { const u = new URL(r.url()); if (!['blob:', 'data:'].includes(u.protocol)) asked.push(u.host + u.pathname); });
  await m.route('**/api/mic', async r => r.fulfill({ json: { engine: 'whisper', here: false, whisper: true } }));
  await m.goto(`${BASE}/?theme=dark#/chat`); await m.waitForSelector('.chat-msg.varys');
  const pn = m.locator('.chat-mic-note'), mcls = (c) => until(() => m.locator('.chat-mic').evaluate((b, k) => b.classList.contains(k), c));
  const flat = () => m.evaluate(() => ({ over: document.documentElement.scrollWidth > innerWidth, h: document.querySelector('.chat-box').offsetHeight, one: document.querySelector('.chat-input').scrollHeight <= 36 }));
  const f0 = await flat(); check('phone: one line, no sideways scroll', !f0.over && f0.h <= 50 && f0.one, f0);
  await shot(m, 'phone-1-idle');
  hear({ text: 'Tell me what is stuck today.', wait: 0.8 });
  await m.tap('.chat-mic');
  check('phone: it listens', await mcls('on') && /Listening on this phone\. Tap again to send\./.test(await pn.innerText()), await pn.innerText());
  check('phone: the note is above the box', await m.evaluate(() => document.querySelector('.chat-mic-note').getBoundingClientRect().bottom <= document.querySelector('.chat-box').getBoundingClientRect().top + 1));
  await m.waitForTimeout(1500);
  const f1 = await flat(); check('phone: still one line', !f1.over && f1.h <= 50, f1);
  await shot(m, 'phone-2-listening');
  await m.tap('.chat-mic');
  check('phone: turning into text on your computer', await mcls('text') && /Turning into text on your computer/.test(await pn.innerText()));
  await shot(m, 'phone-3-text');
  check('phone: the message arrives, no [voice] tag', await until(() => got().includes('Tell me what is stuck today.')), got().slice(n0));
  check('phone: the recording is stopped', await m.evaluate(() => window.__tracks.length === 1 && window.__tracks.every(t => t.readyState === 'ended')));
  const clip = readFileSync(join(WH, 'log.jsonl'), 'utf8').trim().split('\n').map(l => JSON.parse(l)).filter(x => x.bytes).pop();
  check('phone: a WAV of about the time spoken', clip.riff && clip.bytes > 32000 && clip.bytes < 32000 * 4, clip);
  const n1 = got().length;
  await mcls('off'); await m.tap('.chat-mic'); await mcls('on'); await m.waitForTimeout(400); await m.tap('.chat-mic-x');
  check('phone: Cancel stops the recording, nothing is sent', await mcls('off') && await m.evaluate(() => window.__tracks.every(t => t.readyState === 'ended')) && got().length === n1);
  hear({ error: 'broken' });
  await m.tap('.chat-mic'); await mcls('on'); await m.waitForTimeout(1500); await m.tap('.chat-mic');
  check('phone: Whisper failed: says so, nothing is sent', await mcls('bad') && /Nothing was sent/.test(await pn.innerText()) && got().length === n1, await pn.innerText());
  await m.route('**/api/call/hear*', r => r.abort());
  await m.tap('.chat-mic'); await mcls('on'); await m.waitForTimeout(1500); await m.tap('.chat-mic');
  check('phone: the computer is away: says so', await until(async () => /Your computer didn’t answer\. Nothing was sent/.test(await pn.innerText())), await pn.innerText());
  await shot(m, 'phone-4-failed');
  await m.tap('.chat-mic'); await mcls('on'); await m.evaluate(() => { location.hash = '#/'; });
  check('phone: leaving the chat stops the recording', await until(() => m.evaluate(() => window.__tracks.every(t => t.readyState === 'ended')), 3000));
  check('phone: nothing but this computer was asked, and no browser speech service', asked.every(u => u.startsWith(`localhost:${PORT}/`)) && await m.evaluate(() => window.__sr) === 0, asked.filter(u => !u.startsWith('localhost')));
  await m.unroute('**/api/mic');
  await m.route('**/api/mic', r => r.fulfill({ json: { engine: 'whisper', here: false, whisper: false } }));
  await m.evaluate(() => { location.hash = '#/chat'; }); await m.waitForSelector('.chat-mic'); await m.tap('.chat-mic');
  check('phone: Whisper isn’t installed: says so', await until(async () => /Whisper isn’t installed on your computer yet/.test(await pn.innerText())), await pn.innerText());

  // ── this computer with CHAT_EARS=whisper ──
  appendFileSync(join(T, 'config'), 'CHAT_EARS=whisper\n');
  hear({ text: 'heard by whisper here' });
  await p.reload(); await p.waitForSelector('.chat-msg.varys');
  await mic.click(); await cls('on'); await p.waitForTimeout(1500); const ears = micOn(); await mic.click();
  check('CHAT_EARS=whisper: this computer records in the page too', await until(() => got().includes('heard by whisper here')) && !ears, got().slice(n1));
  check('no page errors', !errors.length, errors);
} catch (e) { fails.push(String(e)); console.log('FAIL', e); } finally {
  if (browser) await browser.close().catch(() => {});
  srv.kill();
  for (const s of ['varys', 'varys-ears']) try { execFileSync('tmux', ['kill-session', '-t', `=${s}`], { stdio: 'ignore' }); } catch (e) { /* gone */ }
  rmSync(T, { recursive: true, force: true });
}
console.log(fails.length ? `v_mic_ui: ${fails.length} FAILED` : 'v_mic_ui: ok');
process.exit(fails.length ? 1 : 0);
