import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// chat_view.mjs — is the dashboard chat the terminal's conversation, and is it easy to read?
// Loads / and /3d with a fixed conversation (the /api/chat reply is stubbed, so it runs the same
// on any day): yesterday's request, a night of identical timer reminders with short replies, the
// "you're back" digest, then a fresh exchange. In each view it checks:
//   1. every line is on screen with a real height, and the log opens at the newest message;
//   2. step lines are worded like the terminal's ("Ran 2 shell commands, read 1 file");
//   3. the night's 14 identical reminders fold into one row (count + the latest reply), which opens;
//   4. every Varys turn is labelled with its name and time; days are divided;
//   5. replies read comfortably: >= 14px, line height >= 1.5, a text column >= 560px wide at
//      1440px, list items spaced apart;
//   6. the chat lives in a roomy popup: on the classic view a Varys card in the side column shows the latest
//      reply and opens it; in the 3D view (#132) the conversation itself fills the side and ⤢ opens the popup; Esc
//      closes it (the 3D side has it back); on a phone it fills the screen;
//   7. each kind of line has its own colour: Varys, you, the timer, the steps.
//
//   node tests/chat_view.mjs [base-url]        (default http://localhost:8775)
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base = (process.argv[2] || 'http://localhost:8775').replace(/\/$/, '');

const at = (d, h, m) => new Date(Date.UTC(2026, 10, d, h, m)).toISOString();
const POKE = '[queue] plan ready #7: q show <id>, then put the summary to the operator for approval.';
const LIST = '1. **#7:** the release notes page. It lists 6 changes that went live from 30 Oct to 2 Nov, plus the other changes that shipped then. Approve?\n2. **#6 login bug:** the quick fix is still unset. Set `RETRY_OFF=1` on the two background workers.';
const lines = [
  { id: 'y1', role: 'you', text: 'add a page listing what changes went live since Friday', at: at(2, 9, 0) },
  { id: 'y1a', role: 'tool', text: 'Bash: q add "release notes page"', at: at(2, 9, 0) },
  { id: 'y1b', role: 'tool', text: 'Bash: q status', at: at(2, 9, 0) },
  { id: 'y1c', role: 'tool', text: 'Read: /srv/x/NOTEBOOK.md', at: at(2, 9, 0) },
  { id: 'g1', role: 'godfather', text: 'Queued as #7. A planner will write the plan within a few minutes.\n\n' + LIST, at: at(2, 9, 1) },
];
for (let i = 0; i < 14; i++) {
  lines.push({ id: `q${i}`, role: 'queue', text: POKE, at: at(2, 19 + Math.floor(i / 3), (i % 3) * 20) });
  lines.push({ id: `t${i}`, role: 'tool', text: 'Bash: q log 7 -n 1', at: at(2, 19 + Math.floor(i / 3), (i % 3) * 20) });
  lines.push({ id: `n${i}`, role: 'godfather', text: `No change ${i}: #7 is still waiting for your approval, and you're still away.`, at: at(2, 19 + Math.floor(i / 3), (i % 3) * 20 + 1) });
}
lines.push(
  { id: 'back', role: 'queue', text: "[queue] the operator is back: one short digest (what finished, what needs them, what's running).", at: at(3, 5, 12) },
  { id: 'back-t', role: 'tool', text: 'Bash: q status', at: at(3, 5, 12) },
  { id: 'back-g', role: 'godfather', text: 'Welcome back. Nothing new has finished and nothing is running. Two things are waiting on you:\n\n' + LIST, at: at(3, 5, 13) },
  { id: 'y2', role: 'you', text: 'why so many reminders?', at: at(3, 5, 20) },
  { id: 'y2t', role: 'tool', text: 'Bash: q log -n 40', at: at(3, 5, 20) },
  { id: 'last', role: 'godfather', text: 'NEWEST: the timer re-sends the reminder on every tick while a plan waits.', at: at(3, 5, 21) },
);
const chat = { state: 'idle', context: { pct: 10 }, lines };

const fails = [];
const browser = await chromium.launch();
for (const path of ['/text', '/3d']) {
  const name = path === '/text' ? 'classic' : '3d';
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.route('**/api/chat', r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(chat) }));
  await page.goto(base + path, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(3000);  // the state poll fills the side panels after the chat has drawn
  const fill = name === '3d', opener = fill ? '#side .gfc-big' : '.gf-dock';
  if (fill) {  // #132: the conversation fills the 3D side, newest in view; ⤢ opens it large
    const side = await page.evaluate(() => { const l = document.querySelector('#side #chat-log'); if (!l) return null;
      const g = [...l.querySelectorAll('.cl-turn.gf')].pop(), lr = l.getBoundingClientRect(), gr = g ? g.getBoundingClientRect() : null;
      return { h: Math.round(lr.height), newest: !!g && /NEWEST/.test(g.textContent) && gr.bottom <= lr.bottom + 2 && gr.top >= lr.top - 2 }; });
    if (!side) { fails.push('3d: the conversation is not in the side'); await page.close(); continue; }
    if (side.h < 400 || !side.newest) fails.push(`3d: the side should hold the conversation, open at the newest; got ${JSON.stringify(side)}`);
  } else {
    const dock = await page.evaluate(() => { const d = document.querySelector('.gf-dock'); return d ? d.textContent : null; });
    if (dock === null) { fails.push(`${name}: no Varys card to open the chat from`); await page.close(); continue; }
    if (!/NEWEST/.test(dock)) fails.push(`${name}: the Varys card doesn't show the latest reply`);
  }
  await page.click(opener);
  await page.waitForTimeout(900);
  const isOpen = await page.evaluate(() => !!document.querySelector('dialog#gf-chat[open]'));
  if (!isOpen) { fails.push(`${name}: clicking ${fill ? '⤢' : 'the card'} doesn't open the chat`); await page.close(); continue; }
  const r = await page.evaluate(() => {
    const log = document.getElementById('chat-log');
    const shown = (el) => !el.closest('details:not([open]) > :not(summary)');
    const rows = [...log.children].filter(c => !c.classList.contains("cl-pillwrap"));
    const gf = [...log.querySelectorAll('.cl-turn.gf')];
    const newest = gf[gf.length - 1];
    const lr = log.getBoundingClientRect(), nr = newest ? newest.getBoundingClientRect() : { top: -1, bottom: 1e9 };
    const longBody = gf.map(t => t.querySelector('.cl-body')).find(b => b && b.querySelector('ol'));
    const cs = longBody && getComputedStyle(longBody);
    const lis = longBody ? [...longBody.querySelectorAll('li')] : [];
    const folds = [...log.querySelectorAll('.cl-fold')];
    return {
      flat: rows.filter(m => m.getBoundingClientRect().height < 8).map(m => m.className + ': ' + m.textContent.slice(0, 50)),
      newestVisible: !!newest && newest.textContent.includes('NEWEST') && nr.bottom <= lr.bottom + 2 && nr.top >= lr.top - 2,
      gapBelow: Math.round(log.scrollHeight - log.scrollTop - log.clientHeight),
      steps: [...log.querySelectorAll('.cl-steps')].filter(shown).map(s => s.textContent),
      folds: folds.map(f => f.querySelector('summary')?.textContent || f.textContent.slice(0, 80)),
      unlabelled: gf.filter(t => !/Varys/.test(t.querySelector('.cl-who')?.textContent || '') || !/\d{1,2}:\d{2}/.test(t.querySelector('.cl-who')?.textContent || '')).length,
      gfTurns: gf.length,
      days: log.querySelectorAll('.cl-day').length,
      font: cs ? parseFloat(cs.fontSize) : 0,
      lead: cs ? parseFloat(cs.lineHeight) / parseFloat(cs.fontSize) : 0,
      measure: longBody ? Math.round(longBody.getBoundingClientRect().width) : 0,
      liGap: lis.length > 1 ? Math.round(lis[1].getBoundingClientRect().top - lis[0].getBoundingClientRect().bottom) : -1,
      colours: (() => {
        const cs = (sel, prop) => { const e = log.querySelector(sel); return e ? getComputedStyle(e)[prop] : 'none'; };
        return { gfRail: cs('.cl-turn.gf', 'borderLeftColor'), gfBg: cs('.cl-turn.gf', 'backgroundColor'), gfName: cs('.cl-turn.gf .cl-who b', 'color'),
          youBg: cs('.cl-turn.you .cl-body', 'backgroundColor'), youName: cs('.cl-turn.you .cl-who b', 'color'),
          timerRail: cs('.cl-bg', 'borderLeftColor'), timerBg: cs('.cl-bg', 'backgroundColor'), steps: cs('.cl-steps', 'color') };
      })(),
    };
  });
  if (!r) { fails.push(`${name}: no chat log`); await page.close(); continue; }
  if (r.flat.length) fails.push(`${name}: ${r.flat.length} chat rows have no height, e.g. ${r.flat[0]}`);
  if (!r.newestVisible) fails.push(`${name}: does not open at the newest message (${r.gapBelow}px below)`);
  const want = ['Ran 2 shell commands, read 1 file', 'Ran 1 shell command'];
  if (r.steps[0] !== want[0] || r.steps[r.steps.length - 1] !== want[1]) fails.push(`${name}: step lines "${r.steps[0]}" … "${r.steps[r.steps.length - 1]}", want "${want[0]}" … "${want[1]}"`);
  if (r.folds.length !== 1 || !/14×/.test(r.folds[0] || '') || !/No change 13/.test(r.folds[0] || '')) fails.push(`${name}: the 14 identical reminders should fold into one row with "14×" and the latest reply; got ${JSON.stringify(r.folds)}`);
  if (!r.gfTurns || r.unlabelled) fails.push(`${name}: ${r.unlabelled} of ${r.gfTurns} Varys turns lack a "Varys · time" label`);
  if (r.days < 2) fails.push(`${name}: ${r.days} day dividers, want 2 (2 Nov and 3 Nov)`);
  if (r.font < 14 || r.lead < 1.5) fails.push(`${name}: reply text ${r.font}px at line height ${r.lead.toFixed(2)}, want >= 14px and >= 1.5`);
  if (r.measure < 560) fails.push(`${name}: reply text column ${r.measure}px wide, want >= 560px at a 1440px window`);
  const c = r.colours, clear = (x) => !x || x === 'none' || x === 'rgba(0, 0, 0, 0)' || x === 'transparent';
  if (clear(c.gfBg) || clear(c.youBg) || clear(c.timerBg) || c.gfBg === c.youBg || c.gfBg === c.timerBg || c.youBg === c.timerBg)
    fails.push(`${name}: Varys, you and the timer need their own fills; got ${JSON.stringify([c.gfBg, c.youBg, c.timerBg])}`);
  if (c.gfRail === c.timerRail || c.gfName === c.youName) fails.push(`${name}: Varys's rail and name colour must differ from the timer's and yours; got ${JSON.stringify(c)}`);
  if (r.liGap < 3) fails.push(`${name}: list items ${r.liGap}px apart, want >= 3px`);
  // the fold opens to show each reminder
  const opened = await page.evaluate(() => {
    const f = document.querySelector('#chat-log .cl-fold');
    if (!f) return -1;
    f.querySelector('summary').click();
    return [...f.querySelectorAll('.cl-fold-row')].filter(x => x.getBoundingClientRect().height > 0).length;
  });
  if (opened !== 14) fails.push(`${name}: opening the fold shows ${opened} reminders, want 14`);
  await page.keyboard.press('Escape'); await page.keyboard.press('Escape'); await page.waitForTimeout(300);  // #359: the first Esc leaves the chat box, the second closes the chat
  if (await page.evaluate(() => !!document.querySelector('dialog#gf-chat[open]'))) fails.push(`${name}: Esc doesn't close the chat`);
  if (fill && !(await page.evaluate(() => !!document.querySelector('#side #chat-log')))) fails.push('3d: closing the large chat should put it back in the side');
  await page.setViewportSize({ width: 390, height: 844 }); await page.waitForTimeout(400);
  await page.click(opener); await page.waitForTimeout(600);
  const phone = await page.evaluate(() => { const d = document.querySelector('dialog#gf-chat[open]'); if (!d) return null; const b = d.getBoundingClientRect(); return [Math.round(b.width), Math.round(b.height)]; });
  if (!phone || phone[0] < 386 || phone[1] < 800) fails.push(`${name}: on a phone the chat should fill the screen; got ${JSON.stringify(phone)}`);
  if (errors.length) fails.push(`${name}: page errors: ${errors.join('; ')}`);
  await page.close();
}
await browser.close();
if (fails.length) { console.log('chat view FAIL\n- ' + fails.join('\n- ')); process.exit(1); }
console.log('chat view ok (classic + 3d: every line visible, opens at the newest, terminal wording, reminders folded, labelled, readable)');
