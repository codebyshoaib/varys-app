// page-lists.js: the lists page of the new interface (#/lists, #/lists/<slug>, #/lists/you). Registers itself with V.page("lists", {...}).
// The running checklists Varys keeps for the operator, off the board (GET /api/lists). Desk: the lists on the left (a signal
// count when items wait on the operator), the chosen list on the right; phone: the chosen list first, the other lists under it.
// A list: its about line, filters (Open, All, Waiting on you from every list, Waiting on others, Tasks, Closed), one hairline
// row per item (tick, words, who and when, where it stands), sub-items folded under their parent, and a box to add one.
// "⋯" on a row opens its full text, its history and the rest of the actions. Every change is POST /api/lists/item, as the
// operator's; a parent with open work under it asks before it is ticked or dropped. Rename, archive and new lists go
// through Varys in the chat (no endpoint).
// A list of goals (#38) opens as The Climb instead (climb.js), at #/lists/<slug>/<goal>; "Show as a list" gives it as any other.
// #/lists/+goal opens it with the box for a new goal, also when there is no list of goals yet.
"use strict";
(function () {
  const { h, icon, api, toast } = V;
  Object.assign(V.ICONS, {
    plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
    right: '<path d="m9 18 6-6-6-6"/>',
    left: '<path d="m15 18-6-6 6-6"/>',
    dots: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
    tick: '<path d="M20 6 9 17l-5-5"/>',
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    listcheck: '<path d="m3 17 2 2 4-4"/><path d="m3 7 2 2 4-4"/><path d="M13 6h8"/><path d="M13 12h8"/><path d="M13 18h8"/>',
  });

  const FILTERS = [["open", "Open"], ["all", "All"], ["you", "Waiting on you"], ["others", "Waiting on others"], ["tasks", "Tasks"], ["closed", "Closed"]];
  const HIST = { add: "added", tick: "ticked", reopen: "reopened", drop: "dropped", wait: "waiting on", decide: "decided:", link: "linked to",
    task: "made a task:", edit: "edited", done: "ticked:", note: "", move: "moved",
    due: "dated:", milestone: "milestone", undo: "undone:" };
  const FOLD = "varys-lists-folded:";

  let data = null, sel = null, filter = "open", find = "", openItem = null, asking = null, busy = false, sig = "", main = null;
  let climb = null, wantGoal = null, newGoal = false, asList = false;  // The Climb: its view (kept), the goal the address names

  const lists = () => (data && data.lists) || [];
  const cur = () => lists().find(l => l.slug === sel) || null;
  const day = (t) => t ? new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "";
  const when = (t) => t ? `${day(t)} ${V.clock(t)}` : "";
  const isUrl = (s) => /^https?:\/\//.test(s || "");
  const here = () => V.route().page === "lists";
  // ask Varys: the words wait for the chat page (sessionStorage "varys-chat-draft"), and the chat opens
  function askVarys(words) {
    try { sessionStorage.setItem("varys-chat-draft", words); } catch (e) { /* the chat opens empty */ }
    location.hash = "#/chat";
  }

  // ---- the tree: what is folded (kept in this browser), what is under an item ----
  const folded = (l) => { try { return new Set(JSON.parse(localStorage.getItem(FOLD + l.slug) || "[]")); } catch (e) { return new Set(); } };
  const saveFolded = (l, s) => { try { localStorage.setItem(FOLD + l.slug, JSON.stringify([...s])); } catch (e) { /* this visit only */ } };
  const byN = (l) => new Map(l.items.map(i => [i.n, i]));
  function under(l, it) {
    const i = l.items.indexOf(it), out = [];
    for (let k = i + 1; k < l.items.length && l.items[k].depth > it.depth; k++) out.push(l.items[k]);
    return out;
  }
  const openUnder = (l, it) => under(l, it).filter(x => !x.closed);
  const height = (l, it) => under(l, it).reduce((m, x) => Math.max(m, x.depth - it.depth), 0);
  // the rows to draw: the ones the filter keeps, each with its parents above it (greyed), minus what is folded
  function visible(l, keepFn, ignoreFold) {
    const m = byN(l), keep = new Set(), ctx = new Set();
    for (const it of l.items) if (keepFn(it)) {
      keep.add(it.n);
      for (let p = m.get(it.parent); p; p = m.get(p.parent)) if (!keep.has(p.n)) ctx.add(p.n);
    }
    const f = ignoreFold ? new Set() : folded(l), out = [];
    for (const it of l.items) {
      if (!keep.has(it.n) && !ctx.has(it.n)) continue;
      let hidden = false;
      for (let p = m.get(it.parent); p; p = m.get(p.parent)) if (f.has(p.n)) hidden = true;
      if (!hidden) out.push({ it, ctx: !keep.has(it.n) });
    }
    return out;
  }
  const inFilter = (it) => filter === "all" ? true : filter === "open" ? !it.closed : filter === "you" ? it.you
    : filter === "others" ? it.status === "waiting" && !it.you : filter === "tasks" ? it.status === "task" && !it.closed : it.closed;
  function matches(it, l) {
    if (!find) return true;
    const hay = [it.text, it.detail, it.who, it.source, it.waiting_on, it.decided, it.label, l.title].join(" ").toLowerCase();
    return find.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w));
  }

  // ---- reading and changing ----
  async function load() {
    data = await api("/api/lists");
    if (!sel || !lists().some(l => l.slug === sel)) sel = (lists().find(l => !l.archived) || lists()[0] || {}).slug || null;
  }
  async function act(it, l, action, extra) {
    if (busy) return false;
    busy = true;
    let j = null, err = null;
    try { j = await api("/api/lists/item", { action, list: l.slug, n: it.n, ...(extra || {}) }); }
    catch (e) { err = e; }
    busy = false;
    if (err) {
      // a parent with open work under it: the server answers 409; ask in the row
      if ((action === "tick" || action === "drop") && /open/i.test(err.message) && !(extra && extra.all)) {
        asking = { id: it.id, action, n: openUnder(l, it).length || 1 }; draw(true); return false;
      }
      toast(err.message); return false;
    }
    asking = null;
    toast(j.out || "Done.");
    try { await load(); } catch (e) { /* keep what we have */ }
    draw(true);
    V.soon();
    return true;
  }
  function guard(it, l, action) {
    const n = openUnder(l, it).length;
    if (n && !(asking && asking.id === it.id)) { asking = { id: it.id, action, n }; openItem = null; draw(true); return Promise.resolve(false); }
    return act(it, l, action);
  }

  // ---- The Climb (#38) ----
  const climbing = () => !!V.climb && !find && filter !== "you" && !asList && (newGoal || !!(cur() && cur().goals));
  function climbView() {
    if (!climb) climb = V.climb.view({
      async act(body) { const j = await api("/api/lists/item", body); if (body.action === "goal") { sel = j.list; newGoal = false; } await load(); drawClimb(); V.soon(); return j; },
      asList() { asList = true; draw(true); },
      picked(slug, n) { sel = slug; history.replaceState(history.state, "", `#/lists/${encodeURIComponent(slug)}/${n}`); drawClimb(); },
    });
    return climb;
  }
  // the climb stays in the page while it is updated, so the marker walks and the focus stays
  function drawClimb() {
    if (!main || !here() || !climbing()) { draw(true); return; }
    const v = climbView(), l = cur() && cur().goals ? cur() : null, wrap = main.querySelector(".lists-wrap");
    if (!wrap || !wrap.contains(v.el)) { draw(true); return; }
    wrap.firstElementChild.replaceWith(rail());
    main.querySelector(".lists-ph").replaceWith(headLine());
    v.update(l, wantGoal); wantGoal = null;
  }
  const headLine = () => h("div.pagehead.lists-ph", h("h1", "Lists"), h("span.date", data ? `${data.open} open, ${data.you} waiting on you` : ""));

  // ---- the rail: one line per list ----
  function railItem(l) {
    const c = l.counts;
    const on = l.slug === sel && !find && filter !== "you";
    return h("a.lists-li", { href: `#/lists/${encodeURIComponent(l.slug)}`, "aria-current": on ? "true" : null, "data-list": l.slug,
      onclick: () => { asList = false; if (filter === "you") filter = "open"; find = ""; openItem = null; asking = null; } },
      h("span.lists-lt", l.title),
      c.you ? h("span.navcount.you", { title: `${c.you} waiting on you` }, String(c.you)) : null,
      h("span.lists-ln", l.archived ? String(c.all) : String(c.open)));
  }
  function rail() {
    const live = lists().filter(l => !l.archived), old = lists().filter(l => l.archived);
    const you = data ? data.you : 0;
    return h("nav.lists-rail", { "aria-label": "Lists" },
      you ? h("a.lists-li.lists-youall", { href: "#/lists/you", "aria-current": filter === "you" && !find ? "true" : null },
        h("span.lists-lt", "Waiting on you"), h("span.navcount.you", String(you)), h("span.lists-ln", "")) : null,
      live.map(railItem),
      old.length ? h("div.lists-sub", "Archived") : null,
      old.map(railItem));
  }

  // ---- an item ----
  // where it stands, on the right: a decision waiting on the operator is the only thing that gets the signal tag
  function standing(it) {
    if (it.status === "waiting" && it.you) return h("span.tag", "You decide");
    if (it.status === "waiting") return h("span.lists-st", { title: it.label }, h("span.dot"), `Waiting on ${it.waiting_on || "someone"}`);
    if (it.status === "task" && it.task_id) {
      const run = it.task && it.task.status === "running";
      return h("a.lists-st.lists-task", { href: `#/task/${it.task_id}`, title: it.task ? it.task.title : "" },
        h("span.dot" + (run ? ".run" : "")), it.label);
    }
    if (it.status === "decided") return h("span.lists-st", { title: it.decided || "" }, h("span.dot.run"), "Decided");
    if (it.status === "dropped") return h("span.lists-st", "Dropped");
    return null;
  }
  function meta(it, l, showList) {
    const bits = [];
    if (showList) bits.push(l.title);
    if (it.status === "decided" && it.decided) bits.push(`Decided: ${it.decided}`);
    if (it.closed && it.closed_at) bits.push(`${it.status === "dropped" ? "Dropped" : "Done"} ${when(it.closed_at)}`);
    else bits.push([it.who || (it.added_by === "you" ? "you" : null), when(it.said_at || it.created_at)].filter(Boolean).join(", "));
    const out = h("span.lists-meta");
    if (it.due) bits.push(`due ${V.climb.day(it.due, (l.climb || {}).today || new Date().toLocaleDateString("en-CA"))}`);
    if (it.milestone) bits.push("milestone");
    bits.filter(Boolean).forEach((b, i) => { if (i) out.append(" · "); out.append(b); });
    if (it.source && !it.closed) {
      out.append(" · ");
      if (isUrl(it.source)) out.append(h("a", { href: it.source, target: "_blank", rel: "noopener noreferrer" }, "source"));
      else if (/^task:\d+$/.test(it.source)) out.append(h("a", { href: `#/task/${it.source.slice(5)}` }, `from #${it.source.slice(5)}`));
      else out.append(it.source);
    }
    return out;
  }
  function wordsBox(more, label, go, onGo, extraInput) {
    more.querySelectorAll(".words").forEach(x => x.remove());
    const inp = extraInput || h("input.lists-in", { type: "text", "aria-label": label, placeholder: label, maxlength: 300 });
    const f = h("form.words", h("div.lists-say", inp, h("button.btn.primary", { type: "submit" }, go),
      h("button.btn.text", { type: "button", onclick: () => f.remove() }, "Cancel")));
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      const v = inp.value.trim();
      if (!extraInput && !v) { inp.focus(); return; }
      onGo(v);
    });
    more.append(f);
    inp.focus();
  }
  function moveBox(more, it, l) {
    const mine = new Set([it.n, ...under(l, it).map(x => x.n)]), ht = height(l, it);
    const s = h("select.lists-in", { "aria-label": "Move under" }, h("option", { value: "" }, "The top level"),
      l.items.filter(x => !mine.has(x.n) && x.depth + 1 + ht <= 2).map(x =>
        h("option", { value: String(x.n) }, "  ".repeat(x.depth) + `${x.n}. ${x.text.slice(0, 60)}`)));
    if (it.parent) s.value = String(it.parent);
    wordsBox(more, "Move under", "Move", (v) => act(it, l, "move", { under: v ? Number(v) : null }), s);
  }
  function moreBox(it, l) {
    const more = h("div.lists-more");
    if (it.detail) more.append(h("div.detail", { dir: "auto" }, V.md(it.detail, { breaks: true, refs: true })));
    const hist = (it.history || []).map(e => h("div", `${when(e.at)}  ${[e.who === "its task" ? "" : e.who, HIST[e.action] ?? e.action,
      e.action === "add" ? (e.text && e.text !== it.text ? `(${e.text})` : "") : e.text].filter(Boolean).join(" ")}`));
    if (hist.length) more.append(h("div.lists-hist", hist));
    const b = (label, fn, cls) => h("button.btn" + (cls || ""), { type: "button", onclick: fn }, label);
    more.append(h("div.actions.lists-acts",
      it.closed ? b("Reopen", () => act(it, l, "reopen"), ".primary") : b("Done", () => guard(it, l, "tick"), ".primary"),
      it.status === "task" || it.closed ? null : b("Make a task", () => act(it, l, "task")),
      it.closed ? null : b("Waiting on…", () => wordsBox(more, "Waiting on whom? (you, or a name)", "Save", (v) => act(it, l, "wait", { text: v }))),
      it.closed ? null : b("Decided…", () => wordsBox(more, "What was decided?", "Save", (v) => act(it, l, "decide", { text: v }))),
      it.depth < 2 && !it.closed ? b("Add a sub-item…", () => wordsBox(more, "The sub-item", "Add", (v) => act(it, l, "add", { text: v, under: it.n }))) : null,
      b("Move under…", () => moveBox(more, it, l)),
      b("Ask Varys", () => askVarys(`About item ${it.n} on the "${l.title}" list: `), ".text"),
      it.status === "dropped" ? null : b("Drop", () => guard(it, l, "drop"), ".text")));
    return more;
  }
  function row(it, l, showList, ctx, flat) {
    const isOpen = openItem === it.id;
    const box = h("input.lists-tick", { type: "checkbox", "aria-label": (it.closed ? "Reopen: " : "Done: ") + it.text });
    box.checked = it.status === "done";
    box.disabled = it.status === "dropped";
    box.addEventListener("change", () => (box.checked ? guard(it, l, "tick") : act(it, l, "reopen")).then(ok => { if (!ok) box.checked = !box.checked; }));
    const isParent = !!(it.kids && it.kids.all);
    const fs = isParent && !flat ? folded(l) : null;
    const fold = isParent && !flat
      ? h("button.lists-fold", { type: "button", "aria-expanded": String(!fs.has(it.n)), "aria-label": `${fs.has(it.n) ? "Show" : "Hide"} what is under ${it.text}`,
          onclick: () => { const f = folded(l); f.has(it.n) ? f.delete(it.n) : f.add(it.n); saveFolded(l, f); draw(true); } }, icon(fs.has(it.n) ? "right" : "down"))
      : null;
    const depth = flat ? 0 : it.depth || 0;
    const r = h("div.lists-row" + (it.closed ? ".closed" : "") + (it.status === "dropped" ? ".dropped" : "") + (ctx ? ".ctx" : "") + (isOpen ? ".open" : ""),
      { "data-id": it.id, "data-n": it.n, "data-status": it.status, style: `--d:${depth}` },
      h("span.lists-lead", fold, box),
      h("div.lists-body",
        h("button.lists-txt", { type: "button", dir: "auto", "aria-expanded": String(isOpen), onclick: () => { openItem = isOpen ? null : it.id; draw(true); } }, it.text),
        meta(it, l, showList)),
      h("span.lists-right",
        isParent ? h("span.lists-prog", { title: `${it.kids.closed} of ${it.kids.all} under it closed` }, `${it.kids.closed}/${it.kids.all}`) : null,
        standing(it),
        h("button.btn.text.lists-dots", { type: "button", "aria-label": `More for: ${it.text}`, "aria-expanded": String(isOpen),
          onclick: () => { openItem = isOpen ? null : it.id; draw(true); } }, icon("dots"))));
    if (asking && asking.id === it.id) {
      const verb = asking.action === "drop" ? "Drop" : "Tick", n = asking.n;
      r.append(h("div.lists-ask", { role: "alert" },
        h("span", `${n} ${V.plural(n, "item", "items")} under this one ${V.plural(n, "is", "are")} still open. ${verb} ${V.plural(n, "it", "all of them")} too?`),
        h("button.btn.primary", { type: "button", "data-ask": "all", onclick: () => act(it, l, asking.action, { all: true }) }, `${verb} all ${n + 1}`),
        h("button.btn.text", { type: "button", "data-ask": "cancel", onclick: () => { asking = null; draw(true); } }, "Cancel")));
    }
    if (isOpen) r.append(moreBox(it, l));
    return r;
  }

  // ---- the chosen list (or Waiting on you, or a search, across every list) ----
  function addBox(l) {
    const inp = h("input.lists-addin", { type: "text", placeholder: "Add an item, or tell Varys in chat", "aria-label": `Add to ${l.title}`, maxlength: 300 });
    const f = h("form.lists-add", h("span.lists-lead", icon("plus")), inp, h("button.btn", { type: "submit" }, "Add"));
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      const t = inp.value.trim(); if (!t) { inp.focus(); return; }
      try {
        const j = await api("/api/lists/item", { action: "add", list: l.slug, text: t });
        toast(j.out || "Added.");
        inp.value = "";
        if (filter === "closed") filter = "open";
        await load(); draw(true);
        const again = main && main.querySelector(".lists-addin"); if (again) again.focus();
      } catch (x) { toast(x.message); }
    });
    return f;
  }
  function body() {
    const all = !!find || filter === "you";
    const l = cur();
    if (climbing()) { const v = climbView(); v.update(l && l.goals ? l : null, wantGoal); wantGoal = null; return v.el; }
    if (!lists().length) {
      return h("section.lists-main", h("div.lists-empty",
        h("p", "No lists yet. Lists are running checklists Varys keeps for you: say \"start a list of …\" or \"add to my list: …\" in the chat, and they show here and on your phone."),
        h("div.actions", h("button.btn", { type: "button", onclick: () => askVarys("Start a list of ") }, "Start a list in chat"), h("a.btn", { href: "#/lists/+goal" }, "Add a goal"))));
    }
    const c = all ? lists().filter(x => !x.archived).reduce((a, x) => { for (const k in x.counts) a[k] = (a[k] || 0) + x.counts[k]; return a; }, {}) : l.counts;
    const sub = all ? (find ? `Every list, for "${find}".` : "The items on every list that need your word.")
      : [`${c.open} open${c.you ? `, ${c.you} need your decision` : ""}.`, l.about, `Started ${day(l.created_at)}${l.archived ? ", archived" : ""}.`].filter(Boolean).join(" ");
    const head = h("div.lists-head",
      h("a.btn.text.lists-back", { href: "#/lists", onclick: () => { filter = "open"; find = ""; } }, icon("left"), "Lists"),
      h("div.lists-ht", h("h2", all ? (find ? "Search" : "Waiting on you") : l.title), h("p.lists-about", sub)),
      !all && l.goals ? h("button.btn.text", { type: "button", onclick: () => { asList = false; draw(true); } }, "Show the climb") : null,
      !all ? h("button.btn.text", { type: "button", title: "Rename and archive go through Varys", onclick: () => askVarys(`About the "${l.title}" list: `) }, "Rename or archive…") : null);
    const fl = all ? null : h("div.lists-filters", { role: "group", "aria-label": "Show" }, FILTERS.filter(([k]) => k !== "you").map(([k, w]) =>
      h("button.lists-f", { type: "button", "aria-pressed": String(filter === k), "data-filter": k, onclick: () => { filter = k; openItem = null; draw(true); } },
        w, h("span.n", String(c[k] || 0)))));
    if (fl && l.items.some(i => i.kids && i.kids.all)) {
      const setAll = (on) => { saveFolded(l, on ? new Set(l.items.filter(i => i.kids && i.kids.all).map(i => i.n)) : new Set()); draw(true); };
      fl.append(h("span.lists-tools", h("button.btn.text", { type: "button", "data-tool": "expand", onclick: () => setAll(false) }, "Expand all"),
        h("button.btn.text", { type: "button", "data-tool": "collapse", onclick: () => setAll(true) }, "Collapse all")));
    }
    const rows = [];
    if (all) {
      for (const x of lists()) {
        if (!find && x.archived) continue;
        const its = visible(x, it => find ? matches(it, x) && (filter === "all" || filter === "you" ? inFilter(it) : true) : inFilter(it), true);
        if (!its.length) continue;
        rows.push(h("div.lists-group", h("a", { href: `#/lists/${encodeURIComponent(x.slug)}`, onclick: () => { filter = "open"; find = ""; } }, x.title)),
          ...its.map(v => row(v.it, x, false, v.ctx, true)));
      }
      if (!rows.length) rows.push(h("div.lists-empty", h("p", find ? `Nothing on any list matches "${find}".` : "Nothing on any list waits on you.")));
    } else {
      const flat = filter !== "all" && filter !== "open";
      const its = visible(l, inFilter, flat);
      rows.push(...its.map(v => row(v.it, l, false, v.ctx, flat)));
      if (!its.length) rows.push(h("div.lists-empty", h("p", l.items.length ? "Nothing here with this filter."
        : `Nothing on this list yet. Tell Varys in the chat ("add to the ${l.title} list: …"), or add one below.`)));
    }
    return h("section.lists-main", { "aria-label": all ? "Items" : l.title }, head, fl,
      h("div.lists-items", rows), !all && !l.archived ? addBox(l) : null);
  }

  // ---- the page ----
  function draw(force) {
    if (!main || !here()) return;
    const s = JSON.stringify([data, sel, filter, find, openItem, asking]);
    if (!force && s === sig) return;
    if (!force && climbing()) { sig = s; drawClimb(); return; }
    // a box being typed in keeps its words: don't redraw under it (the next change will)
    const a = document.activeElement;
    if (!force && a && main.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) && a.value) return;
    sig = s;
    const keep = main.querySelector(".lists-search"), q = keep ? keep.value : find;
    const search = h("input.lists-search", { type: "search", placeholder: "Search all lists", "aria-label": "Search all lists", value: q });
    let t = 0;
    search.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => {
      find = search.value.trim(); openItem = null; if (find) filter = "all"; else filter = "open";
      draw(true); const s2 = main.querySelector(".lists-search"); if (s2) { s2.focus(); s2.setSelectionRange(s2.value.length, s2.value.length); } }, 180); });
    const scroller = document.querySelector(".panel"), top = scroller ? scroller.scrollTop : 0, wtop = window.scrollY;
    main.classList.toggle("climbpage", climbing());
    main.replaceChildren(headLine(),
      h("div.lists-intro", h("p", "Running checklists Varys keeps for you, off the board."), search),
      data ? h("div.lists-wrap" + (sel || find || filter === "you" ? ".chosen" : ""), rail(), body()) : h("p.loading", "Reading your lists…"));
    if (scroller) scroller.scrollTop = top;
    window.scrollTo(0, wtop);
  }

  V.page("lists", {
    title: "Lists",
    async render(m, arg) {
      main = m;
      newGoal = false; wantGoal = null;
      if (arg === "you") { filter = "you"; find = ""; }
      else if (arg === "+goal") { newGoal = true; asList = false; find = ""; if (filter === "you") filter = "open"; }
      else if (arg) { const [slug, n] = arg.split("/"); if (n) { wantGoal = parseInt(n, 10); asList = false; find = ""; } arg = slug; sel = arg; if (filter === "you") filter = "open"; }
      else if (filter === "you") filter = "open";
      openItem = null; asking = null;
      draw(true);
      try { await load(); } catch (e) {
        if (here() && main === m) m.replaceChildren(h("div.pagehead", h("h1", "Lists")), h("p.err", `Couldn't read the lists: ${e.message}`));
        return;
      }
      if (newGoal) { const g = lists().find(l => l.goals && !l.archived); sel = g ? g.slug : null; }
      if (arg && arg !== "you" && !newGoal && !lists().some(l => l.slug === arg)) toast("There is no such list.");
      if (here() && main === m) draw(true);
      if (newGoal && climbing() && main === m) climbView().add();
    },
    // a tick on the phone, or Varys adding, shows here: on each state refresh (30 s, or the stream's word) read the lists
    // again; draw only redraws when something changed, and never under words being typed
    async state() {
      if (busy || !data) return;
      try { await load(); draw(false); } catch (e) { /* the next one */ }
    },
  });
})();
