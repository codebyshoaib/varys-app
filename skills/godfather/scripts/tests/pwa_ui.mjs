import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// pwa_ui.mjs — the dashboard as an installable app, in both views: the manifest (name, standalone, 192 / 512 /
// maskable icons that load), the service worker registered and in control, the Install button hidden until the
// browser offers an install, shown then, prompting on a click and gone after; and, with the dashboard down, the
// service worker's page that says so plainly (not a browser error). Also the Getting started card: shown in both
// views while Varys's notebook has an unticked "First run" box, gone on "Got it" (and after a reload), and not
// shown once the box is ticked.
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node tests/pwa_ui.mjs
// Starts its own throwaway dashboard (a temp queue, a free port); run it through tests/run-ui.sh.
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const S = join(dirname(fileURLToPath(import.meta.url)), '..');

const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const T = mkdtempSync(join(tmpdir(), 'pwa-'));
writeFileSync(join(T, 'config'), `UI_PORT=${port}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nDISPLAY_NAME=Varys\n`);
const env = { ...process.env, OPQ_DB: `${T}/q.db`, OPQ_STATE: `${T}/state`, OPQ_CONFIG: `${T}/config`, OPQ_DATA: T, OPQ_NO_KICK: '1' };
const startUi = () => spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let ui = startUi();
const base = `http://localhost:${port}`;
const up = async () => { for (let i = 0; i < 60; i++) { try { if ((await fetch(base + '/api/state')).ok) return; } catch {} await new Promise(r => setTimeout(r, 250)); } throw new Error('dashboard did not start'); };
await up();

let fails = 0;
const check = (name, ok, got) => { if (ok) console.log('ok  ', name); else { fails++; console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 300)); } };

// ── the manifest and its icons ──
const man = await (await fetch(base + '/manifest.webmanifest')).json();
check('manifest: name, standalone, id /', man.name === 'Varys' && man.display === 'standalone' && man.id === '/', man);
check('manifest: the icon opens /?open=1 (it starts whatever is down, #51)', man.start_url === '/?open=1', man.start_url);
check('manifest: a second launch focuses the open window', JSON.stringify(man.launch_handler || {}).includes('focus-existing'), man.launch_handler);
for (const icon of man.icons) {
  const r = await fetch(base + icon.src);
  check(`icon ${icon.src} (${icon.sizes}${icon.purpose ? ', ' + icon.purpose : ''}) loads`, r.ok && (await r.arrayBuffer()).byteLength > 200, r.status);
}
check('icons: 192, 512 and a maskable 512', ['192x192', '512x512'].every(s => man.icons.some(i => i.sizes === s))
  && man.icons.some(i => i.purpose === 'maskable'), man.icons);

const browser = await chromium.launch();

// ── Getting started ──
mkdirSync(join(T, 'godfather'), { recursive: true });
writeFileSync(join(T, 'godfather', 'NOTEBOOK.md'), '# Notebook\n## First run\n- [ ] First run: walk the operator through it\n');
for (const path of ['/text', '/3d']) {
  const view = path === '/text' ? 'classic' : '3d';
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage();
  await page.goto(base + path, { waitUntil: 'domcontentloaded' });
  const card = page.locator('#gf-welcome');
  await card.waitFor({ timeout: 5000 }).catch(() => {});
  check(`${view}: a Getting started card while the first run isn't done`, await card.isVisible());
  const text = await card.textContent().catch(() => '');
  check(`${view}: it says what it is, how to talk to it, and what the gate stops`,
    /runs the work on this computer/.test(text) && /godfather/.test(text) && /production pushes/.test(text) && /plan/.test(text), text.slice(0, 200));
  const box = await card.boundingBox();
  check(`${view}: on screen`, !!box && box.y >= 0 && box.y + 40 < 800 && box.x >= 0, box);
  await page.locator('.gf-welcome-ok').click();
  check(`${view}: Got it hides it`, !(await card.isVisible()));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(800);
  check(`${view}: and it stays hidden after a reload`, (await page.locator('#gf-welcome').count()) === 0);
  await ctx.close();
}
writeFileSync(join(T, 'godfather', 'NOTEBOOK.md'), '# Notebook\n## First run\n- [x] First run: walk the operator through it\n');
{
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  await page.goto(base + '/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(1000);
  check('first run done: no card', (await page.locator('#gf-welcome').count()) === 0);
  await ctx.close();
}
for (const path of ['/text', '/3d']) {
  const view = path === '/text' ? 'classic' : '3d';
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage();
  await page.goto(base + path, { waitUntil: 'domcontentloaded' });
  // the 3D renderer loads after the page (and /scene.js before it, #215): wait for its bars, then count them
  if (view === '3d') await page.waitForFunction(() => document.querySelectorAll('.bar[data-acct]').length >= 2, null, { timeout: 10000 }).catch(() => {});
  if (view === '3d') check('3d: one account in the settings, one pair of bars on the dais (none for a "second")',
    await page.evaluate(() => document.querySelectorAll('.bar[data-acct="main"]').length === 2 && !document.querySelector('[data-acct="second"]')));
  check(`${view}: links the manifest`, await page.evaluate(() => !!document.querySelector('link[rel=manifest][href="/manifest.webmanifest"]')));
  const sw = await page.evaluate(async () => { const r = await navigator.serviceWorker.ready; return !!r.active; });
  check(`${view}: the service worker is active`, sw);
  check(`${view}: no Install button before the browser offers one`,
    await page.evaluate(() => { const b = document.getElementById('gf-install'); return !b || b.hidden; }));
  // The browser offers an install (Chrome fires beforeinstallprompt when the page is installable).
  await page.evaluate(() => {
    const e = new Event('beforeinstallprompt', { cancelable: true });
    e.prompt = () => { window.__prompted = (window.__prompted || 0) + 1; };
    e.userChoice = Promise.resolve({ outcome: 'accepted' });
    window.dispatchEvent(e);
  });
  const btn = page.locator('#gf-install');
  check(`${view}: the Install button appears`, await btn.isVisible(), await btn.count());
  check(`${view}: it sits in the tool bar`, await page.evaluate(() => !!document.querySelector('nav #gf-install')));
  check(`${view}: it says Install app`, /Install app/.test(await btn.textContent()));
  await btn.click();
  await page.waitForTimeout(100);
  check(`${view}: a click asks the browser to install`, await page.evaluate(() => window.__prompted === 1));
  check(`${view}: then it hides`, !(await btn.isVisible()));
  await ctx.close();
}

// ── the dashboard down: the service worker's page, not a browser error ──
const ctx = await browser.newContext();
const page = await ctx.newPage();
await page.goto(base + '/', { waitUntil: 'domcontentloaded' });
await page.evaluate(async () => { await navigator.serviceWorker.ready; });
await page.reload({ waitUntil: 'domcontentloaded' });  // now controlled by the service worker
ui.kill();
await new Promise(r => setTimeout(r, 500));
await page.reload({ waitUntil: 'domcontentloaded' }).catch(() => {});
const text = await page.evaluate(() => document.body.innerText).catch(() => '');
check('down: says it can\'t reach Varys', /Can't reach Varys/.test(text), text.slice(0, 120));
check('down: says it keeps trying by itself', /Trying again every few seconds/.test(text), text.slice(0, 300));
check('down: a Retry button (#308)', await page.locator('button', { hasText: 'Retry' }).count() === 1);
ui = startUi();
await up();
let back = false;  // no click: the page notices by itself (#51)
for (let i = 0; i < 40 && !back; i++) {
  await page.waitForTimeout(500);
  back = !/Can't reach Varys/.test(await page.evaluate(() => document.body.innerText).catch(() => 'Can\'t reach Varys'));
}
check('back up: the dashboard comes back by itself', back);

await browser.close();
ui.kill();
rmSync(T, { recursive: true, force: true });
console.log(fails ? `pwa ${fails} failure(s)` : 'pwa ok');
process.exit(fails ? 1 : 0);
