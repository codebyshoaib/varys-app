// page-stats.js: the stats page of the new interface (#/stats, #/stats/week, #/stats/month).
// Each account's 5-hour and weekly use with its stop line (from /api/state `accounts`, the week's line from /api/pool),
// work through the range stacked by account with night work outlined (/api/stats `sessions`, `off_hours`), the range in
// numbers (/api/perf, /api/stats `totals` and markers, /api/misses) and this computer (/api/state `machine`, `sessions`).
// Behaviour after godfather-stats.js; no numbers are made up here that the queue doesn't give. Plain DOM and SVG.
"use strict";
(function () {
  const { h } = V;
  const NS = "http://www.w3.org/2000/svg";
  function s(tag, attrs, ...kids) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null && v !== false) el.setAttribute(k, v);
    for (const k of kids.flat()) if (k != null && k !== false) el.append(k instanceof Node ? k : document.createTextNode(String(k)));
    return el;
  }

  // the range: #/stats (24 hours), #/stats/week, #/stats/month
  const RANGES = [
    { key: null, since: "24h", label: "24 hours", span: "day", bucket: 3600, unit: "hour", last: "the last 24 hours" },
    { key: "week", since: "7d", label: "7 days", span: "week", bucket: 6 * 3600, unit: "six hours", last: "the last 7 days" },
    { key: "month", since: "30d", label: "30 days", span: "month", bucket: 86400, unit: "day", last: "the last 30 days" },
  ];
  const rangeOf = (arg) => RANGES.find(r => r.key === (arg || null)) || RANGES[0];

  // ---- words and numbers ----
  const hm = (t) => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const dayHm = (t) => `${new Date(t * 1000).toLocaleDateString("en-GB", { weekday: "short" })} ${hm(t)}`;
  const dayDate = (t) => new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  function dur(sec) {
    const m = Math.round(Math.max(0, sec || 0) / 60);
    if (m < 1) return sec > 0 ? "under a min" : "0 min";
    if (m < 60) return `${m} min`;
    const hh = Math.floor(m / 60), mm = m % 60;
    if (hh < 48) return mm ? `${hh} h ${mm} min` : `${hh} h`;
    const d = Math.floor(hh / 24), r = hh % 24;
    return r ? `${d} d ${r} h` : `${d} d`;
  }
  function compact(n) {
    n = +n || 0; const a = Math.abs(n);
    for (const [div, u] of [[1e9, "B"], [1e6, "M"], [1e3, "k"]]) if (a >= div) return (n / div).toFixed(a >= div * 10 ? 0 : 1) + u;
    return String(Math.round(n));
  }
  const pct = (x) => `${Math.round(x)}%`;
  const gb = (x) => { const v = Math.round(x * 10) / 10; return String(v); };
  // a reset time: ISO text or epoch seconds; today's as 10:40, later ones as Mon 00:00
  function resets(v) {
    if (v == null || v === "") return null;
    const t = typeof v === "number" ? (v > 1e12 ? v / 1000 : v) : Date.parse(v) / 1000;
    if (!isFinite(t)) return null;
    return t - Date.now() / 1000 < 20 * 3600 ? hm(t) : dayHm(t);
  }

  // ---- what this page keeps between draws ----
  const cache = {};      // range since -> {at, D, perf, misses, err}
  const pools = {};      // account -> {at, d}
  let view = null;       // {main, R, acctBox, compBox, numBox, workBox, lineEl, token}
  let token = 0;

  // ---- a meter: label, value, a 4px bar with the stop line, a line under it ----
  function meter(label, value, frac, opts = {}) {
    const fill = frac == null ? null : Math.max(0, Math.min(1, frac));
    const track = h("div.stats-track", { role: fill == null ? null : "meter", "aria-label": label,
      "aria-valuenow": fill == null ? null : Math.round(fill * 100), "aria-valuemin": fill == null ? null : 0, "aria-valuemax": fill == null ? null : 100 },
      fill == null ? null : h("i" + (opts.high ? ".high" : ""), { style: `width:${(fill * 100).toFixed(1)}%` }),
      opts.tick != null ? h("b.stats-tick", { style: `left:${Math.min(100, opts.tick)}%`, title: opts.tickTitle || null }) : null);
    return h("div.stats-meter" + (opts.cls || ""), { title: opts.title || null },
      h("div.stats-mtop", h("span.k", label), h("span.v" + (fill == null ? ".unk" : opts.high ? ".high" : ""), value)),
      track,
      opts.under ? h("div.stats-under", opts.under) : null);
  }

  // ---- accounts: from /api/state ----
  const LOGIN_DEAD = new Set(["refresh-expired", "401"]);
  function acctWords(a) {
    const bits = [];
    if (a.godfather) bits.push("Varys's own account");
    if (a.mode === "nights") bits.push("night work only");
    else if (a.mode === "handed") bits.push(`handed to ${a.owner || "someone else"}`);
    else bits.push("shared with the queue");
    if (a.owner && a.mode !== "handed") bits.push(`${a.owner}'s seat`);
    const c = a.credential || {};
    if (c.kind === "token") bits.push("a token");
    if (c.days_left != null && c.days_left < 8 && !c.dead) bits.push(`its login ends in ${V.plural(Math.round(c.days_left), "a day", `${Math.round(c.days_left)} days`)}`);
    return V.cap(bits.join(", "));
  }
  function acctState(a, S) {
    const u = a.usage || {}, c = a.credential || {}, p = a.policy || {};
    if (LOGIN_DEAD.has(u.auth) || c.dead) return { text: "Login expired", dot: "bad", dead: true };
    const run = (S.tasks || []).filter(t => t.status === "running" && (t.session_account || t.account) === a.name);
    if (p.hard) return { text: "Over its limit, work paused", dot: "bad" };
    if (run.length) return { text: `Running ${run.slice(0, 2).map(t => "#" + t.id).join(", ")}${run.length > 2 ? ` +${run.length - 2}` : ""}`, dot: "run" };
    if (p.launch === false && !p.unknown) return { text: "No new work", dot: "" };
    return { text: "Idle", dot: "" };
  }
  function weekLine(name) {
    const P = pools[name] && pools[name].d;
    if (!P || !(P.points || []).length) return null;
    const W = 200, H = 18, span = (P.until - P.since) || 1;
    const x = (t) => ((t - P.since) / span) * W, y = (v) => H - 1 - (H - 2) * Math.max(0, Math.min(100, v)) / 100;
    const d = P.points.map((p, i) => `${i ? "L" : "M"}${x(p.at).toFixed(1)},${y(p.week).toFixed(1)}`).join("");
    const last = P.points[P.points.length - 1];
    return h("div.stats-weekline", { title: `The week's use, hour by hour, over the last 7 days (now ${pct(last.week)})` },
      s("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", "aria-hidden": "true" },
        P.launch ? s("line", { x1: 0, x2: W, y1: y(P.launch), y2: y(P.launch), class: "stats-wl-cap" }) : null,
        s("path", { d, class: "stats-wl", "vector-effect": "non-scaling-stroke" })),
      h("span", "7 days"));
  }
  function loadPools(S) {
    for (const a of S.accounts || []) {
      const p = pools[a.name];
      if (p && Date.now() - p.at < 300000) continue;
      pools[a.name] = { at: Date.now(), d: p && p.d };
      V.api(`/api/pool?name=${encodeURIComponent(a.name)}`).then(d => {
        pools[a.name] = { at: Date.now(), d };
        if (view && view.main.isConnected) drawAccounts();
      }).catch(() => { /* the week's line is extra: without it the meters still say it */ });
    }
  }
  function account(a, S) {
    const u = a.usage || {}, caps = a.caps || {};
    const c5 = (caps.five_hour || {}).launch ?? a.launch_cap, c7 = (caps.seven_day || {}).launch;
    const h5 = (caps.five_hour || {}).hard ?? a.hard_cap, h7 = (caps.seven_day || {}).hard;
    const st = acctState(a, S);
    const ok = u.ok && u.five_hour != null;
    const stale = u.stale ? " (an older reading)" : "";
    const why = !u.ok ? (u.error || (a.credential && a.credential.word) || "not read yet") : null;
    const r5 = ok ? resets(u.five_hour_resets) : null, r7 = ok ? resets(u.seven_day_resets) : null;
    return h("article.stats-acct" + (st.dead ? ".dead" : ""), { "data-account": a.name, "aria-label": `Account ${a.name}` },
      h("div.stats-ahead",
        h("div.stats-aname", h("h3", `Account ${a.name}`), h("span.stats-awords", acctWords(a))),
        h("span.stats-chip", h("span.dot" + (st.dot ? "." + st.dot : "")), st.text)),
      meter("5-hour window", ok ? pct(u.five_hour) + stale : "unknown", ok ? u.five_hour / 100 : null,
        { tick: c5, tickTitle: c5 != null ? `stop line ${pct(c5)}` : null, high: ok && h5 != null && u.five_hour >= h5,
          under: ok ? (r5 ? `resets ${r5}` : null) : why, cls: ".five", title: ok ? null : why }),
      meter("This week", u.ok && u.seven_day != null ? pct(u.seven_day) + stale : "unknown", u.ok && u.seven_day != null ? u.seven_day / 100 : null,
        { tick: c7, tickTitle: c7 != null ? `stop line ${pct(c7)}` : null, high: u.ok && h7 != null && u.seven_day >= h7,
          under: r7 ? `resets ${r7}` : null, cls: ".week" }),
      weekLine(a.name),
      st.dead ? h("div.actions.stats-aact", h("a.btn", { href: "#/settings" }, "Sign in again")) : null);
  }
  function drawAccounts() {
    if (!view) return;
    const S = V.state();
    const box = view.acctBox;
    if (!S) { box.replaceChildren(h("p.loading", "Reading the accounts…")); return; }
    const A = S.accounts || [];
    if (!A.length) { box.replaceChildren(h("p.loading", "No Claude accounts are set up yet."), h("a.btn", { href: "#/settings" }, "Add one in Settings")); return; }
    const caps = [...new Set(A.map(a => ((a.caps || {}).five_hour || {}).launch ?? a.launch_cap).filter(x => x != null))];
    view.acctN.textContent = String(A.length);
    box.replaceChildren(
      h("div.stats-accts", A.map(a => account(a, S))),
      h("p.stats-note", caps.length === 1
        ? `The tick on each bar is the stop line: Varys starts no new work on an account past ${pct(caps[0])}.`
        : "The tick on each bar is that account's stop line: Varys starts no new work on it past the line."));
    loadPools(S);
  }

  // ---- this computer: from /api/state ----
  function drawComputer() {
    if (!view) return;
    const S = V.state(), box = view.compBox;
    if (!S || !S.machine) { box.replaceChildren(h("p.loading", "Reading this computer…")); return; }
    const m = S.machine, D = (cache[view.R.since] || {}).D, lim = (D && D.machine) || {};
    const rows = [];
    if (m.load1 != null && m.cores) {
      const per = m.load1 / m.cores;
      rows.push(meter("Processor", pct(Math.min(100, per * 100)), per,
        { title: `load ${m.load1} on ${m.cores} cores`, high: lim.load_launch != null && per > lim.load_launch,
          tick: lim.load_launch != null && lim.load_launch <= 1 ? lim.load_launch * 100 : null, tickTitle: "Varys holds new work past this" }));
    }
    if (m.mem_total_gb) {
      const used = Math.max(0, m.mem_total_gb - (m.mem_avail_gb || 0));
      const hold = lim.mem_launch_pct;  // hold new sessions with less than this % free
      rows.push(meter("Memory", `${gb(used)} of ${gb(m.mem_total_gb)} GB`, used / m.mem_total_gb,
        { title: `${gb(m.mem_avail_gb || 0)} GB free`, high: hold != null && (100 * (m.mem_avail_gb || 0) / m.mem_total_gb) < hold,
          tick: hold != null ? 100 - hold : null, tickTitle: hold != null ? `Varys holds new sessions with under ${hold}% free` : null }));
    }
    if (m.disk_free_gb != null) rows.push(h("div.stats-meter.disk", h("div.stats-mtop", h("span.k", "Disk"), h("span.v", `${gb(m.disk_free_gb)} GB free`))));
    const ss = (S.sessions || []).filter(x => x.state !== "gone");
    const names = ss.map(x => x.name).filter(Boolean);
    box.replaceChildren(...[...rows,
      m.level && m.level !== "ok" ? h("p.stats-warn", h("span.dot.bad"), m.why || `The machine is ${m.level}.`) : null,
      h("p.stats-note", names.length ? `${V.cap(V.num(names.length))} ${V.plural(names.length, "session", "sessions")} open: ${names.join(", ")}` : "No sessions open.")]
      .filter(Boolean));
  }

  // ---- work through the range: sessions at once, stacked by account ----
  function stepAt(pts, t) { let n = 0; for (const [x, v] of pts) { if (x <= t) n = v; else break; } return n; }
  function stepMax(pts, a, b) { let n = stepAt(pts, a); for (const [x, v] of pts) if (x > a && x < b) n = Math.max(n, v); return n; }
  function stepArea(pts, a, b) {  // session-seconds between a and b
    let tot = 0;
    for (let i = 0; i < pts.length; i++) {
      const x0 = Math.max(a, pts[i][0]), x1 = Math.min(b, i + 1 < pts.length ? pts[i + 1][0] : b);
      if (x1 > x0) tot += pts[i][1] * (x1 - x0);
    }
    return tot;
  }
  function bucketStart(t, size) {
    const d = new Date(t * 1000);
    if (size >= 86400) d.setHours(0, 0, 0, 0);
    else { d.setMinutes(0, 0, 0); d.setHours(d.getHours() - (d.getHours() % (size / 3600))); }
    return d.getTime() / 1000;
  }
  function seriesOf(D) {
    const S = V.state();
    const order = [...(S && S.accounts ? S.accounts.map(a => a.name) : []), ...(D.accounts || []).map(a => a.name), ...Object.keys(D.sessions || {})];
    return [...new Set(order)].filter(n => (D.sessions || {})[n] && D.sessions[n].some(p => p[1] > 0));
  }
  function workModel(D, R) {
    const names = seriesOf(D);
    const end = Math.min(D.until, D.now || D.until);
    const buckets = [];
    for (let b = bucketStart(D.since, R.bucket); b < end; b += R.bucket) {
      const a = Math.max(b, D.since), z = Math.min(b + R.bucket, end);
      buckets.push({ b, a, z, v: names.map(n => stepMax(D.sessions[n], a, z)) });
    }
    let total = 0, night = 0;
    for (const n of names) {
      total += stepArea(D.sessions[n], D.since, end);
      for (const [a, z] of D.off_hours || []) night += stepArea(D.sessions[n], Math.max(a, D.since), Math.min(z, end));
    }
    return { names, buckets, total, night, end };
  }
  function drawChart(box, D, R) {
    const M = workModel(D, R);
    const W = Math.max(280, Math.round(box.clientWidth || 600));
    const phone = W < 560;
    const H = phone ? 150 : 200, L = 22, Rm = 4, T = 22, B = 20;
    const plotW = W - L - Rm, plotH = H - T - B;
    const t0 = M.buckets.length ? M.buckets[0].b : D.since, t1 = M.buckets.length ? M.buckets[M.buckets.length - 1].b + R.bucket : D.until;
    const x = (t) => L + ((t - t0) / (t1 - t0)) * plotW;
    const top = Math.max(2, ...M.buckets.map(k => k.v.reduce((p, q) => p + q, 0)));
    const y = (v) => T + plotH - (plotH * v) / top;
    const svg = s("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", class: "stats-svg",
      "aria-label": `Sessions running at once, the most in each ${R.unit}: at most ${top} at a time.` });
    // the grid and its numbers
    const step = top <= 5 ? 1 : Math.ceil(top / 4);
    for (let v = step; v <= top; v += step) {
      svg.append(s("line", { x1: L, x2: W - Rm, y1: y(v) + 0.5, y2: y(v) + 0.5, class: "stats-grid" }),
        s("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end", class: "stats-ax" }, v));
    }
    // night work, outlined (not at a day a bar: each day holds a night)
    if (R.bucket < 86400) {
      let labelled = false;
      for (const [a, z] of D.off_hours || []) {
        const xa = x(Math.max(a, t0)), xz = x(Math.min(z, M.end));
        if (xz - xa < 3) continue;
        svg.append(s("rect", { x: xa + 0.5, y: T - 4.5, width: xz - xa - 1, height: plotH + 4.5, class: "stats-night" }));
        if (!labelled && xz - xa > 76) { svg.append(s("text", { x: xa + 6, y: T - 9, class: "stats-ax ink" }, "Night work")); labelled = true; }
      }
    }
    // the bars, stacked: the first account at the bottom
    const bw = plotW / M.buckets.length, gap = Math.max(1, Math.min(6, bw * 0.16));
    M.buckets.forEach((k) => {
      let base = 0;
      const g = s("g", { class: "stats-bar" });
      const parts = [];
      k.v.forEach((v, i) => {
        if (!v) return;
        g.append(s("rect", { x: (x(k.b) + gap / 2).toFixed(1), y: y(base + v).toFixed(1), width: Math.max(1, bw - gap).toFixed(1),
          height: (y(base) - y(base + v)).toFixed(1), class: `stats-s${Math.min(i, 3)}` }));
        parts.push(`${M.names[i]} ${v}`);
        base += v;
      });
      const label = R.bucket >= 86400 ? dayDate(k.b) : `${dayHm(k.b)} to ${hm(k.b + R.bucket)}`;
      g.append(s("title", {}, `${label}: ${parts.length ? parts.join(", ") : "nothing ran"}`));
      svg.append(g);
    });
    svg.append(s("line", { x1: L, x2: W - Rm, y1: T + plotH + 0.5, y2: T + plotH + 0.5, class: "stats-base" }));
    // times along the bottom, far enough apart to read
    const every = Math.max(1, Math.ceil(56 / bw));  // buckets between labels, so they never touch
    M.buckets.forEach((k, i) => {
      const d = new Date(k.b * 1000);
      let on, text;
      if (R.bucket >= 86400) { on = i % Math.max(every, phone ? 7 : 5) === 0; text = dayDate(k.b); }
      else if (R.bucket >= 6 * 3600) { on = d.getHours() === 0 && Math.round(i / 4) % Math.max(1, Math.ceil(every / 4)) === 0; text = d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric" }); }
      else { on = d.getHours() % Math.max(every, 3) === 0; text = hm(k.b); }
      if (on && x(k.b) + 1 + text.length * 6.8 <= W) svg.append(s("text", { x: x(k.b) + 1, y: H - 4, class: "stats-ax" }, text));
    });
    return { svg, M };
  }
  function legend(names) {
    return h("span.stats-legend", names.map((n, i) => h("span", h("i.stats-k" + Math.min(i, 3)), `Account ${n}`)));
  }
  function drawWork() {
    const { workBox: box, R } = view, c = cache[R.since];
    if (!c || (!c.D && !c.err)) { box.replaceChildren(h("p.loading", "Reading the work…")); return; }
    if (!c.D) { box.replaceChildren(h("p.err", `Couldn't read the work: ${c.err}`)); return; }
    const D = c.D;
    const holder = h("div.stats-chart");
    box.replaceChildren(holder);
    const draw = () => {
      const { svg, M } = drawChart(holder, D, R);
      const first = M.buckets.length ? M.buckets[0].b : D.since;
      const share = M.total ? Math.round((100 * M.night) / M.total) : 0;
      const tail = !M.total ? "No queue work ran in this range."
        : share >= 60 ? `Most work ran at night (${share}%), as scheduled.`
        : share > 0 ? `${share}% of it ran at night (${D.off_label || D.off_window}).` : "None of it ran at night.";
      view.legend.replaceChildren(M.names.length ? legend(M.names) : "");
      holder.replaceChildren(svg, h("p.stats-note", `Sessions running at once, the most in each ${R.unit}, ${R.bucket >= 86400 ? dayDate(first) : dayHm(first)} to now. ${tail}`));
    };
    draw();
    let lastW = holder.clientWidth;
    if (window.ResizeObserver) {
      const ro = new ResizeObserver(() => { if (!holder.isConnected) return ro.disconnect(); if (Math.abs(holder.clientWidth - lastW) > 8) { lastW = holder.clientWidth; draw(); } });
      ro.observe(holder);
    }
  }

  // ---- the range in numbers ----
  function drawNumbers() {
    const { numBox: box, R } = view, c = cache[R.since];
    if (!c || (!c.D && !c.err)) { box.replaceChildren(h("p.loading", "Counting…")); return; }
    if (!c.D) { box.replaceChildren(h("p.err", `Couldn't read the numbers: ${c.err}`)); return; }
    const D = c.D, T = D.totals || {}, S = V.state();
    const row = (k, v, opts = {}) => h("div.stats-kv", { "data-k": opts.key || null, title: opts.title || null },
      h("span.k", k), opts.href ? h("a.v", { href: opts.href }, v) : h("span.v", v));
    const rows = [];
    // tasks finished in the range (q perf); without it, the stats' own lanes
    const fin = Array.isArray(c.perf) ? c.perf.filter(p => p.status === "done" && (p.end || 0) >= D.since).length
      : (D.tasks || []).filter(t => t.status === "done" && t.spans.some(sp => sp.state === "done" && sp.start >= D.since)).length;
    rows.push(row("Tasks finished", String(fin), { key: "finished" }));
    const waited = (D.tasks || []).filter(t => t.on_you > 0);
    rows.push(row("Waited for you, on average", waited.length ? dur(T.on_you / waited.length) : "nothing waited",
      { key: "waited", title: waited.length ? `${dur(T.on_you)} in all, over ${waited.length} ${V.plural(waited.length, "task", "tasks")}` : null }));
    rows.push(row("Ran, all tasks together", dur(T.running), { key: "running", title: T.queue_waits ? `${dur(T.queue_waits)} queued for a slot or the night` : null }));
    const gates = (D.tasks || []).flatMap(t => (t.markers || []).filter(m => m.kind === "gate").map(m => ({ ...m, task: t.id })));
    const stillParked = new Set(((S && S.tasks) || []).filter(t => t.status === "parked").map(t => t.id));
    const open = new Set(gates.filter(g => stillParked.has(g.task)).map(g => g.task)).size;
    rows.push(row("Gate stops", gates.length ? `${gates.length}, ${!open ? "all answered" : open === gates.length ? "waiting on you" : `${open} waiting on you`}` : "none",
      { key: "gates", title: gates.map(g => `#${g.task}: ${g.text}`).join("\n") || null }));
    const tk = T.tokens || {};
    const accts = Object.values(T.by_account || {}).filter(v => v.output > 0).length;
    rows.push(row("Tokens written", tk.output ? `${compact(tk.output)}${accts ? ` across ${V.num(accts)} ${V.plural(accts, "account", "accounts")}` : ""}` : "none",
      { key: "tokens", title: tk.output ? `${(+tk.output).toLocaleString()} output, ${(+tk.input + tk.cache_read + tk.cache_write).toLocaleString()} input (${(+tk.cache_read).toLocaleString()} from cache)${tk.subagents_output ? `, ${(+tk.subagents_output).toLocaleString()} by sub-agents` : ""}` : null }));
    const ms = c.misses;
    if (ms && !ms.error) {
      const list = [...(ms.problems || []), ...(ms.misses || [])];
      const first = list[0];
      rows.push(row("Misses", ms.count ? `${ms.count}${first ? `: ${first.title}` : ""}` : "none",
        { key: "misses", title: list.map(m => m.title).join("\n") || null, href: first && first.task ? `#/task/${first.task}` : null }));
    }
    box.replaceChildren(h("div.stats-kvs", rows));
  }

  // ---- load the range ----
  async function load(R, force) {
    const c = cache[R.since];
    if (!force && c && c.D && Date.now() - c.at < 60000) return;
    const my = ++token;
    const [st, pf, ms] = await Promise.allSettled([V.api(`/api/stats?since=${R.since}`), V.api(`/api/perf?since=${R.since}`), V.api(`/api/misses?since=${R.since}`)]);
    if (my !== token && cache[R.since] && cache[R.since].D) return;
    cache[R.since] = { at: Date.now(), D: st.status === "fulfilled" ? st.value : (c && c.D) || null,
      err: st.status === "rejected" ? st.reason.message : null,
      perf: pf.status === "fulfilled" ? pf.value : null, misses: ms.status === "fulfilled" ? ms.value : null };
  }
  function headLine() {
    const { R, lineEl } = view, D = (cache[R.since] || {}).D, S = V.state();
    const night = (D && D.off_label) || (S && S.off_hours && S.off_hours.label);
    lineEl.textContent = `${V.cap(R.last)}, to ${hm(Date.now() / 1000)}.${night ? ` Night work runs ${night.replace("–", " to ")}.` : ""}`;
    const d = new Date();
    view.dateEl.textContent = d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }) + ", " + hm(d / 1000);
  }
  function drawRanged() {
    if (!view || !view.main.isConnected) return;
    headLine(); drawWork(); drawNumbers(); drawComputer();
  }

  V.page("stats", {
    title: "Stats",
    render(main, arg) {
      const R = rangeOf(arg);
      const sec = (title, kids, opts = {}) => h("section.sec.stats-" + opts.cls, { "aria-label": title },
        h("div.sechead", h("h2", title), opts.n || null, h("span.sub"), opts.right || null), kids);
      const acctN = h("span.n");
      const legendEl = h("span.stats-legendbox");
      view = { main, R, acctN, legend: legendEl, lineEl: h("p.stats-line"), dateEl: h("span.date"),
        acctBox: h("div"), workBox: h("div"), numBox: h("div"), compBox: h("div.stats-comp") };
      const pick = h("div.stats-range", { role: "group", "aria-label": "Range" },
        RANGES.map(r => h("button.btn" + (r === R ? ".on" : ""), { type: "button", "aria-pressed": r === R ? "true" : "false", "data-range": r.since,
          onclick: () => { if (r !== R) location.hash = "#/stats" + (r.key ? "/" + r.key : ""); } }, r.label)));
      main.append(
        h("div.pagehead", h("h1", "Stats"), view.dateEl),
        h("div.stats-top", view.lineEl, pick),
        sec("Accounts", view.acctBox, { cls: "accounts", n: acctN }),
        sec(`Work through the ${R.span}`, view.workBox, { cls: "work", right: legendEl }),
        h("div.stats-two",
          sec(`The ${R.span} in numbers`, view.numBox, { cls: "numbers" }),
          sec("This computer", view.compBox, { cls: "computer" })));
      drawAccounts(); drawRanged();
      load(R, false).then(drawRanged);
    },
    state() {
      if (!view || !view.main.isConnected) return;
      drawAccounts(); drawComputer();
      const c = cache[view.R.since];
      if (c && c.D) drawNumbers();  // gate stops still waiting are read off the state's tasks
      if (c && Date.now() - c.at > 120000) load(view.R, true).then(drawRanged);
    },
  });
})();
