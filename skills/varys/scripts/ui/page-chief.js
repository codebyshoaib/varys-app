// page-chief.js: the chief of staff's page (#/chief, /commitments, /messages, /openings, /setup), from /api/chief (opq_cos.view).
// Personal things aren't in the answer until "Show" is pressed, and are folded again on every visit. Every button is one POST
// /api/chief; none of them sends a message to anyone: a mail is a draft in Gmail, a Slack text is copied for you to paste.
"use strict";
(function () {
  const { h } = V;
  const TABS = [["", "Brief"], ["commitments", "Commitments"], ["messages", "Messages"], ["openings", "Week and openings"], ["setup", "Setup"]];
  const GROUP = { reply: "Needs a reply", do: "Needs something done", know: "Good to know", ignore: "Ignore" };
  let D = null, open = false, tab = "", box = null, err = null, last = null, loading = 0;
  const typed = new Map();  // draft id, or "who" for what you do -> words not saved yet, so a refresh doesn't lose them

  const hm = (t) => new Date(t * 1000).toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" });
  const link = (x, words) => x.link && /^https:\/\//.test(x.link) ? h("a.chief-link", { href: x.link, target: "_blank", rel: "noopener" }, words || "Open") : null;
  const mark = (x) => x.side === "personal" ? h("span.chief-side", "personal") : null;
  const empty = (t) => h("p.chief-empty", t);

  async function load() {
    const my = ++loading;
    try { const d = await V.api("/api/chief" + (open ? "?open=1" : "")); if (my !== loading) return; D = d; err = null; }
    catch (e) { err = e.message; }
    draw();
  }
  // one change; undo: the action that takes it back
  async function act(body, btn, undo) {
    const row = btn && btn.closest(".chief-row"), say = row && row.querySelector(".err");
    if (btn) btn.disabled = true;
    try {
      const r = await V.api("/api/chief", body);
      last = { out: r.out, undo };
      await load();
      return true;
    } catch (e) {
      if (btn) btn.disabled = false;
      if (say) say.textContent = e.message; else { last = { out: e.message, bad: true }; draw(); }
      return false;
    }
  }
  const btn = (label, body, o = {}) => h("button.btn" + (o.cls || ""), { type: "button", onclick: (e) => act(typeof body === "function" ? body() : body, e.currentTarget, o.undo) }, label);

  // ---- a commitment ----
  function commitment(x) {
    const undo = { action: "reopen", id: x.id };
    const more = h("div.chief-more");
    const edit = h("button.btn.text", { type: "button", onclick: () => {
      if (more.firstChild) return more.replaceChildren();
      const what = h("input", { type: "text", value: x.what, "aria-label": "What" }), who = h("input", { type: "text", value: x.who || "", "aria-label": "Who" }),
        due = h("input", { type: "date", value: x.due || "", "aria-label": "Day" }), side = h("select", { "aria-label": "Side" }, ["work", "personal"].map(s => h("option", { value: s, selected: s === x.side ? true : null }, s)));
      more.replaceChildren(h("div.chief-edit", what, who, due, side, btn("Save", () => ({ action: "commit-edit", id: x.id, what: what.value, who: who.value, due: due.value || "none", side: side.value }), { cls: ".primary" })));
      what.focus();
    } }, "Edit");
    const spotted = x.state === "spotted";
    return h("div.chief-row", { "data-ref": `C${x.id}` },
      h("div.chief-main", h("p.chief-t", x.words, mark(x), spotted ? h("span.chief-note", x.unsure ? "found, not sure" : "found") : null, x.decide ? h("span.chief-note", "two reminders, no answer") : null),
        x.quote ? h("p.chief-quote", x.quote) : null,
        x.done_hint ? h("p.chief-sub", "Looks done. ", link({ link: x.done_hint }, "See why")) : null, more, h("p.err", { role: "alert" })),
      h("div.chief-do", spotted ? btn("Keep", { action: "keep", id: x.id }, { cls: ".primary" }) : btn("Done", { action: "close", id: x.id }, { undo }),
        spotted ? btn("Already done", { action: "close", id: x.id }, { undo }) : null,
        spotted ? btn("Remove", { action: "remove", id: x.id }, { undo }) : x.dir === "theirs" ? btn("Draft a reminder", { action: "chase", id: x.id }) : null, edit, link(x)));
  }
  // an item meeting notes give to a team or several people: no promise, so nothing to judge
  const nobodys = (x) => h("div.chief-row", { "data-ref": `C${x.id}` }, h("div.chief-main", h("p.chief-t", x.words), h("p.err", { role: "alert" })),
    h("div.chief-do", btn("I'll do it", { action: "take", id: x.id }), x.dir === "theirs" ? btn("Follow it up", { action: "keep", id: x.id }) : null, btn("Leave it", { action: "leave", id: x.id }, { undo: { action: "untaken", id: x.id } }), link(x)));
  function commitments() {
    const xs = D.commitments, part = (t, some, sub) => some.length ? h("section.sec", h("div.sechead", h("h2", t), h("span.n", String(some.length)), h("span.sub")), sub ? h("p.chief-sub", sub) : null, h("div.chief-list", some.map(commitment))) : null;
    const what = h("input", { type: "text", placeholder: "send the sheet", "aria-label": "What" }), who = h("input", { type: "text", placeholder: "to or from whom", "aria-label": "Who" }), due = h("input", { type: "date", "aria-label": "Day" }),
      dir = h("select", { "aria-label": "Direction" }, h("option", { value: "mine" }, "I owe"), h("option", { value: "theirs" }, "Owed to me")), side = h("select", { "aria-label": "Side" }, h("option", { value: "work" }, "work"), h("option", { value: "personal" }, "personal")),
      missed = h("input", { type: "checkbox", id: "chief-missed" });
    return [part("Found, not judged yet", xs.filter(x => x.state === "spotted"), "Keep: real and still open, so it can be followed up. Already done: real, and finished. Remove: it was never a promise, which counts as a mistake."),
      part("You owe", xs.filter(x => x.state === "kept" && x.dir === "mine")), part("Owed to you", xs.filter(x => x.state === "kept" && x.dir === "theirs")),
      D.nobodys.length ? h("section.sec", h("div.sechead", h("h2", "From meetings: nobody has taken it"), h("span.n", String(D.nobodys.length))), h("p.chief-sub", "The notes give these to a team or to several people. They aren't promises, and don't count in the score."), h("div.chief-list", D.nobodys.map(nobodys))) : null,
      xs.length || D.nobodys.length ? null : empty("No open commitments."),
      h("section.sec", h("div.sechead", h("h2", "Add one")), h("div.chief-row.chief-add", h("div.chief-edit", dir, what, who, due, side,
        h("label.chief-check", { for: "chief-missed" }, missed, "it should have been found"),
        btn("Add", () => ({ action: "commit-add", dir: dir.value, what: what.value, who: who.value, due: due.value, side: side.value, missed: missed.checked }), { cls: ".primary" })), h("p.err", { role: "alert" })))];
  }

  // ---- drafts and messages ----
  function draft(d) {
    const ta = h("textarea", { rows: Math.min(10, 2 + Math.ceil(d.text.length / 80)), "aria-label": `The text to ${d.who}` });
    ta.value = typed.has(d.id) ? typed.get(d.id) : d.text;
    const save = h("button.btn", { type: "button", hidden: ta.value === d.text ? true : null }, "Save the change");
    ta.addEventListener("input", () => { if (ta.value === d.text) typed.delete(d.id); else typed.set(d.id, ta.value); save.hidden = ta.value === d.text; });
    const store = async (b) => { if (ta.value === d.text) return true; const ok = await act({ action: "draft-edit", id: d.id, text: ta.value }, b); if (ok) typed.delete(d.id); return ok; };
    save.addEventListener("click", () => store(save));
    const go = h("button.btn.primary", { type: "button", onclick: async (e) => {
      const text = ta.value, b = e.currentTarget;
      if (d.via === "slack") { try { await navigator.clipboard.writeText(text); } catch (x) { ta.focus(); ta.select(); } }
      if (await store(b) && await act({ action: "draft-ok", id: d.id, text }, b) && d.link && /^https:\/\//.test(d.link)) window.open(d.link, "_blank", "noopener");
    } }, d.via === "slack" ? "Copy and open the thread" : "Open it in Gmail");
    const head = { reply: "Reply to ", chaser: "Reminder to ", update: "Question to " }[d.kind] + d.who;
    return h("div.chief-row.chief-draft", { "data-ref": `D${d.id}` },
      h("div.chief-main", h("p.chief-t", head, mark(d), d.careful ? h("span.chief-note.warn", d.careful) : null, d.state === "approved" ? h("span.chief-note", "approved, yours to send") : null),
        h("p.chief-sub", d.about), ta, d.missing ? h("p.chief-sub", "Missing: " + d.missing) : null, d.promise ? h("p.chief-sub", "It commits you to: " + d.promise + ". Once sent, that is on your list.") : null, h("p.err", { role: "alert" })),
      h("div.chief-do", go, save, btn("It's sent", { action: "draft-sent", id: d.id }), btn("Drop", { action: "draft-drop", id: d.id }, { cls: ".text" })));
  }
  function message(m) {
    const sel = h("select", { "aria-label": "Group", onchange: (e) => act({ action: "group", id: m.id, group: e.target.value }, e.target) }, Object.entries(GROUP).map(([k, v]) => h("option", { value: k, selected: k === m.grp ? true : null }, v)));
    return h("div.chief-row", { "data-ref": `M${m.id}` }, h("div.chief-main", h("p.chief-t", `${m.who}: ${m.about}`, mark(m)), h("p.chief-sub", `${m.place || m.source}, ${hm(m.at)}`), h("p.err", { role: "alert" })),
      h("div.chief-do", sel, btn("Done", { action: "incoming-done", id: m.id }), m.grp === "do" ? btn("Make a task", { action: "incoming-task", id: m.id }) : null, link(m)));
  }
  function messages() {
    const out = [D.drafts.length ? h("section.sec", h("div.sechead", h("h2", "Drafts"), h("span.n", String(D.drafts.length)), h("span.sub")), h("p.chief-sub", "Nothing is sent from here. You send each one yourself."), h("div.chief-list", D.drafts.map(draft))) : null];
    for (const k of Object.keys(GROUP)) {
      const some = D.incoming.filter(m => m.grp === k);
      if (!some.length) continue;
      const list = h("div.chief-list", some.map(message));
      out.push(k === "ignore" || k === "know" ? h("details.chief-fold", { "data-group": k }, h("summary", `${GROUP[k]} (${some.length})`), list) : h("section.sec", { "data-group": k }, h("div.sechead", h("h2", GROUP[k]), h("span.n", String(some.length)), h("span.sub")), list));
    }
    return out.some(Boolean) ? out : [empty("No message waits. Your inboxes stay as they are: nothing is marked read or moved.")];
  }

  // ---- the week, openings ----
  function opening(o) {
    return h("div.chief-row", { "data-ref": `O${o.id}` }, h("div.chief-main", h("p.chief-t", o.what, o.kind === "pattern" ? h("span.chief-note", "the bigger one") : null), h("p.chief-sub", "Why you: " + o.why), h("p.chief-sub", "First step: " + o.step), o.also ? h("p.chief-sub", h("a", { href: o.also, target: "_blank", rel: "noopener" }, "Also seen here")) : null, h("p.err", { role: "alert" })),
      h("div.chief-do", btn("Make a task", { action: "opening-take", id: o.id }, { cls: ".primary" }), btn("Put in this week", { action: "opening-focus", id: o.id }), btn("No", { action: "opening-drop", id: o.id }, { cls: ".text" }), link(o)));
  }
  function week() {
    const f = D.focus, own = h("input", { type: "text", placeholder: "An outcome of your own", "aria-label": "An outcome" }), side = h("select", { "aria-label": "Side" }, h("option", { value: "work" }, "work"), h("option", { value: "personal" }, "personal"));
    const room = f.chosen.length < f.max;
    return [h("section.sec", h("div.sechead", h("h2", "This week's focus"), h("span.n", `${f.chosen.length} of ${f.max}`), h("span.sub")),
      h("div.chief-list", f.chosen.map(x => h("div.chief-row", { "data-ref": `F${x.id}` }, h("div.chief-main", h("p.chief-t", x.text, mark(x), x.state === "reached" ? h("span.chief-note", "reached") : null), h("p.err", { role: "alert" })),
        h("div.chief-do", x.state === "reached" ? null : btn("Reached", { action: "focus-reached", id: x.id }), btn("Drop", { action: "focus-drop", id: x.id }, { cls: ".text" })))),
      room ? f.proposed.map(x => h("div.chief-row.proposed", { "data-ref": `F${x.id}` }, h("div.chief-main", h("p.chief-t", x.text, mark(x)), h("p.chief-sub", "Proposed: " + x.why), h("p.err", { role: "alert" })), h("div.chief-do", btn("Pick", { action: "focus-pick", id: x.id }, { cls: ".primary" })))) : null,
      room ? h("div.chief-row.chief-add", h("div.chief-edit", own, side, btn("Add", () => ({ action: "focus-add", text: own.value, side: side.value }))), h("p.err", { role: "alert" })) : null),
      f.no_work_goal ? h("p.chief-sub", "None of your goals is a work one yet. Mark one under Setup, or add one on the Lists page.") : null),
    D.goals.some(g => g.stalled) ? h("section.sec", h("div.sechead", h("h2", "Goals that stand still")), h("div.chief-list", D.goals.filter(g => g.stalled).map(g => {
      const day = h("input", { type: "date", "aria-label": "New end", value: g.due || "" });
      const b = (what, extra) => () => ({ action: "goal", list: g.list, n: g.n, what, ...extra() });
      return h("div.chief-row", h("div.chief-main", h("p.chief-t", g.text, mark(g)), h("p.err", { role: "alert" })), h("div.chief-do", btn("Start again tomorrow", b("start", () => ({}))), day, btn("Move its end", b("move", () => ({ day: day.value }))), btn("Drop it", b("drop", () => ({})), { cls: ".text" })));
    }))) : null,
    h("section.sec", h("div.sechead", h("h2", "Where you could add value")), D.openings.length ? h("div.chief-list", D.openings.map(opening)) : empty(D.profile ? "Nothing right now. Most days there are two at most." : "Say what you do and are good at under Setup first: openings are judged by it."))];
  }

  // ---- setup ----
  function setup() {
    const L = D.limit, s = D.score, judged = s.kept + s.removed;
    const was = typed.has("who") ? typed.get("who") : D.profile;
    const who = h("textarea", { rows: Math.min(14, 4 + Math.ceil(was.length / 130)), maxlength: "2000", oninput: () => typed.set("who", who.value), "aria-label": "What you do and are good at", placeholder: "What you work on, what people come to you for, what you have built" });
    who.value = was;
    const name = h("input", { type: "text", placeholder: "Project", "aria-label": "Project" }), meet = h("input", { type: "text", placeholder: "Its meeting's title", "aria-label": "Meeting" }), people = h("input", { type: "text", placeholder: "Names, commas between", "aria-label": "People" });
    const sides = (label, kind, ref, now) => h("div.chief-row", h("div.chief-main", h("p.chief-t", label), h("p.err", { role: "alert" })), h("div.chief-do", ["work", "personal"].map(x => h("button.btn" + (now === x ? ".on" : ""), { type: "button", "aria-pressed": String(now === x), onclick: (e) => act({ action: "side", kind, ref: String(ref), side: x }, e.currentTarget) }, x))));
    return [h("section.sec", h("div.sechead", h("h2", "What it used")), h("p.chief-sub", `$${L.week.toFixed(2)} of $${L.limit.toFixed(2)} this week, $${L.today.toFixed(2)} of $${L.day_limit.toFixed(2)} today, as API prices. At the limit it stops, and the brief says what it left out.`)),
      h("section.sec", h("div.sechead", h("h2", "Does it find the right commitments?")), h("p.chief-sub", `In ${s.days} days, ${s.kept} of ${judged} you judged were real, and you added ${s.missed} it missed. ` + (s.pass ? "That passes." : s.enough ? "That doesn't pass yet: 8 in 10 must be real, and 2 missed at most." : "20 judged ones are needed to say."))),
      h("section.sec", h("div.sechead", h("h2", "What you do")), h("div.chief-row.chief-add", h("div.chief-main", who, h("p.chief-sub", D.profile ? "This is what openings are judged by. Change it here and press Save." : "Needed for openings."), h("p.err", { role: "alert" })), h("div.chief-do", btn("Save", () => { typed.delete("who"); return { action: "profile", text: who.value }; })))),
      h("section.sec", h("div.sechead", h("h2", "Projects you lead")), h("div.chief-list", D.meetings.leads.map(x => h("div.chief-row", h("div.chief-main", h("p.chief-t", x.name), h("p.chief-sub", (x.people.join(", ") || "nobody named yet") + (x.meeting ? `. Meeting: ${x.meeting}` : "")), h("p.err", { role: "alert" })), h("div.chief-do", btn("Remove", { action: "lead-rm", name: x.name }, { cls: ".text" })))),
        h("div.chief-row.chief-add", h("div.chief-edit", name, meet, people, btn("Add", () => ({ action: "lead", name: name.value, meeting: meet.value, people: people.value.split(",").map(t => t.trim()).filter(Boolean) }))), h("p.err", { role: "alert" })))),
      D.meetings.ask.length ? h("section.sec", h("div.sechead", h("h2", "Meetings that aren't on your calendar")), h("div.chief-list", D.meetings.ask.map(k => { const t = h("input", { type: "time", value: k.hhmm, "aria-label": "Time" });
        return h("div.chief-row", h("div.chief-main", h("p.chief-t", k.title), h("p.chief-sub", "Known from its notes. Is this its time?"), h("p.err", { role: "alert" })), h("div.chief-do", t, btn("Count it in", () => ({ action: "meeting", title: k.title, yes: true, at: t.value }), { cls: ".primary" }), btn("No", { action: "meeting", title: k.title, yes: false }))); }))) : null,
      open ? h("section.sec", h("div.sechead", h("h2", "Work or personal")), h("p.chief-sub", "What you don't mark counts as personal, and stays folded."), h("div.chief-list", D.workspaces.map(w => sides(w.name, "workspace", w.id, w.side)), D.goals.map(g => sides(g.text, "goal", g.ref, g.side))))
        : h("section.sec", h("div.sechead", h("h2", "Work or personal")), h("p.chief-sub", (D.no_side ? `${D.no_side} project${D.no_side === 1 ? " has" : "s have"} no side yet, so what is in them counts as personal. ` : "") + "Press Show above to mark projects and goals."))];
  }

  // ---- the brief ----
  function brief() {
    const b = D.brief;
    if (!b) return [empty(D.on ? `The first one comes at ${D.times[0]} on your next working day.` : "The chief of staff is off. Turn it on under Settings, Schedule.")];
    const where = (r) => /^C/.test(r) ? "commitments" : /^[DM]/.test(r) ? "messages" : /^[OF]/.test(r) ? "openings" : "";
    const item = (x) => h("li" + (x.text.startsWith("  ") ? ".under" : ""), x.ref && where(x.ref) ? h("a", { href: "#/chief/" + where(x.ref) }, x.text.trim()) : /^#\d+$/.test(x.ref || "") ? h("a", { href: "#/task/" + x.ref.slice(1) }, x.text) : x.text.trim(), mark(x),
      x.quote ? h("span.chief-quote", x.quote) : null, x.sub ? h("span.chief-sub", x.sub) : null);
    return [h("p.chief-when", `${b.kind === "morning" ? "Morning brief" : "Evening close"}, ${hm(b.at)}`), ...b.sections.map(s => h("section.sec.chief-part", h("div.sechead", h("h2", s.head)), h("ul.chief-items", s.items.map(item)))), b.sections.length ? null : empty("Nothing needs you.")];
  }

  function draw() {
    if (!box || !box.isConnected) return;
    if (!D) return box.replaceChildren(err ? h("p.err", `Can't read it (${err}).`) : h("p.loading", "Reading…"));
    const n = { commitments: D.commitments.filter(x => x.state === "spotted").length, messages: D.drafts.length };
    const fold = D.personal || open ? h("div.chief-wall", h("span", open ? "Personal things are shown." : D.personal + "."), h("button.btn.text", { type: "button", "aria-pressed": String(open), onclick: () => { open = !open; load(); } }, open ? "Fold them" : "Show"))
      : tab === "setup" ? h("div.chief-wall", h("span", "Personal things are folded."), h("button.btn.text", { type: "button", onclick: () => { open = true; load(); } }, "Show")) : null;
    const said = last ? h("p.chief-said" + (last.bad ? ".bad" : ""), { role: "status" }, last.out, last.undo ? [" ", btn("Undo", last.undo, { cls: ".text" })] : null) : null;
    const body = { "": brief, commitments, messages, openings: week, setup }[tab] || brief;
    box.replaceChildren(...[h("nav.people-tabs", { "aria-label": "Chief of staff" }, TABS.map(([k, label]) => h("a.people-tab", { href: "#/chief" + (k ? "/" + k : ""), "data-key": k || "brief", "aria-current": k === tab ? "page" : null }, label, n[k] ? h("span.n", String(n[k])) : null))),
      said, fold, D.errors ? h("p.chief-sub.warn", D.errors) : null, D.not_read ? h("p.chief-sub.warn", D.not_read) : null, h("div.chief-body", body())].filter(Boolean));
  }

  V.page("chief", {
    title: "Brief",
    render(main, arg) {
      tab = TABS.some(([k]) => k === (arg || "")) ? (arg || "") : "";
      last = null;
      box = h("div.chief");
      main.append(h("div.pagehead", h("h1", "Brief")), box);
      draw(); load();
    },
    state() {  // every refresh of the shell: read again once a minute, never under somebody's typing
      if (!box || !box.isConnected || (box.contains(document.activeElement) && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName))) return;
      if (Date.now() - (state.at || 0) > 60000) { state.at = Date.now(); load(); }
    },
  });
  const state = { at: Date.now() };
  window.addEventListener("hashchange", () => { if (!/^#\/chief(\/|$)/.test(location.hash)) { open = false; D = null; } });
})();
