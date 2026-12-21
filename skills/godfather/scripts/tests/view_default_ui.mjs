import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// view_default_ui.mjs — the scene opens first (#136). Every way in (/, the app's /?open=1) opens the scene: Auto picks 3D
// on a PC with graphics acceleration that draws it at 20 frames a second or more, and 2D otherwise, saying why in a note
// top left with Try 3D (no acceleration: a browser with the GPU switched off; slow: frames timed). The answer is kept for
// 7 days; ✕ hides the note. The tool bar has Home, ⋯ and a 3D | 2D switch that saves VIEW (no Classic button); Home opens
// over the stage (/#home too); ⋯ is the app menu; the app line sits in the HUD. Settings › Appearance has View and Text
// view; the Text view switch carries its notice, asks once in place, and once on, / is the text view, whose strip can't be
// hidden and whose Back to the scene turns it off. Nothing links the scene to the text view.
//
//   node tests/view_default_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'view-default-'));
const PORT = 8814;
mkdirSync(join(T, 'main')); mkdirSync(join(T, 'second'));
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const cfg = (k) => (execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq; print(opq.config().get(${JSON.stringify(k)}) or '')`], { env, encoding: 'utf8' })).trim();
const setq = (...kv) => execFileSync('python3', [join(S, 'q'), 'settings', ...kv], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); else console.log('ok  ', name); };
const base = `http://localhost:${PORT}`;
// a GPU, as the page's check sees one: WebGL with a hardware renderer's name (headless Chromium has none)
const FAKE_GPU = () => {
  const gc = HTMLCanvasElement.prototype.getContext;
  window.__probes = 0;
  HTMLCanvasElement.prototype.getContext = function (kind, ...rest) {
    if (!/webgl/.test(kind)) return gc.call(this, kind, ...rest);
    window.__probes++;
    return { RENDERER: 7937, getExtension: (n) => n === 'WEBGL_debug_renderer_info' ? { UNMASKED_RENDERER_WEBGL: 37446 } : n === 'WEBGL_lose_context' ? { loseContext() {} } : null,
      getParameter: (x) => x === 37446 ? 'ANGLE (Test Vendor, Test GPU 9000, OpenGL 4.6)' : 'WebKit WebGL' };
  };
};
// a PC that draws quickly: animation frames 60 times a second, whatever headless Chromium manages drawing 3D in software
const FAST_FRAMES = () => { window.requestAnimationFrame = (cb) => setTimeout(() => cb(performance.now()), 16); };
// a PC that draws slowly: animation frames come about 8 times a second
const SLOW_FRAMES = () => { const raf = window.requestAnimationFrame.bind(window); window.requestAnimationFrame = (cb) => setTimeout(() => raf(cb), 120); };
const viewOf = (p) => p.evaluate(() => { const s = document.getElementById('stage'); return s ? s.dataset.view : (document.getElementById('text-strip') ? 'text' : null); });
const noteOf = (p) => p.evaluate(() => { const n = document.getElementById('view-note'); return n && !n.hidden ? n.textContent : ''; });
const auto = (p) => p.evaluate(() => { try { return JSON.parse(localStorage.getItem('gf-view-auto')); } catch (e) { return null; } });

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };
const browsers = [];
try {
  await until(() => { execFileSync('curl', ['-sf', `${base}/api/state`, '-o', '/dev/null']); return true; }, 10000);
  const errors = [];
  const watch = (p) => { p.on('pageerror', e => errors.push(String(e))); p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); }); p.setDefaultTimeout(8000); return p; };

  // ── a PC with a GPU: Auto opens 3D, times it, keeps the answer ──
  const b1 = await chromium.launch(); browsers.push(b1);
  const g = await b1.newContext({ viewport: { width: 1440, height: 950 } });
  await g.addInitScript(FAKE_GPU); await g.addInitScript(FAST_FRAMES);
  const p = watch(await g.newPage());
  const wakes = [];
  p.on('request', r => { if (r.url().endsWith('/api/wake') && r.method() === 'POST') wakes.push(r.url()); });
  await p.goto(`${base}/?open=1`, { waitUntil: 'domcontentloaded' });
  check('the app\'s address (/?open=1) opens the scene', await until(() => viewOf(p).then(v => v === '3d')), await viewOf(p));
  check('…its ?open=1 is dropped from the address', !p.url().includes('open=1'), p.url());
  check('…and it asks once to start whatever is down (#51)', await until(() => wakes.length === 1) && wakes.length === 1, wakes);
  check('…with a GPU, Auto opens 3D and says nothing', (await noteOf(p)) === '');
  check('the tool bar has no Classic button', await p.evaluate(() => !document.getElementById('classic') && !document.querySelector('.tools a[href="/"]')));
  check('…but Home, the 3D | 2D switch and ⋯', await p.evaluate(() => ['home-btn', 'view-sw', 'more-btn'].every(id => document.getElementById(id))));
  check('nothing on the scene links to the text view', await p.evaluate(() => !document.querySelector('a[href="/text"], a[href="/"]')));
  check('Auto times 3D for 3 seconds and keeps the answer', await until(async () => (await auto(p) || {}).v === '3d', 6000), await auto(p));
  check('…still 3D', await viewOf(p), '3d');
  await p.reload({ waitUntil: 'domcontentloaded' }); await p.waitForTimeout(1200);
  check('the next visit asks no GPU questions (the answer is kept)', await p.evaluate(() => window.__probes) === 0 && await viewOf(p) === '3d', await p.evaluate(() => window.__probes));

  // the app line in the HUD, and ⋯
  check('the app line sits in the HUD', await p.evaluate(() => !!document.querySelector('.hud #app-line-host')));
  await p.click('#more-btn');
  const menu = await p.evaluate(() => { const m = document.getElementById('app-menu'); return m && !m.hidden ? [...m.querySelectorAll('button')].map(b => b.textContent) : null; });
  check('⋯ opens the app menu: pause, shut down, the App card', menu && menu.some(t => /Pause the queue/.test(t)) && menu.some(t => /Shut down/.test(t)) && menu.some(t => /^App/.test(t)), menu);
  await p.click('#app-menu button:first-child');
  check('…Pause pauses the queue', await until(() => p.evaluate(() => S && S.paused === true)), await p.evaluate(() => S && S.paused));
  await p.evaluate(() => GF.post('/api/system', { action: 'resume' }));
  await p.evaluate(() => GF.renderAppLine(document.getElementById('app-line-host'), { state: 'shutdown', shutdown: { by: 'operator', at: Date.now() / 1000 } }, {}));
  check('…the app line can say shut down with Start', await p.evaluate(() => /shut down/.test(document.getElementById('app-line-host').textContent) && !!document.querySelector('#app-line-host button.primary')));

  // Home, over the stage
  await p.click('#home-btn');
  check('Home opens over the stage', await until(() => p.evaluate(() => !document.getElementById('home-over').hidden && document.getElementById('home-host').children.length > 0)));
  check('…pressed, at /#home', await p.evaluate(() => document.getElementById('home-btn').getAttribute('aria-pressed') === 'true' && location.hash === '#home'));
  check('…its first step is setting up a monitor', await p.evaluate(() => !!document.getElementById('hm-setup')));
  await p.keyboard.press('Escape');
  check('…Esc closes it', await until(() => p.evaluate(() => document.getElementById('home-over').hidden && location.hash === '')));
  const ph = watch(await g.newPage());
  await ph.goto(`${base}/#home`, { waitUntil: 'domcontentloaded' });
  check('/#home opens the scene with Home open', await until(() => ph.evaluate(() => !document.getElementById('home-over').hidden)));
  await ph.close();

  // the switch: 2D saves VIEW and swaps in place
  await p.click('#view-sw [data-view="2d"]');
  check('the switch\'s 2D swaps to the 2D scene in place', await until(() => viewOf(p).then(v => v === '2d')) && await p.evaluate(() => !!document.getElementById('plan')), await viewOf(p));
  check('…and saves VIEW=2d', await until(() => cfg('VIEW') === '2d'), cfg('VIEW'));
  check('…its 2D is pressed', await p.evaluate(() => document.querySelector('#view-sw [data-view="2d"]').getAttribute('aria-pressed')), 'true');
  check('…the 3D table is gone', await p.evaluate(() => !document.querySelector('.board, .obj')));
  await p.goto(`${base}/`, { waitUntil: 'domcontentloaded' }); await p.waitForTimeout(800);
  check('/ now opens 2D, with no note (picked, not guessed)', await until(() => viewOf(p).then(v => v === '2d')) && (await noteOf(p)) === '', [await viewOf(p), await noteOf(p)]);
  await p.goto(`${base}/3d`, { waitUntil: 'domcontentloaded' }); await p.waitForTimeout(800);
  check('/3d still forces 3D', await until(() => viewOf(p).then(v => v === '3d')), await viewOf(p));
  await p.click('#view-sw [data-view="2d"]');
  check('…its switch to 2D moves the address to /2d', await until(() => p.url().endsWith('/2d')) && await until(() => viewOf(p).then(v => v === '2d')), [p.url(), await viewOf(p)]);
  setq('VIEW=auto');

  // Settings › Appearance: View and Text view
  await p.goto(`${base}/`, { waitUntil: 'domcontentloaded' }); await p.waitForTimeout(1200);
  await p.click('#settings-btn');
  await p.waitForSelector('.gf-set [data-row="view"]');
  const rows = await p.evaluate(() => {
    const v = document.querySelector('.gf-set [data-row="view"]'), t = document.querySelector('.gf-set [data-row="text_view"]');
    return { view: [...v.querySelectorAll('[role="radio"]')].map(b => b.textContent), on: v.querySelector('[aria-checked="true"]').textContent,
      now: (v.querySelector('.set-now') || {}).textContent, warn: (t.querySelector('.set-warn') || {}).textContent, sw: t.querySelector('input[role="switch"]').checked,
      group: v.dataset.g };
  });
  check('Appearance has a View row: Auto, 3D, 2D, at Auto', rows.group === 'appearance' && rows.view.join() === 'Auto,3D,2D' && rows.on === 'Auto', rows);
  check('…it says which this window shows', /This window: 3D/.test(rows.now || ''), rows.now);
  check('the Text view row: off, its notice always in view', !rows.sw && /Severely under development/.test(rows.warn || ''), rows);
  await p.click('.gf-set [data-row="text_view"] .set-sw');
  check('turning it on asks first, in place', await until(() => p.evaluate(() => !!document.querySelector('.gf-set [data-row="text_view"] .set-ask'))));
  check('…nothing saved yet, the switch still off', cfg('TEXT_VIEW') !== 'on' && !(await p.evaluate(() => document.querySelector('.gf-set [data-row="text_view"] input').checked)));
  await p.click('.gf-set .set-ask button:not(.primary)');
  check('…"Keep it off" keeps it off', await p.evaluate(() => !document.querySelector('.gf-set .set-ask')) && cfg('TEXT_VIEW') !== 'on');
  await p.click('.gf-set [data-row="text_view"] .set-sw');
  await p.click('.gf-set .set-ask button.primary');
  check('…"Turn it on" saves it, no save bar', await until(() => cfg('TEXT_VIEW') === 'on'), cfg('TEXT_VIEW'));
  await p.keyboard.press('Escape');
  check('the scene gives way to the text view', await until(() => viewOf(p).then(v => v === 'text'), 9000), await viewOf(p));
  check('…at /', new URL(p.url()).pathname === '/', p.url());

  // the text view, opted in: its strip on every visit, no link to 3D
  const strip = await p.evaluate(() => { const s = document.getElementById('text-strip'); return { text: s.textContent, hide: !!s.querySelector('.x, [aria-label*="Hide"], [aria-label*="Close"]'),
    shown: s.getBoundingClientRect().height > 0, links3d: document.querySelectorAll('a[href="/3d"], a[href="/2d"]').length }; });
  check('the text view says it is severely under development', /severely under development/i.test(strip.text) && strip.shown, strip);
  check('…its strip can\'t be hidden', !strip.hide, strip);
  check('…and nothing links to the 3D view', strip.links3d === 0, strip);
  const t2 = watch(await g.newPage());
  await t2.goto(`${base}/3d`, { waitUntil: 'domcontentloaded' }); await t2.waitForTimeout(600);
  check('/3d is still the scene with the text view on', await viewOf(t2), '3d');
  await t2.close();
  await p.click('#to-scene');
  check('Back to the scene turns the text view off and opens the scene', await until(async () => cfg('TEXT_VIEW') === 'off' && ['3d', '2d'].includes(await viewOf(p)), 9000), [cfg('TEXT_VIEW'), await viewOf(p)]);
  await p.goto(`${base}/text`, { waitUntil: 'domcontentloaded' });
  check('/text is the text view, with its strip, whatever the switch says', await viewOf(p) === 'text');
  await p.click('#strip-settings');
  check('…its strip\'s Settings opens at the Text view row', await until(() => p.evaluate(() => { const r = document.querySelector('.gf-set [data-row="text_view"]'), c = document.querySelector('.gf-set .set-content');
    if (!r) return false; const a = r.getBoundingClientRect(), b = c.getBoundingClientRect(); return a.top >= b.top - 1 && a.top < b.bottom - 40; })));
  check('no errors on the pages so far', errors.length === 0, errors.slice(0, 3));
  await g.close();

  // ── a slow PC: 3D under 20 frames a second → 2D, and the note says so ──
  const s = await b1.newContext({ viewport: { width: 1440, height: 950 } });
  await s.addInitScript(FAKE_GPU); await s.addInitScript(SLOW_FRAMES);
  const ps = watch(await s.newPage());
  await ps.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
  check('slow frames: Auto starts in 3D', await until(() => viewOf(ps).then(v => v === '3d')));
  check('…then turns to 2D', await until(() => viewOf(ps).then(v => v === '2d'), 9000), await viewOf(ps));
  const sn = await noteOf(ps);
  check('…and says why: the frames a second it drew', /2D view/i.test(sn) && /drew 3D at \d+ frames? a second/.test(sn) && /Try 3D/.test(sn), sn);
  check('…kept for 7 days', ((await auto(ps)) || {}).why === 'slow');
  await ps.click('.view-note .x');
  check('✕ hides the note', (await noteOf(ps)) === '');
  await ps.reload({ waitUntil: 'domcontentloaded' }); await ps.waitForTimeout(1200);
  check('…and it stays hidden, still 2D', (await noteOf(ps)) === '' && await viewOf(ps) === '2d', await noteOf(ps));
  await s.close();

  // ── forced software: the GPU switched off, Auto opens 2D and says why ──
  const b2 = await chromium.launch({ args: ['--disable-gpu', '--disable-software-rasterizer'] }); browsers.push(b2);
  const f = await b2.newContext({ viewport: { width: 1440, height: 950 } });
  const pf = watch(await f.newPage());
  await pf.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
  check('no GPU: Auto opens 2D', await until(() => viewOf(pf).then(v => v === '2d')), await viewOf(pf));
  const fn = await noteOf(pf);
  check('…and says why, with Try 3D', /No graphics acceleration/.test(fn) && /Try 3D/.test(fn), fn);
  check('…the 3D renderer never loaded', await pf.evaluate(() => !SCENE.makers['3d']));
  await pf.click('#try-3d');
  check('Try 3D opens 3D and times it again', await until(() => viewOf(pf).then(v => v === '3d')) && (await noteOf(pf)) === '', await viewOf(pf));
  await f.close();
  check('no errors on the pages', errors.length === 0, errors.slice(0, 3));
} catch (e) {
  fails.push('crashed: ' + (e.stack || e));
} finally {
  for (const b of browsers) await b.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('view_default_ui: all ok');
