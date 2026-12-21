// godfather-home.js — Home (#125), the classic view's first tab: the monitors. Layout A ("breaking news"): one plain morning
// line, the red cards ("for you", red only), what's new in the inboxes, then the tiles by group (value, sparkline, state,
// the usual range); a draft tile carries Approve / Change / Drop. A tile opens with its readings.
// What's new comes in one block per monitor (#225): the monitor with the newest item first; its name (it opens the tile), its group, an exact
// "N new" and its own mark seen; its items newest first (open, make a task, add to a list (#276), dismiss), 5 on a desk and 3 on a phone, then
// "N more from" it. The phone app draws the same blocks in a sheet (GF.homeView.newInto).
// Served at /home.js and loaded the first time Home opens (GF.openHome in the page), so the queue page's first load
// doesn't get heavier. Reads /api/home; its buttons POST /api/mon, which runs the same `q mon` commands Varys runs.
(function () {
  const GF = window.GF;
  const { h, post, toast } = GF;
  const STYLE = `
#home-host { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
#home-host[hidden] { display: none; }
.hm-kind { font-size: 11px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
.hm-morning { display: flex; flex-wrap: wrap; gap: 6px 16px; align-items: baseline; }
.hm-morning .txt { flex: 1 1 520px; min-width: 0; overflow-wrap: anywhere; }
.hm-red { border-color: var(--bad) !important; }
.hm-redcard { display: flex; flex-wrap: wrap; gap: 10px 16px; align-items: center; padding: 8px 0; border-top: 1px solid var(--line); }
.hm-redcard:first-of-type { border-top: 0; padding-top: 0; }
.hm-redcard .what { flex: 1 1 420px; min-width: 0; }
.hm-redcard .what b { display: block; overflow-wrap: anywhere; }
.hm-redcard .why { font-size: 13px; color: var(--muted); overflow-wrap: anywhere; }
.hm-st { font-size: 12px; font-weight: 600; display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
.hm-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; background: var(--muted); }
.hm-btns { display: flex; gap: 8px; flex-wrap: wrap; }
/* .hm-new: the phone app's sheet of new items (#225), drawn outside Home */
#home-host button, .hm-new button, .hm-dlg button { font: inherit; font-size: 13px; border: 1px solid var(--line); background: var(--panel); color: var(--ink);
  border-radius: 8px; padding: 5px 11px; min-height: 34px; cursor: pointer; }
#home-host button:hover, .hm-new button:hover, .hm-dlg button:hover { border-color: var(--accent); }
#home-host button.primary, .hm-new button.primary, .hm-dlg button.primary { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); }
#home-host button:focus-visible, .hm-new button:focus-visible, .hm-dlg button:focus-visible, .hm-dlg a:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
#home-host button.hm-link, .hm-new button.hm-link { min-height: 0; padding: 0 4px; border: 0; background: none; color: var(--accent); font-size: inherit; font-weight: inherit;
  text-transform: none; letter-spacing: 0; }
#home-host button.hm-link:hover, .hm-new button.hm-link:hover { text-decoration: underline; }
/* a gap before a heading's count, on the scene page too: it has none of the text view's panel styles (#225) */
#home-host section > h2 { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; }
#home-host section > h2 .count { color: var(--muted); font-weight: 500; font-size: min(1em, 14px); text-transform: none; letter-spacing: 0; }
.hm-pins { display: flex; flex-wrap: wrap; gap: 6px 8px; align-items: center; }
#home-host button.hm-pin { min-height: 30px; padding: 2px 11px; border-radius: 999px; max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hm-cols { display: flex; flex-wrap: wrap; gap: 14px; align-items: flex-start; }
.hm-inbox { flex: 1 1 380px; min-width: 0; }
.hm-groups { flex: 999 1 560px; min-width: 0; display: flex; flex-direction: column; gap: 14px; }
.hm-items { display: flex; flex-direction: column; gap: 8px; }
.hm-item { border: 1px solid var(--line); border-radius: 10px; padding: 9px 11px; display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; min-width: 0;
  background: var(--panel); }
.hm-item .txt { flex: 1 1 100%; font-size: 13px; overflow-wrap: anywhere; }
.hm-item .txt b { font-weight: 600; }
.hm-chip { font-size: 12px; background: var(--chip, color-mix(in srgb, var(--ink) 7%, transparent)); border-radius: 6px; padding: 1px 7px; color: var(--ink); max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hm-more { align-self: flex-start; }
/* the new items, a block per monitor (#225): a strip with its name, group, count and mark seen, then its items */
.hm-blocks { display: flex; flex-direction: column; gap: 16px; }
.hm-block { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.hm-bh { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; min-width: 0; padding: 4px 6px 4px 10px; border-radius: 8px;
  background: var(--chip, color-mix(in srgb, var(--ink) 7%, transparent)); }
#home-host .hm-bh button.hm-bname, .hm-new .hm-bh button.hm-bname { all: unset; font-size: 14px; font-weight: 600; color: var(--ink); cursor: pointer; overflow-wrap: anywhere; min-width: 0; }
#home-host .hm-bh button.hm-bname:hover, .hm-new .hm-bh button.hm-bname:hover { text-decoration: underline; }
#home-host .hm-bh button.hm-bname:focus-visible, .hm-new .hm-bh button.hm-bname:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 3px; }
.hm-bh .hm-grp { background: var(--panel); border: 1px solid var(--line); }
.hm-bn { font-size: 13px; font-weight: 600; color: var(--accent); white-space: nowrap; }
#home-host .hm-bh button.hm-seen, .hm-new .hm-bh button.hm-seen { margin-left: auto; font-size: 13px; }
.hm-bnote { font-size: 12.5px; color: var(--muted); }
.hm-newtop { display: flex; align-items: center; justify-content: space-between; gap: 10px; color: var(--muted); }
.hm-new { font-size: 15px; }
.hm-new .hm-kind, .hm-new .hm-chip, .hm-new .hm-bnote { font-size: 13px; }
.hm-new .hm-item .txt { font-size: 15px; line-height: 1.45; }
.hm-new button, .hm-new .hm-bh button.hm-seen { font-size: 15px; }
.hm-new .hm-bh button.hm-bname { font-size: 16px; }
.hm-new .hm-bn { font-size: 14px; }
.hm-tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 10px; }
.hm-tile { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; display: flex; flex-direction: column; gap: 4px;
  min-width: 0; cursor: pointer; }
.hm-tile:hover { border-color: var(--accent); }
.hm-tile.red { border-color: var(--bad); box-shadow: 0 0 0 1px var(--bad) inset; }
.hm-tile.amber { border-color: color-mix(in srgb, var(--warn) 70%, var(--line)); }
.hm-tile.draft { border: 2px dashed var(--muted); }
.hm-tile.error, .hm-tile.paused { border-style: dashed; }
#home-host .hm-tile .tname { all: unset; font-size: 12px; color: var(--muted); cursor: pointer; overflow-wrap: anywhere; line-height: 1.35; }
#home-host .hm-tile .tname:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 3px; }
.hm-tile .trow { display: flex; align-items: flex-end; justify-content: space-between; gap: 8px; min-width: 0; }
.hm-tile .trow.s { align-items: baseline; flex-wrap: wrap; }
.hm-tile .tval { font-size: 24px; font-weight: 650; letter-spacing: -.01em; font-variant-numeric: tabular-nums; white-space: nowrap; }
.hm-tile .tsub { font-size: 12px; color: var(--muted); }
.hm-tile .hm-btns { gap: 6px; }
#home-host .hm-tile .hm-btns button { min-height: 30px; padding: 3px 8px; font-size: 12px; }
.hm-spark { flex: none; overflow: visible; }
.c-normal { color: color-mix(in srgb, var(--ok) 75%, var(--ink)); } .c-normal .hm-dot { background: var(--ok); }
.c-amber { color: color-mix(in srgb, var(--warn) 62%, var(--ink)); } .c-amber .hm-dot { background: var(--warn); }
.c-red { color: var(--bad); } .c-red .hm-dot { background: var(--bad); }
.c-inbox { color: var(--accent); } .c-inbox .hm-dot { background: var(--accent); }
.c-learning, .c-draft, .c-paused, .c-error { color: var(--muted); }
.hm-setup { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-size: 13px; color: var(--muted); }
.hm-empty { color: var(--muted); font-size: 13.5px; line-height: 1.5; max-width: 640px; }
.hm-empty b { color: var(--ink); }
dialog.hm-dlg { border: 1px solid var(--line); border-radius: 14px; background: var(--panel); color: var(--ink); padding: 0;
  width: min(760px, calc(100vw - 24px)); max-height: min(860px, calc(100dvh - 32px)); overflow: auto; }
dialog.hm-dlg::backdrop { background: rgba(0, 0, 0, .4); }
.hm-dlg .hd { display: flex; align-items: center; gap: 10px; padding: 12px 16px; border-bottom: 1px solid var(--line); position: sticky; top: 0; background: var(--panel); }
.hm-dlg .hd b { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.hm-dlg .bd { padding: 14px 16px 18px; display: flex; flex-direction: column; gap: 12px; }
.hm-dlg .big { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
.hm-dlg .big .v { font-size: 30px; font-weight: 650; font-variant-numeric: tabular-nums; }
.hm-kv { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 4px 10px; font-size: 13px; }
.hm-kv .k { color: var(--muted); }
.hm-kv code { font-family: var(--mono); font-size: 12px; white-space: pre-wrap; overflow-wrap: anywhere; background: var(--chip, color-mix(in srgb, var(--ink) 7%, transparent)); padding: 2px 5px; border-radius: 4px; }
.hm-reads { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.hm-reads td { border-top: 1px solid var(--line); padding: 4px 6px; vertical-align: top; }
.hm-reads td.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.hm-reads .why { color: var(--muted); }
.hm-full { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 14px; line-height: 1.5; }
@media (max-width: 640px) {
  .hm-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .hm-tile { padding: 8px 10px; }
  .hm-tile .tval { font-size: 20px; }
  .hm-tile .hm-spark { width: 64px; height: 22px; }
  .hm-tile .trow.s .tsub { display: none; }
  #home-host button, .hm-new button, .hm-dlg button { min-height: 44px; }
  #home-host button.hm-link, .hm-new button.hm-link { min-height: 44px; min-width: 44px; display: inline-flex; align-items: center; justify-content: center; }
  #home-host .hm-bh button.hm-bname, .hm-new .hm-bh button.hm-bname { min-height: 44px; display: flex; align-items: center; flex: 1 1 100%; }
  .hm-bh { row-gap: 0; }
  #home-host .hm-tile .hm-btns button { min-height: 40px; }
  .hm-kv { grid-template-columns: minmax(0, 1fr); gap: 0 10px; }
  .hm-kv .k { margin-top: 6px; }
}`;

  const SVGNS = 'http://www.w3.org/2000/svg';
  function svg(tag, attrs, ...kids) {
    const el = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
    for (const k of kids.flat()) if (k) el.append(k);
    return el;
  }
  const CLS_STROKE = { red: 'var(--bad)', amber: 'var(--warn)', learning: 'var(--muted)', draft: 'var(--muted)', paused: 'var(--muted)', error: 'var(--muted)' };
  // a sparkline: the readings scaled into the box, the last one marked
  function spark(vals, cls, w, ht) {
    const vs = (vals || []).filter(v => v != null && isFinite(v));
    const box = svg('svg', { viewBox: `0 0 ${w} ${ht}`, width: w, height: ht, class: 'hm-spark', 'aria-hidden': 'true' });
    if (vs.length < 2) return box;
    const mx = Math.max(...vs), mn = Math.min(...vs, 0), n = vs.length - 1, pad = 2;
    const xy = vs.map((v, i) => [pad + i * (w - 2 * pad) / n, ht - pad - (v - mn) / ((mx - mn) || 1) * (ht - 2 * pad)]);
    const stroke = CLS_STROKE[cls] || 'var(--accent)';
    box.append(svg('polyline', { points: xy.map(p => p.map(x => x.toFixed(1)).join(',')).join(' '), fill: 'none', stroke, 'stroke-width': 1.8,
      'stroke-linejoin': 'round', 'stroke-linecap': 'round', 'stroke-dasharray': cls === 'error' || cls === 'paused' ? '4 3' : null }));
    const [lx, ly] = xy[xy.length - 1];
    box.append(svg('circle', { cx: lx.toFixed(1), cy: ly.toFixed(1), r: 2.4, fill: stroke }));
    return box;
  }
  const clsWord = (t) => t.cls === 'normal' ? 'c-normal' : t.cls === 'amber' ? 'c-amber' : t.cls === 'red' ? 'c-red' : t.cls === 'inbox' ? 'c-inbox' : 'c-' + t.cls;
  const stateEl = (t) => h('span', { class: 'hm-st ' + clsWord(t) }, h('span', { class: 'hm-dot', 'aria-hidden': 'true' }), t.state);
  const timeTxt = (ts) => ts ? new Date(ts * 1000).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '';
  const isToday = (ts) => ts && new Date(ts * 1000).toDateString() === new Date().toDateString();

  // newHost: the phone app's sheet of new items (#225); openBlocks: the monitors whose block shows all its items
  let host = null, newHost = null, opts = {}, data = null, sig = '', loadedAt = 0, busy = false;
  const openBlocks = new Set();
  const isPhone = () => matchMedia('(max-width: 640px)').matches;

  async function act(body, okMsg) {
    let j;
    try { j = await post('/api/mon', body); } catch (e) { j = { ok: false, error: 'Could not reach the PC' }; }
    toast(j.ok ? (okMsg || j.out || 'Done') : (j.error || 'That did not work'), !j.ok);
    if (j.ok) { await load(true); if (opts.after) opts.after(); }
    return j;
  }
  function setupMonitor() {
    const words = 'Set up a monitor for ';
    if (opts.chat && opts.chat(words)) return;
    toast('Tell Varys: "set up a monitor for …". It drafts the query, runs it once and shows you the tile before it starts.');
  }
  function change(t) {
    const words = `Change monitor #${t.id} (${t.name}): `;
    if (opts.chat && opts.chat(words)) return;
    toast(`Tell Varys: "change monitor #${t.id}: …"`);
  }

  // ── the pieces ───────────────────────────────────────────────────────────────────────────────
  function morningPanel(d) {
    if ((d.morning_at || '').toLowerCase() === 'off') return null;
    const m = d.morning;
    if (!m) return h('section', { class: 'panel hm-morning', 'aria-label': 'This morning' },
      h('span', { class: 'hm-kind' }, `${d.morning_at} · this morning`), h('span', { class: 'txt', style: 'color:var(--muted)' }, `One line about the monitors comes at ${d.morning_at}, on the for-you list too.`));
    const label = isToday(m.at) ? `${new Date(m.at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })} · this morning` : timeTxt(m.at);
    return h('section', { class: 'panel hm-morning', 'aria-label': 'This morning' }, h('span', { class: 'hm-kind' }, label), h('span', { class: 'txt' }, m.text));
  }

  function redPanel(d) {
    if (!d.red.length) return null;
    return h('section', { class: 'panel hm-red', 'aria-label': 'For you, red only' },
      h('h2', {}, h('span', {}, 'For you · red only'), h('span', { class: 'count' }, String(d.red.length))),
      d.red.map(t => h('div', { class: 'hm-redcard', 'data-id': t.id },
        h('span', { class: 'hm-st c-red' }, h('span', { class: 'hm-dot', 'aria-hidden': 'true' }), t.state.startsWith('silent') ? 'Silent' : 'Red'),
        h('div', { class: 'what' }, h('b', {}, t.red_text),
          t.why ? h('div', { class: 'why' }, t.why, h('span', { style: 'opacity:.8' }, ' (a small model\'s guess; the reading itself costs nothing)')) : null,
          t.quiet ? h('div', { class: 'why' }, 'Quiet for today: it stays here, nothing more is said.') : null),
        h('div', { class: 'hm-btns' },
          h('button', { type: 'button', class: 'primary', onclick: () => act({ action: 'task', id: t.id, priority: 'P1' }, 'A task for it is queued; a planner writes its plan') }, 'Make a task'),
          h('button', { type: 'button', onclick: () => openTile(t.id) }, 'Open the tile'),
          t.quiet ? null : h('button', { type: 'button', onclick: () => act({ action: 'quiet', id: t.id }, 'Quiet until midnight') }, 'Quiet for today')))));
  }

  // an item, in its monitor's block (its block says the monitor, so the item no longer does)
  function itemEl(it) {
    return h('div', { class: 'hm-item', 'data-item': it.id },
      h('span', { class: 'hm-kind' }, [it.who, it.at_text].filter(Boolean).join(' · ')),
      h('div', { class: 'txt' }, it.title ? h('b', {}, it.title + ' · ') : null, it.text || ''),
      h('div', { class: 'hm-btns' },
        h('button', { type: 'button', onclick: () => openItem(it.id) }, 'Open'),
        h('button', { type: 'button', class: 'primary', onclick: () => act({ action: 'item', id: it.id, sub: 'task' }, 'A task for it is queued; a planner writes its plan') }, 'Make a task'),
        h('button', { type: 'button', class: 'hm-tolist', onclick: () => toList(it) }, 'Add to a list'),
        h('button', { type: 'button', onclick: () => act({ action: 'item', id: it.id, sub: 'dismiss' }, 'Dismissed') }, 'Dismiss')));
  }

  // a monitor's new items (#225): a strip (its name opens the tile; its group; exactly how many; its own mark seen), then its
  // items newest first, 5 on a desk and 3 on a phone, then "N more from" it, which opens this block only
  function blockEl(b) {
    const all = openBlocks.has(b.id);
    const list = all ? b.items : b.items.slice(0, isPhone() ? 3 : 5);
    const more = b.count - list.length;
    return h('div', { class: 'hm-block', 'data-mon': b.id, role: 'group', 'aria-label': `${b.name}: ${b.count} new` },
      h('div', { class: 'hm-bh' },
        h('button', { type: 'button', class: 'hm-bname', title: 'Open the monitor', onclick: () => openTile(b.id) }, b.name),
        b.group ? h('span', { class: 'hm-chip hm-grp' }, b.group) : null,
        h('span', { class: 'hm-bn' }, `${b.count} new`),
        h('button', { type: 'button', class: 'hm-link hm-seen', 'aria-label': `Mark seen: ${b.name} (${b.count} new)`,
          onclick: () => act({ action: 'seen', id: b.id }, `${b.name}: marked seen`) }, 'mark seen')),
      h('div', { class: 'hm-items' }, list.map(itemEl)),
      !all && more > 0 ? h('button', { type: 'button', class: 'hm-more', onclick: () => { openBlocks.add(b.id); draw(true); } }, `${more} more from ${b.name}`)
        : more > 0 ? h('div', { class: 'hm-bnote' }, `The newest ${list.length} of ${b.count}; mark seen clears them all.`) : null);
  }
  const blocksEl = (d) => h('div', { class: 'hm-blocks' }, (d.inbox_blocks || []).map(blockEl));
  const seenAll = () => h('button', { type: 'button', class: 'hm-link hm-seen-all', onclick: () => act({ action: 'seen' }, 'All marked seen') }, 'mark all seen');

  // #276: an inbox item onto one of the running lists (its words, who, when and the monitor as the source); then it is
  // dismissed here, since the list keeps it now
  async function toList(it) {
    let j = null;
    try { j = await (await fetch('/api/lists', { cache: 'no-store' })).json(); } catch (e) { j = null; }
    const ls = ((j && j.lists) || []).filter(l => !l.archived);
    if (!ls.length) { toast('No lists yet: tell Varys "start a list of …" in the chat first', true); return; }
    const d = dialog();
    const pick = async (l) => {
      let r;
      try { r = await post('/api/lists/item', { action: 'add', list: l.slug, from_item: it.id }); } catch (e) { r = { ok: false, error: 'Could not reach the PC' }; }
      if (!r.ok) { toast(r.error || 'That did not work', true); return; }
      d.close();
      await act({ action: 'item', id: it.id, sub: 'dismiss' }, `On ${l.title} as ${r.item ? r.item.n : 'a new item'}; dismissed here`);
    };
    d.replaceChildren(
      h('div', { class: 'hd' }, h('b', {}, 'Add to which list?'), h('button', { type: 'button', onclick: () => d.close() }, 'Close')),
      h('div', { class: 'bd' }, h('div', { class: 'hm-kind' }, (it.title ? it.title + ' · ' : '') + (it.text || '').slice(0, 140)),
        h('div', { class: 'hm-btns', style: 'flex-direction:column;align-items:stretch' }, ...ls.map(l => h('button', { type: 'button', 'data-list': l.slug, onclick: () => pick(l) },
          `${l.title} (${l.counts.open} open)`)))));
    if (!d.open) d.showModal();
  }

  function inboxPanel(d) {
    const hasInbox = d.groups.some(g => g.tiles.some(t => t.kind === 'inbox'));
    const blocks = d.inbox_blocks || [];
    if (!hasInbox && !blocks.length) return null;
    return h('section', { class: 'panel hm-inbox', 'aria-label': 'New since you looked' },
      h('h2', {}, h('span', {}, 'New since you looked'), h('span', { class: 'count' }, String(d.inbox_count), d.inbox_count ? [' · ', seenAll()] : null)),
      blocks.length ? blocksEl(d) : h('div', { class: 'empty' }, 'Nothing new since you looked.'));
  }

  // the phone app's sheet (#225): the total and mark all seen, then the same blocks
  function newEls(d) {
    const n = d.inbox_count, k = (d.inbox_blocks || []).length;
    return [h('div', { class: 'hm-newtop' }, h('span', {}, n ? `${n} new from ${k} monitor${k === 1 ? '' : 's'}` : 'Nothing new since you looked.'), n ? seenAll() : null),
      n ? blocksEl(d) : null].filter(Boolean);
  }

  function tileEl(t) {
    const open = () => openTile(t.id);
    const el = h('article', { class: `hm-tile ${t.cls}`, 'data-vim-item': '', 'data-id': t.id, title: t.rule ? `${t.about ? t.about + '. ' : ''}${t.kind === 'number' ? 'Red when: ' : ''}${t.rule}` : null,
      onclick: (e) => { if (!e.target.closest('button') || e.target.classList.contains('tname')) open(); } },
      h('button', { type: 'button', class: 'tname', onclick: (e) => { e.stopPropagation(); open(); } }, t.name),
      h('div', { class: 'trow' }, h('span', { class: 'tval' }, t.value), t.kind === 'number' ? spark(t.spark, t.cls, 110, 32) : null),
      h('div', { class: 'trow s' }, stateEl(t), t.usual ? h('span', { class: 'tsub' }, t.usual) : null));
    if (t.status === 'draft') el.append(h('div', { class: 'hm-btns' },
      h('button', { type: 'button', class: 'primary', onclick: (e) => { e.stopPropagation(); act({ action: 'approve', id: t.id }, `${t.name}: on; its first reading comes within 3 minutes`); } }, 'Approve'),
      h('button', { type: 'button', onclick: (e) => { e.stopPropagation(); change(t); } }, 'Change…'),
      h('button', { type: 'button', onclick: (e) => { e.stopPropagation(); if (confirm(`Drop the draft "${t.name}"?`)) act({ action: 'rm', id: t.id }, 'Dropped'); } }, 'Drop')));
    return el;
  }

  function groupsEl(d) {
    return h('div', { class: 'hm-groups' },
      d.groups.map(g => h('section', { class: 'panel', 'aria-label': g.name, 'data-group': g.name },
        h('h2', {}, h('span', {}, g.name), h('span', { class: 'count' }, g.sum)),
        h('div', { class: 'hm-tiles' }, g.tiles.map(tileEl)))),
      h('div', { class: 'hm-setup' }, h('button', { type: 'button', class: 'primary', id: 'hm-setup', onclick: setupMonitor }, '+ Set up a monitor'),
        h('span', {}, 'or tell Varys: "set up a monitor for …". It drafts the query, runs it once and shows you the tile before it starts.')));
  }

  function emptyEl() {
    return h('section', { class: 'panel' }, h('h2', {}, 'Home'),
      h('div', { class: 'hm-empty' },
        h('p', {}, h('b', {}, 'No monitors yet. '), 'A monitor keeps an eye on one number or one inbox for you: errors in the last hour, a site being up, new reports, yesterday\'s active users. It runs on the timer as a plain query (no model), learns what normal is for each hour of the day, and tells you only when something is red.'),
        h('p', {}, 'Tell Varys what to watch, in your words. It drafts the query, runs it once and shows you the tile here; nothing runs until you approve it.'),
        h('div', { class: 'hm-btns' }, h('button', { type: 'button', class: 'primary', id: 'hm-setup', onclick: setupMonitor }, '+ Set up a monitor'))));
  }

  // #390: the pinned links, a strip above everything on the desk's Home: a chip each (an address opens in a new tab, a task in its
  // window), then "All pins" for the page. Hidden with no pins; read once and kept current as stars are pressed anywhere.
  let pinList = null;
  function pinsStrip() {
    if (!pinList || !pinList.length || !GF.openPins) return null;
    const go = (p) => { GF.pinNote(p.url, p.title); if (p.kind === 'task') { if (opts.open) opts.open(Number(p.url.slice(5))); } else GF.openLink(p.url); };
    return h('section', { class: 'hm-pins', 'aria-label': 'Pinned links' }, h('span', { class: 'hm-kind' }, 'Pinned'),
      pinList.slice(0, 8).map(p => h('button', { type: 'button', class: 'hm-pin', title: p.url, onclick: () => go(p) }, p.title)),
      h('button', { type: 'button', class: 'hm-link', onclick: () => GF.openPins({ open: opts.open }) }, pinList.length > 8 ? `All ${pinList.length} pins ›` : 'Pins ›'));
  }
  function watchPins() {
    if (watchPins.on || !GF.pinsLoad) return; watchPins.on = true;
    GF.pinsLoad().then(j => { if (j) { pinList = j.pins || []; draw(true); } });
    GF.onPins(list => { pinList = list; draw(true); });
  }
  function draw(force) {
    watchPins();
    if (!data) return;
    const s = JSON.stringify([data.morning, data.red, data.inbox_count, data.inbox_blocks, data.groups, [...openBlocks], isPhone(), (pinList || []).map(p => [p.id, p.title])]);
    if (!force && s === sig) return;
    sig = s;
    const d = data;
    const any = d.groups.length > 0;
    if (host) host.replaceChildren(...[pinsStrip(), ...(any ? [morningPanel(d), redPanel(d), h('div', { class: 'hm-cols' }, inboxPanel(d), groupsEl(d))] : [emptyEl()])].filter(Boolean));
    if (newHost) newHost.replaceChildren(...newEls(d));
  }

  async function load(force) {
    if ((!host && !newHost) || busy) return;
    if (!force && Date.now() - loadedAt < 15000) return;
    busy = true;
    try {
      const r = await fetch('/api/home', { cache: 'no-store' });
      const j = await r.json();
      if (j.error) throw new Error(j.error);
      data = j; loadedAt = Date.now();
      draw(force);
    } catch (e) {
      if (!data && host) host.replaceChildren(h('section', { class: 'panel' }, h('div', { class: 'empty' }, 'Could not read the monitors: ' + e.message)));
      if (!data && newHost) newHost.replaceChildren(h('div', { class: 'hm-bnote' }, 'Could not read the monitors: ' + e.message));
    } finally { busy = false; }
  }

  // ── a tile opened, an item opened ────────────────────────────────────────────────────────────
  let dlg = null;
  function dialog() {
    if (!dlg) {
      dlg = h('dialog', { class: 'hm-dlg', id: 'hm-dlg', 'aria-label': 'Monitor' });
      document.body.append(dlg);
    }
    return dlg;
  }
  // Home's styles: on the page once, when Home mounts or a tile opens without it (the scene's console, #139)
  function css() { if (!document.getElementById('gf-home-css')) document.head.prepend(h('style', { id: 'gf-home-css' }, STYLE)); }
  // again: a refresh after a button in it (Pause, Try it once …); it never reopens a window closed meanwhile. o: what its
  // buttons call back (open a task, after a change, the chat), when it opens from the scene rather than from Home
  async function openTile(id, again, o) {
    css();
    if (o) opts = { ...opts, ...o };
    if (again && !(dlg && dlg.open)) return;
    let j;
    try { j = await (await fetch(`/api/mon/${id}`, { cache: 'no-store' })).json(); } catch (e) { toast('Could not reach the PC', true); return; }
    if (j.error) { toast(j.error, true); return; }
    if (again && !(dlg && dlg.open)) return;
    const t = j.tile, d = dialog();
    const acts = [];
    if (t.status === 'draft') acts.push(h('button', { type: 'button', class: 'primary', onclick: async () => { if ((await act({ action: 'approve', id: t.id })).ok) d.close(); } }, 'Approve'),
      h('button', { type: 'button', onclick: async () => { const r = await act({ action: 'try', id: t.id }, 'Read once'); if (r.ok) openTile(t.id, true); } }, 'Try it once'));
    if (t.status === 'on') acts.push(h('button', { type: 'button', onclick: () => act({ action: 'run', id: t.id }, 'It reads on the next tick (within 3 minutes)') }, 'Read now'),
      h('button', { type: 'button', onclick: async () => { if ((await act({ action: 'pause', id: t.id })).ok) openTile(t.id, true); } }, 'Pause'));
    if (t.status === 'paused') acts.push(h('button', { type: 'button', onclick: async () => { if ((await act({ action: 'resume', id: t.id })).ok) openTile(t.id, true); } }, 'Resume'));
    if (t.cls === 'red') acts.push(h('button', { type: 'button', onclick: () => act({ action: 'task', id: t.id, priority: 'P1' }, 'A task for it is queued') }, 'Make a task'));
    acts.push(h('button', { type: 'button', onclick: () => { d.close(); change(t); } }, 'Change…'),
      h('button', { type: 'button', onclick: async () => { if (confirm(`Remove the monitor "${t.name}"? Its readings are kept.`) && (await act({ action: 'rm', id: t.id }, 'Removed')).ok) d.close(); } }, 'Remove'));
    const reads = j.readings.slice(0, 24);
    d.replaceChildren(
      h('div', { class: 'hd' }, h('b', {}, `${t.group ? t.group + ' · ' : ''}${t.name}`), h('button', { type: 'button', onclick: () => d.close() }, 'Close')),
      h('div', { class: 'bd' },
        h('div', { class: 'big' }, h('span', { class: 'v' }, t.value), stateEl(t), t.usual ? h('span', { class: 'tsub', style: 'color:var(--muted);font-size:13px' }, t.usual) : null),
        t.kind === 'number' && t.spark.length > 1 ? h('div', { style: 'overflow:hidden' }, spark(t.spark, t.cls, Math.min(700, innerWidth - 70), 90)) : null,
        t.why ? h('div', { class: 'why', style: 'font-size:13px' }, 'Why, a small model\'s guess: ' + t.why) : null,
        h('div', { class: 'hm-kv' },
          t.about ? [h('span', { class: 'k' }, 'Counts'), h('span', {}, t.about)] : null,
          h('span', { class: 'k' }, 'Source'), h('span', {}, t.source),
          h('span', { class: 'k' }, 'Query'), h('code', {}, j.query),
          h('span', { class: 'k' }, 'Every'), h('span', {}, `${t.when}, on the timer (no model)`),
          t.kind === 'number' ? [h('span', { class: 'k' }, 'Red when'), h('span', {}, t.rule)] : null,
          h('span', { class: 'k' }, 'Tells you'), h('span', {}, t.tell),
          h('span', { class: 'k' }, 'Last read'), h('span', {}, t.last_at ? timeTxt(t.last_at) + (t.note && t.cls === 'error' ? ` · ${t.note}` : '') : 'not yet'),
          t.next_at ? [h('span', { class: 'k' }, 'Next'), h('span', {}, timeTxt(t.next_at))] : null),
        h('div', { class: 'hm-btns' }, acts),
        j.items.length ? h('div', {}, h('div', { class: 'hm-kind', style: 'margin-bottom:6px' }, 'Items, newest first'),
          h('div', { class: 'hm-items' }, j.items.slice(0, 20).map(it => h('div', { class: 'hm-item' },
            h('span', { class: 'hm-kind' }, [it.status, it.who, it.at_text].filter(Boolean).join(' · ')),
            h('div', { class: 'txt' }, it.title ? h('b', {}, it.title + ' · ') : null, it.text))))) : null,
        reads.length ? h('div', {}, h('div', { class: 'hm-kind', style: 'margin-bottom:4px' }, 'Readings, newest first'),
          h('div', { style: 'overflow-x:auto' }, h('table', { class: 'hm-reads' }, h('tbody', {}, reads.map(r => h('tr', {},
            h('td', {}, r.at_text + (r.try ? ' · try' : '')), h('td', { class: 'n' }, r.value_text),
            h('td', {}, r.ok ? r.state : 'couldn\'t read: ' + (r.note || ''), r.why ? h('div', { class: 'why' }, 'why: ' + r.why) : null))))))) : null));
    if (!d.open) d.showModal();
  }

  async function openItem(id) {
    let j;
    try { j = await post('/api/mon', { action: 'item', id, sub: 'open' }); } catch (e) { toast('Could not reach the PC', true); return; }
    if (!j.ok) { toast(j.error || 'Could not open it', true); return; }
    const it = j.item, d = dialog();
    d.replaceChildren(
      h('div', { class: 'hd' }, h('b', {}, `${it.monitor}${it.grp ? ' · ' + it.grp : ''}`), h('button', { type: 'button', onclick: () => d.close() }, 'Close')),
      h('div', { class: 'bd' },
        h('div', { class: 'hm-kind' }, [it.who, timeTxt(it.at), it.status === 'task' && it.task_id ? `task #${it.task_id}` : null].filter(Boolean).join(' · ')),
        it.title ? h('b', {}, it.title) : null,
        h('div', { class: 'hm-full' }, it.text || ''),
        it.url ? h('a', { href: it.url, target: '_blank', rel: 'noopener noreferrer' }, 'Open where it came from') : null,
        h('div', { class: 'hm-btns' },
          it.task_id ? h('button', { type: 'button', onclick: () => { d.close(); if (opts.open) opts.open(it.task_id); } }, `Open task #${it.task_id}`)
            : h('button', { type: 'button', class: 'primary', onclick: async () => { if ((await act({ action: 'item', id: it.id, sub: 'task' }, 'A task for it is queued')).ok) d.close(); } }, 'Make a task'),
          it.status !== 'dismissed' ? h('button', { type: 'button', onclick: async () => { if ((await act({ action: 'item', id: it.id, sub: 'dismiss' }, 'Dismissed')).ok) d.close(); } }, 'Dismiss') : null)));
    if (!d.open) d.showModal();
    load(true);
  }

  GF.homeView = {
    // mount(hostEl, { open(taskId), chat(words) → bool, after() }): Home draws into hostEl from now on
    mount(el, o) {
      css();
      host = el; opts = o || {};
      return load(true);
    },
    load,
    openTile,  // openTile(monitorId[, again, opts]): that monitor's pane, over whatever is open (Home, or the scene's console)
    // newInto(el, { open(taskId), after() }): the new items, a block per monitor, drawn into el (the phone app's sheet,
    // #225) until newInto(null)
    newInto(el, o) {
      css();
      newHost = el || null;
      if (!el) return Promise.resolve();
      if (o) opts = { ...opts, ...o };
      el.classList.add('hm-new');
      if (data) { el.replaceChildren(...newEls(data)); }
      return load(true);
    },
    open: () => !!(dlg && dlg.open),
  };
})();
