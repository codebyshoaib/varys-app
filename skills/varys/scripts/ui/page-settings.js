// page-settings.js: the settings page of the new interface (#/settings, #/settings/<section>). Registers itself with
// V.page("settings", {...}). Seven sections, a list on the desk's left and a list to tap into on the phone:
// accounts and limits (with memory), schedule, the permission gate, workspaces, phone and notifications, appearance,
// pause and shut down. Reads /api/state and /api/settings; writes through the endpoints the old pages use
// (/api/limits, /api/memory, /api/account, /api/settings, /api/act offhours, /api/sched, /api/ws, /api/devices,
// /api/system). Anything that ends sessions, signs in or shuts down asks once more in place first.
"use strict";
(function () {
  const { h, icon, api, toast, cap, ago, clock } = V;

  // Lucide icons (ISC licence), as paths
  Object.assign(V.ICONS, {
    "s-user": '<circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 0 0-16 0"/>',
    "s-cal": '<path d="M21 7.5V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h3.5"/><path d="M16 2v4"/><path d="M8 2v4"/><path d="M3 10h5"/><path d="M17.5 17.5 16 16.3V14"/><circle cx="16" cy="16" r="6"/>',
    "s-shield": '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
    "s-folder": '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
    "s-phone": '<rect width="14" height="20" x="5" y="2" rx="2" ry="2"/><path d="M12 18h.01"/>',
    "s-sunmoon": '<path d="M12 8a2.83 2.83 0 0 0 4 4 4 4 0 1 1-4-4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.9 4.9 1.4 1.4"/><path d="m17.7 17.7 1.4 1.4"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.3 17.7-1.4 1.4"/><path d="m19.1 4.9-1.4 1.4"/>',
    "s-power": '<path d="M12 2v10"/><path d="M18.4 6.6a9 9 0 1 1-12.77.04"/>',
    "s-pause": '<rect x="14" y="4" width="4" height="16" rx="1"/><rect x="6" y="4" width="4" height="16" rx="1"/>',
    "s-play": '<polygon points="6 3 20 12 6 21 6 3"/>',
    "s-x": '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/>',
    "s-moon": '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    "s-back": '<path d="m15 18-6-6 6-6"/>',
    "s-next": '<path d="m9 18 6-6-6-6"/>',
  });

  const SECTIONS = [
    { key: "accounts", label: "Accounts and limits", icon: "s-user", draw: accounts,
      sub: "The Claude accounts Varys works on, and when it stops starting work on each." },
    { key: "schedule", label: "Schedule", icon: "s-cal", draw: schedule,
      sub: "When Varys may start work on its own. Chat and your docket work at any hour." },
    { key: "gate", label: "Permission gate", icon: "s-shield", draw: gate,
      sub: "What workers may do without asking you. Varys itself can't change these; only you can, in the settings file." },
    { key: "workspaces", label: "Workspaces", icon: "s-folder", draw: workspaces,
      sub: "The folders workers may open, and what each may do there." },
    { key: "phone", label: "Phone and notifications", icon: "s-phone", draw: phone,
      sub: "Where Varys reaches you when something needs a decision." },
    { key: "appearance", label: "Appearance", icon: "s-sunmoon", draw: appearance,
      sub: "How Varys looks in this browser. Each browser keeps its own." },
    { key: "pause", label: "Pause and shut down", icon: "s-power", draw: pause,
      sub: "Stop new work, or stop everything. Nothing here deletes anything." },
  ];
  // the kinds of step the gate stops for you (docs/api.md, Fingerprint)
  const GATE_KINDS = [
    ["Touch production", "deploy, migrate, restart", "production"],
    ["Write data", "an insert or update through a database client", "data"],
    ["Send to people", "a Slack reply, an email", "send"],
    ["Share", "publish a page, share a document", "share"],
    ["Use credentials", "read a token or a .env file", "credential"],
    ["Spend money", "buy, subscribe, top up", "payment"],
    ["Delete things", "rm, drop table, delete a branch", "delete"],
  ];
  const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

  // ---- the page's data: /api/state and /api/settings, read again after a change ----
  let S = null, SET = null, gen = 0, at = { main: null, key: null };
  async function load() {
    [S, SET] = await Promise.all([api("/api/state"), api("/api/settings")]);
  }
  const row = (id) => { for (const g of (SET && SET.groups) || []) for (const r of g.rows) if (r.id === id) return r; return null; };
  // after a change: read again and draw the open section; the shell's own status re-reads too
  async function again(msg) {
    if (msg) toast(msg);
    V.refresh();
    try { await load(); } catch (e) { /* keep what we have */ }
    if (at.main && at.main.isConnected) draw(at.main, at.key, true);
  }

  // ---- small controls ----
  // a switch: a button with role=switch
  function sw(on, label, onflip) {
    const b = h("button.settings-switch", { type: "button", role: "switch", "aria-checked": String(!!on), "aria-label": label });
    b.addEventListener("click", async () => {
      const want = b.getAttribute("aria-checked") !== "true";
      b.disabled = true;
      const ok = await onflip(want);
      b.disabled = false;
      if (ok !== false) b.setAttribute("aria-checked", String(want));
    });
    return b;
  }
  // a segmented choice: [[value, label]…]
  function seg(choices, value, label, onpick) {
    const g = h("div.settings-seg", { role: "radiogroup", "aria-label": label });
    for (const [v, l] of choices) {
      const b = h("button", { type: "button", role: "radio", "aria-checked": String(v === value), "data-v": v }, l);
      b.addEventListener("click", async () => {
        if (b.getAttribute("aria-checked") === "true") return;
        const ok = await onpick(v);
        if (ok === false) return;
        g.querySelectorAll("button").forEach(x => x.setAttribute("aria-checked", String(x === b)));
      });
      g.append(b);
    }
    return g;
  }
  // a question asked in place before something that can't be taken back
  function confirmIn(slot, words, yes, run, danger) {
    const err = h("p.err", { role: "alert" });
    const go = h("button.btn.primary" + (danger ? ".settings-danger" : ""), { type: "button" }, yes);
    const box = h("div.settings-confirm", { role: "group", "aria-label": "Confirm" }, h("p", words),
      h("div.actions", go, h("button.btn.text", { type: "button", onclick: () => box.remove() }, "Cancel")), err);
    go.addEventListener("click", async () => {
      go.disabled = true; err.textContent = "";
      try { await run(); box.remove(); } catch (e) { err.textContent = e.message; go.disabled = false; }
    });
    slot.querySelectorAll(".settings-confirm").forEach(x => x.remove());
    slot.append(box);
    go.focus();
  }
  const head = (title, n, ...rest) => h("div.sechead", h("h2", title), n != null ? h("span.n", String(n)) : null, h("span.sub"), ...rest);
  const note = (...t) => h("p.settings-note", ...t);

  // one row from /api/settings: its label and help, and its fields (number, toggle, choice, model, window), or its value
  // when it's set in the file. Each field saves on its own through POST /api/settings.
  function settingRow(r) {
    if (!r) return null;
    const err = h("p.err", { role: "alert" });
    const ctl = r.ro ? h("div.settings-ctl", h("span.settings-ro", r.value || "none"))
      : h("div.settings-ctl", (r.fields || []).map(f => field(f, err)));
    return h("div.settings-item", { "data-row": r.id },
      h("div.settings-what", h("span.settings-label", r.label),
        h("span.settings-help", r.help, r.ro && r.how ? ` ${r.how}` : ""), err), ctl);
  }
  function field(f, err) {
    const save = async (v) => {
      err.textContent = "";
      try { const j = await api("/api/settings", { change: { [f.key]: v } }); f.value = v; toast(j.out || "Saved."); if (f.key === "COS") V.refresh();  // its page comes and goes in the menu
        return true; }
      catch (e) { err.textContent = e.message; return false; }
    };
    const pre = f.pre ? h("span.settings-pre", f.pre) : null;
    if (f.kind === "toggle") {
      const [onV, offV] = [f.choices[0][0], f.choices[1][0]];
      return h("span.settings-field", pre, sw(f.value === onV, f.label, (want) => save(want ? onV : offV)));
    }
    if (f.kind === "choice" || f.kind === "model") {
      const short = f.choices.length <= 4 && f.choices.every(c => c[1].length <= 16);
      if (short) return h("span.settings-field", pre, seg(f.choices, f.value, f.label, save));
      const sel = h("select.settings-input", { "aria-label": f.label }, f.choices.map(([v, l]) => h("option", { value: v, selected: v === f.value }, l)));
      sel.addEventListener("change", async () => { if (!(await save(sel.value))) sel.value = f.value; });
      return h("span.settings-field", pre, sel);
    }
    const inp = h("input.settings-input" + (f.kind === "number" ? ".num" : ""), f.kind === "number"
      ? { type: "number", min: f.min, max: f.max, step: f.step, value: f.value, "aria-label": f.label, "data-key": f.key, inputmode: "decimal" }
      : { type: "text", value: f.value, placeholder: f.hint || "", "aria-label": f.label, "data-key": f.key, size: 12 });
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") inp.blur(); });
    inp.addEventListener("change", async () => {
      const v = inp.value.trim();
      if (v === String(f.value)) return;
      if (f.kind === "number" && (v === "" || +v < f.min || +v > f.max)) { err.textContent = `${cap(f.label)}: a number from ${f.min} to ${f.max}`; inp.classList.add("bad"); return; }
      inp.classList.remove("bad");
      if (!(await save(v))) inp.classList.add("bad");
    });
    return h("span.settings-field", pre, inp, f.unit ? h("span.settings-unit", f.unit) : null);
  }

  // ---- the page ----
  function summary(key) {
    if (!S) return "";
    if (key === "accounts") {
      const a = S.accounts || [];
      const words = [...new Set(a.map(x => (x.credential && x.credential.word) || "signed in"))];
      return `${a.map(x => x.name).join(", ")}${words.length === 1 ? `: ${words[0]}` : ""}`;
    }
    if (key === "schedule") return S.off_hours ? `Off-hours ${S.off_hours.label}` : "";
    if (key === "gate") return `${GATE_KINDS.length} kinds of step ask you first`;
    if (key === "workspaces") { const n = (S.workspaces || []).length; return `${n} ${V.plural(n, "folder", "folders")}`; }
    if (key === "phone") { const d = ((row("devices") || {}).devices || []).length; return d ? `${d} ${V.plural(d, "phone", "phones")}` : "No phone has opened it yet"; }
    if (key === "appearance") return localStorage.getItem("varys-theme") === "light" ? "Light" : "Dark";
    if (key === "pause") { const hs = S.health || {}; return hs.shutdown ? "Shut down" : hs.paused || S.paused ? "Paused: nothing new starts" : "Running"; }
    return "";
  }

  async function render(main, arg) {
    const my = ++gen;
    at = { main, key: arg };
    main.append(h("p.loading", "Reading the settings…"));
    try { await load(); }
    catch (e) {
      if (my !== gen) return;
      main.replaceChildren(h("div.pagehead", h("h1", "Settings")), h("div.banner", h("span.dot.bad"), h("span.grow", "Can't read the settings: ", e.message),
        h("button.btn", { type: "button", onclick: () => { main.replaceChildren(); render(main, arg); } }, "Try again")));
      return;
    }
    if (my !== gen || !main.isConnected) return;
    draw(main, arg);
  }

  function draw(main, arg, keepScroll) {
    const sec = SECTIONS.find(s => s.key === arg);
    const shown = sec || SECTIONS[0];
    const panel = document.querySelector(".panel"), top = keepScroll ? (panel ? panel.scrollTop : 0) : 0, wtop = keepScroll ? window.scrollY : 0;
    const nav = h("nav.settings-nav", { "aria-label": "Settings sections" },
      h("h2.settings-navtitle", "Settings"),
      h("div.settings-navlist", SECTIONS.map(s => h("a.settings-navitem", { href: `#/settings/${s.key}`, "aria-current": s === shown ? "page" : null, "data-sec": s.key },
        icon(s.icon), h("span.settings-navtext", h("span.lbl", s.label), h("span.settings-sum", summary(s.key))), h("span.settings-chev", icon("s-next"))))));
    const body = h("section.settings-body", { "aria-labelledby": "settings-title", "data-sec": shown.key });
    body.append(
      h("a.settings-back", { href: "#/settings" }, icon("s-back"), "Settings"),
      h("div.settings-head", h("div", h("h2", { id: "settings-title" }, shown.label), h("p.settings-sub", shown.sub)), h("div.settings-headact")));
    try { shown.draw(body); }
    catch (e) { body.append(h("p.err", { role: "alert" }, `This section couldn't be drawn: ${e.message}`)); }
    main.replaceChildren(h("div.settings" + (sec ? ".open" : ".index"), h("div.pagehead", h("h1", "Settings")), h("div.settings-grid", nav, body)));
    if (keepScroll) { if (panel) panel.scrollTop = top; window.scrollTo(0, wtop); }
  }
  const headAct = (body, ...kids) => body.querySelector(".settings-headact").append(...kids);

  // ================= Accounts and limits =================
  const openAcct = new Set();
  let adding = null;  // the add / renew panel: { renew?: name, kind? }
  const pct = (v) => (v == null ? "unknown" : `${Math.round(v)}%`);
  function accounts(body) {
    const accts = S.accounts || [];
    headAct(body, h("button.btn", { type: "button", "data-act": "add-account", onclick: () => { adding = {}; draw(at.main, at.key, true); } }, "Add account"));
    if (adding) body.append(addAccount(adding));
    const list = h("div.list.settings-table.settings-accts", { role: "table", "aria-label": "Accounts" },
      h("div.settings-tr.hd", { role: "row" }, ["Account", "Sign-in", "5-hour", "Week", "Stops at", ""].map(t => h("span", { role: "columnheader" }, t))));
    for (const a of accts) {
      const u = a.usage || {}, c = a.credential || {}, L = a.limits;
      const bad = c.dead || c.level === "warn1";
      const who = [a.godfather ? "Varys runs here" : null, a.owner, a.mode === "nights" ? "nights only" : a.mode === "handed" ? "handed over" : null].filter(Boolean).join(", ");
      const renew = (c.dead || c.level) && L ? h("button.btn", { type: "button", "data-act": "renew", onclick: () => { adding = { renew: a.name, kind: c.kind }; draw(at.main, at.key, true); } },
        c.kind === "token" ? "New token" : "Sign in again") : null;
      const open = openAcct.has(a.name);
      const edit = L ? h("button.btn.text", { type: "button", "aria-expanded": String(open), "data-act": "edit",
        onclick: () => { open ? openAcct.delete(a.name) : openAcct.add(a.name); draw(at.main, at.key, true); } }, open ? "Close" : "Edit") : null;
      list.append(h("div.settings-tr", { role: "row", "data-acct": a.name },
        h("span.settings-acname", { role: "cell" }, h("b", a.name), who ? h("span.settings-meta", who) : null),
        h("span", { role: "cell", class: bad ? "settings-bad" : c.level ? "settings-warn" : "" }, c.word || "signed in"),
        h("span.settings-num", { role: "cell", "data-k": "five" }, u.ok ? pct(u.five_hour) : "unknown"),
        h("span.settings-num", { role: "cell", "data-k": "week" }, u.ok ? pct(u.seven_day) : "unknown"),
        h("span.settings-num", { role: "cell", title: "No new work from, and running work paused at, on the 5-hour window" },
          L ? `${L.five_hour.launch}% · ${L.five_hour.hard}%` : "–"),
        h("span.actions", { role: "cell" }, renew, edit)));
      if (open && L) list.append(limitsEditor(a));
    }
    body.append(list, note("Stops at: no new work from the first number, running work paused at the second, on each account's 5-hour window. Changes apply on the next tick (within 3 minutes)."));

    // memory: the six lines, as % of this computer's RAM
    body.append(h("section.sec.settings-subsec", { "aria-label": "Memory limits" }, head("Memory limits"), memoryEditor()));
    const more = ["godfather_account", "publisher_account", "seat_owners", "credential_watch"].map(row).map(settingRow).filter(Boolean);
    if (more.length) body.append(h("section.sec.settings-subsec", { "aria-label": "More about accounts" }, head("More"), h("div.list", more)));
  }

  // an account's caps on both windows, its sessions here and away, its reserve; checked as you type, as the server does
  function limitsEditor(a) {
    const L = a.limits, reserveCap = 90;
    const err = h("p.err", { role: "alert" });
    const num = (v, f, label, max = 100) => h("input.settings-input.num", { type: "number", min: 0, max, step: 1, value: v, "data-f": f, "aria-label": label, inputmode: "numeric" });
    const f = {
      "five_hour.launch": num(L.five_hour.launch, "five_hour.launch", "5-hour: no new work from"),
      "five_hour.hard": num(L.five_hour.hard, "five_hour.hard", "5-hour: pause running work at"),
      "seven_day.launch": num(L.seven_day.launch, "seven_day.launch", "Week: no new work from"),
      "seven_day.hard": num(L.seven_day.hard, "seven_day.hard", "Week: pause running work at"),
      present: num(L.present, "present", "Sessions while you're here", 8),
      away: num(L.away, "away", "Sessions while you're away", 8),
    };
    let reserve = !!L.reserve;
    const save = h("button.btn.primary", { type: "button" }, "Save");
    const whole = (x) => x.value.trim() !== "" && Number.isInteger(Number(x.value));
    function check() {
      const e = {};
      for (const w of ["five_hour", "seven_day"]) {
        const word = w === "five_hour" ? "5-hour" : "Week", l = f[w + ".launch"], hd = f[w + ".hard"];
        for (const [k, x] of [["launch", l], ["hard", hd]]) if (!whole(x) || +x.value < 1 || +x.value > 100) e[`${w}.${k}`] = `${word}: a whole number from 1 to 100.`;
        if (!e[w + ".launch"] && !e[w + ".hard"] && +hd.value <= +l.value) e[w + ".hard"] = `${word}: "pause running work" has to be above "no new work" (${l.value}%).`;
        if (L.first && reserve && !e[w + ".launch"] && +l.value > reserveCap && +l.value !== +L[w].launch)
          e[w + ".launch"] = `${word}: ${a.name}'s last 10% is yours and Varys's: no new work from ${reserveCap}% at most, or turn the reserve off.`;
      }
      for (const k of ["present", "away"]) if (!whole(f[k]) || +f[k].value < 0 || +f[k].value > 8) e[k] = "Sessions: a whole number from 0 to 8.";
      if (!e.present && !e.away && +f.away.value < +f.present.value) e.away = `Sessions while you're away can't be fewer than while you're here (${f.present.value}).`;
      Object.entries(f).forEach(([k, x]) => x.classList.toggle("bad", !!e[k]));
      err.textContent = [...new Set(Object.values(e))].join(" ");
      save.disabled = Object.keys(e).length > 0;
      return e;
    }
    Object.values(f).forEach(x => x.addEventListener("input", check));
    save.addEventListener("click", async () => {
      if (Object.keys(check()).length) return;
      const body = { name: a.name, five_hour: { launch: +f["five_hour.launch"].value, hard: +f["five_hour.hard"].value },
        seven_day: { launch: +f["seven_day.launch"].value, hard: +f["seven_day.hard"].value }, present: +f.present.value, away: +f.away.value };
      if (L.first && reserve !== !!L.reserve) body.reserve = reserve;
      save.disabled = true;
      try { const j = await api("/api/limits", body); openAcct.delete(a.name); again(j.out || "Saved."); }
      catch (e) { err.textContent = e.message; save.disabled = false; }
    });
    const slot = h("div.settings-slot");
    const rename = h("input.settings-input", { type: "text", value: a.name, "aria-label": `New name for ${a.name}`, size: 12 });
    const ed = h("div.settings-ed", { "data-ed": a.name },
      h("div.settings-grid3",
        h("span.hd", "Window"), h("span.hd", "No new work from"), h("span.hd", "Pause running work at"),
        h("span", "5-hour"), h("span.settings-field", f["five_hour.launch"], h("span.settings-unit", "%")), h("span.settings-field", f["five_hour.hard"], h("span.settings-unit", "%")),
        h("span", "Week"), h("span.settings-field", f["seven_day.launch"], h("span.settings-unit", "%")), h("span.settings-field", f["seven_day.hard"], h("span.settings-unit", "%")),
        h("span.hd", "Sessions at once"), h("span.hd", "You're here"), h("span.hd", "You're away"),
        h("span", "Planners and workers"), f.present, f.away),
      L.first ? h("div.settings-inline", sw(reserve, `Keep ${a.name}'s last 10% for you and Varys`, (v) => { reserve = v; setTimeout(check); return true; }),
        h("span", `Keep ${a.name}'s last 10% for you and Varys`)) : null,
      err,
      h("div.actions.settings-left", save, h("button.btn.text", { type: "button", onclick: () => { openAcct.delete(a.name); draw(at.main, at.key, true); } }, "Cancel"),
        h("span.settings-gap"),
        rename, h("button.btn", { type: "button", onclick: async () => {
          const to = rename.value.trim();
          if (!to || to === a.name) return;
          try { const j = await api("/api/account", { action: "rename", name: a.name, to }); openAcct.delete(a.name); again(j.out || "Renamed."); }
          catch (e) { err.textContent = e.message; }
        } }, "Rename"),
        L.first || a.godfather ? null : h("button.btn", { type: "button", "data-act": "remove", onclick: () => confirmIn(slot,
          `Remove ${a.name} from the queue? No new work starts there; its folder and login stay.`, "Yes, remove it",
          async () => { const j = await api("/api/account", { action: "rm", name: a.name }); openAcct.delete(a.name); again(j.out || "Removed."); }, true) }, "Remove…")),
      slot);
    check();
    return ed;
  }

  // Add an account, or sign one in again: name, whose seat and kind; then Claude's sign-in link and the code pasted back
  function addAccount(o) {
    const box = h("div.settings-panel", { "data-panel": "account", role: "group", "aria-label": o.renew ? `Sign ${o.renew} in again` : "Add an account" });
    const err = h("p.err", { role: "alert" });
    const close = h("button.btn.text", { type: "button", onclick: async () => {
      if (box.dataset.started) { try { await api("/api/account", { action: "cancel" }); } catch (e) { /* nothing was pending */ } }
      adding = null; draw(at.main, at.key, true);
    } }, "Cancel");
    function login(st) {
      box.dataset.started = "1";
      const code = h("input.settings-input.wide", { type: "text", "aria-label": "Code", placeholder: "the code the sign-in page shows" });
      const go = h("button.btn.primary", { type: "button" }, "Continue");
      go.addEventListener("click", async () => {
        if (!code.value.trim()) return code.focus();
        go.disabled = true; err.textContent = "";
        try {
          const j = await api("/api/account", { action: "code", code: code.value.trim() });
          delete box.dataset.started;
          box.replaceChildren(h("h3", st.renew ? `${st.name} is signed in again` : `${st.name} is in the pool`),
            h("div.settings-lines", (j.lines || [j.out]).filter(Boolean).map(l => h("p", l))),
            h("div.actions.settings-left", h("button.btn.primary", { type: "button", onclick: () => { adding = null; again(); } }, "Done")));
        } catch (e) { err.textContent = e.message; go.disabled = false; }
      });
      box.replaceChildren(h("h3", `${st.name}: ${st.kind === "token" ? "one-year token" : "sign-in"}`),
        h("p", `1. Open this link on any device and sign in ${st.renew ? `as ${st.name}'s user` : "with the account to add"}.`),
        h("p.settings-code", h("a", { href: st.url, target: "_blank", rel: "noopener noreferrer" }, st.url)),
        h("p", "2. Paste the code it shows."), code, err, h("div.actions.settings-left", go, close));
    }
    const start = h("button.btn.primary", { type: "button", "data-act": "start" }, "Continue");
    // Claude opens in the background first (#75): say so at once; a failure's words come in lines, the way by hand last
    err.style.whiteSpace = "pre-line";
    const busy = (on) => { start.disabled = on; start.textContent = on ? "Getting the link, up to a minute…" : "Continue"; if (on) err.textContent = ""; };
    if (o.renew) {
      box.append(h("h3", `Sign ${o.renew} in again`),
        h("p", `Varys opens Claude's ${o.kind === "token" ? "token" : "sign-in"} page for ${o.renew} on this computer and shows you its link. You sign in on any device and paste the code back.`),
        err, h("div.actions.settings-left", start, close));
      start.addEventListener("click", async () => {
        busy(true);
        try { login({ ...(await api("/api/account", { action: "renew", name: o.renew })), renew: true }); }
        catch (e) { err.textContent = e.message; busy(false); }
      });
      return box;
    }
    const name = h("input.settings-input", { type: "text", "aria-label": "Name", size: 14 });
    const owner = h("input.settings-input", { type: "text", "aria-label": "Whose seat", placeholder: "e.g. Spare seat", maxlength: 40, size: 14 });
    const dir = h("input.settings-input.wide", { type: "text", "aria-label": "Folder" });
    let kind = "token";
    api("/api/account", { action: "pending" }).then(j => { const nx = (j && j.next) || {}; if (!name.value) name.value = nx.name || ""; if (!dir.value) dir.value = nx.dir || ""; }).catch(() => {});
    box.append(h("h3", "Add an account"),
      h("div.settings-form",
        h("label", "Name"), name, h("label", "Whose seat"), owner, h("label", "Folder"), dir,
        h("label", "Kind"), h("div", seg([["token", "One-year token"], ["login", "Sign in"]], kind, "Kind", (v) => { kind = v; return true; }),
          h("p.settings-note", "A token runs planners and workers for a year, with no Remote Control and no claude.ai connectors. A sign-in works like your own account and ends every 4 weeks."))),
      err, h("div.actions.settings-left", start, close));
    start.addEventListener("click", async () => {
      busy(true);
      try { login(await api("/api/account", { action: "start", kind, name: name.value.trim(), dir: dir.value.trim(), owner: owner.value.trim() })); }
      catch (e) { err.textContent = e.message; busy(false); }
    });
    return box;
  }

  // memory lines, % of RAM (POST /api/memory), checked as the server checks them
  function memoryEditor() {
    const M = (S.machine && S.machine.memory) || {}, set = M.settings || {}, total = (M.lines || {}).total_gb || (S.machine || {}).mem_total_gb || 0;
    const FIELDS = [["Free memory", [["hold", "Hold new sessions under"], ["pause", "Pause a session under"]]],
      ["Each queue session", [["session_high", "Slow it down at"], ["session_max", "Stop its biggest process at"]]],
      ["All queue sessions together", [["pool_high", "Slow them down at"], ["pool_max", "Stop the biggest process at"]]]];
    const f = {}, gb = {};
    const err = h("p.err", { role: "alert" });
    const save = h("button.btn.primary", { type: "button", "data-act": "save-memory" }, "Save");
    const vals = () => Object.fromEntries(Object.entries(f).map(([k, x]) => [k, x.value.trim()]));
    function check() {
      const v = vals(), e = {}, r1 = (x) => Math.round(+x * 10) / 10;
      for (const k of Object.keys(f)) { const top = k === "hold" || k === "pause" ? 60 : 100; if (v[k] === "" || !Number.isFinite(+v[k]) || +v[k] < 1 || +v[k] > top) e[k] = `A number from 1 to ${top}.`; }
      if (!e.hold && !e.pause && r1(v.pause) >= r1(v.hold)) e.pause = `"Pause a session" has to be under "hold new sessions" (${r1(v.hold)}%).`;
      if (!e.session_high && !e.session_max && r1(v.session_max) <= r1(v.session_high)) e.session_max = `Each session: "stop" has to be above "slow down" (${r1(v.session_high)}%).`;
      if (!e.pool_high && !e.pool_max && r1(v.pool_max) <= r1(v.pool_high)) e.pool_max = `All sessions: "stop" has to be above "slow down" (${r1(v.pool_high)}%).`;
      if (!e.session_max && !e.pool_max && r1(v.session_max) > r1(v.pool_max)) e.session_max = `One session can't be allowed more than all of them together (${r1(v.pool_max)}%).`;
      Object.entries(f).forEach(([k, x]) => x.classList.toggle("bad", !!e[k]));
      for (const [k, el] of Object.entries(gb)) el.textContent = total && v[k] !== "" ? `${(Math.round(total * +v[k] / 10) / 10)} GB` : "";
      err.textContent = [...new Set(Object.values(e))].join(" ");
      save.disabled = Object.keys(e).length > 0;
      return e;
    }
    const grid = h("div.settings-mem");
    for (const [title, items] of FIELDS) {
      grid.append(h("span.hd", title), h("span.hd"), h("span.hd"));
      for (const [k, label] of items) {
        f[k] = h("input.settings-input.num", { type: "number", min: 1, max: 100, step: "any", value: set[k], "data-f": k, "aria-label": `${label}, percent of RAM`, inputmode: "decimal" });
        f[k].addEventListener("input", check);
        gb[k] = h("span.settings-meta");
        grid.append(h("span", label), h("span.settings-field", f[k], h("span.settings-unit", "%")), gb[k]);
      }
    }
    save.addEventListener("click", async () => {
      if (Object.keys(check()).length) return;
      save.disabled = true;
      try { const j = await api("/api/memory", Object.fromEntries(Object.entries(vals()).map(([k, x]) => [k, +x]))); again(j.out || "Saved."); }
      catch (e) { err.textContent = e.message; save.disabled = false; }
    });
    check();
    return h("div.settings-memwrap", M.text ? h("p.settings-now", h("span.dot.run"), cap(M.text)) : null, grid, err,
      h("div.actions.settings-left", save, h("span.settings-note", "Shares of this computer's RAM. Varys and your own sessions are never capped.")));
  }

  // ================= Schedule =================
  // the week as 7 rows of 24 hours: off-hours (work starts by itself) and on-hours (only what you start), and now
  const toMin = (v) => { const [x, y] = String(v || "").split(":").map(Number); return x * 60 + y; };
  function weekGrid(a, b, days, always, nowMin) {
    const off = (d, m) => always || days.has(d) || a === b || (a < b ? m >= a && m < b : m >= a || m < b);
    const grid = h("div.settings-wk", { role: "img", "aria-label": "This week's hours: when work starts by itself" });
    grid.append(h("span.settings-wkday"), h("div.settings-wkhours", Array.from({ length: 24 }, (_, i) => h("span", i % 3 === 0 ? String(i).padStart(2, "0") : ""))));
    let total = 0;
    for (let d = 0; d < 7; d++) {
      const cells = h("div.settings-wkcells", { "data-day": DAYS[d] });
      for (let hr = 0; hr < 24; hr++) { const on = off(d, hr * 60 + 30); total += on; cells.append(h("i", { class: on ? "on" : "" })); }
      if (nowMin != null && Math.floor(nowMin / 1440) === d) cells.append(h("u.settings-now-mark", { style: `left:${(nowMin % 1440) / 1440 * 100}%`, title: "now" }));
      grid.append(h("span.settings-wkday", DAYS[d]), cells);
    }
    return { grid, total };
  }
  let ohDraft = null;  // an unsaved change to the window survives a redraw
  function schedule(body) {
    const oh = S.off_hours || {};
    const savedDays = new Set((oh.days || []).map(d => DAYS.indexOf(cap(String(d).slice(0, 3).toLowerCase()))).filter(i => i >= 0));
    const d = ohDraft || { start: oh.start || "19:00", end: oh.end || "07:00", days: new Set(savedDays) };
    const wk = h("div.settings-wkwrap");
    const from = h("input.settings-input", { type: "time", value: d.start, "aria-label": "Off-hours start", "data-f": "start" });
    const to = h("input.settings-input", { type: "time", value: d.end, "aria-label": "Off-hours end", "data-f": "end" });
    const err = h("p.err", { role: "alert" });
    const save = h("button.btn.primary", { type: "button", "data-act": "save-offhours" }, "Save");
    const daysTxt = (s) => [...s].sort().map(i => DAYS[i]).join(",") || "none";
    const dirty = () => d.start !== oh.start || d.end !== oh.end || daysTxt(d.days) !== daysTxt(savedDays);
    function redraw() {
      const { grid, total } = weekGrid(toMin(d.start), toMin(d.end), d.days, !!oh.always && !dirty(), dirty() ? null : oh.week_now);
      const nowTxt = oh.week_now != null && !dirty() ? ` The line is now, ${DAYS[Math.floor(oh.week_now / 1440)]} ${String(Math.floor(oh.week_now % 1440 / 60)).padStart(2, "0")}:${String(oh.week_now % 60).padStart(2, "0")}.` : "";
      wk.replaceChildren(
        h("div.settings-legend", h("span", h("i.on"), "Work starts by itself"), h("span", h("i"), "Only what you start")),
        grid,
        note(dirty() ? `Not saved yet: ${total} of 168 hours a week.` : `Off-hours ${oh.label || ""}, ${oh.state || ""}. ${total} of 168 hours a week.${nowTxt}`));
      save.disabled = !dirty() || !d.start || !d.end;
    }
    const changed = () => { ohDraft = dirty() ? d : null; redraw(); };
    from.addEventListener("input", () => { d.start = from.value; changed(); });
    to.addEventListener("input", () => { d.end = to.value; changed(); });
    const chips = h("div.settings-days", { role: "group", "aria-label": "Off-hours all day" }, DAYS.map((n, i) =>
      h("button.settings-chip", { type: "button", "data-day": n, "aria-pressed": String(d.days.has(i)), onclick: (e) => {
        d.days.has(i) ? d.days.delete(i) : d.days.add(i); e.currentTarget.setAttribute("aria-pressed", String(d.days.has(i))); changed(); } }, n)));
    save.addEventListener("click", async () => {
      const parts = [];
      if (d.start !== oh.start || d.end !== oh.end) parts.push(`${d.start}-${d.end}`);
      if (daysTxt(d.days) !== daysTxt(savedDays)) parts.push("--days", daysTxt(d.days));
      if (!parts.length) return;
      save.disabled = true; err.textContent = "";
      try { const j = await api("/api/act", { action: "offhours", id: "", text: parts.join(" ") }); ohDraft = null; again(j.out ? j.out.split("\n")[0] : "Saved."); }
      catch (e) { err.textContent = e.message; save.disabled = false; }
    });
    redraw();
    body.append(h("div.settings-block", wk,
      h("div.settings-ohedit",
        h("label.settings-field", "From", from), h("label.settings-field", "to", to),
        h("span.settings-pre", "All day"), chips, save, ohDraft ? h("button.btn.text", { type: "button", onclick: () => { ohDraft = null; draw(at.main, at.key, true); } }, "Undo") : null),
      err));

    // the order work starts in, from the dispatcher's own pickup()
    const line = h("div.list.settings-line", h("p.loading", "Reading the order…"));
    body.append(h("section.sec.settings-subsec", { "aria-label": "Order work starts in" }, head("Order work starts in"), line));
    api("/api/schedule").then(j => {
      const rows = (j.line || []).slice(0, 15);
      line.replaceChildren(...(rows.length ? rows.map((t, i) => h("div.line.settings-oline",
        h("span.settings-place", String(t.place || i + 1)), h("span.id", `#${t.id}`),
        h("span.t", h("span.tt", t.title), t.why ? h("span.o", t.why) : null),
        h("span.when", (t.waits && t.waits[0] && t.waits[0].text) || t.sched || ""))) : [h("p.settings-empty", "Nothing waits to start.")]));
      if ((j.line || []).length > rows.length) line.append(h("p.settings-empty", `And ${j.line.length - rows.length} more.`));
    }).catch(e => line.replaceChildren(h("p.err", e.message)));
    body.append(note("Plans are written at any hour. To put a task first, use its own page or tell Varys."));

    // the chief of staff: its switch, its limit, and the rest
    body.append(h("section.sec.settings-subsec", { "aria-label": "Chief of staff" }, head("Chief of staff"),
      h("div.list", ["cos", "prep_limit", "cos_more", "cos_names"].map(row).map(settingRow).filter(Boolean))));

    // the timing rows
    body.append(h("section.sec.settings-subsec", { "aria-label": "Timing" }, head("Timing"),
      h("div.list", ["away", "quiet", "heartbeat", "heartbeat_act", "digest"].map(row).map(settingRow).filter(Boolean))));

    // everything periodic or timed
    body.append(timedList());
  }

  let newSched = false;
  function timedList() {
    const rows = S.timed || [];
    const tell = { change: "when something's new", always: "every time", never: "never, just logged" };
    const slot = h("div.settings-slot");
    const list = h("div.list.settings-timed", rows.length ? rows.map(r => {
      const st = r.status === "on" ? (r.until_kind === "once" ? "once" : "on") : r.status;
      const run = async (body, msg) => { const j = await api("/api/sched", body); again(j.out || msg); };
      const acts = r.source === "schedule" ? [
        r.status === "on" ? h("button.btn", { type: "button", "data-act": "pause", onclick: () => run({ action: "pause", id: r.id }, "Paused.").catch(e => toast(e.message)) }, "Pause")
          : h("button.btn", { type: "button", "data-act": "resume", onclick: () => run({ action: "resume", id: r.id }, "On.").catch(e => toast(e.message)) }, "Resume"),
        h("button.btn.text", { type: "button", "data-act": "run", onclick: () => confirmIn(slot, `Run "${r.what}" on the next tick (within 3 minutes)?`, "Yes, run it", () => run({ action: "run", id: r.id })) }, "Run now"),
        h("button.btn.text", { type: "button", "data-act": "rm", onclick: () => confirmIn(slot, `Delete "${r.what}"?`, "Yes, delete it", () => run({ action: "rm", id: r.id }), true) }, "Delete"),
      ] : [];
      return h("div.settings-titem", { "data-src": r.source, "data-id": r.id || "" },
        h("span.settings-state" + (st === "on" || st === "once" ? ".on" : ""), st),
        h("span.settings-what", h("span.settings-label", r.what), h("span.settings-help", [r.kind_words, r.when, r.source === "service" ? null : r.kind === "reminder" ? "tells you at the time" : tell[r.tell] ? `tells you ${tell[r.tell]}` : null,
          r.next_at && r.status === "on" ? `next ${new Date(r.next_at * 1000).toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" })}` : null].filter(Boolean).join(" · "))),
        h("span.actions", acts));
    }) : [h("p.settings-empty", "Nothing timed.")]);
    const sec = h("section.sec.settings-subsec", { "aria-label": "Schedules" },
      head("Schedules", rows.filter(r => r.source === "schedule").length, h("button.btn", { type: "button", "data-act": "new-schedule", onclick: () => { newSched = !newSched; draw(at.main, at.key, true); } }, newSched ? "Close" : "New schedule")),
      list, slot);
    if (newSched) sec.append(schedForm());
    sec.append(note("A schedule that fails three times in a row pauses itself and tells you. Or just say it to Varys: \"check Slack for Sam every 10 min until Friday\"."));
    return sec;
  }
  function schedForm() {
    const HINT = { slack: "who|about what (Design Lead|the mockups)", check: "the question a small model answers in one line", ask: "what Varys should ask or do",
      command: "a command (the gate refuses what only you decide)", reminder: "what to remind you of" };
    const v = { kind: "reminder", tell: "change" };
    const what = h("input.settings-input.wide", { type: "text", "aria-label": "What", "data-f": "what", placeholder: "Check the field app's numbers" });
    const doo = h("input.settings-input.wide", { type: "text", "aria-label": "Action", "data-f": "do", placeholder: HINT.reminder });
    const when = h("input.settings-input.wide", { type: "text", "aria-label": "When", "data-f": "when", value: "daily 09:00", placeholder: "every 10m · daily 10:07 · weekdays 09:00 · at 17:00 · in 2h" });
    const until = h("input.settings-input.wide", { type: "text", "aria-label": "Until", "data-f": "until", placeholder: "a date (2027-01-15), once, or empty for always" });
    const err = h("p.err", { role: "alert" });
    const save = h("button.btn.primary", { type: "button", "data-act": "save-schedule" }, "Save schedule");
    save.addEventListener("click", async () => {
      err.textContent = ""; save.disabled = true;
      try { const j = await api("/api/sched", { action: "add", what: what.value.trim(), kind: v.kind, do: doo.value.trim(), when: when.value.trim(), tell: v.tell, until: until.value.trim() });
        newSched = false; again(j.out || "Saved."); }
      catch (e) { err.textContent = e.message; save.disabled = false; }
    });
    return h("div.settings-panel", { "data-panel": "schedule" }, h("div.settings-form",
      h("label", "What"), what,
      h("label", "How"), seg([["reminder", "Reminder"], ["slack", "Slack watch"], ["check", "Cheap check"], ["ask", "Ask Varys"], ["command", "Command"]], v.kind, "How", (k) => { v.kind = k; doo.placeholder = HINT[k]; return true; }),
      h("label", "Action"), doo, h("label", "When"), when,
      h("label", "Tell me"), seg([["change", "When it changes"], ["always", "Every time"], ["never", "Never"]], v.tell, "Tell me", (k) => { v.tell = k; return true; }),
      h("label", "Until"), until), err, h("div.actions.settings-left", save));
  }

  // ================= Permission gate =================
  function gate(body) {
    body.append(h("div.list.settings-table.settings-gate", { role: "table", "aria-label": "Kinds of step" },
      h("div.settings-tr.hd", { role: "row" }, ["Kind of step", "Example", "Rule"].map(t => h("span", { role: "columnheader" }, t))),
      h("div.settings-tr", { role: "row", "data-kind": "read" }, h("span", { role: "cell" }, h("b", "Read files and run tests in a workspace")),
        h("span.settings-mono", { role: "cell" }, "pytest tests/sync"), h("span", { role: "cell" }, h("span.settings-rule", "Allowed"))),
      GATE_KINDS.map(([label, ex, k]) => h("div.settings-tr", { role: "row", "data-kind": k }, h("span", { role: "cell" }, h("b", label)),
        h("span.settings-mono", { role: "cell" }, ex), h("span", { role: "cell" }, h("span.settings-rule.ask", "Asks you"))))));
    body.append(note("These rules are the gate's own. On the phone, a production, data, send, share, credential, money or delete step also needs your fingerprint."));
    body.append(h("section.sec.settings-subsec", { "aria-label": "Set in the settings file" }, head("Set in the settings file"),
      h("div.list", ["trust", "gate_staging", "gate_precious", "gate_db"].map(row).map(settingRow).filter(Boolean)),
      note("Not changed from here: each widens what runs without you, so it stays a change by hand in ", h("code", (SET && SET.config_file) || "the settings file"), ".")));
    const kinds = new Set(GATE_KINDS.map(k => k[2]).concat(["money"]));
    const stops = ((S.needs_view || {}).rows || []).filter(r => kinds.has(r.kind));
    body.append(h("section.sec.settings-subsec", { "aria-label": "Waiting at the gate" }, head("Waiting at the gate", stops.length || null),
      h("div.list", stops.length ? stops.map(r => h("a.line.settings-stop", { href: "#/", "data-key": r.key },
        h("span.settings-youdot", { "aria-hidden": "true" }), h("span.id", r.task ? `#${r.task}` : "need"),
        h("span.t", h("span.tt", r.ask || r.title), h("span.o", `${V.KIND[r.kind] || cap(r.kind)}${r.task && r.title && r.ask ? ` · ${r.title}` : ""}`)),
        h("span.when", r.updated_at ? ago(r.updated_at) : ""))) : [h("p.settings-empty", "Nothing waits at the gate.")])));
  }

  // ================= Workspaces =================
  const openWs = new Set();
  let addingWs = false;
  const CHANGES = [["worktree", "A worktree per task"], ["branch", "A branch"], ["in-place", "In place"]];
  function workspaces(body) {
    const ws = S.workspaces || [];
    headAct(body, h("button.btn", { type: "button", "data-act": "add-workspace", onclick: () => { addingWs = !addingWs; draw(at.main, at.key, true); } }, addingWs ? "Close" : "Add workspace"));
    if (addingWs) body.append(addWorkspace());
    const list = h("div.list.settings-ws");
    for (const w of ws) {
      const open = openWs.has(w.id);
      list.append(h("div.settings-wsrow", { "data-ws": w.id },
        h("span.settings-wsicon", icon("s-folder")),
        h("span.settings-what", h("span.settings-label", w.name, w.is_default ? h("span.settings-tag", "default") : null),
          h("span.settings-help.settings-mono", w.folder), w.about ? h("span.settings-help", w.about) : null),
        h("span.settings-what.settings-wsmeta", h("span", w.account ? `Account ${w.account}` : "Any account"),
          h("span.settings-help", [(CHANGES.find(c => c[0] === w.changes) || [0, w.changes])[1], w.tracker && w.tracker !== "none" ? `tracker ${w.tracker}` : null].filter(Boolean).join(", "))),
        h("span.settings-meta", `${w.open || 0} open`),
        h("button.btn.text", { type: "button", "aria-expanded": String(open), "data-act": "edit", onclick: () => { open ? openWs.delete(w.id) : openWs.add(w.id); draw(at.main, at.key, true); } }, open ? "Close" : "Edit")));
      if (open) list.append(wsEditor(w));
    }
    if (!ws.length) list.append(h("p.settings-empty", "No workspace yet."));
    body.append(list, note("Workers never open a folder that isn't listed here. Changes apply to the next task that starts."));
  }
  function wsEditor(w) {
    const v = { account: w.account || "", tracker: w.tracker || "none", changes: w.changes || "worktree" };
    const about = h("input.settings-input.wide", { type: "text", value: w.about || "", "aria-label": "What goes here", "data-f": "about" });
    const name = h("input.settings-input", { type: "text", value: w.name, "aria-label": "Name", size: 14 });
    const err = h("p.err", { role: "alert" });
    const slot = h("div.settings-slot");
    const run = async (b) => { err.textContent = ""; try { const j = await api("/api/ws", b); openWs.delete(w.id); again(j.out || "Saved."); } catch (e) { err.textContent = e.message; } };
    return h("div.settings-ed", { "data-ed": w.id }, h("div.settings-form",
      h("label", "What goes here"), about,
      h("label", "Account"), seg([["", "Any"], ...(S.accounts || []).map(a => [a.name, a.name])], v.account, "Account", (k) => { v.account = k; return true; }),
      h("label", "Changes"), seg(CHANGES, v.changes, "Changes", (k) => { v.changes = k; return true; }),
      h("label", "Tracker"), seg([["none", "None"], ["beads", "Beads"]], v.tracker, "Tracker", (k) => { v.tracker = k; return true; }),
      h("label", "Name"), h("div.settings-inline", name, h("button.btn", { type: "button", onclick: () => name.value.trim() && name.value.trim() !== w.name && run({ action: "rename", id: w.id, name: name.value.trim() }) }, "Rename"))),
    err,
    h("div.actions.settings-left",
      h("button.btn.primary", { type: "button", "data-act": "save-ws", onclick: () => run({ action: "set", id: w.id, about: about.value.trim(), account: v.account || null, tracker: v.tracker, changes: v.changes }) }, "Save"),
      h("button.btn.text", { type: "button", onclick: () => { openWs.delete(w.id); draw(at.main, at.key, true); } }, "Cancel"),
      h("span.settings-gap"),
      w.is_default ? null : h("button.btn", { type: "button", onclick: () => run({ action: "default", id: w.id }) }, "Make default"),
      w.is_default ? null : h("button.btn", { type: "button", disabled: w.open ? true : null, title: w.open ? "Finish, drop or move its open tasks first" : null,
        onclick: () => confirmIn(slot, `Remove ${w.name}? Its finished tasks keep the name.`, "Yes, remove it", async () => { const j = await api("/api/ws", { action: "rm", id: w.id }); openWs.delete(w.id); again(j.out); }, true) }, "Remove…")),
    slot);
  }
  function addWorkspace() {
    const name = h("input.settings-input", { type: "text", "aria-label": "Name", placeholder: "Field app", size: 16, "data-f": "name" });
    const folder = h("input.settings-input.wide", { type: "text", "aria-label": "Folder", placeholder: "~/work/field-app", "data-f": "folder" });
    const about = h("input.settings-input.wide", { type: "text", "aria-label": "What goes here", placeholder: "what kind of task belongs here" });
    const v = { account: "", changes: "worktree" };
    const checks = h("div.settings-checks", { "aria-live": "polite" }, h("p.settings-note", "Type a folder to check it."));
    const err = h("p.err", { role: "alert" });
    const add = h("button.btn.primary", { type: "button", disabled: true, "data-act": "save-workspace" }, "Add workspace");
    let last = null, t = null;
    const can = () => { add.disabled = !(last && last.ok && name.value.trim()); };
    async function check() {
      const f = folder.value.trim();
      if (!f) { last = null; checks.replaceChildren(h("p.settings-note", "Type a folder to check it.")); can(); return; }
      let j; try { j = await api("/api/ws", { action: "check", folder: f }); } catch (e) { checks.replaceChildren(h("p.err", e.message)); return; }
      if (folder.value.trim() !== f) return;
      const c = last = j.check || {};
      const ok = (txt) => h("p.ok", h("span.dot.run"), txt), no = (txt) => h("p", h("span.dot"), txt);
      checks.replaceChildren(...(c.ok ? [ok("The folder exists and you own it"),
        c.git ? ok(`A git repo, on ${c.git.branch}`) : no("Not a git repo: a worker edits it in place"),
        c.claude_md ? ok("CLAUDE.md here: workers follow it") : no("No CLAUDE.md here: workers follow only their brief")]
        : [h("p.err", c.why || "Not a folder you can use")]));
      can();
    }
    folder.addEventListener("input", () => { clearTimeout(t); t = setTimeout(check, 250); });
    name.addEventListener("input", can);
    add.addEventListener("click", async () => {
      add.disabled = true; err.textContent = "";
      try { const j = await api("/api/ws", { action: "add", name: name.value.trim(), folder: folder.value.trim(), about: about.value.trim(), account: v.account || null, tracker: "none", changes: v.changes });
        addingWs = false; again(j.out || "Added."); }
      catch (e) { err.textContent = e.message; can(); }
    });
    return h("div.settings-panel", { "data-panel": "workspace", role: "group", "aria-label": "Add a workspace" }, h("h3", "Add a workspace"),
      h("div.settings-form", h("label", "Name"), name, h("label", "Folder"), folder, h("label", "What goes here"), about,
        h("label", "Account"), seg([["", "Any"], ...(S.accounts || []).map(a => [a.name, a.name])], "", "Account", (k) => { v.account = k; return true; }),
        h("label", "Changes"), seg(CHANGES, "worktree", "Changes", (k) => { v.changes = k; return true; }),
        h("label", "Checks"), checks),
      err, h("div.actions.settings-left", add, h("span.settings-note", "Adding it trusts the folder on every account.")));
  }

  // ================= Phone and notifications =================
  function phone(body) {
    const r = row("devices") || {};
    const box = h("div.list.settings-devices", h("p.loading", "Reading the phones…"));
    if (V.phone) body.append(V.phone.thisPhone());
    body.append(box);
    const when = (ts) => (ts ? ago(ts) : "never");
    const drawDevices = (v) => {
      const L = v.link || {}, desk = v.here === "local";
      const slot = h("div.settings-slot");
      box.replaceChildren(...[
        h("div.settings-item.settings-link", h("span.settings-wsicon", h("span.dot" + (L.state === "up" ? ".run" : ""))),
          h("span.settings-what", h("span.settings-label", L.line || "The phone link"),
            h("span.settings-help", L.state === "up" ? (L.open || "") : (L.next ? `Next: ${L.next}` : "")))),
        ...(v.devices || []).map(d => h("div.settings-item.settings-dev", { "data-device": d.id },
          h("span.settings-wsicon", icon("s-phone")),
          h("span.settings-what", h("span.settings-label", d.name || "A phone", v.me === d.id ? h("span.settings-tag", "this phone") : null),
            h("span.settings-help", `First opened ${when(d.created_at)}, last seen ${when(d.last_seen)}${d.key ? ", fingerprint set up" : ""}`)),
          h("span.settings-state" + (d.push ? ".on" : ""), d.push ? "Notifications on" : "Notifications off"),
          h("span.actions",
            d.push ? h("button.btn", { type: "button", "data-act": "test", onclick: async (e) => { const b = e.currentTarget; b.disabled = true;
              try { const j = await api("/api/devices", { action: "test", id: d.id }); toast(j.out || "Sent."); } catch (x) { toast(x.message); } b.disabled = false; } }, "Send a test") : null,
            desk || v.me === d.id ? h("button.btn.text", { type: "button", "data-act": "forget", onclick: () => confirmIn(slot,
              `Forget ${d.name || "this phone"}? Its notifications and fingerprint go. Still on your private network, it comes back as a new phone next time.`, "Yes, forget it",
              async () => { const j = await api("/api/devices", { action: "unpair", id: d.id }); again(j.out || "Forgotten."); }, true) }, "Forget") : null))),
        (v.devices || []).length ? null : h("p.settings-empty", "No phone has opened it yet."),
        slot,
        h("div.settings-item.settings-pair", h("span.settings-wsicon", icon("s-phone")),
          h("span.settings-what", h("span.settings-label", "Pair another phone"),
            h("span.settings-help", L.open || "Open Varys on a phone signed in to your private network: no code to type.")))].filter(Boolean));
    };
    if (r.link) drawDevices({ link: r.link, devices: r.devices || [], here: ["localhost", "127.0.0.1"].includes(location.hostname) ? "local" : "remote", me: null });
    api("/api/devices").then(drawDevices).catch(e => box.replaceChildren(h("p.err", e.message)));
    body.append(h("section.sec.settings-subsec", { "aria-label": "Tell me when" }, head("Tell me when"),
      h("div.list", ["push", "heartbeat", "quiet_hours", "chat_live"].map(row).map(settingRow).filter(Boolean)),
      note("A plan or a step that waits for your decision always reaches your phone, even in quiet hours.")));
    const calls = ["call", "call_voice"].map(row).map(settingRow).filter(Boolean);
    if (calls.length) body.append(h("section.sec.settings-subsec", { "aria-label": "Calls" }, head("Voice calls"), h("div.list", calls)));
  }

  // ================= Appearance =================
  function setTheme(t) {
    localStorage.setItem("varys-theme", t);
    document.documentElement.dataset.theme = t;
  }
  function appearance(body) {
    const cur = localStorage.getItem("varys-theme") === "light" ? "light" : "dark";
    const card = (t, label) => h("button.settings-theme", { type: "button", role: "radio", "aria-checked": String(cur === t), "data-theme-pick": t,
      onclick: () => { setTheme(t); draw(at.main, at.key, true); } },
      h("span.settings-preview", { "data-preview": t }, h("i.b1"), h("i.b2"), h("i.b3")),
      h("span.settings-themelbl", h("span.settings-radio"), label));
    body.append(h("div.settings-themes", { role: "radiogroup", "aria-label": "Theme" }, card("dark", "Dark"), card("light", "Light")));
    body.append(note("Kept in this browser. A link with ?theme=light or ?theme=dark sets it too."));
    const rows = ["links", "keys"].map(row).map(settingRow).filter(Boolean);
    if (rows.length) body.append(h("section.sec.settings-subsec", { "aria-label": "More" }, head("More"), h("div.list", rows)));
  }

  // ================= Pause and shut down =================
  function pause(body) {
    const hs = S.health || {}, paused = !!(hs.paused || S.paused), down = !!hs.shutdown;
    const slot1 = h("div.settings-slot"), slot2 = h("div.settings-slot");
    const sys = async (b) => { const j = await api("/api/system", b); again(j.out || "Done."); };
    let stopWorkers = false;
    body.append(h("div.list.settings-cards",
      h("div.settings-item.settings-big", { "data-card": "pause" }, h("span.settings-wsicon", icon(paused ? "s-play" : "s-pause")),
        h("span.settings-what", h("span.settings-label", paused ? "Varys is paused" : "Pause Varys"),
          h("span.settings-help", paused ? `Nothing new starts${hs.paused_at ? ` since ${clock(hs.paused_at)}` : ""}. Running work finishes. Chat still works.`
            : "Running tasks finish their current step and wait. No new task starts. Chat still works."), slot1),
        paused ? h("button.btn.primary", { type: "button", "data-act": "resume", onclick: () => sys({ action: "resume" }).catch(e => toast(e.message)) }, "Resume")
          : h("button.btn", { type: "button", "data-act": "pause", onclick: () => confirmIn(slot1, "Pause the queue? Nothing new starts until you resume.", "Yes, pause", () => sys({ action: "pause" })) }, "Pause")),
      down ? h("div.settings-item.settings-big", { "data-card": "start" }, h("span.settings-wsicon", icon("s-power")),
        h("span.settings-what", h("span.settings-label", "Varys is shut down"), h("span.settings-help", "Start brings Varys's session and the queue back."), slot2),
        h("button.btn.primary", { type: "button", "data-act": "start", onclick: () => confirmIn(slot2, "Start Varys again?", "Yes, start", () => sys({ action: "start" })) }, "Start"))
        : h("div.settings-item.settings-big.settings-dangerrow", { "data-card": "shutdown" }, h("span.settings-wsicon.settings-bad", icon("s-x")),
          h("span.settings-what", h("span.settings-label.settings-bad", "Shut down"),
            h("span.settings-help", "Varys's session ends and the queue stops. With workers too, every worker session ends at once; unsaved work in their folders stays as it is."),
            h("span.settings-inline", sw(false, "Stop workers too", (v) => { stopWorkers = v; return true; }), h("span", "Stop workers too")), slot2),
          h("button.btn.settings-danger", { type: "button", "data-act": "shutdown", onclick: () => confirmIn(slot2,
            stopWorkers ? "Shut Varys down and end every worker session now?" : "Shut Varys down? Running workers finish on their own.",
            "Yes, shut down", () => sys({ action: "shutdown", stop_workers: stopWorkers }), true) }, "Shut down…"))));
    const running = (S.tasks || []).filter(t => t.status === "running");
    body.append(h("section.sec.settings-subsec", { "aria-label": "What would stop" }, head("What would stop", running.length || null),
      h("div.list", running.length ? running.map(t => h("a.line", { href: `#/task/${t.id}` }, h("span.mark.run", h("span.dot.run")), h("span.id", `#${t.id}`),
        h("span.t", h("span.tt", t.title)), h("span.when", [t.account ? `Account ${t.account}` : null, t.started_at ? `${ago(t.started_at).replace(" ago", "")} in` : null].filter(Boolean).join(", "))))
        : [h("p.settings-empty", "Nothing is running now.")])));
  }

  V.page("settings", { title: "Settings", render });
})();
