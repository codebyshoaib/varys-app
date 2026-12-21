import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_brand_ui.mjs — varys-kc6.10: no page says Godfather. Every page of the interface, desk and phone, light and dark:
// its visible text, its title, and what a screen reader or a hover shows (alt, aria-label, title, placeholder). With
// tests/unit/test_brand.py (file names, the words in the repo, the manifest and the service worker).
//
//   node tests/v_brand_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-brand-ui-'));
const PORT = 8868, BASE = `http://localhost:${PORT}`;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_NO_PUSH: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const until = async (fn, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };
const ROUTES = ['', 'chat', 'tasks', 'task/1', 'task/1/log', 'task/10/report', 'lists', 'people', 'people/docs', 'stats', 'stats/week',
  'settings/accounts', 'settings/schedule', 'settings/gate', 'settings/workspaces', 'settings/phone', 'settings/appearance', 'settings/pause',
  'home', 'home/pins', 'call', 'more'];
const SANDBOX = process.env.SANDBOX || '';
const fails = [];
const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `${BASE}/api/health`, '-o', '/dev/null']); return true; });
  browser = await chromium.launch();
  for (const [label, vp, theme] of [['desk', { width: 1440, height: 1000 }, 'dark'], ['phone', { width: 390, height: 844 }, 'light']]) {
    const p = await browser.newPage({ viewport: vp, isMobile: label === 'phone' });
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    await p.goto(`${BASE}/?theme=${theme}#/`, { waitUntil: 'load' });
    await p.waitForSelector('.row, .cleared');
    for (const r of ROUTES) {
      await p.evaluate(r => { location.hash = '#/' + r; }, r);
      await p.waitForTimeout(900);
      const seen = await p.evaluate(() => {
        const attrs = [...document.querySelectorAll('[alt],[aria-label],[title],[placeholder]')]
          .flatMap(el => ['alt', 'aria-label', 'title', 'placeholder'].map(a => el.getAttribute(a)).filter(Boolean));
        return { text: document.body.innerText, title: document.title, attrs: attrs.join(' | ') };
      });
      for (const [what, raw] of Object.entries(seen)) {
        const s = SANDBOX ? raw.split(SANDBOX).join('<sandbox>') : raw;  // the test's own folder, which no person sees
        const m = s.match(/.{0,30}godfather.{0,30}/i);
        if (m) fails.push(`${label} #/${r}: its ${what} says "${m[0]}"`);
      }
    }
    if (errors.length) fails.push(`${label}: page errors ${errors.join('; ')}`);
    await p.close();
  }
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log(`v brand ui: ${fails.length} failed\n  ` + fails.join('\n  ')); process.exit(1); }
console.log(`v brand ui ok (${ROUTES.length} pages, desk and phone)`);
