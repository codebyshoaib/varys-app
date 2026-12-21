import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// scene_monitors_ui.mjs — #139: the monitors on the scene's table, a console along its front edge, in 3D (a panel sloped
// toward you) and in 2D (a strip under the lanes), from the same layout. On a queue with no monitors there is no console and
// the table fits as it did; with home_sample.py's monitors (a week of readings through the real engine) every monitor has
// one lamp with its class and number, a section per group in Home's order, the same cells in 3D and 2D. Pressing a lamp
// opens that monitor's pane (Home's, its styles brought in), a group's name opens Home at that group, "Home ›" opens Home;
// Enter does the same; the hover tip names it, its number, why it is red, the usual. A lamp that turns red while the page
// is open (a red flip through SQL) springs once and rings out, all inside 2 seconds, then glows steadily; not on the first
// load, not under Still, not with reduced motion. A narrow stage shows the lamps without numbers. 42 monitors in 6 groups
// take two rows and fold their normal lamps into "+N ok", never a red one. Nothing in 2D uses a 3D transform; Home's
// button and its red badge work as before. SHOTS=<folder> saves screenshots.
//
//   node tests/scene_monitors_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'scene-mon-'));
const PORT = 8831;
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
mkdirSync(join(T, 'main')); mkdirSync(join(T, 'second'));
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\nMONITOR_ENV=${T}/monitors.env\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const sql = (q) => py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); c.executescript(${JSON.stringify(q)}); c.commit()`);
const one = (q) => py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); r=c.execute(${JSON.stringify(q)}).fetchone(); print(r[0] if r else '')`).trim();
// Home's sample monitors are made first (their week of readings would otherwise reach a page half made), then put away
// and brought back in one write: the queue starts with none, then has them all at once
const d = new Date(); const NOW = Math.floor(new Date(d.getFullYear(), d.getMonth(), d.getDate(), 13, 2, 0).getTime() / 1000);
const seeded = JSON.parse(execFileSync('python3', [join(S, 'tests', 'home_sample.py'), '--now', String(NOW)], { env, encoding: 'utf8' }).trim().split('\n').pop());
sql(`create table mon_was as select id, status from monitors; update monitors set status='removed';`);
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); else console.log('ok  ', name); };
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };
const press = (sel) => `(() => { const el = document.querySelector(${JSON.stringify(sel)}); const r = el.getBoundingClientRect(), o = { bubbles: true, button: 0, pointerId: 1, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 };
  el.dispatchEvent(new PointerEvent('pointerdown', o)); el.dispatchEvent(new PointerEvent('pointerup', o)); })()`;
const hoverOn = (sel) => `(() => { const el = document.querySelector(${JSON.stringify(sel)}); const r = el.getBoundingClientRect();
  el.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerId: 1, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 })); })()`;
// every element: no 3D transform, no perspective, no preserve-3d (and none in the individual transform properties)
const NO_3D = `(() => { const bad = [];
  for (const el of [document.documentElement, ...document.querySelectorAll('*')]) {
    for (const pseudo of [null, '::before', '::after']) {
      const cs = getComputedStyle(el, pseudo), id = el.id || el.className || el.tagName;
      if (cs.transform.startsWith('matrix3d')) bad.push(id + (pseudo || '') + ' transform ' + cs.transform.slice(0, 40));
      if (cs.transformStyle === 'preserve-3d') bad.push(id + ' preserve-3d');
      if (cs.perspective !== 'none') bad.push(id + ' perspective');
      if (cs.translate !== 'none' && cs.translate.split(' ').length > 2) bad.push(id + ' translate ' + cs.translate);
      if (cs.scale !== 'none' && cs.scale.split(' ').length > 2) bad.push(id + ' scale ' + cs.scale);
      if (cs.rotate !== 'none' && /[xyz]|\\d\\s+\\d/.test(cs.rotate)) bad.push(id + ' rotate ' + cs.rotate);
    }
  }
  for (const a of document.getAnimations()) for (const k of (a.effect && a.effect.getKeyframes ? a.effect.getKeyframes() : []))
    for (const p of ['transform', 'translate', 'scale', 'rotate']) if (k[p] && (/3d|rotate[XY]|translateZ|perspective|scaleZ/.test(k[p])
      || ((p === 'scale' || p === 'translate') && String(k[p]).trim().split(/\\s+/).length > 2))) bad.push('animation ' + p + ' ' + k[p]);
  return bad; })()`;
// the console's cells as drawn: kind, monitor or group, where, class, words
const CELLS = `(() => [...document.querySelectorAll('.mcon > .ml, .mcon > .mc-head, .mcon > .mc-home')].map(e =>
  [e.className, e.dataset.kind, e.dataset.mon || e.dataset.group || '', e.style.left, e.style.top, e.style.width, e.dataset.cls || '', e.textContent]))()`;
const FIT3 = `(() => { const f = document.getElementById('fit'), cs = f.style; return { k: cs.getPropertyValue('--k'), dx: cs.getPropertyValue('--dx'), dy: cs.getPropertyValue('--dy'),
  d: document.querySelector('.slab > .box').style.getPropertyValue('--d'), hud: document.querySelector('.hud').offsetHeight }; })()`;
const FIT2 = `(() => { const p = document.getElementById('plan'); return { tf: p.style.transform, h: p.offsetHeight, hud: document.querySelector('.hud').offsetHeight }; })()`;
const FLARES = `document.getAnimations().filter(a => a.id === 'flare' || a.id === 'mon-ring').map(a => a.id)`;

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 960 } });
  const errors = [];
  const page = async (path, c = ctx) => {
    const p = await c.newPage();
    p.setDefaultTimeout(8000);
    p.on('pageerror', e => errors.push(String(e)));
    p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    p.on('dialog', d => d.accept());
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    return p;
  };

  // ── no monitors: no console, the table as it was ───────────────────────────────────────────────
  let p3 = await page('/3d');
  await p3.waitForTimeout(3500);
  const bare3 = await p3.evaluate(FIT3);
  check('no monitors, 3D: no console', await p3.evaluate(() => !document.querySelector('.mcon, .con3-end')));
  check('… the table is as deep as today (640)', bare3.d === '' || bare3.d === '640px', bare3);
  let p2 = await page('/2d');
  await p2.waitForTimeout(2000);
  const bare2 = await p2.evaluate(FIT2);
  check('no monitors, 2D: no console, the plan 640 deep', await p2.evaluate(() => !document.querySelector('.mcon')) && bare2.h === 640, bare2);
  await p2.close();

  // ── the monitors come: a console, one lamp each ───────────────────────────────────────────────
  sql(`update monitors set status=(select w.status from mon_was w where w.id=monitors.id);`);
  await p3.evaluate(() => loadState());
  check('3D: the console comes with the first monitors', await until(() => p3.evaluate(() => !!document.querySelector('.con3 .ml'))));
  check('… and none of them flares: they are new here, not turning red', (await p3.evaluate(FLARES)).length === 0, await p3.evaluate(FLARES));
  const api = await p3.evaluate(() => S.monitors);
  const shown = Number(one("select count(*) from monitors where status in ('on','paused','draft')"));
  check('/api/state carries a lamp per monitor', api.lamps.length === shown && shown >= 14, { lamps: api.lamps.length, shown, seeded });
  const lamps3 = await p3.evaluate(() => [...document.querySelectorAll('.con3 .ml[data-mon]')].map(e => [Number(e.dataset.mon), e.dataset.cls, e.querySelector('.lv').textContent, e.querySelector('.ld').textContent]));
  check('one lamp per monitor', lamps3.length === shown && new Set(lamps3.map(x => x[0])).size === shown, lamps3.length);
  check('… each with its class and number (an inbox: its new count)', lamps3.every(([id, cls, lv, ld]) => {
    const l = api.lamps.find(x => x.id === id); return l && l.cls === cls && (cls === 'inbox' ? ld === String(l.new) && lv === 'new' : lv === l.short); }), lamps3);
  for (const c of ['normal', 'amber', 'red', 'learning', 'error', 'draft', 'inbox']) check(`a ${c} lamp`, lamps3.some(x => x[1] === c), lamps3.map(x => x[1]));
  const heads = await p3.evaluate(() => [...document.querySelectorAll('.con3 .mc-head')].map(e => e.dataset.group + ':' + e.textContent));
  // how many are red comes from the lamps themselves: the sample's silence rule (Region A's messages) is red only between
  // 08:00 and 20:00, so a run by day has one more red there than a run at night
  const reds = (g) => api.lamps.filter(l => l.group === g && l.cls === 'red').length;
  check('a section per group, in Home\'s order, with what is red', heads.map(x => x.split(':')[0]).join('|') === 'Region A|Region B|Bot|Reports'
    && reds('Region A') >= 1 && new RegExp(`${reds('Region A')} red`, 'i').test(heads[0]) && reds('Bot') >= 1
    && new RegExp(`${reds('Bot')} red`, 'i').test(heads[2]) && /4 new/i.test(heads[3]), { heads, A: reds('Region A'), Bot: reds('Bot') });
  check('… and Home ›', await p3.evaluate(() => /Home/.test(document.querySelector('.con3 .mc-home').textContent)));
  const deep3 = await p3.evaluate(FIT3);
  check('the table grows by the console (76 for a row) and the view fits it', deep3.d === '716px' && Number(deep3.k) < Number(bare3.k), { bare3, deep3 });
  const slope = await p3.evaluate(() => document.querySelector('.con3').style.transform);
  check('3D: the panel slopes 24° toward you', /rotateX\(-24(\.0+)?deg\)/.test(slope), slope);
  const end = await p3.evaluate(() => { const e = document.querySelector('.con3-end'); return e && [e.style.transform, getComputedStyle(e).clipPath]; });
  check('… with its end, a wedge', end && /rotateY\(-90deg\)/.test(end[0]) && /polygon/.test(end[1]), end);
  const inside = await p3.evaluate(() => { const c = document.querySelector('.con3'), w = c.offsetWidth;
    return [...c.querySelectorAll('.ml, .mc-head, .mc-home')].every(e => e.offsetLeft >= 0 && e.offsetLeft + e.offsetWidth <= w + 1); });
  check('… every cell inside the panel', inside);
  check('Home\'s button still says what is red', (await p3.textContent('#home-red')) === `${api.red} red` && api.red >= 2, [await p3.textContent('#home-red'), api.red]);
  if (SHOTS) await p3.screenshot({ path: join(SHOTS, 'console-3d.png') });

  // ── the same cells in 2D, and no 3D there ─────────────────────────────────────────────────────
  p2 = await page('/2d');
  await until(() => p2.evaluate(() => !!document.querySelector('.con2 .ml')));
  await p2.waitForTimeout(800);
  const cells2 = await p2.evaluate(CELLS), cells3 = await p3.evaluate(CELLS);
  check('the same cells in 3D and 2D (where, class, words)', cells2.length === cells3.length && JSON.stringify(cells2) === JSON.stringify(cells3) && cells2.length >= shown + 5,
    { n2: cells2.length, n3: cells3.length, diff: cells2.find((c, i) => JSON.stringify(c) !== JSON.stringify(cells3[i])) });
  const whole = await p2.evaluate(() => [...document.querySelectorAll('.con2 .mc-head')].map(e => { const n = e.querySelector('.mc-name'); return [n.textContent, n.scrollWidth <= n.clientWidth + 1, e.scrollWidth <= e.clientWidth + 1]; }));
  check('every group\'s name and line shown whole where there is room', whole.every(w => w[1] && w[2]), whole);
  const deep2 = await p2.evaluate(FIT2);
  check('2D: the plan grows by the console', deep2.h === 716, deep2);
  let bad = await p2.evaluate(NO_3D);
  check('2D: nothing uses a 3D transform, perspective or preserve-3d', bad.length === 0, bad.slice(0, 5));
  if (SHOTS) await p2.screenshot({ path: join(SHOTS, 'console-2d.png') });

  // ── the hover tip ─────────────────────────────────────────────────────────────────────────────
  const redId = api.lamps.find(l => l.cls === 'red' && l.name.startsWith('5xx')).id;
  await p3.evaluate(hoverOn(`.con3 .ml[data-mon="${redId}"]`));
  const tip = await p3.evaluate(() => !document.getElementById('tip').hidden && document.getElementById('tip').innerText);
  check('the tip: group, name, number; red, why, the usual; what a click does', tip && /Bot · 5xx answers, last hour: 60/.test(tip) && /red/.test(tip)
    && /very high/.test(tip) && /usually/.test(tip) && /click for its readings/.test(tip), tip);
  await p2.evaluate(hoverOn('.con2 .mc-head[data-group="Region B"]'));
  const tip2 = await p2.evaluate(() => !document.getElementById('tip').hidden && document.getElementById('tip').innerText);
  check('… a group\'s name: how many, its line, where a click goes', tip2 && /Region B · 3 monitors/.test(tip2) && /ok/.test(tip2) && /Home/.test(tip2), tip2);
  await p2.close();

  // ── pressing: a lamp opens its pane, a group's name Home at that group, Home › Home ───────────────────
  check('Home\'s script is not loaded until something asks for it', await p3.evaluate(() => !window.GF.homeView));
  await p3.evaluate(press(`.con3 .ml[data-mon="${redId}"]`));
  check('pressing a lamp opens that monitor\'s pane over the scene', await until(() => p3.evaluate(() => {
    const d = document.getElementById('hm-dlg'); return d && d.open && /5xx answers, last hour/.test(d.textContent) && /Readings/.test(d.textContent); })));
  check('… with Home\'s styles, Home itself still shut', await p3.evaluate(() => !!document.getElementById('gf-home-css') && document.getElementById('home-over').hidden
    && getComputedStyle(document.getElementById('hm-dlg')).borderRadius === '14px'));
  await p3.keyboard.press('Escape');
  await until(() => p3.evaluate(() => !document.getElementById('hm-dlg').open));
  const draftId = api.lamps.find(l => l.cls === 'draft').id;
  await p3.focus(`.con3 .ml[data-mon="${draftId}"]`);
  await p3.keyboard.press('Enter');
  check('Enter on a lamp opens it too (a draft: Approve in its pane)', await until(() => p3.evaluate(() => {
    const d = document.getElementById('hm-dlg'); return d.open && /Portal sign-ins/.test(d.textContent) && [...d.querySelectorAll('button')].some(b => b.textContent === 'Approve'); })));
  await p3.keyboard.press('Escape');
  await until(() => p3.evaluate(() => !document.getElementById('hm-dlg').open));
  await p3.evaluate(press('.con3 .mc-head[data-group="Bot"]'));
  check('a group\'s name opens Home …', await until(() => p3.evaluate(() => !document.getElementById('home-over').hidden && location.hash === '#home'
    && document.getElementById('home-btn').getAttribute('aria-pressed') === 'true')));
  check('… scrolled to that group (to its top, or as far as Home goes)', await until(() => p3.evaluate(() => {
    const ov = document.getElementById('home-over'), o = ov.getBoundingClientRect(), g = document.querySelector('#home-host section[data-group="Bot"]'), y = g && g.getBoundingClientRect().top;
    return g && ov.scrollTop > 0 && y >= o.top - 2 && y < o.bottom - 80 && (Math.abs(y - o.top) < 60 || ov.scrollTop >= ov.scrollHeight - ov.clientHeight - 2); }), 5000),
    await p3.evaluate(() => [document.getElementById('home-over').scrollTop, (document.querySelector('#home-host section[data-group="Bot"]') || { getBoundingClientRect: () => ({}) }).getBoundingClientRect().top]));
  await p3.click('#home-close');
  await p3.evaluate(press('.con3 .mc-home'));
  check('Home › opens Home', await until(() => p3.evaluate(() => !document.getElementById('home-over').hidden)));
  await p3.click('#home-btn');
  check('Home\'s button shuts it, as before', await until(() => p3.evaluate(() => document.getElementById('home-over').hidden)));
  await p3.click('#home-btn');
  check('… and opens it, as before', await until(() => p3.evaluate(() => !document.getElementById('home-over').hidden && !!document.querySelector('#home-host .hm-tile'))));
  await p3.click('#home-close');

  // ── a lamp turns red while you look: it flares once, then glows; nothing keeps moving ───────────────
  const flip = (name, grp) => sql(`update monitors set last_level='red', last_state='very high', red_since=strftime('%s','now') where name='${name}' and grp='${grp}';`);
  const idOf = (name, grp) => Number(one(`select id from monitors where name='${name}' and grp='${grp}'`));
  flip('Active teachers, yesterday', 'Region B');
  const flipped = idOf('Active teachers, yesterday', 'Region B');
  await p3.evaluate(() => loadState());
  check('a lamp that turns red springs once and sends out three rings', await until(() => p3.evaluate(() =>
    document.getAnimations().some(a => a.id === 'flare') && document.getAnimations().filter(a => a.id === 'mon-ring').length === 3), 4000),
    await p3.evaluate(FLARES));
  check('… on that lamp', await p3.evaluate((id) => document.getAnimations().find(a => a.id === 'flare').effect.target.closest('.ml').dataset.mon === String(id), flipped));
  const total = await p3.evaluate(() => Math.max(...document.getAnimations().filter(a => a.id === 'flare' || a.id === 'mon-ring')
    .map(a => a.effect.getComputedTiming().endTime - (a.currentTime || 0))));
  check('… all of it inside 2 seconds', total > 0 && total <= 2000, total);
  await p3.waitForTimeout(2100);
  const after = await p3.evaluate((id) => { const el = document.querySelector(`.con3 .ml[data-mon="${id}"]`);
    return { flares: document.getAnimations().filter(a => a.id === 'flare' || a.id === 'mon-ring').length, rings: document.querySelectorAll('.mc-ring').length,
      cls: el.dataset.cls, glow: getComputedStyle(el.querySelector('.ld')).boxShadow,
      lampAnims: document.getAnimations().filter(a => a.effect && a.effect.target && a.effect.target.closest && a.effect.target.closest('.mcon')).length }; }, flipped);
  check('… then it glows steadily: no motion left, no rings left', after.flares === 0 && after.rings === 0 && after.lampAnims === 0 && after.cls === 'red' && after.glow !== 'none', after);
  check('… its group says so', /1 red/i.test(await p3.textContent('.con3 .mc-head[data-group="Region B"]')), await p3.textContent('.con3 .mc-head[data-group="Region B"]'));
  await p3.click('#motion [data-motion="still"]');
  flip('Lesson plans, yesterday', 'Region B');
  await p3.evaluate(() => loadState());
  await p3.waitForTimeout(1200);
  check('under Still: red at once, no flare', (await p3.evaluate(FLARES)).length === 0
    && await p3.evaluate((id) => document.querySelector(`.con3 .ml[data-mon="${id}"]`).dataset.cls === 'red', idOf('Lesson plans, yesterday', 'Region B')), await p3.evaluate(FLARES));
  await p3.click('#motion [data-motion="smooth"]');
  sql(`update monitors set quiet_until=strftime('%s','now')+3600 where name='Lesson plans, yesterday' and grp='Region B';`);
  await p3.evaluate(() => loadState());
  const quiet = await until(() => p3.evaluate((id) => { const el = document.querySelector(`.con3 .ml[data-mon="${id}"]`);
    return el.classList.contains('quiet') && getComputedStyle(el.querySelector('.ld')).boxShadow === 'none'; }, idOf('Lesson plans, yesterday', 'Region B')), 3000);
  check('a red one quiet for today is dim, with no glow', quiet);
  if (SHOTS) await p3.screenshot({ path: join(SHOTS, 'console-3d-red.png') });
  // a fresh page with red lamps: the first load doesn't flare
  const p3b = await page('/3d');
  await p3b.waitForTimeout(2500);
  check('the first load: red lamps, no flare', (await p3b.evaluate(FLARES)).length === 0 && await p3b.evaluate(() => document.querySelectorAll('.con3 .ml[data-cls="red"]').length >= 3));
  await p3b.close();
  // the 2D scene flares too
  p2 = await page('/2d');
  await until(() => p2.evaluate(() => !!document.querySelector('.con2 .ml')));
  flip('Video uploads, yesterday', 'Region A');
  await p2.evaluate(() => loadState());
  check('2D: a lamp that turns red flares the same way', await until(() => p2.evaluate(() => document.getAnimations().some(a => a.id === 'flare')
    && document.getAnimations().filter(a => a.id === 'mon-ring').length === 3), 4000));
  bad = await p2.evaluate(NO_3D);
  check('… with no 3D transform in it', bad.length === 0, bad.slice(0, 5));
  await p2.close();
  // reduced motion: red at once, nothing moves
  const calm = await browser.newContext({ viewport: { width: 1600, height: 960 }, reducedMotion: 'reduce' });
  const q2 = await page('/2d', calm);
  await until(() => q2.evaluate(() => !!document.querySelector('.con2 .ml')));
  await q2.waitForTimeout(600);
  flip('Errors, last hour', 'Bot');
  await q2.evaluate(() => loadState());
  await q2.waitForTimeout(1200);
  check('reduced motion: red at once, no flare', (await q2.evaluate(FLARES)).length === 0
    && await q2.evaluate((id) => document.querySelector(`.con2 .ml[data-mon="${id}"]`).dataset.cls === 'red', idOf('Errors, last hour', 'Bot')));
  await calm.close();

  // ── a narrow stage: the lamps without their numbers ────────────────────────────────────────────
  await p3.setViewportSize({ width: 560, height: 900 });
  await p3.waitForTimeout(600);
  const narrow = await p3.evaluate(() => ({ narrow: document.getElementById('stage').classList.contains('narrow'),
    lamps: [...document.querySelectorAll('.con3 .ml .ld')].filter(e => e.offsetWidth > 0).length,
    numbers: [...document.querySelectorAll('.con3 .ml .lv')].filter(e => getComputedStyle(e).display !== 'none').length }));
  check('a narrow stage: lamps only, no numbers', narrow.narrow && narrow.lamps >= shown && narrow.numbers === 0, narrow);
  await p3.setViewportSize({ width: 1600, height: 960 });
  await p3.waitForTimeout(600);

  // ── 42 monitors in 6 groups: two rows, normal lamps folded into "+N ok", nothing red hidden ────────────
  sql(`update monitors set status='removed';\n` + Array.from({ length: 42 }, (_, i) => {
    const g = Math.floor(i / 7), j = i % 7, lvl = j === 0 ? 'red' : j === 1 ? 'high' : 'normal', st = j === 0 ? 'very high' : j === 1 ? 'high' : 'normal';
    return `insert into monitors(name, grp, kind, source, query, status, created_at, last_at, last_value, last_level, last_state, red_since)
      values ('Sample ${i + 1}', 'Group ${'ABCDEF'[g]}', 'number', 'command', 'echo 1', 'on', strftime('%s','now'), ${j === 2 ? 'null' : "strftime('%s','now')"},
      ${10 + i}, ${j === 2 ? 'null' : `'${lvl}'`}, ${j === 2 ? 'null' : `'${st}'`}, ${j === 0 ? "strftime('%s','now')" : 'null'});`;
  }).join('\n'));
  await p3.evaluate(() => loadState());
  await until(() => p3.evaluate(() => document.querySelectorAll('.con3 .mc-head').length === 6));
  const big = await p3.evaluate(() => {
    const C = L.console, cells = [...document.querySelectorAll('.con3 .ml')], w = document.querySelector('.con3').offsetWidth;
    return { rows: C.rows, depth: C.depth, d: document.querySelector('.slab > .box').style.getPropertyValue('--d'),
      lamps: cells.filter(e => e.dataset.mon).map(e => [Number(e.dataset.mon), e.dataset.cls]),
      folds: cells.filter(e => e.classList.contains('fold')).map(e => [e.dataset.group, e.querySelector('.ld').textContent, e.querySelector('.lv').textContent]),
      inside: cells.every(e => e.offsetLeft >= 0 && e.offsetLeft + e.offsetWidth <= w + 1), tops: [...new Set(cells.map(e => e.style.top))] };
  });
  const keepers = (await p3.evaluate(() => S.monitors.lamps)).filter(l => l.cls !== 'normal');
  const folded = big.folds.reduce((a, f) => a + Number(f[1].slice(1)), 0);
  check('42 monitors: two rows, the table deeper for them', big.rows === 2 && big.tops.length === 2 && big.d === `${640 + big.depth}px` && big.depth > 76, big);
  check('… every red, high and learning lamp keeps its own', keepers.length === 18 && keepers.every(k => big.lamps.some(x => x[0] === k.id)), { keepers: keepers.length, lamps: big.lamps.length });
  check('… the normal ones fold into "+N ok", nothing lost', big.folds.length >= 1 && big.folds.every(f => /^\+\d+$/.test(f[1]) && f[2] === 'ok') && big.lamps.length + folded === 42,
    { folds: big.folds, lamps: big.lamps.length });
  check('… and every cell stays inside the panel', big.inside);
  const heads42 = await p3.evaluate(() => [...document.querySelectorAll('.con3 .mc-head')].map(e => e.innerText));
  check('… a narrow section keeps its worst news: every one still says "1 red"', heads42.length === 6 && heads42.every(t => /1 red/i.test(t)), heads42);
  await p3.evaluate(press('.con3 .ml.fold'));
  check('"+N ok" opens Home at its group', await until(() => p3.evaluate(() => !document.getElementById('home-over').hidden)));
  await p3.click('#home-close');
  if (SHOTS) await p3.screenshot({ path: join(SHOTS, 'console-3d-42.png') });
  // the layout on its own, far past that: 300 monitors in 30 groups never spill out, and red never hides unannounced
  const far = await p3.evaluate(() => {
    const lamps = Array.from({ length: 300 }, (_, i) => ({ id: i + 1, name: 'm' + i, group: 'Group number ' + Math.floor(i / 10), cls: i % 10 === 3 ? 'red' : 'normal', short: String(i), state: '' }));
    const C = SCENE.layConsole(lamps), cells = C.cells;
    const reds = lamps.filter(l => l.cls === 'red').map(l => l.id), shown = new Set(cells.filter(c => c.kind === 'mon').map(c => c.id));
    const hiddenRed = reds.filter(id => !shown.has(id)), redFolds = cells.filter(c => c.kind === 'fold' && c.red).length;
    return { rows: C.rows, spill: cells.filter(c => c.x < 0 || c.x + c.w > C.home).length + C.sections.filter(s => s.x + s.w > C.home + 1).length,
      hiddenRed: hiddenRed.length, redFolds, more: C.sections.filter(s => s.more).map(s => s.name + ' ' + s.sum.map(p => p[0]).join(' ')) };
  });
  check('300 monitors in 30 groups: nothing spills out; the groups past the room are one "+N groups" that says what is red there',
    far.rows === 2 && far.spill === 0 && far.more.length === 1 && /^\+\d+ groups \d+ red/.test(far.more[0]) && (far.hiddenRed === 0 || far.redFolds > 0), far);

  // ── back to no monitors: no console, the table fits as it did ─────────────────────────────────────
  sql(`update monitors set status='removed';`);
  await p3.evaluate(() => loadState());
  await until(() => p3.evaluate(() => !document.querySelector('.mcon')));
  const again3 = await p3.evaluate(FIT3);
  check('no monitors again: the console goes, the table and its fit are as they were', await p3.evaluate(() => !document.querySelector('.mcon, .con3-end'))
    && again3.d === '640px' && (again3.hud !== bare3.hud || (again3.k === bare3.k && again3.dx === bare3.dx && again3.dy === bare3.dy)), { bare3, again3 });
  check('… (the HUD was as tall, so the fit compares)', again3.hud === bare3.hud, [bare3.hud, again3.hud]);
  p2 = await page('/2d');
  await p2.waitForTimeout(1500);
  const again2 = await p2.evaluate(FIT2);
  check('2D too: no console, the plan as it was', await p2.evaluate(() => !document.querySelector('.mcon')) && again2.h === 640 && (again2.hud !== bare2.hud || again2.tf === bare2.tf), { bare2, again2 });

  check('no errors on the pages', errors.length === 0, errors.slice(0, 4));
} catch (e) {
  fails.push('crashed: ' + (e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('scene_monitors_ui: all ok');
