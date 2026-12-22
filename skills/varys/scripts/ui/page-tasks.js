// page-tasks.js: the tasks page of the new interface, two routes in one file.
//   #/tasks          every task in /api/state, grouped by state (needs you, running, stuck, queued, finished), with
//                    filter chips and a search box; one line per task, each a link to its page.
//   #/task/<id>[/<tab>]  one task (GET /api/task/<id>): Overview (the decision waiting, the plan, its steps, timeline),
//                    Session log (GET /api/task/<id>/chat, re-read every 3 s while it runs), Report, Files (its pages,
//                    served from /pages/<id>/<name>/<file>). Decisions go through POST /api/act as the docket's do;
//                    the box under the page goes to Varys, tagged with the task (POST /api/task/<id>/say).
// Builds DOM nodes only, never HTML strings from data.
"use strict";
(function () {
  const V = window.V;
  if (!V) return;
  const { h, icon, api } = V;

  // Lucide icons (ISC licence), prefixed so they don't meet another page's
  Object.assign(V.ICONS, {
    tsearch: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    tright: '<path d="m9 18 6-6-6-6"/>',
    tleft: '<path d="m15 18-6-6 6-6"/>',
    tup: '<path d="m18 15-6-6-6 6"/>',
    tdown: '<path d="m6 9 6 6 6-6"/>',
    tfile: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 13H8"/><path d="M16 17H8"/><path d="M16 13h-2"/>',
    tterm: '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>',
    tedit: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/>',
    tlink: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    tplus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
    ttool: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
    tglobe: '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
    tarrow: '<path d="M12 5v14"/><path d="m19 12-7 7-7-7"/>',
    tcheck: '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
  });

  // ---- small helpers ----
  const asDate = (x) => (typeof x === "number" ? new Date(x * 1000) : new Date(x));
  const sameDay = (a, b) => a.toDateString() === b.toDateString();
  const hm = (x) => { if (!x) return ""; const d = asDate(x); return isNaN(d) ? "" : d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }); };
  const dayWord = (x) => {
    const d = asDate(x), now = new Date(), y = new Date(); y.setDate(now.getDate() - 1);
    if (sameDay(d, now)) return "today";
    if (sameDay(d, y)) return "yesterday";
    return d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
  };
  // a time on a line: 08:14 today, else the day
  const when = (x) => { if (!x) return ""; const d = asDate(x); return sameDay(d, new Date()) ? hm(x) : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }); };
  const at = (x) => { if (!x) return ""; const w = dayWord(x); return w === "today" ? `at ${hm(x)}` : `${w} at ${hm(x)}`; };
  const firstLine = (s) => String(s || "").split("\n").map(x => x.replace(/^#+\s*/, "").trim()).find(Boolean) || "";
  const byNewest = (a, b) => (b.updated_at || 0) - (a.updated_at || 0);

  // ---- a little Markdown, as DOM: headings, lists, code, quotes, paragraphs; links and `code` inline ----
  const INLINE = /(`[^`\n]+`)|\*\*([^*\n]+)\*\*|\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;
  function inline(text) {
    const out = []; let last = 0, m;
    INLINE.lastIndex = 0;
    while ((m = INLINE.exec(text))) {
      if (m.index > last) out.push(text.slice(last, m.index));
      if (m[1]) out.push(h("code", m[1].slice(1, -1)));
      else if (m[2]) out.push(h("b", m[2]));
      else if (m[3]) out.push(h("a", { href: m[4], target: "_blank", rel: "noopener" }, m[3]));
      else out.push(h("a", { href: m[5], target: "_blank", rel: "noopener" }, m[5]));
      last = INLINE.lastIndex;
    }
    if (last < text.length) out.push(text.slice(last));
    return out;
  }
  function md(text, cls) {
    const box = h("div.tasks-md" + (cls ? "." + cls : ""));
    const lines = String(text || "").replace(/\r/g, "").split("\n");
    let para = [], list = null, listKind = "";
    const flush = () => {
      if (para.length) { box.append(h("p", inline(para.join(" ")))); para = []; }
      list = null; listKind = "";
    };
    for (let i = 0; i < lines.length; i++) {
      const ln = lines[i];
      if (/^\s*```/.test(ln)) {
        flush();
        const code = [];
        for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) code.push(lines[i]);
        box.append(h("pre", h("code", code.join("\n"))));
        continue;
      }
      let m;
      if (!ln.trim()) { flush(); continue; }
      if ((m = ln.match(/^(#{1,6})\s+(.*)$/))) { flush(); box.append(h(m[1].length <= 1 ? "h3" : "h4", inline(m[2]))); continue; }
      if ((m = ln.match(/^\s*>\s?(.*)$/))) { flush(); box.append(h("blockquote", inline(m[1]))); continue; }
      if ((m = ln.match(/^\s*[-*+]\s+(.*)$/)) || (m = ln.match(/^\s*\d+[.)]\s+(.*)$/))) {
        const kind = /^\s*\d/.test(ln) ? "ol" : "ul";
        if (para.length) { box.append(h("p", inline(para.join(" ")))); para = []; }
        if (!list || listKind !== kind) { list = h(kind); listKind = kind; box.append(list); }
        list.append(h("li", inline(m[1])));
        continue;
      }
      if (list && /^\s{2,}\S/.test(ln)) { list.lastChild.append(" ", ...inline(ln.trim())); continue; }
      list = null; listKind = "";
      para.push(ln.trim());
    }
    flush();
    return box;
  }

  // ---- what state a task is in, for the list and the page ----
  const NEEDS = ["plan_ready", "parked", "done_check"];
  const RUNNING = ["running", "planning"];
  const QUEUED = ["inbox", "ready", "queued", "approved"];
  const FINISHED = ["done", "dropped"];
  const STUCK = ["failed", "stuck", "blocked"];
  function rowFor(S, id) { return S && S.needs_view ? S.needs_view.rows.find(r => r.task === id) : null; }
  function deadAccount(S, t) {
    const name = t.session_account || t.account;
    if (!S || !name) return null;
    const a = (S.accounts || []).find(x => x.name === name);
    return a && a.credential && a.credential.dead ? a : null;
  }
  function groupOf(S, t) {
    if (rowFor(S, t.id)) return "needs";
    if (STUCK.includes(t.status)) return "stuck";
    if ((RUNNING.includes(t.status) || t.status === "ready") && deadAccount(S, t)) return "stuck";
    if (RUNNING.includes(t.status)) return "running";
    if (FINISHED.includes(t.status)) return "finished";
    if (NEEDS.includes(t.status)) return "needs";
    return "queued";
  }
  // a row's question without the kind it repeats ("Done? …" under a Done? tag)
  const askOf = (r) => String(r.ask || "").replace(/^Done\?\s*/, "");
  const kindLabel = (r) => (r.status === "plan_ready" ? V.KIND.plan : r.status === "done_check" ? V.KIND.done : V.KIND[r.kind] || "Step to approve");
  // the state chip: [dot class, label]; a decision is a .tag instead
  function stateOf(S, t) {
    const g = groupOf(S, t);
    if (g === "stuck") { const a = deadAccount(S, t); return ["bad", a ? "Waits for a login" : V.cap(t.status)]; }
    if (g === "running") return ["run", t.status === "planning" ? "Planning" : "Running"];
    if (g === "finished") return ["", t.status === "dropped" ? "Dropped" : "Finished"];
    if (g === "needs") return ["you", (rowFor(S, t.id) && kindLabel(rowFor(S, t.id))) || "Waits for you"];
    if (t.held) return ["", "On hold"];
    if (t.status === "inbox") return ["", t.hands === "mine" ? "Yours" : "New"];
    return ["", "Queued"];
  }
  function chip(S, t) {
    const [k, label] = stateOf(S, t);
    if (k === "you") return h("span.tag", label);
    return h("span.tasks-state" + (k ? "." + k : ""), h("span.dot" + (k ? "." + k : "")), label);
  }
  // the words beside the state: what it is doing, asking or waiting for
  function detailOf(S, t) {
    const r = rowFor(S, t.id);
    if (r) return askOf(r) || (r.card && r.card.why) || "";
    const g = groupOf(S, t);
    if (g === "stuck") { const a = deadAccount(S, t); return a ? `account ${a.name} is signed out` : t.park_reason || ""; }
    if (g === "running") return t.progress || (t.status === "planning" ? "writing the plan" : "");
    if (g === "finished") return t.progress || "";
    return t.hold || t.sched_why || t.wake || "";
  }

  // =====================================================================================================
  // #/tasks: the list
  // =====================================================================================================
  const GROUPS = [
    { key: "needs", label: "Needs you", dot: "you" },
    { key: "running", label: "Running", dot: "run" },
    { key: "stuck", label: "Stuck", dot: "bad" },
    { key: "queued", label: "Queued", dot: "" },
    { key: "finished", label: "Finished", dot: "" },
  ];
  const L = { filter: "open", q: "" };  // kept while the app is open

  function matches(t) {
    const q = L.q.trim().toLowerCase();
    if (!q) return true;
    const hay = `#${t.id} ${t.id} ${t.title} ${(t.workspace && t.workspace.name) || ""} ${t.session_account || t.account || ""} ${t.status}`.toLowerCase();
    return q.split(/\s+/).every(w => hay.includes(w));
  }

  function taskLine(S, t) {
    const acct = t.session_account || t.account;
    const ws = t.workspace && t.workspace.name;
    const time = t.updated_at;
    return h("a.tasks-ln", { href: `#/task/${t.id}`, "data-id": String(t.id), "aria-label": `#${t.id} ${t.title}` },
      h("span.tasks-id", `#${t.id}`),
      h("span.tasks-tt", t.title),
      h("span.tasks-st", chip(S, t)),
      h("span.tasks-dt", detailOf(S, t)),
      h("span.tasks-meta", [ws, acct].filter(Boolean).join(" · ")),
      h("span.tasks-when", { title: time ? new Date(time * 1000).toLocaleString("en-GB") : null }, when(time)),
      h("span.tasks-go", icon("tright")));
  }

  function listBody(S) {
    const tasks = (S.tasks || []).slice().sort(byNewest);
    const groups = {};
    for (const g of GROUPS) groups[g.key] = [];
    for (const t of tasks) groups[groupOf(S, t)].push(t);
    const open = tasks.length - groups.finished.length;
    const shown = (key) => (L.filter === "open" ? key !== "finished" : L.filter === key);
    const out = [];
    let any = 0;
    for (const g of GROUPS) {
      if (!shown(g.key)) continue;
      const ts = groups[g.key].filter(matches);
      if (!ts.length) continue;
      any += ts.length;
      out.push(h("section.sec.tasks-group", { "data-group": g.key, "aria-label": g.label },
        h("div.sechead", h("span.tasks-gdot" + (g.dot ? "." + g.dot : "")), h("h2", g.label), h("span.n", String(ts.length))),
        h("div.list.tasks-list", ts.map(t => taskLine(S, t)))));
    }
    if (!any) {
      out.push(h("div.list", h("div.tasks-empty",
        L.q.trim() ? `No task matches “${L.q.trim()}”.` :
          L.filter === "open" ? "No open tasks. Tell Varys what you want done in chat." : `Nothing ${GROUPS.find(g => g.key === L.filter).label.toLowerCase()} right now.`)));
    }
    const a = S.archive || {};
    const fin = groups.finished.length;
    const archived = (a.week || 0) + (a.today || 0);
    out.push(h("p.tasks-foot",
      `Finished: ${fin} in the last two days${archived ? `, ${archived} this week` : ""}${a.earlier ? `, ${a.earlier} earlier` : ""}. `,
      L.filter === "finished"
        ? h("button.btn.text", { type: "button", onclick: () => setFilter("open") }, "Show open tasks")
        : fin ? h("button.btn.text", { type: "button", onclick: () => setFilter("finished") }, "Show finished") : null));
    return { nodes: out, groups, open };
  }

  let listEls = null;
  function setFilter(f) { L.filter = f; drawList(); }
  function drawList() {
    const S = V.state();
    if (!listEls || !listEls.main.isConnected) return;
    if (!S) { listEls.body.replaceChildren(h("p.loading", "Reading the tasks…")); return; }
    const { nodes, groups, open } = listBody(S);
    const n = (k) => groups[k].length;
    const fin = n("finished");
    listEls.sum.textContent = `${open} open${fin ? `, ${fin} finished in the last two days` : ""}. Newest activity first in each group.`;
    const pill = (key, label, count) => h("button.tasks-pill", { type: "button", "aria-pressed": String(L.filter === key), onclick: () => setFilter(key) },
      label, h("span.n", String(count)));
    listEls.pills.replaceChildren(pill("open", "All open", open),
      ...GROUPS.filter(g => g.key !== "finished" && (n(g.key) || L.filter === g.key)).map(g => pill(g.key, g.label, n(g.key))),
      pill("finished", "Finished", fin));
    listEls.body.replaceChildren(...nodes);
  }

  function renderList(main) {
    const input = h("input.tasks-q", { type: "search", placeholder: "Find a task", "aria-label": "Find a task", value: L.q, autocomplete: "off" });
    input.value = L.q;
    input.addEventListener("input", () => { L.q = input.value; drawList(); });
    input.addEventListener("keydown", (e) => { if (e.key === "Escape") { input.value = ""; L.q = ""; drawList(); } });
    listEls = { main, sum: h("p.tasks-sum"), pills: h("div.tasks-pills", { role: "group", "aria-label": "Show" }), body: h("div.tasks-body") };
    main.append(
      h("div.pagehead", h("h1", "Tasks")),
      h("div.tasks-top",
        h("div.tasks-intro", h("h2.tasks-h", "Tasks"), listEls.sum),
        h("div.tasks-tools",
          h("label.tasks-find", icon("tsearch"), input),
          h("a.btn.tasks-new", { href: "#/chat", title: "Tell Varys what you want done; it makes the task" }, icon("tplus"), h("span", "New task")))),
      listEls.pills,
      listEls.body);
    drawList();
  }

  V.page("tasks", {
    title: "Tasks",
    render(main) { renderList(main); },
    state() { drawList(); },
  });

  // =====================================================================================================
  // #/task/<id>: one task
  // =====================================================================================================
  const TABS = { overview: "Overview", log: "Session log", report: "Report", files: "Files" };
  let P = null;  // the page shown: { id, tab, t, chat, main, els, … }

  const hasReport = (t) => !!(t && ((t.cards && t.cards.report) || String(t.report || "").trim() || t.done_check));
  const isLive = (t) => t && RUNNING.includes(t.status);
  const onThisPage = (p) => { const r = V.route(); return P === p && r.page === "task" && String(r.arg || "").split("/")[0] === String(p.id); };

  // the files a task has: its report and plan as files, then its pages (q page)
  function filesOf(t) {
    const out = [];
    if (String(t.report || "").trim()) out.push({ key: "report.md", name: "report.md", kind: "Report", text: t.report });
    if (t.plan && t.plan_path) out.push({ key: "plan.md", name: t.plan_path.split("/").pop() || "plan.md", kind: "The plan", text: t.plan });
    const meta = {};
    for (const e of t.history || []) if (e.kind === "page") { try { const j = JSON.parse(e.text); meta[j.slug] = j; } catch (x) { /* not a page note */ } }
    for (const m of (t.timeline && t.timeline.made) || []) {
      if (!m.page) continue;
      const j = meta[m.page.slug] || {};
      const size = j.bytes != null ? (j.bytes < 1024 ? `${j.bytes} B` : `${(j.bytes / 1024).toFixed(1)} KB`) : "";
      out.push({ key: "page:" + m.page.slug, name: m.page.entry, kind: m.page.title || m.label || "Page",
        sub: [j.files ? `${j.files} ${V.plural(j.files, "file", "files")}` : "", size].filter(Boolean).join(", "), src: m.page.src, slug: m.page.slug });
    }
    return out;
  }

  // ---- the header: crumb, title, state line, the actions ----
  function stateLine(S, t) {
    let when1 = "";
    if (FINISHED.includes(t.status) || t.status === "done_check") { if (t.finished_at) when1 = `${t.status === "dropped" ? "Dropped" : "Finished"} ${at(t.finished_at)}`; }
    else if (isLive(t) && t.started_at) when1 = `Started ${at(t.started_at)}`;
    else if (t.created_at) when1 = `Asked ${at(t.created_at)}`;
    const acct = t.session_account || t.account;
    const line = t.account_line && !/^(Done|Waiting on you)$/.test(t.account_line) ? t.account_line.replace(/^Finished: /, "") : acct ? `On account ${acct}` : "";
    return [when1, line].filter(Boolean).map(x => x.replace(/\.$/, "") + ".").join(" ");
  }

  // the buttons: the docket's for a decision waiting, else what the task's state allows
  function actions(S, t, els) {
    const id = t.id, key = `t${id}`;
    const r = rowFor(S, id);
    const btns = [];
    let busy = false;
    const act = async (action, text) => {
      if (busy) return;
      busy = true; els.err.textContent = "";
      els.acts.querySelectorAll("button").forEach(b => (b.disabled = true));
      try {
        const res = await api("/api/act", { action, id: String(id), text: text || "" });
        V.toast(V.SETTLED[action] ? `${V.SETTLED[action]} #${id}.` : (res && res.out) || "Done.");
        els.more.replaceChildren();
        V.refresh(); reload(P);
      } catch (e) {
        els.err.textContent = e.message;
        els.acts.querySelectorAll("button").forEach(b => (b.disabled = false));
      } finally { busy = false; }
    };
    const ASK = Object.assign({}, V.ASKS, { redo: ["What's missing? The work runs again with your words.", "Reopen"] });
    const askWords = (action) => {
      const [label, go] = ASK[action];
      const ta = h("textarea", { id: `tw-${key}`, rows: 3 });
      const box = h("div.words", h("label", { for: `tw-${key}` }, label), ta,
        h("div.actions", h("button.btn.primary", { type: "button", onclick: () => (ta.value.trim() ? act(action, ta.value.trim()) : ta.focus()) }, go),
          h("button.btn.text", { type: "button", onclick: () => box.remove() }, "Cancel")));
      els.more.replaceChildren(box); ta.focus();
    };
    // a press that asks once more (a step that reaches many people, dropping a task)
    const twice = (label, cls, warn, run) => {
      const b = h("button.btn" + cls, { type: "button" }, label);
      let armed = 0;
      b.addEventListener("click", () => {
        if (armed > Date.now()) { armed = 0; return run(); }
        armed = Date.now() + 6000; b.textContent = `Yes, ${label.toLowerCase()}`; els.err.textContent = warn;
        setTimeout(() => { if (armed && armed <= Date.now()) { armed = 0; b.textContent = label; els.err.textContent = ""; } }, 6100);
      });
      return b;
    };
    if (r) {
      const pa = r.primary && r.primary.action;
      const options = r.card && Array.isArray(r.card.options) ? r.card.options : [];
      if (pa === "answer" && options.length) {
        options.forEach((o, i) => btns.push(h("button.btn" + (i === 0 ? ".primary" : ""), { type: "button", onclick: () => act("answer", o) }, o)));
        btns.push(h("button.btn.text", { type: "button", onclick: () => askWords("answer") }, "Something else"));
      } else if (ASK[pa]) {
        btns.push(h("button.btn.primary", { type: "button", onclick: () => askWords(pa) }, (r.primary.label || "Answer").replace(/…$/, "")));
      } else if (pa) {
        const label = r.primary.label || "Approve";
        if (r.risk === "wide") btns.push(twice(label, ".primary", "This reaches many people. Press again to approve it.", () => act(pa)));
        else btns.push(h("button.btn.primary", { type: "button", onclick: () => act(pa) }, label));
      }
      if (r.status === "plan_ready") btns.push(h("button.btn", { type: "button", onclick: () => askWords("revise") }, "Send back"));
      else if (r.status === "done_check") btns.push(h("button.btn", { type: "button", onclick: () => askWords("send-back") }, "Send back"));
      else if (pa === "approve") btns.push(h("button.btn", { type: "button", onclick: () => act("decline") }, "Skip this step"));
      return btns;
    }
    const drop = () => twice("Drop", ".tasks-danger", "This drops the task and closes its open steps. Press again to drop it.", () => act("drop"));
    switch (t.status) {
      case "inbox":
        if (t.hands !== "mine") btns.push(h("button.btn.primary", { type: "button", onclick: () => act("go") }, "Just do it"),
          h("button.btn", { type: "button", onclick: () => act("now") }, "Plan now"));
        btns.push(drop());
        break;
      case "ready":
        if (!t.now_flag && t.hands !== "mine") btns.push(h("button.btn.primary", { type: "button", onclick: () => act("now") }, "Run now"));
        btns.push(t.held ? h("button.btn", { type: "button", onclick: () => act("release") }, "Release")
          : h("button.btn", { type: "button", onclick: () => act("hold") }, "Hold"));
        btns.push(drop());
        break;
      case "running": case "planning":
        btns.push(drop());
        break;
      case "done":
        btns.push(h("button.btn.primary", { type: "button", onclick: () => focusSay() }, "Ask a follow-up"));
        if (!t.reviewed) btns.push(h("button.btn", { type: "button", onclick: () => act("ok") }, "Mark reviewed"));
        btns.push(h("button.btn", { type: "button", onclick: () => askWords("redo") }, "Reopen"));
        break;
      default: break;
    }
    return btns;
  }
  function focusSay() {
    const ta = P && P.main.querySelector(".task-say textarea");
    if (ta) { ta.scrollIntoView({ block: "center" }); ta.focus(); }
  }

  // ---- the box to Varys, tagged with the task ----
  function sayBox(t, placeholder) {
    const ta = h("textarea", { rows: 1, placeholder, "aria-label": "Tell Varys about this task" });
    const err = h("p.err", { role: "alert" });
    const send = h("button.btn", { type: "submit" }, "Send");
    const said = h("div.task-said", (t.to_godfather || []).map(x => h("div.task-saidln",
      h("span.task-saidat", hm(x.at)), h("span.task-saidtx", x.text), h("span.task-saidst", x.delivered ? "passed on" : "waiting"))));
    const form = h("form.task-say", { onsubmit: async (e) => {
      e.preventDefault();
      const text = ta.value.trim();
      if (!text) { ta.focus(); return; }
      send.disabled = true; err.textContent = "";
      try {
        const r = await api(`/api/task/${t.id}/say`, { text });
        ta.value = ""; V.toast((r && r.out) ? V.cap(r.out.split(":")[0]) + "." : "Sent to Varys.");
        reload(P);
      } catch (x) { err.textContent = x.message; }
      finally { send.disabled = false; }
    } }, h("div.task-sayrow", ta, send), err);
    ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) form.requestSubmit(); });
    ta.addEventListener("input", () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 200) + "px"; });
    return h("div.task-saywrap", said.childNodes.length ? said : null, form);
  }

  // ---- side blocks ----
  function side(title, ...kids) { return h("section.task-side", h("h3.task-sh", title), ...kids); }
  function timelineBlock(t, r) {
    const es = (t.timeline && t.timeline.entries) || [];
    if (!es.length) return null;
    // newest first: the latest step sits at the top, where the eye lands (#17); "Waiting on you" is still the latest entry
    return side("Timeline", h("ol.task-tl", es.map((e, i) => {
      const waiting = r && i === es.length - 1 && /^Waiting on you/.test(e.title || "");
      return h("li", { title: e.at ? new Date(e.at * 1000).toLocaleString("en-GB") : null, "data-at": e.at || null },
        h("span.task-tlt", when(e.at)), h("span.task-tld" + (waiting ? ".you" : e.who === "you" ? "" : ".work")),
        h("span.task-tlx", h("span", e.title), e.why ? h("span.task-tlw", e.why) : null));
    }).reverse()));
  }
  function linksBlock(t) {
    const links = [];
    const seen = new Set();
    const add = (label, url, page) => { if (!url || seen.has(url)) return; seen.add(url); links.push({ label, url, page }); };
    for (const m of (t.timeline && t.timeline.made) || []) add(m.label || m.url, m.page ? m.page.src : m.url, !!m.page);
    const ev = [...(((t.cards || {}).report || {}).evidence || []), ...((t.done_check || {}).evidence || [])];
    for (const e of ev) if (e.url && /^https?:/.test(e.url)) add(e.label || e.url.replace(/^https?:\/\/(www\.)?/, ""), e.url);
    if (t.cards && t.cards.plan && t.cards.plan.mockups) add("Mockups", t.cards.plan.mockups);
    if (!links.length) return null;
    return side("Links", h("div.task-links", links.map(l => l.page
      ? h("a", { href: `#/task/${t.id}/files` }, icon("tfile"), h("span", l.label))
      : h("a", { href: l.url, target: "_blank", rel: "noopener" }, icon("tlink"), h("span", l.label)))));
  }
  function sessionsBlock(p) {
    const ss = ((p.chat && p.chat.lines) || []).filter(l => l.role === "session");
    if (!ss.length) return (p.t.sessions || []).length ? side("Sessions", h("p.task-quiet", `${p.t.sessions.map(V.cap).join(" and ")}; the transcript isn't on this computer.`)) : null;
    return side("Sessions", h("div.task-sess", ss.slice().reverse().map(s => {
      const [k, label] = sessState(s);
      return h("a.task-sessrow", { href: `#/task/${p.id}/log` },
        h("span.task-sessn", h("b", s.name || s.text), h("span", [s.text, s.account ? `account ${s.account}` : "", s.at ? `from ${hm(s.at)}` : ""].filter(Boolean).join(", "))),
        h("span.tasks-state" + (k ? "." + k : ""), h("span.dot" + (k ? "." + k : "")), label));
    })));
  }
  const sessState = (s) => (s.live ? (s.status === "busy" ? ["run", "Working"] : ["run", "Idle"]) : ["", "Finished"]);
  function detailsBlock(t) {
    const rows = [
      ["Workspace", t.workspace && t.workspace.name],
      ["Account", t.session_account || t.account || null],
      ["Priority", t.prio != null ? `P${t.prio}` : null],
      ["Size", t.size],
      ["Due", t.due],
      ["Asked", t.created_at ? `${dayWord(t.created_at)} at ${hm(t.created_at)}${t.source && t.source !== "operator" ? ` (from ${t.source})` : ""}` : null],
      ["In line", RUNNING.includes(t.status) || FINISHED.includes(t.status) ? null : (t.sched_why || t.line_label)],
      ["Waits for", (t.after || []).length ? t.after.map(a => `#${a.id}`).join(", ") : null],
      ["Wakes", t.wake],
      ["Tracker", t.bead],
    ].filter(x => x[1]);
    return side("Details", h("dl.task-dl", rows.map(([k, v]) => [h("dt", k), h("dd", String(v))])));
  }

  // ---- Overview ----
  function needCard(t, c) {
    const facts = [["Touches", c.touches], ["Yes does", c.yes_does], ["Undo", c.undo], ["After", c.after], ["To", c.to], ["Can", c.can], ["Goes in", c.goes_in], ["What", c.what]]
      .filter(x => x[1]);
    const det = h("div.task-needmore");
    const dbtn = c.details_words ? h("button.btn.text", { type: "button", "aria-expanded": "false", onclick: async () => {
      if (det.firstChild) { det.replaceChildren(); dbtn.setAttribute("aria-expanded", "false"); return; }
      dbtn.setAttribute("aria-expanded", "true");
      det.replaceChildren(h("p.loading", "Reading the details…"));
      try { const j = await api(`/api/task/${t.id}/need/${c.id}`); det.replaceChildren(md(j.details || "No details were written.", "task-det")); }
      catch (e) { det.replaceChildren(h("p.err", e.message)); }
    } }, `Details, ${c.details_words} words`) : null;
    return h("div.task-need",
      h("div.task-needhd", h("span.task-kind", V.KIND[c.kind] || V.cap(c.category || c.kind || "step")),
        c.risk === "wide" ? h("span.risk-wide", V.RISK.wide) : c.risk && V.RISK[c.risk] ? h("span.task-quiet", V.RISK[c.risk]) : null),
      h("p.task-ask", c.ask || firstLine(c.text)),
      c.text && c.text !== c.ask ? h("p.task-why", c.text) : null,
      facts.length ? h("dl.task-facts", facts.map(([k, v]) => [h("dt", k), h("dd", String(v))])) : null,
      c.draft ? h("div.task-draft", h("span.task-quiet", "The draft"), h("p", c.draft)) : null,
      c.cmd ? h("pre.task-cmd", h("code", c.cmd)) : null,
      (c.evidence || []).length ? h("div.task-ev", c.evidence.map(evChip)) : null,
      dbtn, det);
  }
  function evChip(e) {
    const label = e.label || (e.url || "").replace(/^https?:\/\/(www\.)?/, "").replace(/^page:/, "page ");
    if (e.url && /^https?:/.test(e.url)) return h("a.task-chip", { href: e.url, target: "_blank", rel: "noopener" }, label);
    return h("span.task-chip" + (e.warn ? ".warn" : ""), label);
  }
  function stagesTrack(stages, where) {
    if (!(stages || []).length) return null;
    return h("div.task-stages", stages.map(s => h("span.task-stage" + ((where || []).includes(s) ? ".on" : ""), (where || []).includes(s) ? icon("tcheck") : h("span.task-stage0"), s)));
  }
  // a question answered by one of its options: the options are words, often long, so they never share the title's row (#23)
  const hasOptions = (r) => !!(r && r.primary && r.primary.action === "answer" && r.card && Array.isArray(r.card.options) && r.card.options.length);
  // the decision waiting, in full (its buttons are in the header; a question's options come in `below`, under the question)
  function decisionBlock(S, t, r, below) {
    const kids = [];
    const why = r.card && r.card.why ? r.card.why : null;
    kids.push(h("div.task-dechd", h("span.tag", kindLabel(r)), h("span.task-quiet", r.updated_at ? `waiting since ${hm(r.updated_at)}` : "")));
    if (r.status === "plan_ready") {
      const c = (t.cards && t.cards.plan) || r.card || {};
      kids.push(h("p.task-ask", c.what || t.plan_summary || t.title));
      if (c.why) kids.push(h("p.task-why", c.why));
      if ((c.needs || []).length) kids.push(h("div.task-needsyou", h("span.task-quiet", "Needs you"), h("ul", c.needs.map(n => h("li", n)))));
    } else if (r.status === "done_check" && t.done_check) {
      const d = t.done_check;
      kids.push(h("p.task-ask", d.outcome || t.title));
      kids.push(stagesTrack(d.stages, d.where));
      if (d.prod_missing) kids.push(h("p.task-bad", `Not on ${d.missing} yet.`));
      if ((d.left || []).length) kids.push(h("div.task-needsyou", h("span.task-quiet", "Left"),
        h("ul", d.left.map(x => h("li", x.text, x.kind === "step" ? h("span.task-quiet", ` (${x.category || "step"} step ${x.status || "open"}${x.by ? `, by ${x.by.replace(/#\d+$/, "")}` : ""})`) : h("span.task-quiet", " (follow-up)"))))));
      kids.push(h("p.task-quiet", d.checked ? `Checked by ${d.checked.by === "backoffice" ? "the back office" : d.checked.by}${d.checked.text ? `: ${d.checked.text}` : ""}` : "Not checked by anyone yet."));
    } else {
      const q = t.cards && t.cards.question;
      if (q || r.kind === "question") {
        kids.push(h("p.task-ask", (q && q.ask) || r.ask || t.ask || t.title));
        const reason = String(t.park_reason || "").trim();
        if (reason && !/^Waiting on the operator to approve:/.test(reason)) kids.push(md(reason, "task-why"));
        if (q && (q.evidence || []).length) kids.push(h("div.task-ev", q.evidence.map(evChip)));
      } else if (why) kids.push(h("p.task-why", why));
      const needs = (t.needs || []).filter(n => n.status === "open");
      if (needs.length) {
        if (needs.length > 1) kids.push(h("p.task-quiet", `${needs.length} steps wait; Approve okays all of them.`));
        for (const n of needs) kids.push(needCard(t, n.card || { id: n.id, kind: n.category, category: n.category, text: n.action, ask: firstLine(n.action) }));
      }
    }
    if (below) kids.push(...below);
    return h("section.task-dec", { "aria-label": "Waiting on you" }, kids);
  }
  function stuckBlock(S, t) {
    const a = deadAccount(S, t);
    if (!a) return null;
    return h("section.task-stuck", { "aria-label": "Why it stopped" },
      h("h3", `Account ${a.name}'s login ran out`),
      h("p", `Varys doesn't type passwords, so this task waits until account ${a.name} is signed in again. ${a.credential.word ? `(${a.credential.word})` : ""}`),
      h("a.btn", { href: "#/settings" }, "Open accounts"));
  }
  function planBlock(t) {
    if (!t.plan && !(t.cards && t.cards.plan) && !t.plan_summary) return null;
    const head = t.status === "plan_ready" ? "The plan" : t.status === "planning" ? "The plan so far" : "Plan you approved";
    const c = (t.cards && t.cards.plan) || null;
    const body = t.plan && !/^\(the plan file is missing\)$/.test(t.plan) ? md(t.plan, "task-plan")
      : h("p.task-why", t.plan_summary || (c && c.what) || "The plan file is missing.");
    return h("section.sec.task-plansec", h("div.sechead", h("h2", head), c && t.status !== "plan_ready" && c.what ? h("span.n", c.what) : null), body);
  }
  function renderOverview(p, S) {
    const t = p.t, r = rowFor(S, t.id);
    const main = [];
    if (r) main.push(decisionBlock(S, t, r, p.cardActs));
    const stuck = stuckBlock(S, t);
    if (stuck) main.push(stuck);
    if (isLive(t) && t.progress) main.push(h("section.task-now", h("span.dot.run"), h("span", h("b", t.status === "planning" ? "Planning: " : "Now: "), t.progress),
      t.progress_at ? h("span.task-quiet", hm(t.progress_at)) : null));
    if (t.status === "parked" && !r && t.park_reason) main.push(h("section.task-dec", md(t.park_reason, "task-why")));
    const plan = planBlock(t);
    if (plan) main.push(plan);
    if (t.body && t.body.trim() !== t.title.trim()) main.push(h("section.sec", h("div.sechead", h("h2", "What you asked")), md(t.body, "task-body")));
    if (!r && hasReport(t)) {
      const c = (t.cards && t.cards.report) || {};
      main.push(h("section.sec", h("div.sechead", h("h2", "How it ended"), h("span.sub"), h("a.btn.text", { href: `#/task/${t.id}/report` }, "Read the report")),
        h("p.task-why", c.outcome || firstLine(t.report))));
    }
    if (!main.length) main.push(h("p.task-quiet", t.status === "inbox" ? "Nothing planned yet. Varys plans it when there's room, or press Just do it." : "Nothing more to show yet."));
    main.push(sayBox(t, isLive(t) ? `Tell the ${t.status === "planning" ? "planner" : "worker"} something; Varys passes it on at its next step.` : `Tell Varys about this task, like "also check the other region"`));
    return [h("div.task-main", main), h("aside.task-aside", sessionsBlock(p), detailsBlock(t), linksBlock(t), timelineBlock(t, r))];
  }

  // ---- Session log ----
  const VERB = { Bash: ["Ran", "tterm"], Read: ["Read", "tfile"], Edit: ["Edited", "tedit"], MultiEdit: ["Edited", "tedit"], Write: ["Wrote", "tfile"],
    NotebookEdit: ["Edited", "tedit"], Grep: ["Searched", "tsearch"], Glob: ["Looked for", "tsearch"], WebFetch: ["Fetched", "tglobe"],
    WebSearch: ["Searched the web", "tglobe"], Task: ["Asked a helper", "ttool"], Agent: ["Asked a helper", "ttool"], TodoWrite: ["Updated its list", "ttool"] };
  function toolRow(text) {
    const i = text.indexOf(": ");
    const name = i > 0 ? text.slice(0, i) : text, what = i > 0 ? text.slice(i + 2) : "";
    const [verb, ic] = VERB[name] || [name.replace(/^mcp__[^_]+__/, ""), "ttool"];
    return h("div.task-tool", { title: text }, icon(ic), h("b", verb), h("span.task-toolw", what));
  }
  function logEntries(p) {
    const lines = (p.chat && p.chat.lines) || [];
    const out = [];
    let lastT = "", lastDay = "", who = "Worker";
    const ent = (time, dot, ...kids) => {
      const tt = hm(time);
      const d = time ? asDate(time).toDateString() : "";
      if (d && d !== lastDay) { if (lastDay) out.push(h("div.task-day", dayWord(time))); lastDay = d; }
      out.push(h("div.task-ent", h("span.task-entt", tt !== lastT ? tt : ""), h("span.task-entd." + dot), h("div.task-entb", kids)));
      lastT = tt;
    };
    for (const l of lines) {
      if (l.role === "session") {
        who = l.text || "Worker";
        const [k, label] = sessState(l);
        out.push(h("div.task-sesshd", { "data-live": l.live && l.status === "busy" ? "1" : null },
          h("b", l.name || who), h("span.tasks-state" + (k ? "." + k : ""), h("span.dot" + (k ? "." + k : "")), l.live && l.status === "busy" ? "Live" : label),
          h("span.task-quiet", [who, l.account ? `account ${l.account}` : "", l.at ? `from ${dayWord(l.at)} ${hm(l.at)}` : ""].filter(Boolean).join(", "))));
        if (l.earlier) out.push(h("p.task-quiet.task-earlier", l.hidden ? `${l.hidden} earlier ${V.plural(l.hidden, "line isn't", "lines aren't")} shown.` : "Earlier lines aren't shown."));
        lastT = "";
        continue;
      }
      if (l.role === "brief") {
        const open = p.openBriefs.has(l.id);
        const d = h("details.task-brief", { open: open || null, ontoggle: () => (d.open ? p.openBriefs.add(l.id) : p.openBriefs.delete(l.id)) },
          h("summary", `Varys briefed the ${who.toLowerCase()}`), h("div.task-briefx", l.text));
        ent(l.at, "q", d);
        continue;
      }
      if (l.role === "queue" || l.role === "user") { ent(l.at, "q", h("div.task-who", "Varys"), h("p.task-qtx", l.text)); continue; }
      if (l.role === "tool") { ent(l.at, "tool", toolRow(l.text || "")); continue; }
      if (l.role === "command") { ent(l.at, "tool", h("div.task-tool", icon("tterm"), h("b", l.text || "/"), h("span.task-toolw", l.args || ""), l.result ? h("span.task-toolr", l.result) : null)); continue; }
      ent(l.at, "say", h("div.task-who", l.who || who), md(l.text || ""));
    }
    return out;
  }
  function renderLog(p) {
    const t = p.t;
    const box = h("div.task-log", { "aria-live": "polite" });
    p.logBox = box;
    fillLog(p);
    const kids = [box];
    if (isLive(t)) kids.push(p.follow = h("button.task-follow", { type: "button", onclick: () => { p.pinned = true; scrollEnd(); } }, icon("tarrow"), "Following live"));
    kids.push(sayBox(t, isLive(t) ? `Tell the ${t.status === "planning" ? "planner" : "worker"} something. Varys passes it on at its next step.` : "Tell Varys about this task"));
    const prog = (((t.timeline && t.timeline.entries) || []).filter(e => e.who === "work")).slice(-6);
    return [h("div.task-main", kids), h("aside.task-aside", sessionsBlock(p),
      prog.length ? side("Steps so far", h("ol.task-steps", prog.map((e, i) => h("li" + (i === prog.length - 1 && isLive(t) ? ".now" : ""),
        i === prog.length - 1 && isLive(t) ? h("span.task-spin", icon("spin")) : icon("tcheck"), h("span", e.title))))) : null,
      p.files.length ? side("Files", h("div.task-links", p.files.map(f => h("a", { href: `#/task/${t.id}/files/${encodeURIComponent(f.key)}` }, icon("tfile"), h("span", f.name))))) : null)];
  }
  function fillLog(p) {
    if (!p.logBox) return;
    if (p.chatErr) { p.logBox.replaceChildren(h("p.err", `Couldn't read the session log: ${p.chatErr}`)); return; }
    if (!p.chat) { p.logBox.replaceChildren(h("p.loading", "Reading the session log…")); return; }
    const es = logEntries(p);
    if (!es.length) {
      p.logBox.replaceChildren(h("p.task-quiet.task-nolog", p.t.status === "inbox" || p.t.status === "ready"
        ? "No session has started on this task yet." : "No transcript of this task's sessions is on this computer."));
      return;
    }
    if (isLive(p.t) && p.chat.activity && p.chat.activity.label) es.push(h("div.task-ent", h("span.task-entt", ""), h("span.task-entd.live"),
      h("div.task-entb", h("div.task-working", h("span.task-spin", icon("spin")), p.chat.activity.label, p.chat.activity.secs ? h("span.task-quiet", ` ${Math.round(p.chat.activity.secs)} s`) : null))));
    else if (isLive(p.t) && p.chat.state === "busy") es.push(h("div.task-ent", h("span.task-entt", ""), h("span.task-entd.live"), h("div.task-entb", h("div.task-working", h("span.task-spin", icon("spin")), "Working"))));
    p.logBox.replaceChildren(...es);
  }
  // the page scrolls in .panel at the desk, the window on the phone
  const scroller = () => { const pn = document.querySelector(".panel"); return pn && pn.scrollHeight > pn.clientHeight + 2 && getComputedStyle(pn).overflowY !== "visible" ? pn : document.scrollingElement; };
  const nearEnd = () => { const s = scroller(); return s.scrollHeight - s.scrollTop - s.clientHeight < 120; };
  const scrollEnd = () => { const s = scroller(); s.scrollTop = s.scrollHeight; };

  // ---- Report ----
  function renderReport(p) {
    const t = p.t, c = (t.cards && t.cards.report) || null, rep = String(t.report || "").trim();
    const doc = [];
    const copy = rep ? h("button.btn.text", { type: "button", onclick: async () => {
      try { await navigator.clipboard.writeText(rep); V.toast("Copied the report."); } catch (e) { V.toast("Couldn't copy here."); }
    } }, "Copy") : null;
    doc.push(h("div.task-dochd", h("span.task-quiet", `Report on #${t.id}${c && c.report_words ? `, ${c.report_words} words` : ""}.`), h("span.sub"), copy));
    const outcome = (c && c.outcome) || (t.done_check && t.done_check.outcome);
    if (outcome) doc.push(h("h2.task-doct", outcome));
    if (c) {
      doc.push(stagesTrack(c.stages, c.where));
      const list = (label, xs) => ((xs || []).length ? h("div.task-docl", h("h4", label), h("ul", xs.map(x => h("li", x)))) : null);
      doc.push(list("What changed", c.changed), list("Worth knowing", c.note));
      if ((c.next || []).length) doc.push(h("div.task-docl", h("h4", "What could come next"), h("ul.task-next", c.next.map((x, i) => {
        const b = h("button.btn.text", { type: "button", onclick: async () => {
          b.disabled = true;
          try { const r = await api("/api/act", { action: "queue-next", id: String(t.id), text: String(i) }); V.toast((r && r.out) || "Queued."); b.textContent = "Queued"; V.soon(); }
          catch (e) { b.disabled = false; V.toast(e.message); }
        } }, "Queue it");
        return h("li", h("span", x), b);
      }))));
      if ((c.evidence || []).length) doc.push(h("div.task-docl", h("h4", "Evidence"), h("div.task-ev", c.evidence.map(e => (e.url && /^page:/.test(e.url)
        ? h("a.task-chip", { href: `#/task/${t.id}/files/${encodeURIComponent(e.url)}` }, e.label || e.url.slice(5)) : evChip(e))))));
    }
    if (rep && (!c || c.details || rep.length > 0)) doc.push(h("div.task-docfull", c ? h("h4", "The full report") : null, md(rep, "task-report")));
    if (!rep && !c) doc.push(h("p.task-quiet", "This task has no report."));
    return [h("div.task-main", h("article.task-doc", doc), sayBox(t, "Ask a follow-up about this report")),
      h("aside.task-aside", nextBlock(p), p.files.length ? side("Files", h("div.task-links", p.files.map(f =>
        h("a", { href: `#/task/${t.id}/files/${encodeURIComponent(f.key)}` }, icon("tfile"), h("span", f.name), f.sub ? h("span.task-quiet", f.sub) : null)))) : null,
      sessionsBlock(p), timelineBlock(t, rowFor(V.state(), t.id)))];
  }
  function nextBlock(p) {
    const r = rowFor(V.state(), p.id);
    if (!r) return null;
    return side("What happens next", h("div.task-nextbox", h("span.tag", kindLabel(r)), h("p", askOf(r) || r.title),
      h("a.btn.text", { href: `#/task/${p.id}` }, "See what waits")));
  }

  // ---- Files ----
  function renderFiles(p, which) {
    const t = p.t, fs = p.files;
    if (!fs.length) return [h("div.task-main", h("p.task-quiet.task-nolog", "This task hasn't made any files Varys can show here."))];
    const cur = fs.find(f => f.key === which) || fs[0];
    const list = h("nav.task-flist", { "aria-label": "Files" }, fs.map(f => h("a.task-fitem", { href: `#/task/${t.id}/files/${encodeURIComponent(f.key)}`, "aria-current": f === cur ? "true" : null },
      icon("tfile"), h("span.task-fname", h("b", f.name), h("span", [f.kind, f.sub].filter(Boolean).join(", "))))),
      h("p.task-quiet.task-fwhere", "Pages are served from this task's work folder."));
    const view = h("div.task-fbody");
    const bar = h("div.task-fbar", h("b", cur.name), h("span.sub"));
    if (cur.text != null) {
      bar.append(h("button.btn.text", { type: "button", onclick: async () => { try { await navigator.clipboard.writeText(cur.text); V.toast("Copied."); } catch (e) { V.toast("Couldn't copy here."); } } }, "Copy"));
      view.append(numbered(cur.text));
    } else if (cur.src) {
      bar.append(h("a.btn", { href: cur.src, target: "_blank", rel: "noopener" }, "Open in a tab"));
      if (/\.html?$/i.test(cur.name) || /\.svg$/i.test(cur.name)) {
        view.append(h("iframe.task-frame", { src: cur.src, title: cur.kind, sandbox: "allow-scripts", referrerpolicy: "no-referrer", loading: "lazy" }));
      } else if (/\.(png|jpe?g|gif|webp)$/i.test(cur.name)) {
        view.append(h("img.task-img", { src: cur.src, alt: cur.kind }));
      } else {
        view.append(h("p.loading", "Reading the file…"));
        fetch(cur.src, { credentials: "same-origin" }).then(r => { if (!r.ok) throw new Error(`${r.status}`); return r.text(); })
          .then(tx => view.replaceChildren(numbered(tx))).catch(e => view.replaceChildren(h("p.err", `Couldn't read it (${e.message}).`)));
      }
    }
    return [h("div.task-files", list, h("section.task-fview", bar, view))];
  }
  function numbered(text) {
    const lines = String(text).replace(/\r/g, "").split("\n");
    const cut = lines.length > 3000;
    const pre = h("div.task-code", { role: "region", "aria-label": "File text", tabindex: "0" },
      lines.slice(0, 3000).map((ln, i) => h("div.task-cl", h("span.task-cn", String(i + 1)), h("span.task-cx" + (/^#{1,6}\s/.test(ln) ? ".hd" : ""), ln || " "))));
    return cut ? h("div", pre, h("p.task-quiet", `${lines.length - 3000} more lines aren't shown.`)) : pre;
  }

  // ---- the page ----
  function parseArg(arg) {
    const [id, tab, ...rest] = String(arg || "").split("/");
    return { id: parseInt(id, 10), tab: TABS[tab] ? tab : null, file: rest.length ? decodeURIComponent(rest.join("/")) : null };
  }
  function draw(p) {
    if (!onThisPage(p)) return;
    const S = V.state(), t = p.t, main = p.main;
    p.files = filesOf(t);
    const tab = p.tab || (hasReport(t) && ["done", "done_check", "dropped"].includes(t.status) ? "report" : "overview");
    p.shownTab = tab;
    p.logBox = null; p.follow = null;
    const r = rowFor(S, t.id);
    const opts = hasOptions(r);
    const els = { acts: h("div.actions.task-acts" + (opts ? ".task-opts" : "")), more: h("div.task-words"), err: h("p.err", { role: "alert" }) };
    els.acts.append(...actions(S, t, els));
    // a question's options: on Overview under the question in its card, elsewhere on a row of their own under the title
    p.cardActs = opts && tab === "overview" ? [els.acts, els.err, els.more] : null;
    const order = hasReport(t) && ["done", "done_check", "dropped"].includes(t.status) ? ["report", "overview", "log", "files"] : ["overview", "log", "report", "files"];
    const nSess = ((p.chat && p.chat.lines) || []).filter(l => l.role === "session").length;
    const count = { log: nSess || null, files: p.files.length || null };
    const tabs = h("nav.task-tabs", { "aria-label": "Parts of the task" }, order.filter(k => k !== "report" || hasReport(t)).map(k =>
      h("a.task-tab", { href: `#/task/${t.id}${k === order[0] ? "" : "/" + k}`, "aria-current": k === tab ? "page" : null }, TABS[k], count[k] ? h("span.n", String(count[k])) : null)));
    const sub = stateLine(S, t);
    const head = h("header.task-head",
      h("nav.task-crumb", { "aria-label": "Breadcrumb" }, h("a", { href: "#/tasks" }, icon("tleft"), h("span", "Tasks")), h("span.task-crumbsep", "/"), h("span", `#${t.id}`)),
      h("div.task-headrow",
        h("div.task-headt", h("h1.task-title", t.title),
          h("p.task-sub", chip(S, t), sub ? h("span", sub) : null, t.workspace && t.workspace.name ? h("span.task-quiet", `in ${t.workspace.name}`) : null,
            r && r.risk === "wide" ? h("span.risk-wide", V.RISK.wide) : null)),
        !opts && els.acts.childNodes.length ? els.acts : null),
      p.cardActs ? null : [opts ? els.acts : null, els.err, els.more]);
    let body;
    if (tab === "log") body = renderLog(p);
    else if (tab === "report") body = renderReport(p);
    else if (tab === "files") body = renderFiles(p, p.file);
    else body = renderOverview(p, S);
    main.replaceChildren(h("div.task-page", { "data-tab": tab, "data-status": t.status }, head, tabs, h("div.task-grid" + (tab === "files" ? ".wide" : ""), body)));
    if (tab === "log" && isLive(t) && p.pinned) requestAnimationFrame(scrollEnd);
  }
  // keep a box someone is typing in: redraw later
  const typing = (p) => [...p.main.querySelectorAll("textarea")].some(ta => ta.value.trim()) || p.main.contains(document.activeElement) && document.activeElement.tagName === "TEXTAREA";

  async function reload(p) {
    if (!p) return;
    try {
      const [t, chat] = await Promise.all([api(`/api/task/${p.id}`), loadChat(p)]);
      if (!onThisPage(p)) return;
      p.t = t; if (chat) p.chat = chat;
      p.sig = sigOf(V.state(), t);
      if (typing(p)) { p.later = true; return; }
      draw(p);
    } catch (e) {
      if (onThisPage(p) && !p.t) notFound(p, e);
    }
  }
  async function loadChat(p) {
    try { const c = await api(`/api/task/${p.id}/chat`); p.chatErr = null; return c; }
    catch (e) { p.chatErr = e.message; return null; }
  }
  function notFound(p, e) {
    p.main.replaceChildren(h("nav.task-crumb", h("a", { href: "#/tasks" }, icon("tleft"), h("span", "Tasks"))),
      h("p.loading", /no such task/i.test(e.message) ? `There is no task #${p.id}.` : `Couldn't read task #${p.id}: ${e.message}`));
  }
  const sigOf = (S, t) => { const r = rowFor(S, t.id); return `${t.status}|${t.updated_at}|${r ? r.key + (r.primary && r.primary.action) + r.updated_at : ""}`; };

  // the session log, while the task runs: read again every 3 s, the end followed while it is in view
  function tick(p) {
    clearTimeout(p.timer);
    p.timer = setTimeout(async () => {
      if (!onThisPage(p)) return;
      if (p.shownTab === "log" && isLive(p.t) && !document.hidden) {
        const was = p.chat ? JSON.stringify((p.chat.lines || []).slice(-3).map(l => l.id)) + p.chat.state + ((p.chat.activity || {}).label || "") : "";
        const follow = nearEnd();
        const c = await loadChat(p);
        if (!onThisPage(p)) return;
        if (c) {
          p.chat = c;
          const now = JSON.stringify((c.lines || []).slice(-3).map(l => l.id)) + c.state + ((c.activity || {}).label || "");
          if (now !== was) { fillLog(p); if (follow && p.pinned) scrollEnd(); }
        }
      }
      if (p.later && !typing(p)) { p.later = false; draw(p); }
      tick(p);
    }, 3000);
  }

  function renderTask(main, arg) {
    if (P) clearTimeout(P.timer);
    const a = parseArg(arg);
    if (!a.id) { main.replaceChildren(h("p.loading", "There is no such task.")); return; }
    // the same task, another tab: keep what was read
    const keep = P && P.id === a.id && P.t ? P : null;
    const p = { id: a.id, tab: a.tab, file: a.file, main, t: keep ? keep.t : null, chat: keep ? keep.chat : null, chatErr: null,
      openBriefs: keep ? keep.openBriefs : new Set(), pinned: true, timer: null, sig: keep ? keep.sig : "" };
    P = p;
    const scr = () => {
      if (P !== p || p.shownTab !== "log") return;
      p.pinned = nearEnd();
      if (p.follow) { p.follow.classList.toggle("paused", !p.pinned); p.follow.lastChild.textContent = p.pinned ? "Following live" : "Paused. Jump to the latest"; }
    };
    if (!renderTask.scrollOn) {
      renderTask.scrollOn = true;
      const pn = document.querySelector(".panel");
      if (pn) pn.addEventListener("scroll", () => P && P.onscroll && P.onscroll(), { passive: true });
      window.addEventListener("scroll", () => P && P.onscroll && P.onscroll(), { passive: true });
    }
    p.onscroll = scr;
    if (p.t) draw(p);
    else main.replaceChildren(h("p.loading", `Reading task #${a.id}…`));
    reload(p);
    tick(p);
  }

  V.page("task", {
    title: "Task",
    render(main, arg) { renderTask(main, arg); },
    state(S) {
      const p = P;
      if (!p || !p.t || !onThisPage(p)) return;
      const st = (S.tasks || []).find(x => x.id === p.id);
      const sig = st ? sigOf(S, st) : p.sig;
      if (sig !== p.sig) reload(p);
    },
  });
})();
