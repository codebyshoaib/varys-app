import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// pins_ui.mjs — #390 on a throwaway dashboard: pinned links. At the desk both views get a Pins button beside Lists; its page
// (its own styles, /#pins, `gb`, /pins) lists the pins in the operator's order with ↑ ↓ ✎ ✕, takes an address, opens a pin on a
// tap or the keys 1 to 9 (counted), and offers what he opens often to pin; a star (☆/★) on what a task made, and on the task
// itself, pins it; Home shows a strip of them. On the phone a round star beside Lists opens a page of 44 px rows.
// Every name and address is made up. PHONE_SHOTS=<folder> also saves screenshots.
//
//   node tests/pins_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh: it starts tmux)
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { execFileSync } from 'node:child_process';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness, S } = require('./phone_env.cjs');

const E = await setup('pins-ui', 'LINKS_EXTERNAL=window\n');  // #462: these checks are of the tab a pin opens; links_external_ui.mjs has the default browser
const { check, waitFor, sleep, fails } = harness();
const shots = process.env.PHONE_SHOTS || process.env.SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
const api = async () => (await fetch(E.base + '/api/pins')).json();
const titles = async () => (await api()).pins.map(p => p.title);
const qpin = (...a) => execFileSync('python3', [join(S, 'q'), 'pin', ...a], { env: E.env }).toString();
const DC = 'https://claude.ai/artifact/dc-home-demo';
// the starting state, again before every run below: three pins and a link opened four times
const reset = async () => {
  E.py(`import opq
con = opq.db()
con.execute("DELETE FROM pins"); con.execute("DELETE FROM link_opens")`);
  qpin('add', DC, '--title', 'DC home');
  qpin('add', 'https://example.org/dashboards/weekly', '--title', 'Weekly dashboard');
  qpin('add', `#${E.ids.running}`);
  for (let i = 0; i < 4; i++) await E.desk('/api/pins', { action: 'open', url: 'https://docs.example.org/handbook', title: 'Handbook' });
};
// the done task made a report: its card is the one that gets a star
execFileSync('python3', [join(S, 'q'), 'step', String(E.ids.done), 'Published the report', '--why', 'for the team', '--doc', 'https://claude.ai/artifact/abc123'],
  { env: { ...E.env, OPQ_ROLE: 'worker', OPQ_TASK: String(E.ids.done) } });
const browser = await chromium.launch({ channel: 'chromium' });
const offline = (ctx) => ctx.route(/^https?:\/\/(?!localhost)/, r => r.fulfill({ status: 200, contentType: 'text/html', body: '<title>outside</title>' }));
try {
  // ── at the desk: both views ──
  for (const [path, view] of [['/3d', '3d'], ['/text', 'classic']]) {
    for (const scheme of view === '3d' ? ['light', 'dark'] : ['light']) {
      await reset();
      const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: scheme });
      await offline(ctx);
      const p = await ctx.newPage();
      const errors = []; p.on('pageerror', e => errors.push(String(e)));
      await p.goto(E.base + path, { waitUntil: 'domcontentloaded' });
      await p.locator('#pins-btn').waitFor({ timeout: 20000 });
      if (view === 'classic') {
        const nav = await p.$$eval('header nav > *', els => els.map(e => e.id || e.textContent.trim()));
        check('classic: Pins sits right after Lists', nav.indexOf('pins-btn') === nav.indexOf('lists-btn') + 1, nav);
      } else {
        const tools = await p.$$eval('.tools-row > *', els => els.map(e => e.id || e.className));
        check('3d: Pins sits right after Lists in the tools', tools.indexOf('pins-btn') === tools.indexOf('lists-btn') + 1, tools);
      }
      await p.click('#pins-btn');
      await p.locator('#pins-page[open]').waitFor();
      const look = await p.evaluate(() => { const d = document.querySelector('#pins-page'), r = d.getBoundingClientRect();
        return { grid: getComputedStyle(d).display, w: Math.round(r.width), css: !!document.getElementById('gf-pins-css') }; });
      check(`${view}/${scheme}: the page brings its own styles`, look.css && look.grid === 'grid' && look.w > 600, look);
      check(`${view}/${scheme}: the address follows the page`, await p.evaluate(() => location.hash) === '#pins');
      const rows = await p.$$eval('#pins-page .pn-list:first-of-type .pn-row', els => els.map(e => e.innerText.replace(/\s+/g, ' ')));
      check(`${view}/${scheme}: the pins in order, numbered, with what they are`, rows.length === 3 && /^1 ARTIFACT DC home/.test(rows[0]) && /^2 LINK Weekly dashboard.*example\.org/.test(rows[1])
        && /^3 TASK #\d+ Nightly backup check.*opens its window/.test(rows[2]), rows);
      const sug = await p.$$eval('#pins-page .pn-row.sg', els => els.map(e => e.innerText.replace(/\s+/g, ' ')));
      check(`${view}/${scheme}: the link opened four times is offered, with its opens`, sug.length === 1 && /Handbook.*opened 4 times/.test(sug[0]) && /Pin/.test(sug[0]), sug);
      await shot(p, `desk-${view}-${scheme}`);
      if (scheme === 'light') {
        // opening a pin: a new tab, counted
        const [pop] = await Promise.all([ctx.waitForEvent('page'), p.click('#pins-page .pn-row[data-id="1"] .pn-open')]);
        check(`${view}: a click opens the address in a new tab`, pop.url().startsWith(DC), pop.url());
        await pop.close();
        check(`${view}: … and counts the open`, await waitFor(async () => (await api()).pins.find(x => x.url === DC).opens === 1), (await api()).pins[0]);
        // the keys 1 to 9
        await p.locator('#pins-page').focus();
        const [pop2] = await Promise.all([ctx.waitForEvent('page'), p.keyboard.press('2')]);
        check(`${view}: the key 2 opens the second pin`, pop2.url().startsWith('https://example.org/dashboards/weekly'), pop2.url());
        await pop2.close();
        // a task pin opens its window
        await p.keyboard.press('3');
        check(`${view}: the key 3 opens the task's window (the page closes)`, await waitFor(async () => await p.locator('dialog.task-pane[open]').count() === 1 && await p.locator('#pins-page[open]').count() === 0));
        await p.keyboard.press('Escape');
        await p.click('#pins-btn');
        await p.locator('#pins-page[open]').waitFor();
        // reorder
        await p.click('#pins-page .pn-row[data-id="1"] button[aria-label="Move down"]');
        check(`${view}: ↓ moves it down, in the list and on the server`, await waitFor(async () => (await titles())[1] === 'DC home')
          && await waitFor(async () => (await p.$$eval('#pins-page .pn-row .pn-open b', e => e.map(x => x.innerText)))[1] === 'DC home'));
        check(`${view}: … the focus stays on the button`, await p.evaluate(() => document.activeElement && document.activeElement.getAttribute('aria-label')) === 'Move down');
        await p.click('#pins-page .pn-row[data-id="1"] button[aria-label="Move up"]');
        check(`${view}: ↑ moves it back`, await waitFor(async () => (await titles())[0] === 'DC home'));
        check(`${view}: the first has no ↑ and the last no ↓`, await p.locator('#pins-page .pn-row:not(.sg)').first().locator('button[aria-label="Move up"]').isDisabled()
          && await p.locator('#pins-page .pn-row:not(.sg)').last().locator('button[aria-label="Move down"]').isDisabled());
        // rename
        await p.click('#pins-page .pn-row[data-id="2"] button[aria-label="Rename"]');
        await p.fill('#pins-page .pn-ren input', 'Weekly numbers');
        await p.keyboard.press('Enter');
        check(`${view}: ✎ renames it`, await waitFor(async () => (await titles()).includes('Weekly numbers')) && !(await titles()).includes('Weekly dashboard'), await titles());
        await p.click('#pins-page .pn-row[data-id="2"] button[aria-label="Rename"]');
        await p.waitForFunction(() => document.activeElement && document.activeElement.matches('#pins-page .pn-ren input'));
        await p.keyboard.press('Escape');
        check(`${view}: Esc leaves the rename without closing the page`, await p.locator('#pins-page[open]').count() === 1 && await p.locator('#pins-page .pn-ren').count() === 0);
        // pin from the box
        await p.fill('#pins-page input[name=url]', 'https://example.org/notes');
        await p.fill('#pins-page input[name=title]', 'Notes');
        await p.click('#pins-page .pn-add button[type=submit]');
        check(`${view}: the box pins an address with a title, last`, await waitFor(async () => (await titles()).at(-1) === 'Notes'), await titles());
        await p.fill('#pins-page input[name=url]', 'javascript:alert(1)');
        await p.click('#pins-page .pn-add button[type=submit]');
        await sleep(400);
        check(`${view}: a script address is refused, nothing kept`, !(await api()).pins.some(x => x.url.startsWith('javascript')));
        // frequent
        await p.click('#pins-page .pn-row.sg button.primary');
        check(`${view}: Pin on a frequent link pins it and takes it off the list`, await waitFor(async () => (await titles()).includes('Handbook'))
          && await waitFor(async () => await p.locator('#pins-page .pn-row.sg').count() === 0));
        // unpin
        await p.click('#pins-page .pn-row:has-text("Notes") button[aria-label="Unpin"]');
        check(`${view}: ✕ unpins`, await waitFor(async () => !(await titles()).includes('Notes')));
        await p.keyboard.press('Escape');
        check(`${view}: Esc closes the page and the address goes`, await waitFor(async () => await p.locator('#pins-page[open]').count() === 0 && !(await p.evaluate(() => location.hash))));
      }
      check(`${view}/${scheme}: no script errors`, !errors.length, errors);
      await ctx.close();
    }
  }

  // ── the star on what a task made, on the task itself, and Home's strip ──
  {
    await reset();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await offline(ctx);
    const p = await ctx.newPage();
    const errors = []; p.on('pageerror', e => errors.push(String(e)));
    await p.goto(E.base + '/text', { waitUntil: 'domcontentloaded' });
    await p.locator('#pins-btn').waitFor({ timeout: 20000 });
    await p.evaluate((id) => GF.openTaskPane(id, { after: () => {}, state: () => null }), E.ids.done);
    await p.locator('dialog.task-pane[open] .tp-wrap .pin-star').first().waitFor({ timeout: 15000 });
    const star = p.locator('dialog.task-pane[open] .tp-wrap .pin-star').first();
    check('a card that made a link has a ☆', (await star.innerText()) === '☆' && (await star.getAttribute('aria-pressed')) === 'false');
    await star.click();
    check('pressing it pins that link, with the card\'s title', await waitFor(async () => (await api()).pins.some(x => x.url === 'https://claude.ai/artifact/abc123' && x.title.length > 0)), (await api()).pins.map(x => x.url + ' ' + x.title));
    check('… and the star is filled', await waitFor(async () => (await star.innerText()) === '★' && (await star.getAttribute('aria-pressed')) === 'true'));
    await star.click();
    check('pressing it again unpins', await waitFor(async () => !(await api()).pins.some(x => x.url === 'https://claude.ai/artifact/abc123')) && await waitFor(async () => (await star.innerText()) === '☆'));
    const hdr = p.locator('dialog.task-pane[open] .tp-pin .pin-star');
    check('the task\'s own header has a ☆', await hdr.count() === 1 && (await hdr.getAttribute('aria-label')).startsWith('Pin #'));
    await hdr.click();
    check('… it pins the task (opens its window)', await waitFor(async () => (await api()).pins.some(x => x.url === `task:${E.ids.done}`)));
    await hdr.click();
    check('… and unpins it', await waitFor(async () => !(await api()).pins.some(x => x.url === `task:${E.ids.done}`)));
    // an outside link opened from the dashboard is counted (the pane is modal: close it first)
    await p.keyboard.press('Escape');
    await p.waitForFunction(() => !document.querySelector('dialog.task-pane[open]'));
    await p.evaluate(() => { const a = document.createElement('a'); a.href = 'https://news.example.org/story'; a.target = '_blank'; a.textContent = 'A story'; a.id = 'probe'; document.body.append(a); });
    const [pop] = await Promise.all([ctx.waitForEvent('page'), p.click('#probe')]);
    await pop.close();
    check('a link opened from the dashboard is counted for the frequent list', await waitFor(async () => (await E.desk('/api/pins', { action: 'dismiss', url: 'https://news.example.org/story' })).ok
      && Number(execFileSync('python3', ['-c', `import opq; print(opq.db().execute("SELECT n FROM link_opens WHERE url='https://news.example.org/story'").fetchone()[0])`], { env: { ...E.env, PYTHONPATH: S } }).toString()) >= 1));
    check('no script errors', !errors.length, errors);
    await ctx.close();
    // Home: the strip
    const hctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await offline(hctx);
    const h = await hctx.newPage();
    await h.goto(E.base + '/text', { waitUntil: 'domcontentloaded' });
    await h.locator('#home-btn').click();
    await h.locator('.hm-pins .hm-pin').first().waitFor({ timeout: 15000 });
    const chips = await h.$$eval('.hm-pins .hm-pin', els => els.map(e => e.innerText));
    check('Home: a strip of the pins above everything', chips[0] === 'DC home' && chips.length >= 3, chips);
    await shot(h, 'home-strip');
    const [pop3] = await Promise.all([hctx.waitForEvent('page'), h.click('.hm-pins .hm-pin >> nth=0')]);
    check('Home: a chip opens the address', pop3.url().startsWith(DC), pop3.url());
    await pop3.close();
    await h.click('.hm-pins .hm-link');
    check('Home: "Pins ›" opens the page', await waitFor(async () => await h.locator('#pins-page[open]').count() === 1));
    await h.click('#pins-page .pn-row:first-child button[aria-label="Unpin"]');
    check('Home: unpinning in the page redraws the strip behind it', await waitFor(async () => (await h.$$eval('.hm-pins .hm-pin', els => els.map(e => e.innerText)))[0] !== 'DC home'));
    await hctx.close();
  }

  // ── slash, keys ──
  {
    await reset();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await offline(ctx);
    const p = await ctx.newPage();
    await p.goto(E.base + '/3d', { waitUntil: 'domcontentloaded' });
    await p.locator('#pins-btn').waitFor({ timeout: 20000 });
    await p.locator('body').click({ position: { x: 5, y: 5 } });
    await p.keyboard.press('g'); await p.keyboard.press('b');
    check('`gb` opens the Pins page', await waitFor(async () => await p.locator('#pins-page[open]').count() === 1));
    await p.keyboard.press('Escape');
    await p.waitForFunction(() => !document.querySelector('#pins-page[open]'));
    const sheet = await p.evaluate(async () => (await (await fetch('/keys.js')).text()).includes("'g b'"));
    check('the key is in the table behind the ? sheet', sheet);
    const j = await E.desk('/api/slash', { text: '/pins' });
    check('/pins answers with the pins and a button that opens the page', j.ok && j.open.what === 'pins' && /DC home/.test(j.row.out), j);
    await p.evaluate(() => { document.body.focus(); });
    await p.keyboard.press(':');
    await p.keyboard.type('pins'); await p.keyboard.press('Enter');
    check('`:pins` opens it too', await waitFor(async () => await p.locator('#pins-page[open]').count() === 1));
    await ctx.close();
  }

  // ── on the phone ──
  const phone = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    userAgent: 'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Mobile Safari/537.36' };
  for (const scheme of ['light', 'dark']) {
    await reset();
    const ctx = await browser.newContext({ ...phone, colorScheme: scheme });
    await offline(ctx);
    const m = await ctx.newPage();
    const errors = []; m.on('pageerror', e => errors.push(String(e)));
    await m.goto(E.base + '/m');
    await m.locator('#m-pins-btn').waitFor({ timeout: 20000 });
    const top = await m.$$eval('.m-top > *', els => els.map(e => e.id || e.getAttribute('aria-label') || e.className));
    check(`phone/${scheme}: the star sits beside Lists`, top.indexOf('m-pins-btn') === top.indexOf('m-lists-btn') - 1, top);
    check(`phone/${scheme}: nothing is wider than the phone with it there`, await m.evaluate(() => document.documentElement.scrollWidth <= screen.width + 1));
    await m.locator('#m-pins-btn').tap();
    check(`phone/${scheme}: it opens the Pins page`, await waitFor(async () => await m.evaluate(() => GFM.page() === 'pins' && location.hash === '#pins')));
    await m.locator('#pn-body .pn-r').first().waitFor();
    const rows = await m.$$eval('#pn-body .pn-r:not(.sg) .pn-o', els => els.map(e => e.innerText.replace(/\s+/g, ' ')));
    check(`phone/${scheme}: a row per pin, in order`, /DC home/.test(rows[0]) && rows.length >= 3 && rows.some(r => /TASK/.test(r) && /opens its sheet/.test(r)), rows);
    const box = await m.locator('#pn-body .pn-r .pn-o').first().boundingBox(), ib = await m.locator('#pn-body .pn-r .m-ib').first().boundingBox();
    check(`phone/${scheme}: rows and buttons are 44 px`, box.height >= 44 && ib.width >= 44 && ib.height >= 44, [box, ib]);
    check(`phone/${scheme}: nothing is wider than the phone`, await m.evaluate(() => document.documentElement.scrollWidth <= screen.width + 1));
    check(`phone/${scheme}: the frequent link is offered below`, /You open these often/i.test(await m.locator('#pn-body').innerText()) || (await api()).suggestions.length === 0);
    await shot(m, `phone-pins-${scheme}`);
    if (scheme === 'light') {
      const [pop] = await Promise.all([ctx.waitForEvent('page'), m.locator('#pn-body .pn-r .pn-o').first().tap()]);
      check('phone: a tap opens the address', pop.url().startsWith(DC), pop.url());
      await pop.close();
      await m.locator('#pn-body .pn-r:not(.sg) button[aria-label="Move down"]').first().tap();
      check('phone: ↓ moves it, on the desk too', await waitFor(async () => (await titles())[1] === 'DC home'), await titles());
      await m.locator('#pn-body .pn-r:not(.sg) button[aria-label="Move up"]').nth(1).tap();
      check('phone: ↑ moves it back', await waitFor(async () => (await titles())[0] === 'DC home'));
      await m.fill('#p-pins .pn-add input', 'https://example.org/from-phone');
      await m.locator('#p-pins .pn-add button').tap();
      check('phone: the box pins an address', await waitFor(async () => (await titles()).some(t => /example\.org\/from-phone/.test(t))), await titles());
      await m.locator('#pn-body .pn-r:has-text("from-phone") button[aria-label^="Unpin"]').tap();
      check('phone: ✕ unpins', await waitFor(async () => !(await titles()).some(t => /from-phone/.test(t))));
      await ctx.setOffline(true);
      await m.evaluate(() => window.dispatchEvent(new Event('offline')));
      await m.locator('#m-pins-btn').count();  // still there
      await ctx.setOffline(false);
    }
    check(`phone/${scheme}: no script errors`, !errors.length, errors);
    await ctx.close();
  }
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `${fails()} failure(s)` : 'all ok');
process.exit(fails() ? 1 : 0);
