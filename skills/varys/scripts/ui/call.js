// call.js — the call mode (#197), loaded by phone.js on the first call (served at /v/call.js). 
//
// Half-duplex with barge-in, speech in and out on the phone itself (its recogniser and voices: no keys, no load on the PC):
//   Varys speaking   each text block is spoken as it lands (the chat's stream); the mic is closed, but a level meter
//                        (echo cancellation on) listens: CALL_BARGE_MS of your voice cuts it off and opens the mic
//   your turn            the mic opens when it stops; your words show as you speak; a CALL_PAUSE pause sends them,
//                        tagged [voice] (or [voice ur]) so Varys answers by its voice protocol; "wait" holds the mic
//                        open; "stop" alone stops what Varys is doing (q's interrupt), nothing else does
//   working              a soft cue after CALL_CUE seconds of silence, every 4 s, so a gap never feels like a dropped call
// The screen stays on (Wake Lock). Captions (screen A of the mockups): the current sentence large, your last words small.
//
// #307, through this computer (opq_voice; /api/call/status says what to use, else the phone's own). The operator, 27 Nov:
// "Perhaps tts can be the phones own one", "Under a dollar pls": Groq hears (free tier), the phone's voice reads by default.
//   ears groq            the app owns the mic (echo cancellation on): a tap (AudioWorklet) keeps 300 ms before you start,
//                        the level is the speech detector; a CALL_PAUSE pause sends the clip (WAV, 16 kHz) to
//                        /api/call/hear; the words come back and go as [voice] (or [voice ur]); "wait" and "stop" are
//                        matched on them. While Varys speaks the same mic listens for you cutting in.
//   voice phone          the phone's own voice, as before (the default)
//   voice piper          English sentences from /api/call/say (Piper on the PC, free) as 16-bit PCM, played through Web
//                        Audio; the next one is fetched while this one plays. A sentence in Urdu script: the phone's voice.
//   any failure          one line on screen and that turn uses the phone's engine; a failed ear (or the week's cap) makes
//                        the rest of the call the phone's. The call never drops.
//   its own voice        a clip that cut in and is mostly what Varys just said (the phone's echo cancelling missed
//                        it) is dropped, never sent as yours, and cutting in needs a louder voice from then on.
//
// The lead-in. The reply used to start speaking the moment it landed, while
// the recogniser was still letting go of the mic, and the cut-in meter then opened the mic again mid-sentence: on
// Android each mic hand-over switches the audio route (call mode, Bluetooth, earpiece), and the voice's first words fell
// into the switch. Now, before the first sentence of a reply: the recogniser is stopped and its end awaited, the
// meter's mic is open, the audio is awake, then CALL_LEAD_MS for the route to settle (only when the mic changed hands),
// and a silent lead-in utterance takes whatever clipping is left. Inaudible output runs all call long, so the route never
// sleeps between replies; a silent utterance at the start wakes the phone's voice; nothing cancels before speaking.
(function () {
  const GF = window.GF;
  const { h, post } = GF;
  // #215: dark like a phone call, whatever the theme; three 66 px buttons in thumb reach; drawn icons. "Type" opens the
  // chat and the call goes on behind a bar. #307: the state big
  // and coloured (Listening green, Thinking amber, Speaking blue) with one line on what happens now; the talk as chat
  // bubbles, You and Varys, each labelled, the current one highlighted and the sentence being said bright; what hears
  // and speaks at the top; a thin mic level; the words to say as chips; "the mic is blocked" only as a pop-up, only when
  // it really is (the mockup: page "Call screen mockup" on #307).
  const CSS = `
dialog.gf-call { --c-bg: #121315; --c-panel: #17181B; --c-ink: #D7D9DC; --c-muted: #9A9EA4; --c-line: #2A2C30;
  --c-listen: #7FC79A; --c-think: #B9A7E3; --c-speak: #8FB3E8; --c-mute: #6B7078; --s: var(--c-listen); font-family: var(--font-ui);
  border: 0; padding: 0; margin: 0; width: 100%; height: 100dvh; max-width: none; max-height: none; background: var(--c-bg); color: var(--c-ink); color-scheme: dark; }
dialog.gf-call, dialog.gf-call * { box-sizing: border-box; }
dialog.gf-call[open] { display: grid; grid-template-rows: auto auto minmax(0, 1fr) auto auto auto; grid-template-columns: minmax(0, 1fr); }
dialog.gf-call::backdrop { background: #121315; }
dialog.gf-call[data-s="working"] { --s: var(--c-think); }
dialog.gf-call[data-s="speaking"] { --s: var(--c-speak); }
dialog.gf-call[data-s="muted"] { --s: var(--c-mute); }
.gc-hd { padding: calc(14px + env(safe-area-inset-top)) 18px 2px; text-align: center; }
.gc-hd b { display: block; font-size: 19px; } .gc-hd small { color: var(--c-muted); font-size: 13.5px; font-variant-numeric: tabular-nums; }
.gc-eng { display: inline-flex; align-items: center; gap: 6px; margin-top: 6px; padding: 3px 10px; border: 1px solid var(--c-line); border-radius: 999px; font-size: 12.5px; color: var(--c-muted); }
.gc-eng i { width: 7px; height: 7px; border-radius: 50%; background: var(--c-mute); }
.gc-eng i.pc { background: var(--c-listen); }
.gc-state { padding: 10px 14px 4px; width: 100%; max-width: 560px; margin: 0 auto; }
.gc-steps { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
.gc-step { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; min-height: 66px; padding: 6px 4px; border-radius: 16px;
  color: var(--c-muted); font-size: 13px; opacity: .5; }
.gc-step svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }
.gc-step.on { opacity: 1; background: var(--s); color: #121315; font-size: 18px; font-weight: 750; }
.gc-step.on svg { width: 26px; height: 26px; stroke-width: 2.2; }
@media (prefers-reduced-motion: no-preference) {
  .gc-step.on svg { animation: gc-pulse 1.6s ease-in-out infinite; }
  @keyframes gc-pulse { 50% { transform: scale(1.12); } }
}
.gc-sub { text-align: center; margin-top: 8px; font-size: 14.5px; color: var(--c-ink); min-height: 1.35em; }
.gc-lvl { display: flex; align-items: center; gap: 8px; margin: 8px 6px 0; font-size: 12px; color: var(--c-muted); }
.gc-lvl b { flex: 1; height: 6px; border-radius: 3px; background: var(--c-line); overflow: hidden; }
.gc-lvl b i { display: block; height: 100%; width: 0; border-radius: 3px; background: var(--c-listen); transition: width .08s linear; }
.gc-chat { overflow: auto; padding: 8px 14px 4px; display: flex; flex-direction: column; gap: 8px; width: 100%; max-width: 560px; margin: 0 auto; min-height: 0; }
.gc-chat .gc-fill { flex: 1; }
.gc-b { max-width: 88%; padding: 8px 12px 9px; border-radius: 16px; background: var(--c-panel); font-size: 15.5px; line-height: 1.38; overflow-wrap: anywhere; opacity: .62; }
.gc-b small { display: block; margin-bottom: 2px; font-size: 12px; font-weight: 700; letter-spacing: .02em; color: var(--c-muted); }
.gc-b.gf { align-self: flex-start; border-bottom-left-radius: 5px; }
.gc-b.gf small { color: var(--c-speak); }
.gc-b.me { align-self: flex-end; background: color-mix(in srgb, var(--c-listen) 16%, var(--c-panel)); border-bottom-right-radius: 5px; }
.gc-b.me small { color: var(--c-listen); text-align: right; }
.gc-b.cur { opacity: 1; font-size: 19px; }
.gc-b.gf.cur { box-shadow: 0 0 0 2px var(--c-speak); }
.gc-b.me.cur { box-shadow: 0 0 0 2px var(--c-listen); }
.gc-b .s { color: var(--c-muted); } .gc-b .s.now { color: var(--c-ink); }
.gc-b .live { color: var(--c-muted); font-style: italic; }
.gc-b .sys { color: var(--c-muted); font-size: 14px; }
.gc-note { margin: 2px 16px 0; font-size: 14px; color: #f5c46b; text-align: center; }
.gc-say { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; justify-content: center; padding: 8px 14px 2px; font-size: 13px; color: var(--c-muted); }
.gc-say span { border: 1px solid var(--c-line); border-radius: 999px; padding: 4px 11px; color: var(--c-ink); }
.gc-btns { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; padding: 10px 18px calc(18px + env(safe-area-inset-bottom)); max-width: 460px; width: 100%; margin: 0 auto; }
.gc-btns button { border: 0; background: none; color: var(--c-ink); padding: 0; font-size: 14px; cursor: pointer; display: flex; flex-direction: column; align-items: center; gap: 7px; }
.gc-btns button .i { width: 66px; height: 66px; border-radius: 50%; display: grid; place-items: center; background: var(--c-panel); }
.gc-btns button .i svg { width: 26px; height: 26px; fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }
.gc-btns button[aria-pressed="true"] .i { background: var(--c-ink); color: var(--c-bg); }
.gc-btns .end .i { background: #d8463b; color: #fff; }
.gc-pop { position: absolute; inset: 0; display: grid; place-items: center; padding: 24px; background: rgba(10, 9, 14, .72); z-index: 5; }
.gc-pop[hidden] { display: none; }
.gc-pop > div { max-width: 340px; padding: 20px 18px 16px; border-radius: 18px; background: var(--c-panel); text-align: center; }
.gc-pop b { display: block; font-size: 18px; margin-bottom: 6px; }
.gc-pop p { margin: 0 0 14px; color: var(--c-muted); font-size: 15px; line-height: 1.4; }
.gc-pop button { min-height: 44px; padding: 0 18px; border: 0; border-radius: 999px; background: var(--c-ink); color: var(--c-bg); font-size: 15px; font-weight: 650; margin: 0 4px; }
.gc-pop button.alt { background: transparent; color: var(--c-ink); border: 1px solid var(--c-line); }
/* the desk (#307): a panel in the middle of the window, not the whole of it */
@media (min-width: 700px) and (min-height: 600px) {
  dialog.gf-call { width: min(520px, 100vw); height: min(820px, 100dvh); margin: auto; border-radius: 22px; overflow: hidden; box-shadow: 0 18px 60px rgba(0,0,0,.45); }
  dialog.gf-call::backdrop { background: rgba(10, 9, 14, .72); }
  .gc-hd { padding-top: 18px; }
  .gc-btns { padding-bottom: 20px; }
}
.gc-mini { position: fixed; left: 50%; transform: translateX(-50%); top: calc(8px + env(safe-area-inset-top)); z-index: 70; border: 0; border-radius: 999px; min-height: 44px;
  background: var(--ok, #1f8a4c); color: #fff; padding: 0 18px; font-size: 15px; box-shadow: 0 4px 14px rgba(0,0,0,.2); cursor: pointer; }
`;
  const SVG = { mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0"/><path d="M12 17.5V21"/>',
    muted: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 10.6 5"/><path d="M12 17.5V21"/><path d="M4 4l16 16"/>',
    speaking: '<path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2"/>', working: '<circle cx="6" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="18" cy="12" r="1.3"/>',
    type: '<rect x="3" y="6" width="18" height="12" rx="2.5"/><path d="M7 10h.01M11 10h.01M15 10h.01M7 14h10"/>', end: '<path d="M6 6l12 12M18 6 6 18"/>' };
  const svgOf = (k) => `<svg viewBox="0 0 24 24" aria-hidden="true">${SVG[k]}</svg>`;
  const iconSpan = (k) => { const x = h('span', { class: 'i' }); x.innerHTML = svgOf(k); return x; };
  const say = { en: { speaking: 'Speaking', listening: 'Listening', working: 'Thinking', muted: 'Muted',
      chips: ['wait', 'stop', 'next', 'repeat'], sends: (s) => `Talk now · it sends when you pause (${s} s)`, workingSub: 'Varys is working on it',
      mutedSub: 'Muted: Varys can’t hear you', held: 'Holding the mic: go on', noVoice: '', stopped: 'Stopped.', lang: 'English',
      hearing: 'Hearing you…', talking: '…' },
    ur: { speaking: 'Speaking', listening: 'Listening', working: 'Thinking', muted: 'Muted',
      chips: ['رکو', 'بس', 'next', 'repeat'], sends: (s) => `Talk now · it sends when you pause (${s} s)`, workingSub: 'Varys is working on it',
      mutedSub: 'Muted: Varys can’t hear you', held: 'Holding the mic: go on',
      noVoice: 'No Urdu voice on this phone: replies are read with the default voice. Add one in the phone’s text-to-speech settings.',
      stopped: 'Stopped.', lang: 'اردو', hearing: 'Hearing you…', talking: '…' } };
  const ENG = { groq: 'Groq', piper: 'Piper', phone: 'the phone' };
  const langOf = (s) => /[\u0600-\u06FF]/.test(s) ? 'ur' : 'en';

  let C = null;  // the call, while one runs

  // Words for the ear: no Markdown, no links, no IDs read as symbols (the voice protocol asks Varys for this; this is
  // the safety net). A long block: its first sentences, then "the rest is in the chat".
  function speakable(text) {
    let t = String(text || '');
    t = t.replace(/```[\s\S]*?```/g, ' (code on your screen) ').replace(/^\s*\|.*\|\s*$/gm, ' ');
    t = t.replace(/\[([^\]]+)\]\((?:https?:)?[^)]+\)/g, '$1').replace(/https?:\/\/\S+/g, 'the link on your screen');
    t = t.replace(/(^|\s)#(\d+)\b/g, '$1task $2').replace(/[*_`>#|~]+/g, ' ').replace(/^\s*[-•]\s+/gm, '').replace(/\s+/g, ' ').trim();
    return t;
  }
  const split = (t) => (t.match(/[^.!?؟۔]+[.!?؟۔]+["”’)]*|[^.!?؟۔]+$/g) || []).map(s => s.trim()).filter(Boolean);
  const isUr = (parts) => C && (C.lang.startsWith('ur') || (C.lang === 'auto' && parts.some(p => langOf(p) === 'ur')));
  const restLine = (ur) => ur ? 'باقی چیٹ میں ہے۔' : 'The rest is in the chat.';
  function sentences(t) {
    const parts = split(t);
    return parts.length > 4 ? [...parts.slice(0, 3), restLine(isUr(parts))] : parts;
  }
  // #312: the sentences of a reply that is being written: each finished line on its own (a line still being written is
  // left until it ends), a code block as "(code on your screen)", so what was said stays what the rest of the reply starts
  // from as it grows. `all`: the reply is complete, so its last line counts too.
  function liveParts(text, all) {
    const lines = String(text || '').split('\n');
    if (!all) lines.pop();
    const out = [];
    let code = false;
    for (const line of lines) {
      if (line.trim().startsWith('```')) { code = !code; if (code) out.push('(code on your screen)'); continue; }
      if (!code) out.push(...split(speakable(line.replace(/^\s*\d+[.)]\s+/, ''))));
    }
    return out;
  }

  function start(opts) {
    if (C) return;
    if (!document.getElementById('gf-call-css')) document.head.append(h('style', { id: 'gf-call-css' }, CSS));
    const set = opts.settings || {};
    const lang = opts.lang || set.lang || 'en-US', L = say[lang.startsWith('ur') ? 'ur' : 'en'];
    C = { lang, L, pause: Math.max(0.4, +set.pause || 1.2), cue: Math.max(0.5, +set.cue || 1.5), barge: Math.max(100, +set.barge_ms || 300),
      name: opts.name || 'Varys', chat: opts.chat, onEnd: opts.onEnd, onType: opts.onType, t0: Date.now(), state: '', heard: '', finals: '', held: false,
      queue: [], speakingNow: '', muted: false, timers: {}, rec: null, lock: null, meter: null, sent: 0, spokeLast: 0,
      eng: engines(set.engines), mic: null, cur: null, sources: [], playAt: 0, speakId: 0, hearing: 0, heardN: 0, clips: 0, fallbacks: 0,
      firstSound: null, hearChain: Promise.resolve(), voiceBy: {}, leadMs: Math.max(0, Math.min(1500, set.lead_ms == null ? 300 : +set.lead_ms)),
      leads: [], prepId: 0, preparing: false, live: null, liveDone: [] };
    try { const AC = window.AudioContext || window.webkitAudioContext; C.ac = new AC(); C.ac.resume && C.ac.resume(); } catch (e) { C.ac = null; }  // in the tap's gesture
    keepAwake();
    warmVoice();  // in the tap's gesture too: the phone's voice is ready before the first reply
    const el = C.el = {};
    el.time = h('small', {}, '00:00 · ' + L.lang);
    el.eng = h('span', { class: 'gc-eng' });
    el.steps = ['listening', 'working', 'speaking'].map(k => { const x = h('div', { class: 'gc-step', 'data-k': k }); x.innerHTML = svgOf(k === 'listening' ? 'mic' : k); x.append(h('span', {}, L[k])); return x; });
    el.st = h('div', { class: 'gc-sub', role: 'status', 'aria-live': 'polite' });
    el.lvl = h('i');
    el.chat = h('div', { class: 'gc-chat', 'aria-label': 'What you and Varys said' }, h('div', { class: 'gc-fill' }));
    el.chat.addEventListener('scroll', () => {
      if (!C) return;
      const gap = el.chat.scrollHeight - el.chat.scrollTop - el.chat.clientHeight;
      if (gap < 24) C.up = false; else if (el.chat.scrollTop < (C.top || 0) - 1) C.up = true;
      C.top = el.chat.scrollTop;
    }, { passive: true });
    el.note = h('div', { class: 'gc-note', hidden: true, role: 'status' });
    el.pop = h('div', { class: 'gc-pop', hidden: true, role: 'alertdialog', 'aria-label': 'The mic is blocked' });
    el.mute = h('button', { type: 'button', 'aria-pressed': 'false', onclick: toggleMute }, iconSpan('muted'), h('span', {}, 'Mute'));
    const dlg = el.dlg = h('dialog', { class: 'gf-call', id: 'gf-call', 'aria-label': `Call with ${C.name}` },
      h('div', { class: 'gc-hd' }, h('b', {}, C.name), el.time, h('div', {}, el.eng)),
      h('div', { class: 'gc-state' }, h('div', { class: 'gc-steps', 'aria-hidden': 'true' }, ...el.steps), el.st,
        h('div', { class: 'gc-lvl', 'aria-hidden': 'true' }, h('span', {}, 'mic'), h('b', {}, el.lvl))),
      el.chat, el.note,
      h('div', { class: 'gc-say' }, 'Say', ...(L.chips || []).map(c => h('span', {}, c))),
      h('div', { class: 'gc-btns' }, el.mute,
        h('button', { type: 'button', onclick: minimise }, iconSpan('type'), h('span', {}, 'Type')),
        h('button', { type: 'button', class: 'end', onclick: end }, iconSpan('end'), h('span', {}, 'End'))), el.pop);
    engChip();
    dlg.addEventListener('cancel', (e) => { e.preventDefault(); minimise(); });
    document.body.append(dlg);
    dlg.showModal();
    C.timers.clock = setInterval(() => {
      const s = Math.floor((Date.now() - C.t0) / 1000);
      el.time.textContent = `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')} · ${L.lang}`;
    }, 1000);
    addEventListener('gf-line', onLine);
    addEventListener('gf-live', onLive);
    addEventListener('gf-tool', onTool);
    document.addEventListener('visibilitychange', onVisible);
    if (opts.stream && window.EventSource) openStream();  // the desk has no stream of its own: the call keeps one
    wake();
    voiceFor();
    if (window.speechSynthesis && speechSynthesis.onvoiceschanged !== undefined) speechSynthesis.onvoiceschanged = voiceFor;
    const c = C;
    refreshEngines(1500).then(() => { if (C === c) listen(); });  // what this computer can do now (and the Piper voice warms)
  }

  // the chat as it is written, for a page that has none (the desk): the same events the phone app dispatches
  function openStream() {
    if (!C || C.es) return;
    const es = C.es = new EventSource('/api/chat/stream');
    es.addEventListener('line', (e) => { let r = null; try { r = JSON.parse(e.data); } catch (x) { return; } dispatchEvent(new CustomEvent('gf-line', { detail: r })); });
    es.addEventListener('live', (e) => { let r = null; try { r = JSON.parse(e.data); } catch (x) { return; } dispatchEvent(new CustomEvent('gf-live', { detail: r })); });  // #312
    es.addEventListener('tool', () => dispatchEvent(new CustomEvent('gf-tool')));
    es.onerror = () => { if (C && C.es === es && es.readyState === 2) { C.es = null; setTimeout(openStream, 3000); } };
  }

  // ── what a call uses (#307): the hello's guess first, then /api/call/status ──
  function engines(e) {
    e = e || {};
    const v = e.voice || {};
    return { ears: e.ears === 'groq' ? 'groq' : 'phone', voice: { en: v.en || 'phone', ur: v.ur || 'phone' }, why: e.why || {}, capped: !!e.capped };
  }
  async function refreshEngines(ms) {
    const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), ms || 3000);
    try {
      const j = await (await fetch('/api/call/status', { cache: 'no-store', signal: ctl.signal })).json();
      if (C && j && j.voice) C.eng = engines(j);
    } catch (e) { /* the hello's guess stands; a failed turn falls back anyway */ } finally { clearTimeout(t); }
    if (C && !(window.AudioWorkletNode || (C.ac && C.ac.createScriptProcessor))) C.eng.ears = 'phone';
    if (C && !C.ac) C.eng.voice = { en: 'phone', ur: 'phone' };
    engChip();
  }
  // one line about a change (a fallback, an echo): it goes after 10 s
  function note(text) {
    if (!C) return;
    C.el.note.hidden = false; C.el.note.textContent = text;
    clearTimeout(C.timers.note);
    C.timers.note = setTimeout(() => { if (C) C.el.note.hidden = true; }, 10000);
  }
  // what hears and speaks, at the top: green when it goes through your computer
  function engChip() {
    if (!C) return;
    const V = { phone: 'the phone', piper: 'Piper' }, pc = C.eng.ears === 'groq' || C.eng.voice.en === 'piper';
    const i = h('i'); if (pc) i.className = 'pc';
    C.el.eng.replaceChildren(i, `Hears: ${C.eng.ears === 'groq' ? 'Groq' : 'the phone'} · Voice: ${V[C.eng.voice.en] || 'the phone'}`);
  }
  // the mic level, 0..1 (our own mic, the cut-in meter, or the phone's recogniser hearing sound)
  function level(v) { if (C) C.el.lvl.style.width = Math.round(Math.max(0, Math.min(1, v)) * 100) + '%'; }
  // ── the talk as chat bubbles: You (right) and Varys (left), each labelled; the current one highlighted ──
  function bubble(who) {
    const b = h('div', { class: 'gc-b ' + (who === 'me' ? 'me' : 'gf') }, h('small', {}, who === 'me' ? 'You' : C.name));
    if (who === 'me') C.el.chat.querySelectorAll('.you').forEach(x => x.classList.replace('you', 'said'));
    C.el.chat.querySelectorAll('.gc-b.cur').forEach(x => x.classList.remove('cur'));
    b.classList.add('cur');
    C.el.chat.append(b);
    const all = C.el.chat.querySelectorAll('.gc-b');
    for (let k = 0; k < all.length - 8; k++) all[k].remove();  // the last 8
    return b;
  }
  // #418: the call's words follow the newest only while you are at the bottom (its scroll listener keeps C.up); read further up, they stay
  function scrollChat() { const c = C.el.chat; if (!C.up) { c.scrollTop = c.scrollHeight; C.top = c.scrollTop; } }
  // your words as you say them (live), then as sent; one bubble a turn
  function youLive(text) {
    if (!C) return;
    if (!C.meB) { C.meB = bubble('me'); C.meT = h('span', { class: 'you live', dir: 'auto' }); C.meB.append(C.meT); C.gfB = null; }
    C.meT.className = 'you live'; C.meT.textContent = text;
    scrollChat();
  }
  function youSent(text) {
    if (!C) return;
    youLive(text);
    C.meT.className = 'you';
    C.meB = null;  // the next words make a new bubble
    scrollChat();
  }
  function youDrop() {  // nothing to send after all (a cough, "wait", "stop", its own voice)
    if (!C || !C.meB) return;
    C.meB.remove(); C.meB = null;
  }
  // Varys's sentence now: in its bubble for this turn (a new one after you spoke), bright; the ones before, dim
  function gfSay(it) {
    if (!C.gfB) { if (C.meB && C.meT && !C.meT.textContent.trim()) youDrop(); C.gfB = bubble('gf'); }
    C.el.chat.querySelectorAll('.gc-b .now').forEach(x => x.classList.replace('now', 's'));
    C.gfB.append(C.gfB.childNodes.length > 1 ? ' ' : '', h('span', { class: 's now', lang: it.lang, dir: 'auto' }, it.text));
    if (!C.gfB.classList.contains('cur')) { C.el.chat.querySelectorAll('.gc-b.cur').forEach(x => x.classList.remove('cur')); C.gfB.classList.add('cur'); }
    scrollChat();
  }
  function gfSys(text) { if (!C) return; const b = C.gfB || bubble('gf'); b.append(' ', h('span', { class: 'sys' }, text)); C.gfB = null; scrollChat(); }
  // "The mic is blocked": a pop-up, only when it really is (the permission says denied, or the mic was refused)
  async function micDenied() {
    try { if (navigator.permissions) return (await navigator.permissions.query({ name: 'microphone' })).state === 'denied'; } catch (e) { /* no permissions API */ }
    return null;
  }
  function blockedPop() {
    if (!C || !C.el.pop.hidden) return;
    C.blocked = true; C.pops = (C.pops || 0) + 1;
    C.el.pop.replaceChildren(h('div', {}, h('b', {}, 'The mic is blocked'),
      h('p', {}, 'Varys can’t hear you. Allow the microphone for this app in the phone’s settings, then try again.'),
      h('button', { type: 'button', onclick: () => { C.el.pop.hidden = true; C.blocked = false; listen(); } }, 'Try again'),
      h('button', { type: 'button', class: 'alt', onclick: () => { C.el.pop.hidden = true; minimise(); } }, 'Use the chat')));
    C.el.pop.hidden = false;
  }

  function setState(s, sub) {
    if (!C) return;
    C.state = s;
    C.el.dlg.dataset.s = s;
    C.el.steps.forEach(x => x.classList.toggle('on', x.dataset.k === s));
    C.el.st.textContent = sub != null ? sub : s === 'working' ? C.L.workingSub : s === 'muted' ? C.L.mutedSub : s === 'listening' ? C.L.sends(C.pause) : '';
    if (s !== 'listening') level(0);
    document.documentElement.dataset.call = s;
  }

  // ── listening ──
  function listen() {
    if (!C) return;
    stopMeter();
    if (C.muted) { setState('muted'); return; }
    setState('listening', C.held ? C.L.held : C.hearing ? C.L.hearing : C.L.sends(C.pause));
    if (C.eng.ears === 'groq') { micOpen(); return; }
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { note('This browser can’t take speech: the call can’t hear you. Use the chat.'); return; }
    if (C.rec) return;
    const rec = C.rec = new SR();
    rec.lang = C.lang; rec.continuous = true; rec.interimResults = true; rec.maxAlternatives = 1;
    rec.onresult = (e) => {
      if (!C || C.rec !== rec) return;
      let fin = '', interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) fin += r[0].transcript + ' '; else interim += r[0].transcript + ' ';
      }
      if (fin.trim()) C.finals = (C.finals + ' ' + fin).replace(/\s+/g, ' ').trim();
      const live = (C.finals + ' ' + interim).replace(/\s+/g, ' ').trim();
      C.srRefused = 0;
      lvlBump(0.75);
      if (live) youLive(live);
      clearTimeout(C.timers.pause);
      const words = C.finals.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, '').trim();
      if (/^(wait|hold on|ruko|رکو)$/.test(words)) { C.finals = ''; C.held = true; youDrop(); setState('listening', C.L.held); return; }
      if (/^(stop|bas|ruk jao|بس|رک جاؤ)$/.test(words)) { C.finals = ''; youDrop(); stopGodfather(); return; }
      if (C.finals && !interim.trim()) C.timers.pause = setTimeout(sendNow, C.pause * 1000);
      else if (C.finals) C.timers.pause = setTimeout(() => { if (C && C.finals) sendNow(); }, (C.pause + 0.8) * 1000);
    };
    // the phone's recogniser hearing sound: the mic level moves (it owns the mic, so there is no level to read)
    rec.onsoundstart = () => lvlBump(0.3);
    rec.onspeechstart = () => lvlBump(0.55);
    // a refusal: the pop-up only when the mic really is blocked (or it keeps refusing); else it just listens again
    rec.onerror = (e) => {
      if (!C) return;
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        C.srRefused = (C.srRefused || 0) + 1;
        micDenied().then(d => { if (C && (d === true || C.srRefused >= 3)) blockedPop(); });
      }
    };
    rec.onend = () => {  // a recogniser stops by itself after a while: open it again while it's your turn
      if (rec.gfEnded) rec.gfEnded();  // the lead-in waits for this: the mic is let go
      if (!C || C.rec !== rec) return;
      C.rec = null;
      if (!C.blocked && (C.state === 'listening' || C.state === 'working')) setTimeout(() => { if (C && !C.rec && (C.state === 'listening' || C.state === 'working')) listen2(); }, 250);
    };
    try { rec.start(); } catch (err) { /* already started */ }
  }
  function lvlBump(v) {
    if (!C) return;
    level(v);
    clearTimeout(C.timers.lvl);
    C.timers.lvl = setTimeout(() => { if (C && C.state === 'listening' && !C.mic) level(0.04); }, 700);
  }
  // the mic again without changing what the screen says (working stays working)
  function listen2() { const s = C.state; listen(); if (s === 'working') setState('working'); }
  function stopListening() {
    if (C && C.rec) { const r = C.rec; C.rec = null; try { r.abort ? r.abort() : r.stop(); } catch (e) { /* */ } }
  }
  // the recogniser stopped and its end heard (it has let go of the mic), or `cap` ms; true when one was running
  function stopListeningSettled(cap) {
    if (!C || !C.rec) return Promise.resolve(false);
    const r = C.rec;
    const done = new Promise(res => { r.gfEnded = () => res(true); setTimeout(() => res(true), cap); });
    stopListening();
    return done;
  }
  async function sendNow() {
    if (!C || !C.finals) return;
    const text = C.finals;
    C.finals = '';
    clearTimeout(C.timers.pause);
    return sendText(text, C.lang.startsWith('ur') ? 'ur' : 'en');
  }
  async function sendText(text, lang) {
    C.held = false;
    C.cut = null;  // what you said replaces what was cut
    youSent(text);
    const tag = lang === 'ur' ? '[voice ur] ' : '[voice] ';
    C.sent++;
    working();
    let j = {};
    try { j = await post('/api/chat', { text: tag + text }); } catch (e) { j = { ok: false, error: 'Could not reach your computer' }; }
    if (!j.ok && C) { note(j.error || 'Not sent'); listen(); }
    if (C && C.chat) C.chat.refresh();
  }
  function working() {
    setState('working');
    cueLater(C.cue * 1000);
  }
  function cueLater(ms) {
    clearTimeout(C.timers.cue);
    C.timers.cue = setTimeout(function again() { if (C && C.state === 'working') { cue(); C.timers.cue = setTimeout(again, 4000); } }, ms);
  }
  // the thinking cue: a soft two-note tone, short
  function cue() {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      C.ac = C.ac || new AC();
      const t = C.ac.currentTime;
      for (const [f, at] of [[523, 0], [659, 0.12]]) {
        const o = C.ac.createOscillator(), g = C.ac.createGain();
        o.frequency.value = f; g.gain.setValueAtTime(0.0001, t + at); g.gain.exponentialRampToValueAtTime(0.06, t + at + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, t + at + 0.18);
        o.connect(g).connect(C.ac.destination); o.start(t + at); o.stop(t + at + 0.2);
      }
      C.cues = (C.cues || 0) + 1;
    } catch (e) { /* no audio: the screen still says it works */ }
  }
  async function stopGodfather() {
    cutLive();
    window.speechSynthesis && speechSynthesis.cancel();
    stopAudio();
    C.queue = []; C.cur = null; C.preparing = false; C.prepId++;
    gfSys(C.L.stopped);
    try { await post('/api/chat/interrupt', { call: true }); } catch (e) { /* */ }
    listen();
  }
  function onTool() { if (C && C.state === 'working') cueLater(C.cue * 1000); }

  // ── Varys speaking ──
  function onLine(e) {
    const r = e.detail || {};
    if (!C || r.role !== 'godfather' || !r.text) return;
    if (liveHeard(r.text)) return;  // #312: already spoken as it was written (or cut in on)
    const parts = sentences(speakable(r.text));
    if (!parts.length) return;
    queueSentences(parts);
  }
  // sentences to say: after what is queued (a reply, or the next piece of one being written); the phone's recogniser lets go
  function queueSentences(parts) {
    clearTimeout(C.timers.cue); clearTimeout(C.timers.toListen);
    C.queue.push(...parts.map(item));
    prefetch();
    // nothing speaking now (also in the 0.6 s before your turn): the lead-in, then the first sentence
    if (!C.cur && !C.preparing) leadIn();
  }
  const wait = (ms) => new Promise(r => setTimeout(r, ms));
  // before the first sentence of a reply: the mic hands over and the audio route settles first (see the top)
  async function leadIn() {
    const c = C, id = ++C.prepId, t0 = performance.now(), L = { t0: Date.now() };
    C.preparing = true;
    clearTimeout(C.timers.toListen);
    setState('speaking');
    const srWasOn = await stopListeningSettled(800);  // the phone's recogniser (our own mic stays open: it hears you cut in)
    L.srOff = Math.round(performance.now() - t0);
    let meterOpened = false;
    if (C === c && !C.mic && !C.meter && !C.muted) { await startMeter(); meterOpened = !!(C && C.meter && C.meter.stream); }
    L.micOn = Math.round(performance.now() - t0);
    if (C === c && C.ac && C.ac.state !== 'running') await Promise.race([C.ac.resume().catch(() => {}), wait(300)]);
    keepAwake();
    if (srWasOn || meterOpened) await wait(C.leadMs);  // the route settles after a mic hand-over
    if (C !== c || C.prepId !== id) return;  // you cut in meanwhile, or the call ended
    C.preparing = false;
    L.spoke = Math.round(performance.now() - t0);
    L.switched = srWasOn || meterOpened;
    C.leads = [...C.leads.slice(-9), L];
    const first = C.queue[0];
    C.leakUntil = performance.now() + (first && first.eng !== 'phone' ? 500 : 1500);  // a run of speech starts: its first moments set the leak (frames); the phone's voice shortens this when it starts
    if (first && first.eng === 'phone' && L.switched) silentLead(first);  // after a hand-over: takes whatever clipping is left
    speakNext();
  }
  // a silent utterance: the phone's voice is awake and its audio flowing when the real words come
  function silentUtterance(lang) {
    if (!window.speechSynthesis) return;
    const u = new SpeechSynthesisUtterance('Hmm.');
    u.volume = 0; u.rate = 1.4;
    u.lang = lang === 'ur' ? 'ur-PK' : C.lang === 'auto' ? 'en-US' : C.lang;
    speechSynthesis.speak(u);
  }
  function silentLead(it) { silentUtterance(it.lang); C.silent = (C.silent || 0) + 1; }
  function warmVoice() {
    if (!C || !window.speechSynthesis || !(C.eng.voice.en === 'phone' || C.eng.voice.ur === 'phone')) return;
    silentUtterance(C.lang.startsWith('ur') ? 'ur' : 'en');
    C.warmed = true;
  }
  // inaudible output (−80 dB noise) all call long: the audio route (Bluetooth, the speaker) never goes to sleep
  function keepAwake() {
    if (!C || !C.ac || C.awake) return;
    try {
      const b = C.ac.createBuffer(1, C.ac.sampleRate, C.ac.sampleRate), d = b.getChannelData(0);
      for (let k = 0; k < d.length; k++) d[k] = (Math.random() * 2 - 1) * 1e-4;
      const n = C.ac.createBufferSource();
      n.buffer = b; n.loop = true; n.connect(C.ac.destination); n.start();
      C.awake = n;
    } catch (e) { /* no Web Audio: the lead-in still waits */ }
  }
  // ── a reply spoken while it is written (#312) ──
  // "live" {mid, text, final}: everything of the reply so far. Each finished line's sentences are queued once, as they
  // come: the first is spoken while the rest is still being written. After 3 sentences it waits for the whole reply, then
  // says what the old rule said (a reply of 4 sentences or fewer: all of it; longer: "The rest is in the chat."). The row
  // that lands after it is not spoken again. Cutting in or "stop" marks the reply as cut: none of the rest is spoken, and
  // its row isn't either. No live events (the hook is off, an older Claude Code): onLine speaks the block as it always did.
  const sq = (t) => String(t || '').replace(/\s+/g, ' ').trim();
  const liveWriting = () => !!(C && C.live && !C.live.done && !C.live.cut && Date.now() - C.live.at < 6000);
  function liveHeard(text) {
    const want = sq(text), now = Date.now();
    C.liveDone = C.liveDone.filter(x => now - x.at < 90000);
    const i = C.liveDone.findIndex(x => x.text && (want === x.text || want.startsWith(x.text)));
    if (i >= 0) { C.liveDone.splice(i, 1); return true; }
    const L = C.live;
    if (L && !L.done && !L.cut && L.text && sq(text).startsWith(sq(L.text).slice(0, 40))) {  // the row came before the last piece
      onLive({ detail: { mid: L.mid, text, final: true } });
      C.liveDone = C.liveDone.filter(x => x.mid !== L.mid);
      return true;
    }
    return false;
  }
  function endLive(L) { L.done = true; C.liveDone.push({ mid: L.mid, text: sq(L.text), at: Date.now() }); }
  function onLive(e) {
    const d = e.detail || {};
    if (!C || !d.mid || typeof d.text !== 'string') return;
    // a new stream hands over the reply being written (or the last one, within 2 minutes) at once: that one is not for this
    // call's ear (it was in the chat before the call began), so a call never opens by reading out an old reply
    if (Date.now() - C.t0 < 1500 && !C.sent && !(C.live && C.live.mid === d.mid)) { C.liveDone.push({ mid: d.mid, text: sq(d.text), at: Date.now() }); return; }
    let L = C.live;
    if (!L || L.mid !== d.mid) {
      if (C.liveDone.some(x => x.mid === d.mid)) return;
      L = C.live = { mid: d.mid, k: 0, text: '', done: false, cut: false, at: Date.now() };
    }
    if (L.done || L.cut) return;
    L.text = d.text; L.at = Date.now();
    const parts = liveParts(d.text, !!d.final), out = [];
    if (!d.final) {
      while (L.k < Math.min(parts.length, 3)) out.push(parts[L.k++]);
    } else {
      if (parts.length > 4) { while (L.k < 3) out.push(parts[L.k++]); if (L.k === 3) { out.push(restLine(isUr(parts))); L.k = 4; } }
      else while (L.k < parts.length) out.push(parts[L.k++]);
      endLive(L);
    }
    if (out.length) queueSentences(out);
    else if (d.final && !C.cur && !C.queue.length && C.state === 'speaking') idleWait();
  }
  function cutLive() {  // you cut in, or said stop: the rest of that reply is not spoken
    if (!C || !C.live || C.live.done || C.live.cut) return;
    C.live.cut = true;
    C.liveDone.push({ mid: C.live.mid, text: sq(C.live.text), at: Date.now() });
  }
  // one sentence: its language picks its voice; a voice through this computer is fetched ahead (prefetch)
  function item(text) {
    const lang = langOf(text);  // Urdu script: the Urdu voice, whatever the call's language
    return { text, lang, eng: C.eng.voice[lang] || 'phone', chunks: [], samples: 0, done: false, err: null, started: false, notify: null };
  }
  function prefetch() {
    if (!C) return;
    [C.cur, ...C.queue].filter(it => it && it.eng !== 'phone' && !it.started).slice(0, 2).forEach(fetchItem);
  }
  async function fetchItem(it) {
    it.started = true;
    it.ctl = new AbortController();
    const wake = () => { const n = it.notify; it.notify = null; if (n) n(); };
    try {
      const r = await fetch('/api/call/say', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Varys-Token': GF.TOKEN },
        body: JSON.stringify({ text: it.text, lang: it.lang }), signal: it.ctl.signal });
      if (!r.ok) { const j = await r.json().catch(() => ({})); throw Object.assign(new Error(j.error || `no voice (${r.status})`), { code: j.code }); }
      it.rate = +r.headers.get('X-Audio-Rate') || 24000;
      const rd = r.body.getReader();
      let carry = null;
      for (;;) {
        const { value, done } = await rd.read();
        if (done) break;
        let b = value;
        if (carry) { const m = new Uint8Array(carry.length + b.length); m.set(carry); m.set(b, carry.length); b = m; carry = null; }
        if (b.length % 2) { carry = b.slice(-1); b = b.slice(0, -1); }
        if (!b.length) continue;
        const a = new Int16Array(b.length / 2);
        new Uint8Array(a.buffer).set(b);
        it.chunks.push(a); it.samples += a.length;
        wake();
      }
      if (!it.samples) throw new Error('no sound came back');
    } catch (e) { if (e.name !== 'AbortError') it.err = e; }
    it.done = true;
    wake();
  }
  function voiceFor() {
    if (!C || !window.speechSynthesis) return;
    const vs = speechSynthesis.getVoices() || [];
    const pick = (want) => { const base = want.slice(0, 2); return vs.find(v => v.lang && v.lang.toLowerCase().replace('_', '-') === want) || vs.find(v => v.lang && v.lang.toLowerCase().startsWith(base)) || null; };
    C.voiceBy = { en: pick('en-us'), ur: pick('ur-pk') };
    C.voice = C.lang.startsWith('ur') ? C.voiceBy.ur : C.voiceBy.en;
    if (vs.length && !C.voiceBy.ur && (C.lang.startsWith('ur') || C.lang === 'auto') && C.eng.voice.ur === 'phone') note(C.L.noVoice || say.ur.noVoice);
  }
  // done for now: if nothing more lands soon, it's your turn (not while the reply is still being written: #312)
  function idleWait() {
    C.timers.toListen = setTimeout(() => {
      if (!C || C.cur || C.preparing) return;
      if (C.queue.length) { leadIn(); return; }
      if (liveWriting()) { idleWait(); return; }
      C.speakingNow = ''; listen();
    }, 600);
  }
  function speakNext() {
    if (!C) return;
    const it = C.queue.shift();
    C.cur = it || null;
    if (!it) { idleWait(); return; }
    setState('speaking');
    C.speakingNow = it.text;
    gfSay(it);
    C.spokeLast = Date.now();
    C.recent = [...(C.recent || []).slice(-5), { text: it.text, at: Date.now() }];  // for the echo check
    C.said = [...(C.said || []).slice(-20), it.text];
    prefetch();
    if (!C.mic && !C.meter) startMeter();  // only if the lead-in couldn't (it opens the meter before the first word)
    if (it.eng === 'phone' || !C.ac) speakPhone(it); else playItem(it);
  }
  function speakPhone(it) {
    if (!window.speechSynthesis) { setTimeout(speakNext, 1500); return; }
    const u = new SpeechSynthesisUtterance(it.text);
    // an Urdu sentence in the Urdu voice, whatever the call's language; otherwise the call's own
    u.lang = it.lang === 'ur' ? 'ur-PK' : C.lang === 'auto' ? 'en-US' : C.lang;
    const v = it.lang === 'ur' ? C.voiceBy.ur : C.lang === 'auto' ? C.voiceBy.en : C.voice;
    if (v) u.voice = v;
    u.rate = 1.0;
    u.onstart = () => { if (C && C.cur === it && performance.now() < (C.leakUntil || 0)) C.leakUntil = performance.now() + 700; };
    u.onend = () => { if (C && C.cur === it) speakNext(); };
    u.onerror = () => { if (C && C.cur === it) speakNext(); };
    speechSynthesis.speak(u);
  }
  // a voice through this computer: played through Web Audio as it arrives (after a 0.15 s lead, so a voice that streams
  // never stutters); nothing came: the phone reads that sentence, and says so once
  async function playItem(it) {
    const my = ++C.speakId, t0 = performance.now();
    let i = 0;
    C.playAt = 0;
    while (C && C.speakId === my) {
      const lead = it.done || it.samples >= (it.rate || 24000) * 0.15 || i > 0;
      if (lead && i < it.chunks.length) {
        if (!i && C.firstSound === null) C.firstSound = Math.round(performance.now() - t0);
        schedule(it.chunks[i++], it.rate);
        continue;
      }
      if (it.done && i >= it.chunks.length) break;
      await new Promise(res => { it.notify = res; setTimeout(res, 400); });
    }
    if (!C || C.speakId !== my) return;  // you cut in, or the call ended
    if (!i && it.err) {
      C.fallbacks++;
      note(`${ENG[it.eng]} didn’t answer (${it.err.message}): the phone read that.`);
      for (const q of C.queue) if (q.eng === it.eng && !q.started) q.eng = 'phone';
      speakPhone(it);
      return;
    }
    const left = Math.max(0, (C.playAt - C.ac.currentTime) * 1000);
    C.timers.played = setTimeout(() => { if (C && C.speakId === my && C.cur === it) speakNext(); }, left + 40);
  }
  function schedule(pcm, rate) {
    const ab = C.ac.createBuffer(1, pcm.length, rate || 24000), ch = ab.getChannelData(0);
    for (let k = 0; k < pcm.length; k++) ch[k] = pcm[k] / 32768;
    const src = C.ac.createBufferSource();
    src.buffer = ab;
    src.connect(C.ac.destination);
    const at = Math.max(C.ac.currentTime + 0.02, C.playAt || 0);
    src.start(at);
    C.playAt = at + ab.duration;
    C.sources.push(src);
    src.onended = () => { const k = C ? C.sources.indexOf(src) : -1; if (k >= 0) C.sources.splice(k, 1); };
  }
  function stopAudio() {
    if (!C) return;
    C.speakId++;
    clearTimeout(C.timers.played);
    for (const src of C.sources.splice(0)) { try { src.stop(); } catch (e) { /* */ } }
    for (const it of [C.cur, ...C.queue]) if (it && it.ctl && !it.done) it.ctl.abort();
    C.playAt = 0;
  }
  // barge-in with the phone's recogniser: while it speaks, a level meter on the mic (echo cancellation on); your voice for
  // CALL_BARGE_MS cuts in
  async function startMeter() {
    if (!C || C.meter || C.mic || C.muted || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
    C.meter = { pending: true };
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); }
    catch (e) { if (C) C.meter = null; return; }
    if (!C || C.state !== 'speaking') { stream.getTracks().forEach(t => t.stop()); if (C) C.meter = null; return; }
    const AC = window.AudioContext || window.webkitAudioContext;
    C.ac = C.ac || new AC();
    const src = C.ac.createMediaStreamSource(stream), an = C.ac.createAnalyser();
    an.fftSize = 512;
    src.connect(an);
    const buf = new Float32Array(an.fftSize);
    let loud = 0, last = performance.now();
    const m = C.meter = { stream, timer: null };
    m.timer = setInterval(() => {
      if (!C || C.meter !== m) return;
      an.getFloatTimeDomainData(buf);
      let sum = 0; for (const x of buf) sum += x * x;
      const rms = Math.sqrt(sum / buf.length), now = performance.now();
      level(rms / 0.12);
      loud = rms > 0.045 ? loud + (now - last) : Math.max(0, loud - (now - last) * 2);
      last = now;
      if (loud >= C.barge) bargeIn();
    }, 50);
  }
  function stopMeter() {
    if (!C || !C.meter) return;
    const m = C.meter; C.meter = null;
    if (m.timer) clearInterval(m.timer);
    if (m.stream) m.stream.getTracks().forEach(t => t.stop());
  }
  // A cut-in that turns out not to be you (the room, its own voice, a cough) gives the reply back: what was cut is said again,
  // at most twice. Without it, noise that cut a reply left you hearing nothing (30 Nov: "I couldn't hear you talking back").
  function restoreCut() {
    const k = C && C.cut;
    if (!C || !k) return;
    C.cut = null;
    if (k.n >= 2 || !k.items.length || Date.now() - k.at > 30000) return;
    if (C.state !== 'listening' || C.hearing || (C.mic && C.mic.rec) || C.queue.length || C.cur) return;
    if (k.live) { k.live.cut = false; C.liveDone = C.liveDone.filter(x => x.mid !== k.live.mid); }
    C.restored = (C.restored || 0) + 1;
    C.cut = { items: k.items, live: k.live, at: Date.now(), n: k.n + 1 };
    queueSentences(k.items.slice());
  }
  function bargeIn() {
    if (!C || C.state !== 'speaking') return;
    const left = [C.cur, ...C.queue].filter(Boolean).map(it => it.text);
    C.cut = { items: left, live: C.live && !C.live.done && !C.live.cut ? C.live : null, at: Date.now(), n: C.cut && Date.now() - C.cut.at < 60000 ? C.cut.n : 0 };
    cutLive();
    stopAudio();  // first: it stops the fetches of what was queued
    C.queue = []; C.speakingNow = '';
    window.speechSynthesis && speechSynthesis.cancel();
    C.cur = null; C.preparing = false; C.prepId++;
    C.barged = (C.barged || 0) + 1;
    listen();
  }

  // ── our own mic (#307, ears through this computer) ──
  // A tap passes the mic's samples here in blocks (an AudioWorklet; a ScriptProcessor where there is none). The level is
  // the speech detector: 120 ms of voice starts a clip (with the 300 ms before it), a CALL_PAUSE pause ends it (2.5 times
  // that after "wait"); 50 s at most. While Varys speaks, CALL_BARGE_MS of a louder voice cuts in, and that clip goes too.
  const TAP = `class GfTap extends AudioWorkletProcessor { constructor() { super(); this.b = new Float32Array(2048); this.n = 0; }
    process(ins) { const c = ins[0] && ins[0][0]; if (c) { if (this.n + c.length > this.b.length) { this.port.postMessage(this.b.slice(0, this.n)); this.n = 0; }
      this.b.set(c, this.n); this.n += c.length; if (this.n >= 2048) { this.port.postMessage(this.b.slice(0, this.n)); this.n = 0; } } return true; } }
    registerProcessor('gf-tap', GfTap);`;
  async function micOpen() {
    if (!C || C.mic || C.muted) return;
    const m = C.mic = { pending: true, pre: [], preMs: 0, rec: null, run: 0, floor: 0.01, leak: 0, level: 0 };
    try {
      if (!C.ac) throw new Error('no audio');
      if (C.ac.state === 'suspended') await C.ac.resume().catch(() => {});
      m.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
      if (!C || C.mic !== m) { m.stream.getTracks().forEach(t => t.stop()); return; }
      m.src = C.ac.createMediaStreamSource(m.stream);
      m.sink = C.ac.createGain(); m.sink.gain.value = 0; m.sink.connect(C.ac.destination);
      try {
        if (!window.AudioWorkletNode) throw new Error('no worklet');
        const url = URL.createObjectURL(new Blob([TAP], { type: 'text/javascript' }));
        await C.ac.audioWorklet.addModule(url);
        URL.revokeObjectURL(url);
        m.node = new AudioWorkletNode(C.ac, 'gf-tap');
        m.node.port.onmessage = (e) => frames(m, e.data);
      } catch (e) {
        m.node = C.ac.createScriptProcessor(2048, 1, 1);
        m.node.onaudioprocess = (e) => frames(m, new Float32Array(e.inputBuffer.getChannelData(0)));
      }
      m.src.connect(m.node); m.node.connect(m.sink);
      m.pending = false;
    } catch (e) {
      if (C && C.mic === m) {
        C.mic = null;
        if (e && e.name === 'NotAllowedError') { C.eng.ears = 'phone'; engChip(); blockedPop(); }  // blocked: the pop-up, nothing on the screen after
        else earsToPhone('This phone can’t hand the mic to the call: the phone listens instead.');
      }
    }
  }
  function micClose() {
    if (!C || !C.mic) return;
    const m = C.mic; C.mic = null;
    try { m.node && m.node.disconnect(); m.src && m.src.disconnect(); m.sink && m.sink.disconnect(); } catch (e) { /* */ }
    if (m.stream) m.stream.getTracks().forEach(t => t.stop());
  }
  // The room's noise level: it falls at once and rises slowly (not at all while a clip is being taken), so steady noise (a
  // fan, a street, a TV) becomes the floor and stops counting as you; a spoken sentence hardly moves it. While Varys
  // speaks through the phone's own voice, the mic hears that voice too (the phone's echo cancelling only knows Web Audio):
  // its loudness in the first moments of a reply is the "leak", and a cut-in must be clearly louder than it.
  const steadyNoise = (rms) => {  // a clip whose level hardly moves (no words, no gaps) is the room, not you
    if (rms.length < 40) return false;
    const a = rms.slice().sort((x, y) => x - y), p10 = a[Math.floor(a.length * 0.1)], p90 = a[Math.floor(a.length * 0.9)];
    return p90 < Math.max(p10, 0.004) * 2.5;
  };
  function noiseNote() {
    if (!C || C.noisyNote) return;
    C.noisyNote = true;
    note('There’s a lot of background noise here: I’m ignoring it. If I miss you, speak up, or move somewhere quieter.');
  }
  function frames(m, f) {
    if (!C || C.mic !== m || !f || !f.length) return;
    const rate = C.ac.sampleRate, ms = f.length / rate * 1000, now = performance.now();
    let sum = 0; for (let k = 0; k < f.length; k++) sum += f[k] * f[k];
    const rms = Math.sqrt(sum / f.length);
    m.level = rms;
    level(rms / 0.12);
    if (C.muted) { m.rec = null; m.run = 0; return; }
    const speaking = C.state === 'speaking';
    if (rms < m.floor) m.floor = m.floor * 0.8 + rms * 0.2;
    else if (!m.rec && !speaking) m.floor = Math.min(0.06, m.floor + (rms - m.floor) * 0.002);
    const warm = speaking && now < (C.leakUntil || 0);  // the first moments of a reply: Varys's own voice sets the leak
    const thr = speaking ? Math.min(0.25, Math.max(C.bargeLevel || 0.045, m.floor * 4, m.leak * 1.8)) : Math.max(0.02, m.floor * 3);
    const voiced = rms > thr && !warm;
    // the leak follows Varys's own voice (short peaks above it count as its syllables, not as you: 150 ms of them do)
    if (speaking && !m.rec) { if (warm) m.leak = Math.max(m.leak * 0.98, rms); else if (!voiced || m.run < 150) m.leak = Math.max(m.leak * 0.995, Math.min(rms, m.leak * 1.06 + 0.001)); }
    else if (!speaking) m.leak *= 0.9;
    if (!m.rec) {
      m.pre.push(f); m.preMs += ms;
      while (m.pre.length > 1 && m.preMs - m.pre[0].length / rate * 1000 >= 300) m.preMs -= m.pre.shift().length / rate * 1000;
      m.run = voiced ? m.run + ms : Math.max(0, m.run - ms * 2);
      if (speaking ? m.run >= C.barge : m.run >= 120) {
        if (speaking) bargeIn();
        m.rec = { parts: m.pre.slice(), ms: m.preMs, voiced: m.run, last: performance.now(), barge: speaking, rms: [], checked: 0 };
        m.pre = []; m.preMs = 0; m.run = 0;
        youLive(C.L.talking);
      }
      return;
    }
    const r = m.rec;
    r.parts.push(f); r.ms += ms; r.rms.push(rms);
    if (voiced) { r.voiced += ms; r.last = performance.now(); }
    const pause = C.pause * 1000 * (C.held ? 2.5 : 1);
    const noisy = () => {  // the room, not you: dropped, and its level is the new floor
      const a = r.rms.slice().sort((x, y) => x - y);
      m.floor = Math.min(0.06, Math.max(m.floor, a[Math.floor(a.length * 0.75)] || 0));
      m.rec = null; m.run = 0; C.noisy = (C.noisy || 0) + 1;
      youDrop(); noiseNote();
      if (r.barge) restoreCut();
    };
    if (r.ms - r.checked >= 1000 && r.ms >= 5000) {  // a long clip that never changes: the room
      r.checked = r.ms;
      if (steadyNoise(r.rms)) return noisy();
    }
    if (performance.now() - r.last >= pause || r.ms >= 30000) {
      m.rec = null;
      if (r.voiced >= 250 && !(r.ms >= 3000 && steadyNoise(r.rms))) clipDone(r.parts, rate, r.ms / 1000, r.barge);
      else if (r.voiced >= 250) noisy();
      else { youDrop(); if (r.barge) restoreCut(); }
    }
  }
  // the clip as a 16 kHz 16-bit WAV
  function toWav(parts, rate) {
    const n = parts.reduce((a, p) => a + p.length, 0), out = 16000, step = rate / out, len = Math.floor(n / step);
    const all = new Float32Array(n); let o = 0; for (const p of parts) { all.set(p, o); o += p.length; }
    const buf = new ArrayBuffer(44 + len * 2), dv = new DataView(buf);
    const str = (at, s) => { for (let k = 0; k < s.length; k++) dv.setUint8(at + k, s.charCodeAt(k)); };
    str(0, 'RIFF'); dv.setUint32(4, 36 + len * 2, true); str(8, 'WAVE'); str(12, 'fmt '); dv.setUint32(16, 16, true); dv.setUint16(20, 1, true);
    dv.setUint16(22, 1, true); dv.setUint32(24, out, true); dv.setUint32(28, out * 2, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true);
    str(36, 'data'); dv.setUint32(40, len * 2, true);
    for (let k = 0; k < len; k++) {
      const a = Math.floor(k * step), b = Math.min(n, Math.floor((k + 1) * step));
      let v = 0; for (let j = a; j < b; j++) v += all[j];
      v = Math.max(-1, Math.min(1, v / Math.max(1, b - a)));
      dv.setInt16(44 + k * 2, v < 0 ? v * 32768 : v * 32767, true);
    }
    return new Blob([buf], { type: 'audio/wav' });
  }
  function clipDone(parts, rate, secs, barge) {
    const wav = toWav(parts, rate), lang = C.lang === 'auto' ? 'auto' : C.lang.startsWith('ur') ? 'ur' : 'en';
    C.clips++; C.hearing++;
    if (C.state === 'listening') setState('listening', C.L.hearing);
    youLive(C.L.hearing);
    const mine = C.meB, mineT = C.meT;
    C.meB = null;  // this clip's bubble: its words go here when Groq has them
    const c = C;
    const asked = fetch('/api/call/hear?lang=' + lang, { method: 'POST', headers: { 'Content-Type': 'audio/wav', 'X-Varys-Token': GF.TOKEN }, body: wav })
      .then(r => r.json().catch(() => ({ ok: false, error: `the computer answered ${r.status}` })))
      .catch(() => ({ ok: false, error: 'couldn’t reach your computer' }));
    C.hearChain = C.hearChain.then(() => asked).then((j) => {  // in the order you said them
      if (C !== c) return;
      C.hearing--;
      if (!j.ok) {
        C.fallbacks++;
        if (j.code === 'cap') { earsToPhone(j.error); return; }  // Piper is free: the voice stays
        earsToPhone(`Groq couldn’t hear that (${j.error || 'no answer'}): say it again. The phone listens for the rest of the call.`);
        return;
      }
      C.heardN++;
      const text = String(j.text || '').trim();
      const live = [C.meB, C.meT];  // a newer clip's bubble, if you're already talking again
      C.meB = mine && mine.isConnected ? mine : null; C.meT = mineT;  // this clip's own bubble gets its words
      if (j.dropped || !text.replace(/[^\p{L}\p{N}]/gu, '')) {  // the room made into words, or nothing: not you (the computer says which)
        C.noiseDrops = (C.noiseDrops || 0) + (j.dropped ? 1 : 0);
        youDrop();
        if (j.dropped === 'noise' || j.dropped === 'loop' || j.dropped === 'prompt') noiseNote();
        if (C.state === 'listening') setState('listening', C.held ? C.L.held : C.L.sends(C.pause));
        if (barge) restoreCut();
      } else if (barge && echoOf(text)) {  // its own voice came back through the mic: never sent as yours
        C.echoes = (C.echoes || 0) + 1;
        C.bargeLevel = Math.min(0.12, (C.bargeLevel || 0.045) * 1.5);
        youDrop();
        note('That was my own voice coming back, not you: you’ll need to be a little louder to cut in.');
        restoreCut();
      } else heard(text, j.lang === 'ur' ? 'ur' : lang === 'ur' ? 'ur' : 'en');
      if (live[0] && live[0].isConnected) { C.meB = live[0]; C.meT = live[1]; }
    });
  }
  // most of what was heard is what Varys said in the last 15 s
  function echoOf(text) {
    const norm = (t) => t.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, ' ').split(/\s+/).filter(w => w.length > 1);
    const said = new Set(norm((C.recent || []).filter(r => Date.now() - r.at < 15000).map(r => r.text).join(' ')));
    const w = norm(text);
    return w.length >= 2 && said.size > 0 && w.filter(x => said.has(x)).length / w.length >= 0.7;
  }
  function heard(text, lang) {
    const words = text.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, '').trim();
    if (!words) { youDrop(); if (C.state === 'listening') setState('listening', C.held ? C.L.held : C.L.sends(C.pause)); return; }
    if (/^(wait|hold on|ruko|رکو)$/.test(words)) { C.held = true; youDrop(); if (C.state === 'listening') setState('listening', C.L.held); return; }
    if (/^(stop|bas|ruk jao|بس|رک جاؤ)$/.test(words)) { youDrop(); stopGodfather(); return; }
    sendText(text, lang);
  }
  // the phone's recogniser from now on (a failed ear, the week's cap, no mic of our own)
  function earsToPhone(why) {
    if (!C) return;
    micClose();
    C.eng.ears = 'phone';
    engChip();
    note(why);
    if (C.state === 'listening' || C.state === 'working') { const s = C.state; listen(); if (s === 'working') setState('working'); }
  }

  // ── the buttons, the screen, the end ──
  function toggleMute() {
    C.muted = !C.muted;
    C.el.mute.setAttribute('aria-pressed', String(C.muted));
    C.el.mute.lastChild.textContent = C.muted ? 'Unmute' : 'Mute';
    if (C.muted) { stopListening(); stopMeter(); micClose(); clearTimeout(C.timers.pause); setState('muted'); }
    else if (C.state !== 'speaking') listen();
  }
  function minimise() {
    if (!C) return;
    C.el.dlg.close();
    const back = h('button', { type: 'button', class: 'gc-mini', id: 'gc-mini', onclick: () => { back.remove(); C && C.el.dlg.showModal(); } }, 'On a call · Back to it');
    document.body.append(back);
    C.el.mini = back;
    if (C.onType) C.onType();  // #215: "Type" opens the chat, where you can type while the call goes on
  }
  async function wake() {
    try { if (navigator.wakeLock) C.lock = await navigator.wakeLock.request('screen'); } catch (e) { /* the screen may sleep: say so? it's fine */ }
  }
  function onVisible() {
    if (!C || document.hidden) return;
    wake();
    if (C.ac && C.ac.state === 'suspended') C.ac.resume().catch(() => {});
    if (C.state === 'listening' && !C.rec && !C.mic) listen();
  }
  function end() {
    if (!C) return;
    const c = C;
    stopListening(); stopMeter(); micClose(); stopAudio();
    try { if (c.awake) c.awake.stop(); } catch (e) { /* */ }
    c.prepId++;
    for (const t of Object.values(c.timers)) { clearTimeout(t); clearInterval(t); }
    window.speechSynthesis && speechSynthesis.cancel();
    try { if (c.es) c.es.close(); } catch (e) { /* */ }
    try { if (c.lock) c.lock.release(); } catch (e) { /* */ }
    try { if (c.ac) c.ac.close(); } catch (e) { /* */ }
    removeEventListener('gf-line', onLine);
    removeEventListener('gf-live', onLive);
    removeEventListener('gf-tool', onTool);
    document.removeEventListener('visibilitychange', onVisible);
    if (c.el.mini) c.el.mini.remove();
    c.el.dlg.close(); c.el.dlg.remove();
    delete document.documentElement.dataset.call;
    C = null;
    if (c.onEnd) c.onEnd();
  }

  // ── a plain recording of this device's mic: {stop() → a WAV, cancel(), voiced() ms}; onblock(ms, loud) for each block (#36) ──
  async function record(onblock) {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
    let ac;
    try { ac = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { stream.getTracks().forEach(t => t.stop()); throw e; }
    if (ac.state === 'suspended') ac.resume().catch(() => {});
    const parts = [], rate = ac.sampleRate, src = ac.createMediaStreamSource(stream), node = ac.createScriptProcessor(2048, 1, 1), sink = ac.createGain();
    let open = true, voiced = 0;
    sink.gain.value = 0; sink.connect(ac.destination);
    const shut = () => {
      if (!open) return; open = false;
      try { node.disconnect(); src.disconnect(); sink.disconnect(); } catch (e) { /* */ }
      stream.getTracks().forEach(t => t.stop());
      ac.close().catch(() => {});
    };
    node.onaudioprocess = (e) => {
      if (!open) return;
      const f = new Float32Array(e.inputBuffer.getChannelData(0)), t = f.length / rate * 1000;
      let sum = 0; for (let k = 0; k < f.length; k++) sum += f[k] * f[k];
      const loud = Math.sqrt(sum / f.length) > 0.02;
      parts.push(f); if (loud) voiced += t;
      if (onblock) onblock(t, loud);
    };
    src.connect(node); node.connect(sink);
    return { stop: () => { shut(); return toWav(parts, rate); }, cancel: shut, voiced: () => voiced };
  }

  // ── dictation into a box (the desk's mic button; #307): Groq hears it when its key is in, else the browser's speech ──
  // One click starts, another (or a pause after you spoke, 1.5 s) ends; the words go after what is in the box.
  let D = null;
  async function dictate(input, btn, o) {
    o = o || {};
    if (D) { D.end(); return; }
    const store = (() => { try { return localStorage.getItem('gf-call-lang'); } catch (e) { return null; } })();
    let lang = o.lang || (store && /^"?(en-US|ur-PK|auto)"?$/.test(store) ? store.replace(/"/g, '') : 'en-US');
    let eng = 'phone';
    try { eng = engines(await (await fetch('/api/call/status', { cache: 'no-store' })).json()).ears; } catch (e) { /* the browser's speech */ }
    const before = () => (input.value && !/\s$/.test(input.value) ? input.value + ' ' : input.value);
    const base = before();
    const press = (on) => { if (btn) btn.setAttribute('aria-pressed', String(on)); };
    const fin = (msg) => { D = null; press(false); input.focus(); if (msg) GF.toast(msg, true); };
    if (eng !== 'groq') {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) { GF.toast('This browser can’t take speech: add a Groq key (Settings › Phone › Calls) or type', true); return; }
      const rec = new SR();
      rec.lang = lang === 'auto' ? 'en-US' : lang; rec.interimResults = true; rec.continuous = false;
      rec.onresult = (e) => { input.value = base + [...e.results].map(r => r[0].transcript).join(' ').trim(); input.dispatchEvent(new Event('input')); };
      rec.onend = () => fin();
      rec.onerror = (e) => { if (e.error === 'not-allowed' || e.error === 'service-not-allowed') GF.toast('The mic is blocked for this page: allow it in the browser’s address bar', true); };
      D = { end: () => { try { rec.stop(); } catch (e) { /* */ } } };
      press(true);
      try { rec.start(); } catch (e) { fin(); }
      return;
    }
    let rec, quiet = 0, ended = false, ms = 0;
    const finish = async () => {
      if (ended) return; ended = true;
      const wav = rec.stop();
      if (rec.voiced() < 250) { fin(); return; }
      input.placeholder = 'Hearing you…';
      let j; try { j = await (await fetch('/api/call/hear?lang=' + (lang === 'auto' ? 'auto' : lang.startsWith('ur') ? 'ur' : 'en'),
        { method: 'POST', headers: { 'Content-Type': 'audio/wav', 'X-Varys-Token': GF.TOKEN }, body: wav })).json(); }
      catch (e) { j = { ok: false, error: 'couldn’t reach this computer' }; }
      input.placeholder = o.placeholder || input.placeholder;
      if (j.ok && j.text) { input.value = base + j.text; input.dispatchEvent(new Event('input')); fin(); }
      else fin(j.ok ? '' : `Groq couldn’t hear that (${j.error || 'no answer'})`);
    };
    D = { end: () => { if (rec) finish(); } };
    try {
      rec = await record((t, loud) => {
        ms += t;
        if (loud) quiet = 0; else if (rec && rec.voiced() >= 250) quiet += t;
        if (rec && (quiet >= (o.pause || 1500) || ms >= 50000)) finish();
      });
    } catch (e) { fin(e && e.name === 'NotAllowedError' ? 'The mic is blocked for this page: allow it in the browser’s address bar' : 'No mic to listen with'); return; }
    press(true);
  }

  window.GFCall = { dictate, record, start, end, active: () => !!C, speakable, sentences: (t) => sentences(t),
    debug: () => C && { state: C.state, finals: C.finals, queue: C.queue.map(q => q.text), now: C.speakingNow, sent: C.sent, cues: C.cues || 0, barged: C.barged || 0,
      held: C.held, muted: C.muted, lang: C.lang, voice: C.voice ? C.voice.name : null, lock: !!C.lock,
      ears: C.eng.ears, voices: { ...C.eng.voice }, mic: !!(C.mic && !C.mic.pending), recording: !!(C.mic && C.mic.rec), level: C.mic ? C.mic.level : 0,
      clips: C.clips, heard: C.heardN, hearing: C.hearing, fallbacks: C.fallbacks, firstSound: C.firstSound, playing: C.sources.length, echoes: C.echoes || 0, said: [...(C.said || [])],
      leads: C.leads.map(l => ({ ...l })), leadMs: C.leadMs, warmed: !!C.warmed, silent: C.silent || 0, awake: !!C.awake, ac: C.ac ? C.ac.state : null,
      preparing: C.preparing, noisy: C.noisy || 0, noiseDrops: C.noiseDrops || 0, restored: C.restored || 0, floor: C.mic ? C.mic.floor : 0, leak: C.mic ? C.mic.leak : 0,
      note: C.el.note.hidden ? '' : C.el.note.textContent } };
})();
