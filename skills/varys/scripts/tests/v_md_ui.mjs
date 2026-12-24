import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// v_md_ui.mjs — Markdown on every screen that shows it (#55, ui/md.js), against a throwaway dashboard:
//   the chat: a long reply (a table, a quote, bold, #N), desk and phone, dark and light
//   the reply as it is written, line by line: no raw pipes at any moment, the table's own node stays and keeps its scroll
//   a task's page: the report, report.md and a page's .md file (drawn, "Source" shows its lines), a page's own picture
//   the renderer: lists, tasks, code, quotes, tables with odd rows, and nothing from the text becomes a tag, a script,
//     a javascript: link or a picture loaded from elsewhere
//   nothing is wider than the phone; md.css has no hex colour; no page asks another host for anything
//
//   node tests/v_md_ui.mjs     PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (in tests/sandbox.sh)
// SHOTS=<dir> keeps screenshots.
import { createRequire } from 'node:module';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, existsSync, rmSync, mkdirSync, appendFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const S = join(dirname(fileURLToPath(import.meta.url)), '..');
const T = mkdtempSync(join(tmpdir(), 'v-md-ui-'));
const PORT = 8857;
const GF = join(T, 'godfather'), CTL = join(T, 'ctl');
const TX_DIR = join(T, 'main/projects', GF.replace(/[^A-Za-z0-9]/g, '-')), TX = join(TX_DIR, 'S1.jsonl');
for (const d of [join(T, 'main/sessions'), GF, join(CTL, 'jobs'), TX_DIR, join(T, 'run/godfather'), join(T, 'state')]) mkdirSync(d, { recursive: true });
writeFileSync(join(T, 'config'), `UI_PORT=${PORT}\nPRESET=engineer\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\n`);
const env = { ...process.env, OPQ_DB: join(T, 'q.db'), OPQ_STATE: join(T, 'state'), OPQ_CONFIG: join(T, 'config'), OPQ_DATA: T, OPQ_NO_KICK: '1', XDG_RUNTIME_DIR: join(T, 'run') };
delete env.OPQ_ROLE; delete env.OPQ_TASK; delete env.OPQ_SESSION;
execFileSync('python3', [join(S, 'tests', 'cards_sample.py')], { env, encoding: 'utf8' });
const fails = [];
const check = (name, ok, got) => { if (!ok) { fails.push(name); console.log('FAIL', name, got !== undefined ? `(got ${JSON.stringify(got).slice(0, 500)})` : ''); } else console.log('ok  ', name); };
const py = (code) => execFileSync('python3', ['-c', `import sys, time, json; sys.path[:0] = [${JSON.stringify(S)}, ${JSON.stringify(join(S, 'tests'))}]; import opq, cc_rows as cc; con = opq.db()\nTX = ${JSON.stringify(TX)}; GF = ${JSON.stringify(GF)}\n${code}`], { env, encoding: 'utf8' }).trim();
const until = async (fn, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise(r => setTimeout(r, 100)); } return false; };

// a long reply of the kind that was hard to read; its shop and labels are made up
const MESSAGE = `Nothing, mostly: I opened all six photos, and the shop is right about the Fern label. That one is our mistake, and our last fix (#19) only partly solved it.

| Label | What I see | Verdict |
|---|---|---|
| **Fern, all 3** | Print 3's border is cut off straight on the right, with the older round corner still showing behind it. Prints 1 and 2 have a patch of the old background near the corner, and a leaf cut in a straight line. | Real bug |
| **Marigold** | The stripe runs over the border's edge, stops in the middle, then starts again lower down. One also ends right beside the price. | Real flaw. I don't know yet if the template or the printer causes it. |
| **Basil, print 2** | The sun icon is inside the border now, but it's small and pushed against the stripe. | Mostly taste, but fixable |

**Likely cause on Fern:** the template makes the text area too short, so the script splits the border and moves the parts to make room. #19 made those splits neater, but they still show where a leaf or a stripe crosses the border.

**My recommendation:** stop hiding the joins. Start with a text area of the right size, and never split the drawing. New drawings may cost more per label, so the plan should price them. I'd also agree a short checklist with the shop, because Basil has been looked at several times already.

**Reply you can send:**
> Thanks, the photos help. You're right about the Fern labels: the border is changed after it is drawn, and that leaves joins you can see. I'm going to fix the cause and not hide the joins again. I'll also look at the broken stripe on Marigold and give the sun on Basil more room. I'll send photos from before and after for the same labels.

Should I queue this as a P1, with a plan for you to approve first? Say **"queue it"**.

Also: #51 needs you to approve the new template (need 88), then say Yes to edit 5, which puts "Test" in A1 of the empty sheet. #54 is finished and waiting for your Approve done.`;

const REPORT = `# Attendance, October against November

Seven schools fell by **more than ten points**. The numbers below are rates, because November
has three fewer school days, and this line is hard-wrapped.

## What I found

| School | October | November | Change | Likely reason |
|:--|--:|--:|--:|---|
| Riverside School | 91% | 74% | -17 | Two teachers on leave from 4 November, no cover arranged |
| Hillside School | 88% | 76% | -12 | Road works; the head says it ends in December |
| Orchard School | 90% | 79% | -11 | Not known |

> The heads of the first two confirmed it by phone.
>
> - Riverside: cover starts Monday
> - Hillside: nothing to do

## What I did

1. Pulled the daily rows with \`attendance_daily\`
   - October: 21 school days
   - November: 18 school days
2. Compared rates:

   \`\`\`sql
   SELECT school, AVG(present) AS rate
   FROM attendance_daily   -- a long line that is wider than a phone: it scrolls in its own box, never the page
   GROUP BY school
   \`\`\`
3. Checked the *outliers* by hand

- [x] Holidays taken out
- [ ] Ask Orchard's head

---

See [the sheet](https://example.com/sheet) and #5. PR #212 has the query.
`;
py(`t = time.time() - 600
cc.append(TX, cc.user_turn("what do you think of the client's screenshots?", t, GF), cc.said(${JSON.stringify(MESSAGE)}, t + 60, GF),
  cc.user_turn("compare these\\n\\n| a | b |\\n|---|---|\\n| C:\\\\_new | 2 |", t + 120, GF), cc.said("Done, both are the same.", t + 130, GF))
con.execute("UPDATE tasks SET report=? WHERE id=6", (${JSON.stringify(REPORT)},)); con.commit()`);
// a page made of Markdown, with a picture of its own (1x1) and one from elsewhere
const pg = join(T, 'notes'); mkdirSync(pg);
writeFileSync(join(pg, 'dot.png'), Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64'));
writeFileSync(join(pg, 'index.md'), REPORT + '\n![the chart](dot.png)\n\n![tracker](https://tracker.example.com/pixel.png)\n\n<script>window.__pwned = 1</script>\n');
execFileSync('python3', [join(S, 'q'), 'page', pg, '--title', 'Attendance notes'], { env: { ...env, OPQ_ROLE: 'worker', OPQ_TASK: '6', OPQ_SESSION: 'q6' }, encoding: 'utf8' });

execFileSync('tmux', ['new-session', '-d', '-s', 'varys', '-x', '160', '-y', '40', `python3 ${join(S, 'tests/fake_varys.py')} ${TX} ${CTL} ${GF}`]);
const pane = Number(execFileSync('tmux', ['list-panes', '-t', 'varys', '-F', '#{pane_pid}'], { encoding: 'utf8' }).trim());
const session = (status) => writeFileSync(join(T, 'main/sessions', `${pane}.json`), JSON.stringify({ pid: pane, sessionId: 'S1', cwd: GF, name: 'varys', status, statusUpdatedAt: Date.now() }));
session('idle');
const LIVE = join(T, 'run/godfather/live.jsonl');
let idx = 0;
const piece = (mid, delta, final = false) => appendFileSync(LIVE, JSON.stringify({ mid, idx: idx++, final, delta, at: Date.now() / 1000 }) + '\n');

const css = existsSync(join(S, 'ui/md.css')) ? readFileSync(join(S, 'ui/md.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '') : '#fff';
check('md.css is there, with no hex colour', !/#[0-9a-fA-F]{3,8}\b/.test(css));
const js = (f) => existsSync(join(S, 'ui', f)) ? readFileSync(join(S, 'ui', f), 'utf8') : 'missing: x.innerHTML =';
check('md.js never writes an HTML string', !/innerHTML|insertAdjacentHTML|outerHTML|document\.write|DOMParser/.test(js('md.js')));
const uiJs = ['page-chat.js', 'page-tasks.js', 'page-people.js'].map(js).join('\n');
check('one renderer: no page splits Markdown itself', !/function (md|markdown)\(/.test(uiJs));

const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: join(SHOTS, name + '.png') }); };
const srv = spawn('python3', [join(S, 'varys-ui')], { env, stdio: 'ignore' });
let browser;
const errors = [], foreign = new Set();
try {
  await until(() => { execFileSync('curl', ['-sf', `http://localhost:${PORT}/v`, '-o', '/dev/null']); return true; });
  browser = await chromium.launch();
  const open = async (hash, theme, opts) => {
    const ctx = await browser.newContext(opts || { viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage(); p.setDefaultTimeout(8000);
    p.on('pageerror', e => errors.push(String(e)));
    p.on('request', r => { const u = new URL(r.url()); if (u.protocol.startsWith('http') && u.hostname !== 'localhost') foreign.add(u.hostname); });
    await p.goto(`http://localhost:${PORT}/?theme=${theme}${hash}`, { waitUntil: 'load' });
    return p;
  };
  const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
  const seeMessage = (p) => p.evaluate(() => { const l = document.querySelector('.chat-log'); l.dispatchEvent(new WheelEvent('wheel', { deltaY: -100 })); l.scrollTop = 0; l.dispatchEvent(new Event('scroll')); });
  const tooWide = (p) => p.evaluate(() => document.documentElement.scrollWidth - innerWidth);

  // ---- the chat: the message itself ----
  const p = await open('#/chat', 'dark');
  await p.waitForSelector('.chat-msg.varys');
  const msg = p.locator('.chat-msg.varys', { hasText: 'Marigold' }).first();
  const t0 = await msg.innerText();
  check('chat: no raw pipes or "|---|"', !/\|/.test(t0), t0.slice(100, 400));
  check('chat: a table with its header and three rows', await msg.locator('table thead th').allInnerTexts().then(x => x.join() === 'Label,What I see,Verdict') && await msg.locator('table tbody tr').count() === 3);
  check('chat: bold inside a cell', await msg.locator('table td strong').first().innerText().catch(() => '') === 'Fern, all 3');
  check('chat: the quote is a quote', /^Thanks, the photos help/.test(await msg.locator('blockquote').innerText().catch(() => '')));
  check('chat: #N still opens its task', await msg.locator('a[href="#/task/19"]').count() === 2 && await msg.locator('a[href="#/task/51"]').count() >= 1);
  const mine = p.locator('.chat-msg.you', { hasText: 'compare these' });
  check('chat: a table you paste is a table too, its backslash kept', /C:\\_new/.test(await mine.locator('table td').first().innerText().catch(() => '')));
  await seeMessage(p); await shot(p, 'chat-desk-dark');
  const lp = await open('#/chat', 'light'); await lp.waitForSelector('.chat-msg.varys'); await seeMessage(lp); await shot(lp, 'chat-desk-light'); await lp.close();
  for (const theme of ['dark', 'light']) {
    const m = await open('#/chat', theme, PHONE); await m.waitForSelector('.chat-msg.varys'); await seeMessage(m);
    check(`phone, ${theme}: the page is not wider than the phone`, await tooWide(m) <= 0, await tooWide(m));
    const box = await m.evaluate(() => { const b = document.querySelector('.md-table'); if (!b) return null; const r = b.getBoundingClientRect(); const td = b.querySelectorAll('td')[1].getBoundingClientRect(); return { right: r.right, scrolls: b.scrollWidth > b.clientWidth, col: td.width }; });
    check(`phone, ${theme}: the table scrolls in its own box, its sentences wide enough to read`, !!box && box.right <= 390 && box.scrolls && box.col >= 140, box);
    await shot(m, `chat-phone-${theme}`); await m.close();
  }

  // ---- the reply as it is written ----
  session('busy');
  await p.evaluate(() => { window.__raw = []; window.__tables = new Set(); new MutationObserver(() => { const n = document.querySelector('.chat-live .chat-bubble'); if (!n) return;
    if (/\||\*\*/.test(n.innerText)) window.__raw.push(n.innerText.slice(0, 200)); const t = n.querySelector('table'); if (t) window.__tables.add(t); })
    .observe(document.querySelector('.chat-log'), { childList: true, subtree: true, characterData: true }); });
  const long = (n) => Array.from({ length: n }, () => 'Two more teachers opened a lesson plan than in the week before that one');
  const row = (...c) => `| ${c.join(' | ')} |\n`;  // five columns of sentences: wider than the bubble, so its box scrolls
  const wide = ['Here is the count.\n', '\n', row('Region', 'Teachers', ...long(4)), '|---|--:|---|---|---|---|\n',
    ...['Riverside', 'Hillside', 'Orchard', 'Lakeside'].map((r, i) => row(r, i + 10, ...long(4)))];
  let rows = [];
  for (const [i, line] of wide.entries()) {
    piece('m1', line);
    await until(async () => (await p.locator('.chat-live').count()) > 0, 3000);
    await p.waitForTimeout(350);
    rows.push(await p.locator('.chat-live tbody tr').count());
    if (i === 5) await p.evaluate(() => { const b = document.querySelector('.chat-live .md-table'); if (b) b.scrollLeft = 60; });
  }
  check('live: the table grows a whole row at a time', JSON.stringify(rows) === '[0,0,0,0,1,2,3,4]', rows);
  check('live: never a raw pipe or **', (await p.evaluate(() => window.__raw)).length === 0, await p.evaluate(() => window.__raw.slice(0, 2)));
  check('live: one table node from its first row to its last (nothing flashes)', await p.evaluate(() => window.__tables.size) === 1, await p.evaluate(() => window.__tables.size));
  check('live: the table stays where it was scrolled', await p.evaluate(() => (document.querySelector('.chat-live .md-table') || {}).scrollLeft) === 60);
  check('live: one caret', await p.locator('.chat-live .chat-caret').count() === 1);
  piece('m1', '\nThat is all.', true); session('idle');
  py(`cc.append(TX, cc.said(${JSON.stringify(wide.join('') + '\nThat is all.')}, None, GF))`);
  check('live: then the reply lands, drawn the same', await until(async () => (await p.locator('.chat-live').count()) === 0 && (await p.locator('.chat-msg.varys', { hasText: 'That is all.' }).locator('tbody tr').count()) === 4));

  // ---- a task's page ----
  for (const [theme, opts, name] of [['dark', null, 'desk-dark'], ['light', null, 'desk-light'], ['dark', PHONE, 'phone-dark'], ['light', PHONE, 'phone-light']]) {
    const r = await open('#/task/6/report', theme, opts); await r.waitForSelector('.task-report');
    if (name === 'desk-dark') {
      check('report: table, nested list, numbered list, task list, quote with a list, code, rule', await r.evaluate(() => { const q = (s) => document.querySelectorAll('.task-report ' + s).length;
        return [q('table tbody tr') === 3, q('ol > li') === 3, q('ol > li > ul > li') === 2, q('li input[type=checkbox]') === 2, q('li input:checked') === 1, q('blockquote ul li') === 2, q('ol pre code') === 1, q('hr') === 1, q('em') === 1]; }).then(x => x.every(Boolean)),
        await r.evaluate(() => (document.querySelector('.task-report') || {}).innerHTML));
      check('report: numbers on the right as the table says', await r.evaluate(() => getComputedStyle(document.querySelector('.task-report td:nth-child(2)')).textAlign).catch(() => '') === 'right');
      check('report: #5 opens task 5, a PR number does not', await r.locator('.task-report a[href="#/task/5"]').count() === 1 && await r.locator('.task-report a[href="#/task/212"]').count() === 0);
    }
    if (opts) check(`${name}: the report is not wider than the phone`, await tooWide(r) <= 0, await tooWide(r));
    await r.evaluate(() => (document.querySelector('.task-report') || document.body).scrollIntoView()); await shot(r, 'report-' + name);
    await r.goto(`http://localhost:${PORT}/?theme=${theme}#/task/6/files/report.md`); await r.waitForSelector('.task-fbody');
    if (name === 'desk-dark') {
      check('files: report.md is drawn', await r.locator('.task-fbody table tbody tr').count() === 3);
      await r.click('.task-fbar button:has-text("Source")').catch(() => {});
      check('files: Source shows its lines', /\| Riverside School/.test(await r.locator('.task-code').innerText().catch(() => '')));
      await r.click('.task-fbar button:has-text("Source")').catch(() => {});
      check('files: and back', await r.locator('.task-fbody table').count() === 1);
    }
    if (opts) check(`${name}: report.md is not wider than the phone`, await tooWide(r) <= 0, await tooWide(r));
    await shot(r, 'mdfile-' + name);
    if (name === 'desk-dark') {
      await r.goto(`http://localhost:${PORT}/?theme=${theme}#/task/6/files/page%3Aattendance-notes`);
      check('files: a page\'s .md is drawn', await until(async () => await r.locator('.task-fbody table tbody tr').count() === 3), await r.locator('.task-fview').innerText());
      check('… its own picture shows, one from elsewhere is only a link', await r.locator('.task-fbody img').count() === 1 && await r.locator('.task-fbody a[href="https://tracker.example.com/pixel.png"]').count() === 1);
      check('… its picture loads', await until(() => r.evaluate(() => document.querySelector('.task-fbody img').naturalWidth === 1)));
      check('… its script is text', /<script>/.test(await r.locator('.task-fbody').innerText()) && !(await r.evaluate(() => window.__pwned)));
      check('… its tab opens drawn, not as raw text', /#\/task\/6\/files\/page/.test(await r.locator('.task-fbar a:has-text("Open in a tab")').getAttribute('href')));
    }
    await r.context().close();
  }

  // ---- the renderer ----
  const md = (text, o) => p.evaluate(([t, o]) => { const n = window.V.md(t, o || {}); return n.innerHTML.replace(/ dir="auto"/g, '').replace(/ (target|rel|title)="[^"]*"/g, ''); }, [text, o]).catch(e => String(e));
  const is = async (name, text, want, o) => { const got = await md(text, o); check('md: ' + name, got === want, got); };
  await is('three levels of bullets', '- a\n  - b\n    - c\n- d', '<ul><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li><li>d</li></ul>');
  await is('bullets two in under a number', '1. a\n  - b\n    - c\n2. d', '<ol><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li><li>d</li></ol>');
  await is('a number list goes on after code', '1. a\n\n```\nx\n```\n\n2. b', '<ol><li>a</li></ol><pre><code>x</code></pre><ol start="2" style="--md-from: 1;"><li>b</li></ol>');
  await is('an item with two paragraphs', '- a\n\n  b\n- c', '<ul><li><p>a</p><p>b</p></li><li>c</li></ul>');
  await is('a year at a line\'s start is not a list', 'It began in\n2024. Then', '<p>It began in 2024. Then</p>');
  await is('a wrapped line flows', 'a\nb', '<p>a b</p>');
  await is('… and in chat stays', 'a\nb', '<p>a\nb</p>', { breaks: true });
  await is('quotes in quotes', '> a\n>> b', '<blockquote><p>a</p><blockquote><p>b</p></blockquote></blockquote>');
  await is('a fence that never closes', '```js\nif (a) {', '<pre><code>if (a) {</code></pre>');
  await is('code keeps what looks like Markdown', '`**a** | <b>` and ``a`b``', '<p><code>**a** | &lt;b&gt;</code> and <code>a`b</code></p>');
  await is('bold, italic, both, struck', '**a** *b* _c_ ***d*** ~~e~~', '<p><strong>a</strong> <em>b</em> <em>c</em> <strong><em>d</em></strong> <del>e</del></p>');
  await is('italic inside bold', '**a *b***', '<p><strong>a <em>b</em></strong></p>');
  await is('names, sums and globs stay as they are', 'snake_case_name 5*3*2 a * b * c ~5 src/*.js and lib/*.ts', '<p>snake_case_name 5*3*2 a * b * c ~5 src/*.js and lib/*.ts</p>');
  await is('an escaped mark', '\\*not italic\\*', '<p>*not italic*</p>');
  await is('an address ends before the full stop, keeps its brackets', 'See https://e.org/a_(b). (https://e.org/c)', '<p>See <a href="https://e.org/a_(b)">https://e.org/a_(b)</a>. (<a href="https://e.org/c">https://e.org/c</a>)</p>');
  await is('a file\'s path is words, not a dead link', '[the page](ui/page-chat.js:12)', '<p><span>the page (ui/page-chat.js:12)</span></p>');
  const td = (...c) => c.map(x => `<td class="md-c1">${x}</td>`).join('');
  await is('a table: short and long rows lose no words, a pipe in code or escaped stays', 'a | b\n--- | ---\n1\n', '<div class="md-table"><table><thead><tr><th class="md-c1">a</th><th class="md-c1">b</th></tr></thead><tbody></tbody></table></div><p>1</p>');
  await is('… rows', '| a | b |\n|---|---|\n| 1 |\n| 1 | 2 | 3 |\n| `x|y` | p\\|q |\n| 1<br>2 | |\nafter',
    '<div class="md-table"><table><thead><tr><th class="md-c1">a</th><th class="md-c1">b</th></tr></thead><tbody>' + [td('1', ''), td('1', '2 | 3'), td('<code>x|y</code>', 'p|q'), td('1<br>2', '')].map(r => `<tr>${r}</tr>`).join('') + '</tbody></table></div><p>after</p>');
  await is('a line with a pipe is not a table', 'a | b\nc | d', '<p>a | b c | d</p>');
  await is('tags are text', '<img src=x onerror=alert(1)> <b>x</b>', '<p>&lt;img src=x onerror=alert(1)&gt; &lt;b&gt;x&lt;/b&gt;</p>');
  for (const u of ['javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'data:text/html,x', 'file:///etc/passwd', '//evil.example/x', '\\\\evil\\x', 'vbscript:x'])
    for (const o of [{}, { base: '/pages/6/x/index.md' }]) { const g = await md(`[a](${u}) ![b](${u})`, o); check(`md: no link or picture to ${u}${o.base ? ' in a page' : ''}`, !/<a|<img/.test(g), g); }
  check('md: a page\'s relative link can\'t leave its folder', !/<a|<img/.test(await md('[a](../../../api/state) ![b](../y/z.png) [c](%2e%2e/%2e%2e/api/x)', { base: '/pages/6/x/index.md' })), await md('[a](../../../api/state) ![b](../y/z.png) [c](%2e%2e/%2e%2e/api/x)', { base: '/pages/6/x/index.md' }));
  check('md: a picture from elsewhere is never loaded', !/<img/.test(await md('![x](https://evil.example/p.png) [image: /tmp/other.png]', { pics: true })));
  check('md: our own attached picture shows', /<img src="\/api\/image\/20261224-185008-1fccbf3e7783.png"/.test(await md('look [image: /x/images/20261224-185008-1fccbf3e7783.png]', { pics: true })));
  // hostile lengths end quickly
  const slow = await p.evaluate(() => { const t = performance.now(); const N = 20000;
    for (const s of ['*a '.repeat(N), '['.repeat(N), '`a``b'.repeat(N / 4), '>'.repeat(N), '**a _b ~~c '.repeat(N / 4), '|'.repeat(N) + '\n' + '|-'.repeat(N / 40) + '|', '- '.repeat(N / 4), '![a]('.repeat(N / 4), '<'.repeat(N), Array.from({ length: 300 }, (_, i) => ' '.repeat(i * 2) + '- x').join('\n')]) window.V.md(s, { breaks: true, refs: true, pics: true, live: true });
    return performance.now() - t; }).catch(e => String(e));
  check('md: hostile text of 20,000 marks is drawn in under 3 s', slow < 3000, slow);
  // every prefix of the message, as if it arrived letter by letter: nothing raw shows
  const raw = await p.evaluate((M) => { const bad = []; const box = document.createElement('div'); document.body.append(box); const text = M.slice(0, M.indexOf('**My rec')) + M.slice(M.indexOf('**Reply'));
    for (let i = 1; i <= text.length; i++) { const n = window.V.md(text.slice(0, i), { breaks: true, refs: true, live: true }); box.replaceChildren(n); if (/\||\*\*|---|^>/m.test(n.innerText)) bad.push(text.slice(Math.max(0, i - 40), i)); if (n.querySelectorAll('.chat-caret').length !== 1) bad.push('caret ' + i); }
    box.remove(); return bad; }, MESSAGE).catch(e => [String(e)]);
  check('md: cut at any letter, the message never shows a raw mark', raw.length === 0, raw.slice(0, 6));

  check('no page error', errors.length === 0, errors);
  check('nothing asked another host', foreign.size === 0, [...foreign]);
} catch (e) { fails.push(String(e)); console.log('FAIL', e); }
finally {
  if (browser) await browser.close();
  srv.kill(); try { execFileSync('tmux', ['kill-server']); } catch { /* gone */ }
  rmSync(T, { recursive: true, force: true });
}
console.log(fails.length ? `\n${fails.length} failed` : '\nall passed');
process.exit(fails.length ? 1 : 0);
