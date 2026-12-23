// chat-mic.js: the mic beside Send (#36). Tap, speak, tap again: the words go into the box and out through the chat's own
// send(), as a normal message. Varys answers in text. The page tells it the box's parts (V.chatMic(parts), page-chat.js).
//   On this computer   Claude Code's dictation in a small session that only listens (opq_dictate): POST /api/dictate/start,
//                      GET /api/dictate?id= every 200 ms (the words as they are heard, and "this page is still here"),
//                      POST /api/dictate/stop (the final words) or /cancel. The sound goes to Anthropic.
//   On a phone (or any other computer, or here with CHAT_EARS=whisper)   the browser records up to 60 s (call.js's
//                      recorder) and the clip goes to POST /api/call/hear?for=chat: Whisper on this computer.
// The box: words are added after what is typed there. Fewer than three words, a recording that stopped by itself and one
// that failed stay in the box and are never sent by themselves. Escape, leaving the chat and closing the page let go of the mic.
"use strict";
(function () {
  const V = window.V, h = V.h, icon = V.icon;
  V.ICONS.mic = '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0"/><path d="M12 17.5V21"/>';
  const MAX_CLIP_S = 60, POLL_MS = 200, LOST_MS = 5000;
  const phone = () => matchMedia("(max-width: 720px)").matches;
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const count = (t) => (String(t || "").match(/[\p{L}\p{N}][\p{L}\p{N}'’.-]*/gu) || []).length;
  const wait = (ms) => new Promise(r => setTimeout(r, ms));
  let letGo = null;  // the last cancel, on its way to the computer
  let M = null;  // the box on screen: {input, box, send, grow, btn, time, x, note, hint, state, run}

  async function ask(path, body, keepalive) {
    const r = await fetch(path, body === undefined ? { cache: "no-store" } : { method: "POST", keepalive: !!keepalive,
      headers: { "Content-Type": "application/json", "X-Varys-Token": window.VARYS.token }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(j.error || `the computer answered ${r.status}`); e.answered = true; throw e; }
    return j;
  }

  // ---- what the box shows ----
  const LOOK = { off: ["mic", "Speak to Varys", "Speak (Alt+M)"], start: ["spin", "Opening the mic. Tap to cancel", "Opening the mic"],
    on: ["stop", "Stop and send", "Stop and send (Alt+M)"], text: ["spin", "Turning into text", "Turning into text"], bad: ["mic", "Speak to Varys", "Try again (Alt+M)"] };
  function look(m, state, ...note) {
    m.state = state;
    const [ic, label, title] = LOOK[state], active = state === "start" || state === "on" || state === "text";
    m.btn.replaceChildren(icon(ic));
    m.btn.className = "btn chat-mic " + state;
    m.btn.setAttribute("aria-label", label); m.btn.title = title;
    m.btn.setAttribute("aria-pressed", String(state === "on"));
    m.btn.disabled = state === "text";
    m.box.classList.toggle("rec", state === "on");
    m.time.hidden = state !== "on"; m.x.hidden = state !== "on";
    m.input.readOnly = active;
    m.input.classList.toggle("dim", state === "text");
    m.input.placeholder = active ? "" : m.placeholder;
    m.note.replaceChildren(...note);
    m.note.hidden = !note.length; m.hint.hidden = !!note.length;
  }
  function show(m, run, words) {
    m.input.value = run.base + (run.base && words && !/\s$/.test(run.base) ? " " : "") + words;
    m.grow();
    m.input.scrollTop = m.input.scrollHeight;
  }

  // ---- a recording: run {id, base, kind: "here"|"clip", rec, words, over} ----
  const live = (m, run) => M === m && m.run === run && !run.over;
  function close(m, run) { run.over = true; clearInterval(run.clock); if (m.run === run) m.run = null; }
  function done(m, run, words, why) {
    if (!live(m, run)) return;
    close(m, run);
    words = String(words || "").trim();
    show(m, run, words);
    if (why || !words) {
      const kept = !!words, nothing = !why || why === "Heard nothing";
      look(m, "bad", h("span.bad", kept ? `${why}.` : nothing ? "Heard nothing, so nothing was sent." : `${why}. Nothing was sent.`), " ",
        kept ? "Your words are kept and not sent. Press Send, or tap the mic to add more." : nothing ? "Check the mic, then tap to try again." : "Tap to try again.");
    } else if (count(words) < 3) {
      look(m, "off", "Fewer than three words, so it waits here. Press Send, or tap the mic to add more.");
    } else {
      look(m, "off");
      m.send();
      return;
    }
    if (!phone()) m.input.focus();
  }
  function cancel(m, leaving) {
    const run = m && m.run;
    if (!run) return;
    close(m, run);
    if (run.rec) run.rec.cancel();
    if (run.kind === "here" && run.asked) letGo = ask("/api/dictate/cancel", { id: run.id }, leaving).catch(() => {});
    show(m, run, "");
    look(m, "off");
    if (!leaving && !phone()) m.input.focus();
  }
  function listening(m, run, note) {
    run.t0 = Date.now();
    look(m, "on", ...note);
    m.time.textContent = "0:00";
    run.clock = setInterval(() => {
      if (!m.btn.isConnected) return cancel(m, true);  // another page of the dashboard is shown now
      m.time.textContent = mmss((Date.now() - run.t0) / 1000);
    }, 250);
  }

  async function start(m) {
    const run = m.run = { id: Array.from(crypto.getRandomValues(new Uint8Array(12)), b => b.toString(16).padStart(2, "0")).join(""),
      base: m.input.value, kind: "", words: "", over: false };
    look(m, "start", "Opening the mic…");
    let who;
    try { who = await ask("/api/mic"); } catch (e) { return done(m, run, "", e.answered ? e.message : "Your computer didn’t answer"); }
    if (!live(m, run)) return;
    run.kind = who.engine === "claude" ? "here" : "clip";
    return run.kind === "here" ? hereStart(m, run) : clipStart(m, run, who);
  }

  // ---- this computer's mic, heard by Claude's dictation ----
  async function hereStart(m, run) {
    let last = Date.now();
    await letGo;  // a cancel still on its way goes first
    if (!live(m, run)) return;
    run.asked = true;
    try { await ask("/api/dictate/start", { id: run.id }); } catch (e) { return done(m, run, "", e.answered ? e.message : "The dashboard didn’t answer"); }
    while (live(m, run)) {
      if (!m.btn.isConnected) return cancel(m, true);
      let j = null;
      try { j = await ask("/api/dictate?id=" + run.id); last = Date.now(); }
      catch (e) { if (e.answered || Date.now() - last > LOST_MS) return done(m, run, run.words, "The dashboard stopped answering"); }
      if (!live(m, run) || run.stopping) return;
      if (j) {
        if (j.state === "listening") {
          if (m.state === "start") listening(m, run, ["Listening on this computer’s mic. Tap again or ", h("b", "Alt+M"), " to send, ", h("b", "Esc"), " to cancel."]);
          run.t0 = Date.now() - j.secs * 1000;
          if (j.text !== run.words) { run.words = j.text; show(m, run, run.words); }
        } else if (j.state === "cancelled") return cancel(m);
        else if (j.state === "failed" || j.state === "done") return done(m, run, j.text, j.error || "Dictation stopped by itself");
      }
      await wait(POLL_MS);
    }
  }
  async function hereStop(m, run) {
    run.stopping = true;
    look(m, "text", "Turning into text…");
    let j;
    try { j = await ask("/api/dictate/stop", { id: run.id }); } catch (e) { return done(m, run, run.words, "The dashboard stopped answering"); }
    done(m, run, j.text, j.state === "done" ? "" : j.error || "Heard nothing");
  }

  // ---- this device's mic, a clip heard by Whisper on the computer ----
  async function clipStart(m, run, who) {
    if (!who.whisper) return done(m, run, "", "Whisper isn’t installed on your computer yet");
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return done(m, run, "", "This browser can’t record here");
    try {
      await V.phone.loadCall();
      const rec = await window.GFCall.record();
      if (!live(m, run)) return rec.cancel();
      run.rec = rec;
    } catch (e) {
      return done(m, run, "", e && e.name === "NotAllowedError" ? "The mic is blocked for this page: allow it in the browser’s settings" : "No mic to listen with");
    }
    listening(m, run, [h("span.chat-mic-dot"), phone() ? "Listening on this phone. Tap again to send." : who.here ? "Listening on this computer’s mic. Tap again to send." : "Listening on this device. Tap again to send."]);
    run.limit = setTimeout(() => { if (live(m, run)) clipStop(m, run, `It stopped at ${MAX_CLIP_S} seconds`); }, MAX_CLIP_S * 1000);
  }
  async function clipStop(m, run, why) {
    clearTimeout(run.limit); clearInterval(run.clock);
    const wav = run.rec.stop();
    look(m, "text", "Turning into text on your computer…");
    if (run.rec.voiced() < 100) return done(m, run, "", "Heard nothing");  // silence; Whisper's own filter drops the rest (opq_voice._junk)
    let j;
    try {
      const lang = /^ur/.test(callLang()) ? "ur" : callLang() === "auto" ? "auto" : "en";
      const r = await fetch("/api/call/hear?for=chat&lang=" + lang, { method: "POST", headers: { "Content-Type": "audio/wav", "X-Varys-Token": window.VARYS.token }, body: wav });
      j = await r.json().catch(() => ({ error: `Your computer answered ${r.status}` }));
    } catch (e) { return done(m, run, "", "Your computer didn’t answer"); }
    done(m, run, j.ok ? j.text : "", j.ok ? (j.text ? why || "" : "Heard nothing") : j.error || "Your computer couldn’t hear that");
  }
  const callLang = () => (V.phone && V.phone.callLang && V.phone.callLang()) || "en-US";

  function finish(m) {
    const run = m.run;
    if (!run || m.state !== "on") return;
    if (run.kind === "here") hereStop(m, run); else clipStop(m, run);
  }
  function tap(m) {
    if (m.state === "on") finish(m);
    else if (m.state === "start") cancel(m);
    else if (m.state !== "text") start(m);
  }

  // parts: {input, send, grow, hint}; gives back the nodes for the page to place, and what its own send() asks
  V.chatMic = (parts) => {
    if (M) cancel(M, true);
    const m = M = { ...parts, placeholder: parts.input.placeholder, state: "off", run: null };
    m.btn = h("button.btn.chat-mic", { type: "button", onclick: () => tap(m) });
    m.time = h("span.chat-mic-t", { hidden: true, "aria-hidden": "true" });
    m.x = h("button.btn.text.chat-mic-x", { type: "button", hidden: true, onclick: () => cancel(m) }, "Cancel");
    m.note = h("p.chat-mic-note", { role: "status", hidden: true });
    m.place = (box) => { m.box = box; look(m, "off"); };
    m.input.addEventListener("input", () => { if (!m.run && !m.note.hidden) look(m, "off"); });
    return { btn: m.btn, time: m.time, cancel: m.x, note: m.note, place: m.place,
      active: () => !!m.run, finish: () => finish(m), clear: () => { if (!m.run && !m.note.hidden) look(m, "off"); } };
  };

  const here = () => M && M.btn && M.btn.isConnected;
  document.addEventListener("keydown", (e) => {
    if (!here()) return;
    if (e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && e.code === "KeyM") { e.preventDefault(); if (!e.repeat) tap(M); }
    else if (e.key === "Escape" && M.run) { e.preventDefault(); e.stopImmediatePropagation(); cancel(M); }
  }, true);
  window.addEventListener("pagehide", () => { if (M && M.run) cancel(M, true); });
  // a phone that locks, or another app over the browser: its mic is let go (this computer's goes on: you may look elsewhere)
  document.addEventListener("visibilitychange", () => { if (document.hidden && M && M.run && M.run.kind === "clip" && M.state === "on") cancel(M, true); });
})();
