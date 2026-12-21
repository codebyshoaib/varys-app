// phone_env.cjs — what phone_app_ui.mjs and call_mode_ui.mjs share (#197): a throwaway dashboard with the phone link on (a
// made-up tailnet name; nothing of this computer's own Tailscale is read), a stand-in Varys in a tmux pane named
// godfather (fake_godfather.py, as chat_send_ui.mjs uses it), and a few tasks: a plan, a question, a production step,
// one running, one done with a page. Not a test itself (run-ui.sh runs *.mjs only).
const { spawn, execFileSync } = require('node:child_process');
const { mkdtempSync, writeFileSync, readFileSync, rmSync, mkdirSync } = require('node:fs');
const { createHash } = require('node:crypto');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const net = require('node:net');

const S = join(__dirname, '..');
const HOST = 'my-pc.tail1234.ts.net', USER = 'op@example.com';
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

async function setup(name, extraCfg = '') {
  const port = await new Promise(r => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
  const T = mkdtempSync(join(tmpdir(), name + '-'));
  const GF = join(T, 'godfather'), CTL = join(T, 'ctl');
  const TX_DIR = join(T, 'main/projects', GF.replace(/[^A-Za-z0-9]/g, '-'));
  const TX = join(TX_DIR, 'S1.jsonl');
  for (const d of [join(T, 'main/sessions'), GF, join(CTL, 'jobs'), TX_DIR]) mkdirSync(d, { recursive: true });
  writeFileSync(join(T, 'config'), `UI_PORT=${port}\nACCOUNTS=main=${T}/main\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\nPRESET=engineer\n`
    + `REMOTE=tailscale\nREMOTE_HOST=${HOST}\nREMOTE_USER=${USER}\n${extraCfg}`);
  const env = { ...process.env, OPQ_DB: `${T}/q.db`, OPQ_STATE: `${T}/state`, OPQ_CONFIG: `${T}/config`, OPQ_DATA: T, OPQ_NO_KICK: '1', OPQ_NO_PUSH: '1',
    OPQ_REMOTE_ORIGIN: `http://${HOST}:${port}` };
  const py = (code) => execFileSync('python3', ['-c', `import sys, time, json; sys.path.insert(0, ${JSON.stringify(join(S, 'tests'))}); sys.path.insert(0, ${JSON.stringify(S)}); import cc_rows as cc\n${code}`], { env }).toString();
  py(`t = time.time() - 300
cc.append(${JSON.stringify(TX)}, cc.user_turn("morning", t, ${JSON.stringify(GF)}), cc.said("Morning. Two tasks are running.", t + 5, ${JSON.stringify(GF)}))
import opq
con = opq.db()
def task(title, status, **kw):
    return con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, size, plan_summary, started_at, finished_at, progress) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (title, title, status, t, t, kw.get("size", "S"), kw.get("summary", ""), kw.get("started"), kw.get("finished"), kw.get("progress"))).lastrowid
p = task("Weekly usage chart", "plan_ready", summary="What: One chart of active users by region, each Monday\\nWhy: asked for it")
opq.event(con, p, "planned", "x")
q = task("Flaky checkout test", "parked")
con.execute("UPDATE tasks SET park_reason=?, ask=?, card=? WHERE id=?", ("Skip it on CI until fixed, or keep it blocking?", "Skip the flaky test on CI?",
            json.dumps({"question": {"ask": "Skip the flaky test on CI?", "why": "It failed twice more today", "options": ["Skip until fixed", "Keep blocking"]}}), q))
n = task("Switch the CDN flag", "parked")
con.execute("INSERT INTO needs(task_id, session, category, action, status, created_at, kind, ask, risk, touches, yes_does, undo) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, "w", "production", "production: switch the CDN flag on staging", "open", t, "production", "Switch the CDN flag on staging", "contained",
             "the image bucket", "staging serves images from the CDN", "switch the flag back"))
r = task("Nightly backup check", "running", started=t, progress="checking last night's files")
d = task("Export the monthly report", "done", finished=time.time() - 60)
con.execute("INSERT INTO artifacts(task_id, path, title, status, url, created_at, done_at) VALUES (?,?,?,?,?,?,?)",
            (d, "/x/report.html", "Monthly report", "done", "https://claude.ai/artifact/abc123", time.time() - 50, time.time() - 50))
print(json.dumps({"plan": p, "question": q, "need": n, "running": r, "done": d}))`);
  const ids = JSON.parse(py(`import opq, json
con = opq.db()
rows = {r["title"]: r["id"] for r in con.execute("SELECT id, title FROM tasks")}
print(json.dumps({"plan": rows["Weekly usage chart"], "question": rows["Flaky checkout test"], "need": rows["Switch the CDN flag"], "running": rows["Nightly backup check"], "done": rows["Export the monthly report"]}))`));
  execFileSync('tmux', ['new-session', '-d', '-s', 'godfather', '-x', '160', '-y', '40', `python3 ${join(S, 'tests/fake_godfather.py')} ${TX} ${CTL} ${GF}`]);
  const pane = execFileSync('tmux', ['list-panes', '-t', '=varys', '-F', '#{pane_pid}']).toString().trim();
  writeFileSync(join(T, 'main/sessions', `${pane}.json`), JSON.stringify({ pid: Number(pane), sessionId: 'S1', cwd: GF, status: 'idle' }));
  const plan = (text, ...jobs) => writeFileSync(join(CTL, 'jobs', createHash('sha1').update(text.replace(/\s+/g, ' ').trim()).digest('hex') + '.json'), JSON.stringify(jobs));
  const got = () => { try { return readFileSync(join(CTL, 'got.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)); } catch { return []; } };
  const say = (text) => py(`cc.append(${JSON.stringify(TX)}, cc.said(${JSON.stringify(text)}, None, ${JSON.stringify(GF)}))`);
  const ui = spawn('python3', [join(S, 'godfather-ui')], { env, stdio: 'ignore' });
  const base = `http://localhost:${port}`;
  for (let i = 0; i < 80; i++) { try { if ((await fetch(base + '/api/health')).ok) break; } catch {} await sleep(250); }
  const token = readFileSync(join(T, 'ui-token'), 'utf8').trim();
  const desk = async (path, body) => (await fetch(base + path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Varys-Token': token },
    body: JSON.stringify(body) })).json();
  const stop = () => { ui.kill(); try { execFileSync('tmux', ['kill-session', '-t', '=varys'], { stdio: 'ignore' }); } catch {} rmSync(T, { recursive: true, force: true }); };
  return { T, port, base, env, py, ids, plan, got, say, desk, stop, HOST, USER, remoteBase: `http://${HOST}:${port}`, GF, TX };
}

// #215: a real day's worth on top: 7 more decisions with real-length words and three-digit numbers (10 in all), and a
// long chat, so the strip, the cards and the chat are as wide and as long as they get on the operator's phone
function fullDay(E) {
  E.py(`t = time.time() - 3600
import opq
con = opq.db()
def task(i, title, status, **kw):
    con.execute("INSERT INTO tasks(id, title, body, status, created_at, updated_at, size, plan_summary, prio) VALUES (?,?,?,?,?,?,?,?,?)",
                (i, title, title, status, t, t, kw.get("size", "M"), kw.get("summary", ""), kw.get("prio", 2)))
    return i
p = task(201, "Weekly usage chart: one chart of active users by region, refreshed every Monday morning", "plan_ready",
         summary="What: One chart of active users by region, refreshed every Monday morning before the team meeting\\nWhy: asked for it in the review")
task(205, "Move the nightly exports to the new storage bucket and keep a week of copies", "plan_ready", summary="What: Move the nightly exports to the new bucket\\nWhy: the old one is full")
q = task(195, "Flaky checkout test on CI keeps failing the release pipeline", "parked")
con.execute("UPDATE tasks SET park_reason=?, ask=?, card=? WHERE id=?", ("Skip it on CI until it is fixed, or keep it blocking every release?", "Skip the flaky checkout test on CI until it is fixed?",
            json.dumps({"question": {"ask": "Skip the flaky checkout test on CI until it is fixed?", "why": "It failed twice more today, both times on the payment step", "options": ["Skip until fixed", "Keep blocking", "Quarantine it for a week"]}}), q))
q2 = task(163, "Account pool: which of the five fixes ship first", "parked")
con.execute("UPDATE tasks SET park_reason=?, ask=?, card=? WHERE id=?", ("Which two of the five fixes should ship first?", "Which two of the five pool fixes should ship first?",
            json.dumps({"question": {"ask": "Which two of the five pool fixes should ship first?", "why": "Two are small and safe; three need a restart", "options": ["The two small ones", "All five together"]}}), q2))
for i, title, risk in ((209, "Switch the CDN flag for the image bucket on production", "contained"), (199, "Send the weekly report to the partner team's channel", "low"),
                       (197, "Write the new opening hours into the production database", "wide")):
    task(i, title, "parked")
    con.execute("INSERT INTO needs(task_id, session, category, action, status, created_at, kind, ask, risk, touches, yes_does, undo) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (i, "w", "production", "production: " + title, "open", t, "production", title, risk, "the image bucket and the CDN cache", "production serves images from the CDN", "switch the flag back"))
GF = ${JSON.stringify(E.GF)}
TX = ${JSON.stringify(E.TX)}
for k in range(14):
    cc.append(TX, cc.user_turn("anything waiting on me? and how is the backup check doing this morning, is it done yet", t + 60 * k, GF),
              cc.said("Four things wait on you: the CDN switch passed staging and waits for your OK; the weekly chart plan is ready; the flaky test failed twice more; the backup check is 70% done and should finish in about ten minutes.", t + 60 * k + 20, GF))
con.commit()`);
}

function harness() {
  let fails = 0;
  const check = (name, ok, got) => { if (ok) console.log('ok  ', name); else { fails++; console.log('FAIL', name, got === undefined ? '' : JSON.stringify(got).slice(0, 400)); } };
  const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch {} await sleep(150); } return false; };
  return { check, waitFor, sleep, fails: () => fails };
}

// #310: "stuff is cropped at random places": what is cut off or spills out of its box, on what shows under the roots:
//   cut     text its box cuts (overflow hidden or clip, an ellipsis) with no title that says it in full
//   spills  a child in the flow that runs past its box's bottom or right edge (a row squashed by its scroller: the blocks
//           of one lane drawn over the next, a two-line title cut in half)
//   off     anything past the screen's edge that no sideways scroller holds
// The 3D table (#scene: a projection), svg, the hidden and what is scrolled out of sight are left out.
const clipped = (page, roots) => page.evaluate((roots) => {
  const out = [], W = innerWidth, H = innerHeight;
  const name = (e) => `${e.tagName.toLowerCase()}${e.id ? '#' + e.id : ''}${typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\s+/).join('.') : ''}`
    + ` "${(e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 28)}"`;
  const shows = (e, b) => b.width > 0 && b.height > 0 && getComputedStyle(e).visibility !== 'hidden' && b.bottom > 0 && b.top < H;
  const hasText = (e) => [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
  const cuts = (v) => v === 'hidden' || v === 'clip';
  const scrolls = (v) => v === 'auto' || v === 'scroll';
  const heldX = (e) => { for (let p = e.parentElement; p; p = p.parentElement) if (scrolls(getComputedStyle(p).overflowX)) return true; return false; };
  // the part of the box a scroller shows: a child scrolled out of its scroller isn't cut
  const inView = (e, b) => { for (let p = e.parentElement; p; p = p.parentElement) { const s = getComputedStyle(p);
    if (scrolls(s.overflowY) || scrolls(s.overflowX)) { const r = p.getBoundingClientRect(); if (b.bottom <= r.top + 1 || b.top >= r.bottom - 1) return false; } } return true; };
  const seen = new Set();
  for (const sel of roots) for (const root of document.querySelectorAll(sel)) for (const e of [root, ...root.querySelectorAll('*')]) {
    if (seen.has(e)) continue; seen.add(e);
    if (e.closest('[hidden], svg, #scene, script, style, template') || e.matches('dialog:not([open]), dialog:not([open]) *')) continue;
    const fold = e.parentElement && e.parentElement.closest('details:not([open])');  // a closed fold shows its summary only
    if (fold && !e.closest('summary')) continue;
    const b = e.getBoundingClientRect(), cs = getComputedStyle(e);
    if (!shows(e, b) || !inView(e, b) || cs.display === 'contents') continue;
    if (hasText(e) && !e.closest('[title]')) {
      if ((cuts(cs.overflowX) || cs.textOverflow === 'ellipsis') && e.scrollWidth > e.clientWidth + 1) out.push(`cut ${name(e)} ${e.scrollWidth}>${e.clientWidth}`);
      else if (cuts(cs.overflowY) && e.scrollHeight > e.clientHeight + 1) out.push(`cut ${name(e)} ${e.scrollHeight}>${e.clientHeight} high`);
    }
    if (!scrolls(cs.overflowY) && !cuts(cs.overflowY) && cs.display !== 'inline') {
      const bb = b.bottom - parseFloat(cs.borderBottomWidth), br = b.right - parseFloat(cs.borderRightWidth);
      for (const c of e.children) {
        const k = getComputedStyle(c);
        if (k.position === 'absolute' || k.position === 'fixed' || k.display === 'none' || c.matches('svg, dialog')) continue;
        if (e.matches('details:not([open])') && !c.matches('summary')) continue;
        const r = c.getBoundingClientRect();
        if (!r.width || !r.height) continue;
        if (r.bottom - bb > 2) out.push(`spills ${name(c)} ${Math.round(r.bottom - bb)}px below ${name(e)}`);
        else if (r.right - br > 2 && !scrolls(cs.overflowX)) out.push(`spills ${name(c)} ${Math.round(r.right - br)}px right of ${name(e)}`);
      }
    }
    if ((b.right > W + 1 || b.left < -1) && !heldX(e) && cs.position !== 'fixed') out.push(`off ${name(e)} ${Math.round(b.left)}..${Math.round(b.right)} of ${W}`);
  }
  return [...new Set(out)];
}, roots);

module.exports = { setup, harness, fullDay, clipped, HOST, USER, S };
