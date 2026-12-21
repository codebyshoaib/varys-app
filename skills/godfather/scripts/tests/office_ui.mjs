import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// office_ui.mjs — #62 on a throwaway dashboard (PRESET=engineer): what the back office did shows in the chat as one
// folded row, never as a turn of the conversation. With a fixed conversation (the /api/chat reply is stubbed, so it
// runs the same on any day) and three back-office rows that fall inside a Varys turn, in both views:
//   1. they fold into one "Back office · handled quietly: 2 Slack checks, 1 review" row, closed, after that turn and
//      before the operator's next message; the turn they fell in stays whole (its steps and its "Also:" line);
//   2. it opens to show each row with its time and what was done, and closes again;
//   3. it has its own colour, not the timer's;
//   4. at 390 px (a phone) nothing scrolls sideways;
// and Settings shows the Quiet chat and Back office rows. SHOTS=<folder> also saves screenshots.
//
//   node tests/office_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'office-ui-'));
const PORT = 8783;
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nPRESET=engineer\n`);
mkdirSync(join(T, 'main'));
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1' };
for (const k of ['OPQ_ROLE', 'OPQ_TASK', 'OPQ_SESSION', 'OPQ_UNATTENDED']) delete env[k];
const fails = [];
const check = (name, ok, got) => { if (!ok) fails.push(`${name}${got !== undefined ? ` (got ${JSON.stringify(got).slice(0, 400)})` : ''}`); };
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 150)); } return false; };
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const day = new Date(); day.setHours(0, 0, 0, 0);
const at = (h, m, s = 0) => new Date(day.getTime() + ((h * 60 + m) * 60 + s) * 1000).toISOString();
const lines = [
  { id: 'y1', role: 'you', text: 'can the north schools keep the same number but reach our new bot?', at: at(11, 39) },
  { id: 'g1', role: 'godfather', text: 'Possible, but not cheap. The only way is a relay: the main bot forwards north messages to the new one.', at: at(11, 40) },
  { id: 'y2', role: 'you', text: 'what would the relay cost each month?', at: at(11, 42) },
  { id: 't2', role: 'tool', text: 'Bash: q show 61', at: at(11, 42, 10) },
  { id: 'g2', role: 'godfather', text: "About two days to build and one more bot to keep alive.\n\nAlso: #46's quiz fix is live and checked.", at: at(11, 43) },
  { id: 'y3', role: 'you', text: 'ok move them then', at: at(11, 50) },
  { id: 'g3', role: 'godfather', text: 'NEWEST: noted on #61, option A.', at: at(11, 50, 30) },
];
const office = [  // all three fall inside the 11:42 turn: they wait for its end
  { id: 'bo-1', at: at(11, 42, 20), text: 'Reviewed #46 Quiz start errors: checked, marked done', what: 'review', task: 46 },
  { id: 'bo-2', at: at(11, 42, 30), text: 'Slack: nothing new from Sam (#37 Pricing test)', what: 'slack-watch', task: 37 },
  { id: 'bo-3', at: at(11, 42, 40), text: 'Slack: nothing new from Lee (#45 Vendor contract)', what: 'slack-watch', task: 45 },
];
const chat = { state: 'idle', context: { pct: 10 }, lines, office, outbox: [], shutdown: false };

const srv = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
let browser;
const errors = [];
try {
  const up = await until(async () => (await fetch(`http://localhost:${PORT}/api/state`)).ok, 20000);
  check('the throwaway dashboard came up', up);
  browser = await chromium.launch();
  for (const [path, width] of [['/text', 1440], ['/3d', 1440], ['/text', 390]]) {
    const name = `${path === '/text' ? 'classic' : '3d'} ${width}px`;
    const p = await browser.newPage({ viewport: { width, height: width < 500 ? 812 : 900 }, colorScheme: 'light' });
    p.setDefaultTimeout(8000);
    p.on('pageerror', e => errors.push(`${name}: ${e}`));
    await p.route('**/api/chat', r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(chat) }));
    await p.goto(`http://localhost:${PORT}${path}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    const fill = path === '/3d';  // #132: the 3D side holds the conversation itself; ⤢ opens it large
    await until(() => p.evaluate((fill) => fill ? /NEWEST/.test((document.querySelector('#side #chat-log') || {}).textContent || '')
      : !!document.querySelector('.gf-dock') && /NEWEST/.test(document.querySelector('.gf-dock').textContent), fill));
    await p.click(fill ? '#side .gfc-big' : '.gf-dock');
    const opened = await until(() => p.evaluate(() => !!document.querySelector('dialog#gf-chat[open] .cl-office')));
    check(`${name}: the chat opens with a Back office row`, opened);
    if (!opened) { await p.close(); continue; }
    const r = await p.evaluate(() => {
      const log = document.getElementById('chat-log');
      const kids = [...log.children].filter(e => !e.classList.contains('cl-day'));
      const kind = (e) => e.classList.contains('cl-office') ? 'office' : e.classList.contains('you') ? 'you' : e.classList.contains('gf') ? 'gf' : e.className;
      const f = log.querySelector('.cl-office');
      const turn = kids[kids.indexOf(f) - 1];
      return {
        order: kids.map(kind),
        summary: f.querySelector('summary').textContent,
        open: f.open,
        rowsShown: [...f.querySelectorAll('.cl-fold-row')].filter(x => x.checkVisibility()).length,
        turnWhole: !!turn && /Also: #46/.test(turn.textContent) && /Ran 1 shell command/.test(turn.textContent),
        tag: getComputedStyle(f.querySelector('.cl-tag')).color,
        border: getComputedStyle(f).borderLeftColor,
        timerTag: getComputedStyle(document.documentElement).getPropertyValue('--c-timer').trim(),
        sideways: document.documentElement.scrollWidth - innerWidth,
        dlgSideways: (() => { const d = document.querySelector('dialog#gf-chat .gfc-log'); return d ? d.scrollWidth - d.clientWidth : 0; })(),
      };
    });
    check(`${name}: one fold after the turn it fell in, before your next message`,
      JSON.stringify(r.order) === JSON.stringify(['you', 'gf', 'you', 'gf', 'office', 'you', 'gf']), r.order);
    check(`${name}: it says what was handled, at one time when all in one minute`, /Back office/.test(r.summary) && /handled quietly: 1 review, 2 Slack checks/.test(r.summary) && !/–/.test(r.summary), r.summary);
    check(`${name}: closed at first, its rows hidden`, !r.open && r.rowsShown === 0, r);
    check(`${name}: the turn it fell in stays whole (its steps and its Also line)`, r.turnWhole);
    check(`${name}: its own colour, not the timer's`, r.border !== '' && r.tag !== r.timerTag && !/162, 101, 15/.test(r.tag), r);
    check(`${name}: nothing scrolls sideways`, r.sideways <= 1 && r.dlgSideways <= 1, r);
    await p.click('dialog#gf-chat .cl-office summary');
    const rows = await p.$$eval('dialog#gf-chat .cl-office .cl-fold-row', xs => xs.filter(x => x.checkVisibility()).map(x => x.textContent));
    check(`${name}: open, each row with its time and what was done`, rows.length === 3 && /Reviewed #46/.test(rows[0]) && /Lee/.test(rows[2]) && /\d/.test(rows[0].slice(0, 6)), rows);
    if (SHOTS) await p.screenshot({ path: join(SHOTS, `office-${path === '/text' ? 'classic' : '3d'}-${width}.png`) });
    await p.click('dialog#gf-chat .cl-office summary');
    check(`${name}: and closes again`, await p.$eval('dialog#gf-chat .cl-office', d => !d.open));
    await p.close();
  }
  // Settings: the three new keys, in their rows
  const p = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: 'light' });
  p.on('pageerror', e => errors.push(`settings: ${e}`));
  await p.goto(`http://localhost:${PORT}/text`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await p.click('#settings-btn');
  await p.waitForSelector('#settings-page[open] .set-row');
  const rows = await p.$$eval('#settings-page .set-row', rs => Object.fromEntries(rs.map(r => [r.dataset.row, r.textContent])));
  check('Settings: Quiet chat, with its minutes', /Quiet chat/.test(rows.quiet || '') && /say them after/.test(rows.quiet || ''), rows.quiet);
  check('Settings: Back office, its model and when it closes', /Back office/.test(rows.backoffice || '') && /closes after/.test(rows.backoffice || ''), rows.backoffice);
  await p.close();
} catch (e) {
  fails.push(`crashed: ${e && e.stack || e}`);
} finally {
  if (browser) await browser.close();
  srv.kill();
  rmSync(T, { recursive: true, force: true });
}
for (const e of errors) fails.push(`page error: ${e}`);
if (fails.length) { for (const f of fails) console.log('FAIL ' + f); process.exit(1); }
console.log('office ui ok');
