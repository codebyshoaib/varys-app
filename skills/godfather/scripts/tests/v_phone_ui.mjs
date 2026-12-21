import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_phone_ui.mjs — what moved over from the old phone app (/m, #197) into the interface: a risky step answered 428 asks
// for the fingerprint and goes again with it (V.api); no fingerprint given, nothing goes; #/call starts the call mode
// (/v/call.js); Settings › Phone has This computer/phone (the call, its language); a phone's first visit shows "Set up
// this phone" (notifications, the fingerprint) until it's done or put off; the service worker is registered.
//
//   node tests/v_phone_ui.mjs            PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-phone-ui-'));
const PORT = 8867, BASE = `http://localhost:${PORT}`;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main,second=${T}/second\nGODFATHER_ACCOUNT=main\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_NO_PUSH: '1' };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got)})` : ''}`); };
const py = (code) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0, ${JSON.stringify(S)}); import opq; con = opq.db()\n${code}`], { env, encoding: 'utf8' }).trim();
const status = (id) => py(`print(con.execute("SELECT status FROM tasks WHERE id=${id}").fetchone()[0])`);
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 200)); } return false; };

// a phone's fingerprint, stood in for: navigator.credentials.get answers (or refuses, when window.__noKey is set)
const FAKE_KEY = () => {
  const buf = (n) => new Uint8Array(n).fill(7).buffer;
  window.__asked = [];
  Object.defineProperty(navigator, 'credentials', { configurable: true, value: { get: async (o) => {
    window.__asked.push({ rpId: o.publicKey.rpId, allow: o.publicKey.allowCredentials.length, uv: o.publicKey.userVerification });
    if (window.__noKey) throw new DOMException('The operation either timed out or was not allowed.', 'NotAllowedError');
    return { rawId: buf(4), response: { clientDataJSON: buf(8), authenticatorData: buf(5), signature: buf(6) } };
  } } });
};
const FP = { challenge: 'AAECAw', rpId: 'localhost', timeout: 60000, allow: ['AQID'], purpose: 'approve:9' };

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `${BASE}/`, '-o', '/dev/null']); return true; }, 10000);
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await ctx.addInitScript(FAKE_KEY);
  const p = await ctx.newPage();
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));

  // ── the fingerprint: the first answer is a 428 with a challenge; the same request goes again with X-Varys-Key ──
  const sent = [];
  await p.route('**/api/act', async (route) => {
    const req = route.request();
    sent.push({ key: req.headers()['x-varys-key'] || null, body: req.postData() });
    if (sent.length === 1 || (sent.length === 3)) return route.fulfill({ status: 428, contentType: 'application/json', body: JSON.stringify({ error: 'Fingerprint needed', kinds: ['production'], fingerprint: FP }) });
    return route.continue();
  });
  await p.goto(`${BASE}/`, { waitUntil: 'load' });
  await p.waitForSelector('.row[data-key="t9"]');
  check('the service worker is registered', await until(() => p.evaluate(async () => !!(await navigator.serviceWorker.getRegistration('/')))), null);
  await p.click('.row[data-key="t9"] .btn.primary');
  await until(async () => !(await p.$('.row[data-key="t9"]')));
  check('a 428: the phone was asked for its fingerprint, with the challenge it was given',
    await p.evaluate(() => JSON.stringify(window.__asked)) === JSON.stringify([{ rpId: 'localhost', allow: 1, uv: 'required' }]), await p.evaluate(() => window.__asked));
  check('… and the same request went again, with X-Varys-Key', sent.length === 2 && !sent[0].key && sent[1].key && sent[1].body === sent[0].body, sent);
  const signed = JSON.parse(Buffer.from(sent[1].key.replace(/-/g, '+').replace(/_/g, '/'), 'base64').toString());
  check('… carrying the signed answer (id, clientDataJSON, authenticatorData, signature)', ['id', 'clientDataJSON', 'authenticatorData', 'signature'].every(k => typeof signed[k] === 'string' && signed[k]), signed);
  check('… and the step was approved', status(9) !== 'parked', status(9));

  // no fingerprint given: nothing goes again, the row stays and says why
  await p.evaluate(() => { window.__noKey = true; });
  const row = 't1';  // the production step
  const before = sent.length;
  await p.click(`.row[data-key="${row}"] .btn.primary`);
  if (!(await until(() => sent.length > before, 1500))) await p.click(`.row[data-key="${row}"] .btn.primary`);  // a wide step: the second press
  const said = async () => (await p.textContent(`.row[data-key="${row}"] .err`).catch(() => '')) || '';
  await until(async () => /No fingerprint given/.test(await said()));
  check('no fingerprint given: one request only, nothing approved', sent.length === before + 1, sent.slice(before));
  check('… and the row says so', /No fingerprint given/.test(await said()), await said());
  check('… the row stays', !!(await p.$(`.row[data-key="${row}"]`)));
  await p.unroute('**/api/act');

  // ── #/call: the call mode, from its own page ──
  await p.goto(`${BASE}/#/call`, { waitUntil: 'load' });
  await p.getByRole('button', { name: 'Start the call' }).waitFor();
  check('#/call says what a call does', /hands-free/.test(await p.textContent('#main')));
  const more = await (await p.goto(`${BASE}/#/more`, { waitUntil: 'load' }), p.waitForSelector('.morelink'), p.$$eval('.morelink', as => as.map(a => a.getAttribute('href'))));
  check('the phone\'s More lists the call', more.includes('#/call'), more);
  await p.goto(`${BASE}/#/call`, { waitUntil: 'load' });
  await p.getByRole('button', { name: 'Start the call' }).click();
  check('Start the call loads the call mode and opens the call', await until(() => p.evaluate(() => !!window.GFCall && window.GFCall.active() && !!document.querySelector('dialog.gf-call[open]'))));
  await p.evaluate(() => window.GFCall.end());
  check('… End closes it', await until(() => p.evaluate(() => !window.GFCall.active())));

  // ── Settings › Phone: this computer (the call, its language) ──
  await p.goto(`${BASE}/#/settings/phone`, { waitUntil: 'load' });
  await p.waitForSelector('.thisphone .settings-item');
  const tp = await p.textContent('.thisphone');
  check('Settings › Phone: This computer, with the call and its language', /This computer/.test(tp) && /Call Varys/.test(tp) && /Call language/.test(tp), tp);
  check('… no link to the old phone app', !(await p.$('a[href*="/m?app"]')));
  await p.click('.thisphone button:has-text("Urdu")');
  check('… Urdu is kept for this phone\'s calls', await until(() => p.evaluate(() => localStorage.getItem('gf-call-lang') === '"ur-PK"')));

  // ── a phone's first visit: Set up this phone ──
  const hello = { kind: 'remote', paired: true, name: 'Varys', push: { key: 'BAAA', on: false }, fingerprint: { on: false, can_add: true }, call: {} };
  await p.route('**/api/m/hello', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(hello) }));
  await p.goto(`${BASE}/`, { waitUntil: 'load' });
  check('a phone\'s first visit: Set up this phone on the docket', await until(async () => !!(await p.$('section.setup'))));
  const setup = await p.textContent('section.setup').catch(() => '');
  check('… notifications and the fingerprint, each with its button', /Allow notifications/.test(setup) && /Fingerprint for risky steps/.test(setup)
    && await p.$$eval('section.setup .setup-step button', bs => bs.map(b => b.textContent).join('|')) === 'Allow|Set up', setup);
  await p.click('section.setup button:has-text("Later")');
  check('… Later puts it away, for good', await until(async () => !(await p.$('section.setup'))));
  await p.reload({ waitUntil: 'load' });
  await p.waitForSelector('.row');
  await new Promise(r => setTimeout(r, 600));
  check('… and it stays away', !(await p.$('section.setup')));
  await p.evaluate(() => localStorage.removeItem('varys-setup-done'));
  hello.push.on = true; hello.fingerprint = { on: true, can_add: false };
  await p.reload({ waitUntil: 'load' });
  await p.waitForSelector('.row');
  await new Promise(r => setTimeout(r, 600));
  check('a phone already set up: no card', !(await p.$('section.setup')));
  await p.goto(`${BASE}/#/settings/phone`, { waitUntil: 'load' });
  await until(async () => /This phone/.test(await p.textContent('.thisphone')));
  const tp2 = await p.textContent('.thisphone');
  check('Settings on a phone: This phone, notifications and the fingerprint on', /This phone/.test(tp2) && /Notifications/.test(tp2) && /Fingerprint/.test(tp2), tp2);
  check('… nothing wider than the phone', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  check('no page errors', !errors.length, errors);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
if (fails.length) { console.log(`v phone ui: ${fails.length} failed\n  ` + fails.join('\n  ')); process.exit(1); }
console.log('v phone ui ok');
