// page-chat.js: the chat page of the new interface (#/chat): the conversation with Varys, the front session.
// Reads GET /api/chat (every 2.5 s while shown, every second while Varys works or a message is on its way, and at once
// when the stream says a line, a step, a state or a dialog changed); draws the reply as it is written from the stream's
// "live" events; sends with POST /api/chat (a "/" command goes to POST /api/slash first); stops Varys with
// /api/chat/interrupt; presses a dialog's options with /api/chat/answer; cancels an outbox message with
// /api/chat/cancel; the mic beside Send is chat-mic.js; uploads a pasted or dropped picture with POST /api/image. Builds DOM nodes, never HTML strings.
"use strict";
(function () {
  const V = window.V, h = V.h, icon = V.icon;
  V.ICONS.clip = '<path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/>';
  V.ICONS.up = '<path d="m5 12 7-7 7 7"/><path d="M12 19V5"/>';
  V.ICONS.stop = '<rect x="6" y="6" width="12" height="12" rx="1"/>';
  V.ICONS.x = '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>';

  // ---- what the page knows, kept across visits ----
  let C = null;            // the last /api/chat answer
  let pending = [];        // messages on their way: {id, text, key, sentAt, shown, state: sending|queued|unconf}
  let localDash = [];      // slash answers not yet in C.dash
  let live = null;         // the reply being written: {mid, text, final, seenAt, base}
  const liveDone = [];
  let slashCmds = null;    // GET /api/slash, once (a promise of the list)
  let seq = 0, lastKey = "", activityAt = 0;
  let el = null;           // this visit's nodes
  let pinned = true, lastTop = 0, seenCount = 0;
  let pollT = null, tickT = null, polling = false;
  const WAIT_MS = 20000;

  const shown = () => V.route().page === "chat" && el && el.root.isConnected;
  const squash = (t) => String(t || "").replace(/<\/?pasted_content[^>]*>/g, "").replace(/\s+/g, " ").trim();
  const hm = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }); };
  const span = (s) => s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor(s % 3600 / 60)}m` : s >= 60 ? `${Math.floor(s / 60)}m` : `${Math.floor(s)}s`;
  function dayOf(iso) {
    const d = new Date(iso);
    if (isNaN(d)) return null;
    const t = new Date(), y = new Date(); y.setDate(t.getDate() - 1);
    const label = d.toDateString() === t.toDateString() ? "Today" : d.toDateString() === y.toDateString() ? "Yesterday"
      : d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
    return { key: d.toDateString(), label };
  }

  // ---- words with links: bare URLs, [words](url), #N to its task, `code`, **bold**, and our pictures ----
  const IMG_MARK = /\[image: ([^\]\n]+)\]/g;
  const IMG_NAME = /^\d{8}-\d{6}-[0-9a-f]{12}\.(png|jpg)$/;
  function inline(s) {
    const out = [];
    const re = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>()"']+[^\s<>()"'.,;:!?])|(^|[^\w&/#])#(\d{1,6})\b/g;
    let i = 0, m;
    while ((m = re.exec(s))) {
      const lead = m[6] || "";
      out.push(s.slice(i, m.index) + lead);
      if (m[1]) out.push(h("code", m[1].slice(1, -1)));
      else if (m[2]) out.push(h("b", m[2].slice(2, -2)));
      else if (m[3]) out.push(h("a", { href: m[4], target: "_blank", rel: "noopener" }, m[3]));
      else if (m[5]) out.push(h("a", { href: m[5], target: "_blank", rel: "noopener" }, m[5]));
      else out.push(h("a.chat-ref", { href: `#/task/${m[7]}` }, `#${m[7]}`));
      i = m.index + m[0].length;
    }
    out.push(s.slice(i));
    return out.filter(x => x !== "");
  }
  function pictures(s) {
    const out = []; let i = 0, m;
    IMG_MARK.lastIndex = 0;
    while ((m = IMG_MARK.exec(s))) {
      const name = m[1].trim().split("/").pop();
      if (!IMG_NAME.test(name)) continue;
      out.push(...inline(s.slice(i, m.index).replace(/\n$/, "")),
        h("a.chat-pic", { href: "/api/image/" + name, target: "_blank", rel: "noopener", title: "A picture you attached" },
          h("img", { src: "/api/image/" + name, alt: "a picture you attached", loading: "lazy" })));
      i = m.index + m[0].length;
    }
    out.push(...inline(s.slice(i)));
    return out;
  }
  // a little markdown: paragraphs, lists, code blocks, headings as bold lines
  function md(text) {
    const root = h("div.chat-md");
    const lines = String(text || "").replace(/\r/g, "").split("\n");
    let para = [], list = null;
    const endPara = () => { if (para.length) { root.append(h("p", pictures(para.join("\n")))); para = []; } };
    const endList = () => { list = null; };
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i];
      if (/^```/.test(l)) {
        endPara(); endList();
        const code = [];
        for (i++; i < lines.length && !/^```/.test(lines[i]); i++) code.push(lines[i]);
        root.append(h("pre", code.join("\n")));
        continue;
      }
      const ul = /^\s*[-*+]\s+(.*)$/.exec(l), ol = /^\s*(\d+)[.)]\s+(.*)$/.exec(l), hd = /^#{1,6}\s+(.*)$/.exec(l);
      if (ul || ol) {
        endPara();
        const tag = ul ? "ul" : "ol";
        if (!list || list.tagName.toLowerCase() !== tag) { list = h(tag, ol && ol[1] !== "1" ? { start: ol[1] } : null); root.append(list); }
        list.append(h("li", inline(ul ? ul[1] : ol[2])));
      } else if (hd) { endPara(); endList(); root.append(h("p", h("b", inline(hd[1])))); }
      else if (!l.trim()) { endPara(); endList(); }
      else { endList(); para.push(l); }
    }
    endPara();
    return root;
  }
  // "[replying to Varys 08:14: "…"]" before your words: a quiet quote
  const REPLY = /^\[replying to ([^\n":[\]]+?)(?: ([^:\n]+))?: "([^\n]*?)"\](?:\s+|$)/;
  function yourWords(text) {
    const m = REPLY.exec(text);
    const words = m ? text.slice(m[0].length) : text;
    return [m ? h("div.chat-quote", `${m[1]}: ${m[3]}`) : null, h("div.chat-md", h("p", pictures(words.replace(/<\/?pasted_content[^>]*>/g, ""))))];
  }

  // ---- the terminal's words for a run of steps: "Ran 2 shell commands, read 1 file" ----
  const STEP = { Bash: ["ran", "shell command"], BashOutput: ["checked", "shell command"], Read: ["read", "file"], Edit: ["edited", "file"],
    MultiEdit: ["edited", "file"], Write: ["wrote", "file"], Grep: ["searched for", "pattern"], Glob: ["searched for", "pattern"],
    WebFetch: ["fetched", "page"], WebSearch: ["searched the web", null], Agent: ["ran", "agent"], Task: ["ran", "agent"] };
  function stepsText(names) {
    const counts = new Map();
    for (const name of names) {
      const [verb, noun] = STEP[name] || ["used", name.replace(/^mcp__.*?__/, "").replace(/_/g, " ")];
      const k = verb + "|" + noun, c = counts.get(k);
      if (c) c.n++; else counts.set(k, { verb, noun, n: 1, known: !!STEP[name] });
    }
    return V.cap([...counts.values()].map(({ verb, noun, n, known }) => !noun ? verb : known ? `${verb} ${n} ${noun}${n === 1 ? "" : "s"}`
      : `${verb} ${noun}${n > 1 ? ` (${n}×)` : ""}`).join(", "));
  }

  // ---- tasks a message names: a card under it ----
  const STATUS = { running: "Running", queued: "Queued", inbox: "In the inbox", ready: "Ready", approved: "Approved", planning: "Planning",
    plan_ready: "Plan to approve", parked: "Waiting on you", done_check: "Done?", done: "Done", dropped: "Dropped", failed: "Failed",
    stuck: "Stuck", blocked: "Blocked" };
  const refsIn = (text) => [...new Set([...String(text || "").matchAll(/(?:^|[^\w&/#])#(\d{1,6})\b/g)].map(m => Number(m[1])))];
  const taskOf = (id) => { const S = V.state(); return S ? S.tasks.find(t => t.id === id) : null; };
  const needOf = (id) => { const S = V.state(); return S ? S.needs_view.rows.find(r => r.task === id) : null; };
  function taskCard(id) {
    const t = taskOf(id);
    if (!t) return null;
    const r = needOf(id);
    const kind = r ? (r.status === "plan_ready" ? V.KIND.plan : V.KIND[r.kind] || "Step to approve") : null;
    const err = h("p.err", { role: "alert" });
    const acts = [];
    const pa = r && r.primary && r.primary.action;
    if (r && pa && !V.ASKS[pa] && r.risk !== "wide") {
      const b = h("button.btn.primary", { type: "button" }, r.primary.label || "Approve");
      b.addEventListener("click", async () => {
        b.disabled = true; err.textContent = "";
        try { await V.api("/api/act", { action: pa, id: String(id), text: "" }); V.toast(`${V.SETTLED[pa] || "Done"} #${id}.`); V.refresh(); }
        catch (e) { b.disabled = false; err.textContent = e.message; }
      });
      acts.push(b);
    }
    acts.push(h("a.btn.text", { href: `#/task/${id}` }, "Open"));
    const dot = t.status === "running" ? "span.dot.run" : ["failed", "stuck", "blocked"].includes(t.status) ? "span.dot.bad" : "span.dot";
    return h("div.chat-card", { "data-task": String(id) },
      h("div.chat-card-t",
        h("div.chat-card-top", kind ? h("span.tag", kind) : h("span.chat-state", h(dot), STATUS[t.status] || V.cap(String(t.status || ""))),
          h("span.chat-card-id", `#${id}`)),
        h("a.chat-card-title", { href: `#/task/${id}` }, t.title || `Task ${id}`)),
      h("div.actions", acts), err);
  }

  // ---- a sheet edit a message names, waiting for a yes (#51): its cells, and the two answers ----
  const editsIn = (text) => [...new Set([...String(text || "").matchAll(/\bedit #?(\d{1,6})\b/gi)].map(m => Number(m[1])))];
  function editCard(n) {
    const S = V.state(), r = S ? S.needs_view.rows.find(x => V.editOf(x) === n) : null;
    if (!r) return null;
    const loose = r.task == null, id = loose ? r.need : r.task, err = h("p.err", { role: "alert" });
    const press = (label, action, cls) => {
      const b = h("button.btn" + cls, { type: "button" }, label);
      b.addEventListener("click", async () => {
        b.disabled = true; err.textContent = "";
        try { await V.api("/api/act", { action, id: String(id), text: "" }); V.toast(action.endsWith("approve") ? "Approved." : "Nothing changes."); V.refresh(); }
        catch (e) { b.disabled = false; err.textContent = e.message; }
      });
      return b;
    };
    return h("div.chat-card.chat-edit", { "data-edit-card": String(n) }, h("div.chat-card-t", h("span.tag", "Sheet edit, not made by Varys"), V.sheetEdit(n)),
      h("div.actions", press(r.primary.label, loose ? "need-approve" : "approve", ".primary"), press("No", loose ? "need-close" : "decline", "")), err);
  }

  // ---- the conversation as pieces ----
  function pieces() {
    const lines = (C && C.lines) || [];
    const dash = ((C && C.dash) || []).concat(localDash.filter(r => !((C && C.dash) || []).some(d => d.id === r.id)));
    const first = lines.length ? lines[0].at : "";
    const extra = ((C && C.office) || []).filter(o => !first || o.at >= first).map(o => ({ ...o, role: "office" }))
      .concat(dash.filter(d => !first || d.at >= first || d.running).map(d => ({ id: d.id, at: d.at, row: d, role: "dash" })))
      .sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : 0));
    const all = []; let k = 0;
    for (const l of lines) { while (k < extra.length && l.at && extra[k].at < l.at) all.push(extra[k++]); all.push(l); }
    all.push(...extra.slice(k));
    // runs of steps fold into one line; runs of back-office rows into one
    const out = [];
    for (const l of all) {
      const prev = out[out.length - 1];
      if (l.role === "tool") {
        const name = String(l.text || "").split(":")[0];
        if (prev && prev.kind === "steps") { prev.names.push(name); prev.details.push(l.text); }
        else out.push({ kind: "steps", id: l.id, at: l.at, names: [name], details: [l.text] });
      } else if (l.role === "office") {
        if (prev && prev.kind === "office") prev.rows.push(l); else out.push({ kind: "office", id: l.id, at: l.at, rows: [l] });
      } else out.push({ kind: l.role, ...l });
    }
    return out;
  }
  const avatar = () => h("img.chat-av", { src: "/v/varys-icon.jpg", alt: "", width: 22, height: 22 });
  function varysBubble(text, meta, extra) {
    return h("div.chat-msg.varys", avatar(), h("div.chat-bubble", md(text), h("div.chat-meta", meta), extra || null));
  }
  function block(b) {
    if (b.kind === "you") {
      return h("div.chat-msg.you", h("div.chat-bubble", yourWords(b.text),
        h("div.chat-meta", b.mid_turn ? h("span.chat-mid", { title: "Sent while Varys was working; it read this between two steps" }, "read while working, ") : null, hm(b.at))));
    }
    if (b.kind === "godfather") {
      const cards = editsIn(b.text).slice(0, 3).map(editCard).concat(refsIn(b.text).slice(0, 3).map(taskCard)).filter(Boolean);
      return varysBubble(b.text, `${b.who || "Varys"}, ${hm(b.at)}`, cards.length ? h("div.chat-cards", cards) : null);
    }
    if (b.kind === "steps") return h("div.chat-sys.chat-steps", { title: b.details.join("\n") }, h("span.chat-sys-t", stepsText(b.names)), h("time", hm(b.at)));
    if (b.kind === "queue") {
      const t = String(b.text || "").replace(/^\[queue\]\s*/, "");
      return h("div.chat-sys", { title: t }, h("span.chat-sys-k", "Timer"), h("span.chat-sys-t", t), h("time", hm(b.at)));
    }
    if (b.kind === "office") {
      const last = b.rows[b.rows.length - 1];
      return h("details.chat-sys.chat-office", h("summary", h("span.chat-sys-k", "Back office"),
        h("span.chat-sys-t", `handled ${b.rows.length} ${V.plural(b.rows.length, "thing", "things")} quietly`), h("time", hm(last.at))),
        h("div.chat-office-rows", b.rows.map(r => h("div", h("time", hm(r.at)), " ", inline(String(r.text || ""))))));
    }
    if (b.kind === "command") {
      return h("div.chat-sys", h("span.chat-sys-k", "Command"), h("span.chat-sys-t", h("code", b.text + (b.args ? " " + b.args : "")), " was run at the desk or in the Claude app"),
        h("time", hm(b.at)));
    }
    if (b.kind === "dash") return dashBlock(b.row);
    if (b.text) return varysBubble(b.text, `${V.cap(String(b.kind))}, ${hm(b.at)}`);
    return null;
  }
  // a slash command you typed, and the answer this computer gave (no Varys turn)
  function dashBlock(r) {
    const btn = (label, fn, cls) => { const b = h("button.btn" + (cls || ""), { type: "button" }, label);
      b.addEventListener("click", async () => { b.disabled = true; try { await fn(); } finally { b.disabled = false; } }); return b; };
    const out = [];
    if (r.running) out.push(h("p.chat-dash-out", "Running…"));
    else if (r.kind === "confirm") {
      const n = (r.steps || []).length;
      out.push(h("p.chat-dash-out", h("b", r.ask)), r.title ? h("p.chat-dash-out", r.title) : null,
        ...(r.steps || []).map(s => h("div.chat-dash-step", h("span.tag", V.KIND[s.kind] || s.kind), h("span", s.ask || s.text || ""),
          s.touches ? h("span.chat-dash-m", "Reaches: " + s.touches) : null, s.undo ? h("span.chat-dash-m", "Undo: " + s.undo) : null)));
      out.push(r.done ? h("p.chat-dash-out", r.done === "approved" ? "You approved it." : r.done === "not now" ? "Not now: nothing was approved." : "Tried: the answer is below.")
        : h("div.actions.chat-left", btn(n > 1 ? `Approve the ${n} steps` : "Approve the step", () => runSlash(r.said, { confirmed: r.id }), ".primary"),
          btn("Not now", async () => { try { await V.api("/api/slash", { dismiss: r.id }); } catch (e) { V.toast(e.message); } lastKey = ""; load(); }, ".text")));
    } else if (r.kind === "needs") {
      out.push(h("p.chat-dash-out", r.out));
      if ((r.rows || []).length) out.push(h("div.chat-dash-list", r.rows.map(x => h("div.chat-dash-row",
        h("span.chat-card-id", x.task ? `#${x.task}` : `need ${x.need}`), h("span.chat-dash-t", x.ask || x.title || ""),
        x.task ? h("a.btn.text", { href: `#/task/${x.task}` }, "Open") : null))));
    } else if (r.kind === "help") {
      out.push(h("p.chat-dash-out", r.out), h("div.chat-help", (r.rows || []).map(c => [h("code", `/${c.name}${c.args ? " " + c.args : ""}`), h("span", c.what)])));
    } else if (r.kind === "lines") out.push(h("pre.chat-dash-pre", r.out));
    else out.push(h("p.chat-dash-out", inline(String(r.out || ""))));
    if (r.open) out.push(h("div.actions.chat-left", btn(r.open.label || "Open", async () => openWhat(r.open))));
    return h("div.chat-dash" + (r.ok === false ? ".bad" : ""), { "data-slash": r.id },
      r.follow ? null : h("div.chat-msg.you", h("div.chat-bubble", h("div.chat-md", h("p", h("code", r.said))), h("div.chat-meta", hm(r.at)))),
      h("div.chat-dash-box", h("div.chat-dash-hd", h("span", "Answered here"), r.ran ? h("code", r.ran) : null, h("time", hm(r.at))), out));
  }
  function openWhat(o) {
    if (!o) return;
    const to = { settings: "#/settings", stats: "#/stats", pins: "#/home" }[o.what] || (o.what === "task" && o.id != null ? `#/task/${o.id}` : null);
    if (to) location.hash = to;
  }

  // ---- drawing ----
  function render() {
    if (!el) return;
    const log = el.log, stick = pinned;
    let hold = null;
    if (!stick) {
      const lt = log.getBoundingClientRect().top;
      const n = [...log.children].find(c => c.getBoundingClientRect().bottom > lt + 1);
      if (n) hold = { key: n.dataset.k, dy: n.getBoundingClientRect().top - lt };
    }
    const kids = [];
    let day = null;
    const ps = pieces();
    for (const b of ps) {
      const d = dayOf(b.at);
      if (d && d.key !== day) { day = d.key; kids.push(h("div.chat-day", { "data-k": "day:" + d.key }, h("span", d.label))); }
      const n = block(b);
      if (n) { n.dataset.k = b.kind + ":" + b.id; kids.push(n); }
    }
    for (const p of pending) {
      const state = p.state === "queued" ? h("div.chat-wait", "Varys has this; it reads it after its current step.")
        : p.state === "unconf" ? h("div.chat-wait.bad", `Not confirmed: Varys hasn't shown this after ${WAIT_MS / 1000} s. `,
          h("button.btn.text", { type: "button", onclick: () => { p.state = "sending"; p.shown = Date.now(); render(); deliver(p, true); } }, "Resend"),
          h("button.btn.text", { type: "button", onclick: () => { pending = pending.filter(q => q !== p); render(); } }, "Dismiss")) : null;
      kids.push(h("div.chat-msg.you.chat-pending", { "data-k": "p:" + p.id, "data-state": p.state }, h("div.chat-bubble", yourWords(p.text),
        h("div.chat-meta", p.state === "queued" ? `queued, ${hm(new Date(p.shown))}` : p.state === "unconf" ? hm(new Date(p.shown)) : `sending… ${hm(new Date(p.shown))}`), state)));
    }
    for (const m of (C && C.outbox) || []) {
      const why = C.shutdown ? "Varys is shut down; it goes out once you start it."
        : C.stuck && C.stuck.waiting ? "Varys is waiting on your answer below. This goes to it right after."
        : C.draft ? "Something is half-typed in Varys's prompt at the desk; it goes once that's sent or cleared."
        : "Varys is starting.";
      kids.push(h("div.chat-msg.you.chat-pending", { "data-k": "o:" + m.id, "data-outbox": String(m.id) }, h("div.chat-bubble", yourWords(m.text),
        h("div.chat-meta", "waiting to send"), h("div.chat-wait", why + " ", h("button.btn.text", { type: "button", onclick: () => cancel(m.id) }, "Cancel")))));
    }
    if (live) { el.liveNode = liveBubble(); kids.push(el.liveNode); } else el.liveNode = null;
    if (!kids.length) kids.push(h("div.chat-empty", C ? "No conversation yet. Tell Varys what you need." : "Reading the conversation…"));
    selfAt = Date.now();
    log.replaceChildren(...kids);
    if (stick) toEnd();
    else if (hold) {
      const n = [...log.children].find(c => c.dataset.k === hold.key);
      if (n) { log.scrollTop += n.getBoundingClientRect().top - log.getBoundingClientRect().top - hold.dy; lastTop = log.scrollTop; }
    }
    paintPill();
    paintNow();
    paintAside();
  }
  function liveBubble() {
    const n = h("div.chat-msg.varys.chat-live", { "data-k": "live:" + live.mid }, avatar(),
      h("div.chat-bubble", md(live.text.replace(/\s+$/, "")), h("div.chat-meta", live.final ? `Varys, ${hm(new Date())}` : "Varys, writing…")));
    if (!live.final) { const ps = n.querySelectorAll(".chat-md > *"); const last = ps[ps.length - 1]; if (last) (last.lastElementChild && last.tagName.match(/^[OU]L$/) ? last.lastElementChild : last).append(h("span.chat-caret")); }
    return n;
  }
  function paintLive() {
    if (!el || !live) return;
    const n = liveBubble();
    if (el.liveNode && el.liveNode.isConnected) el.liveNode.replaceWith(n); else { el.log.querySelector(".chat-empty")?.remove(); el.log.append(n); }
    el.liveNode = n;
    paintNow();
    if (pinned) toEnd(); else paintPill();
  }

  // ---- the line under the log: what Varys is doing, Stop; a dialog it waits on ----
  function stateWords() {
    if (!C) return ["Reading…", ""];
    if (C.shutdown) return ["Shut down", "bad"];
    if (C.stuck && C.stuck.waiting) return ["Waiting on you", "you"];
    return ({ down: ["Not running", "bad"], starting: ["Starting", ""], idle: ["Idle, listening", "ok"], busy: ["Working", "run"] })[C.state] || [V.cap(String(C.state || "unknown")), ""];
  }
  function paintNow() {
    if (!el) return;
    const [words, k] = stateWords();
    el.status.replaceChildren(...[h("span.dot" + (k === "run" ? ".run" : k === "bad" ? ".bad" : "") + (k === "you" ? ".chat-you" : "")), words,
      C && C.context && C.context.pct != null ? h("span.chat-ctx", `, context ${C.context.pct}%`) : null].filter(Boolean));
    // busy: the step it is in, with how long it has run, and Stop
    const busy = (C && C.state === "busy" && !(C.stuck && C.stuck.waiting)) || (live && !live.final);
    if (!busy) el.now.replaceChildren();
    else {
      const a = C.activity, wk = C.stuck && C.stuck.working;
      const secs = a ? Math.floor((a.secs || 0) + (Date.now() - activityAt) / 1000) : wk ? Math.floor(wk.secs + (Date.now() - activityAt) / 1000) : null;
      const label = a ? a.label : wk ? wk.doing || "a long step" : live && !live.final ? "Varys is writing" : "Varys is thinking";
      if (el.now.dataset.label === label + "|" + (a && a.bg) && el.now.firstChild) {
        const t = el.now.querySelector(".chat-now-t"); if (t) t.textContent = secs >= 3 ? span(secs) : "";
      } else {
        el.now.dataset.label = label + "|" + (a && a.bg);
        el.now.replaceChildren(h("span.chat-spin", icon("spin")), h("span.chat-now-l", { title: label }, label),
          a && a.n > 1 ? h("span.chat-now-m", ` +${a.n - 1} more`) : null, h("span.chat-now-t", secs >= 3 ? span(secs) : ""),
          h("span.grow"),
          a && a.bg ? h("button.btn.text", { type: "button", onclick: background }, "Move to background") : null,
          h("button.btn.chat-stopbtn", { type: "button", onclick: interrupt }, icon("stop"), "Stop"));
      }
    }
    paintStuck();
  }
  function paintStuck() {  // #43: the prompt Varys is on, over the box (prompt.js)
    const w = C && C.stuck && C.stuck.waiting, key = V.promptKey(w);
    if (el.stuck.dataset.key === key) { const age = el.stuck.querySelector(".pcard-age"); if (age && w) age.textContent = w.since >= 20 ? "for " + span(w.since) : ""; return; }
    el.stuck.dataset.key = key;
    el.stuck.hidden = !w;
    el.stuck.replaceChildren(...(w ? [V.promptCard(w, { after: load })] : []));
  }
  // "yes" when it isn't clear to what: the card says so, the words stay in the box
  function pickAbove(why) {
    const e = el && !el.stuck.hidden && el.stuck.querySelector(".err");
    if (e) e.textContent = why; else V.toast(why);
  }

  // ---- the right side (desk): tasks this chat named, and Varys now ----
  function paintAside() {
    if (!el) return;
    const S = V.state();
    const lines = (C && C.lines) || [];
    const ids = [];
    for (let i = lines.length - 1; i >= 0 && ids.length < 8; i--) {
      if (lines[i].role !== "godfather" && lines[i].role !== "you") continue;
      for (const id of refsIn(lines[i].text)) if (!ids.includes(id) && taskOf(id)) ids.push(id);
    }
    const rows = ids.slice(0, 8).map(id => { const t = taskOf(id), you = !!needOf(id);
      return h("a.chat-side-row", { href: `#/task/${id}`, title: STATUS[t.status] || t.status },
        h("span.chat-card-id", `#${id}`), h("span.chat-side-t", t.title), you ? h("span.chat-sig", { "aria-label": "waits on you" }) : h("span.dot" + (t.status === "running" ? ".run" : ""))); });
    const now = [];
    const [words] = stateWords();
    now.push(words);
    if (C && C.activity && C.state === "busy") now.push(C.activity.label);
    const ses = S && S.godfather && S.godfather.session;
    if (ses && ses.account) now.push(`Front session on account ${ses.account}`);
    if (C && C.context && C.context.pct != null) now.push(`Context ${C.context.pct}% used`);
    const oh = S && S.off_hours;
    if (oh && oh.on && oh.label) now.push(`Off hours ${oh.label}${oh.state ? `, ${oh.state}` : ""}`);
    const running = S ? S.tasks.filter(t => t.status === "running").length : 0;
    if (S) now.push(running ? `${V.cap(V.num(running))} ${V.plural(running, "task", "tasks")} running` : "No task running");
    el.aside.replaceChildren(
      h("section.chat-side-sec", h("h2", "Named in this chat"), rows.length ? h("div.chat-side-list", rows) : h("p.chat-side-p", "No task yet.")),
      h("section.chat-side-sec", h("h2", "Varys now"), now.map(t => h("p.chat-side-p", t))));
  }

  // ---- scroll: follow the newest while at the bottom ----
  const AT_END = 24;
  const gap = () => el.log.scrollHeight - el.log.scrollTop - el.log.clientHeight;
  let selfAt = 0;  // when this page last moved the log itself: a scroll event from that is not the reader going up
  function toEnd() { selfAt = Date.now(); el.log.scrollTop = el.log.scrollHeight; lastTop = el.log.scrollTop; seenCount = countLines(); paintPill(); }
  const countLines = () => ((C && C.lines) || []).filter(l => l.role !== "you").length + (live ? 1 : 0);
  function paintPill() {
    if (!el) return;
    const n = pinned ? 0 : Math.max(0, countLines() - seenCount);
    el.pill.hidden = !n;
    el.pill.textContent = n > 1 ? `↓ ${n} new messages` : "↓ New message";
  }
  const letGo = () => { if (pinned) { pinned = false; seenCount = countLines(); } };

  // ---- reading ----
  async function load() {
    if (polling) return;
    polling = true;
    try {
      const since = pending.reduce((m, p) => p.sentAt != null && (m == null || p.sentAt < m) ? p.sentAt : m, null);
      const j = await V.api("/api/chat" + (since == null ? "" : `?since=${encodeURIComponent(new Date(since - 5000).toISOString())}`));
      C = j; activityAt = Date.now();
      settle(j);
      if (j.dash) localDash = localDash.filter(r => r.running || !j.dash.some(d => d.id === r.id));
      liveSettle(j.lines || []);
      const S = V.state();
      const lines = j.lines || [];
      const key = JSON.stringify([lines.length, lines.length && lines[lines.length - 1].id, j.state, j.stuck && j.stuck.waiting && j.stuck.waiting.sig,
        pending.map(p => p.id + p.state), (j.outbox || []).map(m => m.id), j.shutdown, j.draft, (j.office || []).length, j.dash && j.dash.map(d => d.id + (d.done || "")),
        localDash.map(d => d.id), live && live.mid, S && S.tasks.map(t => t.id + t.status).join(), S && S.needs_view.rows.map(r => r.key).join(), JSON.stringify(j.links || {}).length]);
      if (key !== lastKey) { lastKey = key; render(); } else paintNow();
    } catch (e) {
      if (el) el.status.replaceChildren(h("span.dot.bad"), "Can't reach Varys: " + e.message);
    } finally { polling = false; }
  }
  // a message on its way is done once it shows up in the conversation
  function settle(j) {
    const heard = (j.lines || []).filter(l => l.role === "you" || l.role === "queue").concat(j.heard || []), used = new Set();
    const held = new Map();
    for (const t of j.queued || []) held.set(squash(t), (held.get(squash(t)) || 0) + 1);
    const now = Date.now();
    pending = pending.filter(p => {
      if (p.sentAt != null) {
        const i = heard.findIndex((l, n) => !used.has(n) && squash(l.text).endsWith(p.key) && Date.parse(l.at) >= p.sentAt - 5000);
        if (i >= 0) { used.add(i); return false; }
      }
      if (held.get(p.key) > 0) { held.set(p.key, held.get(p.key) - 1); p.state = "queued"; p.seen = now; }
      else if (now - p.seen > WAIT_MS) p.state = "unconf";
      return true;
    });
  }
  function liveSettle(lines) {
    if (!live) return;
    const want = squash(live.text), now = Date.now();
    const i = live.base ? lines.findIndex(l => l.id === live.base) : -1;
    const fresh = i >= 0 ? lines.slice(i + 1) : lines.slice(-4);
    const hit = fresh.some(l => l.role === "godfather" && squash(l.text).startsWith(want.slice(0, 200)));
    if (hit || (live.final && now - live.finalAt > 20000) || (!live.final && now - live.seenAt > 150000)) {
      liveDone.push(live.mid); if (liveDone.length > 8) liveDone.shift();
      live = null;
    }
  }
  function onLive(e) {
    let d; try { d = JSON.parse(e.data); } catch (x) { return; }
    if (!d || !d.mid || typeof d.text !== "string" || !d.text.trim()) return;
    if (!live || live.mid !== d.mid) {
      if (d.final || liveDone.includes(d.mid)) return;
      const lines = (C && C.lines) || [];
      live = { mid: d.mid, text: d.text, final: false, seenAt: Date.now(), base: lines.length ? lines[lines.length - 1].id : "" };
    } else {
      if (d.text.length < live.text.length && !d.final) return;
      live.text = d.text; live.seenAt = Date.now();
      if (d.final && !live.final) { live.final = true; live.finalAt = Date.now(); }
    }
    if (!shown()) return;
    lastKey = "";
    paintLive();
    if (live && live.final) load();
  }

  // ---- sending ----
  async function send() {
    if (el.mic.active()) { el.mic.finish(); return; }  // #36: Enter or Send while the mic listens is the second tap
    el.mic.clear();
    const words = el.input.value.trim();
    await attReady();
    const pics = el.att.filter(a => a.path).map(a => `[image: ${a.path}]`);
    const text = [words, ...pics].filter(Boolean).join("\n");
    if (!text) return;
    el.input.value = ""; grow(); closeMenu();
    el.att = []; paintAtt();
    pinned = true;
    if (/^\s*\//.test(text) && await runSlash(text)) return;
    const p = { id: ++seq, text, key: squash(text), sentAt: null, shown: Date.now(), seen: Date.now(), state: "sending" };
    pending.push(p); lastKey = ""; render();
    await deliver(p, false);
  }
  async function deliver(p, again) {
    try {
      const w = C && C.stuck && C.stuck.waiting;
      const j = await V.api("/api/chat", { text: p.text, ...(w ? { prompt: w.sig } : {}) });
      if (j.answered) { pending = pending.filter(q => q !== p); V.toast(j.out); lastKey = ""; render(); load(); setTimeout(load, 1200); return; }
      if (j.prompt && !(w && C.stuck.waiting)) V.toast(j.why);  // the prompt isn't on this page yet
      if (j.queued) pending = pending.filter(q => q !== p);  // it waits in the outbox, drawn from C.outbox
      else { if (j.text) p.key = squash(j.text); if (p.sentAt == null) p.sentAt = j.at ? Date.parse(j.at) : Date.now(); }
    } catch (e) {
      if (again) p.state = "unconf";
      else { pending = pending.filter(q => q !== p); if (el && !el.input.value) { el.input.value = p.text; grow(); } }
      if (e.data && e.data.pick) { lastKey = ""; render(); await load(); pickAbove(e.message); return; }
      V.toast(e.message || "Not sent");
    }
    lastKey = ""; render(); load(); setTimeout(load, 1200);
  }
  async function runSlash(text, extra) {
    const wait = { id: "sl-wait-" + (++seq), said: text, running: true, at: new Date().toISOString(), follow: !!(extra && extra.confirmed) };
    localDash.push(wait); lastKey = ""; render();
    let j;
    try { j = await V.api("/api/slash", { text, ...(extra || {}) }); } catch (e) { j = { error: e.message }; }
    localDash = localDash.filter(r => r !== wait);
    if (j.pass) { lastKey = ""; render(); return false; }
    if (j.row) localDash.push(j.row); else V.toast(j.error || "That did not work");
    if (j.open) openWhat(j.open);
    if (j.ok) V.soon();
    lastKey = ""; load();
    return true;
  }
  async function cancel(id) {
    try { await V.api("/api/chat/cancel", { id }); V.toast("Cancelled."); } catch (e) { V.toast(e.message); }
    lastKey = ""; load();
  }
  async function interrupt() {
    try { await V.api("/api/chat/interrupt", {}); V.toast("Stopped. The conversation stays."); } catch (e) { V.toast(e.message); }
    load();
  }
  async function background() {
    try { const j = await V.api("/api/chat/background", {}); V.toast(j.out || "Moved to the background."); } catch (e) { V.toast(e.message); }
    load();
  }

  // ---- pictures: paste, drop, or the clip ----
  async function asPng(f) {
    if (/^image\/(png|jpeg)$/.test(f.type)) return f;
    const bmp = await createImageBitmap(f);
    const c = document.createElement("canvas"); c.width = bmp.width; c.height = bmp.height;
    c.getContext("2d").drawImage(bmp, 0, 0);
    return await new Promise(r => c.toBlob(r, "image/png"));
  }
  function addPicture(f) {
    if (!f || !/^image\//.test(f.type)) return;
    const a = { name: f.name || "picture", url: URL.createObjectURL(f), path: null, busy: true };
    el.att.push(a); paintAtt();
    (async () => {
      try {
        const blob = await asPng(f);
        const r = await fetch("/api/image", { method: "POST", headers: { "Content-Type": blob.type, "X-Varys-Token": window.VARYS.token }, body: blob });
        const j = await r.json().catch(() => ({}));
        if (!r.ok || !j.ok) throw new Error(j.error || "not saved");
        a.path = j.path;
      } catch (e) { V.toast("Picture not attached: " + e.message); el.att = el.att.filter(x => x !== a); }
      a.busy = false; paintAtt();
    })();
  }
  async function attReady() { for (let n = 0; n < 200 && el.att.some(a => a.busy); n++) await new Promise(r => setTimeout(r, 100)); }
  function paintAtt() {
    el.attRow.hidden = !el.att.length;
    el.attRow.replaceChildren(...el.att.map(a => h("span.chat-chip" + (a.busy ? ".busy" : ""), { title: a.name },
      h("img", { src: a.url, alt: a.name }),
      h("button.chat-chip-x", { type: "button", "aria-label": "Remove the picture", onclick: () => { el.att = el.att.filter(x => x !== a); paintAtt(); } }, icon("x")))));
  }

  // ---- the slash menu: "/" then letters ----
  let menuAt = 0, menuItems = [];
  async function slashMenu() {
    const v = el.input.value;
    const m = /^\/(\S*)$/.exec(v);
    if (!m) return closeMenu();
    if (!slashCmds) slashCmds = V.api("/api/slash").then(j => j.commands || [], () => { slashCmds = null; return []; });
    const cmds = await slashCmds;
    if (el.input.value !== v) return;  // typed on meanwhile: the newer call draws
    const q = m[1].toLowerCase();
    menuItems = cmds.filter(c => c.name.toLowerCase().startsWith(q)).concat(cmds.filter(c => !c.name.toLowerCase().startsWith(q) && c.name.toLowerCase().includes(q)));
    if (!menuItems.length) return closeMenu();
    menuAt = Math.min(menuAt, menuItems.length - 1);
    el.menu.hidden = false;
    el.menu.replaceChildren(...menuItems.map((c, i) => h("div.chat-menu-row", { role: "option", "aria-selected": i === menuAt ? "true" : "false",
      onmousedown: (e) => { e.preventDefault(); pick(i); } }, h("code", "/" + c.name + (c.args ? " " + c.args : "")), h("span", c.what))));
    const sel = el.menu.children[menuAt]; if (sel) sel.scrollIntoView({ block: "nearest" });
  }
  function closeMenu() { if (el) { el.menu.hidden = true; el.menu.replaceChildren(); } menuItems = []; menuAt = 0; }
  function pick(i) {
    const c = menuItems[i]; if (!c) return;
    el.input.value = "/" + c.name + (c.args ? " " : "");
    closeMenu(); grow(); el.input.focus();
  }
  function grow() { const t = el.input; t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 180) + "px"; }

  // ---- the phone: the page is the height left between the head and the tab bar ----
  function fit() {
    if (!el) return;
    const phone = matchMedia("(max-width: 720px)").matches;
    if (!phone) { el.root.style.height = ""; return; }
    const tb = document.querySelector(".tabbar"), mh = document.querySelector(".mobilehead");
    const vv = window.visualViewport ? window.visualViewport.height : window.innerHeight;
    const kb = window.visualViewport ? window.innerHeight - vv : 0;  // a soft keyboard: the tab bar sits under it
    const bottom = kb > 80 ? 0 : (tb ? tb.offsetHeight : 0);
    el.root.style.height = Math.max(240, vv - (mh ? mh.offsetHeight : 0) - bottom) + "px";
    if (pinned) toEnd();
  }

  // ---- the poll: only while this page is on screen ----
  function poll() {
    clearTimeout(pollT);
    if (!shown()) { pollT = null; return; }
    pollT = setTimeout(async () => {
      if (!shown()) { pollT = null; return; }
      if (!document.hidden) await load();
      poll();
    }, C && (C.state === "busy" || pending.length || (C.outbox || []).length) ? 1000 : 2500);
  }

  // one stream for every page: listen once, act only while the chat is shown
  const nudge = () => { if (shown()) load(); };
  for (const ev of ["line", "tool", "state", "stuck"]) V.on(ev, nudge);
  V.on("live", (e) => onLive(e));
  window.addEventListener("resize", fit);
  if (window.visualViewport) window.visualViewport.addEventListener("resize", fit);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && shown()) load(); });

  // ---- the limits (#25): Varys's account's 5-hour window and week, as two rings left of Send ----
  // Quiet grey under 70%, --warn from 70%, --bad from the window's stop line (its launch cap: past it the queue starts
  // nothing new on that account). Hover, or a click or tap, opens the numbers and when they reset; Escape or a tap
  // elsewhere closes them. No reading (signed out, not read yet): no rings.
  const WARN_AT = 70;
  let useHover = false, usePinned = false;
  const level = (p, cap) => (p >= cap ? "stop" : p >= WARN_AT ? "warn" : "ok");
  const resetText = (iso) => { const t = Date.parse(iso || ""); if (!isFinite(t)) return "";
    return t - Date.now() < 20 * 3600e3 ? hm(iso) : `${new Date(t).toLocaleDateString("en-GB", { weekday: "short" })} ${hm(iso)}`; };
  function ring(win, p, lvl) {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 16 16"); s.setAttribute("class", "chat-ring"); s.setAttribute("aria-hidden", "true");
    s.dataset.win = win; s.dataset.level = lvl;
    s.innerHTML = `<circle class="track" cx="8" cy="8" r="6"/><circle class="arc" cx="8" cy="8" r="6" pathLength="100" stroke-dasharray="${p} 100"/>`;
    return s;
  }
  function paintUseCard() {
    if (!el || !el.use) return;
    const open = !el.use.hidden && (useHover || usePinned);
    el.useCard.hidden = !open;
    el.use.setAttribute("aria-expanded", String(open));
  }
  function drawUsage(S) {
    if (!el || !el.use) return;
    const accts = (S && S.accounts) || [];
    const a = accts.find(x => x.godfather) || accts[0];
    const u = (a && a.usage) || {};
    if (!a || !u.ok || u.five_hour == null || u.seven_day == null) { el.use.hidden = true; paintUseCard(); return; }
    const caps = a.caps || {};
    const c5 = Math.round((caps.five_hour || {}).launch ?? a.launch_cap ?? 85);
    const c7 = Math.round((caps.seven_day || {}).launch ?? c5);
    const f = Math.max(0, Math.min(100, Math.round(u.five_hour))), w = Math.max(0, Math.min(100, Math.round(u.seven_day)));
    const l5 = level(f, c5), l7 = level(w, c7);
    el.use.hidden = false;
    el.use.setAttribute("aria-label", `Claude limits on ${a.name}: 5-hour window ${f}%, week ${w}%`);
    el.use.replaceChildren(ring("five", f, l5), ring("week", w, l7));
    const row = (name, p, lvl, iso) => { const r = resetText(iso);
      return h("div.chat-use-row", h("span", name), h("span.v" + (lvl === "ok" ? "" : "." + lvl), `${p}%`), h("span.r", r ? `resets ${r}` : "")); };
    const past = l5 === "stop" ? c5 : l7 === "stop" ? c7 : null;
    const line = past != null ? h("div.chat-use-line.stop", `past ${past}%: no new tasks on ${a.name}`)
      : h("div.chat-use-line", `new tasks stop on ${a.name} at ${c5 === c7 ? c5 + "%" : `${c5}% (week ${c7}%)`}`);
    el.useCard.replaceChildren(h("b", `Account ${a.name}`), row("5-hour", f, l5, u.five_hour_resets), row("Week", w, l7, u.seven_day_resets), line);
    paintUseCard();
  }
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && el && el.useCard && !el.useCard.hidden) { useHover = usePinned = false; paintUseCard(); } });
  document.addEventListener("pointerdown", (e) => {
    if (!el || !el.use || !usePinned || el.use.contains(e.target) || el.useCard.contains(e.target)) return;
    useHover = usePinned = false; paintUseCard();
  });

  V.page("chat", {
    title: "Chat",
    render(main) {
      const input = h("textarea.chat-input", { rows: 1, placeholder: matchMedia("(max-width: 720px)").matches ? "Message Varys" : "Tell Varys what you need", "aria-label": "Message Varys", enterkeyhint: "send" });
      const file = h("input", { type: "file", accept: "image/*", multiple: true, hidden: true, tabindex: "-1" });
      const status = h("span.chat-status", { "aria-live": "polite" });
      const log = h("div.chat-log", { role: "log", "aria-label": "The conversation with Varys", tabindex: "0" });
      const pill = h("button.btn.chat-pill", { type: "button", hidden: true, onclick: () => { pinned = true; toEnd(); } });
      const now = h("div.chat-now", { role: "status" });
      const stuck = h("div.chat-ask", { role: "alert", hidden: true, "data-key": "" });
      const menu = h("div.chat-menu", { role: "listbox", hidden: true, "aria-label": "Commands" });
      const attRow = h("div.chat-att", { hidden: true });
      const sendBtn = h("button.btn.primary.chat-send", { type: "submit", "aria-label": "Send" }, h("span.chat-send-l", "Send"), icon("up"));
      const useCard = h("div.chat-use-card", { id: "chat-use-card", hidden: true });
      const use = h("button.chat-use", { type: "button", hidden: true, "aria-expanded": "false", "aria-controls": "chat-use-card",
        onclick: () => { usePinned = !usePinned; if (!usePinned) useHover = false; paintUseCard(); },
        onmouseenter: () => { useHover = true; paintUseCard(); }, onmouseleave: () => { useHover = false; paintUseCard(); } });
      const hint = h("p.chat-hint", "Enter sends, Shift+Enter adds a line, / opens commands, ", h("b", "Alt+M"), " speaks. Varys reads pictures you paste or drop.");
      const mic = V.chatMic({ input, hint, grow, send: () => send() });  // #36: the mic beside Send (chat-mic.js)
      const box = h("div.chat-box",
        h("button.btn.text.chat-clip", { type: "button", "aria-label": "Attach a picture", title: "Attach a picture (or paste one, or drop it here)", onclick: () => file.click() }, icon("clip")),
        input, mic.time, mic.cancel, use, mic.btn, sendBtn, file);
      mic.place(box);
      const form = h("form.chat-form", { onsubmit: (e) => { e.preventDefault(); send(); } },
        menu, attRow, useCard, box);
      const aside = h("aside.chat-side", { "aria-label": "About this chat" });
      const root = h("div.chat",
        h("div.chat-main",
          h("div.chat-head", h("h1", "Chat"), status),
          h("div.chat-logwrap", log, pill),
          h("div.chat-foot", now, stuck, mic.note, form, hint)),
        aside);
      main.append(root);
      el = { root, log, pill, now, stuck, status, input, menu, attRow, aside, use, useCard, mic, att: [], liveNode: null };
      useHover = usePinned = false;
      drawUsage(V.state());
      pinned = true; lastKey = "";

      log.addEventListener("scroll", () => {
        const top = log.scrollTop;
        if (gap() < AT_END) { pinned = true; seenCount = countLines(); }
        else if (top < lastTop - 1 && Date.now() - selfAt > 400) letGo();
        lastTop = top; paintPill();
      }, { passive: true });
      log.addEventListener("wheel", (e) => { if (e.deltaY < 0 && log.scrollTop > 0) letGo(); }, { passive: true });
      log.addEventListener("touchmove", () => { if (gap() >= AT_END) letGo(); }, { passive: true });
      log.addEventListener("keydown", (e) => { if (/^(PageUp|ArrowUp|Home)$/.test(e.key)) letGo(); });
      if (window.ResizeObserver) new ResizeObserver(() => { if (pinned && el && el.log === log) toEnd(); }).observe(log);

      input.addEventListener("keydown", (e) => {
        if (menuItems.length && !el.menu.hidden) {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); menuAt = (menuAt + (e.key === "ArrowDown" ? 1 : -1) + menuItems.length) % menuItems.length; slashMenu(); return; }
          if (e.key === "Tab") { e.preventDefault(); pick(menuAt); return; }
          if (e.key === "Escape") { e.preventDefault(); closeMenu(); return; }
          if (e.key === "Enter" && !e.shiftKey && el.input.value.trim() !== "/" + menuItems[menuAt].name) { e.preventDefault(); pick(menuAt); return; }
        }
        if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
      });
      input.addEventListener("input", () => { grow(); slashMenu(); });
      input.addEventListener("blur", () => setTimeout(closeMenu, 150));
      const pics = (dt) => [...((dt && dt.files) || [])].filter(f => /^image\//.test(f.type));
      input.addEventListener("paste", (e) => { const fs = pics(e.clipboardData); if (fs.length) { e.preventDefault(); fs.forEach(addPicture); } });
      form.addEventListener("dragover", (e) => { if ([...((e.dataTransfer && e.dataTransfer.types) || [])].includes("Files")) { e.preventDefault(); form.classList.add("over"); } });
      form.addEventListener("dragleave", (e) => { if (!form.contains(e.relatedTarget)) form.classList.remove("over"); });
      form.addEventListener("drop", (e) => { form.classList.remove("over"); const fs = pics(e.dataTransfer); if (fs.length) { e.preventDefault(); fs.forEach(addPicture); } });
      file.addEventListener("change", () => { [...file.files].forEach(addPicture); file.value = ""; });

      render();
      fit();
      requestAnimationFrame(fit);
      if (document.fonts) document.fonts.ready.then(() => { if (pinned && el && el.log === log) toEnd(); });
      load().then(() => { if (el && el.log === log) toEnd(); });
      poll();
      clearInterval(tickT);
      tickT = setInterval(() => { if (!shown()) { clearInterval(tickT); tickT = null; return; } if (!document.hidden) paintNow(); }, 1000);
      // words another page handed over ("Ask Varys" on Lists and Home)
      const draft = sessionStorage.getItem("varys-chat-draft");
      if (draft) { sessionStorage.removeItem("varys-chat-draft"); input.value = draft; grow(); input.focus(); }
      else if (!matchMedia("(hover: none)").matches) input.focus();
    },
    state(S) { if (!shown()) return; drawUsage(S); lastKey = ""; load(); },
  });
})();
