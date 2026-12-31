// page-people.js: the people page of the new interface (#/people). Varys's knowledge base as five tabs: people,
// projects, decisions, docs (GET /api/kb) and lessons (GET and POST /api/lessons), one page of the knowledge base (#/people/page/<slug>, GET /api/kb/page),
// one saved doc (#/people/docs/<slug>, GET /api/docs/<slug>) and one search over all of it (/api/kb/search and
// /api/docs/search). It writes only what the API lets it: Confirm, Forget and Undo on a fact (POST /api/kb/fact) and
// Fetch again on a doc (POST /api/docs/<n>/refresh). Anything else goes through Varys in the chat.
// Builds DOM nodes, never HTML strings: a doc's Markdown is drawn by md.js.
"use strict";
(function () {
  const { h, icon, api, ago, cap, plural, toast } = window.V;

  // a few more Lucide icons (ISC licence)
  Object.assign(window.V.ICONS, {
    psearch: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    pback: '<path d="m15 18-6-6 6-6"/>',
    pdoc: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M16 13H8"/><path d="M16 17H8"/><path d="M10 9H8"/>',
    psheet: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M3 15h18"/><path d="M9 3v18"/><path d="M15 3v18"/>',
    pslides: '<path d="M2 3h20"/><path d="M21 3v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3"/><path d="m7 21 5-5 5 5"/>',
    pcode: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="m10 13-2 2 2 2"/><path d="m14 17 2-2-2-2"/>',
    pusers: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  });

  const TABS = [["people", "People", "person"], ["projects", "Projects", "project"], ["decisions", "Decisions", "decision"], ["docs", "Docs", "doc"], ["lessons", "Lessons", "lesson"]];
  const KIND_TAB = { person: "people", project: "projects", decision: "decisions" };
  const OPEN = ["inbox", "planning", "plan_ready", "ready", "running", "parked", "done_check"];
  // a task that waits on the operator: the only thing on this page that gets the signal
  const WAITS = { plan_ready: "Plan to approve", parked: "Step to approve", done_check: "Done?" };
  const TSTATE = { running: ["Running", "run"], planning: ["Planning", ""], inbox: ["In the inbox", ""], ready: ["Ready to start", ""],
    done: ["Finished", ""], dropped: ["Dropped", ""], failed: ["Failed", "bad"], stuck: ["Stuck", "bad"], blocked: ["Blocked", "bad"] };
  const DOC_GROUPS = [["all", "All"], ["file", "Files"], ["google", "Google"], ["pdf", "PDFs"], ["slack", "Slack"], ["page", "Pages"], ["web", "Web"]];

  let data = null, loadedAt = 0, loading = null;
  let find = "", hits = null, dhits = null, findT = 0, findGen = 0;
  let decFilter = "all", docGroup = "all";
  let gen = 0;  // each render's number: an answer for an older render is dropped
  const people = new Map();  // project slug -> its people's names (from its page), read once per load

  async function load(force) {
    if (!force && data && Date.now() - loadedAt < 20000) return data;
    if (!loading) loading = api("/api/kb").then(d => { data = d; loadedAt = Date.now(); people.clear(); return d; }).finally(() => { loading = null; });
    return loading;
  }

  // ---- small words ----
  const initials = (name) => (name || "?").replace(/[^\p{L}\p{N} ]/gu, " ").trim().split(/\s+/).slice(0, 2).map(w => w[0]).join("").toUpperCase() || "?";
  const first = (name) => (name || "").split(/\s+/)[0] || name;
  function dayWord(ts) {
    if (!ts) return "";
    const d = new Date(ts * 1000), now = new Date();
    const days = Math.round((new Date(now.toDateString()) - new Date(d.toDateString())) / 86400000);
    if (days <= 0) return "Today";
    if (days === 1) return "Yesterday";
    if (days < 7) return d.toLocaleDateString("en-GB", { weekday: "short" });
    return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  }
  const taskTitle = (id) => { const S = window.V.state(); const t = S && (S.tasks || []).find(x => x.id === id); return t ? t.title : ""; };
  const home = (p) => p ? p.replace(/^\/home\/[^/]+\//, "~/").replace(/^\/Users\/[^/]+\//, "~/") : "";

  // a task's state: a .tag when it waits on the operator, else a dot and a word
  function taskState(t) {
    if (WAITS[t.status]) return h("span.tag", WAITS[t.status]);
    const [w, k] = TSTATE[t.status] || [cap(String(t.status || "?").replace(/_/g, " ")), ""];
    return h("span.people-state", h("span.dot" + (k ? "." + k : "")), w);
  }
  // the task a project's row names: one waiting on you, else running, else stuck, else the latest
  function leadTask(tasks) {
    const ts = tasks || [];
    return ts.find(t => WAITS[t.status]) || ts.find(t => t.status === "running") || ts.find(t => TSTATE[t.status] && TSTATE[t.status][1] === "bad")
      || ts.find(t => OPEN.includes(t.status)) || ts[0] || null;
  }
  function projectCount(x) {
    const open = (x.tasks || []).filter(t => OPEN.includes(t.status));
    const running = open.filter(t => t.status === "running").length;
    if (!open.length) return "Nothing open";
    if (running === open.length) return `${running} running`;
    return `${open.length} open ${plural(open.length, "task", "tasks")}`;
  }

  // ---- search: the lists filtered here, and the server's matches in facts and in docs' full text ----
  function matches(x) {
    if (!find) return true;
    if (hits && hits.has(x.slug)) return true;
    const hay = [x.name, x.summary, x.now, x.said, x.text, ...(x.aliases || []), ...(x.projects || [])].join(" ").toLowerCase();
    return find.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w));
  }
  function matchDoc(x) {
    if (dhits) return dhits.some(d => d.id === x.id);
    const hay = [x.title, x.shared_by, x.owner, x.kind_label, x.source, ...(x.about || []).map(a => a.name)].join(" ").toLowerCase();
    return find.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w));
  }

  // marks the search's words in the reader; returns the first mark
  function markIn(root, words) {
    const ws = words.split(/\s+/).filter(w => w.length >= 2).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (!ws.length) return null;
    const rx = new RegExp("(" + ws.join("|") + ")", "gi");
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walk.nextNode()) nodes.push(walk.currentNode);
    let firstMark = null, n = 0;
    for (const t of nodes) {
      const s = t.nodeValue;
      rx.lastIndex = 0;
      if (!rx.test(s)) continue;
      rx.lastIndex = 0;
      const frag = document.createDocumentFragment();
      let i = 0, m;
      while ((m = rx.exec(s)) && n < 500) { frag.append(s.slice(i, m.index)); const mk = h("mark", m[0]); frag.append(mk); firstMark = firstMark || mk; i = m.index + m[0].length; n++; }
      frag.append(s.slice(i));
      t.replaceWith(frag);
    }
    return firstMark;
  }

  // ---- the page's frame: the head, the search, the tabs ----
  function frame(main, cur, body) {
    const c = (data && data.counts) || {};
    const box = h("input.people-find", { type: "search", placeholder: "Search people, projects, docs", "aria-label": "Search what Varys knows",
      value: find, autocomplete: "off" });
    box.addEventListener("input", () => onFind(box.value));
    box.addEventListener("keydown", (e) => { if (e.key === "Escape" && box.value) { box.value = ""; onFind(""); } });
    const count = (kind, key) => find ? (key === "lessons" ? c.lesson || 0 : key === "docs" ? (data.docs || []).filter(matchDoc).length : (data[key] || []).filter(matches).length) : (c[kind] || 0);
    main.replaceChildren(
      h("div.pagehead", h("h1", "People"), h("span.date", data && data.updated_at ? `Updated ${ago(data.updated_at)}` : "")),
      h("div.people-top",
        h("p.people-lede", "Who is who, the projects and what you decided, from Varys's notes."),
        h("label.people-search", icon("psearch"), box)),
      h("nav.people-tabs", { "aria-label": "What to list" }, TABS.map(([key, label, kind]) =>
        h("a.people-tab", { href: key === "people" ? "#/people" : `#/people/${key}`, "data-key": key, "aria-current": cur === key ? "page" : null },
          label, h("span.n", data ? String(count(kind, key)) : "")))),
      body);
    return box;
  }

  function onFind(v) {
    find = v.trim(); hits = null; dhits = null;
    redraw();
    clearTimeout(findT);
    const g = ++findGen, f = find;
    if (f.length < 2) return;
    findT = setTimeout(async () => {
      try {
        const [k, d] = await Promise.all([f.length >= 3 ? api("/api/kb/search?q=" + encodeURIComponent(f)) : null,
          api("/api/docs/search?q=" + encodeURIComponent(f))]);
        if (g !== findGen) return;
        hits = k ? new Set((k.results || []).map(r => r.slug)) : null;
        dhits = d && d.results ? d.results : null;
        redraw();
      } catch (e) { /* the list filter stands */ }
    }, 220);
  }

  // the search keeps its box (and the caret) and redraws only the page's body
  let redraw = () => {};

  // ---- the lists ----
  function personRow(x, sel) {
    return h("a.people-row", { href: `#/people/page/${encodeURIComponent(x.slug)}`, "aria-current": x.slug === sel ? "true" : null, "data-slug": x.slug },
      h("span.people-av", { "aria-hidden": "true" }, initials(x.name)),
      h("span.people-who", h("span.nm", x.name), x.summary || x.now ? h("span.sm", x.summary || x.now) : null),
      h("span.when", dayWord(x.last_at)),
      x.stale ? h("span.people-stale", { title: "A fact older than 30 days that you never confirmed" }, "stale?") : null);
  }

  function projectRow(x) {
    const t = leadTask(x.tasks);
    const ppl = people.get(x.slug);
    const title = t ? taskTitle(t.id) : "";
    return h("a.people-proj", { href: `#/people/page/${encodeURIComponent(x.slug)}`, "data-slug": x.slug },
      h("span.top", h("span.nm", x.name), h("span.cnt", projectCount(x))),
      x.summary || x.now ? h("span.sm", x.summary || x.now) : null,
      h("span.foot",
        h("span.ppl", ppl && ppl.length ? [icon("pusers"), h("span", ppl.join(", "))] : null),
        t ? h("span.task", { title: title ? `#${t.id} ${title}` : null }, h("span.id", `#${t.id}`), taskState(t)) : null));
  }

  function decisionRow(x) {
    const tasks = x.tasks || [];
    return h("a.people-dec", { href: `#/people/page/${encodeURIComponent(x.slug)}`, "data-slug": x.slug },
      h("span.day", x.at ? dayWord(x.at) : x.day || ""),
      h("span.what", h("span.nm", x.name),
        x.quote ? h("span.sm", `“${x.quote}”`) : x.text && x.text !== x.name ? h("span.sm", x.text) : null),
      h("span.by", h("span", x.recorded && x.recorded !== "the operator" ? `You, recorded by ${x.recorded}` : "You"),
        tasks.length ? h("span.ids", tasks.slice(0, 3).map(t => `#${t.id}`).join(" ")) : null));
  }

  const DOC_ICON = { "google-sheet": "psheet", csv: "psheet", "google-slides": "pslides" };
  function docIcon(x) {
    if (DOC_ICON[x.kind]) return icon(DOC_ICON[x.kind]);
    if (/\.(sql|py|js|ts|sh|json|ya?ml)$/i.test(x.rel || x.path || x.source || "")) return icon("pcode");
    return icon("pdoc");
  }
  function docWhere(x) {
    if (x.group === "file" || x.group === "pdf") return home(x.source && !/^https?:/.test(x.source) ? x.source : x.path);
    return x.kind_label || "";
  }
  function docRead(x) {
    if (x.status === "waiting") return h("span.people-state", h("span.dot"), "Fetching");
    if (x.status === "failed") return h("span.people-state", { title: x.why || null }, h("span.dot.bad"), "Couldn't fetch");
    return dayWord(x.saved_at || x.at);
  }
  function docRow(x) {
    const hit = dhits && dhits.find(d => d.id === x.id);
    return h("a.people-docrow", { href: `#/people/docs/${encodeURIComponent(x.slug)}`, "data-doc": String(x.id) },
      h("span.doc", docIcon(x), h("span.dt", h("span.nm", x.title),
        hit && hit.snippet ? h("span.snip", hit.section ? `§${hit.section}: ` : "", `“${hit.snippet}”`) : null)),
      h("span.proj", (x.about || []).map(a => a.name).join(", ")),
      h("span.where", { title: docWhere(x) }, docWhere(x)),
      h("span.read", docRead(x)));
  }

  const empty = (text) => h("p.people-empty", text);

  function peopleList(sel) {
    const items = (data.people || []).filter(matches);
    return h("div.people-list", { role: "list" }, items.length ? items.map(x => personRow(x, sel))
      : empty(find ? "Nobody matches." : "No one yet. Tell Varys in the chat (\"remember that …\"), or wait for the sessions to add what they learn."));
  }

  function projectsBody() {
    const items = (data.projects || []).filter(matches);
    if (!items.length) return empty(find ? "No project matches." : "No projects yet. Varys adds one when a task names it, or tell Varys in the chat.");
    const grid = h("div.people-grid", items.map(projectRow));
    // each project's people come from its page: read them once per load, a few at a time
    const want = items.filter(x => !people.has(x.slug)).slice(0, 30);
    if (want.length) {
      const g = gen;
      Promise.all(want.map(x => api(`/api/kb/page/${encodeURIComponent(x.slug)}`).then(v => {
        people.set(x.slug, (v.related || []).filter(r => r.kind === "person").slice(0, 3).map(r => first(r.name)));
      }).catch(() => people.set(x.slug, [])))).then(() => { if (g === gen && grid.isConnected) grid.replaceChildren(...items.map(projectRow)); });
    }
    return grid;
  }

  function decisionsBody() {
    const all = (data.decisions || []).filter(matches);
    const projs = [...new Set(all.flatMap(x => x.projects || []))];
    if (decFilter !== "all" && !projs.includes(decFilter)) decFilter = "all";
    const items = all.filter(x => decFilter === "all" || (x.projects || []).includes(decFilter));
    const chip = (key, label) => h("button.people-chip", { type: "button", "aria-pressed": String(decFilter === key),
      onclick: () => { decFilter = key; redraw(); } }, label);
    return h("div.people-decs",
      projs.length ? h("div.people-chips", { role: "group", "aria-label": "Decisions by project" }, chip("all", "All"), projs.map(p => chip(p, p))) : null,
      items.length ? h("div.people-list", items.map(decisionRow))
        : empty(find ? "No decision matches." : "No decisions logged yet. The queue logs your approvals, changes and drops by itself."),
      h("p.people-note", "Varys reads this log before planning. To change or remove a decision, tell Varys in the chat."));
  }

  function docsBody() {
    const all = data.docs || [];
    const base = find ? all.filter(matchDoc) : all;
    const n = (g) => (g === "all" ? base : base.filter(x => x.group === g)).length;
    if (docGroup !== "all" && !n(docGroup)) docGroup = "all";
    const items = base.filter(x => docGroup === "all" || x.group === docGroup);
    const groups = DOC_GROUPS.filter(([g]) => g === "all" || n(g));
    return h("div.people-docs",
      groups.length > 2 ? h("div.people-chips", { role: "group", "aria-label": "Docs by source" }, groups.map(([g, label]) =>
        h("button.people-chip", { type: "button", "aria-pressed": String(docGroup === g), onclick: () => { docGroup = g; redraw(); } }, label, h("span.n", String(n(g)))))) : null,
      items.length ? h("div.people-table", { role: "table", "aria-label": "Docs" },
        h("div.people-th", { role: "row" }, ["Document", "Project", "Where", "Read by Varys"].map(t => h("span", { role: "columnheader" }, t))),
        items.map(docRow))
        : empty(find ? "No doc matches." : all.length ? "None of that kind."
          : "No docs yet. Paste a link or a file in the chat and say \"save this\": Varys files it, and the back office fetches what needs your Drive or Slack."));
  }

  // ---- lessons: what came back, what it was, and what later tasks are told (GET and POST /api/lessons) ----
  let after = 0;
  async function lessonsBody(body) {
    const g = gen;
    if (!body.querySelector(".lessons")) body.replaceChildren(h("p.loading", "Reading the lessons…"));
    let v;
    try { v = await api("/api/lessons" + (after ? `?after=${after}` : "")); }
    catch (e) { if (g === gen) body.replaceChildren(h("p.err", { role: "alert" }, `Couldn't read the lessons: ${e.message}`)); return; }
    if (g !== gen) return;
    const again = () => { loadedAt = 0; if (g === gen) return lessonsBody(body); };
    // one tap: the buttons rest while it runs, an error stays beside them
    const send = async (box, msg, then) => {
      const err = box.querySelector(".err");
      box.querySelectorAll("button, textarea").forEach(b => (b.disabled = true)); if (err) err.textContent = "";
      try { const r = await api("/api/lessons", msg); toast(r.out || "Done."); if (then) then(); await again(); }
      catch (e) { box.querySelectorAll("button, textarea").forEach(b => (b.disabled = false)); if (err) err.textContent = e.message; }
    };
    const words = { draft: ["Keep", "Drop"], locks: ["Use it", "No"], wide: ["Use it", "Only its project"], retire: ["Set aside", "Keep it"], back: ["Use it again", "Leave it"] };
    const lessonRow = (x) => {
      const row = h("div.people-fact.lesson", { "data-lesson": String(x.id) });
      const act = (action, label, cls) => h("button.btn" + (cls || ""), { type: "button", onclick: () => send(row, { action, id: x.id }) }, label);
      const text = h("span.ft", { dir: "auto" }, x.text);
      const edit = h("button.btn.text", { type: "button", onclick: () => {
        const ta = h("textarea.lesson-edit", { rows: 2, maxlength: 200, "aria-label": "The lesson" }); ta.value = x.text;
        text.replaceWith(h("div.lesson-form", ta, h("div.actions", h("button.btn", { type: "button", onclick: () => send(row, { action: "edit", id: x.id, text: ta.value }) }, "Save"),
          h("button.btn.text", { type: "button", onclick: again }, "Cancel"))));
        edit.remove(); ta.focus();
      } }, "Edit");
      const [y, n] = words[x.ask] || [];
      row.append(h("div.tx", text,
        h("span.fm", `${cap(x.state)}, for ${x.where}, told to ${x.for}`, x.task ? [", from ", h("a", { href: `#/task/${x.task}` }, `#${x.task}`)] : null,
          x.used ? `, in ${x.used} ${plural(x.used, "brief", "briefs")}` : "", x.again ? `, made again ${x.again} ${plural(x.again, "time", "times")}` : ""),
        x.why ? h("span.fm.people-mark", cap(x.why)) : null, x.ask && x.ask !== "draft" ? h("span.fm.people-mark", cap(x.question)) : null),
        h("div.actions", x.ask ? [act("yes", y), act("no", n, ".text")] : x.live ? act("undo", "Undo", ".text") : null, x.ask || x.live ? edit : null), h("p.err", { role: "alert" }));
      return row;
    };
    const pointRow = (p) => {
      const row = h("div.lesson-point", { "data-point": String(p.id) });
      row.append(...[h("p.lesson-what", { dir: "auto" }, p.what),
        h("div.people-chips", { role: "group", "aria-label": "What it was" }, v.labels.map(l => h("button.people-chip", { type: "button", "aria-pressed": String(p.label === l),
          onclick: () => { if (p.label !== l) send(row, { action: "label", id: p.id, text: l }); } }, cap(l)))),
        p.lesson ? h("div.people-facts", lessonRow(p.lesson)) : p.writing ? h("p.people-note", "Its lesson is written in the background.") : null, h("p.err", { role: "alert" })].filter(Boolean));
      return row;
    };
    const sentBack = (s) => [h("p.lesson-head", h("a", { href: `#/task/${s.task}` }, `#${s.task} ${s.title}`), h("span.people-note", ` ${dayWord(s.at)}, sent back by ${s.who === "operator" ? "you" : s.who === "godfather" ? "Varys, for you" : "the back office"}`)),
      h("blockquote.people-said.lesson-said", { dir: "auto" }, s.text), s.points.length ? s.points.map(pointRow) : h("p.people-note", "Varys couldn't label this one. Tell Varys in the chat what it was.")];
    const out = [];
    if (!v.on) out.push(h("p.people-note", "Learning from mistakes is off (Settings, Queue)."));
    if (v.look.left) {
      const s = v.look.next, box = h("section.sec.people-sec.lesson-look");
      box.append(h("div.sechead", h("h2", "Was this a mistake?"), h("span.n", `${v.look.total - v.look.left} of ${v.look.total} looked at`)));
      if (s) box.append(...sentBack(s).flat(), h("div.actions", s.points.length ? h("button.btn.primary", { type: "button", onclick: () => send(box, { action: "looked", id: s.id }, () => { after = s.id; }) }, "The labels are right") : null,
        v.look.left > 1 ? h("button.btn.text", { type: "button", onclick: () => { after = s.id; again(); } }, "Later") : null), h("p.err", { role: "alert" }));
      else box.append(h("p.people-note", "The rest are being labelled."));
      out.push(box);
    } else if (!v.passed && v.look.total) out.push(h("p.people-note", v.score.points < v.score.least ? `Lessons wait for your yes until ${v.score.least} points are labelled (${v.score.points} so far).`
      : `The labels agreed with yours on ${v.score.pct}% (${v.score.held_pct}% on the third held out). ${v.score.need}% is needed before lessons go live by themselves, so each one waits for your yes.`));
    const drafts = v.look.next ? new Set(v.look.next.points.map(p => p.lesson && p.lesson.id)) : new Set();
    const list = (title, xs, note) => xs.length ? sec(title, xs.length, [note ? h("p.people-note", note) : null, h("div.people-facts", xs.map(lessonRow))]) : null;
    out.push(list("Waiting for your yes", v.waiting.filter(x => !drafts.has(x.id) && matchLesson(x))), list("In use", v.live.filter(matchLesson), "Advice in the briefs of the tasks each one fits. Never an approval of anything."));
    if (!v.waiting.length && !v.live.length && !v.look.total) out.push(empty("Nothing yet. When you send finished work back because something was wrong, the lesson shows here."));
    const r = v.rate, say = (d) => d.tasks ? `${d.mistakes} of ${d.tasks} finished tasks (${d.pct}%)` : "no finished tasks yet";
    if (r.before.tasks) out.push(sec("Is it working?", null, h("dl.people-dl", h("dt", "Came back for a mistake, before"), h("dd", say(r.before)), r.since ? [h("dt", "Since lessons went live"),
      h("dd", say(r.after) + (r.after.tasks < r.enough ? `. It says something from ${r.enough} on` : ". A trend, not proof")), h("dt", "Made again by someone who had the lesson"), h("dd", `${r.repeated_told}. The aim is 0`)] : null)));
    const fold = (title, n, kids) => n ? h("details.lesson-fold", h("summary", `${title} (${n})`), kids) : null;
    out.push(fold("Set aside or undone", v.aside.length, h("div.people-facts", v.aside.map(lessonRow))), fold("Sent back before", v.back.length, v.back.map(s => h("div.lesson-look", sentBack(s)))));
    body.replaceChildren(h("div.lessons", out.filter(Boolean)));
  }
  const matchLesson = (x) => !find || find.toLowerCase().split(/\s+/).filter(Boolean).every(w => `${x.text} ${x.fits} ${x.where}`.toLowerCase().includes(w));

  // ---- one page of the knowledge base ----
  function factRow(f, again) {
    const src = f.source || {};
    const from = [src.label ? (src.url ? h("a", { href: src.url, target: "_blank", rel: "noopener noreferrer" }, src.label) : src.label) : null,
      f.task && src.kind !== "task" ? h("a", { href: `#/task/${f.task}` }, `#${f.task}`) : null].filter(Boolean);
    const err = h("p.err", { role: "alert" });
    const row = h("div.people-fact", { "data-fact": String(f.id) });
    const set = async (action, btn) => {
      row.querySelectorAll("button").forEach(b => (b.disabled = true)); err.textContent = "";
      try {
        const j = await api("/api/kb/fact", { action, id: f.id });
        loadedAt = 0;  // the lists' counts and "stale?" may change: read them again on the next visit
        if (action === "forget") {
          row.replaceChildren(h("div.tx", h("span.ft.gone", f.text), h("span.fm", "Forgotten: Varys and the sessions won't see it.")),
            h("div.actions", h("button.btn.text", { type: "button", onclick: (e) => set("unforget", e.currentTarget) }, "Undo")), err);
          row.classList.add("gone");
          toast(j.out || "Forgotten.");
        } else { toast(j.out || "Done."); again(); }
      } catch (e) {
        row.querySelectorAll("button").forEach(b => (b.disabled = false));
        err.textContent = e.message;
      }
    };
    const right = [];
    if (f.confirmed) right.push(h("span.people-state", h("span.dot"), "You confirmed"));
    else {
      if (f.stale) right.push(h("span.people-stale", { title: "Older than 30 days and never confirmed" }, "stale?"));
      if (f.unconfirmed || f.stale) right.push(h("button.btn", { type: "button", onclick: (e) => set("confirm", e.currentTarget) }, "Confirm"));
    }
    right.push(h("button.btn.text", { type: "button", title: "Hide it from this page, Varys and the sessions", onclick: (e) => set("forget", e.currentTarget) }, "Forget"));
    row.append(
      h("div.tx", h("span.ft", { dir: "auto" }, V.mdInline(f.text)),
        f.said ? h("span.said", { dir: "auto" }, `“${f.said}”, you said`) : null,
        (f.marks || []).map(m => h("span.fm.people-mark", { dir: "auto" }, m.charAt(0).toUpperCase() + m.slice(1))),
        h("span.fm", from.length ? [/^from /i.test(src.label || "") ? "" : "from ", ...from.flatMap((x, i) => i ? [", ", x] : [x]), `, ${f.day}`] : f.day,
          f.by && f.by !== "the operator" ? ` · by ${f.by}` : "")),
      h("div.actions", right), err);
    return row;
  }

  function taskLine(t) {
    return h("a.line.people-task", { href: `#/task/${t.id}` }, h("span.mark"), h("span.id", `#${t.id}`),
      h("span.t", h("span.tt", t.title || taskTitle(t.id) || "Untitled")), h("span.when", taskState(t)));
  }

  function sec(title, n, kids) {
    return h("section.sec.people-sec", h("div.sechead", h("h2", title), n != null ? h("span.n", String(n)) : null), kids);
  }

  function pageView(v, again) {
    const out = [];
    const aka = (v.aliases || []).length ? ` Also called ${v.aliases.map(a => `“${a}”`).join(", ")}.` : "";
    if (v.kind === "decision") {
      out.push(h("div.people-ph", h("div.who", h("h2", v.name),
        h("p.sm", `You decided this, ${v.day}` + (v.recorded && v.recorded !== "the operator" ? `. Recorded by ${v.recorded}.` : ".")))));
      if (v.said) out.push(h("blockquote.people-said", { dir: "auto" }, `“${v.said}”`));
      if (v.text && v.text !== v.name) out.push(sec("As recorded", null, V.md(v.text, { cls: "people-text", breaks: true, refs: true })));
    } else {
      out.push(h("div.people-ph", h("span.people-av.big", { "aria-hidden": "true" }, initials(v.name)),
        h("div.who", h("h2", v.name), h("p.sm", (v.summary ? v.summary.replace(/([^.!?])$/, "$1.") : v.kind === "person" ? "A person." : "A project.") + aka))));
      if (v.now) out.push(h("p.people-now", h("span.k", v.kind === "project" ? "State" : "Now"), h("span", V.mdInline(v.now.line)), h("span.fm", `${v.now.by}, ${v.now.day}`)));
      out.push(sec("What Varys knows", v.facts.length || null, h("div.people-facts",
        v.facts.length ? v.facts.map(f => factRow(f, again)) : empty("Nothing yet. Sessions add what they learn, or tell Varys in the chat."),
        v.replaced ? h("p.people-note", `${v.replaced} ${plural(v.replaced, "fact", "facts")} replaced by a newer one, hidden. To bring one back, tell Varys.`) : null,
        v.forgotten ? h("p.people-note", `${v.forgotten} forgotten ${plural(v.forgotten, "fact is", "facts are")} hidden.`) : null)));
    }
    const tasks = v.tasks || [];
    if (tasks.length) out.push(sec(v.kind === "person" ? `Tasks with ${first(v.name)}` : "Tasks", tasks.length, h("div.list", tasks.slice(0, 20).map(taskLine))));
    const rel = (v.related || []);
    const relSec = (kind, title) => {
      const rs = rel.filter(r => r.kind === kind);
      return rs.length ? sec(title, rs.length, h("div.people-links", rs.map(r =>
        h("a.btn", { href: `#/people/page/${encodeURIComponent(r.slug)}`, title: r.summary || null }, r.name)))) : null;
    };
    out.push(relSec("project", "Projects"), relSec("person", "People"));
    if ((v.docs || []).length) out.push(sec("Docs", v.docs.length, h("div.people-links", v.docs.slice(0, 16).map(d =>
      h("a.btn", { href: `#/people/docs/${encodeURIComponent(d.slug)}`, title: [d.kind_label, d.shared_by ? `shared by ${d.shared_by}` : ""].filter(Boolean).join(", ") },
        d.title + (d.status === "waiting" ? " (fetching)" : d.status === "failed" ? " (not fetched)" : ""))))));
    if ((v.decisions || []).length) out.push(sec("Decisions", v.decisions.length, h("div.people-list", v.decisions.slice(0, 12).map(d => decisionRow({ ...d, tasks: (d.tasks || []).map(id => ({ id })) })))));
    const details = [["First seen", v.first_seen], ...Object.entries(v.fields || {}).filter(([k]) => !["verb", "task", "merged_into", "event"].includes(k))]
      .filter(([, x]) => x != null && x !== "");
    if (v.kind !== "decision" && details.length) out.push(sec("Details", null, h("dl.people-dl", details.map(([k, x]) =>
      [h("dt", cap(k.replace(/_/g, " "))), h("dd", typeof x === "object" ? JSON.stringify(x) : String(x))]))));
    return out.filter(Boolean);
  }

  // ---- one doc ----
  function docView(v, main, g) {
    const meta = [v.kind_label, v.owner ? `owner ${v.owner}` : "", v.shared_by ? `shared by ${v.shared_by}` : "", v.shared_day ? `shared ${v.shared_day}` : "",
      v.edited_day ? `edited ${v.edited_day}` : ""].filter(Boolean).join(", ");
    const err = h("p.err", { role: "alert" });
    const fetchBtn = h("button.btn", { type: "button", title: "Fetch the original again (the last copy is kept)" }, "Fetch again");
    fetchBtn.addEventListener("click", async () => {
      fetchBtn.disabled = true; err.textContent = "";
      try {
        const j = await api(`/api/docs/${v.id}/refresh`, {});
        toast(j.out || "Fetched.");
        loadedAt = 0;
        if (g === gen) show(main, `docs/${v.slug}`);
      } catch (e) { fetchBtn.disabled = false; err.textContent = e.message; }
    });
    const copy = () => {
      const done = () => toast(`Copied ${home(v.path)}`);
      try { navigator.clipboard.writeText(v.path).then(done, () => toast(v.path)); } catch (e) { toast(v.path); }
    };
    const out = [h("div.people-ph", h("span.people-av.big.doc", { "aria-hidden": "true" }, docIcon(v)),
      h("div.who", h("h2", { dir: "auto" }, v.title), h("p.sm", meta)),
      h("div.actions", v.url ? h("a.btn", { href: v.url, target: "_blank", rel: "noopener noreferrer" }, "Open the original") : null,
        v.status !== "waiting" && v.source ? fetchBtn : null,
        v.path ? h("button.btn.text", { type: "button", onclick: copy }, "Copy path") : null)), err];
    if (v.status === "waiting") out.push(h("p.people-now", h("span.k", "Fetching"), h("span", "The back office is reading it with your account. It shows here once it's in.")));
    else if (v.status === "failed") out.push(h("div.banner", h("span.dot.bad"), h("span.grow", h("b", "Not fetched. "), v.why || "",
      " Download it and drop it in the chat, or ask Varys to try again.")));
    else out.push(h("p.people-strip",
      h("span", h("b", `Saved ${v.saved_day || ""}`), v.saved_by ? ` by ${v.saved_by}` : ""),
      h("span", h("b", `${(v.words || 0).toLocaleString()} words`), [v.pages ? ` ${v.pages} pages` : "", v.sections ? ` ${v.sections} sections` : ""].join(",").replace(/^,|,$/g, ""))));
    const about = v.about || [], tasks = v.tasks || [];
    if (about.length || tasks.length || v.path) out.push(h("div.people-links",
      about.map(a => h("a.btn", { href: `#/people/page/${encodeURIComponent(a.slug)}` }, a.name)),
      tasks.map(t => h("a.btn", { href: `#/task/${t}` }, `#${t}`)),
      v.path ? h("span.people-path", home(v.path)) : null));
    let text = null;
    if (v.text) {
      let body = String(v.text).replace(/^\s*<!--[\s\S]*?-->\s*$/gm, "");
      const t1 = body.match(/^\s*#\s+(.+)\n/);  // its own title line repeats the heading above
      if (t1 && t1[1].trim() === v.title) body = body.slice(t1[0].length);
      text = V.md(body, { cls: "people-md" });
      out.push(text);
    }
    return { out, text };
  }

  // ---- routes: #/people, #/people/<tab>, #/people/page/<slug>, #/people/docs/<slug> ----
  async function show(main, arg) {
    const g = ++gen;
    const a = arg || "people";
    let mode = "tab", tab = "people", key = null;
    if (a.startsWith("page/")) { mode = "page"; key = a.slice(5); }
    else if (a.startsWith("docs/")) { mode = "doc"; tab = "docs"; key = a.slice(5); }
    else if (TABS.some(t => t[0] === a)) tab = a;
    if (!data) main.replaceChildren(h("p.loading", "Reading what Varys knows…"));
    try { await load(); }
    catch (e) {
      if (g !== gen) return;
      main.replaceChildren(h("div.pagehead", h("h1", "People")), h("p.err", { role: "alert" }, `Couldn't read the knowledge base: ${e.message}`),
        h("div", h("button.btn", { type: "button", onclick: () => show(main, arg) }, "Try again")));
      return;
    }
    if (g !== gen) return;

    // a page's tab is its kind's: known from the lists, so the frame draws at once
    if (mode === "page") {
      const k = ["people", "projects", "decisions"].find(t => (data[t] || []).some(x => x.slug === key));
      tab = k || "people";
    }
    const body = h("div.people-body");
    frame(main, tab, body);
    const fill = () => main.querySelectorAll(".people-tab").forEach((t) => {
      const [key, , kind] = TABS.find(x => x[0] === t.dataset.key);
      t.querySelector(".n").textContent = String(!find || key === "lessons" ? (data.counts || {})[kind] || 0
        : key === "docs" ? (data.docs || []).filter(matchDoc).length : (data[key] || []).filter(matches).length);
    });
    redraw = () => {
      if (g !== gen || !data) return;
      fill();
      if (mode === "tab") drawTab(body, tab);
      else if (mode === "page" && tab === "people") {  // a person keeps the list beside them
        const list = body.querySelector(".people-split > .people-list");
        if (list) list.replaceWith(peopleList(key));
      } else if (find) { mode = "tab"; drawTab(body, tab); }  // searching from a page or doc goes back to the list
    };

    if (mode === "tab") { drawTab(body, tab); return; }
    if (mode === "doc") {
      body.append(h("p.loading", "Opening the doc…"));
      let v;
      try { v = await api(`/api/docs/${encodeURIComponent(key)}`); }
      catch (e) { if (g === gen) body.replaceChildren(back("docs"), h("p.err", { role: "alert" }, `Couldn't read that doc: ${e.message}`)); return; }
      if (g !== gen) return;
      const { out, text } = docView(v, main, g);
      body.replaceChildren(h("article.people-detail.people-reader", back("docs"), out));
      if (text && find) { const m = markIn(text, find); if (m) m.scrollIntoView({ block: "center" }); }
      return;
    }
    // a page
    const detail = h("article.people-detail", h("p.loading", "Opening…"));
    if (tab === "people") body.append(h("div.people-split", peopleList(key), detail));
    else body.append(detail);
    await openPage(detail, key, tab, g);
  }

  function back(tab) {
    const label = TABS.find(t => t[0] === tab)[1];
    return h("a.people-back", { href: tab === "people" ? "#/people" : `#/people/${tab}` }, icon("pback"), label);
  }

  async function openPage(detail, slug, tab, g) {
    let v;
    try { v = await api(`/api/kb/page/${encodeURIComponent(slug)}`); }
    catch (e) { if (g === gen) detail.replaceChildren(back(tab), h("p.err", { role: "alert" }, `Couldn't read that page: ${e.message}`)); return; }
    if (g !== gen) return;
    const again = () => openPage(detail, slug, tab, g);
    const realTab = KIND_TAB[v.kind] || tab;
    detail.replaceChildren(back(realTab), ...pageView(v, again));
  }

  function drawTab(body, tab) {
    if (tab === "people") {
      const items = (data.people || []).filter(matches);
      const had = body.querySelector(".people-split.listing");
      if (had && items[0] && had.dataset.first === items[0].slug) { had.querySelector(".people-list").replaceWith(peopleList(items[0].slug)); return; }
      const detail = h("article.people-detail.people-first");
      body.replaceChildren(h("div.people-split.listing", { "data-first": items[0] ? items[0].slug : "" }, peopleList(items[0] && items[0].slug), detail));
      // the desk shows the first person beside the list (the phone shows the list alone)
      if (items[0]) { detail.append(h("p.loading", "Opening…")); openPage(detail, items[0].slug, "people", gen); }
      else detail.append(empty(find ? "" : "Pick someone to see what Varys knows about them."));
    } else if (tab === "projects") body.replaceChildren(projectsBody());
    else if (tab === "decisions") body.replaceChildren(decisionsBody());
    else if (tab === "lessons") lessonsBody(body);
    else body.replaceChildren(docsBody());
  }

  window.V.page("people", {
    title: "People",
    render(main, arg) {
      clearTimeout(findT);
      show(main, arg);
    },
  });
})();
