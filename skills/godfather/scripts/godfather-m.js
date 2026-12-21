// godfather-m.js — the phone app (#197), served at /m.js for /m. It talks only to this dashboard (never to a model's app), on the dashboard's own
// parts: the scene's layout and its 3D renderer (/scene.js, /scene3d.js), the chat (GF.mountChat), the task pane
// (GF.openTaskPane), the same q commands.
//
// #215 redrew it around the operator's three asks (21 Nov, by voice): no empty space under the chat; the first screen is
// the 3D table, with a Varys button on it that opens the chat; a separate 2D page in portrait. Direction A of the
// mockups ("A looka good"): the whole first screen is the table.
//   home      the table from a portrait angle (drag to turn); over it how Varys is, 3D | 2D, ⋯, "N need you"; at the
//             bottom the Varys button (the chat) and the call. A block opens its task; an orange one, its decision;
//             Varys's block, the chat; "+N" and a lane's name, the lane's list; a pile, what finished
//   chat      full height, ‹ (or a swipe from the left edge) back; bubbles; typed offline, it waits and goes on reconnect
//   2D        the same table in portrait: a row per stage, the instruments on top, Done's piles below. The phone
//             remembers 3D or 2D and opens on the one used last
//   needs     a sheet of decisions, one tap each: a question's answers (the first is the recommendation), a plan's Approve,
//             Change… or Decline, a step's Approve. An Undo instead of "are you sure?": the tap is sent after 5 s, or at
//             once when the page is hidden. A production, data, send or credential step through the link asks for the
//             phone's fingerprint (a 428 carries the challenge; this page answers it and asks again)
//   new       the monitors' new items (#225): a calm "N new · M monitors" chip over the table while anything is new; it
//             opens a sheet with Home's blocks, one per monitor (/home.js, loaded on the first open)
//   ✆         the call mode (godfather-call.js, loaded on the first call)
//   lists     #276: the running lists Varys keeps, off the table: a round button beside ⋯ (its badge: items waiting on
//             you) opens a full-height page: a chip per list, Open / You / All, a 44 px tick per item (a tick or a drop
//             waits 5 s behind an Undo, as the decisions do); an item opens a sheet with its full text, where it came from
//             and the actions. /api/m/lists, kept offline by the service worker (read-only then)
// What it reads: /api/m/state (the phone's slim state), again when the stream says the queue changed (its "queue"
// event), else once a minute; the chat only while the chat is open. Offline, the service worker hands back the last state
// and chat it saw (read-only), and the page says so.
(function () {
  const GF = window.GF, SCENE = window.SCENE;
  GF.phone = true;  // #310: the desk's parts the phone uses (the task pane's box) take Enter as a new line here
  const { h, post, toast } = GF;
  const meta = (n) => (document.querySelector(`meta[name="${n}"]`) || {}).content || '';
  const KIND = meta('gf-kind');
  const BUILD = meta('gf-build');  // #310: the build this page was drawn with (see newBuild)
  const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const app = document.getElementById('app');
  const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const unb64u = (s) => { s = String(s || '').replace(/-/g, '+').replace(/_/g, '/'); s += '='.repeat((4 - s.length % 4) % 4);
    return Uint8Array.from(atob(s), c => c.charCodeAt(0)); };
  const store = { get: (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private window */ } } };

  // ── every request: the app's reads are cached by the service worker for offline; a fingerprint when asked ──
  const realFetch = window.fetch.bind(window);
  const CACHED = new Set(['/api/m/state', '/api/state', '/api/chat', '/api/m/pages', '/api/m/lists', '/api/m/pins']);
  let offlineSeen = null;
  window.fetch = async (input, init) => {
    init = init || {};
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    const method = (init.method || 'GET').toUpperCase();
    if (method === 'GET' && CACHED.has(url.pathname)) init = { ...init, headers: { ...(init.headers || {}), 'X-Varys-App': 'm' } };
    const r = await realFetch(input, init);
    if (method === 'GET' && CACHED.has(url.pathname)) noteOffline(r.headers.get('X-Varys-Offline'));
    if (r.status !== 428) return r;
    let j = null;
    try { j = await r.clone().json(); } catch (e) { return r; }
    if (!j || !j.fingerprint) return r;  // no key on this phone: its words say what to do
    let a = null;
    try { a = await assertKey(j.fingerprint); } catch (e) { a = null; }
    if (!a) return new Response(JSON.stringify({ ok: false, error: 'No fingerprint given: nothing was approved' }), { status: 403, headers: { 'Content-Type': 'application/json' } });
    const headers = new Headers(init.headers || {});
    headers.set('X-Varys-Key', b64u(new TextEncoder().encode(JSON.stringify(a))));
    return realFetch(input, { ...init, headers });
  };
  async function assertKey(fp) {
    const cred = await navigator.credentials.get({ publicKey: { challenge: unb64u(fp.challenge), rpId: fp.rpId, timeout: fp.timeout,
      allowCredentials: (fp.allow || []).map(id => ({ type: 'public-key', id: unb64u(id) })), userVerification: 'required' } });
    return { id: b64u(cred.rawId), clientDataJSON: b64u(cred.response.clientDataJSON), authenticatorData: b64u(cred.response.authenticatorData),
      signature: b64u(cred.response.signature) };
  }

  // ── drawn icons (no text symbols) ──
  const ICON = {
    back: '<path d="M15 5l-7 7 7 7"/>', more: '<circle cx="5" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="19" cy="12" r="1.4" fill="currentColor"/>',
    call: '<path d="M6.6 3.8 9 3.3l1.8 4.3-2 1.5a11 11 0 0 0 6.1 6.1l1.5-2 4.3 1.8-.5 2.4c-.2 1-1.1 1.6-2.1 1.6C10.8 18.9 5.1 13.2 5 6c0-1 .6-1.9 1.6-2.2z"/>',
    mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0"/><path d="M12 17.5V21"/>',
    send: '<path d="M4 12h15"/><path d="M13 6l6 6-6 6"/>', down: '<path d="M6 9l6 6 6-6"/>', right: '<path d="M9 6l6 6-6 6"/>',
    finger: '<path d="M8.5 20.5c-1.3-2-2-4.3-2-6.8a5.5 5.5 0 0 1 11 0v.8"/><path d="M12 20.8c-.9-2.2-1.3-4.5-1.3-7a1.3 1.3 0 0 1 2.6 0c0 2.2.4 4.3 1.2 6.3"/><path d="M15.8 19.6c-.3-.9-.5-1.8-.6-2.8"/><path d="M5 9.5a7.5 7.5 0 0 1 14 0"/>',
    x: '<path d="M6 6l12 12M18 6 6 18"/>',
    lists: '<path d="M10.5 6.5H20M10.5 12H20M10.5 17.5H20"/><path d="M3.8 6.6l1.4 1.4 2.5-2.7M3.8 12.1l1.4 1.4 2.5-2.7"/><circle cx="5.6" cy="17.5" r="1.4"/>',
    check: '<path d="M5 12.5l4.2 4.2L19 7"/>',
    star: '<path d="M12 3.6l2.5 5.3 5.8.7-4.3 4 1.2 5.7L12 16.7l-5.2 2.6L8 13.6l-4.3-4 5.8-.7z"/>',
    up: '<path d="M6 15l6-6 6 6"/>',
  };
  const icon = (n, cls) => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('class', 'i' + (cls ? ' ' + cls : '')); s.setAttribute('aria-hidden', 'true'); s.innerHTML = ICON[n]; return s; };
  const gfImg = () => h('img', { src: '/favicon.svg', alt: '', width: 32, height: 32 });
  // append() writes a null as the text "null": what isn't there is dropped first
  const put = (el, ...kids) => el.append(...kids.flat().filter(k => k != null && k !== false));

  // ── no cookie of ours: the login let it in, but this browser keeps no cookie (blocked, or cleared mid-visit) ──
  function noCookieScreen(H) {
    const box = h('div', { class: 'm-pair', id: 'm-nocookie' },
      h('div', { class: 'm-av' }, gfImg()),
      h('h1', {}, (H.name || 'Varys') + ' can’t sign this browser in'), h('p', {}, 'It keeps one small cookie for this phone (its notifications and fingerprint). '
        + 'This browser didn’t keep it: allow cookies for ' + (H.host || location.host) + ', then open the app again.'),
      h('button', { type: 'button', class: 'm-btn primary', onclick: () => location.replace('/m') }, 'Open it again'));
    app.replaceChildren(box);
    app.removeAttribute('aria-busy');
  }

  // ── the shell: three pages over each other, one shown ──
  let S = null, H = null, L = null, chat = null, page = null, es = null, R = null;
  const el = {};
  const name = () => (H && H.name) || 'Varys';
  const callBtn = (id) => { const b = h('button', { type: 'button', class: 'm-ib m-call', ...(id ? { id } : {}), 'aria-label': 'Call ' + name(),
    title: 'Call: it speaks, you talk', onclick: () => startCall() }, icon('call')); return b; };
  const viewSwitch = () => h('div', { class: 'm-sw glass', role: 'group', 'aria-label': '3D or 2D' },
    h('button', { type: 'button', 'data-view': '3d', 'aria-pressed': 'false', onclick: () => pickView('3d') }, '3D'),
    h('button', { type: 'button', 'data-view': '2d', 'aria-pressed': 'false', onclick: () => pickView('2d') }, '2D'));

  function shell() {
    // home: the table
    el.stage = h('main', { class: 'stage narrow', id: 'stage', 'data-view': '3d', 'aria-label': 'The queue as a table: drag to turn it, tap a block for its task' },
      el.scene = h('div', { id: 'scene' }));
    el.status = h('span', { class: 'st', id: 'm-status' }, 'connecting…');
    el.dot = h('span', { class: 'dot' });
    el.needChip = h('button', { type: 'button', class: 'm-need', id: 'm-needchip', hidden: true, onclick: () => openDecisions() }, h('span', {}), icon('right'));
    el.newChip = h('button', { type: 'button', class: 'm-newchip glass', id: 'm-newchip', hidden: true, onclick: () => openNew() }, h('span', {}), icon('right'));
    el.off = h('div', { class: 'm-note off glass', id: 'm-offline', hidden: true, role: 'status' });
    el.gfBtn = h('button', { type: 'button', class: 'm-gf', id: 'm-gf', 'aria-label': 'Talk to ' + name() + ': open the chat', onclick: () => go('chat') },
      h('span', { class: 'orb' }, gfImg()), h('span', { class: 'lbl glass' }, h('i'), name()));
    el.empty = h('div', { class: 'm-empty-table', hidden: true }, 'No tasks yet. Ask ' + name() + ' for one: tap the button below.');
    const home = h('section', { class: 'm-page', id: 'p-home', 'aria-label': 'The table' }, el.stage, el.empty,
      h('div', { class: 'm-top' },
        el.pill = h('button', { type: 'button', class: 'm-pill glass', 'aria-label': 'How ' + name() + ' is: open the chat', onclick: () => go('chat') }, el.dot, el.status),
        h('span', { class: 'sp' }), el.sw3 = viewSwitch(),
        el.pinsBtn = h('button', { type: 'button', class: 'm-ib glass', id: 'm-pins-btn', 'aria-label': 'Pins: the links you open often', onclick: () => go('pins') }, icon('star')),
        el.listsBtn = h('button', { type: 'button', class: 'm-ib glass', id: 'm-lists-btn', 'aria-label': 'Lists', onclick: () => go('lists') }, icon('lists'),
          el.listsN = h('span', { class: 'm-badge', hidden: true })),
        h('button', { type: 'button', class: 'm-ib glass', 'aria-label': 'This phone', onclick: () => openSheet() }, icon('more'))),
      h('div', { class: 'm-chips' }, el.needChip, el.newChip, el.off),
      h('div', { class: 'm-bottom' }, el.gfBtn, callBtn('m-call')));

    // chat
    el.chatStatus = h('small', { id: 'm-chat-status' }, '');
    el.log = h('div', { id: 'chat-log', class: 'gfc-log', 'aria-live': 'polite' });
    // #310 (the operator, 27 Nov): on the phone Enter is a new line, as in any messenger; only Send sends. The keyboard's
    // key says so (enterkeyhint), and Send doesn't take the focus from the box, so the keyboard stays up for the next one
    // "Message", not "Message Varys": at 360 px the longer words wrapped inside the empty box (#310); the name is on top
    el.input = h('textarea', { id: 'chat-input', rows: 1, placeholder: 'Message', 'aria-label': 'Message ' + name(), enterkeyhint: 'enter' });
    el.form = h('form', { id: 'chat-form', class: 'm-send gfc-send' });
    const att = GF.attachable(el.form, el.input);
    el.mic = h('button', { type: 'button', class: 'mic', 'aria-label': 'Dictate one message', 'aria-pressed': 'false', onclick: dictate }, icon('mic'));
    const sendBtn = h('button', { type: 'submit', class: 'go', 'aria-label': 'Send', onmousedown: (e) => e.preventDefault() }, icon('send'));
    el.form.append(att.row, att.btn, el.input, el.mic, sendBtn);
    el.form.addEventListener('submit', offlineSubmit, true);  // before the chat's own: typed offline, it waits here
    el.input.addEventListener('input', growInput);
    // #310: the pill is 40 px (one line); its target is the whole row (44 px and more): a tap on the row's own space
    // (around the pill, between the buttons) puts the cursor in the box
    el.form.addEventListener('click', (e) => { if (e.target === el.form) el.input.focus(); });
    el.wait = h('div', { class: 'm-wait', id: 'm-wait', hidden: true });
    el.setup = setupCard();
    el.chatOff = h('div', { class: 'm-note off', hidden: true, style: 'margin:10px 12px 0', role: 'status' });
    const chatPage = h('section', { class: 'm-page', id: 'p-chat', 'aria-label': 'Chat', hidden: true },
      h('header', { class: 'm-hd' },
        h('button', { type: 'button', class: 'm-ib clear', id: 'm-back', 'aria-label': 'Back to the table', onclick: back }, icon('back')),
        h('div', { class: 'm-av', 'aria-hidden': 'true' }, gfImg()),
        h('div', { class: 'm-who' }, h('b', {}, name()), el.chatStatus),
        (() => { const b = callBtn(); b.classList.add('acc'); return b; })()),
      h('div', {}, el.setup, el.chatOff), el.log, h('div', {}, el.wait, el.form));

    // 2D: the table in portrait
    el.flatSub = h('small', {}, '');
    el.flatBody = h('div', { class: 'fl-body', id: 'fl-body' });
    el.gfBar = h('button', { type: 'button', class: 'm-gfbar', 'aria-label': 'Talk to ' + name() + ': open the chat', onclick: () => go('chat') },
      h('span', { class: 'cube' }, gfImg()), h('span', {}, h('b', {}, name()), el.gfBarSub = h('small', {}, 'Tap to talk')));
    const flat = h('section', { class: 'm-page', id: 'p-flat', 'aria-label': 'The table, flat', hidden: true },
      h('header', { class: 'm-hd' },
        h('button', { type: 'button', class: 'm-ib clear', 'aria-label': 'Back to the 3D table', onclick: () => pickView('3d') }, icon('back')),
        h('div', { class: 'm-who' }, h('b', {}, 'The table, flat'), el.flatSub), el.sw2 = viewSwitch()),
      el.flatBody, h('div', { class: 'm-bar' }, el.gfBar, callBtn()));

    // #276: the lists
    el.lsSub = h('span', { class: 'r' }, '');
    el.lsOff = h('div', { class: 'm-note off', hidden: true, style: 'margin:8px 12px 0', role: 'status' });
    el.lsChips = h('div', { class: 'ls-chips', role: 'group', 'aria-label': 'Lists' });
    el.lsSeg = h('div', { class: 'ls-seg', role: 'group', 'aria-label': 'Show' });
    el.lsBody = h('div', { class: 'ls-body', id: 'ls-body' });
    el.lsBar = h('div', { class: 'ls-undo', id: 'ls-undo', hidden: true, role: 'status' });
    const listsPage = h('section', { class: 'm-page', id: 'p-lists', 'aria-label': 'Lists', hidden: true },
      h('header', { class: 'm-hd' },
        h('button', { type: 'button', class: 'm-ib clear', 'aria-label': 'Back to the table', onclick: back }, icon('back')),
        h('div', { class: 'm-who' }, h('b', {}, 'Lists')), el.lsSub),
      h('div', {}, el.lsOff, el.lsChips, el.lsSeg), el.lsBody, el.lsBar);
    swipeBack(listsPage);

    // #390: the pinned links
    el.pnOff = h('div', { class: 'm-note off', hidden: true, style: 'margin:8px 12px 0', role: 'status' });
    el.pnUrl = h('input', { type: 'text', inputmode: 'url', autocapitalize: 'off', autocomplete: 'off', placeholder: 'Paste an address to pin…', 'aria-label': 'Address to pin' });
    el.pnForm = h('form', { class: 'pn-add', onsubmit: (e) => { e.preventDefault(); pinAdd(); } }, el.pnUrl, h('button', { type: 'submit', class: 'm-btn primary' }, 'Pin'));
    el.pnBody = h('div', { class: 'pn-body', id: 'pn-body' });
    const pinsPage = h('section', { class: 'm-page', id: 'p-pins', 'aria-label': 'Pins', hidden: true },
      h('header', { class: 'm-hd' },
        h('button', { type: 'button', class: 'm-ib clear', 'aria-label': 'Back to the table', onclick: back }, icon('back')),
        h('div', { class: 'm-who' }, h('b', {}, 'Pins')), h('span', { class: 'r', id: 'pn-sub' }, '')),
      h('div', {}, el.pnOff, el.pnForm), el.pnBody);
    swipeBack(pinsPage);

    el.pages = { home, chat: chatPage, flat, lists: listsPage, pins: pinsPage };
    app.replaceChildren(home, chatPage, flat, listsPage, pinsPage);
    app.removeAttribute('aria-busy');
    chat = GF.mountChat({ log: el.log, form: el.form, input: el.input, state: h('span'), attach: att, agentName: name(),
      active: () => page === 'chat', officeTag: 'Back office', stream: false, onLines: markVoice, enterSends: false, onValue: growInput });
    drawWait();
    swipeBack(chatPage);
    route();
    addEventListener('popstate', route);
    addEventListener('hashchange', route);
  }

  // ── pages: the table is home; the chat and 2D go on top of it in the history, so the phone's back comes home ──
  let flatAt = 0;  // #310: where the 2D page was scrolled to: a hidden page forgets it, so the chat and back kept none
  function show(k) {
    if (page === k) return;
    if (page === 'flat') flatAt = el.flatBody.scrollTop;
    page = k;
    document.body.dataset.page = k;
    for (const [n, p] of Object.entries(el.pages)) p.hidden = n !== k;
    if (k === 'home') { mountScene(); if (R) requestAnimationFrame(() => R.fit()); }
    if (k === 'chat' && chat) { chat.refresh(); chat.pin(); }
    if (k === 'flat') { drawFlat(); el.flatBody.scrollTop = flatAt; }
    if (k === 'lists') { lsJust.clear(); drawLists(); loadLists(); }
    if (k === 'pins') { drawPins(); loadPins(); }
    for (const sw of [el.sw3, el.sw2]) for (const b of sw.querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.view === (k === 'flat' ? '2d' : '3d')));
  }
  const firstPage = () => store.get('gf-m-view', '3d') === '2d' ? 'flat' : 'home';
  function go(k) {
    const base = firstPage();
    if (k === page) return;
    if (k === base) { if (history.state && history.state.m) history.back(); else { history.replaceState(null, '', location.pathname); show(k); } return; }
    if (page === base || page == null) history.pushState({ m: 1 }, '', '#' + k); else history.replaceState({ m: 1 }, '', '#' + k);
    show(k);
  }
  function back() { if (history.state && history.state.m) history.back(); else { history.replaceState(null, '', location.pathname); show(firstPage()); } }
  function route() {
    const hsh = location.hash.slice(1);
    const t = /^task-(\d+)$/.exec(hsh);
    if (t) { show(firstPage()); openTask(Number(t[1])); return; }
    if (hsh === 'call') { show(firstPage()); startCall(); return; }
    if (hsh === 'needs') { show(firstPage()); openDecisions(); return; }
    if (hsh === 'lists') { show('lists'); return; }
    if (hsh === 'pins') { show('pins'); return; }
    show(hsh === 'chat' ? 'chat' : hsh === 'flat' ? 'flat' : firstPage());
  }
  // 3D | 2D: the phone remembers which, and opens on it next time
  function pickView(v) {
    store.set('gf-m-view', v);
    history.replaceState(null, '', location.pathname);
    show(v === '2d' ? 'flat' : 'home');
  }
  // a swipe from the left edge goes back (as ‹ does)
  function swipeBack(p) {
    let from = null;
    p.addEventListener('touchstart', (e) => { const t = e.touches[0]; from = t && t.clientX < 28 ? { x: t.clientX, y: t.clientY } : null; }, { passive: true });
    p.addEventListener('touchend', (e) => {
      const t = e.changedTouches[0];
      if (from && t && t.clientX - from.x > 80 && Math.abs(t.clientY - from.y) < 60) back();
      from = null;
    }, { passive: true });
  }

  // ── the table: the desk's own 3D scene, from a portrait angle ──
  function mountScene() {
    if (R || !SCENE || !SCENE.makers['3d']) return;
    el.stage.dataset.motion = REDUCED ? 'still' : store.get('gf-m-motion', 'light');  // Light: a slow tick, easy on the battery
    R = SCENE.makers['3d']({ stage: el.stage, REDUCED, quiet: false, top: () => 0, home: { tilt: 50, spin: -65 }, viewKey: 'gfm-view',
      // clear of the bar on top, "N need you" and the Varys button
      pad: () => ({ t: 118, b: 132, l: 4, r: 4 }) });
    R.mount(el.scene);
    if (S) R.render(S, L || (L = SCENE.layout(S)));
    let t = null;
    const refit = () => { clearTimeout(t); t = setTimeout(() => R && R.fit(), 120); };
    addEventListener('resize', refit);
    if (window.ResizeObserver) new ResizeObserver(refit).observe(el.stage);
    tableInput();
  }
  // drag to turn, tap to open; nothing runs at rest
  function tableInput() {
    const PRESS = '[data-id], [data-kind="gf"], [data-kind="pile"], [data-kind="more"], [data-kind="lane"], [data-kind="acct"], .lsheet';
    let drag = null;
    el.stage.addEventListener('pointerdown', (e) => { if (e.button === 0) drag = { x: e.clientX, y: e.clientY, moved: false, id: e.pointerId }; });
    el.stage.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 8) return;
      if (!drag.moved) { drag.moved = true; try { el.stage.setPointerCapture(drag.id); } catch (x) { /* gone */ } R.turn.start(); }
      R.turn.move(dx, dy);
    });
    el.stage.addEventListener('pointerup', (e) => {
      if (!drag) return;
      const d = drag; drag = null;
      if (d.moved) { R.turn.end(); return; }
      const hit = e.target.closest && e.target.closest(PRESS);
      if (hit) press(hit);
    });
    el.stage.addEventListener('pointercancel', () => { if (drag && drag.moved) R.turn.end(); drag = null; });
    el.stage.addEventListener('dblclick', () => R && R.reset());
  }
  function press(x) {
    // #392: the Lists lane's sheet is drawn, too small to tick on a phone (44 px rule): a tap opens the Lists page on You
    if (x.classList.contains('lsheet')) { openListsPage(true); return; }
    if (R) R.contact(x);
    const d = x.dataset;
    if (d.id) openTask(Number(d.id));
    else if (d.kind === 'gf') setTimeout(() => go('chat'), REDUCED ? 0 : 240);
    else if (d.kind === 'pile') openPile(d.pile);
    else if (d.kind === 'more' || d.kind === 'lane') openLane(d.lane);
    else if (d.kind === 'acct') {
      const a = (S.accounts || []).find(y => y.name === d.acct), u = (a && a.usage) || {};
      if (a) toast(`${a.name}${[a.kind === 'token' ? '1-year token' : '', a.owner || '', a.mode === 'nights' ? 'nights only' : a.mode === 'handed' ? 'handed over' : ''].filter(Boolean).map(x => ' · ' + x).join('')}: 5 h ${u.five_hour ?? '?'}% · week ${u.seven_day ?? '?'}%`);
    }
  }
  // a task: its decision when it waits on you, else its pane
  function openTask(id) {
    const t = S && (S.tasks || []).find(x => x.id === id);
    const row = S && ((S.needs_view || {}).rows || []).find(r => r.task === id);
    if (row && (!t || SCENE.YOU.has(t.status))) openDecisions(id);
    else GF.openTaskPane(id);
  }

  // ── what the queue says ──
  let refreshing = null, refreshAgain = false;
  async function refresh() {
    if (refreshing) { refreshAgain = true; return refreshing; }
    refreshing = (async () => {
      let j = null;
      try { const r = await fetch('/api/m/state', { cache: 'no-store' }); if (r.ok) j = await r.json(); } catch (e) { noteOffline('1'); }
      if (j && !j.error) {
        S = j; L = SCENE.layout(S);
        GF.useWho(S); GF.applyAccountColours(S.accounts);
        draw();
      }
    })();
    try { await refreshing; } finally { refreshing = null; }
    if (refreshAgain) { refreshAgain = false; return refresh(); }
  }
  const rows = () => (S && S.needs_view && S.needs_view.rows) || [];
  const needsCount = () => rows().length + ((S && S.needs_view && S.needs_view.accounts) || []).length;
  function gfState() {
    const g = S && S.godfather && S.godfather.session;
    return !g ? 'down' : g.state === 'busy' ? 'busy' : g.state === 'starting' ? 'starting' : 'idle';
  }
  function draw() {
    const sk = S.gf_stuck || {}, onYou = !!sk.waiting;  // #453: stopped on a dialog only you can pass
    const st = gfState(), word = onYou ? 'waiting on you' : st === 'down' ? 'not running' : st === 'busy' ? 'working' : st;
    const ts = S.tasks || [];
    const working = ts.filter(t => t.status === 'running' || t.status === 'planning').length;
    const ctx = S.godfather && S.godfather.context;
    const line = [working ? `${working} working` : null, S.paused ? 'queue paused' : null].filter(Boolean).join(' · ');
    el.status.replaceChildren(h('b', {}, word), line ? ' · ' + line : '');
    el.pill.title = word + (line ? ' · ' + line : '');  // #310: what an ellipsis cuts, said in full
    el.dot.className = 'dot' + (st === 'down' || onYou ? ' bad' : st === 'busy' ? ' warn' : '');
    const cs = [word, ctx && ctx.pct != null ? `context ${ctx.pct}%` : null, line || null].filter(Boolean).join(' · ');
    el.chatStatus.replaceChildren(h('span', { class: el.dot.className }), cs);
    el.chatStatus.title = cs;
    el.gfBtn.classList.toggle('busy', st === 'busy'); el.gfBtn.classList.toggle('down', st === 'down');
    el.gfBarSub.textContent = el.gfBarSub.title = 'Tap to talk · ' + word + (ctx && ctx.pct != null ? ` · ${ctx.pct}%` : '');
    const n = needsCount();
    el.needChip.hidden = !n;
    el.needChip.firstChild.textContent = `${n} need${n === 1 ? 's' : ''} you`;
    const mn = S.mon_new || {}, mc = mn.count || 0, mm = mn.monitors || 0;
    el.newChip.hidden = !mc;
    el.newChip.firstChild.textContent = `${mc} new · ${mm} monitor${mm === 1 ? '' : 's'}`;
    el.newChip.setAttribute('aria-label', `New since you looked: ${mc} from ${mm} monitor${mm === 1 ? '' : 's'}. Open them`);
    const ly = (S.lists && S.lists.you) || 0;  // #276: list items waiting on you
    el.listsN.hidden = !ly; el.listsN.textContent = ly ? String(ly) : '';
    el.listsBtn.setAttribute('aria-label', 'Lists' + (ly ? `: ${ly} wait${ly === 1 ? 's' : ''} on you` : ''));
    el.empty.hidden = ts.some(t => t.status !== 'done') || !!((S.archive || {}).today || (S.archive || {}).week || (S.archive || {}).earlier);
    if (R) R.render(S, L);
    if (page === 'flat') drawFlat();
    if (el.dec && el.dec.open) drawDecisions();
  }

  // ── 2D: the same table in portrait; a row per stage in the table's order, blocks most important first ──
  function drawFlat() {
    if (!S || !L) return;
    const ts = S.tasks || [], open = ts.filter(t => t.status !== 'done').length, n = needsCount();
    el.flatSub.textContent = el.flatSub.title = `${open} task${open === 1 ? '' : 's'}` + (n ? ` · ${n} need${n === 1 ? 's' : ''} you` : '');
    const acc = (S.accounts || []);
    const acctTag = (a) => [a.kind === 'token' ? '1-year token' : '', a.owner || '', a.mode === 'nights' ? 'nights only' : a.mode === 'handed' ? 'handed over' : ''].filter(Boolean).join(' · ');
    const acctBox = (nm) => {
      const a = acc.find(x => x.name === nm); if (!a) return h('div');
      const u = a.usage || {};
      const bar = (k, word) => { const c = SCENE.capsOf(a, k), v = u[k], lvl = v == null ? '' : v >= c.hard ? 'bad' : v >= c.launch ? 'warn' : '';
        return h('div', { class: 'fl-bar ' + lvl }, h('span', {}, word), h('span', { class: 't' }, h('i', { style: `--p:${Math.max(0, Math.min(100, v || 0))}%` })),
          h('span', { class: 'v' }, v == null ? '?' : Math.round(v) + '%')); };
      return h('div', { class: 'fl-acct', 'data-acct': nm, style: `--acct:${SCENE.acctVar(nm)}` }, h('b', {}, nm), acctTag(a) ? h('small', { class: 'fl-tag' }, acctTag(a)) : null, bar('five_hour', '5 h'), bar('seven_day', 'week'));
    };
    const ctx = S.godfather && S.godfather.context, st = gfState();
    const names = SCENE.ACCT_NAMES.slice(0, 2), more = SCENE.ACCT_NAMES.slice(2);  // #333: the rest, two to a row, under Varys
    const usage = (nm) => { const x = acc.find(y => y.name === nm); return x ? [x.usage && x.usage.five_hour, x.usage && x.usage.seven_day, x.caps, x.launch_cap, x.hard_cap, x.kind, x.owner, x.mode] : null; };
    const word = (st === 'down' ? 'not running' : st === 'busy' ? 'working' : st) + (ctx && ctx.pct != null ? ` · ${ctx.pct}%` : '');
    const inst = () => h('div', { class: 'fl-inst' }, acctBox(names[0]),
      h('button', { type: 'button', class: 'fl-gf', 'data-kind': 'gf', 'aria-label': 'Talk to ' + name(), onclick: () => go('chat') },
        h('span', { class: 'cube' }, gfImg()), h('small', {}, word)),
      names[1] ? acctBox(names[1]) : h('div'));
    // #333: a third seat (a token seat, say) and more: the same bars, two to a row, with who it is and its mode
    const rest = () => h('div', { class: 'fl-inst fl-more' }, ...more.map(acctBox));
    const block = (t) => {
      const k = SCENE.kindOf(t), acct = t.session && t.session_account || '';
      return h('button', { type: 'button', class: `fl-b ${k}${(t.prio ?? 2) >= 3 ? ' faded' : ''}`, 'data-id': t.id, ...(acct ? { 'data-acct': acct, style: `--acct:${SCENE.acctVar(acct)}` } : {}),
        'aria-label': SCENE.taskLabel(t, acct), onclick: () => openTask(t.id) }, String(t.id), SCENE.isDoneQ(t) ? h('i', { class: 'dq' }, '✓?') : null);
    };
    const MAX = 15;  // three rows of five at 390 px (four at 360); the rest one tap away
    // #392: the first row is your lists, not tasks: the top four items with real 44 px ticks (the lane's own 5 s Undo), "+N more · Open Lists ›"
    const listsRow = () => {
      const LS_ = L.lists || { you: 0, open: 0, top: [], total: 0 }, rows = (LS_.top || []).slice(0, 4), more = Math.max(0, (LS_.total || 0) - rows.length);
      const wait = rows.map(it => SCENE.tickWait.has(it.list + '/' + it.n));
      const sig = JSON.stringify(['lists', LS_.you, LS_.open, LS_.total, rows, wait]);
      const item = (it, i) => wait[i]
        ? h('div', { class: 'fl-li ticked', 'data-list': it.list, 'data-n': it.n }, h('button', { type: 'button', class: 'fl-tk', 'aria-label': 'Undo: ' + it.text, onclick: () => SCENE.tickUndo(it) }, h('i', { class: 'bx' })),
            h('span', { class: 'tx' }, it.text), h('button', { type: 'button', class: 'fl-undo', onclick: () => SCENE.tickUndo(it) }, 'Undo'))
        : h('div', { class: 'fl-li' + (it.you ? ' you' : ''), 'data-list': it.list, 'data-n': it.n },
            h('button', { type: 'button', class: 'fl-tk', 'aria-label': 'Tick: ' + it.text, onclick: () => SCENE.tickLater(it) }, h('i', { class: 'bx' })),
            h('button', { type: 'button', class: 'tx', title: it.title, onclick: () => openListsPage(false, it.list) }, h('span', { class: 'tc' }, it.text)));
      return ['lists', sig, () => h('div', { class: 'fl-row fl-lists' + (LS_.you ? ' hot' : ''), 'data-lane': 'lists' },
        h('button', { type: 'button', class: 'fl-name', 'aria-label': `Lists: ${LS_.open ? SCENE.youWords(LS_) : 'nothing open'}. Open the Lists page`, onclick: () => openListsPage(!!LS_.you) },
          'Lists', h('b', {}, String(LS_.open))),
        h('div', { class: 'fl-items' }, ...(rows.length ? rows.map(item) : [h('span', { class: 'fl-none' }, 'Nothing open')]),
          h('button', { type: 'button', class: 'fl-lmore', onclick: () => openListsPage(!!LS_.you) }, (more ? `+${more} more · ` : '') + 'Open Lists ›')))];
    };
    const laneRows = SCENE.LANES.slice(0, 6).map(([k, long, short]) => {
      if (k === 'lists') return listsRow();
      const list = L.by[k] || [], ln = L.lanes[k] || {};
      const shown = list.length > MAX ? list.slice(0, MAX - 1) : list;
      // what the row shows, and nothing else (a worker's progress isn't drawn here, so its steps don't redraw the row)
      const sig = JSON.stringify([!!ln.hot, list.length, shown.map(t => [t.id, t.status, t.prio, t.title, t.session && t.session_account || ''])]);
      return [k, sig, () => h('div', { class: 'fl-row' + (ln.hot ? ' hot' : ''), 'data-lane': k },
        h('button', { type: 'button', class: 'fl-name', 'aria-label': `${long}: ${list.length} task${list.length === 1 ? '' : 's'}. Open the list`, onclick: () => openLane(k) },
          short, h('b', {}, String(list.length))),
        h('div', { class: 'fl-blocks' }, ...(list.length ? shown.map(block) : [h('span', { class: 'fl-none' }, 'none')]),
          list.length > shown.length ? h('button', { type: 'button', class: 'fl-b more', 'aria-label': `${list.length - shown.length} more in ${long}`, onclick: () => openLane(k) },
            `+${list.length - shown.length}`) : null))];
    });
    // #392: finished work waiting for your OK stands at the Done? step, just before Done: pale and dashed, not done yet
    const dqs = L.by.done_check || [];
    const dqRow = () => ['done_check', JSON.stringify(dqs.map(t => [t.id, t.title, t.prio])), () => h('div', { class: 'fl-row fl-dq', 'data-lane': 'done_check' },
      h('button', { type: 'button', class: 'fl-name', 'aria-label': `Done?: ${dqs.length} finished, waiting for your OK. Open the list`, onclick: () => openLane('done_check') }, 'Done?', h('b', {}, String(dqs.length))),
      h('div', { class: 'fl-blocks' }, ...dqs.slice(0, 15).map(block)))];
    const a = S.archive || {}, total = (a.today || 0) + (a.week || 0) + (a.earlier || 0);
    const done = () => h('div', { class: 'fl-row', 'data-lane': 'done' }, h('span', { class: 'fl-name' }, 'Done', h('b', {}, String(total))),
      h('div', { class: 'fl-piles' }, ...SCENE.PILES.map(([k, long, short]) => h('button', { type: 'button', class: 'fl-pile', 'data-pile': k,
        'aria-label': `${long}: ${a[k] || 0} finished`, onclick: () => openPile(k) }, h('b', {}, String(a[k] || 0)), h('small', {}, short)))));
    patch(el.flatBody, [['inst', JSON.stringify([names, names.map(usage), word]), inst], ...(more.length ? [['inst-more', JSON.stringify([more, more.map(usage)]), rest]] : []), ...laneRows, ...(dqs.length ? [dqRow()] : []),
      ['done', JSON.stringify(SCENE.PILES.map(([k]) => a[k] || 0)), done]]);
  }
  // #310: the 2D page is patched, never rebuilt: a part (the instruments, a lane, Done) is drawn again only when what it
  // shows changed, in its place. It used to be rebuilt on every change in the queue (a worker's step, Varys idle ↔
  // working: every few seconds on a busy day), which stopped a scroll in its tracks and dropped a block under the finger.
  function patch(host, parts) {
    const had = new Map([...host.children].map(c => [c.dataset.part, c]));
    let prev = null;
    for (const [key, sig, make] of parts) {
      let n = had.get(key);
      had.delete(key);
      if (!n || n.dataset.sig !== sig) {
        const fresh = make(); fresh.dataset.part = key; fresh.dataset.sig = sig;
        if (n) n.replaceWith(fresh);
        n = fresh;
      }
      const want = prev ? prev.nextSibling : host.firstChild;
      if (n !== want) host.insertBefore(n, want);
      prev = n;
    }
    for (const n of had.values()) n.remove();
  }

  // ── lists: a lane, a pile ──
  function listSheet(title, sub, items, empty) {
    const d = h('dialog', { class: 'm-sheet', id: 'm-list', 'aria-label': title });
    const close = () => { d.close(); d.remove(); };
    d.append(h('div', { class: 'sh-grab', 'aria-hidden': 'true' }),
      h('div', { class: 'sh-hd' }, h('h2', {}, title), sub ? h('span', { class: 'r' }, sub) : null,
        h('button', { type: 'button', class: 'm-ib clear', 'aria-label': 'Close', onclick: close }, icon('down'))),
      h('div', { class: 'sh-body' }, ...(items.length ? items : [h('div', { class: 'm-empty' }, empty || 'Nothing here.')])));
    d.addEventListener('close', () => d.remove());
    d.addEventListener('click', (e) => { if (e.target === d) close(); });
    document.body.append(d);
    d.showModal();
    return { close };
  }
  const taskRow = (t, sub, right, after) => h('button', { type: 'button', class: 'm-row', 'data-task': t.id, onclick: () => { after && after(); openTask(t.id); } },
    h('span', { class: 't' }, h('span', { class: 'id' }, '#' + t.id), t.title), h('span', { class: 'r' }, right || ''), sub ? h('span', { class: 's' }, sub) : null);
  // #392: the Lists page from the board: on You (what waits on you), or on a list
  function openListsPage(you, slug) {
    if (slug) lsSel = slug;
    if (you) lsFilter = 'you'; else if (lsFilter === 'you') lsFilter = 'open';
    go('lists');
  }
  SCENE.hooks.after = () => refresh();
  SCENE.hooks.open = (slug) => openListsPage(!slug, slug);
  SCENE.tickHear.add(() => { if (S && L && page === 'flat') drawFlat(); });
  function openLane(k) {
    if (!L) return;
    const ln = [k, SCENE.LANE_NAMES[k] || k], list = L.by[k] || [];
    let sh = null;
    sh = listSheet(ln[1], `${list.length} task${list.length === 1 ? '' : 's'}`, list.map(t => taskRow(t,
      t.status === 'parked' ? (t.ask || 'waits on you') : t.status === 'done_check' ? 'Done? waits on your OK' : t.status === 'running' ? t.progress : t.sched_why, 'P' + (t.prio ?? 2), () => sh && sh.close())));
  }
  function openPile(k) {
    const a = (S && S.archive) || {}, P = SCENE.PILES.find(x => x[0] === k) || [k, k], recent = (a.recent || {})[k] || [];
    let sh = null;
    sh = listSheet(P[1], `${a[k] || 0} finished`, recent.map(t => taskRow(t, null, '', () => sh && sh.close())),
      'Nothing finished here yet.');
    if (recent.length && (a[k] || 0) > recent.length) sh && document.querySelector('#m-list .sh-body').append(h('div', { class: 'm-empty' },
      `The latest ${recent.length}; the full archive is on the computer.`));
  }

  // ── #225: the monitors' new items, a block per monitor: Home's own (/home.js, loaded the first time, as on the desk) ──
  let homeLoading = null;
  async function openNew() {
    if (!(GF.homeView && GF.homeView.newInto)) {
      homeLoading = homeLoading || new Promise((res, rej) => { const sc = document.createElement('script'); sc.src = '/home.js'; sc.onload = res;
        sc.onerror = () => { homeLoading = null; rej(new Error('no /home.js')); }; document.head.append(sc); });
      try { await homeLoading; } catch (e) { toast('The new items didn’t load', true); return; }
    }
    if (document.getElementById('m-new')) return;
    const body = h('div', { class: 'sh-body' });
    const d = h('dialog', { class: 'm-sheet', id: 'm-new', 'aria-label': 'New since you looked' },
      h('div', { class: 'sh-grab', 'aria-hidden': 'true' }),
      h('div', { class: 'sh-hd' }, h('h2', {}, 'New since you looked'),
        h('button', { type: 'button', class: 'm-ib clear', 'aria-label': 'Close', onclick: () => d.close() }, icon('down'))),
      body);
    d.addEventListener('close', () => { GF.homeView.newInto(null); d.remove(); });
    d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
    document.body.append(d);
    d.showModal();
    GF.homeView.newInto(body, { open: (id) => { d.close(); GF.openTaskPane(id); }, after: () => refresh(),
      chat: (words) => { d.close(); go('chat'); el.input.value = words; growInput(); el.input.focus(); return true; } });  // a tile's Change…
  }

  // ── the decisions: one tap each, with an Undo ──
  const UNDO_MS = 5000;
  const waitingActs = new Map();  // key → { timer, run, label } while its Undo is open
  const sentActs = new Map();     // key → label, until the state no longer has the row
  let decFilter = 'all', decFocus = null;
  const RISKY = new Set(['production', 'data', 'send', 'credential']);
  const fingerprinted = (r) => KIND === 'remote' && H && H.fingerprint && H.fingerprint.on && RISKY.has(r.kind);
  const groupOf = (r) => r.kind === 'plan' ? 'plan' : r.kind === 'question' ? 'question' : r.kind === 'done' ? 'done' : 'step';  // #374: Done? is its own chip
  function openDecisions(focus) {
    decFocus = focus || null;
    if (!el.dec) {
      el.dec = h('dialog', { class: 'm-dec', id: 'm-needs', 'aria-label': 'What needs you' });
      el.dec.addEventListener('click', (e) => { if (e.target === el.dec) el.dec.close(); });
      el.dec.addEventListener('close', () => { decFocus = null; if (location.hash === '#needs') history.replaceState(null, '', location.pathname); });
      document.body.append(el.dec);
    }
    drawDecisions(true);
    if (!el.dec.open) el.dec.showModal();
    if (decFocus) { const c = el.dec.querySelector(`.dc[data-task="${decFocus}"]`); if (c) c.scrollIntoView({ block: 'center' }); }
  }
  let decDirty = false;
  function drawDecisions(fresh) {
    const d = el.dec; if (!d) return;
    // a half-typed answer is never wiped by a refresh: the sheet redraws once it is sent or cancelled
    if (!fresh && d.querySelector('.say')) { decDirty = true; return; }
    decDirty = false;
    const all = rows(), accts = (S && S.needs_view && S.needs_view.accounts) || [];
    const n = all.length + accts.length;
    const oldest = all.reduce((m, r) => Math.min(m, r.updated_at || Infinity), Infinity);
    const counts = { all: n, done: all.filter(r => groupOf(r) === 'done').length, plan: all.filter(r => groupOf(r) === 'plan').length, question: all.filter(r => groupOf(r) === 'question').length,
      step: all.filter(r => groupOf(r) === 'step').length + accts.length };
    if (counts[decFilter] === 0) decFilter = 'all';
    const chip = (k, word) => counts[k] || k === 'all' ? h('button', { type: 'button', 'aria-pressed': String(decFilter === k), onclick: () => { decFilter = k; drawDecisions(); } },
      `${word} ${counts[k]}`) : null;
    const body = d.querySelector('.sh-body');
    const keep = body && !fresh ? body.scrollTop : 0;
    for (const k of [...sentActs.keys()]) if (!all.some(r => r.key === k)) sentActs.delete(k);
    const list = all.filter(r => decFilter === 'all' || groupOf(r) === decFilter).map(card);
    if (decFilter === 'all' || decFilter === 'step') list.unshift(...accts.map(accountCard));
    d.replaceChildren(h('div', { class: 'sh-grab', 'aria-hidden': 'true' }),
      h('div', { class: 'sh-hd' }, h('h2', {}, n ? `${n} need${n === 1 ? 's' : ''} you` : 'Nothing needs you'),
        isFinite(oldest) ? h('span', { class: 'r' }, 'oldest ' + GF.ago(oldest)) : null,
        h('button', { type: 'button', class: 'm-ib', 'aria-label': 'Close', onclick: () => d.close() }, icon('down'))),
      n > 1 ? h('div', { class: 'dc-chips', role: 'group', 'aria-label': 'Show' }, chip('all', 'All'), chip('done', 'Done?'), chip('plan', 'Plans'), chip('question', 'Questions'), chip('step', 'Steps')) : null,
      h('div', { class: 'sh-body' }, ...(list.length ? list : [h('div', { class: 'm-empty' }, 'Nothing is waiting on you.')])));
    d.querySelector('.sh-body').scrollTop = keep;
  }
  function card(r) {
    const id = r.task || r.need, loose = !r.task, key = r.key;
    const head = (kind, extra) => h('div', { class: 'k' }, h('span', { class: 'kd' }, kind), h('span', {}, loose ? `need ${r.need}` : '#' + r.task), ...(extra || []).filter(Boolean).map(x => h('span', {}, '· ' + x)),
      h('span', { class: 'ag' }, GF.ago(r.updated_at)));
    const wait = waitingActs.get(key), sent = sentActs.get(key);
    if (wait || sent) {
      return h('div', { class: 'dc done' + (sent ? ' sent' : ''), 'data-key': key, 'data-task': r.task || '', 'data-kind': r.kind },
        h('span', { class: 'w' }, `${(wait || {}).label || sent} · ${loose ? 'need ' + r.need : '#' + r.task}`),
        wait ? h('button', { type: 'button', class: 'm-btn', onclick: () => undo(key) }, 'Undo') : h('span', { class: 'r' }, 'sent'));
    }
    const c0 = (r.cards || [])[0] || {};
    const btn = (label, cls, fn, extra) => h('button', { type: 'button', class: 'm-btn' + (cls ? ' ' + cls : ''), onclick: fn }, ...(extra || []), label);
    const box = h('div', { class: 'dc' + (decFocus === r.task ? ' focus' : ''), 'data-key': key, 'data-task': r.task || '', 'data-kind': r.kind });
    const sayBox = (prompt, action, doneWord, preset) => {
      const ta = h('textarea', { 'aria-label': prompt, placeholder: prompt }); if (preset) ta.value = preset;
      const s = h('div', { class: 'say' }, ta, h('div', { class: 'btns' },
        btn('Send', 'primary', () => { const t = ta.value.trim(); if (!t) { ta.focus(); return; } s.remove(); decide(r, doneWord, action, t); }),
        btn('Cancel', '', () => { s.remove(); if (decDirty) drawDecisions(); })));
      put(box, s); ta.focus();
    };
    if (r.kind === 'plan') {
      const pc = r.card || {};
      put(box, head('Plan', [r.size ? 'size ' + r.size : null]), h('div', { class: 't' }, pc.what || r.ask || r.title),
        pc.why ? h('div', { class: 'w' }, pc.why) : r.title && r.title !== (pc.what || r.ask) ? h('div', { class: 'w' }, r.title) : null,
        h('div', { class: 'btns' }, btn('Approve', 'primary', () => decide(r, 'Approved', 'approve')),
          btn('Change…', '', () => sayBox('What should change in the plan?', 'revise', 'Sent your change')),
          btn('Decline', 'dan', () => decide(r, 'Declined', 'decline')),
          btn('Read it', 'ghost', () => GF.openTaskPane(r.task))));
    } else if (r.kind === 'done') {  // #374: finished, waiting for your OK
      const d = r.done_check || {}, left = (d.left || []).filter(x => x.kind === 'step' && x.by);
      const stages = d.stages || [];
      put(box, head('Done?', [d.prod_missing ? d.missing + ' missing' : null]), h('div', { class: 't' }, d.outcome || r.ask),
        stages.length ? h('div', { class: 'w' }, GF.stageTrack(stages, d.where || []), d.prod_missing ? ` Not on ${d.missing}` : ` On ${d.missing || stages[stages.length - 1]}`) : null,
        left.length ? h('div', { class: 'w' }, left.map(x => `${x.category || 'step'} step declined by ${String(x.by).replace(/#\d+$/, '')}`).join(' · ')) : null,
        d.checked ? h('div', { class: 'w' }, 'Checked by ' + (d.checked.by === 'backoffice' ? 'the back office' : d.checked.by)) : null,
        h('div', { class: 'btns' }, btn('Approve done', 'primary', () => decide(r, 'Approved as done', 'done-approve')),
          btn(d.prod_missing ? `Send back: ship to ${d.missing}…` : 'Send back…', '', () => sayBox('What is missing? It resumes with your words.', 'send-back', 'Sent back', d.prod_missing ? `Re-file the ${d.missing} step and park on it. Don't close it until it's live.` : '')),
          btn('Details', 'ghost', () => GF.openTaskPane(r.task))));
    } else if (r.kind === 'question') {
      const qc = r.card || {}, opts = qc.options || [], ask = qc.ask || r.ask, why = r.why || qc.why;  // the park reason is the card's why (#134)
      const same = (a, b) => String(a || '').replace(/\W+/g, ' ').trim().toLowerCase() === String(b || '').replace(/\W+/g, ' ').trim().toLowerCase();
      put(box, head('Question'), h('div', { class: 't' }, ask), why && !same(why, ask) ? h('div', { class: 'w' }, why) : null,
        h('div', { class: 'btns' }, ...opts.map((o, i) => btn(o, i === 0 ? 'primary' : '', () => decide(r, `Answered “${o}”`, 'answer', o))),
          btn(opts.length ? 'Other…' : 'Answer…', opts.length ? '' : 'primary', () => sayBox('Your answer (the task resumes with it)', 'answer', 'Answered')),
          btn('Details', 'ghost', () => GF.openTaskPane(r.task))));
    } else {
      const touches = r.touches || c0.touches, undoW = r.undo || c0.undo;
      const kindWord = { production: 'Production', data: 'Data write', send: 'Send', share: 'Share', credential: 'Credential', delete: 'Delete', payment: 'Payment',
        machine: 'This machine', 'to-do': 'Your to-do' }[r.kind] || 'Step';
      const fp = fingerprinted(r);
      put(box, head(kindWord, [r.risk && r.risk !== 'none' ? r.risk : null, r.steps > 1 ? `${r.steps} steps` : null]), h('div', { class: 't' }, r.ask),
        c0.to ? h('div', { class: 'w' }, 'To ' + c0.to) : null, c0.draft ? h('div', { class: 'quote' }, c0.draft) : null,
        touches || undoW ? h('div', { class: 'w' }, [touches ? `Touches ${touches}.` : '', undoW ? `Undo: ${undoW}.` : ''].filter(Boolean).join(' ')) : null,
        h('div', { class: 'btns' }, btn(r.primary && r.primary.label || 'Approve', 'primary', () => decide(r, 'Approved', loose ? 'need-approve' : 'approve'), fp ? [icon('finger')] : null),
          loose ? null : btn('Details', 'ghost', () => GF.openTaskPane(r.task))));
    }
    return box;
  }
  function accountCard(c) {
    return h('div', { class: 'dc', 'data-key': c.key, 'data-kind': 'account' }, h('div', { class: 'k' }, h('span', { class: 'kd' }, c.head)),
      h('div', { class: 't' }, c.ask), c.why ? h('div', { class: 'w' }, c.why) : null,
      h('div', { class: 'btns' }, h('button', { type: 'button', class: 'm-btn primary', onclick: () => GF.openAddAccount(refresh, { renew: c.account, kind: c.cred }) }, c.primary.label),
        h('button', { type: 'button', class: 'm-btn', onclick: async () => { let j; try { j = await post('/api/account', { action: 'later', name: c.account, mark: c.mark }); } catch (x) { j = { ok: false }; }
          if (j.ok) refresh(); else toast(j.error || 'Not now', true); } }, 'Later')));
  }
  // the tap goes after UNDO_MS (or at once when the fingerprint is the confirmation, or the page is hidden)
  function decide(r, label, action, text) {
    const key = r.key, id = String(r.task || r.need);
    const run = async () => {
      waitingActs.delete(key);
      sentActs.set(key, label);
      drawDecisions();
      let j;
      try { j = await post('/api/act', { action, id, text: text || '' }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      if (!j.ok) { sentActs.delete(key); toast(j.error || 'That did not work', true); drawDecisions(); return; }
      toast(j.out || 'Done');
      refresh();
    };
    if (fingerprinted(r)) { run(); return; }
    waitingActs.set(key, { label, run, timer: setTimeout(run, UNDO_MS) });
    drawDecisions();
  }
  function undo(key) {
    const w = waitingActs.get(key); if (!w) return;
    clearTimeout(w.timer); waitingActs.delete(key);
    drawDecisions();
  }
  function flushActs() { for (const w of [...waitingActs.values()]) { clearTimeout(w.timer); w.run(); } }
  addEventListener('pagehide', flushActs);

  // ── #390: the pinned links: a tap opens one (an address in the browser, a task in its sheet); ↑ ↓ reorder, ✕ unpins; what you
  // open often is offered below to pin; kept offline (read-only then) ──
  let PN = null;
  async function loadPins() {
    let j = null;
    try { const r = await fetch('/api/m/pins', { cache: 'no-store' }); if (r.ok) j = await r.json(); } catch (e) { noteOffline('1'); }
    if (j && !j.error) { PN = j; GF.pinsSet(j.pins); }
    if (page === 'pins') drawPins();
  }
  async function pinDo(body) {
    let j;
    try { j = await post('/api/pins', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
    toast(j.out || j.error || 'Done', !j.ok);
    if (j.ok) { PN = { ...(PN || {}), pins: j.pins, suggestions: j.suggestions }; GF.pinsSet(j.pins); drawPins(); }
    return j.ok;
  }
  async function pinAdd() {
    const u = el.pnUrl.value.trim(); if (!u) { el.pnUrl.focus(); return; }
    if (await pinDo({ action: 'add', url: u })) el.pnUrl.value = '';
  }
  function pinOpen(p) {
    GF.pinNote(p.url, p.title);
    if (p.kind === 'task') openTask(Number(p.url.slice(5))); else window.open(p.url, '_blank', 'noopener');
  }
  function drawPins() {
    if (!el.pnBody) return;
    const ro = !!offlineSeen;
    el.pnOff.hidden = !ro; el.pnOff.textContent = ro ? 'Offline: the pins as they were, read-only until you’re back.' : '';
    el.pnForm.hidden = ro;
    const ps = (PN && PN.pins) || [], sg = (PN && PN.suggestions) || [];
    const KIND = { artifact: 'ARTIFACT', pr: 'PR', page: 'PAGE', task: 'TASK', link: 'LINK' };
    const hostOf = (u) => { try { return new URL(u, location.href).host.replace(/^www\./, ''); } catch (e) { return u; } };
    const ib = (ic, label, run, dis) => h('button', { type: 'button', class: 'm-ib clear', 'aria-label': label, disabled: dis || ro || null, onclick: run }, icon(ic));
    if (!PN) { el.pnBody.replaceChildren(h('div', { class: 'm-empty' }, 'Reading the pins…')); return; }
    const rows = ps.map((p, i) => h('div', { class: 'pn-r', 'data-id': p.id },
      h('button', { type: 'button', class: 'pn-o', onclick: () => pinOpen(p) }, h('span', { class: 'k ' + p.kind }, KIND[p.kind] || 'LINK'),
        h('span', { class: 'tt' }, h('b', { dir: 'auto' }, p.title), h('small', {}, p.kind === 'task' ? 'opens its sheet' : hostOf(p.url)))),
      ib('up', 'Move up', () => pinDo({ action: 'move', id: p.id, to: 'up' }), i === 0),
      ib('down', 'Move down', () => pinDo({ action: 'move', id: p.id, to: 'down' }), i === ps.length - 1),
      ib('x', 'Unpin ' + p.title, () => pinDo({ action: 'rm', id: p.id }))));
    const more = sg.map(s => h('div', { class: 'pn-r sg' },
      h('button', { type: 'button', class: 'pn-o', onclick: () => { GF.pinNote(s.url, s.title); window.open(s.url, '_blank', 'noopener'); } },
        h('span', { class: 'k ' + s.kind }, KIND[s.kind] || 'LINK'), h('span', { class: 'tt' }, h('b', { dir: 'auto' }, s.title), h('small', {}, `${hostOf(s.url)} · opened ${s.opens} times`))),
      h('button', { type: 'button', class: 'm-btn primary', disabled: ro || null, onclick: () => pinDo({ action: 'add', url: s.url, title: s.title }) }, 'Pin'),
      ib('x', 'Do not offer ' + s.title + ' again', () => pinDo({ action: 'dismiss', url: s.url }))));
    el.pnBody.replaceChildren(
      ...(rows.length ? rows : [h('div', { class: 'm-empty' }, 'Nothing pinned yet. Paste an address above, or star a link on the desk.')]),
      ...(more.length ? [h('div', { class: 'pn-sub' }, 'You open these often'), ...more] : []));
    const sub = document.getElementById('pn-sub'); if (sub) sub.textContent = ps.length ? String(ps.length) : '';
  }

  // ── #276: the running lists ──
  let LS = null, lsSel = null, lsFilter = 'open';
  const lsPending = new Map();  // item id → { timer, run, label, want } while its Undo shows
  const lsJust = new Set();     // ticked here this visit: they stay in Open, struck through, until the page is left
  let lsLast = null;
  async function loadLists() {
    let j = null;
    try { const r = await fetch('/api/m/lists', { cache: 'no-store' }); if (r.ok) j = await r.json(); } catch (e) { noteOffline('1'); }
    if (j && !j.error) LS = j;
    if (page === 'lists') drawLists();
  }
  const lsList = () => (LS && LS.lists || []).find(l => l.slug === lsSel) || null;
  const lsView = (it) => {
    let p = lsPending.get(it.id);
    if (!p) for (const x of lsPending.values()) if (x.kids && x.kids.has(it.id)) p = x;  // ticked with its parent (#313): one Undo for all
    return p ? { ...it, status: p.want, closed: p.want !== 'open', you: false, label: p.want } : it;
  };
  // sub-items (#313): the items come in tree order with depth, parent (its number) and kids {closed, all}
  const LS_FOLD = 'gf-m-lists-folded:';
  const lsFolded = (l) => { try { return new Set(JSON.parse(localStorage.getItem(LS_FOLD + l.slug) || '[]')); } catch (e) { return new Set(); } };
  const lsSaveFolded = (l, set) => { try { localStorage.setItem(LS_FOLD + l.slug, JSON.stringify([...set])); } catch (e) { /* this visit only */ } };
  function lsUnder(l, it) {
    const i = l.items.findIndex(x => x.id === it.id), out = [];
    for (let k = i + 1; k < l.items.length && l.items[k].depth > it.depth; k++) out.push(l.items[k]);
    return out;
  }
  const lsDay = (ts) => ts ? new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) : '';
  const lsWhen = (ts) => ts ? lsDay(ts) + ' ' + new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hour12: false }) : '';
  function lsChip(it) {
    if (it.status === 'task') return h('span', { class: 'ls-c task', title: it.label }, it.label);
    if (it.status === 'waiting') return h('span', { class: 'ls-c ' + (it.you ? 'you' : 'wait'), title: it.label }, it.label);
    if (it.status === 'done') return h('span', { class: 'ls-c done' }, 'done');
    if (it.status === 'decided') return h('span', { class: 'ls-c dec' }, 'decided');
    if (it.status === 'dropped') return h('span', { class: 'ls-c' }, 'dropped');
    return null;
  }
  function drawLists() {
    if (!el.lsBody) return;
    const ro = !!offlineSeen;
    el.lsOff.hidden = !ro;
    el.lsOff.textContent = ro ? 'Offline: the lists as they were, read-only until you’re back.' : '';
    const all = (LS && LS.lists || []).filter(l => !l.archived);
    const you = all.reduce((n, l) => n + (l.counts.you || 0), 0);
    el.lsSub.textContent = you ? `${you} wait${you === 1 ? 's' : ''} on you` : (all.length ? `${all.length} list${all.length === 1 ? '' : 's'}` : '');
    if (!LS) { el.lsBody.replaceChildren(h('div', { class: 'm-empty' }, 'Reading the lists…')); return; }
    if (!all.length) {
      el.lsChips.replaceChildren(); el.lsSeg.replaceChildren();
      el.lsBody.replaceChildren(h('div', { class: 'm-empty' }, `No lists yet. Tell ${name()} "start a list of …" or "add to my list: …", and they show here, off the table.`));
      return;
    }
    if (!all.some(l => l.slug === lsSel)) lsSel = (all.find(l => l.counts.you) || all[0]).slug;
    el.lsChips.replaceChildren(...all.map(l => h('button', { type: 'button', 'aria-pressed': String(l.slug === lsSel), 'data-list': l.slug,
      onclick: () => { lsSel = l.slug; lsJust.clear(); drawLists(); el.lsBody.scrollTop = 0; } }, l.title, l.counts.you ? h('span', { class: 'n' }, String(l.counts.you)) : null)));
    const cur = el.lsChips.querySelector('[aria-pressed="true"]'); if (cur && cur.scrollIntoView) cur.scrollIntoView({ inline: 'nearest', block: 'nearest' });
    const l = lsList(), items = l.items.map(lsView);
    const n = { open: items.filter(x => !x.closed).length, you: items.filter(x => x.you).length, all: items.length };
    if (lsFilter === 'you' && !n.you) lsFilter = 'open';
    el.lsSeg.replaceChildren(...[['open', 'Open'], ['you', 'You'], ['all', 'All']].map(([k, w]) =>
      h('button', { type: 'button', 'aria-pressed': String(lsFilter === k), 'data-filter': k, onclick: () => { lsFilter = k; drawLists(); } }, `${w} ${n[k]}`)));
    const want = (it) => lsFilter === 'all' ? true : lsFilter === 'you' ? it.you : (!it.closed || lsJust.has(it.id));
    const byN = new Map(items.map(x => [x.n, x])), keepN = new Set(), ctxN = new Set(), fold = lsFolded(l);
    for (const it of items) if (want(it)) { keepN.add(it.n); for (let p = byN.get(it.parent); p; p = byN.get(p.parent)) if (!keepN.has(p.n)) ctxN.add(p.n); }
    const shown = items.filter(it => (keepN.has(it.n) || ctxN.has(it.n)) && (lsFilter === 'you' || ![...(function* () { for (let p = byN.get(it.parent); p; p = byN.get(p.parent)) yield p; })()].some(p => fold.has(p.n))));
    shown.forEach(it => { it.ctx = !keepN.has(it.n); });
    const keep = el.lsBody.scrollTop;
    el.lsBody.replaceChildren(...(l.slug === 'today' && lsFilter !== 'you' ? [lsCal()] : []).filter(Boolean),
      ...(shown.length ? shown.map(it => lsRow(it, l, ro, fold)) : [h('div', { class: 'm-empty' }, lsFilter === 'you' ? 'Nothing here waits on you.' : 'Nothing open on this list.')]));
    el.lsBody.scrollTop = keep;
  }
  function lsCal() {  // #346: today's and tomorrow's meetings above the Today list, read-only (kept offline with the lists)
    const c = LS && LS.calendar;
    if (!c || !c.on || !((c.events || []).length || c.error)) return null;
    const rows = [];
    for (const [day, w] of [['today', 'On your calendar today'], ['tomorrow', 'Tomorrow']]) {
      const es = (c.events || []).filter(e => e.day === day);
      if (!es.length) continue;
      rows.push(h('h3', {}, w), ...es.map(e => h('div', { class: 'ev' + (e.past ? ' past' : '') + (e.kind === 'hold' ? ' hold' : ''), 'data-ev': e.id },
        h('span', { class: 'tm' }, e.time), h('span', { class: 'tt' }, e.title + (e.meet ? ' · Meet' : '') + (e.kind === 'hold' ? ' · hold, waiting for your yes' : '')))));
    }
    if (c.error) rows.push(h('div', { class: 'err' }, 'The calendar could not be read the last time.'));
    return h('div', { class: 'ls-cal', role: 'group', 'aria-label': 'Calendar' }, ...rows);
  }
  function lsRow(it, l, ro, fold) {
    const done = it.status === 'done', p = lsPending.get(it.id);
    const meta = [it.who || null, lsDay(it.said_at || it.created_at), done && (p || lsJust.has(it.id)) ? 'just now' : null].filter(Boolean).join(' · ');
    const par = !!(it.kids && it.kids.all), d = it.depth || 0;
    const bar = par ? h('span', { class: 'ls-pr', title: `${it.kids.closed} of ${it.kids.all} under it closed` },
      h('span', { class: 'bar' }, h('i', { style: `width:${Math.round(100 * it.kids.closed / it.kids.all)}%` })), `${it.kids.closed}/${it.kids.all}`) : null;
    const folded = par && fold && fold.has(it.n);
    return h('div', { class: 'ls-r' + (par ? ' par' : '') + (it.ctx ? ' ctx' : '') + (it.closed ? ' closed' : '') + (done ? ' done' : '') + (it.status === 'dropped' ? ' dropped' : ''),
      'data-id': it.id, 'data-n': it.n, 'data-depth': String(d), style: `--d:${d}` },
      h('button', { type: 'button', class: 'ls-box' + (done ? ' on' : ''), role: 'checkbox', 'aria-checked': String(done), disabled: ro,
        'aria-label': (done ? 'Not done: ' : 'Done: ') + it.text, onclick: () => lsAct(it, l, done ? 'reopen' : 'tick') }, done ? icon('check') : null),
      h('button', { type: 'button', class: 'ls-t', onclick: () => lsItem(it.id) }, h('span', { class: 'tx', dir: 'auto' }, it.text),
        h('span', { class: 'mt' }, lsChip(it), bar, meta)),
      par ? h('button', { type: 'button', class: 'ls-fold', 'aria-expanded': String(!folded), 'aria-label': (folded ? 'Show' : 'Hide') + ' what is under ' + it.text,
        onclick: () => { const f = lsFolded(l); f.has(it.n) ? f.delete(it.n) : f.add(it.n); lsSaveFolded(l, f); drawLists(); } }, icon(folded ? 'right' : 'down')) : null);
  }
  // a tick, an untick or a drop waits UNDO_MS behind the bar; the rest go at once
  function lsAct(it, l, action, all) {
    const want = { tick: 'done', reopen: 'open', drop: 'dropped' }[action];
    const open = want === 'open' || all ? [] : lsUnder(l, it).filter(x => !x.closed && !lsView(x).closed);
    if (open.length && !lsPending.has(it.id)) {  // a parent with open work under it asks first: Tick all N, then the usual Undo
      lsConfirm(it, l, action, open.length); return;
    }
    const old = lsPending.get(it.id);
    if (old) {  // a second tap on the same item takes the first back (the Undo, on the item itself)
      clearTimeout(old.timer); lsPending.delete(it.id); lsJust.delete(it.id); if (old.kids) old.kids.forEach(k => lsJust.delete(k));
      lsBar(); drawLists(); return;
    }
    if (want === it.status) return;
    const label = ({ tick: 'Ticked', reopen: 'Reopened', drop: 'Dropped' })[action] + ` ${it.n} · ${it.text}`;
    const run = async () => {
      lsPending.delete(it.id);
      let j;
      try { j = await post('/api/lists/item', { action, list: l.slug, n: it.n, ...(all ? { all: true } : {}) }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      if (!j.ok) { toast(j.error || 'That did not work', true); lsJust.delete(it.id); }
      await loadLists(); lsBar(); refresh();
    };
    const kids = all ? new Set(lsUnder(l, it).filter(x => !x.closed).map(x => x.id)) : null;
    if (want === 'done') { lsJust.add(it.id); if (kids) kids.forEach(k => lsJust.add(k)); }
    lsPending.set(it.id, { timer: setTimeout(run, UNDO_MS), run, label: label + (kids && kids.size ? ` + ${kids.size} under it` : ''), want, kids });
    lsLast = it.id;
    lsBar(); drawLists();
  }
  function lsConfirm(it, l, action, n) {
    const d = h('dialog', { class: 'm-sheet ls-it', id: 'm-ls-confirm', 'aria-label': 'Open items under this one' });
    const close = () => { d.close(); d.remove(); };
    const verb = action === 'drop' ? 'Drop' : 'Tick';
    d.append(h('div', { class: 'sh-grab', 'aria-hidden': 'true' }),
      h('div', { class: 'sh-body' }, h('h3', { dir: 'auto' }, it.text),
        h('p', { class: 'dt' }, `${n} item${n === 1 ? '' : 's'} under it ${n === 1 ? 'is' : 'are'} still open.`),
        h('div', { class: 'ls-acts' },
          h('button', { type: 'button', class: 'm-btn primary', 'data-ask': 'all', onclick: () => { close(); lsAct(it, l, action, true); } }, `${verb} all ${n + 1}`),
          h('button', { type: 'button', class: 'm-btn', onclick: close }, 'Cancel'))));
    d.addEventListener('close', () => d.remove());
    d.addEventListener('click', (e) => { if (e.target === d) close(); });
    document.body.append(d);
    d.showModal();
  }
  function lsBar() {
    const p = lsPending.get(lsLast) || [...lsPending.values()].pop();
    el.lsBar.hidden = !p;
    if (!p) return;
    el.lsBar.replaceChildren(h('span', { title: p.label }, p.label), h('button', { type: 'button', onclick: () => {
      for (const [id, x] of lsPending) if (x === p) { clearTimeout(x.timer); lsPending.delete(id); lsJust.delete(id); if (x.kids) x.kids.forEach(k => lsJust.delete(k)); }
      lsBar(); drawLists(); } }, 'Undo'));
  }
  function lsFlush() { for (const x of [...lsPending.values()]) { clearTimeout(x.timer); x.run(); } }
  addEventListener('pagehide', lsFlush);
  // an item, tapped: its full text, where it came from, and the actions as big buttons
  const LS_HIST = { add: 'added', tick: 'ticked', reopen: 'reopened', drop: 'dropped', wait: 'waiting on', decide: 'decided:', link: 'linked to',
    task: 'made a task:', edit: 'edited', done: 'ticked:', note: '', move: 'moved' };
  function lsItem(id) {
    const l = lsList(); if (!l) return;
    const raw = l.items.find(x => x.id === id); if (!raw) return;
    const it = lsView(raw), ro = !!offlineSeen;
    const d = h('dialog', { class: 'm-sheet ls-it', id: 'm-ls-item', 'aria-label': it.text });
    const close = () => { d.close(); d.remove(); };
    const btn = (label, cls, fn, extra) => h('button', { type: 'button', class: 'm-btn' + (cls ? ' ' + cls : ''), disabled: ro && cls !== 'ghost', onclick: fn }, ...(extra || []), label);
    const send = async (action, text, extra) => {
      let j;
      try { j = await post('/api/lists/item', { action, list: l.slug, n: it.n, text: text || '', ...(extra || {}) }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      toast(j.out || j.error || 'Done', !j.ok);
      if (j.ok) { close(); await loadLists(); refresh(); }
    };
    const acts = h('div', { class: 'ls-acts' });
    const say = (prompt, action, extra) => {
      const ta = h('textarea', { 'aria-label': prompt, placeholder: prompt, rows: 2 });
      const box = h('div', { class: 'ls-say' }, ta, h('div', { class: 'btns' },
        h('button', { type: 'button', class: 'm-btn primary', onclick: () => { const t = ta.value.trim(); if (!t) { ta.focus(); return; } send(action, t, extra); } }, 'Save'),
        h('button', { type: 'button', class: 'm-btn', onclick: () => box.remove() }, 'Cancel')));
      const old = d.querySelector('.ls-say'); if (old) old.remove();
      acts.after(box); ta.focus();
    };
    // what is under it, each with its own tick (#313)
    const kidRows = lsUnder(l, raw).map(lsView);
    const kidsBox = kidRows.length ? h('div', { class: 'ls-kids' }, h('div', { class: 'k' }, `Under it · ${raw.kids.closed}/${raw.kids.all}`),
      ...kidRows.map(k => { const dn = k.status === 'done';
        return h('div', { class: 'kr' + (k.closed ? ' closed' : ''), style: `padding-left:${(k.depth - raw.depth - 1) * 22}px`, 'data-n': k.n },
          h('button', { type: 'button', class: 'ls-box' + (dn ? ' on' : ''), role: 'checkbox', 'aria-checked': String(dn), disabled: ro,
            'aria-label': (dn ? 'Not done: ' : 'Done: ') + k.text, onclick: () => { close(); lsAct(l.items.find(x => x.id === k.id), l, dn ? 'reopen' : 'tick'); } }, dn ? icon('check') : null),
          h('span', { class: 'tx', dir: 'auto' }, k.text)); })) : null;
    const from = [it.who ? 'From ' + it.who : null, [it.source, lsWhen(it.said_at)].filter(Boolean).join(' '), 'added by ' + (it.added_by || '?')].filter(Boolean).join(' · ');
    put(acts, it.closed ? btn('Reopen', 'primary', () => { close(); lsAct(raw, l, 'reopen'); })
      : btn('Done', 'primary', () => { close(); lsAct(raw, l, 'tick'); }, [icon('check')]),
      it.status === 'task' ? btn('Open #' + it.task_id, '', () => { close(); GF.openTaskPane(it.task_id); }) : btn('Make a task', '', () => send('task')),
      btn('Waiting on…', '', () => say('Waiting on whom? (you, or a name)', 'wait')),
      btn('Decided…', '', () => say('What was decided?', 'decide')),
      it.depth < 2 ? btn('＋ Add a sub-item', '', () => say('The sub-item…', 'add', { under: it.n })) : null,
      btn('Ask ' + name(), '', () => { close(); go('chat'); el.input.value = `About item ${it.n} on the "${l.title}" list: `; growInput(); el.input.focus(); }),
      it.status === 'dropped' ? null : btn('Drop', 'dan', () => { close(); lsAct(raw, l, 'drop'); }));
    const hist = (it.history || []).slice(-6).map(e => h('div', {}, lsWhen(e.at) + ' · ' + [e.who === 'its task' ? '' : e.who, LS_HIST[e.action] ?? e.action,
      e.action === 'add' ? '' : e.text].filter(Boolean).join(' ')));
    d.append(h('div', { class: 'sh-grab', 'aria-hidden': 'true' }),
      h('div', { class: 'sh-hd' }, h('span', { class: 'ls-crumb', style: 'flex:1' }, `${l.title} · item ${it.n} · ${it.label}`),
        h('button', { type: 'button', class: 'm-ib clear', 'aria-label': 'Close', onclick: close }, icon('down'))),
      h('div', { class: 'sh-body' }, h('h3', { dir: 'auto' }, it.text), it.detail ? h('p', { class: 'dt', dir: 'auto' }, it.detail) : null,
        h('div', { class: 'fr' }, from), kidsBox, acts, hist.length ? h('div', { class: 'hs' }, ...hist) : null));
    d.addEventListener('close', () => d.remove());
    d.addEventListener('click', (e) => { if (e.target === d) close(); });
    document.body.append(d);
    d.showModal();
  }

  // ── #310: one type scale on the phone (12 secondary, 13 labels, 14 body, 15 titles, 17 headings; 16 in a box you type
  // in). The desk's own parts shown here (a task's pane, Home's tiles) are drawn in the desk's sizes (11 to 16 px):
  // each text in them is put on the step of the scale at or below its size, as they draw ──
  const SCALE = [12, 13, 14, 15, 17];
  const onScale = (f) => SCALE.reduce((a, s) => s <= f ? s : a, SCALE[0]);
  function snapType(root) {
    for (const e of [root, ...root.querySelectorAll('*')]) {
      if (e.matches('textarea, input, select, svg, svg *') || e.closest('.rq-x, .att-x')) continue;
      if (![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
      const f = parseFloat(getComputedStyle(e).fontSize);
      if (f && !SCALE.includes(f)) e.style.fontSize = onScale(f) + 'px';
    }
  }
  const snapping = new WeakSet();
  function keepOnScale(root) {  // now, and whenever it draws again (it redraws while open)
    if (!root || snapping.has(root)) return;
    snapping.add(root);
    let queued = false;
    const run = () => { queued = false; snapType(root); };
    new MutationObserver(() => { if (!queued) { queued = true; requestAnimationFrame(run); } }).observe(root, { childList: true, subtree: true, characterData: true });
    run();
  }
  new MutationObserver((list) => {  // the desk's parts arrive as dialogs on the body
    for (const m of list) for (const n of m.addedNodes) if (n.nodeType === 1 && n.matches('dialog.task-pane, #m-new')) keepOnScale(n);
  }).observe(document.body, { childList: true });
  for (const d of document.querySelectorAll('dialog.task-pane, #m-new')) keepOnScale(d);

  // ── the chat: a mic mark where a message came by voice (the call tags it [voice]) ──
  function markVoice() {
    for (const b of el.log.querySelectorAll('.cl-turn.you .cl-body:not([data-v])')) {
      b.dataset.v = '1';
      const first = b.firstChild && b.firstChild.nodeType === 3 ? b.firstChild : b.querySelector('p') && b.querySelector('p').firstChild;
      if (!first || first.nodeType !== 3) continue;
      const m = /^\s*\[voice(?: [a-z]{2})?\]\s*/.exec(first.textContent);
      if (!m) continue;
      first.textContent = first.textContent.slice(m[0].length);
      b.prepend(h('div', { class: 'cl-voice' }, icon('mic'), 'by voice'));
    }
  }

  function noteOffline(flag) {
    if (!el.off) return;
    if (flag) {
      offlineSeen = offlineSeen || Date.now();
      // #308: the network's name, from the dashboard's config (kept with the hello, so it's there offline too)
      const t = navigator.onLine ? `Can’t reach your computer. Is ${(H && H.net) || 'your private network'} on? Showing what was there before, read-only until it’s back.`
        : 'Offline: showing what was there before. Messages you type wait and go when you’re back online.';
      for (const x of [el.off, el.chatOff]) { x.hidden = false; x.textContent = t; }
    } else if (offlineSeen) { offlineSeen = null; el.off.hidden = true; el.chatOff.hidden = true; flushWaiting(); }
  }

  // the box grows with what's typed (five lines at most: the CSS's max-height), and back to one line once it's sent.
  // #310: its height counts its border (the box's inner space): from scrollHeight alone the words overflowed by it; and
  // it shows a scrollbar only once the words pass five lines (at rest, a scrollbar showed by an empty box)
  function growInput() {
    const t = el.input;
    t.style.height = 'auto';
    const want = t.scrollHeight + t.offsetHeight - t.clientHeight, most = parseFloat(getComputedStyle(t).maxHeight) || Infinity;
    if (t.value) t.style.height = Math.min(want, most) + 'px';
    t.style.overflowY = t.value && want > most + 1 ? 'auto' : 'hidden';
    el.form.classList.toggle('typing', !!t.value.trim());
  }

  // ── typed offline: it waits on the phone and goes on reconnect ──
  const waiting = () => store.get('gf-m-outbox', []);
  function offlineSubmit(e) {
    if (navigator.onLine && !offlineSeen) return;
    e.preventDefault(); e.stopImmediatePropagation();
    const text = el.input.value.trim();
    if (!text) return;
    const reply = chat ? chat.reply.take() : null;  // #297: what it answers goes with it
    store.set('gf-m-outbox', [...waiting(), { text, at: Date.now(), ...(reply ? { reply } : {}) }]);
    el.input.value = ''; growInput();
    drawWait();
  }
  function drawWait() {
    const w = waiting();
    el.wait.hidden = !w.length;
    el.wait.textContent = w.length ? `${w.length} message${w.length === 1 ? '' : 's'} wait${w.length === 1 ? 's' : ''} for the connection: ${w[0].reply ? '↩ ' : ''}“${w[0].text.slice(0, 60)}${w[0].text.length > 60 ? '…' : ''}”` : '';
  }
  let flushing = false;
  async function flushWaiting() {
    if (flushing || !navigator.onLine) return;
    flushing = true;
    try {
      for (let w = waiting(); w.length; w = waiting()) {
        let j;
        try { j = await post('/api/chat', w[0].reply ? { text: w[0].text, reply: w[0].reply } : { text: w[0].text }); } catch (e) { break; }
        if (!j.ok) break;
        store.set('gf-m-outbox', waiting().slice(1));
      }
    } finally { flushing = false; drawWait(); if (chat) chat.refresh(); }
  }
  addEventListener('online', () => { noteOffline(null); flushWaiting(); refresh(); });
  addEventListener('offline', () => noteOffline('1'));

  // ── one message by voice (the call is the phone button) ──
  let rec = null;
  function dictate() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { toast('This browser can’t take speech; use the keyboard’s mic', true); return; }
    if (rec) { rec.stop(); return; }
    rec = new SR();
    const cl = store.get('gf-call-lang', (H.call || {}).lang || 'en-US');
    rec.lang = cl === 'auto' ? 'en-US' : cl;  // "Both" is for a call heard by Groq
    rec.interimResults = true; rec.continuous = false;
    const before = el.input.value ? el.input.value.trim() + ' ' : '';
    rec.onresult = (e) => { el.input.value = before + [...e.results].map(r => r[0].transcript).join(' ').trim(); growInput(); };
    rec.onend = () => { rec = null; el.mic.setAttribute('aria-pressed', 'false'); growInput(); el.input.focus(); };
    rec.onerror = (e) => { if (e.error !== 'no-speech' && e.error !== 'aborted') toast('The mic: ' + e.error, true); };
    el.mic.setAttribute('aria-pressed', 'true');
    rec.start();
  }

  // ── the stream: the chat as it is written (a line refreshes the chat, the call speaks it); "queue" when a task or a
  // decision changed: the state is read again then, not on a timer ──
  let qTimer = null;
  const soon = () => { clearTimeout(qTimer); qTimer = setTimeout(refresh, 400); };
  function openStream() {
    if (es || document.hidden || !window.EventSource) return;
    es = new EventSource('/api/chat/stream');
    es.addEventListener('line', (e) => {
      let r = null; try { r = JSON.parse(e.data); } catch (x) { return; }
      if (chat && page === 'chat') chat.refresh();
      dispatchEvent(new CustomEvent('gf-line', { detail: r }));
    });
    es.addEventListener('live', (e) => {  // #312: the reply as it is written (the chat draws it, the call speaks it)
      let r = null; try { r = JSON.parse(e.data); } catch (x) { return; }
      dispatchEvent(new CustomEvent('gf-live', { detail: r }));
    });
    es.addEventListener('tool', () => { if (chat && page === 'chat') chat.refresh(); dispatchEvent(new CustomEvent('gf-tool')); });  // #453: the step line
    es.addEventListener('stuck', () => { if (chat && page === 'chat') chat.refresh(); dispatchEvent(new CustomEvent('gf-stuck')); soon(); });  // #453
    es.addEventListener('queue', soon);
    es.addEventListener('state', (e) => { try { dispatchEvent(new CustomEvent('gf-state', { detail: JSON.parse(e.data) })); } catch (x) { /* */ } soon(); });
    es.addEventListener('hello', (e) => { try { const d = JSON.parse(e.data); newBuild(d.build); dispatchEvent(new CustomEvent('gf-state', { detail: d })); } catch (x) { /* */ } });
    es.onerror = () => { if (es && es.readyState === 2) { es = null; setTimeout(openStream, 3000); } };
  }
  function closeStream() { if (es) { es.close(); es = null; } }
  // a call keeps its stream while the screen is on (Wake Lock); a hidden app gets notifications instead
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { flushActs(); if (!(window.GFCall && window.GFCall.active())) closeStream(); }
    else { openStream(); refresh(); hello(); }
  });

  // ── #310: a new install reaches an app kept open in the background. The operator's phone loaded the app at 07:24, 0.6.11
  // went in at 07:29, and the old page ran until 09:03 ("still overflowing … font too big"): every file is sent no-store
  // and the service worker asks the network first, but a page already running keeps its old code. The dashboard says
  // which build it serves (hello, and the stream's hello: on every reconnect, so also right after its restart); when
  // that isn't this page's, the page reloads, once per build, and never under your thumb: not while there are words in a
  // box, a call, a decision or a tick behind its Undo (it tries again in 20 s) ──
  let buildWait = null;
  function newBuild(b) {
    if (!b || !BUILD || /^@@/.test(BUILD) || b === BUILD) return;
    let tried = null; try { tried = sessionStorage.getItem('gf-m-build'); } catch (e) { /* private window */ }
    if (tried === b) return;  // reloaded for it once already: no loop if the two never agree
    const typing = [...document.querySelectorAll('textarea')].some(t => t.value.trim() && t.getClientRects().length);
    if (document.hidden || typing || waitingActs.size || lsPending.size || (window.GFCall && window.GFCall.active())) {
      clearTimeout(buildWait); buildWait = setTimeout(() => newBuild(b), 20000); return;
    }
    try { sessionStorage.setItem('gf-m-build', b); } catch (e) { /* */ }
    location.reload();
  }

  // ── setting up this phone: notifications and the fingerprint ──
  function setupCard() {
    const box = h('div', { class: 'm-setup', id: 'm-setup', hidden: true });
    drawSetup(box);
    return box;
  }
  function drawSetup(box) {
    box = box || el.setup;
    const remote = KIND === 'remote';
    const pushOn = H.push && H.push.on, fp = H.fingerprint || {};
    const dismissed = store.get('gf-m-setup-done', false);
    const want = remote && !dismissed && (!pushOn || fp.can_add);
    box.hidden = !want;
    if (!want) return;
    const step = (done, n, title, sub, btn) => h('div', { class: 'm-step' + (done ? ' done' : '') }, h('span', { class: 'n' }, done ? '✓' : n),
      h('div', { class: 'tx' }, h('b', {}, title), h('small', {}, sub)), done ? h('span') : btn);
    box.replaceChildren(...[
      h('div', { class: 'hd' }, h('b', {}, 'Set up this phone'), h('button', { type: 'button', onclick: () => { store.set('gf-m-setup-done', true); box.hidden = true; } }, 'Later')),
      step(pushOn, 1, 'Allow notifications', 'Plans, questions and replies reach you with the app closed.',
        h('button', { type: 'button', class: 'm-btn primary', id: 'm-push-on', onclick: enablePush }, 'Allow')),
      fp.on || fp.can_add ? step(fp.on, 2, 'Fingerprint for risky steps', 'Going live, writing data, sending: your fingerprint, not a tap. Only now, on this phone’s first visit.',
        h('button', { type: 'button', class: 'm-btn', id: 'm-fp-on', onclick: enableKey }, 'Set up')) : null].filter(Boolean));
  }
  async function hello() {
    try { H = { ...H, ...(await (await realFetch('/api/m/hello', { cache: 'no-store' })).json()) }; } catch (e) { /* keep what we had */ }
    drawSetup();
    newBuild(H && H.build);
  }
  async function enablePush() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window) || !window.Notification) {
      toast('This browser has no notifications for web apps. On an iPhone, add it to the Home Screen first (Share › Add to Home Screen).', true); return;
    }
    const perm = await Notification.requestPermission();
    if (perm !== 'granted') { toast('Notifications are off for this app: allow them in the phone’s settings', true); return; }
    try {
      const reg = await navigator.serviceWorker.ready;
      let sub = await reg.pushManager.getSubscription();
      if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: unb64u(H.push.key) });
      const j = await post('/api/push/sub', { subscription: sub.toJSON() });
      toast(j.ok ? 'Notifications on' : (j.error || 'Not saved'), !j.ok);
    } catch (e) { toast('Notifications: ' + e.message, true); }
    hello();
  }
  async function enableKey() {
    if (!window.PublicKeyCredential) { toast('This browser has no fingerprint for web pages', true); return; }
    try {
      const fp = await post('/api/webauthn/challenge', { purpose: 'register' });
      if (!fp.ok) { toast(fp.error || 'Not now', true); return; }
      const cred = await navigator.credentials.create({ publicKey: { challenge: unb64u(fp.challenge), rp: { id: fp.rpId, name: name() },
        user: { id: unb64u(fp.user.id), name: fp.user.name, displayName: name() + ' on this phone' },
        pubKeyCredParams: [{ type: 'public-key', alg: -7 }], timeout: fp.timeout, attestation: 'none',
        authenticatorSelection: { authenticatorAttachment: 'platform', userVerification: 'required', residentKey: 'discouraged' } } });
      const j = await post('/api/webauthn/register', { response: { clientDataJSON: b64u(cred.response.clientDataJSON),
        attestationObject: b64u(cred.response.attestationObject) } });
      toast(j.ok ? 'Fingerprint set up' : (j.error || 'Not saved'), !j.ok);
    } catch (e) { toast('Fingerprint: ' + e.message, true); }
    hello();
  }

  // ── ⋯ this phone: notifications, the fingerprint, the call's language, the motion, what tasks made lately ──
  async function openSheet() {
    const lang = store.get('gf-call-lang', (H.call || {}).lang || 'en-US');
    const motion = el.stage.dataset.motion || 'light';
    const line = (title, sub, ...btns) => h('div', { class: 'line' }, h('div', {}, title, sub ? h('small', {}, sub) : null), h('div', { class: 'bs' }, ...btns));
    const pick = (label, on, fn, attrs) => h('button', { type: 'button', class: 'm-btn', 'aria-pressed': String(!!on), onclick: fn, ...(attrs || {}) }, label);
    const remote = KIND === 'remote';
    const made = h('div', { class: 'line', id: 'm-made' }, h('div', {}, 'Made lately', h('small', {}, 'Pages, published pages and links tasks made')));
    let d = null;
    const close = () => { d.close(); d.remove(); };
    const again = () => { close(); openSheet(); };
    const rowsEl = [
      remote ? line('Notifications', H.push && H.push.on ? 'On' : 'Off', H.push && H.push.on
        ? h('button', { type: 'button', class: 'm-btn', onclick: async () => { const j = await post('/api/push/test', {}); toast(j.out || j.error, !j.ok); } }, 'Send a test')
        : h('button', { type: 'button', class: 'm-btn primary', onclick: () => { close(); enablePush(); } }, 'Allow')) : null,
      remote ? line('Fingerprint', (H.fingerprint || {}).on ? 'Set up: production, data and send steps ask for it' : (H.fingerprint || {}).can_add
        ? 'Not set up yet' : 'Not set up: those steps are approved at the computer') : null,
      line('Call language', 'What you speak and hear in a call' + (lang === 'auto' ? ': either, each heard as it comes' : ''),
        pick('English', lang.startsWith('en'), () => { store.set('gf-call-lang', 'en-US'); again(); }),
        pick('اردو', lang.startsWith('ur'), () => { store.set('gf-call-lang', 'ur-PK'); again(); }, { lang: 'ur' }),
        pick('Both', lang === 'auto', () => { store.set('gf-call-lang', 'auto'); again(); })),
      line('Calls', callLine(), h('button', { type: 'button', class: 'm-btn', onclick: () => { close(); openCalls(); } }, 'Set up')),
      line('Motion', 'The blocks that need you: Light is easy on the battery',
        ...['smooth', 'light', 'still'].map(m => pick(m[0].toUpperCase() + m.slice(1), motion === m, () => { store.set('gf-m-motion', m); el.stage.dataset.motion = m; again(); }))),
      ((S && S.nodes && S.nodes.nodes) || []).length ? line('Computers', `${S.nodes.nodes.length + 1} computers · ` +
        S.nodes.nodes.map(n => `${n.name} ${n.state === 'ok' ? 'online' : n.state}`).join(', '),
        h('button', { type: 'button', class: 'm-btn', onclick: () => { close(); openComputers(); } }, 'Open')) : null,
      made,
      line('The full dashboard', 'The desk’s own page: heavier, for a bigger screen', h('a', { class: 'm-btn', href: '/3d' }, 'Open')),
      remote && H.device ? line('Forget this phone', 'Its notifications and fingerprint go; it comes back as a new phone next time',
        h('button', { type: 'button', class: 'm-btn dan', onclick: async () => {
          const j = await post('/api/devices', { action: 'unpair', id: H.device.id });
          if (j.ok) location.replace('/m'); else toast(j.error || 'Not done', true);
        } }, 'Forget')) : null];
    d = h('dialog', { class: 'm-sheet', id: 'm-sheet', 'aria-label': 'This phone' },
      h('div', { class: 'sh-grab', 'aria-hidden': 'true' }),
      h('div', { class: 'sh-hd' }, h('h2', {}, remote && H.device ? H.device.name : 'This screen'),
        h('button', { type: 'button', class: 'm-ib clear', 'aria-label': 'Close', onclick: close }, icon('down'))),
      h('div', { class: 'sh-body' }, ...rowsEl.filter(Boolean)));  // a row that isn't there is dropped (append() writes a null as "null")
    d.addEventListener('click', (e) => { if (e.target === d) close(); });
    document.body.append(d);
    d.showModal();
    let j = { pages: [] };
    try { j = await (await fetch('/api/m/pages', { cache: 'no-store' })).json(); } catch (e) { /* offline: what was there */ }
    const kind = { page: 'page', artifact: 'published', link: 'link' };
    const list = (j.pages || []).slice(0, 6).map(p => h('a', { class: 'm-row', href: p.url, target: '_blank', rel: 'noopener noreferrer' },
      h('span', { class: 't' }, h('span', { class: 'k' }, kind[p.kind] || p.kind), p.title), h('span', { class: 'r' }, p.at ? GF.ago(p.at) : ''),
      p.task ? h('span', { class: 's' }, `#${p.task}` + (p.task_title ? ' ' + p.task_title : '')) : null));
    made.after(...(list.length ? list : [h('div', { class: 'm-empty' }, 'Nothing in the last three weeks.')]));
  }

  // ── ⋯ › Computers (#263): each computer, its accounts' week, what runs there; Pause / Resume. Adding a computer and
  // revoking one are the desk's (a join code must not travel).
  function openComputers() {
    const V = (S && S.nodes) || { nodes: [] };
    let d = null;
    const close = () => { d.close(); d.remove(); };
    const bar = (p) => h('span', { style: 'display:inline-block;width:64px;height:6px;border-radius:3px;background:rgba(127,127,127,.25);overflow:hidden;vertical-align:middle' },
      h('i', { style: `display:block;height:100%;width:${Math.max(0, Math.min(100, +p || 0))}%;background:var(--accent,currentColor)` }));
    const word = { ok: 'online', quiet: 'quiet', offline: 'offline', paused: 'paused' };
    const card = (n) => h('div', { class: 'line stack', 'data-node': n.name },
      h('div', {}, `${n.name} · ${word[n.state] || n.state}`, h('small', {}, [n.os, `${n.running} running`, n.health && n.health.mem_pct != null ? `memory ${n.health.mem_pct}%` : null,
        n.last_seen ? `seen ${GF.ago(n.last_seen) + ' ago'}` : null].filter(Boolean).join(' · ')),
        ...(n.accounts || []).map(a => h('small', {}, `${a.name} `, bar(a.seven_day), ` week ${a.seven_day == null ? '–' : a.seven_day + '%'}`)),
        ...(n.tasks || []).map(t => h('small', {}, `#${t.id} ${t.title} · ${t.status}${t.account ? ' · ' + t.account : ''}`))),
      h('div', { class: 'bs' }, h('button', { type: 'button', class: 'm-btn', onclick: async () => {
        const j = await post('/api/nodes', { action: n.paused ? 'resume' : 'pause', name: n.name }); toast(j.out || j.error, !j.ok);
        if (j.ok) { close(); await refresh(); openComputers(); } } }, n.paused ? 'Resume' : 'Pause')));
    d = h('dialog', { class: 'm-sheet', id: 'm-computers', 'aria-label': 'Computers' },
      h('div', { class: 'sh-grab', 'aria-hidden': 'true' }),
      h('div', { class: 'sh-hd' }, h('h2', {}, 'Computers'), h('button', { type: 'button', class: 'm-ib clear', 'aria-label': 'Close', onclick: close }, icon('down'))),
      h('div', { class: 'sh-body' }, h('div', { class: 'line stack', 'data-node': 'here' }, h('div', {}, 'this PC · hub', h('small', {}, `${(V.here || {}).running || 0} running`),
          ...(S.accounts || []).map(a => h('small', { 'data-acct': a.name }, `${a.name}${[a.kind === 'token' ? '1-year token' : 'sign-in', a.owner || '', a.mode === 'nights' ? 'nights only' + (a.keeps ? `, owner keeps ${a.keeps}%` : '') : a.mode === 'handed' ? 'handed over' : ''].filter(Boolean).map(x => ' · ' + x).join('')} `,
            bar((a.usage || {}).seven_day), ` week ${(a.usage || {}).seven_day == null ? '–' : Math.round(a.usage.seven_day) + '%'}`)))),
        ...(V.nodes || []).map(card), h('div', { class: 'm-empty' }, 'Adding a computer and revoking one are done at the desk.')));
    d.addEventListener('click', (e) => { if (e.target === d) close(); });
    document.body.append(d);
    d.showModal();
  }

  // ── ⋯ › Calls (#307): who hears you (Groq through your computer, or the phone) and whose voice reads the replies (the
  // phone's own, or Piper on your computer: both free); the Groq key found (never the key); this week's spend; a test of
  // Piper. The pickers write the desk's settings (CALL_EARS, CALL_VOICE).
  const ENG = { groq: 'Groq', piper: 'Piper', phone: 'the phone' };
  function callLine(v) {
    v = v || (H.call || {}).engines;
    if (!v || !v.voice) return 'The phone hears and speaks';
    return `Hears: ${ENG[v.ears]} · speaks: ${ENG[v.voice.en]} · $${(+v.spend || 0).toFixed(2)} of $${v.cap} this week`;
  }
  async function openCalls() {
    let v = null;
    try { v = await (await fetch('/api/call/status', { cache: 'no-store' })).json(); } catch (e) { toast('Could not reach your computer', true); return; }
    H.call = { ...(H.call || {}), engines: v };
    let d = null;
    const close = () => { d.close(); d.remove(); };
    const again = () => { close(); openCalls(); };
    const set = async (k, val) => {
      let j; try { j = await post('/api/settings', { change: { [k]: val } }); } catch (e) { j = { ok: false, error: 'Could not reach your computer' }; }
      if (!j || !j.ok) toast((j && j.error) || 'Not saved', true);
      again();
    };
    const pick = (label, on, fn) => h('button', { type: 'button', class: 'm-btn', 'aria-pressed': String(!!on), onclick: fn }, label);
    const line = (title, sub, ...btns) => h('div', { class: btns.length > 2 ? 'line stack' : 'line' }, h('div', {}, title, sub ? h('small', {}, sub) : null), h('div', { class: 'bs' }, ...btns));
    const now = (lang) => { const p = lang ? v.picked.voice[lang] : v.picked.ears, n = lang ? v.voice[lang] : v.ears, why = v.why[lang || 'ears'];
      return n === p ? `Now: ${ENG[n]}` : `Now: the phone (${why})`; };
    async function test() {
      let r; try { r = await fetch('/api/call/say', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Varys-Token': GF.TOKEN },
        body: JSON.stringify({ text: 'Varys here. Claude Code finished task 307, and the tests are green.', lang: 'en', test: true }) }); }
      catch (e) { toast('Could not reach your computer', true); return; }
      if (!r.ok) { const j = await r.json().catch(() => ({})); toast(j.error || 'No voice', true); return; }
      const rate = +r.headers.get('X-Audio-Rate') || 22050, buf = new Int16Array(await r.arrayBuffer());
      const ac = new (window.AudioContext || window.webkitAudioContext)(), ab = ac.createBuffer(1, buf.length || 1, rate), ch = ab.getChannelData(0);
      for (let i = 0; i < buf.length; i++) ch[i] = buf[i] / 32768;
      const src = ac.createBufferSource(); src.buffer = ab; src.connect(ac.destination); src.onended = () => ac.close(); src.start();
    }
    const k = v.keys || {};
    const keys = k.state === 'open' ? `${k.file} can be read by others, so it isn't used: chmod 600 it`
      : `Groq key ${k.groq ? 'found' : `missing (${k.file})`}`;
    d = h('dialog', { class: 'm-sheet', id: 'm-calls', 'aria-label': 'Calls' },
      h('div', { class: 'sh-grab', 'aria-hidden': 'true' }),
      h('div', { class: 'sh-hd' }, h('h2', {}, 'Calls'), h('button', { type: 'button', class: 'm-ib clear', 'aria-label': 'Close', onclick: close }, icon('down'))),
      h('div', { class: 'sh-body' },
        line('Hears you', now(null), pick('Groq', v.picked.ears === 'groq', () => set('CALL_EARS', 'groq')), pick('The phone', v.picked.ears === 'phone', () => set('CALL_EARS', 'phone'))),
        line('Voice', now('en') + (v.picked.voice.en === 'piper' ? '; Urdu: the phone' : ''),
          pick('The phone', v.picked.voice.en === 'phone', () => set('CALL_VOICE', 'phone')), pick('Piper', v.picked.voice.en === 'piper', () => set('CALL_VOICE', 'piper')),
          v.piper ? h('button', { type: 'button', class: 'm-btn', onclick: test }, 'Test Piper') : null),
        line('This week', `$${(+v.spend || 0).toFixed(2)} of $${v.cap}${v.capped ? ': used up, the phone hears until Monday' : ''}`),
        line('Key', keys)));
    d.addEventListener('click', (e) => { if (e.target === d) close(); });
    document.body.append(d);
    d.showModal();
  }

  // ── the call ──
  let callLoading = null;
  async function startCall() {
    if (!window.GFCall) {
      callLoading = callLoading || new Promise((res, rej) => { const s = document.createElement('script'); s.src = '/call.js'; s.onload = res; s.onerror = rej; document.head.append(s); });
      try { await callLoading; } catch (e) { toast('The call mode didn’t load', true); return; }
    }
    if (window.GFCall.active()) return;
    openStream();
    window.GFCall.start({ name: name(), lang: store.get('gf-call-lang', (H.call || {}).lang || 'en-US'), settings: H.call || {},
      chat, onType: () => go('chat'), onEnd: () => { if (location.hash === '#call') history.replaceState(null, '', location.pathname); } });
  }

  // ── go ──
  (async function main() {
    // #308: opened as the kept app ("See the last state", /m?offline): a reload asks the network again, not the copy
    if (new URLSearchParams(location.search).has('offline')) history.replaceState(null, '', location.pathname + location.hash);
    try { H = await (await realFetch('/api/m/hello', { cache: 'no-store' })).json(); } catch (e) { H = null; }
    if (!H) {  // offline at launch: the cached page and the last state the service worker kept
      H = store.get('gf-m-hello', null) || { kind: KIND, paired: true, name: document.title, call: {} };
      noteOffline('1');
    } else store.set('gf-m-hello', { ...H, push: { ...H.push } });
    if (!H.paired) return noCookieScreen(H);
    shell();
    window.GFM = { refresh, show: go, state: () => S, hello: () => H, checkBuild: hello, build: () => BUILD, waiting, flushWaiting, enablePush, enableKey, startCall, openDecisions, openNew, page: () => page, scene: () => R,
      lists: () => LS, loadLists, pins: () => PN, loadPins };
    await refresh();
    openStream();
    flushWaiting();
    setInterval(() => { if (!document.hidden && !es) refresh(); }, 15000);  // no stream (a proxy that holds it): read now and then
    setInterval(() => { if (!document.hidden) refresh(); }, 60000);         // the bars and the clock move without a queue change
  })();
})();
