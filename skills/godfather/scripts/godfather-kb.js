// godfather-kb.js — People (#69), both views: what Varys knows about people, projects and the operator's decisions,
// from its knowledge base (opq_kb.py, /api/kb). Served at /kb.js and loaded the first time it opens (GF.openPeople in
// godfather-common.js), so neither view's first load gets heavier. A page over the board with its own address
// (/#people, /#people/<slug>), like Schedules. Read-only apart from Forget and Confirm on a fact: anything else goes
// through Varys in the chat ("Ask Varys…"). Every fact shows who recorded it, when and its source; facts from
// the chat are marked "not confirmed" until the operator confirms them, and old unconfirmed ones "stale?".
// #91: a Docs tab (between Projects and Decisions): the document library (/api/kb's docs; opq_docs.py), filters by source,
// a full-text search (/api/docs/search) whose matches are marked in the reader, a reader that renders the doc with
// mdLite, and Fetch again (POST /api/docs/<n>/refresh) and Copy path; /#people/docs/<slug> opens at a doc.
(function () {
  const GF = window.GF;
  const { h, post, toast, mdLite } = GF;
  const STYLE = `
dialog.kb-page { --k-acc: var(--accent, var(--ink)); --k-acc-ink: var(--accent-ink, var(--bg)); --k-chip: var(--chip, color-mix(in srgb, var(--ink) 7%, var(--panel)));
  border: 1px solid var(--line); border-radius: 14px; background: var(--panel); color: var(--ink); padding: 0;
  width: min(1100px, calc(100vw - 24px)); height: min(820px, calc(100dvh - 32px)); max-width: none; max-height: none; overflow: hidden; }
dialog.kb-page[open] { display: grid; grid-template-rows: auto minmax(0, 1fr); }
dialog.kb-page::backdrop { background: rgba(0, 0, 0, .4); }
.kb-page :where(button) { font: inherit; font-size: 12.5px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--ink);
  padding: 4px 10px; cursor: pointer; }
.kb-page :where(button:hover) { border-color: var(--k-acc); }
.kb-page :where(button:focus-visible, input:focus-visible, a:focus-visible) { outline: 2px solid var(--k-acc); outline-offset: 1px; }
.kb-page button.primary { background: var(--k-acc); border-color: var(--k-acc); color: var(--k-acc-ink); }
.kb-hd { display: flex; align-items: center; gap: 10px 12px; padding: 12px 16px; border-bottom: 1px solid var(--line); min-width: 0; flex-wrap: wrap; }
.kb-hd .ttl { flex: 1 1 260px; min-width: 0; }
.kb-hd .ttl b { display: block; font-size: 16px; }
.kb-hd .ttl small { display: block; color: var(--muted); font-size: 12.5px; }
.kb-logo { flex: none; width: 34px; height: 34px; border-radius: 9px; display: grid; place-items: center; background: var(--k-acc); color: var(--k-acc-ink); font-weight: 700; }
.kb-body { display: grid; grid-template-columns: 340px minmax(0, 1fr); min-height: 0; min-width: 0; }
.kb-side { border-right: 1px solid var(--line); display: flex; flex-direction: column; min-height: 0; min-width: 0; }
.kb-tabs { display: flex; gap: 4px; padding: 10px 12px 0; }
.kb-tabs button { flex: 1; border-radius: 8px; padding: 6px 8px; display: flex; justify-content: center; gap: 6px; align-items: baseline; }
.kb-tabs button[aria-selected="true"] { background: var(--ink); color: var(--bg); border-color: var(--ink); }
.kb-tabs button small { opacity: .75; }
.kb-find { margin: 10px 12px; font: inherit; font-size: 13px; border: 1px solid var(--line); border-radius: 8px; padding: 6px 10px; background: var(--panel); color: var(--ink); min-width: 0; }
.kb-list { overflow: auto; padding: 0 8px 12px; display: flex; flex-direction: column; gap: 2px; min-height: 0; }
.kb-item { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 2px 10px; align-items: start; text-align: left; width: 100%;
  border: 1px solid transparent !important; border-radius: 10px !important; padding: 8px !important; background: transparent !important; }
.kb-item:hover { background: var(--k-chip) !important; }
.kb-item[aria-current="true"] { background: color-mix(in srgb, var(--k-acc) 10%, var(--panel)) !important; border-color: color-mix(in srgb, var(--k-acc) 35%, var(--line)) !important; }
.kb-item.dec { grid-template-columns: minmax(0, 1fr) auto; }
.kb-av { width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center; font-size: 12px; font-weight: 600; background: var(--k-chip); color: var(--ink); }
.kb-av.project { border-radius: 8px; }
.kb-av.big { width: 48px; height: 48px; font-size: 16px; }
.kb-item b { display: block; font-weight: 600; font-size: 13.5px; overflow-wrap: anywhere; }
.kb-item .sub { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; color: var(--muted); font-size: 12.5px; line-height: 1.4; }
.kb-item .q { display: block; font-size: 12.5px; line-height: 1.4; color: var(--ink); font-style: italic; overflow-wrap: anywhere; }
.kb-item .when { font-size: 11.5px; color: var(--muted); white-space: nowrap; text-align: right; }
.kb-chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; grid-column: 2; }
.kb-item.dec .kb-chips { grid-column: 1; }
.kb-tag { font-size: 11px; border-radius: 999px; padding: 0 7px; border: 1px solid var(--line); color: var(--muted); white-space: nowrap; background: var(--panel); }
.kb-tag.warn { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 55%, var(--line)); }
.kb-tag.ok { color: var(--ok); border-color: color-mix(in srgb, var(--ok) 55%, var(--line)); }
.kb-tag.live { color: var(--k-acc); border-color: color-mix(in srgb, var(--k-acc) 45%, var(--line)); }
.kb-main { overflow: auto; padding: 16px 20px 24px; min-width: 0; min-height: 0; }
.kb-empty { color: var(--muted); font-size: 13.5px; line-height: 1.5; max-width: 560px; }
.kb-back { display: none; margin-bottom: 10px; }
.kb-ph { display: flex; gap: 12px; align-items: flex-start; flex-wrap: wrap; }
.kb-ph .who { flex: 1 1 260px; min-width: 0; }
.kb-ph h2 { margin: 0; font-size: 19px; line-height: 1.25; overflow-wrap: anywhere; }
.kb-ph .line { color: var(--muted); font-size: 13px; line-height: 1.45; margin-top: 2px; overflow-wrap: anywhere; }
.kb-now { margin: 14px 0 4px; padding: 10px 12px; border-radius: 10px; background: color-mix(in srgb, var(--k-acc) 8%, var(--panel)); border: 1px solid color-mix(in srgb, var(--k-acc) 25%, var(--line)); font-size: 13.5px; line-height: 1.45; }
.kb-now > span:first-child { font-size: 11px; text-transform: uppercase; letter-spacing: .08em; font-weight: 600; color: var(--k-acc); margin-right: 8px; }
.kb-now .m { display: block; font-size: 12px; color: var(--muted); margin-top: 2px; }
.kb-sec { margin-top: 18px; }
.kb-sec > h3 { margin: 0 0 6px; font-size: 11.5px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); font-weight: 600; }
.kb-fact { padding: 9px 0; border-top: 1px solid var(--line); display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 4px 12px; }
.kb-fact:first-of-type { border-top: 0; }
.kb-fact .t { font-size: 13.5px; line-height: 1.45; overflow-wrap: anywhere; }
.kb-said { margin: 4px 0 0; padding: 2px 0 2px 10px; border-left: 3px solid var(--k-acc); font-size: 13px; line-height: 1.45; font-style: italic; overflow-wrap: anywhere; }
.kb-said small { font-style: normal; color: var(--muted); }
.kb-meta { display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: center; font-size: 12px; color: var(--muted); margin-top: 3px; }
.kb-meta a { color: var(--k-acc); }
.kb-acts { display: flex; gap: 5px; align-items: flex-start; }
.kb-acts button { font-size: 12px; padding: 2px 8px; }
.kb-dl { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 5px 14px; font-size: 13px; margin: 0; }
.kb-dl dt { color: var(--muted); } .kb-dl dd { margin: 0; overflow-wrap: anywhere; }
.kb-links { display: flex; flex-wrap: wrap; gap: 6px; }
.kb-links button { border-radius: 999px; font-size: 12.5px; padding: 3px 10px; }
.kb-dec { padding: 8px 0; border-top: 1px solid var(--line); font-size: 13.5px; line-height: 1.45; }
.kb-dec:first-of-type { border-top: 0; }
.kb-dec .n { font-weight: 600; overflow-wrap: anywhere; }
.kb-dec .n a { color: var(--ink); text-decoration: none; } .kb-dec .n a:hover { text-decoration: underline; color: var(--k-acc); }
.kb-note { font-size: 12px; color: var(--muted); margin-top: 8px; }
.kb-filters { display: flex; flex-wrap: wrap; gap: 4px; padding: 0 12px 8px; margin-top: -2px; }
.kb-filters[hidden] { display: none; }
.kb-filters button { border-radius: 999px; font-size: 12px; padding: 2px 9px; }
.kb-filters button[aria-pressed="true"] { background: var(--ink); color: var(--bg); border-color: var(--ink); }
.kb-dk { width: 34px; height: 34px; border-radius: 7px; display: grid; place-items: center; font-size: 9.5px; font-weight: 700; letter-spacing: .03em;
  background: var(--k-chip); color: var(--ink); border: 1px solid var(--line); }
.kb-dk.wait { color: var(--k-acc); font-size: 15px; } .kb-dk.fail { color: var(--warn); font-size: 15px; }
.kb-dk.big { width: 48px; height: 48px; font-size: 11px; }
.kb-item .snip { display: block; font-size: 12.5px; line-height: 1.4; color: var(--ink); overflow-wrap: anywhere; margin-top: 2px; }
.kb-item .snip i { color: var(--muted); font-style: normal; }
.kb-count { padding: 2px 6px 6px; font-size: 12px; color: var(--muted); }
.kb-subhd { padding: 12px 8px 4px; font-size: 11px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); font-weight: 600; }
.kb-doc-acts { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.kb-doc-acts a { font-size: 12.5px; border-radius: 8px; border: 1px solid var(--line); padding: 4px 10px; color: var(--ink); text-decoration: none; }
.kb-doc-acts a:hover { border-color: var(--k-acc); }
.kb-strip { display: flex; flex-wrap: wrap; gap: 8px 22px; margin: 14px 0 4px; padding: 10px 12px; border-radius: 10px; background: var(--k-chip); font-size: 12.5px; color: var(--muted); }
.kb-strip b { display: block; font-size: 13px; color: var(--ink); font-weight: 600; }
.kb-path { font: 12px/1.4 var(--mono, ui-monospace, monospace); overflow-wrap: anywhere; color: var(--muted); margin-top: 6px; }
.kb-doc-text { margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--line); font-size: 14px; line-height: 1.6; overflow-wrap: anywhere; min-width: 0; }
.kb-doc-text > :first-child { margin-top: 0; }
.kb-doc-text p { margin: 0 0 .7em; }
.kb-doc-text ul, .kb-doc-text ol { margin: .35em 0 .8em; padding-left: 1.4em; }
.kb-doc-text h3, .kb-doc-text h4, .kb-doc-text h5, .kb-doc-text h6 { margin: 1.2em 0 .4em; line-height: 1.3; }
.kb-doc-text h3 { font-size: 17px; } .kb-doc-text h4 { font-size: 15px; } .kb-doc-text h5, .kb-doc-text h6 { font-size: 14px; }
.kb-doc-text .tbl { overflow-x: auto; max-width: 100%; margin: .5em 0 .9em; }
.kb-doc-text table { border-collapse: collapse; font-size: 13px; line-height: 1.45; }
.kb-doc-text th, .kb-doc-text td { border: 1px solid var(--line); padding: 4px 8px; text-align: left; vertical-align: top; }
.kb-doc-text pre { font: 12.5px/1.5 var(--mono, ui-monospace, monospace); padding: 9px 11px; border-radius: 8px; background: var(--k-chip); white-space: pre-wrap; overflow-wrap: anywhere; }
.kb-doc-text blockquote { margin: .5em 0 .8em; padding: 1px 0 1px 12px; border-left: 3px solid var(--line); color: var(--muted); }
.kb-doc-text a { color: var(--k-acc); }
.kb-doc-text mark { background: color-mix(in srgb, var(--k-acc) 28%, transparent); color: inherit; border-radius: 2px; padding: 0 1px; }
.kb-docs button { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
@media (max-width: 760px) {
  dialog.kb-page { width: 100vw; height: 100dvh; border-radius: 0; border: 0; }
  .kb-hd { padding: 10px 12px; flex-wrap: nowrap; } .kb-hd .ask { display: none; } .kb-hd .ttl { flex: 1 1 0; }
  .kb-body { grid-template-columns: minmax(0, 1fr); }
  .kb-side { border-right: 0; }
  .kb-main { display: none; padding: 12px 14px 20px; }
  dialog.kb-page.showing .kb-side { display: none; } dialog.kb-page.showing .kb-main { display: block; }
  .kb-back { display: inline-flex; }
}`;
  const KIND_TAB = { person: 'people', project: 'projects', decision: 'decisions' };
  const TABS = [['people', 'People', 'person'], ['projects', 'Projects', 'project'], ['docs', 'Docs', 'doc'], ['decisions', 'Decisions', 'decision']];
  // #91: a doc's kind as a short tag, and the source filters
  const KTAG = { 'google-doc': 'DOC', 'google-sheet': 'SHT', 'google-slides': 'SLD', 'drive-file': 'FILE', 'slack-file': 'SLK', artifact: 'PG', web: 'WEB',
    pdf: 'PDF', docx: 'DOCX', md: 'MD', text: 'TXT', html: 'HTML', csv: 'CSV' };
  const GROUPS = [['all', 'All'], ['file', 'Files'], ['google', 'Google'], ['pdf', 'PDFs'], ['slack', 'Slack'], ['page', 'Pages'], ['web', 'Web']];
  let dlg = null, data = null, tab = 'people', sel = null, find = '', hits = null, opts = {}, findT = 0, dhits = null, dgroup = 'all';

  function css() { if (!document.getElementById('gf-kb-css')) document.head.prepend(h('style', { id: 'gf-kb-css' }, STYLE)); }
  const initials = (name) => (name || '?').replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase() || '?';
  const agoDay = (ts) => { if (!ts) return ''; const d = (Date.now() / 1000 - ts) / 86400; return d < 1 ? 'today' : d < 2 ? 'yesterday' : Math.floor(d) + ' d'; };
  const setHash = (slug, raw) => {
    const want = '#people' + (raw ? '/' + raw : slug ? '/' + encodeURIComponent(slug) : '');
    if (location.hash !== want) history.replaceState(null, '', location.pathname + location.search + want);
  };
  const ask = (text) => { if (GF.chatDraft(text)) dlg.close(); else toast('Say it to Varys in the chat: "' + text + '…"'); };

  async function load() {
    const r = await fetch('/api/kb', { cache: 'no-store' });
    const j = await r.json();
    if (j.error) throw new Error(j.error);
    data = j;
  }

  function matches(x) {
    if (!find) return true;
    if (hits && hits.has(x.slug)) return true;
    const hay = [x.name, x.summary, x.now, x.said, x.text, ...(x.aliases || [])].join(' ').toLowerCase();
    return find.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w));
  }

  function taskChips(tasks) {
    return (tasks || []).slice(0, 4).map(t => h('span', { class: 'kb-tag' + (['running', 'planning', 'parked', 'plan_ready', 'ready', 'inbox'].includes(t.status) ? ' live' : '') }, '#' + t.id));
  }

  function listItem(x) {
    const cur = x.slug === sel ? 'true' : 'false';
    const go = () => showPage(x.slug);
    if (x.kind === 'decision') {
      return h('button', { type: 'button', class: 'kb-item dec', 'data-vim-item': '', 'aria-current': cur, 'data-slug': x.slug, onclick: go },
        h('span', {}, h('b', {}, x.name), x.quote ? h('span', { class: 'q' }, '“' + x.quote + '”') : (x.text && x.text !== x.name ? h('span', { class: 'sub' }, x.text) : null)),
        h('span', { class: 'when' }, x.day || ''),
        h('span', { class: 'kb-chips' }, h('span', { class: 'kb-tag' }, x.by || 'the operator'), (x.projects || []).map(p => h('span', { class: 'kb-tag' }, p)),
          (x.tasks || []).slice(0, 3).map(t => h('span', { class: 'kb-tag' }, '#' + t.id))));
    }
    return h('button', { type: 'button', class: 'kb-item', 'data-vim-item': '', 'aria-current': cur, 'data-slug': x.slug, onclick: go },
      h('span', { class: 'kb-av ' + x.kind, 'aria-hidden': 'true' }, initials(x.name)),
      h('span', {}, h('b', {}, x.name), x.now || x.summary ? h('span', { class: 'sub' }, x.kind === 'project' && x.now ? x.now : x.summary || x.now) : null),
      h('span', { class: 'when' }, agoDay(x.last_at), x.stale ? h('div', {}, h('span', { class: 'kb-tag warn' }, 'stale?')) : null),
      h('span', { class: 'kb-chips' }, taskChips(x.tasks)));
  }

  // ── #91: docs ───────────────────────────────────────────────────────────────────────────────
  const docTag = (x) => x.status === 'waiting' ? '⟳' : x.status === 'failed' ? '!' : (KTAG[x.kind] || 'DOC');
  const docTagClass = (x, big) => 'kb-dk' + (x.status === 'waiting' ? ' wait' : x.status === 'failed' ? ' fail' : '') + (big ? ' big' : '');
  function docSub(x) {
    if (x.status === 'waiting') return `${x.kind_label} · being fetched by the back office`;
    if (x.status === 'failed') return `${x.kind_label} · couldn't fetch it: ${x.why || '?'}`;
    return [x.kind_label, x.shared_by ? 'shared by ' + x.shared_by : x.owner ? x.owner : '', x.pages ? x.pages + ' pages' : '',
      x.words ? x.words.toLocaleString() + ' words' : ''].filter(Boolean).join(' · ');
  }
  function matchDoc(x) {
    const hay = [x.title, x.shared_by, x.owner, x.kind_label, x.source, ...(x.about || []).map(a => a.name)].join(' ').toLowerCase();
    return find.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w));
  }
  function docItem(x) {
    const cur = sel === 'docs/' + x.slug ? 'true' : 'false';
    const snip = find && x.snippet ? h('span', { class: 'snip' }, x.section ? h('i', {}, '§' + x.section + ': ') : null, x.line ? '“' + x.snippet + '”' : x.snippet) : null;
    return h('button', { type: 'button', class: 'kb-item', 'data-vim-item': '', 'aria-current': cur, 'data-doc': x.id, onclick: () => showDoc(x.slug) },
      h('span', { class: docTagClass(x), 'aria-hidden': 'true' }, docTag(x)),
      h('span', {}, h('b', {}, x.title), h('span', { class: 'sub' }, docSub(x)), snip),
      h('span', { class: 'when' }, x.status === 'waiting' ? 'now' : agoDay(x.at)),
      h('span', { class: 'kb-chips' }, (x.about || []).slice(0, 2).map(a => h('span', { class: 'kb-tag' }, a.name)),
        (x.tasks || []).slice(0, 3).map(t => h('span', { class: 'kb-tag' }, '#' + t))));
  }
  function renderDocs(list) {
    const all = data.docs || [];
    const base = find ? (dhits !== null ? dhits : all.filter(matchDoc)) : all;
    const fl = dlg.querySelector('.kb-filters');
    const n = (g) => (g === 'all' ? all : all.filter(x => x.group === g)).length;
    fl.hidden = false;
    fl.replaceChildren(...GROUPS.filter(([g]) => g === 'all' || n(g)).map(([g, label]) => h('button', { type: 'button', 'aria-pressed': String(dgroup === g),
      onclick: () => { dgroup = g; renderList(); } }, `${label} ${n(g)}`)));
    const items = base.filter(x => dgroup === 'all' || x.group === dgroup);
    const head = find && dhits !== null ? [h('div', { class: 'kb-count' }, `${items.length} doc${items.length === 1 ? '' : 's'} match`)] : [];
    list.replaceChildren(...head, ...(items.length ? items.map(docItem) : [h('div', { class: 'kb-empty', style: 'padding:10px 6px' },
      find ? 'Nothing matches.' : all.length ? 'None of that kind.' : 'No docs yet. Paste a link or a file in the chat and say "save this": Varys files it '
        + '(q doc add), and the back office fetches what needs your Drive or Slack. Briefs then list the docs on each task\'s pages.')]));
  }

  function renderList() {
    const list = dlg.querySelector('.kb-list');
    const box = dlg.querySelector('.kb-find');
    if (box) box.placeholder = tab === 'docs' ? 'Search the docs\' full text…' : 'Search people, projects, decisions, docs…';
    dlg.querySelectorAll('.kb-tabs button').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === tab)));
    if (tab === 'docs') return renderDocs(list);
    dlg.querySelector('.kb-filters').hidden = true;
    const items = (data[tab] || []).filter(matches);
    const docs = find && dhits && dhits.length ? [h('div', { class: 'kb-subhd' }, 'Docs'), ...dhits.slice(0, 5).map(docItem)] : [];
    list.replaceChildren(...(items.length ? items.map(listItem) : docs.length ? [] : [h('div', { class: 'kb-empty', style: 'padding:10px 6px' },
      find ? 'Nothing matches.' : tab === 'decisions' ? 'No decisions logged yet. The queue logs the operator\'s approvals, changes and drops by itself.'
        : `No ${tab} yet. Tell Varys in the chat ("remember that …"), or wait for the sessions to add what they learn.`)]), ...docs);
  }

  function emptyMain() {
    return tab === 'docs'
      ? h('div', { class: 'kb-empty' }, 'Pick a doc to read it here. Each is a copy of something shared with you, saved on this PC as Markdown: ',
        'Varys and every planner and worker can open it, and a task\'s brief lists the docs on the pages it names (titles and paths, never the text). ',
        'Search reads the whole text. Fetch again takes a fresh copy; anything else (save, link, remove), ask Varys.')
      : h('div', { class: 'kb-empty' },
        'Pick someone, a project or a decision. Varys reads this at every start and hands each planner and worker the pages its task names. ',
        'Facts come from the queue, the sessions and the chat; each shows who recorded it, when and where from. ',
        'Forget hides a fact from Varys and the sessions; Confirm marks it right. To change anything else, ask Varys.');
  }

  function render() {
    const c = data.counts || {};
    const sub = `What Varys knows · ${c.person || 0} ${c.person === 1 ? 'person' : 'people'} · ${c.project || 0} project${c.project === 1 ? '' : 's'}`
      + (c.doc ? ` · ${c.doc} doc${c.doc === 1 ? '' : 's'}` : '') + ` · ${c.decision || 0} decision${c.decision === 1 ? '' : 's'}`
      + (data.updated_at ? ` · updated ${GF.ago(data.updated_at)} ago` : '');
    const findBox = h('input', { type: 'search', class: 'kb-find', placeholder: 'Search people, projects, decisions…', 'aria-label': 'Search the knowledge base', value: find });
    findBox.addEventListener('input', () => {
      find = findBox.value.trim(); dhits = null; renderList();
      clearTimeout(findT);
      findT = setTimeout(async () => {  // the facts too, and the docs' full text (#91), on the PC
        const f = find;
        if (f.length < 2) { hits = null; return; }
        try {
          const [k, d] = await Promise.all([f.length >= 3 ? fetch('/api/kb/search?q=' + encodeURIComponent(f), { cache: 'no-store' }).then(r => r.json()) : null,
            fetch('/api/docs/search?q=' + encodeURIComponent(f), { cache: 'no-store' }).then(r => r.json())]);
          if (f !== find) return;
          hits = k ? new Set((k.results || []).map(r => r.slug)) : null;
          dhits = d && d.results ? d.results : null;
          renderList();
        } catch (e) { /* the list filter stands */ }
      }, 220);
    });
    const tabs = h('div', { class: 'kb-tabs', role: 'tablist', 'aria-label': 'What to list' }, TABS.map(([k, label, kind]) => h('button', { type: 'button', role: 'tab', 'data-tab': k,
      'aria-selected': String(tab === k), onclick: () => {
        tab = k;
        if (!sel) { setHash(null, k === 'docs' ? 'docs' : null); dlg.querySelector('.kb-main').replaceChildren(emptyMain()); }
        renderList();
      } },
      label, h('small', {}, String(c[kind] || 0)))));
    dlg.replaceChildren(
      h('div', { class: 'kb-hd' }, h('span', { class: 'kb-logo', 'aria-hidden': 'true' }, 'G'),
        h('div', { class: 'ttl' }, h('b', {}, 'People, projects, docs and decisions'), h('small', {}, sub)),
        h('button', { type: 'button', class: 'ask', onclick: () => ask('Remember that ') }, 'Ask Varys to add…'),
        h('button', { type: 'button', onclick: () => dlg.close() }, '✕ Close')),
      h('div', { class: 'kb-body' },
        h('div', { class: 'kb-side' }, tabs, findBox, h('div', { class: 'kb-filters', role: 'group', 'aria-label': 'Docs by source', hidden: '' }),
          h('div', { class: 'kb-list', role: 'list' })),
        h('div', { class: 'kb-main', 'aria-live': 'polite' }, emptyMain())));
    renderList();
  }

  function factRow(f, after) {
    const src = f.source || {};
    const srcEl = src.url ? h('a', { href: src.url, target: '_blank', rel: 'noopener noreferrer' }, src.label || 'link')
      : src.label ? h('span', {}, src.kind === 'task' ? src.label : src.label) : null;
    const set = async (action) => {
      const j = await post('/api/kb/fact', { action, id: f.id });
      toast(j.out || j.error || 'Done', !j.ok);
      if (j.ok) after();
    };
    return h('div', { class: 'kb-fact', 'data-fact': f.id },
      h('div', {}, h('div', { class: 't' }, f.text),
        f.said ? h('div', { class: 'kb-said' }, '“' + f.said + '” ', h('small', {}, '— the operator')) : null,
        h('div', { class: 'kb-meta' }, h('span', {}, `${f.by} · ${f.day}`), srcEl,
          f.task && src.kind !== 'task' ? h('span', {}, '#' + f.task) : null,
          f.confirmed ? h('span', { class: 'kb-tag ok' }, 'confirmed') : null,
          !f.confirmed && f.unconfirmed ? h('span', { class: 'kb-tag' }, 'not confirmed') : null,
          f.stale ? h('span', { class: 'kb-tag warn', title: 'Older than 30 days and never confirmed' }, 'stale?') : null)),
      h('div', { class: 'kb-acts' },
        !f.confirmed && (f.unconfirmed || f.stale) ? h('button', { type: 'button', onclick: () => set('confirm') }, 'Confirm') : null,
        h('button', { type: 'button', onclick: () => set('forget'), title: 'Hide it from this page, Varys and the sessions' }, 'Forget')));
  }

  function taskButton(t) {
    return h('button', { type: 'button', onclick: () => { if (opts.open) { dlg.close(); opts.open(t.id); } } },
      `#${t.id} ${t.title.length > 34 ? t.title.slice(0, 33) + '…' : t.title}` + (['done', 'dropped'].includes(t.status) ? '' : ' · ' + t.status.replace('_', ' ')));
  }

  function decRow(d) {
    return h('div', { class: 'kb-dec' }, h('div', { class: 'n' }, h('a', { href: '#people/' + encodeURIComponent(d.slug), onclick: (e) => { e.preventDefault(); showPage(d.slug); } }, d.name)),
      d.quote ? h('div', { class: 'kb-said' }, '“' + d.quote + '”') : (d.text && d.text !== d.name ? h('div', { class: 'kb-meta' }, d.text) : null),
      h('div', { class: 'kb-meta' }, `${d.by} · ${d.day}`, (d.tasks || []).map(t => h('span', { class: 'kb-tag' }, '#' + t))));
  }

  async function showPage(slug) {
    sel = slug; setHash(slug);
    dlg.querySelectorAll('.kb-item').forEach(b => b.setAttribute('aria-current', String(b.dataset.slug === slug)));
    const main = dlg.querySelector('.kb-main');
    let v;
    try { const r = await fetch('/api/kb/page/' + encodeURIComponent(slug), { cache: 'no-store' }); v = await r.json(); if (v.error) throw new Error(v.error); }
    catch (e) { main.replaceChildren(h('div', { class: 'kb-empty' }, 'Couldn\'t read that page: ' + e.message)); return; }
    if (KIND_TAB[v.kind] !== tab) { tab = KIND_TAB[v.kind]; renderList(); }
    dlg.classList.add('showing');
    const again = async () => { await load(); renderList(); showPage(slug); };
    const back = h('button', { type: 'button', class: 'kb-back', onclick: () => { dlg.classList.remove('showing'); sel = null; setHash(null); renderList(); } },
      '‹ ' + TABS.find(x => x[0] === tab)[1]);
    const aka = (v.aliases || []).length ? ` · also called ${v.aliases.map(a => '“' + a + '”').join(', ')}` : '';
    const out = [back];
    if (v.kind === 'decision') {
      out.push(h('div', { class: 'kb-ph' }, h('div', { class: 'who' }, h('h2', {}, v.name),
        h('div', { class: 'line' }, `${v.by} · ${v.day}` + (v.recorded && v.recorded !== v.by ? ` · recorded by ${v.recorded}` : '')))));
      if (v.said) out.push(h('div', { class: 'kb-said', style: 'margin-top:12px;font-size:14px' }, '“' + v.said + '” ', h('small', {}, '— the operator')));
      if (v.text && v.text !== v.name) out.push(h('div', { class: 'kb-sec' }, h('h3', {}, 'As recorded'), h('div', { class: 'kb-fact' }, h('div', { class: 't' }, v.text))));
    } else {
      out.push(h('div', { class: 'kb-ph' }, h('span', { class: 'kb-av big ' + v.kind, 'aria-hidden': 'true' }, initials(v.name)),
        h('div', { class: 'who' }, h('h2', {}, v.name), h('div', { class: 'line' }, (v.summary || (v.kind === 'person' ? 'A person' : 'A project')) + aka)),
        h('button', { type: 'button', onclick: () => ask(`About ${v.name}: `) }, 'Ask Varys about this')));
      if (v.now) out.push(h('div', { class: 'kb-now' }, h('span', {}, v.kind === 'project' ? 'State' : 'Now'), v.now.line, h('span', { class: 'm' }, `${v.now.by} · ${v.now.day}`)));
    }
    const facts = v.kind === 'decision' ? [] : v.facts;
    if (v.kind !== 'decision') {
      out.push(h('div', { class: 'kb-sec' }, h('h3', {}, 'What we know · newest first'),
        facts.length ? facts.map(f => factRow(f, again)) : h('div', { class: 'kb-empty' }, 'Nothing yet. Sessions add what they learn; or tell Varys.'),
        v.forgotten ? h('div', { class: 'kb-note' }, `${v.forgotten} forgotten fact${v.forgotten === 1 ? ' is' : 's are'} hidden.`) : null));
    }
    const people = (v.related || []).filter(r => r.kind === 'person'), projects = (v.related || []).filter(r => r.kind === 'project');
    const rel = (rs) => h('div', { class: 'kb-links' }, rs.map(r => h('button', { type: 'button', onclick: () => showPage(r.slug) }, r.name)));
    const details = [['First seen', v.first_seen], ...Object.entries(v.fields || {}).filter(([k]) => !['verb', 'task', 'merged_into', 'event'].includes(k))];
    if (v.kind !== 'decision' && details.some(([, x]) => x)) {
      out.push(h('div', { class: 'kb-sec' }, h('h3', {}, 'Details'), h('dl', { class: 'kb-dl' }, details.filter(([, x]) => x).map(([k, x]) => [h('dt', {}, k.replace(/_/g, ' ')), h('dd', {}, String(x))]).flat())));
    }
    if (projects.length) out.push(h('div', { class: 'kb-sec' }, h('h3', {}, 'Projects'), rel(projects)));
    if (people.length) out.push(h('div', { class: 'kb-sec' }, h('h3', {}, 'People'), rel(people)));
    if ((v.tasks || []).length) out.push(h('div', { class: 'kb-sec' }, h('h3', {}, v.kind === 'decision' ? 'Tasks' : `Tasks that mention ${v.kind === 'person' ? 'them' : 'it'}`),
      h('div', { class: 'kb-links' }, v.tasks.slice(0, 16).map(taskButton))));
    if ((v.docs || []).length) out.push(h('div', { class: 'kb-sec' }, h('h3', {}, 'Docs'), h('div', { class: 'kb-links kb-docs' }, v.docs.slice(0, 16).map(d =>
      h('button', { type: 'button', title: `${d.kind_label}${d.shared_by ? ' · shared by ' + d.shared_by : ''}`, onclick: () => showDoc(d.slug) },
        d.title + (d.status === 'waiting' ? ' · being fetched' : d.status === 'failed' ? ' · not fetched' : ''))))));
    if ((v.decisions || []).length) out.push(h('div', { class: 'kb-sec' }, h('h3', {}, `Decisions · newest first`), v.decisions.slice(0, 12).map(decRow)));
    main.replaceChildren(...out);
    main.scrollTop = 0;
  }

  // marks every match of the search's words in the reader; the first mark
  function markIn(root, words) {
    const ws = words.split(/\s+/).filter(w => w.length >= 2).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    if (!ws.length) return null;
    const rx = new RegExp('(' + ws.join('|') + ')', 'gi');
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walk.nextNode()) nodes.push(walk.currentNode);
    let first = null, n = 0;
    for (const t of nodes) {
      const s = t.nodeValue;
      rx.lastIndex = 0;
      if (!rx.test(s)) continue;
      rx.lastIndex = 0;
      const frag = document.createDocumentFragment();
      let i = 0, m;
      while ((m = rx.exec(s)) && n < 500) { frag.append(s.slice(i, m.index)); const mk = h('mark', {}, m[0]); frag.append(mk); first = first || mk; i = m.index + m[0].length; n++; }
      frag.append(s.slice(i));
      t.replaceWith(frag);
    }
    return first;
  }

  async function showDoc(slug) {
    sel = 'docs/' + slug; setHash(null, 'docs/' + encodeURIComponent(slug));
    if (tab !== 'docs') { tab = 'docs'; renderList(); }
    dlg.querySelectorAll('.kb-item').forEach(b => b.setAttribute('aria-current', 'false'));
    const main = dlg.querySelector('.kb-main');
    let v;
    try { const r = await fetch('/api/docs/' + encodeURIComponent(slug), { cache: 'no-store' }); v = await r.json(); if (v.error) throw new Error(v.error); }
    catch (e) { main.replaceChildren(h('div', { class: 'kb-empty' }, 'Couldn\'t read that doc: ' + e.message)); return; }
    dlg.querySelectorAll('.kb-item[data-doc]').forEach(b => b.setAttribute('aria-current', String(b.dataset.doc === String(v.id))));
    dlg.classList.add('showing');
    const back = h('button', { type: 'button', class: 'kb-back', onclick: () => { dlg.classList.remove('showing'); sel = null; setHash(null, 'docs'); renderList(); } }, '‹ Docs');
    const meta = [v.kind_label, v.owner ? 'owner: ' + v.owner : '', v.shared_by ? 'shared by ' + v.shared_by : '', v.shared_day ? 'shared ' + v.shared_day : '',
      v.edited_day ? 'edited ' + v.edited_day : ''].filter(Boolean).join(' · ');
    const again = async (btn) => {
      btn.disabled = true;
      const j = await post('/api/docs/' + v.id + '/refresh', {});
      btn.disabled = false;
      toast(j.out || j.error || 'Done', !j.ok);
      if (j.ok) { await load(); renderList(); showDoc(v.slug); }
    };
    const copy = () => {
      const done = () => toast('Copied: ' + v.path);
      try { navigator.clipboard.writeText(v.path).then(done, () => toast(v.path)); } catch (e) { toast(v.path); }
    };
    const fetchBtn = h('button', { type: 'button', title: 'Fetch the original again (the last copy is kept)' }, 'Fetch again');
    fetchBtn.addEventListener('click', () => again(fetchBtn));
    const out = [back, h('div', { class: 'kb-ph' }, h('span', { class: docTagClass(v, true), 'aria-hidden': 'true' }, docTag(v)),
      h('div', { class: 'who' }, h('h2', {}, v.title), h('div', { class: 'line' }, meta)),
      h('div', { class: 'kb-doc-acts' }, v.url ? h('a', { href: v.url, target: '_blank', rel: 'noopener noreferrer' }, 'Open the original ↗') : null,
        v.status !== 'waiting' && v.source ? fetchBtn : null, v.path ? h('button', { type: 'button', onclick: copy }, 'Copy path') : null))];
    if (v.status === 'waiting') out.push(h('div', { class: 'kb-now' }, h('span', {}, 'Fetching'), 'The back office is reading it with your account (Drive, Slack or the page). It shows here once it\'s in.'));
    else if (v.status === 'failed') out.push(h('div', { class: 'kb-now' }, h('span', {}, 'Not fetched'), v.why || '?', h('span', { class: 'm' }, 'Download it and drop it in the chat, or ask Varys to try again.')));
    else {
      out.push(h('div', { class: 'kb-strip' },
        h('span', {}, h('b', {}, 'Saved ' + (v.saved_day || '')), v.saved_by ? 'by ' + v.saved_by : ''),
        h('span', {}, h('b', {}, (v.words || 0).toLocaleString() + ' words'), [v.pages ? v.pages + ' pages' : '', v.sections ? v.sections + ' sections' : ''].filter(Boolean).join(' · ')),
        h('span', {}, h('b', {}, 'A copy of ' + (v.saved_day || '')), v.why ? v.why : 'Fetch again if the original changed')));
    }
    const about = (v.about || []), tasks = (v.tasks || []);
    if (about.length || tasks.length) out.push(h('div', { class: 'kb-sec' }, h('h3', {}, 'About'), h('div', { class: 'kb-links' },
      about.map(a => h('button', { type: 'button', onclick: () => showPage(a.slug) }, a.name)),
      tasks.map(t => h('button', { type: 'button', onclick: () => { if (opts.open) { dlg.close(); opts.open(t); } } }, '#' + t + ' '))),
      v.path ? h('div', { class: 'kb-path' }, v.path) : null));
    let text = null;
    if (v.text) {
      let body = String(v.text).replace(/^\s*<!--[\s\S]*?-->\s*$/gm, '');
      const first = body.match(/^\s*#\s+(.+)\n/);  // its own title line repeats the heading above
      if (first && first[1].trim() === v.title) body = body.slice(first[0].length);
      text = mdLite(body);
      text.classList.add('kb-doc-text');
      text.querySelectorAll('p, li, h3, h4, h5, h6, td, th, blockquote').forEach(e => e.setAttribute('dir', 'auto'));  // Urdu reads right to left
      out.push(text);
    }
    main.replaceChildren(...out);
    main.scrollTop = 0;
    if (text && find) {
      const first = markIn(text, find);
      if (first) first.scrollIntoView({ block: 'center' });
    }
  }

  async function open(slug, o) {
    opts = { ...opts, ...(o || {}) };
    css();
    if (!dlg) {
      dlg = h('dialog', { class: 'kb-page', id: 'kb-page', 'aria-label': 'People, projects and decisions' });
      document.body.append(dlg);
      dlg.addEventListener('close', () => { if (/^#(people|project|decision)/.test(location.hash)) history.replaceState(null, '', location.pathname + location.search); });
    }
    try { await load(); } catch (e) { toast('Couldn\'t read the knowledge base: ' + e.message, true); return; }
    if (opts.tab) tab = opts.tab;
    let doc = null;
    if (slug === 'docs' || (slug && slug.startsWith('docs/'))) { tab = 'docs'; doc = slug.slice(5) || null; slug = null; }
    sel = slug; dlg.classList.remove('showing');
    render();
    if (!dlg.open) dlg.showModal();
    if (doc) showDoc(doc); else if (slug) showPage(slug); else setHash(null, tab === 'docs' ? 'docs' : null);
  }

  GF.kbView = { open };
})();
