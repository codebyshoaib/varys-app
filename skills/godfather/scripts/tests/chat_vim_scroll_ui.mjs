import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_vim_scroll_ui.mjs — vim keys scroll the large Varys chat smoothly (#418). On the desk (2D and 3D), a long thread, the large chat in NORMAL mode
// (i, then Esc leaves the box): a frame-by-frame record of its scrollTop shows
//   j: a tap is one eased step of 64 px (several frames, none of them the whole step), nothing after it
//   j held (with the OS's key repeats): a continuous velocity scroll, far more than one step per repeat, no frame jumps, and it eases
//     out after the key goes up; 20 quick repeats do not make 20 steps
//   gg / G / ctrl-d / ctrl-u: eased (never one frame), to the end / half a page
//   no layout reads of its own per frame (a held key touches getBoundingClientRect a few times, not per frame)
//   reduced motion: every press is one instant step, repeats too
//
//   node tests/chat_vim_scroll_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, appendFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'chat-vim-scroll-'));
const PORT = 8852;
mkdirSync(join(T, 'run/godfather'), { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', XDG_RUNTIME_DIR: join(T, 'run') };
delete env.OPQ_ROLE; delete env.OPQ_TASK;
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
const LIVE = join(T, 'run/godfather/live.jsonl');
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); else console.log('ok  ', name); };

let n = 0;
const lines = [];
const add = (role, text) => lines.push({ id: `l${++n}`, role, text, at: new Date(Date.now() - (400 - n) * 60e3).toISOString() });
for (let i = 0; i < 40; i++) { add('you', `question number ${i}: how is the thing going`); add('godfather', `Answer ${i}. It is going fine; the second part lands after lunch, and nothing waits on you.`); }
const CHAT = { state: 'idle', context: { pct: 12 }, links: {}, office: [], queued: [], outbox: [], shutdown: false, draft: false };
const posts = [];

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 80)); } return false; };
const gap = (p) => p.evaluate(() => { const l = document.getElementById('chat-log'); return Math.round(l.scrollHeight - l.scrollTop - l.clientHeight); });
const top = (p) => p.evaluate(() => Math.round(document.getElementById('chat-log').scrollTop));
const pillOn = (p) => p.evaluate(() => { const b = document.querySelector('#chat-log .cl-pill'); return !!b && !b.hidden && b.getBoundingClientRect().height > 0 ? b.textContent : null; });
const topMsg = (p) => p.evaluate(() => {
  const log = document.getElementById('chat-log'), t = log.getBoundingClientRect().top;
  const c = [...log.children].find(x => !x.classList.contains('cl-pillwrap') && x.getBoundingClientRect().bottom > t + 1);
  return c ? { text: c.textContent.slice(0, 60), dy: Math.round(c.getBoundingClientRect().top - t) } : null;
});
const refresh = (p) => p.evaluate(() => chatUI.chat.refresh());
const wheelUp = async (p, dy) => { const b = await p.locator('#chat-log').boundingBox(); await p.mouse.move(b.x + b.width / 2, b.y + b.height / 2); await p.mouse.wheel(0, -dy); await p.waitForTimeout(250); };
const where = (p) => p.evaluate(() => {
  const d = document.getElementById('gf-chat'), log = document.getElementById('chat-log'), box = document.getElementById('chat-input');
  return { large: d.open && d.contains(log), side: !d.open && document.getElementById('gf-dock-host').contains(log), focus: document.activeElement && document.activeElement.id };
});
const boxInfo = (p) => p.evaluate(() => { const t = document.getElementById('chat-input'), cs = getComputedStyle(t);
  return { h: Math.round(t.getBoundingClientRect().height), lh: parseFloat(cs.lineHeight), pad: parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom), scroll: cs.overflowY, over: t.scrollHeight > t.clientHeight + 1 }; });


const sample = (p) => p.evaluate(() => { window.__s = []; const l = document.getElementById('chat-log'); let on = true; window.__stop = () => { on = false; };
  const f = (t) => { if (!on) return; window.__s.push([Math.round(t), l.scrollTop]); requestAnimationFrame(f); }; requestAnimationFrame(f); });
const samples = async (p) => { await p.evaluate(() => window.__stop()); return p.evaluate(() => window.__s); };
const deltas = (s) => s.slice(1).map((x, i) => x[1] - s[i][1]);
const normal = async (p) => {  // the large chat open, the box left (NORMAL), the thread in the middle
  await p.keyboard.press('i'); await until(async () => (await where(p)).large); await p.waitForTimeout(300);
  await p.keyboard.press('Escape'); await p.waitForTimeout(200);
  await p.evaluate(() => { const l = document.getElementById('chat-log'); l.scrollTop = Math.round((l.scrollHeight - l.clientHeight) / 2); });
  await p.waitForTimeout(400);
};
const calls = (p) => p.evaluate(() => { window.__rects = 0; const o = Element.prototype.getBoundingClientRect; Element.prototype.getBoundingClientRect = function () { window.__rects++; return o.apply(this, arguments); }; });

let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  for (const view of ['2d', '3d', '2d-reduced']) {
    const reduced = view.endsWith('reduced'), path = view.split('-')[0];
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: reduced ? 'reduce' : 'no-preference' });
    const p = await ctx.newPage();
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    await p.route(/\/api\/chat(\?.*)?$/, (r) => r.request().method() === 'GET' ? r.fulfill({ json: { ...CHAT, lines: lines.slice(-150) } }) : r.fulfill({ json: { ok: true } }));
    await p.route(/\/api\/wake$/, (r) => r.fulfill({ json: { ok: true } }));
    await p.goto(`http://localhost:${PORT}/${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await until(() => p.evaluate(() => document.querySelectorAll('#chat-log .cl-turn').length > 40), 20000);
    await p.waitForTimeout(1200);
    const V = (s) => `${view}: ${s}`;
    await normal(p);
    check(V('NORMAL in the large chat (the box left, the thread scrolls)'), (await where(p)).large && (await where(p)).focus !== 'chat-input' && await p.evaluate(() => { const l = document.getElementById('chat-log'); return l.scrollHeight > l.clientHeight * 3; }));

    // ── a tap on j ──
    let t0 = await top(p);
    await sample(p); await p.keyboard.press('j'); await p.waitForTimeout(700);
    let s = await samples(p), d = deltas(s), moved = (await top(p)) - t0;
    if (!reduced) {
      check(V('j: one tap moves 64 px (±2)'), Math.abs(moved - 64) <= 2, moved);
      check(V('… over several frames, none of them the whole step'), d.filter(x => x > 0).length >= 5 && Math.max(...d) < 40, d.filter(x => x));
      check(V('… and then it is still'), d.slice(-10).every(x => Math.abs(x) <= 1.5), d.slice(-10));
    } else {
      check(V('reduced motion: j is one instant step of 64 px'), Math.abs(moved - 64) <= 2 && d.filter(x => x).length <= 2, [moved, d.filter(x => x)]);
    }
    await sample(p); await p.keyboard.press('k'); await p.waitForTimeout(700);
    check(V('k: back up the same way'), Math.abs((await top(p)) - t0) <= 2, [t0, await top(p)]);
    await samples(p);

    // ── 20 quick repeats are not 20 steps; held, it is a speed ──
    t0 = await top(p);
    await calls(p);
    await sample(p);
    await p.keyboard.down('j');
    for (let i = 0; i < 20; i++) { await p.keyboard.down('j'); await p.waitForTimeout(5); }  // repeats, in 100 ms
    await p.keyboard.up('j');
    await p.waitForTimeout(800);
    s = await samples(p); moved = (await top(p)) - t0;
    if (!reduced) check(V('20 quick key repeats move one step, not twenty'), moved > 50 && moved < 300, moved);
    else check(V('reduced motion: every repeat steps at once (21 × 64)'), Math.abs(moved - 21 * 64) <= 8, moved);
    if (!reduced) {
      t0 = await top(p);
      await calls(p); await sample(p);
      await p.keyboard.down('j');
      const t = Date.now();
      while (Date.now() - t < 900) { await p.keyboard.down('j'); await p.waitForTimeout(33); }  // the OS repeat, 30 a second
      const during = await top(p);
      const upAt = await p.evaluate(() => performance.now());
      await p.keyboard.up('j');
      await p.waitForTimeout(80);
      const after80 = await top(p);
      await p.waitForTimeout(900);
      const rest = await top(p);
      s = await samples(p);
      const rects = await p.evaluate(() => window.__rects);
      // speed per frame (px/s), while the key was down: the ramp, then a plateau; and a smooth coast after
      // (over 100 ms windows: single frames are too short a time to tell a speed from the timestamp's rounding)
      const vel = []; for (let i = 0, j = 0; i < s.length; i++) { while (j < s.length && s[j][0] - s[i][0] < 100) j++; if (j >= s.length) break; vel.push({ t: s[i][0], v: (s[j][1] - s[i][1]) / (s[j][0] - s[i][0]) * 1000 }); }
      const held = vel.filter(x => x.t < upAt - 150 && x.v > 0), plateau = held.slice(Math.floor(held.length * 0.55)).map(x => x.v);
      check(V('j held 0.9 s: a long continuous scroll, not 64 px per repeat'), during - t0 > 350 && during - t0 < 1400, during - t0);
      check(V('… never faster than the top speed (≤ 1500 px/s in any frame)'), Math.max(...held.map(x => x.v)) <= 1500, Math.max(...held.map(x => x.v)));
      const mean = plateau.reduce((a, b) => a + b, 0) / (plateau.length || 1);
      check(V('… after the ramp it is at speed (mean 600-1250 px/s)'), plateau.length > 6 && mean > 600 && mean < 1250, [Math.round(mean), plateau.length]);
      // the 3D scene's frames come unevenly in this sandbox (software GL), which shows in a 100 ms window: its steadiness is judged on 2D
      if (view === '2d') check(V('… and steady (every window within 35% of the mean)'), plateau.every(x => Math.abs(x - mean) < 0.35 * mean), plateau.map(Math.round));
      check(V('… it eases out after the key goes up (coasts a little, never past 250 px, and stops)'), rest - after80 >= 0 && rest - during < 250 && deltas(s).slice(-8).every(x => Math.abs(x) <= 1.5), [during, after80, rest]);
      check(V('… a few layout reads in all, not per frame'), rects < 60, rects);
    }
    await p.waitForTimeout(300);

    // ── G, gg, ctrl-d, ctrl-u ──
    await p.evaluate(() => { const l = document.getElementById('chat-log'); l.scrollTop = Math.round((l.scrollHeight - l.clientHeight) / 2); });
    await p.waitForTimeout(300);
    t0 = await top(p);
    const half = await p.evaluate(() => Math.max(80, document.getElementById('chat-log').clientHeight / 2));
    await sample(p); await p.keyboard.press('Control+d'); await p.waitForTimeout(900);
    s = await samples(p); d = deltas(s);
    check(V('ctrl-d moves half a page'), Math.abs((await top(p)) - t0 - half) <= 3, [(await top(p)) - t0, half]);
    if (!reduced) check(V('… eased (several frames)'), d.filter(x => x > 0.5).length >= 5 && (view !== '2d' || Math.max(...d) < half * 0.6), [Math.max(...d), half]);  // (3D: a long frame in this sandbox)
    await p.keyboard.press('Control+u'); await p.waitForTimeout(900);
    check(V('ctrl-u moves back'), Math.abs((await top(p)) - t0) <= 3, [t0, await top(p)]);
    await sample(p); await p.keyboard.press('G'); await p.waitForTimeout(1200);
    s = await samples(p); d = deltas(s);
    check(V('G goes to the bottom'), await p.evaluate(() => { const l = document.getElementById('chat-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 3; }), await top(p));
    if (!reduced) check(V('… eased (several frames, none the whole way)'), d.filter(x => x > 0.5).length >= 8 && Math.max(...d) < 0.5 * (s[s.length - 1][1] - s[0][1]), [d.filter(x => x > 0.5).length, Math.max(...d)]);
    await sample(p); await p.keyboard.press('g'); await p.keyboard.press('g'); await p.waitForTimeout(1200);
    s = await samples(p); d = deltas(s);
    check(V('gg goes to the top'), (await top(p)) < 3, await top(p));
    if (!reduced) check(V('… eased'), d.filter(x => x < -0.5).length >= 8 && Math.min(...d) > 0.5 * (s[s.length - 1][1] - s[0][1]), [d.filter(x => x < -0.5).length, Math.min(...d)]);

    // ── 0.9.11 stays: i keeps the place, the thread is not pulled down by new messages while you read ──
    await p.evaluate(() => { const l = document.getElementById('chat-log'); l.scrollTop = Math.round((l.scrollHeight - l.clientHeight) / 2); });
    await p.waitForTimeout(300);
    const before = await top(p);
    await p.keyboard.press('i'); await p.waitForTimeout(300);
    check(V('i: the box takes the focus, the thread keeps its place'), (await where(p)).focus === 'chat-input' && Math.abs((await top(p)) - before) <= 2, [before, await top(p)]);
    check(V('no page errors'), errors.length === 0, errors.slice(0, 3));
    await ctx.close();
  }
} catch (e) {
  fails.push(String(e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL ' + fails.join('\nFAIL ')); process.exit(1); }
console.log('chat_vim_scroll_ui: ok');
