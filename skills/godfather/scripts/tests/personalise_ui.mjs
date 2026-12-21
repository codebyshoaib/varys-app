import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// personalise_ui.mjs — #43 Phase 6 on a throwaway dashboard: Personalise, now Settings › Appearance (#58), shows five templates and
// your own; picking one changes the page through /theme.css (both views load it); your own theme is checked as you
// choose colours and can't be saved below 4.5:1; Varys's name, voice and the forms of address are saved to the
// settings and OPERATOR.md, and the header takes the name. Its OPERATOR.md was written by hand, so (#59) it is "own"
// in technical words: no "Who are you?" dialog, and the page's Who you are row shows Your own. SHOTS=<folder> also
// saves screenshots.
//
//   node tests/personalise_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'pers-ui-'));
const PORT = 8786;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nACCOUNTS=main=${T}/main\n`);
mkdirSync(join(T, 'godfather'));
writeFileSync(join(T, 'godfather', 'OPERATOR.md'), '# The operator: standing rules\n\n## Their rules\n- keep it short\n');
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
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
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 }, colorScheme: 'light' });
  p.setDefaultTimeout(8000);
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p.waitForTimeout(1500);
  const bg = () => p.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim());
  check('Paper by default: the page as today', (await bg()) === '#f6f5f2', await bg());
  check('the Personalise button went: Settings is the one front door (#58)', !(await p.$('#personalise-btn')));
  check('a hand-written OPERATOR.md: never asked (#59)', !(await p.evaluate(() => !!document.querySelector('#who-dlg[open]'))));
  check('… and today\'s words', (await p.textContent('#dispatch-state')) === 'Dispatch on', await p.textContent('#dispatch-state'));
  await p.click('#settings-btn');
  await p.waitForSelector('#settings-page[open] [data-row="theme"] .th-card');
  // #59's Who you are, mounted as the first row of Settings › Appearance (0.3.0)
  const WHO = '#settings-page [data-row="who"]';
  check('Who you are is the first row of Appearance', (await p.$eval('#settings-page .set-grp[data-g="appearance"] .set-row', r => r.dataset.row)) === 'who');
  const who = await p.$$eval(`${WHO} .who-card[aria-checked="true"]`, cs => cs.map(c => c.dataset.preset));
  check('Who you are: Your own, Language technical (#59)', JSON.stringify(who) === '["own"]'
    && (await p.$eval(`${WHO} .ws-seg[data-k="register"] [aria-checked="true"]`, b => b.textContent)) === 'Technical', who);
  const cards = await p.$$eval('#settings-page .th-card', cs => cs.map(c => c.dataset.themeKey));
  check('five templates and your own', JSON.stringify(cards) === JSON.stringify(['paper', 'harbour', 'saffron', 'contrast', 'dusk', 'own']), cards);
  await p.click('#settings-page .th-card[data-theme-key="harbour"]');
  check('picking a template changes the page', await until(async () => (await bg()) === '#e8eef3'), await bg());
  check('… and Settings draws it as picked', await until(() => p.$eval('#settings-page .th-card[data-theme-key="harbour"]', b => b.getAttribute('aria-pressed') === 'true')));
  // your own: checked as you go
  await p.click('#settings-page .th-card[data-theme-key="own"]');
  await p.$eval('#settings-page input[aria-label="Accent (buttons, links)"]', x => { x.value = '#9fc8ff'; x.dispatchEvent(new Event('input', { bubbles: true })); });
  const bad = await p.$eval('#settings-page [data-row="theme"]', d => ({ lines: d.querySelector('.ws-checks').innerText, save: [...d.querySelectorAll('button.primary')].find(b => b.textContent === 'Save theme').disabled }));
  check('below 4.5:1 is shown and Save stays off', /needs 4\.5 : 1/.test(bad.lines) && bad.save, bad);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'personalise-desk.png') });
  await p.$eval('#settings-page input[aria-label="Accent (buttons, links)"]', x => { x.value = '#1f5bb5'; x.dispatchEvent(new Event('input', { bubbles: true })); });
  check('fixed, it can be saved', !(await p.$eval('#settings-page [data-row="theme"]', d => [...d.querySelectorAll('button.primary')].find(b => b.textContent === 'Save theme').disabled)));
  await p.click('#settings-page button.primary:has-text("Save theme")');
  check('your own theme applies', await until(async () => (await p.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim())) === '#1f5bb5'));
  check('… and Settings draws it as picked', await until(() => p.$eval('#settings-page .th-card[data-theme-key="own"]', b => b.getAttribute('aria-pressed') === 'true')));
  // look, voice, address
  await p.fill('#settings-page input[aria-label="Name"]', 'Don');
  await p.fill('#settings-page input[aria-label="I call you"]', 'sir');
  await p.click('#settings-page .ws-seg[data-k="voice"] button:has-text("Warm")');
  check('a preview speaks as it will', /Welcome back, sir/.test(await p.textContent('#settings-page [data-row="persona"]')));
  await p.click('#settings-page [data-row="persona"] button.primary:text-is("Save")');
  const op = () => readFileSync(join(T, 'godfather', 'OPERATOR.md'), 'utf8');
  check('saved into OPERATOR.md, the rest kept', await until(() => /Call the operator: sir\. Their pronouns: they\/them\./.test(op()) && /Warm/.test(op()) && /keep it short/.test(op())), op());
  check('the header takes the name', await until(async () => (await p.textContent('header h1')) === 'Don'), await p.textContent('header h1'));
  // the lock screen (#52), mounted in Settings › Appearance (0.3.0): off by default, titles hidden; a preview of the picture;
  // what is and isn't shown; one click saves
  const LK = '#settings-page [data-row="lock"]';
  const lk = await p.$eval(`${LK} section[aria-label="Lock screen"]`, s => ({
    view: s.querySelector('.ws-seg[data-k="lock_view"] [aria-checked="true"]')?.textContent,
    titles: s.querySelector('.ws-seg[data-k="lock_titles"] [aria-checked="true"]')?.textContent,
    status: s.querySelector('.lock-status')?.textContent || '', text: s.textContent }));
  check('lock screen: off, titles hidden, by default', lk.view === 'Off' && lk.titles === 'Hidden', lk);
  check('…says what is never shown', /Never: names, Slack or chat text/.test(lk.text), lk.text.slice(0, 300));
  check('…and how it stands here (plugin, or why not)', lk.status.length > 10, lk.status);
  check('…with a preview of the picture', await until(() => p.$eval(`${LK} img.lock-preview`, i => i.complete && i.naturalWidth > 0)));
  await p.click(`${LK} .ws-seg[data-k="lock_view"] button:has-text("Ambient")`);
  const cfgText = () => readFileSync(join(T, 'config'), 'utf8');
  check('Ambient saves LOCK_VIEW=ambient', await until(() => /^LOCK_VIEW=ambient$/m.test(cfgText())), cfgText());
  await p.click(`${LK} .ws-seg[data-k="lock_titles"] button:has-text("Short")`);
  check('Short titles saves LOCK_TITLES=short', await until(() => /^LOCK_TITLES=short$/m.test(cfgText())), cfgText());
  check('…and Settings draws both as saved', await until(() => p.$eval(LK, r => r.querySelector('.ws-seg[data-k="lock_view"] [aria-checked="true"]')?.textContent === 'Ambient'
    && r.querySelector('.ws-seg[data-k="lock_titles"] [aria-checked="true"]')?.textContent.startsWith('Short'))));
  check('…listed in Recent changes', await until(async () => /lock/i.test(await p.textContent('#settings-page #set-g-changes'))), await p.textContent('#settings-page #set-g-changes'));
  if (SHOTS) await p.$eval(`${LK} section[aria-label="Lock screen"]`, s => s.scrollIntoView());
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'personalise-lock.png') });
  const d = await browser.newPage({ viewport: { width: 1440, height: 1000 }, colorScheme: 'light' });
  d.on('pageerror', e => errors.push('3d: ' + e));
  await d.goto(`http://localhost:${PORT}/3d`, { waitUntil: 'domcontentloaded', timeout: 60000 }); await d.waitForTimeout(1500);
  check('the 3D view loads the same theme file', (await d.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim())) === '#1f5bb5');
  await d.close();
  await p.setViewportSize({ width: 375, height: 812 }); await p.waitForTimeout(400);
  const over = await p.evaluate(() => { const x = document.getElementById('settings-page'); return [x.scrollWidth - x.clientWidth, document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth]; });
  check('phone: the page fits', over[0] <= 1 && over[1] <= 1, over);
  if (SHOTS) await p.screenshot({ path: join(SHOTS, 'personalise-phone.png') });
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log('personalise ui FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('personalise ui ok (five templates and your own via /theme.css in both views; contrast checked as you go; name, voice and address into OPERATOR.md; header; phone)');
