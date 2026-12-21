import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// local_page_ui.mjs — #134: a page of the task (q page) opens here, inside the task pane, served by the dashboard and
// sandboxed. The page's own scripts run, but in an opaque origin: it can't read the dashboard (its token, its DOM) or
// /api/state, and it can't post an action. Only files inside the task's page folder are served; an HTML page carries
// the CSP sandbox header even when opened in a tab. A Markdown page is drawn in the pane. "share on claude.ai…" queues
// it for the publisher (q artifact). The Made card says "opens here".
//
//   node tests/local_page_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'local-page-ui-'));
const PORT = 8823;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
const q = (args, task) => execFileSync('python3', [join(S, 'q'), ...args], { env: task ? { ...env, OPQ_ROLE: 'worker', OPQ_TASK: String(task) } : env, encoding: 'utf8' });
const sql = (s) => execFileSync('python3', ['-c', `import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); print(*[" | ".join(map(str, r)) for r in c.execute(${JSON.stringify(s)})], sep="\\n")`], { env, encoding: 'utf8' }).trim();
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };

// a page that tries everything it shouldn't, and reports to its parent what worked
const PROBE = `<!doctype html><title>Probe page</title><h1 id=h>Probe</h1><script>
const out = { ran: true };
const tryit = async (k, fn) => { try { out[k] = await fn(); } catch (e) { out[k] = 'blocked: ' + (e && e.name); } };
(async () => {
  await tryit('origin', () => String(self.origin));
  await tryit('cookie', () => document.cookie);
  await tryit('parentDom', () => parent.document.querySelector('meta[name=gf-token]').content);
  await tryit('state', async () => { const r = await fetch('/api/state'); return 'read ' + (await r.text()).length; });
  await tryit('home', async () => { const r = await fetch('/'); const t = await r.text(); return /gf-token" content="[^"]+"/.test(t) ? 'TOKEN LEAKED' : 'read'; });
  await tryit('act', async () => { const r = await fetch('/api/act', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'drop', id: '1' }) }); return 'status ' + r.status; });
  await tryit('storage', () => { localStorage.setItem('x', '1'); return 'wrote'; });
  parent.postMessage({ probe: out }, '*');
})();
</script>`;
q(['add', 'Pages here', '--go']);
const src = join(T, 'probe'); mkdirSync(src);
writeFileSync(join(src, 'index.html'), PROBE);
writeFileSync(join(src, 'pic.png'), Buffer.from('89504e470d0a1a0a', 'hex'));
q(['page', src, '--title', 'Probe page'], 1);
writeFileSync(join(T, 'review.md'), '# Review notes\n\n- one finding\n- two findings\n');
q(['page', join(T, 'review.md'), '--title', 'Review notes'], 1);
q(['step', 'Drew the probe', '--why', 'to test the sandbox', '--doc', 'page:probe-page'], 1);
writeFileSync(join(T, 'work', '1', 'pages', 'secret.txt'), 'outside the page');
// a plan too, so the pane has a PLAN card next to the pages (21 Nov: in the 2D view its badge took the 2D scene's
// ".plan" board rule, an invisible 1000 × 640 box over the pane that swallowed the clicks on the pages)
execFileSync('python3', ['-c', `import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); c.execute("update tasks set plan_summary='What: probe the pages\\nWhy: a test' where id=1"); c.commit()`]);

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
const get = (path) => { try { return execFileSync('curl', ['-s', '-D', '-', '-o', '/dev/null', '--path-as-is', `http://localhost:${PORT}${path}`], { encoding: 'utf8' }); } catch (e) { return String(e.stdout || ''); } };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/task/1`, '-o', '/dev/null']); return true; }, 10000);
  // the server: only the task's own page files, an HTML one sandboxed
  const html = get('/pages/1/probe-page/index.html');
  check('an HTML page is served with the CSP sandbox, no same-origin', /^HTTP\/1\.\d 200/.test(html) && /content-security-policy: sandbox allow-scripts/i.test(html)
    && !/allow-same-origin/i.test(html) && /connect-src 'none'/i.test(html), html);
  const png = get('/pages/1/probe-page/pic.png');
  check('a picture is served as one, not sandboxed', /200/.test(png.split('\n')[0]) && /content-type: image\/png/i.test(png) && /nosniff/i.test(png), png);
  for (const bad of ['/pages/1/probe-page/../secret.txt', '/pages/1/probe-page/%2e%2e/secret.txt', '/pages/1/probe-page/..%2fsecret.txt',
    '/pages/2/probe-page/index.html', '/pages/1/nope/index.html', '/pages/1/probe-page/', '/pages/1/../../q.db']) {
    check(`nothing outside the page is served: ${bad}`, !/^HTTP\/1\.\d 200/.test(get(bad)), get(bad).split('\n')[0]);
  }
  browser = await chromium.launch();
  for (const [view, path] of [['classic', '/text'], ['2d', '/2d'], ['3d', '/3d']]) {  // 3d last: it shares the page
    const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    p.on('dialog', d => d.accept());
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(1500);
    await p.evaluate(() => { window.__probe = null; addEventListener('message', (e) => { if (e.data && e.data.probe) window.__probe = e.data.probe; }); });
    await p.evaluate(() => openTask(1)); await p.waitForTimeout(600);
    const made = await p.evaluate(() => [...document.querySelectorAll('dialog.task-pane[open] .tp-card[data-page]')].map(c => c.textContent));
    check(`${view}: the pages are under Made, "opens here"`, made.length === 2 && made.every(x => /opens here/.test(x)), made);
    const badge = await p.evaluate(() => { const k = document.querySelector('dialog.task-pane[open] .tp-card .k.plan'); const r = k && k.getBoundingClientRect(); return r && [Math.round(r.width), Math.round(r.height)]; });
    check(`${view}: the PLAN card's badge stays a badge (no scene rule makes it a box over the pane)`, badge && badge[0] < 80 && badge[1] < 40, badge);
    const onTop = await p.evaluate(() => { const c = document.querySelector('dialog.task-pane[open] .tp-card[data-page="probe-page"]'); const r = c.getBoundingClientRect();
      const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!e && c.contains(e); });
    check(`${view}: nothing lies over the page's card: a click reaches it`, onTop, onTop);
    await p.click('dialog.task-pane[open] .tp-card[data-page="probe-page"]');
    await until(() => p.evaluate(() => !!window.__probe), 6000);
    const probe = await p.evaluate(() => window.__probe);
    const frame = await p.evaluate(() => { const f = document.querySelector('dialog.task-pane[open] .cd-page iframe'); return f && { sandbox: f.getAttribute('sandbox'), src: f.getAttribute('src') }; });
    check(`${view}: it opens in the pane, in a sandboxed frame`, frame && frame.sandbox === 'allow-scripts allow-popups allow-popups-to-escape-sandbox' && frame.src === '/pages/1/probe-page/index.html', frame);
    check(`${view}: the page's own script runs`, probe && probe.ran, probe);
    check(`${view}: … in an opaque origin`, probe && probe.origin === 'null', probe);
    check(`${view}: … it can't read the dashboard's token`, probe && /^blocked/.test(probe.parentDom), probe);
    check(`${view}: … nor /api/state`, probe && /^blocked/.test(probe.state), probe);
    check(`${view}: … nor the dashboard's page`, probe && /^blocked/.test(probe.home), probe);
    check(`${view}: … nor post an action`, probe && !/status 200/.test(probe.act), probe);
    check(`${view}: … nor use the dashboard's storage`, probe && /^blocked/.test(probe.storage), probe);
    const ev = sql("select status, (select count(*) from events where task_id=1 and kind in ('dashboard','dropped')) from tasks where id=1");
    check(`${view}: nothing acted on task 1`, ev === 'ready | 0', ev);
    const bar = await p.evaluate(() => { const b = document.querySelector('dialog.task-pane[open] .cd-page .bar'); return b && [...b.querySelectorAll('a, button')].map(x => x.textContent + '|' + (x.getAttribute('href') || '')); });
    check(`${view}: its bar has open in a tab and share on claude.ai…`, bar && bar.includes('open in a tab ↗|/pages/1/probe-page/index.html') && bar.some(x => /^share on claude\.ai…/.test(x)), bar);
    await p.click('dialog.task-pane[open] .cd-page .bar button:has-text("close")'); await p.waitForTimeout(300);
    // the timeline line's link opens the page too
    await p.evaluate(() => { const a = [...document.querySelectorAll('dialog.task-pane[open] .tp-hist a.tl-doc')].find(x => x.textContent === 'Probe page'); a && a.click(); });
    await p.waitForTimeout(400);
    check(`${view}: a step's page:<name> link opens it here`, await p.evaluate(() => !!document.querySelector('dialog.task-pane[open] .cd-page[data-page="probe-page"]')));
    await p.click('dialog.task-pane[open] .tp-card[data-page="review-notes"]'); await p.waitForTimeout(600);
    const mdv = await p.evaluate(() => { const b = document.querySelector('dialog.task-pane[open] .cd-page[data-page="review-notes"]'); return b && { frame: !!b.querySelector('iframe'), h: (b.querySelector('.md h3') || {}).textContent, li: b.querySelectorAll('.md li').length }; });
    check(`${view}: a Markdown page is drawn in the pane, not framed`, mdv && !mdv.frame && mdv.h === 'Review notes' && mdv.li === 2, mdv);
    if (view === '3d') {  // last: "share on claude.ai…" queues it for the publisher
      await p.click('dialog.task-pane[open] .tp-card[data-page="probe-page"]'); await p.waitForTimeout(500);
      await p.click('dialog.task-pane[open] .cd-page .bar button:has-text("share on claude.ai")'); await p.waitForTimeout(900);
      const a = sql('select task_id, title, status, path from artifacts');
      check('3d: share on claude.ai… queues it with q artifact', /^1 \| Probe page \| pending \| .*\/work\/1\/pages\/probe-page\/index\.html$/.test(a), a);
    }
    check(`${view}: no page errors`, !errors.length, errors);
    await p.close();
  }
} catch (e) {
  fails.push('crashed: ' + (e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('FAIL local_page_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('local_page_ui: ok');
