import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// monitors_backoffice_ui.mjs — #389 on a throwaway dashboard: a monitor made back office (visible no) is nowhere the operator
// looks except Settings › Your monitors. One shown inbox with a new item, one back-office inbox with two, one back-office
// number that is red: the scene's console has one lamp (3D and 2D), the text view's header counts one monitor and one new item,
// Home shows the shown one's block and tile and names nothing of the others (not their name, not their words), the phone's
// chip says "1 new · 1 monitor"; Settings lists all of them, the back-office ones greyed with a "back office" pill and the
// shown one without.
//
//   node tests/monitors_backoffice_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'mon-bo-ui-'));
const PORT = 8847;
mkdirSync(join(T, 'main'));
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nMONITOR_ENV=${T}/monitors.env\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
execFileSync('python3', [join(S, 'tests', 'scene_sample.py')], { env, encoding: 'utf8' });
execFileSync('python3', ['-c', `
import sys, time
sys.path.insert(0, ${JSON.stringify(S)})
import opq, opq_monitor as mon
con = opq.db()
now = time.time()
def on(m): return mon.set_status(con, m["id"], "on")
a = on(mon.add(con, "Shown reports", "command", "x", kind="inbox", group="Reports", when="every 15m"))
b = on(mon.add(con, "Hidden bug DMs", "command", "x", kind="inbox", group="Slack", when="every 15m", visible="no"))
c = on(mon.add(con, "Hidden error count", "command", "x", group="Slack", when="every 15m", visible="no", rule={"red_above": 10, "confirm": 1}))
for mid, key, text in ((a["id"], "a1", "SHOWNWORDS one"), (b["id"], "b1", "SECRETWORDS one"), (b["id"], "b2", "SECRETWORDS two")):
    con.execute("INSERT INTO monitor_items(monitor_id, key, at, found_at, text) VALUES (?,?,?,?,?)", (mid, key, now - 60, now - 60, text))
con.execute("UPDATE monitors SET last_at=?, last_value=50, last_state='very high', last_level='red', red_since=? WHERE id=?", (now - 30, now - 600, c["id"]))
con.commit()
`], { env, encoding: 'utf8' });

const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); else console.log('ok  ', name); };
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/api/state`, '-o', '/dev/null']); return true; }, 15000);
  browser = await chromium.launch();
  const errors = [];
  const page = async (path, w = 1280, h = 900) => {
    const p = await browser.newPage({ viewport: { width: w, height: h }, colorScheme: 'light' });
    p.setDefaultTimeout(8000);
    p.on('pageerror', e => errors.push(`${path} ${w}: ${e}`));
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await p.waitForTimeout(1800);
    return p;
  };
  const body = (p) => p.evaluate(() => document.body.innerText);

  // the scene: one lamp, in 3D and in 2D
  const p3 = await page('/3d');
  const l3 = await p3.$$eval('.con3 .ml[data-mon]', es => es.map(e => e.dataset.mon + ':' + e.querySelector('.ld').textContent));
  check('3D console: one lamp, the shown inbox, with its 1 new', l3.length === 1 && l3[0].endsWith(':1'), l3);
  check('3D: nothing of the back-office ones on the page', !/Hidden|SECRETWORDS/.test(await body(p3)));
  const p2 = await page('/2d');
  const l2 = await p2.$$eval('.con2 .ml[data-mon]', es => es.map(e => e.dataset.mon));
  check('2D console: one lamp', l2.length === 1, l2);

  // the text view: its header, Home
  const tx = await page('/text');
  const head = await tx.$eval('#mon-line', e => e.textContent);
  check('text view header: 1 monitor, 1 new, nothing red', /^1 monitor/.test(head) && /1 new/.test(head) && !/red/.test(head), head);
  await tx.click('#home-btn');
  await tx.waitForSelector('#home-host:not([hidden]) *');
  await tx.waitForTimeout(800);
  const home = await tx.$eval('#home-host', e => e.innerText);
  check('Home: the shown monitor and its item', /Shown reports/.test(home) && /SHOWNWORDS/.test(home), home.slice(0, 300));
  check('Home: not a word of the back-office ones (name, items, red card)', !/Hidden|SECRETWORDS|very high/.test(home), home.slice(0, 600));
  check('Home tab: no red badge for the back-office red number', (await tx.$eval('#home-red', e => e.textContent)) === '');
  check('the whole text view says nothing of them either', !/Hidden bug|SECRETWORDS|Hidden error/.test(await body(tx)));

  // the phone: the chip
  const ph = await page('/m', 390, 800);
  const chip = await ph.evaluate(() => { const e = document.querySelector('#m-newchip:not([hidden])'); return e ? e.textContent.trim() : null; });
  check('the phone\'s chip: 1 new · 1 monitor', chip && /^1 new · 1 monitor$/.test(chip), chip);

  // Settings: all of them, the back-office ones greyed and marked
  await tx.click('#settings-btn');
  await tx.waitForSelector('#settings-page[open] .set-row');
  await tx.waitForSelector('[data-row="monitor_list"] [data-mon]');
  const rows = await tx.$$eval('[data-row="monitor_list"] [data-mon]', es => es.map(e => ({ cls: e.className, text: e.innerText, pill: [...e.querySelectorAll('.set-pill')].map(x => x.textContent) })));
  check('Settings › Your monitors: three rows', rows.length === 3, rows);
  const bo = rows.filter(r => r.pill.includes('back office'));
  check('… the two back-office ones greyed and marked, saying Varys only', bo.length === 2 && bo.every(r => /(^| )bo( |$)/.test(r.cls) && /Varys only/.test(r.text)), rows);
  const shown = rows.find(r => /Shown reports/.test(r.text));
  check('… the shown one plain, on Home', shown && !shown.pill.includes('back office') && !/bo/.test(shown.cls) && /on Home/.test(shown.text), shown);
  check('… the new counts (shown 1, hidden inbox 2)', rows.some(r => /Hidden bug DMs/.test(r.text) && /2 new/.test(r.text)) && /1 new/.test(shown.text), rows.map(r => r.text));
  check('no page errors', errors.length === 0, errors);
} catch (e) {
  fails.push('crashed: ' + (e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.kill();
}
if (fails.length) { console.log('FAIL\n' + fails.join('\n')); process.exit(1); }
console.log('all ok');
