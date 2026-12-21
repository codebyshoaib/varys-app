import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// lock_saver_ui.mjs — #63: the page a Mac's Varys screen saver shows (/lock/saver.html), at a MacBook Pro 14"'s
// 1512 × 982, against a dashboard run as on a Mac (OPQ_PLATFORM=darwin, a stand-in ioreg whose idle time and lock flag
// the test sets). At the desk: the backdrop and the clock, no picture. Away: #52's picture fitted to the width and
// centred, "since you left", the Mac's fonts, nothing private, the clock clear of everything in the picture. A new
// picture cross-fades in; a 204 at the desk keeps the last one; the dashboard stopped: the picture goes after 2 minutes
// and one dim line says so, and both come back with it. The bundle's offline copy says so at once and loads the real
// page when the dashboard answers. The preview (?preview=1) shows the picture at the desk too. Idle: no animation, no
// frame loop, under 1% of a core. Settings' Lock screen row on a Mac: its words, the preview with the backdrop and
// clock, and when the screen saver was last shown.
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/lock_saver_ui.mjs
// Starts its own throwaway dashboard (a temp queue, a free port); run it through tests/run-ui.sh (a sandbox).
// SHOTS=<folder> also saves screenshots (desk, away, fallback).
import { createRequire } from 'node:module';
import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, readFileSync, chmodSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const SHOTS = process.env.SHOTS || '';

const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const T = mkdtempSync(join(tmpdir(), 'saver-'));
mkdirSync(join(T, 'main/sessions'), { recursive: true });
mkdirSync(join(T, 'bin'));
writeFileSync(join(T, 'config'), `UI_PORT=${port}\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nPRESET=engineer\nLOCK_VIEW=ambient\n`);
// ioreg as on a Mac: the root entry (the lock flag) and IOHIDSystem (idle time, in ns), from files the test writes
const uid = process.getuid();
const root = (locked) => `+-o Root  <class IORegistryEntry>\n    {\n      "IOConsoleUsers" = ({"kCGSSessionOnConsoleKey"=Yes,${locked ? '"CGSSessionScreenIsLocked"=Yes,' : ''}"kCGSSessionUserIDKey"=${uid}})\n    }\n`;
writeFileSync(join(T, 'bin/ioreg'), `#!/bin/sh\ncase "$*" in\n  *Root*) cat "${T}/root" ;;\n  *IOHIDSystem*) echo '    | |   "HIDIdleTime" = '"$(cat "${T}/idle")"'000000000' ;;\nesac\n`);
chmodSync(join(T, 'bin/ioreg'), 0o755);
const idle = (s) => writeFileSync(join(T, 'idle'), String(s));
idle(3);
writeFileSync(join(T, 'root'), root(false));
const env = { ...process.env, OPQ_DB: `${T}/q.db`, OPQ_STATE: `${T}/state`, OPQ_CONFIG: `${T}/config`, OPQ_DATA: T, OPQ_NO_KICK: '1',
  OPQ_PLATFORM: 'darwin', PATH: `${T}/bin:${process.env.PATH}` };
const py = (code) => execFileSync('python3', ['-c', `import sys, time, json; sys.path.insert(0, ${JSON.stringify(S)}); import opq; c = opq.db()\n${code}`], { env }).toString();
// a queue with private things planted in it: none of them may reach the screen
const PRIVATE = ['Ayesha', 'Siddiqui', 'samwise', 'SECRETPLAN', 'refund', '0300 5550142'];
py(`now = time.time()
for title, st, size in (("Call Ayesha Siddiqui on 0300 5550142 about the refund", "plan_ready", "M"), ("Fix flaky checkout test", "running", "L"),
                        ("Inbox thing", "inbox", "S"), ("Next one", "ready", "M"), ("Done earlier", "done", "S")):
    c.execute("INSERT INTO tasks(title, body, status, stake, hands, size, created_at, updated_at, plan_path, session_account, finished_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (title, "SECRETPLAN rewrite billing", st, "build", "solo", size, now - 9000, now - 300, "/home/user/samwise-secret-project/plan.md",
               "main" if st == "running" else None, now - 200 if st == "done" else None))
c.commit()`);
let ui;
const startUi = async () => {
  ui = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
  for (let i = 0; i < 60; i++) { try { if ((await fetch(base + '/api/health')).ok) return; } catch {} await new Promise(r => setTimeout(r, 250)); }
};
const stopUi = async () => { ui.kill(); await new Promise(r => ui.once('exit', r)); };
const base = `http://127.0.0.1:${port}`;
await startUi();

let fails = 0;
const check = (name, ok, got) => { if (ok) console.log('ok  ', name); else { fails++; console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 400)); } };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const PROBE = 2200;  // the dashboard looks at ioreg at most every 2 s (godfather_lock.PROBE_FOR)
const track = (s) => s.split(/\s+/).map(w => w.split('').join(' ')).join('  ');  // #52's letter-spaced labels
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1512, height: 982 }, locale: 'en-GB', timezoneId: 'UTC' });

const page = await ctx.newPage();
const answers = [];
page.on('response', r => { if (r.url().includes('/lock/frame.svg') || r.url().includes('/lock.svg')) answers.push(r.status()); });
const nextAnswer = async (fwd) => { const n = answers.length; await page.clock.fastForward(fwd); for (let i = 0; i < 100 && answers.length === n; i++) await sleep(100); await sleep(200); return answers[answers.length - 1]; };
const pics = () => page.$$eval('#stage svg.pic', l => l.length);
const awayLine = () => page.$eval('#away', e => !e.hidden && getComputedStyle(e).display !== 'none');
await page.clock.install({ time: new Date('2026-11-09T14:24:10Z') });

// ── at the desk: the backdrop and the clock, no picture ──
await page.goto(base + '/lock/saver.html', { waitUntil: 'load' });
for (let i = 0; i < 50 && !answers.length; i++) await sleep(100);
await sleep(200);
check('at the desk: the dashboard answers 204', answers[0] === 204, answers);
const clk = await page.evaluate(() => ({ d: document.getElementById('date').textContent, t: document.getElementById('time').textContent }));
check('the clock: Monday 9 November, 14:24', clk.d === 'Monday 9 November' && clk.t === '14:24', clk);
check('…no picture, no "isn\'t answering" line', (await pics()) === 0 && !(await awayLine()));
check('the backdrop: dark, Varys\'s gradient', await page.$eval('.backdrop', e => /radial-gradient/.test(getComputedStyle(e).backgroundImage)));
const cbox = await page.$eval('#clock', e => { const r = e.getBoundingClientRect(); const t = document.getElementById('time').getBoundingClientRect();
  return { cx: (t.left + t.right) / 2, top: r.top, bottom: r.bottom }; });
check('…the clock at the top centre, below the notch', Math.abs(cbox.cx - 756) < 12 && cbox.top > 60 && cbox.bottom < 400, cbox);
if (SHOTS) await page.screenshot({ path: join(SHOTS, 'saver-desk.png') });

// ── away: the picture ──
idle(4320);
await sleep(PROBE);
check('no picture yet: it asks again in 10 s, not 30 (a hot corner: away in a few seconds)', (await nextAnswer(10000)) === 200, answers);
await sleep(1000);  // the fade
check('away: the picture is drawn', (await pics()) === 1);
const pic = await page.$eval('#stage svg.pic', s => { const r = s.getBoundingClientRect(); return { l: r.left, t: r.top, w: r.width, h: r.height, op: getComputedStyle(s).opacity, text: s.textContent }; });
check('…fitted to the width, centred (16:9 on a 16:10 screen)', Math.abs(pic.w - 1512) < 1 && Math.abs(pic.h - 850.5) < 1 && Math.abs(pic.t - 65.75) < 1.5, pic);
check('…faded in fully', pic.op === '1', pic.op);
check('…"since you left", 1 h 12 m', pic.text.includes(track('SINCE YOU LEFT')) && pic.text.includes('1 h 12 m'), pic.text.slice(0, 200));
const fonts = await page.evaluate(() => ({ sans: getComputedStyle(document.querySelector('svg.pic text[font-family="Inter"]')).fontFamily,
  mono: getComputedStyle(document.querySelector('svg.pic text[font-family="Noto Sans Mono"]')).fontFamily }));
check('…the Mac\'s fonts: SF Pro for Inter, SF Mono for Noto Sans Mono', /-apple-system/.test(fonts.sans) && /SF Pro/.test(fonts.sans) && /SF Mono/.test(fonts.mono), fonts);
const html = await page.content();
check('…nothing private on the screen (names, phone, plan text, path)', !PRIVATE.some(w => html.includes(w)), PRIVATE.filter(w => html.includes(w)));
check('…only plain shapes and text in it', await page.$$eval('#stage svg.pic *', l => l.every(e => ['g', 'rect', 'circle', 'line', 'polygon', 'polyline', 'text'].includes(e.localName))
  && l.every(e => ![...e.attributes].some(a => /^on|href|style/.test(a.name)))));
const overlap = await page.evaluate(() => {
  const boxes = ['date', 'time'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); const range = document.createRange();
    range.selectNodeContents(document.getElementById(id)); const t = range.getBoundingClientRect(); return { l: t.left, r: t.right, t: r.top, b: r.bottom }; });
  const hits = [];
  for (const e of document.querySelectorAll('#stage svg.pic text, #stage svg.pic polygon, #stage svg.pic rect, #stage svg.pic circle')) {
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    for (const c of boxes) if (r.left < c.r && r.right > c.l && r.top < c.b && r.bottom > c.t) hits.push(e.textContent || e.localName);
  }
  return hits;
});
check('the clock is clear of everything in the picture', overlap.length === 0, overlap);
if (SHOTS) await page.screenshot({ path: join(SHOTS, 'saver-away.png') });

// ── the next picture cross-fades in; at the desk the last one stays ──
const before = pic.text;
py(`now = time.time()
c.execute("INSERT INTO tasks(title, body, status, stake, hands, size, created_at, updated_at) VALUES ('Another plan', 'x', 'plan_ready', 'build', 'solo', 'S', ?, ?)", (now, now))
c.commit()`);
idle(1);
await sleep(PROBE);
check('back at the desk for a moment: 204', (await nextAnswer(30000)) === 204, answers.slice(-3));
check('…the last picture stays (it is under 2 minutes old)', (await pics()) === 1);
idle(4320);
await sleep(PROBE);
const n0 = answers.length;
await page.clock.fastForward(30000);
for (let i = 0; i < 100 && answers.length === n0; i++) await sleep(50);
await sleep(150);
const mid = await page.$$eval('#stage svg.pic', l => l.map(s => s.classList.contains('on')));
check('a new picture: old and new both there while it fades (old going, new coming)', mid.length === 2 && !mid[0] && mid[1], mid);
await sleep(900);
await page.clock.fastForward(1000);
const after = await page.$$eval('#stage svg.pic', l => l.map(s => s.textContent));
check('…then only the new one', after.length === 1 && after[0] !== before, after.length);
const needs = (t) => +((/(\d+)need you/.exec(t || '') || [])[1] ?? -1);
check('…which counts the new plan (one more needs you)', needs(after[0]) === needs(before) + 1 && needs(before) > 0, [needs(before), needs(after[0])]);

// ── the dashboard stops: the picture goes after 2 minutes, one line says so; both come back with it ──
await stopUi();
for (let i = 0; i < 2; i++) { await page.clock.fastForward(30000); await sleep(400); }
check('dashboard stopped, under 2 minutes: the picture stays, no line yet', (await pics()) === 1 && !(await awayLine()));
for (let i = 0; i < 3; i++) { await page.clock.fastForward(30000); await sleep(300); }
await page.clock.fastForward(1000);
await sleep(200);
check('…over 2 minutes: the picture is gone', (await pics()) === 0);
check('…"Varys isn\'t answering" at the bottom', await awayLine() && /isn't answering/.test(await page.textContent('#away')));
check('…the clock still there', await page.$eval('#time', e => e.textContent.length > 0 && getComputedStyle(e).display !== 'none'));
if (SHOTS) await page.screenshot({ path: join(SHOTS, 'saver-fallback.png') });
await startUi();
await sleep(PROBE);
check('the dashboard is back: the picture again', (await nextAnswer(30000)) === 200 && (await sleep(900), await pics()) === 1, answers.slice(-3));
check('…and the line gone', !(await awayLine()));

// ── idle: no animation, no frame loop, under 1% of a core (a page of its own, real time) ──
{
  const p2 = await ctx.newPage();
  await p2.addInitScript(() => { window.__raf = 0; const r = window.requestAnimationFrame; window.requestAnimationFrame = (f) => { window.__raf++; return r(f); }; });
  await p2.goto(base + '/lock/saver.html', { waitUntil: 'load' });
  await p2.waitForSelector('#stage svg.pic.on', { timeout: 15000 }).catch(() => {});
  await sleep(1500);
  const cdp = await ctx.newCDPSession(p2);
  await cdp.send('Performance.enable');
  const m = async () => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map(x => [x.name, x.value]));
  const a = await m(); const t0 = Date.now();
  await sleep(5000);
  const b = await m(); const secs = (Date.now() - t0) / 1000;
  const cpu = (b.TaskDuration - a.TaskDuration) / secs;
  const st = await p2.evaluate(() => ({ anims: document.getAnimations().length, raf: window.__raf, pics: document.querySelectorAll('#stage svg.pic').length }));
  check('idle with the picture up: nothing animating, no frame loop', st.pics === 1 && st.anims === 0 && st.raf === 0, st);
  check(`…${(cpu * 100).toFixed(2)}% of a core: under 1%`, cpu < 0.01, cpu);
  await p2.close();
}

// ── the bundle's offline copy: says so at once, loads the dashboard's page when it answers ──
{
  await stopUi();
  const offline = readFileSync(join(S, 'lockscreen/macos/saver.html'), 'utf8').replace('<html lang="en">', '<html lang="en" data-offline>');
  const p3 = await ctx.newPage();
  await p3.clock.install({ time: new Date('2026-11-09T14:24:10Z') });
  // as the screen saver loads it: the bundle's HTML at the dashboard's address (loadHTMLString:baseURL:)
  await p3.route(base + '/lock/saver.html', r => r.fulfill({ status: 200, contentType: 'text/html', body: offline }), { times: 1 });
  await p3.goto(base + '/lock/saver.html', { waitUntil: 'load' });
  await sleep(300);
  check('offline copy: "isn\'t answering" at once, the clock, no picture',
    await p3.$eval('#away', e => !e.hidden) && (await p3.textContent('#time')) === '14:24' && (await p3.$$eval('#stage svg.pic', l => l.length)) === 0);
  await startUi();
  idle(4320);
  await sleep(PROBE);
  const nav = p3.waitForEvent('load', { timeout: 15000 }).catch(() => null);
  await p3.clock.fastForward(30000);
  await nav;
  await sleep(500);
  check('…the dashboard answers: its own page loads instead', await p3.evaluate(() => !document.documentElement.hasAttribute('data-offline')).catch(() => false));
  check('…without the line', await p3.$eval('#away', e => e.hidden).catch(() => false));
  await p3.close();
}

// ── System Settings' thumbnail (?preview=1): the picture at the desk too ──
{
  idle(2);
  await sleep(PROBE);
  const p4 = await browser.newPage({ viewport: { width: 300, height: 188 } });
  await p4.goto(base + '/lock/saver.html?preview=1', { waitUntil: 'load' });
  check('preview: the picture even at the desk, at thumbnail size', await p4.waitForSelector('#stage svg.pic', { timeout: 10000 }).then(() => true).catch(() => false));
  check('…from /lock.svg, the preview\'s own', /S I N C E/.test(await p4.textContent('#stage')));
  await p4.close();
}

// ── Settings › Appearance › Lock screen, on a Mac: its words, the preview with the backdrop and clock ──
{
  const LK = '#settings-page [data-row="lock"]';
  const p5 = await browser.newPage({ viewport: { width: 1280, height: 900 }, locale: 'en-GB' });
  const open = async () => {
    await p5.goto(base + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await p5.click('#settings-btn');
    await p5.waitForSelector(`${LK} .lock-status`, { timeout: 15000 });
    return p5.$eval(`${LK} section[aria-label="Lock screen"]`, s => ({ status: s.querySelector('.lock-status').textContent, text: s.textContent,
      mac: !!s.querySelector('.lock-mac .lock-clock'), bg: getComputedStyle(s.querySelector('.lock-mac') || s).backgroundImage }));
  };
  let row = await open();
  check('Settings on a Mac without the Command Line Tools: says to install them first', /Not on this computer: .*xcode-select --install/.test(row.status), row.status);
  // with them (the stand-ins from tests/fakes), after a restart (the dashboard looks once per 5 minutes)
  for (const t of ['clang', 'xcode-select']) { writeFileSync(join(T, 'bin', t), readFileSync(join(S, '../../../tests/fakes', t))); chmodSync(join(T, 'bin', t), 0o755); }
  await stopUi();
  await startUi();
  row = await open();
  check('Settings on a Mac, not installed: says how to install it', /The Varys screen saver isn't installed: run setup\.sh with LOCKSCREEN=on\./.test(row.status), row.status);
  check('…the words are the Mac\'s: while you\'re away, since you left', /While you're away and the screen saver shows/.test(row.text) && /how long since you left/.test(row.text), row.text.slice(0, 300));
  check('…the preview has the screen saver\'s backdrop and clock', row.mac && /radial-gradient/.test(row.bg), row);
  check('…and the picture in it', await p5.waitForFunction(() => { const i = document.querySelector('#settings-page [data-row="lock"] img.lock-preview'); return i && i.complete && i.naturalWidth > 0; },
    null, { timeout: 10000 }).then(() => true).catch(() => false));
  // installed (a bundle with our id), after the screen saver above asked: when it was last shown
  const B = join(process.env.HOME, 'Library/Screen Savers/Varys.saver/Contents');
  mkdirSync(B, { recursive: true });
  writeFileSync(join(B, 'Info.plist'), '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>local.varys.saver</string></dict></plist>\n');
  row = await open();
  check('installed and shown: when it was last shown, and for how long', /The Varys screen saver is installed\. Last shown today \d\d:\d\d, for \d+ m\./.test(row.status), row.status);
  check('…and where to pick it if it isn\'t showing', /Not showing\? System Settings → Wallpaper → Screen Saver… → Other → Varys, and Require password after screen saver begins: Immediately\./.test(row.status), row.status);
  if (SHOTS) { await p5.$eval(`${LK} section[aria-label="Lock screen"]`, s => s.scrollIntoView()); await p5.screenshot({ path: join(SHOTS, 'settings-mac.png') }); }
  await p5.close();
}

await browser.close();
await stopUi();
console.log(fails ? `${fails} failure(s)` : 'lock saver ui ok');
process.exit(fails ? 1 : 0);
