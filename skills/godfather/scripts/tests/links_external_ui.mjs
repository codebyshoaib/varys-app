import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// links_external_ui.mjs — #462 on a throwaway dashboard: in the desk page, a click on a link to another site goes to the system's
// default browser (POST /api/open-external → xdg-open; the sandbox's stand-in logs it, nothing opens) instead of a new tab of the
// app window. The dashboard's own pages stay in the window. A middle click and a ctrl-click go too; a script's own window.open
// (GF.openLink: a pin, Home's strip) as well. If the PC says no, the link opens the way it always did. LINKS_EXTERNAL=window
// puts everything back as it was. The phone's page is unchanged.
//
//   node tests/links_external_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh: it starts tmux)
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness } = require('./phone_env.cjs');

const E = await setup('links-ui');
const { check, waitFor, sleep, fails } = harness();
const CALLS = join(process.env.SANDBOX, 'calls.log');
const openerCalls = () => { try { return readFileSync(CALLS, 'utf8').split('\n').filter(l => /^(xdg-open|open) /.test(l)).map(l => l.replace(/^\S+ /, '')); } catch { return []; } };
const OUT = 'https://claude.ai/artifact/abc123', GH = 'https://github.com/o/r/pull/7?x=1#y';
const browser = await chromium.launch({ channel: 'chromium' });
const outside = (ctx) => ctx.route(/^https?:\/\/(?!localhost)/, r => r.fulfill({ status: 200, contentType: 'text/html', body: '<title>outside</title>' }));
// an <a> the page's own links look like (target _blank, rel noopener), put on the page, clicked, and what happened: tabs opened
const tryLink = async (ctx, p, href, how = {}) => {
  const tabs = []; const on = (pg) => tabs.push(pg); ctx.on('page', on);
  await p.evaluate(([href]) => { document.getElementById('probe-a')?.remove(); const a = document.createElement('a'); a.id = 'probe-a'; a.href = href; a.target = '_blank';
    a.rel = 'noopener noreferrer'; a.textContent = 'probe link'; a.style.cssText = 'position:fixed;left:10px;top:10px;z-index:99999;background:#fff;color:#000;padding:8px'; document.body.append(a); }, [href]);
  await p.locator('#probe-a').click(how);
  await sleep(700);
  ctx.off('page', on);
  const urls = [];
  for (const t of tabs) { urls.push(t.url()); await t.close().catch(() => {}); }
  return urls;
};
try {
  for (const path of ['/3d', '/text']) {
    const view = path.slice(1);
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await outside(ctx);
    const p = await ctx.newPage();
    const errors = []; p.on('pageerror', e => errors.push(String(e)));
    await p.goto(E.base + path, { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.GF && window.GF.openLink, null, { timeout: 20000 });
    check(`${view}: the page carries gf-links=default`, await p.evaluate(() => document.querySelector('meta[name=gf-links]')?.content) === 'default');

    let before = openerCalls().length;
    let tabs = await tryLink(ctx, p, OUT);
    check(`${view}: a claude.ai link goes to the default browser`, await waitFor(async () => openerCalls().slice(before).join() === OUT), openerCalls());
    check(`${view}: … and no tab opens in the window, which stays where it was`, tabs.length === 0 && p.url().startsWith(E.base), [tabs, p.url()]);

    before = openerCalls().length;
    tabs = await tryLink(ctx, p, GH, { button: 'middle' });
    check(`${view}: a middle click goes too, query and all`, await waitFor(async () => openerCalls().slice(before).join() === GH) && tabs.length === 0, [openerCalls(), tabs]);
    before = openerCalls().length;
    tabs = await tryLink(ctx, p, GH, { modifiers: ['Control'] });
    check(`${view}: so does a ctrl-click`, await waitFor(async () => openerCalls().slice(before).join() === GH) && tabs.length === 0, [openerCalls(), tabs]);

    // the dashboard's own pages stay in the window
    before = openerCalls().length;
    tabs = await tryLink(ctx, p, '/pages/1/probe/index.html');
    await sleep(300);
    check(`${view}: a /pages/… link opens as before, in a tab of this window`, tabs.length === 1 && tabs[0].startsWith(E.base + '/pages/1/probe/index.html') && openerCalls().length === before, [tabs, openerCalls().slice(before)]);
    tabs = await tryLink(ctx, p, E.base + '/#task-3');
    check(`${view}: so does an absolute address of this dashboard`, tabs.length === 1 && tabs[0].startsWith(E.base) && openerCalls().length === before, tabs);

    // a script's own link (a pin, Home's strip)
    before = openerCalls().length;
    await p.evaluate((u) => window.GF.openLink(u), GH);
    check(`${view}: GF.openLink sends an outside address to the default browser`, await waitFor(async () => openerCalls().slice(before).join() === GH), openerCalls());
    const t2 = []; ctx.on('page', pg => t2.push(pg));
    await p.evaluate(() => window.GF.openLink('/pages/1/probe/index.html'));
    await sleep(500);
    check(`${view}: … and an address of the dashboard still opens a tab`, t2.length === 1 && t2[0].url().startsWith(E.base), t2.map(t => t.url()));
    for (const t of t2) await t.close().catch(() => {});
    ctx.removeAllListeners('page');

    // the PC says no: the link opens as it always did
    before = openerCalls().length;
    await p.route('**/api/open-external', r => r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"no opener"}' }));
    tabs = await tryLink(ctx, p, OUT);
    check(`${view}: when the PC can't open it, the link opens in a tab as before`, tabs.length === 1 && tabs[0].startsWith(OUT) && openerCalls().length === before, [tabs, openerCalls().slice(before)]);
    await p.unroute('**/api/open-external');

    // the setting: window puts it all back (an open page hears it with the state; a new one is served with it)
    E.py(`import opq\nopq.set_settings(opq.db(), {"LINKS_EXTERNAL": "window"}, "test")`);
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.GF && window.GF.openLink, null, { timeout: 20000 });
    check(`${view}: LINKS_EXTERNAL=window: the page carries window`, await p.evaluate(() => document.querySelector('meta[name=gf-links]')?.content) === 'window');
    before = openerCalls().length;
    tabs = await tryLink(ctx, p, OUT);
    check(`${view}: … and an outside link opens in a tab of the window again`, tabs.length === 1 && tabs[0].startsWith(OUT) && openerCalls().length === before, [tabs, openerCalls().slice(before)]);
    E.py(`import opq\nopq.set_settings(opq.db(), {"LINKS_EXTERNAL": "default"}, "test")`);
    check(`${view}: no script errors`, !errors.length, errors);
    await ctx.close();
  }

  // an open page hears a change in Settings with the next state read
  {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await outside(ctx);
    const p = await ctx.newPage();
    await p.goto(E.base + '/3d', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.GF && window.GF.openLink, null, { timeout: 20000 });
    E.py(`import opq\nopq.set_settings(opq.db(), {"LINKS_EXTERNAL": "window"}, "test")`);
    const before = openerCalls().length;
    let heard = false;
    for (let i = 0; i < 30 && !heard; i++) { await sleep(1000); const tabs = await tryLink(ctx, p, OUT); heard = tabs.length === 1; }
    check('an open page picks the change up by itself (no reload)', heard && openerCalls().length === before, openerCalls().slice(before));
    E.py(`import opq\nopq.set_settings(opq.db(), {"LINKS_EXTERNAL": "default"}, "test")`);
    await ctx.close();
  }

  // the phone's page is unchanged
  {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 800 }, hasTouch: true, isMobile: true });
    await outside(ctx);
    const p = await ctx.newPage();
    await p.goto(E.base + '/m', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.GF && window.GF.h, null, { timeout: 20000 });
    const before = openerCalls().length;
    const tabs = await tryLink(ctx, p, OUT);
    check('phone: an outside link opens in a tab as before, never through the PC', tabs.length === 1 && tabs[0].startsWith(OUT) && openerCalls().length === before, [tabs, openerCalls().slice(before)]);
    check('phone: its page has no gf-links', await p.evaluate(() => !document.querySelector('meta[name=gf-links]')));
    await ctx.close();
  }
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `${fails()} failure(s)` : 'all ok');
process.exit(fails() ? 1 : 0);
