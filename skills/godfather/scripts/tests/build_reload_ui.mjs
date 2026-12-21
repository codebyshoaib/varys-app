import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// build_reload_ui.mjs — a dashboard left open across an install picks up the new version (#410). The operator, 4 Dec: 0.9.10's
// `i` key only worked after Ctrl+Shift+R: the open page kept the old scripts.
//
//   headers   every page, script and style is sent no-store (nothing for a browser to keep)
//   build     one id (version + the files' contents) in the page's meta and /api/build; the same on every page; a changed
//             file changes it; a file copied unchanged (new mtime) does not
//   reload    a desk page drawn by an "older" build reloads itself onto the served one: not with words in a box, not while a
//             key was just pressed, once (no loop); the phone app keeps its own check (phone_fit_ui.mjs)
//
//   node tests/build_reload_ui.mjs        PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, cpSync, appendFileSync, utimesSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const freePort = () => new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const T = mkdtempSync(join(tmpdir(), 'build-ui-'));
mkdirSync(join(T, 'main'));
// a copy of the dashboard's files, so a file can be changed under a running one
// (the session tools sit beside the skill: opq_platform finds them there)
const R = join(T, 'pkg'), C = join(R, 'godfather', 'scripts');
mkdirSync(C, { recursive: true });
cpSync(join(S, '..', '..', 'session-tools'), join(R, 'session-tools'), { recursive: true });
for (const f of readdirSync(S)) if (f !== 'tests' && f !== '__pycache__') cpSync(join(S, f), join(C, f), { recursive: true });
const run = async (dir, name) => {
  const port = await freePort();
  mkdirSync(join(T, name), { recursive: true });
  writeFileSync(join(T, name, 'config'), `UI_PORT=${port}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\n`);
  const env = { ...process.env, OPQ_DB: join(T, name, 'q.db'), OPQ_STATE: join(T, name, 'state'), OPQ_CONFIG: join(T, name, 'config'), OPQ_DATA: join(T, name), OPQ_NO_KICK: '1' };
  for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
  const srv = spawn('python3', [join(dir, 'godfather-ui')], { env, stdio: 'ignore' });
  return { srv, base: `http://localhost:${port}` };
};

const fails = [];
let nOk = 0;
const check = (name, ok, got) => { if (!ok) { fails.push(name); console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 500)); } else { nOk++; console.log('ok  ', name); } };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await sleep(100); } return false; };
const get = async (base, path) => { const r = await fetch(base + path); return { r, text: await r.text() }; };
const metaOf = (html) => (html.match(/name="gf-build" content="([^"]*)"/) || [])[1];

const A = await run(S, 'a'), B = await run(C, 'b');
let browser;
try {
  for (const x of [A, B]) await until(async () => (await fetch(x.base + '/api/health')).ok, 25000);

  // ── headers ──
  for (const p of ['/3d', '/2d', '/text', '/m', '/common.js', '/keys.js', '/m.js', '/sw.js', '/theme.css', '/scene.js', '/api/build']) {
    const { r } = await get(A.base, p);
    check(`no-store: ${p}`, r.status === 200 && /no-store/.test(r.headers.get('cache-control') || ''), [r.status, r.headers.get('cache-control')]);
  }

  // ── the build ──
  const api = JSON.parse((await get(A.base, '/api/build')).text).build;
  check('build: /api/build says version-10 hex', /^\d+\.\d+\.\d+-[0-9a-f]{10}$/.test(api), api);
  for (const p of ['/3d', '/2d', '/text', '/m']) check(`build: ${p} carries the build served now`, metaOf((await get(A.base, p)).text) === api, [p, metaOf((await get(A.base, p)).text), api]);
  const b0 = JSON.parse((await get(B.base, '/api/build')).text).build;
  const now = new Date(Date.now() + 5000);
  utimesSync(join(C, 'godfather-keys.js'), now, now);
  check('build: a file copied unchanged (new mtime) leaves it as it was', JSON.parse((await get(B.base, '/api/build')).text).build === b0);
  appendFileSync(join(C, 'godfather-keys.js'), '\n// changed\n');
  const b1 = JSON.parse((await get(B.base, '/api/build')).text).build;
  check('build: a changed script changes it', b1 !== b0 && /^\d+\.\d+\.\d+-[0-9a-f]{10}$/.test(b1), [b0, b1]);
  check('build: …and the page carries the new one', metaOf((await get(B.base, '/3d')).text) === b1);
  appendFileSync(join(C, 'godfather-pins.js'), '\n// a script the page loads later\n');
  check('build: a script loaded later changes it too', JSON.parse((await get(B.base, '/api/build')).text).build !== b1);

  // ── a page left open ──
  browser = await chromium.launch();
  for (const path of ['/3d', '/text']) {
    const ctx = await browser.newContext({ viewport: { width: 1300, height: 900 } });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    await page.route('**' + path, async (r) => {
      const res = await r.fetch();
      await r.fulfill({ response: res, body: (await res.text()).replace(/name="gf-build" content="[^"]*"/, 'name="gf-build" content="0.0.0-oldbuild00"') });
    }, { times: 1 });
    let loads = 0; page.on('load', () => loads++);
    await page.goto(A.base + path, { waitUntil: 'load' });
    await page.waitForFunction(() => window.GF && GF.checkBuild);
    const V = (s) => `${path}: ${s}`;
    check(V('drawn by an "older" build'), await page.evaluate(() => GF.build()) === '0.0.0-oldbuild00');
    await sleep(6000);  // quiet for longer than the idle wait
    await page.evaluate(() => { const t = document.createElement('textarea'); t.id = 'half'; t.style.cssText = 'position:fixed;left:10px;top:10px;width:200px;height:60px;z-index:99999'; t.value = 'half a thought'; document.body.appendChild(t); });
    const first = await page.evaluate(() => GF.checkBuild());
    await sleep(7000);
    check(V('words in a box: no reload'), first === false && loads === 1 && await page.evaluate(() => document.getElementById('half') && document.getElementById('half').value) === 'half a thought', [first, loads]);
    await page.evaluate(() => { document.getElementById('half').value = ''; });
    await page.keyboard.press('Shift');  // a key just pressed: not under the hand
    await page.evaluate(() => GF.checkBuild());
    await sleep(1500);
    check(V('a key just pressed: no reload yet'), loads === 1, loads);
    check(V('box empty and quiet: reloads onto the build served now'), await until(() => loads === 2, 14000), loads);
    await page.waitForFunction(() => window.GF && GF.checkBuild);
    check(V('…the new page carries the served build'), await page.evaluate(() => GF.build()) === api, await page.evaluate(() => GF.build()));
    await sleep(1500);
    await page.evaluate(() => GF.checkBuild());
    await sleep(1500);
    check(V('…and stays (once; the two agree)'), loads === 2, loads);
    check(V('no page errors'), !errors.length, errors);
    await ctx.close();
  }
  // a page that still disagrees after its one reload is left alone (no loop)
  {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await page.route('**/3d', async (r) => {
      const res = await r.fetch();
      await r.fulfill({ response: res, body: (await res.text()).replace(/name="gf-build" content="[^"]*"/, 'name="gf-build" content="0.0.0-stubborn00"') });
    });
    let loads = 0; page.on('load', () => loads++);
    await page.goto(A.base + '/3d', { waitUntil: 'load' });
    await page.waitForFunction(() => window.GF && GF.checkBuild);
    await sleep(6000);
    await page.evaluate(() => GF.checkBuild());
    await until(() => loads === 2, 14000);
    await page.waitForFunction(() => window.GF && GF.checkBuild);
    await sleep(6000);
    await page.evaluate(() => GF.checkBuild());
    await sleep(8000);
    check('a page that still disagrees after one reload is left alone', loads === 2, loads);
    await ctx.close();
  }
} finally {
  if (browser) await browser.close();
  A.srv.kill(); B.srv.kill();
}
console.log(`\nbuild_reload_ui: ${nOk} ok, ${fails.length} failed`);
if (fails.length) { console.log('FAILED:\n  ' + fails.join('\n  ')); process.exit(1); }
