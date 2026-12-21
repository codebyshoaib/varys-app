import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// settings_compact_ui.mjs — #134: Settings with fewer words, in both views. A row is one line: its label, its control,
// a tag such as "new sessions", and an (i) that opens its help, keys, default and last change. Rows at their default
// that nobody changed in 30 days (and the read-only ones) fold under More, named in its summary; Find still finds them
// and opens More, and clearing Find folds it back. A folded row still saves. A row changed lately stays in view.
// The words in view per group are a fraction of before.
//
//   node tests/settings_compact_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'settings-compact-ui-'));
const PORT = 8824;
const CFG = join(T, 'config');
writeFileSync(CFG, `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: CFG, OPQ_DATA: T, OPQ_NO_KICK: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
// one change a while ago (still off its default) and one today: both stay in view
execFileSync('python3', [join(S, 'q'), 'settings', 'BACKOFFICE_IDLE_MIN=25'], { env });
execFileSync('python3', ['-c', `import sqlite3; c=sqlite3.connect(${JSON.stringify(env.OPQ_DB)}); c.execute("update events set at=at-40*86400 where kind='settings'"); c.commit()`], { env });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };
const words = (s) => String(s || '').trim().split(/\s+/).filter(Boolean).length;
const cfg = () => readFileSync(CFG, 'utf8');

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  for (const [view, path] of [['classic', '/text'], ['3d', '/3d']]) {
    const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForTimeout(1500);
    await p.click('#settings-btn'); await p.waitForSelector('#settings-page[open] .set-row');
    const grp = (g) => p.evaluate((g) => {
      const sec = document.querySelector('#set-g-' + g), more = sec.querySelector('.set-more');
      const vis = (el) => !!el && el.checkVisibility();  // (a closed <details> keeps its rows' boxes in Chrome)
      const rows = [...sec.querySelectorAll('.set-row')].map(r => ({ id: r.dataset.row, shown: vis(r), folded: !!r.closest('.set-more'),
        help: vis(r.querySelector('.help')), keys: vis(r.querySelector('.keys')), tag: (r.querySelector('.set-tag') || {}).textContent || '',
        i: !!r.querySelector('button.set-i') }));
      return { rows, more: more ? { open: more.open, sum: more.querySelector('summary').textContent } : null, text: sec.innerText };
    }, g);
    const qu = await grp('queue');
    const shown = qu.rows.filter(r => r.shown).map(r => r.id), folded = qu.rows.filter(r => r.folded).map(r => r.id);
    check(`${view}: Queue shows the models, Slack replies and what was changed`, ['planner_model', 'worker_model', 'godfather_model', 'slack_check', 'backoffice'].every(x => shown.includes(x)), shown);
    // (the classic pass saves Idle worker, so in the 3D pass it is in view)
    check(`${view}: … the rest fold under More`, ['publisher', ...(view === 'classic' ? ['idle'] : []), 'max_hours', 'tracker', 'slack_watch'].every(x => folded.includes(x))
      && !folded.includes('backoffice') && (view === 'classic' || !folded.includes('idle')), folded);
    check(`${view}: More names what it holds`, qu.more && !qu.more.open && /More · \d+ at their default and untouched in 30 days: .*Publisher/.test(qu.more.sum), qu.more);
    check(`${view}: one line a row: no help or keys in view, an (i) on each`, qu.rows.filter(r => r.shown).every(r => !r.help && !r.keys && r.i), qu.rows.filter(r => r.shown));
    check(`${view}: "new sessions only" is a tag`, qu.rows.find(r => r.id === 'planner_model').tag === 'new sessions' && qu.rows.find(r => r.id === 'godfather_model').tag === 'next start', qu.rows.slice(0, 3));
    check(`${view}: Queue in view is a few dozen words, not 300`, words(qu.text) < 140, [words(qu.text), qu.text]);
    for (const g of ['machine', 'schedule']) {
      const x = await grp(g);
      check(`${view}: ${g} in view is short`, words(x.text) < (g === 'machine' ? 230 : 150), [words(x.text), x.text.slice(0, 300)]);
    }
    // the (i)
    await p.click('#settings-page [data-row="worker_model"] button.set-i');
    const exp = await p.evaluate(() => { const r = document.querySelector('#settings-page [data-row="worker_model"]'), e = r.querySelector('.set-iexp');
      return { open: !e.hidden, text: e.innerText, exp: r.querySelector('button.set-i').getAttribute('aria-expanded') }; });
    check(`${view}: (i) opens the help, the key, the default, the note and the last change`, exp.open && exp.exp === 'true' && /Carries out approved plans/.test(exp.text)
      && /WORKER_MODEL/.test(exp.text) && /default opus/.test(exp.text) && /New sessions only/.test(exp.text) && /Not changed here yet/.test(exp.text), exp);
    await p.click('#settings-page [data-row="worker_model"] button.set-i');
    check(`${view}: … and closes it`, await p.evaluate(() => document.querySelector('#settings-page [data-row="worker_model"] .set-iexp').hidden));
    const bo = await p.evaluate(() => { const r = document.querySelector('#settings-page [data-row="backoffice"]'); r.querySelector('button.set-i').click(); return r.querySelector('.set-iexp').innerText; });
    check(`${view}: a row changed 40 days ago stays in view and says when`, /Last changed .+ \d\d:\d\d by you/.test(bo), bo);
    // Find opens More; clearing folds it back
    const [word, row] = view === 'classic' ? ['nudge', 'idle'] : ['MAX_HOURS', 'max_hours'];
    await p.fill('#settings-page .set-find', word); await p.waitForTimeout(250);
    const f = await grp('queue');
    check(`${view}: Find finds a folded row and opens More`, f.more.open && f.rows.find(r => r.id === row).shown && f.rows.filter(r => r.shown).length === 1, f.rows.filter(r => r.shown));
    await p.fill('#settings-page .set-find', ''); await p.waitForTimeout(250);
    const g2 = await grp('queue');
    check(`${view}: cleared, More folds again`, !g2.more.open && !g2.rows.find(r => r.id === row).shown, g2.more);
    // a folded row still saves
    if (view === 'classic') {
      await p.click('#set-g-queue .set-more > summary'); await p.waitForTimeout(150);
      await p.fill('#settings-page input[data-key="IDLE_NUDGE_MIN"]', '17');
      await p.click('#settings-page .set-save');
      check('classic: a row under More saves', await until(() => /^IDLE_NUDGE_MIN=17$/m.test(cfg())), cfg());
      check('classic: … with its audit line', await until(async () => /Queue · Idle worker nudge after 15 → 17/.test(await p.textContent('#settings-page #set-g-changes'))));
      check('classic: … and now it stays in view', await until(() => p.evaluate(() => { const r = document.querySelector('#settings-page [data-row="idle"]'); return r && !r.closest('.set-more'); })));
    } else {
      check('3d: what the classic view changed is in view here', await p.evaluate(() => { const r = document.querySelector('#settings-page [data-row="idle"]'); return r && !r.closest('.set-more'); }));
    }
    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(300);
    const o = await p.evaluate(() => { const c = document.querySelector('#settings-page .set-content'); return [c.scrollWidth - c.clientWidth, document.documentElement.scrollWidth - innerWidth]; });
    check(`${view} 390: no sideways scroll`, o.every(x => x <= 1), o);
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
if (fails.length) { console.log('FAIL settings_compact_ui:\n  ' + fails.join('\n  ')); process.exit(1); }
console.log('settings_compact_ui: ok');
