import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// limits_ui.mjs — #43 Phase 2 on a throwaway dashboard: the Limits panel's editor (an account's caps per window, its
// sessions here and away, its colour), checked as you type (whole numbers 1–100, pause above no new work, the first
// account's last 10% unless the reserve is off, sessions 0–8 with away at least here), saved to the settings file with
// an audit line in the panel; account colours in both views; the editor fits a phone.
// SHOTS=<folder> also saves screenshots.
//
//   node tests/limits_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'limits-ui-'));
const PORT = 8790;
const CFG = join(T, 'config');
writeFileSync(CFG, `# mine\nUI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second,third=${T}/third\nLAUNCH_CAP=main=85,second=95\nHARD_CAP=main=90,second=98\n`
  + 'TARGET_PRESENT=main=1,second=2\nTARGET_AWAY=main=2,second=4\n');
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: CFG, OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const caps = (name) => JSON.parse(execFileSync('python3', ['-c', `import sys,json; sys.path.insert(0, ${JSON.stringify(S)}); import opq; print(json.dumps([x for x in opq.limits() if x['name']==${JSON.stringify(name)}][0]))`], { env, encoding: 'utf8' }));
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 300)})` : ''}`); };
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p.waitForTimeout(2000);
  const edits = await p.$$eval('#limits .acct .lim-edit', bs => bs.map(b => b.closest('.acct').dataset.acct));
  check('each account has Edit', JSON.stringify(edits) === '["main","second","third"]', edits);

  // second: a week pause under its no-new-work is refused as you type
  await p.click('#limits .acct[data-acct="second"] .lim-edit');
  const ed = '#limits .lim-ed[data-acct="second"]';
  const val = async (f) => p.$eval(`${ed} input[data-f="${f}"]`, x => x.value);
  check('the editor shows the caps', (await val('five_hour.launch')) === '95' && (await val('five_hour.hard')) === '98' && (await val('present')) === '2', [await val('five_hour.launch'), await val('five_hour.hard')]);
  await p.fill(`${ed} input[data-f="seven_day.launch"]`, '90');
  await p.fill(`${ed} input[data-f="seven_day.hard"]`, '88');
  const err1 = await p.$eval(ed, e => ({ msg: e.querySelector('.lim-err').textContent, save: e.querySelector('button.primary').disabled, bad: [...e.querySelectorAll('input.err')].map(x => x.dataset.f) }));
  check('pause under no new work is refused, with the reason', /Week: "pause running work" has to be above "no new work" \(90%\)/.test(err1.msg) && err1.save && err1.bad.includes('seven_day.hard'), err1);
  await p.fill(`${ed} input[data-f="seven_day.hard"]`, '101');
  check('a cap over 100 is refused', /1 to 100/.test(await p.$eval(`${ed} .lim-err`, e => e.textContent)));
  await p.fill(`${ed} input[data-f="seven_day.hard"]`, '95');
  await p.fill(`${ed} input[data-f="present"]`, '3');
  await p.fill(`${ed} input[data-f="away"]`, '2');
  check('fewer sessions away than here is refused', /can't be fewer/.test(await p.$eval(`${ed} .lim-err`, e => e.textContent)));
  await p.fill(`${ed} input[data-f="away"]`, '4');
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'limits-desk-editing.png') });
  check('a good edit can be saved', !(await p.$eval(`${ed} button.primary`, b => b.disabled)));
  await p.click(`${ed} button.primary`);
  check('Save writes the settings file', await until(() => { const c = caps('second'); return c.seven_day.launch === 90 && c.seven_day.hard === 95 && c.present === 3; }), caps('second'));
  const cfg = readFileSync(CFG, 'utf8');
  check('… keeping its own lines', cfg.startsWith('# mine\n') && /HARD_CAP=main=90,second=98/.test(cfg), cfg);
  check('the panel lists the change', await until(async () => /you: second · week no new work 95% → 90%/.test(await p.$eval('#limits .lim-audit', e => e.innerText))),
    await p.$eval('#limits', e => e.innerText).catch(() => ''));
  check('the editor closes', !(await p.$(ed)));

  // main: its last 10% is the operator's unless the reserve is off
  await p.click('#limits .acct[data-acct="main"] .lim-edit');
  const em = '#limits .lim-ed[data-acct="main"]';
  await p.fill(`${em} input[data-f="five_hour.launch"]`, '92');
  await p.fill(`${em} input[data-f="five_hour.hard"]`, '95');
  check("main's reserve: no new work over 90 is refused", /last 10% is yours and Varys's/.test(await p.$eval(`${em} .lim-err`, e => e.textContent)) && await p.$eval(`${em} button.primary`, b => b.disabled));
  await p.click(`${em} input[type=checkbox]`);
  check('… allowed with the reserve off', (await p.$eval(`${em} .lim-err`, e => e.textContent)) === '' && !(await p.$eval(`${em} button.primary`, b => b.disabled)));
  await p.click(`${em} button.primary`);
  check('… saved, reserve off', await until(() => { const c = caps('main'); return c.five_hour.launch === 92 && c.reserve === false; }), caps('main'));

  // a third account's colour
  await p.waitForTimeout(600);
  await p.click('#limits .acct[data-acct="third"] .lim-edit');
  await p.$eval('#limits .lim-ed[data-acct="third"] input[type=color]', x => { x.value = '#b0447a'; x.dispatchEvent(new Event('input', { bubbles: true })); });
  await p.click('#limits .lim-ed[data-acct="third"] button.primary');
  check('a colour is saved', await until(() => caps('third').colour === '#b0447a'), caps('third'));
  check('… and the page wears it', await until(async () => (await p.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--a-third').trim())) === '#b0447a'));
  const swatch = await p.$eval('#limits .acct[data-acct="third"]', e => getComputedStyle(e).getPropertyValue('--acct').trim());
  check('… on its Limits row', /a-third|#b0447a/.test(swatch), swatch);

  // the 3D view takes the same colours
  const d = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  d.on('pageerror', e => errors.push('3d: ' + e));
  await d.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await d.waitForTimeout(2500);
  check('3d: the account colour too', (await d.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--a-third').trim())) === '#b0447a');
  await d.close();

  // on a phone
  await p.setViewportSize({ width: 375, height: 812 }); await p.waitForTimeout(400);
  await p.click('#limits .acct[data-acct="second"] .lim-edit');
  await p.$eval('#limits', e => e.scrollIntoView());
  const over = await p.evaluate(() => { const sc = document.scrollingElement; return sc.scrollWidth - sc.clientWidth; });
  check('phone: the editor fits', over <= 1, over);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'limits-phone-editing.png') });
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('limits ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('limits ui ok (editor per account, checked as you type, saved with an audit line, the reserve switch, colours in both views, phone)');
