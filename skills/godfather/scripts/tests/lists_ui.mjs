import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// lists_ui.mjs — #276 on a throwaway dashboard: the running lists, off the board. At the desk, both views get a Lists
// button beside People with an orange "waiting on you" count; the page (its own styles, /#lists, /#lists/<slug>) has the
// rail, the filters (Waiting on you from every list), a row per item with its tick, an item that opens with its full text,
// history and actions, and a quick add; changes are the operator's. On the phone, a round Lists button with the same badge
// beside ⋯ opens a full-height page: a chip per list, Open / You / All, 44 px ticks behind a 5 s Undo, an item's sheet,
// read-only offline. A tick on the phone reaches the desk, Varys's next snapshot and "since you last wrote".
// Every name and item is made up (tests/lists_sample.py). PHONE_SHOTS=<folder> also saves screenshots.
//
//   node tests/lists_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh: it starts tmux)
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const { setup, harness, S } = require('./phone_env.cjs');

const E = await setup('lists-ui');
const { check, waitFor, sleep, fails } = harness();
const shots = process.env.PHONE_SHOTS || process.env.SHOTS;
const shot = async (page, name) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.screenshot({ path: join(shots, name + '.png') }); } };
const ids = JSON.parse(E.py(`import subprocess, sys
print(subprocess.run([sys.executable, ${JSON.stringify(join(S, 'tests/lists_sample.py'))}], capture_output=True, text=True, check=True).stdout)`));
const api = async () => (await fetch(E.base + '/api/lists')).json();
const item = async (slug, n) => (await api()).lists.find(l => l.slug === slug).items.find(i => i.n === n);
const YOU = (await api()).you;
// #392: the board's first lane is your lists: what waits on you first, items that follow a task left out (their cube shows them)
const lane0 = (await (await fetch(E.base + '/api/state')).json()).lists;
check('the board\'s Lists lane gets the top items: what waits on you first', lane0.top.length === Math.min(8, lane0.total) && lane0.top.slice(0, Math.min(YOU, 8)).every(x => x.you) && lane0.top.slice(Math.min(YOU, 8)).every(x => !x.you), lane0.top.map(x => [x.n, x.you]));
check('… with an item that follows a task left out', !lane0.top.some(x => /Lesson-plan download link only opens online/.test(x.text)), lane0.top.map(x => x.text));
check('… and the phone\'s state carries the same lane', JSON.stringify((await (await fetch(E.base + '/api/m/state')).json()).lists.top) === JSON.stringify(lane0.top));

const browser = await chromium.launch({ channel: 'chromium' });
try {
  // ── at the desk: both views ──
  for (const [path, view] of [['/3d', '3d'], ['/text', 'classic']]) {  // the classic view last: it changes things
    for (const scheme of view === '3d' ? ['light', 'dark'] : ['light']) {
      const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: scheme });
      const p = await ctx.newPage();
      const errors = []; p.on('pageerror', e => errors.push(String(e)));
      await p.goto(E.base + path, { waitUntil: 'domcontentloaded' });
      await p.locator('#lists-btn').waitFor({ timeout: 20000 });
      if (view === 'classic') {
        const nav = await p.$$eval('header nav > *', els => els.map(e => e.id || e.textContent.trim()));
        check('classic: Lists sits right after People', nav.indexOf('lists-btn') === nav.indexOf('people-btn') + 1, nav);
      } else {
        const tools = await p.$$eval('.tools-row > *', els => els.map(e => e.id || e.className));
        check('3d: Lists sits right after People in the tools', tools.indexOf('lists-btn') === tools.indexOf('people-btn') + 1, tools);
      }
      check(`${view}/${scheme}: the badge counts the items waiting on you`, await waitFor(async () => (await p.locator('#lists-n').innerText()).trim() === String(YOU)),
        [await p.locator('#lists-n').innerText(), YOU]);
      check(`${view}: the board knows nothing more of the lists than the count`, await p.evaluate(async () => !JSON.stringify((await (await fetch('/api/state')).json()).lists).includes('items')));
      await p.click('#lists-btn');
      await p.locator('#lists-page[open]').waitFor();
      const look = await p.evaluate(() => { const d = document.querySelector('#lists-page'), r = d.getBoundingClientRect(), rail = d.querySelector('.ls-rail');
        return { w: r.width, grid: getComputedStyle(d).display, rail: getComputedStyle(rail).borderRightStyle, css: !!document.getElementById('gf-lists-css') }; });
      check(`${view}: the page brings its own styles (a 1100 px page with its rail)`, look.css && look.grid === 'grid' && look.w > 1000 && look.rail === 'solid', look);
      check(`${view}: the address follows the page`, await waitFor(async () => /^#lists\//.test(await p.evaluate(() => location.hash))), await p.evaluate(() => location.hash));
      const rail = await p.$$eval('#lists-page .ls-li', els => els.map(e => e.innerText.replace(/\s+/g, ' ')));
      check(`${view}: the rail: open lists first, "4 you" on the first, the archived one last`, rail.length === 7 && /Issues from Tuesday.*4 you/.test(rail[0])
        && /Platform clean-up/.test(rail[5]) && /Launch checklist/.test(rail[6]) && /all closed/.test(rail[6]), rail);
      const chips = await p.$$eval('#lists-page .ls-filters button', els => els.map(e => e.innerText));
      check(`${view}: the filters with counts`, chips.join('|') === 'All 23|Open 18|Waiting on you 4|Waiting on others 4|Tasks 3|Closed 5', chips);
      const r1 = await p.locator('#lists-page .ls-row[data-n="1"]').innerText();
      check(`${view}: an item made a task shows its task live`, new RegExp(`#${ids.running} running`).test(r1) && /the field lead/.test(r1), r1);
      check(`${view}: waiting on you is orange, waiting on others isn't`, await p.locator('#lists-page .ls-row[data-n="7"] .ls-chip.you').count() === 1
        && await p.locator('#lists-page .ls-row[data-n="9"] .ls-chip.wait').count() === 1);
      await p.click('#lists-page .ls-row[data-n="4"] .txt');
      const more = await p.locator('#lists-page .ls-row[data-n="4"] .ls-more').innerText();
      check(`${view}: an item opens with its full text, its history and the five actions`, /observation form on day 2/.test(more) && /Varys added/.test(more)
        && /proposed: investigate/.test(more) && ['Done', 'Make a task', 'Waiting on…', 'Decided…', 'Drop'].every(w => more.includes(w)), more);
      await p.hover('#lists-page .ls-row[data-n="6"]');
      await shot(p, `desk-${view}-${scheme}`);
      check(`${view}: no script errors`, !errors.length, errors);
      if (view === 'classic') {
        // the operator's changes: wait, tick, add, the cross-list "Waiting on you"
        await p.click('#lists-page .ls-row[data-n="4"] .ls-more button:text("Waiting on…")');
        await p.fill('#lists-page .ls-more .say input', 'the data lead');
        await p.click('#lists-page .ls-more .say button[type=submit]');
        check('classic: Waiting on… sets it, as yours', await waitFor(async () => (await item('tuesday', 4)).label === 'waiting on the data lead'
          && (await item('tuesday', 4)).history.at(-1).who === 'you'), await item('tuesday', 4));
        await p.locator('#lists-page .ls-row[data-n="3"] .tick').check();
        check('classic: the tick marks it done', await waitFor(async () => (await item('tuesday', 3)).status === 'done'), await item('tuesday', 3));
        await p.fill('#lists-page .ls-add input', 'Added at the desk in a test');
        await p.click('#lists-page .ls-add button[type=submit]');
        check('classic: the quick add puts it at the end', await waitFor(async () => /Added at the desk in a test/.test(await p.locator('#lists-page .ls-items').innerText())));
        await p.click('#lists-page .ls-filters [data-filter="you"]');
        const groups = await p.$$eval('#lists-page .ls-group', els => els.map(e => e.innerText));
        check('classic: Waiting on you pulls from every list', groups.length === 3 && groups.some(g => /Support sheet/i.test(g)) && groups.some(g => /follow-ups/i.test(g)), groups);
        await p.fill('#lists-page .ls-find', 'photo');
        check('classic: the search looks through every list', await waitFor(async () => /Raise the photo limit/.test(await p.locator('#lists-page .ls-items').innerText())));
        // #313: items under items, at the desk
        await p.goto(E.base + '/text#lists/platform', { waitUntil: 'domcontentloaded' });
        await p.locator('#lists-page[open]').waitFor({ timeout: 15000 });
        await p.evaluate(() => { try { localStorage.clear(); } catch (e) { /* none */ } });
        await p.reload({ waitUntil: 'domcontentloaded' });
        await p.locator('#lists-page .ls-row[data-n="1"]').waitFor({ timeout: 15000 });
        const dep = await p.$$eval('#lists-page .ls-row', els => els.map(e => [Number(e.dataset.n), Number(e.dataset.depth)]));
        check('desk: sub-items sit under their parents in tree order, three levels', JSON.stringify(dep.filter(x => x[0] <= 8)) === JSON.stringify([[1, 0], [3, 1], [4, 1], [5, 2], [6, 0], [7, 1], [8, 1]]), dep);
        const ind = await p.$$eval('#lists-page .ls-row', els => Object.fromEntries(els.map(e => [e.dataset.n, e.getBoundingClientRect().left])));
        check('desk: a level indents 22 px', Math.abs((ind[3] - ind[1]) - 22) < 2 && Math.abs((ind[5] - ind[4]) - 22) < 2, ind);
        const prog = await p.locator('#lists-page .ls-row[data-n="1"] .ls-prog').innerText();
        check('desk: a parent shows its bar and count (1/3: the done one counts)', /1\/3/.test(prog) && await p.locator('#lists-page .ls-row[data-n="1"] .ls-bar i').count() === 1, prog);
        await shot(p, 'desk-nested-light');
        await p.click('#lists-page .ls-row[data-n="1"] .fold');
        check('desk: the fold arrow hides what is under it', await p.locator('#lists-page .ls-row[data-n="3"]').count() === 0 && await p.locator('#lists-page .ls-row[data-n="7"]').count() === 1);
        await p.reload({ waitUntil: 'domcontentloaded' });
        await p.locator('#lists-page .ls-row[data-n="1"]').waitFor({ timeout: 15000 });
        check('desk: … and it stays folded when the page is opened again', await p.locator('#lists-page .ls-row[data-n="3"]').count() === 0);
        await p.click('#lists-page [data-tool="expand"]');
        check('desk: Expand all', await p.locator('#lists-page .ls-row[data-n="3"]').count() === 1 && await p.locator('#lists-page .ls-row[data-n="5"]').count() === 1);
        await p.click('#lists-page [data-tool="collapse"]');
        check('desk: Collapse all', await p.locator('#lists-page .ls-row[data-n="3"]').count() === 0 && await p.locator('#lists-page .ls-row[data-n="7"]').count() === 0
          && await p.locator('#lists-page .ls-row[data-n="1"]').count() === 1);
        await p.click('#lists-page [data-tool="expand"]');
        await p.fill('#lists-page .ls-find', 'include failures');
        check('desk: a search shows the sub-item with its parents above it', await waitFor(async () => (await p.$$eval('#lists-page .ls-items .ls-row', els => els.map(e => e.dataset.n)))
          .join() === '1,4,5'), await p.$$eval('#lists-page .ls-items .ls-row', els => els.map(e => e.dataset.n)));
        await p.fill('#lists-page .ls-find', '');
        await p.goto(E.base + '/text#lists/platform', { waitUntil: 'domcontentloaded' });
        await p.locator('#lists-page .ls-row[data-n="1"]').waitFor({ timeout: 15000 });
        // ticking a parent with open work asks first, inside its row
        await p.locator('#lists-page .ls-row[data-n="6"] .tick').check();
        check('desk: ticking a parent with open work asks first, inside its row', await p.locator('#lists-page .ls-row[data-n="6"] .ls-ask').isVisible()
          && /2 items under this one are still open/.test(await p.locator('#lists-page .ls-row[data-n="6"] .ls-ask').innerText())
          && (await item('platform', 6)).status === 'open', await p.locator('#lists-page .ls-items').innerText());
        await p.click('#lists-page .ls-row[data-n="6"] .ls-ask [data-ask="cancel"]');
        check('desk: Cancel leaves everything open', await p.locator('#lists-page .ls-ask').count() === 0 && (await item('platform', 7)).status === 'open' && (await item('platform', 6)).status === 'open');
        await p.locator('#lists-page .ls-row[data-n="6"] .tick').check();
        await p.click('#lists-page .ls-row[data-n="6"] .ls-ask [data-ask="all"]');
        check('desk: Tick all ticks the parent and everything under it', await waitFor(async () => (await item('platform', 6)).status === 'done' && (await item('platform', 7)).status === 'done'
          && (await item('platform', 8)).status === 'done'), [await item('platform', 6), await item('platform', 8)]);
        // add a sub-item, move it
        await p.click('#lists-page .ls-row[data-n="4"] .txt');
        await p.click('#lists-page .ls-row[data-n="4"] .ls-more button:text("Add a sub-item…")');
        await p.fill('#lists-page .ls-more .say input', 'Page the on-call person');
        await p.click('#lists-page .ls-more .say button[type=submit]');
        check('desk: Add a sub-item… adds it under that item', await waitFor(async () => { const l = (await api()).lists.find(x => x.slug === 'platform');
          const it = l.items.find(i => i.text === 'Page the on-call person'); return it && it.parent === 4 && it.depth === 2; }), null);
        const nn = (await api()).lists.find(x => x.slug === 'platform').items.find(i => i.text === 'Page the on-call person').n;
        await p.locator(`#lists-page .ls-row[data-n="${nn}"] .txt`).click();
        await p.click(`#lists-page .ls-row[data-n="${nn}"] .ls-more button:text("Move under…")`);
        const optN = await p.locator(`#lists-page .ls-row[data-n="${nn}"] .ls-more select option`).allInnerTexts();
        check('desk: Move under… offers the top level and the items it can go under (not itself)', /top level/i.test(optN[0]) && !optN.some(o => o.includes('Page the on-call')), optN);
        await p.selectOption(`#lists-page .ls-row[data-n="${nn}"] .ls-more select`, '1');
        await p.click(`#lists-page .ls-row[data-n="${nn}"] .ls-more .say button[type=submit]`);
        check('desk: … and moves it', await waitFor(async () => (await api()).lists.find(x => x.slug === 'platform').items.find(i => i.n === nn).parent === 1), null);
        await p.click('#lists-page .ls-hd .x');
        await p.goto(E.base + '/text#lists/support', { waitUntil: 'domcontentloaded' });
        check('classic: /#lists/<slug> opens at that list', await waitFor(async () => /Support sheet issues/.test(await p.locator('#lists-page .ls-lh h2').innerText())));
      }
      await ctx.close();
    }
  }

  // ── on the phone ──
  const phone = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    userAgent: 'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Mobile Safari/537.36' };
  const you = (await api()).you;
  for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ ...phone, colorScheme: scheme });
    const m = await ctx.newPage();
    const errors = []; m.on('pageerror', e => errors.push(String(e)));
    await m.goto(E.base + '/m');
    await m.locator('#m-lists-btn').waitFor({ timeout: 20000 });
    const top = await m.$$eval('.m-top > *', els => els.map(e => e.id || e.getAttribute('aria-label') || e.className));
    check(`phone/${scheme}: the Lists button sits beside ⋯`, top.indexOf('m-lists-btn') === top.indexOf('This phone') - 1, top);
    check(`phone/${scheme}: its badge counts the items waiting on you`, await waitFor(async () => (await m.locator('#m-lists-btn .m-badge').innerText()).trim() === String(you)),
      await m.locator('#m-lists-btn .m-badge').innerText());
    await shot(m, `phone-home-${scheme}`);
    await m.locator('#m-lists-btn').tap();
    check(`phone/${scheme}: it opens the Lists page`, await waitFor(async () => await m.evaluate(() => GFM.page() === 'lists' && location.hash === '#lists')));
    await m.locator('#ls-body .ls-r').first().waitFor();
    const segs = await m.$$eval('.ls-seg button', els => els.map(e => e.innerText));
    check(`phone/${scheme}: a chip per open list, then Open / You / All`, await m.locator('.ls-chips button').count() === 6 && /^Open \d+\|You \d+\|All \d+$/.test(segs.join('|')), segs);
    const box = await m.locator('#ls-body .ls-r .ls-box').first().boundingBox();
    check(`phone/${scheme}: the ticks are 44 px`, box && box.width >= 44 && box.height >= 44, box);
    check(`phone/${scheme}: nothing is wider than the phone`, await m.evaluate(() => document.documentElement.scrollWidth <= screen.width + 1));
    if (scheme === 'light') {
      // a tick waits behind its Undo; Undo takes it back
      await m.locator('#ls-body .ls-r[data-n="5"] .ls-box').tap();
      check('phone: a tick shows at once, with an Undo', await m.locator('#ls-undo').isVisible() && /Ticked 5/.test(await m.locator('#ls-undo').innerText())
        && await m.locator('#ls-body .ls-r[data-n="5"].done').count() === 1);
      await m.locator('#ls-undo button').tap();
      await sleep(5600);
      check('phone: … Undo takes it back (nothing sent)', (await item('tuesday', 5)).status === 'open' && await m.locator('#ls-undo').isHidden(), await item('tuesday', 5));
      // the operator's tick, after Varys last looked: it reaches the desk, the snapshot and "since you last wrote"
      E.py(`import opq, opq_lists, opq_since
con = opq.db()
opq_lists.mark_told(con)
opq_since.wrote(con, "chat", time.time() - 600)`);
      await sleep(300);
      await m.locator('#ls-body .ls-r[data-n="5"] .ls-box').tap();
      await shot(m, 'phone-lists-undo');
      check('phone: after 5 s the tick goes, as yours', await waitFor(async () => (await item('tuesday', 5)).status === 'done', 9000)
        && (await item('tuesday', 5)).history.at(-1).who === 'you', await item('tuesday', 5));
      check('phone: … and the ticked one stays in Open, struck through, "just now"', /just now/.test(await m.locator('#ls-body .ls-r[data-n="5"]').innerText()));
      const snap = E.py(`import opq, opq_lists
print("\\n".join(opq_lists.snapshot_lines(opq.db())))`);
      check('the phone\'s tick is in Varys\'s next snapshot ("since you last looked")', /since you last looked[^:\n]*: ticked 5 on Issues from Tuesday's talk/.test(snap), snap.slice(0, 400));
      const since = E.py(`import opq, opq_since
print("\\n".join(opq_since.lines(opq.db())))`);
      check('… and in "since you last wrote"', /on lists\s+[^\n]*ticked [\d, ]*\b5\b[^·\n]* on Issues from Tuesday's talk/.test(since), since);
      const dctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
      const d = await dctx.newPage();
      await d.goto(E.base + '/text#lists/tuesday', { waitUntil: 'domcontentloaded' });
      await d.locator('#lists-page[open]').waitFor({ timeout: 15000 });
      await d.click('#lists-page .ls-filters [data-filter="all"]');
      check('… and on the desk\'s Lists page', await waitFor(async () => await d.locator('#lists-page .ls-row[data-n="5"] .tick').isChecked()));
      await dctx.close();
      // an item's sheet
      await m.locator('#ls-body .ls-r[data-n="6"] .ls-t').tap();
      await m.locator('#m-ls-item[open]').waitFor();
      const sh = await m.locator('#m-ls-item').innerText();
      check('phone: an item opens as a sheet: where it is, its words, its full text, where it came from, the actions', /Issues from Tuesday's talk · item 6/.test(sh)
        && /The report should follow the discussion/.test(sh) && /From the field lead · Slack DM/.test(sh)
        && ['Done', 'Waiting on…', 'Decided…', 'Ask Varys', 'Drop'].every(w => sh.includes(w)), sh);
      const acts = await m.$$eval('#m-ls-item .ls-acts .m-btn', els => els.map(e => e.getBoundingClientRect().height));
      check('phone: … its buttons are big', acts.length === 7 && acts.every(x => x >= 44), acts);
      await shot(m, 'phone-item');
      await m.locator('#m-ls-item .ls-acts button:text("Decided…")').tap();
      await m.locator('#m-ls-item .ls-say textarea').fill('follow the discussion');
      await m.locator('#m-ls-item .ls-say button:text("Save")').tap();
      check('phone: Decided… records it', await waitFor(async () => (await item('tuesday', 6)).status === 'decided'), await item('tuesday', 6));
      // offline: the last lists, read-only
      await ctx.setOffline(true);
      await m.evaluate(() => GFM.loadLists());
      check('phone offline: the lists are still there, read-only', await waitFor(async () => await m.locator('#p-lists .m-note.off').isVisible())
        && await m.locator('#ls-body .ls-r').count() > 0 && await m.locator('#ls-body .ls-box:not([disabled])').count() === 0);
      await shot(m, 'phone-offline');
      await ctx.setOffline(false);
    } else await shot(m, 'phone-lists-dark');
    check(`phone/${scheme}: no script errors`, !errors.length, errors);
    await ctx.close();
  }
  // #313: sub-items on the phone
  {
    E.py(`import opq, opq_lists as L
con = opq.db()
lst = L.new_list(con, "Handset clean-up", slug="handset", who="godfather")
P = {}
for key, text, under, st in (("sync", "Sync reliability", None, "open"), ("retry", "Retry on timeout", "sync", "done"), ("alert", "Alert when a sweep stalls", "sync", "open"),
                             ("night", "Nightly report", "sync", "open"), ("fails", "Include failures in it", "night", "open"),
                             ("fast", "Faster pages", None, "open"), ("img", "Compress images", "fast", "open"), ("cache", "Cache the list view", "fast", "open")):
    it = L.add_item(con, lst, text, who="you", source="chat", actor="godfather", under=P[under]["n"] if under else None)
    P[key] = it
    if st == "done":
        L.set_status(con, lst, [it["n"]], "tick", who="operator")`);
    const ctx = await browser.newContext({ ...phone, colorScheme: 'light' });
    const m = await ctx.newPage();
    const errors = []; m.on('pageerror', e => errors.push(String(e)));
    await m.goto(E.base + '/m#lists');
    await m.locator('.ls-chips button[data-list="handset"]').waitFor({ timeout: 20000 });
    await m.locator('.ls-chips button[data-list="handset"]').tap();
    await m.locator('#ls-body .ls-r[data-n="5"]').waitFor();
    const px = await m.$$eval('#ls-body .ls-r .ls-box', els => els.map(e => e.closest('.ls-r').dataset.n + ':' + Math.round(e.getBoundingClientRect().left)));
    const left = Object.fromEntries(px.map(x => x.split(':')));
    check('phone: sub-items indent 22 px a level', Math.abs((left[3] - left[1]) - 22) <= 1 && Math.abs((left[5] - left[4]) - 22) <= 1, left);
    const bx = await m.locator('#ls-body .ls-r[data-n="3"] .ls-box').boundingBox();
    const fb = await m.locator('#ls-body .ls-r[data-n="1"] .ls-fold').boundingBox();
    check('phone: ticks stay 44 px; a parent has a 44 px fold arrow on the right', bx.width >= 44 && fb.width >= 44 && fb.height >= 44 && fb.x > 390 / 2, [bx, fb]);
    check('phone: a parent shows its bar and count', /1\/3/.test(await m.locator('#ls-body .ls-r[data-n="1"] .ls-pr').innerText()));
    await shot(m, 'phone-nested');
    check('phone: nothing is wider than the phone', await m.evaluate(() => document.documentElement.scrollWidth <= screen.width + 1));
    await m.locator('#ls-body .ls-r[data-n="1"] .ls-fold').tap();
    check('phone: the fold arrow hides what is under it', await m.locator('#ls-body .ls-r[data-n="3"]').count() === 0 && await m.locator('#ls-body .ls-r[data-n="7"]').count() === 1);
    await m.locator('#ls-body .ls-r[data-n="1"] .ls-fold').tap();
    check('phone: … and shows it again', await m.locator('#ls-body .ls-r[data-n="3"]').count() === 1);
    // a parent's sheet lists what is under it, with its own ticks, then Add a sub-item
    await m.locator('#ls-body .ls-r[data-n="4"] .ls-t').tap();
    await m.locator('#m-ls-item[open]').waitFor();
    const sh = await m.locator('#m-ls-item').innerText();
    check('phone: a parent\'s sheet lists what is under it, and offers ＋ Add a sub-item', /Under it · 0\/1/.test(sh) && /Include failures in it/.test(sh) && /Add a sub-item/.test(sh), sh);
    check('phone: … each with its own tick (44 px)', (await m.locator('#m-ls-item .ls-kids .ls-box').first().boundingBox()).width >= 44);
    await m.locator('#m-ls-item .ls-acts button:text("Add a sub-item")').tap();
    await m.locator('#m-ls-item .ls-say textarea').fill('Test the pager');
    await m.locator('#m-ls-item .ls-say button:text("Save")').tap();
    check('phone: Add a sub-item adds it under that item', await waitFor(async () => { const it = (await api()).lists.find(x => x.slug === 'handset').items.find(i => i.text === 'Test the pager'); return it && it.parent === 4; }), null);
    // ticking a parent with open work asks, then waits behind one Undo for all
    await m.locator('#ls-body .ls-r[data-n="6"] .ls-box').tap();
    await m.locator('#m-ls-confirm[open]').waitFor();
    const cf = await m.locator('#m-ls-confirm').innerText();
    check('phone: ticking a parent with open work asks "Tick all N"', /2 items under it are still open/.test(cf) && /Tick all 3/.test(cf) && (await item('handset', 6)).status === 'open', cf);
    await m.locator('#m-ls-confirm [data-ask="all"]').tap();
    check('phone: … then the usual Undo, one for all', await m.locator('#ls-undo').isVisible() && /\+ 2 under it/.test(await m.locator('#ls-undo').innerText())
      && await m.locator('#ls-body .ls-r[data-n="7"].done').count() === 1);
    await m.locator('#ls-undo button').tap();
    await sleep(5600);
    check('phone: Undo takes back the parent and all under it (nothing sent)', (await item('handset', 6)).status === 'open' && (await item('handset', 7)).status === 'open', await item('handset', 7));
    await m.locator('#ls-body .ls-r[data-n="6"] .ls-box').tap();
    await m.locator('#m-ls-confirm[open]').waitFor();
    await m.locator('#m-ls-confirm [data-ask="all"]').tap();
    check('phone: after 5 s all three are ticked', await waitFor(async () => (await item('handset', 6)).status === 'done' && (await item('handset', 7)).status === 'done'
      && (await item('handset', 8)).status === 'done', 9000), await item('handset', 7));
    check('phone: no script errors', !errors.length, errors);
    await ctx.close();
  }
} finally {
  await browser.close();
  E.stop();
}
console.log(fails() ? `\n${fails()} failed` : '\nall passed');
process.exit(fails() ? 1 : 0);
