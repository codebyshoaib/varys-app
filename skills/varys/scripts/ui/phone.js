// phone.js — what the old phone app (/m, #197) did that the pages don't: the service worker (installable, a page when this
// computer can't be reached, notifications), turning notifications on, the fingerprint for risky steps, and the call.
// The 428 fingerprint answer itself is in V.api (app.js), so every page's risky step asks for it.
"use strict";
(function () {
  const { h, api, toast, b64u, unb64u } = window.V;

  if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});

  // ---- the first question: is this a phone, are notifications on, can it add a fingerprint, the call's settings ----
  let H = null;
  async function hello() {
    try { H = await (await fetch("/api/m/hello", { cache: "no-store", credentials: "same-origin" })).json(); } catch (e) { /* keep */ }
    return H;
  }
  const name = () => (H && H.name) || "Varys";
  const callLang = () => { const v = localStorage.getItem("gf-call-lang");
    try { return v ? JSON.parse(v) : ((H && H.call && H.call.lang) || "en-US"); } catch (e) { return v; } };

  async function enablePush() {
    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !window.Notification) {
      toast("This browser has no notifications for web apps. On an iPhone, add it to the Home Screen first (Share, then Add to Home Screen)."); return false;
    }
    const perm = await Notification.requestPermission();
    if (perm !== "granted") { toast("Notifications are off for this app: allow them in the phone's settings."); return false; }
    try {
      if (!H || !H.push || !H.push.key) await hello();
      if (!H || !H.push || !H.push.key) { toast("This computer has no notification key for this phone yet. Open Varys through the phone link."); return false; }
      const reg = await navigator.serviceWorker.ready;
      let sub = await reg.pushManager.getSubscription();
      if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: unb64u(H.push.key) });
      await api("/api/push/sub", { subscription: sub.toJSON() });
      toast("Notifications on.");
      await hello();
      return true;
    } catch (e) { toast("Notifications: " + e.message); return false; }
  }

  async function enableKey() {
    if (!window.PublicKeyCredential) { toast("This browser has no fingerprint for web pages."); return false; }
    try {
      const fp = await api("/api/webauthn/challenge", { purpose: "register" });
      const cred = await navigator.credentials.create({ publicKey: { challenge: unb64u(fp.challenge), rp: { id: fp.rpId, name: name() },
        user: { id: unb64u(fp.user.id), name: fp.user.name, displayName: name() + " on this phone" },
        pubKeyCredParams: [{ type: "public-key", alg: -7 }], timeout: fp.timeout, attestation: "none",
        authenticatorSelection: { authenticatorAttachment: "platform", userVerification: "required", residentKey: "discouraged" } } });
      await api("/api/webauthn/register", { response: { clientDataJSON: b64u(cred.response.clientDataJSON),
        attestationObject: b64u(cred.response.attestationObject) } });
      toast("Fingerprint set up.");
      await hello();
      return true;
    } catch (e) { toast("Fingerprint: " + e.message); return false; }
  }

  // ---- "Set up this phone", on the docket of a phone's first visits until done or put off ----
  function setupCard() {
    if (!H || H.kind !== "remote" || localStorage.getItem("varys-setup-done")) return null;
    const pushOn = !!(H.push && H.push.on), fp = H.fingerprint || {};
    if (pushOn && !fp.can_add) return null;
    const step = (done, title, sub, label, fn) => h("div.line.setup-step" + (done ? ".done" : ""),
      h("span.mark", done ? V.icon("check") : h("span.dot")), h("span.t", h("span.tt", title), h("span.sub", sub)),
      done ? h("span.when", "On") : h("button.btn", { type: "button", onclick: async (e) => { e.currentTarget.disabled = true; await fn(); V.refresh(); } }, label));
    return h("section.sec.setup", { "aria-label": "Set up this phone" },
      h("div.sechead", h("h2", "Set up this phone"),
        h("button.btn.text", { type: "button", onclick: () => { localStorage.setItem("varys-setup-done", "1"); V.refresh(); } }, "Later")),
      h("div.list",
        step(pushOn, "Allow notifications", "Plans, questions and replies reach you with the app closed.", "Allow", enablePush),
        fp.on || fp.can_add ? step(fp.on, "Fingerprint for risky steps",
          "Going live, writing data, sending: your fingerprint, not a tap. Only now, in this phone's first minutes.", "Set up", enableKey) : null));
  }

  // ---- "This phone", in Settings › Phone ----
  function thisPhone() {
    const box = h("section.sec.settings-subsec.thisphone", { "aria-label": "This phone" });
    const draw = () => {
      const local = !H || H.kind === "local", pushOn = !!(H && H.push && H.push.on), fp = (H && H.fingerprint) || {};
      const lang = callLang();
      const line = (label, help, ...btns) => h("div.settings-item", h("span.settings-what", h("span.settings-label", label),
        help ? h("span.settings-help", help) : null), h("span.actions", ...btns));
      const btn = (label, fn, pressed) => h("button.btn", { type: "button", "aria-pressed": pressed == null ? null : String(!!pressed),
        onclick: async (e) => { e.currentTarget.disabled = true; await fn(); draw(); } }, label);
      box.replaceChildren(h("div.sechead", h("h2", "This " + (local ? "computer" : "phone"))), h("div.list",
        line("Call " + name(), "Talk hands-free: it speaks its replies and hears yours.", h("a.btn", { href: "#/call" }, "Call")),
        line("Call language", null, btn("English", () => localStorage.setItem("gf-call-lang", JSON.stringify("en-US")), !lang.startsWith("ur")),
          btn("Urdu", () => localStorage.setItem("gf-call-lang", JSON.stringify("ur-PK")), lang.startsWith("ur"))),
        local ? null : line("Notifications", pushOn ? "On for this phone." : "Plans, questions and replies reach you with the app closed.",
          pushOn ? h("span.settings-state.on", "On") : btn("Allow", enablePush)),
        local ? null : line("Fingerprint for risky steps", fp.on ? "Set up: risky steps from this phone ask for it."
          : fp.can_add ? "Going live, writing data, sending: your fingerprint, not a tap." : "Only in a phone's first minutes. To add one now, forget this phone below and open Varys again.",
          fp.on ? h("span.settings-state.on", "On") : fp.can_add ? btn("Set up", enableKey) : null)));
    };
    draw();
    hello().then(draw);
    return box;
  }

  // ---- the call (call.js, loaded on the first one) ----
  async function post(path, body) {
    const r = await fetch(path, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Varys-Token": window.VARYS.token }, body: JSON.stringify(body) });
    let j = {};
    try { j = await r.json(); } catch (e) { /* empty */ }
    return { ok: r.ok, ...j };
  }
  let loading = null;
  async function loadCall() {  // call.js, once: the call, and the recorder the chat's mic uses (#36)
    if (!window.GFCall) {
      window.GF = window.GF || { h: V.h, post, TOKEN: window.VARYS.token, toast: (m) => toast(m) };
      loading = loading || new Promise((res, rej) => { const s = document.createElement("script");
        s.src = "/v/call.js?b=" + encodeURIComponent(window.VARYS.build); s.onload = res; s.onerror = () => { loading = null; rej(); }; document.head.append(s); });
      await loading;
    }
  }
  async function startCall() {
    try { await loadCall(); } catch (e) { toast("The call mode didn't load."); return; }
    if (window.GFCall.active()) { const mini = document.getElementById("gc-mini"); if (mini) mini.click(); return; }
    if (!H) await hello();
    window.GFCall.start({ name: name(), lang: callLang(), settings: (H && H.call) || {}, stream: true,
      chat: { refresh: V.soon }, onType: () => { location.hash = "#/chat"; },
      onEnd: () => { if (location.hash.startsWith("#/call")) location.hash = "#/"; } });
  }

  // #/call: a call needs a tap to start (the browser lets a page use the mic and speak only after one)
  V.page("call", { title: "Call", render(main) {
    const on = !!(window.GFCall && window.GFCall.active());
    main.append(h("div.pagehead", h("h1", "Call " + name())),
      h("div.list", h("div.callstart",
        h("p", on ? "You're on a call." : "Talk hands-free. Varys speaks each reply as it lands; when it stops, the mic opens and a short pause sends what you said. Say \u201cwait\u201d to keep the mic open, \u201cstop\u201d to stop what it's doing."),
        h("button.btn.primary", { type: "button", onclick: startCall }, on ? "Back to the call" : "Start the call"))));
  } });

  V.phone = { hello, enablePush, enableKey, startCall, loadCall, callLang, setupCard, thisPhone, hello0: () => H };
  hello().then(() => { if (V.route().page === "docket") V.refresh(); });
})();
