// page-home.js: the home page of the new interface (#/home, and #/home/pins for the pins). Registers itself with V.page("home", {...}).
// Home: what Varys watches for the operator (the monitors, GET /api/home), what came in (the monitors' inboxes) and the
// pinned links. The morning line; Watching: one hairline row per monitor, by group, red first, a draft carrying the only
// decision here (Approve); a row opens in place with its readings (GET /api/mon/<id>) and its actions (POST /api/mon, the
// same `q mon` commands Varys runs). Came in: a block per monitor, newest first: Open, Make a task, Add to a list, Dismiss;
// mark seen. On the phone (no sidebar) it starts with Varys's state and the accounts' meters.
// Pins (GET/POST /api/pins): pin an address or #task, open one (counted), move, rename, unpin; links opened often are offered.
// New monitors and their changes go through Varys in the chat (no endpoint).
"use strict";
(function () {
  const { h, icon, api, toast } = V;
  Object.assign(V.ICONS, {
    plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
    pin: '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    branch: '<circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M13 6h3a2 2 0 0 1 2 2v7"/><path d="M6 9v12"/>',
    up: '<path d="m18 15-6-6-6 6"/>',
    pencil: '<path d="M21.17 6.81a1 1 0 0 0-3.98-3.98L3.84 16.17a2 2 0 0 0-.5.83l-1.32 4.35a.5.5 0 0 0 .62.62l4.35-1.32a2 2 0 0 0 .83-.5z"/>',
    x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  });

  const KIND = { artifact: ["Artifact", "file"], pr: ["PR", "branch"], page: ["Page", "file"], task: ["Task", "tasks"], link: ["Link", "link"] };
  // the order rows take inside a group: what needs a look first
  const RANK = { red: 0, draft: 1, amber: 2, error: 3, inbox: 4, normal: 5, learning: 6, paused: 7 };

  let main = null, view = "home", home = null, homeAt = 0, pins = null, err = "", openTile = null, tileData = null, renaming = null,
    openItemId = null, itemData = null, picking = null, pickLists = null, armed = null;
  const openBlocks = new Set();
  const here = () => V.route().page === "home";
  const phone = () => matchMedia("(max-width: 720px)").matches;
  const timeTxt = (t) => t ? new Date(t * 1000).toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" }) : "";
  const checked = (t) => {
    if (!t) return "not read yet";
    const s = Date.now() / 1000 - t;
    return s < 6 * 3600 ? `checked ${V.ago(t)}` : `checked ${timeTxt(t)}`;
  };
  function askVarys(words) {
    try { sessionStorage.setItem("varys-chat-draft", words); } catch (e) { /* the chat opens empty */ }
    location.hash = "#/chat";
  }

  // ---- reading ----
  async function loadHome() { home = await api("/api/home"); homeAt = Date.now(); }
  async function loadPins() { pins = await api("/api/pins"); }
  async function mon(body, okMsg) {
    try {
      const j = await api("/api/mon", body);
      toast(okMsg || j.out || "Done.");
      await loadHome();
      if (openTile != null) { try { tileData = await api(`/api/mon/${openTile}`); } catch (e) { openTile = null; tileData = null; } }
      draw();
      return j;
    } catch (e) { toast(e.message); return null; }
  }
  async function pinsDo(body) {
    try { const j = await api("/api/pins", body); pins = j; if (j.out) toast(j.out); draw(); return j; }
    catch (e) { toast(e.message); return null; }
  }
  // a pin opens: a task in its page, anything else in a new tab; every open is counted (for "you open these often")
  function pinHref(p) { return p.kind === "task" || /^task:\d+$/.test(p.url) ? `#/task/${p.url.replace(/^task:/, "")}` : p.url; }
  function pinLink(p, cls, kids) {
    const task = pinHref(p).startsWith("#/");
    return h("a." + cls, { href: pinHref(p), title: p.url, "data-no-count": true, target: task ? null : "_blank", rel: task ? null : "noopener noreferrer",
      onclick: () => { api("/api/pins", { action: "open", url: p.url, title: p.title }).catch(() => {}); } }, kids);
  }
  // a second press within 5 s does it (remove a monitor, drop a draft)
  function twice(key, label, fn) {
    const b = h("button.btn" + (armed === key ? ".home-armed" : ""), { type: "button" }, armed === key ? `Press again to ${label.toLowerCase()}` : label);
    b.addEventListener("click", () => {
      if (armed === key) { armed = null; fn(); return; }
      armed = key; draw();
      setTimeout(() => { if (armed === key) { armed = null; draw(); } }, 5000);
    });
    return b;
  }

  // ---- pieces of Home ----
  function varysNow() {  // the phone's top: Varys's state and the accounts (the desk has them in the sidebar)
    const S = V.state();
    if (!S) return null;
    const run = S.tasks.filter(t => t.status === "running").length, you = S.needs_view.rows.length;
    const hs = (S.health && S.health.state) || "unknown";
    const word = { online: "Varys is working", starting: "Varys is starting", paused: "Varys is paused", shutdown: "Varys is shut down", down: "Varys is not running", failed: "Varys didn't start" }[hs] || "Varys";
    return h("section.home-now", { "aria-label": "Varys now" },
      h("p.home-nowk", word),
      h("p.home-nowl", `${V.num(run)} ${V.plural(run, "task", "tasks")} running, `, you ? h("a", { href: "#/" }, `${V.num(you)} waiting for you`) : "nothing waiting for you"),
      (S.accounts || []).length ? h("div.list.home-accts", S.accounts.map(a => {
        const u = a.usage || {};
        const pct = u.ok ? Math.round(u.five_hour) : null;
        return h("div.home-acct", h("div.top", h("span", `Account ${a.name}`),
          u.ok ? h("span.home-pct", `${pct}% used, week ${Math.round(u.seven_day)}%`) : h("span.home-bad", cap((a.credential && a.credential.word) || "unknown"))),
          h("div.bar", h("i" + (pct >= (a.launch_cap || 85) ? ".high" : ""), { style: `width:${pct || 0}%` })));
      })) : null);
  }
  const cap = (s) => V.cap(String(s));
  function pinStrip() {
    const ps = (pins && pins.pins) || [];
    return h("section.home-pins", { "aria-label": "Pins" }, h("span.home-pinsk", "Pins"),
      ps.slice(0, 8).map(p => pinLink(p, "home-pin", [icon((KIND[p.kind] || KIND.link)[1]), h("span", p.title)])),
      ps.length > 8 ? h("a.btn.text", { href: "#/home/pins" }, `All ${ps.length}`) : null,
      h("a.btn.text.home-pinadd", { href: "#/home/pins" }, icon("plus"), ps.length ? "Pin a link" : "Pin a link: nothing pinned yet"));
  }
  function morning() {
    const d = home;
    if ((d.morning_at || "").toLowerCase() === "off") return null;
    const m = d.morning;
    if (!m) return h("p.home-morning.none", `One line about the monitors comes at ${d.morning_at}.`);
    const isToday = new Date(m.at * 1000).toDateString() === new Date().toDateString();
    return h("section.home-morning", { "aria-label": "This morning" },
      h("span.home-mk", isToday ? `${V.clock(m.at)}, this morning` : timeTxt(m.at)), h("p", V.mdInline(m.text, { refs: true })));
  }

  // a sparkline: the readings scaled into the box, the last one marked
  function spark(vals, cls, w, ht) {
    const NS = "http://www.w3.org/2000/svg";
    const el = (t, a) => { const e = document.createElementNS(NS, t); for (const [k, v] of Object.entries(a)) e.setAttribute(k, v); return e; };
    const box = el("svg", { viewBox: `0 0 ${w} ${ht}`, width: w, height: ht, class: `home-spark ${cls}`, "aria-hidden": "true", preserveAspectRatio: "none" });
    const vs = (vals || []).filter(v => v != null && isFinite(v));
    if (vs.length < 2) return box;
    const mx = Math.max(...vs), mn = Math.min(...vs, 0), n = vs.length - 1, pad = 2;
    const xy = vs.map((v, i) => [pad + i * (w - 2 * pad) / n, ht - pad - (v - mn) / ((mx - mn) || 1) * (ht - 2 * pad)]);
    box.append(el("polyline", { points: xy.map(p => p.map(x => x.toFixed(1)).join(",")).join(" ") }));
    const [lx, ly] = xy[xy.length - 1];
    box.append(el("circle", { cx: lx.toFixed(1), cy: ly.toFixed(1), r: 2 }));
    return box;
  }

  function tileDetail(t) {
    const j = tileData;
    if (!j || j.tile.id !== t.id) return h("div.home-detail", h("p.loading", "Reading its readings…"));
    const tt = j.tile;
    const acts = [];
    if (tt.status === "draft") acts.push(h("button.btn.primary", { type: "button", onclick: () => mon({ action: "approve", id: tt.id }, `${tt.name}: on; its first reading comes within 3 minutes.`) }, "Approve"),
      h("button.btn", { type: "button", onclick: () => mon({ action: "try", id: tt.id }, "Read once.") }, "Try it once"));
    if (tt.status === "on") acts.push(h("button.btn", { type: "button", onclick: () => mon({ action: "run", id: tt.id }, "It reads on the next tick (within 3 minutes).") }, "Read now"),
      h("button.btn", { type: "button", onclick: () => mon({ action: "pause", id: tt.id }, "Paused.") }, "Pause"));
    if (tt.status === "paused") acts.push(h("button.btn", { type: "button", onclick: () => mon({ action: "resume", id: tt.id }, "Resumed.") }, "Resume"));
    if (tt.cls === "red") acts.push(h("button.btn", { type: "button", onclick: () => mon({ action: "task", id: tt.id, priority: "P1" }, "A task for it is queued; a planner writes its plan.") }, "Make a task"));
    acts.push(h("button.btn.text", { type: "button", onclick: () => askVarys(`Change monitor #${tt.id} (${tt.name}): `) }, "Change…"),
      twice(`rm${tt.id}`, "Remove", () => mon({ action: "rm", id: tt.id }, "Removed. Its readings are kept.").then(r => { if (r) { openTile = null; tileData = null; draw(); } })));
    const kv = (k, v) => v ? [h("span.k", k), h("span.v", v)] : null;
    const reads = (j.readings || []).slice(0, 12);
    return h("div.home-detail",
      tt.kind === "number" && (tt.spark || []).length > 1 ? h("div.home-bigspark", spark(tt.spark, tt.cls, 600, 56)) : null,
      tt.why ? h("p.home-why", `Why, a small model's guess: ${tt.why}`) : null,
      h("div.home-kv",
        kv("Counts", tt.about), kv("Source", tt.source), [h("span.k", "Query"), h("code.v", j.query || "")],
        kv("Every", tt.when ? `${tt.when}, on the timer (no model)` : null), tt.kind === "number" ? kv("Red when", tt.rule) : null,
        kv("Tells you", tt.tell), kv("Last read", tt.last_at ? timeTxt(tt.last_at) + (tt.note && tt.cls === "error" ? `, ${tt.note}` : "") : "not yet"),
        kv("Next", tt.next_at ? timeTxt(tt.next_at) : null)),
      h("div.actions.home-acts", acts),
      (j.items || []).length ? h("div.home-sub", h("h3", "Items, newest first"), h("div.home-reads", j.items.slice(0, 10).map(it =>
        h("div.home-read", h("span.when", it.at_text || ""), h("span.t", it.title ? `${it.title}: ` : "", it.text || ""), h("span.n", it.status || ""))))) : null,
      reads.length ? h("div.home-sub", h("h3", "Readings, newest first"), h("div.home-reads", reads.map(r =>
        h("div.home-read", h("span.when", r.at_text + (r.try ? ", try" : "")), h("span.n", r.value_text),
          h("span.t", r.ok ? r.state : `couldn't read: ${r.note || ""}`, r.why ? h("span.home-why", ` why: ${r.why}`) : null))))) : null);
  }

  function tileRow(t) {
    const isOpen = openTile === t.id;
    const toggle = async () => {
      if (isOpen) { openTile = null; tileData = null; draw(); return; }
      openTile = t.id; tileData = null; draw();
      try { tileData = await api(`/api/mon/${t.id}`); } catch (e) { toast(e.message); openTile = null; }
      if (here()) draw();
    };
    const draft = t.status === "draft";
    const row = h("div.home-tile." + (t.cls || "normal") + (isOpen ? ".open" : ""), { "data-id": t.id, title: t.rule ? `${t.about ? t.about + ". " : ""}${t.kind === "number" ? "Red when: " : ""}${t.rule}` : null },
      h("span.home-dot." + (t.cls || "normal"), { "aria-hidden": "true" }),
      h("div.home-tl",
        h("button.home-tname", { type: "button", "aria-expanded": String(isOpen), onclick: toggle }, t.name),
        h("span.home-tmeta", [t.usual, checked(t.last_at)].filter(Boolean).join(" · "))),
      h("div.home-tv", h("span.home-val" + (t.cls === "red" ? ".bad" : ""), t.value), h("span.home-state", t.state)),
      t.kind === "number" ? spark(t.spark, t.cls, 96, 24) : h("span.home-nospark"),
      draft ? h("div.home-draft", h("span.tag", "Approve to start"),
        h("div.actions", h("button.btn.primary", { type: "button", onclick: () => mon({ action: "approve", id: t.id }, `${t.name}: on; its first reading comes within 3 minutes.`) }, "Approve"),
          h("button.btn.text", { type: "button", onclick: () => askVarys(`Change monitor #${t.id} (${t.name}): `) }, "Change…"),
          twice(`drop${t.id}`, "Drop", () => mon({ action: "rm", id: t.id }, "Dropped."))))
      : t.cls === "red" ? h("div.actions.home-redacts",
        h("button.btn.primary", { type: "button", onclick: () => mon({ action: "task", id: t.id, priority: "P1" }, "A task for it is queued; a planner writes its plan.") }, "Make a task"),
        t.quiet ? h("span.home-quiet", "Quiet for today") : h("button.btn", { type: "button", onclick: () => mon({ action: "quiet", id: t.id }, "Quiet until midnight.") }, "Quiet for today"))
      : null,
      isOpen ? tileDetail(t) : null);
    return row;
  }

  function watching() {
    const groups = home.groups || [];
    return h("section.sec.home-watch", { "aria-label": "Watching" },
      h("div.sechead", h("h2", "Watching"), h("span.n", String(groups.reduce((a, g) => a + g.tiles.length, 0))), h("span.sub"),
        home.red && home.red.length ? h("span.home-redn", h("span.dot.bad"), `${home.red.length} red`) : null),
      groups.map(g => h("div.home-group", { "data-group": g.name },
        h("div.home-gh", h("span.home-gn", g.name), h("span.home-gs", g.sum)),
        h("div.list.home-tiles", [...g.tiles].sort((a, b) => (RANK[a.cls] ?? 9) - (RANK[b.cls] ?? 9)).map(tileRow)))));
  }

  // ---- came in: a block per monitor ----
  async function openInboxItem(it) {
    if (openItemId === it.id) { openItemId = null; itemData = null; draw(); return; }
    try {
      const j = await api("/api/mon", { action: "item", id: it.id, sub: "open" });
      openItemId = it.id; itemData = j.item; draw();
    } catch (e) { toast(e.message); }
  }
  async function pickList(it) {
    if (picking === it.id) { picking = null; draw(); return; }
    try { const j = await api("/api/lists"); pickLists = (j.lists || []).filter(l => !l.archived); } catch (e) { toast(e.message); return; }
    if (!pickLists.length) { toast('No lists yet: tell Varys "start a list of …" in the chat first.'); return; }
    picking = it.id; draw();
  }
  function listPicker(it) {
    const s = h("select.home-in", { "aria-label": "Which list" }, pickLists.map(l => h("option", { value: l.slug }, `${l.title} (${l.counts.open} open)`)));
    const go = async () => {
      const l = pickLists.find(x => x.slug === s.value);
      try {
        const r = await api("/api/lists/item", { action: "add", list: l.slug, from_item: it.id });
        picking = null;
        await mon({ action: "item", id: it.id, sub: "dismiss" }, `On ${l.title} as item ${r.item ? r.item.n : "new"}; dismissed here.`);
      } catch (e) { toast(e.message); }
    };
    return h("div.home-pick", s, h("button.btn.primary", { type: "button", onclick: go }, "Add to the list"),
      h("button.btn.text", { type: "button", onclick: () => { picking = null; draw(); } }, "Cancel"));
  }
  function inboxItem(it) {
    const isOpen = openItemId === it.id && itemData;
    const full = isOpen ? itemData : it;
    return h("div.home-item" + (isOpen ? ".open" : ""), { "data-item": it.id },
      h("div.home-ih", h("span.home-who", it.who || ""), h("span.when", it.at_text || "")),
      h("button.home-itxt" + (isOpen ? ".full" : ""), { type: "button", "aria-expanded": String(!!isOpen), onclick: () => openInboxItem(it) },
        full.title ? h("b", `${full.title}: `) : null, full.text || ""),
      isOpen && full.url ? h("a.home-src", { href: full.url, target: "_blank", rel: "noopener noreferrer" }, "Open where it came from") : null,
      h("div.actions.home-iacts",
        full.task_id ? h("a.btn", { href: `#/task/${full.task_id}` }, `Task #${full.task_id}`)
          : h("button.btn", { type: "button", onclick: () => mon({ action: "item", id: it.id, sub: "task" }, "A task for it is queued; a planner writes its plan.") }, "Make a task"),
        h("button.btn.text", { type: "button", onclick: () => pickList(it) }, "Add to a list"),
        h("button.btn.text", { type: "button", onclick: () => mon({ action: "item", id: it.id, sub: "dismiss" }, "Dismissed.") }, "Dismiss")),
      picking === it.id ? listPicker(it) : null);
  }
  function block(b) {
    const all = openBlocks.has(b.id);
    const shown = all ? b.items : b.items.slice(0, phone() ? 3 : 5);
    const more = b.count - shown.length;
    return h("div.home-block", { "data-mon": b.id, role: "group", "aria-label": `${b.name}: ${b.count} new` },
      h("div.home-bh", h("span.home-bn", b.name), b.group && b.group !== b.name ? h("span.home-gs", b.group) : null,
        h("span.home-bc", `${b.count} new`), h("span.sub"),
        h("button.btn.text", { type: "button", "aria-label": `Mark seen: ${b.name}`, onclick: () => mon({ action: "seen", id: b.id }, `${b.name}: marked seen.`) }, "Mark seen")),
      h("div.list", shown.map(inboxItem)),
      !all && more > 0 ? h("button.btn.text.home-more", { type: "button", onclick: () => { openBlocks.add(b.id); draw(); } }, `${more} more from ${b.name}`) : null);
  }
  function cameIn() {
    const blocks = home.inbox_blocks || [];
    const n = home.inbox_count || 0;
    return h("section.sec.home-came", { "aria-label": "Came in" },
      h("div.sechead", h("h2", "Came in"), n ? h("span.n", String(n)) : null, h("span.sub"),
        n ? h("button.btn.text", { type: "button", onclick: () => mon({ action: "seen" }, "All marked seen.") }, "Mark all seen") : null),
      blocks.length ? blocks.map(block) : h("div.list", h("p.home-empty", "Nothing new since you looked.")));
  }

  function homeView() {
    if (!home) return [h("p.loading", err || "Reading what Varys watches…")];
    const any = (home.groups || []).length > 0;
    return [
      varysNow(),
      pins ? pinStrip() : null,
      any ? morning() : null,
      any ? h("div.home-cols", watching(), cameIn())
        : h("section.sec", h("div.list", h("div.home-empty",
          h("p", h("b", "Nothing is watched yet. "), "A monitor keeps an eye on one number or one inbox for you: errors in the last hour, a site being up, new reports, yesterday's active users. It runs on the timer as a plain query (no model), learns what normal is for each hour, and tells you only when something is red."),
          h("p", "Tell Varys what to watch, in your words. It drafts the query, runs it once and shows you the row here; nothing runs until you approve it."),
          h("button.btn.primary", { type: "button", onclick: () => askVarys("Set up a monitor for ") }, "Watch something new")))),
    ];
  }

  // ---- Pins ----
  function pinRow(p, i, n) {
    const [kl, ki] = KIND[p.kind] || KIND.link;
    const where = p.kind === "task" ? "opens its page" : p.url.startsWith("/pages/") ? "a page a task made" : (() => { try { return new URL(p.url, location.href).host.replace(/^www\./, ""); } catch (e) { return p.url; } })();
    if (renaming === p.id) {
      const inp = h("input.home-in", { type: "text", value: p.title, "aria-label": "Title", maxlength: 80 });
      const save = async () => { const t = inp.value.trim(); renaming = null; if (t && t !== p.title) await pinsDo({ action: "rename", id: p.id, title: t }); else draw(); };
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } else if (e.key === "Escape") { renaming = null; draw(); } });
      setTimeout(() => { inp.focus(); inp.select(); }, 0);
      return h("div.home-prow", { "data-id": p.id }, h("span.home-pno", String(i + 1)), h("span.home-pk", icon(ki), kl),
        h("div.home-ren", inp, h("button.btn.primary", { type: "button", onclick: save }, "Save"), h("button.btn.text", { type: "button", onclick: () => { renaming = null; draw(); } }, "Cancel")));
    }
    const ib = (name, label, fn, dis) => h("button.btn.text.home-ib", { type: "button", "aria-label": label, title: label, disabled: dis || null, onclick: fn }, icon(name));
    return h("div.home-prow", { "data-id": p.id },
      h("span.home-pno", String(i + 1)), h("span.home-pk", icon(ki), kl),
      pinLink(p, "home-popen", [h("span.home-pt", { dir: "auto" }, p.title), h("span.home-pw", where + (p.opens ? `, opened ${p.opens} ${V.plural(p.opens, "time", "times")}` : ""))]),
      h("div.home-pacts",
        ib("up", "Move up", () => pinsDo({ action: "move", id: p.id, to: "up" }), i === 0),
        ib("down", "Move down", () => pinsDo({ action: "move", id: p.id, to: "down" }), i === n - 1),
        ib("pencil", "Rename", () => { renaming = p.id; draw(); }),
        ib("x", "Unpin", () => pinsDo({ action: "rm", id: p.id }))));
  }
  function suggestion(s) {
    const [kl, ki] = KIND[s.kind] || KIND.link;
    return h("div.home-prow.sg", h("span.home-pno", ""), h("span.home-pk", icon(ki), kl),
      pinLink(s, "home-popen", [h("span.home-pt", s.title), h("span.home-pw", `opened ${s.opens} times`)]),
      h("div.home-pacts", h("button.btn", { type: "button", onclick: () => pinsDo({ action: "add", url: s.url, title: s.title }) }, "Pin"),
        h("button.btn.text", { type: "button", title: "Don't offer it again", onclick: () => pinsDo({ action: "dismiss", url: s.url }) }, "Not this")));
  }
  function pinsView() {
    if (!pins) return [h("p.loading", err || "Reading your pins…")];
    const url = h("input.home-in.home-url", { type: "text", name: "url", placeholder: "Paste an address, or #123 for a task", "aria-label": "Address to pin", autocomplete: "off" });
    const title = h("input.home-in.home-title", { type: "text", name: "title", placeholder: "Title (optional)", "aria-label": "Title", maxlength: 80, autocomplete: "off" });
    const form = h("form.home-padd", url, title, h("button.btn.primary", { type: "submit" }, icon("pin"), "Pin it"));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const u = url.value.trim(); if (!u) { url.focus(); return; }
      try {
        const j = await api("/api/pins", { action: "add", url: u, title: title.value.trim(), top: false });
        pins = j; url.value = ""; title.value = ""; toast(j.out || "Pinned.");
        draw();
        const again = main.querySelector(".home-url"); if (again) again.focus();
      } catch (x) { toast(x.message); }
    });
    const ps = pins.pins || [], sg = pins.suggestions || [];
    return [
      form,
      h("section.sec", { "aria-label": "Pinned" },
        h("div.sechead", h("h2", "Pinned"), h("span.n", `${ps.length} of ${pins.max || 60}`)),
        h("div.list", ps.length ? ps.map((p, i) => pinRow(p, i, ps.length))
          : h("p.home-empty", "Nothing pinned yet. Paste an address above, or #123 for a task."))),
      sg.length ? h("section.sec", { "aria-label": "You open these often" },
        h("div.sechead", h("h2", "You open these often"), h("span.n", String(sg.length))),
        h("div.list", sg.map(suggestion))) : null,
    ];
  }

  // ---- the page ----
  function draw() {
    if (!main || !here()) return;
    const a = document.activeElement;
    // words being typed survive a redraw: keep the add form's values
    const keepUrl = main.querySelector(".home-url"), keepTitle = main.querySelector(".home-title");
    const vals = keepUrl ? [keepUrl.value, keepTitle.value, a === keepUrl ? "url" : a === keepTitle ? "title" : null] : null;
    const scroller = document.querySelector(".panel"), top = scroller ? scroller.scrollTop : 0, wtop = window.scrollY;
    const n = pins ? (pins.pins || []).length : null;
    main.replaceChildren(...[
      h("div.pagehead.home-ph", h("h1", view === "pins" ? "Pins" : "Home"), home && view === "home" ? h("span.date", `${(home.groups || []).reduce((x, g) => x + g.tiles.length, 0)} watched`) : null),
      h("div.home-intro",
        h("nav.home-tabs", { "aria-label": "Home or pins" },
          h("a.home-tab", { href: "#/home", "aria-current": view === "home" ? "page" : null }, "Home"),
          h("a.home-tab", { href: "#/home/pins", "aria-current": view === "pins" ? "page" : null }, "Pins", n != null ? h("span.n", String(n)) : null)),
        h("p", view === "pins" ? "Links you keep in front of you. A task opens its page; anything else opens in a new tab."
          : "What Varys watches for you, what came in, and your pinned links."),
        view === "home" ? h("button.btn.primary.home-watchnew", { type: "button", title: "Tell Varys what to watch; it drafts the monitor for you to approve", onclick: () => askVarys("Set up a monitor for ") }, "Watch something new") : null),
      ...(view === "pins" ? pinsView() : homeView())].filter(Boolean));
    if (vals) {
      const u = main.querySelector(".home-url"), t = main.querySelector(".home-title");
      if (u && t) { u.value = vals[0]; t.value = vals[1]; if (vals[2] === "url") u.focus(); if (vals[2] === "title") t.focus(); }
    }
    if (scroller) scroller.scrollTop = top;
    window.scrollTo(0, wtop);
  }

  V.page("home", {
    title: "Home",
    async render(m, arg) {
      main = m; view = arg === "pins" ? "pins" : "home"; err = "";
      openTile = null; tileData = null; openItemId = null; itemData = null; picking = null; renaming = null; armed = null;
      document.title = `${view === "pins" ? "Pins" : "Home"} · Varys`;
      draw();
      const jobs = [loadPins().catch(e => { if (view === "pins") err = `Couldn't read the pins: ${e.message}`; })];
      if (view === "home") jobs.push(loadHome().catch(e => { err = `Couldn't read the monitors: ${e.message}`; }));
      await Promise.all(jobs);
      if (here() && main === m) draw();
    },
    // on each state refresh: the phone's top follows the state; the monitors are read again every 30 s at most
    async state() {
      if (view === "home" && Date.now() - homeAt > 28000 && openTile == null && openItemId == null && picking == null) {
        try { await loadHome(); } catch (e) { /* keep the last */ }
      }
      const a = document.activeElement;
      if (!(a && main && main.contains(a) && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName))) draw();
    },
  });
})();
