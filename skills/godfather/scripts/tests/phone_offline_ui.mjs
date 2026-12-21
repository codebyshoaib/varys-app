import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// phone_offline_ui.mjs — #308: the installed phone app when the computer can't be reached. The operator, 26 Nov: with
// Tailscale off on the phone, the installed app opened on a blank screen. Here, at phone size in Chromium, through a
// stand-in for the private link (a small proxy that adds the owner's login, as tailscale serve does):
//   the app is opened and used once through the link (the service worker installs, keeps the app and its last state);
//   then the computer's name stops resolving (the phone with its private network off: a fresh browser whose resolver
//   says the name doesn't exist), and the app is launched from its icon (/m) and from the desk app's icon (/?open=1):
//     never a blank page: "Can't reach your computer. Is Tailscale on?" (the network's name from the dashboard's
//     config, never written in the service worker), a Retry button, retrying by itself; "See the last state" opens the
//     kept app, read-only, and it draws (its scripts were kept too);
//   the name resolves but nothing answers the connection (refused): the same page; the link comes back: it opens the
//   app by itself, no tap; Retry while it's still down says so, and opens the app once it's up;
//   a connection that hangs (no answer at all): the page shows within a few seconds, not a blank wait;
//   the link answers but the dashboard behind it doesn't (502): the page names the dashboard, not the network;
//   with the link off in the config (REMOTE=off), the line names no network: "Is your private network on?".
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/phone_offline_ui.mjs
// Starts its own dashboard and link: run it through tests/run-ui.sh. PHONE_SHOTS=<dir> keeps screenshots.
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import http from 'node:http';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const HOST = 'my-pc.tail1234.ts.net', USER = 'op@example.com';
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const freePort = () => new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });

let fails = 0;
const check = (name, ok, got) => { if (ok) console.log('ok  ', name); else { fails++; console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 400)); } };
const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch {} await sleep(150); } return false; };
const shots = process.env.PHONE_SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };

// ── a throwaway dashboard, and the link in front of it ──
const uiPort = await freePort(), linkPort = await freePort();
const T = mkdtempSync(join(tmpdir(), 'phone-offline-'));
const remote = `http://${HOST}:${linkPort}`;
const cfg = (link) => `UI_PORT=${uiPort}\nACCOUNTS=main=${T}/main\nDISPLAY_NAME=Varys\nPRESET=engineer\n`
  + `REMOTE=${link}\nREMOTE_HOST=${HOST}\nREMOTE_USER=${USER}\n`;
writeFileSync(join(T, 'config'), cfg('tailscale'));
const env = { ...process.env, OPQ_DB: `${T}/q.db`, OPQ_STATE: `${T}/state`, OPQ_CONFIG: `${T}/config`, OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_NO_PUSH: '1',
  OPQ_REMOTE_ORIGIN: remote };
let ui = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const deskBase = `http://localhost:${uiPort}`;
const deskUp = async () => { for (let i = 0; i < 80; i++) { try { if ((await fetch(deskBase + '/api/health')).ok) return; } catch {} await sleep(250); } throw new Error('dashboard did not start'); };
await deskUp();

// The link: what tailscale serve does for the owner's phone (forwards to 127.0.0.1:<UI_PORT>, adding the tailnet login),
// and the ways it fails. mode: 'up' | 'hang' (takes the connection, never answers) | 'bad-gateway' (answers 502: the
// computer is there, the dashboard isn't). Closed (stopLink): the connection is refused.
let mode = 'up', link = null;
const held = new Set();
const startLink = () => new Promise(r => {
  link = http.createServer((req, res) => {
    if (mode === 'hang') { held.add(res); return; }
    if (mode === 'bad-gateway') { res.writeHead(502, { 'Content-Type': 'text/plain' }); return res.end('Bad Gateway'); }
    const up = http.request({ host: '127.0.0.1', port: uiPort, method: req.method, path: req.url,
      headers: { ...req.headers, 'tailscale-user-login': USER, 'x-forwarded-for': '100.64.0.7' } }, (u) => { res.writeHead(u.statusCode, u.headers); u.pipe(res); });
    up.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end(); });
    req.pipe(up);
  });
  link.listen(linkPort, '127.0.0.1', r);
});
const stopLink = () => new Promise(r => { for (const res of held) res.destroy(); held.clear(); link.closeAllConnections(); link.close(() => r()); });
await startLink();

// ── the phone: one browser profile, launched again for each way the network fails (what the phone keeps survives) ──
const profile = mkdtempSync(join(tmpdir(), 'phone-offline-profile-'));
const phone = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
  userAgent: 'Mozilla/5.0 (Linux; Android 13; RMX2061) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Mobile Safari/537.36' };
// the full Chromium build: its headless shell ignores the flag that lets the plain-http stand-in count as secure
const launch = (resolve) => chromium.launchPersistentContext(profile, { ...phone, channel: 'chromium',
  args: [`--host-resolver-rules=${resolve}`, `--unsafely-treat-insecure-origin-as-secure=${remote}`] });
const RESOLVES = `MAP ${HOST} 127.0.0.1`, NO_NAME = `MAP ${HOST} ~NOTFOUND`;

const text = (page) => page.evaluate(() => document.body ? document.body.innerText.trim() : '').catch(() => '');
// what a person sees: some visible text on the screen (a blank page has none)
const blank = async (page) => (await text(page)).length === 0;
const appDrawn = (page) => page.evaluate(() => !!document.querySelector('#p-home') && !!window.GFM).catch(() => false);
const offlineShown = async (page) => /Can.t reach your computer/.test(await text(page));
// a navigation the service worker answers without the network still "fails" for Playwright when the network does: the
// page is what matters, so a goto's error is ignored and the page read
const go = async (page, url, ms = 15000) => { await page.goto(url, { timeout: ms }).catch(() => {}); };

let ctx;
try {
  // ── the app, opened and used once through the link ──
  ctx = await launch(RESOLVES);
  let page = ctx.pages()[0] || await ctx.newPage();
  await go(page, remote + '/m');
  check('through the link, the app opens', await waitFor(() => appDrawn(page), 20000), await text(page));
  check('… with the service worker in charge', await waitFor(() => page.evaluate(async () => { await navigator.serviceWorker.ready; return true; }), 10000));
  await go(page, remote + '/m');  // now through the service worker: it keeps the app, its files and the last state
  check('… opened again, through the service worker', await waitFor(() => appDrawn(page), 20000)
    && await page.evaluate(() => !!navigator.serviceWorker.controller));
  await waitFor(() => page.evaluate(() => GFM.state && GFM.state()), 10000);
  await sleep(1500);
  const kept = await page.evaluate(async () => { const out = []; for (const k of await caches.keys()) for (const r of await (await caches.open(k)).keys()) out.push(new URL(r.url).pathname); return out; });
  check('the phone keeps the app and every file it needs to draw (not the page alone)',
    ['/m', '/m.js', '/common.js', '/scene.js', '/scene3d.js', '/theme.css', '/api/m/state'].every(p => kept.includes(p)), kept);
  await go(page, remote + '/?open=1');  // the desk app's icon, through the link: the phone's way in is its own app
  check('the desk app’s icon, through the link, opens the phone app', await waitFor(() => appDrawn(page), 20000), page.url());
  await ctx.close();

  // ── the private network off on the phone: the computer's name doesn't resolve ──
  ctx = await launch(NO_NAME);
  page = ctx.pages()[0] || await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(String(e)));
  await go(page, remote + '/m');
  const t0 = await waitFor(() => offlineShown(page), 10000);
  check('private network off, the app’s icon (/m): not a blank page', !(await blank(page)), await text(page));
  check('… "Can’t reach your computer. Is Tailscale on?" (the name from the config)', t0 && /Is Tailscale on\?/.test(await text(page)), await text(page));
  check('… a Retry button', await page.locator('button', { hasText: /^Retry$/ }).count() === 1);
  check('… it says it keeps trying by itself', /trying again/i.test(await text(page)), await text(page));
  await shot(page, 'offline-no-name');
  const fit = await page.evaluate(() => ({ wide: document.documentElement.scrollWidth <= screen.width + 1,
    small: [...document.querySelectorAll('button, a')].filter(b => { const r = b.getBoundingClientRect(); return r.width && (r.width < 44 || r.height < 44); }).length }));
  check('… fits the phone, every target at least 44 px', fit.wide && fit.small === 0, fit);
  await page.emulateMedia({ colorScheme: 'dark' });
  const lum = (c) => { const [r, g, b] = (c.match(/[\d.]+/g) || [0, 0, 0]).map(Number); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const dark = await page.evaluate(() => [getComputedStyle(document.body).backgroundColor, getComputedStyle(document.querySelector('h1')).color]);
  check('… in the phone’s dark theme: a dark page, light words', lum(dark[0]) < 60 && lum(dark[1]) > 180, dark);
  await shot(page, 'offline-no-name-dark');
  await page.emulateMedia({ colorScheme: 'light' });
  // the last state, read-only, when asked for
  const seeLast = page.locator('a, button', { hasText: /last state/i });
  check('… "See the last state" is offered (the app was kept)', await seeLast.count() === 1, await text(page));
  if (await seeLast.count()) {
    await seeLast.first().click();
    check('… it opens the kept app, and it draws (its scripts were kept too)', await waitFor(() => appDrawn(page), 15000), await text(page));
    check('… saying it can’t reach the computer (the network named), showing what was there before',
      await waitFor(async () => /Can.t reach your computer\. Is Tailscale on\? Showing what was there before/.test(await page.locator('#m-offline').innerText()), 8000),
      await page.locator('#m-offline').innerText().catch(() => ''));
    check('… and is not blank', !(await blank(page)));
    check('… its address loses the ?offline (a reload asks the network again)', new URL(page.url()).search === '', page.url());
    await shot(page, 'offline-last-state');
  }
  await go(page, remote + '/?open=1');
  check('private network off, the desk app’s icon (/?open=1): the same page, not blank', await waitFor(() => offlineShown(page), 10000)
    && /Is Tailscale on\?/.test(await text(page)), await text(page));
  check('no script errors', !errs.length, errs);
  await ctx.close();

  // ── the name resolves but the connection is refused; then the link comes back ──
  await stopLink();
  ctx = await launch(RESOLVES);
  page = ctx.pages()[0] || await ctx.newPage();
  await go(page, remote + '/m');
  check('connection refused: "Can’t reach your computer"', await waitFor(() => offlineShown(page), 10000), await text(page));
  await page.locator('button', { hasText: /^Retry$/ }).click();
  check('… Retry while it is still down says so', await waitFor(async () => /Still can.t reach it/.test(await text(page)), 8000), await text(page));
  await startLink();
  check('the link back: the app opens by itself, no tap', await waitFor(() => appDrawn(page), 30000), await text(page));
  await stopLink();
  await go(page, remote + '/m');
  await waitFor(() => offlineShown(page), 10000);
  await startLink();
  await page.locator('button', { hasText: /^Retry$/ }).click().catch(() => {});
  check('… and Retry once it is up opens the app', await waitFor(() => appDrawn(page), 15000), await text(page));

  // ── a connection that hangs: the page comes within a few seconds, not a blank wait ──
  mode = 'hang';
  const t1 = Date.now();
  await go(page, remote + '/m', 30000);
  const hangShown = await waitFor(() => offlineShown(page), 15000);
  const took = (Date.now() - t1) / 1000;
  check(`a connection that hangs: the page shows, in ${took.toFixed(1)} s (at most 12 s)`, hangShown && took <= 12, [took, await text(page)]);
  mode = 'up';
  for (const res of held) res.destroy();
  held.clear();
  check('… and the app opens by itself once the link answers', await waitFor(() => appDrawn(page), 30000), await text(page));

  // ── the link answers, the dashboard behind it doesn't (502) ──
  mode = 'bad-gateway';
  await go(page, remote + '/m');
  check('the computer answers but the dashboard doesn’t (502): the page names the dashboard, not the network',
    await waitFor(async () => /dashboard/i.test(await text(page)) && /Can.t reach/.test(await text(page)) && !/Is Tailscale on/.test(await text(page)), 10000), await text(page));
  await shot(page, 'offline-bad-gateway');
  mode = 'up';
  check('… and the app opens by itself once it answers', await waitFor(() => appDrawn(page), 30000), await text(page));
  await ctx.close();
  ctx = null;

  // ── the link off in the config: the line names no network ──
  writeFileSync(join(T, 'config'), cfg('off'));
  const sw = await (await fetch(deskBase + '/sw.js')).text();
  check('REMOTE=off: the service worker asks "Is your private network on?"', /your private network/.test(sw) && !/Tailscale/.test(sw), sw.slice(0, 200));
  writeFileSync(join(T, 'config'), cfg('tailscale'));
  const sw2 = await (await fetch(deskBase + '/sw.js')).text();
  check('REMOTE=tailscale: it names Tailscale', /"Tailscale"/.test(sw2), (sw2.match(/const NET[^\n]*/) || [''])[0]);
} finally {
  if (ctx) await ctx.close().catch(() => {});
  await stopLink().catch(() => {});
  ui.kill();
  rmSync(T, { recursive: true, force: true });
  rmSync(profile, { recursive: true, force: true });
}
console.log(fails ? `phone offline ${fails} failure(s)` : 'phone offline ok');
process.exit(fails ? 1 : 0);
