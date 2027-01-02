// app.js — the Varys interface (varys-eyf.6), served at /: the shell (sidebar, tab bar, routes) and the docket,
// the one list of tasks (#35): the board, its search, and the panel a task opens in beside it.
// Reads /api/state; acts through POST /api/act (the same q commands Varys's own buttons run) and /api/seen.
// Re-reads when the chat stream says the queue changed, and every 30 s besides. Builds DOM nodes, never HTML strings.
"use strict";
(function () {
  const TOKEN = window.VARYS.token;
  const $ = (s, el = document) => el.querySelector(s);

  // ---- tiny DOM helper: h("div.cls", {attrs}, ...children) ----
  function h(sel, attrs, ...kids) {
    const [tag, ...cls] = sel.split(".");
    const el = document.createElement(tag || "div");
    if (cls.length) el.className = cls.join(" ");
    if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) { kids.unshift(attrs); attrs = null; }
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "style") el.style.cssText = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const k of kids.flat(9)) if (k != null && k !== false) el.append(k instanceof Node ? k : String(k));
    return el;
  }
  // a few Lucide icons (ISC licence), as paths
  const ICONS = {
    inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
    chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    tasks: '<path d="m3 17 2 2 4-4"/><path d="m3 7 2 2 4-4"/><path d="M13 6h8"/><path d="M13 12h8"/><path d="M13 18h8"/>',
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
    up: '<path d="m18 15-6-6-6 6"/>',
    more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
    down: '<path d="m6 9 6 6 6-6"/>',
    gear: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
    check: '<path d="M21.8 10A10 10 0 1 1 17 3.34"/><path d="m9 11 3 3L22 4"/>',
    spin: '<path d="M21 12a9 9 0 1 1-6.22-8.56"/>',
    grid: '<rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/>',
    list: '<path d="M3 12h.01"/><path d="M3 18h.01"/><path d="M3 6h.01"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M8 6h13"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    chart: '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>',
    phone: '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
    home: '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  };
  const icon = (name) => { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true"); s.innerHTML = ICONS[name]; return s; };

  // ---- words ----
  const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
  const num = (n) => (n <= 10 ? WORDS[n] : String(n));
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const plural = (n, one, many) => (n === 1 ? one : many);
  function ago(t) {
    if (!t) return "";
    const s = Math.max(0, Date.now() / 1000 - t);
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${Math.round(s / 3600)} h ago`;
    const d = new Date(t * 1000);
    return d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
  }
  const clock = (t) => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

  // what each kind of decision is called on its tag
  const KIND = { plan: "Plan to approve", production: "Goes live", delete: "Deletes something", send: "Sends to people",
    question: "Question", done: "Done?", data: "Writes data", credential: "Uses a credential", money: "Spends money", merge: "Merge",
    prompt: "Waits for your answer" };  // #43: a session on a prompt of Claude Code's
  const RISK = { wide: "Reaches many people", contained: "Contained", low: "Low risk" };
  const SETTLED = { approve: "Approved", "need-approve": "Approved", "done-approve": "Marked done", revise: "Sent back",
    "send-back": "Sent back", answer: "Answered", decline: "Skipped the step on", "need-close": "Closed" };
  // the words an action needs, and how its box asks for them
  const ASKS = { revise: ["What should change in the plan?", "Send back"], "send-back": ["What's missing?", "Send back"],
    answer: ["Your answer", "Send answer"] };

  // ---- the API ----
  // A risky step sent from a phone that has a fingerprint set up comes back 428 with a challenge bound to that one action
  // (#197): the phone asks for the fingerprint, then the same request goes again with the signed answer in X-Varys-Key.
  const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const unb64u = (s) => { s = s.replace(/-/g, "+").replace(/_/g, "/"); while (s.length % 4) s += "=";
    return Uint8Array.from(atob(s), c => c.charCodeAt(0)); };
  async function assertKey(fp) {
    const cred = await navigator.credentials.get({ publicKey: { challenge: unb64u(fp.challenge), rpId: fp.rpId, timeout: fp.timeout,
      allowCredentials: (fp.allow || []).map(id => ({ type: "public-key", id: unb64u(id) })), userVerification: "required" } });
    return { id: b64u(cred.rawId), clientDataJSON: b64u(cred.response.clientDataJSON),
      authenticatorData: b64u(cred.response.authenticatorData), signature: b64u(cred.response.signature) };
  }
  async function api(path, body) {
    const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-Varys-Token": TOKEN },
      body: JSON.stringify(body) };
    let r = await fetch(path, { credentials: "same-origin", ...opt });
    let data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    if (r.status === 428 && data && data.fingerprint) {
      let a = null;
      try { a = await assertKey(data.fingerprint); } catch (e) { a = null; }
      if (!a) throw new Error("No fingerprint given: nothing was approved");
      const headers = { ...(opt.headers || {}), "X-Varys-Key": b64u(new TextEncoder().encode(JSON.stringify(a))) };
      r = await fetch(path, { credentials: "same-origin", ...opt, headers });
      try { data = await r.json(); } catch (e) { data = null; }
    }
    if (!r.ok) { const e = new Error((data && (data.error || data.out)) || `${r.status} ${r.statusText}`); e.data = data; throw e; }
    return data;
  }

  // ---- state ----
  let S = null, lastOk = 0, offline = false, busy = new Set(), armed = new Map();
  async function refresh() {
    try {
      S = await api("/api/state");
      if (linksHere && S.view && S.view.links) linksMode = S.view.links === "window" ? "window" : "default";
      if (S.view && S.view.canvas !== undefined) canvasPort = S.view.canvas;
      lastOk = Date.now(); offline = false;
    } catch (e) {
      offline = true;
    }
    render();
  }
  let soonT = null;
  const soon = () => { clearTimeout(soonT); soonT = setTimeout(refresh, 400); };

  // ---- top bar, nav, tab bar ----
  // every page lives inside /v, at #/<key>; the docket is #/
  const LOCAL = ["localhost", "127.0.0.1", "[::1]", "::1"];
  let canvasPort = 8776;  // CANVAS_PORT; 0 with CANVAS=off (no link). Arrives with the state
  function canvasHref() { return LOCAL.includes(location.hostname) ? `http://127.0.0.1:${canvasPort}/` : "/canvas/"; }
  const tabAttrs = (p) => p.newTab ? { target: "_blank", rel: "noopener", title: `${p.label} opens in a new tab` } : {};
  const PAGES = [
    { key: "docket", label: "Docket", href: "#/", icon: "inbox" },
    { key: "chat", label: "Chat", href: "#/chat", icon: "chat" },
    { key: "chief", label: "Brief", href: "#/chief", side: "sun" },  // the chief of staff; only while it is on
    { key: "lists", label: "Lists", href: "#/lists", side: "list" },
    // the Varys Canvas app, in its own tab: over the phone link it is served beside this dashboard at /canvas/,
    // on this computer it runs on its own port (the operator, 22 Dec, #23)
    { key: "canvases", label: "Canvases", get href() { return canvasHref(); }, side: "grid", newTab: true },
    { key: "people", label: "People", href: "#/people", side: "users" },
    { key: "stats", label: "Stats", href: "#/stats", side: "chart" },
  ];
  const shownPages = () => PAGES.filter(p => p.key === "canvases" ? canvasPort : p.key !== "chief" || (S && S.cos));
  const EXTRA = [
    { key: "call", label: "Call Varys", href: "#/call", side: "phone" },
    { key: "home", label: "Home and pins", href: "#/home", side: "home" },
    { key: "settings", label: "Settings", href: "#/settings", side: "gear" },
  ];
  // which nav item a route belongs to (a task page belongs to the Docket)
  const OWNER = { task: "docket", more: "more" };
  const current = () => OWNER[route.page] || route.page;
  function navCount(key) {
    if (!S) return null;
    if (key === "docket") return { n: S.needs_view.rows.length, you: true };
    return null;
  }
  function renderNav() {
    const cur = current();
    const nav = $(".mainnav"); nav.replaceChildren();
    const item = (p, sep) => {
      const c = navCount(p.key);
      return h("a.navitem" + (sep ? ".sep" : ""), { href: p.href, "aria-current": p.key === cur ? "page" : null, ...tabAttrs(p) },
        icon(p.icon || p.side), h("span.lbl", p.label), c && c.n ? h(c.you ? "span.navcount.you" : "span.navnum", String(c.n)) : null);
    };
    for (const p of shownPages()) nav.append(item(p));
    EXTRA.forEach((p, i) => nav.append(item(p, i === 0)));
    const tb = $(".tabbar"); tb.replaceChildren();
    const onMore = !["docket", "chat"].includes(cur);
    for (const p of [...PAGES.filter(p => p.icon), { key: "more", label: "More", href: "#/more", icon: "more" }]) {
      const c = navCount(p.key);
      tb.append(h("a.tab", { href: p.href, "aria-current": (p.key === cur || (p.key === "more" && onMore)) ? "page" : null },
        icon(p.icon), p.label, c && c.n && c.you ? h("span.navcount.you", String(c.n)) : null));
    }
  }
  // the phone's More: the pages that have no tab
  function renderMore(main) {
    main.replaceChildren(h("div.pagehead", h("h1", "More")),
      h("div.list", [...shownPages().filter(p => !p.icon), ...EXTRA].map(p =>
        h("a.line.morelink", { href: p.href, ...tabAttrs(p) }, h("span.mark", icon(p.side)), h("span.t", h("span.tt", p.label)), h("span.when", "")))));
  }
  const HEALTH = { online: ["Online", "run"], starting: ["Starting", ""], paused: ["Paused", ""], shutdown: ["Shut down", "bad"],
    down: ["Not running", "bad"], failed: ["Didn't start", "bad"] };
  function renderStatus() {
    const st = $(".status"), ms = $(".mstatus"); st.replaceChildren(); ms.replaceChildren();
    if (offline) { st.append(h("span.health", h("span.dot.bad"), "Offline")); ms.append(h("span.dot.bad"), "Offline"); return; }
    if (!S) return;
    const hs = S.health || {}; const [label, k] = HEALTH[hs.state] || [cap(hs.state || "unknown"), ""];
    st.append(h("span.health", h("span.dot" + (k ? "." + k : "")), label));
    ms.append(h("span.dot" + (k ? "." + k : "")), label);
    for (const a of S.accounts || []) {
      const u = a.usage || {};
      const pct = u.ok ? Math.round(u.five_hour) : null;
      st.append(h("div.acct", { title: u.ok ? `${pct}% of the 5-hour window, ${Math.round(u.seven_day)}% of the week` : null },
        h("div.top", h("span", `Account ${a.name}`), h("span", u.ok ? `${pct}%` : (a.credential && a.credential.word) || "unknown")),
        h("div.bar", h("i" + (pct >= (a.launch_cap || 85) ? ".high" : ""), { style: `width:${pct || 0}%` }))));
    }
  }

  // ---- the page ----
  function morning() {
    const needs = S.needs_view.rows.length;
    const fin = (S.away.items || []).length;
    const running = S.tasks.filter(t => t.status === "running" && !isStuck(t)).length;
    const stuck = S.tasks.filter(isStuck).length;
    const first = needs ? `${cap(num(needs))} ${plural(needs, "thing waits", "things wait")} for you.` : "Nothing waits for you.";
    const parts = [];
    if (fin) parts.push(`${num(fin)} finished while you were away`);
    if (running) parts.push(`${num(running)} ${plural(running, "is", "are")} running`);
    if (stuck) parts.push(`${num(stuck)} ${plural(stuck, "is", "are")} stuck`);
    return { line: parts.length ? `${first} ${cap(parts.join(", "))}.` : first, needs, fin, running,
      queued: S.tasks.filter(t => ["inbox", "queued", "ready", "approved"].includes(t.status)).length };
  }

  function band() {
    const m = morning();
    const count = (n, label, cls) => h("span.count" + (cls || ""), h("b", String(n)), label);
    return h("section.band", { "aria-label": "This morning" },
      h("p.line1", m.line),
      h("div.counts",
        count(m.needs, "need you", m.needs ? ".you" : ""),
        m.fin ? count(m.fin, "finished") : null,
        m.running ? count(m.running, "running") : null,
        m.queued ? count(m.queued, "queued") : null));
  }

  // a sheet edit's cells, now and after (#51), read from its private file when the card is drawn; an edit never changes, so once
  const edits = new Map();
  const editOf = (r) => { const c = (r && r.cards || []).filter(x => x.sheet_edit); return c.length === 1 && r.cards.length === 1 ? c[0].sheet_edit : null; };
  // its own two answers, wherever it shows: a yes here is to this edit (or this merge, #102), never to the task's other steps
  function editAnswers(need, label, no) {
    const err = h("p.err", { role: "alert" }), btns = [];
    const press = (text, action, cls) => {
      const b = h("button.btn" + cls, { type: "button" }, text);
      b.addEventListener("click", async () => {
        btns.forEach(x => (x.disabled = true)); err.textContent = "";
        try { const j = await api("/api/act", { action, id: String(need), text: "" }); toast(no ? saidOf(j) : action === "need-approve" ? "Approved." : "Nothing changes."); refresh(); }
        catch (e) { btns.forEach(x => (x.disabled = false)); err.textContent = e.message; }
      });
      btns.push(b);
      return b;
    };
    return h("div.sheet-edit-a", h("div.actions", press(label, "need-approve", ".primary"), press(no || "No", "need-close", "")), err);
  }
  // what a merge's answer did, in q's own words: it may not have merged (#102)
  const KEEP_BRANCH = "Keep the branch";
  const saidOf = (j) => { const s = String((j && j.out) || "Done").split("\n")[0].split("; ")[0]; return s.replace(/([^.])$/, "$1."); };
  function sheetEdit(n) {
    const box = h("div.sheet-edit", { "data-edit": String(n) }, h("p.sheet-edit-t", "Reading the change…"));
    const draw = (v, all) => {
      if (v.gone) return box.replaceChildren(h("p.sheet-edit-t", "This edit's cells are no longer kept."));
      const cut = v.cells.slice(0, all ? v.cells.length : 10);
      const cell = (t) => h("td", t || h("span.sheet-edit-0", "(empty)"));
      box.replaceChildren(
        h("p.sheet-edit-t", h("a", { href: v.link, target: "_blank", rel: "noopener" }, v.title || "The sheet"),
          v.kind === "add-tab" ? `, a new tab: ${v.new_tab}` : `, tab ${v.tab}, ${v.total.toLocaleString()} cell${v.total === 1 ? "" : "s"}${v.undo_of ? `, undo of edit ${v.undo_of}` : ""}`),
        cut.length ? h("div.sheet-edit-w", h("table", h("thead", h("tr", h("th", "Cell"), h("th", "Now"), h("th", "After"))),
          h("tbody", cut.map(c => h("tr", h("th", { scope: "row" }, c.at), cell(c.old), cell(c.new)))))) : "",
        cut.length < v.cells.length ? h("button.btn.text", { type: "button", onclick: () => draw(v, true) }, `Show all ${v.total.toLocaleString()}`)
          : v.cells.length < v.total ? h("p.sheet-edit-t", `The first ${v.cells.length.toLocaleString()} of ${v.total.toLocaleString()}; q sheet show ${n} has the rest`) : "",
        h("p.sheet-edit-t", v.kind === "add-tab" ? "Others who open this sheet will see it." : "Others who open this sheet will see it. The old values are kept for 30 days."));
    };
    if (!edits.has(n)) edits.set(n, api(`/api/sheet-edit/${n}`).catch(e => { edits.delete(n); throw e; }));
    edits.get(n).then(v => draw(v, false), e => box.replaceChildren(h("p.err", `Can't show the change (${e.message}). Don't approve what you can't see.`)));
    return box;
  }

  // one docket row: a decision to settle in place
  function docketRow(r) {
    if (r.kind === "prompt") return window.V.promptRow(r);
    const tid = r.task, isNeed = tid == null;
    const id = isNeed ? r.need : tid;
    const key = r.key;
    const edit = editOf(r);
    const kindLabel = r.status === "plan_ready" ? KIND.plan : edit ? "Sheet edit" : KIND[r.kind] || "Step to approve";
    // the kind is on the tag: a Done? row's title doesn't say it again (#22)
    const title = String(r.ask || r.title || "").replace(/^Done\?\s*/, "");
    const why = r.card && r.card.why ? r.card.why : (r.ask && r.title && r.ask !== r.title ? r.title : null);
    // one line: the extras ride in the row's tooltip; only a wide reach is shown, in red
    const extra = [isNeed ? null : `#${tid}`, r.ws && r.ws.name ? `in ${r.ws.name}` : null,
      r.risk && RISK[r.risk] ? RISK[r.risk] : null, ...(r.meta || [])].filter(Boolean).join(", ");

    const more = h("div.more");
    const err = h("p.err", { role: "alert" });
    const row = h("article.row", { "data-key": key, "data-task": isNeed ? null : String(tid), "aria-label": `${kindLabel}: ${title}`, title: extra });

    const act = async (action, text) => {
      if (busy.has(key)) return;
      busy.add(key); err.textContent = "";
      row.querySelectorAll("button").forEach(b => (b.disabled = true));
      const a = isNeed ? (action === "approve" ? "need-approve" : action === "decline" ? "need-close" : action) : action;
      try {
        const j = await api("/api/act", { action: a, id: String(id), text: text || "" });
        row.style.maxHeight = row.scrollHeight + "px";
        requestAnimationFrame(() => row.classList.add("settling"));
        toast(r.kind === "merge" ? saidOf(j) : `${SETTLED[a] || "Done"}${isNeed ? "" : ` #${tid}`}.`);
        setTimeout(() => { busy.delete(key); refresh(); }, 220);
      } catch (e) {
        busy.delete(key);
        row.querySelectorAll("button").forEach(b => (b.disabled = false));
        err.textContent = e.message;
      }
    };
    const askWords = (action) => {
      const [label, go] = ASKS[action];
      const ta = h("textarea", { id: `w-${key}`, rows: 3 });
      const box = h("div.words", h("label", { for: `w-${key}` }, label), ta,
        h("div.actions", h("button.btn.primary", { type: "button", onclick: () => ta.value.trim() ? act(action, ta.value.trim()) : ta.focus() }, go),
          h("button.btn.text", { type: "button", onclick: () => box.remove() }, "Cancel")));
      more.querySelectorAll(".words").forEach(x => x.remove());
      more.append(box); ta.focus();
    };
    // a step with no task has no page: its details open here, inside the card (a task's: openTask)
    const details = (btn) => {
      const open = more.querySelector(".detail");
      if (open) { open.remove(); btn.setAttribute("aria-expanded", "false"); return; }
      btn.setAttribute("aria-expanded", "true");
      const ev = r.card && r.card.evidence ? h("div.evidence", r.card.evidence.map(x => h("a", { href: x.url, target: "_blank", rel: "noopener" }, x.label))) : null;
      more.prepend(h("div.detail", window.V.md(r.text || "No details were written for this.", { breaks: true, refs: true })), ev || "");
    };

    // the buttons: one primary, then the others
    const btns = [];
    const pa = r.primary && r.primary.action;
    const options = r.card && Array.isArray(r.card.options) ? r.card.options : [];
    if (pa === "answer" && options.length) {
      options.forEach((o, i) => btns.push(h("button.btn" + (i === 0 ? ".primary" : ""), { type: "button", onclick: () => act("answer", o) }, o)));
      btns.push(h("button.btn.text", { type: "button", onclick: () => askWords("answer") }, "Something else"));
    } else if (ASKS[pa]) {
      btns.push(h("button.btn.primary", { type: "button", onclick: () => askWords(pa) }, (r.primary.label || "Answer").replace(/…$/, "")));
    } else if (pa) {
      // a step that reaches many people asks once more before it goes (the API approves at once: docs/api.md, Gaps)
      // the first press is kept by key, so a refresh between the two presses doesn't forget it
      const label = r.primary.label || "Approve";
      const pb = h("button.btn.primary", { type: "button", "data-swipe": "go" }, label);
      const arm = (until) => {
        pb.textContent = `Yes, ${label.toLowerCase()}`;
        err.textContent = "This reaches many people. Press again to approve it.";
        setTimeout(() => { if (armed.get(key) !== until) return; armed.delete(key); pb.textContent = label;
          if (!busy.has(key)) err.textContent = ""; }, until - Date.now());
      };
      if (r.risk === "wide" && armed.get(key) > Date.now()) arm(armed.get(key));
      pb.addEventListener("click", () => {
        if (r.risk !== "wide" || armed.get(key) > Date.now()) { armed.delete(key); return act(pa); }
        const until = Date.now() + 6000; armed.set(key, until); arm(until);
      });
      btns.push(pb);
    }
    // data-swipe: what a swipe on the phone presses (right: the main action, left: Send back or Skip)
    if (r.status === "plan_ready") btns.push(h("button.btn", { type: "button", "data-swipe": "back", onclick: () => askWords("revise") }, "Send back"));
    else if (r.status === "done_check") btns.push(h("button.btn", { type: "button", "data-swipe": "back", onclick: () => askWords("send-back") }, "Send back"));
    else if (r.kind === "merge") btns.push(h("button.btn", { type: "button", "data-swipe": "back", onclick: () => act("decline") }, KEEP_BRANCH));
    else if (pa === "approve") btns.push(h("button.btn", { type: "button", "data-swipe": "back", onclick: () => act("decline") }, "Skip this step"));
    else if (edit) btns.push(h("button.btn", { type: "button", "data-swipe": "back", onclick: () => act("decline") }, "No"));
    const dbtn = h("button.btn.text", { type: "button", "aria-expanded": isNeed ? "false" : null, onclick: () => (isNeed ? details(dbtn) : openTask(tid)) },
      r.status === "plan_ready" ? "Read plan" : "Details");
    btns.push(dbtn);

    if (btns.length > 4) row.classList.add("stack");
    if (edit) more.append(sheetEdit(edit));  // every cell, before the yes
    row.append(
      h("span.tag", kindLabel),
      h("div.lead", h("h3", isNeed ? title : h("a", { href: `#/task/${tid}` }, title)), why && why !== title ? h("span.why", window.V.mdInline(why, { nolink: true })) : null),
      h("span.aux", r.risk === "wide" ? h("span.risk-wide", RISK.wide) : null, isNeed ? null : h("span.id", `#${tid}`),
        h("span.when", r.updated_at ? ago(r.updated_at) : "")),
      h("div.actions", btns),
      more, err);
    swipeable(row);
    return row;
  }

  // ---- the board (#22, option C "Lanes", the operator's pick 22 Dec): Needs you · Running · Up next · Closed today ----
  const RUN_ST = ["running", "planning"], STUCK_ST = ["failed", "stuck", "blocked"], NEXT_ST = ["inbox", "ready", "queued", "approved"];
  const LANES = [["needs", "Needs you"], ["run", "Running"], ["next", "Up next"], ["done", "Closed today", "Closed"]];  // [key, name, phone tab]
  const NEXT_MAX = 8, DONE_MAX = 10, OLD_STEP = 20;
  const CLOSED_ST = ["done", "dropped"];
  const closedAt = (t) => t.finished_at || t.updated_at || 0;  // q drop sets no finished_at
  // the account a task runs on, when it is signed out: the task waits for a login (#35: the Tasks page said so)
  function deadAccount(t) {
    const name = t.session_account || t.account;
    const a = name && S ? (S.accounts || []).find(x => x.name === name) : null;
    return a && a.credential && a.credential.dead ? a : null;
  }
  const isStuck = (t) => STUCK_ST.includes(t.status) || (RUN_ST.includes(t.status) && !!deadAccount(t));
  // who a parked task waits for, when it isn't the operator (needs_view.waiting)
  const waitingOn = (t) => (((S && S.needs_view.waiting) || []).find(w => w.task === t.id) || {}).who || null;
  // the lanes list the newest first, by the time on the card (#30)
  const newest = (f) => (a, b) => (f(b) || 0) - (f(a) || 0);
  const phone = () => window.matchMedia("(max-width: 720px)").matches;
  const laneAll = {};  // the lanes opened past their cut ("and N more"), while the app is open
  let laneSel = "needs";
  try { laneSel = localStorage.getItem("varys.lane") || "needs"; } catch (e) { /* no storage: start on Needs you */ }
  if (!LANES.some(([k]) => k === laneSel)) laneSel = "needs";

  // a swipe on a phone's decision card: right presses its main action, left its Send back or Skip (#22). Past a third
  // of the card's width it counts; a short or mostly vertical move scrolls. A step that reaches many people still asks
  // twice, because the swipe only presses the button.
  function swipeable(row) {
    let x0 = null, y0 = 0, dx = 0, pid = null, locked = false;
    const reset = () => { x0 = null; row.style.transform = ""; delete row.dataset.swiping; };
    row.addEventListener("pointerdown", e => {
      if (!phone() || e.button > 0 || e.target.closest("button, a, textarea, input, label")) return;
      x0 = e.clientX; y0 = e.clientY; dx = 0; locked = false; pid = e.pointerId;
    });
    row.addEventListener("pointermove", e => {
      if (x0 == null || e.pointerId !== pid) return;
      dx = e.clientX - x0;
      const dy = e.clientY - y0;
      if (!locked) {
        if (Math.abs(dy) > 12 && Math.abs(dy) > Math.abs(dx)) { reset(); return; }
        if (Math.abs(dx) < 12) return;
        locked = true;
        try { row.setPointerCapture(pid); } catch (err) { /* fine without */ }
      }
      const way = dx > 0 ? "go" : "back";
      if (!row.querySelector(`[data-swipe="${way}"]`)) dx = 0;
      row.style.transform = `translateX(${dx}px)`;
      row.dataset.swiping = dx ? way : "";
    });
    row.addEventListener("pointerup", () => {
      if (x0 == null) return;
      const d = dx, w = row.offsetWidth, was = locked;
      reset();
      if (!was || Math.abs(d) < w / 3) return;
      const b = row.querySelector(`[data-swipe="${d > 0 ? "go" : "back"}"]`);
      if (b && !b.disabled) b.click();
    });
    row.addEventListener("pointercancel", reset);
  }

  const prioChip = (t) => (t && t.prio != null ? h("span.prio" + (Number(t.prio) <= 1 ? ".hi" : ""), `P${t.prio}`) : null);
  const wsName = (t) => (t && t.workspace && t.workspace.name ? h("span.ws", t.workspace.name) : null);

  function laneHead(key, title, n, extra) {
    return h("div.lanehead", h("span.lanedot"), h("h2", title), h("span.n", { "data-zero": n ? null : "1" }, String(n)), extra ? h("span.grow") : null, extra || null);
  }

  // the time a Running card shows, and sorts by (#30): when it started; a stuck one, when it stopped
  const runTime = (t) => (STUCK_ST.includes(t.status) ? t.updated_at : t.started_at || t.updated_at);
  function runWhen(t, stuck) {
    const at = runTime(t), word = stuck ? cap(t.status) : t.status === "planning" ? "planning" : "";
    return word && at ? `${word} · ${ago(at)}` : word || (at ? ago(at) : "");
  }

  // the prompt a task's session is on now (#43)
  const promptOf = (id) => (S ? S.needs_view.rows.find(r => r.kind === "prompt" && r.task === id) : null) || null;
  function runCard(t) {
    const stuck = STUCK_ST.includes(t.status), dead = stuck ? null : deadAccount(t);
    const ask = promptOf(t.id);
    const line = ask ? h("span.runask", `Waits for your answer: ${ask.ask}`) : stuck ? t.park_reason : dead ? `Waits for a login: account ${dead.name} is signed out` : t.progress;
    return h("article.card.runcard" + (stuck || dead ? ".stuck" : ""), { "data-id": String(t.id), "data-task": String(t.id) },
      h("div.cmeta", stuck || dead ? h("span.dot.bad") : h("span.mark.run", icon("spin")), h("span.id", `#${t.id}`), prioChip(t), wsName(t),
        h("span.grow"), h("span.when", runWhen(t, stuck))),
      h("a.ctitle", { href: `#/task/${t.id}` }, t.title),
      line ? h("p.cstep", line) : null);
  }

  // Up next: the dispatcher's line (t.pick); Move up and a drop set the operator's order with q line
  async function moveTo(t, place) {
    try { await api("/api/act", { action: "line", id: String(t.id), text: String(place) }); toast(`#${t.id} is now ${place === 1 ? "first" : "number " + place} in line.`); refresh(); }
    catch (e) { toast(e.message); }
  }
  async function runNow(t, btn) {
    btn.disabled = true;
    try { await api("/api/act", { action: "now", id: String(t.id), text: "" }); toast(`#${t.id} starts now.`); refresh(); }
    catch (e) { btn.disabled = false; toast(e.message); }
  }
  let dragged = null;
  function nextCard(t, i) {
    // the short reason on the card; the whole rule (off-hours, order, priority) in its tooltip
    const after = (t.after || []).map(x => `#${x.id}`).join(" and ");
    const dead = t.status === "ready" ? deadAccount(t) : null;
    const why = dead ? `Waits for a login: account ${dead.name} is signed out` : t.held ? "On hold" : after ? `Starts after ${after} stops` : t.sched_wait ? "Waits for off-hours, or Run now" : "Starts when there's room";
    const c = h("article.card.nextcard", { "data-id": String(t.id), "data-task": String(t.id), draggable: t.held ? null : "true" },
      h("div.cmeta", h("span.place", String(i + 1)), h("span.id", `#${t.id}`), prioChip(t), wsName(t)),
      h("a.ctitle", { href: `#/task/${t.id}` }, t.title),
      h("p.cstep", { title: t.sched_why || null }, why),
      t.held ? null : h("div.actions",
        i > 0 ? h("button.btn.text", { type: "button", onclick: () => moveTo(t, i) }, "Move up") : null,
        h("button.btn.text", { type: "button", onclick: (e) => runNow(t, e.currentTarget) }, "Run now")));
    if (!t.held) {
      c.addEventListener("dragstart", e => { dragged = t; c.classList.add("dragging"); try { e.dataTransfer.setData("text/plain", String(t.id)); e.dataTransfer.effectAllowed = "move"; } catch (err) { /* fine */ } });
      c.addEventListener("dragend", () => { dragged = null; c.classList.remove("dragging"); });
    }
    c.addEventListener("dragover", e => { if (dragged && dragged.id !== t.id) { e.preventDefault(); c.classList.add("over"); } });
    c.addEventListener("dragleave", () => c.classList.remove("over"));
    c.addEventListener("drop", e => { e.preventDefault(); c.classList.remove("over"); if (dragged && dragged.id !== t.id) moveTo(dragged, i + 1); });
    return c;
  }

  // an open task that is in no other lane: parked on someone else's answer, or kept for later. At the end of Up next, with
  // no place number, because the queue doesn't start it (#35)
  function quietCard(t) {
    const who = waitingOn(t);
    const why = who ? `Waits for ${who} to answer` : String(t.park_reason || "").split("\n").find(x => x.trim()) || (t.status === "parked" ? "Parked" : cap(t.status.replace(/_/g, " ")));
    return h("article.card.quietcard", { "data-id": String(t.id), "data-task": String(t.id) },
      h("div.cmeta", h("span.id", `#${t.id}`), prioChip(t), wsName(t), h("span.grow"), h("span.when", ago(t.updated_at))),
      h("a.ctitle", { href: `#/task/${t.id}` }, t.title), h("p.cstep", why));
  }

  // Closed today, newest first (#30): the unseen ones (a dot) and the seen ones (a check) in one list
  function closedLines(away, closed, max) {
    const awayIds = new Set(away.map(i => i.id));
    const items = [...away, ...closed.slice(0, Math.max(0, max - away.length))].sort(newest(closedAt));
    return items.map(i => awayIds.has(i.id)
      ? h("div.line", { "data-task": String(i.id) }, h("span.mark.done"), h("span.id", `#${i.id}`),
        h("span.t", h("a.tt", { href: `#/task/${i.id}` }, i.title), i.outcome ? h("span.o", window.V.mdInline(i.outcome, { nolink: true })) : null),
        h("span.when", i.finished_at ? clock(i.finished_at) : ""))
      : closedLine(i, clock));
  }
  function closedLine(i, time) {
    return h("div.line", { "data-task": String(i.id) }, h("span.mark.closed", icon("check")),
      h("span.id", `#${i.id}`), h("span.t", h("a.tt", { href: `#/task/${i.id}` }, i.title), i.status === "dropped" ? h("span.o", "Dropped") : null),
      h("span.when", closedAt(i) ? time(closedAt(i)) : ""));
  }

  // ---- the closed tasks from before today (#35): GET /api/archive, the latest 500, read when Earlier or the search first
  // needs them and again when the counts in /api/state say something else closed ----
  const OLD = { tasks: null, sig: "", err: "", busy: false, open: false, shown: OLD_STEP };
  const oldSig = () => JSON.stringify((S && S.archive) || {});
  async function readOld() {
    if (OLD.busy || (OLD.tasks && OLD.sig === oldSig())) return;
    OLD.busy = true;
    const sig = oldSig();
    try { OLD.tasks = (await api("/api/archive")).tasks; OLD.sig = sig; OLD.err = ""; }
    catch (e) { OLD.err = e.message; }
    OLD.busy = false;
    drawBody();
  }
  const oldCapped = () => !!OLD.tasks && OLD.tasks.length >= 500;
  // Earlier, at the end of Closed today: folded, a count; open, by day, 20 at a time
  function olderBlock(day0, shownIds) {
    const inLane = [...shownIds.values()].filter(t => t < day0).length;  // finished before today, unseen: already in the lane
    const n = ((S.archive || {}).before_today || 0) - inLane;
    if (n <= 0) return null;
    const flip = (open) => () => { OLD.open = open; OLD.shown = OLD_STEP; drawBody(); if (open) readOld(); };
    if (!OLD.open) return h("button.lanemore.laneearlier", { type: "button", "aria-expanded": "false", onclick: flip(true) }, icon("down"), `Earlier: ${n} more`);
    const hide = h("button.lanemore", { type: "button", "aria-expanded": "true", onclick: flip(false) }, icon("up"), "Hide earlier");
    if (!OLD.tasks) return h("div.older", h("p.lanequiet", OLD.err ? `Couldn't read the older tasks: ${OLD.err}` : "Reading the older tasks…"), hide);
    const y0 = new Date(day0 * 1000); y0.setDate(y0.getDate() - 1);
    const w0 = new Date(day0 * 1000); w0.setDate(w0.getDate() - 7);
    const pile = (t) => (t.finished_at >= y0 / 1000 ? "Yesterday" : t.finished_at >= w0 / 1000 ? "Past 7 days" : "Earlier");
    const day = (t) => new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
    const all = OLD.tasks.filter(t => t.finished_at < day0 && !shownIds.has(t.id));
    const out = []; let last = "";
    for (const t of all.slice(0, OLD.shown)) {
      const p = pile(t);
      if (p !== last) out.push(h("h3.laneday", last = p));
      out.push(closedLine(t, p === "Yesterday" ? clock : day));
    }
    const left = all.length - OLD.shown;
    if (left > 0) out.push(h("button.lanemore", { type: "button", onclick: () => { OLD.shown += OLD_STEP; drawBody(); } }, icon("down"), `Show ${Math.min(left, OLD_STEP)} more`));
    else if (oldCapped()) out.push(h("p.lanequiet", "Only the latest 500 closed tasks are listed."));
    return h("div.older", out, hide);
  }

  function board(rows, keepOpen) {
    const tasks = S.tasks || [];
    const needIds = new Set(rows.map(r => r.task).filter(x => x != null));
    const needs = rows.slice().sort((a, b) => (b.kind === "prompt") - (a.kind === "prompt") || newest(r => r.updated_at)(a, b));  // a session stopped on a prompt comes first (#43); the server's order (priority first) stays for q needs and Slack
    const running = tasks.filter(t => STUCK_ST.includes(t.status) || RUN_ST.includes(t.status)).sort(newest(runTime));
    const nStuck = running.filter(isStuck).length;
    // Up next keeps the run line on purpose: the dispatcher's order, which Move up and a drop set; its numbers are places
    const next = tasks.filter(t => NEXT_ST.includes(t.status) && !needIds.has(t.id))
      .sort((a, b) => (!!a.held - !!b.held) || ((a.pick ?? 1e9) - (b.pick ?? 1e9)) || (a.id - b.id));
    const inLane = new Set([...needIds, ...running.map(t => t.id), ...next.map(t => t.id)]);
    const quietOnes = tasks.filter(t => !CLOSED_ST.includes(t.status) && !inLane.has(t.id)).sort(newest(t => t.updated_at));
    const away = S.away.items || [];
    const awayIds = new Set(away.map(i => i.id));
    const day0 = new Date(); day0.setHours(0, 0, 0, 0);
    const closed = tasks.filter(t => CLOSED_ST.includes(t.status) && !awayIds.has(t.id) && closedAt(t) >= day0.getTime() / 1000)
      .sort(newest(closedAt));
    const nClosed = away.length + closed.length;

    let seen = null;
    if (away.length) {
      seen = h("button.btn.text", { type: "button", title: "The ones that finished while you were away" }, "Mark all seen");
      seen.addEventListener("click", async () => {
        seen.disabled = true;
        try { await api("/api/seen", { ids: away.map(i => i.id) }); toast("Marked seen."); refresh(); }
        catch (e) { seen.disabled = false; toast(e.message); }
      });
    }
    // "and N more": the rest of the lane, opened in place (#35)
    const more = (k, n, label) => (n > 0 ? h("button.lanemore", { type: "button", "aria-expanded": String(!!laneAll[k]), onclick: () => { laneAll[k] = !laneAll[k]; drawBody(); } },
      laneAll[k] ? "Show fewer" : `and ${n} more ${label}`) : null);
    const upTo = (k, max) => (laneAll[k] ? Infinity : max);
    const doneMax = upTo("done", DONE_MAX);
    const doneShown = new Map([...away, ...closed].map(i => [i.id, closedAt(i)]));
    const older = olderBlock(day0.getTime() / 1000, doneShown);
    const quiet = (txt) => h("p.lanequiet", txt);
    const counts = { needs: rows.length, run: running.length, next: next.length + quietOnes.length, done: nClosed };
    const body = {
      needs: rows.length ? h("div.list.docket", needs.map(r => keepOpen.get(r.key) || docketRow(r))) : cleared(),
      run: running.length ? h("div.cards", running.map(runCard)) : quiet("Nothing is running."),
      next: counts.next ? h("div.cards", next.slice(0, upTo("next", NEXT_MAX)).map(nextCard), more("next", next.length - NEXT_MAX, "in line"), quietOnes.map(quietCard))
        : quiet("Nothing waits to start."),
      done: h("div.list.closed", nClosed ? closedLines(away, closed, doneMax) : quiet("Nothing closed yet today."),
        more("done", closed.length - Math.max(0, DONE_MAX - away.length), "closed today"), older),
    };
    const extra = { done: seen, run: nStuck ? h("span.lanestuck", `${nStuck} stuck`) : null };
    const b = h("div.board", { "data-show": laneSel });
    const tabs = h("div.lanetabs", { role: "tablist", "aria-label": "Lanes" }, LANES.map(([k, label, short]) =>
      h("button.lanetab.lt-" + k, { type: "button", role: "tab", "aria-selected": String(k === laneSel), onclick: (e) => {
        laneSel = k; b.dataset.show = k;
        try { localStorage.setItem("varys.lane", k); } catch (err) { /* fine */ }
        tabs.querySelectorAll("[role=tab]").forEach(x => x.setAttribute("aria-selected", String(x === e.currentTarget)));
      } }, h("span.lanedot"), short || label, h("span.n", String(counts[k])))));
    b.append(...LANES.map(([k, label]) => h(`section.lane.lane-${k}`, { "aria-label": label },
      laneHead(k, label, counts[k], extra[k]), body[k])));
    return [tabs, b];
  }

  function cleared() {
    return h("div.list", h("div.cleared", h("span.ok", icon("check")),
      h("div.txt", h("h3", "Your docket is clear"), h("p", "Varys will put anything new here, and tell your phone.")),
      h("a.btn", { href: "#/chat" }, "Give Varys a task")));
  }

  // ---- routes: #/ (docket), #/<page>, #/<page>/<arg> ----
  let route = { page: "docket", arg: null };
  const pages = {};  // key -> { title, render(main, arg), state?(S) }: filled by page-*.js through V.page()
  // the retired pages' addresses (old notifications, bookmarks, /m#…): #task-12, #needs, #chat, #kb, #lists…
  const OLDHASH = { call: "call", needs: "", queue: "", tasks: "", kb: "people", docs: "people/docs", schedule: "settings/schedule", pins: "home/pins" };
  function legacy() {
    const m = location.hash.match(/^#(?!\/)([a-z]+)(?:-(\d+))?$/);
    if (!m) return;
    const to = m[1] === "task" && m[2] ? `task/${m[2]}` : (m[1] in OLDHASH ? OLDHASH[m[1]] : m[1]);
    history.replaceState(null, "", location.pathname + location.search + "#/" + to);
  }
  function parseRoute() {
    legacy();
    if (/^#\/tasks(\/|$)/.test(location.hash)) history.replaceState(null, "", location.pathname + location.search + "#/");  // the Tasks page is the Docket now (#35)
    const [page, ...rest] = (location.hash.replace(/^#\/?/, "") || "docket").split("/");
    return { page: page || "docket", arg: rest.length ? decodeURIComponent(rest.join("/")) : null };
  }
  function go() {
    const from = route.page;
    route = parseRoute();
    closing = false;
    const main = $("#main");
    if (paneRoute()) {  // a task opened from the board: beside it, the board stays as it is
      if (!onBoard()) { main.className = "page"; main.removeAttribute("style"); main.replaceChildren(); }
      document.title = "Task · Varys";
      showPane(); render();
      return;
    }
    const wasPane = hidePane();
    if (route.page === "docket" && wasPane && onBoard()) {  // the panel closed: the board is where it was
      document.title = "Varys"; render(); focusCard(wasPane);
      return;
    }
    main.className = "page"; main.removeAttribute("style");  // a page's own classes don't leak into the next
    renderNav();
    const pg = pages[route.page];
    document.title = route.page === "docket" ? "Varys" : `${(pg && pg.title) || cap(route.page)} · Varys`;
    if (route.page === "docket") render();
    else if (route.page === "more") renderMore(main);
    else if (pg) { main.replaceChildren(); pg.render(main, route.arg); }
    else main.replaceChildren(h("div.pagehead", h("h1", cap(route.page))), h("p.loading", "There is no such page here."),
      h("a.btn", { href: "#/" }, "Back to the docket"));
    // back from a task opened off the board: the same lane, at the same place
    const at = route.page === "docket" && from === "task" && boardAt ? boardAt : { panel: 0, win: 0 };
    if (route.page !== "task") boardAt = null;
    $(".panel").scrollTop = at.panel; window.scrollTo(0, at.win);
  }

  // ---- a task opened from the board (#35, option A): a panel over the board from 1000 px, the full page below that ----
  // The history entry carries {board: true}. A link from Slack, chat or a notification has no mark and opens the full page.
  // The panel lives outside #main, so a redraw of the board never touches it.
  const WIDE = window.matchMedia("(min-width: 1000px)");
  const PANE_PAGE = "task";
  let boardAt = null, closing = false;
  const fromBoard = () => !!(history.state && history.state.board);
  const paneRoute = () => route.page === PANE_PAGE && fromBoard() && WIDE.matches;
  const onBoard = () => !!(D && D.head.isConnected);
  const pane = h("aside.taskpane", { hidden: true, tabindex: "-1" },
    h("div.taskpane-bar", h("span.id"), h("span.grow"),
      h("button.btn.text", { type: "button", onclick: () => { history.replaceState(null, "", location.href); go(); } }, "Open full page"),
      h("button.btn.text", { type: "button", onclick: () => closePane() }, "Close", h("kbd", "Esc"))),
    h("div.taskpane-body"));
  const paneBody = pane.lastChild;
  const paneOpen = () => !pane.hidden;
  // words typed in the panel and not sent yet
  const paneWords = () => paneOpen() && [...pane.querySelectorAll("textarea, input[type=text]")].some(x => x.value.trim());
  function showPane() {
    const id = String(parseInt(route.arg, 10)), fresh = !paneOpen() || pane.dataset.id !== id;
    pane.dataset.id = id;
    pane.setAttribute("aria-label", `Task #${id}`);
    pane.querySelector(".id").textContent = `#${id}`;
    pane.hidden = false;
    pages[PANE_PAGE].render(paneBody, route.arg);
    paneBody.scrollTop = 0;
    if (fresh) pane.focus({ preventScroll: true });
  }
  // -> the id of the task it showed, or null when it was closed already
  function hidePane() {
    if (!paneOpen()) return null;
    pane.hidden = true; paneBody.replaceChildren();
    return pane.dataset.id;
  }
  function closePane() {
    if (!paneOpen() || closing) return;  // a second Esc before the browser went back must not go back twice
    closing = true; history.back();
  }
  function focusCard(id) {
    const a = document.querySelector(`#main [data-task="${id}"]`);
    const t = a && (a.matches("a") ? a : a.querySelector("a[href]"));
    if (t) t.focus({ preventScroll: true });
  }
  const goBoard = (hash, replace) => { history[replace ? "replaceState" : "pushState"]({ board: true }, "", hash); go(); };
  function openTask(id) {
    const swap = paneOpen();
    if (swap && pane.dataset.id === String(id)) return;
    if (swap && paneWords()) { toast(`Your words on #${pane.dataset.id} aren't sent yet. Send or clear them first.`); return; }
    keepRows();
    if (!swap) boardAt = { panel: $(".panel").scrollTop, win: window.scrollY };
    goBoard(`#/task/${id}`, swap);
  }
  // one handler for every card and line of the board: a tap anywhere opens its task, except on what does something else
  let downAt = null;
  const plainClick = (e) => !e.defaultPrevented && e.button === 0 && !(e.ctrlKey || e.metaKey || e.shiftKey || e.altKey);
  document.addEventListener("pointerdown", e => { downAt = { x: e.clientX, y: e.clientY }; }, true);
  $("#main").addEventListener("click", e => {
    const card = e.target.closest("[data-task]");
    if (!card || !onBoard() || !plainClick(e)) return;
    if (e.target.closest("button, textarea, input, select, label, summary, .words, .detail")) return;
    const a = e.target.closest("a[href]"), id = card.dataset.task;
    if (a && a.getAttribute("href") !== `#/task/${id}`) return;
    if (e.detail && downAt && Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 8) { if (a) e.preventDefault(); return; }  // a drag or a swipe
    const sel = getSelection();
    if (!a && sel && !sel.isCollapsed && sel.containsNode(card, true)) return;  // words were selected
    e.preventDefault();
    openTask(id);
  });
  // a link inside a task opened from the board (its tabs, its files) keeps the mark and adds no Back step
  document.addEventListener("click", e => {
    const a = e.target.closest && e.target.closest("a[href]");
    if (!a || route.page !== PANE_PAGE || !fromBoard() || !plainClick(e) || !a.closest(".task-page")) return;
    const m = a.getAttribute("href").match(/^#\/task\/(\d+)(\/|$)/);
    if (!m || m[1] !== String(parseInt(route.arg, 10))) return;
    e.preventDefault(); goBoard(a.getAttribute("href"), true);
  });
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape" || e.defaultPrevented || !paneOpen()) return;
    const el = document.activeElement;
    if (paneWords() || (el && /^(TEXTAREA|INPUT)$/.test(el.tagName) && el.value.trim())) return;
    closePane();
  });
  // the window crossed 1000 px with a task open from the board: the panel becomes the page, or the page the panel
  WIDE.addEventListener("change", () => {
    if (route.page === PANE_PAGE && fromBoard() && ![...document.querySelectorAll(".task-page textarea")].some(x => x.value.trim())) go();
  });
  $(".shell").append(pane);

  // ---- the docket: the head, the tools (the search box is kept, so a redraw never takes the cursor out of it), the body ----
  let D = null;       // { head, tools, input, body }
  const FIND = { q: "" };
  function mountDocket(main) {
    const input = h("input.docket-q", { type: "search", placeholder: "Find a task, finished ones too", "aria-label": "Find a task, finished ones too", autocomplete: "off" });
    input.value = FIND.q;
    input.addEventListener("focus", readOld);
    input.addEventListener("input", () => { FIND.q = input.value; drawBody(); readOld(); });
    input.addEventListener("keydown", e => {
      if (e.key === "Escape" && input.value) { e.preventDefault(); input.value = FIND.q = ""; drawBody(); }
    });
    D = { input, head: h("div.docket-head"), climb: h("div.docket-climb"), climbSig: "", body: h("div.docket-body"), tools: h("div.docket-tools",
      h("label.docket-find", icon("search"), input),
      h("a.btn.docket-new", { href: "#/chat", title: "Tell Varys what you want done; it makes the task", "aria-label": "New task" }, icon("plus"), h("span", "New task"))) };
    main.replaceChildren(D.head, D.tools, D.climb, D.body);
  }
  // the rows whose words box or details are open: put back as they were when the lanes are drawn again, also after a search
  // or a task's full page took their place, so half-typed words aren't lost
  const KEPT = new Map();
  function keepRows() {
    if (onBoard()) D.body.querySelectorAll(".row").forEach(r => { if (r.querySelector(".words textarea, .detail")) KEPT.set(r.dataset.key, r); });
  }
  // The Climb (#38): the operator's own goals, above the lanes; redrawn only when something on it changed
  function drawClimb() {
    const sig = JSON.stringify((S.lists || {}).climb || null);
    if (!window.V.climb || sig === D.climbSig) return;
    D.climbSig = sig;
    D.climb.replaceChildren(...[window.V.climb.strip(S)].filter(Boolean));
  }
  // the lanes, or the search's matches while the box holds words
  function drawBody() {
    if (!S || !onBoard()) return;
    keepRows();
    const words = FIND.q.trim();
    D.climb.hidden = !!words;
    if (words && window.V.findTasks) {
      D.body.replaceChildren(...window.V.findTasks(S, OLD.tasks, words, { reading: !OLD.tasks && !OLD.err, err: OLD.err, capped: oldCapped() }));
    } else {
      D.body.replaceChildren(...board(S.needs_view.rows, KEPT));
      KEPT.clear();
    }
    const id = paneOpen() ? pane.dataset.id : null;
    D.body.querySelectorAll("[data-task]").forEach(c => c.classList.toggle("shown", c.dataset.task === id));
  }

  function render() {
    renderNav(); renderStatus();
    if (route.page !== "docket") { const pg = pages[route.page]; if (pg && pg.state && S) pg.state(S); if (!paneRoute()) return; }
    const main = $("#main");
    main.classList.add("docketpage");  // the board takes the panel's width
    if (!S) {
      main.replaceChildren(h("p.loading", offline ? "Can't reach Varys on this computer. Trying again…" : "Reading the docket…"));
      return;
    }
    if (!onBoard()) mountDocket(main);
    if ((FIND.q.trim() || OLD.open) && !offline) readOld();
    const d = new Date();
    const date = d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }) + ", " +
      d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
    D.head.replaceChildren(...[
      h("div.pagehead", h("h1", "Docket"), h("span.date", date)),
      offline ? h("div.banner", { role: "status" }, h("span.dot.bad"), h("span.grow", h("b", "This page can't reach Varys. "),
        `Last heard from at ${new Date(lastOk).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}. What you see is from then.`),
        h("button.btn", { type: "button", onclick: refresh }, "Try now")) : null,
      band(),
      window.V.phone ? window.V.phone.setupCard() : null,
      S.credential_banner ? h("div.banner", h("span.dot.bad"), h("span.grow", String(S.credential_banner.text || S.credential_banner))) : null].filter(Boolean));
    drawClimb();
    drawBody();
  }

  // ---- toast ----
  let toastT = null;
  function toast(msg) {
    document.querySelectorAll(".toast").forEach(t => t.remove());
    const t = h("div.toast", { role: "status" }, msg);
    document.body.append(t);
    clearTimeout(toastT); toastT = setTimeout(() => t.remove(), 4000);
  }

  // ---- live: one stream for every page. Pages listen with V.on("<event>", fn) ----
  const listeners = {};
  const on = (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); if (es && ev !== "queue") es.addEventListener(ev, fn); };
  const off = (ev, fn) => { listeners[ev] = (listeners[ev] || []).filter(f => f !== fn); if (es) es.removeEventListener(ev, fn); };
  let es = null;
  function stream() {
    if (!window.EventSource) return;
    es = new EventSource("/api/chat/stream");
    es.addEventListener("queue", soon);
    for (const [ev, fns] of Object.entries(listeners)) for (const fn of fns) es.addEventListener(ev, fn);
    es.onerror = () => { es.close(); es = null; setTimeout(stream, 10000); };
  }

  // ---- what page-*.js files use ----
  window.V = { h, icon, ICONS, api, b64u, unb64u, ago, clock, cap, num, plural, toast, refresh, soon, on, off, KIND, RISK, SETTLED, ASKS,
    sheetEdit, editOf, editAnswers, saidOf, KEEP_BRANCH, state: () => S, route: () => route, deadAccount, waitingOn, promptOf,
    page(key, def) { pages[key] = def; if (route.page === key && document.readyState !== "loading") go(); } };

  window.addEventListener("hashchange", go);
  // ---- outside links (#462) ----
  // On the desk the window is often an app window, not the browser the operator lives in. With LINKS_EXTERNAL=default (the
  // page is served with it in <meta gf-links>; a change in Settings arrives with the state) a link to another site opens
  // in the system's default browser through POST /api/open-external; this dashboard's own pages stay. A phone's page is
  // served with an empty gf-links, so nothing here acts there. If the computer says no, the link opens as it always did.
  const linksMeta = document.querySelector("meta[name=gf-links]");
  const linksHere = !!(linksMeta && linksMeta.content);
  let linksMode = linksHere && linksMeta.content === "default" ? "default" : "window";
  const outsideUrl = (href) => { try { const u = new URL(href, location.href);
    return (u.protocol === "http:" || u.protocol === "https:") && u.origin !== location.origin ? u.href : ""; } catch (e) { return ""; } };
  function linkClicked(ev) {
    if (linksMode !== "default" || ev.defaultPrevented) return;
    if (ev.type === "auxclick" ? ev.button !== 1 : ev.button !== 0) return;
    const a = ev.target && ev.target.closest ? ev.target.closest("a[href]") : null;
    if (!a || a.hasAttribute("download")) return;
    const url = outsideUrl(a.href);
    if (!url) return;
    ev.preventDefault();  // not stopped: the link's own onclick still runs
    api("/api/open-external", { url }).then(j => j && j.ok).catch(() => false)
      .then(ok => { if (!ok) window.open(url, "_blank", "noopener"); });
  }
  document.addEventListener("click", linkClicked, true);
  document.addEventListener("auxclick", linkClicked, true);
  // every link the operator opens counts for the Pins page's "you open these often": a web address, or a page a task made
  function countOpen(ev) {
    if (ev.button > 1) return;
    const a = ev.target && ev.target.closest && ev.target.closest("a[href]");
    if (!a || a.dataset.noCount != null) return;
    let u = "";
    try { const x = new URL(a.href, location.href); u = x.origin === location.origin ? (x.pathname.startsWith("/pages/") ? x.pathname : "") : x.href; } catch (e) { return; }
    if (!u) return;
    try { fetch("/api/pins", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json", "X-Varys-Token": TOKEN },
      body: JSON.stringify({ action: "open", url: u, title: String(a.getAttribute("data-title") || a.textContent || a.title || "").trim().slice(0, 80) }) }).catch(() => {}); } catch (e) { /* never in the way */ }
  }
  document.addEventListener("click", countOpen, true);
  document.addEventListener("auxclick", countOpen, true);

  // opened as the app (the launcher, the installed app, the phone's icon: /?open=1): ask once for whatever is down to
  // start, then drop ?open=1 so a reload doesn't ask again
  function opened() {
    const u = new URL(location.href);
    // ?offline: the service worker's "See the last state" opened the kept page; a reload asks the network again (#308)
    const kept = u.searchParams.has("offline"), wake = u.searchParams.has("open");
    if (!kept && !wake) return;
    u.searchParams.delete("open"); u.searchParams.delete("offline");
    history.replaceState(null, "", u.pathname + u.search + u.hash);
    if (wake) api("/api/wake", {}).then(() => soon()).catch(() => {});
  }
  document.addEventListener("DOMContentLoaded", () => { opened(); go(); refresh(); stream(); });
  setInterval(() => { if (!document.hidden) refresh(); }, 30000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
