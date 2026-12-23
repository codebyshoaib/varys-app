// prompt.js: a session's prompt as a card (#43): what it wants to do in plain words, Yes and No, how many more like it wait.
// The same card sits over the chat's box, under Needs you on the docket and on the task's page, on the desk and the phone.
//   V.promptCard(w, {session, name, bare, after})   w: the prompt as the server reads it (opq_stuck.look), session: whose
//                      (none: Varys's own), bare: no head line (the docket's row has its own), after: called once it's answered
//   V.promptRow(r)     the docket's Needs you row of one ({kind: "prompt", prompt: w})
//   V.promptKey(w)     changes when the card has to be drawn again
// A tap sends the prompt it was drawn from (sig, call): the server refuses it when another one is up by then. Answers that
// would last ("don't ask again") are named as left out, never offered. While a card is on screen in front of someone the
// page says so (POST /api/prompt/seen), and the phone isn't rung for it.
"use strict";
(function () {
  const V = window.V, h = V.h, icon = V.icon;
  const OPEN = new Set(), BUSY = new Set(), ERR = new Map();  // by prompt: its list is open, an answer is on its way, what went wrong
  const idOf = (w, session) => [session || "", w.sig, w.call || ""].join("|");
  const span = (s) => (s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${Math.round(s / 3600)} h`);
  const readable = (t) => /[\p{L}]{2}/u.test(String(t || "").slice(0, 40));
  const OWN = /^(\[.\]\s*)?Type something/i;  // the answer typed at the terminal: here that is Cancel, then a message
  V.promptKey = (w) => (w ? JSON.stringify([w.sig, w.call, w.more, w.kind, w.going || 0]) : "");

  function words(w, name) {
    if (w.kind === "unknown") return `${name} is waiting on something in the terminal`;
    return readable(w.text) ? w.text : readable(w.question) ? w.question : `${name} is asking something`;
  }

  function promptCard(w, o) {
    o = o || {};
    const name = o.name || "Varys", id = idOf(w, o.session);
    const card = h("div.pcard", { "data-sig": w.sig, "data-session": o.session || "", "data-kind": w.kind });
    const err = h("p.err", { role: "alert" }, ERR.get(id) || "");
    const lock = (on) => card.querySelectorAll("button[data-answer]").forEach(b => (b.disabled = on));
    const press = async (arg) => {
      if (BUSY.has(id)) return;
      BUSY.add(id); ERR.delete(id); err.textContent = ""; lock(true);
      try {
        const j = await V.api("/api/prompt/answer", { session: o.session || "", sig: w.sig, call: w.call || "", ...arg });
        V.toast(V.cap(String(j.out || "Answered").replace(/\.$/, "")) + ".");
        setTimeout(() => { BUSY.delete(id); lock(false); }, 4000);  // the same prompt still up by then: it can be pressed again
      } catch (e) {
        BUSY.delete(id); ERR.set(id, "Not answered: " + e.message); err.textContent = ERR.get(id); lock(false);
        setTimeout(() => ERR.delete(id), 15000);
      }
      if (o.after) o.after();
      V.soon();
    };
    const btn = (label, arg, extra, cls) => h("button.btn" + (cls || ""), { type: "button", "data-answer": "1", disabled: BUSY.has(id) || null,
      onclick: () => press(arg), ...(extra || {}) }, label);

    const all = w.options || [], opts = all.filter(x => !x.forever && !OWN.test(x.label));
    const batch = w.batch || [], many = batch.length > 1;
    const yesNo = opts.some(x => x.role === "yes") && opts.some(x => x.role === "no");
    const oneOf = (role) => opts.filter(x => x.role === role).length === 1;
    const labelOf = (x) => (x.role === "yes" && oneOf("yes") && /^yes\b/i.test(x.label) ? "Yes" : x.role === "no" && oneOf("no") && /^no\b/i.test(x.label) ? "No" : x.label.replace(/^\[.\]\s*/, "").replace(/\s*\(esc\)$/i, ""));
    const one = (x) => {
      const b = btn(null, { n: x.n }, { "data-opt": String(x.n), "data-role": x.role || null, title: labelOf(x) !== x.label ? x.label : null,
        "aria-pressed": x.box == null ? null : String(!!x.box) }, x.role === "yes" ? ".primary" : "");
      b.append(...[x.box == null ? null : h("span.pcard-box", x.box ? icon("check") : null), h("span.pcard-l", labelOf(x)), x.desc ? h("span.pcard-d", x.desc) : null].filter(Boolean));
      return b;
    };
    const order = { yes: 0, no: 2 };
    const btns = (yesNo ? opts.slice().sort((a, b) => (order[a.role] ?? 1) - (order[b.role] ?? 1)) : opts).map(one);
    const keys = w.keys || [];
    if (!all.length && keys.includes("Enter")) btns.push(btn("Continue", { key: "enter" }, { "data-opt": "enter" }, ".primary"));
    if (keys.includes("Escape") && !opts.some(x => x.role === "no")) btns.push(btn("Cancel", { key: "escape" }, { "data-opt": "escape" }, ".text"));

    const kids = [];
    if (!o.bare) kids.push(h("div.pcard-hd", h("span.tag", `${name} is waiting on you`), h("span.pcard-age", w.since >= 20 ? "for " + span(w.since) : "")));
    const said = words(w, name);
    kids.push(h("p.pcard-t", said));
    if (w.kind !== "unknown" && !w.call && readable(w.heading) && w.heading !== said) kids.push(h("p.pcard-q", w.heading));
    if (w.code) kids.push(h("pre.pcard-code", w.code));
    if (w.kind === "unknown") {
      kids.push(h("pre.pcard-code", w.prompt || ""), h("p.pcard-hint", `It can't be answered from here: these are the last lines of ${name === "Varys" ? "its" : "the session's"} terminal on the computer.`));
      card.append(...kids); return card;
    }
    if (w.going) {
      kids.push(h("p.pcard-going", { role: "status" }, h("span.pcard-spin", icon("spin")), `Saying yes to all ${w.going.of}: ${w.going.left} left`));
      card.append(...kids); return card;
    }
    if (many) {
      const open = OPEN.has(id), whole = w.more + 1 <= batch.length;
      const list = h("div.pcard-list", { hidden: !open }, h("ol", batch.map(b => h("li", b.text))),
        whole && opts.some(x => x.role === "yes") && oneOf("yes") ? h("div.actions", btn(`Yes to all ${batch.length}`, { all: batch.map(b => b.id) }, { "data-opt": "all" })) : null);
      const more = h("button.btn.text.pcard-more", { type: "button", "aria-expanded": String(open), onclick: () => {
        const on = !OPEN.has(id); if (on) OPEN.add(id); else OPEN.delete(id);
        list.hidden = !on; more.setAttribute("aria-expanded", String(on));
      } }, icon("down"), `${w.more} more like this`);
      kids.push(h("div.pcard-acts" + (yesNo ? "" : ".stack"), btns, more), list);
    } else kids.push(h("div.pcard-acts" + (yesNo ? "" : ".stack"), btns));
    const hints = [];
    if (many && opts.some(x => x.role === "no")) hints.push(w.more === 1 ? "No also stops the one behind it." : `No also stops the other ${w.more}.`);
    if (all.some(x => OWN.test(x.label))) hints.push("To answer in your own words, press Cancel and write it as a message.");
    if (hints.length) kids.push(h("p.pcard-hint", hints.join(" ")));
    if (!w.call && w.prompt && w.prompt.replace(/\s+/g, " ").trim() !== said.replace(/\s+/g, " ").trim() && readable(w.prompt)) {
      kids.push(h("details.pcard-whole", { open: OPEN.has(id + "|w") || null, ontoggle: (e) => { if (e.currentTarget.open) OPEN.add(id + "|w"); else OPEN.delete(id + "|w"); } },
        h("summary", "The whole prompt"), h("pre.pcard-code", w.prompt)));
    }
    card.append(...kids, err);
    return card;
  }
  V.promptCard = promptCard;

  V.promptRow = (r) => {
    const w = r.prompt, task = r.task != null;
    return h("article.row.prow", { "data-key": r.key, "data-task": task ? String(r.task) : null, "aria-label": `${V.KIND.prompt}: ${r.ask}` },
      h("span.tag", V.KIND.prompt),
      h("span.aux", task ? h("span.id", `#${r.task}`) : null, h("span.when", r.updated_at ? V.ago(r.updated_at) : "")),
      promptCard(w, { session: w.session, name: task ? "This task" : r.title, bare: true }),
      h("a.prow-from", { href: task ? `#/task/${r.task}` : "#/chat" }, r.title));
  };

  // ---- "this is in front of someone": the page is on top, was used in the last two minutes, and the card is in view ----
  let used = Date.now();
  for (const ev of ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"]) window.addEventListener(ev, () => { used = Date.now(); }, { passive: true, capture: true });
  const told = new Map();
  setInterval(() => {
    if (document.hidden || !document.hasFocus() || Date.now() - used > 120e3) return;
    for (const c of document.querySelectorAll(".pcard")) {
      const b = c.getBoundingClientRect();
      if (!b.height || b.top >= innerHeight || b.bottom <= 0) continue;
      const k = c.dataset.session + "|" + c.dataset.sig;
      if (Date.now() - (told.get(k) || 0) < 20e3) continue;
      told.set(k, Date.now());
      V.api("/api/prompt/seen", { session: c.dataset.session, sig: c.dataset.sig }).catch(() => told.delete(k));
    }
  }, 700);
})();
