import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// colour_3d.mjs — colour and small motions on the dashboards (GF-25).
// Each account has a hue of its own, in both themes, apart from the status colours. A task running on an
// account carries its hue (a coloured lid on its block; a coloured chip and rail on its classic card); a
// task with no session carries none. The usage bars fill in their account's hue, turn amber past the launch
// cap and red at the pause line, each window with its own caps; the tube marks both lines and tints the zone
// above the launch line. The account names on the floor, the legend and the HUD's sessions say the hue too.
// Contact: pressing a block, a pile, a bar or Varys springs it and rings the floor; a block that lands
// after a hop squashes. Varys wears a top hat (round, three layers: brim, crown, crown top) that it tips
// when pressed and hops when it starts working; its lamp moved to its face. The first load drops the blocks
// in. Every one of these motions is finite (at rest nothing runs but the needs-you motion), and reduced
// motion skips them. The weight stays inside archive_3d.mjs's budgets (it re-weighs with all of it on).
//
//   node tests/colour_3d.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'colour-3d-'));
const PORT = 8794;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
const q = (...a) => execFileSync('python3', [join(S, 'q'), ...a], { env, encoding: 'utf8' });
const py = (code) => execFileSync('python3', ['-c', code], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

for (const t of ['RUN-MAIN running on main', 'RUN-SECOND running on second', 'PARKED-SECOND parked, its session on second', 'QUEUED-A approved, no session', 'PLAN-A plan to approve']) q('add', t);
py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)})
c.execute("update tasks set status='running', session='q1-run', session_account='main', account='main' where id=1")
c.execute("update tasks set status='running', session='q2-run', session_account='second', account='second' where id=2")
c.execute("update tasks set status='parked', park_reason='which branch?', session='q3-park', session_account='second', account='second' where id=3")
c.execute("update tasks set status='ready' where id=4")
c.execute("update tasks set status='plan_ready', plan_summary='What: a plan.' where id=5")
c.commit()`);

// usage for the bars (the test's accounts have no login): main's week has caps of its own
const USAGE = `S.accounts = [
  { name: 'main', usage: { ok: true, five_hour: 40, seven_day: 92 }, launch_cap: 85, hard_cap: 90,
    caps: { five_hour: { launch: 85, hard: 90 }, seven_day: { launch: 95, hard: 100 } } },
  { name: 'second', usage: { ok: true, five_hour: 96, seven_day: 99 }, launch_cap: 95, hard_cap: 98,
    caps: { five_hour: { launch: 95, hard: 98 }, seven_day: { launch: 95, hard: 98 } } }];`;
const rgbOf = `(v) => { const d = document.createElement('i'); d.style.color = v; document.body.append(d); const c = getComputedStyle(d).color; d.remove(); return c; }`;
const press = `(el) => { const r = el.getBoundingClientRect(), o = { bubbles: true, button: 0, pointerId: 1, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 };
  el.dispatchEvent(new PointerEvent('pointerdown', o)); el.dispatchEvent(new PointerEvent('pointerup', o)); }`;

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 });

  // the first load drops the blocks in
  const dropped = await until(() => p.evaluate(() => document.getAnimations().some(a => a.id === 'drop')), 4000);
  check('the first load drops the blocks in', dropped);
  await p.waitForTimeout(2600);

  // the hues
  const hue = await p.evaluate(`(() => { const rgb = ${rgbOf}, cs = getComputedStyle(document.documentElement), v = (n) => cs.getPropertyValue(n).trim();
    return { main: rgb('var(--a-main)'), second: rgb('var(--a-second)'), raw: [v('--a-main'), v('--a-second')],
      status: ['--you', '--ok', '--warn', '--bad', '--work', '--blk'].map(n => rgb('var(' + n + ')')) }; })()`);
  check('each account has a hue', hue.raw[0] && hue.raw[1] && hue.main !== hue.second, hue.raw);
  check('… apart from the status colours', !hue.status.includes(hue.main) && !hue.status.includes(hue.second), hue);

  // tasks carry their account
  const blk = await p.evaluate(`(() => { const rgb = ${rgbOf};
    return [1, 2, 3, 4, 5].map(id => { const el = document.querySelector('.blk[data-id="' + id + '"]'); if (!el) return null;
      const s = el.querySelector('.spin .f.s'), top = el.querySelector('.spin .f.top');  // the block, not the stool under it
      return { acct: el.dataset.acct || '', side: getComputedStyle(s).backgroundImage, top: getComputedStyle(top).boxShadow }; }); })()`);
  check('a task running on main carries main', blk[0] && blk[0].acct === 'main' && blk[0].side.includes(hue.main) && blk[0].top.includes(hue.main), blk[0]);
  check('… on second, second', blk[1] && blk[1].acct === 'second' && blk[1].side.includes(hue.second), blk[1]);
  check('… a parked one keeps its session\'s account', blk[2] && blk[2].acct === 'second' && blk[2].top.includes(hue.second), blk[2]);
  check('… a task with no session carries none', blk[3] && blk[3].acct === '' && !blk[3].side.includes(hue.main) && !blk[3].side.includes(hue.second)
    && blk[4] && blk[4].acct === '', [blk[3], blk[4]]);

  // the bars: account hue, amber past the launch cap, red at the pause line, each window its own caps
  const bars = await p.evaluate(`(() => { const rgb = ${rgbOf}; ${USAGE} renderBoard();
    const one = (a, i) => { const el = document.querySelectorAll('.bar[data-acct="' + a + '"]')[i], tb = el && el.nextElementSibling;
      return el && { c: getComputedStyle(el.querySelector('.f.top')).backgroundColor, cls: el.className, cap: tb.style.getPropertyValue('--cap'), launch: tb.style.getPropertyValue('--launch'),
        tube: getComputedStyle(tb.querySelector('.f.s')).backgroundImage }; };
    return { m5: one('main', 0), m7: one('main', 1), s5: one('second', 0), s7: one('second', 1), warn: rgb('var(--warn)'), bad: rgb('var(--bad)') }; })()`);
  check('a bar under its launch cap fills in its account\'s hue', bars.m5 && bars.m5.c === hue.main, bars.m5);
  check('… main\'s week at 92% is under its own launch cap (95%), so still main\'s hue', bars.m7 && bars.m7.c === hue.main && bars.m7.cap === '100%' && bars.m7.launch === '95%', bars.m7);
  check('… past the launch cap it turns amber', bars.s5 && bars.s5.c === bars.warn, bars.s5);
  check('… at the pause line red', bars.s7 && bars.s7.c === bars.bad, bars.s7);
  check('… the tube marks the launch line in amber and tints the zone above it', bars.m5 && bars.m5.launch === '85%' && bars.m5.tube.includes(bars.warn), bars.m5);

  // the words: floor names, legend, HUD sessions, drawer
  const words = await p.evaluate(`(() => { const rgb = ${rgbOf};
    const mk = (a) => { const m = document.querySelector('.mark[data-acct="' + a + '"]'); return m && getComputedStyle(m).color; };
    const lg = [...document.querySelectorAll('.legend [data-acct]')].map(x => [x.dataset.acct, getComputedStyle(x.querySelector('i')).backgroundColor]);
    const hud = [...document.querySelectorAll('#st-gf [data-acct]')].map(x => x.dataset.acct + ':' + x.textContent);
    return { mk: [mk('main'), mk('second')], lg, hud }; })()`);
  check('the account names on the floor are in their hues', words.mk[0] === hue.main && words.mk[1] === hue.second, words.mk);
  check('the legend shows both hues', JSON.stringify(words.lg) === JSON.stringify([['main', hue.main], ['second', hue.second]]), words.lg);
  check('the HUD counts sessions per account', words.hud.length === 2 && /main/.test(words.hud[0]) && /second/.test(words.hud[1]), words.hud);

  // contact: a block springs and rings the floor, then opens; at rest nothing finite is left running
  const hit = await p.evaluate(`(async () => { const el = document.querySelector('.blk[data-id="1"]'); (${press})(el);
    await new Promise(r => setTimeout(r, 60));
    const r = { boing: el.getAnimations({ subtree: true }).some(a => a.id === 'boing'), ring: document.querySelectorAll('.ripple').length,
      ringC: (document.querySelector('.ripple') || {}).style?.getPropertyValue('--rc') || '' };
    await new Promise(r => setTimeout(r, 600)); r.open = GF.taskPaneOpen(); r.acct = (document.querySelector('.task-pane .tp-acct') || {}).dataset?.acct;
    document.querySelector('dialog.task-pane').close();
    await new Promise(r => setTimeout(r, 1400)); r.left = document.querySelectorAll('.ripple').length; return r; })()`);
  check('pressing a block springs it', hit.boing, hit);
  check('… and rings the floor in its account\'s hue', hit.ring === 1 && /a-main/.test(hit.ringC), hit);
  check('… then opens it, its account line in its hue', hit.open && hit.acct === 'main', hit);
  check('… and the ring is gone after', hit.left === 0, hit);
  const others = await p.evaluate(`(async () => { const out = {};
    for (const [k, sel] of [['pile', '.pile[data-pile="today"]'], ['bar', '.bar[data-acct="second"]']]) {
      const el = document.querySelector(sel); (${press})(el); await new Promise(r => setTimeout(r, 60));
      out[k] = el.getAnimations({ subtree: true }).some(a => a.id === 'boing'); document.getElementById('drawer').hidden = true; }
    return out; })()`);
  check('a pile and a bar spring when pressed too', others.pile && others.bar, others);

  // Varys: a black box in a tuxedo with a glowing border (5 Nov: "Remove tophat … a black box with a tuxedo kinda
  // look and maybe a glowing border to make it easy to see")
  const hat = await p.evaluate(`(async () => { const rgb = ${rgbOf}, gf = document.querySelector('.gf'), bx = gf.querySelector(':scope > .box'), tux = gf.querySelector('.tux');
    const r = { hat: !!gf.querySelector('.hat'), parts: tux ? [...tux.children].map(x => x.className).join(' ') : '', lampOnLapel: !!gf.querySelector('.f.s .tux ~ .lamp, .f.s .lamp'),
      black: getComputedStyle(gf.querySelector(':scope > .box > .f.s')).backgroundColor, glow: getComputedStyle(gf.querySelector(':scope > .box > .f.top')).boxShadow,
      glowC: rgb('var(--glow)'), ctx: !!gf.querySelector('.gf-ctx') };
    window.__chatOpened = 0; const o = chatUI.open; chatUI.open = () => { window.__chatOpened++; };
    (${press})(gf); await new Promise(r => setTimeout(r, 60));
    r.bow = bx.getAnimations().some(a => a.id === 'bow');
    await new Promise(r => setTimeout(r, 700)); r.chat = window.__chatOpened; chatUI.open = o;
    R.setGf('idle', 10); await new Promise(r => setTimeout(r, 1200)); R.setGf('busy', 10); await new Promise(r => setTimeout(r, 60));
    r.hop = bx.getAnimations().some(a => a.id === 'hop');
    return r; })()`);
  check('Varys has no hat', !hat.hat, hat);
  check('… a tuxedo on its front: shirt, lapels, bow tie', /shirt/.test(hat.parts) && /lapel/.test(hat.parts) && /bow/.test(hat.parts), hat.parts);
  check('… a black box', /^rgb\((\d|1\d|2\d|3\d), (\d|1\d|2\d|3\d), (\d|1\d|2\d|3\d)\)$/.test(hat.black), hat.black);
  check('… with a glowing border', hat.glow.includes(hat.glowC) && /\d+px \d+px$|px\)/.test(hat.glow), [hat.glow, hat.glowC]);
  check('… its lamp on its front, its context a bar', hat.lampOnLapel && hat.ctx, hat);
  check('… it bows when pressed, then opens the chat', hat.bow && hat.chat === 1, hat);
  check('… and hops when it starts working', hat.hop, hat);

  // a block that lands after a hop squashes
  py(`import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); c.execute("update tasks set status='running', session='q4-run', session_account='main' where id=4"); c.commit()`);
  const land = await p.evaluate(async () => { await loadState(); let seen = false;
    for (let i = 0; i < 30 && !seen; i++) { await new Promise(r => setTimeout(r, 100)); const el = document.querySelector('.blk[data-id="4"]'); seen = !!el && el.getAnimations({ subtree: true }).some(a => a.id === 'land'); }
    return { seen, acct: document.querySelector('.blk[data-id="4"]').dataset.acct }; });
  check('a block that hops lanes squashes as it lands', land.seen, land);
  check('… and takes its new session\'s hue', land.acct === 'main', land);

  await p.waitForTimeout(2500);
  const rest = await p.evaluate(() => document.getAnimations().filter(a => a.playState === 'running' && a.effect.getComputedTiming().iterations !== Infinity).map(a => a.id || a.animationName || '?'));
  check('at rest no finite motion is left running', rest.length === 0, rest);
  const endless = await p.evaluate(() => document.getAnimations().filter(a => a.effect.getComputedTiming().iterations === Infinity)
    .every(a => a.effect.target.closest('.blk.you')));
  check('… and nothing moves without end but the blocks that need you', endless);

  // the dark theme has its own hues
  await p.emulateMedia({ colorScheme: 'dark' }); await p.waitForTimeout(200);
  const dark = await p.evaluate(`(() => { const rgb = ${rgbOf}; return [rgb('var(--a-main)'), rgb('var(--a-second)')]; })()`);
  check('the dark theme has hues of its own', dark[0] !== hue.main && dark[1] !== hue.second && dark[0] !== dark[1], dark);
  check('no page errors (3D)', !errors.length, errors);
  await p.close();

  // reduced motion: no drop-in, no spring, no ring
  const calm = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
  await calm.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  const calmDrop = await until(() => calm.evaluate(() => document.getAnimations().some(a => a.id === 'drop')), 2500);
  await calm.waitForTimeout(500);
  const calmHit = await calm.evaluate(`(async () => { const el = document.querySelector('.blk[data-id="1"]'); (${press})(el); await new Promise(r => setTimeout(r, 60));
    return { boing: el.getAnimations({ subtree: true }).some(a => a.id === 'boing'), ring: document.querySelectorAll('.ripple').length }; })()`);
  check('reduced motion: no drop-in, no spring, no ring', !calmDrop && !calmHit.boing && !calmHit.ring, [calmDrop, calmHit]);
  await calm.close();

  // the classic view: account hues on cards and meters
  const c = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const cerr = []; c.on('pageerror', e => cerr.push(String(e)));
  await c.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await c.waitForTimeout(1500);
  const cl = await c.evaluate(`(() => { const rgb = ${rgbOf}; ${USAGE} renderLimits();
    const card = (id) => [...document.querySelectorAll('.card')].find(x => x.querySelector('.id')?.textContent === '#' + id);
    const chip = (id) => { const el = card(id); const ch = el && el.querySelector('.chip[data-acct]'); return ch ? [ch.dataset.acct, getComputedStyle(ch).backgroundColor, getComputedStyle(el).borderLeftColor] : null; };
    const fills = [...document.querySelectorAll('#limits .acct')].map(a => [...a.querySelectorAll('.meter .fill')].map(f => getComputedStyle(f).backgroundColor));
    return { main: rgb('var(--a-main)'), second: rgb('var(--a-second)'), warn: rgb('var(--warn)'), bad: rgb('var(--bad)'), c1: chip(1), c2: chip(2), c4: chip(5), fills }; })()`);
  check('classic: a running card wears its account\'s chip and rail', cl.c1 && cl.c1[0] === 'main' && cl.c1[2] === cl.main && cl.c2 && cl.c2[0] === 'second' && cl.c2[2] === cl.second, [cl.c1, cl.c2]);
  check('classic: a card with no session wears none', cl.c4 === null, cl.c4);
  check('classic: meters fill in the account\'s hue, amber and red past the caps', JSON.stringify(cl.fills) === JSON.stringify([[cl.main, cl.main], [cl.warn, cl.bad]]), cl.fills);
  check('no page errors (classic)', !cerr.length, cerr);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('colour 3d FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('colour 3d ok (account hues on tasks, bars, floor, legend, HUD and classic cards; caps per window; contact spring + ring; landing squash; Varys in a tuxedo, glowing, bows and hops; drop-in; finite at rest; reduced motion; dark hues)');
