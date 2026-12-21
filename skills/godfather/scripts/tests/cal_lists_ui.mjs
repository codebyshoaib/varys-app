import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// cal_lists_ui.mjs — #346 on a throwaway dashboard: today's and tomorrow's calendar events above the Today list, at the
// desk (the Lists page) and on the phone (/m Lists), read-only, as time and title only (never an event's description or
// guests). Signed out, nothing shows. The events are made up; the tick's pull is stood in for by writing its table.
//
//   node tests/cal_lists_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh: it starts tmux)
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync, unlinkSync, chmodSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness } = require('./phone_env.cjs');

const E = await setup('cal-lists-ui');
const { check, waitFor, fails } = harness();
const tokenFile = join(process.env.HOME, '.config/varys/gcal.json');
mkdirSync(join(process.env.HOME, '.config/varys'), { recursive: true });
writeFileSync(tokenFile, JSON.stringify({ access_token: 'x', refresh_token: 'y', expires_at: 0, tz: 'Asia/Tashkent' }));
chmodSync(tokenFile, 0o600);
E.py(`import opq, opq_cal, opq_lists, datetime as dt
con = opq.db()
L = opq_lists.new_list(con, "Today", slug="today", who="godfather")
opq_lists.new_list(con, "Reading", slug="reading", who="godfather")
opq_lists.add_item(con, "reading", "A paper on spaced practice", who="you", source="chat")
opq_lists.add_item(con, "today", "Send the field lead the notes", who="you", source="chat")
opq_cal.ensure(con)
z = opq_cal.tz(); now = dt.datetime.now(z); d = now.date()
def ts(day, h, m=0): return dt.datetime(day.year, day.month, day.day, h, m, tzinfo=z).timestamp()
tom = d + dt.timedelta(days=1)
rows = [("e1", "Team sync", ts(d, 0, 5), ts(d, 0, 35), 0, 1, 2, ""), ("e2", "Review with the <b>team</b>", ts(d, 23, 0), ts(d, 23, 45), 0, 0, 0, ""),
        ("e3", "HOLD: Team check-in", ts(d, 23, 50), ts(d, 23, 55), 0, 0, 0, "hold"), ("e4", "Tomorrow standup", ts(tom, 9, 30), ts(tom, 10), 0, 0, 0, "")]
for r in rows: con.execute("INSERT INTO cal_events VALUES (?,?,?,?,?,?,?,?,?)", (*r, time.time()))
opq.kv_set(con, "cal_pulled_at", time.time())
print("made")`);
const api = async (p = '/api/lists') => (await fetch(E.base + p)).json();

const browser = await chromium.launch({ channel: 'chromium' });
try {
  const j = await api();
  check('the lists data carries the calendar', j.calendar && j.calendar.on && j.calendar.events.length === 4, j.calendar);
  check('… time and title only (no guests list, no description)', !JSON.stringify(j.calendar).includes('description') && j.calendar.events.every(e => !('attendees' in e)), j.calendar);
  check('… the phone\'s copy has it too', (await api('/api/m/lists')).calendar.events.length === 4);

  // desk
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const p = await ctx.newPage();
  const errors = []; p.on('pageerror', e => errors.push(String(e)));
  await p.goto(E.base + '/3d', { waitUntil: 'domcontentloaded' });
  await p.locator('#lists-btn').waitFor({ timeout: 20000 });
  await p.click('#lists-btn');
  await p.locator('#lists-page[open]').waitFor();
  await p.locator('#lists-page .ls-li[data-list="today"]').click();
  check('desk: the Today list shows the calendar block above its items', await waitFor(async () => await p.locator('#lists-page .ls-cal').count() === 1));
  const rows = await p.$$eval('#lists-page .ls-cal .ev', els => els.map(e => e.innerText.replace(/\s+/g, ' ')));
  check('desk: four events, with time and title', rows.length === 4 && /00:05–00:35 Team sync · Meet/.test(rows[0]) && /Tomorrow standup/.test(rows[3]), rows);
  check('desk: a title is text, never markup', rows[1].includes('<b>team</b>') && await p.locator('#lists-page .ls-cal b').count() === 0, rows[1]);
  check('desk: a hold says it waits for the yes', /hold, waiting for your yes/.test(rows[2]), rows[2]);
  check('desk: the block is above the items', await p.evaluate(() => { const c = document.querySelector('#lists-page .ls-cal'), r = document.querySelector('#lists-page .ls-row');
    return !r || c.getBoundingClientRect().top < r.getBoundingClientRect().top; }));
  check('desk: no other list gets it', await (async () => { const other = p.locator('#lists-page .ls-li:not([data-list="today"])').first(); await other.click();
    return await p.locator('#lists-page .ls-cal').count() === 0; })());
  check('desk: no script errors', !errors.length, errors);
  await ctx.close();

  // phone
  const phone = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    userAgent: 'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Mobile Safari/537.36' };
  for (const scheme of ['light', 'dark']) {
    const mctx = await browser.newContext({ ...phone, colorScheme: scheme });
    const m = await mctx.newPage();
    const merr = []; m.on('pageerror', e => merr.push(String(e)));
    await m.goto(E.base + '/m');
    await m.locator('#m-lists-btn').waitFor({ timeout: 20000 });
    await m.locator('#m-lists-btn').tap();
    await m.locator('.ls-chips [data-list="today"]').tap();
    check(`phone/${scheme}: the Today list shows the calendar block`, await waitFor(async () => await m.locator('#ls-body .ls-cal').count() === 1));
    const mr = await m.$$eval('#ls-body .ls-cal .ev', els => els.map(e => e.innerText.replace(/\s+/g, ' ')));
    check(`phone/${scheme}: four events`, mr.length === 4 && /Team sync/.test(mr[0]) && /Tomorrow standup/.test(mr[3]), mr);
    check(`phone/${scheme}: nothing is wider than the phone`, await m.evaluate(() => document.documentElement.scrollWidth <= screen.width + 1));
    check(`phone/${scheme}: no script errors`, !merr.length, merr);
    await mctx.close();
  }

  // signed out: nothing shows
  unlinkSync(tokenFile);
  check('signed out: no calendar in the lists data', !(await api()).calendar);
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `\n${fails()} failed` : '\nall passed');
process.exit(fails() ? 1 : 0);
