// godfather-common.js — what both dashboard views share: DOM and time helpers, the action buttons,
// a small Markdown renderer for plans and replies, and the chat with Varys. Served at /common.js.
(function () {
  const TOKEN = (document.querySelector('meta[name=gf-token]') || {}).content || '';

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'style') el.style.cssText = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  function ago(ts) {
    if (!ts) return '–';
    const d = Date.now() / 1000 - ts;
    if (d < 90) return Math.max(0, Math.round(d)) + 's';
    if (d < 5400) return Math.round(d / 60) + 'm';
    if (d < 172800) return (d / 3600).toFixed(1) + 'h';
    return Math.round(d / 86400) + 'd';
  }
  function until(iso) {
    if (!iso) return '';
    const d = (Date.parse(iso) - Date.now()) / 1000;
    if (!isFinite(d)) return '';
    if (d < 3600) return Math.max(0, Math.round(d / 60)) + 'm';
    if (d < 172800) return (d / 3600).toFixed(1) + 'h';
    return Math.round(d / 86400) + 'd';
  }
  const clock = (ts) => new Date(ts * 1000).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' });
  function toast(msg, bad) {
    // a modal dialog (Settings) hides the page's own toast: one with a toast of its own shows it there
    const t = document.querySelector('dialog[open] .gf-toast') || document.getElementById('toast');
    if (!t) return;
    t.textContent = msg; t.classList.toggle('err', !!bad); t.classList.add('show');
    clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('show'), 3500);
  }

  async function post(path, body) {
    const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Varys-Token': TOKEN },
      body: JSON.stringify(body) });
    let j = {};
    try { j = await r.json(); } catch (e) { /* empty */ }
    return { ok: r.ok, ...j };
  }

  // A button on a task: the same q command Varys would run. Text actions ask for the words first.
  async function act(action, id, needsText, prompt, preset) {
    let text = '';
    if (needsText) {
      text = window.prompt(prompt || 'A few words:', preset || '');
      if (!text) return false;
    }
    try {
      const j = await post('/api/act', { action, id, text });
      toast(j.out || j.error || (j.ok ? 'Done' : 'That did not work'), !j.ok);
      return j.ok;
    } catch (e) { toast('Could not reach the PC', true); return false; }
  }

  // ── links (#43) ─────────────────────────────────────────────────────────────────────────────
  // Every http(s) address becomes a link that opens in a new tab, labelled short where it sits: the page's
  // title when the queue knows it (the chat APIs send a url → {title, label, kind, source} map), else its kind
  // ("PR #47", "Google Doc", "Artifact"). Only http(s) ever links; links are built as elements, never pasted
  // HTML. The same address rules as opq.urls_in, so the server's titles match.
  const URL_RE = /https?:\/\/[^\s)\]>"'`<]+/g;
  const TRAIL = '.,;:!?*_\'"”’)]}>';
  function trimUrl(u) { while (u && TRAIL.includes(u[u.length - 1])) u = u.slice(0, -1); return u; }
  function linkKind(u) {
    const l = u.toLowerCase();
    if (/^https:\/\/claude\.ai\/(code\/)?artifact\/[\w-]+/.test(u)) return 'artifact';
    if (/github\.com\/[^/]+\/[^/]+\/pull\/\d+/.test(l)) return 'pr';
    if (/github\.com\/[^/]+\/[^/]+\/issues\/\d+/.test(l)) return 'issue';
    if (/(docs|drive|slides)\.google\.com\/|\.google\.com\/(spread|forms)/.test(l)) return 'google';
    if (/\.(mp4|webm|mov|m4v)(\?|#|$)/.test(l) || /(youtube\.com\/watch|youtu\.be\/|loom\.com\/share|vimeo\.com\/\d)/.test(l)) return 'video';
    return 'link';
  }
  function linkLabel(u) {
    const k = linkKind(u);
    if (k === 'artifact') return 'Artifact';
    if (k === 'video') return 'Video';
    if (k === 'google') return /\/document/.test(u) ? 'Google Doc' : /\/spread/.test(u) ? 'Google Sheet' : /\/presentation/.test(u) ? 'Google Slides' : /\/forms/.test(u) ? 'Google Form' : 'Drive file';
    const m = /github\.com\/[^/]+\/[^/]+\/(pull|issues)\/(\d+)/.exec(u);
    if (m) return (m[1] === 'pull' ? 'PR #' : 'Issue #') + m[2];
    if (/docs\.google\.com|notion\.so/.test(u)) return /notion/.test(u) ? 'Notion' : 'Google Doc';
    const host = /^https?:\/\/(?:www\.)?([^/:?#]+)/.exec(u);
    return host ? host[1] : 'Link';
  }
  const linkInfo = (u, links) => ({ kind: linkKind(u), label: linkLabel(u), ...((links || {})[u] || {}) });
  const safeHref = (u) => /^https?:\/\//i.test(u) ? u : null;
  function linkEl(u, links, text, onOpen) {
    const href = safeHref(u);
    if (!href) return document.createTextNode(text || u);
    const i = linkInfo(u, links);
    return h('a', { class: 'gf-link', href, target: '_blank', rel: 'noopener noreferrer', title: u, onclick: onOpen || null }, text || i.title || i.label);
  }
  // Bare addresses only, no Markdown: your own messages, a brief, a timer row (their _ and * are not formatting).
  function linkify(s, links, onOpen) {
    s = String(s == null ? '' : s);
    const out = []; let i = 0, m;
    URL_RE.lastIndex = 0;
    while ((m = URL_RE.exec(s))) {
      const u = trimUrl(m[0]);
      if (!u) continue;
      out.push(s.slice(i, m.index), linkEl(u, links, null, onOpen));
      i = m.index + u.length; URL_RE.lastIndex = i;
    }
    out.push(s.slice(i));
    return out;
  }
  // The links of a message worth a card: pages, PRs, Google files, videos.
  const CARD_KINDS = new Set(['artifact', 'pr', 'google', 'video']);
  const KIND_NAME = { artifact: 'Artifact', pr: 'GitHub', issue: 'GitHub', google: 'Google', video: 'Video', link: 'Link' };
  const KIND_ICON = { artifact: '◧', pr: 'PR', issue: '#', google: 'G', video: '▶', link: '↗' };
  function urlsIn(text) {
    const out = []; let m; URL_RE.lastIndex = 0;
    while ((m = URL_RE.exec(String(text || '')))) { const u = trimUrl(m[0]); if (u && !out.includes(u)) out.push(u); }
    // [text](url) links too: the URL_RE above stops at ")", which is right for those
    return out;
  }
  function linkCard(u, links, opts = {}) {
    const i = linkInfo(u, links);
    return h('a', { class: 'lcard' + (opts.compact ? ' compact' : ''), href: safeHref(u), target: '_blank', rel: 'noopener noreferrer', title: u,
      onclick: opts.onOpen || null },
      h('span', { class: 'ic ' + i.kind, 'aria-hidden': 'true' }, KIND_ICON[i.kind] || '↗'),
      h('span', { class: 'ti' }, i.title || i.label),
      opts.compact ? null : h('span', { class: 'go', 'aria-hidden': 'true' }, '↗'),
      opts.compact ? null : h('span', { class: 'su' }, [KIND_NAME[i.kind] || 'Link', i.title && i.label !== i.title && i.label !== KIND_NAME[i.kind] ? i.label : null,
        i.source || (i.kind === 'artifact' && !i.title ? 'claude.ai' : null)].filter(Boolean).join(' · ')));
  }
  // Up to three cards under a message, then "+n more links".
  function linkCards(urls, links, opts = {}) {
    const worth = urls.filter(u => CARD_KINDS.has(linkKind(u)) && safeHref(u));
    if (!worth.length) return null;
    const max = opts.max || 3, shown = worth.slice(0, max), rest = worth.length - shown.length;
    return h('div', { class: 'lcards' }, shown.map(u => linkCard(u, links, opts)),
      rest > 0 ? h('span', { class: 'lmore' }, `+${rest} more link${rest === 1 ? '' : 's'}`) : null);
  }
  const LINK_CSS = `
a.gf-link { color: var(--accent, var(--c-you, #2f5bd3)); text-decoration: underline; text-decoration-color: color-mix(in srgb, currentColor 45%, transparent);
  text-underline-offset: 2px; overflow-wrap: anywhere; }
a.gf-link::after { content: "\\2197"; font-size: .8em; margin-left: 2px; display: inline-block; text-decoration: none; }
.lcards { display: flex; flex-direction: column; gap: 6px; margin-top: 8px; align-items: flex-start; }
.lcard { display: grid; grid-template-columns: 30px minmax(0, 1fr) auto; gap: 1px 10px; align-items: center; border: 1px solid var(--line);
  border-radius: 10px; padding: 7px 10px; background: var(--panel, var(--bg)); text-decoration: none; color: var(--ink); width: min(440px, 100%); min-width: 0; }
.lcard:hover { border-color: color-mix(in srgb, var(--accent, var(--ink)) 50%, var(--line)); }
.lcard .ic { width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; font: 700 11px/1 system-ui, sans-serif; grid-row: span 2;
  background: color-mix(in srgb, var(--accent, #2f5bd3) 14%, transparent); color: var(--accent, #2f5bd3); }
.lcard .ic.pr, .lcard .ic.issue { background: color-mix(in srgb, var(--ok, #1f8a4c) 15%, transparent); color: var(--ok, #1f8a4c); }
.lcard .ic.google { background: color-mix(in srgb, var(--warn, #b7791f) 17%, transparent); color: var(--warn, #b7791f); }
.lcard .ic.video { background: color-mix(in srgb, var(--bad, #c0392b) 13%, transparent); color: var(--bad, #c0392b); }
.lcard .ti { font-weight: 600; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.lcard .su { font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.lcard .go { grid-row: span 2; color: var(--accent, var(--ink)); font-size: 13px; }
.lcard.compact { display: inline-flex; width: auto; max-width: 100%; gap: 5px; padding: 1px 7px 1px 3px; border-radius: 7px; }
.lcard.compact .ic { width: 18px; height: 18px; border-radius: 5px; font-size: 9px; grid-row: auto; }
.lcard.compact .ti { font-size: 12px; font-weight: 500; color: var(--accent, var(--ink)); }
.lcards.row { flex-direction: row; flex-wrap: wrap; margin-top: 5px; align-items: center; }
.lmore { font-size: 12px; color: var(--muted); }
`;
  const linkCss = () => { if (!document.getElementById('gf-link-css')) document.head.prepend(h('style', { id: 'gf-link-css' }, LINK_CSS)); };

  // Inline Markdown: **bold**, *italic* / _italic_, `code`, [text](https://link), and bare https:// addresses
  // (#43). Text stays text (built with DOM nodes, never innerHTML), so nothing in a message can inject markup.
  function inline(s, links) {
    const out = []; const re = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^)\s]+\)|https?:\/\/[^\s)\]>"'`<]+|(?<![\w*])\*(?!\s)[^*\n]+?\*(?![\w*])|(?<!\w)_(?!\s)[^_\n]+?_(?!\w))/g;
    let i = 0, m;
    while ((m = re.exec(s))) {
      out.push(s.slice(i, m.index));
      let t = m[0];
      if (t.startsWith('**')) out.push(h('b', {}, inline(t.slice(2, -2), links)));
      else if (t.startsWith('`')) out.push(h('code', {}, t.slice(1, -1)));
      else if (t.startsWith('[')) { const k = t.indexOf(']('); out.push(linkEl(t.slice(k + 2, -1), links, t.slice(1, k))); }
      else if (/^https?:/.test(t)) { t = trimUrl(t); out.push(linkEl(t, links)); re.lastIndex = m.index + t.length; }
      else out.push(h('i', {}, t.slice(1, -1)));
      i = m.index + t.length;
    }
    out.push(s.slice(i));
    return out;
  }
  // Block Markdown, close to what the terminal shows: headings, numbered and nested lists, tables,
  // quotes, rules, code fences, paragraphs. `links` titles the addresses in it (#43).
  function mdLite(text, links) {
    linkCss();
    const il = (s) => inline(s, links);
    const root = h('div', { class: 'md' });
    const lines = String(text || '').split('\n');
    let pre = null, stack = [];  // stack of open lists: {el, indent, ordered}
    const closeLists = () => { stack = []; };
    const cells = (l) => l.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
    for (let n = 0; n < lines.length; n++) {
      const line = lines[n];
      if (line.trim().startsWith('```')) {
        if (pre) pre = null; else { pre = h('pre', {}); root.append(pre); }
        closeLists(); continue;
      }
      if (pre) { pre.append(line + '\n'); continue; }
      // table: a | row followed by a |---| row
      if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?\s*:?-{2,}/.test(lines[n + 1] || '')) {
        closeLists();
        const table = h('table', {}, h('thead', {}, h('tr', {}, cells(line).map(c => h('th', {}, il(c))))));
        const body = h('tbody'); table.append(body); n += 1;
        while (n + 1 < lines.length && /^\s*\|.*\|\s*$/.test(lines[n + 1])) { n += 1; body.append(h('tr', {}, cells(lines[n]).map(c => h('td', {}, il(c))))); }
        root.append(h('div', { class: 'tbl' }, table)); continue;
      }
      const lm = line.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)/);
      if (lm) {
        const indent = lm[1].replace(/\t/g, '    ').length, ordered = /\d/.test(lm[2]);
        while (stack.length && indent < stack[stack.length - 1].indent) stack.pop();
        let top = stack[stack.length - 1];
        if (!top || indent > top.indent || top.ordered !== ordered) {
          if (top && indent === top.indent) stack.pop();
          const el = ordered ? h('ol', { start: parseInt(lm[2], 10) }) : h('ul');
          const parent = stack[stack.length - 1];
          if (parent && parent.el.lastElementChild) parent.el.lastElementChild.append(el); else root.append(el);
          top = { el, indent, ordered }; stack.push(top);
        }
        top.el.append(h('li', {}, il(lm[3]))); continue;
      }
      // an indented line under a list item continues that item
      if (stack.length && /^\s{2,}\S/.test(line) && stack[stack.length - 1].el.lastElementChild) {
        stack[stack.length - 1].el.lastElementChild.append(' ', ...il(line.trim())); continue;
      }
      closeLists();
      const hm = line.match(/^(#{1,4})\s+(.*)/), qm = line.match(/^\s*>\s?(.*)/);
      if (hm) root.append(h('h' + Math.min(6, hm[1].length + 2), {}, il(hm[2])));
      else if (qm) {
        const last = root.lastElementChild;
        if (last && last.tagName === 'BLOCKQUOTE') last.append(h('p', {}, il(qm[1]))); else root.append(h('blockquote', {}, h('p', {}, il(qm[1]))));
      }
      else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) root.append(h('hr'));
      else if (line.trim()) root.append(h('p', {}, il(line)));
    }
    return root;
  }

  // ── chat ────────────────────────────────────────────────────────────────────────────────────
  // mountChat({log, form, input, state}): reads GET /api/chat every 2.5 s, sends with POST /api/chat.
  // Lines: you (typed anywhere: desk, phone, here), godfather, queue (the timer's pokes), tool.
  // A run of tool calls in the words the terminal uses: "Ran 2 shell commands, read 1 file".
  const STEP = {
    Bash: ['ran', 'shell command'], BashOutput: ['checked', 'shell command'], Read: ['read', 'file'],
    Edit: ['edited', 'file'], MultiEdit: ['edited', 'file'], Write: ['wrote', 'file'], NotebookEdit: ['edited', 'notebook'],
    Grep: ['searched for', 'pattern'], Glob: ['searched for', 'pattern'], WebFetch: ['fetched', 'page'],
    WebSearch: ['searched the web', null], Agent: ['ran', 'agent'], Task: ['ran', 'agent'],
  };
  function stepsText(names) {
    const counts = new Map();
    for (const name of names) {
      const [verb, noun] = STEP[name] || ['used', name.replace(/^mcp__.*?__/, '').replace(/_/g, ' ')];
      const k = verb + '|' + noun, c = counts.get(k);
      if (c) c.n += 1; else counts.set(k, { verb, noun, n: 1, known: !!STEP[name] });
    }
    const s = [...counts.values()].map(({ verb, noun, n, known }) =>
      !noun ? verb : known ? `${verb} ${n} ${noun}${n === 1 ? '' : 's'}` : `${verb} ${noun}${n > 1 ? ` (${n}×)` : ''}`).join(', ');
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  // The conversation as turns: what you said; what Varys did and said back; what the timer
  // poked it with. A timer poke answered in a line or two is background: consecutive identical ones
  // (the same reminder all night) fold into one row with a count and the latest answer.
  const pokeText = (t) => t.replace(/^\[queue\]\s*/, '');
  const isShort = (t) => t.length <= 280 && !/\n\s*\n|\n\s*([-*+]|\d+[.)])\s/.test(t);
  const toolName = (t) => t.split(':')[0];
  // What the back office did (#62) comes as its own rows, by time: they wait for the end of the turn they fall in
  // and fold into one quiet "Back office" row between turns, never into the conversation itself.
  // #80: the slash commands' Dashboard rows come in the same way, each where it happened.
  function withOffice(lines, office, dash) {
    if ((!office || !office.length) && (!dash || !dash.length)) return lines;
    const first = lines.length ? lines[0].at : '';
    const rows = (office || []).filter(o => !first || o.at >= first).map(o => ({ ...o, role: 'office' }))
      .concat((dash || []).filter(d => !first || d.at >= first || d.running).map(d => ({ id: d.id, at: d.at, row: d, role: 'dash' })))
      .sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : 0));
    const out = []; let k = 0;
    for (const l of lines) {
      while (k < rows.length && l.at && rows[k].at < l.at) out.push(rows[k++]);
      out.push(l);
    }
    return out.concat(rows.slice(k));
  }
  function turns(lines, fold = true, office = null, dash = null) {
    const out = []; let cur = null, quiet = [];
    const flush = () => {
      if (!quiet.length) return;
      const prev = out[out.length - 1];
      if (prev && prev.kind === 'office') prev.rows.push(...quiet);
      else out.push({ kind: 'office', id: quiet[0].id, at: quiet[0].at, rows: quiet });
      quiet = [];
    };
    for (const l of withOffice(lines, office, dash)) {
      if (l.role === 'office') { quiet.push(l); continue; }
      if (l.role === 'session' || l.role === 'brief' || l.role === 'you' || l.role === 'queue' || l.role === 'command' || l.role === 'dash') flush();
      if (l.role === 'dash') { out.push({ kind: 'dash', id: l.id, at: l.at, row: l.row }); cur = null; continue; }  // #80
      if (l.role === 'session' || l.role === 'brief') { out.push({ ...l, kind: l.role }); cur = null; continue; }
      // #80: a command Claude Code ran itself; what follows (a skill's answer) is a turn of its own
      if (l.role === 'command') { out.push({ kind: 'command', id: l.id, at: l.at, name: l.text, args: l.args, result: l.result, local: !!l.local }); cur = null; continue; }
      if (l.role === 'you') { out.push({ kind: 'you', id: l.id, at: l.at, text: l.text, mid: !!l.mid_turn }); cur = null; continue; }
      if (l.role === 'queue') { cur = { kind: 'timer', id: l.id, at: l.at, poke: pokeText(l.text), items: [] }; out.push(cur); continue; }
      if (!cur) { cur = { kind: 'gf', id: l.id, at: l.at, items: [], who: l.who }; out.push(cur); }
      if (!cur.who && l.who) cur.who = l.who;
      const last = cur.items[cur.items.length - 1];
      if (l.role === 'tool') {
        if (last && last.type === 'steps') { last.names.push(toolName(l.text)); last.details.push(l.text); }
        else cur.items.push({ type: 'steps', names: [toolName(l.text)], details: [l.text] });
      } else cur.items.push({ type: 'text', text: l.text, at: l.at, id: l.id });
    }
    flush();
    const blocks = [];
    for (const t of out) {
      const texts = t.kind === 'timer' ? t.items.filter(i => i.type === 'text') : [];
      if (fold && t.kind === 'timer' && texts.length <= 1 && (!texts.length || isShort(texts[0].text))) {
        const row = { at: (texts[0] || t).at, reply: texts.length ? texts[0].text : '', id: texts.length ? texts[0].id : t.id,
          steps: t.items.filter(i => i.type === 'steps').flatMap(i => i.details) };
        const prev = blocks[blocks.length - 1];
        if (prev && prev.kind === 'fold' && prev.poke === t.poke) prev.rows.push(row);
        else blocks.push({ kind: 'fold', id: t.id, at: t.at, poke: t.poke, who: t.who, rows: [row] });
      } else blocks.push(t);
    }
    return blocks;
  }
  // "2 Slack checks, 1 review": what a Back office row handled (#62)
  const OFFICE_WORDS = { 'slack-watch': ['Slack check', 'Slack checks'], review: ['review', 'reviews'],
    schedule: ['scheduled check', 'scheduled checks'], miss: ['miss looked into', 'misses looked into'] };
  function officeCounts(rows) {
    const n = new Map();
    for (const r of rows) { const w = OFFICE_WORDS[r.what] || ['other item', 'other items']; n.set(w, (n.get(w) || 0) + 1); }
    return [...n].map(([w, c]) => `${c} ${c === 1 ? w[0] : w[1]}`).join(', ');
  }
  // #201: a time and a day are worked out once each (the chat asks for every message's on each redraw, and the
  // browser's date formatting is slow); the days afresh once the date changes ("Today" becomes "Yesterday")
  const hmSeen = new Map(), daySeen = new Map();
  let dayOn = '';
  const hm = (iso) => {
    if (!iso) return '';
    let t = hmSeen.get(iso);
    if (t === undefined) {
      if (hmSeen.size > 5000) hmSeen.clear();
      hmSeen.set(iso, t = new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }));
    }
    return t;
  };
  function dayOf(iso) {
    const now = new Date().toDateString();
    if (now !== dayOn || daySeen.size > 5000) { dayOn = now; daySeen.clear(); }
    let r = daySeen.get(iso);
    if (r !== undefined) return r;
    const d = new Date(iso || NaN);
    if (isNaN(d)) r = null;
    else {
      const today = new Date(), yest = new Date(); yest.setDate(today.getDate() - 1);
      const key = d.toDateString();
      r = { key, label: key === today.toDateString() ? 'Today' : key === yest.toDateString() ? 'Yesterday'
        : d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' }) };
    }
    daySeen.set(iso, r);
    return r;
  }

  // "3:22 PM–10:09 AM", with the first day named when the run crosses midnight
  function span(a, b) {
    const da = dayOf(a), db = dayOf(b);
    return `${da && db && da.key !== db.key ? da.label + ' ' : ''}${hm(a)}–${hm(b)}`;
  }

  // ── a reply (#297) ──────────────────────────────────────────────────────────────────────────
  // Any
  // message in a chat can be answered: swipe it right (a phone), tap it then ↩ Reply (a phone), its ↩ Reply on hover (the
  // desk), or Alt+↑ in the box (each press one message further back, Alt+↓ forward, Esc drops it). What it answers sits
  // above the box; sent, the PC writes it as one header line before the words (opq_chat.reply_header), so Varys reads
  // what is being answered and the conversation keeps it. splitReply reads it back into a quote above the words; the
  // pattern is opq_chat's REPLY_RE.
  const REPLY_WHEN = '(?:[A-Z][a-z]{2} \\d{1,2} [A-Z][a-z]{2} )?\\d{1,2}:\\d{2}';
  const REPLY_RE = new RegExp('^\\[replying to ([^\\n":\\[\\]]+?)(?: (' + REPLY_WHEN + '))?: "([^\\n]*)"\\]\\n');
  const REPLY_RE1 = new RegExp('^\\[replying to ([^\\n":\\[\\]]+?)(?: (' + REPLY_WHEN + '))?: "([^\\n]*?)"\\](?:\\s+|$)');
  function splitReply(text) {
    const s = String(text == null ? '' : text), m = REPLY_RE.exec(s) || REPLY_RE1.exec(s);
    return m ? { quote: { who: m[1], when: m[2] || '', text: m[3] }, text: s.slice(m[0].length) } : { quote: null, text: s };
  }
  const SWIPE_AT = 56;  // px a message is pulled right to answer it
  const REPLY_KEYS = 'Alt+↑ ↓ picks another · Esc cancels';
  // who said it, as the chat names them, and their colour: from the header's words, or from a message's role
  const QUOTE_WHO = { 'my message': ['You', 'you'], 'the queue': ['Queue', 'timer'], 'the back office': ['Back office', 'step'],
    'the worker': ['Worker', 'gf'], 'the planner': ['Planner', 'gf'], "the task's brief": ['Brief', 'timer'], 'the bot': ['Slack bot', 'timer'] };
  const ROLE_SHOW = { you: ['You', 'you'], queue: ['Queue', 'timer'], office: ['Back office', 'step'], worker: ['Worker', 'gf'],
    planner: ['Planner', 'gf'], brief: ['Brief', 'timer'] };
  const TAG_RE = /^\s*\[(?:queue|voice(?: [a-z]{2})?)\]\s*/;
  // a message's own words, on one line: no header of its own reply, no [queue]/[voice] tag; raw: as the PC's header quotes
  // them (to find the message a quote came from), else with the Markdown marks out (to show it)
  function quoteText(t, raw) {
    let s = splitReply(t).text.replace(TAG_RE, '');
    if (!raw) {
      s = s.replace(/```[\s\S]*?```/g, ' ').replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '$1').replace(/^[ \t]{0,3}#{1,6}[ \t]+/gm, '')
        .replace(/^[ \t]*>[ \t]?/gm, '').replace(/\*\*|`/g, '').replace(IMG_MARK, '[picture]');
    }
    return s.replace(/\s+/g, ' ').trim();
  }
  // "13:52" (the header's) as the chat writes times; a day-and-time stays as it is
  function headerTime(when) {
    const m = /^(\d{1,2}):(\d{2})$/.exec(when || '');
    if (!m) return when || '';
    const d = new Date(); d.setHours(+m[1], +m[2], 0, 0);
    return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  }
  // the quote above a message's words; go (optional) shows the message it answers
  function quoteEl(q, go) {
    return h(go ? 'button' : 'div', { type: go ? 'button' : null, class: 'cl-q ' + (q.cls || 'gf'), onclick: go || null,
      title: go ? 'Show the message this answers' : null, 'aria-label': go ? `Replying to ${q.name}: ${q.text}. Show it` : null },
      h('b', {}, q.name, q.when ? h('time', {}, q.when) : null), h('span', {}, q.text));
  }
  const headerQuote = (q) => { const [name, cls] = QUOTE_WHO[q.who] || [q.who, 'gf']; return { name, cls, when: headerTime(q.when), text: q.text }; };
  const metaQuote = (m) => ({ name: m.show[0], cls: m.show[1], when: hm(m.at), text: quoteText(m.text) });
  const replyWire = (m) => m ? { role: m.role, at: m.at, text: m.text, ...(m.who ? { who: m.who } : {}) } : null;
  // The bar above a box while a reply is being written: who and when, two lines of it, × (or Esc) to drop it.
  function replyBar(form, input, o = {}) {
    if (!document.getElementById('gf-chat-css')) document.head.prepend(h('style', { id: 'gf-chat-css' }, CHAT_CSS));
    const who = h('b'), when = h('time'), txt = h('span', { class: 'rq-t' });
    const quote = h('div', { class: 'rq' }, h('div', { class: 'rq-hd' }, h('span', {}, 'Replying to'), who, when,
      h('span', { class: 'rq-keys' }, REPLY_KEYS)), txt);
    const x = h('button', { type: 'button', class: 'rq-x', 'aria-label': 'Cancel the reply', title: 'Cancel the reply (Esc)' }, '×');
    const bar = h('div', { class: 'cl-replybar', hidden: true, role: 'group', 'aria-label': 'The message you are replying to' }, quote, x);
    let cur = null;
    function set(meta, focus = true) {
      cur = meta || null;
      bar.hidden = !cur;
      if (cur) {
        const q = metaQuote(cur);
        who.textContent = q.name; when.textContent = q.when; txt.textContent = q.text; quote.className = 'rq ' + q.cls;
        if (focus) { input.focus(); if (input.setSelectionRange) input.setSelectionRange(input.value.length, input.value.length); }
      }
      if (o.onChange) o.onChange(cur);
    }
    x.addEventListener('click', () => { set(null); input.focus(); });
    input.addEventListener('keydown', (e) => {  // before the dialog's own Esc (it would close the chat)
      if (e.key === 'Escape' && cur && !e.isComposing) { e.preventDefault(); e.stopPropagation(); set(null); }
    });
    if (o.before && o.before.parentNode === form) form.insertBefore(bar, o.before); else form.prepend(bar);
    return { set, get: () => cur, el: bar };
  }

  const CHAT_CSS = `
:root { --c-gf: #1d7a61; --c-you: #2f5bd3; --c-timer: #a2650f; --c-step: #6c717c; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --c-gf: #5fcca8; --c-you: #8eaeff; --c-timer: #e8b65a; --c-step: #9ba1ab; } }
:root[data-theme="dark"] { --c-gf: #5fcca8; --c-you: #8eaeff; --c-timer: #e8b65a; --c-step: #9ba1ab; }
.chatv { display: flex; flex-direction: column; gap: 18px; padding: 10px 18px 18px; font-size: 14.5px; line-height: 1.6; overflow-wrap: break-word; }
.chatv > * { flex: none; min-width: 0; }
/* #418: "new messages", at the bottom of the log while you read further up; it takes no room (the wrap is 0 high and cancels the gap) */
.cl-pillwrap { position: sticky; bottom: 0; height: 0; margin-top: -18px; z-index: 3; pointer-events: none; }
.cl-pill { position: absolute; left: 50%; bottom: 14px; transform: translateX(-50%); pointer-events: auto; white-space: nowrap; font: inherit; font-size: 13px; font-weight: 600;
  padding: 7px 15px; min-height: 36px; border-radius: 999px; border: 0; cursor: pointer; background: var(--ink); color: var(--bg, var(--panel)); box-shadow: 0 4px 16px rgba(0, 0, 0, .25); }
.cl-pill[hidden] { display: none; }
/* #453: Varys is stopped on a dialog only you can pass, or has worked a long while: sticky at the top of the log, a row of buttons that answer it */
.cl-stuck { position: sticky; top: 0; z-index: 4; margin: -10px -18px 0; padding: 10px 18px 12px; font-size: 14px; line-height: 1.45;
  border-bottom: 1px solid var(--line); background: color-mix(in srgb, var(--ink) 5%, var(--panel, #fff)); color: var(--ink); }
.cl-stuck[hidden] { display: none; }
.cl-stuck.wait { border-bottom: 2px solid var(--warn, #b7791f); background: color-mix(in srgb, var(--warn, #b7791f) 14%, var(--panel, #fff)); }
.cl-stuck .st-top { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.cl-stuck.wait .st-top b { color: var(--warn, #b7791f); font-weight: 700; }
.cl-stuck .st-age { color: var(--muted); font-size: 12px; }
.cl-stuck .st-q { margin-top: 4px; overflow-wrap: anywhere; font-weight: 600; }
.cl-stuck details { margin-top: 4px; font-size: 12.5px; color: var(--muted); }
.cl-stuck details pre { margin: 6px 0 0; padding: 8px 10px; max-height: 40vh; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/1.45 ui-monospace, monospace;
  border-radius: 8px; background: color-mix(in srgb, var(--ink) 6%, transparent); color: var(--ink); }
.cl-stuck .st-btns { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.cl-stuck .st-btns button { font: inherit; font-size: 13.5px; text-align: left; min-height: 40px; padding: 7px 14px; border-radius: 10px; cursor: pointer;
  border: 1px solid var(--line); background: var(--panel, #fff); color: var(--ink); overflow-wrap: anywhere; }
.cl-stuck .st-btns button.sel { border-color: var(--accent, #2f5bd3); box-shadow: 0 0 0 1px var(--accent, #2f5bd3) inset; }
.cl-stuck .st-btns button:hover:not(:disabled), .cl-stuck .st-btns button:focus-visible { border-color: var(--accent, #2f5bd3); outline: none; }
.cl-stuck .st-btns button:disabled { opacity: .55; cursor: default; }
.cl-stuck .st-btns button .n { font-weight: 700; margin-right: 6px; color: var(--muted); }
.cl-stuck .st-hint { margin-top: 6px; font-size: 12px; color: var(--muted); }
.cl-stuck.work { font-size: 13px; padding: 7px 18px; color: var(--muted); }
.cl-stuck.work b { color: var(--ink); font-weight: 600; }
.cl-day { display: flex; align-items: center; gap: 10px; font-size: 11.5px; line-height: 1.2; color: var(--muted); letter-spacing: .04em; }
.cl-day::before, .cl-day::after { content: ""; flex: 1; border-top: 1px solid var(--line); }
.cl-who { display: flex; align-items: baseline; gap: 8px; font-size: 12px; line-height: 1.3; color: var(--muted); margin-bottom: 5px; }
.cl-who b { color: var(--ink); font-weight: 600; font-size: 12.5px; }
.cl-turn.gf { padding: 11px 16px 13px; border-left: 3px solid var(--c-gf); border-radius: 4px 12px 12px 4px; background: color-mix(in srgb, var(--c-gf) 6%, transparent); }
.cl-turn.gf .cl-who b { color: var(--c-gf); }
.cl-turn.gf .md h3, .cl-turn.gf .md h4, .cl-turn.gf .md h5, .cl-turn.gf .md h6 { color: var(--c-gf); }
.cl-turn.you .cl-who b { color: var(--c-you); }
.cl-turn.you { align-self: flex-end; max-width: 88%; }
.cl-turn.you .cl-who { justify-content: flex-end; }
.cl-turn.you .cl-body { padding: 10px 14px; border-radius: 14px 14px 4px 14px; background: color-mix(in srgb, var(--c-you) 13%, transparent); white-space: pre-wrap; }
.cl-turn.pending { opacity: .55; }
.cl-turn.queued .cl-body { background: color-mix(in srgb, var(--c-you) 8%, transparent); }
.cl-turn.unconf .cl-body { background: transparent; border: 1px solid color-mix(in srgb, var(--warn, #b7791f) 70%, var(--line)); }
.cl-wait.warn { color: color-mix(in srgb, var(--warn, #b7791f) 70%, var(--ink)); }
.cl-mid { font-size: 11px; line-height: 1.6; padding: 0 7px; border-radius: 999px; background: color-mix(in srgb, var(--ink) 7%, transparent); color: var(--muted); }
.cl-turn.waiting .cl-body { background: transparent; border: 1px dashed color-mix(in srgb, var(--c-you) 45%, var(--line)); }
.cl-wait { margin-top: 5px; font-size: 12px; line-height: 1.4; color: var(--muted); text-align: right; }
.cl-wait button { font: inherit; font-size: 12px; padding: 0; border: 0; background: none; color: var(--c-you); text-decoration: underline; cursor: pointer; }
.cl-tag { font-size: 10.5px; font-weight: 600; letter-spacing: .07em; text-transform: uppercase; margin-right: 7px; color: var(--c-timer); }
.cl-cause { font-size: 12.5px; line-height: 1.45; color: var(--muted); margin: -1px 0 7px; }
.cl-steps { font: 12px/1.4 var(--mono, ui-monospace, monospace); color: var(--c-step); margin: 0 0 7px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cl-steps::before { content: "⚙ "; opacity: .8; }
.cl-body + .cl-steps, .cl-body + .cl-body { margin-top: 10px; }
.cl-bg { font-size: 12.5px; line-height: 1.5; color: var(--muted); padding: 8px 12px; border-left: 3px solid var(--c-timer); border-radius: 4px 10px 10px 4px; background: color-mix(in srgb, var(--c-timer) 8%, transparent); }
.cl-bg-poke { display: flex; align-items: baseline; gap: 6px; min-width: 0; }
.cl-bg-poke .txt { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cl-bg-poke time, .cl-count { flex: none; font-variant-numeric: tabular-nums; white-space: nowrap; }
.cl-count { padding: 0 7px; border: 1px solid var(--line); border-radius: 999px; font-size: 11.5px; }
.cl-bg-reply { color: var(--ink); margin-top: 3px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.cl-bg-reply .lbl { color: var(--muted); }
.cl-fold summary { cursor: pointer; list-style: none; }
.cl-fold summary::-webkit-details-marker { display: none; }
.cl-fold summary .more { color: var(--muted); text-decoration: underline; text-underline-offset: 2px; text-decoration-color: var(--line); font-size: 12px; }
.cl-fold .more .hide, .cl-fold[open] .more .show, .cl-brief .more .hide, .cl-brief[open] .more .show { display: none; }
.cl-fold[open] .more .hide, .cl-brief[open] .more .hide { display: inline; }
.cl-sess { display: flex; flex-direction: column; gap: 3px; padding: 9px 14px; border: 1px solid var(--line); border-radius: 12px; background: var(--bg); }
.cl-sess-hd { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; font-size: 12.5px; line-height: 1.4; color: var(--muted); }
.cl-sess-hd b { font-size: 13.5px; color: var(--c-gf); }
.cl-live, .cl-ended { margin-left: auto; padding: 1px 8px; border-radius: 999px; font-size: 11.5px; white-space: nowrap; }
.cl-live { border: 1px solid var(--c-gf); color: var(--c-gf); }
.cl-live.busy { background: var(--c-gf); color: var(--panel); }
.cl-ended { border: 1px solid var(--line); }
.cl-earlier { font-size: 12px; color: var(--muted); }
.cl-brief { font-size: 12.5px; line-height: 1.5; color: var(--muted); padding: 8px 12px; border-left: 3px solid var(--c-timer); border-radius: 4px 10px 10px 4px; background: color-mix(in srgb, var(--c-timer) 8%, transparent); }
.cl-brief summary { cursor: pointer; list-style: none; display: flex; align-items: baseline; gap: 6px; min-width: 0; }
.cl-brief summary::-webkit-details-marker { display: none; }
.cl-brief summary .txt { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cl-brief .more { flex: none; color: var(--muted); text-decoration: underline; text-underline-offset: 2px; text-decoration-color: var(--line); font-size: 12px; }
.cl-brief-body { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--line); white-space: pre-wrap; color: var(--ink); font-size: 13px; max-height: 50vh; overflow-y: auto; }
.cl-fold-rows { margin-top: 8px; padding-top: 6px; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 3px; max-height: 260px; overflow-y: auto; }
.cl-fold-row { display: grid; grid-template-columns: 5.2em minmax(0, 1fr); gap: 8px; }
.cl-fold-row time { font-variant-numeric: tabular-nums; }
.cl-fold-row span { color: var(--ink); }
.cl-office { border-left-color: var(--c-step); background: color-mix(in srgb, var(--c-step) 7%, transparent); }
.cl-office .cl-tag { color: var(--c-step); }
.cl-office summary .cl-bg-poke { align-items: baseline; }
/* #312: a reply as it is written: the same bubble, its newest line wiped in (option B), a caret at its end, "writing…" for the time */
.cl-turn.gf.cl-wr .cl-writing { color: var(--c-gf); font-weight: 600; }
.cl-turn.gf.cl-cont { margin-top: -12px; border-top-left-radius: 0; padding-top: 4px; }
.cl-caret { display: inline-block; width: 2px; height: 1.05em; margin-left: 2px; vertical-align: -2px; background: var(--c-gf); animation: gf-blink 1s steps(2) infinite; }
.cl-in { animation: cl-wipe .28s linear both; }
@keyframes cl-wipe { from { clip-path: inset(0 100% 0 0); } to { clip-path: inset(0 0 0 0); } }
@media (prefers-reduced-motion: reduce) { .cl-in, .cl-caret { animation: none; } }
/* #80: a command Claude Code ran itself (at the desk or in the Claude app): one quiet line, never a turn */
.cl-cmd { font-size: 12.5px; line-height: 1.45; color: var(--muted); padding: 2px 4px 2px 12px; border-left: 2px dotted var(--c-step); overflow-wrap: anywhere; }
.cl-cmd code { font: 12px var(--mono, ui-monospace, monospace); color: var(--ink); }
.cl-cmd time { margin-left: 6px; font-variant-numeric: tabular-nums; }
.cl-typing { display: flex; align-items: center; gap: 4px; font-size: 12.5px; color: var(--muted); padding-left: 15px; }
.cl-typing .cl-now { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink); opacity: .85; }
.cl-typing .cl-now-t { flex: none; white-space: nowrap; font-variant-numeric: tabular-nums; }
.cl-typing .cl-more { flex: none; white-space: nowrap; }
.cl-typing .cl-bg { flex: none; margin-left: auto; font: inherit; font-size: 12px; padding: 4px 10px; min-height: 28px; border-radius: 999px; cursor: pointer;
  border: 1px solid var(--line); background: var(--panel, #fff); color: var(--ink); white-space: nowrap; }
.cl-typing .cl-bg:hover:not(:disabled), .cl-typing .cl-bg:focus-visible { border-color: var(--accent, #2f5bd3); outline: none; }
.cl-typing .cl-bg:disabled { opacity: .55; cursor: default; }
@media (hover: none) { .cl-typing .cl-bg { min-height: 36px; padding: 6px 12px; font-size: 13px; } }
.cl-typing i { width: 5px; height: 5px; border-radius: 50%; background: var(--muted); animation: gf-blink 1.2s infinite; }
.cl-typing i:nth-child(2) { animation-delay: .2s; } .cl-typing i:nth-child(3) { animation-delay: .4s; margin-right: 4px; }
@keyframes gf-blink { 0%, 80%, 100% { opacity: .25; } 40% { opacity: 1; } }
@media (prefers-reduced-motion: reduce) { .cl-typing i { animation: none; } }
.cl-empty { color: var(--muted); font-size: 13px; text-align: center; padding: 24px 0; }
.chatv .md { font-size: inherit; line-height: inherit; }
.chatv .md > :first-child { margin-top: 0; } .chatv .md > :last-child { margin-bottom: 0; }
.chatv .md p { margin: 0 0 .65em; }
.chatv .md ul, .chatv .md ol { margin: .35em 0 .75em; padding-left: 1.35em; }
.chatv .md li { margin: .32em 0; padding-left: .2em; }
.chatv .md li > ul, .chatv .md li > ol { margin: .2em 0; }
.chatv .md li::marker { color: var(--muted); }
.chatv .md b { font-weight: 600; }
.chatv .md code { font-family: var(--mono, ui-monospace, monospace); font-size: .86em; padding: .1em .36em; border-radius: 5px; background: color-mix(in srgb, var(--ink) 8%, transparent); }
.chatv .md pre { font: 12.5px/1.5 var(--mono, ui-monospace, monospace); padding: 9px 11px; border-radius: 8px; margin: .5em 0 .8em; background: color-mix(in srgb, var(--ink) 6%, transparent); white-space: pre-wrap; overflow-wrap: anywhere; }
.chatv .md h3, .chatv .md h4, .chatv .md h5, .chatv .md h6 { font-size: 1em; font-weight: 650; margin: 1em 0 .35em; }
.chatv .md blockquote { margin: .5em 0 .8em; padding: 1px 0 1px 12px; border-left: 3px solid var(--line); color: var(--muted); }
.chatv .md hr { border: 0; border-top: 1px solid var(--line); margin: 1em 0; }
.chatv .md .tbl { overflow-x: auto; margin: .5em 0 .8em; }
.chatv .md table { border-collapse: collapse; font-size: 13px; line-height: 1.45; }
.chatv .md th, .chatv .md td { border: 1px solid var(--line); padding: 4px 8px; text-align: left; vertical-align: top; }
.chatv .md a { color: inherit; text-decoration-color: var(--muted); text-underline-offset: 2px; }
dialog.gf-chat { width: min(940px, calc(100vw - 48px)); height: min(88vh, 1100px); max-width: none; max-height: none; padding: 0; border: 1px solid var(--line);
  border-radius: 16px; background: var(--panel); color: var(--ink); box-shadow: 0 24px 80px rgba(0, 0, 0, .3); overflow: hidden; }
dialog.gf-chat[open] { display: flex; flex-direction: column; }
dialog.gf-chat::backdrop { background: rgba(10, 12, 16, .45); }
.gfc-hd { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 14px 18px; border-bottom: 1px solid var(--line); }
.gfc-hd .t { display: flex; align-items: baseline; gap: 12px; min-width: 0; }
.gfc-hd b { font-size: 15px; color: var(--c-gf); }
.gfc-hd .st { font-size: 12.5px; color: var(--muted); }
.gfc-key { display: flex; gap: 12px; font-size: 11.5px; color: var(--muted); }
.gfc-key i { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 5px; vertical-align: -1px; }
.gfc-x { flex: none; width: 34px; height: 34px; border-radius: 10px; border: 1px solid var(--line); background: transparent; color: var(--ink); font-size: 19px; line-height: 1; cursor: pointer; }
.gfc-x:hover { border-color: var(--ink); }
/* #307: the call and the mic, here as on the phone */
.gfc-call { flex: none; width: 34px; height: 34px; border-radius: 10px; border: 1px solid var(--line); background: transparent; color: var(--ink); cursor: pointer; display: grid; place-items: center; padding: 0; }
.gfc-call:hover { border-color: var(--ink); }
.gfc-call svg, .gfc-mic svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }
.gfc-send button.gfc-mic, .gf-dock-send button.gfc-mic { flex: none; width: 44px; height: 44px; padding: 0; display: grid; place-items: center; border: 1px solid var(--line); background: transparent; color: var(--ink); }
.gf-dock-send button.gfc-mic { width: 38px; height: 38px; }
.gf-dock-send button.gfc-call { width: 38px; height: 38px; padding: 0; display: grid; place-items: center; border: 1px solid var(--line); background: transparent; color: var(--ink); }
.gfc-send button.gfc-mic:hover, .gf-dock-send button.gfc-mic:hover { border-color: var(--ink); }
.gfc-mic[aria-pressed="true"] { background: var(--c-you, #d8463b) !important; border-color: transparent !important; color: #fff !important; }
.gfc-log { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
dialog.gf-chat .chatv { padding: 18px max(20px, calc((100% - 760px) / 2)) 24px; font-size: 15px; }
.gfc-send { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; padding: 12px max(20px, calc((100% - 760px) / 2)) calc(14px + env(safe-area-inset-bottom, 0px)); border-top: 1px solid var(--line); }
.gfc-send textarea { flex: 1; min-width: 0; resize: none; font: inherit; font-size: 14.5px; line-height: 1.45; padding: 10px 12px; border-radius: 12px;
  border: 1px solid var(--line); background: var(--bg); color: var(--ink); max-height: 30vh; }
.gfc-send textarea:focus { outline: none; border-color: var(--c-gf); }
.gfc-send button { flex: none; height: 44px; padding: 0 18px; border-radius: 12px; border: 0; background: var(--c-gf); color: var(--panel); font: inherit; font-weight: 600; cursor: pointer; }
@media (max-width: 640px) {
  dialog.gf-chat { width: 100vw; height: 100vh; height: 100dvh; margin: 0; border: 0; border-radius: 0; }
  .gfc-key { display: none; }
  dialog.gf-chat .chatv { padding-inline: 16px; font-size: 15px; }
  .gfc-send { padding-inline: 12px; }
}
/* #132: the conversation in the 3D side (fill); ⤢ opens it large, × closes only the large one */
.gf-chat-fill { display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; }
.gf-chat-fill .gfc-hd { padding: 10px 14px; }
.gf-chat-fill .gfc-key, .gf-chat-fill .gfc-x:not(.gfc-big), dialog.gf-chat .gfc-big { display: none; }
.gfc-big { font-size: 16px; width: 30px; height: 30px; }
.gf-chat-fill .chatv { padding: 12px 14px 16px; font-size: 14px; }
.gf-chat-fill .gfc-send { padding: 10px 12px calc(12px + env(safe-area-inset-bottom, 0px)); }
.gf-dock { display: flex; flex-direction: column; gap: 8px; width: 100%; text-align: left; font: inherit; color: var(--ink); cursor: pointer;
  padding: 12px 14px; border: 1px solid var(--line); border-left: 3px solid var(--c-gf); border-radius: 6px 12px 12px 6px;
  background: color-mix(in srgb, var(--c-gf) 6%, var(--panel)); }
.gf-dock:hover { border-color: var(--c-gf); }
.gf-dock:focus-visible { outline: 2px solid var(--c-gf); outline-offset: 2px; }
.gf-dock .dk-hd { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; font-size: 12px; color: var(--muted); }
.gf-dock .dk-hd b { color: var(--c-gf); font-size: 13px; }
.gf-dock .dk-last { display: -webkit-box; -webkit-line-clamp: 5; -webkit-box-orient: vertical; overflow: hidden; font-size: 13.5px; line-height: 1.5; }
.gf-dock .dk-reply { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 8px 10px; border: 1px solid var(--line);
  border-radius: 10px; background: var(--bg); font-size: 13px; color: var(--muted); }
.gf-dock .dk-new { padding: 1px 8px; border-radius: 999px; background: var(--c-gf); color: var(--panel); font-size: 11.5px; font-weight: 600; }
.gf-dock .dk-new:empty { display: none; }
.gf-dock-send { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; align-items: flex-end; }
.gf-dock-send textarea { flex: 1; min-width: 0; resize: none; font: inherit; font-size: 13.5px; line-height: 1.45; padding: 8px 10px; border-radius: 10px;
  border: 1px solid var(--line); background: var(--bg); color: var(--ink); max-height: 30vh; }
.gf-dock-send textarea:focus { outline: none; border-color: var(--c-gf); }
.gf-dock-send button { flex: none; height: 38px; padding: 0 14px; border-radius: 10px; border: 0; background: var(--c-gf); color: var(--panel); font: inherit; font-weight: 600; cursor: pointer; }
/* #297: a reply. A message that can be answered (.cl-r) shows ↩ Reply on hover or focus (the desk) and after a tap (a
   phone); it follows a finger pulled right (.cl-swipe) and is marked while it is being answered (.cl-picked). The quote
   (.cl-q) sits above the words of the message that answers it, in the colour of who said it. */
.chatv { overflow-x: hidden; }
.chatv .cl-r { position: relative; }
.chatv .cl-turn, .chatv .cl-r, .chatv .cl-bg { touch-action: pan-y; }
.cl-rb { position: absolute; top: -12px; right: 8px; z-index: 2; display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 10px;
  border: 1px solid var(--line); border-radius: 999px; background: var(--panel); color: var(--ink); font: 600 11.5px/1 system-ui, sans-serif;
  box-shadow: 0 1px 4px rgba(0, 0, 0, .1); cursor: pointer; opacity: 0; pointer-events: none; transition: opacity .12s; white-space: nowrap; }
.cl-turn.you.cl-r > .cl-rb { right: auto; left: 0; top: -6px; }
.cl-bg-reply.cl-r > .cl-rb, .cl-fold-row.cl-r > .cl-rb { top: -3px; right: 0; }  /* inside a box that clips: on its line */
.cl-r:hover > .cl-rb, .cl-r:focus-within > .cl-rb, .cl-r.cl-act > .cl-rb, .cl-rb:focus-visible { opacity: 1; pointer-events: auto; }
.cl-rb:hover, .cl-rb:focus-visible { border-color: var(--c-gf); color: var(--c-gf); outline: none; }
@media (hover: none) {  /* a phone: shown by a tap, 13.5 px, and a 44 px target round a 34 px pill */
  .cl-rb { visibility: hidden; height: 34px; padding: 0 14px; font-size: 13.5px; top: -24px; }
  .cl-rb::before { content: ""; position: absolute; inset: -5px; }
  .cl-r:hover > .cl-rb { opacity: 0; pointer-events: none; }
  .cl-r.cl-act > .cl-rb { visibility: visible; opacity: 1; pointer-events: auto; }
}
.cl-r.cl-act { background-color: color-mix(in srgb, var(--c-gf) 7%, transparent); border-radius: 8px; }
.cl-picked { outline: 2px solid color-mix(in srgb, var(--c-gf) 55%, transparent); outline-offset: 3px; border-radius: 8px; }
.cl-flash { animation: cl-flash 1.4s ease-out; border-radius: 8px; }
@keyframes cl-flash { 0%, 30% { outline: 3px solid color-mix(in srgb, var(--c-gf) 60%, transparent); outline-offset: 3px; } 100% { outline: 3px solid transparent; outline-offset: 3px; } }
.cl-swipe { position: relative; }
.cl-swipe::after { content: "\\21A9"; position: absolute; left: -36px; top: 50%; width: 28px; height: 28px; margin-top: -14px; border-radius: 50%;
  display: grid; place-items: center; font: 600 15px/1 system-ui, sans-serif; background: color-mix(in srgb, var(--c-gf) 16%, var(--panel)); color: var(--c-gf);
  opacity: var(--sw, 0); transform: scale(calc(.6 + .4 * var(--sw, 0))); }
.cl-swipe.cl-go::after { background: var(--c-gf); color: var(--panel); }
.cl-back { transition: transform .18s ease-out; }
@media (prefers-reduced-motion: reduce) { .cl-back { transition: none; } .cl-flash { animation: none; outline: 3px solid color-mix(in srgb, var(--c-gf) 60%, transparent); outline-offset: 3px; } }
.cl-q { display: block; width: 100%; box-sizing: border-box; text-align: left; margin: 0 0 6px; padding: 5px 10px 6px; border: 0; border-left: 3px solid var(--qc);
  border-radius: 4px 8px 8px 4px; background: color-mix(in srgb, var(--ink) 6%, transparent); color: inherit; font: inherit; font-size: 13px; line-height: 1.4;
  white-space: normal; cursor: default; --qc: var(--c-gf); }
button.cl-q { cursor: pointer; }
button.cl-q:hover { background: color-mix(in srgb, var(--ink) 9%, transparent); }
.cl-q b { display: flex; align-items: baseline; gap: 6px; color: var(--qc); font-size: 12px; font-weight: 650; }
.cl-q b time { font-weight: 400; color: var(--muted); }
.cl-q span { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; opacity: .85; }
.cl-q.you, .rq.you { --qc: var(--c-you); } .cl-q.gf, .rq.gf { --qc: var(--c-gf); } .cl-q.timer, .rq.timer { --qc: var(--c-timer); } .cl-q.step, .rq.step { --qc: var(--c-step); }
.cl-replybar { flex-basis: 100%; display: flex; align-items: stretch; gap: 6px; min-width: 0; }
.cl-replybar[hidden] { display: none; }
.cl-replybar .rq { flex: 1; min-width: 0; padding: 6px 10px 7px; border-left: 3px solid var(--qc, var(--c-gf)); border-radius: 4px 8px 8px 4px;
  background: color-mix(in srgb, var(--ink) 6%, transparent); font-size: 13px; line-height: 1.4; }
.cl-replybar .rq-hd { display: flex; align-items: baseline; gap: 6px; font-size: 12px; color: var(--muted); min-width: 0; }
.cl-replybar .rq-hd b { color: var(--qc, var(--c-gf)); font-weight: 650; }
.cl-replybar .rq-hd > span:first-child, .cl-replybar .rq-hd b, .cl-replybar .rq-hd time { flex: none; white-space: nowrap; }
.cl-replybar .rq-keys { margin-left: auto; font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
@media (hover: none) { .cl-replybar .rq-keys { display: none; } }
.cl-replybar .rq-t { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; color: var(--ink); }
.cl-replybar .rq-x { flex: none; align-self: center; width: 34px; height: 34px; padding: 0; border: 0; border-radius: 50%; background: transparent;
  color: var(--muted); font: 400 20px/1 system-ui, sans-serif; cursor: pointer; }
.cl-replybar .rq-x:hover, .cl-replybar .rq-x:focus-visible { background: color-mix(in srgb, var(--ink) 8%, transparent); color: var(--ink); outline: none; }
`;

  // A message on its way (#65): sending (typed into Varys's session) → queued (Claude Code holds it while Varys
  // finishes a step) → read (it shows in the conversation, wherever Varys read it, even mid-turn). With no trace
  // for CHAT_WAIT_MS it says so — Not confirmed, with Resend · Copy · Dismiss — and it still clears if it turns up.
  const CHAT_WAIT_MS = 20000;
  const squash = (t) => String(t || '').replace(/\s+/g, ' ').trim();
  // #312: one shared stream for the desk's chats (the side chat, the large one): held while any is on screen. It sends
  // "live" (a reply as it is written) and "line" (a finished block) on as window events, the names the phone's page uses.
  const LIVE_HOLD = new Set();
  let liveEs = null;
  function GF_liveStream(owner, on) {
    if (on) LIVE_HOLD.add(owner); else LIVE_HOLD.delete(owner);
    if (LIVE_HOLD.size && !liveEs && window.EventSource) {
      const es = liveEs = new EventSource('/api/chat/stream');
      const pass = (name, ev) => es.addEventListener(ev, (e) => { try { dispatchEvent(new CustomEvent(name, { detail: JSON.parse(e.data) })); } catch (x) { /* a torn event */ } });
      pass('gf-live', 'live'); pass('gf-line', 'line'); pass('gf-stuck', 'stuck'); pass('gf-tool', 'tool');
      es.onerror = () => { if (es.readyState === 2 && liveEs === es) liveEs = null; };  // the next check of a chat on screen opens it again
    } else if (!LIVE_HOLD.size && liveEs) { liveEs.close(); liveEs = null; }
  }
  // #418: a message box grows with what is typed up to six lines, then keeps its size and scrolls inside; empty (sent, cleared) it
  // goes back to its rows. Never a share of the window: a tall box squeezed the thread, and after a send it stayed tall.
  const BOX_LINES = 6;
  function fitBox(ta, lines) {
    ta.style.height = 'auto'; ta.style.overflowY = 'hidden';
    if (!ta.value) return;
    const cs = getComputedStyle(ta), px = (k) => parseFloat(cs[k]) || 0;
    const lh = px('lineHeight') || px('fontSize') * 1.45, pad = px('paddingTop') + px('paddingBottom'), bord = px('borderTopWidth') + px('borderBottomWidth');
    const most = Math.round(lh * (lines || BOX_LINES) + pad + bord), want = ta.scrollHeight + bord;
    ta.style.height = Math.min(want, most) + 'px';
    if (want > most + 1) ta.style.overflowY = 'auto';
  }
  const growBox = (ta) => { ta.addEventListener('input', () => fitBox(ta)); return () => fitBox(ta); };
  function mountChat(el) {
    // pending: {id, text (as typed), key (as the chat will show it: masked, squashed), sentAt (the PC's time it was
    // typed, from the POST), shown (when you sent it), seen (the last sign of it), state: sending|queued|unconf}
    let lastKey = '', pending = [], seq = 0, gfState = 'idle', links = {};  // links: url → {title, label, kind, source} (#43)
    let outbox = [], shutDown = false, draft = false;  // messages waiting for Varys to be up (#51), or for the desk's draft (#62)
    let office = [];  // what the back office did (#62)
    let activity = null, activityAt = 0;  // #453: the step running now {label, name, secs, n}, and when that was read
    let stuck = null;  // #453: {waiting: {…}} a dialog it can't pass itself, or {working: {…}}: the banner at the top of the log
    let dash = [], localDash = [];  // #80: the slash commands' answers (kept on the PC), and the ones on their way here
    const allDash = () => dash.concat(localDash.filter(r => !dash.some(d => d.id === r.id)));
    if (!document.getElementById('gf-chat-css')) document.head.prepend(h('style', { id: 'gf-chat-css' }, CHAT_CSS));
    linkCss();
    el.log.classList.add('chatv');
    const openFolds = new Set();
    // Follow the newest message only while the reader is at the bottom (#418). Going up (the wheel, a touch, a key, the
    // scrollbar) lets go at once, however little; being back within a few pixels of the bottom takes hold again. While
    // let go, nothing moves the view (a reply streaming in, the poll, the box growing) and a "new messages" pill, at
    // the bottom of the log, says there is more and jumps down.
    let pinned = true, lastTop = 0, seenId = '';
    const AT_END = 24;
    const gap = () => el.log.scrollHeight - el.log.scrollTop - el.log.clientHeight;
    const pill = h('button', { type: 'button', class: 'cl-pill', hidden: true, onclick: () => { pinned = true; follow(); el.log.dispatchEvent(new Event('scroll')); } });
    const pillWrap = h('div', { class: 'cl-pillwrap' }, pill);
    // #453: the banner. A node of its own, first in the log and kept out of the pieces, so a redraw never takes a button
    // from under a thumb; it is drawn again only when what it says changes.
    const stuckNode = h('div', { class: 'cl-stuck', hidden: true, role: 'status' });
    let stuckKey = '', stuckBusy = false;
    const spanTxt = (s) => s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor(s % 3600 / 60)}m` : s >= 60 ? `${Math.floor(s / 60)}m` : `${Math.floor(s)}s`;
    const actTime = (a) => { const t = Math.floor((a.secs || 0) + (Date.now() - activityAt) / 1000); return t >= 3 ? ' · ' + spanTxt(t) : ''; };
    setInterval(() => { if (!activity || document.hidden) return; const n = el.log.querySelector('.cl-now-t'); if (n) n.textContent = actTime(activity); }, 1000);
    async function toBackground(btn) {
      btn.disabled = true;
      let j;
      try { j = await post('/api/chat/background', {}); } catch (e) { j = { ok: false, error: 'Could not reach your computer' }; }
      if (!j || !j.ok) toast((j && j.error) || 'That did not work', true); else toast('Moved to the background');
      btn.disabled = false;  // (the row goes by itself when the step does)
      lastKey = ''; refresh();
    }
    async function pressStuck(w, arg, btns) {
      if (stuckBusy) return;
      stuckBusy = true; btns.forEach(b => { b.disabled = true; });
      let j;
      try { j = await post('/api/chat/answer', { sig: w.sig, ...arg }); } catch (e) { j = { ok: false, error: 'Could not reach your computer' }; }
      stuckBusy = false;
      if (!j || !j.ok) toast((j && j.error) || 'That did not work', true);
      else toast('Sent: ' + (j.out || 'answered'));
      stuckKey = '';  // drawn again from what the screen says now (the buttons work again if the prompt is still there)
      refresh();
    }
    function paintStuck() {
      const name = el.agentName || 'Varys', w = stuck && stuck.waiting, k = stuck && stuck.working;
      const key = w ? 'w:' + w.sig : k ? 'k:' + (k.doing || '') + ':' + Math.floor(k.secs / 60) : '';
      if (key === stuckKey) { const age = stuckNode.querySelector('.st-age'); if (w && age) age.textContent = w.since >= 20 ? 'for ' + spanTxt(w.since) : ''; return; }
      stuckKey = key;
      stuckNode.className = 'cl-stuck' + (w ? ' wait' : ' work');
      stuckNode.hidden = !key;
      if (!key) stuckNode.remove(); else if (stuckNode.parentNode !== el.log) el.log.prepend(stuckNode);
      const cs = getComputedStyle(el.log), pad = (k) => parseFloat(cs[k]) || 0;  // edge to edge of the log, whatever its padding (the phone's differs)
      stuckNode.style.margin = `${-pad('paddingTop')}px ${-pad('paddingRight')}px 0 ${-pad('paddingLeft')}px`;
      stuckNode.style.top = `${-pad('paddingTop')}px`;
      stuckNode.style.paddingInline = `${pad('paddingLeft')}px`;
      if (!key) { stuckNode.replaceChildren(); return; }
      if (k) {
        stuckNode.setAttribute('role', 'status');
        stuckNode.replaceChildren(h('span', {}, h('b', {}, 'working: '), (k.doing || 'a step') + ' · ', k.tool_s >= 60 ? `this step ${spanTxt(k.tool_s)}, ` : '', `${spanTxt(k.secs)} on this turn`));
        return;
      }
      stuckNode.setAttribute('role', 'alert');
      const btns = [];
      const add = (label, arg, n, sel) => { const b = h('button', { type: 'button', class: sel ? 'sel' : '', 'data-opt': n == null ? arg.key : String(n), onclick: () => pressStuck(w, arg, btns) },
        n != null ? h('span', { class: 'n' }, String(n)) : null, label); btns.push(b); return b; };
      for (const o of w.options) add(o.label, { n: o.n }, o.n, o.selected);
      if (!w.options.length) for (const key2 of w.keys) add(key2 === 'Enter' ? 'Enter (continue)' : 'Esc (cancel)', { key: key2 }, null, false);
      else if (w.keys.includes('Escape') && !w.options.some(o => /\(esc\)/i.test(o.label))) add('Esc (cancel)', { key: 'Escape' }, null, false);
      const extra = w.prompt && w.prompt.trim() !== w.question.trim() ? h('details', {}, h('summary', {}, 'The whole prompt'), h('pre', {}, w.prompt)) : null;
      stuckNode.replaceChildren(
        h('div', { class: 'st-top' }, h('b', {}, `${name} is waiting on you`), h('span', { class: 'st-age' }, w.since >= 20 ? 'for ' + spanTxt(w.since) : '')),
        h('div', { class: 'st-q' }, w.question), extra, h('div', { class: 'st-btns' }, btns),
        h('div', { class: 'st-hint' }, 'It is stopped at its terminal on this prompt; a button here presses that option. ' + (w.hint || '')));
    }
    const unread = () => {
      const i = seenId ? lastLines.findIndex(l => l.id === seenId) : -1, fresh = (i >= 0 ? lastLines.slice(i + 1) : seenId ? lastLines.slice(-3) : []).filter(l => l.role !== 'you').length;
      return fresh || (liveRow ? 1 : 0);
    };
    const paintPill = () => {
      const n = pinned ? 0 : unread();
      pill.hidden = !n;
      if (n) pill.textContent = n > 1 ? `↓ ${n} new messages` : '↓ New message';
    };
    const letGo = () => { if (pinned) { pinned = false; seenId = lastLines.length ? lastLines[lastLines.length - 1].id : ''; } };
    el.log.addEventListener('scroll', () => {
      const top = el.log.scrollTop;
      if (gap() < AT_END) pinned = true;
      else if (top < lastTop - 1) letGo();
      lastTop = top;
      paintPill();
    }, { passive: true });
    el.log.addEventListener('wheel', (e) => { if (e.deltaY < 0 && el.log.scrollTop > 0) letGo(); }, { passive: true });
    el.log.addEventListener('touchmove', () => { if (gap() >= AT_END) letGo(); }, { passive: true });
    el.log.addEventListener('keydown', (e) => { if (/^(PageUp|ArrowUp|Home)$/.test(e.key) && !/^(TEXTAREA|INPUT)$/.test(e.target.tagName)) letGo(); });
    const follow = () => { if (pinned) { el.log.scrollTop = el.log.scrollHeight; lastTop = el.log.scrollTop; seenId = lastLines.length ? lastLines[lastLines.length - 1].id : ''; } paintPill(); };
    if (window.ResizeObserver) new ResizeObserver(follow).observe(el.log);
    if (document.fonts) document.fonts.ready.then(follow);  // web fonts arrive late and make the text taller

    const who = (name, at, note) => h('div', { class: 'cl-who' }, note, h('b', {}, name), h('time', {}, at));
    const agent = (b) => b.who || el.agentName || 'Varys';
    const keepOpen = (id) => ({ open: openFolds.has(id), ontoggle: (e) => { if (e.target.open) openFolds.add(id); else openFolds.delete(id); } });
    // #297: a reply. reg: what each message on show that can be answered is ({key, role, at, text, who, show}), by its key
    // (its line's id, so it is found again after a redraw). The chat's own box gets the bar; a pane with its own box (a
    // task's) passes onReply and replyGet instead.
    const reg = new Map();
    let actKey = null;  // the message tapped on a phone, its ↩ Reply showing
    const bar = el.form && el.input && !el.onReply ? replyBar(el.form, el.input, { onChange: () => markPicked() }) : null;
    const onReply = el.onReply || (bar ? (m) => bar.set(m) : null);
    const replyGet = el.replyGet || (() => (bar ? bar.get() : null));
    const showOf = (role, who) => role === 'godfather' ? [el.agentName || 'Varys', 'gf'] : ROLE_SHOW[role] || [who || role, 'gf'];
    let collect = null;  // #201: what the piece being drawn registers, kept with it (render() rebuilds reg from them)
    function answerable(node, meta) {
      if (!onReply || !meta.key || !quoteText(meta.text).trim()) return node;
      meta.show = showOf(meta.role, meta.who);
      reg.set(meta.key, meta);
      if (collect) collect.push([meta.key, meta]);
      node.classList.add('cl-r');
      node.dataset.rk = meta.key;
      node.append(h('button', { type: 'button', class: 'cl-rb', 'aria-label': `Reply to this message from ${meta.show[0]}`,
        title: 'Reply to this message' + (el.form || el.replyInput ? ' (or Alt+↑ in the box)' : '') }, '↩ Reply'));
      return node;
    }
    const agentRole = (b) => (b.who ? String(b.who).toLowerCase() : 'godfather');
    function items(list, b) {
      return list.flatMap(i => i.type === 'steps'
        ? [h('div', { class: 'cl-steps', title: i.details.join('\n') }, stepsText(i.names))]
        : [answerable(h('div', { class: 'cl-body' }, mdLite(i.text, links)), { key: i.id, role: agentRole(b || {}), at: i.at, text: i.text }),
          linkCards(urlsIn(i.text), links)]);
    }
    // your words, with the quote of what they answer above them; a tap on the quote shows that message
    function youBody(text) {
      const { quote, text: words } = splitReply(text);
      return h('div', { class: 'cl-body' }, quote ? quoteEl(headerQuote(quote), () => goTo(quote)) : null, withPictures(words, links));
    }
    function goTo(quote) {
      const want = String(quote.text || '').replace(/…$/, '').replace(/\s+/g, ' ').trim();
      const hit = [...el.log.querySelectorAll('.cl-r')].reverse().find(n => { const m = reg.get(n.dataset.rk); return m && want && quoteText(m.text, true).startsWith(want); });
      if (!hit) { toast('That message is further back than this chat shows'); return; }
      hit.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
      hit.classList.remove('cl-flash'); void hit.offsetWidth; hit.classList.add('cl-flash');
    }
    function markPicked() {
      const cur = replyGet();
      for (const n of el.log.querySelectorAll('.cl-picked, .cl-act')) n.classList.remove('cl-picked', 'cl-act');
      const at = (k) => k ? el.log.querySelector(`[data-rk="${CSS.escape(k)}"]`) : null;
      const p = at(cur && cur.key), a = at(actKey);
      if (p) p.classList.add('cl-picked');
      if (a) a.classList.add('cl-act');
    }
    const reply = (m) => { actKey = null; onReply(m); markPicked(); };
    function block(b) {
      if (b.kind === 'session') {
        const state = b.live ? h('span', { class: 'cl-live' + (b.status === 'busy' ? ' busy' : '') }, b.status === 'busy' ? 'working now' : 'open')
          : h('span', { class: 'cl-ended' }, 'ended');
        return h('div', { class: 'cl-sess' },
          h('div', { class: 'cl-sess-hd' }, h('b', {}, b.text), h('span', {}, [b.account && `on ${b.account}`, b.at && `started ${hm(b.at)}`].filter(Boolean).join(' · ')), state),
          b.earlier ? h('div', { class: 'cl-earlier' }, "Earlier messages in this session aren't shown here; this is its latest part.") : null);
      }
      if (b.kind === 'brief') {
        const m = /^\[Queue task ([^\]]*)\]\s*/.exec(b.text);
        return answerable(h('details', { class: 'cl-brief', ...keepOpen(b.id) },
          h('summary', {}, h('span', { class: 'cl-tag' }, 'Brief'), h('span', { class: 'txt' }, m ? m[1] : 'what the queue asked for'),
            h('span', { class: 'more' }, h('span', { class: 'show' }, 'Show'), h('span', { class: 'hide' }, 'Hide'))),
          h('div', { class: 'cl-brief-body' }, linkify(b.text, links))), { key: b.id, role: 'brief', at: b.at, text: b.text.replace(/^\[Queue task [^\]]*\]\s*/, '') });
      }
      if (b.kind === 'dash') {  // #80: a slash command you typed here, and the PC's answer
        const r = b.row;
        return h('div', { class: 'cl-dash-pair' }, r.follow ? null : h('div', { class: 'cl-turn you slash' }, who('You', hm(r.at)), h('div', { class: 'cl-body' }, r.said)),
          dashRow(r, slashCtx));
      }
      if (b.kind === 'command') {  // #80: the dashboard never sends one, so it was typed at the desk or in the Claude app
        const full = b.name + (b.args ? ' ' + b.args : '');
        return h('div', { class: 'cl-cmd', title: full },
          b.local ? ['Claude Code ran its own ', h('code', {}, b.name), ` here (from the desk or the Claude app); ${agent(b)} didn't read it.`]
            : [h('code', {}, b.name), ' was run here from the desk or the Claude app.'],
          b.result ? ` It said: “${b.result}”.` : '', h('time', {}, hm(b.at)));
      }
      if (b.kind === 'you') {
        // read in the middle of a turn (#65): it sits where Varys read it, between two of its steps
        const note = b.mid ? h('span', { class: 'cl-mid', title: 'Sent while Varys was working; it read this between two steps' }, 'read while working') : null;
        return answerable(h('div', { class: 'cl-turn you' }, who('You', hm(b.at), note), youBody(b.text)),
          { key: b.id, role: 'you', at: b.at, text: splitReply(b.text).text });
      }
      if (b.kind === 'gf' || b.kind === 'timer') {
        const firstText = b.items.find(i => i.type === 'text');
        const tf = b.kind === 'timer' && el.tagFor ? el.tagFor(b.poke) : null;  // #64: "From you, via Varys"
        return h('div', { class: 'cl-turn gf' }, who(agent(b), hm((firstText || b).at)),
          b.kind === 'timer' ? answerable(h('div', { class: 'cl-cause' + (tf && tf.cls ? ' ' + tf.cls : '') }, h('span', { class: 'cl-tag' }, tf ? tf.tag : el.queueTag || 'Timer'),
            withPictures(tf ? tf.text : b.poke, links)), { key: b.id + ':poke', role: tf ? 'you' : 'queue', at: b.at, text: tf ? tf.text : b.poke }) : null,
          items(b.items, b));
      }
      if (b.kind === 'office') {  // #62: what the back office handled, out of the chat; one folded row
        const n = b.rows.length, last = b.rows[n - 1];
        return h('details', { class: 'cl-bg cl-fold cl-office', ...keepOpen(b.id) },
          h('summary', {}, h('div', { class: 'cl-bg-poke' }, h('span', { class: 'cl-tag' }, el.officeTag || 'Back office'),
            h('span', { class: 'txt' }, 'handled quietly: ' + officeCounts(b.rows)),
            h('time', {}, n > 1 && hm(b.rows[0].at) !== hm(last.at) ? span(b.rows[0].at, last.at) : hm(last.at)),
            h('span', { class: 'more' }, h('span', { class: 'show' }, 'Show'), h('span', { class: 'hide' }, 'Hide')))),
          h('div', { class: 'cl-fold-rows' }, b.rows.map(r => answerable(h('div', { class: 'cl-fold-row' }, h('time', {}, hm(r.at)),
            h('span', {}, linkify(r.text, links))), { key: r.id, role: 'office', at: r.at, text: r.text }))));
      }
      // fold: background exchanges with the timer
      const last = b.rows[b.rows.length - 1], n = b.rows.length;
      const head = [
        h('div', { class: 'cl-bg-poke' }, h('span', { class: 'cl-tag' }, el.queueTag || 'Timer'), h('span', { class: 'txt', title: b.poke }, linkify(b.poke, links)),
          n > 1 ? h('span', { class: 'cl-count' }, `${n}× · ${span(b.rows[0].at, last.at)}`) : h('time', {}, hm(last.at))),
        answerable(h('div', { class: 'cl-bg-reply' }, h('span', { class: 'lbl' }, n > 1 ? 'Latest reply: ' : agent(b) + ': '), last.reply ? linkify(last.reply, links) : '…'),
          { key: last.id, role: agentRole(b), at: last.at, text: last.reply }),
      ];
      if (n === 1) return h('div', { class: 'cl-bg', title: last.steps.join('\n') }, head);
      return h('details', { class: 'cl-bg cl-fold', ...keepOpen(b.id) },
        h('summary', {}, head, h('span', { class: 'more' }, h('span', { class: 'show' }, `Show all ${n}`), h('span', { class: 'hide' }, 'Hide'))),
        h('div', { class: 'cl-fold-rows' }, b.rows.map(r => answerable(h('div', { class: 'cl-fold-row', title: r.steps.join('\n') }, h('time', {}, hm(r.at)),
          h('span', {}, r.reply ? linkify(r.reply, links) : '…')), { key: r.id, role: agentRole(b), at: r.at, text: r.reply }))));
    }
    function pendingBubble(p) {
      const t = hm(new Date(p.shown).toISOString()), body = h('div', { class: 'cl-body' }, p.quote ? quoteEl(p.quote) : null, withPictures(p.text, links));
      if (p.state === 'queued') {
        return h('div', { class: 'cl-turn you queued', 'data-pending': p.id }, who('You', `queued · ${t}`), body,
          h('div', { class: 'cl-wait' }, 'Varys has this; it reads it after its current step.'));
      }
      if (p.state === 'unconf') {
        const btn = (label, fn) => h('button', { type: 'button', onclick: fn }, label);
        return h('div', { class: 'cl-turn you unconf', 'data-pending': p.id }, who('You', t), body,
          h('div', { class: 'cl-wait warn' }, `Not confirmed: Varys hasn't shown this after ${CHAT_WAIT_MS / 1000}\u00a0s · `,
            btn('Resend', () => resend(p)), ' · ', btn('Copy', (e) => copy(p, e.currentTarget)), ' · ', btn('Dismiss', () => dismiss(p))));
      }
      return h('div', { class: 'cl-turn you pending', 'data-pending': p.id }, who('You', `sending… ${t}`), body);
    }
    // Which messages on their way have shown up (read: any you/queue line from 5 s before it was typed on, each line
    // used once), which Claude Code holds (queued), and which have had no sign of themselves for CHAT_WAIT_MS.
    function settle(lines, j) {
      const heard = lines.filter(l => l.role === 'you' || l.role === 'queue').concat(j.heard || []), used = new Set();
      const held = new Map();
      for (const t of j.queued || []) held.set(squash(t), (held.get(squash(t)) || 0) + 1);
      const now = Date.now();
      pending = pending.filter(p => {
        if (p.sentAt != null) {
          const i = heard.findIndex((l, n) => !used.has(n) && squash(l.text) === p.key && Date.parse(l.at) >= p.sentAt - 5000);
          if (i >= 0) { used.add(i); return false; }
        }
        if (held.get(p.key) > 0) { held.set(p.key, held.get(p.key) - 1); p.state = 'queued'; p.seen = now; }
        else if (now - p.seen > CHAT_WAIT_MS) p.state = 'unconf';
        return true;
      });
    }
    // #201: the log is drawn in pieces (a day line, a block, a bubble on its way, "working"), each kept with its key and
    // the data it was drawn from. A redraw reuses every piece whose data is the same, draws the changed and new ones, and
    // drops what went: a new step redraws one block, not the conversation (847 elements rebuilt on every change made
    // typing hitch while Varys worked). Anything that changes every piece (the links' titles, the day: "Today")
    // draws them all afresh. The result is the same nodes a full redraw makes (chat_render_ui.mjs checks it).
    let drawn = [], drawnCtx = '', lastLines = [];
    function render(lines) {
      lastLines = lines;
      const stick = pinned, top = stick ? 0 : el.log.scrollTop;  // (reading it lays the page out: only when needed)
      // not following: the message at the top of the view and how far down it sits, to put it back where it was (#418)
      let hold = null;
      if (!stick) {
        const lt = el.log.getBoundingClientRect().top, n = [...el.log.children].find(c => c !== pillWrap && c !== stuckNode && c.getBoundingClientRect().bottom > lt + 1);
        if (n) hold = { n, dy: n.getBoundingClientRect().top - lt };
      }
      const ctx = JSON.stringify([links, new Date().toDateString()]);
      if (ctx !== drawnCtx) { drawnCtx = ctx; drawn = []; }
      const old = new Map(drawn.map(d => [d.key, d])), items = [], seen = new Map();
      const put = (base, sig, make) => {
        const n = seen.get(base) || 0, key = n ? `${base}#${n}` : base, was = old.get(key);
        seen.set(base, n + 1);
        if (was && was.sig === sig) { items.push(was); return; }
        collect = [];
        try { items.push({ key, sig, node: make(), metas: collect }); } finally { collect = null; }
      };
      let day = null, lastKind = null;
      for (const b of turns(lines, el.fold !== false, office, allDash())) {
        lastKind = b.kind;
        const d = dayOf(b.at);
        if (d && d.key !== day) { day = d.key; put('day:' + d.key, d.label, () => h('div', { class: 'cl-day' }, d.label)); }
        put(b.kind + ':' + b.id, JSON.stringify(b), () => block(b));
      }
      if (liveRow) put('live:' + liveRow.mid, 'v', () => liveBubble(lastKind === 'gf' || lastKind === 'timer'));  // #312
      for (const p of pending) put('p:' + p.id, JSON.stringify([p.state, p.text, p.shown, p.quote]), () => pendingBubble(p));
      for (const m of outbox) {
        put('o:' + m.id, JSON.stringify([m.text, shutDown, draft, !!(stuck && stuck.waiting)]), () => h('div', { class: 'cl-turn you waiting', 'data-outbox': m.id }, who('You', 'waiting to send'), youBody(m.text),
          h('div', { class: 'cl-wait' }, shutDown ? 'Waiting to send: Varys is shut down; it goes out once you start it · '
            : stuck && stuck.waiting ? 'Waiting to send: Varys is waiting on you at a prompt (answer it at the top); it goes after · '
            : draft ? "Waiting to send: something is half-typed in Varys's prompt at the desk; it goes once that's sent or cleared · "
            : 'Waiting to send: Varys is starting · ',
          h('button', { type: 'button', class: 'cl-cancel', onclick: () => cancel(m.id) }, 'Cancel'))));
      }
      if (gfState === 'busy' && !liveRow && !(stuck && stuck.waiting)) {
        // #453: the step it is in, in the terminal's words, with how long it has run (ticks each second); the plain words when no step is open
        const act = activity;
        const bg = !!(act && act.bg && !el.url);  // #453: the screen offers "run in background" (Varys's own session only)
        put('busy', act ? act.label + '|' + act.n + '|' + bg : '', () => h('div', { class: 'cl-typing', 'data-act': act ? '1' : '' }, h('i'), h('i'), h('i'),
          act ? [h('span', { class: 'cl-now', title: act.label }, act.label), act.n > 1 ? h('span', { class: 'cl-more' }, ` +${act.n - 1} more`) : null,
            h('span', { class: 'cl-now-t' }, actTime(act)),
            bg ? h('button', { type: 'button', class: 'cl-bg', title: 'Let it keep running and let ' + (el.agentName || 'Varys') + ' carry on (Ctrl+B)',
              onclick: (e) => toBackground(e.currentTarget) }, 'Move to background') : null] : (el.busyText || 'Varys is working')));
      }
      if (!lines.length && !pending.length && !allDash().length) put('empty', '', () => h('div', { class: 'cl-empty' }, el.emptyText || 'No conversation yet. Say hello.'));
      // in place: drop what went, then each piece in its order (the ones kept mostly stay put; new ones go on the end)
      const keep = new Set(items.map(i => i.node)); keep.add(pillWrap); keep.add(stuckNode);
      for (const n of [...el.log.childNodes]) if (!keep.has(n)) n.remove();
      if (!stuckNode.hidden && el.log.firstChild !== stuckNode) el.log.prepend(stuckNode);  // (in the log only while it says something)
      let cur = stuckNode.parentNode === el.log ? stuckNode.nextSibling : el.log.firstChild;
      for (const it of items) { if (it.node === cur) cur = cur.nextSibling; else el.log.insertBefore(it.node, cur); }
      drawn = items;
      reg.clear();
      for (const it of items) for (const [k, m] of it.metas) reg.set(k, m);
      markPicked();
      if (el.log.lastChild !== pillWrap) el.log.append(pillWrap);
      if (stick) { el.log.scrollTop = el.log.scrollHeight; lastTop = el.log.scrollTop; seenId = lines.length ? lines[lines.length - 1].id : ''; }
      else if (hold && hold.n.isConnected) { el.log.scrollTop += hold.n.getBoundingClientRect().top - el.log.getBoundingClientRect().top - hold.dy; lastTop = el.log.scrollTop; }
      else { el.log.scrollTop = top; lastTop = top; }
      paintPill();
    }
    // ── #312: a reply as it is written ────────────────────────────────────────────────────────────
    // The dashboard sends "live" {mid, text, final}: everything of the reply so far. It is drawn as one piece in place of
    // the dots: the same bubble the finished reply ends as (a continuation of Varys's turn when its last block is one),
    // its newest line wiped in, a caret at the end, "writing…" for the time. Only the piece is touched, and inside it only
    // the last element: lines already drawn stay as they are. When a Varys row lands whose words are the live text
    // (or begin with them), the same render removes the piece and draws the row. A reply whose first sight is already
    // final is not drawn at all (nothing to grow: its row is on its way). Without a hook (CHAT_LIVE=off, an older Claude
    // Code) no event comes and the chat is what it was.
    let liveRow = null, liveBase = '', liveNode = null, liveRaf = 0;
    const liveDone = [];
    const liveOk = () => el.url === undefined && el.live !== false;
    const liveName = () => el.agentName || 'Varys';
    function liveBubble(cont) {
      const md = h('div', { class: 'md' }), hd = cont ? null : who(liveName(), 'writing…');
      if (hd) hd.querySelector('time').className = 'cl-writing';
      liveNode = h('div', { class: 'cl-turn gf cl-wr' + (cont ? ' cl-cont' : '') }, hd, h('div', { class: 'cl-body' }, md));
      paintLive();  // a redraw makes it afresh: with the text so far
      return liveNode;
    }
    function paintLive() {
      liveRaf = 0;
      if (!liveRow || !liveNode) return;
      const md = liveNode.querySelector('.md');
      for (const c of md.querySelectorAll('.cl-caret')) c.remove();
      const next = mdLite(liveRow.text.replace(/\s+$/, ''), links), was = [...md.children], now = [...next.children];
      const tail = (n) => (n.tagName === 'OL' || n.tagName === 'UL') && n.lastElementChild ? n.lastElementChild : n;
      now.forEach((n, i) => {
        const o = was[i];
        if (o && o.outerHTML.replace(/ class="cl-in"| cl-in/g, '') === n.outerHTML) return;  // a line already drawn: left alone (even mid-wipe)
        const grew = !o || ((n.tagName === 'OL' || n.tagName === 'UL') && o.tagName === n.tagName && n.children.length > o.children.length);
        if (grew) { const t = tail(n); t.classList.add('cl-in'); t.addEventListener('animationend', () => t.classList.remove('cl-in'), { once: true }); }
        if (o) o.replaceWith(n); else md.append(n);
      });
      for (const o of was.slice(now.length)) o.remove();
      const t = md.lastElementChild && tail(md.lastElementChild);
      if (t && !liveRow.final) t.append(h('span', { class: 'cl-caret' }));
      const w = liveNode.querySelector('.cl-writing');
      if (w) { w.textContent = liveRow.final ? hm(new Date().toISOString()) : 'writing…'; if (liveRow.final) w.className = ''; }
      follow();
    }
    function onLive(e) {
      const d = e.detail || {};
      if (!liveOk() || !d.mid || typeof d.text !== 'string' || !d.text.trim()) return;
      if (!liveRow || liveRow.mid !== d.mid) {
        if (d.final || liveDone.includes(d.mid)) return;
        if (liveRow) endLive(false);
        liveRow = { mid: d.mid, text: d.text, final: false, seenAt: Date.now() };
        liveBase = lastLines.length ? lastLines[lastLines.length - 1].id : '';
        render(lastLines);
        return;
      }
      if (d.text.length < liveRow.text.length && !d.final) return;  // an older event after a newer one
      liveRow.text = d.text; liveRow.seenAt = Date.now();
      if (d.final && !liveRow.final) { liveRow.final = true; liveRow.finalAt = Date.now(); if (el.stream !== false) refresh(); }
      if (!liveRaf) liveRaf = requestAnimationFrame(paintLive);  // new lines in one frame
    }
    function endLive(redo) {
      if (!liveRow) return;
      liveDone.push(liveRow.mid); if (liveDone.length > 8) liveDone.shift();
      liveRow = null; liveNode = null;
      if (redo !== false) { lastKey = ''; render(lastLines); }
    }
    function liveSettle(lines) {
      if (!liveRow) return;
      const want = squash(liveRow.text), now = Date.now();
      const i = liveBase ? lines.findIndex(l => l.id === liveBase) : -1;
      const fresh = i >= 0 ? lines.slice(i + 1) : liveBase ? lines.slice(-4) : lines;
      const hit = fresh.some(l => l.role === 'godfather' && l.text && squash(l.text).startsWith(want));
      if (hit || (liveRow.final && now - liveRow.finalAt > 20000) || (!liveRow.final && now - liveRow.seenAt > 150000)) {
        liveDone.push(liveRow.mid); if (liveDone.length > 8) liveDone.shift();
        liveRow = null; liveNode = null;
      }
    }
    addEventListener('gf-live', onLive);
    // the desk has no stream of its own: while this chat is on screen it holds the shared one (the phone's page has its own)
    const mountId = {};
    const liveWant = () => liveOk() && el.stream !== false && wanted() && el.log.getClientRects().length > 0;
    const streamSync = () => GF_liveStream(mountId, liveWant());
    if (liveOk() && el.stream !== false) { addEventListener('gf-line', () => { if (wanted()) refresh(); }); addEventListener('gf-stuck', () => { if (wanted()) refresh(); }); addEventListener('gf-tool', () => { if (wanted()) refresh(); }); }
    const redraw = () => { drawnCtx = ''; render(lastLines); };  // every piece afresh
    const source = () => typeof el.url === 'function' ? el.url() : (el.url || '/api/chat');
    async function refresh() {
      const src = source();
      if (!src) return;
      // a message on its way: also the ones from then on that are further back than the lines (a tab hidden a while)
      const since = el.url ? null : pending.reduce((m, p) => p.sentAt != null && (m == null || p.sentAt < m) ? p.sentAt : m, null);
      const url = since == null ? src : `${src}${src.includes('?') ? '&' : '?'}since=${encodeURIComponent(new Date(since - 5000).toISOString())}`;
      try {
        const r = await fetch(url, { cache: 'no-store' });
        const j = await r.json();
        if (src !== source()) return;  // switched to another task while this was on its way
        gfState = j.state;
        stuck = el.url ? null : j.stuck || null;  // #453: only Varys's own chat (a task's has none)
        activity = j.activity || null; activityAt = Date.now();
        paintStuck();
        if (el.state) {
          el.state.replaceChildren(h('span', { class: 'dot ' + (j.state === 'down' ? 'bad' : j.state === 'busy' ? 'warn' : 'ok') }),
            j.state === 'down' ? 'not running' : (!el.url && j.stuck && j.stuck.waiting) ? 'waiting on you' : j.state, j.context && j.context.pct != null ? ` · context ${j.context.pct}%` : '');
        }
        const lines = j.lines || [];
        lastLines = lines;
        const linksKey = JSON.stringify(j.links || {});
        links = j.links || {};
        settle(lines, j);  // a message on its way is done once it shows up in the conversation (#65)
        outbox = j.outbox || []; shutDown = !!j.shutdown; draft = !!j.draft;
        office = j.office || [];
        if (j.dash) { dash = j.dash; localDash = localDash.filter(r => r.running || !dash.some(d => d.id === r.id)); }
        liveSettle(lines);
        const key = JSON.stringify([lines.length, lines.length && lines[lines.length - 1].id, j.state, !!(stuck && stuck.waiting), activity && [activity.label, activity.n, activity.bg], liveRow && liveRow.mid, liveRow && liveRow.final, pending.map(p => p.id + p.state), linksKey.length,
          outbox.map(m => m.id), shutDown, draft, office.length && office[office.length - 1].id, allDash().map(d => d.id + (d.done || '') + (d.running ? '…' : ''))]);
        if (key !== lastKey) { lastKey = key; render(lines); }
        el.onState && el.onState(j);
        el.onLines && el.onLines(lines, j);
      } catch (e) { console.warn('chat refresh:', e); /* the next poll tries again */ }
    }
    // #80: a slash command runs on the PC; its answer shows as a Dashboard row at once (and stays: /api/chat's dash).
    // False when it isn't one of Varys's commands: the words then go to Varys as text.
    async function runSlash(text, extra) {
      const wait = { id: 'sl-wait-' + (++seq), said: text, running: true, at: new Date().toISOString(), follow: !!(extra && extra.confirmed) };
      localDash.push(wait); lastKey = ''; pinned = true; render(lastLines);
      let j;
      try { j = await post('/api/slash', { text, ...(extra || {}) }); } catch (err) { j = { error: 'Could not reach the PC' }; }
      localDash = localDash.filter(r => r !== wait);
      if (j.pass) { lastKey = ''; render(lastLines); return false; }
      if (j.row) localDash.push(j.row);
      else toast(j.error || 'That did not work', true);
      if (j.open) slashOpen(j.open, el.slash || {});
      if (j.ok && el.slash && el.slash.after) el.slash.after();
      lastKey = ''; refresh();
      return true;
    }
    const slashCtx = {
      open: (go) => slashOpen(go, el.slash || {}),
      act: async (action, id, needsText, prompt) => { if (await act(action, id, needsText, prompt)) { el.slash && el.slash.after && el.slash.after(); refresh(); } },
      confirm: (row) => runSlash(row.said, { confirmed: row.id }),
      dismiss: async (row) => { await post('/api/slash', { dismiss: row.id }); lastKey = ''; refresh(); },
    };
    async function send(e) {
      e && e.preventDefault();
      if (el.attach) await el.attach.ready();
      const text = el.attach ? el.attach.text(el.input.value) : el.input.value.trim();  // with a line per picture (#64)
      if (!text) return;
      const plain = el.menu ? el.menu.takePlain() : false;  // Esc, or "send as text" in the menu (#80)
      el.input.value = ''; el.attach && el.attach.clear();
      el.onValue && el.onValue();  // #310: the box's text changed under it (a phone's box shrinks back to one line)
      if (!plain && !el.url && /^\s*(\/|q\s+(done-approve|send-back)\b)/i.test(text) && await runSlash(text)) return;
      const rm = bar ? bar.get() : null;  // #297: what it answers
      if (rm) bar.set(null, false);
      const p = { id: ++seq, text, key: squash(text), sentAt: null, shown: Date.now(), seen: Date.now(), state: 'sending',
        replyTo: rm, reply: replyWire(rm), quote: rm ? metaQuote(rm) : null };
      pending.push(p); lastKey = ''; pinned = true;  // sending jumps to your message
      render(lastLines);  // #201: your bubble at once, drawn with the lines already here; no read before the send
      await deliver(p, false);
    }
    const dismiss = (p) => { pending = pending.filter(q => q !== p); lastKey = ''; render(lastLines); refresh(); };
    // Resend (#65, choice 2A): the bubble stays where it is and goes back to "sending…"; if the first copy turns up
    // late after all, either copy clears it (both then show in the history).
    function resend(p) { p.state = 'sending'; p.seen = Date.now(); lastKey = ''; render(lastLines); deliver(p, true); }
    async function copy(p, btn) {
      try {
        if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(p.text);
        else {  // plain http on another device: the old way, inside the dialog (a modal makes the page inert)
          const ta = h('textarea', { style: 'position:fixed;opacity:0' }); ta.value = p.text; el.log.append(ta); ta.select();
          const ok = document.execCommand('copy'); ta.remove();
          if (!ok) throw new Error('copy');
        }
        if (btn) btn.textContent = 'Copied';
      } catch (err) { if (btn) btn.textContent = 'Copy failed'; }
    }
    async function deliver(p, again) {
      try {
        const j = await post('/api/chat', p.reply ? { text: p.text, reply: p.reply } : { text: p.text });
        if (!j.ok) {
          if (again) { p.state = 'unconf'; toast(j.error || 'Not sent', true); }
          else { pending = pending.filter(q => q !== p); el.input.value = p.text; el.onValue && el.onValue(); if (bar && p.replyTo) bar.set(p.replyTo); toast(j.error || 'Not sent', true); }
        } else if (j.queued) pending = pending.filter(q => q !== p);  // it waits in the outbox, shown below (#51)
        else {
          // the PC's time it was typed and the text as the chat shows it (masked): compare like with like
          if (j.text) p.key = squash(j.text);
          if (p.sentAt == null) p.sentAt = j.at ? Date.parse(j.at) : Date.now();
        }
      } catch (err) {
        if (again) p.state = 'unconf';
        else { pending = pending.filter(q => q !== p); el.input.value = p.text; el.onValue && el.onValue(); if (bar && p.replyTo) bar.set(p.replyTo); }
        toast('Could not reach the PC', true);
      }
      lastKey = ''; refresh(); setTimeout(refresh, 1200);
    }
    async function cancel(id) {
      const j = await post('/api/chat/cancel', { id });
      if (!j.ok) toast(j.error || 'Not cancelled', true);
      lastKey = ''; refresh();
    }
    if (el.form) {
      el.form.addEventListener('submit', send);
      // Enter sends, Shift+Enter is a new line; a phone's box (enterSends: false, #310) takes Enter as a new line and
      // only its Send button sends
      if (el.enterSends !== false) el.input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) send(e);
      });
    }
    // #297: ↩ Reply; a tap on a phone shows it; a message pulled right answers it; Alt+↑ / Alt+↓ in the box pick one
    if (onReply) {
      const coarse = () => matchMedia('(hover: none)').matches;
      el.log.addEventListener('click', (e) => {
        const b = e.target.closest('.cl-rb');
        if (b) {  // (inside a fold's summary too: it answers, it doesn't open or close the fold)
          e.preventDefault(); e.stopPropagation();
          const m = reg.get((b.closest('.cl-r') || {}).dataset.rk);
          if (m) reply(m);
          return;
        }
        if (!coarse() || e.target.closest('a, button, summary, input, textarea, select, .cl-fold-rows details')) return;
        const n = e.target.closest('.cl-r');
        actKey = n && n.dataset.rk !== actKey ? n.dataset.rk : null;
        markPicked();
      });
      let sw = null;
      el.log.addEventListener('touchstart', (e) => {
        const t = e.touches[0];
        sw = null;
        if (e.touches.length !== 1 || !t || t.clientX < 28 || e.target.closest('.cl-rb, a, button, textarea')) return;  // the edge: back
        const n = e.target.closest('.cl-r');
        if (n) sw = { n, key: n.dataset.rk, mv: n.closest('.cl-turn, .cl-bg, .cl-brief') || n, x: t.clientX, y: t.clientY, on: false, dx: 0 };
      }, { passive: true });
      el.log.addEventListener('touchmove', (e) => {
        const t = e.touches[0];
        if (!sw || !t) return;
        const dx = t.clientX - sw.x, dy = t.clientY - sw.y;
        if (!sw.on) {
          if (Math.abs(dy) > 10 && Math.abs(dy) >= Math.abs(dx)) { sw = null; return; }  // a scroll
          if (dx < 12 || dx < Math.abs(dy) * 1.4) return;
          sw.on = true; sw.mv.classList.add('cl-swipe');
        }
        sw.dx = Math.max(0, Math.min(dx, 96));
        sw.mv.style.transform = `translateX(${Math.round(sw.dx * 0.8)}px)`;
        sw.mv.style.setProperty('--sw', Math.min(1, sw.dx / SWIPE_AT).toFixed(2));
        sw.mv.classList.toggle('cl-go', sw.dx >= SWIPE_AT);
      }, { passive: true });
      const swipeEnd = () => {
        const s = sw; sw = null;
        if (!s || !s.on) return;
        const m = reg.get(s.key);
        s.mv.classList.add('cl-back'); s.mv.classList.remove('cl-go'); s.mv.style.transform = ''; s.mv.style.removeProperty('--sw');
        setTimeout(() => s.mv.classList.remove('cl-swipe', 'cl-back'), 220);
        if (s.dx >= SWIPE_AT && m) { if (navigator.vibrate) navigator.vibrate(8); reply(m); }
      };
      el.log.addEventListener('touchend', swipeEnd, { passive: true });
      el.log.addEventListener('touchcancel', () => { sw && sw.mv.style.removeProperty('transform'); sw && sw.mv.classList.remove('cl-swipe', 'cl-go'); sw = null; }, { passive: true });
      const box = el.replyInput || el.input;
      if (box) box.addEventListener('keydown', (e) => {
        if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown')) return;
        const seen = new Set(), list = [...el.log.querySelectorAll('.cl-r')]
          .filter(n => n.getClientRects().length && !seen.has(n.dataset.rk) && seen.add(n.dataset.rk));  // on show, once each
        if (!list.length) return;
        e.preventDefault();
        const cur = replyGet(), up = e.key === 'ArrowUp';
        let i = cur ? list.findIndex(n => n.dataset.rk === cur.key) : -1;
        if (i < 0) { if (!up) return; i = list.length; }
        i += up ? -1 : 1;
        if (i >= list.length) { onReply(null); markPicked(); return; }  // past the newest: no reply
        const n = list[Math.max(0, i)];
        reply(reg.get(n.dataset.rk));
        n.scrollIntoView({ block: 'nearest' });
      });
    }
    const wanted = () => !document.hidden && (!el.active || el.active());
    if (wanted()) refresh();
    // poll while the page is on screen (and, for a task's chat, while it's open); a hidden tab costs
    // nothing and catches up when shown. #201, el.quick (the desk's chat): every second while Varys works or a
    // message is on its way, so its reply shows sooner (the server reads only what was appended); else every 2.5 s
    let polling = false;
    const poll = () => setTimeout(() => {
      streamSync();
      if (wanted() && !polling) { polling = true; refresh().finally(() => { polling = false; }); }
      poll();
    }, el.quick && (gfState === 'busy' || pending.length || outbox.length) ? 1000 : 2500);
    poll();
    document.addEventListener('visibilitychange', () => { streamSync(); if (wanted()) refresh(); });
    streamSync();
    // the reader's place, to keep it when the log moves (#201: the large chat back into the side): the message at the
    // top of the view and how far down it sits, or null while following the newest
    const place = () => {
      if (pinned) return null;
      const top = el.log.getBoundingClientRect().top;
      const n = [...el.log.children].find(c => c !== pillWrap && c !== stuckNode && c.getBoundingClientRect().bottom > top + 1);
      return n ? { n, dy: n.getBoundingClientRect().top - top } : null;
    };
    const keepPlace = (pl) => {
      if (!pl || !pl.n.isConnected) { pinned = true; follow(); return; }
      el.log.scrollTop += pl.n.getBoundingClientRect().top - el.log.getBoundingClientRect().top - pl.dy;
      pinned = gap() < AT_END; lastTop = el.log.scrollTop; paintPill();
    };
    return { refresh, redraw, place, keepPlace, pin: () => { pinned = true; follow(); }, markPicked, pinned: () => pinned,
      // #297: what is being answered, and taking it (a phone's message typed offline keeps it)
      reply: { get: replyGet, set: (m) => (bar ? bar.set(m) : onReply && onReply(m)), take: () => { const m = bar ? bar.get() : null; if (m) bar.set(null, false); return replyWire(m); } },
      reset: () => { liveRow = null; liveNode = null; lastKey = ''; pinned = true; pill.hidden = true; seenId = ''; gfState = 'idle'; actKey = null; openFolds.clear(); el.log.replaceChildren(); reg.clear(); drawn = []; lastLines = []; } };
  }

  // The chat as a roomy popup, opened from a Varys card (dockHost) that shows the latest reply and
  // how many are new. Returns { open, close } so a page can open it from elsewhere (the 3D monolith).
  const plain = (t) => String(t || '').replace(/```[\s\S]*?```/g, ' ').replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/[*_`#>|]/g, '').replace(/\s+/g, ' ').trim();
  // ── the call and dictation, on the desk as on the phone (#307): the same call screen (godfather-call.js, loaded on the
  // first use), the same settings (Settings › Phone › Calls) and the same weekly cap; a pop-up only when the mic is blocked ──
  const VSVG = { call: '<path d="M6.6 3.8 9 3.3l1.8 4.3-2 1.5a11 11 0 0 0 6.1 6.1l1.5-2 4.3 1.8-.5 2.4c-.2 1-1.1 1.6-2.1 1.6C10.8 18.9 5.1 13.2 5 6c0-1 .6-1.9 1.6-2.2z"/>',
    mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0"/><path d="M12 17.5V21"/>' };
  const vicon = (k) => { const e = h('span', { class: 'vi' }); e.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${VSVG[k]}</svg>`; return e.firstChild; };
  let callLoad = null;
  function loadCall() {
    if (window.GFCall) return Promise.resolve();
    callLoad = callLoad || new Promise((res, rej) => { const sc = document.createElement('script'); sc.src = '/call.js'; sc.onload = res; sc.onerror = () => { callLoad = null; rej(new Error('load')); }; document.head.append(sc); });
    return callLoad;
  }
  async function startCall(o) {
    try { await loadCall(); } catch (e) { toast('The call mode didn’t load', true); return; }
    if (window.GFCall.active()) return;
    let hello = {};
    try { hello = await (await fetch('/api/m/hello', { cache: 'no-store' })).json(); } catch (e) { /* the defaults */ }
    let lang = null; try { lang = JSON.parse(localStorage.getItem('gf-call-lang')); } catch (e) { /* */ }
    window.GFCall.start({ name: hello.name || 'Varys', lang: lang || (hello.call || {}).lang || 'en-US', settings: hello.call || {}, stream: true,
      onType: (o && o.onType) || null });
  }
  async function dictateInto(input, btn) {
    try { await loadCall(); } catch (e) { toast('Dictation didn’t load', true); return; }
    window.GFCall.dictate(input, btn, { placeholder: input.placeholder });
  }
  const micBtn = (input) => { const b = h('button', { type: 'button', class: 'gfc-mic', 'aria-label': 'Dictate a message', title: 'Dictate a message', 'aria-pressed': 'false' }, vicon('mic')); b.addEventListener('click', () => dictateInto(input, b)); return b; };
  const callBtn = (onType, before) => { const b = h('button', { type: 'button', class: 'gfc-call', 'aria-label': 'Call Varys', title: 'Call: it speaks, you talk' }, vicon('call'));
    b.addEventListener('click', () => { if (before) before(); startCall({ onType }); }); return b; };

  function mountChatPopup(dockHost, opts) {
    opts = opts || {};
    if (!document.getElementById('gf-chat-css')) document.head.prepend(h('style', { id: 'gf-chat-css' }, CHAT_CSS));
    const store = { get: () => { try { return localStorage.getItem('gf-chat-seen'); } catch (e) { return null; } },
      set: (v) => { try { localStorage.setItem('gf-chat-seen', v); } catch (e) { /* private window */ } } };
    const log = h('div', { id: 'chat-log', class: 'gfc-log', 'aria-live': 'polite' });
    let place = null;
    const mark = () => { place = dlg.open ? chat.place() : null; };
    const input = h('textarea', { id: 'chat-input', rows: 2, placeholder: 'Message Varys (Enter sends, Shift+Enter for a new line, Alt+↑ replies to a message, / for commands)',
      'aria-label': 'Message Varys' });
    const form = h('form', { id: 'chat-form', class: 'gfc-send' });
    const att = attachable(form, input);  // #64: a picture by paste, drop or the attach button
    form.append(att.row, att.btn, input, micBtn(input), h('button', { type: 'submit' }, 'Send'));
    const state = h('span', { id: 'chat-state', class: 'st' });
    const key = (c, label) => h('span', {}, h('i', { style: `background:var(${c})` }), label);
    const hd = h('div', { class: 'gfc-hd' },
      h('div', { class: 't' }, h('b', {}, 'Varys'), state),
      h('div', { class: 'gfc-key', 'aria-hidden': 'true' }, key('--c-gf', 'Varys'), key('--c-you', 'you'), key('--c-timer', 'timer'), key('--c-step', 'steps')),
      callBtn(() => open(), () => { if (dlg.open) dlg.close(); }),
      opts.fill ? h('button', { type: 'button', class: 'gfc-x gfc-big', 'aria-label': 'Open the chat large', title: 'Open the chat large', onclick: () => open(true) }, '⤢') : null,
      h('button', { type: 'button', class: 'gfc-x', 'aria-label': 'Close the chat', onclick: () => { mark(); dlg.close(); } }, '×'));
    const dlg = h('dialog', { id: 'gf-chat', class: 'gf-chat', 'aria-label': 'Chat with Varys' }, hd, log, form);
    document.body.append(dlg);
    const fitInput = growBox(input);
    const dkState = h('span'), dkLast = h('span', { class: 'dk-last' }, 'No conversation yet.'), dkNew = h('span', { class: 'dk-new' });
    const dock = h('button', { type: 'button', class: 'gf-dock', 'aria-haspopup': 'dialog', onclick: () => open() },
      h('span', { class: 'dk-hd' }, h('b', {}, 'Varys'), dkState), dkLast,
      h('span', { class: 'dk-reply' }, h('span', {}, 'Open the chat to read and reply'), dkNew));
    // #132, fill: the 3D view's side has room since its lists became buttons, so the conversation itself sits there (its
    // header, the log, the box); ⤢ opens it large in the popup, the same nodes moved over, and back when it closes
    const fill = opts.fill ? h('div', { class: 'gf-chat-fill', 'aria-label': 'Chat with Varys' }) : null;
    if (fill) {
      fill.append(hd, log, form);
      dockHost.replaceChildren(fill);
      // #201: back in the side with what was typed (the box moves with it) and the reader's place (× and Esc mark it
      // while the log is still on show; closed any other way, it follows the newest)
      dlg.addEventListener('cancel', mark);
      dlg.addEventListener('close', () => { fill.append(hd, log, form); chat.keepPlace(place); place = null; });
    } else dockHost.replaceChildren(dock);
    // #80: "/" in either box opens the menu of Varys's commands; state() lists the tasks a command can take
    const menu = slashMenu(input, { state: opts.state, submit: () => form.requestSubmit() });
    let forcePlain = false;  // the box under the card chose "send as text"
    // The classic view (#51): a box under the card to write straight away; sending opens the chat to show it.
    let inline = null;
    if (opts.inline) {
      inline = h('textarea', { id: 'dock-input', rows: 1, placeholder: 'Message Varys (/ for commands)', 'aria-label': 'Message Varys' });
      const iform = h('form', { class: 'gf-dock-send', id: 'dock-form' });
      const datt = attachable(iform, inline);
      iform.append(datt.row, datt.btn, inline, micBtn(inline), callBtn(() => open()), h('button', { type: 'submit' }, 'Send'));
      const dmenu = slashMenu(inline, { state: opts.state, submit: () => iform.requestSubmit() });
      iform.addEventListener('submit', async (e) => {
        e.preventDefault();
        await datt.ready();
        const t = datt.text(inline.value);
        if (!t) return;
        forcePlain = dmenu.takePlain();
        inline.value = ''; inline.style.height = 'auto'; datt.clear(); input.value = t; fitInput();
        open(); form.requestSubmit();
      });
      inline.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); iform.requestSubmit(); } });
      growBox(inline);
      dockHost.append(iform);
    }
    let lines = [], seen = store.get();
    const gfLines = () => lines.filter(l => l.role === 'godfather');
    const markSeen = () => { const g = gfLines(); if (g.length) { seen = g[g.length - 1].id; store.set(seen); } dkNew.textContent = ''; };
    const set = (e, v) => { if (e.textContent !== v) e.textContent = v; };
    // keep (#418, vim's i): the box only takes the focus; the thread stays where the reader has it (back at the place it was
    // left when it moves into the popup or the popup opens afresh), and follows the newest only if it was at the bottom
    function open(large, keep) {
      const was = keep ? (dlg.open || fill ? chat.place() : place) : null, hold = keep && !chat.pinned();
      place = null;
      if (fill && large && !dlg.open) dlg.append(hd, log, form);
      if ((!fill || large) && !dlg.open) dlg.showModal();
      if (hold) chat.keepPlace(was); else chat.pin();
      markSeen();
      // #201: the box at once (a dialog first focuses its first button, ×: a Space typed straight away closed the chat),
      // and again once laid out
      input.focus({ preventScroll: true });
      setTimeout(() => input.focus({ preventScroll: true }), 30);
    }
    dlg.addEventListener('close', markSeen);
    const chat = mountChat({ log, form, input, state, attach: att, quick: true, onValue: fitInput, onState: opts.onState,
      menu: { takePlain: () => { const p = forcePlain || menu.takePlain(); forcePlain = false; return p; } },
      slash: { after: opts.after, openTask: opts.open, state: opts.state }, onLines: (ls, j) => {
      lines = ls;
      const g = gfLines(), last = g[g.length - 1];
      set(dkLast, last ? plain(last.text) : 'No conversation yet. Say hello.');
      set(dkState, (j.state === 'down' ? 'not running' : j.stuck && j.stuck.waiting ? 'waiting on you' : j.state === 'busy' ? 'working…' : 'idle')
        + (j.context && j.context.pct != null ? ` · context ${j.context.pct}%` : '') + (last && last.at ? ' · ' + hm(last.at) : ''));
      if (dlg.open || (fill && !document.hidden)) markSeen();
      else { const i = g.findIndex(l => l.id === seen); set(dkNew, seen && i >= 0 && g.length - 1 - i > 0 ? `${g.length - 1 - i} new` : ''); }
    } });
    chatDraftFn = (text) => { input.value = text; fitInput(); open(); setTimeout(() => { input.focus(); input.setSelectionRange(text.length, text.length); }, 40); };
    return { open, close: () => dlg.close(), focus: () => (inline || input).focus(), chat };
  }
  // ── slash commands (#80) ──────────────────────────────────────────────────────────────────────
  // Typing "/" in a Varys box (the
  // chat, the classic view's box under its card, a task's box) opens a menu of Varys's own commands (GET /api/slash:
  // one table, opq_slash). They run on the PC (POST /api/slash), through the same q commands the buttons run, and answer
  // in the chat as a Dashboard row, kept, so a reload and another device show it too. Anything else goes to Varys as
  // text, typed in as "[chat] /…" so Claude Code never runs it as one of its own commands (what swallowed /feedback).
  const SLASH_CSS = `
.sl-host { position: relative; }
.sl-menu { position: absolute; left: 0; right: 0; bottom: calc(100% + 6px); z-index: 70; max-height: min(340px, 52vh); overflow-y: auto;
  background: var(--panel, var(--bg)); color: var(--ink); border: 1px solid var(--line); border-radius: 12px; box-shadow: 0 10px 32px rgba(0, 0, 0, .18);
  padding: 4px; font: 13px/1.35 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; text-align: left; }
.sl-menu[hidden] { display: none; }
.sl-hd { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; padding: 5px 8px 6px; font-size: 11.5px; color: var(--muted); }
.sl-hd b { font-weight: 600; color: var(--ink); font-size: 12px; overflow-wrap: anywhere; }
.sl-hd span { white-space: nowrap; }
.sl-grp { padding: 6px 8px 2px; font-size: 10.5px; font-weight: 600; letter-spacing: .07em; text-transform: uppercase; color: var(--muted); }
.sl-opt { display: grid; grid-template-columns: minmax(7.5em, auto) minmax(0, 1fr) auto; align-items: baseline; gap: 2px 10px; padding: 6px 8px;
  border-radius: 8px; cursor: pointer; min-width: 0; }
.sl-opt[aria-selected="true"] { background: color-mix(in srgb, var(--c-you, #2f5bd3) 13%, transparent); }
.sl-opt:hover { background: color-mix(in srgb, var(--ink) 6%, transparent); }
.sl-opt[aria-selected="true"]:hover { background: color-mix(in srgb, var(--c-you, #2f5bd3) 16%, transparent); }
.sl-name { font: 600 12.5px var(--mono, ui-monospace, monospace); color: var(--ink); white-space: nowrap; }
.sl-name i { font-style: normal; font-weight: 400; color: var(--muted); }
.sl-what { min-width: 0; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sl-opt.task { grid-template-columns: minmax(2.6em, auto) minmax(0, 1fr) auto; }
.sl-opt.task .sl-what { color: var(--ink); }
.sl-tail { display: flex; gap: 5px; align-items: center; white-space: nowrap; }
.sl-chip { font-size: 11px; border-radius: 999px; padding: 0 7px; background: var(--chip, color-mix(in srgb, var(--ink) 7%, transparent)); color: var(--muted); }
.sl-chip.risky { background: var(--bad, #c0392b); color: #fff; }
.sl-opt.text { grid-template-columns: minmax(0, 1fr) auto; border-top: 1px dashed var(--line); border-radius: 0 0 8px 8px; margin-top: 3px; }
.sl-opt.text .sl-what { color: var(--ink); white-space: normal; overflow-wrap: anywhere; }
.sl-tap { display: none; }
.sl-menu kbd { font: 11px var(--mono, ui-monospace, monospace); border: 1px solid var(--line); border-bottom-width: 2px; border-radius: 5px; padding: 0 5px; color: var(--muted); }
@media (max-width: 560px), (pointer: coarse) {
  .sl-menu { max-height: min(400px, 58vh); }
  .sl-opt { grid-template-columns: minmax(0, 1fr) auto; min-height: 44px; align-content: center; padding: 8px 10px; }
  .sl-opt .sl-name { grid-column: 1; } .sl-opt .sl-what { grid-column: 1; white-space: normal; }
  .sl-opt .sl-tail { grid-column: 2; grid-row: 1 / span 2; }
  .sl-opt.task { grid-template-columns: auto minmax(0, 1fr) auto; } .sl-opt.task .sl-name { grid-column: 1; } .sl-opt.task .sl-what { grid-column: 2; }
  .sl-opt.task .sl-tail { grid-column: 3; grid-row: 1; }
  .sl-keys, .sl-opt .sl-tail kbd { display: none; } .sl-tap { display: inline; }
}
/* the answers: a Dashboard row under your words */
.cl-dash-pair { display: flex; flex-direction: column; gap: 8px; }
.cl-turn.you.slash .cl-body { font-family: var(--mono, ui-monospace, monospace); font-size: 13px; }
.cl-dash { font-size: 13px; line-height: 1.5; padding: 9px 13px 10px; border-left: 3px solid var(--c-step); border-radius: 4px 10px 10px 4px;
  background: color-mix(in srgb, var(--c-step) 8%, transparent); color: var(--ink); display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.cl-dash.bad { border-left-color: var(--warn, #b7791f); }
.cl-dash-hd { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; font-size: 12px; color: var(--muted); }
.cl-dash-hd .cl-tag { color: var(--c-step); margin-right: 0; }
.cl-dash-hd code { margin-left: auto; font: 11.5px var(--mono, ui-monospace, monospace); color: var(--muted); }
.cl-dash-out { white-space: pre-wrap; overflow-wrap: anywhere; }
.cl-dash.bad .cl-dash-out { color: color-mix(in srgb, var(--warn, #b7791f) 55%, var(--ink)); }
.cl-dash-pre { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/1.45 var(--mono, ui-monospace, monospace); max-height: 16em; overflow: auto; }
.cl-dash-btns { display: flex; flex-wrap: wrap; gap: 6px; }
.cl-dash-btns button, .cl-dn button { font: inherit; font-size: 12.5px; padding: 3px 11px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel, var(--bg));
  color: var(--ink); cursor: pointer; }
.cl-dash-btns button.primary, .cl-dn button.primary { background: var(--ink); color: var(--bg); border-color: var(--ink); }
.cl-dash-btns button:disabled, .cl-dn button:disabled { opacity: .5; cursor: default; }
.cl-dn-list { display: flex; flex-direction: column; }
.cl-dn { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 2px 8px; align-items: center; padding: 6px 0; border-top: 1px solid var(--line); }
.cl-dn:first-child { border-top: 0; }
.cl-dn .id { font: 12px var(--mono, ui-monospace, monospace); color: var(--muted); white-space: nowrap; }
.cl-dn .t { min-width: 0; overflow-wrap: anywhere; } .cl-dn .t .sl-chip { margin-right: 6px; }
.cl-dn .b { display: flex; gap: 5px; }
.cl-confirm-ask { font-weight: 650; font-size: 13.5px; }
.cl-cstep { padding-left: 10px; border-left: 2px solid var(--bad, #c0392b); overflow-wrap: anywhere; }
.cl-cstep .m { font-size: 12px; color: var(--muted); }
.cl-cstep .st-cat { font-size: 10.5px; text-transform: uppercase; letter-spacing: .05em; font-weight: 700; color: var(--bad, #c0392b); margin-right: 6px; }
.cl-cdone { font-size: 12.5px; color: var(--muted); }
.cl-help { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 2px 12px; }
.cl-help code { font: 12px var(--mono, ui-monospace, monospace); white-space: nowrap; }
.cl-help .g { grid-column: 1 / -1; margin-top: 4px; font-size: 10.5px; font-weight: 600; letter-spacing: .07em; text-transform: uppercase; color: var(--muted); }
.cl-help span { color: var(--muted); }
@media (max-width: 560px) { .cl-dn { grid-template-columns: auto minmax(0, 1fr); } .cl-dn .b { grid-column: 1 / -1; } .cl-dash-hd code { margin-left: 0; } }
.tp-slash { margin: 0 0 8px; position: relative; }
.tp-slash .tp-slash-x { position: absolute; top: 6px; right: 6px; border: 0; background: none; color: var(--muted); font-size: 16px; cursor: pointer; line-height: 1; }
`;
  const slashCss = () => { if (!document.getElementById('gf-slash-css')) document.head.prepend(h('style', { id: 'gf-slash-css' }, SLASH_CSS)); };
  let slashTable = null;
  const slashCommands = () => slashTable || (slashTable = fetch('/api/slash', { cache: 'no-store' }).then(r => r.json())
    .then(j => j.commands || []).catch(() => { slashTable = null; return []; }));
  // The tasks the menu offers for N: what the command can act on right now, from the state the page already has.
  const WAITING_ST = ['inbox', 'planning', 'plan_ready', 'ready'];
  const ST_WORD = { inbox: 'new', planning: 'planning', plan_ready: 'plan to approve', ready: 'up next', running: 'running', parked: 'waits on you',
    done: 'done', dropped: 'dropped' };
  const slashTasks = (S) => (S && S.tasks || []).slice().sort((a, b) => (a.prio - b.prio) || (b.id - a.id));
  const asCand = (t, chip) => ({ id: String(t.id), title: t.title, chip: chip || ST_WORD[t.status] || t.status, prio: t.prio });
  const SLASH_PICKS = {
    // only what an Approve button would approve right now: the Needs rows (a question only for its steps)
    approve: (S) => (((S || {}).needs_view || {}).rows || []).filter(r => r.kind !== 'question' || r.steps)
      .map(r => ({ id: r.task ? String(r.task) : `need ${r.need}`, title: r.ask || r.title, chip: r.kind === 'to-do' ? 'your to-do' : r.kind, risky: r.risk === 'wide' || ['production', 'data', 'send', 'share', 'credential', 'payment', 'delete'].includes(r.kind), prio: r.prio })),
    now: (S) => slashTasks(S).filter(t => ['inbox', 'ready', 'plan_ready'].includes(t.status)).map(t => asCand(t)),
    hold: (S) => slashTasks(S).filter(t => WAITING_ST.includes(t.status) && !t.held).map(t => asCand(t)),
    release: (S) => slashTasks(S).filter(t => WAITING_ST.includes(t.status) && (t.held || t.hands === 'mine')).map(t => asCand(t, t.held ? 'on hold' : 'yours')),
    plan: (S) => slashTasks(S).filter(t => t.plan_summary || t.plan_path).map(t => asCand(t)),
  };
  const PICK_HEAD = { approve: 'waiting on your yes', now: 'not started yet', hold: 'not started, not held', release: 'on hold', plan: 'with a plan' };
  const NUM_RE = /^(?:#\s*)?(\d+)\b/, NEED_RE = /^(?:need\s*#?\s*|n)(\d+)\b/i;

  // slashMenu(textarea, {task(), state(), submit(), host}): the "/" menu on one box. task(): the task a task's box is
  // about (its commands then act on it); state(): the page's last /api/state; submit(): send what's in the box. Keys:
  // ↑ ↓ choose, Tab fills in, Enter runs (or fills in what's still missing), Esc sends the words as plain text. Taps
  // work the same. Returns {takePlain()}: whether the box's words go to Varys as text (Esc, or "send as text").
  function slashMenu(ta, o = {}) {
    slashCss();
    const host = o.host || ta.closest('form') || ta.parentElement;
    host.classList.add('sl-host');
    const id = 'sl-' + Math.random().toString(36).slice(2, 9);
    const list = h('div', { class: 'sl-menu', id, role: 'listbox', 'aria-label': 'Varys commands', hidden: true });
    host.append(list);
    ta.setAttribute('role', 'combobox'); ta.setAttribute('aria-autocomplete', 'list'); ta.setAttribute('aria-controls', id);
    ta.setAttribute('aria-expanded', 'false');
    let cmds = [], items = [], active = 0, moved = false, plain = false, open = false, fetched = null, fetchedAt = 0, fill = false;
    slashCommands().then(c => { cmds = c; if (document.activeElement === ta) draw(); });
    const scope = () => (o.task ? o.task() : null);
    function state() {
      const s = o.state ? o.state() : null;
      if (s) return s;
      if (!fetched || Date.now() - fetchedAt > 10000) {  // no page state to hand (a page without one): read it once
        fetchedAt = Date.now();
        fetch('/api/state', { cache: 'no-store' }).then(r => r.json()).then(j => { if (!j.error) { fetched = j; if (open) draw(); } }).catch(() => {});
      }
      return fetched;
    }
    function read() {
      const m = /^\s*\/(\S*)(\s+([\s\S]*))?$/.exec(ta.value);
      return m ? { name: m[1].toLowerCase(), spaced: m[2] != null, rest: m[3] || '', raw: ta.value.trim() } : null;
    }
    const pool = () => cmds.filter(c => scope() == null || c.task);
    function runnable(r) {
      const c = pool().find(x => x.name === r.name);
      if (!c) return false;
      if (scope() != null) return true;
      if (!c.args) return !r.rest.trim();
      if (c.args === 'text') return !!r.rest.trim();
      return NUM_RE.test(r.rest.trim()) || (c.name === 'approve' && NEED_RE.test(r.rest.trim()));
    }
    const short = (s) => (s.length > 40 ? s.slice(0, 39) + '…' : s);
    // a phone has no keys: the same hint in taps
    const tapHint = (k) => /runs it/.test(k) ? 'Send runs it' : /fills in its number/.test(k) ? 'tap a task' : /sends it/.test(k) ? 'Send sends it as text'
      : /^needs /.test(k) ? k : 'tap one';
    function build() {
      const r = read(), task = scope();
      if (!r || plain) return null;
      const say = { type: 'text', label: task != null ? `Say “${short(r.raw)}” to Varys about #${task}` : `Send “${short(r.raw)}” to Varys as text` };
      const none = { head: [`No Varys command called /${r.name}`, 'Enter sends it as text'], items: [{ ...say, key: 'Enter' }] };
      if (!r.spaced) {
        const hits = pool().filter(c => c.name.startsWith(r.name));
        if (!hits.length) return r.name ? none : null;
        const head = task != null ? [`For #${task}`, 'Enter runs it'] : !r.name ? ['Varys commands · run here, no reply needed', '↑↓ choose · Tab fill in · Esc plain text']
          : [hits.length === 1 && hits[0].pick ? `/${hits[0].name} · ${PICK_HEAD[hits[0].pick]}` : `/${r.name}…`, hits.length === 1 && hits[0].pick ? 'Enter on a task fills in its number' : '↑↓ choose · Esc plain text'];
        const tail = r.name ? { ...say, key: 'Esc' } : { type: 'text', label: task != null ? `Anything else is said to Varys about #${task}` : 'Anything else goes to Varys as text', key: 'Enter' };
        return { head, groups: !r.name && task == null, items: [...hits.map(c => ({ type: 'cmd', c })), tail] };
      }
      const c = pool().find(x => x.name === r.name);
      if (!c) return none;
      const rest = r.rest.trim();
      if (task == null && c.pick && !c.args.startsWith('text')) {
        const all = (SLASH_PICKS[c.pick] || (() => []))(state());
        const want = NEED_RE.exec(rest) ? 'need ' + NEED_RE.exec(rest)[1] : (NUM_RE.exec(rest) || [])[1];
        const words = !want && rest ? rest.toLowerCase() : '';
        const done = !!want && (rest.length > want.replace('need ', '').length + (rest.startsWith('#') ? 1 : 0) || all.some(x => x.id === want));
        let cands = all.filter(x => !want || (done ? x.id === want : x.id.startsWith(want) || x.id === 'need ' + want))
          .filter(x => !words || String(x.title).toLowerCase().includes(words)).slice(0, 12);
        if (done && !cands.length) cands = [{ id: want, title: c.name === 'approve' ? `isn't waiting on an approval; q says why` : 'not in the list; q says if it can', chip: '?', none: true }];
        const head = done ? [`/${c.name} ${want}`, 'Enter runs it'] : [`/${c.name} · ${PICK_HEAD[c.pick]}`, cands.length ? 'Enter on a task fills in its number' : 'nothing to offer'];
        // fill: a number typed only in part ("3" with #31 offered): Enter fills the task shown, never runs the part
        return { head, items: [...cands.map(x => ({ type: 'task', c, x })), { ...say, key: 'Esc' }], pinned: done ? 0 : null, fill: !done && cands.length > 0 };
      }
      // argless (words after it make it a sentence), /add, or a task's box: what Enter does
      const sentence = !c.args && rest && task == null;
      return { head: [`/${c.name}${task == null && c.args ? ' ' + c.args : ''}`, sentence ? 'Enter sends it to Varys as text' : runnable(r) ? 'Enter runs it' : `needs ${c.args}`],
        items: sentence ? [{ ...say, key: 'Enter' }] : [{ type: 'cmd', c, info: true }, { ...say, key: 'Esc' }] };
    }
    function close() {
      open = false; list.hidden = true; ta.setAttribute('aria-expanded', 'false'); ta.removeAttribute('aria-activedescendant');
    }
    function draw() {
      const b = build();
      if (!b) { items = []; fill = false; return close(); }
      items = b.items; fill = !!b.fill;
      if (b.pinned != null && !moved) active = b.pinned;
      if (active >= items.length) active = 0;
      const out = [h('div', { class: 'sl-hd', role: 'presentation' }, h('b', {}, b.head[0]), h('span', { class: 'sl-keys' }, b.head[1]),
        h('span', { class: 'sl-tap' }, tapHint(b.head[1])))];
      let grp = null;
      items.forEach((it, i) => {
        if (b.groups && it.type === 'cmd' && it.c.group !== grp) { grp = it.c.group; out.push(h('div', { class: 'sl-grp', role: 'presentation' }, grp === 'do' ? 'Do' : 'Look')); }
        const task = scope();
        const kids = it.type === 'cmd'
          ? [h('span', { class: 'sl-name' }, '/' + it.c.name, task == null && it.c.args ? h('i', {}, ' ' + it.c.args) : (task != null && /\[/.test(it.c.args) ? h('i', {}, ' ' + it.c.args.replace(/^N\s*/, '')) : null)),
            h('span', { class: 'sl-what' }, task != null ? it.c.task || it.c.what : it.c.what)]
          : it.type === 'task'
            ? [h('span', { class: 'sl-name' }, it.x.id.startsWith('need') ? it.x.id : '#' + it.x.id), h('span', { class: 'sl-what', title: it.x.title }, it.x.title),
              h('span', { class: 'sl-tail' }, it.x.chip ? h('span', { class: 'sl-chip' + (it.x.risky ? ' risky' : '') }, it.x.chip) : null, it.x.prio != null ? prioBadge(it.x.prio) : null)]
            : [h('span', { class: 'sl-what' }, it.label), h('span', { class: 'sl-tail' }, h('kbd', {}, it.key || 'Enter'))];
        out.push(h('div', { class: 'sl-opt ' + it.type, role: 'option', id: `${id}-${i}`, 'aria-selected': String(i === active),
          onpointerdown: (e) => e.preventDefault(),  // keep the box focused
          onclick: () => { active = i; pick(it, true); } }, ...kids));
      });
      list.replaceChildren(...out);
      list.hidden = false; open = true;
      ta.setAttribute('aria-expanded', 'true'); ta.setAttribute('aria-activedescendant', `${id}-${active}`);
      const a = list.querySelector('[aria-selected="true"]');
      if (a && a.scrollIntoView) a.scrollIntoView({ block: 'nearest' });
    }
    const set = (v) => { ta.value = v; ta.dispatchEvent(new Event('input', { bubbles: true })); ta.focus(); ta.setSelectionRange(v.length, v.length); };
    // an option chosen (Enter or a tap; Tab with run=false): fill in what's chosen; run it when nothing is left to type
    function pick(it, run) {
      const task = scope();
      moved = false; active = 0;
      if (it.type === 'text') { plain = true; close(); if (run && o.submit) o.submit(); return; }
      if (it.type === 'task') {
        const v = `/${it.c.name} ${it.x.id}${/\[/.test(it.c.args) ? ' ' : ''}`;
        if (run && read() && runnable(read()) && read().rest.trim().startsWith(it.x.id.replace(/^need /, ''))) { if (o.submit) o.submit(); return; }
        return set(v);
      }
      const c = it.c;
      if (task != null || !c.args) {  // nothing more to type: Enter runs it
        set('/' + c.name + (task != null && /\[/.test(c.args) && !run ? ' ' : ''));
        if (run && o.submit) o.submit();
        return;
      }
      const r = read();
      if (r && r.name === c.name && runnable(r)) { if (run && o.submit) o.submit(); return; }
      set(`/${c.name} `);
    }
    ta.addEventListener('keydown', (e) => {
      if (!open || !items.length || e.isComposing) return;
      const stop = () => { e.preventDefault(); e.stopImmediatePropagation(); };
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        stop(); moved = true;
        active = (active + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length;
        return draw();
      }
      if (e.key === 'Escape') { stop(); plain = true; return close(); }
      if (e.key === 'Tab' && !e.shiftKey) { stop(); return pick(items[active], false); }
      if (e.key === 'Enter' && !e.shiftKey) {
        const r = read();
        if (!moved && r && runnable(r) && !fill) { close(); return; }  // complete: the box's own Enter sends it
        stop(); return pick(items[active], true);
      }
    }, true);
    ta.addEventListener('input', () => { if (!/^\s*\//.test(ta.value)) { plain = false; moved = false; } draw(); });
    ta.addEventListener('focus', () => draw());
    ta.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== ta) close(); }, 150));
    return {
      takePlain() { const p = plain; plain = false; moved = false; close(); return p; },
      close,
    };
  }

  // dashRow(row, ctx): one kept answer (opq_slash) as the chat's Dashboard row. ctx: {open(o), act(action, id, needsText,
  // prompt), confirm(row), dismiss(row)}.
  function dashRow(row, ctx = {}) {
    slashCss(); parkCss();
    const out = [];
    const btn = (label, fn, cls) => h('button', { type: 'button', class: cls || null, onclick: async (e) => { e.currentTarget.disabled = true; await fn(); } }, label);
    if (row.running) out.push(h('div', { class: 'cl-dash-out' }, 'Running…'));
    else if (row.kind === 'confirm') {
      const n = (row.steps || []).length;
      const same = (row.steps || []).some(s => s.ask === row.title);  // the task's title, unless a step says the same
      out.push(h('div', { class: 'cl-confirm-ask' }, row.ask), row.title && !same ? h('div', { class: 'cl-dash-out' }, row.title) : null,
        ...(row.steps || []).map(s => h('div', { class: 'cl-cstep' }, h('span', { class: 'st-cat' }, s.kind), s.ask || s.text,
          s.touches ? h('div', { class: 'm' }, 'Reaches: ', s.touches) : null, s.undo ? h('div', { class: 'm' }, 'Undo: ', s.undo) : null)),
        row.done ? h('div', { class: 'cl-cdone' }, row.done === 'approved' ? 'You approved it.' : row.done === 'not now' ? 'Not now: nothing was approved.' : 'Tried: the answer is below.')
          : h('div', { class: 'cl-dash-btns' }, btn(n > 1 ? `Approve the ${n} steps` : 'Approve the step', () => ctx.confirm && ctx.confirm(row), 'primary'),
            btn('Not now', () => ctx.dismiss && ctx.dismiss(row))));
    } else if (row.kind === 'needs') {
      out.push(h('div', { class: 'cl-dash-out' }, row.out));
      if ((row.rows || []).length) out.push(h('div', { class: 'cl-dn-list' }, row.rows.map(r => {
        const id = r.task || r.need, loose = !r.task;
        const go = r.primary.action === 'answer' ? () => ctx.act('answer', id, true, 'Your answer (the task resumes with it):')
          : () => ctx.act(loose ? 'need-approve' : r.primary.action, id);
        return h('div', { class: 'cl-dn' }, h('span', { class: 'id' }, loose ? `need ${r.need}` : '#' + r.task),
          h('span', { class: 't' }, h('span', { class: 'sl-chip' + (r.risk === 'wide' ? ' risky' : '') }, r.kind === 'to-do' ? 'your to-do' : r.kind), r.ask),
          h('span', { class: 'b' }, btn(r.primary.label, go, 'primary'), !loose && ctx.open ? btn('Open', () => ctx.open({ what: 'task', id: r.task })) : null));
      })));
    } else if (row.kind === 'help') {
      out.push(h('div', { class: 'cl-dash-out' }, row.out));
      let g = null;
      out.push(h('div', { class: 'cl-help' }, (row.rows || []).flatMap(c => [
        c.group !== g ? h('div', { class: 'g' }, (g = c.group) === 'do' ? 'Do' : 'Look') : null,
        h('code', {}, `/${c.name}${c.args ? ' ' + c.args : ''}`), h('span', {}, c.what)]).filter(Boolean)));
    } else if (row.kind === 'lines') out.push(h('pre', { class: 'cl-dash-pre' }, row.out));
    else out.push(h('div', { class: 'cl-dash-out' }, linkify(row.out || '')));
    if (row.open && ctx.open) out.push(h('div', { class: 'cl-dash-btns' }, btn(row.open.label || 'Open', () => ctx.open(row.open))));
    return h('div', { class: 'cl-dash' + (row.ok === false ? ' bad' : ''), 'data-slash': row.id },
      h('div', { class: 'cl-dash-hd' }, h('span', { class: 'cl-tag' }, 'Dashboard'), h('time', {}, hm(row.at)), row.ran ? h('code', {}, row.ran) : null), ...out);
  }
  // What an answer's button opens: Settings (at a row), Stats, a task's pane (at its plan)
  function slashOpen(go, o = {}) {
    if (!go) return;
    if (go.what === 'settings') return openSettings(o.state ? o.state() : null, { at: go.at || null, after: o.after });
    if (go.what === 'stats') return openStats({ open: o.openTask });
    if (go.what === 'pins') return openPins({ open: o.openTask });
    if (go.what === 'task' && o.openTask) return o.openTask(go.id, go.at);
  }

  let chatDraftFn = null;  // the page's chat, once mounted: a few words put in its box for the operator to finish (#69)
  const chatDraft = (text) => { if (chatDraftFn) { chatDraftFn(text); return true; } return false; };

  const STEER_TAG = '[from the operator, via Varys]';  // #64: the operator's words, passed on by Varys (q steer)

  // ── a parked task: where it stopped ──────────────────────────────────────────────────────────
  // Parked means it waits on the operator: a question (park_reason), steps only they can approve
  // (open needs), or both. Both views lead the task window, the Needs card and the Parked card with
  // this and fold the old plan away, so nobody has to ask Varys where a task stopped. q done
  // with open steps writes a reason that only lists those steps, so that reason isn't shown twice.
  const PARK_CSS = `
.stopped { border: 1px solid var(--line); border-left: 4px solid var(--you, var(--warn)); border-radius: 10px; padding: 12px 14px; min-width: 0;
  background: color-mix(in srgb, var(--you, var(--warn)) 7%, var(--panel, var(--bg))); display: flex; flex-direction: column; gap: 8px; }
.stopped .st-hd { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; }
.stopped .st-hd b { font-size: 15px; color: var(--ink); }
.stopped .st-hd span { font-size: 12px; color: var(--muted); }
.stopped .st-reason { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 13.5px; line-height: 1.5; color: var(--ink); }
.stopped .st-sub { font-size: 12px; color: var(--muted); }
.st-steps { margin: 0; padding-left: 1.4em; display: flex; flex-direction: column; gap: 6px; }
.st-step { font-size: 13px; line-height: 1.45; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--ink); }
.st-cat { font-size: 11px; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: var(--bad); }
.stopped .btns { margin-top: 2px; }
.st-also { font-size: 12.5px; line-height: 1.4; color: var(--muted); overflow-wrap: anywhere; }
.plan-fold { margin-top: 14px; border: 1px solid var(--line); border-radius: 10px; padding: 8px 12px; min-width: 0; }
.plan-fold > summary { cursor: pointer; font-size: 13px; color: var(--ink); }
.plan-fold > summary span { color: var(--muted); }
.park-line { font-size: 12px; line-height: 1.4; margin-top: 6px; color: var(--ink); overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
`;
  const parkCss = () => { if (!document.getElementById('gf-park-css')) document.head.prepend(h('style', { id: 'gf-park-css' }, PARK_CSS)); };
  const AUTO_REASON = 'Waiting on the operator to approve:';
  function parked(t) {
    const steps = t.needs || [];
    let reason = (t.park_reason || '').trim();
    if (steps.length && reason.startsWith(AUTO_REASON)) reason = '';
    return { reason, steps, question: !!reason || !steps.length };
  }
  const cut = (s, n) => (s.length > n ? s.slice(0, n).trimEnd() + '…' : s);
  // a step's words without its kind repeated in front ("operator-only: operator-only: …" → once)
  const what = (s) => { let a = String(s.action || '').trim(); const k = String(s.category || '').toLowerCase();
    while (k && a.toLowerCase().startsWith(k + ':')) a = a.slice(k.length + 1).trimStart(); return a; };
  // A parked task's buttons, made with the view's own button maker b(label, action, cls, needsText, prompt).
  // Decline closes the whole task (q decline), so it says so.
  function parkedButtons(t, b) {
    const p = parked(t), n = p.steps.length;
    return [
      p.question ? b('Answer…', 'answer', 'primary', true, 'Your answer (the task resumes with it):') : null,
      n ? b(n > 1 ? `Approve all ${n} steps` : 'Approve the step', 'approve', p.question ? '' : 'primary') : null,
      n ? b('Decline and close the task', 'decline', 'danger') : null,
    ];
  }
  const stepList = (steps, n) => h('ol', { class: 'st-steps' }, steps.map(s => h('li', { class: 'st-step' },
    h('span', { class: 'st-cat' }, s.category), ' ', n ? cut(what(s), n) : what(s))));
  // The first thing in a parked task's window.
  function stoppedBlock(t, buttons) {
    parkCss();
    const p = parked(t), n = p.steps.length;
    return h('section', { class: 'stopped', 'aria-label': 'Where it stopped' },
      h('div', { class: 'st-hd' }, h('b', {}, 'Where it stopped'), h('span', {}, `parked ${ago(t.finished_at || t.updated_at)} ago · waiting on you`)),
      p.reason ? h('div', { class: 'st-reason' }, p.reason) : null,
      n ? h('div', { class: 'st-sub' }, (p.reason ? 'Also waiting on your OK' : 'Only you can approve') + (n > 1 ? ` (${n} steps; Approve okays all of them):` : ':')) : null,
      n ? stepList(p.steps) : null,
      h('div', { class: 'btns' }, buttons));
  }
  // The Needs card for a parked task: what kind of wait, the reason first, then the steps cut short.
  function parkedCard(t) {
    parkCss();
    const p = parked(t), n = p.steps.length;
    const kind = !n ? 'Question' : !p.reason ? (n > 1 ? `${n} steps only you can approve` : 'Step only you can approve')
      : `Question, plus ${n > 1 ? n + ' steps' : 'a step'} to approve`;
    const text = p.reason || p.steps.map(s => `${s.category}: ${what(s)}`).join('\n\n');
    const also = p.reason && n ? h('div', { class: 'st-also' }, 'Also needs your OK: ', p.steps.map(s => `${s.category}: ${cut(what(s), 140)}`).join(' · ')) : null;
    return { kind, steps: n > 0 && !p.reason, text, also };
  }
  // One line for a Parked card or a hover tip.
  function parkLine(t, n = 220) {
    parkCss();
    const p = parked(t), ask = (s) => (s.card || {}).ask || s.ask;  // #134: the ask, where there is one
    if (p.question && t.ask) return cut(t.ask, n);
    if (!p.reason && p.steps[0] && ask(p.steps[0])) return cut(p.steps.map(ask).filter(Boolean).join(' · '), n);
    return cut((p.reason || (p.steps[0] ? `${p.steps[0].category}: ${what(p.steps[0])}` : 'waiting on you')).replace(/\s+/g, ' '), n);
  }

  // ── cards (#134) ──────────────────────────────────────────────────────────────────────────────
  // What planners and workers write for the operator
  // arrives as short fields q checked (opq.CARD_CAPS); these draw them, the same in both views: a need card by kind
  // (option A of the plan's mockups), a report card, a question card with answer buttons, a plan card. Long text is
  // one tap away in a fold. Anything written before #134 has no card: its first line, the rest in a fold.
  const CARD_CSS = `
.cd { border: 1px solid var(--line); border-left: 4px solid var(--k, var(--accent, var(--ink))); border-radius: 10px; padding: 11px 13px;
  background: var(--panel, var(--bg)); display: flex; flex-direction: column; gap: 7px; min-width: 0; color: var(--ink); }
.cd.k-production, .cd.k-data, .cd.k-delete { --k: var(--bad, #c0392b); }
.cd.k-send, .cd.k-share, .cd.k-question { --k: var(--warn, #b7791f); }
.cd.k-credential { --k: var(--key, #7a4fd0); } .cd.k-plan { --k: var(--accent, var(--you, #2f5bd3)); }
.cd.k-payment, .cd.k-machine, .cd.k-other, .cd.k-to-do { --k: var(--muted); }
.cd.cd-report { border-left-width: 1px; border-radius: 12px; padding: 13px 15px; gap: 10px; }
.cd-hd { display: flex; align-items: flex-start; gap: 8px; }
.cd-hd .cd-ask { flex: 1; min-width: 0; font-weight: 650; font-size: 15px; line-height: 1.3; overflow-wrap: anywhere; }
.cd-kb { font: 700 10px/1.6 system-ui, sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--panel, #fff);
  background: var(--k, var(--accent)); border-radius: 4px; padding: 0 6px; white-space: nowrap; margin-top: 2px; }
html[data-register="plain"] .cd-kb, html[data-register="plainest"] .cd-kb { text-transform: none; letter-spacing: 0; font-size: 11px; }
.cd-rl { font-size: 13px; display: flex; flex-wrap: wrap; gap: 2px 8px; align-items: baseline; overflow-wrap: anywhere; }
.cd-rl i, .cd-yes i { font-style: normal; color: var(--muted); }
.cd-rl .sep { color: var(--muted); }
.cd-rk { font-size: 10px; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; border-radius: 4px; padding: 0 5px;
  background: var(--chip, color-mix(in srgb, var(--muted) 14%, transparent)); color: var(--muted); }
.cd-rk.wide { background: var(--bad, #c0392b); color: var(--panel, #fff); } .cd-rk.contained { background: var(--warn, #b7791f); color: var(--panel, #fff); }
html[data-register="plain"] .cd-rk, html[data-register="plainest"] .cd-rk { text-transform: none; letter-spacing: 0; font-size: 11px; }
.cd-after { align-self: flex-start; font-size: 12.5px; border: 1px dashed var(--warn, #b7791f); border-radius: 999px; padding: 1px 10px;
  background: color-mix(in srgb, var(--warn, #b7791f) 8%, var(--panel, var(--bg))); }
.cd-after b { color: var(--warn, #b7791f); font-weight: 650; }
.cd-cover { font-size: 12.5px; line-height: 1.4; border-left: 3px solid var(--ok, #2f855a); padding: 2px 10px; overflow-wrap: anywhere;
  background: color-mix(in srgb, var(--ok, #2f855a) 8%, var(--panel, var(--bg))); }
.cd-cover b { color: var(--ok, #2f855a); font-weight: 650; }
.cd-yes { font-size: 13px; line-height: 1.45; overflow-wrap: anywhere; }
.cd-why { font-size: 13px; line-height: 1.45; color: var(--ink); overflow-wrap: anywhere; }
.cd-quote { border-left: 3px solid var(--line); padding: 2px 10px; font-size: 13px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 9.5em; overflow: auto; }
.cd-mono { font-family: var(--mono, ui-monospace, monospace); font-size: 12px; }
.cd-chips { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
.cd-lbl { font-size: 11px; text-transform: uppercase; letter-spacing: .08em; font-weight: 600; color: var(--muted); margin-right: 2px; }
.cd-ch { font: inherit; font-size: 12px; padding: 1px 9px; border: 1px solid var(--line); border-radius: 999px; white-space: nowrap; background: var(--panel, var(--bg));
  color: var(--ink); text-decoration: none; max-width: 100%; overflow: hidden; text-overflow: ellipsis; cursor: default; }
a.cd-ch, button.cd-ch { cursor: pointer; } a.cd-ch:hover, button.cd-ch:hover { border-color: var(--ink); }
.cd-ch.ok::before { content: "✓ "; color: var(--ok); font-weight: 700; }
.cd-ch.warn::before { content: "! "; color: var(--warn, #b7791f); font-weight: 700; }
.cd-ch.pr::before { content: "PR "; font: 600 10px var(--mono, ui-monospace, monospace); color: var(--ok); }
.cd-ch.pg::before { content: "PAGE "; font: 600 10px var(--mono, ui-monospace, monospace); color: var(--accent, var(--you)); }
.cd-ch.ln::before { content: "↗ "; color: var(--muted); }
.cd-ch.dim { color: var(--muted); }
.cd-btns { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.cd-btns button.cd-opt { border: 1px solid var(--accent, var(--ink)); color: var(--accent, var(--ink)); background: var(--panel, var(--bg)); }
.cd-btns button.cd-opt.r { background: var(--accent, var(--ink)); color: var(--accent-ink, var(--bg)); }
.cd-fold { font-size: 12.5px; color: var(--muted); border-top: 1px solid var(--line); padding-top: 7px; min-width: 0; }
.cd-fold > summary { cursor: pointer; list-style: none; } .cd-fold > summary::-webkit-details-marker { display: none; }
.cd-fold > summary b { color: var(--ink); font-weight: 550; }
.cd-fold > summary .ar { display: inline-block; transition: transform .12s; } .cd-fold[open] > summary .ar { transform: rotate(90deg); }
.cd-fold[open] > summary { margin-bottom: 6px; }
.cd-fold .md, .cd-fold .cd-text { color: var(--ink); font-size: 13px; overflow-wrap: anywhere; }
.cd-fold .cd-text { white-space: pre-wrap; }
.cd-cmd { display: flex; gap: 6px; align-items: flex-start; margin: 6px 0; }
.cd-cmd pre { flex: 1; min-width: 0; margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/1.45 var(--mono, ui-monospace, monospace);
  background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 6px 8px; color: var(--ink); max-height: 14em; overflow: auto; }
.cd-oc { font-size: 16px; font-weight: 650; line-height: 1.35; overflow-wrap: anywhere; }
.cd ul { margin: 0; padding-left: 18px; font-size: 13.5px; } .cd li { margin: 2px 0; overflow-wrap: anywhere; }
.cd-wk { border-radius: 9px; background: var(--note, color-mix(in srgb, var(--warn, #b7791f) 10%, var(--panel, var(--bg))));
  border: 1px solid var(--note-line, color-mix(in srgb, var(--warn, #b7791f) 35%, var(--line))); padding: 7px 10px; font-size: 13px; }
.cd-wk ul { padding-left: 16px; margin: 2px 0 0; font-size: 13px; }
.cd-dec { border: 1px solid color-mix(in srgb, var(--you, var(--accent)) 40%, var(--line)); border-radius: 10px; padding: 9px 11px;
  display: flex; flex-direction: column; gap: 7px; background: color-mix(in srgb, var(--you, var(--accent)) 5%, var(--panel, var(--bg))); }
.cd-dec .q { font-weight: 600; font-size: 13.5px; }
.cd-mini { display: flex; flex-direction: column; gap: 4px; }
.cd-mini > div { display: flex; gap: 8px; align-items: center; font-size: 13px; flex-wrap: wrap; }
.cd-mini .cd-kb { font-size: 9px; margin-top: 0; }
.cd-trk { display: inline-flex; border: 1px solid var(--line); border-radius: 999px; overflow: hidden; font-size: 12px; max-width: 100%; }
.cd-trk span { padding: 1px 9px; color: var(--muted); border-left: 1px solid var(--line); white-space: nowrap; }
.cd-trk span:first-child { border-left: 0; }
.cd-trk span.on { color: var(--ink); background: color-mix(in srgb, var(--ok) 14%, var(--panel, var(--bg))); font-weight: 600; }
.cd-trk span.on::before { content: "● "; color: var(--ok); }
.cd-dq .cd-dqh { font: 700 11px/1 var(--mono, ui-monospace, monospace); letter-spacing: .06em; text-transform: uppercase; color: var(--you, var(--accent, var(--ink))); }
.cd-dq .cd-miss { border-left: 3px solid var(--bad); background: color-mix(in srgb, var(--bad) 8%, var(--panel, var(--bg))); padding: 6px 10px; border-radius: 0 8px 8px 0; font-size: 13px; }
.cd-dq .cd-ok { font-size: 13px; color: var(--ok); }
.cd-dq ul.cd-left { margin: 2px 0 0; padding-left: 18px; font-size: 13px; }
.cd-dq .cd-left .by { color: var(--bad); }
.cd-dq .cd-chk { font-size: 13px; color: var(--muted); }
.cd-stack { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.cd-group { display: flex; flex-direction: column; gap: 6px; }
.cd-group > .cd-btns { padding: 2px 2px 0; }
.cd-page { border: 1px solid var(--line); border-radius: 10px; overflow: hidden; min-width: 0; background: var(--panel, var(--bg)); }
.cd-page .bar { display: flex; gap: 10px; align-items: center; padding: 6px 10px; font-size: 12px; background: var(--bg); border-bottom: 1px solid var(--line);
  color: var(--muted); flex-wrap: wrap; }
.cd-page .bar b { color: var(--ink); flex: 1; min-width: 8em; overflow-wrap: anywhere; }
.cd-page .bar a, .cd-page .bar button { font: inherit; color: var(--accent, var(--ink)); background: none; border: 0; padding: 0; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
.cd-page iframe { display: block; width: 100%; height: min(70vh, 720px); border: 0; background: #fff; }
.cd-page .md { padding: 10px 14px; max-height: min(70vh, 720px); overflow: auto; }
`;
  const cardCss = () => { linkCss(); if (!document.getElementById('gf-card-css')) document.head.prepend(h('style', { id: 'gf-card-css' }, CARD_CSS)); };
  const KIND_TEXT = { production: ['Production', 'Goes live'], data: ['Data write', 'Changes data'], send: ['Send', 'Message'], share: ['Share', 'Share'],
    credential: ['Credential', 'A key'], delete: ['Delete', 'Delete'], payment: ['Payment', 'Payment'], machine: ['This machine', 'This computer'],
    'to-do': ['Your to-do', 'Your to-do'], other: ['Step', 'Your OK'], question: ['Question', 'Question'], plan: ['Plan', 'Plan'] };
  const kindText = (k) => { const row = KIND_TEXT[k] || KIND_TEXT.other; return row[Math.min(REG_I[curReg] || 0, row.length - 1)]; };
  const nWords = (s) => String(s || '').trim().split(/\s+/).filter(Boolean).length;
  const firstLine = (s, n = 16) => { const w = String(s || '').trim().split('\n')[0].split(/\s+/).filter(Boolean); return w.length > n ? w.slice(0, n).join(' ') + '…' : w.join(' '); };
  // a button that runs a q action, then o.after(): the view's own class (o.btn) on it
  function cardBtn(o, label, run, cls) {
    return h('button', { type: 'button', class: [o.btn, cls].filter(Boolean).join(' ') || null,
      onclick: async (e) => { e.stopPropagation(); if (await run() && o.after) o.after(); } }, label);
  }
  // A chip per piece of evidence: a PR, a page of the task (opens here), any link, or a check ("tests 212/212"), "!" a warning
  function evidenceChip(e, o = {}) {
    const url = e.url || '', page = /^page:([a-z0-9-]+)$/.exec(url);
    if (page) {
      const m = (o.made || []).find(x => x.url === url), title = e.label || (m && m.label) || page[1];
      return h('button', { type: 'button', class: 'cd-ch pg', title: 'Opens here', onclick: (ev) => { ev.stopPropagation(); o.onPage ? o.onPage(page[1]) : (m && m.page && openLink(m.page.src)); } }, title);
    }
    if (safeHref(url)) {
      const k = linkKind(url);
      const label = e.label || (k === 'pr' ? linkLabel(url).replace(/^PR\s*/, '') : linkLabel(url));
      return h('a', { class: 'cd-ch ' + (k === 'pr' ? 'pr' : k === 'artifact' ? 'pg' : 'ln'), href: url, target: '_blank', rel: 'noopener noreferrer', title: url }, label);
    }
    return h('span', { class: 'cd-ch ' + (e.warn ? 'warn' : 'ok') }, e.label || url);
  }
  function chipRow(label, chips) {
    chips = (chips || []).filter(Boolean);
    return chips.length ? h('div', { class: 'cd-chips' }, label ? h('span', { class: 'cd-lbl' }, label) : null, ...chips) : null;
  }
  function stageTrack(stages, where) {
    const on = new Set(where || []);
    return h('span', { class: 'cd-trk', role: 'img', 'aria-label': 'Where it is: ' + ((where || []).join(', ') || 'not on any stage yet') },
      (stages || []).map(s => h('span', { class: on.has(s) ? 'on' : null }, s)));
  }
  function copyBtn(text) {
    return h('button', { type: 'button', class: 'cd-ch', onclick: async (e) => {
      e.stopPropagation();
      try { await navigator.clipboard.writeText(text); toast('Copied'); } catch (err) { toast('Could not copy: select it instead', true); }
    } }, 'Copy');
  }
  function cardFold(label, words, ...kids) {
    kids = kids.filter(Boolean);
    return kids.length ? h('details', { class: 'cd-fold' }, h('summary', {}, h('span', { class: 'ar', 'aria-hidden': 'true' }, '▸'), ' ', h('b', {}, label), words ? ` · ${words} words` : ''), ...kids) : null;
  }
  // needCard(c, o): one need (opq.need_card). o: { prio, buttons, made, onPage }. A need written before #134 shows
  // its ask (or that it waits) and the text as it was, folded.
  function needCard(c, o = {}) {
    cardCss();
    const k = c.kind || 'other', risk = c.risk ? h('span', { class: 'cd-rk ' + c.risk }, say('risk.' + c.risk)) : null;
    const sep = () => h('span', { class: 'sep' }, '·');
    const pair = (label, v, mono) => v ? [h('i', {}, label), h('span', { class: mono ? 'cd-mono' : null }, v)] : [];
    // the labels follow the language level (#59): technical is terse, plain says it out
    const tech = curReg === 'technical', undoL = tech ? 'undo:' : say('fact.undo') + ':';
    let rl;
    if (k === 'send' || k === 'share') rl = [risk, ...pair('to', c.to), c.undo ? sep() : null, ...pair(undoL, c.undo)];
    else if (k === 'credential') rl = [risk, ...pair('can', c.can), c.goes_in ? sep() : null, ...pair('goes in', c.goes_in, true)];
    else if (k === 'delete') rl = [risk, ...pair('what goes', c.what, true), c.undo ? sep() : null, ...pair('comes back?', c.undo)];
    else rl = [risk, ...(tech ? [c.touches ? h('span', {}, c.touches) : null] : pair(say('fact.touches') + ':', c.touches)), c.undo ? sep() : null, ...pair(undoL, c.undo)];
    rl = rl.filter(Boolean);
    const text = String(c.text || '').trim();
    const yes = c.yes_does ? h('div', { class: 'cd-yes' }, h('i', {}, (tech ? 'Yes' : say('fact.yes')) + ': '), c.yes_does) : null;
    const chips = chipRow('', [...(c.evidence || []).map(e => evidenceChip(e, o)), c.preview && safeHref(c.preview) ? evidenceChip({ url: c.preview, label: 'see it first' }) : null]);
    const detailWords = (c.details_words || 0) + (c.cmd ? nWords(c.cmd) : 0) + (c.yes_does ? nWords(text) : 0);
    const more = cardFold(!c.carded ? 'As it was written' : curReg !== 'technical' ? say('fold.commands') : c.cmd ? 'Command and full detail' : 'Full detail',
      c.carded ? detailWords || null : nWords(text),
      c.yes_does || !c.carded ? h('div', { class: 'cd-text' }, text) : null,
      c.cmd ? h('div', { class: 'cd-cmd' }, h('pre', {}, c.cmd), copyBtn(c.cmd)) : null,
      c.details_words ? h('div', { class: 'cd-text cd-details', 'data-need': c.id }, '…') : null);
    if (more && c.details_words && o.task) more.addEventListener('toggle', () => loadNeedDetails(more, o.task, c.id), { once: true });
    return h('div', { class: `cd cd-need k-${k}`, 'data-kind': k, 'data-need': c.id },
      h('div', { class: 'cd-hd' }, h('span', { class: 'cd-kb' }, kindText(k)), h('span', { class: 'cd-ask' }, c.ask || (c.carded ? '' : 'A step only you can approve')),
        o.prio != null ? prioBadge(o.prio) : null),
      rl.length ? h('div', { class: 'cd-rl' }, ...rl) : null,
      c.after ? h('div', { class: 'cd-after' }, h('b', {}, say('card.after')), ' ', c.after) : null,
      c.covered_by && c.covered_by.words ? h('div', { class: 'cd-cover', 'data-covered': '1' }, h('b', {}, say('card.covered')), ' ',
        h('span', { class: 'cd-quote-in' }, `(${say('card.covered.his')}: \u201c${c.covered_by.words}\u201d` + (c.covered_by.source || c.covered_by.said_at ? ` \u00b7 ${[c.covered_by.source, c.covered_by.said_at].filter(Boolean).join(', ')}` : '') + ')')) : null,
      yes,
      c.draft ? h('div', { class: 'cd-quote' }, c.draft) : null,
      c.carded && !c.yes_does && text ? h('div', { class: 'cd-why' }, text) : null,
      chips,
      (o.buttons || []).length ? h('div', { class: 'cd-btns' }, o.buttons) : null,
      more);
  }
  async function loadNeedDetails(fold, task, need) {
    const box = fold.querySelector('.cd-details'); if (!box) return;
    try {
      const j = await (await fetch(`/api/task/${task}/need/${need}`, { cache: 'no-store' })).json();
      box.replaceWith(h('div', { class: 'cd-details' }, mdLite(j.details || '')));
    } catch (e) { box.textContent = 'Could not read the details.'; }
  }
  // needCards(needs, o): a task's open needs (each {card}) as cards. One need carries its own buttons; several share
  // one row under them (q approve okays all of a task's steps at once). o: { id, after, btn, prio, made, onPage, loose }.
  function needCards(needs, o = {}) {
    cardCss();
    const list = (needs || []).map(n => n.card || n), id = o.id, many = list.length > 1;
    const CHANGE = 'What should change? (the task resumes with your words)';
    const btns = (c) => o.loose
      ? [cardBtn(o, c.primary || 'Approve', () => act('need-approve', c.id), 'primary'), cardBtn(o, 'Close…', () => act('need-close', c.id, true, 'Why close it? (done by hand, superseded …)'), 'danger')]
      : [cardBtn(o, many ? `${say('card.approve.all')} ${list.length}` : (c.primary || 'Approve'), () => act('approve', id), 'primary'),
        cardBtn(o, 'Change…', () => act('answer', id, true, CHANGE)), cardBtn(o, 'Decline and close the task', () => act('decline', id), 'danger')];
    const cards = list.map((c, i) => needCard(c, { ...o, task: id, prio: i === 0 ? o.prio : null, buttons: many || o.noButtons ? [] : btns(c) }));
    // o.max: the newest few in view (the row's ask is the newest's), the earlier ones folded
    const early = o.max && cards.length > o.max ? cards.splice(0, cards.length - o.max) : [];
    return h('div', { class: 'cd-group' }, ...cards, early.length ? cardFold(`${early.length} earlier step${early.length === 1 ? '' : 's'}`, null, h('div', { class: 'cd-stack' }, early)) : null,
      many && !o.noButtons ? h('div', { class: 'cd-btns' }, btns(list[0])) : null);
  }
  // questionCard(q, o): a parked question. q: { ask, why, options, evidence, details_words, open } (opq.question_card, with
  // the park reason as why). Each option is a button that answers (q answer); the first is the recommendation.
  function questionCard(qc, o = {}) {
    cardCss();
    const id = o.id, ANSWER = 'Your answer (the task resumes with it):';
    const opts = (qc.options || []).map((x, i) => cardBtn(o, x, () => actText('answer', id, x), 'cd-opt' + (i === 0 ? ' r' : '')));
    const other = cardBtn(o, opts.length ? 'Other…' : 'Answer…', () => act('answer', id, true, ANSWER), opts.length ? 'ghost' : 'primary');
    const more = qc.details_words || qc.details ? cardFold('Full context', qc.details_words || nWords(qc.details),
      qc.details ? mdLite(qc.details) : h('div', { class: 'cd-text cd-qdetails' }, '…')) : null;
    if (more && !qc.details && id != null) more.addEventListener('toggle', async () => {
      const box = more.querySelector('.cd-qdetails'); if (!box) return;
      try { const t = await (await fetch('/api/task/' + id, { cache: 'no-store' })).json(); box.replaceWith(mdLite(((t.cards || {}).question || {}).details || '')); }
      catch (e) { box.textContent = 'Could not read it.'; }
    }, { once: true });
    return h('div', { class: 'cd cd-question k-question', 'data-kind': 'question' },
      h('div', { class: 'cd-hd' }, h('span', { class: 'cd-kb' }, kindText('question')), h('span', { class: 'cd-ask' }, qc.ask || 'It waits on your answer'),
        o.prio != null ? prioBadge(o.prio) : null),
      qc.why ? h('div', { class: 'cd-why' }, qc.why) : null,
      h('div', { class: 'cd-btns' }, ...opts, other, ...(o.extra || [])),
      chipRow('', (qc.evidence || []).map(e => evidenceChip(e, o))),
      more);
  }
  // planCard(pc, o): a plan waiting for approval (opq.plan_card + size). o: { id, after, btn, prio, open(), made, onPage }
  function planCard(pc, o = {}) {
    cardCss();
    const id = o.id;
    const mock = pc.mockups ? evidenceChip({ url: pc.mockups, label: 'mockups' }, o) : null;
    return h('div', { class: 'cd cd-plan k-plan', 'data-kind': 'plan' },
      h('div', { class: 'cd-hd' }, h('span', { class: 'cd-kb' }, kindText('plan')), h('span', { class: 'cd-ask' }, pc.what || o.title || ''),
        o.prio != null ? prioBadge(o.prio) : null),
      pc.why ? h('div', { class: 'cd-yes' }, h('i', {}, 'Why: '), pc.why) : null,
      chipRow(say('card.needs'), (pc.needs || []).map(x => h('span', { class: 'cd-ch' }, x))),
      chipRow('', [o.size ? h('span', { class: 'cd-ch dim' }, sayMeta('size ' + o.size)) : null, mock]),
      h('div', { class: 'cd-btns' }, cardBtn(o, 'Approve', () => act('approve', id), 'primary'),
        cardBtn(o, 'Change…', () => act('revise', id, true, 'What should change in the plan?')),
        o.open ? h('button', { type: 'button', class: o.btn || null, onclick: (e) => { e.stopPropagation(); o.open(); } }, 'Read the plan') : null,
        cardBtn(o, 'Decline', () => act('decline', id), 'danger')));
  }
  // reportCard(t, o): a finished task's report card (t.cards.report): the outcome, where it is (the workspace's stages),
  // what changed, worth knowing, what waits on the operator (its open needs), follow-ups to queue, evidence, then the
  // full report one tap away. A task finished before #134: its report's first line, the rest folded.
  function reportCard(t, o = {}) {
    cardCss();
    const c = (t.cards || {}).report, id = t.id, needs = (t.needs || []).map(n => n.card || n);
    if (!c) {
      const rep = String(t.report || '').trim();
      return h('div', { class: 'cd cd-report cd-old' }, h('div', { class: 'cd-oc' }, firstLine(rep) || (t.status === 'done' ? 'No report.' : 'Dropped before it finished.')),
        rep && nWords(rep) > 16 ? cardFold('Full report', nWords(rep), mdLite(rep)) : null);
    }
    const list = (label, xs, cls) => (xs || []).length ? h('div', { class: cls || null }, cls ? h('b', {}, label) : h('div', { class: 'cd-lbl' }, label),
      h('ul', {}, xs.map(x => h('li', {}, x)))) : null;
    const waits = needs.length ? h('div', { class: 'cd-dec' }, h('div', { class: 'q' }, `${needs.length} thing${needs.length === 1 ? '' : 's'} wait${needs.length === 1 ? 's' : ''} on you`),
      h('div', { class: 'cd-mini' }, needs.slice(0, 3).map(n => h('div', { class: `k-${n.kind || 'other'}`, style: `--k: var(--${{ production: 'bad', data: 'bad', delete: 'bad', send: 'warn', share: 'warn', credential: 'key' }[n.kind] || 'muted'}, var(--muted))` },
        h('span', { class: 'cd-kb' }, kindText(n.kind)), n.ask || firstLine(n.text, 10), n.risk ? h('span', { class: 'cd-rk ' + n.risk }, say('risk.' + n.risk)) : null)),
        needs.length > 3 ? h('div', { style: 'color:var(--muted)' }, `+ ${needs.length - 3} more`) : null),
      o.onWaits ? h('div', { class: 'cd-btns' }, h('button', { type: 'button', class: [o.btn, 'primary'].filter(Boolean).join(' '), onclick: (e) => { e.stopPropagation(); o.onWaits(); } },
        needs.length === 1 ? 'Review it' : `Review the ${needs.length}`)) : null) : null;
    const next = (c.next || []).length ? h('div', { class: 'cd-btns' }, h('span', { class: 'cd-lbl' }, say('card.next')),
      c.next.map((x, i) => cardBtn(o, `Queue “${x}”`, () => actText('queue-next', id, String(i))))) : null;
    const rep = String(t.report || '').trim();
    return h('div', { class: 'cd cd-report', 'data-task': id },
      h('div', { class: 'cd-oc' }, c.outcome),
      (c.stages || []).length && (c.where || []).length ? chipRow(say('card.where'), [stageTrack(c.stages, c.where)]) : null,
      list(say('card.changed'), c.changed),
      list(say('card.note'), c.note, 'cd-wk'),
      waits,
      next,
      chipRow(say('card.evidence'), (c.evidence || []).map(e => evidenceChip(e, o))),
      c.details && rep ? cardFold('Full report', c.report_words || nWords(rep), mdLite(rep)) : null);
  }
  // doneCard(t, o): #374, a finished task waiting for your OK (t.done_check = opq.done_check_card): what is true now, where it landed
  // against the workspace's stages (production missing → red), what is left (and who declined a step), the back office's check;
  // then Approve done and Send back…. When the last stage is missing, "Send back: ship to <stage>…" comes first, its words filled in.
  function doneCard(t, o = {}) {
    cardCss();
    const d = t.done_check;
    if (!d) return reportCard(t, o);
    const id = t.id, rep = String(t.report || '').trim();
    const word = (x) => String(x || '').replace(/#\d+$/, '');
    const left = (d.left || []).map(x => h('li', {}, x.kind === 'step'
      ? [x.text, ' ', h('span', { class: x.by ? 'by' : null }, x.by ? `· ${x.category || 'step'} step declined by ${word(x.by)}${x.by === 'operator' ? ' (you)' : ''}` : `· ${x.category || 'step'} step still open`)]
      : [x.text, ' ', h('span', { style: 'color:var(--muted)' }, '· follow-up, not queued')]));
    const chk = d.checked ? `Checked by ${d.checked.by === 'backoffice' ? 'the back office' : word(d.checked.by)}${d.checked.text ? ': ' + d.checked.text : ''}` : 'Not checked by anyone yet';
    const sendBack = (label, preset) => cardBtn(o, label, () => act('send-back', id, true, 'What is missing? The worker resumes with your words.', preset));
    const ship = d.prod_missing ? sendBack(`Send back: ship to ${d.missing}…`, `Re-file the ${d.missing} step and park on it. Don't close it until it's live.`) : null;
    return h('div', { class: 'cd cd-report cd-dq', 'data-task': id },
      h('div', { class: 'cd-dqh' }, 'Done? · waiting on you'),
      h('div', { class: 'cd-oc' }, d.outcome || t.title),
      (d.stages || []).length ? chipRow(say('card.where'), [stageTrack(d.stages, d.where)]) : null,
      (d.stages || []).length ? (d.prod_missing
        ? h('div', { class: 'cd-miss' }, `Not on ${d.missing}. This workspace's work is done only when it reaches ${d.missing}.`)
        : h('div', { class: 'cd-ok' }, `On ${d.missing || d.stages[d.stages.length - 1]}: every stage is done.`)) : null,
      h('div', {}, h('div', { class: 'cd-lbl' }, 'Left'), left.length ? h('ul', { class: 'cd-left' }, left) : h('div', { class: 'cd-ok' }, 'nothing')),
      h('div', { class: 'cd-chk' }, chk),
      chipRow(say('card.evidence'), (d.evidence || []).map(e => evidenceChip(e, o))),
      h('div', { class: 'cd-btns' }, ship, cardBtn(o, 'Approve done', () => act('done-approve', id), 'primary'), sendBack('Send back…', '')),
      d.details && rep ? cardFold('Full report', nWords(rep), mdLite(rep)) : null);
  }
  // pageView(m, o): a page of the task (q page) opened inside the pane: framed sandboxed (its own origin, so it can't
  // reach the dashboard), Markdown drawn here; "open in a tab" and "share on claude.ai…" (q artifact) on its bar.
  function pageView(m, o = {}) {
    cardCss();
    const p = m.page, md = /\.md$/i.test(p.entry);
    const body = md ? h('div', { class: 'md' }, '…') : h('iframe', { src: p.src, title: p.title, sandbox: 'allow-scripts allow-popups allow-popups-to-escape-sandbox', referrerpolicy: 'no-referrer', loading: 'lazy' });
    if (md) fetch(p.src, { cache: 'no-store' }).then(r => r.text()).then(tx => body.replaceChildren(mdLite(tx))).catch(() => { body.textContent = 'Could not read the page.'; });
    return h('section', { class: 'cd-page', 'data-page': p.slug },
      h('div', { class: 'bar' }, h('b', {}, p.title || m.label), h('a', { href: p.src, target: '_blank', rel: 'noopener' }, 'open in a tab ↗'),
        /\.(html?|md)$/i.test(p.entry) && o.id != null ? h('button', { type: 'button', onclick: async () => { if (window.confirm(`Publish "${p.title}" on claude.ai? It stays private to your account until you share it.`)) await actText('page-share', o.id, p.slug); } }, 'share on claude.ai…') : null,
        o.onClose ? h('button', { type: 'button', onclick: o.onClose }, 'close') : null),
      body);
  }

  // ── the task window: a timeline ───────────────────────────────────────────────────────────────
  // The work-log principle, per task (opq.task_timeline builds it): the premise, what it made, then one
  // short line per step, oldest first, each detail one click away. ◆ is you, ● the planner or worker,
  // a small dot the queue itself. A running task's latest line is marked now; a task waiting on you
  // ends with a "Waiting on you" node that carries the buttons. Older lines fold away past 14.
  const TL_CSS = `
.tl-premise { margin: 0; font-size: 15px; line-height: 1.5; color: var(--ink); max-width: 68ch; text-wrap: pretty; }
.tl-wake { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; margin-top: 8px; font-size: 13px; line-height: 1.45; color: var(--ink); }
.tl-wake > span:nth-child(2) { flex: 1 1 16em; min-width: 0; overflow-wrap: anywhere; }
.tl-wake button { font-size: 12px; }
.tl-made { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 10px; }
.tl-made > span { font-size: 11px; text-transform: uppercase; letter-spacing: .08em; font-weight: 600; color: var(--muted); margin-right: 2px; }
.tl-chip { font-size: 12.5px; padding: 3px 10px; border: 1px solid var(--line); border-radius: 999px; color: var(--ink); text-decoration: none;
  background: var(--panel, var(--bg)); white-space: nowrap; }
.tl-chip:hover { border-color: var(--ink); }
.tl { margin-top: 14px; min-width: 0; }
.tl ol { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.tl-day { font-size: 11px; text-transform: uppercase; letter-spacing: .08em; font-weight: 600; color: var(--muted); padding: 10px 0 4px 52px; }
.tl-e { display: grid; grid-template-columns: 40px 12px minmax(0, 1fr); column-gap: 8px; align-items: start; position: relative; padding: 3px 0; }
.tl-e::before { content: ""; position: absolute; left: 53px; top: 0; bottom: 0; width: 1px; background: var(--line); }
.tl-t { font: 11.5px/1.6 var(--mono, ui-monospace, monospace); color: var(--muted); text-align: right; padding-top: 1px; }
.tl-n { width: 10px; height: 10px; margin-top: 5px; border-radius: 50%; position: relative; z-index: 1; justify-self: center;
  background: var(--work, var(--ok)); box-shadow: 0 0 0 3px var(--panel, var(--bg)); }
.tl-e.you .tl-n { border-radius: 1px; transform: rotate(45deg) scale(.9); background: var(--you, var(--accent, var(--warn))); }
.tl-e.queue .tl-n { width: 6px; height: 6px; margin-top: 7px; background: var(--muted); }
.tl-e.now .tl-n { background: var(--ok); box-shadow: 0 0 0 3px var(--panel, var(--bg)), 0 0 0 6px color-mix(in srgb, var(--ok) 28%, transparent); }
.tl-e.wait .tl-n { background: var(--you, var(--warn)); border-radius: 50%; transform: none; }
.tl-b { min-width: 0; font-size: 13.5px; line-height: 1.45; color: var(--ink); overflow-wrap: anywhere; }
.tl-b b { font-weight: 600; }
.tl-e.queue .tl-b { color: var(--muted); font-size: 12.5px; }
.tl-e.queue .tl-b b { font-weight: 500; }
.tl-w { color: var(--muted); }
.tl-w::before { content: " · "; }
.tl-now { font-size: 10.5px; text-transform: uppercase; letter-spacing: .08em; font-weight: 700; color: var(--ok); margin-left: 6px; }
.tl-doc { margin-left: 6px; font-size: 12px; color: var(--ink); text-decoration: underline; text-underline-offset: 2px; white-space: nowrap; }
.tl-e.wait .tl-b { padding-top: 2px; }
.tl-e.wait .stopped, .tl-e.wait .tl-wait { margin-top: 2px; }
.tl-wait { border: 1px solid var(--line); border-left: 4px solid var(--you, var(--warn)); border-radius: 10px; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px;
  background: color-mix(in srgb, var(--you, var(--warn)) 7%, var(--panel, var(--bg))); }
.tl-earlier > summary { cursor: pointer; font-size: 12.5px; color: var(--muted); padding: 4px 0 4px 52px; }
.tl-earlier[open] > summary { margin-bottom: 2px; }
.tl-fold { margin-top: 10px; border: 1px solid var(--line); border-radius: 10px; padding: 8px 12px; min-width: 0; }
.tl-fold > summary { cursor: pointer; font-size: 13px; color: var(--ink); }
.tl-fold > summary span { color: var(--muted); }
.tl-fold pre.plain { white-space: pre-wrap; overflow-wrap: anywhere; }
.tl-raw div { font-size: 12px; line-height: 1.45; color: var(--muted); overflow-wrap: anywhere; padding: 2px 0; }
.tl-raw b { color: var(--ink); font-weight: 500; }
@media (max-width: 520px) {
  .tl-e { grid-template-columns: 34px 12px minmax(0, 1fr); column-gap: 6px; }
  .tl-e::before { left: 45px; } .tl-day, .tl-earlier > summary { padding-left: 46px; }
}
`;
  const tlCss = () => { if (!document.getElementById('gf-tl-css')) document.head.prepend(h('style', { id: 'gf-tl-css' }, TL_CSS)); };
  const tlTime = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  function dayName(ts) {
    const d = new Date(ts * 1000), today = new Date(); today.setHours(0, 0, 0, 0);
    const day = new Date(d); day.setHours(0, 0, 0, 0);
    const diff = Math.round((today - day) / 86400000);
    return diff === 0 ? 'Today' : diff === 1 ? 'Yesterday' : d.toLocaleDateString([], { day: 'numeric', month: 'short' });
  }
  // a link on a line: a web address opens in a new tab; the plan or the report opens its fold below
  function docLink(doc, cls) {
    const pg = /^page:([a-z0-9-]+)$/.exec(doc.url || '');
    if (pg) return h('a', { class: cls, href: '#', onclick: (e) => {  // #134: a page of the task opens in its pane
      e.preventDefault(); const c = document.querySelector(`dialog.task-pane .tp-card[data-page="${pg[1]}"]`); if (c) c.click(); } }, doc.label);
    if (doc.url) return h('a', { class: cls, href: doc.url, target: '_blank', rel: 'noopener' }, doc.label);
    return h('a', { class: cls, href: '#', onclick: (e) => {
      e.preventDefault();
      const f = document.getElementById('tl-' + doc.target);
      if (f) { const pn = f.closest('dialog.task-pane'); if (pn && pn._show) pn._show(f); f.open = true; f.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    } }, doc.label);
  }
  function tlLine(x) {
    return h('li', { class: `tl-e ${x.who}${x.state === 'now' ? ' now' : ''}`, title: x.full || null },
      h('span', { class: 'tl-t' }, tlTime(x.at)), h('span', { class: 'tl-n', 'aria-hidden': 'true' }),
      h('div', { class: 'tl-b' }, h('b', {}, x.title), x.why ? h('span', { class: 'tl-w' }, x.why) : null,
        x.state === 'now' ? h('span', { class: 'tl-now' }, 'now') : null, x.doc ? docLink(x.doc, 'tl-doc') : null));
  }
  // lines with a day heading wherever the day changes (and on the first line of a list)
  function tlList(list) {
    const out = []; let day = null;
    for (const x of list) {
      const d = dayName(x.at);
      if (d !== day) { out.push(h('li', { class: 'tl-day' }, d)); day = d; }
      out.push(tlLine(x));
    }
    return h('ol', {}, out);
  }
  const YOUR_TURN = new Set(['parked', 'plan_ready', 'done_check']);
  function waitNode(t, buttons, pane) {
    if (pane) return h('li', { class: 'tl-e wait' }, h('span', { class: 'tl-t' }, 'now'), h('span', { class: 'tl-n', 'aria-hidden': 'true' }),
      h('div', { class: 'tl-b' }, h('b', {}, 'Your turn'), h('span', { class: 'tl-w' }, t.status === 'parked' ? 'answer, approve or decline' : 'approve the plan or ask for changes')));
    const box = t.status === 'parked' ? stoppedBlock(t, buttons)
      : h('div', { class: 'tl-wait' }, h('div', {}, h('b', {}, 'Your turn: the plan'), h('span', { class: 'tl-w' }, 'read it below, then approve it or ask for changes')),
        h('div', { class: 'btns', style: 'margin-top:0' }, buttons));
    return h('li', { class: 'tl-e wait' }, h('span', { class: 'tl-t' }, 'now'), h('span', { class: 'tl-n', 'aria-hidden': 'true' }),
      h('div', { class: 'tl-b' }, box));
  }
  function timeline(t, buttons, opts = {}) {
    const tl = t.timeline || { entries: [], made: [] }, E = tl.entries || [];
    const keep = E.length > 14 && !opts.all ? 10 : E.length, early = E.slice(0, E.length - keep), late = E.slice(E.length - keep);
    const wrap = h('section', { class: 'tl', 'aria-label': 'Timeline' });
    if (early.length) {
      const a = early[0].at, z = early[early.length - 1].at, same = dayName(a) === dayName(z);
      wrap.append(h('details', { class: 'tl-earlier' },
        h('summary', {}, `${early.length} earlier lines · ${dayName(a)} ${tlTime(a)} to ${same ? '' : dayName(z) + ' '}${tlTime(z)}`),
        tlList(early)));
    }
    const last = tlList(late);
    if (YOUR_TURN.has(t.status)) last.append(waitNode(t, buttons, opts.pane));
    if (!E.length && !YOUR_TURN.has(t.status)) last.append(h('li', { class: 'tl-e queue' }, h('span', { class: 'tl-t' }, ''), h('span', { class: 'tl-n' }),
      h('div', { class: 'tl-b' }, h('b', {}, 'Nothing yet'), h('span', { class: 'tl-w' }, 'a planner picks it up first'))));
    wrap.append(last);
    return wrap;
  }
  const fold = (id, open, title, note, ...kids) => h('details', { class: 'tl-fold' + (id === 'plan' ? ' plan-fold' : ''), id: 'tl-' + id, open: open || null },
    h('summary', {}, h('b', {}, title), note ? h('span', {}, ' · ' + note) : null), ...kids);

  const PAST_PLAN = new Set(['running', 'parked', 'done', 'dropped']);
  // ── pictures in a type box (#64) ─────────────────────────────────────────────────────────────
  // Every type box
  // takes one: paste, drop or the attach button. Each picture is re-drawn on a canvas here first (that drops EXIF and
  // location), at most IMG_SIDE px a side, and sent to /api/image, which strips it again, caps it and saves it under the
  // data dir. The message carries `[image: <path>]` per picture, a file Varys (or a worker it passes it to) can
  // Read; the chat shows it as a thumbnail. Pictures are never in /api/state, so never on the lock screen.
  const IMG_MARK = /\[image: ([^\]\n]+)\]/g;
  const IMG_NAME = /^\d{8}-\d{6}-[0-9a-f]{12}\.(png|jpg)$/;
  const IMG_SIDE = 2400;
  const CLIP_ICON = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.5 11.5l-8.2 8.2a5 5 0 0 1-7.1-7.1l8.6-8.6a3.4 3.4 0 0 1 4.8 4.8l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9"/></svg>';
  const ATT_CSS = `
.att-row { display: flex; flex-wrap: wrap; gap: 6px; flex-basis: 100%; }
.att-row[hidden] { display: none; }
.att-chip { position: relative; width: 52px; height: 52px; border-radius: 9px; overflow: hidden; border: 1px solid var(--line); background: var(--bg); flex: none; }
.att-chip img { width: 100%; height: 100%; object-fit: cover; display: block; }
.att-chip.busy img { opacity: .45; }
.att-chip.busy::after { content: "…"; position: absolute; inset: 0; display: grid; place-items: center; font-weight: 700; color: var(--ink); }
.att-chip.bad { border-color: var(--bad, #c0392b); }
.att-x { position: absolute; top: 2px; right: 2px; width: 18px; height: 18px; padding: 0; border-radius: 50%; border: 0; display: grid; place-items: center;
  font: 600 13px/1 system-ui, sans-serif; background: rgba(0, 0, 0, .6); color: #fff; cursor: pointer; }
.att-btn { flex: none; display: grid; place-items: center; width: 38px; height: 38px; padding: 0; border-radius: 10px; border: 1px solid var(--line);
  background: transparent; color: var(--muted); cursor: pointer; }
.att-btn:hover { color: var(--ink); border-color: var(--ink); }
.att-btn:focus-visible { outline: 2px solid var(--accent, var(--ink)); outline-offset: 1px; }
.att-over { outline: 2px dashed var(--accent, var(--ink)); outline-offset: -2px; }
.att-th { display: inline-block; margin: 6px 6px 0 0; vertical-align: top; }
.att-th img { display: block; max-width: min(240px, 100%); max-height: 170px; border-radius: 8px; border: 1px solid var(--line); background: var(--bg); }
`;
  const attCss = () => { if (!document.getElementById('gf-att-css')) document.head.prepend(h('style', { id: 'gf-att-css' }, ATT_CSS)); };
  async function redraw(file) {
    const url = URL.createObjectURL(file);
    try {
      const img = await new Promise((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => bad(new Error("that isn't a picture this browser can read")); i.src = url; });
      const k = Math.min(1, IMG_SIDE / Math.max(img.naturalWidth || 1, img.naturalHeight || 1));
      const c = document.createElement('canvas');
      c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
      const blob = await new Promise((ok) => c.toBlob(ok, /jpe?g/i.test(file.type) ? 'image/jpeg' : 'image/png', 0.9));
      if (!blob) throw new Error('could not read the picture');
      return blob;
    } finally { URL.revokeObjectURL(url); }
  }
  async function uploadPicture(blob) {
    const r = await fetch('/api/image', { method: 'POST', headers: { 'Content-Type': blob.type, 'X-Varys-Token': TOKEN }, body: blob });
    let j = {};
    try { j = await r.json(); } catch (e) { /* empty */ }
    if (!r.ok || !j.ok) throw new Error(j.error || 'not saved');
    return j;
  }
  // attachable(form, textarea): paste on the textarea, a drop anywhere on the form, the attach button (put .btn and
  // .row where they belong). .text(words) is the message with a line per picture; .busy() while one is uploading.
  function attachable(form, input) {
    attCss();
    const row = h('div', { class: 'att-row', hidden: true });
    const file = h('input', { type: 'file', accept: 'image/*', multiple: true, hidden: true, tabindex: -1, 'aria-hidden': 'true' });
    const btn = h('button', { type: 'button', class: 'att-btn', 'aria-label': 'Attach a picture', title: 'Attach a picture (or paste one, or drop it here)', onclick: () => file.click() });
    btn.innerHTML = CLIP_ICON;
    form.append(file);
    const items = [];
    const draw = () => { row.hidden = !items.length; };
    const drop = (it) => { const i = items.indexOf(it); if (i >= 0) items.splice(i, 1); it.chip.remove(); draw(); };
    function add(f) {
      if (!f || !/^image\//.test(f.type)) return;
      const img = h('img', { alt: f.name || 'a picture' });
      const it = { path: null, busy: true };
      it.chip = h('span', { class: 'att-chip busy', title: f.name || 'a picture' }, img,
        h('button', { type: 'button', class: 'att-x', 'aria-label': 'Remove the picture', onclick: () => drop(it) }, '×'));
      items.push(it); row.append(it.chip); draw();
      (async () => {
        try {
          const blob = await redraw(f);
          img.src = URL.createObjectURL(blob);
          it.path = (await uploadPicture(blob)).path;
          it.chip.classList.remove('busy');
        } catch (e) {
          it.chip.classList.add('bad'); toast('Picture not attached: ' + e.message, true);
          setTimeout(() => drop(it), 2500);
        }
        it.busy = false;
      })();
    }
    const pics = (dt) => [...((dt && dt.files) || [])].filter(f => /^image\//.test(f.type));
    input.addEventListener('paste', (e) => { const fs = pics(e.clipboardData); if (fs.length) { e.preventDefault(); fs.forEach(add); } });
    form.addEventListener('dragover', (e) => { if ([...((e.dataTransfer && e.dataTransfer.types) || [])].includes('Files')) { e.preventDefault(); form.classList.add('att-over'); } });
    form.addEventListener('dragleave', (e) => { if (!form.contains(e.relatedTarget)) form.classList.remove('att-over'); });
    form.addEventListener('drop', (e) => { form.classList.remove('att-over'); const fs = pics(e.dataTransfer); if (fs.length) { e.preventDefault(); fs.forEach(add); } });
    file.addEventListener('change', () => { [...file.files].forEach(add); file.value = ''; });
    return {
      row, btn,
      busy: () => items.some(i => i.busy),
      // sending while a picture is still on its way waits for it (20 s at most)
      ready: async () => { for (let n = 0; n < 200 && items.some(i => i.busy); n++) await new Promise(r => setTimeout(r, 100)); },
      text: (words) => [String(words || '').trim(), ...items.filter(i => i.path).map(i => `[image: ${i.path}]`)].filter(Boolean).join('\n'),
      clear: () => { items.splice(0); row.replaceChildren(); draw(); },
    };
  }
  // A message's words with its pictures as thumbnails (only ours: /api/image serves nothing else)
  function withPictures(text, links) {
    const s = String(text == null ? '' : text), out = [];
    let i = 0, m;
    IMG_MARK.lastIndex = 0;
    while ((m = IMG_MARK.exec(s))) {
      const name = m[1].trim().split('/').pop();
      if (!IMG_NAME.test(name)) continue;
      out.push(...linkify(s.slice(i, m.index).replace(/\n$/, ''), links),
        h('a', { class: 'att-th', href: '/api/image/' + name, target: '_blank', rel: 'noopener', title: 'A picture you attached' },
          h('img', { src: '/api/image/' + name, alt: 'a picture you attached', loading: 'lazy' })));
      i = m.index + m[0].length;
    }
    out.push(...linkify(s.slice(i), links));
    return out;
  }

  // ── how a task performed (q perf), in the pane's Details ───────────────────────────────────────
  const PERF_CSS = `
.pf-bar { display: flex; height: 12px; border-radius: 999px; overflow: hidden; background: var(--bar, var(--line)); margin: 10px 0 8px; }
.pf-bar span { display: block; height: 100%; min-width: 2px; }
.pf-legend { display: grid; grid-template-columns: 12px minmax(0, 1fr) auto auto; gap: 3px 8px; font-size: 12.5px; align-items: center; }
.pf-legend i { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
.pf-legend .r { text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }
.pf-why { font-size: 12.5px; margin: 4px 0 0; padding-left: 18px; } .pf-why li { margin: 1px 0; }
.pf-facts { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 4px 12px; font-size: 12.5px; margin-top: 10px; }
.pf-facts dt { color: var(--muted); } .pf-facts dd { margin: 0; overflow-wrap: anywhere; }
.pf-spans { font-size: 12px; color: var(--muted); margin-top: 8px; } .pf-spans div { padding: 1px 0; overflow-wrap: anywhere; }
.pf-spans b { color: var(--ink); font-weight: 500; }
`;
  const dur = (s) => { s = Math.max(0, Math.round(s || 0)); if (s < 60) return s + 's'; let m = Math.floor(s / 60); if (m < 60) return m + 'm';
    let hh = Math.floor(m / 60); m %= 60; if (hh < 48) return hh + 'h' + (m ? ' ' + String(m).padStart(2, '0') + 'm' : ''); const d = Math.floor(hh / 24); hh %= 24; return d + 'd' + (hh ? ' ' + hh + 'h' : ''); };
  const STATE_COLOR = { inbox: 'var(--muted)', planning: 'color-mix(in srgb, var(--accent) 55%, var(--panel))', plan_ready: 'var(--warn)',
    ready: 'color-mix(in srgb, var(--bad) 55%, var(--panel))', running: 'var(--ok)', parked: 'color-mix(in srgb, var(--warn) 60%, var(--bad))',
    done: 'var(--line)', dropped: 'var(--line)' };
  const STATE_NAME = { inbox: 'Waiting for a planner', planning: 'Planning', plan_ready: 'Plan waiting for you', ready: 'Approved, not started',
    running: 'Running', parked: 'Parked, waiting on you', done: 'Done (before a redo)', dropped: 'Dropped' };
  async function fillPerf(box, id) {
    if (!document.getElementById('gf-perf-css')) document.head.prepend(h('style', { id: 'gf-perf-css' }, PERF_CSS));
    let p;
    try { const r = await fetch('/api/perf/' + id, { cache: 'no-store' }); p = await r.json(); if (p.error) throw new Error(p.error); }
    catch (e) { box.querySelector('summary span').textContent = ' · couldn\'t read it (' + e.message + ')'; return; }
    const lt = p.launches || {}, wall = p.wall || 1;
    box.querySelector('summary span').textContent = ` · ${dur(p.wall)}${p.ongoing ? ' so far' : ''} · ${dur(p.waiting_on_operator)} waiting on you`
      + (lt.failed ? ` · ${lt.failed} failed launch${lt.failed > 1 ? 'es' : ''}` : '') + ` · ${p.outcome}`;
    const order = ['inbox', 'planning', 'plan_ready', 'ready', 'running', 'parked', 'done_check', 'done', 'dropped'];
    const bar = h('div', { class: 'pf-bar', role: 'img', 'aria-label': 'time in each state' },
      p.spans.filter(s => s.secs > 0).map(s => h('span', { style: `flex:${s.secs} 0 0;background:${STATE_COLOR[s.state] || 'var(--muted)'}`,
        title: `${STATE_NAME[s.state] || s.state} · ${dur(s.secs)} from ${whenTxt(s.start)}${s.why ? ' · ' + s.why : ''}` })));
    const legend = h('div', { class: 'pf-legend' });
    for (const st of order) {
      const v = p.totals[st] || 0; if (v < 1) continue;
      legend.append(h('i', { style: `background:${STATE_COLOR[st]}` }), h('span', {}, STATE_NAME[st] || st), h('span', { class: 'r' }, dur(v)),
        h('span', { class: 'r' }, Math.round(100 * v / wall) + '%'));
    }
    const why = (p.waits_grouped || Object.entries(p.ready_not_started || {})).slice().sort((a, b) => b[1] - a[1]);
    const fb = Object.entries(lt.failed_by || {}).map(([k, n]) => `${n} ${k.replace('-', ' ')}`).join(', ');
    const tk = p.tokens;
    const list = (xs, f) => (xs || []).length ? h('ul', { class: 'pf-why', style: 'margin:0' }, xs.map(x => h('li', {}, f(x)))) : '0';
    const facts = h('dl', { class: 'pf-facts' },
      h('dt', {}, 'Launches'), h('dd', {}, `${lt.tries || 0} tries · ${lt.started || 0} started · ${lt.failed || 0} failed${fb ? ' (' + fb + ')' : ''}`),
      h('dt', {}, 'Nudges'), h('dd', {}, String((p.nudges || []).length) + ((p.nudges || []).length ? ' · ' + p.nudges.map(n => whenTxt(n.at)).join(', ') : '')),
      h('dt', {}, 'Parks'), h('dd', {}, list(p.parks, x => `${whenTxt(x.at)}: ${x.why}`)),
      h('dt', {}, 'Gate blocks'), h('dd', {}, list(p.gate_blocks, x => `${whenTxt(x.at)} (${x.category}): ${x.reason.slice(0, 70)}${x.reason.length > 70 ? '…' : ''}`)),
      h('dt', {}, 'Accounts'), h('dd', {}, (p.accounts || []).join(', ') || '–'),
      tk ? h('dt', {}, 'Tokens') : null, tk ? h('dd', {}, `${tk.output.toLocaleString()} output`
        + (tk.subagents && tk.subagents.replies ? ` (${tk.main.output.toLocaleString()} main thread, ${tk.subagents.output.toLocaleString()} by ${tk.subagents.count} sub-agent${tk.subagents.count === 1 ? '' : 's'})` : '')
        + ` · ${(tk.input + tk.cache_read + tk.cache_write).toLocaleString()} input (${tk.cache_read.toLocaleString()} from cache) · ${tk.sessions} session file(s)`) : null,
      h('dt', {}, 'Outcome'), h('dd', {}, p.outcome),
      h('dt', {}, 'From'), h('dd', {}, p.source === 'events' ? 'its event history (replayed)' : p.source === 'transitions' ? 'recorded changes' : 'its events, then recorded changes'));
    const spans = h('details', { class: 'tl-earlier' }, h('summary', { style: 'padding-left:0' }, `Every span (${p.spans.length})`),
      h('div', { class: 'pf-spans' }, p.spans.map(s => h('div', {}, `${whenTxt(s.start)} · `, h('b', {}, STATE_NAME[s.state] || s.state), ` · ${dur(s.secs)}${s.why ? ' · ' + s.why : ''}`))));
    box.replaceChildren(box.querySelector('summary'), bar, legend,
      why.length ? h('div', { class: 'pf-facts', style: 'display:block' }, h('span', { style: 'color:var(--muted)' }, 'Approved but not started, why:'),
        h('ul', { class: 'pf-why' }, why.map(([w, sec, n]) => h('li', {}, `${dur(sec)} · ${w}${n > 1 ? ` (${n} readings)` : ''}`)))) : null,
      facts, spans);
  }

  // ── the task pane (#64) ─────────────────────────────────────────────────────────────────────
  // One pane per page, both views: openTaskPane(id, {after, btn}). At the desk it floats in the
  // middle (1160 × 820 at most); on a phone it is a full-screen sheet with Now · History · Details tabs. The box goes to
  // Varys tagged with the task (POST /api/task/N/say), never into the agent; parked on a question it answers it
  // (q answer), a plan waiting can be sent back with your words (q revise). It refreshes every 5 s while open.
  const PANE_CSS = `
dialog.task-pane { width: min(1160px, calc(100vw - 48px)); height: min(820px, calc(100vh - 48px)); max-width: none; max-height: none; margin: auto;
  padding: 0; border: 1px solid var(--line); border-radius: 16px; background: var(--panel); color: var(--ink); box-shadow: 0 24px 80px rgba(0, 0, 0, .3);
  overflow: hidden; font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
dialog.task-pane[open] { display: flex; flex-direction: column; }
dialog.task-pane::backdrop { background: rgba(10, 12, 16, .45); }
.task-pane button { font: inherit; }
.tp-hd { flex: none; display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; padding: 14px 18px 12px; border-bottom: 1px solid var(--line); }
.tp-hd-t { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.tp-line { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; font-size: 12.5px; color: var(--muted); }
.tp-st { font-size: 11.5px; font-weight: 600; letter-spacing: .03em; padding: 1px 9px; border-radius: 999px; border: 1px solid var(--line); color: var(--ink); white-space: nowrap; }
.tp-st.running, .tp-st.planning { border-color: var(--ok); color: var(--ok); }
.tp-st.parked, .tp-st.plan_ready { border-color: var(--you, var(--warn)); background: color-mix(in srgb, var(--you, var(--warn)) 14%, transparent);
  color: color-mix(in srgb, var(--you, var(--warn)) 62%, var(--ink)); }
.tp-id { font-family: var(--mono, ui-monospace, monospace); }
.tp-sess { font-family: var(--mono, ui-monospace, monospace); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 30ch; }
.tp-title { margin: 0; font-size: 17px; line-height: 1.3; font-weight: 650; overflow-wrap: anywhere; }
.tp-acct { font-size: 12.5px; color: var(--muted); }
.tp-acct::before { content: "◉ "; color: var(--acct, var(--accent, var(--ok))); }
.tp-hd-r { display: flex; align-items: flex-start; gap: 6px; flex: none; } .tp-pin { display: inline-flex; padding-top: 4px; } .tp-pin .pin-star { width: 30px; height: 30px; font-size: 19px; }
.tp-x { flex: none; width: 34px; height: 34px; border-radius: 10px; border: 1px solid var(--line); background: transparent; color: var(--ink); font-size: 19px; line-height: 1; cursor: pointer; padding: 0; }
.tp-x:hover { border-color: var(--ink); }
.tp-tabs { display: none; }
.tp-body { flex: 1 1 auto; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 340px); grid-template-rows: minmax(0, 1fr) auto;
  grid-template-areas: "now side" "foot side"; }
.tp-now { grid-area: now; min-height: 0; min-width: 0; display: flex; flex-direction: column; gap: 12px; padding: 14px 18px 10px; overflow-y: auto; }
.tp-intro { flex: none; display: flex; flex-direction: column; gap: 6px; }
.tp-intro .tl-premise { font-size: 14.5px; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; cursor: default; }
.tp-intro .tl-premise.all { display: block; }
.tp-facts { display: flex; flex-wrap: wrap; gap: 2px 16px; font-size: 12.5px; color: var(--muted); }
.tp-facts b { color: var(--ink); font-weight: 500; }
.tp-intro .tl-made { margin-top: 0; }
.tp-cards { flex: none; display: flex; gap: 10px; overflow-x: auto; padding-bottom: 2px; }
.tp-cards[hidden] { display: none; }
.tp-card { flex: 0 0 auto; width: 228px; display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 1px 10px; align-items: center; padding: 9px 11px;
  border: 1px solid var(--line); border-radius: 12px; background: var(--panel); color: var(--ink); text-decoration: none; text-align: left; cursor: pointer; }
.tp-wrap { position: relative; flex: 0 0 auto; } .tp-wrap .tp-card { padding-right: 34px; } .tp-wrap .pin-star { position: absolute; top: 5px; right: 5px; }
.tp-card:hover { border-color: color-mix(in srgb, var(--accent, var(--ink)) 55%, var(--line)); }
.tp-card .k { grid-row: span 2; align-self: start; font: 700 10px/1 var(--mono, ui-monospace, monospace); letter-spacing: .06em; padding: 5px 6px; border-radius: 6px;
  background: color-mix(in srgb, var(--accent, #2f5bd3) 14%, transparent); color: var(--accent, #2f5bd3); }
.tp-card .k.pr { background: color-mix(in srgb, var(--ok) 15%, transparent); color: var(--ok); }
.tp-card .k.doc { background: color-mix(in srgb, var(--warn) 17%, transparent); color: var(--warn); }
.tp-card .k.plan { background: color-mix(in srgb, var(--ink) 9%, transparent); color: var(--ink); }
.tp-card .t { font-weight: 600; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.tp-card .s { font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.tp-card.pending { border-style: dashed; cursor: default; }
.tp-card.pending .s { color: var(--warn); }
.tp-main { flex: 1 1 auto; min-height: 240px; display: flex; flex-direction: column; min-width: 0; }
.tp-mb { flex: 1 1 auto; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; }
.tp-mb[hidden], .tp-chat[hidden] { display: none; }
.tp-mh { font-size: 11.5px; font-weight: 600; letter-spacing: .07em; text-transform: uppercase; color: var(--muted); display: flex; gap: 8px; align-items: baseline; }
.tp-mh span { text-transform: none; letter-spacing: 0; font-weight: 400; }
.tp-block { border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.tp-block.yours { border-left: 4px solid var(--you, var(--warn)); background: color-mix(in srgb, var(--you, var(--warn)) 7%, var(--panel)); }
.tp-block b.h { font-size: 15px; }
.tp-block .w { font-size: 13px; color: var(--muted); }
.tp-block pre.plain { margin: 0; }
.tp-block .btns { margin-top: 2px; }
.tp-chatln { font-size: 12.5px; color: var(--muted); }
.tp-chatln button, .tp-chat-hd button { font-size: 12.5px; padding: 0; border: 0; background: none; color: var(--accent, var(--ink)); text-decoration: underline; cursor: pointer; }
.tp-chat { flex: 1 1 auto; min-height: 0; display: flex; flex-direction: column; border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
.tp-chat-hd { flex: none; display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; padding: 8px 14px; border-bottom: 1px solid var(--line); font-size: 12.5px; color: var(--muted); }
.tp-chat-hd b { color: var(--ink); font-size: 13px; }
.tp-chat-hd .live { color: var(--ok); }
.tp-chat-hd .ro { margin-left: auto; }
.tp-chat-log { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
.task-pane .chatv { padding: 12px 16px 16px; font-size: 14px; }
.cl-cause.cl-via .cl-tag { color: var(--you, var(--warn)); }
.tp-foot { grid-area: foot; min-width: 0; padding: 8px 18px 14px; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 6px; }
.tp-talk { display: flex; flex-direction: column; gap: 2px; font-size: 12.5px; line-height: 1.4; max-height: 84px; overflow-y: auto; }
.tp-talk:empty { display: none; }
.tp-talk div { display: grid; grid-template-columns: 3em auto minmax(0, 1fr); gap: 8px; align-items: baseline; }
.tp-talk time { color: var(--muted); font-variant-numeric: tabular-nums; }
.tp-talk b { font-weight: 600; white-space: nowrap; }
.tp-talk b.you { color: var(--c-you, var(--accent)); } .tp-talk b.gf { color: var(--c-gf, var(--ok)); }
.tp-talk span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.tp-talk em { font-style: normal; color: var(--muted); }
.tp-box { display: flex; flex-direction: column; gap: 6px; margin: 0; }
.tp-modes { display: inline-flex; align-self: flex-start; border: 1px solid var(--line); border-radius: 9px; overflow: hidden; }
.tp-modes[hidden] { display: none; }
.tp-modes button { border: 0; border-left: 1px solid var(--line); border-radius: 0; padding: 4px 12px; background: transparent; color: var(--muted); font-size: 12.5px; cursor: pointer; }
.tp-modes button:first-child { border-left: 0; }
.tp-modes button[aria-checked="true"] { background: var(--ink); color: var(--bg); }
.tp-row { display: flex; gap: 8px; align-items: flex-end; flex-wrap: wrap; }
.tp-row textarea { flex: 1 1 0; min-width: 0; resize: none; font: inherit; font-size: 14px; line-height: 1.45; padding: 9px 11px; border-radius: 11px;
  border: 1px solid var(--line); background: var(--bg); color: var(--ink); max-height: 30vh; }
.tp-row textarea:focus { outline: none; border-color: var(--accent, var(--ink)); }
.tp-send { flex: none; height: 38px; padding: 0 16px; border-radius: 10px; border: 0; background: var(--accent, var(--ink)); color: var(--accent-ink, var(--bg)); font-weight: 600; cursor: pointer; }
.tp-send:disabled { opacity: .5; cursor: default; }
.tp-hint { font-size: 12px; color: var(--muted); }
.tp-side { grid-area: side; min-height: 0; min-width: 0; display: flex; flex-direction: column; border-left: 1px solid var(--line);
  background: color-mix(in srgb, var(--bg) 45%, var(--panel)); }
.tp-sidetabs { flex: none; display: flex; gap: 2px; padding: 8px 10px 0; border-bottom: 1px solid var(--line); }
.tp-sidetabs button, .tp-tabs button { border: 0; border-bottom: 2px solid transparent; border-radius: 0; background: transparent; color: var(--muted); padding: 6px 10px 7px;
  font-size: 13px; cursor: pointer; }
.tp-sidetabs button[aria-selected="true"], .tp-tabs button[aria-selected="true"] { color: var(--ink); border-bottom-color: var(--ink); font-weight: 600; }
.tp-n { font-size: 11.5px; color: var(--muted); font-weight: 400; }
.tp-hist, .tp-details { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 6px 14px 16px; }
.task-pane[data-side="history"] .tp-details, .task-pane[data-side="details"] .tp-hist { display: none; }
.tp-hist .tl { margin-top: 4px; }
.tp-details h4 { margin: 14px 0 6px; font-size: 11.5px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); font-weight: 600; }
.tp-details h4:first-child { margin-top: 6px; }
.tp-details .prio-ctl button { min-width: 0; padding: 5px 7px; }
.tp-details .prio-ctl button small { display: none; }
.tp-details .tl-fold pre.plain { white-space: pre-wrap; }
@media (max-width: 640px) {
  dialog.task-pane { width: 100vw; height: 100vh; height: 100dvh; max-width: 100vw; max-height: 100dvh; margin: 0; border: 0; border-radius: 0; }
  .tp-hd { padding: 10px 12px 8px; }
  .tp-title { font-size: 16px; }
  .tp-tabs { display: flex; flex: none; gap: 2px; padding: 0 8px; border-bottom: 1px solid var(--line); }
  .tp-body { grid-template-columns: minmax(0, 1fr); grid-template-areas: "now" "foot"; }
  .tp-side { grid-area: now; border-left: 0; }
  .tp-sidetabs { display: none; }
  .task-pane[data-tab="now"] .tp-side { display: none; }
  .task-pane:not([data-tab="now"]) .tp-now { display: none; }
  .tp-now { padding: 10px 12px 8px; gap: 10px; }
  .tp-intro .tl-premise { -webkit-line-clamp: 2; font-size: 13.5px; }
  .tp-facts, .tp-intro .kb-who { display: none; }
  .tp-card { width: 200px; }
  .tp-main { min-height: 200px; }
  .tp-foot { padding: 6px 12px calc(10px + env(safe-area-inset-bottom, 0px)); }
  .tp-hint { display: none; }
  .tp-talk { max-height: 52px; }
  /* #310: on a phone the close, the tabs and Send are 44 px targets, and the box is 16 px (an iPhone zooms in on less) */
  .tp-x { width: 44px; height: 44px; }
  .tp-tabs button { min-height: 44px; padding-inline: 12px; }
  .tp-row textarea { font-size: 16px; }
  .tp-send { height: 44px; }
}
`;
  const paneCss = () => { if (!document.getElementById('gf-pane-css')) document.head.append(h('style', { id: 'gf-pane-css' }, PANE_CSS)); };
  const chatCss = () => { if (!document.getElementById('gf-chat-css')) document.head.prepend(h('style', { id: 'gf-chat-css' }, CHAT_CSS)); };
  const ST_WORDS = { inbox: 'inbox', planning: 'planning', plan_ready: 'plan ready', ready: 'up next', running: 'running', parked: 'waiting on you', done_check: 'done? waiting on you', done: 'done', dropped: 'dropped' };
  const CARD_KIND = { artifact: ['PAGE', '', 'Page · opens on claude.ai'], pr: ['PR', 'pr', 'Pull request'], issue: ['ISSUE', 'pr', 'GitHub issue'],
    google: ['DOC', 'doc', 'Google'], video: ['VIDEO', '', 'Video'], link: ['LINK', '', ''] };
  const paneAcct = (n) => `var(--a-${String(n).replace(/[^\w-]/g, '')}, var(--accent, var(--muted)))`;
  // the state's own buttons (a parked task's are in "Where it stopped")
  function stateButtons(t, b) {
    switch (t.status) {
      case 'inbox': return t.hands === 'mine' ? [b('Drop', 'drop', 'danger')] : [b('Plan now', 'now'), b('Just do it', 'go'), b('Drop', 'drop', 'danger')];
      case 'plan_ready': return [b('Approve', 'approve', 'primary'), b('Change…', 'revise', '', true, 'What should change in the plan?'), b('Decline', 'decline', 'danger')];
      case 'ready': return [t.now_flag || t.hands === 'mine' ? null : b('Run now', 'now', 'primary'), b('Drop', 'drop', 'danger')];
      case 'parked': return parkedButtons(t, b);
      case 'done_check': return [b('Approve done', 'done-approve', 'primary'), b('Send back…', 'send-back', '', true, 'What is missing?')];  // #374
      case 'done': return t.reviewed ? [] : [b('OK', 'ok'), b('Redo…', 'redo', '', true, 'What is missing?')];
      case 'running': case 'planning': return [b('Drop', 'drop', 'danger')];
      default: return [];
    }
  }
  const PANE_MODES = {
    answer: { label: 'Answer the question', ph: () => 'Your answer…', hint: () => 'The task resumes with your answer, as with the Answer button.' },
    say: { label: 'Ask Varys', ph: (t) => `Tell Varys about #${t.id}…`,
      hint: (t) => t.status === 'running' || t.status === 'planning'
        ? `Goes to Varys, who passes it to the ${t.status === 'planning' ? 'planner' : 'worker'} at its next step. It is never cut off mid-step.`
        : 'Goes to Varys, tagged with this task. It answers you, or acts on the task, at its next pause.' },
    revise: { label: 'Change the plan', ph: () => 'What should change in the plan?', hint: () => 'Its planner rewrites the plan with your words, as with Change….' },
  };
  const paneModes = (t) => t.status === 'parked' && parked(t).question ? ['answer', 'say'] : t.status === 'plan_ready' ? ['say', 'revise'] : ['say'];
  let taskPane = null;
  function buildPane() {
    paneCss(); parkCss(); tlCss(); schedStyles(); linkCss(); chatCss(); attCss();
    const P = { id: null, t: null, opts: {}, sig: '', status: null, chatOn: false, mode: 'say', modesKey: '', seq: 0, boxFor: null };
    const E = {};
    E.st = h('span', { class: 'tp-st' }); E.prio = h('span'); E.id = h('span', { class: 'tp-id' }); E.sess = h('span', { class: 'tp-sess' });
    E.title = h('h2', { class: 'tp-title', id: 'tp-title' }); E.acct = h('div', { class: 'tp-acct' });
    const dlg = h('dialog', { class: 'task-pane', id: 'task-pane', 'aria-labelledby': 'tp-title', 'data-tab': 'now', 'data-side': 'history' });
    // the header is a <div>, not a <header>: the classic page styles every <header>
    const hd = h('div', { class: 'tp-hd' }, h('div', { class: 'tp-hd-t' }, h('div', { class: 'tp-line' }, E.st, E.prio, E.id, E.sess), E.title, E.acct),
      h('div', { class: 'tp-hd-r' }, E.pinHost = h('span', { class: 'tp-pin' }),
        h('button', { type: 'button', class: 'tp-x', 'aria-label': 'Close', title: 'Close (Esc)', onclick: () => dlg.close() }, '×')));
    E.n1 = h('span', { class: 'tp-n' }); E.n2 = h('span', { class: 'tp-n' });
    const tab = (k, ...label) => h('button', { type: 'button', role: 'tab', 'data-tab': k, 'aria-selected': String(k === 'now'), onclick: () => setTab(k) }, ...label);
    E.tabs = h('div', { class: 'tp-tabs', role: 'tablist', 'aria-label': 'Parts of the task' }, tab('now', 'Now'), tab('history', 'History ', E.n1), tab('details', 'Details'));
    E.intro = h('section', { class: 'tp-intro', 'aria-label': 'What it is' });
    E.cards = h('section', { class: 'tp-cards', 'aria-label': 'What it made', hidden: true });
    E.mb = h('div', { class: 'tp-mb' });
    E.chatHd = h('div', { class: 'tp-chat-hd' });
    E.chatLog = h('div', { class: 'gfc-log tp-chat-log', id: 'task-chat-log', 'aria-live': 'polite' });
    E.chat = h('div', { class: 'tp-chat', hidden: true }, E.chatHd, E.chatLog);
    E.main = h('section', { class: 'tp-main', 'aria-label': 'What it needs from you, or its chat' }, E.mb, E.chat);
    E.now = h('div', { class: 'tp-now' }, E.intro, E.cards, E.main);
    E.talk = h('div', { class: 'tp-talk', 'aria-live': 'polite', 'aria-label': 'What you told Varys here' });
    E.modes = h('div', { class: 'tp-modes', role: 'radiogroup', 'aria-label': 'Where your words go', hidden: true });
    E.ta = h('textarea', { rows: 1, 'aria-label': 'Your words about this task' });
    E.send = h('button', { type: 'submit', class: 'tp-send' }, 'Send');
    // #310: on the phone app (GF.phone) Send leaves the focus in the box, so the keyboard stays up
    E.send.addEventListener('mousedown', (e) => { if (window.GF && window.GF.phone) e.preventDefault(); });
    E.hint = h('div', { class: 'tp-hint' });
    E.form = h('form', { class: 'tp-box' });
    const att = attachable(E.form, E.ta);
    E.row = h('div', { class: 'tp-row' }, att.row, att.btn, E.ta, E.send);
    E.form.append(E.modes, E.row, E.hint);
    // #297: a line of its chat answered: above the box, and sent with the words (Ask Varys only)
    const paneReply = replyBar(E.form, E.ta, { before: E.row, onChange: () => chat && chat.markPicked() });
    // #80: "/" here offers the task's own commands (/approve means this task); anything else is said about it as before.
    // A command's answer shows above the box (and in the chat, kept).
    const tmenu = slashMenu(E.ta, { task: () => P.id, host: E.form, state: () => P.opts.state ? P.opts.state() : null, submit: () => E.form.requestSubmit() });
    E.slash = h('div', { class: 'tp-slash', 'aria-live': 'polite', hidden: true });
    E.foot = h('div', { class: 'tp-foot' }, E.talk, E.slash, E.form);
    const side = (k, ...label) => h('button', { type: 'button', role: 'tab', 'data-side': k, 'aria-selected': String(k === 'history'), onclick: () => setSide(k) }, ...label);
    E.sidetabs = h('div', { class: 'tp-sidetabs', role: 'tablist', 'aria-label': 'History or details' }, side('history', 'History ', E.n2), side('details', 'Details'));
    E.hist = h('div', { class: 'tp-hist', tabindex: 0, 'aria-label': 'History' });
    E.details = h('div', { class: 'tp-details', 'aria-label': 'Details' });
    E.side = h('aside', { class: 'tp-side' }, E.sidetabs, E.hist, E.details);
    dlg.append(hd, E.tabs, h('div', { class: 'tp-body' }, E.now, E.side, E.foot));
    document.body.append(dlg);

    function setSide(k) {
      dlg.dataset.side = k;
      E.sidetabs.querySelectorAll('[data-side]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.side === k)));
    }
    function setTab(k) {
      dlg.dataset.tab = k;
      E.tabs.querySelectorAll('[data-tab]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === k)));
      if (k !== 'now') setSide(k);
    }
    // a fold in Details (the plan, the report …) asked for from a card or a timeline line
    dlg._show = (fold) => { if (!E.details.contains(fold)) return; if (matchMedia('(max-width: 640px)').matches) setTab('details'); else setSide('details'); };

    const chat = mountChat({ log: E.chatLog, url: () => (P.id != null && P.chatOn && dlg.open ? `/api/task/${P.id}/chat` : ''), active: () => dlg.open && P.chatOn,
      replyInput: E.ta, replyGet: () => paneReply.get(),
      onReply: (m) => { if (m && P.mode !== 'say' && P.t) { P.mode = 'say'; drawBox(P.t); } paneReply.set(m); },
      agentName: 'Worker', queueTag: 'Queue', fold: false, busyText: 'Working',
      emptyText: 'No session yet: the chat starts when a planner picks this task up.',
      tagFor: (poke) => poke.startsWith(STEER_TAG) ? { tag: 'From you, via Varys', text: poke.slice(STEER_TAG.length).replace(/\s+—\s+fold this in and keep going[\s\S]*$/, '').trim(), cls: 'cl-via' } : null,
      onLines: (ls, j) => chatHead(j) });
    function chatHead(j) {
      const t = P.t; if (!t) return;
      const live = t.status === 'running' || t.status === 'planning', busy = j && j.state === 'busy';
      const who = t.status === 'planning' ? 'Planner' : (t.sessions || []).includes('worker') ? 'Worker' : 'Planner';
      E.chatHd.replaceChildren(h('b', {}, 'Its chat'),
        live ? h('span', { class: 'live' }, busy ? '● working now' : '● open') : h('span', {}, 'ended'),
        h('span', { class: 'ro' }, `${who} · read only`),
        ...(P.chatOn && !chatFirst(t) ? [h('button', { type: 'button', onclick: () => { P.chatOn = false; drawMain(); } }, YOUR_TURN.has(t.status) ? 'Back to what it needs' : 'Back')] : []));
    }
    const chatFirst = (t) => (t.status === 'running' || t.status === 'planning') && (t.sessions || []).length > 0;

    // a button that runs the q command, then redraws the pane and the page under it
    const b = (label, action, cls, needsText, prompt) => h('button', { type: 'button', class: [P.opts.btn, cls].filter(Boolean).join(' ') || null, 'data-act': action,
      onclick: async (e) => { e.stopPropagation(); if (await act(action, P.id, needsText, prompt)) { P.sig = ''; await refresh(); P.opts.after && P.opts.after(); } } }, label);
    const again = () => { P.sig = ''; refresh(); P.opts.after && P.opts.after(); };

    function drawHead(t) {
      E.st.className = 'tp-st ' + t.status; E.st.textContent = ST_WORDS[t.status] || t.status.replace('_', ' ');
      E.prio.replaceChildren(t.status === 'done' || t.status === 'dropped' ? '' : prioBadge(t.prio));
      if (E.pinHost.dataset.t !== String(t.id)) { E.pinHost.dataset.t = String(t.id); E.pinHost.replaceChildren(pinStar('task:' + t.id, '#' + t.id + ' ' + t.title)); }
      E.id.textContent = '#' + t.id; E.sess.textContent = t.session || ''; E.sess.title = t.session || '';
      E.title.textContent = t.title;
      E.acct.textContent = t.account_line || '';
      E.acct.hidden = !t.account_line;
      if (t.session && t.session_account) { E.acct.style.setProperty('--acct', (P.opts.acctVar || paneAcct)(t.session_account)); E.acct.dataset.acct = t.session_account; }
      else { E.acct.style.removeProperty('--acct'); delete E.acct.dataset.acct; }
    }
    function drawIntro(t) {
      const tl = t.timeline || {};
      const prem = tl.premise && tl.premise !== t.title  // the title says it already when there's no premise yet
        ? h('p', { class: 'tl-premise', title: 'Click to read it all', onclick: (e) => e.currentTarget.classList.toggle('all') }, tl.premise) : null;
      const fact = (k, v) => v ? h('span', {}, k + ' ', h('b', {}, v)) : null;
      const approved = (t.history || []).filter(e => e.kind === 'approved-plan').pop();
      const facts = h('div', { class: 'tp-facts' }, fact('asked', t.created_at ? whenTxt(t.created_at) : ''), fact('size', t.size), fact('stake', t.stake),
        fact('due', t.due ? String(t.due).slice(0, 10) : ''), fact('plan', approved ? 'approved ' + whenTxt(approved.at) : t.status === 'plan_ready' ? 'waiting for you' : ''),
        t.hold ? fact('held', t.hold) : null);
      const kb = t.kb || {}, firstProject = (kb.pages || []).find(p => p.kind === 'project');
      const who = (kb.pages || []).length || kb.decisions ? h('div', { class: 'tl-made kb-who' }, h('span', {}, 'Who and what'),
        (kb.pages || []).slice(0, 8).map(p => h('button', { type: 'button', class: 'tl-chip', 'data-kind': p.kind, title: p.summary || '',
          onclick: () => openPeople(p.slug) }, p.name + (p.kind === 'person' && p.summary ? ' · ' + p.summary.split(/[,;·(]/)[0].trim().slice(0, 28) : ''))),
        kb.decisions ? h('button', { type: 'button', class: 'tl-chip', onclick: () => openPeople(firstProject ? firstProject.slug : null, 'decisions') },
          `${kb.decisions} decision${kb.decisions === 1 ? '' : 's'}`) : null) : null;
      E.intro.replaceChildren(...[prem, facts, who].filter(Boolean));
    }
    // #390: a card that made a link gets a star: pinned, it is on the Pins page, Home and the phone
    const starred = (card, url, title) => h('div', { class: 'tp-wrap' }, card, pinStar(url, title));
    function drawCards(t) {
      const tl = t.timeline || {}, out = [];
      for (const d of tl.made || []) {
        if (d.page) {  // #134: a page of the task, opened here (sandboxed), not on claude.ai
          out.push(h('button', { type: 'button', class: 'tp-card', 'data-page': d.page.slug, title: 'Opens here', onclick: () => openPage(d.page.slug) },
            h('span', { class: 'k' }, 'PAGE'), h('span', { class: 't' }, d.label || d.page.title), h('span', { class: 's' }, 'opens here')));
          out[out.length - 1] = starred(out[out.length - 1], d.page.src, d.label || d.page.title);
          continue;
        }
        if (!d.url || !safeHref(d.url)) continue;
        const [k, cls, sub] = CARD_KIND[linkKind(d.url)] || CARD_KIND.link;
        out.push(h('a', { class: 'tp-card', href: d.url, target: '_blank', rel: 'noopener noreferrer', title: d.url },
          h('span', { class: 'k ' + cls }, k), h('span', { class: 't' }, d.label || linkLabel(d.url)), h('span', { class: 's' }, (sub || linkLabel(d.url)) + ' ↗')));
        out[out.length - 1] = starred(out[out.length - 1], d.url, d.label || linkLabel(d.url));
      }
      for (const a of t.artifacts || []) {
        out.push(h('div', { class: 'tp-card pending', title: a.status === 'failed' ? 'It could not be published' : 'A publisher on your account puts it up; the link comes here' },
          h('span', { class: 'k' }, 'PAGE'), h('span', { class: 't' }, a.title), h('span', { class: 's' }, a.status === 'failed' ? 'not published' : 'being published…')));
      }
      if (t.plan || t.plan_summary) {
        const approved = (t.history || []).filter(e => e.kind === 'approved-plan').pop();
        out.push(h('button', { type: 'button', class: 'tp-card', onclick: () => { const f = document.getElementById('tl-plan'); if (f) { f.open = true; dlg._show(f); f.scrollIntoView({ block: 'start' }); } } },
          h('span', { class: 'k plan' }, 'PLAN'), h('span', { class: 't' }, 'The plan'),
          h('span', { class: 's' }, approved ? 'approved ' + whenTxt(approved.at) : t.status === 'plan_ready' ? 'waiting for you' : 'open to read')));
      }
      E.cards.replaceChildren(...out);
      E.cards.hidden = !out.length;
    }
    // #134: a page of the task in the main area, until closed
    function openPage(slug) { P.page = slug; P.chatOn = false; drawMain(); E.mb.scrollIntoView({ block: 'start' }); }
    const cardOpts = (t) => ({ id: t.id, btn: P.opts.btn, after: again, prio: t.prio, made: (t.timeline || {}).made || [], onPage: openPage });
    // the main area: what it needs from you; or, when it needs nothing and is working, its chat
    function drawMain() {
      const t = P.t; if (!t) return;
      E.mb.hidden = P.chatOn; E.chat.hidden = !P.chatOn;
      if (P.chatOn) { chatHead(null); chat.refresh(); return; }
      const pg = P.page && ((t.timeline || {}).made || []).find(m => m.page && m.page.slug === P.page);
      if (pg) { E.mb.replaceChildren(pageView(pg, { id: t.id, onClose: () => { P.page = null; drawMain(); } })); return; }
      const chatLink = (t.sessions || []).length ? h('div', { class: 'tp-chatln' },
        (t.status === 'running' || t.status === 'planning' ? 'Its chat is live · ' : 'Its chat ended · '),
        h('button', { type: 'button', onclick: () => { P.chatOn = true; chat.reset(); drawMain(); } }, 'Read its chat'))
        : t.status === 'done' || t.status === 'dropped' ? null : h('div', { class: 'tp-chatln tc-none' }, 'No chat yet: it starts when a planner picks this task up.');
      const out = [];
      const sb = stateButtons(t, b).filter(Boolean);
      const readPlan = () => { const f = document.getElementById('tl-plan'); if (f) { f.open = true; dlg._show(f); f.scrollIntoView({ block: 'start' }); } };
      if (t.status === 'parked') {
        const p = parked(t), co = cardOpts(t), cards = t.cards || {};
        out.push(h('div', { class: 'tp-mh' }, 'What it needs from you', h('span', {}, p.question && p.steps.length ? `a question and ${p.steps.length} step${p.steps.length > 1 ? 's' : ''}` : p.question ? 'a question' : `${p.steps.length} step${p.steps.length > 1 ? 's' : ''} only you can approve`)));
        // #134: a question card (its answers are buttons) and a card per step; written before #134, the words as they were, folded
        const stack = h('div', { class: 'cd-stack', 'aria-label': 'Where it stopped' });
        if (p.question) stack.append(questionCard(cards.question ? { ...cards.question, why: p.reason } : { ask: t.ask || firstLine(p.reason, 10) || 'It waits on your answer', details: p.reason },
          { ...co, extra: p.steps.length ? [] : [cardBtn(co, 'Decline and close the task', () => act('decline', t.id), 'danger')] }));
        if (p.steps.length) stack.append(needCards(p.steps, { ...co, prio: p.question ? null : t.prio }));
        out.push(stack);
        if (cards.report) out.push(h('div', { class: 'tp-mh' }, 'Its report', h('span', {}, 'done except the steps above')), reportCard({ ...t, needs: [] }, co));
      } else if (t.status === 'plan_ready') {
        const pc = (t.cards || {}).plan;
        out.push(h('div', { class: 'tp-mh' }, 'Your call', h('span', {}, 'the plan')),
          pc ? planCard(pc, { ...cardOpts(t), title: t.title, size: t.size, open: readPlan })
            : h('section', { class: 'tp-block yours' }, h('b', { class: 'h' }, 'The plan, waiting for you'),
              t.plan_summary ? h('pre', { class: 'plain' }, t.plan_summary) : h('div', { class: 'w' }, 'Read it in Details'),
              h('div', { class: 'tp-chatln' }, h('button', { type: 'button', onclick: readPlan }, 'Read the whole plan')),
              h('div', { class: 'btns' }, sb)));
      } else if (t.status === 'ready') {
        out.push(h('div', { class: 'tp-mh' }, 'Up next'),
          h('section', { class: 'tp-block' }, h('b', { class: 'h' }, t.line_label ? `Up next · ${t.line_label}` : 'Up next'),
            t.sched_why ? h('div', { class: 'w' }, t.sched_why) : null, t.wake ? h('div', { class: 'w' }, '⏰ Wakes ', t.wake) : null,
            h('div', { class: 'btns' }, sb)));
      } else if (t.status === 'inbox') {
        out.push(h('div', { class: 'tp-mh' }, 'Your request'),
          h('section', { class: 'tp-block' }, h('pre', { class: 'plain' }, t.body || t.title),
            h('div', { class: 'w' }, t.hands === 'mine' ? "Yours: the queue doesn't run it." : t.held ? (t.sched_why || 'On hold') : 'A planner picks it up first.'),
            h('div', { class: 'btns' }, sb)));
      } else if (t.status === 'done_check') {  // #374: finished, waiting for your OK
        out.push(h('div', { class: 'tp-mh' }, 'Your call', h('span', {}, 'is it done?')),
          h('section', { class: 'tp-block yours', id: 'tl-report' }, doneCard(t, cardOpts(t))));
      } else if (t.status === 'done' || t.status === 'dropped') {
        // #134: the report card (an older report: its first line, the rest folded)
        out.push(h('div', { class: 'tp-mh' }, t.status === 'done' ? 'Its report' : 'Dropped'),
          h('section', { class: 'tp-block', id: 'tl-report' }, reportCard(t, cardOpts(t)), sb.length ? h('div', { class: 'btns' }, sb) : null));
      } else {  // running or planning with no session yet
        out.push(h('div', { class: 'tp-mh' }, t.status === 'planning' ? 'Planning' : 'Running'),
          h('section', { class: 'tp-block' }, h('div', { class: 'w' }, 'Its session is starting; the chat shows here once it has said something.')));
      }
      if (chatLink) out.push(chatLink);
      E.mb.replaceChildren(...out);
    }
    function drawTalk(t) {
      const hist = (t.history || []).filter(e => e.kind === 'to-godfather' || e.kind === 'steered' || (e.kind === 'note' && /godfather/i.test(e.actor))
        || (e.kind === 'answered' && /godfather/i.test(e.actor)));
      const last = hist.slice(-3), sent = t.to_godfather || [], lastSay = sent[sent.length - 1];
      E.talk.replaceChildren(...last.map(e => {
        const mine = e.kind === 'to-godfather';
        const head = mine ? (e.actor === 'operator' ? 'You → Varys' : `${e.actor} → Varys`) : e.kind === 'steered' ? 'Varys → ' + (t.status === 'planning' ? 'planner' : 'worker')
          : e.kind === 'answered' ? 'Varys answered' : 'Varys';
        const pending = mine && lastSay && Math.abs(lastSay.at - e.at) < 3 && !lastSay.delivered;
        const sr = splitReply(e.text), words = (sr.quote ? '↩ ' : '') + sr.text.replace(IMG_MARK, '[picture]').replace(/\s+/g, ' ');
        return h('div', {}, h('time', {}, tlTime(e.at)), h('b', { class: mine ? 'you' : 'gf' }, head),
          h('span', { title: e.text }, words, pending ? h('em', {}, ' · sent; Varys reads it at its next pause') : null));
      }));
    }
    function drawBox(t) {
      const modes = paneModes(t), key = t.status + modes.join();
      if (key !== P.modesKey) { P.modesKey = key; P.mode = modes[0]; }
      if (P.mode !== 'say' && paneReply.get()) paneReply.set(null, false);  // only Ask Varys carries a reply (#297)
      E.modes.hidden = modes.length < 2;
      E.modes.replaceChildren(...modes.map(m => h('button', { type: 'button', role: 'radio', 'data-mode': m, 'aria-checked': String(m === P.mode),
        onclick: () => { P.mode = m; if (m !== 'say') paneReply.set(null, false); drawBox(P.t); E.ta.focus(); } }, PANE_MODES[m].label)));
      E.ta.placeholder = PANE_MODES[P.mode].ph(t);
      E.hint.textContent = PANE_MODES[P.mode].hint(t);
      E.send.textContent = P.mode === 'answer' ? 'Answer' : P.mode === 'revise' ? 'Send back' : 'Send';
    }
    function drawHistory(t) {
      const atEnd = E.hist.scrollHeight - E.hist.scrollTop - E.hist.clientHeight < 40, top = E.hist.scrollTop;
      E.hist.replaceChildren(timeline(t, [], { all: true, pane: true }));
      const n = ((t.timeline || {}).entries || []).length;
      E.n1.textContent = E.n2.textContent = n ? String(n) : '';
      E.hist.scrollTop = P.fresh || atEnd ? E.hist.scrollHeight : top;
    }
    function drawDetails(t) {
      const open = new Set([...E.details.querySelectorAll('details[open]')].map(d => d.id).filter(Boolean)), top = E.details.scrollTop;
      const out = [];
      if (t.status === 'running' || t.status === 'planning') out.push(h('h4', {}, 'Actions'), h('div', { class: 'btns', style: 'margin-top:0' }, stateButtons(t, b)));
      if (t.wake) out.push(h('div', { class: 'tl-wake' }, h('span', { 'aria-hidden': 'true' }, '⏰'),
        h('span', {}, 'Wakes ', t.wake), h('button', { type: 'button', class: P.opts.btn || null, onclick: async () => { if (await act('unwake', t.id)) again(); } }, 'Forget the wake-up')));
      const pc = prioControl(t, again);
      if (pc) out.push(h('h4', {}, 'Priority'), pc);
      const lc = lineControl(t, again);
      if (lc) out.push(h('h4', {}, 'Place in line'), lc);
      const ac = afterControl(t, again);
      if (ac) out.push(h('h4', {}, 'After'), ac);
      if (t.report && t.status !== 'done' && t.status !== 'dropped') {
        const [plain, det] = splitDetails(t.report);
        out.push(fold('report', false, 'Its report so far', 'open to read', mdLite(plain || t.report),
          det ? h('details', { class: 'tl-details' }, h('summary', {}, say('report.details')), mdLite(det)) : null));
      }
      const plan = [...(t.plan_summary ? [h('h4', {}, 'Plan summary'), h('pre', { class: 'plain' }, t.plan_summary)] : []),
        ...(t.plan ? [h('h4', {}, 'Plan'), mdLite(t.plan)] : [])];
      if (plan.length) out.push(fold('plan', t.status === 'plan_ready', PAST_PLAN.has(t.status) ? 'The plan it worked from' : 'The plan', 'open to read', ...plan));
      out.push(fold('request', false, 'Your request', '', h('pre', { class: 'plain' }, t.body || '')));
      const pf = h('details', { class: 'tl-fold', id: 'tl-perf' }, h('summary', {}, h('b', {}, 'Performance'), h('span', {}, ' · reading…')));
      out.push(pf);
      const hist = t.history || [];
      if (hist.length) out.push(fold('raw', false, 'Every recorded event', `${hist.length}, for digging`, h('div', { class: 'tl-raw' },
        hist.slice().reverse().map(e => h('div', {}, `${dayName(e.at)} ${tlTime(e.at)} · ${e.actor} · `, h('b', {}, e.kind), ' ', (e.text || '').replace(/\s+/g, ' ').slice(0, 400))))));
      E.details.replaceChildren(...out);
      for (const id of open) { const d = document.getElementById(id); if (d && E.details.contains(d)) d.open = true; }
      E.details.scrollTop = top;
      fillPerf(pf, t.id);
    }
    // what changes the pane when it changes (not the clock)
    const sigOf = (t) => JSON.stringify([t.status, t.updated_at, (t.history || []).length, t.needs, t.park_reason, t.cards, t.prio, t.line, t.wake, t.hold, t.report && t.report.length,
      t.artifacts, t.to_godfather, t.sessions, t.plan_summary, t.account_line, t.session, t.reviewed, t.sched_why, t.after, ((t.timeline || {}).entries || []).length, (t.timeline || {}).made]);
    function draw(t) {
      const fresh = P.status == null || P.t == null || P.t.id !== t.id;
      if (fresh || t.status !== P.status) P.chatOn = chatFirst(t);
      if (fresh) { chat.reset(); P.fresh = true; }
      P.t = t; P.status = t.status;
      drawHead(t); drawIntro(t); drawCards(t); drawMain(); drawTalk(t); drawBox(t); drawHistory(t); drawDetails(t);
      P.fresh = false;
    }
    async function refresh() {
      if (P.id == null) return;
      const id = P.id, n = ++P.seq;  // only the latest read draws (another task may have been opened meanwhile)
      let t;
      try { t = await (await fetch('/api/task/' + id, { cache: 'no-store' })).json(); } catch (e) { t = null; }
      if (n !== P.seq || id !== P.id || !t) return;
      if (t.error) { toast(t.error, true); return; }
      const sig = sigOf(t);
      if (sig === P.sig && P.t && P.t.id === t.id) return;
      P.sig = sig;
      draw(t);
    }
    setInterval(() => { if (dlg.open && !document.hidden) refresh(); }, 5000);
    document.addEventListener('visibilitychange', () => { if (dlg.open && !document.hidden) refresh(); });

    // #80: a slash command's answer, above the box
    function showSlash(row) {
      if (!row) { E.slash.hidden = true; E.slash.replaceChildren(); return; }
      E.slash.replaceChildren(dashRow(row, paneCtx), h('button', { type: 'button', class: 'tp-slash-x', 'aria-label': 'Close the answer', onclick: () => showSlash(null) }, '×'));
      E.slash.hidden = false;
    }
    async function paneSlash(text, extra) {
      let j;
      try { j = await post('/api/slash', { text, task: P.id, ...(extra || {}) }); } catch (err) { j = { error: 'Could not reach the PC' }; }
      if (j.pass) return false;
      if (j.error) toast(j.error, true);
      if (j.row) showSlash(j.row);
      if (j.open) paneCtx.open(j.open);
      P.sig = ''; await refresh();
      if (j.ok) P.opts.after && P.opts.after();
      return true;
    }
    function showPlan() {
      setTab('details'); setSide('details');
      const f = document.getElementById('tl-plan');
      if (f) { f.open = true; f.scrollIntoView({ block: 'start' }); }
    }
    const paneCtx = {
      open: (go) => (go.what === 'task' && go.id === P.id ? (go.at === 'plan' ? showPlan() : setTab('now')) : slashOpen(go, { openTask: (id, at) => openTaskPane(id, { ...P.opts, at }) })),
      act: async (action, id, needsText, prompt) => { if (await act(action, id, needsText, prompt)) { P.sig = ''; await refresh(); P.opts.after && P.opts.after(); } },
      confirm: (row) => paneSlash(row.said, { confirmed: row.id }),
      dismiss: async (row) => { await post('/api/slash', { dismiss: row.id, task: P.id }); showSlash({ ...row, done: 'not now' }); },
    };
    async function submit(e) {
      e && e.preventDefault();
      E.send.disabled = true;
      await att.ready();
      const text = att.text(E.ta.value);
      if (!text || P.id == null) { E.send.disabled = false; return; }
      const plain = tmenu.takePlain();
      if (!plain && /^\s*(\/|q\s+(done-approve|send-back)\b)/i.test(text) && await paneSlash(text)) {  // one of the task's commands: run here (#80)
        E.send.disabled = false; E.ta.value = ''; att.clear(); E.ta.style.height = 'auto';
        return;
      }
      const mode = P.mode;
      let j;
      const rp = mode === 'say' ? replyWire(paneReply.get()) : null;  // #297
      try { j = mode === 'say' ? await post(`/api/task/${P.id}/say`, rp ? { text, reply: rp } : { text }) : await post('/api/act', { action: mode, id: String(P.id), text }); }
      catch (err) { j = { ok: false, error: 'Could not reach the PC' }; }
      E.send.disabled = false;
      if (!j.ok) { toast(j.error || j.out || 'Not sent', true); return; }
      E.ta.value = ''; att.clear(); E.ta.style.height = 'auto'; paneReply.set(null, false);
      toast(mode === 'say' ? `Sent to Varys, tagged #${P.id}: it reads it at its next pause` : (j.out || 'Done'));
      P.sig = ''; await refresh();
      P.opts.after && P.opts.after();
    }
    E.form.addEventListener('submit', submit);
    // Enter sends at the desk; on the phone app (GF.phone, #310) it is a new line and only Send sends, as in its chat
    E.ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !(window.GF && window.GF.phone)) submit(e); });
    growBox(E.ta);
    dlg.addEventListener('close', () => { delete dlg.dataset.task; P.id = null; P.t = null; P.status = null; P.sig = ''; P.modesKey = ''; P.opts.onClose && P.opts.onClose(); });

    return {
      dlg,
      async open(id, opts) {
        if (P.id !== id) { P.t = null; P.status = null; P.modesKey = ''; P.page = null; setTab('now'); setSide('history'); }
        if (P.boxFor !== id) { E.ta.value = ''; att.clear(); paneReply.set(null, false); P.boxFor = id; }  // a draft stays with its task when it is opened again
        if (P.id !== id) showSlash(null);
        P.id = id; P.opts = opts || {}; P.sig = ''; dlg.dataset.task = String(id);  // #359: the keys act on the pane's task
        await refresh();
        if (P.t == null || P.t.id !== id) return false;
        if (!dlg.open) dlg.showModal();
        if (P.chatOn) chat.refresh();
        if (P.opts.at === 'plan') showPlan();  // #80: /plan N
        return true;
      },
      close: () => dlg.close(),
      refresh: () => { P.sig = ''; return refresh(); },
      isOpen: () => dlg.open,
    };
  }
  // openTaskPane(id, {after, btn, acctVar}): after() reloads the page under it once something changed; btn: the view's
  // button class ('btn' in the 3D view).
  function openTaskPane(id, opts) {
    taskPane = taskPane || buildPane();
    return taskPane.open(Number(id), opts);
  }
  const taskPaneOpen = () => !!(taskPane && taskPane.isOpen());

  // ── schedule ──────────────────────────────────────────────────────────────────────────────────
  // Every task has a priority, P0–P4 (5 Nov). Approved and answered work waits in Up next; in off-hours the
  // queue starts it by itself: the operator's order first (1, 2, 3…), then by priority (P0 first), then score
  // (stake, due date, age). In on-hours only the operator's own "Run now" starts work. Plans are written any
  // time. These controls run the same q commands Varys runs.
  const SCHED_CSS = `
.pb { display: inline-flex; align-items: center; justify-content: center; min-width: 2.3em; height: 1.55em; padding: 0 .4em; border-radius: 5px;
  font: 600 11px/1 var(--mono, ui-monospace, monospace); letter-spacing: .02em; color: var(--muted); background: transparent;
  box-shadow: inset 0 0 0 1px var(--line); white-space: nowrap; vertical-align: 1px; }
.pb.p0 { background: var(--bad); color: #fff; box-shadow: none; }
.pb.p1 { background: var(--warn); color: #fff; box-shadow: none; }
.pb.p2 { color: var(--ink); }
.pb.p4 { opacity: .7; }
.prio-ctl { display: inline-flex; gap: 0; border: 1px solid var(--line); border-radius: 9px; overflow: hidden; }
.prio-ctl button { display: flex; flex-direction: column; align-items: center; gap: 2px; min-width: 4.6em; padding: 5px 8px; border: 0; border-left: 1px solid var(--line);
  border-radius: 0; background: transparent; color: var(--muted); font: inherit; font-size: 12px; cursor: pointer; }
.prio-ctl button:first-child { border-left: 0; }
.prio-ctl button b { font: 600 12.5px/1 var(--mono, ui-monospace, monospace); color: var(--ink); }
.prio-ctl button small { font-size: 11px; }
.prio-ctl button:hover { background: color-mix(in srgb, var(--ink) 6%, transparent); }
.prio-ctl button[aria-checked="true"] { background: var(--ink); color: var(--bg); }
.prio-ctl button[aria-checked="true"] b { color: var(--bg); }
.prio-ctl button[aria-checked="true"][data-p="0"] { background: var(--bad); color: #fff; } .prio-ctl button[aria-checked="true"][data-p="0"] b { color: #fff; }
.prio-ctl button[aria-checked="true"][data-p="1"] { background: var(--warn); color: #fff; } .prio-ctl button[aria-checked="true"][data-p="1"] b { color: #fff; }
.prio-ctl button:focus-visible { outline: 2px solid var(--ink); outline-offset: -2px; }
@media (max-width: 520px) { .prio-ctl button { min-width: 0; flex: 1; padding: 5px 4px; } .prio-ctl { display: flex; } .prio-ctl button small { display: none; } }
.prio { display: flex; flex-direction: column; gap: 6px; }
.prio label { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 13px; }
.prio-sel, .oh input { font: inherit; font-size: 13px; padding: 4px 8px; border: 1px solid var(--line); border-radius: 8px; background: var(--bg); color: var(--ink); max-width: 100%; }
.sch-why, .oh-note { font-size: 12.5px; line-height: 1.45; color: var(--muted); }
.oh { display: flex; flex-direction: column; gap: 6px; }
.oh-row { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; font-size: 13px; }
.oh-state { font-size: 13px; }
.oh-save:disabled { opacity: .45; cursor: default; }
.oh-state .dot { margin-right: 6px; }
.oh-lab { font-size: 12.5px; color: var(--muted); }
.oh-days { display: inline-flex; border: 1px solid var(--line); border-radius: 9px; overflow: hidden; max-width: 100%; }
.oh-days button { border: 0; border-left: 1px solid var(--line); border-radius: 0; padding: 5px 0; width: 2.9em; font: inherit; font-size: 12.5px;
  background: transparent; color: var(--ink); cursor: pointer; }
.oh-days button:first-child { border-left: 0; }
.oh-days button:hover { background: color-mix(in srgb, var(--ink) 6%, transparent); }
.oh-days button[aria-pressed="true"] { background: var(--ink); color: var(--bg); font-weight: 600; }
.oh-days button:focus-visible { outline: 2px solid var(--ink); outline-offset: -2px; }
@media (max-width: 520px) { .oh-days { display: flex; width: 100%; } .oh-days button { flex: 1; width: auto; min-width: 0; } }
.oh-wk { display: flex; flex-direction: column; gap: 3px; }
.oh-wk-bar { position: relative; height: 16px; border: 1px solid var(--line); border-radius: 5px; background: var(--bg); overflow: hidden; }
.oh-wk-bar i { position: absolute; top: 0; bottom: 0; background: color-mix(in srgb, var(--accent, var(--ink)) 32%, transparent); }
.oh-wk-bar b { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--line); }
.oh-wk-bar u { position: absolute; top: -1px; bottom: -1px; width: 2px; margin-left: -1px; background: var(--ink); }
.oh-wk-days { display: grid; grid-template-columns: repeat(7, 1fr); font-size: 11px; color: var(--muted); text-align: center; }
.oh-wk-days .off { color: var(--ink); font-weight: 600; }
.oh-wk-note { font-size: 12.5px; color: var(--muted); }
.oh-dates { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; min-width: 0; }
.oh-dchip { display: inline-flex; align-items: center; gap: 2px; font-size: 12.5px; border: 1px solid var(--line); border-radius: 999px;
  padding: 1px 2px 1px 9px; background: var(--bg); white-space: nowrap; }
.oh-dchip button, .oh-dadd-open, .oh-dadd { font: inherit; font-size: 12.5px; border: 1px solid var(--line); border-radius: 8px; padding: 2px 9px;
  background: transparent; color: var(--ink); cursor: pointer; }
.oh-dchip button { border: 0; padding: 0 6px; font-size: 14px; line-height: 1; color: var(--muted); }
.oh-dchip button:hover { color: var(--ink); }
.oh-dnew { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12.5px; }
.oh-dnew[hidden], .oh-dadd-open[hidden] { display: none; }
.af { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 13px; }
.af-chip { display: inline-flex; align-items: center; gap: 2px; border: 1px solid var(--line); border-radius: 999px; padding: 1px 2px 1px 9px; background: var(--bg); white-space: nowrap; }
.af-chip button { font: inherit; font-size: 14px; line-height: 1; border: 0; background: none; color: var(--muted); padding: 0 6px; cursor: pointer; }
.af-chip button:hover { color: var(--ink); }
.af input { font: inherit; font-size: 13px; width: 7em; padding: 4px 8px; border: 1px solid var(--line); border-radius: 8px; background: var(--bg); color: var(--ink); }
.af > button { font: inherit; font-size: 12.5px; border: 1px solid var(--line); border-radius: 8px; padding: 3px 10px; background: transparent; color: var(--ink); cursor: pointer; }
`;
  function schedStyles() {
    if (!document.getElementById('gf-sched-css')) document.head.prepend(h('style', { id: 'gf-sched-css' }, SCHED_CSS));
  }
  async function actText(action, id, text) {
    try {
      const j = await post('/api/act', { action, id: id == null ? '' : String(id), text });
      toast(j.out || j.error || (j.ok ? 'Done' : 'That did not work'), !j.ok);
      return j.ok;
    } catch (e) { toast('Could not reach the PC', true); return false; }
  }
  // off-hours in the server's words (opq.off_hours): '19:00–09:30, all day Sat, Sun · on now, until Mon 09:30'
  function ohSummary(oh) {
    if (!oh) return '';
    return `off-hours ${oh.label} · ${oh.state}`;
  }
  // a short off-hours line: 'off-hours until Mon 09:30' / 'off-hours from 19:00' / 'off-hours all the time'
  function ohShort(oh) {
    if (!oh) return '';
    return oh.always ? 'off-hours all the time' : oh.on ? `off-hours until ${oh.until}` : `off-hours from ${oh.opens}`;
  }
  const WAITING = new Set(['inbox', 'planning', 'plan_ready', 'ready']);

  // #137: the order work starts in is the server's (opq.pickup): each waiting task's place in the line is t.pick, so the
  // Up next lanes stand in it and nothing here sorts tasks by the dispatcher's rule.
  const byPlace = (a, b) => ((a.pick ?? 1e9) - (b.pick ?? 1e9)) || (a.id - b.id);
  // most important first (then the given order): lanes and "Needs you"
  const byPrio = (then) => (a, b) => ((a.prio ?? 2) - (b.prio ?? 2)) || (then ? then(a, b) : a.id - b.id);

  // a task's priority: P0 urgent … P4 someday
  const PRIOS = ['urgent', 'high', 'normal', 'low', 'someday'];
  function prioBadge(p, cls = 'pb') {
    schedStyles();
    p = p ?? 2;
    return h('span', { class: `${cls} p${p}`, title: `Priority P${p}: ${PRIOS[p]}` }, 'P' + p);
  }
  // set it: five buttons, the current one pressed. after() reloads what shows it.
  function prioControl(t, after) {
    if (t.status === 'done' || t.status === 'dropped') return null;
    schedStyles();
    const cur = t.prio ?? 2;
    const ctl = h('div', { class: 'prio-ctl', role: 'radiogroup', 'aria-label': `Priority of #${t.id}` },
      PRIOS.map((name, p) => h('button', { type: 'button', role: 'radio', 'data-p': p, 'aria-checked': String(p === cur), tabindex: p === cur ? 0 : -1,
        title: `P${p}: ${name}`, onclick: async () => { if (p !== cur && await actText('priority', t.id, 'P' + p)) after && after(); } },
        h('b', {}, 'P' + p), h('small', {}, name))));
    ctl.addEventListener('keydown', (e) => {
      const go = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
      if (!go) return;
      e.preventDefault(); const b = ctl.querySelectorAll('button')[Math.max(0, Math.min(4, cur + go))]; b.focus(); b.click();
    });
    return ctl;
  }

  // A place in your order (ahead of priority), or none: by priority. after() reloads what shows it.
  function lineControl(t, after) {
    if (!WAITING.has(t.status) || t.hands === 'mine') return null;
    schedStyles();
    const slots = (t.line_others || 0) + 1;
    const opts = [h('option', { value: 'auto', selected: !t.line }, `None: by priority (P${t.prio ?? 2}), then stake, due date and age`)];
    for (let n = 1; n <= slots; n++) opts.push(h('option', { value: String(n), selected: t.line === n },
      `${n}${n === 1 ? ': first' : n === slots && !t.line ? ': last of yours' : ''}`));
    const sel = h('select', { class: 'prio-sel', 'aria-label': 'Place in your order',
      onchange: async () => { if (await actText('line', t.id, sel.value)) after && after(); } }, opts);
    return h('div', { class: 'prio' }, h('label', {}, 'Your order in off-hours', sel),
      t.sched_why ? h('div', { class: 'sch-why' }, t.sched_why) : null);
  }

  // Off-hours, editable: the daily window and whole days off (#53), one Save for both. A day off is off-hours
  // from 00:00 to 24:00, so 19:00–09:30 with Sat and Sun runs Fri 19:00 to Mon 09:30 in one stretch; the week bar
  // shows the draft before it is saved. The words above it are the server's (opq.off_hours).
  const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], WEEK = 7 * 1440;
  const toMin = (v) => { const [x, y] = String(v || '').split(':').map(Number); return x * 60 + y; };
  const wkHm = (t) => { t = ((t % WEEK) + WEEK) % WEEK; const m = t % 1440; return `${DAYS[Math.floor(t / 1440)]} ${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`; };
  // the rule (opq._in_rule) over minutes of a week from Mon 00:00: [[from, to]] that are off-hours, from 0 to <weeks> weeks;
  // <extra>: day numbers (0 = the first Monday) that are dates off
  function weekSpans(a, b, days, weeks = 1, extra = new Set()) {
    const inOff = (t) => { const d = Math.floor(t / 1440) % 7, m = t % 1440;
      return days.has(d) || extra.has(Math.floor(t / 1440)) || a === b || (a < b ? m >= a && m < b : m >= a || m < b); };
    const edges = new Set([weeks * WEEK]);
    for (let d = 0; d < 7 * weeks; d++) for (const m of [0, a, b]) edges.add(d * 1440 + m);
    const pts = [...edges].sort((x, y) => x - y), out = [];
    for (let i = 0; i < pts.length - 1; i++) {
      if (!inOff(pts[i])) continue;
      const last = out[out.length - 1];
      if (last && last[1] === pts[i]) last[1] = pts[i + 1]; else out.push([pts[i], pts[i + 1]]);
    }
    return out;
  }
  // this week's off-hours as a bar, from the server's off_hours (the Schedule's When card, #137)
  const ohWeekBar = (oh) => (oh && oh.start && oh.end && schedStyles() == null ? weekBar(toMin(oh.start), toMin(oh.end), new Set((oh.days || []).map(d => DAYS.indexOf(d))),
    oh.week_now, new Set(oh.week_dates || [])) : null);
  function weekBar(a, b, days, nowMin, dated = new Set()) {
    const spans = weekSpans(a, b, days, 1, dated), total = spans.reduce((n, [x, y]) => n + y - x, 0);
    const bar = h('div', { class: 'oh-wk-bar', role: 'img', 'aria-label': `Off-hours this week: ${Math.round(total / 60)} of 168 hours` },
      spans.map(([x, y]) => h('i', { style: `left:${x / WEEK * 100}%;width:${(y - x) / WEEK * 100}%` })),
      [1, 2, 3, 4, 5, 6].map(i => h('b', { style: `left:${i / 7 * 100}%` })),
      nowMin == null ? null : h('u', { style: `left:${nowMin / WEEK * 100}%`, title: 'now' }));
    // the longest stretch, across the week's end (Sun → Mon): look over three weeks, keep the middle one's
    let best = null;
    if (total < WEEK) for (const [x, y] of weekSpans(a, b, days, 3, new Set([...dated].map(d => d + 7)))) if (x < 2 * WEEK && y > WEEK && x > 0 && y < 3 * WEEK && (!best || y - x > best[1] - best[0])) best = [x, y];
    const hrs = (m) => { const v = m / 60, w = Math.floor(v); return v === w ? String(w) : v - w === 0.5 ? `${w}½` : v.toFixed(1); };
    const note = total >= WEEK ? 'all the time' : best && best[1] - best[0] > 1440
      ? `${wkHm(best[0])} → ${wkHm(best[1])} in one stretch (${hrs(best[1] - best[0])} h)` : 'no stretch longer than a night';
    return h('div', { class: 'oh-wk' }, bar,
      h('div', { class: 'oh-wk-days', 'aria-hidden': 'true' }, DAYS.map((d, i) => h('span', { class: days.has(i) || dated.has(i) ? 'off' : '' }, d.slice(0, 2)))),
      h('div', { class: 'oh-wk-note' }, `${hrs(total)} of 168 hours off ${dated.size ? 'this' : 'a'} week · ${note}`));
  }
  // dates off: 'YYYY-MM-DD' strings, counted in whole days (UTC, so no clock change moves them)
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const dayNo = (iso) => { const [y, m, d] = iso.split('-').map(Number); return Date.UTC(y, m - 1, d) / 864e5; };
  const isoOf = (n) => new Date(n * 864e5).toISOString().slice(0, 10);
  const dRuns = (set) => { const out = []; for (const n of [...set].map(dayNo).sort((x, y) => x - y)) {
    const r = out[out.length - 1]; if (r && n === r[1] + 1) r[1] = n; else out.push([n, n]); } return out; };
  function dText(x, y) {  // opq.dates_text: '10–12 Mar 2027', '30 Mar–2 Apr 2027'
    const a = new Date(x * 864e5), b = new Date(y * 864e5), dm = (t) => `${t.getUTCDate()} ${MONTHS[t.getUTCMonth()]}`;
    if (x === y) return `${dm(a)} ${a.getUTCFullYear()}`;
    if (a.getUTCFullYear() !== b.getUTCFullYear()) return `${dm(a)} ${a.getUTCFullYear()}–${dm(b)} ${b.getUTCFullYear()}`;
    if (a.getUTCMonth() !== b.getUTCMonth()) return `${dm(a)}–${dm(b)} ${b.getUTCFullYear()}`;
    return `${a.getUTCDate()}–${dm(b)} ${b.getUTCFullYear()}`;
  }
  const runArg = ([x, y]) => x === y ? isoOf(x) : `${isoOf(x)}..${isoOf(y)}`;
  function offHoursControl(oh, after) {
    schedStyles();
    const saved = new Set((oh.days || []).map(d => DAYS.indexOf(d)).filter(i => i >= 0)), draft = new Set(saved);
    const a = h('input', { type: 'time', class: 'oh-start', value: oh.start, 'aria-label': 'Off-hours start' });
    const b = h('input', { type: 'time', class: 'oh-end', value: oh.end, 'aria-label': 'Off-hours end' });
    const daysTxt = (set) => [...set].sort().map(i => DAYS[i]).join(',') || 'none';
    const box = h('div', { class: 'oh' });
    const wk = h('div', {});
    // dates off: the upcoming ones the server lists, a draft until Save
    const savedDates = new Set(), draftDates = new Set();
    for (const r of oh.dates || []) for (let n = dayNo(r.from); n <= dayNo(r.to); n++) { savedDates.add(isoOf(n)); draftDates.add(isoOf(n)); }
    const datesKey = (set) => [...set].sort().join(',');
    const today = oh.today ? dayNo(oh.today) : null, monday = oh.week_start ? dayNo(oh.week_start) : null;
    const dList = h('div', { class: 'oh-dates' });
    const d1 = h('input', { type: 'date', class: 'oh-d1', 'aria-label': 'First date off', min: oh.today || null });
    const d2 = h('input', { type: 'date', class: 'oh-d2', 'aria-label': 'Last date off (blank: just the one)', min: oh.today || null });
    const dNew = h('div', { class: 'oh-dnew', hidden: true }, d1, 'to', d2,
      h('button', { type: 'button', class: 'oh-dadd', onclick: () => {
        if (!d1.value) return;
        let x = dayNo(d1.value), y = d2.value ? dayNo(d2.value) : x;
        if (y < x) [x, y] = [y, x];
        for (let n = Math.max(x, today ?? x); n <= y && n - x <= 366; n++) draftDates.add(isoOf(n));
        d1.value = d2.value = ''; dNew.hidden = true; addBtn.hidden = false; drawDates(); changed();
      } }, 'Add'));
    const addBtn = h('button', { type: 'button', class: 'oh-dadd-open', onclick: () => { dNew.hidden = false; addBtn.hidden = true; d1.focus(); } }, '+ Add dates');
    function drawDates() {
      dList.replaceChildren(...dRuns(draftDates).map(([x, y]) => h('span', { class: 'oh-dchip' }, dText(x, y),
        h('button', { type: 'button', class: 'oh-drm', 'aria-label': `Remove ${dText(x, y)}`, title: 'Remove these dates',
          onclick: () => { for (let n = x; n <= y; n++) draftDates.delete(isoOf(n)); drawDates(); changed(); } }, '×'))), addBtn, dNew);
    }
    drawDates();
    const chips = h('div', { class: 'oh-days', role: 'group', 'aria-label': 'Days off all day' }, DAYS.map((n, i) =>
      h('button', { type: 'button', 'data-day': n, 'aria-pressed': String(draft.has(i)), title: `${n}: ${draft.has(i) ? 'off all day' : 'only the window'}`,
        onclick: (e) => { draft.has(i) ? draft.delete(i) : draft.add(i); const on = draft.has(i);
          e.currentTarget.setAttribute('aria-pressed', String(on)); e.currentTarget.title = `${n}: ${on ? 'off all day' : 'only the window'}`; changed(); } }, n)));
    const save = h('button', { type: 'button', class: 'btn primary oh-save', disabled: true,
      onclick: async () => {
        const parts = [];
        if (a.value !== oh.start || b.value !== oh.end) parts.push(`${a.value}-${b.value}`);
        if (daysTxt(draft) !== daysTxt(saved)) parts.push('--days', daysTxt(draft));
        const added = new Set([...draftDates].filter(d => !savedDates.has(d))), gone = new Set([...savedDates].filter(d => !draftDates.has(d)));
        for (const r of dRuns(added)) parts.push('--date', runArg(r));
        for (const r of dRuns(gone)) parts.push('--no-date', runArg(r));
        if (parts.length && await actText('offhours', '', parts.join(' '))) { delete box.dataset.dirty; after && after(); }
      } }, 'Save');
    function changed() {
      const dirty = !!a.value && !!b.value && (a.value !== oh.start || b.value !== oh.end || daysTxt(draft) !== daysTxt(saved)
        || datesKey(draftDates) !== datesKey(savedDates));
      save.disabled = !dirty;
      if (dirty) box.dataset.dirty = '1'; else delete box.dataset.dirty;  // a reload leaves an unsaved edit alone
      // this week's dates off: the saved past ones (oh.week_dates) and the draft's
      const dated = new Set((oh.week_dates || []).filter(i => monday == null || today == null || monday + i < today));
      if (monday != null) for (const d of draftDates) { const i = dayNo(d) - monday; if (i >= 0 && i < 7) dated.add(i); }
      if (a.value && b.value) wk.replaceChildren(weekBar(toMin(a.value), toMin(b.value), draft, oh.week_now, dated));
    }
    a.addEventListener('input', changed); b.addEventListener('input', changed);
    changed();
    box.append(
      h('div', { class: 'oh-state' }, h('span', { class: 'dot ' + (oh.on ? 'ok' : '') }), ohSummary(oh)),
      h('div', { class: 'oh-row' }, h('label', {}, 'From ', a), h('label', {}, 'to ', b)),
      h('div', { class: 'oh-row' }, h('span', { class: 'oh-lab' }, 'Off all day'), chips),
      wk,
      h('div', { class: 'oh-row' }, h('span', { class: 'oh-lab' }, 'Dates off'), dList),
      h('div', { class: 'oh-row' }, save),
      h('div', { class: 'oh-note' }, 'Approved and answered work waits in Up next and starts by itself only in off-hours: your order first, then by priority (P0 first). In on-hours only Run now starts it. Plans are written any time.'));
    return box;
  }

  // "After" in a task's window (#137): the tasks it waits for, each with × to drop it, and a box to add one. It starts
  // once each has stopped (parked, finished or been dropped), and sits under it in the Schedule's line.
  function afterControl(t, after) {
    if (!WAITING.has(t.status)) return null;
    schedStyles();
    const now = (t.after || []).map(a => a.id);
    const save = async (ids) => { if (await actText('after', t.id, ids.length ? ids.join(' ') : 'none')) after && after(); };
    const box = h('input', { type: 'text', inputmode: 'numeric', placeholder: 'task #', 'aria-label': `#${t.id} waits for task number` });
    const add = () => { const n = Number(String(box.value).replace(/[^\d]/g, '')); if (n && !now.includes(n)) save([...now, n]); };
    box.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } });
    return h('div', { class: 'af' },
      (t.after || []).map(a => h('span', { class: 'af-chip', title: `Starts once #${a.id} stops (parks, finishes or is dropped)` }, a.text,
        h('button', { type: 'button', 'aria-label': `Stop waiting for #${a.id}`, onclick: () => save(now.filter(i => i !== a.id)) }, '×'))),
      box, h('button', { type: 'button', onclick: add }, 'Add'));
  }

  // ── a need with no task (#20) ───────────────────────────────────────────────────────────────────
  // Varys's own step, or one of the operator's sessions while they were away: Approve lets that
  // session do that kind of step for 3 hours (q approve --need); Close records why it isn't needed.
  function looseNeedCard(n, after, btn = '') {
    const b = (label, action, cls, prompt) => h('button', { class: `${btn} ${cls}`.trim(), type: 'button',
      onclick: async () => { if (await act(action, n.id, !!prompt, prompt) && after) after(); } }, label);
    return h('div', { class: 'need step loose', 'data-need': n.id },
      h('div', { class: 'kind' }, `need ${n.id} · from ${n.session || 'a session'} · ${ago(n.created_at)} ago`),
      h('div', { class: 'title' }, n.category), h('div', { class: 'text' }, n.action),
      h('div', { class: 'btns' }, b('Approve', 'need-approve', 'primary'),
        b('Close…', 'need-close', 'danger', 'Why close it? (done by hand, superseded …)')));
  }

  // ── a miss (q misses), as a row: the side's Problems list and Stats › What slipped (#132) ──────────
  const MISS_CSS = `
.misses { display: flex; flex-direction: column; }
.miss { display: grid; grid-template-columns: 14px minmax(0, 1fr); gap: 2px 8px; padding: 7px 0; border-top: 1px solid var(--line); }
.miss:first-child { border-top: 0; padding-top: 0; }
.miss.task { cursor: pointer; } .miss.task:hover .mt { color: var(--accent, var(--ink)); }
.miss .sev { color: var(--muted); line-height: 1.45; } .miss.high .sev { color: var(--bad); } .miss.medium .sev { color: var(--warn); }
.miss .mt { font-size: 13px; overflow-wrap: anywhere; } .miss .mw { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; grid-column: 2; }
.miss .mk { font-size: 11px; color: var(--muted); margin-right: 6px; font-family: var(--mono, ui-monospace, monospace); }`;
  const missCss = () => { if (!document.getElementById('gf-miss-css')) document.head.prepend(h('style', { id: 'gf-miss-css' }, MISS_CSS)); };
  const whenTxt = (ts) => ts ? new Date(ts * 1000).toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '';
  // missRow(m, open): ● going on, ○ over; a row with a task opens it with open(id)
  function missRow(m, open) {
    missCss();
    return h('div', { class: `miss ${m.severity}${m.task && open ? ' task' : ''}`, title: m.kind, 'data-key': m.key, onclick: m.task && open ? () => open(m.task) : null },
      h('span', { class: 'sev', 'aria-label': m.live ? 'going on' : 'over' }, m.live ? '●' : '○'),
      h('div', { class: 'mt' }, m.task ? h('span', { class: 'mk' }, '#' + m.task) : null, m.title),
      h('div', { class: 'mw' }, whenTxt(m.at) + (m.until && m.until - m.at > 60 ? ' → ' + whenTxt(m.until) : '') + (m.detail ? ' · ' + m.detail : '')));
  }

  // ── the Stats view (#29), both views: a full-screen dialog; its code (/stats.js, godfather-stats.js) loads the first
  // time it opens. /#stats (or /3d#stats) opens it on load, so a phone can keep it as a bookmark. While it is open the
  // page behind it stops its own motion (the CSS in stats.js) and its refresh (statsOpen() in each page's poll).
  let statsDlg = null, statsView = null, statsJs = null;
  function loadStatsJs() {
    if (window.GF && window.GF.statsView) return Promise.resolve();
    return statsJs || (statsJs = new Promise((resolve, reject) => {
      const sc = document.createElement('script');
      sc.src = '/stats.js';
      sc.onload = resolve;
      sc.onerror = () => { statsJs = null; reject(new Error('could not load the Stats view')); };
      document.head.append(sc);
    }));
  }
  async function openStats(opts = {}) {
    if (!statsDlg) {
      statsDlg = h('dialog', { class: 'gf-stats-dlg', 'aria-label': 'Stats', style: 'position:fixed;inset:0;width:100vw;height:100dvh;max-width:none;max-height:none;margin:0;padding:0;border:0;background:var(--bg);color:var(--ink)' });
      statsDlg.addEventListener('close', () => {
        document.documentElement.classList.remove('gf-stats-open');
        if (statsView) { statsView.destroy(); statsView = null; }
        statsDlg.replaceChildren();
        if (location.hash === '#stats') history.replaceState(null, '', location.pathname + location.search);
      });
      document.body.append(statsDlg);
    }
    if (statsDlg.open) return;
    statsDlg.replaceChildren(h('div', { style: 'padding:24px;color:var(--muted)' }, 'Opening Stats…'));
    statsDlg.showModal();
    document.documentElement.classList.add('gf-stats-open');
    if (location.hash !== '#stats') history.replaceState(null, '', location.pathname + location.search + '#stats');
    try { await loadStatsJs(); }
    catch (e) {
      statsDlg.replaceChildren(h('div', { style: 'padding:24px' }, e.message + ' ', h('button', { onclick: () => statsDlg.close() }, 'Close')));
      return;
    }
    if (!statsDlg.open) return;
    statsView = window.GF.statsView.mount(statsDlg, { close: () => statsDlg.close(), at: opts.at,
      open: opts.open ? (id) => { statsDlg.close(); opts.open(id); } : null });
  }
  const statsOpen = () => !!(statsDlg && statsDlg.open);
  // mountStats(button, { open(id) }): the page's Stats button; open(id) shows a task's own window
  function mountStats(btn, opts = {}) {
    btn.addEventListener('click', () => openStats(opts));
    if (location.hash === '#stats') openStats(opts);
    addEventListener('hashchange', () => { if (location.hash === '#stats') openStats(opts); });
  }

  // ── Needs you, as decisions (#43) ─────────────────────────────────────────────────────────────
  // One row per task (opq.needs_view): the ask in ten words, a kind, a risk word, one button. A tap opens four
  // facts (who it touches, what yes does, where to see it, how to undo) and the other choices; the commands and
  // context sit folded under them, and "Full details" opens the task. Under the rows: what waits on someone
  // else, and what was kept from the operator (one tap away). Both views draw it; the phone stacks each row.
  const NEEDS_CSS = `
.nd-list { display: flex; flex-direction: column; }
.nd { border-top: 1px solid var(--line); padding: 8px 4px; border-radius: 8px; }
.nd:first-child { border-top: 0; }
.nd.open { background: color-mix(in srgb, var(--accent, var(--you, #2f5bd3)) 5%, var(--panel, var(--bg))); }
.nd-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 3px 10px; align-items: center; }
.nd-main { min-width: 0; cursor: pointer; background: none; border: 0; padding: 0; text-align: left; font: inherit; color: inherit; }
.nd-main:focus-visible { outline: 2px solid var(--accent, var(--ink)); outline-offset: 2px; border-radius: 6px; }
.nd-ask { font-weight: 600; font-size: 13.5px; line-height: 1.4; overflow-wrap: anywhere; }
.nd-ask .id { color: var(--muted); font: 12px var(--mono, ui-monospace, monospace); margin-right: 6px; font-weight: 400; }
.nd-m { font-size: 12px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: center; margin-top: 3px; }
.nd-m .t { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 28em; }
.nd-kind { background: var(--chip, var(--bar)); color: var(--muted); border-radius: 999px; padding: 0 7px; font-size: 11px; white-space: nowrap; }
.nd-risk { font-size: 10.5px; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; border-radius: 4px; padding: 0 5px; white-space: nowrap; }
.nd-risk.wide { color: #fff; background: var(--bad); } .nd-risk.contained { color: #fff; background: var(--warn); }
.nd-risk.low, .nd-risk.none { color: var(--muted); background: var(--chip, var(--bar)); }
.nd-go { white-space: nowrap; }
.nd-acct-main { min-width: 0; }
.nd-why { font-size: 12px; color: var(--muted); margin-top: 2px; overflow-wrap: anywhere; }
.nd-kind.urgent { background: color-mix(in srgb, var(--bad) 14%, var(--panel, var(--bg))); color: var(--bad); }
.nd-acct-btns { display: flex; gap: 6px; align-items: center; }
.nd-drawer[hidden] { display: none; }
.nd-drawer { grid-column: 1 / -1; margin-top: 8px; border: 1px solid var(--line); border-radius: 10px; background: var(--bg); padding: 9px 10px;
  display: flex; flex-direction: column; gap: 8px; font-size: 12.5px; min-width: 0; }
.nd-facts { display: grid; grid-template-columns: 76px minmax(0, 1fr); gap: 4px 10px; margin: 0; }
.nd-facts dt { color: var(--muted); } .nd-facts dd { margin: 0; overflow-wrap: anywhere; min-width: 0; }
.nd-full > summary { cursor: pointer; color: var(--muted); font-size: 12px; }
.nd-full .text { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12.5px; max-height: 14em; overflow: auto; margin-top: 6px; color: var(--ink); }
.nd-more { font-size: 12px; color: var(--muted); padding: 7px 4px 0; border-top: 1px dashed var(--line); margin-top: 4px; overflow-wrap: anywhere; }
.nd-more b { color: var(--ink); font-weight: 600; }
.nd-more button.linkish, .aw-hd button.linkish { border: 0; background: none; color: var(--accent, var(--ink)); padding: 0 2px; font: inherit; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
.nd-kept { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; }
.nd-kept > div { display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: baseline; }
.nd-lowrisk { margin-left: 6px; }
@media (max-width: 560px) {
  .nd-row { grid-template-columns: minmax(0, 1fr); }
  .nd-main { display: flex; flex-direction: column-reverse; gap: 3px; }
  .nd-m { margin-top: 0; }
  .nd-go { width: 100%; padding: 7px; }
  .nd-m .t, .nd-m .ago { display: none; }
}
/* While you were away */
.aw-box { display: flex; flex-direction: column; }
.aw-hd { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
.aw-hd h2, .aw-hd .h { margin: 0; font-size: 13px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); font-weight: 600; }
.aw-hd .r { font-size: 12.5px; color: var(--muted); display: flex; gap: 8px; align-items: baseline; }
.aw { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto; gap: 2px 10px; padding: 9px 2px; border-top: 1px solid var(--line); align-items: start; }
.aw:first-of-type { border-top: 0; }
.aw .u { width: 8px; height: 8px; border-radius: 50%; background: var(--accent, var(--you, #2f5bd3)); margin-top: 6px; }
.aw.seen .u { background: transparent; border: 1.5px solid var(--line); }
.aw.seen .tt, .aw.seen .oc { color: var(--muted); }
.aw .tt { font-weight: 600; font-size: 13.5px; cursor: pointer; background: none; border: 0; padding: 0; text-align: left; font-family: inherit; color: var(--ink); }
.aw .tt .id { color: var(--muted); font: 12px var(--mono, ui-monospace, monospace); margin-right: 5px; font-weight: 400; }
.aw .oc { font-size: 13px; margin-top: 1px; overflow-wrap: anywhere; }
.aw .when { font: 11.5px var(--mono, ui-monospace, monospace); color: var(--muted); text-align: right; white-space: nowrap; }
.aw-live { font-size: 11px; border-radius: 999px; padding: 0 7px; white-space: nowrap; border: 1px solid var(--line); color: var(--muted); }
.aw-live.production { border-color: var(--bad); color: var(--bad); } .aw-live.staging { border-color: var(--ok); color: var(--ok); }
.aw-also { font-size: 12.5px; color: var(--muted); border-top: 1px dashed var(--line); padding-top: 8px; margin-top: 2px; }
.aw-quiet { font-size: 12.5px; color: var(--muted); }
.gf-undo { position: fixed; bottom: 16px; left: 50%; transform: translateX(-50%); z-index: 60; background: var(--ink); color: var(--bg); padding: 7px 8px 7px 14px;
  border-radius: 10px; font-size: 13px; display: flex; gap: 10px; align-items: center; box-shadow: 0 6px 20px rgba(0,0,0,.2); max-width: calc(100vw - 32px); }
.gf-undo button { background: none; color: inherit; border: 1px solid currentColor; border-radius: 7px; padding: 2px 9px; font: inherit; cursor: pointer; }
`;
  const needsCss = () => { linkCss(); parkCss(); cardCss(); if (!document.getElementById('gf-needs-css')) document.head.prepend(h('style', { id: 'gf-needs-css' }, NEEDS_CSS)); };
  const openRows = new Set();  // which rows are open, kept across redraws
  // renderNeeds(box, S, { open(id), after(), btn, count }): draws S.needs_view into box; returns how many wait
  function renderNeeds(box, S, o = {}) {
    needsCss(); useWho(S);
    const v = S.needs_view || { rows: [], waiting: [], kept: { items: [] }, low_risk: [] };
    const links = v.links || {};
    const run = async (action, id, needsText, prompt) => { if (await act(action, id, needsText, prompt) && o.after) o.after(); };
    const btn = (label, action, id, cls, needsText, prompt) => h('button', { type: 'button', class: `${o.btn || ''} ${cls || ''}`.trim(),
      onclick: (e) => { e.stopPropagation(); run(action, id, needsText, prompt); } }, label);
    const ANSWER = 'Your answer (the task resumes with it):';
    box.classList.add('nd-list'); box.classList.remove('needs');
    const rows = v.rows.map(r => {
      const id = r.task || r.need, loose = !r.task;
      const primary = loose ? btn(r.primary.label, 'need-approve', id, 'primary nd-go')
        : r.primary.action === 'answer' ? btn(r.primary.label, 'answer', id, 'primary nd-go', true, ANSWER)
          : btn(r.primary.label, r.primary.action, id, 'primary nd-go');
      const isOpen = openRows.has(r.key);
      // #134: the drawer is the decision's card: a need card per step (by kind), the question with its answers as
      // buttons, the plan; the long text one tap away inside it. Opening the task is one more button.
      const co = { id, btn: o.btn, after: o.after, prio: null, onPage: o.open ? () => o.open(r.task) : null };
      const openBtn = !loose && o.open ? h('button', { type: 'button', class: `${o.btn || ''} ghost`.trim(), onclick: (e) => { e.stopPropagation(); o.open(r.task); } },
        r.kind === 'plan' ? 'Read the plan' : r.kind === 'done' ? 'Open the task and its report' : 'Open the task') : null;
      let body;
      if (r.kind === 'plan') {
        body = [planCard(r.card || { what: r.title }, { ...co, title: r.title, size: r.size, open: o.open ? () => o.open(r.task) : null }),
          !r.card && r.text ? cardFold('As it was written', nWords(r.text), h('div', { class: 'cd-text' }, linkify(r.text, links))) : null];
      } else if (r.kind === 'done') {  // #374: Done? · waiting on you: the card, with its two buttons (Approve done is also the row's)
        body = [doneCard({ id: r.task, title: r.title, done_check: r.done_check, report: '' }, co), openBtn ? h('div', { class: 'cd-btns' }, openBtn) : null];
      } else if (r.kind === 'question') {
        const qc = r.card ? { ...r.card, why: r.why } : { ask: r.ask, details: r.text };
        body = [questionCard(qc, { ...co, extra: r.steps ? [] : [cardBtn(co, 'Decline and close the task', () => act('decline', id), 'danger')] }),
          (r.cards || []).length ? needCards(r.cards, { ...co, max: 1 }) : null, openBtn ? h('div', { class: 'cd-btns' }, openBtn) : null];
      } else {
        body = [needCards(r.cards || [], { ...co, loose, max: 1 }), openBtn ? h('div', { class: 'cd-btns' }, openBtn) : null];
      }
      const drawer = h('div', { class: 'nd-drawer cd-stack', hidden: !isOpen || null }, ...body.filter(Boolean));
      const el = h('div', { class: 'nd' + (isOpen ? ' open' : '') + (loose ? ' loose' : ''), 'data-key': r.key, 'data-kind': r.kind,
        ...(loose ? { 'data-need': r.need } : { 'data-task': r.task }) },
        h('div', { class: 'nd-row' },
          h('button', { type: 'button', class: 'nd-main', 'data-vim-item': '', 'aria-expanded': String(isOpen), onclick: () => {
            const now = !openRows.has(r.key); now ? openRows.add(r.key) : openRows.delete(r.key);
            drawer.hidden = !now; el.classList.toggle('open', now); el.querySelector('.nd-main').setAttribute('aria-expanded', String(now)); } },
            h('div', { class: 'nd-ask' }, h('span', { class: 'id' }, loose ? `need ${r.need}` : '#' + r.task), r.ask),
            h('div', { class: 'nd-m' }, prioBadge(r.prio), h('span', { class: 'nd-kind' }, r.kind === 'to-do' ? 'your to-do' : SAY['kind.' + r.kind] ? say('kind.' + r.kind) : r.kind),
              r.risk ? h('span', { class: 'nd-risk ' + r.risk }, say('risk.' + r.risk)) : null,
              wsOn(S) && r.ws ? wsChip(r.ws) : null, ...(r.meta || []).map(m => h('span', {}, sayMeta(m))),
              !loose && !String(r.title).startsWith(String(r.ask).replace(/…$/, '')) ? h('span', { class: 't', title: r.title }, r.title) : null,
              h('span', { class: 'ago' }, ago(r.updated_at) + ' ago'))),
          primary, drawer));
      return el;
    });
    // #163: a sign-in or token that ends soon, or has ended: what, when, and the one button that renews it
    const accts = (v.accounts || []).map(c => h('div', { class: 'nd nd-acct' + (c.urgent ? ' urgent' : ''), 'data-key': c.key, 'data-kind': 'account',
      'data-account': c.account, 'data-level': c.level },
      h('div', { class: 'nd-row' },
        h('div', { class: 'nd-acct-main' },
          h('div', { class: 'nd-m' }, h('span', { class: 'nd-kind' + (c.urgent ? ' urgent' : '') }, c.head)),
          h('div', { class: 'nd-ask' }, c.ask), h('div', { class: 'nd-why' }, c.why)),
        h('div', { class: 'nd-acct-btns' },
          h('button', { type: 'button', class: `${o.btn || ''} primary nd-go`.trim(), onclick: (e) => { e.stopPropagation(); openAddAccount(o.after, { renew: c.account, kind: c.cred }); } },
            c.primary.label),
          h('button', { type: 'button', class: `${o.btn || ''} ghost`.trim(), title: 'Hide it until the next warning', onclick: async (e) => {
            e.stopPropagation(); let j; try { j = await post('/api/account', { action: 'later', name: c.account, mark: c.mark }); } catch (x) { j = { ok: false }; }
            if (j.ok && o.after) o.after(); } }, 'Later')))));
    box.replaceChildren(...accts, ...rows);
    if (!rows.length && !accts.length) box.append(h('div', { class: 'empty' }, 'Nothing is waiting on you.'));
    if ((v.waiting || []).length) box.append(h('div', { class: 'nd-more nd-waiting' }, 'Waiting on others: ',
      v.waiting.flatMap((w, i) => [i ? ' · ' : '', h('b', {}, '#' + w.task), ` ${w.title} (${w.who}), since ${ago(w.since)} ago`])));
    const k = v.kept || {}, nk = (k.cleanup || 0) + (k.dropped || 0) + (k.replaced || 0);
    if (nk) {
      const parts = [k.dropped && `${k.dropped} on dropped tasks`, k.cleanup && `${k.cleanup} scratch cleanup${k.cleanup === 1 ? '' : 's'}`,
        k.replaced && `${k.replaced} older version${k.replaced === 1 ? '' : 's'}`].filter(Boolean).join(', ');
      box.append(h('details', { class: 'nd-more nd-keptbox', open: openRows.has('kept') || null,
        ontoggle: (e) => { e.target.open ? openRows.add('kept') : openRows.delete('kept'); } },
        h('summary', {}, `Kept from you: ${nk} (${parts}) · show`),
        h('div', { class: 'nd-kept' }, (k.items || []).map(x => h('div', {},
          x.task ? h('b', {}, '#' + x.task) : null, ` ${x.title || ''} · ${x.why}${x.n > 1 ? ` (${x.n})` : ''}`,
          x.why === 'scratch cleanup' ? [btn('Approve', 'approve', x.task, ''), btn('Decline', 'decline', x.task, 'danger')] : null,
          x.task && o.open ? h('button', { type: 'button', class: `${o.btn || ''} ghost`.trim(), onclick: () => o.open(x.task) }, 'Open') : null)))));
    }
    if (o.count) {
      const n = rows.length + accts.length, low = (v.low_risk || []);
      o.count.replaceChildren(...[n ? `${n} decision${n === 1 ? '' : 's'}` : '',
        low.length > 1 ? h('button', { type: 'button', class: `${o.btn || ''} nd-lowrisk`.trim(), title: 'Approve every low-risk send, share or step',
          onclick: async () => {
            if (!window.confirm(`Approve ${low.length} low-risk decisions?\n` + v.rows.filter(r => low.includes(r.task || 'n' + r.need)).map(r => `#${r.task || r.need} ${r.ask}`).join('\n'))) return;
            for (const x of low) await act(String(x).startsWith('n') ? 'need-approve' : 'approve', String(x).replace(/^n/, ''));
            if (o.after) o.after();
          } }, `Approve all low-risk (${low.length})`) : null].filter(Boolean));
    }
    return rows.length + accts.length;
  }

  // ── Finished: what finished that the operator hasn't seen (#43; it was "While you were away" until #132) ───
  // Finished work the operator hasn't seen (opq.away_view): the one-line outcome, the links it made and where it
  // is live. Opening a task, clicking one of its links or ✓ records it as seen; so does closing the list (the side's
  // Finished button, below) and a welcome-back Varys delivered. The count goes on the tab and app icon.
  async function seen(ids, undo) {
    try { return await post('/api/seen', undo ? { undo: ids } : ids === 'all' ? { all: true } : { ids }); } catch (e) { return { ok: false }; }
  }
  const BASE_TITLE = document.title;
  function badge(n) {
    document.title = n ? `(${n}) ${BASE_TITLE}` : BASE_TITLE;
    try { if (navigator.setAppBadge) (n ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(() => {}); } catch (e) { /* not supported */ }
  }
  function undoBar(text, onUndo) {
    const old = document.querySelector('.gf-undo'); if (old) old.remove();
    const bar = h('div', { class: 'gf-undo', role: 'status' }, h('span', {}, text),
      h('button', { type: 'button', onclick: () => { bar.remove(); onUndo(); } }, 'Undo'));
    // over a modal dialog only what is inside it can be clicked: the bar goes in the open one
    const top = [...document.querySelectorAll('dialog[open]')].pop();
    (top || document.body).append(bar);
    setTimeout(() => bar.remove(), 10000);
  }
  const awTime = (ts) => ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false }) : "";
  const awDay = (ts) => {
    if (!ts) return '';
    const d = new Date(ts * 1000), today = new Date();
    return d.toDateString() === today.toDateString() ? awTime(ts) : `${d.toLocaleDateString([], { weekday: 'short' })} ${awTime(ts)}`;
  };
  // renderAway(box, S, { open(id), after(), btn, shown(ids) }): the Finished list; returns how many are new.
  // shown(ids) hears every task the list put on screen (the new ones and the dropped ones), for "seen on close".
  function renderAway(box, S, o = {}) {
    needsCss(); useWho(S);
    const a = S.away || { items: [], recent: [], also: { dropped: [] } };
    const n = a.items.length, also = a.also || { dropped: [] };
    box.classList.add('aw-box');
    const look = async (id) => { await seen([id]); if (o.after) o.after(); };
    const row = (i, isSeen) => h('div', { class: 'aw' + (isSeen ? ' seen' : ''), 'data-task': i.id },
      h('div', { class: 'u', 'aria-hidden': 'true' }),
      h('div', {},
        h('button', { type: 'button', class: 'tt', 'data-vim-item': '', onclick: () => o.open && o.open(i.id) }, h('span', { class: 'id' }, '#' + i.id), i.title),
        wsOn(S) && i.ws ? h('div', {}, wsChip(i.ws)) : null,
        i.outcome ? h('div', { class: 'oc' }, i.outcome) : null,
        !isSeen && ((i.links || []).length || (i.live && i.live !== 'none') || (i.stages || []).length)
          ? h('div', { class: 'lcards row' }, (i.stages || []).length ? (cardCss(), stageTrack(i.stages, i.where))  // #134: the card's Where
            : i.live ? h('span', { class: 'aw-live ' + i.live }, SAY['live.' + i.live] ? say('live.' + i.live) : 'Live · ' + i.live) : null,
            (i.links || []).map(l => linkCard(l.url, { [l.url]: { title: l.title, label: l.label, kind: l.kind } }, { compact: true, onOpen: () => look(i.id) })))
          : null),
      h('div', { class: 'when' }, isSeen ? 'seen ' + awTime(i.seen_at) : awDay(i.finished_at),
        isSeen ? null : h('button', { type: 'button', class: `${o.btn || ''} aw-tick`.trim(), title: say('side.tick.title'), 'aria-label': `${say('side.tick.title')}: #${i.id}`,
          onclick: () => look(i.id) }, '✓ ' + say('side.tick'))));
    const waits = [also.plans && `${also.plans} plan${also.plans === 1 ? '' : 's'}`, also.questions && `${also.questions} question${also.questions === 1 ? '' : 's'}`,
      also.steps && `${also.steps} step${also.steps === 1 ? '' : 's'}`].filter(Boolean);
    const recent = (a.recent || []).filter(r => !a.items.some(i => i.id === r.id));
    box.replaceChildren(...[  // replaceChildren writes a missing part as the word "null": leave them out
      n ? null : h('div', { class: 'aw-quiet' }, a.seen_at ? `${say('side.finished.none')} since ${awDay(a.seen_at)}` : say('side.finished.none')),
      ...a.items.slice().reverse().map(i => row(i, false)),
      recent.length ? h('div', { class: 'aw-grp' }, say('side.finished.seen')) : null,
      ...recent.map(r => row(r, true)),
      waits.length || also.dropped.length ? h('div', { class: 'aw-also' }, 'Also: ',
        [also.dropped.length ? `${also.dropped.length} task${also.dropped.length === 1 ? '' : 's'} dropped (${also.dropped.map(d => '#' + d).join(', ')})` : null,
          waits.length ? `${waits.join(' and ')} wait in ${say('side.needs')}` : null].filter(Boolean).join('. ') + '.') : null].filter(Boolean));
    box.dataset.new = String(n);
    if (o.shown) o.shown([...a.items.map(i => i.id), ...also.dropped]);
    return n;
  }

  // ── the side's buttons (#132) ─────────────────────────────────────────────────────────────────
  // While you were away, Needs you and Misses were three lists stacked over the
  // chat. Now one row of buttons with counts: Needs you, Finished (finished work not seen yet) and, only while something
  // is broken that Needs you doesn't already show, a red Problems (opq_perf.problems). A button opens its list: over
  // the 3D view's side (the page's drawer, its `frame`), else as a dialog; the button again, Close or Esc shuts it.
  // Closing Finished marks every task it showed seen (Undo for 10 s). Misses' history is Stats › What slipped.
  const SIDE_CSS = `
.gf-strip { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.gf-sb { display: inline-flex; align-items: center; gap: 7px; font: inherit; font-size: 13px; font-weight: 600; color: var(--ink); cursor: pointer;
  border: 1px solid var(--line); border-radius: 10px; padding: 6px 11px; background: var(--panel); min-height: 36px; white-space: nowrap; }
.gf-sb b { font-weight: 700; font-variant-numeric: tabular-nums; border-radius: 999px; padding: 0 7px; font-size: 12px; background: var(--chip, var(--lane, var(--bar))); color: var(--ink); }
.gf-sb:hover { border-color: var(--ink); }
.gf-sb:focus-visible { outline: 2px solid var(--accent, var(--ink)); outline-offset: 2px; }
.gf-sb.you { border-color: var(--you, var(--accent)); } .gf-sb.you b { background: var(--you, var(--accent)); color: var(--you-ink, var(--accent-ink, #fff)); }
.gf-sb.bad { border-color: var(--bad); color: var(--bad); } .gf-sb.bad b { background: var(--bad); color: #fff; }
.gf-sb.quiet { color: var(--muted); font-weight: 500; }
.gf-sb[aria-expanded="true"] { box-shadow: 0 0 0 2px var(--accent, var(--ink)) inset; }
.gf-sb[hidden] { display: none; }
.gf-since { flex: 1 0 100%; min-width: 0; font-size: 12.5px; line-height: 1.35; color: var(--muted); }
.gf-since b { font-weight: 600; color: var(--ink); }
.gf-since[hidden] { display: none; }
.gf-sl-h { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; min-width: 0; }
.gf-sl-h > b { font-size: 15px; font-weight: 650; }
.gf-sl-h > small { font-size: 12.5px; color: var(--muted); display: inline-flex; flex-wrap: wrap; gap: 6px; align-items: baseline; }
.gf-sl-hint { font-size: 12.5px; background: color-mix(in srgb, var(--warn) 12%, var(--panel)); border: 1px solid color-mix(in srgb, var(--warn) 40%, var(--line));
  border-radius: 8px; padding: 6px 9px; margin-bottom: 8px; color: var(--ink); }
.gf-sl-foot { font-size: 12.5px; color: var(--muted); border-top: 1px dashed var(--line); padding-top: 8px; margin-top: 8px; }
.gf-sl-foot button { border: 0; background: none; color: var(--accent, var(--ink)); padding: 0 2px; font: inherit; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
.gf-prob { border: 1px solid var(--bad); border-radius: 10px; padding: 9px 11px 7px; margin-bottom: 8px; }
.gf-prob .miss { padding: 0; border: 0; }
.gf-prob .btns { margin-top: 6px; }
.aw .when { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
.aw-tick { font-size: 11.5px; padding: 1px 7px; border-radius: 7px; color: var(--muted); }
.aw-grp { font: 600 10.5px/1 var(--mono, ui-monospace, monospace); letter-spacing: .14em; text-transform: uppercase; color: var(--muted); padding: 12px 2px 4px; }
dialog.gf-sl-dlg { width: min(760px, calc(100vw - 32px)); max-height: calc(100dvh - 48px); padding: 0; border: 1px solid var(--line); border-radius: 14px;
  background: var(--panel); color: var(--ink); overflow: hidden; }
dialog.gf-sl-dlg[open] { display: flex; flex-direction: column; }
dialog.gf-sl-dlg::backdrop { background: rgba(0,0,0,.35); }
.gf-sl-dlg > .hd { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 12px 16px; border-bottom: 1px solid var(--line); flex: none; }
.gf-sl-dlg > .bd { overflow-y: auto; padding: 12px 16px 18px; min-height: 0; }
`;
  const sideCss = () => { if (!document.getElementById('gf-side-css')) document.head.prepend(h('style', { id: 'gf-side-css' }, SIDE_CSS)); };
  // #196, "since you last wrote": how long ago, in the words opq_since.ago_words uses ('just now', '25 min', '3h', '3.5h', '2 days')
  function agoWords(sec) {
    if (sec < 60) return 'just now';
    if (sec < 90 * 60) return `${Math.floor(sec / 60)} min ago`;
    if (sec < 48 * 3600) { const x = sec / 3600; return `${x < 10 ? String(Math.round(x * 10) / 10) : String(Math.round(x))}h ago`; }
    return `${Math.floor(sec / 86400)} days ago`;
  }
  // sinceText(sv, now): "Since you last wrote (19:55, 3h ago): 2 finished · 1 went live · 1 needs you" from S.since
  function sinceText(sv, now) {
    const c = sv.counts || {}, n = (k) => +c[k] || 0;
    const bits = [n('finished') && `${n('finished')} finished`, n('live') && `${n('live')} went live`, n('started') && `${n('started')} started`,
      n('needs') && `${n('needs')} need${n('needs') === 1 ? 's' : ''} you`, n('sends') && `${n('sends')} sent`, n('dropped') && `${n('dropped')} dropped`,
      n('lists') && `${n('lists')} list change${n('lists') === 1 ? '' : 's'}`].filter(Boolean);  // #276
    // the time as opq_since.when says it: 19:55 within a day (the "3h ago" beside it says which), else Wed 19:55
    const at = now - sv.at < 86400 ? awTime(sv.at) : awDay(sv.at);
    return { head: `Since you last wrote (${at}, ${agoWords(Math.max(0, now - sv.at))})`, body: bits.length ? bits.join(' · ') : 'nothing new' };
  }
  function paintSince(el, S) {
    const sv = S && S.since;
    el.hidden = !sv;
    if (!sv) return;
    const t = sinceText(sv, S.now || Date.now() / 1000);
    el.replaceChildren(h('b', {}, t.head + ':'), ' ' + t.body);
    el.title = 'What happened since your last message to Varys (its chat, your phone, Slack or a task\'s box). Ask it "status" for the detail.';
  }
  // mountSide(host, { open(id), after(), btn, frame }): the buttons go in host. frame: { show(head, body, again), hide() }
  // draws a list somewhere of the page's own (the 3D side's drawer); without it the list is a dialog.
  // Returns { update(S), load(force), close(), release(), kind() }: update(S) after each read of the state; load()
  // re-reads the problems (at most once a minute unless forced); close() shuts the list (Finished: marks it seen);
  // release() does the same but leaves the frame to the page (it is about to draw something else there).
  function mountSide(host, o = {}) {
    sideCss(); needsCss(); missCss();
    let S = null, open = null, probs = [], probsAt = 0, dlg = null;
    const shown = new Set();
    const btns = {};
    for (const [k, cls] of [['needs', ''], ['finished', ''], ['problems', 'bad']]) {
      btns[k] = h('button', { type: 'button', class: `gf-sb ${cls}`.trim(), 'data-side': k, 'aria-expanded': 'false', 'aria-haspopup': 'dialog',
        onclick: () => toggle(k) });
    }
    btns.problems.hidden = true;
    // #196: one small line under the buttons, what happened since the operator last wrote to Varys (S.since)
    const sinceEl = h('div', { class: 'gf-since', 'data-since': '', hidden: '' });
    host.classList.add('gf-strip');
    host.replaceChildren(btns.needs, btns.finished, btns.problems, sinceEl);
    // the lists, each drawn again in place (Needs you keeps which rows are open, the scroll stays)
    const box = { needs: h('div', { id: 'needs', class: 'nd-list' }), finished: h('div', { id: 'away' }), problems: h('div', { id: 'problems' }) };
    const needsCount = h('small', { id: 'needs-count' });
    const frame = o.frame || {
      show(head, body, again) {
        if (!dlg) {
          dlg = h('dialog', { class: 'gf-sl-dlg' }, h('div', { class: 'hd' }, h('div', { class: 'gf-sl-hd' }),
            h('button', { type: 'button', class: o.btn || '', onclick: () => close() }, 'Close')), h('div', { class: 'bd' }));
          dlg.addEventListener('close', () => { if (open) release(); });  // Esc, or the page closed it
          document.body.append(dlg);
        }
        const bd = dlg.querySelector('.bd'), top = bd.scrollTop;
        dlg.querySelector('.gf-sl-hd').replaceChildren(head);
        bd.replaceChildren(...body);
        dlg.setAttribute('aria-label', head.querySelector('b').textContent);
        if (!dlg.open) dlg.showModal();
        bd.scrollTop = again ? top : 0;
      },
      hide() { if (dlg && dlg.open) dlg.close(); },
    };
    const words = (k) => say('side.' + k);
    function paint() {
      if (!S) return;
      const nn = ((S.needs_view || {}).rows || []).length + ((S.needs_view || {}).accounts || []).length, a = S.away || { items: [] }, nf = a.items.length;
      btns.needs.classList.toggle('you', nn > 0); btns.needs.classList.toggle('quiet', !nn);
      btns.needs.replaceChildren(words('needs'), h('b', {}, String(nn)));
      btns.needs.title = nn ? `${nn} decision${nn === 1 ? '' : 's'} only you can make` : 'Nothing waits on you';
      btns.finished.classList.toggle('quiet', !nf);
      btns.finished.replaceChildren(words('finished'), ...(nf ? [h('b', {}, `${nf} new`)] : []));
      btns.finished.title = nf ? `${nf} finished task${nf === 1 ? '' : 's'} you haven't seen` : 'Nothing new has finished';
      badge(nf);
      btns.problems.hidden = !probs.length;
      btns.problems.replaceChildren(words('problems'), h('b', {}, String(probs.length)));
      btns.problems.title = say('side.problems.title');
      for (const [k, b] of Object.entries(btns)) b.setAttribute('aria-expanded', String(open === k));
      paintSince(sinceEl, S);
    }
    function draw(again) {
      if (!open || !S) return;
      let head, body;
      if (open === 'needs') {
        renderNeeds(box.needs, S, { open: o.open, after: o.after, btn: o.btn, count: needsCount });
        head = h('div', { class: 'gf-sl-h' }, h('b', {}, words('needs')), needsCount);
        body = [box.needs];
      } else if (open === 'finished') {
        const n = renderAway(box.finished, S, { open: o.open, after: o.after, btn: o.btn, shown: (ids) => ids.forEach(i => shown.add(i)) });
        const a = S.away || {};
        head = h('div', { class: 'gf-sl-h' }, h('b', {}, words('finished')), h('small', {}, n ? `${n} new${a.since ? ' since ' + awDay(a.since) : ''}` : ''));
        body = [n || ((a.also || {}).dropped || []).length ? h('div', { class: 'gf-sl-hint' }, say('side.finished.hint')) : null, box.finished].filter(Boolean);
      } else {
        box.problems.replaceChildren(...(probs.length ? probs.map(m => h('div', { class: 'gf-prob' }, missRow(m, null),
          m.task && o.open ? h('div', { class: 'btns' }, h('button', { type: 'button', class: o.btn || '', onclick: () => o.open(m.task) }, `Open #${m.task}`)) : null))
          : [h('div', { class: 'empty' }, say('side.problems.none'))]));
        head = h('div', { class: 'gf-sl-h' }, h('b', {}, words('problems')), h('small', {}, probs.length ? `${probs.length} going on` : ''));
        body = [box.problems, h('div', { class: 'gf-sl-foot' }, say('side.problems.foot') + ' ',
          h('button', { type: 'button', onclick: () => { close(); openStats({ open: o.open, at: 'slipped' }); } }, 'Stats › What slipped'), '.')];
      }
      frame.show(head, body, again);
    }
    function toggle(k) {
      if (open === k) return close();
      release();
      open = k;
      paint();
      draw(false);
      if (k === 'problems') load(true);
    }
    // the list is going away: Finished marks what it showed seen, with an Undo
    function release() {
      const was = open;
      open = null;
      paint();
      if (was !== 'finished' || !shown.size) { shown.clear(); return; }
      const ids = [...shown];
      shown.clear();
      seen(ids).then((r) => {
        if (o.after) o.after();
        if (r && r.ok && (r.was_new || []).length) {
          undoBar(`Marked ${r.was_new.length} seen`, async () => { await seen(r.was_new, true); if (o.after) o.after(); });
        }
      });
    }
    function close() { const was = open; release(); if (was) frame.hide(); }
    async function load(force) {
      if (!force && Date.now() - probsAt < 60000) return;
      probsAt = Date.now();
      try {
        const r = await fetch('/api/misses?since=1d', { cache: 'no-store' });
        const d = await r.json();
        if (d.error) throw new Error(d.error);
        probs = d.problems || [];
      } catch (e) { return; }  // the problems wait for the next read; the other two buttons don't need them
      paint();
      if (open === 'problems') draw(true);
    }
    function update(next) {
      S = next;
      useWho(S);
      paint();
      draw(true);
      load(false);
    }
    return { update, load, close, release, kind: () => open, el: btns };
  }

  // ── Who are you? (#59) ──────────────────────────────────────────────────────────────────────────
  // The dashboard's own words in the operator's language level (S.who.register: technical = the words as they
  // were, plain, plainest), from one table both views read through say(). Only jargon changes; numbers, layout and
  // buttons that already say what they do stay. The first-open dialog asks "Who are you?" when it was never
  // answered (S.who.ask); Not now asks again in a day. whoParts() is the "Who you are" row of Settings › Appearance, built on
  // its own so it can be mounted wherever the settings live.
  const REG_I = { technical: 0, plain: 1, plainest: 2 };
  const SAY = {
    'dispatch.on': ['Dispatch on', 'Queue running', 'Working on your list'],
    'dispatch.paused': ['Dispatch paused', 'Queue paused', 'Paused'],
    'kind.production': ['production', 'goes live'],
    'kind.plan': ['plan', 'plan to approve', 'a plan for you to OK'],
    'kind.done': ['done?', 'done? needs your OK', 'is it finished?'],
    'risk.none': ['no risk', 'no risk', 'safe'],
    'risk.low': ['low', 'small'],
    'risk.contained': ['contained', 'can be undone', 'safe, can be undone'],
    'risk.wide': ['wide', 'reaches many people', 'affects many people'],
    'fact.touches': ['Touches', 'Who it reaches'],
    'fact.yes': ['Yes does', 'If you say yes'],
    'fact.undo': ['Undo', 'To undo'],
    'fold.commands': ['The commands and context', 'Technical details'],
    'live.none': ['Not live', 'Not live yet'],
    'live.branch': ['Not live · branch', 'Saved, not live yet'],
    'live.staging': ['Live · staging', 'On the test site'],
    'live.production': ['Live · production', 'Live for everyone'],
    'side.needs': ['Needs you'],   // #132: the side's buttons, plain at every level; their longer lines change
    'side.finished': ['Finished'],
    'side.problems': ['Problems'],
    'side.problems.title': ['Going on now, and not already in Needs you: an expired login, a stuck session, the gate stopping the queue',
      'Something is broken now that Needs you doesn\'t show', 'Something is broken right now'],
    'side.problems.none': ['Nothing is broken now.', 'Nothing is broken.'],
    'side.problems.foot': ['Not shown here: waits on you (they\'re in Needs you), nudges and redos, and anything already over:',
      'Not here: what waits on you (that\'s Needs you), routine nudges and redos, and what is over:'],
    'side.finished.hint': ['Closing this list marks these seen (Undo for 10 s). ✓ marks one; opening a task or a link does too.',
      'Closing this list marks these as read (you can undo for 10 s). ✓ marks one; opening a task does too.',
      'When you close this, they count as read. ✓ marks one.'],
    'side.finished.none': ['Nothing new', 'Nothing new', 'Nothing new'],
    'side.finished.seen': ['Seen lately', 'Read lately', 'Read lately'],
    'side.tick': ['Seen', 'Read', 'Read'],
    'side.tick.title': ['Mark seen', 'Mark as read', 'Mark as read'],
    'slipped': ['What slipped', 'What slipped', 'What went wrong'],   // Stats' card, Misses' history (#132)
    'slipped.broke': ['Broke', 'Broke', 'Broke'],
    'slipped.routine': ['Routine', 'Routine', 'Routine'],
    'slipped.waited': ['Waited on you', 'Waited on you', 'Waited for you'],
    'limits.5h': ['5-hour', 'This 5 hours'],
    'limits.week': ['Week', 'This week'],
    'machine.cpu': ['CPU load', 'Processor load'],
    'machine.pressure': ['Memory pressure', 'Memory strain'],
    'machine.swap': ['Swap', 'Memory on disk'],
    'machine.swap.zram': ['Swap · zram, in RAM', 'Compressed memory'],  // #57's swap kinds
    'machine.swap.disk': ['Swap · on disk', 'Memory on disk'],
    'guard.pause': ['Pause a session when', 'Pause a session when'],   // #70: the memory guard's rules
    'guard.hold': ['Hold new sessions when', 'Wait to start new work when'],
    'guard.no': ['no', 'no'],
    'guard.holding': ['holding', 'waiting'],
    'guard.pausing': ['pausing', 'pausing'],
    'guard.slowed': ['Slowed by their own caps', 'Slowed by their own limits'],
    'guard.order': ['If memory runs short, paused first:', 'If memory runs short, paused first:'],
    'badge.awake': ['Sleep held', 'Kept awake'],
    'badge.watchdog': ['Watchdog', 'Restarts if frozen'],
    'badge.oom': ['OOM guard', 'Memory guard'],
    'badge.oomd': ['oomd only', 'Memory guard'],
    'report.details': ['Details', 'Technical details'],
    'card.after': ['Approve after', 'Only after'],  // #134: the cards' words
    'card.covered': ['Varys can approve', 'Varys can approve'],  // #337: his words already cover this step
    'card.covered.his': ['his words', 'your words'],
    'card.approve.all': ['Approve all', 'OK all'],
    'card.where': ['Where', 'Where it is'],
    'card.changed': ['What changed', 'What changed'],
    'card.note': ['Worth knowing', 'Worth knowing'],
    'card.next': ['Next', 'Next'],
    'card.evidence': ['Evidence', 'How we know'],
    'card.needs': ['Needs you', 'You decide'],
  };
  const SIZE_SAY = { S: ['size S', 'under 30 minutes', 'quick'], M: ['size M', 'about 1 to 3 hours', 'a few hours'], L: ['size L', 'several hours', 'a long job'] };
  let curReg = 'technical';
  function useWho(S) {
    const r = (S && S.who && S.who.register) || 'technical';
    curReg = REG_I[r] != null ? r : 'technical';
    document.documentElement.dataset.register = curReg;
    return curReg;
  }
  function say(key) { const row = SAY[key]; return row ? row[Math.min(REG_I[curReg] || 0, row.length - 1)] : key; }
  // the facts the server writes as words ("size M", "3 steps inside"), in the level's words
  function sayMeta(m) {
    if (curReg === 'technical') return m;
    let x = /^size (S|M|L)$/.exec(m);
    if (x) return SIZE_SAY[x[1]][REG_I[curReg]];
    x = /^(?:blocks )?(\d+) steps? inside$/.exec(m);
    if (x) return `${x[1]} thing${x[1] === '1' ? '' : 's'} to OK`;
    return m;
  }
  function sayLimits(launch, hard) { return curReg === 'technical' ? `No new work from ${launch}% · queue paused at ${hard}%` : `Stops new work at ${launch}%, pauses at ${hard}%`; }
  // a report in plain or plainest words: its plain part, and the technical record after "Details:" (folded)
  function splitDetails(text) {
    const s = String(text || ''), m = /(^|\n|\s)Details:\s*/.exec(s);
    if (curReg === 'technical' || !m) return [s, ''];
    return [s.slice(0, m.index).trim(), s.slice(m.index + m[0].length).trim()];
  }
  const WHO_TAG = { technical: 'Technical and short', plain: 'Plain, outcomes first', plainest: 'Plainest, step by step' };
  const WHO_CSS = `
dialog.who-dlg { border: 1px solid var(--line); border-radius: 14px; background: var(--panel, var(--bg)); color: var(--ink); width: min(700px, calc(100vw - 24px));
  max-height: calc(100vh - 32px); padding: 18px 18px 16px; box-sizing: border-box; font-family: inherit; overflow-x: hidden; }
dialog.who-dlg::backdrop { background: rgba(0,0,0,.42); }
.who-hd { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
.who-hd h2 { margin: 0; font-size: 18px; line-height: 1.3; }
.who-later { background: none; border: 0; color: var(--muted); font: inherit; font-size: 13px; text-decoration: underline; cursor: pointer; padding: 2px 4px; white-space: nowrap; }
.who-sub { margin: 6px 0 14px; color: var(--muted); font-size: 13.5px; line-height: 1.45; }
.who-opts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.who-opt { text-align: left; font: inherit; color: var(--ink); background: var(--panel, var(--bg)); border: 1px solid var(--line); border-radius: 12px; padding: 12px;
  cursor: pointer; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.who-opt[aria-pressed=true] { border: 2px solid var(--accent, var(--you, var(--ink))); padding: 11px; }
.who-opt b { font-size: 14.5px; } .who-tag { font-size: 12px; color: var(--muted); }
.who-sample { margin-top: 7px; font-size: 13px; line-height: 1.4; border-left: 3px solid var(--ok); padding: 5px 8px; border-radius: 0 6px 6px 0;
  background: color-mix(in srgb, var(--ok) 8%, transparent); overflow-wrap: anywhere; }
.who-ft { display: flex; justify-content: space-between; align-items: center; gap: 10px 14px; margin-top: 14px; font-size: 12.5px; color: var(--muted); flex-wrap: wrap; }
.who-go { font: inherit; font-weight: 600; border: 0; border-radius: 9px; padding: 8px 16px; background: var(--accent, var(--ink)); color: var(--accent-ink, var(--bg)); cursor: pointer; }
.who-row h4, .who-row .k { margin: 0 0 8px; font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
.who-cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.who-card { text-align: left; font: inherit; font-size: 12.5px; color: var(--ink); background: var(--panel, var(--bg)); border: 1px solid var(--line); border-radius: 10px;
  padding: 8px 10px; cursor: pointer; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.who-card span { color: var(--muted); font-size: 12px; }
.who-card[aria-checked=true] { border: 2px solid var(--accent, var(--ink)); padding: 7px 9px; }
.who-help { font-size: 12px; color: var(--muted); margin: 6px 0 0; line-height: 1.45; }
.who-lang { margin-top: 12px; }
html[data-register="plain"] .nd-risk, html[data-register="plainest"] .nd-risk { text-transform: none; letter-spacing: 0; }
.tl-details > summary { cursor: pointer; color: var(--muted); font-size: 12.5px; margin-top: 8px; }
@media (max-width: 560px) { .who-opts { grid-template-columns: minmax(0, 1fr); } .who-go { width: 100%; } dialog.who-dlg { padding: 14px; }
  .who-cards { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
`;
  const whoCss = () => { if (!document.getElementById('gf-who-css')) document.head.prepend(h('style', { id: 'gf-who-css' }, WHO_CSS)); };
  const reloadTheme = () => { const css = document.querySelector('link[href^="/theme.css"]'); if (css) css.href = '/theme.css?' + Date.now(); };
  async function whoSave(body) {
    let j; try { j = await post('/api/personalise', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
    if (j.ok) reloadTheme();
    return j;
  }
  let whoShown = false, whoDlg = null;
  // mountWho(S, after): each view calls it with every new state: the words follow the level, and the dialog
  // opens once per page load while the question was never answered (not over another open window)
  function mountWho(S, after) {
    whoCss(); useWho(S);
    if (!S || !S.who || !S.who.ask || whoShown || document.querySelector('dialog[open]')) return;
    whoShown = true;
    openWho(S, after);
  }
  function openWho(S, after) {
    whoCss();
    if (!whoDlg) { whoDlg = h('dialog', { class: 'who-dlg', id: 'who-dlg', 'aria-labelledby': 'who-h' }); document.body.append(whoDlg); }
    const W = S.who || {}, presets = W.presets || [], name = (S.persona && S.persona.name) || 'Varys';
    let pick = presets.some(p => p.key === 'product') ? 'product' : (presets[0] || {}).key;
    const go = h('button', { type: 'button', class: 'who-go' });
    const label = () => { const p = presets.find(x => x.key === pick); go.textContent = 'Use ' + (p ? p.name : pick); };
    const later = async () => { whoDlg.close(); const j = await whoSave({ snooze: true }); toast(j.ok ? 'Asked again tomorrow' : (j.error || 'Not saved'), !j.ok); if (after) after(); };
    const cards = presets.map(p => h('button', { type: 'button', class: 'who-opt', 'data-preset': p.key, 'aria-pressed': String(p.key === pick),
      onclick: () => { pick = p.key; cards.forEach(c => c.setAttribute('aria-pressed', String(c.dataset.preset === pick))); label(); } },
      h('b', {}, p.name), h('span', { class: 'who-tag' }, WHO_TAG[p.register] || p.register), h('span', { class: 'who-sample' }, p.sample)));
    go.addEventListener('click', async () => {
      const j = await whoSave({ preset: pick });
      if (!j.ok) { toast(j.error || 'Not saved', true); return; }
      whoDlg.close(); toast('Saved: ' + ((presets.find(x => x.key === pick) || {}).name || pick)); if (after) after();
    });
    label();
    whoDlg.oncancel = (e) => { e.preventDefault(); later(); };  // Esc is "Not now"
    whoDlg.replaceChildren(
      h('div', { class: 'who-hd' }, h('h2', { id: 'who-h' }, 'Before you start: who are you?'), h('button', { type: 'button', class: 'who-later', onclick: later }, 'Not now')),
      h('p', { class: 'who-sub' }, `So ${name} talks your language. Pick the closest; change it any time under Settings › Appearance.`),
      h('div', { class: 'who-opts', role: 'group', 'aria-label': 'Who are you?' }, cards),
      h('div', { class: 'who-ft' }, h('span', {}, 'Sets the colours, the manner and the words. Your name stays.'), go));
    if (!whoDlg.open) whoDlg.showModal();
    return whoDlg;
  }
  // whoParts(S, save, reopen): the "Who you are" row (a preset card each, and your own) and the Language choice
  function whoParts(S, save, reopen) {
    whoCss();
    const W = S.who || {}, cur = W.preset || '', reg = W.register || 'plain', name = (S.persona && S.persona.name) || 'Varys';
    const then = async (body) => { const j = await save(body); if (j && j.ok && reopen) reopen(); };
    const cards = [...(W.presets || []).map(p => [p.key, p.name, `${p.register} · ${p.voice}`]), ['own', 'Your own', 'kept as you set it']];
    return h('section', { class: 'who-row', 'aria-label': 'Who you are' },
      h('h4', {}, 'Who you are'),
      h('div', { class: 'who-cards', role: 'radiogroup', 'aria-label': 'Who you are' }, cards.map(([k, label, sub]) =>
        h('button', { type: 'button', role: 'radio', class: 'who-card', 'data-preset': k, 'aria-checked': String(cur === k),
          onclick: () => { if (cur !== k) then({ preset: k }); } }, h('b', {}, label), h('span', {}, sub)))),
      h('p', { class: 'who-help' }, (cur ? '' : 'Not answered yet: plain words until you pick. ') +
        'A preset sets the theme, the voice and the language at once. Your name and how you address each other stay.'),
      h('div', { class: 'who-lang' }, h('h4', {}, 'Language'),
        h('span', { class: 'ws-seg', role: 'radiogroup', 'data-k': 'register', 'aria-label': 'Language' }, (W.registers || []).map(r =>
          h('button', { type: 'button', role: 'radio', 'aria-checked': String(reg === r.key), title: r.sample,
            onclick: () => { if (reg !== r.key) then({ register: r.key }); } }, r.name))),
        h('p', { class: 'who-help' }, `How technical every text is: ${name}'s replies, plans, progress lines, reports, Needs you, While you were away `
          + 'and these labels. New plans and work follow it; sessions already running keep theirs.')));
  }

  // ── limits and account colours (#43) ────────────────────────────────────────────────────────────
  // An account's hue is a token, --a-<name>: the page's own for main and second (lighter in dark mode), or the
  // colour set for it (q limits <name> --colour, the editor), or the next of a palette for a third account on.
  function applyAccountColours(accounts) {
    const root = document.documentElement;
    if (!document.getElementById('gf-lim-css')) document.head.prepend(h('style', { id: 'gf-lim-css' }, LIMITS_CSS));
    for (const a of accounts || []) {
      const L = a.limits || {}, key = '--a-' + String(a.name).replace(/[^\w-]/g, '');
      if (!a.colour || !/^#[0-9a-fA-F]{6}$/.test(a.colour)) continue;
      if (L.colour_set) root.style.setProperty(key, a.colour);
      else if (!root.style.getPropertyValue(key) && !getComputedStyle(root).getPropertyValue(key).trim()) root.style.setProperty(key, a.colour);
    }
  }
  const LIMITS_CSS = `
.lim-ed { display: flex; flex-direction: column; gap: 8px; margin-top: 4px; }
.lim-grid { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 6px 10px; align-items: center; font-size: 12.5px; }
.lim-grid .hd { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .05em; }
.lim-grid input { width: 64px; font: inherit; font-variant-numeric: tabular-nums; text-align: right; border: 1px solid var(--line); border-radius: 8px;
  padding: 3px 8px; background: var(--panel); color: var(--ink); }
.lim-grid input.err { border-color: var(--bad); }
.lim-err { color: var(--bad); font-size: 12px; }
.lim-note { font-size: 12px; color: var(--muted); }
.lim-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: 12.5px; }
.lim-row input[type=color] { width: 34px; height: 24px; padding: 0; border: 1px solid var(--line); border-radius: 6px; background: none; }
.lim-audit { font-size: 12px; color: var(--muted); border-top: 1px dashed var(--line); padding-top: 8px; margin-top: 4px; display: flex; flex-direction: column; gap: 2px; }
.lim-audit span { font-family: var(--mono, ui-monospace, monospace); font-size: 11.5px; margin-right: 6px; }
.cred { font-size: 12px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 3px 8px; align-items: center; margin: 1px 0 4px; }
.cred .kind { border: 1px solid var(--line); border-radius: 999px; padding: 0 7px; font-size: 11px; white-space: nowrap; }
.cred .kind.token { border-color: var(--accent, var(--ink)); color: var(--accent, var(--ink)); }
.cred.warn .end { color: var(--warn); font-weight: 600; } .cred.bad .end { color: var(--bad); font-weight: 600; }
.cred button { font: inherit; font-size: 11.5px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); border-radius: 7px; padding: 1px 8px; cursor: pointer; }
.acc-kinds { display: flex; flex-direction: column; gap: 6px; }
.acc-kind { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 2px 8px; border: 1px solid var(--line); border-radius: 10px; padding: 7px 9px; cursor: pointer; font-size: 12.5px; }
.acc-kind input { grid-row: 1 / 3; margin-top: 3px; }
.acc-kind b { font-size: 13px; } .acc-kind span { color: var(--muted); }
.pool-hd, .pool-row { display: grid; grid-template-columns: 22px minmax(0, 1fr) minmax(96px, 128px) minmax(64px, 84px) auto; gap: 2px 8px; align-items: center; }
.pool-hd { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: .05em; padding: 0 2px 4px; border-bottom: 1px solid var(--line); }
.pool-row { width: 100%; background: none; border: 0; padding: 7px 2px; text-align: left; font: inherit; color: var(--ink); cursor: pointer; }
.pool-row:focus-visible { outline: 2px solid var(--accent, var(--ink)); outline-offset: 1px; border-radius: 6px; }
.acct.pool { border-top: 1px solid var(--line); padding: 0; }
.acct.pool:first-of-type { border-top: 0; }
.acct.pool.open { background: color-mix(in srgb, var(--acct, var(--accent)) 5%, var(--panel)); border-radius: 8px; }
.pool-rank { font: 600 13px var(--mono, ui-monospace, monospace); color: var(--muted); text-align: center; }
.pool-rank.first { color: var(--ok); }
.acct.pool::before { content: none; }
.pool-name { min-width: 0; } .pool-name b { font-size: 13.5px; }
.pool-name b::before { content: "● "; color: var(--acct, var(--accent)); font-size: 10px; vertical-align: 1px; }
.pool-name .sub { display: block; font-size: 11.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.pool-week { font-size: 12px; min-width: 0; } .pool-week .n { font-weight: 600; }
.pool-week .sub { display: block; font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.pool-bar { position: relative; height: 6px; border-radius: 3px; background: var(--chip, var(--bar)); overflow: hidden; margin: 2px 0; }
.pool-bar i { position: absolute; top: 0; bottom: 0; left: 0; background: var(--acct, var(--accent)); }
.pool-bar u { position: absolute; top: 0; bottom: 0; right: 0; background: repeating-linear-gradient(135deg, var(--muted) 0 2px, transparent 2px 5px); opacity: .45; }
.pool-sign { font-size: 12px; color: var(--muted); } .pool-sign.warn { color: var(--warn); font-weight: 600; } .pool-sign.bad { color: var(--bad); font-weight: 600; }
.pool-more { padding: 2px 4px 10px 30px; display: flex; flex-direction: column; gap: 4px; }
.pool-more[hidden] { display: none; }
.pool-line { width: 100%; height: 46px; display: block; }
.pool-line .ln { fill: none; stroke: var(--acct, var(--accent)); stroke-width: 1.5; }
.pool-line .cap { stroke: var(--warn); stroke-dasharray: 3 3; stroke-width: 1; }
.pool-line text { font-size: 9px; fill: var(--muted); }
.pool-btns { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; }
.pool-hand { display: flex; flex-direction: column; gap: 6px; border: 1px solid var(--line); border-radius: 10px; padding: 8px; font-size: 12.5px; }
.pool-hand input[type=text], .pool-hand input[type=number] { font: inherit; border: 1px solid var(--line); border-radius: 8px; padding: 3px 8px; background: var(--panel); color: var(--ink); }
.pool-hand input[type=number] { width: 64px; }
.pool-foot { font-size: 11.5px; color: var(--muted); border-top: 1px dashed var(--line); padding-top: 6px; margin-top: 4px; }
@media (max-width: 560px) { .pool-hd, .pool-row { grid-template-columns: 18px minmax(0, 1fr) minmax(84px, 110px) auto; } .pool-hd .sg, .pool-row .pool-sign { display: none; } }
.acc-kind:has(input:checked) { border-color: var(--accent, var(--ink)); background: color-mix(in srgb, var(--accent, var(--ink)) 6%, var(--panel)); }
.lim-edit { border: 0; background: none; color: var(--accent, var(--ink)); padding: 0 2px; font: inherit; font-size: 12px; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
`;
  // limitsEditor(account, { after(), cancel(), sessions }): the Limits panel's editor for one account, checked as you type.
  // sessions: false leaves out the sessions-at-once grid (Settings shows it under Machine, #58).
  function limitsEditor(a, o = {}) {
    if (!document.getElementById('gf-lim-css')) document.head.prepend(h('style', { id: 'gf-lim-css' }, LIMITS_CSS));
    const L = a.limits, reserveCap = 90;
    const num = (v, id, label) => h('input', { type: 'number', inputmode: 'numeric', min: 0, max: 100, step: 1, value: v, 'data-f': id, 'aria-label': label });
    const f = {
      'five_hour.launch': num(L.five_hour.launch, 'five_hour.launch', '5-hour: no new work from'), 'five_hour.hard': num(L.five_hour.hard, 'five_hour.hard', '5-hour: pause at'),
      'seven_day.launch': num(L.seven_day.launch, 'seven_day.launch', 'Week: no new work from'), 'seven_day.hard': num(L.seven_day.hard, 'seven_day.hard', 'Week: pause at'),
      present: num(L.present, 'present', "Sessions while you're here"), away: num(L.away, 'away', "Sessions while you're away"),
    };
    f.present.max = 8; f.away.max = 8;
    const reserve = L.first ? h('input', { type: 'checkbox', checked: L.reserve || null, 'aria-label': 'Keep the last 10% for you and Varys' }) : null;
    const colour = h('input', { type: 'color', value: a.colour || '#6b7079', 'aria-label': 'Account colour' });
    const errBox = h('div', { class: 'lim-err', role: 'alert' });
    const save = h('button', { type: 'button', class: 'primary' }, 'Save');
    const whole = (x) => x.value.trim() !== '' && Number.isInteger(Number(x.value));
    function errors() {
      const e = {};
      for (const w of ['five_hour', 'seven_day']) {
        const word = w === 'five_hour' ? '5-hour' : 'Week', l = f[w + '.launch'], hd = f[w + '.hard'];
        for (const [k, x] of [['launch', l], ['hard', hd]]) if (!whole(x) || +x.value < 1 || +x.value > 100) e[`${w}.${k}`] = `${word}: a whole number from 1 to 100`;
        if (!e[w + '.launch'] && !e[w + '.hard'] && +hd.value <= +l.value) e[w + '.hard'] = `${word}: "pause running work" has to be above "no new work" (${l.value}%)`;
        if (L.first && reserve && reserve.checked && !e[w + '.launch'] && +l.value > reserveCap && +l.value !== +L[w].launch)
          e[w + '.launch'] = `${word}: ${a.name}'s last 10% is yours and Varys's: no new work from ${reserveCap}% at most (or turn the reserve off)`;
      }
      if (o.sessions !== false) {
        for (const k of ['present', 'away']) if (!whole(f[k]) || +f[k].value < 0 || +f[k].value > 8) e[k] = 'Sessions: a whole number from 0 to 8';
        if (!e.present && !e.away && +f.away.value < +f.present.value) e.away = `Sessions while you're away can't be fewer than while you're here (${f.present.value})`;
      }
      return e;
    }
    function check() {
      const e = errors();
      Object.entries(f).forEach(([k, x]) => x.classList.toggle('err', !!e[k]));
      errBox.textContent = [...new Set(Object.values(e))].join(' ');
      save.disabled = Object.keys(e).length > 0;
      return e;
    }
    Object.values(f).forEach(x => x.addEventListener('input', check));
    if (reserve) reserve.addEventListener('change', check);
    save.addEventListener('click', async () => {
      if (Object.keys(check()).length) return;
      const body = { name: a.name, five_hour: { launch: +f['five_hour.launch'].value, hard: +f['five_hour.hard'].value },
        seven_day: { launch: +f['seven_day.launch'].value, hard: +f['seven_day.hard'].value } };
      if (o.sessions !== false) { body.present = +f.present.value; body.away = +f.away.value; }
      if (reserve && reserve.checked !== L.reserve) body.reserve = reserve.checked;
      if (colour.value.toLowerCase() !== String(a.colour || '').toLowerCase()) body.colour = colour.value.toLowerCase();
      save.disabled = true;
      let j;
      try { j = await post('/api/limits', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      if (!j.ok) { errBox.textContent = j.error || 'Not saved'; save.disabled = false; return; }
      toast(j.out || 'Saved');
      if (o.after) o.after();
    });
    const ed = h('div', { class: 'lim-ed', 'data-acct': a.name },
      h('div', { class: 'lim-grid' }, h('span', { class: 'hd' }, 'Usage window'), h('span', { class: 'hd' }, 'No new work from'), h('span', { class: 'hd' }, 'Pause running work at'),
        h('span', {}, '5-hour'), f['five_hour.launch'], f['five_hour.hard'], h('span', {}, 'Week'), f['seven_day.launch'], f['seven_day.hard']),
      o.sessions === false ? null : h('div', { class: 'lim-grid' }, h('span', { class: 'hd' }, 'Sessions at once'), h('span', { class: 'hd' }, "You're here"), h('span', { class: 'hd' }, "You're away"),
        h('span', {}, 'Workers and planners'), f.present, f.away),
      reserve ? h('label', { class: 'lim-row' }, reserve, `Keep ${a.name}'s last 10% for you and Varys`,
        h('span', { class: 'lim-note' }, '(turning it off lets queue work use all of it)')) : null,
      h('label', { class: 'lim-row' }, colour, 'Colour on tasks and bars'),
      h('div', { class: 'lim-row' },
        h('button', { type: 'button', onclick: () => { const n = window.prompt(`Rename ${a.name} to:`, a.name); if (n && n !== a.name) accountAct({ action: 'rename', name: a.name, to: n }, o.after); } }, 'Rename…'),
        L.first ? h('span', { class: 'lim-note' }, 'Your own account, where Varys runs, stays.') : h('button', { type: 'button', class: 'danger', onclick: () => {
          if (window.confirm(`Remove ${a.name} from the queue? No new work starts there; its folder and login stay.`)) accountAct({ action: 'rm', name: a.name }, o.after); } }, 'Remove from the queue')),
      errBox,
      h('div', { class: 'btns', style: 'margin-top:2px' }, save, o.cancel ? h('button', { type: 'button', onclick: () => o.cancel() }, o.cancelLabel || 'Cancel') : null,
        h('span', { class: 'lim-note', style: 'align-self:center' }, 'The next tick uses it (within 3 min).')));
    check();
    return ed;
  }
  // memoryEditor(machine, { after(), cancel() }): the Machine panel's "Edit memory" (#57). Six numbers, each a share of this
  // computer's RAM with what it comes to here beside it, checked as you type the way the server checks them.
  const MEM_CSS = `
.mem-ed { display: flex; flex-direction: column; gap: 10px; }
.mem-grid { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 6px 10px; align-items: center; font-size: 12.5px; }
.mem-grid .hd { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .05em; }
.mem-grid input { width: 64px; font: inherit; font-variant-numeric: tabular-nums; text-align: right; border: 1px solid var(--line); border-radius: 8px;
  padding: 3px 8px; background: var(--panel); color: var(--ink); }
.mem-grid input.err { border-color: var(--bad); }
.mem-grid .gb { color: var(--muted); font-size: 11.5px; font-variant-numeric: tabular-nums; white-space: nowrap; min-width: 52px; text-align: right; }
.mem-grid .sep { grid-column: 1 / -1; border-top: 1px dashed var(--line); margin: 2px 0; }
.mem-err { color: var(--bad); font-size: 12px; }
.mem-note { font-size: 12px; color: var(--muted); }
`;
  const MEM_FIELDS = [
    ['hd', 'Free memory'], ['hold', 'Hold new sessions under'], ['pause', 'Pause a session under'], ['sep'],
    ['hd', 'Each queue session'], ['session_high', 'Slow it down at'], ['session_max', 'Stop its biggest process at'], ['sep'],
    ['hd', 'All queue sessions together'], ['pool_high', 'Slow them down at'], ['pool_max', 'Stop the biggest process at']];
  function memoryErrors(v) {
    const e = {};
    const num = (k) => v[k] !== '' && Number.isFinite(+v[k]);
    for (const k of ['hold', 'pause', 'session_high', 'session_max', 'pool_high', 'pool_max']) {
      const top = (k === 'hold' || k === 'pause') ? 60 : 100;
      if (!num(k) || +v[k] < 1 || +v[k] > top) e[k] = `a number from 1 to ${top}` + (top === 60 ? ' (raised by half when swap is full)' : '');
    }
    const r1 = (x) => Math.round(+x * 10) / 10;
    if (!e.hold && !e.pause && r1(v.pause) >= r1(v.hold)) e.pause = `"Pause a session" has to be under "hold new sessions" (${r1(v.hold)}%)`;
    if (!e.session_high && !e.session_max && r1(v.session_max) <= r1(v.session_high))
      e.session_max = `Each session: "stop its biggest process" has to be above "slow it down" (${r1(v.session_high)}%)`;
    if (!e.pool_high && !e.pool_max && r1(v.pool_max) <= r1(v.pool_high))
      e.pool_max = `All queue sessions: "stop the biggest process" has to be above "slow them down" (${r1(v.pool_high)}%)`;
    if (!e.session_max && !e.pool_max && r1(v.session_max) > r1(v.pool_max))
      e.session_max = `Each session: "stop its biggest process" can't be above all queue sessions' (${r1(v.pool_max)}%)`;
    return e;
  }
  function memoryEditor(m, o = {}) {
    if (!document.getElementById('gf-mem-css')) document.head.prepend(h('style', { id: 'gf-mem-css' }, MEM_CSS));
    const M = m.memory || {}, set = M.settings || {}, total = (M.lines || {}).total_gb || m.mem_total_gb || 0;
    const floors = M.floors || { high_gb: 1.5, max_gb: 2 }, caps = M.caps || {};
    const f = {}, gb = {};
    const errBox = h('div', { class: 'mem-err', role: 'alert' });
    const save = h('button', { type: 'button', class: 'primary' }, 'Save');
    const fmt = (x) => String(Math.round(x * 10) / 10);
    const vals = () => Object.fromEntries(Object.entries(f).map(([k, x]) => [k, x.value.trim()]));
    function here() {  // what each comes to on this computer; a session's caps keep their floors and stay under the pool's
      const v = vals(), g = (k) => total * (+v[k] || 0) / 100;
      const out = { hold: g('hold'), pause: g('pause'), pool_high: g('pool_high'), pool_max: g('pool_max') };
      out.session_high = Math.min(Math.max(g('session_high'), floors.high_gb), out.pool_high || Infinity);
      out.session_max = Math.min(Math.max(g('session_max'), floors.max_gb), out.pool_max || Infinity);
      for (const [k, el] of Object.entries(gb)) el.textContent = fmt(out[k]) + ' GB';
    }
    function check() {
      const e = memoryErrors(vals());
      Object.entries(f).forEach(([k, x]) => x.classList.toggle('err', !!e[k]));
      errBox.textContent = [...new Set(Object.values(e))].join(' ');
      save.disabled = Object.keys(e).length > 0;
      here();
      return e;
    }
    const grid = h('div', { class: 'mem-grid' }, h('span', { class: 'hd' }, ''), h('span', { class: 'hd' }, '% of RAM'), h('span', { class: 'hd' }, 'here'));
    let first = true;
    for (const [k, label] of MEM_FIELDS) {
      if (k === 'sep') { grid.append(h('span', { class: 'sep' })); continue; }
      if (k === 'hd') {
        if (first) { grid.firstChild.textContent = label; first = false; continue; }
        grid.append(h('span', { class: 'hd' }, label), h('span', { class: 'hd' }), h('span', { class: 'hd' }));
        continue;
      }
      f[k] = h('input', { type: 'number', inputmode: 'decimal', min: 1, max: k === 'hold' || k === 'pause' ? 60 : 100, step: 'any', value: set[k], 'data-f': k, 'aria-label': `${label}, percent of RAM` });
      f[k].addEventListener('input', check);
      gb[k] = h('span', { class: 'gb' });
      grid.append(h('span', {}, label), f[k], gb[k]);
    }
    save.addEventListener('click', async () => {
      if (Object.keys(check()).length) return;
      const body = Object.fromEntries(Object.entries(vals()).map(([k, x]) => [k, +x]));
      save.disabled = true;
      let j;
      try { j = await post('/api/memory', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      if (!j.ok) { errBox.textContent = j.error || 'Not saved'; save.disabled = false; return; }
      toast(j.out || 'Saved');
      if (o.after) o.after();
    });
    const ed = h('div', { class: 'mem-ed' }, grid,
      h('div', { class: 'mem-note' }, 'When swap is full, the two free-memory lines go up by half. Varys and your own sessions are never capped.'
        + (set.from_gb ? ' Your settings still have the older GB lines; saving a value writes it in % instead.' : '')
        + (caps.available ? '' : ` This computer can't cap sessions${caps.why ? ' (' + caps.why + ')' : ''}: only the first two apply here.`)),
      errBox,
      h('div', { class: 'btns' }, save, h('button', { type: 'button', class: 'cancel', onclick: () => o.cancel && o.cancel() }, 'Cancel'),
        h('span', { class: 'mem-note', style: 'align-self:center' }, 'The next tick uses it (within 3 min) and re-caps running sessions.')));
    check();
    return ed;
  }
  // #163: an account's credential in one line: what it is (a sign-in or a one-year token), whose seat, when it ends
  // (amber from the first warning, red from the last and when it's dead) and, then, the button that renews it.
  function credLine(a, after) {
    const c = a.credential;
    if (!c) return null;
    const token = c.kind === 'token';
    const day = (ts) => { const d = new Date(ts * 1000); const y = d.getFullYear() !== new Date().getFullYear();
      return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', ...(y ? { year: 'numeric' } : {}) }); };
    const left = (d) => d == null ? '' : d >= 1.5 ? `${Math.round(d)} days` : d >= 0.95 ? '1 day' : `${Math.max(1, Math.round(d * 24))} hours`;
    let end;
    if (c.dead) end = token ? (c.refused ? 'token refused' : 'token ended') : c.kind === 'none' ? 'no sign-in' : 'signed out';
    else if (!c.expires_at) end = token ? 'token' : 'sign-in (no end date read)';
    else if (c.level) end = `${token ? 'token' : 'sign-in'} ends in ${left(c.days_left)} (${day(c.expires_at)})`;
    else end = token ? `token good until ${day(c.expires_at)}` : `sign-in ends ${day(c.expires_at)}`;
    const cls = c.dead || c.level === 'warn1' ? 'bad' : c.level ? 'warn' : '';
    const fix = (c.level || c.dead) && a.limits ? h('button', { type: 'button', class: 'cred-renew', onclick: () => openAddAccount(after, { renew: a.name, kind: c.kind }) },
      token ? 'New token' : 'Sign in again') : null;
    return h('div', { class: 'cred' + (cls ? ' ' + cls : ''), 'data-cred': a.name },
      h('span', { class: 'kind' + (token ? ' token' : '') }, token ? '1-year token' : 'sign-in'),
      a.owner ? h('span', { class: 'owner' }, a.owner) : (a.godfather ? h('span', { class: 'owner' }, 'yours · Varys') : null),
      h('span', { class: 'end' }, end + (c.estimated ? ' (est.)' : '')), fix);
  }
  // #163 stage B: the pool. One row per account: tonight's place (the most spare week per hour until it resets goes
  // first), the account (whose seat, its mode, a sign-in or a 1-year token), the week's spare up to its no-new-work line
  // (hatched: kept back, the owner's share or the pause line), when its sign-in or token ends. A row opens to today's
  // bars and editor (o.details), its 7-day line and hand over / take back. o.edit(name) opens the limits editor.
  const poolOpen = new Set();
  const poolLines = {};
  function poolDay(ts) { const d = new Date(ts * 1000); return d.getFullYear() !== new Date().getFullYear()
    ? d.toLocaleDateString(undefined, { month: 'short', year: 'numeric' }) : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' }); }
  function poolSign(a) {
    const c = a.credential || {};
    if (a.mode === 'handed') return [null, ''];
    if (c.dead) return [c.kind === 'token' ? (c.refused ? 'refused' : 'ended') : 'signed out', 'bad'];
    if (!c.expires_at) return ['?', ''];
    const d = c.days_left;
    if (c.level) return [d >= 1.5 ? `${Math.round(d)} days left` : d >= 0.95 ? '1 day left' : `${Math.max(1, Math.round(d * 24))} h left`, c.level === 'warn1' ? 'bad' : 'warn'];
    return [c.kind === 'token' ? `until ${poolDay(c.expires_at)}` : `${Math.round(d)} days left`, ''];
  }
  async function poolLine(name, box) {
    const hit = poolLines[name];
    let j = hit && Date.now() - hit.at < 300000 ? hit.j : null;
    if (!j) { try { j = await (await fetch('/api/pool?name=' + encodeURIComponent(name))).json(); } catch (e) { j = null; } if (j) poolLines[name] = { at: Date.now(), j }; }
    if (!j || !j.points) { box.replaceChildren(h('div', { class: 'prog' }, 'No week line yet (the tick records one every 3 minutes).')); return; }
    const W = 300, H = 46, x = (t) => ((t - j.since) / (j.until - j.since)) * W, y = (v) => H - 6 - (Math.min(100, v) / 100) * (H - 12);
    const pts = j.points.map(p => `${x(p.at).toFixed(1)},${y(p.week).toFixed(1)}`).join(' ');
    const svg = `<svg class="pool-line" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${name}'s week over 7 days">`
      + `<line class="cap" x1="0" x2="${W}" y1="${y(j.launch)}" y2="${y(j.launch)}"></line>`
      + (pts ? `<polyline class="ln" points="${pts}"></polyline>` : '') + `<text x="2" y="9">7 days · week %</text></svg>`;
    const wrap = h('div'); wrap.innerHTML = svg;
    const idle = j.points.filter(p => !p.queue).length, all = j.points.length;
    const days = all ? Math.max(1, Math.round((j.until - j.points[0].at) / 86400)) : 0;
    box.replaceChildren(wrap.firstChild, h('div', { class: 'prog' }, all ? `${Math.round(100 * idle / all)}% of the last ${days} day${days === 1 ? '' : 's'} with no queue work here · dashed: no new work from ${j.launch}%` : 'No readings in the last 7 days.'));
  }
  function handForm(a, after, close) {
    const owner = h('input', { type: 'text', 'aria-label': 'Owner', value: a.owner || '', placeholder: 'whose seat', maxlength: 40 });
    const mode = (v, t, txt, on) => h('label', { class: 'acc-kind' }, h('input', { type: 'radio', name: 'hand-' + a.name, value: v, checked: on || null }), h('b', {}, t), h('span', {}, txt));
    const modes = h('div', { class: 'acc-kinds' }, mode('nights', 'Nights only', 'Varys fills it only in off-hours and leaves the owner their share.', a.mode !== 'handed'),
      mode('handed', 'Handed over', 'The queue starts nothing there; it still warns before the sign-in ends.', a.mode === 'handed'));
    const keep = h('input', { type: 'number', 'aria-label': 'Owner keeps', min: 0, max: 90, value: a.keeps != null ? a.keeps : 35 });
    const note = h('span', { class: 'lim-note' });
    const sayKeep = () => { const k = +keep.value || 0; note.textContent = `Varys stops at ${100 - k - 5}% of the week and pauses at ${100 - k}%.`; };
    keep.addEventListener('input', sayKeep); sayKeep();
    const err = h('div', { class: 'lim-err', role: 'alert' });
    const save = h('button', { type: 'button', class: 'primary' }, 'Hand over');
    save.addEventListener('click', async () => {
      const m = (modes.querySelector('input:checked') || {}).value || 'nights';
      let j; try { j = await post('/api/account', { action: 'hand', name: a.name, owner: owner.value.trim(), mode: m, reserve: keep.value }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      if (!j.ok) { err.textContent = j.error || 'Not saved'; return; }
      toast(j.out); if (after) after();
    });
    return h('div', { class: 'pool-hand', 'data-hand': a.name }, h('div', { class: 'lim-row' }, 'Owner', owner), modes,
      h('div', { class: 'lim-row' }, 'Keep for the owner each week', keep, '%', note), err,
      h('div', { class: 'btns' }, save, h('button', { type: 'button', onclick: close }, 'Cancel')));
  }
  function poolRows(S, o = {}) {
    const accts = S.accounts || [];
    const out = [h('div', { class: 'pool-hd' }, h('span', {}, '#'), h('span', {}, 'Account'), h('span', {}, 'Week spare'), h('span', { class: 'sg' }, 'Sign-in'), h('span', {}, ''))];
    const sorted = [...accts].sort((a, b) => (a.order || 99) - (b.order || 99) || accts.indexOf(a) - accts.indexOf(b));
    for (const a of sorted) {
      const u = a.usage || {}, sp = a.spare || {}, c = a.credential || {};
      const kind = c.kind === 'token' ? '1-year token' : 'sign-in';
      const who = a.godfather ? 'Yours · Varys, chat, pages' : a.owner || (c.kind === 'token' ? 'Spare seat' : '');
      const mode = a.mode === 'nights' ? 'nights only' : a.mode === 'handed' ? 'handed over' : '';
      let week, wsub = '';
      if (a.mode === 'handed') { week = h('span', { class: 'n' }, '–'); wsub = `its owner's now`; }
      else if (sp.spare == null) { week = h('span', { class: 'n' }, u.auth === 'token-refused' ? 'token refused' : 'unknown'); }
      else {
        week = h('span', {}, h('span', { class: 'n' }, sp.spare > 0 ? `${Math.round(sp.spare)} of ${Math.round(sp.launch)} left` : `none (${Math.round(u.seven_day || 0)}% used)`));
        const reset = u.seven_day_resets ? 'resets in ' + until(u.seven_day_resets) : '';
        wsub = [a.keeps ? `owner keeps ${a.keeps}%` : a.limits && a.limits.reserve ? 'your last 10% stays yours' : '', reset, a.order === 1 && sp.hours < 48 ? 'use it or lose it' : ''].filter(Boolean).join(' · ');
      }
      const bar = sp.spare != null && a.mode !== 'handed' ? h('div', { class: 'pool-bar', title: `${Math.round(u.seven_day || 0)}% used; hatched: kept back from ${Math.round(sp.launch)}%` },
        h('i', { style: `width:${Math.min(100, u.seven_day || 0)}%` }), h('u', { style: `width:${Math.max(0, 100 - sp.launch)}%` })) : null;
      const [signTxt, signCls] = poolSign(a);
      const open = poolOpen.has(a.name);
      const edit = a.limits ? h('button', { type: 'button', class: 'lim-edit', onclick: (e) => { e.stopPropagation(); poolOpen.add(a.name); if (o.edit) o.edit(a.name); } }, o.editing === a.name ? 'Close' : 'Edit') : null;
      const more = h('div', { class: 'pool-more', hidden: !open && o.editing !== a.name || null });
      const row = h('div', { class: 'acct pool' + (open || o.editing === a.name ? ' open' : ''), 'data-acct': a.name, 'data-mode': a.mode || 'pool', style: o.style ? o.style(a) : '' },
        h('div', { class: 'pool-row', role: 'button', tabindex: 0, 'aria-expanded': String(open), onclick: () => { open ? poolOpen.delete(a.name) : poolOpen.add(a.name); if (o.redraw) o.redraw(); },
          onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.currentTarget.click(); } } },
          h('span', { class: 'pool-rank' + (a.order === 1 ? ' first' : ''), title: a.order ? `${a.order} in the fill order` : 'not in the fill order' }, a.order ? String(a.order) : '–'),
          h('span', { class: 'pool-name' }, h('b', {}, a.name), h('span', { class: 'sub' }, [who, mode, kind].filter(Boolean).join(' · '))),
          h('span', { class: 'pool-week' }, week, bar, wsub ? h('span', { class: 'sub' }, wsub) : null),
          h('span', { class: 'pool-sign' + (signCls ? ' ' + signCls : '') }, a.mode === 'handed' && a.limits ? h('button', { type: 'button', class: 'lim-edit', onclick: async (e) => {
            e.stopPropagation(); let j; try { j = await post('/api/account', { action: 'take', name: a.name }); } catch (x) { j = { ok: false, error: 'Could not reach the PC' }; }
            toast(j.out || j.error || 'Done', !j.ok); if (j.ok && o.after) o.after(); } }, 'Take back') : signTxt),
          edit), more);
      more.append(...(o.details ? o.details(a) : []).filter(Boolean));
      if (open || o.editing === a.name) {
        const lineBox = h('div', { class: 'pool-linebox' });
        more.append(lineBox);
        if (a.limits && !a.limits.first && !a.godfather) {
          const handBox = h('div');
          const btns = h('div', { class: 'pool-btns' }, a.mode !== 'pool' ? h('button', { type: 'button', onclick: async () => {
              let j; try { j = await post('/api/account', { action: 'take', name: a.name }); } catch (x) { j = { ok: false, error: 'Could not reach the PC' }; }
              toast(j.out || j.error || 'Done', !j.ok); if (j.ok && o.after) o.after(); } }, 'Take back') : null,
            h('button', { type: 'button', onclick: () => handBox.replaceChildren(handForm(a, o.after, () => handBox.replaceChildren())) }, a.mode === 'pool' ? 'Hand over…' : 'Change hand-over…'));
          more.append(btns, handBox);
        }
        poolLine(a.name, lineBox);
      }
      out.push(row);
    }
    const first = sorted.find(a => a.order === 1);
    out.push(h('div', { class: 'pool-foot' }, 'Fill order: the most spare week per hour until it resets gets queue work first'
      + (first && first.spare && first.spare.spare != null ? ` (${first.name}: ${Math.round(first.spare.spare)} points in ${until(first.usage.seven_day_resets)})` : '')
      + '. Hatched = kept back (the owner\'s share, or the pause line). Click a row for its bars, caps, owner and hand-over.'));
    return out;
  }
  // Add an account (#43): name and folder (the next free ones), then Varys opens Claude's sign-in there and shows
  // the link; the operator signs in on any device and pastes the code back; then the checks. #163: step 1 also takes
  // whose seat it is and its kind: a one-year token (queue work only: no Remote Control, no claude.ai connectors) or a
  // sign-in (everything works; ends every 4 weeks). o.renew: a new token, or a new sign-in, for that account.
  let accDlg = null;
  async function openAddAccount(after, o = {}) {
    if (!document.getElementById('gf-lim-css')) document.head.prepend(h('style', { id: 'gf-lim-css' }, LIMITS_CSS));
    wsCss();
    if (!accDlg) { accDlg = h('dialog', { class: 'ws-page', id: 'acc-page', 'aria-label': 'Add an account' }); document.body.append(accDlg); }
    let info = {};
    try { info = await post('/api/account', { action: 'pending' }); } catch (e) { /* offline */ }
    const STEPS = o.renew ? ['1 Sign in once', '2 Checked'] : ['1 Name', '2 Sign in once', '3 Check & set up'];
    const off = o.renew ? 1 : 0;
    const steps = h('div', { class: 'steps-row', style: 'display:flex;gap:6px;flex-wrap:wrap;font-size:12px' });
    const stepOn = (n) => steps.replaceChildren(...STEPS.map((t, i) => { const k = i + 1 + off;
      return h('span', { style: `border:1px solid var(--line);border-radius:999px;padding:2px 9px;${k === n ? 'background:var(--accent);color:var(--accent-ink);border-color:var(--accent)' : k < n ? 'color:var(--ok);border-color:var(--ok)' : 'color:var(--muted)'}` }, t + (k < n ? ' ✓' : '')); }));
    const body = h('div', { class: 'bd' });
    const err = h('div', { class: 'lim-err', role: 'alert' });
    const close = () => accDlg.close();
    const field = 'font:inherit;border:1px solid var(--line);border-radius:8px;padding:5px 9px';
    function doneStep(j, st) {
      stepOn(3);
      const head = st.renew ? (st.kind === 'token' ? `${st.name} has a new token` : `${st.name} is signed in again`) : `${st.name} is in the pool`;
      body.replaceChildren(h('div', { style: 'font-weight:600' }, head),
        h('div', { class: 'ws-checks' }, j.lines.map(l => h('div', { class: /doesn't|weren't|Careful/.test(l) ? 'no' : 'ok' }, l))),
        h('div', { class: 'btns' }, h('button', { type: 'button', class: 'primary', onclick: close }, 'Done')));
      if (after) after();
    }
    function loginStep(st) {
      stepOn(2);
      const token = st.kind === 'token';
      const code = h('input', { type: 'text', 'aria-label': 'Code', placeholder: 'the code the sign-in page shows', style: field + ';width:100%' });
      const go = h('button', { type: 'button', class: 'primary' }, 'Continue');
      go.addEventListener('click', async () => {
        err.textContent = ''; go.disabled = true; go.textContent = token ? 'Checking the token…' : 'Checking…';
        let j; try { j = await post('/api/account', { action: 'code', code: code.value.trim() }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
        go.disabled = false; go.textContent = 'Continue';
        if (!j.ok) { err.textContent = j.error || 'Not logged in'; return; }
        doneStep(j, st);
      });
      const who = token ? "sign in as the seat's account (not yours)" : st.renew ? `sign in as ${st.name}'s account` : 'sign in with the Claude account to add';
      body.replaceChildren(
        h('div', {}, h('b', {}, st.name), ' ', h('span', { style: 'color:var(--muted);font-size:12px' },
          (token ? 'one-year token' : 'sign-in') + (st.renew ? '' : ' · folder ' + st.dir))),
        st.url ? h('div', {}, `1. Open this link on any device and ${who}.`) : h('div', {}, "Claude didn't show its sign-in link here. Do it by hand:"),
        st.url ? h('div', { class: 'codebox', style: 'font:12px var(--mono,monospace);background:var(--chip);border-radius:8px;padding:7px 9px;overflow-wrap:anywhere' },
          h('a', { href: st.url, target: '_blank', rel: 'noopener noreferrer', id: 'acc-url' }, st.url)) : h('ol', {}, (st.steps || []).map(x => h('li', {}, x))),
        st.url ? h('div', { class: 'btns' }, h('button', { type: 'button', onclick: () => { try { navigator.clipboard.writeText(st.url); toast('Copied'); } catch (e) { /* */ } } }, 'Copy link')) : null,
        h('div', {}, '2. Paste the code it shows.'), code, err,
        h('div', { class: 'btns' }, go, h('button', { type: 'button', onclick: async () => { await post('/api/account', { action: 'cancel' }); close(); } }, 'Cancel'),
          h('span', { style: 'font-size:12px;color:var(--muted);align-self:center' }, 'or send the code to Varys in chat')),
        token ? h('div', { class: 'acc-file', style: 'font-size:12px;color:var(--muted)' }, 'Has someone made the token for you? Use a token file instead: ',
          h('code', {}, `q account ${st.renew ? 'renew ' + st.name : 'add ' + st.name} --token-file <file>`), ' (delete the file after).') : null);
    }
    function nameStep() {
      stepOn(1);
      const nx = info.next || {};
      const name = h('input', { type: 'text', 'aria-label': 'Name', value: nx.name || '', style: field });
      const owner = h('input', { type: 'text', 'aria-label': 'Whose seat', placeholder: 'e.g. Spare seat, Field team', maxlength: 40, style: field });
      const dir = h('input', { type: 'text', 'aria-label': 'Folder', value: nx.dir || '', style: field });
      const kind = (v, title, text, checked) => h('label', { class: 'acc-kind' },
        h('input', { type: 'radio', name: 'acc-kind', value: v, checked: checked || null }), h('b', {}, title), h('span', {}, text));
      const kinds = h('div', { class: 'acc-kinds', role: 'radiogroup', 'aria-label': 'Kind' },
        kind('token', 'One-year token: queue work only', 'Planners and workers. Lasts a year. No Remote Control (you can\'t open its sessions in the Claude app) and no claude.ai connectors (Docs, Drive, claude.ai Slack).', true),
        kind('login', 'Sign in: everything works', 'Like your own account. Ends every 4 weeks; Varys warns 5 days and 1 day before.'));
      const start = h('button', { type: 'button', class: 'primary' }, 'Continue');
      start.addEventListener('click', async () => {
        const k = (kinds.querySelector('input:checked') || {}).value || 'token';
        err.textContent = ''; start.disabled = true; start.textContent = 'Opening Claude…';
        let j; try { j = await post('/api/account', { action: 'start', kind: k, name: name.value.trim(), dir: dir.value.trim(), owner: owner.value.trim() }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
        start.disabled = false; start.textContent = 'Continue';
        if (!j.ok) { err.textContent = j.error || 'Not started'; return; }
        loginStep(j);
      });
      body.replaceChildren(h('div', { class: 'ws-form' }, h('span', { class: 'k' }, 'Name'), name, h('span', { class: 'k' }, 'Whose seat'), owner,
        h('span', { class: 'k' }, 'Folder'), dir),
        h('div', { style: 'font-size:12px;color:var(--muted)' }, 'Whose seat shows on the pool and is never sent anywhere.'), kinds,
        h('div', { style: 'font-size:12px;color:var(--muted)' }, 'Varys opens Claude on this computer and shows you its sign-in link. A token is checked with a one-word reply, then kept in the seat\'s own settings file (only you can read it); it never shows here, in chat or in the queue\'s records. Then: the gate, the skills, default limits and a colour.'),
        err, h('div', { class: 'btns' }, start, h('button', { type: 'button', onclick: close }, 'Cancel')));
    }
    const title = o.renew ? `${o.kind === 'token' ? 'A new token' : 'Sign in again'} · ${o.renew}` : 'Add an account';
    accDlg.replaceChildren(h('div', { class: 'hd' }, h('b', {}, title), h('button', { type: 'button', onclick: close }, 'Close')),
      h('div', { class: 'bd', style: 'padding-bottom:4px' }, steps), body);
    if (!accDlg.open) accDlg.showModal();
    if (o.renew) {
      stepOn(2);
      body.replaceChildren(h('div', { style: 'color:var(--muted)' }, 'Opening Claude…'));
      let j; try { j = await post('/api/account', { action: 'renew', name: o.renew }); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      if (j.ok) loginStep(j); else body.replaceChildren(h('div', { class: 'lim-err' }, j.error || 'Not started'));
    } else if (info.pending) loginStep(info.pending); else nameStep();
  }
  // ── Personalise (#43): themes, Varys's look and voice, how you address each other ─────────────
  const lum = (hx) => { const c = [1, 3, 5].map(i => parseInt(hx.slice(i, i + 2), 16) / 255).map(x => x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4);
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const PAIRS = [['ink', 'panel', 'Text on panels'], ['ink', 'bg', 'Text on the background'], ['muted', 'panel', 'Muted text on panels'],
    ['accent', 'panel', 'Links on panels'], ['accent_ink', 'accent', 'Button text on the accent']];
  // personaliseParts(S, after, redraw): the theme cards with your own colours, and the persona form, for Settings ›
  // Appearance to mount (#58: the Personalise button went; Settings is the one front door). redraw(S) draws them again.
  function personaliseParts(S, after, redraw) {
    wsCss();
    const P = S.persona || {}, themes = S.themes || [];
    const save = async (body) => { let j; try { j = await post('/api/personalise', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      toast(j.out || j.error || 'Done', !j.ok); if (j.ok) { const css = document.querySelector('link[href^="/theme.css"]'); if (css) css.href = '/theme.css?' + Date.now(); if (after) after(); } return j; };
    let pick = P.theme || 'paper';
    const dark = matchMedia('(prefers-color-scheme: dark)').matches;
    const card = (key, name, t) => h('button', { type: 'button', class: 'th-card', 'data-theme-key': key, 'aria-pressed': String(pick === key),
      style: `border:${pick === key ? '2px solid var(--accent, var(--ink))' : '1px solid var(--line)'};border-radius:10px;padding:6px;background:var(--panel);text-align:left;cursor:pointer;font:inherit;font-size:12px;color:var(--ink)`,
      onclick: () => { pick = key; if (key === 'own') ownBox.hidden = false; else save({ theme: key }).then((j) => { if (j.ok && redraw) redraw({ ...S, persona: { ...P, theme: key } }); }); } },
      h('div', { style: `height:46px;border-radius:6px;display:grid;grid-template-columns:1fr 1fr;gap:3px;padding:5px;background:${t.bg}` },
        h('i', { style: `display:block;border-radius:3px;background:${t.panel}` }), h('i', { style: `display:block;border-radius:3px;background:${t.accent}` }),
        h('i', { style: `display:block;border-radius:3px;background:${t.panel}` }), h('i', { style: `display:block;border-radius:3px;background:${t.ok}` })),
      h('div', { style: 'margin-top:5px;display:flex;justify-content:space-between' }, h('span', {}, name), key === 'paper' ? h('span', { style: 'color:var(--muted)' }, 'default') : null));
    // your own
    const own = { ...(S.theme_own || {}) };
    const inputs = {}, lines = h('div', { class: 'ws-checks', 'aria-live': 'polite' });
    const ownSave = h('button', { type: 'button', class: 'primary' }, 'Save theme');
    function checkOwn() {
      const bad = [];
      lines.replaceChildren(...PAIRS.map(([f, b, words]) => { const r = ratio(own[f], own[b]); if (r < 4.5) bad.push(words);
        return h('div', { class: r >= 4.5 ? 'ok' : 'bad' }, `${words} ${r.toFixed(1)} : 1${r >= 4.5 ? '' : ', needs 4.5 : 1'}`); }));
      ownSave.disabled = bad.length > 0;
    }
    const ownBox = h('section', { 'aria-label': 'Your own theme', hidden: pick !== 'own' || null },
      h('h4', { style: 'margin:0 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)' }, 'Your own'),
      h('div', { class: 'ws-form' }, [['bg', 'Background'], ['panel', 'Panels'], ['ink', 'Text'], ['muted', 'Muted text'], ['accent', 'Accent (buttons, links)'], ['accent_ink', 'Text on buttons']]
        .flatMap(([k, label]) => { inputs[k] = h('input', { type: 'color', value: own[k] || '#000000', 'aria-label': label, oninput: (e) => { own[k] = e.target.value; checkOwn(); } });
          return [h('span', { class: 'k' }, label), inputs[k]]; })),
      lines, h('div', { class: 'btns' }, ownSave));
    ownSave.addEventListener('click', () => save({ theme: 'own', own: Object.entries(own).filter(([k]) => ['bg', 'panel', 'ink', 'muted', 'accent', 'accent_ink'].includes(k)).map(([k, v]) => `${k}=${v}`).join(',') }));
    checkOwn();
    // look, voice and address
    const txt = (label, v) => h('input', { type: 'text', 'aria-label': label, value: v || '', style: 'font:inherit;border:1px solid var(--line);border-radius:8px;padding:5px 9px;width:100%' });
    const f = { name: txt('Name', P.name), icon: txt('Icon', P.icon), call_user: txt('I call you', P.call_user), pronouns: txt('Your pronouns', P.pronouns), call_gf: txt('You call me', P.call_gf) };
    f.icon.maxLength = 2;
    const val = { voice: P.voice || 'plain' };
    const seg = (key, opts, set) => h('span', { class: 'ws-seg', role: 'radiogroup', 'data-k': key }, opts.map(([v, label]) => h('button', { type: 'button', role: 'radio',
      'aria-checked': String(set ? set() === v : val[key] === v), onclick: (e) => { if (set) set(v); else val[key] = v; e.target.parentNode.querySelectorAll('button').forEach(b => b.setAttribute('aria-checked', String(b === e.target))); } }, label)));
    const preview = h('div', { style: 'border-left:3px solid var(--ok);background:color-mix(in srgb,var(--ok) 6%,var(--panel));border-radius:10px;padding:9px 12px;font-size:13px' });
    const redo = () => preview.replaceChildren(h('b', { style: 'color:var(--ok)' }, f.name.value || 'Varys'), h('br'),
      `Welcome back${['the Operator', ''].includes(f.call_user.value) ? '' : ', ' + f.call_user.value}. Five finished while you were away.`);
    Object.values(f).forEach(x => x.addEventListener('input', redo)); redo();
    const perSave = h('button', { type: 'button', class: 'primary' }, 'Save');
    perSave.addEventListener('click', () => save({ name: f.name.value.trim(), icon: f.icon.value.trim(), voice: val.voice, call_user: f.call_user.value.trim(),
      pronouns: f.pronouns.value.trim(), call_gf: f.call_gf.value.trim() }));
    const theme = h('section', { 'aria-label': 'Theme', class: 'per-theme' },
      h('div', { style: 'display:grid;grid-template-columns:repeat(auto-fill,minmax(118px,1fr));gap:8px' },
        themes.map(t => card(t.key, t.name, dark && P.follow !== 'off' ? t.dark : t.light)), card('own', 'Your own', S.theme_own || {})),
      h('label', { style: 'display:flex;gap:8px;align-items:center;font-size:12.5px;margin-top:8px' },
        h('input', { type: 'checkbox', checked: P.follow !== 'off' || null, onchange: (e) => save({ follow: e.target.checked ? 'on' : 'off' }) }),
        'Follow my device (each template has a light and a dark side)'));
    const persona = h('section', { 'aria-label': "Varys's look and voice, and how you address each other", class: 'per-persona' },
      h('div', { class: 'ws-form' }, h('span', { class: 'k' }, 'Name'), f.name, h('span', { class: 'k' }, 'Icon'), f.icon,
        h('span', { class: 'k' }, 'Voice'), seg('voice', [['plain', 'Plain'], ['formal', 'Formal'], ['warm', 'Warm'], ['terse', 'Terse']]),
        h('span', { class: 'k' }, 'I call you'), f.call_user, h('span', { class: 'k' }, 'Your pronouns'), f.pronouns, h('span', { class: 'k' }, 'You call me'), f.call_gf),
      h('div', { style: 'margin-top:8px' }, preview),
      h('div', { style: 'font-size:12px;color:var(--muted);margin-top:6px' }, 'Saved to the settings and to a section of OPERATOR.md that every Varys session reads. Or say it: "call me Sam, and I\'ll call you Don."'),
      h('div', { class: 'btns' }, perSave));
    // the lock screen (#52): a picture of the queue while the PC is locked (KDE Plasma's lock screen); on a Mac (#63) a
    // screen saver in front of the lock screen shows it, over a dark backdrop with a clock. Settings › Appearance mounts
    // it as its Lock screen row
    const L = S.lock || {}, lockVal = { view: L.view || 'off', titles: L.titles || 'off' }, mac = L.platform === 'darwin';
    const BACKDROP = 'radial-gradient(120% 90% at 70% 10%,#13283a 0%,transparent 55%),radial-gradient(90% 80% at 10% 100%,#24163a 0%,transparent 60%),linear-gradient(160deg,#0d1626,#120f1f 60%,#0a0a0f)';
    const lockImg = h('img', { class: 'lock-preview', src: '/lock.svg?' + Date.now(), alt: mac ? 'The screen saver\'s picture as it would be now' : 'The lock-screen picture as it would be now',
      style: mac ? 'position:absolute;inset:0;display:block;width:100%;height:100%'
        : 'display:block;width:100%;aspect-ratio:16/9;border-radius:8px;background:linear-gradient(rgba(7,8,10,.45),rgba(7,8,10,.8)),linear-gradient(135deg,#0d1626,#170f26)' });
    const now = new Date();
    // on a Mac, the screen saver's page around it: its backdrop and its clock, where the page puts them
    const lockPrev = !mac ? lockImg : h('div', { class: 'lock-mac', style: `position:relative;width:100%;aspect-ratio:16/9;border-radius:8px;overflow:hidden;container-type:inline-size;background:${BACKDROP};color:#ecebe6` },
      lockImg, h('div', { class: 'lock-clock', 'aria-hidden': 'true', style: 'position:absolute;left:0;right:0;top:4.85cqw;text-align:center;line-height:1;font-family:-apple-system,"SF Pro Text",Inter,system-ui,sans-serif' },
        h('div', { style: 'font-size:1.45cqw;font-weight:500;opacity:.85;letter-spacing:.02em' }, now.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' })),
        h('div', { style: 'font-size:7.4cqw;font-weight:300;letter-spacing:-.01em;margin-top:.5cqw' }, now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))));
    const lockSet = (k, field) => (v) => { if (v === undefined) return lockVal[k];
      lockVal[k] = v; save({ [field]: v }).then(j => { if (j.ok) lockImg.src = '/lock.svg?' + Date.now(); }); };
    const age = L.frame_age;
    const when = (ts) => { const d = new Date(ts * 1000), t = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      return d.toDateString() === new Date().toDateString() ? `today ${t}` : `${d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })} ${t}`; };
    const span = (s) => { const m = Math.floor(s / 60); return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} m` : `${m} m`; };
    const lockStatus = !L.supported ? `Not on this computer: ${L.why || 'it needs KDE Plasma 6'}.`
      : mac ? (!L.installed ? 'The Varys screen saver isn\'t installed: run setup.sh with LOCKSCREEN=on.'
        : 'The Varys screen saver is installed.' + (L.shown_to ? ` Last shown ${when(L.shown_to)}` + (L.shown_from && L.shown_to >= L.shown_from ? `, for ${span(L.shown_to - L.shown_from)}.` : '.') : ' Not shown yet.'))
      : !L.installed ? 'KDE Plasma is here, but the lock-screen plugin isn\'t installed: run setup.sh with LOCKSCREEN=on.'
      : !L.in_use ? `The plugin is installed; the lock screen doesn't use it yet. Your one step: ${L.backup}, then ${L.switch} (undo: ${L.undo}).`
      : 'On your lock screen' + (age != null && age < (L.stale_after || 120) ? `: last drawn ${age} s ago.` : ': drawn every 30 s while the PC is locked.');
    const lockHow = mac && L.supported && L.installed ? h('span', { class: 'lock-how', style: 'display:block;color:var(--muted)' },
      `Not showing? ${L.switch || 'System Settings → Wallpaper → Screen Saver… → Other → Varys'}, and ${(L.lock_step || 'Require password after screen saver begins: Immediately').replace(/^System Settings → Lock Screen → /, '')}.`) : null;
    const lock = h('section', { 'aria-label': 'Lock screen', class: 'per-lock' },
      h('div', { class: 'ws-form' },
        h('span', { class: 'k' }, 'Picture'), seg('lock_view', [['off', 'Off'], ['ambient', 'Ambient']], lockSet('view', 'lock_view')),
        h('span', { class: 'k' }, 'Task titles'), seg('lock_titles', [['off', 'Hidden'], ['short', 'Short (28 characters)']], lockSet('titles', 'lock_titles'))),
      h('div', { style: 'margin-top:8px' }, lockPrev),
      h('div', { style: 'font-size:12px;color:var(--muted);margin-top:6px' },
        mac ? 'While you\'re away and the screen saver shows, the dashboard redraws this every 30 s for it; anyone at your desk can read it. '
          : 'While the PC is locked, the dashboard redraws this every 30 s for the lock screen; anyone at your desk can read it. ',
        `Shown: Varys's lamp, counts, task numbers and sizes, each account's use, the machine, how long since you ${mac ? 'left' : 'locked'}. `,
        'Never: names, Slack or chat text, plan or step text, questions, links, paths or workspaces. Nothing on it can be clicked.'),
      h('div', { class: 'lock-status', style: 'font-size:12px;margin-top:6px;overflow-wrap:anywhere' }, lockStatus, lockHow));
    return { theme, own: ownBox, persona, lock };
  }
  // The Personalise page is Settings › Appearance now (#58); old links and callers land there.
  function openPersonalise(S, after) { return openSettings(S, { at: 'appearance', after }); }
  async function accountAct(body, after) {
    let j; try { j = await post('/api/account', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
    toast(j.out || j.error || 'Done', !j.ok);
    if (j.ok && after) after();
    return j;
  }
  function limitsAudit(list) {
    if (!(list || []).length) return null;
    const when = (ts) => { const d = new Date(ts * 1000), t = new Date(); return d.toDateString() === t.toDateString()
      ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false }) : d.toLocaleDateString([], { day: 'numeric', month: 'short' }) + ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false }); };
    return h('div', { class: 'lim-audit', 'aria-label': 'Changes to the limits' },
      list.map(e => h('div', {}, h('span', {}, when(e.at)), `${e.actor === 'operator' ? 'you' : e.actor === 'godfather' ? 'Varys (you asked)' : e.actor}: ${e.text}`)));
  }

  // ── workspaces (#43) ──────────────────────────────────────────────────────────────────────────
  // One queue; each task belongs to a workspace (a folder and its defaults). With one workspace nothing shows;
  // with two or more, a chip on each task and a filter over the queue (remembered on this device). The Workspaces
  // page (/#workspaces, or "+ Workspace" in the filter) lists them and adds one, checking the folder as you type.
  const WS_CSS = `
.ws { display: inline-flex; align-items: center; gap: 5px; font-size: 11px; border-radius: 999px; padding: 0 7px 0 6px; white-space: nowrap; color: var(--ink);
  border: 1px solid color-mix(in srgb, var(--ws) 45%, var(--line)); background: color-mix(in srgb, var(--ws) 9%, var(--panel, var(--bg))); max-width: 14em;
  overflow: hidden; text-overflow: ellipsis; }
.ws i, .wsbar .f i { width: 8px; height: 8px; border-radius: 50%; background: var(--ws); display: inline-block; flex: none; }
.wsbar { display: inline-flex; flex-wrap: wrap; gap: 6px; align-items: center; text-transform: none; letter-spacing: 0; font-weight: 400; }
.wsbar .f { font-size: 12px; border: 1px solid var(--line); border-radius: 999px; padding: 1px 10px; background: var(--panel, var(--bg)); display: inline-flex;
  gap: 6px; align-items: center; white-space: nowrap; cursor: pointer; color: var(--ink); font-family: inherit; }
.wsbar .f.on { border-color: var(--accent, var(--ink)); color: var(--accent, var(--ink)); font-weight: 600; }
.wsbar .f b { font-weight: 500; color: var(--muted); font-variant-numeric: tabular-nums; }
.wsbar .f.add { color: var(--accent, var(--ink)); }
dialog.ws-page { border: 1px solid var(--line); border-radius: 14px; background: var(--panel, var(--bg)); color: var(--ink); width: min(820px, calc(100vw - 24px));
  max-height: calc(100vh - 40px); padding: 0; }
dialog.ws-page::backdrop { background: rgba(0,0,0,.4); }
.ws-page .hd { position: sticky; top: 0; background: var(--panel, var(--bg)); padding: 12px 16px; border-bottom: 1px solid var(--line); display: flex;
  justify-content: space-between; align-items: center; gap: 10px; z-index: 1; }
.ws-page .bd { padding: 12px 16px 16px; display: flex; flex-direction: column; gap: 14px; }
.ws-row { display: grid; grid-template-columns: 12px minmax(0, 1fr) auto; gap: 2px 10px; padding: 9px 0; border-top: 1px solid var(--line); align-items: start; }
.ws-row:first-child { border-top: 0; }
.ws-row > i { width: 10px; height: 10px; border-radius: 50%; background: var(--ws); margin-top: 5px; }
.ws-row .nm { font-weight: 600; } .ws-row .p { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
.ws-row .btns { display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
.ws-form { display: grid; grid-template-columns: 110px minmax(0, 1fr); gap: 9px 12px; align-items: center; font-size: 13px; }
.ws-form .k { color: var(--muted); }
.ws-form input[type=text] { font: inherit; border: 1px solid var(--line); border-radius: 8px; padding: 5px 9px; background: var(--panel, var(--bg)); color: var(--ink); width: 100%; min-width: 0; }
.ws-seg { display: inline-flex; flex-wrap: wrap; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
.ws-seg button { border: 0; border-left: 1px solid var(--line); border-radius: 0; padding: 3px 10px; font: inherit; font-size: 12px; background: none; color: var(--ink); cursor: pointer; }
.ws-seg button:first-child { border-left: 0; }
.ws-seg button[aria-checked=true] { background: var(--accent, var(--ink)); color: var(--accent-ink, #fff); }
.ws-sw { display: inline-flex; gap: 8px; } .ws-sw button { width: 24px; height: 24px; border-radius: 7px; border: 1px solid var(--line); cursor: pointer; padding: 0; }
.ws-sw button[aria-checked=true] { outline: 2px solid var(--accent, var(--ink)); outline-offset: 1px; }
.ws-checks { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; }
.ws-checks div::before { content: "◌ "; color: var(--muted); }
.ws-checks .ok::before { content: "✓ "; color: var(--ok); font-weight: 700; }
.ws-checks .no::before { content: "! "; color: var(--warn); font-weight: 700; }
.ws-checks .bad { color: var(--bad); } .ws-checks .bad::before { content: "✗ "; font-weight: 700; }
@media (max-width: 560px) { .ws-form { grid-template-columns: minmax(0, 1fr); } .ws-row { grid-template-columns: 12px minmax(0, 1fr); } .ws-row .btns { grid-column: 2; justify-content: flex-start; } }
`;
  const wsCss = () => { if (!document.getElementById('gf-ws-css')) document.head.prepend(h('style', { id: 'gf-ws-css' }, WS_CSS)); };
  const wsOn = (S) => (S && S.workspaces || []).length > 1;
  function wsChip(w) { wsCss(); return w ? h('span', { class: 'ws', style: `--ws:${w.colour || 'var(--muted)'}`, title: 'Workspace: ' + w.name }, h('i'), w.name) : null; }
  function wsFilter(S) {
    let v = ''; try { v = localStorage.getItem('gf-ws-filter') || ''; } catch (e) { /* none */ }
    return wsOn(S) && (S.workspaces || []).some(w => String(w.id) === v) ? v : '';
  }
  // the filter over the queue: All · each workspace with its open count · + Workspace
  function wsBar(S, after) {
    wsCss();
    if (!wsOn(S)) return null;
    const cur = wsFilter(S), all = (S.workspaces || []).reduce((n, w) => n + (w.open || 0), 0);
    const set = (v) => { try { localStorage.setItem('gf-ws-filter', v); } catch (e) { /* this visit */ } if (after) after(); };
    return h('span', { class: 'wsbar', role: 'group', 'aria-label': 'Workspace filter' },
      h('button', { type: 'button', class: 'f' + (cur ? '' : ' on'), onclick: () => set('') }, 'All ', h('b', {}, String(all))),
      S.workspaces.map(w => h('button', { type: 'button', class: 'f' + (cur === String(w.id) ? ' on' : ''), 'data-ws': w.id, style: `--ws:${w.colour}`, onclick: () => set(String(w.id)) },
        h('i'), w.name, ' ', h('b', {}, String(w.open || 0)))),
      h('button', { type: 'button', class: 'f add', onclick: () => openWorkspaces(S, after) }, '+ Workspace'));
  }
  let wsDlg = null;
  function openWorkspaces(S, after) {
    wsCss();
    if (!wsDlg) {
      wsDlg = h('dialog', { class: 'ws-page', id: 'ws-page', 'aria-label': 'Workspaces' }); document.body.append(wsDlg);
      // closing it leaves /#workspaces, so a reload doesn't open it again
      wsDlg.addEventListener('close', () => { if (location.hash === '#workspaces') history.replaceState(null, '', location.pathname + location.search); });
    }
    const again = async () => { if (after) await after(); const r = await fetch('/api/state', { cache: 'no-store' }); openWorkspaces(await r.json(), after); };
    const run = async (body, msg) => { let j; try { j = await post('/api/ws', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      toast(j.out || j.error || msg, !j.ok); if (j.ok) again(); return j; };
    const list = h('div', {}, (S.workspaces || []).map(w => h('div', { class: 'ws-row', 'data-ws': w.id, style: `--ws:${w.colour}` }, h('i'),
      h('div', {}, h('div', { class: 'nm' }, w.name, w.is_default ? h('span', { class: 'chip', style: 'margin-left:6px' }, 'default') : null),
        h('div', { class: 'p' }, [w.folder, `tracker ${w.tracker}`, w.changes === 'worktree' ? 'a worktree per task' : w.changes === 'branch' ? 'a branch per task' : 'in place',
          w.account ? `prefers ${w.account}` : null, `${w.open || 0} open`].filter(Boolean).join(' · ')),
        w.about ? h('div', { class: 'p' }, w.about) : null),
      h('div', { class: 'btns' },
        w.is_default ? null : h('button', { type: 'button', onclick: () => run({ action: 'default', id: w.id }) }, 'Make default'),
        h('button', { type: 'button', onclick: () => { const n = window.prompt('New name:', w.name); if (n) run({ action: 'rename', id: w.id, name: n }); } }, 'Rename…'),
        w.is_default ? null : h('button', { type: 'button', class: 'danger', disabled: w.open ? true : null, title: w.open ? 'Finish, drop or move its open tasks first' : '',
          onclick: () => { if (window.confirm(`Remove ${w.name}? Its finished tasks keep the name.`)) run({ action: 'rm', id: w.id }); } }, 'Remove')))));
    // Add a workspace
    const f = { name: h('input', { type: 'text', 'aria-label': 'Name', placeholder: 'Package' }), folder: h('input', { type: 'text', 'aria-label': 'Folder', placeholder: '~/src/package' }),
      about: h('input', { type: 'text', 'aria-label': 'What goes here', placeholder: 'what kind of task belongs here' }) };
    const val = { account: '', tracker: 'none', changes: 'worktree', colour: '' };
    const seg = (key, opts) => h('span', { class: 'ws-seg', role: 'radiogroup', 'data-k': key }, opts.map(([v, label]) => h('button', { type: 'button', role: 'radio',
      'aria-checked': String(val[key] === v), onclick: (e) => { val[key] = v; e.target.parentNode.querySelectorAll('button').forEach(b => b.setAttribute('aria-checked', String(b === e.target))); } }, label)));
    const PAL = ['#5b6cd9', '#0f8f7e', '#b0447a', '#6b8e23', '#c2741f', '#6b7079'];
    val.colour = PAL[(S.workspaces || []).length % PAL.length];
    const sw = h('span', { class: 'ws-sw', role: 'radiogroup', 'aria-label': 'Colour' }, PAL.map(c => h('button', { type: 'button', role: 'radio', style: `background:${c}`,
      'aria-label': c, 'aria-checked': String(c === val.colour), onclick: (e) => { val.colour = c; sw.querySelectorAll('button').forEach(b => b.setAttribute('aria-checked', String(b === e.target))); } })));
    const checks = h('div', { class: 'ws-checks', 'aria-live': 'polite' }, h('div', {}, 'Type a folder to check it'));
    const add = h('button', { type: 'button', class: 'primary', disabled: true }, 'Add workspace');
    let last = null, timer = null;
    async function check() {
      const folder = f.folder.value.trim();
      if (!folder) { last = null; checks.replaceChildren(h('div', {}, 'Type a folder to check it')); add.disabled = true; return; }
      let j; try { j = await post('/api/ws', { action: 'check', folder }); } catch (e) { return; }
      if (f.folder.value.trim() !== folder) return;
      const c = last = j.check || {};
      checks.replaceChildren(...(c.ok ? [h('div', { class: 'ok' }, 'The folder exists and you own it'),
        c.git ? h('div', { class: 'ok' }, `A git repo: on ${c.git.branch}${c.git.origin ? ', origin ' + c.git.origin.replace(/^https?:\/\/(www\.)?github\.com\//, '').replace(/\.git$/, '') : ''}`)
          : h('div', {}, 'Not a git repo: a worker edits it in place'),
        h('div', { class: c.claude_md ? 'ok' : 'no' }, c.claude_md ? 'CLAUDE.md here: workers follow it' : 'No CLAUDE.md here: workers follow only their brief'),
        ...(S.accounts || []).map(a => h('div', { class: 'ok' }, `Trusted on ${a.name}${c.trusted ? '' : ' once added'}`)),
        h('div', { class: 'ok' }, 'Not inside another workspace')] : [h('div', { class: 'bad' }, c.why || 'Not a folder you can use')]));
      add.disabled = !(c.ok && f.name.value.trim());
    }
    f.folder.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(check, 250); });
    f.name.addEventListener('input', () => { add.disabled = !(last && last.ok && f.name.value.trim()); });
    add.addEventListener('click', async () => {
      add.disabled = true;
      const j = await run({ action: 'add', name: f.name.value.trim(), folder: f.folder.value.trim(), about: f.about.value.trim(),
        account: val.account || null, tracker: val.tracker, changes: val.changes, colour: val.colour });
      if (!j.ok) add.disabled = false;
    });
    const form = h('section', { 'aria-label': 'Add a workspace' }, h('h4', { style: 'margin:0 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)' }, 'Add a workspace'),
      h('div', { class: 'ws-form' },
        h('span', { class: 'k' }, 'Name'), f.name, h('span', { class: 'k' }, 'Folder'), f.folder, h('span', { class: 'k' }, 'What goes here'), f.about,
        h('span', { class: 'k' }, 'Account'), seg('account', [['', 'Any'], ...(S.accounts || []).map(a => [a.name, a.name])]),
        h('span', { class: 'k' }, 'Tracker'), seg('tracker', [['none', 'None'], ['beads', 'Beads']]),
        h('span', { class: 'k' }, 'Changes'), seg('changes', [['worktree', 'A worktree per task'], ['branch', 'A branch'], ['in-place', 'In place']]),
        h('span', { class: 'k' }, 'Colour'), sw, h('span', { class: 'k' }, 'Checks'), checks,
        h('span'), h('div', { class: 'btns', style: 'margin:0' }, add,
          h('span', { style: 'font-size:12px;color:var(--muted);align-self:center' }, '"Trusted" answers Claude\'s "trust this folder?" for it on every account.'))));
    wsDlg.replaceChildren(h('div', { class: 'hd' }, h('b', {}, 'Workspaces'), h('button', { type: 'button', onclick: () => wsDlg.close() }, 'Close')),
      h('div', { class: 'bd' }, list, form));
    if (!wsDlg.open) wsDlg.showModal();
  }
  const wsFromHash = () => { if (location.hash === '#workspaces') fetch('/api/state', { cache: 'no-store' }).then(r => r.json()).then(S => openWorkspaces(S)).catch(() => {}); };
  addEventListener('load', wsFromHash); addEventListener('hashchange', wsFromHash);

  // ── the Nodes page (#263): every computer and its accounts ──────────────────────────────────────
  // Screens say "computers"; the code says nodes (devices are the phones). A card per computer, its accounts inside
  // (layout A of the mockups): an account's token lives on exactly one computer and that is where its work runs. This
  // PC first. + Computer makes a join code (on this screen only: it must not travel), Pause stops new work going to
  // one, Revoke… takes its key away. A task waiting on a quiet computer can start fresh here.
  const NODES_CSS = `
dialog.nd-page { border: 1px solid var(--line); border-radius: 14px; background: var(--panel, var(--bg)); color: var(--ink); width: min(900px, calc(100vw - 24px));
  max-height: calc(100vh - 40px); padding: 0; }
dialog.nd-page::backdrop { background: rgba(0,0,0,.4); }
.nd-page .hd { position: sticky; top: 0; background: var(--panel, var(--bg)); padding: 12px 16px; border-bottom: 1px solid var(--line); display: flex;
  justify-content: space-between; align-items: center; gap: 10px; z-index: 1; }
.nd-page .bd { padding: 12px 16px 16px; display: flex; flex-direction: column; gap: 12px; }
.nd-card { border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; }
.nd-card.offline, .nd-card.quiet { border-style: dashed; }
.nd-top { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: baseline; }
.nd-top b { font-size: 15px; } .nd-sub { font-size: 12px; color: var(--muted); }
.nd-st { font-size: 11px; border-radius: 999px; padding: 0 8px; border: 1px solid var(--line); }
.nd-st.ok { color: var(--ok); border-color: color-mix(in srgb, var(--ok) 45%, var(--line)); }
.nd-st.quiet, .nd-st.paused { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 45%, var(--line)); }
.nd-st.offline { color: var(--bad); border-color: color-mix(in srgb, var(--bad) 45%, var(--line)); }
.nd-acc { display: grid; grid-template-columns: minmax(80px, 1fr) auto minmax(60px, 120px) minmax(60px, 120px); gap: 4px 10px; align-items: center; font-size: 12.5px; }
.nd-acc .k { color: var(--muted); font-size: 11px; }
.nd-bar { display: block; height: 6px; border-radius: 3px; background: color-mix(in srgb, var(--muted) 18%, transparent); overflow: hidden; }
.nd-bar i { display: block; height: 100%; background: var(--accent, var(--ink)); }
.nd-tasks { font-size: 12.5px; display: flex; flex-direction: column; gap: 3px; }
.nd-btns { display: flex; gap: 6px; flex-wrap: wrap; }
.nd-code { font: 600 20px/1.3 ui-monospace, Menlo, monospace; letter-spacing: .06em; padding: 8px 12px; border: 1px dashed var(--line); border-radius: 10px; display: inline-block; }
.nd-cmd { font: 12.5px/1.5 ui-monospace, Menlo, monospace; background: color-mix(in srgb, var(--muted) 10%, transparent); padding: 6px 9px; border-radius: 8px; overflow-wrap: anywhere; }
@media (max-width: 560px) { .nd-acc { grid-template-columns: minmax(0, 1fr) auto; } .nd-acc .nd-bar { grid-column: span 1; } }
`;
  const ndCss = () => { if (!document.getElementById('gf-nd-css')) document.head.prepend(h('style', { id: 'gf-nd-css' }, NODES_CSS)); };
  const ND_STATE = { ok: 'online', quiet: 'quiet: nothing new goes to it', offline: 'offline', paused: 'paused', revoked: 'revoked' };
  function ndBar(pct) { const v = Math.max(0, Math.min(100, Number(pct) || 0)); return h('span', { class: 'nd-bar', title: pct == null ? 'not read yet' : v + '%' }, h('i', { style: `width:${v}%` })); }
  function ndAccounts(list) {
    if (!(list || []).length) return h('div', { class: 'nd-sub' }, 'No accounts reported yet');
    return h('div', { class: 'nd-acc' }, h('span', { class: 'k' }, 'Account'), h('span', { class: 'k' }, 'Kind'), h('span', { class: 'k' }, '5-hour'), h('span', { class: 'k' }, 'Week'),
      list.map(a => [h('span', { 'data-acct': a.name }, a.name, a.owner || a.mode ? h('small', { class: 'nd-sub' }, ' ' + [a.owner, a.mode === 'nights' ? 'nights only' + (a.keeps ? `, keeps ${a.keeps}%` : '') : a.mode === 'handed' ? 'handed over' : ''].filter(Boolean).join(' · ')) : null), h('span', { class: 'nd-sub' }, a.kind === 'token' ? '1-year token' : 'sign-in'),
        h('span', { title: a.five_hour == null ? '–' : a.five_hour + '%' }, ndBar(a.five_hour)), h('span', { title: a.seven_day == null ? '–' : a.seven_day + '%' }, ndBar(a.seven_day))]).flat());
  }
  function nodesSummary(V) {
    // one line per computer, for the Computers panel and the phone
    if (!V || !(V.nodes || []).length) return [];
    const here = V.here || {};
    return [{ name: 'this PC', state: 'hub', line: `hub · ${here.running || 0} running` + (here.health && here.health.mem_pct != null ? ` · memory ${here.health.mem_pct}%` : '') },
      ...V.nodes.map(n => ({ name: n.name, state: n.state, line: n.state === 'offline' ? `offline since ${clock(n.last_seen)}` + (n.tasks.length ? ` · ${n.tasks.length} waiting` : '')
        : `${n.running} running` + (n.health && n.health.mem_pct != null ? ` · memory ${n.health.mem_pct}%` : '') + (n.last_seen ? ` · seen ${ago(n.last_seen) + ' ago'}` : '') }))];
  }
  let ndDlg = null;
  async function openNodes(after) {
    ndCss();
    if (!ndDlg) {
      ndDlg = h('dialog', { class: 'nd-page', id: 'nd-page', 'aria-label': 'Computers' }); document.body.append(ndDlg);
      ndDlg.addEventListener('close', () => { if (location.hash === '#nodes') history.replaceState(null, '', location.pathname + location.search); });
    }
    let S; try { S = await (await fetch('/api/state', { cache: 'no-store' })).json(); } catch (e) { toast('Could not reach the PC', true); return; }
    const V = S.nodes || { nodes: [], codes: [] };
    const again = async () => { if (after) await after(); openNodes(after); };
    const run = async (body, msg) => { let j; try { j = await post('/api/nodes', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      if (!body.quiet) toast(j.out || j.error || msg, !j.ok); if (j.ok && body.action !== 'add') again(); return j; };
    const here = V.here || { name: 'this PC', health: {}, running: (S.tasks || []).filter(t => t.status === 'running' || t.status === 'planning').length };
    const hereCard = h('div', { class: 'nd-card', 'data-node': 'here' },
      h('div', { class: 'nd-top' }, h('b', {}, 'this PC'), h('span', { class: 'nd-st ok' }, 'hub'),
        h('span', { class: 'nd-sub' }, [here.os, here.version, here.health && here.health.mem_pct != null ? `memory ${here.health.mem_pct}% of ${here.health.mem_gb} GB` : null, `${here.running || 0} running`].filter(Boolean).join(' · '))),
      h('div', { class: 'nd-sub' }, 'Workspaces: ' + ((here.workspaces || (S.workspaces || []).map(w => w.name)).join(', ') || 'none')),
      ndAccounts((S.accounts || []).map(a => ({ name: a.name, kind: a.credential && a.credential.kind === 'token' ? 'token' : 'sign-in', owner: a.godfather ? 'yours' : a.owner, mode: a.mode, keeps: a.keeps, five_hour: a.usage && a.usage.five_hour, seven_day: a.usage && a.usage.seven_day }))));
    const cards = (V.nodes || []).map(n => h('div', { class: 'nd-card ' + n.state, 'data-node': n.name },
      h('div', { class: 'nd-top' }, h('b', {}, n.name), h('span', { class: 'nd-st ' + n.state }, ND_STATE[n.state] || n.state),
        h('span', { class: 'nd-sub' }, [n.os, n.version, n.health && n.health.mem_pct != null ? `memory ${n.health.mem_pct}% of ${n.health.mem_gb} GB` : null,
          `${n.running} of ${n.slots} running`, n.last_seen ? `seen ${ago(n.last_seen) + ' ago'}` : 'not seen yet'].filter(Boolean).join(' · '))),
      h('div', { class: 'nd-sub' }, 'Workspaces: ' + ((n.workspaces || []).join(', ') || 'none yet (q node ws add on it)')),
      ndAccounts(n.accounts),
      (n.tasks || []).length ? h('div', { class: 'nd-tasks' }, n.tasks.map(t => h('div', {}, `P${t.prio} #${t.id} ${t.title} · ${t.status}${t.account ? ' · ' + t.account : ''} `,
        (n.state === 'offline' || n.state === 'quiet') && t.status !== 'parked' ? h('button', { type: 'button', onclick: () => run({ action: 'move', id: t.id }) }, 'Move here') : null))) : null,
      h('div', { class: 'nd-btns' },
        h('button', { type: 'button', onclick: () => run({ action: n.paused ? 'resume' : 'pause', name: n.name }) }, n.paused ? 'Resume' : 'Pause'),
        h('button', { type: 'button', class: 'danger', onclick: () => {
          if (window.confirm(`Revoke ${n.name}?\n\nIts key stops working now. Its running tasks are stopped there and go back to Up next, to run on this PC.\nIts accounts' tokens stay on ${n.name}: their owners revoke them.\nAlso remove ${n.name} from your tailnet in Tailscale's admin console.`)) run({ action: 'revoke', name: n.name }); } }, 'Revoke…'))));
    // + Computer
    const nm = h('input', { type: 'text', 'aria-label': 'Name', placeholder: 'mac-mini', style: 'font:inherit;border:1px solid var(--line);border-radius:8px;padding:5px 9px;background:var(--panel,var(--bg));color:var(--ink)' });
    const out = h('div', { 'aria-live': 'polite' });
    const go = h('button', { type: 'button', class: 'primary' }, 'Make a join code');
    go.addEventListener('click', async () => {
      const name = nm.value.trim().toLowerCase(); if (!name) { nm.focus(); return; }
      const j = await run({ action: 'add', name, quiet: true });
      if (!j.ok) { toast(j.error || 'No code', true); return; }
      const hub = j.hub_url || 'https://<this pc>.<your tailnet>.ts.net';
      const cmds = `./setup.sh --node\nq node join ${hub} ${j.code} --name ${j.name}`;
      out.replaceChildren(h('div', { class: 'nd-sub' }, `Join code for ${j.name} · works once · 15 min`), h('div', { class: 'nd-code', 'data-code': j.code }, j.code),
        h('div', { class: 'nd-sub' }, `On ${j.name}: open Tailscale and sign in as you. Then:`), h('pre', { class: 'nd-cmd' }, cmds),
        h('div', { class: 'nd-btns' }, h('button', { type: 'button', onclick: () => { try { navigator.clipboard.writeText(cmds); toast('Copied'); } catch (e) { /* none */ } } }, 'Copy the commands'),
          h('button', { type: 'button', onclick: () => run({ action: 'cancel', name: j.name }).then(() => out.replaceChildren()) }, 'Cancel')),
        h('div', { class: 'nd-sub' }, `Waiting for ${j.name}… its card shows up here when it says hello.`));
    });
    const add = h('section', { 'aria-label': 'Add a computer', class: 'nd-card' }, h('b', {}, '+ Computer'),
      h('div', { class: 'nd-sub' }, 'Another computer of yours, on your tailnet, runs the tasks you pin to it (q add … --node NAME). Its accounts and their tokens stay on it.'),
      h('div', { class: 'nd-btns' }, nm, go), out,
      (V.codes || []).length ? h('div', { class: 'nd-sub' }, 'Codes waiting: ' + V.codes.map(c => `${c.name} (${Math.max(0, Math.round((c.expires_at * 1000 - Date.now()) / 60000))} min)`).join(', ')) : null);
    const n = (V.nodes || []).length;
    ndDlg.replaceChildren(h('div', { class: 'hd' }, h('b', {}, `Computers · ${n + 1} · ${(V.nodes || []).reduce((k, x) => k + x.running, 0) + (here.running || 0)} running`),
      h('button', { type: 'button', onclick: () => ndDlg.close() }, 'Close')),
      h('div', { class: 'bd' }, hereCard, cards, add));
    if (!ndDlg.open) ndDlg.showModal();
  }
  const ndFromHash = () => { if (location.hash === '#nodes') openNodes(); };
  addEventListener('load', ndFromHash); addEventListener('hashchange', ndFromHash);

  // ── the Schedules page (#43) ─────────────────────────────────────────────────────────────────────
  // Everything periodic or timed in one list (opq.timed): the schedules, the tasks' wake-ups, the Slack watcher. Each
  // schedule: Pause / Resume, Run now, Delete; a wake-up: Forget. New schedule: what, how it runs, when, when it tells
  // you, until. Or just say it to Varys.
  const SCHEDS_CSS = `
dialog.sch-page { border: 1px solid var(--line); border-radius: 14px; background: var(--panel, var(--bg)); color: var(--ink); width: min(980px, calc(100vw - 24px));
  max-height: calc(100vh - 40px); padding: 0; }
dialog.sch-page::backdrop { background: rgba(0,0,0,.4); }
.sch-page .hd { position: sticky; top: 0; background: var(--panel, var(--bg)); padding: 12px 16px; border-bottom: 1px solid var(--line); display: flex;
  justify-content: space-between; align-items: center; gap: 10px; z-index: 1; }
.sch-page .bd { padding: 10px 16px 16px; display: flex; flex-direction: column; gap: 14px; }
.sch-tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.sch-tbl th, .sch-tbl td { text-align: left; padding: 7px 6px; border-top: 1px solid var(--line); vertical-align: top; }
.sch-tbl th { color: var(--muted); font-weight: 500; border-top: 0; white-space: nowrap; }
.sch-tbl .w b { font-weight: 600; } .sch-tbl .sub { font-size: 12px; color: var(--muted); }
.sch-st { font-size: 11px; border-radius: 999px; padding: 0 7px; white-space: nowrap; border: 1px solid var(--line); color: var(--muted); }
.sch-st.on { color: var(--ok); border-color: var(--ok); } .sch-st.once { color: var(--accent, var(--ink)); border-color: var(--accent, var(--ink)); }
.sch-tbl .acts { display: flex; gap: 5px; flex-wrap: wrap; justify-content: flex-end; }
.sch-tbl .acts button { font-size: 12px; padding: 2px 8px; }
.sch-form { display: grid; grid-template-columns: 90px minmax(0, 1fr); gap: 9px 12px; align-items: center; font-size: 13px; }
.sch-form .k { color: var(--muted); }
.sch-form input[type=text], .sch-form select { font: inherit; border: 1px solid var(--line); border-radius: 8px; padding: 5px 9px; background: var(--panel, var(--bg)); color: var(--ink); width: 100%; min-width: 0; }
.sch-err { color: var(--bad); font-size: 12px; }
@media (max-width: 640px) {
  .sch-tbl thead { display: none; } .sch-tbl tr { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 2px 8px; padding: 8px 0; border-top: 1px solid var(--line); }
  .sch-tbl td { border: 0; padding: 0; } .sch-tbl td.wh, .sch-tbl td.tl, .sch-tbl td.nx, .sch-tbl td.acts-cell { grid-column: 2; }
  .sch-tbl .acts { justify-content: flex-start; } .sch-form { grid-template-columns: minmax(0, 1fr); }
}`;
  let schDlg = null;
  function openSchedules(S, after) {
    if (!document.getElementById('gf-sch-css')) document.head.prepend(h('style', { id: 'gf-sch-css' }, SCHEDS_CSS));
    wsCss();
    if (!schDlg) {
      schDlg = h('dialog', { class: 'sch-page', id: 'sch-page', 'aria-label': 'Schedules' }); document.body.append(schDlg);
      schDlg.addEventListener('close', () => { if (location.hash === '#schedules') history.replaceState(null, '', location.pathname + location.search); });
    }
    const again = async () => { if (after) await after(); const r = await fetch('/api/state', { cache: 'no-store' }); openSchedules(await r.json(), after); };
    const run = async (body) => { let j; try { j = await post('/api/sched', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      toast(j.out || j.error || 'Done', !j.ok); if (j.ok) again(); return j; };
    const monRun = async (body) => { let j; try { j = await post('/api/mon', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      toast(j.out || j.error || 'Done', !j.ok); if (j.ok) again(); return j; };
    const rows = S.timed || [];
    const tellWords = { change: "when something's new", always: 'every time', never: 'never, just logged' };
    const tb = h('tbody', {}, rows.map(r => {
      const once = r.until_kind === 'once';
      const st = r.status === 'on' ? (once ? 'once' : 'on') : r.status;
      const until = r.until_kind === 'date' && r.until_at ? 'until ' + whenTxt(r.until_at) : r.until_kind === 'task' && r.task ? `until #${r.task} ends` : '';
      const acts = r.source === 'schedule' ? [
        r.status === 'on' ? h('button', { type: 'button', onclick: () => run({ action: 'pause', id: r.id }) }, 'Pause') : h('button', { type: 'button', onclick: () => run({ action: 'resume', id: r.id }) }, 'Resume'),
        h('button', { type: 'button', onclick: () => run({ action: 'run', id: r.id }) }, 'Run now'),
        h('button', { type: 'button', class: 'danger', onclick: () => { if (window.confirm(`Delete "${r.what}"?`)) run({ action: 'rm', id: r.id }); } }, 'Delete')]
        : r.source === 'wake' ? [h('button', { type: 'button', onclick: async () => { if (await act('unwake', r.task)) again(); } }, 'Forget')]
        : r.source === 'monitor' ? [  // #125: a monitor runs on the same timer; it lives on Home
          r.status === 'on' ? h('button', { type: 'button', onclick: () => monRun({ action: 'pause', id: r.id }) }, 'Pause')
            : r.status === 'paused' ? h('button', { type: 'button', onclick: () => monRun({ action: 'resume', id: r.id }) }, 'Resume') : null,
          h('button', { type: 'button', onclick: () => { schDlg.close(); location.hash = '#home'; } }, 'On Home')] : [];
      return h('tr', { 'data-src': r.source, 'data-id': r.id || '' },
        h('td', {}, h('span', { class: 'sch-st ' + st }, st)),
        h('td', { class: 'w' }, h('b', {}, r.what), h('div', { class: 'sub' }, [r.kind_words, until, r.task && r.source === 'schedule' ? '#' + r.task : null].filter(Boolean).join(' · '))),
        h('td', { class: 'wh' }, r.when),
        h('td', { class: 'tl' }, r.source === 'service' ? '' : r.kind === 'reminder' ? 'at the time' : r.source === 'monitor' ? r.tell_words : tellWords[r.tell] || ''),
        h('td', { class: 'nx' }, r.next_at && r.status === 'on' ? whenTxt(r.next_at) : '—', r.last_result ? h('div', { class: 'sub' }, r.last_result) : null),
        h('td', { class: 'acts-cell' }, h('div', { class: 'acts' }, acts)));
    }));
    // a new one
    const f = { what: h('input', { type: 'text', 'aria-label': 'What', placeholder: 'Check Slack for a reply from the design lead' }),
      do: h('input', { type: 'text', 'aria-label': 'Action', placeholder: 'Design Lead|the mockups' }),
      when: h('input', { type: 'text', 'aria-label': 'When', value: 'every 10m', placeholder: 'every 10m · daily 10:07 · weekdays 09:00 · at 17:00 · in 2h' }),
      until: h('input', { type: 'text', 'aria-label': 'Until', placeholder: 'a date (2026-11-13), once, or empty for always' }),
      task: h('select', { 'aria-label': 'For task' }, h('option', { value: '' }, 'none'),
        (S.tasks || []).filter(t => !['done', 'dropped'].includes(t.status)).map(t => h('option', { value: t.id }, `#${t.id} ${t.title.slice(0, 60)}`))) };
    const val = { kind: 'slack', tell: 'change' };
    const HINT = { slack: 'who|about what (e.g. Design Lead|the mockups)', check: 'the question a small model answers in one line', ask: 'what Varys should ask or do',
      command: 'a command (the gate refuses what only you decide)', reminder: 'what to remind you of' };
    const seg = (key, opts) => h('span', { class: 'ws-seg', role: 'radiogroup', 'data-k': key }, opts.map(([v, label]) => h('button', { type: 'button', role: 'radio',
      'aria-checked': String(val[key] === v), onclick: (e) => { val[key] = v; e.target.parentNode.querySelectorAll('button').forEach(b => b.setAttribute('aria-checked', String(b === e.target)));
        if (key === 'kind') f.do.placeholder = HINT[v]; } }, label)));
    const err = h('div', { class: 'sch-err', role: 'alert' });
    const save = h('button', { type: 'button', class: 'primary' }, 'Save schedule');
    save.addEventListener('click', async () => {
      err.textContent = '';
      const body = { action: 'add', what: f.what.value.trim(), kind: val.kind, do: f.do.value.trim(), when: f.when.value.trim(), tell: val.tell,
        until: f.until.value.trim() || (f.task.value && val.kind !== 'reminder' ? 'task' : ''), task: f.task.value };
      let j; try { j = await post('/api/sched', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
      if (!j.ok) { err.textContent = j.error || 'Not saved'; return; }
      toast(j.out || 'Saved'); again();
    });
    const form = h('section', { 'aria-label': 'New schedule' }, h('h4', { style: 'margin:0 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)' }, 'New schedule'),
      h('div', { class: 'sch-form' },
        h('span', { class: 'k' }, 'What'), f.what,
        h('span', { class: 'k' }, 'How'), seg('kind', [['slack', 'Slack watch'], ['check', 'Cheap check'], ['ask', 'Ask Varys'], ['command', 'Command'], ['reminder', 'Reminder']]),
        h('span', { class: 'k' }, 'Action'), f.do,
        h('span', { class: 'k' }, 'When'), f.when,
        h('span', { class: 'k' }, 'Tell me'), seg('tell', [['change', 'Only when something changes'], ['always', 'Every time'], ['never', 'Never, just log it']]),
        h('span', { class: 'k' }, 'Until'), f.until,
        h('span', { class: 'k' }, 'For task'), f.task,
        h('span'), h('div', {}, err, h('div', { class: 'btns', style: 'margin:4px 0 0' }, save,
          h('span', { style: 'font-size:12px;color:var(--muted);align-self:center' }, 'Or say it to Varys: "check Slack for Sam every 10 min until Friday".')))));
    f.do.placeholder = HINT.slack;
    schDlg.replaceChildren(h('div', { class: 'hd' }, h('b', {}, `Schedules · ${rows.filter(r => r.source === 'schedule').length}`), h('button', { type: 'button', onclick: () => schDlg.close() }, 'Close')),
      h('div', { class: 'bd' }, h('div', { style: 'overflow-x:auto' }, h('table', { class: 'sch-tbl' },
        h('thead', {}, h('tr', {}, h('th', {}, ''), h('th', {}, 'What'), h('th', {}, 'When'), h('th', {}, 'Tells you'), h('th', {}, 'Next · last'), h('th', {}, ''))), tb)),
        h('div', { style: 'font-size:12px;color:var(--muted)' }, 'A schedule that fails three times in a row pauses itself and tells you.'), form));
    if (!schDlg.open) schDlg.showModal();
  }
  const schFromHash = () => { if (location.hash === '#schedules') fetch('/api/state', { cache: 'no-store' }).then(r => r.json()).then(S => openSchedules(S)).catch(() => {}); };
  addEventListener('load', schFromHash); addEventListener('hashchange', schFromHash);

  // ── Schedule (#137), both views: the rules, then the order work starts in, from the dispatcher's own pickup()
  // (/api/schedule). Its code (/schedule.js, godfather-schedule.js) loads the first time it opens; /#schedule opens it.
  let schJs = null, schOpts = {};
  function loadScheduleJs() {
    if (window.GF && window.GF.scheduleView) return Promise.resolve();
    return schJs || (schJs = new Promise((resolve, reject) => {
      const sc = document.createElement('script');
      sc.src = '/schedule.js';
      sc.onload = resolve;
      sc.onerror = () => { schJs = null; reject(new Error('could not load the Schedule')); };
      document.head.append(sc);
    }));
  }
  async function openSchedule(opts) {
    try { await loadScheduleJs(); } catch (e) { toast(e.message, true); return; }
    return window.GF.scheduleView.open({ ...schOpts, ...(opts || {}) });
  }
  const scheduleOpen = () => !!document.querySelector('#gf-schedule[open]');
  // mountSchedule(button, { open(taskId), after() }): the tool bar's Schedule button; open() shows a task's window,
  // after() redraws the page behind it once something changed
  function mountSchedule(btn, opts = {}) {
    schOpts = opts;
    if (btn) btn.addEventListener('click', () => openSchedule());
    const fromHash = () => { if (location.hash === '#schedule' && !scheduleOpen()) openSchedule(); };
    fromHash(); addEventListener('hashchange', fromHash);
  }

  // ── People (#69), both views: people, projects and the operator's decisions from the knowledge base; its code
  // (/kb.js, godfather-kb.js) loads the first time it opens. /#people opens it, /#people/<slug> at a page.
  let kbJs = null, kbOpts = {};
  function loadKbJs() {
    if (window.GF && window.GF.kbView) return Promise.resolve();
    return kbJs || (kbJs = new Promise((resolve, reject) => {
      const sc = document.createElement('script');
      sc.src = '/kb.js';
      sc.onload = resolve;
      sc.onerror = () => { kbJs = null; reject(new Error('could not load People')); };
      document.head.append(sc);
    }));
  }
  async function openPeople(slug, tab) {
    try { await loadKbJs(); } catch (e) { toast(e.message, true); return; }
    return window.GF.kbView.open(slug || null, { tab, ...kbOpts });
  }
  const peopleOpen = () => !!document.querySelector('#kb-page[open]');
  const KB_HASH = /^#(people|project|decision)(?:\/(.+))?$/;
  // mountPeople(button, { open(taskId) }): the header's People button; open() shows a task's window from a page's task chips
  function mountPeople(btn, opts = {}) {
    kbOpts = opts;
    if (btn) btn.addEventListener('click', () => openPeople(null));
    const fromHash = () => { const m = KB_HASH.exec(location.hash); if (m && !peopleOpen()) openPeople(m[2] ? decodeURIComponent(m[2]) : null); };
    fromHash(); addEventListener('hashchange', fromHash);
  }

  // ── Lists (#276), both views: the running lists Varys keeps for the operator, off the board; its code (/lists.js,
  // godfather-lists.js) loads the first time it opens, with its own styles. /#lists opens it, /#lists/<slug> at a list.
  let listsJs = null, listsOpts = {};
  function loadListsJs() {
    if (window.GF && window.GF.listsView) return Promise.resolve();
    return listsJs || (listsJs = new Promise((resolve, reject) => {
      const sc = document.createElement('script');
      sc.src = '/lists.js';
      sc.onload = resolve;
      sc.onerror = () => { listsJs = null; reject(new Error('could not load Lists')); };
      document.head.append(sc);
    }));
  }
  async function openLists(slug, o) {
    try { await loadListsJs(); } catch (e) { toast(e.message, true); return; }
    return window.GF.listsView.open(slug || null, { ...listsOpts, ...(o || {}) });
  }
  const listsOpen = () => !!document.querySelector('#lists-page[open]');
  const LISTS_HASH = /^#lists(?:\/(.+))?$/;
  // mountLists(button, { open(taskId), after() }): the header's Lists button; open() shows a task's window from an item's
  // task chip, after() reloads the page behind it once something changed
  function mountLists(btn, opts = {}) {
    listsOpts = opts;
    if (!document.getElementById('gf-lists-n-css')) document.head.append(h('style', { id: 'gf-lists-n-css' },
      '.lists-n:empty { display: none; } .stats-btn .lists-n:not(:empty), .lists-n:not(:empty) { margin-left: 6px; font: 650 11px/1 system-ui, sans-serif; '
      + 'border-radius: 999px; padding: 3px 6px; background: var(--you, #f0531a); color: var(--you-ink, #fff); }'));
    if (btn) btn.addEventListener('click', () => openLists(null));
    // a link to another list while the page is open moves it there
    const fromHash = () => { const m = LISTS_HASH.exec(location.hash); if (m && (!listsOpen() || m[1])) openLists(m[1] ? decodeURIComponent(m[1]) : null); };
    fromHash(); addEventListener('hashchange', fromHash);
  }
  // the badge: how many list items wait on the operator (S.lists.you); hidden at 0
  function listsBadge(el, S) {
    if (!el) return;
    const l = (S && S.lists) || {}, n = +l.you || 0;
    el.textContent = n ? String(n) : '';
    const btn = el.closest('button');
    if (btn) btn.title = 'Lists: running checklists Varys keeps for you, off the board' + (n ? ` · ${n} wait${n === 1 ? 's' : ''} on you` : '')
      + (l.open ? ` · ${l.open} open` : '');
  }

  // ── Pins (#390), both views and the phone: the links the operator opens often. The page (/pins.js, godfather-pins.js) loads
  // the first time it opens, with its own styles; the star and the open counter live here, as every page needs them.
  // /#pins opens it. A star (GF.pinStar) toggles a pin; every link opened from the dashboard is counted (what he opens most is
  // offered on the Pins page to pin: nothing is pinned for him).
  let pinsJs = null, pinsOpts = {};
  const pinned = new Map(), pinListeners = new Set();  // url → pin id; who to tell when the pins change
  let pinsRead = null;
  function loadPinsJs() {
    if (window.GF && window.GF.pinsView) return Promise.resolve();
    return pinsJs || (pinsJs = new Promise((resolve, reject) => {
      const sc = document.createElement('script');
      sc.src = '/pins.js';
      sc.onload = resolve;
      sc.onerror = () => { pinsJs = null; reject(new Error('could not load Pins')); };
      document.head.append(sc);
    }));
  }
  async function openPins(o) {
    try { await loadPinsJs(); } catch (e) { toast(e.message, true); return; }
    return window.GF.pinsView.open({ ...pinsOpts, ...(o || {}) });
  }
  const pinsOpen = () => !!document.querySelector('#pins-page[open]');
  function pinsSet(list) {  // the pins as the server has them now: stars repaint, listeners (the page, Home's strip) redraw
    pinned.clear();
    for (const p of list || []) pinned.set(p.url, p.id);
    document.querySelectorAll('.pin-star').forEach(paintStar);
    pinListeners.forEach(f => { try { f(list || []); } catch (e) { /* one listener never stops the rest */ } });
  }
  function pinsLoad(force) {
    if (!pinsRead || force) pinsRead = fetch(pinsApi(), { cache: 'no-store' }).then(r => r.json()).then(j => { pinsSet(j.pins); return j; }).catch(() => { pinsRead = null; return null; });
    return pinsRead;
  }
  const pinsApi = () => (window.GF && window.GF.phone) ? '/api/m/pins' : '/api/pins';  // the phone's copy is kept for offline
  function paintStar(b) {
    const on = pinned.has(b.dataset.url);
    b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on));
    b.textContent = on ? '★' : '☆';
    b.title = on ? 'Pinned: click to unpin' : 'Pin this link (the Pins page, Home, the phone)';
    b.setAttribute('aria-label', (on ? 'Unpin ' : 'Pin ') + (b.dataset.title || 'this link'));
  }
  // pinStar(url, title): a ☆ / ★ button for a link: an address, "task:N" or a page's /pages/… path
  function pinStar(url, title) {
    pinCss();
    const b = h('button', { type: 'button', class: 'pin-star', 'data-url': url, 'data-title': title || '' });
    paintStar(b);
    b.addEventListener('click', async (e) => {
      e.preventDefault(); e.stopPropagation();
      const id = pinned.get(b.dataset.url);
      const j = id ? await post('/api/pins', { action: 'rm', id }) : await post('/api/pins', { action: 'add', url: b.dataset.url, title: b.dataset.title });
      toast(j.out || j.error || 'Not saved', !j.ok);
      if (j.ok) pinsSet(j.pins);
    });
    pinsLoad();
    return b;
  }
  const pinCss = () => { if (!document.getElementById('gf-pin-css')) document.head.append(h('style', { id: 'gf-pin-css' },
    '.pin-star { flex: none; width: 26px; height: 26px; padding: 0; border-radius: 8px; border: 1px solid transparent; background: transparent; color: var(--muted); '
    + 'font-size: 16px; line-height: 1; cursor: pointer; } .pin-star:hover { color: var(--ink); border-color: var(--line); } '
    + '.pin-star.on { color: var(--warn, #d9a400); } .pin-star:focus-visible { outline: 2px solid var(--accent, var(--ink)); outline-offset: 1px; }')); };
  // one open of a link, counted for the frequent list (fire and forget; the server ignores what a pin could not be)
  function pinNote(url, title) {
    try { fetch('/api/pins', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Varys-Token': TOKEN },
      body: JSON.stringify({ action: 'open', url, title: String(title || '').trim().slice(0, 80) }) }).catch(() => {}); } catch (e) { /* never in the way of the click */ }
  }
  // every link the operator opens from the dashboard counts: a web address in a new tab, or a page a task made here
  function countOpens() {
    if (window.__gfPinCount) return; window.__gfPinCount = true;
    const on = (ev) => {
      if (ev.button > 1) return;
      const a = ev.target && ev.target.closest && ev.target.closest('a[href]');
      if (!a || a.dataset.noCount != null) return;
      let u = '';
      try { const x = new URL(a.href, location.href); u = x.origin === location.origin ? (x.pathname.startsWith('/pages/') ? x.pathname : '') : x.href; } catch (e) { return; }
      if (u) pinNote(u, a.getAttribute('data-title') || a.textContent || a.title);
    };
    document.addEventListener('click', on, true); document.addEventListener('auxclick', on, true);
  }
  // mountPins(button, { open(taskId) }): the header's Pins button; /#pins opens the page
  function mountPins(btn, opts = {}) {
    pinsOpts = opts; countOpens(); pinsLoad();
    if (btn) btn.addEventListener('click', () => openPins());
    const fromHash = () => { if (/^#pins$/.test(location.hash) && !pinsOpen()) openPins(); };
    fromHash(); addEventListener('hashchange', fromHash);
  }
  const onPins = (f) => { pinListeners.add(f); return () => pinListeners.delete(f); };

  // ── Settings (#58), both views: one surface with every setting; its code (/settings.js, godfather-settings.js) loads the
  // first time it opens. /#settings opens it, /#settings-machine at a group, /#personalise at Appearance (the old link).
  let setJs = null;
  function loadSettingsJs() {
    if (window.GF && window.GF.settingsView) return Promise.resolve();
    return setJs || (setJs = new Promise((resolve, reject) => {
      const sc = document.createElement('script');
      sc.src = '/settings.js';
      sc.onload = resolve;
      sc.onerror = () => { setJs = null; reject(new Error('could not load Settings')); };
      document.head.append(sc);
    }));
  }
  // openSettings(S, { at: group id, after() }): S is the page's state (read afresh when absent); after() reloads the page
  async function openSettings(S, opts = {}) {
    try {
      await loadSettingsJs();
      if (!S) { S = await (await fetch('/api/state', { cache: 'no-store' })).json(); if (S.error) throw new Error(S.error); }
    } catch (e) { toast(e.message || 'Could not open Settings', true); return; }
    return window.GF.settingsView.open(S, opts);
  }
  const settingsOpen = () => !!document.querySelector('#settings-page[open]');
  const SET_HASH = /^#(?:settings(?:-([a-z]+))?|(personalise))$/;
  // mountSettings(button, { state(), after() }): the page's gear; state() gives the page's last state
  function mountSettings(btn, opts = {}) {
    const go = (at) => openSettings(opts.state ? opts.state() : null, { at, after: opts.after });
    btn.addEventListener('click', () => go(null));
    const fromHash = () => { const m = SET_HASH.exec(location.hash); if (m && !settingsOpen()) go(m[2] ? 'appearance' : m[1] || null); };
    fromHash(); addEventListener('hashchange', fromHash);
  }

  // ── the desktop app (#51) ────────────────────────────────────────────────────────────────────
  // Opened by the app (the launcher icon, the installed app, the phone's icon: /?open=1), the page asks once for
  // whatever is down to start (POST /api/wake; never by polling), drops ?open=1 so a reload doesn't ask again, and
  // shows a line under the header: starting (its steps), online for 5 s, paused + Resume, didn't start + why, shut
  // down + Start, and once, that closing the window stops nothing. The ⋯ menu: pause, shut down, the App card.
  const APP_CSS = `
.app-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 9px 12px; margin: 0 0 10px; border: 1px solid var(--line);
  border-radius: 10px; background: var(--panel); font-size: 13.5px; line-height: 1.45; }
.app-line .msg { flex: 1 1 240px; min-width: 0; overflow-wrap: anywhere; }
.app-line .msg b { font-weight: 600; }
.app-line.start { background: color-mix(in srgb, var(--accent) 8%, var(--panel)); }
.app-line.ok { background: color-mix(in srgb, var(--ok) 9%, var(--panel)); }
.app-line.warn { background: color-mix(in srgb, var(--warn) 10%, var(--panel)); }
.app-line.bad { background: color-mix(in srgb, var(--bad) 9%, var(--panel)); }
.app-line .ad { flex: none; width: 9px; height: 9px; border-radius: 50%; background: var(--muted); }
.app-line.ok .ad { background: var(--ok); } .app-line.warn .ad { background: var(--warn); } .app-line.bad .ad { background: var(--bad); }
.app-line button { flex: none; font: inherit; font-size: 13px; padding: 5px 12px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); cursor: pointer; }
.app-line button.primary { background: var(--accent); color: var(--accent-ink, #fff); border-color: var(--accent); }
.app-steps { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 4px; }
.app-step { font-size: 12px; padding: 1px 9px; border-radius: 999px; background: var(--panel); border: 1px solid var(--line); white-space: nowrap; color: var(--accent); }
.app-step.done { color: var(--ok); }
.app-spin { flex: none; width: 15px; height: 15px; border-radius: 50%; border: 2px solid var(--line); border-top-color: var(--accent); }
@media (prefers-reduced-motion: no-preference) { .app-spin { animation: app-sp 1s linear infinite; } @keyframes app-sp { to { transform: rotate(360deg); } } }
.app-menu { position: absolute; z-index: 30; min-width: 220px; padding: 5px; border: 1px solid var(--line); border-radius: 10px; background: var(--panel);
  box-shadow: 0 10px 34px rgba(0,0,0,.2); display: flex; flex-direction: column; }
.app-menu[hidden], .app-workers[hidden] { display: none; }
.app-menu button { text-align: left; font: inherit; font-size: 13.5px; padding: 7px 10px; border: 0; border-radius: 7px; background: none; color: var(--ink); cursor: pointer; }
.app-menu button:hover, .app-menu button:focus-visible { background: color-mix(in srgb, var(--accent) 10%, transparent); outline: none; }
.app-menu hr { border: 0; border-top: 1px solid var(--line); margin: 4px 2px; }
dialog.app-dlg { width: min(460px, calc(100vw - 32px)); padding: 0; border: 1px solid var(--line); border-radius: 14px; background: var(--panel); color: var(--ink);
  box-shadow: 0 24px 80px rgba(0,0,0,.3); }
dialog.app-dlg::backdrop { background: rgba(10,12,16,.45); }
.app-dlg form { display: flex; flex-direction: column; gap: 10px; padding: 16px 18px; margin: 0; }
.app-dlg h3 { margin: 0; font-size: 16px; }
.app-choice { display: flex; gap: 10px; align-items: flex-start; border: 1px solid var(--line); border-radius: 10px; padding: 9px 11px; cursor: pointer; }
.app-choice:has(input:checked) { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 7%, var(--panel)); }
.app-choice input { margin-top: 3px; }
.app-choice small, .app-note { display: block; color: var(--muted); font-size: 12.5px; line-height: 1.4; }
.app-workers { border-top: 1px solid var(--line); padding-top: 8px; font-size: 13px; display: flex; flex-direction: column; gap: 4px; }
.app-acts { display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
.app-acts button { font: inherit; font-size: 13.5px; padding: 6px 14px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); cursor: pointer; }
.app-acts button.primary { background: var(--accent); color: var(--accent-ink, #fff); border-color: var(--accent); }
.app-acts button.danger { background: var(--bad); color: #fff; border-color: var(--bad); }
.app-tog { display: flex; gap: 10px; align-items: flex-start; }
.app-tog input { margin-top: 3px; }
`;
  const appCss = () => { if (!document.getElementById('gf-app-css')) document.head.append(h('style', { id: 'gf-app-css' }, APP_CSS)); };
  const APP = { opened: false, openedAt: 0 };
  async function wake() {
    let last = 0;
    try { last = Number(sessionStorage.getItem('gf-wake-at')) || 0; } catch (e) { /* no storage */ }
    if (Date.now() - last < 15000) return null;  // the launch and the page's own URL can both ask: once is enough
    try { sessionStorage.setItem('gf-wake-at', String(Date.now())); } catch (e) { /* no storage */ }
    try { return await post('/api/wake', {}); } catch (e) { return null; }
  }
  (function () {
    const u = new URL(location.href);
    if (u.searchParams.has('open')) {
      APP.opened = true; APP.openedAt = Date.now();
      u.searchParams.delete('open');
      history.replaceState(history.state, '', u.pathname + (u.searchParams.toString() ? '?' + u.searchParams : '') + u.hash);
      wake();
    }
    // the installed app, launched again while its window is open: the window is focused, and asks once more
    if ('launchQueue' in window) {
      window.launchQueue.setConsumer((params) => {
        if (params && params.targetURL && /[?&]open=1/.test(params.targetURL)) { APP.opened = true; APP.openedAt = Date.now(); wake(); }
      });
    }
  })();
  const inApp = () => APP.opened || matchMedia('(display-mode: standalone)').matches;
  const hm2 = (ts) => ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
  const byWho = (by) => !by ? '' : /^operator/.test(by) ? 'you did' : /godfather/i.test(by) ? 'Varys did, as you asked' : `${by} did`;
  let appPrev = null, onlineUntil = 0, onlineTimer = null;
  // renderAppLine(host, health, {after}): the line under the header. `after` reloads the page's state.
  function renderAppLine(host, hl, opts) {
    appCss();
    opts = opts || {};
    if (!host) return;
    const out = [];
    const btn = (label, cls, fn) => h('button', { type: 'button', class: cls || '', onclick: fn }, label);
    const again = async (fn) => { const j = await fn(); if (j && j.ok === false) toast(j.error || 'That didn\'t work', true); opts.after && opts.after(); };
    if (hl && hl.state) {
      const st = hl.state;
      if (st === 'online' && (appPrev === 'starting' || appPrev === 'failed' || (appPrev === null && APP.opened && Date.now() - APP.openedAt < 20000))) {
        onlineUntil = Date.now() + 5000;
        clearTimeout(onlineTimer); onlineTimer = setTimeout(() => renderAppLine(host, hl, opts), 5100);
      }
      appPrev = st;
      if (st === 'starting') {
        out.push(h('div', { class: 'app-line start', role: 'status', id: 'app-line' }, h('span', { class: 'app-spin', 'aria-hidden': 'true' }),
          h('div', { class: 'msg' }, h('b', {}, 'Starting Varys…'),
            h('div', { class: 'app-steps' }, (hl.steps || []).filter(x => !x.na).map(x => h('span', { class: 'app-step' + (x.ok ? ' done' : '') },
              (x.ok ? '✓ ' : '◌ ') + x.label + (!x.ok && x.note ? ' · ' + x.note : '')))))));
      } else if (st === 'failed') {
        out.push(h('div', { class: 'app-line bad', role: 'status', id: 'app-line' }, h('span', { class: 'ad' }),
          h('div', { class: 'msg' }, h('b', {}, 'Varys didn\'t start. '), hl.reason || ''),
          btn('Try again', '', () => again(async () => { try { sessionStorage.removeItem('gf-wake-at'); } catch (e) { /* */ } return wake(); }))));
      } else if (st === 'shutdown') {
        const sd = hl.shutdown || {};
        out.push(h('div', { class: 'app-line', role: 'status', id: 'app-line' }, h('span', { class: 'ad' }),
          h('div', { class: 'msg' }, h('b', {}, 'Varys is shut down'), ` (${[byWho(sd.by), sd.at ? 'at ' + hm2(sd.at) : ''].filter(Boolean).join(', ')}). `
            + 'The queue starts nothing until you start it.'),
          btn('Start Varys', 'primary', () => again(() => post('/api/system', { action: 'start' })))));
      } else if (st === 'down') {
        out.push(h('div', { class: 'app-line bad', role: 'status', id: 'app-line' }, h('span', { class: 'ad' }),
          h('div', { class: 'msg' }, h('b', {}, 'Varys isn\'t running. '), 'The timer starts it again within 10 minutes.'),
          btn('Start now', '', () => again(async () => { try { sessionStorage.removeItem('gf-wake-at'); } catch (e) { /* */ } return wake(); }))));
      } else if (st === 'online' && Date.now() < onlineUntil) {
        out.push(h('div', { class: 'app-line ok', role: 'status', id: 'app-line' }, h('span', { class: 'ad' }),
          h('div', { class: 'msg' }, h('b', {}, 'Online. '), `Varys is up on ${(hl.godfather && hl.godfather.account) || hl.account}.`)));
      } else if (st === 'online' && hl.paused) {
        out.push(h('div', { class: 'app-line warn', role: 'status', id: 'app-line' }, h('span', { class: 'ad' }),
          h('div', { class: 'msg' }, h('b', {}, 'Online, queue paused'), hl.paused_at ? ` since ${hm2(hl.paused_at)}` : '', '. Nothing new starts; running work finishes.'),
          btn('Resume', 'primary', () => again(() => post('/api/system', { action: 'resume' })))));
      }
    }
    let hinted = true;
    try { hinted = localStorage.getItem('gf-close-hint') === '1'; } catch (e) { /* no storage: no hint */ }
    if (!hinted && inApp()) {
      out.push(h('div', { class: 'app-line', id: 'app-hint' }, h('span', { class: 'ad' }),
        h('div', { class: 'msg' }, 'Closing this window doesn\'t stop Varys; it keeps working in the background. To stop it: ⋯ → Shut down.'),
        btn('Got it', '', () => { try { localStorage.setItem('gf-close-hint', '1'); } catch (e) { /* */ } renderAppLine(host, hl, opts); })));
    }
    host.replaceChildren(...out);
  }

  // The ⋯ menu: pause or resume the queue, shut down, the App card.
  function mountAppMenu(button, opts) {
    appCss();
    opts = opts || {};
    const menu = h('div', { class: 'app-menu', role: 'menu', hidden: true, id: 'app-menu' });
    document.body.append(menu);
    const close = () => { menu.hidden = true; button.setAttribute('aria-expanded', 'false'); };
    const item = (label, fn) => h('button', { type: 'button', role: 'menuitem', onclick: () => { close(); fn(); } }, label);
    function show() {
      const S = (opts.state && opts.state()) || {};
      const hl = S.health || {};
      menu.replaceChildren(
        hl.shutdown ? item('Start Varys', () => post('/api/system', { action: 'start' }).then(j => { toast(j.out || j.error || '', !j.ok); opts.after && opts.after(); }))
          : S.paused ? item('Resume the queue', () => post('/api/system', { action: 'resume' }).then(j => { toast(j.out || j.error || '', !j.ok); opts.after && opts.after(); }))
            : item('Pause the queue', () => post('/api/system', { action: 'pause' }).then(j => { toast(j.out || j.error || '', !j.ok); opts.after && opts.after(); })),
        hl.shutdown ? null : item('Shut down Varys…', () => openShutdown(S, opts.after)),
        h('hr'),
        item('App…', () => openAppCard()));
      const r = button.getBoundingClientRect();
      menu.hidden = false;
      menu.style.top = (r.bottom + scrollY + 6) + 'px';
      menu.style.left = Math.max(8, Math.min(r.right + scrollX - menu.offsetWidth, innerWidth - menu.offsetWidth - 8)) + 'px';
      button.setAttribute('aria-expanded', 'true');
      const first = menu.querySelector('button'); if (first) first.focus();
    }
    button.setAttribute('aria-haspopup', 'menu'); button.setAttribute('aria-expanded', 'false');
    button.addEventListener('click', (e) => { e.stopPropagation(); if (menu.hidden) show(); else close(); });
    document.addEventListener('click', (e) => { if (!menu.hidden && !menu.contains(e.target)) close(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !menu.hidden) { close(); button.focus(); } });
    return { show, close };
  }

  // Stop Varys? Pause the queue (today's "stop everything") or shut down; with sessions working, whether they finish.
  function openShutdown(S, after) {
    appCss();
    let dlg = document.getElementById('app-sd');
    if (!dlg) { dlg = h('dialog', { class: 'app-dlg', id: 'app-sd', 'aria-label': 'Stop Varys' }); document.body.append(dlg); }
    const live = (S.tasks || []).filter(t => t.status === 'running' || t.status === 'planning');
    const radio = (name, value, checked, title, note) => h('label', { class: 'app-choice' },
      h('input', { type: 'radio', name, value, checked }), h('span', {}, h('b', {}, title), note ? h('small', {}, note) : null));
    const go = h('button', { type: 'submit', class: 'danger', value: 'go' }, 'Shut down');
    const form = h('form', { method: 'dialog' },
      h('h3', {}, 'Stop Varys?'),
      radio('how', 'pause', false, 'Pause the queue', 'Nothing new starts. Varys stays up to talk to; running work finishes.'),
      radio('how', 'shutdown', true, 'Shut down', 'Pause, close the Varys session and stop the timer. Opening the app starts it all again. It stays down after a reboot.'),
      live.length ? h('div', { class: 'app-workers' }, h('span', {}, `${live.length} session${live.length > 1 ? 's are' : ' is'} working (${live.map(t => '#' + t.id).join(', ')}):`),
        h('label', {}, h('input', { type: 'radio', name: 'workers', value: 'finish', checked: true }), ' Let them finish'),
        h('label', {}, h('input', { type: 'radio', name: 'workers', value: 'stop' }), ' Stop them now (they resume where they were)')) : null,
      h('p', { class: 'app-note', style: 'margin:0' }, 'Closing the window alone stops nothing.'),
      h('div', { class: 'app-acts' }, h('button', { type: 'submit', value: 'cancel' }, 'Cancel'), go));
    form.addEventListener('change', () => {
      const how = form.querySelector('input[name=how]:checked').value;
      go.textContent = how === 'pause' ? 'Pause' : 'Shut down';
      go.className = how === 'pause' ? 'primary' : 'danger';
      const w = form.querySelector('.app-workers'); if (w) w.hidden = how === 'pause';
    });
    dlg.replaceChildren(form);
    dlg.onclose = async () => {
      if (dlg.returnValue !== 'go') return;
      const how = form.querySelector('input[name=how]:checked').value;
      const stop = !!form.querySelector('input[name=workers][value=stop]:checked');
      const j = await post('/api/system', how === 'pause' ? { action: 'pause' } : { action: 'shutdown', stop_workers: stop });
      toast(j.out || j.error || (j.ok ? 'Done' : 'That didn\'t work'), !j.ok);
      after && after();
    };
    dlg.returnValue = '';
    dlg.showModal();
  }

  // The App card: the icon in the launcher, the window at login, which browser the window uses.
  async function openAppCard() {
    appCss();
    let dlg = document.getElementById('app-card');
    if (!dlg) { dlg = h('dialog', { class: 'app-dlg', id: 'app-card', 'aria-label': 'App' }); document.body.append(dlg); }
    let a = {};
    try { a = await (await fetch('/api/app', { cache: 'no-store' })).json(); } catch (e) { toast('Could not read the app settings', true); return; }
    const mac = a.system === 'darwin';
    const tog = (key, on, title, note) => {
      const box = h('input', { type: 'checkbox', checked: on, id: 'app-' + key });
      box.addEventListener('change', async () => {
        box.disabled = true;
        const j = await post('/api/app', { [key]: box.checked });
        box.disabled = false;
        if (!j.ok) { box.checked = !box.checked; toast(j.error || 'Not saved', true); } else toast(j.out || 'Saved');
      });
      return h('label', { class: 'app-tog' }, box, h('span', {}, h('b', {}, title), h('small', { class: 'app-note' }, note)));
    };
    dlg.replaceChildren(h('form', { method: 'dialog' },
      h('h3', {}, 'App'),
      tog('icon', !!a.icon, mac ? 'Varys in Applications' : 'Varys in the app launcher', a.desktop_file || ''),
      tog('autostart', !!a.autostart, 'Open the window when I log in', 'Varys itself starts at boot either way.'),
      h('div', { class: 'app-tog' }, h('span', { style: 'width:13px' }), h('span', {}, h('b', {}, 'Window browser: ' + (a.browser ? a.browser.split('/').pop() : 'none found')),
        h('small', { class: 'app-note' }, a.browser ? `${a.browser}; its own profile in ${a.profile}`
          : 'The window opens as a tab in your default browser. A Chromium-family browser (Chromium, Chrome, Edge, Brave) gives it a window of its own.'))),
      h('div', { class: 'app-tog' }, h('span', { style: 'width:13px' }), h('span', {}, h('b', {}, 'A second click: ' + (a.raise ? 'brings the window forward' : 'opens a second window')),
        h('small', { class: 'app-note' }, a.raise ? `through ${a.raise}` : 'This desktop gives no way to bring a window forward.'))),
      h('div', { class: 'app-acts' }, h('button', { type: 'submit', class: 'primary' }, 'Done'))));
    dlg.showModal();
  }

  // ── outside links (#462) ────────────────────────────────────────────────────────────────────
  // On the desk the window is a Chromium app window, which is often not the browser the operator lives in. With
  // LINKS_EXTERNAL=default (the page is served with it: <meta gf-links>; a change in Settings arrives with the state) a link to
  // another site (any http(s) address that is not this dashboard) opens in the system's default browser, through
  // POST /api/open-external. The dashboard's own pages (/pages/…, /#task) stay in the window. The phone's page has no
  // <meta gf-links>, so nothing here acts there. If the PC says no, the link opens the way it always did.
  let lpSwallow = 0;  // when a long press last copied (copy on hover, below)
  const linksMeta = document.querySelector('meta[name=gf-links]');
  let linksMode = linksMeta && linksMeta.content === 'default' ? 'default' : 'window';
  const linksSetting = (v) => { if (linksMeta) linksMode = v === 'window' ? 'window' : 'default'; };
  function outsideUrl(href) {
    try {
      const u = new URL(href, location.href);
      return (u.protocol === 'http:' || u.protocol === 'https:') && u.origin !== location.origin ? u.href : '';
    } catch (e) { return ''; }
  }
  // true once the default browser has it; false when it was not sent (not an outside address, the setting is window) or failed
  async function openDefault(href) {
    const url = outsideUrl(href);
    if (!url || linksMode !== 'default') return false;
    try { return !!(await post('/api/open-external', { url })).ok; } catch (e) { return false; }
  }
  // window.open(href, '_blank', 'noopener') for a script's own links: outside ones go to the default browser first
  function openLink(href) {
    if (outsideUrl(href) && linksMode === 'default') {
      openDefault(href).then(ok => { if (!ok) window.open(href, '_blank', 'noopener'); });
      return;
    }
    window.open(href, '_blank', 'noopener');
  }
  function linkClicked(ev) {
    if (linksMode !== 'default' || ev.defaultPrevented) return;
    if (Date.now() - lpSwallow < 1500) return;  // a long press that copied (see below) is not a click on the link
    if (ev.type === 'auxclick' ? ev.button !== 1 : ev.button !== 0) return;
    const a = ev.target && ev.target.closest ? ev.target.closest('a[href]') : null;
    if (!a || a.hasAttribute('download')) return;
    const url = outsideUrl(a.href);
    if (!url) return;
    ev.preventDefault();  // not stopped: the link's own onclick (a pin's note, a count) still runs
    openDefault(url).then(ok => { if (!ok) window.open(url, '_blank', 'noopener'); });
  }
  document.addEventListener('click', linkClicked, true);
  document.addEventListener('auxclick', linkClicked, true);

  // ── copy on hover (#462) ────────────────────────────────────────────────────────────────────
  // In the chat (every .gfc-log: the desk's, its popup, a task's, the phone's) a link, a link card, a bit of `code` (a file path,
  // a command) or a code block shows a small copy button while the pointer is over it; it copies the raw address / the text and
  // says "Copied". The page is not touched (one floating button, made on first use), so a message's text and markup stay what they
  // were. On a touch screen there is no hover: a long press (about half a second, finger still) on the same things copies, and the
  // press does not open the link.
  const CP_SEL = 'a.gf-link, a.lcard, pre, code';
  const cpTarget = (node) => {
    const el = node && node.nodeType === 1 ? node : node && node.parentElement;
    const t = el && el.closest ? el.closest(CP_SEL) : null;
    if (!t || !t.closest('.gfc-log')) return null;
    const pre = t.tagName === 'CODE' ? t.closest('pre') : null;  // a code block is one thing to copy, not its code element
    return pre && pre.closest('.gfc-log') ? pre : t;
  };
  const cpText = (t) => t.tagName === 'A' ? (t.getAttribute('href') || '') : t.tagName === 'PRE' ? t.textContent.replace(/\n+$/, '') : t.textContent.trim();
  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
    } catch (e) { /* the old way below */ }
    try {
      const ta = h('textarea', { style: 'position:fixed;opacity:0;left:-999px' }); ta.value = text; document.body.append(ta); ta.select();
      const ok = document.execCommand('copy'); ta.remove(); return !!ok;
    } catch (e) { return false; }
  }
  const CP_CSS = `
.gf-cp { position: fixed; z-index: 90; width: 24px; height: 24px; padding: 0; border: 1px solid var(--line, #ccc); border-radius: 7px; cursor: pointer;
  background: var(--panel, var(--bg, #fff)); color: var(--ink, #222); box-shadow: 0 1px 4px rgba(0,0,0,.18); }
.gf-cp[hidden] { display: none; }
.gf-cp:hover { border-color: var(--accent, var(--ink, #222)); }
.gf-cp::before, .gf-cp::after { content: ""; position: absolute; width: 8px; height: 9px; border: 1.5px solid currentColor; border-radius: 2px; box-sizing: content-box; }
.gf-cp::before { left: 9px; top: 4px; }
.gf-cp::after { left: 5px; top: 8px; background: var(--panel, var(--bg, #fff)); }
.gf-cp.done { color: var(--ok, #1f8a4c); }
.gf-cp.done::after { display: none; }
.gf-cp.done::before { content: "\\2713"; left: 0; top: 0; width: 100%; height: 100%; border: 0; display: grid; place-items: center; font: 700 14px/1 system-ui, sans-serif; }
`;
  const cp = { btn: null, target: null, text: '', hideT: 0, watch: 0, sel: false };
  function cpHide() { clearTimeout(cp.hideT); clearInterval(cp.watch); cp.target = null; cp.sel = false; if (cp.btn) { cp.btn.hidden = true; cp.btn.classList.remove('done'); } }
  function cpSoon() { if (cp.sel) return; clearTimeout(cp.hideT); cp.hideT = setTimeout(cpHide, 260); }
  function cpButton() {
    if (cp.btn) return cp.btn;
    if (!document.getElementById('gf-cp-css')) document.head.append(h('style', { id: 'gf-cp-css' }, CP_CSS));
    cp.btn = h('button', { type: 'button', class: 'gf-cp', title: 'Copy', 'aria-label': 'Copy', hidden: true,
      onmousedown: (e) => e.preventDefault(),  // keep the selection and the focus where they are
      onmouseenter: () => clearTimeout(cp.hideT), onmouseleave: cpSoon,
      onclick: async (e) => {
        e.preventDefault(); e.stopPropagation();
        const ok = await copyText(cp.sel ? selNow().text || cp.text : cp.text);  // a selection: what is selected now, exactly
        toast(ok ? 'Copied' : 'Could not copy: select it instead', !ok);
        if (ok && cp.btn) { cp.btn.classList.add('done'); setTimeout(() => cp.btn && cp.btn.classList.remove('done'), 1200); }
      } });
    document.body.append(cp.btn);
    return cp.btn;
  }
  function cpShow(t) {
    clearTimeout(cp.hideT);
    const b = cpButton(), host = t.closest('dialog[open]') || document.body;  // a modal popup is above everything outside it
    if (b.parentNode !== host) host.append(b);
    const log = t.closest('.gfc-log').getBoundingClientRect(), rs = t.getClientRects(), r = rs.length ? rs[0] : t.getBoundingClientRect();
    cp.target = t; cp.text = cpText(t);
    b.hidden = false;
    const right = Math.min(t.tagName === 'A' || t.tagName === 'CODE' ? rs.length ? rs[rs.length - 1].right : r.right : r.right, log.right - 4);
    b.style.left = Math.max(log.left + 2, Math.min(right - 12, innerWidth - 28)) + 'px';
    b.style.top = Math.max(log.top + 2, r.top - 24) + 'px';
    clearInterval(cp.watch);
    cp.watch = setInterval(() => { if (cp.target && !cp.target.isConnected) cpHide(); }, 700);  // the chat redrew it under the pointer
  }
  const canHover = () => window.matchMedia && matchMedia('(hover: hover)').matches;
  document.addEventListener('mouseover', (e) => {
    if (!canHover() || cp.sel || mouseDown) return;  // a selection's button stays until the selection goes; no hover buttons while dragging one out
    if (cp.btn && (e.target === cp.btn)) return;
    const t = cpTarget(e.target);
    if (t) { if (t !== cp.target) cpShow(t); else clearTimeout(cp.hideT); } else if (cp.target) cpSoon();
  });
  document.addEventListener('mouseout', (e) => { if (cp.target && cpTarget(e.target) && !(e.relatedTarget && cp.btn && e.relatedTarget === cp.btn)) cpSoon(); });
  document.addEventListener('scroll', () => { if (cp.sel) selPlace(); else if (cp.target) cpHide(); }, true);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && (cp.target || cp.sel)) cpHide(); }, true);
  // Selecting text in the chat or in a task's window shows the same button near the selection; it copies exactly what is selected,
  // as plain text. Not while the mouse button is still down (a drag in progress), not for a selection that strays outside, and not
  // for words typed in a box.
  const SEL_SCOPE = '.gfc-log, dialog.task-pane';
  function selNow() {
    const sel = window.getSelection ? window.getSelection() : null;
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return {};
    const text = sel.toString();
    if (!text.trim()) return {};
    const ae = document.activeElement;
    if (ae && /^(INPUT|TEXTAREA)$/.test(ae.tagName) && ae.matches(':focus') && ae.selectionStart !== ae.selectionEnd) return {};
    const range = sel.getRangeAt(0), root = range.commonAncestorContainer;
    const el = root.nodeType === 1 ? root : root.parentElement;
    const scope = el && el.closest ? el.closest(SEL_SCOPE) : null;
    if (!scope) return {};
    return { text, range, scope };
  }
  let mouseDown = false;
  function selPlace() {
    const s = selNow();
    if (!s.text) return cpHide();
    const b = cpButton(), host = s.scope.closest('dialog[open]') || document.body;
    if (b.parentNode !== host) host.append(b);
    const rs = [...s.range.getClientRects()].filter(r => r.width > 0 || r.height > 0);
    if (!rs.length) return cpHide();
    const touch = !canHover(), first = rs[0], last = rs[rs.length - 1];
    // a mouse: just right of the end of the selection (where the drag stopped), or under it when the line has no room left; a finger:
    // above its start (the phone's own bar is above, its handles below)
    const room = last.right + 32 <= Math.min(innerWidth, s.scope.getBoundingClientRect().right) - 2;
    let x = touch ? first.left : room ? last.right + 6 : last.right - 12, y = touch ? first.top - 36 : room ? last.top + (last.height - 24) / 2 : last.bottom + 6;
    b.hidden = false;
    x = Math.max(4, Math.min(x, innerWidth - 30)); y = Math.max(4, Math.min(y, innerHeight - 30));
    b.style.left = x + 'px'; b.style.top = y + 'px';
  }
  let selT = 0;
  function selChanged(now) {
    clearTimeout(selT);
    selT = setTimeout(() => {
      if (mouseDown) return;  // still dragging: mouseup looks again
      const s = selNow();
      if (!s.text) { if (cp.sel) cpHide(); return; }
      clearTimeout(cp.hideT); clearInterval(cp.watch); cp.target = null; cp.sel = true; cp.text = s.text;
      selPlace();
    }, now ? 0 : canHover() ? 90 : 350);
  }
  document.addEventListener('selectionchange', () => selChanged(false));
  document.addEventListener('mousedown', (e) => { if (e.button === 0 && !(cp.btn && e.target === cp.btn)) mouseDown = true; }, true);
  document.addEventListener('mouseup', () => { mouseDown = false; selChanged(true); }, true);
  window.addEventListener('resize', () => { if (cp.sel) selPlace(); });
  // touch: a long press copies
  let lp = null;
  document.addEventListener('touchstart', (e) => {
    const t = e.touches.length === 1 ? cpTarget(e.target) : null;
    if (lp) { clearTimeout(lp.timer); lp = null; }
    if (!t) return;
    const f = e.touches[0];
    lp = { x: f.clientX, y: f.clientY, timer: setTimeout(async () => {
      lpSwallow = Date.now(); lp && (lp.fired = true);
      const ok = await copyText(cpText(t));
      toast(ok ? 'Copied' : 'Could not copy: select it instead', !ok);
      try { navigator.vibrate && navigator.vibrate(15); } catch (err) { /* none */ }
    }, 550) };
  }, { passive: true });
  document.addEventListener('touchmove', (e) => {
    if (!lp) return;
    const f = e.touches[0];
    if (Math.abs(f.clientX - lp.x) > 10 || Math.abs(f.clientY - lp.y) > 10) { clearTimeout(lp.timer); lp = null; }
  }, { passive: true });
  for (const ev of ['touchend', 'touchcancel']) document.addEventListener(ev, () => {
    if (lp) { clearTimeout(lp.timer); if (lp.fired) lpSwallow = Date.now(); lp = null; }  // however long the finger stayed, its click is swallowed
  }, { passive: true });
  document.addEventListener('contextmenu', (e) => { if (Date.now() - lpSwallow < 1500 && cpTarget(e.target)) e.preventDefault(); }, true);
  document.addEventListener('click', (e) => {  // the press that copied must not also open the link
    if (Date.now() - lpSwallow < 1500 && cpTarget(e.target)) { e.preventDefault(); e.stopPropagation(); lpSwallow = 0; }
  }, true);

  window.GF = { copyText, linksSetting, openLink, openDefault, needCard, needCards, questionCard, planCard, reportCard, doneCard, pageView, evidenceChip, stageTrack, TOKEN, h, ago, until, clock, toast, act, actText, post, mdLite, mountChat, splitReply, linkify, linkCards, linkCard, linkKind, linkLabel, urlsIn, openSchedules,
    startCall, renderNeeds, renderAway, seen, sinceText, applyAccountColours, credLine, poolRows, limitsEditor, memoryEditor, memoryErrors, limitsAudit, openAddAccount, openPersonalise, say, sayMeta, sayLimits, useWho, mountWho, openWho, whoParts, splitDetails, personaliseParts, openSettings, settingsOpen, mountSettings, contrastRatio: ratio, wsOn, wsChip, wsFilter, wsBar, openWorkspaces, openNodes, nodesSummary, ohSummary, ohShort, lineControl, priorityControl: lineControl, prioControl, prioBadge, byPrio, PRIOS, offHoursControl, ohWeekBar, afterControl, byPlace, openSchedule, scheduleOpen, mountSchedule, mountChatPopup, parked, parkedButtons, parkedCard, parkLine, openTaskPane, taskPaneOpen, stateButtons, attachable, withPictures, fillPerf, looseNeedCard, mountSide, missRow, missCss, whenTxt, openStats, statsOpen, mountStats,
    APP, wake, renderAppLine, mountAppMenu, openShutdown, openAppCard, openPeople, peopleOpen, mountPeople, chatDraft,
    openLists, listsOpen, mountLists, listsBadge, openPins, pinsOpen, mountPins, pinStar, pinNote, pinsLoad, pinsSet, onPins, countOpens };
})();

// A page left open across an install (#410; the phone app has its own, #310). The page carries the build it was drawn with
// (<meta gf-build>); /api/build says the one served now. When they differ the page reloads itself at a quiet moment: at once
// if the tab is in the background (nobody sees it), otherwise after 5 s without a key or a click, and never with words in a
// box, a call going, or a form half done. Once per build (a reload that still disagrees is left alone), asked every 30 s and
// when the tab comes back to the front.
(function () {
  if (/^\/m(\/|$)/.test(location.pathname)) return;  // the phone app does this itself
  const meta = document.querySelector('meta[name="gf-build"]');
  const BUILD = meta ? meta.content : '';
  if (!BUILD || /^@@/.test(BUILD)) return;
  const IDLE = 5000, EVERY = 30000;
  let last = Date.now(), timer = null, want = null;
  for (const ev of ['keydown', 'pointerdown', 'input']) addEventListener(ev, () => { last = Date.now(); }, true);
  function typing() {
    for (const t of document.querySelectorAll('textarea, input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=range]):not([type=color]), [contenteditable=""], [contenteditable="true"]')) {
      const v = t.value !== undefined ? t.value : t.textContent;
      if (String(v || '').trim() && t.getClientRects().length && t.type !== 'hidden') return true;
    }
    return false;
  }
  const busy = () => typing() || !!(window.GFCall && window.GFCall.active && window.GFCall.active());
  function reloadIf(b) {
    if (!b || b === BUILD) { want = null; return false; }
    let tried = null; try { tried = sessionStorage.getItem('gf-d-build'); } catch (e) { /* private window */ }
    if (tried === b) return false;  // reloaded for it once already: no loop if the two never agree
    want = b;
    if (busy() || (!document.hidden && Date.now() - last < IDLE)) { clearTimeout(timer); timer = setTimeout(() => reloadIf(want), 3000); return false; }
    try { sessionStorage.setItem('gf-d-build', b); } catch (e) { /* */ }
    location.reload();
    return true;
  }
  async function check() {
    try {
      const r = await fetch('/api/build', { cache: 'no-store' });
      if (r.ok) return reloadIf(((await r.json()) || {}).build);
    } catch (e) { /* the dashboard is restarting: the next ask finds it */ }
    return false;
  }
  setInterval(check, EVERY);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
  if (window.GF) { window.GF.build = () => BUILD; window.GF.checkBuild = check; }
})();

// The installable app (a PWA, both views): register the service worker, and show "Install app" in the tool bar
// when the browser offers to install it (Chrome, Edge, Brave; Safari: File → Add to Dock). Hidden once installed.
(function () {
  // a secure page only (https, or this computer itself): the only kind a service worker runs on
  if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('/sw.js').catch(() => {});
  const standalone = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  let offer = null;
  // The tool-bar button styles set `display`, which beats the hidden attribute: hide it with both.
  const show = (b, on) => { b.hidden = !on; b.style.display = on ? '' : 'none'; };
  function button() {
    let b = document.getElementById('gf-install');
    if (b) return b;
    const nav = document.querySelector('nav.tools .tools-row') || document.querySelector('nav.tools') || document.querySelector('header nav');
    if (!nav) return null;
    b = document.createElement('button');
    b.id = 'gf-install'; b.type = 'button'; b.className = 'stats-btn'; show(b, false);
    b.title = 'Install the dashboard as an app: its own window and an icon in your launcher';
    b.innerHTML = '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" '
      + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4v11"/><path d="M7.5 10.5 12 15l4.5-4.5"/>'
      + '<path d="M5 19.5h14"/></svg><span>Install app</span>';
    b.addEventListener('click', async () => {
      if (!offer) return;
      offer.prompt();
      try { await offer.userChoice; } catch (e) { /* dismissed */ }
      offer = null; show(b, false);
    });
    nav.insertBefore(b, nav.firstChild);
    return b;
  }
  addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault(); offer = e;
    const b = button();
    if (b && !standalone()) show(b, true);
  });
  addEventListener('appinstalled', () => { const b = document.getElementById('gf-install'); if (b) show(b, false); });
})();

// Getting started (both views): a card in plain words — what Varys is, how to talk to it, what the gate stops —
// shown until Varys's first-run walkthrough is done (its notebook's "First run" box is ticked) or it is dismissed
// in this browser.
(function () {
  const KEY = 'gf-welcome-dismissed';
  let dismissed = false;
  try { dismissed = localStorage.getItem(KEY) === '1'; } catch (e) { /* no storage: show it */ }
  if (dismissed) return;
  fetch('/api/welcome', { cache: 'no-store' }).then(r => r.json()).then(w => {
    if (!w || !w.show) return;
    const oh = w.off_hours || {};
    const win = oh.always ? 'at any time' : (oh.label ? `in off-hours (${oh.label})` : 'in off-hours');
    const el = document.createElement('section');
    el.id = 'gf-welcome'; el.setAttribute('role', 'region'); el.setAttribute('aria-label', 'Getting started');
    const n = w.name || 'Varys';
    el.innerHTML = `<h2>Getting started with ${n}</h2>
      <p><b>${n} is one Claude session that runs the work on this computer for you.</b> Tell it what you want, in plain
      words: in its chat here, in a terminal (<code>varys</code>), or from the Claude app ("godfather").</p>
      <p><b>Orchestration and tracking.</b> For each task a planner session writes a short plan; you approve, change or drop
      it; a worker session does it and reports back. Every task keeps a timeline of what was done and why.</p>
      <p><b>Overnight work.</b> Approved work starts by itself ${win}, unattended, behind a gate: anything only you should
      decide (production pushes and deploys, messages to people, payments, credentials, deleting what the run didn't
      make) comes back under <i>Needs you</i> with the exact command.</p>
      <p>Its first reply walks you through this and asks for your OK, then offers a harmless demo task.</p>
      <div class="gf-welcome-actions"><button type="button" class="gf-welcome-ok">Got it</button></div>`;
    const st = document.createElement('style');
    st.textContent = `#gf-welcome{border:1px solid color-mix(in srgb, currentColor 22%, transparent);border-radius:12px;padding:14px 16px;
      margin:0 0 14px;line-height:1.5;font-size:14px;background:color-mix(in srgb, Canvas 92%, currentColor 8%);color:CanvasText;max-width:62em}
      #gf-welcome h2{font-size:15px;margin:0 0 6px}#gf-welcome p{margin:6px 0}#gf-welcome code{font-size:13px}
      .gf-welcome-actions{display:flex;justify-content:flex-end;margin-top:8px}
      .gf-welcome-ok{font:inherit;padding:5px 14px;border-radius:8px;border:1px solid currentColor;background:none;color:inherit;cursor:pointer}
      #gf-welcome.floating{position:fixed;left:16px;bottom:16px;z-index:50;max-width:min(420px,calc(100vw - 32px));
      box-shadow:0 8px 30px rgba(0,0,0,.18)}`;
    document.head.appendChild(st);
    el.querySelector('.gf-welcome-ok').addEventListener('click', () => {
      try { localStorage.setItem(KEY, '1'); } catch (e) { /* this visit only */ }
      el.remove();
    });
    const col = document.querySelector('.grid .col');
    if (col) col.insertBefore(el, col.firstChild);           // the classic view: first in the side column
    else { el.classList.add('floating'); document.body.appendChild(el); }  // the 3D view: a card over the table
  }).catch(() => {});
})();
