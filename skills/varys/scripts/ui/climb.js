// climb.js — The Climb (#38). Each of the operator's goals is a
// mountain, each step under it a stop on the trail; the marker stands as high as the number of closed steps, a milestone is
// a camp whose lamp comes on, the top is the goal's end date. The data is a list of goals (GET /api/lists: lists[].climb,
// opq_climb.py); every change is POST /api/lists/item, as on the Lists page, so a tick by Varys, on the phone or by a step's
// task moves the marker here too.
//   V.climb.strip(S)      the Docket's strip: next step per goal, what is due today (from /api/state: lists.climb)
//   V.climb.view(hooks)   the full view, one element that is kept and updated, so the marker can walk (page-lists.js)
// The picture is an SVG made here from numbers; the operator's words only ever go in as text. Colours: tokens.css.
"use strict";
(function () {
  const { h, icon, api, cap, num, plural } = V;
  const LOOK = [{ seed: 3, px: .60 }, { seed: 8, px: .52 }, { seed: 14, px: .44 }, { seed: 21, px: .56 }, { seed: 33, px: .50 }, { seed: 41, px: .48 }];
  const gc = (g) => `--gc:var(--goal-${g.look + 1})`;
  const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const cut = (s, n) => (s.length <= n ? s : s.slice(0, n - 1).trimEnd() + "…");
  const dayOf = (iso) => new Date(iso + "T12:00:00");
  // a day in words, against the server's today
  function day(iso, today) {
    if (!iso) return "";
    const d = Math.round((dayOf(iso) - dayOf(today)) / 864e5);
    if (d === 0) return "Today";
    if (d === 1) return "Tomorrow";
    return dayOf(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(Math.abs(d) < 300 ? {} : { year: "numeric" }) });
  }
  const isLate = (iso, today) => !!iso && iso < today;
  function dayTag(iso, today) {
    if (!iso) return null;
    const late = isLate(iso, today);
    return h("small.climb-day" + (late ? ".late" : iso === today ? ".today" : ""), day(iso, today) + (late ? ", late" : ""));
  }
  const endWords = (g, today) => (g.top ? "at the top" : g.due ? `${isLate(g.due, today) ? "was due" : "by"} ${day(g.due, today).replace(/^To/, "to")}` : "no end date");
  const countWords = (g) => (g.all ? `${g.done} of ${g.all}` : g.top ? "done" : "no steps yet");
  const svgEl = (html) => { const t = document.createElement("template"); t.innerHTML = html; return t.content.firstElementChild; };
  const tent = () => svgEl('<svg class="climb-tent" viewBox="0 0 16 12" aria-hidden="true"><path d="M1 11 8 1l7 10z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M8 5l2.6 6H5.4z" fill="currentColor"/></svg>');

  let uid = 0;
  // the small mountain on a chip and a tab, filled as far as the climb is
  function miniPeak(g) {
    const f = g.all ? g.done / g.all : g.top ? 1 : 0, u = "cp" + (++uid), px = LOOK[g.look].px * 100, d = `M4 34 28 15 38 21 ${px} 3 72 20 80 16 97 34Z`;
    return svgEl(`<svg class="climb-mini" viewBox="0 0 100 34" preserveAspectRatio="none" aria-hidden="true"><defs><clipPath id="${u}"><rect y="${34 - f * 32}" width="100" height="34"/></clipPath></defs><path d="${d}" fill="var(--hair-strong)"/><path clip-path="url(#${u})" d="${d}" fill="var(--gc)"/></svg>`);
  }

  // ---- the landscape ----
  const rnd = (s) => () => { s = Math.imul(s ^ s >>> 15, 2246822519) + 0x6D2B79F5 | 0; return ((s ^ s >>> 13) >>> 0) / 4294967296; };
  function smooth(p, k) {
    let d = `M${p[0][0].toFixed(1)} ${p[0][1].toFixed(1)}`;
    for (let i = 0; i < p.length - 1; i++) {
      const a = p[i - 1] || p[i], b = p[i], c = p[i + 1], e = p[i + 2] || c;
      d += "C" + [b[0] + (c[0] - a[0]) * k / 3, b[1] + (c[1] - a[1]) * k / 3, c[0] - (e[0] - b[0]) * k / 3, c[1] - (e[1] - b[1]) * k / 3, c[0], c[1]].map(v => v.toFixed(1)).join(" ");
    }
    return d;
  }
  // m, the picture's model: {key, look, all, end: [name, day], camps: [{at, name, day}], titles: [per dot]}
  function Scene(pick) {
    const box = h("div.climb-svg", { "aria-hidden": "true" }), dots = h("div", { "aria-hidden": "true" });
    const host = h("div.climb-scene", box, dots);
    let W = 0, H = 0, m = null, sig = "", k = 0, parts = null, raf = 0, cheerT = 0;
    const N = () => Math.max(1, m.all);

    function build() {
      if (!m || !W) return;
      cancelAnimationFrame(raf);
      const u = "s" + (++uid), look = LOOK[m.look], R = rnd(look.seed * 7919), small = W < 440, col = `var(--goal-${m.look + 1})`;
      const cx = W * look.px, base = H - (small ? 26 : 34), top = small ? 52 : 62, ht = base - top, bw = Math.min(W * .47, ht * 1.35);
      const Ts = [0, .09, .2, .34, .5, .68, .84, 1], w = t => bw * (.05 + .95 * Math.pow(t, .92)), y = t => top + ht * t;
      const side = s => Ts.map((t, i) => i ? [cx + s * w(t) * (i === 7 ? 1.2 : .88 + R() * .2), y(t) + (i < 7 ? (R() - .5) * ht * .04 : 8)] : [cx, top]);
      const L = side(-1), Rr = side(1), pts = a => a.map(p => p.map(v => v.toFixed(1)).join(",")).join(" ");
      const mid = Ts.map((t, i) => i ? [cx + w(t) * (i % 2 ? .2 : -.04) + (R() - .5) * 8, y(t) + (i === 7 ? 8 : 0)] : [cx, top]);
      const capY = y(.27), zig = [];
      for (let i = 0; i <= 8; i++) zig.push([cx + w(.36) * (1 - i / 4), capY + (i % 2 ? ht * .055 : -ht * .035) * (.6 + R() * .8)]);
      const hill = smooth(Array.from({ length: 7 }, (_, i) => [W * i / 6, H - (small ? 17 : 22) + Math.sin(i * 1.7 + look.seed) * 5 + (R() - .5) * 5]), 1) + `L${W} ${H}L0 ${H}Z`;
      const far = (yy, a) => { let d = `M0 ${H}`; for (let i = 0; i <= 9; i++) d += `L${(W * i / 9).toFixed(1)} ${(yy - (i % 2 ? a : 0) * (.5 + R() * .7)).toFixed(1)}`; return d + `L${W} ${H}Z`; };
      const bends = Math.max(3, Math.min(5, Math.ceil((m.all + 1) / 2))), tr = [[cx - w(1) * .6, base + 4]];
      for (let i = 0; i <= bends * 2 - 1; i++) { const t = .9 - (i / (bends * 2 - 1)) * .72; tr.push([cx + (i % 2 ? -1 : 1) * w(t) * (.48 - (i % 4 > 1 ? .1 : 0)), y(t)]); }
      tr.push([cx, top + 1]);
      const path = smooth(tr, .62), nP = small ? 7 : 13;
      const pines = Array.from({ length: nP }, (_, i) => { const x = W * (i + .2 + R() * .6) / nP, s = (small ? 15 : 20) + R() * 14, b = H - 4 - R() * (small ? 12 : 18);
        return `<g transform="translate(${x.toFixed(0)} ${b.toFixed(0)})"><path d="M0 ${-s * 1.7}L${s * .42} ${-s * .75}H${s * .22}L${s * .55} 0H${-s * .55}L${-s * .22} ${-s * .75}H${-s * .42}Z" fill="var(--pine)"/><path d="M0 ${-s * 1.7}L${s * .42} ${-s * .75}H${s * .22}L${s * .55} 0H0Z" fill="var(--pine-2)"/></g>`; }).join("");
      const stars = Array.from({ length: small ? 18 : 34 }, () => `<circle cx="${(R() * W).toFixed(0)}" cy="${(R() * H * .5).toFixed(0)}" r="${(.6 + R() * .9).toFixed(1)}"/>`).join("");
      const cloud = (x, yy, s) => `<path transform="translate(${x} ${yy}) scale(${s})" d="M0 14c-9 0-9-12 1-12 3-10 18-10 21-1 7-5 15 0 14 6 8 0 8 8 0 8z" fill="var(--cloud)"/>`;
      box.innerHTML = `<svg viewBox="0 0 ${W} ${H}"><defs>
        <linearGradient id="${u}n" x2="0" y2="1"><stop stop-color="var(--sky-1)"/><stop offset="1" stop-color="var(--sky-2)"/></linearGradient>
        <linearGradient id="${u}d" x2="0" y2="1"><stop stop-color="var(--dawn-1)"/><stop offset=".8" stop-color="var(--dawn-2)"/></linearGradient>
        <clipPath id="${u}m"><polygon points="${pts(L)} ${pts(Rr.slice().reverse())}"/></clipPath>
        <clipPath id="${u}s"><polygon points="${pts(mid)} ${pts(Rr.slice().reverse())}"/></clipPath></defs>
        <rect width="${W}" height="${H}" fill="url(#${u}n)"/><g class="night"><g fill="var(--cloud)" class="stars">${stars}</g></g>
        <rect class="dawn" width="${W}" height="${H}" fill="url(#${u}d)"/>
        <circle class="sun" cx="${look.px > .5 ? W * .17 : W * .84}" r="${small ? 17 : 24}" fill="var(--sun)"/>
        <g opacity=".5">${cloud(W * .08, H * .3, small ? .8 : 1.3)}${cloud(W * .78, H * .22, small ? .7 : 1.1)}</g>
        <path d="${far(H * .6, H * .2)}" fill="var(--far-1)"/><path d="${far(H * .74, H * .16)}" fill="var(--far-2)"/>
        <polygon points="${pts(L)} ${pts(Rr.slice().reverse())}" fill="color-mix(in oklab, ${col} var(--goal-mix), var(--rock))"/>
        <g clip-path="url(#${u}m)"><polygon points="${pts([[L[3][0] + w(.34) * .5, y(.3)], [L[5][0] + w(.68) * .3, y(.8)], [L[6][0] + w(.84) * .5, y(1) + 9], [L[5][0] + w(.68) * .62, y(.72)]])}" fill="var(--cloud)" opacity=".09"/></g>
        <g clip-path="url(#${u}s)"><rect width="${W}" height="${H}" fill="color-mix(in oklab, ${col} 16%, var(--rock-shade))" opacity=".62"/></g>
        <g clip-path="url(#${u}m)"><polygon points="${cx - bw},0 ${cx + bw},0 ${pts(zig)}" fill="var(--snow)"/></g>
        <g clip-path="url(#${u}s)"><polygon points="${cx - bw},0 ${cx + bw},0 ${pts(zig)}" fill="var(--snow-shade)"/></g>
        <path d="${path}" fill="none" stroke="var(--rock-shade)" stroke-width="5" opacity=".5"/>
        <path d="${path}" fill="none" stroke="var(--trail)" stroke-width="2" stroke-dasharray="1.5 6" stroke-linecap="round" opacity=".9"/>
        <path class="wk" d="${path}" fill="none" stroke="var(--trail)" stroke-width="3.5" stroke-linecap="round"/>
        <g transform="translate(${cx} ${top})"><path d="M0 2V-30" stroke="var(--trail)" stroke-width="2.5" stroke-linecap="round"/><path class="flag" d="M1-30q8-4 14 0t14 0v15q-8 4-14 0T1-15z" fill="${col}" stroke="var(--trail)" stroke-width="1.5"/></g>
        <g class="tents"></g>
        <path d="${hill}" fill="var(--ground)"/>${pines}<g class="nds"></g><g class="names"></g>
        <g class="me"><g class="fl"><path class="l1" d="M-1.5-9L-4 0" stroke="var(--climber-dark)" stroke-width="3.4" stroke-linecap="round"/><path class="l2" d="M1.5-9L4 0" stroke="var(--climber-dark)" stroke-width="3.4" stroke-linecap="round"/><rect x="-10" y="-21" width="8" height="12" rx="3" fill="var(--climber-pack)"/><path d="M-4.5-9v-9q0-4 4.5-4t4.500 4v9z" fill="var(--climber)" stroke="var(--cloud)" stroke-width="1"/><circle cy="-26" r="4.6" fill="var(--climber-face)" stroke="var(--cloud)" stroke-width="1"/><path d="M-4.8-27a4.8 4.8 0 0 1 9.6 0z" fill="var(--climber)"/><path d="M4-17l5 3M9-22V0" stroke="var(--cloud)" stroke-width="1.6" stroke-linecap="round"/></g></g></svg>`;
      const q = s => box.querySelector(s), wk = q(".wk"), len = wk.getTotalLength(), at = i => wk.getPointAtLength(len * i / N());
      const p = Array.from({ length: m.all }, (_, i) => at(i + 1));
      q(".nds").innerHTML = p.slice(0, -1).map(o => `<circle class="nd" style="--gc:${col}" cx="${o.x.toFixed(1)}" cy="${o.y.toFixed(1)}" r="${small ? 4.5 : 5.5}"/>`).join("");
      names(m, { q, at, cx, top, small, left: look.px > .5 });
      dots.replaceChildren(...(pick ? p.map((o, i) => h("button.climb-node", { type: "button", tabindex: "-1", "data-i": String(i), title: m.titles[i], style: `left:${o.x}px;top:${o.y}px` })) : []));
      parts = { q, wk, len };
      paint(k); place(len * k / N(), 1);
    }
    // the tents, and the words on the picture: the top first, then each camp; a name with no free room is left to the list
    function names(m, { q, at, cx, top, small, left }) {
      const NS = "http://www.w3.org/2000/svg", taken = [], g = q(".names"), per = 7.6;
      const text = (x, y, anchor, s, cls) => { const t = document.createElementNS(NS, "text"); t.setAttribute("x", x); t.setAttribute("y", y); t.setAttribute("text-anchor", anchor); if (cls) t.setAttribute("class", cls); t.textContent = s; g.append(t); };
      const room = (x, y, anchor, lines) => { const w = Math.max(...lines.map(s => s.length)) * per, x0 = anchor === "end" ? x - w : x, b = [x0, y - 13, x0 + w, y - 13 + 15 * lines.length];
        if (taken.some(o => b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1])) return false;
        taken.push(b); return true; };
      const tx = cx + (left ? -14 : 36), ta = left ? "end" : "start", free = Math.floor((left ? tx : W - tx) / per) - 1;
      const end = [cut(m.end[0], Math.max(6, free)), m.end[1]].filter(Boolean);
      room(tx, top - 19, ta, end); end.forEach((s, i) => text(tx, top - 19 + 15 * i, ta, s, i ? "d" : ""));
      q(".tents").innerHTML = m.camps.map(c => { const p = at(c.at), r = p.x >= cx ? 1 : -1, x = p.x + r * (small ? 19 : 26), y = p.y + 4; c.r = r; c.x = x; c.y = y;
        return `<g class="tent" data-at="${c.at}"><circle class="glow" cx="${x}" cy="${y - 6}" r="19" fill="var(--lamp)"/><path d="M${x - 12} ${y}L${x} ${y - 17}L${x + 12} ${y}Z" fill="var(--trail)"/><path d="M${x} ${y - 17}L${x + 12} ${y}H${x + 3}Z" fill="var(--shade)"/><path class="in" d="M${x - 5} ${y}L${x} ${y - 11}L${x + 5} ${y}Z"/></g>`; }).join("");
      for (const c of m.camps) {
        const lines = [cut(c.name, small ? 15 : 22), c.day].filter(Boolean), w = Math.max(...lines.map(s => s.length)) * per;
        let x = c.x + c.r * 15, a = c.r > 0 ? "start" : "end", y = c.y - (c.day ? 8 : 3);
        if (c.r > 0 && x + w > W - 6) { x = W - 8; a = "end"; y = c.y + 15; }
        if (c.r < 0 && x - w < 6) { x = 8; a = "start"; y = c.y + 15; }
        if (room(x, y, a, lines)) lines.forEach((s, i) => text(x, y + 15 * i, a, s, i ? "d" : ""));
      }
    }
    function place(l, dir) {
      const p = parts.wk.getPointAtLength(l), f = l / parts.len;
      parts.q(".me").setAttribute("transform", `translate(${p.x} ${p.y}) scale(${W < 440 ? .86 : 1.05})`);
      parts.q(".fl").setAttribute("transform", `scale(${dir < 0 ? -1 : 1} 1)`);
      parts.wk.style.strokeDasharray = `${l} ${parts.len}`; parts.wk.style.opacity = l > 1 ? 1 : 0;
      parts.q(".dawn").style.opacity = (f * .95).toFixed(3); parts.q(".stars").style.opacity = (1 - f) * .8;
      parts.q(".sun").setAttribute("cy", H * .72 - f * H * .52);
    }
    function paint(n) {
      box.querySelectorAll(".nd").forEach((c, i) => c.setAttribute("class", "nd" + (i < n ? " ok" : i === n ? " next" : "")));
      box.querySelectorAll(".tent").forEach(t => t.classList.toggle("lit", n >= +t.dataset.at));
      box.firstChild.classList.toggle("top1", n >= N());
    }
    function walk(from, to) {
      const a = parts.len * from / N(), b = parts.len * to / N(), ms = Math.min(1700, 700 + Math.abs(b - a) * 3), t0 = performance.now(), me = parts.q(".me");
      cancelAnimationFrame(raf); me.classList.add("walk");
      let lx = parts.wk.getPointAtLength(a).x;
      const step = now => {
        const t = Math.max(0, Math.min(1, (now - t0) / ms)), e = t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2, l = a + (b - a) * e, x = parts.wk.getPointAtLength(l).x;
        place(l, x < lx - .05 ? -1 : 1); lx = x;
        if (t < 1) raf = requestAnimationFrame(step); else { me.classList.remove("walk"); place(b, 1); paint(to); }
      };
      raf = requestAnimationFrame(step);
    }
    new ResizeObserver(() => { const w = Math.round(host.clientWidth), ht = Math.round(host.clientHeight); if (w && ht && (w !== W || ht !== H)) { W = w; H = ht; build(); } }).observe(host);
    if (pick) dots.addEventListener("click", e => { const b = e.target.closest("button"); if (b) pick(+b.dataset.i); });
    return {
      el: host,
      set(model, at) {
        const s = JSON.stringify([model.key, model.look, model.all, model.end, model.camps]), same = m && m.key === model.key, was = k;
        if (!same || at < was) host.querySelectorAll(".climb-cheer").forEach(x => x.remove());
        m = model;
        if (s !== sig || !parts) { sig = s; k = same ? Math.min(was, N()) : at; build(); }
        else dots.childNodes.forEach((b, i) => { b.title = m.titles[i] || ""; });
        const from = k; k = at;
        if (!parts || from === at) return;
        if (still() || document.hidden) { cancelAnimationFrame(raf); parts.q(".me").classList.remove("walk"); paint(at); place(parts.len * at / N(), 1); } else walk(from, at);
      },
      cheer(words) {
        clearTimeout(cheerT);
        cheerT = setTimeout(() => { host.querySelectorAll(".climb-cheer").forEach(x => x.remove());
          const c = h("div.climb-cheer", { "aria-hidden": "true" }, words); host.append(c); cheerT = setTimeout(() => c.remove(), 3200); }, still() ? 0 : 900);
      },
      hush() { clearTimeout(cheerT); host.querySelectorAll(".climb-cheer").forEach(x => x.remove()); },
    };
  }

  // Varys Canvas, where each goal has its note (#47): on this computer at its own port, over the phone link at /canvas/.
  const LOCAL = ["localhost", "127.0.0.1", "[::1]", "::1"];
  const noteHref = (port, list, n) => `${LOCAL.includes(location.hostname) ? `http://127.0.0.1:${port}/` : "/canvas/"}#/?goal=${list}/${n}`;

  const dateIn = (label, v) => { const i = h("input.lists-in", { type: "date", "aria-label": label, title: label, max: "2099-12-31" }); i.value = v || ""; return i; };
  const field = (label, inp) => h("label.climb-f", h("span", label), inp);

  // ---- the full view ----
  // hooks: {act(body) -> the answer (it reads the lists again and calls update), list(slug), asList(), picked(slug, n)}
  function view(hooks) {
    let l = null, C = { today: "", goals: [] }, goal = null, open = null, ask = null, adding = false, sig = "", busy = false;
    const past = [];
    const say = h("p.climb-say", { role: "status" });
    const undoB = h("button.btn.climb-undo", { type: "button", disabled: true, onclick: undo }, "Undo");
    const sub = h("p.lists-about"), title = h("h2");
    const newB = h("button.btn.climb-new", { type: "button", "aria-expanded": "false", onclick: () => { adding = !adding; form(); if (adding) gform.querySelector("input").focus(); } }, icon("plus"), "Add a goal");
    const asB = h("button.btn.text.climb-aslist", { type: "button", title: "Every item with its history, as any other list", onclick: () => hooks.asList() }, "Show as a list");
    const gform = h("form.climb-goalform", { hidden: true });
    const empty = h("div.climb-empty", h("p", "No goals yet. A goal becomes a mountain, and each step you finish takes you up."));
    const peaks = h("div.climb-peaks", { role: "group", "aria-label": "Pick a mountain" });
    const sc = Scene(i => { const n = G() && G().trail[i]; if (n != null) flip(n); });
    const ghead = h("div.climb-ghead"), ul = h("ul.climb-steps"), addF = stepForm();
    const side = h("div.climb-side", ghead, ul, addF);
    const stage = h("div.climb-stage", h("div.climb-left", sc.el, peaks), side);
    const root = h("section.lists-main.climb", { "aria-label": "Your climbs" },
      h("div.lists-head.climb-head", h("div.lists-ht", title, sub), h("div.climb-tools", asB, newB)), gform, empty,
      h("div.climb-bar", say, undoB), stage);
    const G = () => C.goals.find(g => g.n === goal) || null;
    const item = (n) => l && l.items.find(i => i.n === n);

    // Open note (#47): on when a Canvas that can open goals answers, grey with the reason when it has stopped, and not there
    // for someone who has none (GET /api/canvas).
    let canvas = null, asked = 0;
    async function lookForCanvas() {
      if (!root.isConnected || document.hidden || Date.now() - asked < 2500) return;
      asked = Date.now();
      let c; try { c = await api("/api/canvas"); } catch (e) { return; }  // the dashboard itself is away
      if (!canvas || c.goals !== canvas.goals || c.port !== canvas.port) { canvas = c; draw(false); }
    }
    setInterval(lookForCanvas, 5000);
    addEventListener("focus", lookForCanvas); document.addEventListener("visibilitychange", lookForCanvas);
    function noteBits(g) {
      if (!canvas || canvas.goals === "none") return [];
      if (canvas.goals === "on") return [h("a.btn.climb-note", { href: noteHref(canvas.port, l.slug, g.n), target: "_blank", rel: "noopener", "data-k": "note", title: "This goal’s own note, in Varys Canvas" }, "Open note")];
      return [h("button.btn.climb-note", { type: "button", disabled: true, "aria-describedby": "climb-nonote" }, "Open note")];
    }

    async function send(body, words, undoable) {
      if (busy) return null;
      busy = true;
      try {
        const j = await hooks.act({ list: l ? l.slug : undefined, ...body });
        if (undoable && j.was) past.push({ list: j.list, was: j.was, goal });
        if (words) say.textContent = typeof words === "function" ? words() : words;
        return j;
      } catch (e) {
        if (/open item/.test(e.message) && body.action === "tick") { ask = body.n; draw(true); say.textContent = "Something under it is still open."; }
        else say.textContent = e.message;
        return null;
      } finally { busy = false; undoB.disabled = !past.length; draw(true); }
    }
    const left = (g) => { const k = g.all - g.done; return cap(num(k)); };
    function stepWords(g, it) {
      return g.top ? `Top of ${g.text}.` : it.milestone ? `Camp reached: ${it.text}. ${left(g)} to the top.` : `One step up ${g.text}. ${left(g)} to go.`;
    }
    async function flip(n, all) {
      const it = item(n), g0 = goal; if (!it) return;
      if (it.closed) { sc.hush(); await send({ action: "reopen", n }, `Step back down: ${it.text}.`, true); return; }
      ask = null;
      const j = await send({ action: "tick", n, ...(all ? { all: true } : {}) }, () => (G() ? stepWords(G(), it) : "Done."), true);
      const g = G();
      if (j && g && g.n === g0 && (g.top || it.milestone)) sc.cheer(stepWords(g, it));
    }
    async function undo() {
      const u = past.pop(); if (!u) return;
      sc.hush(); goal = u.goal;
      const had = document.activeElement === undoB;
      if (!(await send({ action: "undo", list: u.list, was: u.was }, "Undone."))) past.push(u);
      undoB.disabled = !past.length;
      if (had && undoB.disabled) { const b = peaks.querySelector('[aria-pressed="true"]'); if (b) b.focus({ preventScroll: true }); }
    }

    // ---- the forms ----
    function form() {
      gform.hidden = !adding; newB.setAttribute("aria-expanded", String(adding));
      if (!adding || gform.childNodes.length) return;
      const t = h("input.lists-in", { type: "text", maxlength: 200, placeholder: "What do you want to reach?", "aria-label": "The goal" }), d = dateIn("End date");
      gform.append(t, field("Ends", d), h("button.btn.primary", { type: "submit" }, "Add"), h("button.btn.text", { type: "button", onclick: () => { adding = false; form(); draw(true); newB.focus(); } }, "Cancel"));
      gform.onsubmit = async (e) => {
        e.preventDefault();
        if (!t.value.trim()) { t.focus(); return; }
        const j = await send({ action: "goal", text: t.value.trim(), due: d.value }, `New mountain: ${t.value.trim()}. Add its first step.`);
        if (!j) return;
        adding = false; gform.replaceChildren(); form();
        goal = j.item.n; hooks.picked(j.list, goal); draw(true);
        addF.querySelector("input").focus({ preventScroll: true });
      };
    }
    function stepForm() {
      const t = h("input.lists-in", { type: "text", maxlength: 300, placeholder: "Add a step", "aria-label": "Add a step" }), d = dateIn("Its day"), c = h("input", { type: "checkbox" });
      const f = h("form.climb-add", t, h("div.climb-addrow", field("Day", d), h("label.climb-f", c, h("span", "Camp")), h("button.btn", { type: "submit" }, "Add")));
      f.addEventListener("submit", async (e) => {
        e.preventDefault();
        const words = t.value.trim(); if (!words) { t.focus(); return; }
        if (await send({ action: "add", text: words, under: goal, due: d.value, milestone: c.checked }, `Added: ${words}.`)) { t.value = ""; d.value = ""; c.checked = false; t.focus({ preventScroll: true }); }
      });
      return f;
    }
    function edit(it, isGoal) {
      const d = dateIn(isGoal ? "End date" : "Its day", it.due), c = h("input", { type: "checkbox" }); c.checked = !!it.milestone;
      const f = h("form.climb-edit", field(isGoal ? "Ends" : "Day", d), isGoal ? null : h("label.climb-f", c, h("span", "Camp")),
        h("div.climb-acts", h("button.btn.primary", { type: "submit" }, "Save"),
          isGoal || it.closed || it.status === "task" ? null : h("button.btn", { type: "button", onclick: () => { open = null; send({ action: "task", n: it.n }, `Varys has it now: ${it.text}.`); } }, "Make a task"),
          h("button.btn.text", { type: "button", onclick: () => { open = null; send({ action: "drop", n: it.n, all: true }, `Dropped: ${it.text}.`, true); } }, isGoal ? "Drop the goal" : "Drop"),
          h("button.btn.text", { type: "button", onclick: () => { open = null; draw(true); } }, "Close")));
      f.addEventListener("submit", async (e) => {
        e.preventDefault(); open = null;
        const due = d.value || null;
        if (due !== (it.due || null) && !(await send({ action: "due", n: it.n, text: d.value }, due ? `${it.text}: ${day(due, C.today)}.` : `${it.text}: no date.`))) return;
        if (!isGoal && c.checked !== !!it.milestone) await send({ action: "milestone", n: it.n, on: c.checked }, c.checked ? `Camp at ${it.text}.` : `No camp at ${it.text}.`);
        draw(true);
      });
      return f;
    }
    const toggle = (n) => { open = open === n ? null : n; draw(true); const f = root.querySelector(".climb-edit input"); if (open != null && f) f.focus({ preventScroll: true }); };

    // ---- drawing ----
    function stepRow(it) {
      const box = h("input", { type: "checkbox", "data-n": String(it.n), "data-k": "t" + it.n }); box.checked = it.closed;
      box.addEventListener("change", () => { box.checked = it.closed; flip(it.n); });  // it turns when the list says so
      const meta = it.status === "task" && it.task_id ? h("a.climb-meta", { href: `#/task/${it.task_id}` }, it.label) : it.status === "waiting" ? h("span.climb-meta", cap(it.label)) : null;
      const li = h("li" + (it.milestone ? ".camp" : "") + (it.closed ? ".closed" : ""),
        h("label", box, h("span.climb-tt", it.milestone ? tent() : null, h("span.climb-t", { dir: "auto" }, it.text), it.milestone ? h("span.sr", " (camp)") : null), it.closed ? null : dayTag(it.due, C.today)),
        h("button.btn.text.climb-dots", { type: "button", "data-n": String(it.n), "data-k": "d" + it.n, "aria-label": `Day, camp and more for: ${it.text}`, "aria-expanded": String(open === it.n), onclick: () => toggle(it.n) }, icon("more")),
        meta);
      if (ask === it.n) li.append(h("div.climb-ask", h("button.btn.primary", { type: "button", onclick: () => flip(it.n, true) }, "Tick what is under it too"),
        h("button.btn.text", { type: "button", onclick: () => { ask = null; draw(true); } }, "Cancel")));
      if (open === it.n) li.append(edit(it, false));
      return li;
    }
    function draw(force) {
      const has = C.goals.length > 0, g = G();
      const s = JSON.stringify([C, l && l.items.map(i => [i.n, i.text, i.status, i.label, i.due, i.milestone]), goal, open, ask, canvas]);
      // Undo and the words follow every action; the rest is redrawn when something changed, never under an open box
      if (s === sig || (!force && open != null && root.contains(document.activeElement) && document.activeElement.closest(".climb-edit"))) return;
      sig = s;
      const key = document.activeElement && root.contains(document.activeElement) ? document.activeElement.dataset.k : null;
      title.textContent = l ? l.title : "Goals";
      const all = C.goals.reduce((a, x) => a + x.all, 0), done = C.goals.reduce((a, x) => a + x.done, 0);
      sub.textContent = has ? `${done} of ${all} steps, ${num(C.goals.length)} ${plural(C.goals.length, "mountain", "mountains")}` : "";
      empty.hidden = has || adding; peaks.hidden = stage.hidden = !has; say.parentElement.hidden = !has && !past.length; asB.hidden = !l || !l.items.length;
      if (!g) { peaks.replaceChildren(); return; }
      peaks.replaceChildren(...C.goals.map(x => h("button.climb-peak", { type: "button", style: gc(x), "aria-pressed": String(x === g), "data-k": "p" + x.n,
        onclick: () => { goal = x.n; open = ask = null; say.textContent = ""; hooks.picked(l.slug, x.n); draw(true); } },
        miniPeak(x), h("b", { dir: "auto" }, x.text), h("span", countWords(x)), h("span", endWords(x, C.today)))));
      side.style.cssText = gc(g);
      const it = item(g.n);
      ghead.replaceChildren(...[h("h3", { dir: "auto" }, g.text), h("span.climb-end", endWords(g, C.today)), ...noteBits(g),
        h("button.btn.text.climb-goaledit", { type: "button", "data-k": "g", "aria-expanded": String(open === g.n), onclick: () => toggle(g.n) }, "Change"),
        canvas && canvas.goals === "off" ? h("p.climb-nonote", { id: "climb-nonote" }, "Notes open when Varys Canvas is running.") : null, open === g.n ? edit(it, true) : null].filter(Boolean));
      const rows = g.steps.map(item).filter(Boolean);
      ul.replaceChildren(...(rows.length ? rows.map(stepRow) : [h("li.climb-none", "Add the first step below.")]));
      if (key) { const f = root.querySelector(`[data-k="${key}"]`); if (f && f !== document.activeElement) f.focus({ preventScroll: true }); }
      sc.set({ key: `${l.slug}/${g.n}`, look: g.look, all: g.all, end: [g.text, g.due ? day(g.due, C.today) : ""], titles: g.trail.map(n => (item(n) || {}).text || ""),
        camps: g.trail.map((n, i) => ({ it: item(n), at: i + 1 })).filter(c => c.it && c.it.milestone && c.at < g.all).map(c => ({ at: c.at, name: c.it.text, day: c.it.due ? day(c.it.due, C.today) : "" })) }, g.top ? Math.max(1, g.all) : g.done);
    }
    return {
      el: root,
      // the list as the server has it now (null: there is no list of goals yet)
      update(list, want, force) {
        if (l && list && l.slug !== list.slug) { open = ask = null; say.textContent = ""; }
        l = list; C = (l && l.climb) || { today: "", goals: [] };
        if (want != null && C.goals.some(g => g.n === want)) goal = want;
        if (!G()) goal = C.goals.length ? C.goals[0].n : null;
        draw(force);
        requestAnimationFrame(lookForCanvas);  // once it is on the page
      },
      add() { adding = true; form(); draw(true); gform.querySelector("input").focus(); },
      typing: () => [...root.querySelectorAll("input[type=text]")].some(i => i.value.trim()),
    };
  }

  // ---- the Docket's strip ----
  const goalHref = (list, n) => `#/lists/${encodeURIComponent(list)}/${n}`;
  const ADD = "#/lists/+goal";
  function strip(S) {
    const c = S && S.lists && S.lists.climb; if (!c) return null;
    const add = () => h("a.btn", { href: ADD }, "Add a goal");
    const sec = (...kids) => h("section.climb-strip", { "aria-label": "Your climbs" }, kids);
    if (!c.goals.length) return sec(h("div.climb-none1", h("p", c.top ? `${c.top === 1 ? "Your goal is" : `All ${num(c.top)} goals are`} at the top.` : "No goals yet. A goal becomes a mountain, and each step takes you up."),
      c.top ? h("a.btn.text", { href: `#/lists/${encodeURIComponent(c.list)}` }, "See the climb") : null, add()));
    const due = c.due_today || [];
    const more = c.total - c.goals.length;
    return sec(h("div.climb-sh", h("h2", h("a", { href: `#/lists/${encodeURIComponent(c.list)}` }, "Your climbs")),
      h("p", due.length ? ["Due today: ", due.slice(0, 3).map((d, i) => [i ? ", " : "", h("a", { href: goalHref(d.list, d.goal_n) }, d.n === d.goal_n ? `${d.goal}, its end date` : d.text)]), due.length > 3 ? ` and ${due.length - 3} more` : ""] : "Nothing is due today."),
      more > 0 ? h("a.climb-more", { href: `#/lists/${encodeURIComponent(c.list)}` }, `${more} more`) : null),
      h("div.climb-chips", c.goals.map(g => h("a.climb-chip", { href: goalHref(g.list, g.n), style: gc(g) }, miniPeak(g),
        h("span.climb-ct", h("b", { dir: "auto" }, g.text), h("span.climb-cn", `${countWords(g)}, ${endWords(g, c.today)}`)),
        h("span.climb-next", g.next ? [h("span.climb-nt", { dir: "auto" }, g.next.text), dayTag(g.next.due, c.today)] : h("span.climb-nt", "Add its first step"))))));
  }

  V.climb = { strip, view, day };
})();
