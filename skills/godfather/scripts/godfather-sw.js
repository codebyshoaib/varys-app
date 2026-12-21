// godfather-sw.js — the dashboard's service worker (/sw.js). It makes the dashboard installable as an app (its own
// window and launcher icon) and, when this computer can't be reached, says so plainly instead of a browser error, and
// keeps trying: the page opens by itself once the dashboard answers (#51).
// The desk's pages and calls always go to the live dashboard. The phone app (/m, #197) is kept for when the phone is
// offline: its page and scripts, and the last state, chat and pages it read (asked with X-Varys-App: m), shown
// read-only. It also shows the phone's notifications (Web Push) and runs a plan's "Approve" from the lock screen.
// #308: the operator's installed phone app opened on a blank page with the private network off on the phone. The page kept for /m
// is only a shell (an empty #app its scripts fill), and its scripts were never kept: every response says
// Referrer-Policy: no-referrer, so a script's request named no page and the check "is this for the phone app?" always
// said no. Now any navigation that fails (the name doesn't resolve, the connection is refused, nothing answers within
// WAIT, or a gateway answers 502/503/504) gets the page below: what's wrong in one line, a Retry button, and a retry by
// itself that opens the page as soon as the computer answers. Never a blank page. The app's files are kept by the page
// that asked for them (its client), and the kept app opens only when asked ("See the last state").
// NET: the private network's name, put in by the dashboard from its config (opq_remote.network_name); "" names none.
const NET_SET = "@@NET@@";
const NET = /^@@/.test(NET_SET) ? '' : NET_SET;
const KEEP = 'gf-m-1';
const APP_FILES = new Set(['/m', '/m.js', '/common.js', '/call.js', '/home.js', '/theme.css', '/favicon.svg', '/icon-192.png', '/scene.js', '/scene3d.js']);  // #215: the table; #225: the new items' sheet
const APP_NEEDS = ['/m', '/m.js', '/common.js', '/theme.css', '/scene.js', '/scene3d.js'];  // what the kept app needs to draw
const LOCAL = ['localhost', '127.0.0.1', '[::1]'].includes(self.location.hostname);  // the desk: this computer itself
// a navigation with no answer by then gets the page below: a connection that hangs (a computer asleep, a phone's
// network that swallows it). Longer on the computer itself, where a slow page is likelier than a lost connection.
const WAIT = LOCAL ? 20000 : 8000;
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

// why: 'network' (the phone can't reach the computer), 'dashboard' (the computer answers, its dashboard doesn't: a 502
// from the link), 'local' (on the computer itself: the dashboard isn't running). last: the kept app can be opened.
function offlinePage(why, last) {
  const words = {
    network: [`Can't reach your computer.`, `Is ${esc(NET || 'your private network')} on?`,
      `If it is, check the computer is awake. Trying again every few seconds; this opens by itself when your computer answers.`],
    dashboard: [`Can't reach the dashboard.`, `Your computer answers, but Varys's dashboard on it doesn't.`,
      `It may be restarting. Trying again every few seconds; this opens by itself when it answers. On the computer, <code>varys open</code> starts it.`],
    local: [`Can't reach Varys.`, `The dashboard runs on your computer. Is it awake, and is the dashboard running?`,
      `Trying again every few seconds; it opens by itself when it answers. On the computer, <code>setup.sh --status</code> says whether the dashboard is running; <code>varys open</code> starts it.`],
  }[why];
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#1c1d21"><title>Varys</title><style>
:root{--bg:#f6f5f2;--ink:#1d1f24;--muted:#6b7079;--accent:#2f5bd3;--accent-ink:#fff;--line:#d9d6ce}
@media (prefers-color-scheme:dark){:root{--bg:#121316;--ink:#e8e9ec;--muted:#9298a3;--accent:#7aa2ff;--accent-ink:#0d1020;--line:#2b2e35;color-scheme:dark}}
body{font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;margin:0;display:grid;place-items:center;min-height:100vh;min-height:100dvh;
background:var(--bg);color:var(--ink)}main{max-width:30em;padding:24px 16px;text-align:center}
h1{font-size:24px;line-height:1.25;margin:0 0 6px}.lead{font-size:19px;font-weight:600;margin:0 0 14px}p{margin:0 0 14px}.more{color:var(--muted)}
.acts{display:flex;flex-direction:column;gap:10px;align-items:center;margin-top:18px}
button,a.btn{font:inherit;font-weight:600;min-height:48px;min-width:200px;padding:0 20px;border-radius:12px;cursor:pointer;display:inline-grid;place-items:center;text-decoration:none;box-sizing:border-box}
button{border:0;background:var(--accent);color:var(--accent-ink)}a.btn{border:1px solid var(--line);color:var(--ink);background:none}
#st{min-height:1.5em;color:var(--muted);margin-top:10px}
.spin{display:inline-block;width:18px;height:18px;border-radius:50%;border:2px solid rgba(127,127,127,.35);border-top-color:currentColor;vertical-align:middle}
@media (prefers-reduced-motion:no-preference){.spin{animation:sp 1s linear infinite}@keyframes sp{to{transform:rotate(360deg)}}}
code{font-size:.92em}</style></head>
<body><main><h1>${words[0]}</h1><p class="lead">${words[1]}</p><p class="more">${words[2]}</p>
<p><span class="spin" aria-hidden="true"></span></p>
<div class="acts"><button type="button" id="retry">Retry</button>${last ? '<a class="btn" id="last" href="/m?offline">See the last state (read-only)</a>' : ''}</div>
<div id="st" role="status" aria-live="polite"></div></main>
<script>
// retry by itself (#51, #308): every few seconds, longer apart the longer it's down, at once when the phone's network
// changes or the app comes back to the front (after turning the private network on); open the page when it answers
(function () {
  const st = document.getElementById('st'), btn = document.getElementById('retry');
  let wait = 2000, timer = 0, busy = false;
  async function answers() {
    const ac = new AbortController(), t = setTimeout(() => ac.abort(), 6000);  // a connection that hangs counts as no answer
    try { return (await fetch('/api/health', { cache: 'no-store', signal: ac.signal })).ok; } catch (e) { return false; } finally { clearTimeout(t); }
  }
  async function poll(byHand) {
    if (busy) return;
    busy = true; clearTimeout(timer);
    if (byHand) { btn.disabled = true; st.textContent = 'Trying…'; }
    const ok = await answers();
    busy = false; btn.disabled = false;
    if (ok) { st.textContent = 'It answers: opening…'; location.reload(); return; }
    if (byHand) { wait = 2000; st.textContent = "Still can't reach it (" + new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) + ').'; }
    else wait = Math.min(wait * 1.5, 15000);
    timer = setTimeout(() => poll(false), wait);
  }
  btn.addEventListener('click', () => poll(true));
  const now = () => { wait = 2000; poll(false); };
  addEventListener('online', now);
  addEventListener('focus', now);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) now(); });
  timer = setTimeout(() => poll(false), wait);
})();
</script></body></html>`;
}
const page = (why, last) => new Response(offlinePage(why, last), { headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

// a copy is taken at once, before the page reads the answer (a copy taken later finds its body used)
const keep = (key, r) => { if (!r.ok || r.redirected || r.type !== 'basic') return Promise.resolve();
  const copy = r.clone(); return caches.open(KEEP).then(c => c.put(key, copy)); };
// the network first, always; a good answer for the phone app is kept, and given back (marked) when the network fails
async function kept(req, key, mark) {
  try {
    const r = await fetch(req);
    await keep(key, r);
    return r;
  } catch (err) {
    const hit = await (await caches.open(KEEP)).match(key);
    if (!hit) throw err;
    if (!mark) return hit;
    const head = new Headers(hit.headers);
    head.set('X-Varys-Offline', '1');
    return new Response(await hit.blob(), { status: 200, headers: head });
  }
}
// the kept app has everything it needs to draw (#308: once it had the page and none of its scripts: a blank screen)
async function appKept() {
  const c = await caches.open(KEEP);
  return (await Promise.all(APP_NEEDS.map(p => c.match(p)))).every(Boolean);
}
const late = (ms) => new Promise((res, rej) => setTimeout(() => rej(new Error('no answer')), ms));
async function navigate(req, url) {
  const app = url.pathname === '/m' || url.pathname === '/m/';
  if (app && url.searchParams.has('offline') && await appKept()) return (await caches.open(KEEP)).match('/m');  // "See the last state"
  const net = fetch(req);
  if (app) net.then(r => keep('/m', r)).catch(() => {});
  let r = null;
  try { r = await Promise.race([net, late(WAIT)]); } catch (err) { r = null; }
  if (r && ![502, 503, 504].includes(r.status)) return r;
  const last = (app || !LOCAL) && await appKept();
  return page(LOCAL ? 'local' : r ? 'dashboard' : 'network', last);
}
// a request from the phone app's page (the client that asked; a referrer says nothing here, #308)
async function fromApp(e) {
  const c = e.clientId ? await self.clients.get(e.clientId) : null;
  return !!c && new URL(c.url).pathname.startsWith('/m');
}
self.addEventListener('fetch', (e) => {
  const req = e.request, url = new URL(req.url);
  if (url.origin !== location.origin || req.method !== 'GET') return;
  if (req.mode === 'navigate') { e.respondWith(navigate(req, url)); return; }
  if (APP_FILES.has(url.pathname)) {
    e.respondWith(fromApp(e).then(mine => mine ? kept(req, url.pathname) : fetch(req)));
    return;
  }
  if (req.headers.get('X-Varys-App') === 'm') e.respondWith(kept(req, url.pathname, true));
  // everything else: straight to the network, untouched
});

// ── notifications (#197) ──
self.addEventListener('push', (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { title: 'Varys', body: e.data ? e.data.text() : '' }; }
  const actions = (d.actions || []).slice(0, 2).map(a => ({ action: a.action, title: a.title }));
  e.waitUntil(self.registration.showNotification(d.title || 'Varys', {
    body: d.body || '', tag: d.tag || d.kind || 'godfather', renotify: true, icon: '/icon-192.png', badge: '/icon-192.png',
    timestamp: (d.at || 0) * 1000 || Date.now(), data: { url: d.url || '/', act: d.act || null, task: d.task || null, kind: d.kind }, actions }));
});
async function openApp(url) {
  const all = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
  const w = all.find(c => new URL(c.url).pathname === '/') || all.find(c => new URL(c.url).pathname.startsWith('/m')) || all[0];  // the interface at / first
  if (w) { await w.focus(); if ('navigate' in w) return w.navigate(url); return w; }
  return self.clients.openWindow(url);
}
self.addEventListener('notificationclick', (e) => {
  const n = e.notification, d = n.data || {};
  n.close();
  if (e.action === 'approve' && d.act) {  // a plan, from the lock screen: the notification's one-time token
    e.waitUntil(fetch('/api/push/act', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: d.act }) }).then(r => r.json().catch(() => ({})).then(j => self.registration.showNotification(
      j.ok ? `Approved #${d.task}` : `Not approved: #${d.task}`, { body: j.ok ? (j.out || 'It starts as the schedule allows.') : (j.error || 'Open the app'),
        tag: n.tag, icon: '/icon-192.png', data: { url: d.url } })))
      .catch(() => self.registration.showNotification(`Not approved: #${d.task}`, { body: 'Your computer couldn’t be reached. Open the app.', tag: n.tag, data: { url: d.url } })));
    return;
  }
  e.waitUntil(openApp(d.url || '/'));
});
