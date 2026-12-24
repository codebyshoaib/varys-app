// md.js: the one Markdown renderer of the interface (#55). The chat, a task's page (report, plan, questions, details, the
// session log, its .md files), the docs library and the docket all draw through it, so a table is a table everywhere.
//   V.md(text, opts)        a div.md with the blocks: headings, paragraphs, nested and numbered lists, task lists, quotes,
//                           tables, code blocks, rules
//   V.mdInline(text, opts)  the pieces of one line (bold, italic, struck, code, links, #N), for a place that has its own box
//   V.mdMorph(old, new)     turns one drawn tree into the other, touching only what changed: a reply still being written
//                           doesn't flash, and a table keeps its place while it grows
//   V.mdKeep(root, draw)    runs draw(), then puts back how far each wide table or code block was scrolled sideways
// opts: cls     classes for the div, "a.b"
//       breaks  a line's end is a line's end (chat); without it hard-wrapped lines flow together (.md files)
//       refs    #12 links to task 12
//       pics    "[image: …/<name>]" shows a picture attached here (/api/image/<name>)
//       mine    the operator's own words: a backslash is a backslash
//       nolink  no links (the text sits inside a link or a button)
//       live    the text is still arriving: what is half-written at its end waits, or is closed for now, and a caret shows
//       base    the folder a page's file is served from: its own pictures show, its relative links open
//
// Safe by construction: it builds DOM nodes and text, never HTML strings, so a tag in quoted mail or a web page is only
// text. Links are http(s), mailto or a task here. A picture from anywhere else is a link to it, never loaded.
"use strict";
(function () {
  const V = window.V, h = V.h;
  const DEPTH = 10;  // quotes in lists in quotes…: deeper than this is drawn as plain text
  const IMG_NAME = /^\d{8}-\d{6}-[0-9a-f]{12}\.(png|jpg)$/;
  const PIC_EXT = /\.(png|jpe?g|gif|webp)$/i;

  // ---- links ----
  // where a link may go, or null. A relative one only inside a page's own folder (opts.base)
  function hrefOf(url, o) {
    if (/^https?:\/\/[^\s]+$/i.test(url) || /^mailto:[^\s@]+@[^\s@]+$/i.test(url) || /^#\/task\/\d+$/.test(url)) return url;
    return o.base ? inBase(url, o.base) : null;
  }
  function inBase(url, base) {
    if (!url || /^[/\\#?]|^[a-z][a-z0-9+.-]*:/i.test(url)) return null;
    try {
      const root = new URL(".", new URL(base, location.origin)), u = new URL(url, root);
      return u.origin === location.origin && u.pathname.startsWith(root.pathname) ? u.pathname : null;
    } catch (e) { return null; }
  }
  function anchor(url, kids, label) {
    if (url.startsWith("#/")) return h("a", { href: url }, kids);
    return h("a", { href: url, target: "_blank", rel: "noopener noreferrer", title: label != null && label !== url ? url : null }, kids);
  }
  // a bare address without the punctuation of the sentence around it
  function bareUrl(s, i) {
    const m = /^https?:\/\/[^\s<>"“”`|]+/i.exec(s.slice(i, i + 2048));
    if (!m) return null;
    let u = m[0].split("**")[0];
    for (;;) {
      const c = u[u.length - 1];
      if (/[.,;:!?'’*~…،۔]/.test(c) || (c === ")" && u.split("(").length < u.split(")").length) || (c === "]" && !u.includes("["))) u = u.slice(0, -1);
      else break;
    }
    return /^https?:\/\/[^/]/i.test(u) ? u : null;
  }
  // "[words](address "title")" at i: {label, url, end}, or null
  function linkAt(s, i) {
    let depth = 0, j = i;
    for (const stop = Math.min(s.length, i + 1000); j < stop; j++) {
      if (s[j] === "\\") j++;
      else if (s[j] === "[") depth++;
      else if (s[j] === "]" && --depth === 0) break;
    }
    if (depth || s[j] !== "]" || s[j + 1] !== "(") return null;
    const m = /^\(\s*(?:<([^<>\n]*)>|((?:[^\s()\\]|\\.|\([^\s()]*\))*))(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?\s*\)/.exec(s.slice(j + 1, j + 3000));
    return m ? { label: s.slice(i + 1, j), url: (m[1] != null ? m[1] : m[2]).replace(/\\([()\\])/g, "$1"), end: j + 1 + m[0].length } : null;
  }

  // ---- one line's marks ----
  const PLAIN = /[^\\`*_~[!<hH#\n]+/y;
  const OPENS = /[\s([{"'“‘—–:>|*_~]/;       // what may stand before a single * or _ that opens
  const WORD = /[\p{L}\p{N}_]/u;
  const NOT_TASK = /(?:\bPR|\bMR|\bpull request|\bissue|\bedit|\bneed)\s*$/i;
  // the end of the code span that opens at i, or -1. `none` remembers a run of ticks with no partner
  function codeEnd(s, i, none) {
    const n = /^`+/.exec(s.slice(i, i + 64))[0].length;
    if (none["`" + n]) return -1;
    for (let j = i + n; (j = s.indexOf("`", j)) >= 0;) {
      let k = j; while (s[k] === "`") k++;
      if (k - j === n) return k;
      j = k;
    }
    none["`" + n] = true;
    return -1;
  }
  // where `mark` closes, looking from `from`, or -1
  function closes(s, from, mark, o, none) {
    if (none[mark]) return -1;
    const word = mark[0] === "_" || mark === "*";
    for (let j = from; j < s.length; j++) {
      const c = s[j];
      if (c === "\\" && !o.mine) { j++; continue; }
      if (c === "`") { const e = codeEnd(s, j, none); if (e > 0) j = e - 1; else while (s[j + 1] === "`") j++; continue; }
      if (c !== mark[0] || !s.startsWith(mark, j)) continue;
      if (mark.length === 1 && s[j + 1] === c) { while (s[j + 2] === c && s[j + 3] === c) j++; j++; continue; }
      if (mark.length === 2 && s[j + 2] === c && s[j + 3] !== c) continue;  // "a *b***": the last two close the bold
      if (j > from && !/\s/.test(s[j - 1]) && !(word && WORD.test(s[j + mark.length] || ""))) return j;
      j += mark.length - 1;
    }
    none[mark] = true;
    return -1;
  }
  function code(s) {
    s = s.replace(/\n/g, " ");
    return h("code", /^ .*\S.* $/.test(s) ? s.slice(1, -1) : s);
  }
  function inline(text, o, depth) {
    const s = String(text), out = [], none = {}, d = depth || 0;
    let buf = "", i = 0;
    const put = (node, end) => { if (buf) out.push(buf); buf = ""; out.push(node); i = end; };
    while (i < s.length) {
      PLAIN.lastIndex = i;
      const p = PLAIN.exec(s);
      if (p) { buf += p[0]; i += p[0].length; if (i >= s.length) break; }
      const c = s[i], before = i ? s[i - 1] : "";
      if (c === "\\" && !o.mine) {
        if (s[i + 1] === "\n") { put(h("br"), i + 2); continue; }
        if (/[\\`*_{}[\]()#+\-.!|<>~]/.test(s[i + 1] || "")) { buf += s[i + 1]; i += 2; continue; }
      } else if (c === "\n") {
        const hard = / {2,}$/.test(buf);
        buf = buf.replace(/[ \t]+$/, "");
        if (hard && !o.breaks) { put(h("br"), i + 1); continue; }
        buf += o.breaks ? "\n" : " "; i++;
        continue;
      } else if (c === "`") {
        const e = codeEnd(s, i, none);
        if (e > 0) { const n = /^`+/.exec(s.slice(i, i + 64))[0].length; put(code(s.slice(i + n, e - n)), e); continue; }
        while (s[i] === "`") { buf += "`"; i++; }
        continue;
      } else if (c === "[" || (c === "!" && s[i + 1] === "[")) {
        const img = o.pics && c === "[" && /^\[image: ([^\]\n]{1,1000})\]/.exec(s.slice(i, i + 1100));
        const name = img && img[1].trim().split("/").pop();
        if (img && IMG_NAME.test(name)) {
          buf = buf.replace(/\n$/, "");
          put(h("a.chat-pic", { href: "/api/image/" + name, target: "_blank", rel: "noopener", title: "A picture you attached" },
            h("img", { src: "/api/image/" + name, alt: "a picture you attached", loading: "lazy" })), i + img[0].length);
          if (s[i] === "\n") i++;
          continue;
        }
        const pic = c === "!", l = linkAt(s, pic ? i + 1 : i);
        if (l) { put(linked(l, pic, o, d), l.end); continue; }
      } else if (c === "<") {
        const m = /^<(https?:\/\/[^\s<>]+)>/i.exec(s.slice(i, i + 2048)), br = /^<br\s*\/?>/i.exec(s.slice(i, i + 12));
        if (m && !o.nolink) { put(anchor(m[1], m[1]), i + m[0].length); continue; }
        if (br) { put(h("br"), i + br[0].length); continue; }
      } else if ((c === "h" || c === "H") && !WORD.test(before)) {
        const u = /^https?:/i.test(s.slice(i, i + 6)) ? bareUrl(s, i) : null;
        if (u) { put(o.nolink ? u : anchor(u, u), i + u.length); continue; }
      } else if (c === "#") {
        const m = o.refs && !o.nolink && !/[\w&/#]/.test(before) && /^#(\d{1,6})(?![\p{L}\p{N}_])/u.exec(s.slice(i, i + 8));
        if (m && !NOT_TASK.test(buf.slice(-20))) { put(h("a.md-ref", { href: `#/task/${m[1]}` }, m[0]), i + m[0].length); continue; }
      } else if ((c === "*" || c === "_" || c === "~") && d < DEPTH) {
        const run = s.startsWith(c.repeat(3), i) && c !== "~" ? 3 : s[i + 1] === c ? 2 : 1;
        const mark = c.repeat(run), next = s[i + run] || "";
        const may = next && !/\s/.test(next) && next !== c && !(c === "~" && run === 1)
          && (c === "_" || run === 1 ? !before || OPENS.test(before) : true);
        const e = may ? closes(s, i + run, mark, o, none) : -1;
        if (e > 0) {
          const kids = inline(s.slice(i + run, e), o, d + 1);
          put(c === "~" ? h("del", kids) : run === 3 ? h("strong", h("em", kids)) : h(run === 2 ? "strong" : "em", kids), e + run);
          continue;
        }
        while (s[i] === c) { buf += c; i++; }
        continue;
      }
      buf += c; i++;
    }
    if (buf) out.push(buf);
    return out;
  }
  function linked(l, pic, o, d) {
    const url = l.url.trim(), to = hrefOf(url, o);
    const words = pic ? [l.label.trim() || url.split("/").pop() || "picture"] : inline(l.label, { ...o, nolink: true }, d + 1);
    if (pic && to && to.startsWith("/") && PIC_EXT.test(to)) return h("img.md-pic", { src: to, alt: l.label, loading: "lazy" });
    if (to && !o.nolink) return anchor(to, words.length ? words : url, pic ? null : l.label);
    // somewhere it can't open (a file's path, say): the words, and the place when they don't already say it
    const place = !to && url && !/^#|^[a-z][a-z0-9+.-]*:/i.test(url) && !l.label.includes(url.split("/").pop()) ? ` (${url})` : "";
    return h("span", words, place);
  }

  // ---- blocks ----
  const FENCE = /^(\s*)(`{3,}|~{3,})\s*([^`]*)$/;
  const HEAD = /^ {0,3}(#{1,6})\s+(.*)$/;
  const RULE = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
  const QUOTE = /^\s*>/;
  const DELIM = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/;
  const blank = (l) => !l.trim();
  const width = (l) => { let n = 0; for (const c of l) { if (c === " ") n++; else if (c === "\t") n += 4 - n % 4; else break; } return n; };
  const dedent = (l, n) => { const w = width(l); return w ? " ".repeat(Math.max(0, w - n)) + l.replace(/^[ \t]+/, "") : l; };
  // a list's line: how far in, its number (null for a bullet), where its words start, its words
  function itemOf(l) {
    const m = /^([ \t]*)([-*+]|(\d{1,9})[.)])(?:([ \t]+)(.*))?$/.exec(l);
    if (!m || RULE.test(l)) return null;
    const ind = width(m[1]), gap = m[4] ? width(m[4]) : 1;
    return { ind, num: m[3] != null ? Number(m[3]) : null, off: ind + m[2].length + (gap > 4 ? 1 : gap), rest: m[5] || "" };
  }
  const isDelim = (l) => l != null && l.includes("|") && l.includes("-") && DELIM.test(l);
  // a row's cells. A pipe that is escaped or inside `code` belongs to the cell
  function cells(line, plain) {
    const s = line.trim(), out = [], none = {};
    let cur = "", i = s[0] === "|" ? 1 : 0, open = true;
    while (i < s.length) {
      if (s[i] === "\\" && s[i + 1] === "|") { cur += "|"; i += 2; continue; }
      if (s[i] === "\\" && i + 1 < s.length) { cur += s[i] + s[i + 1]; i += 2; continue; }
      if (s[i] === "`" && !plain) {
        const e = codeEnd(s, i, none);
        if (e > 0) { cur += s.slice(i, e).replace(/\\\|/g, "|"); i = e; continue; }
      }
      if (s[i] === "|") { out.push(cur.trim()); cur = ""; i++; open = i < s.length; continue; }
      cur += s[i++];
    }
    if (open) out.push(cur.trim());
    return out;
  }
  const isTable = (lines, i) => lines[i].includes("|") && isDelim(lines[i + 1])
    && (/^\s*\|/.test(lines[i]) || cells(lines[i]).length === cells(lines[i + 1]).length);
  // what ends a paragraph without an empty line. A number other than 1 doesn't: "… in\n2024. Then" is a sentence
  function starts(lines, i) {
    const l = lines[i], it = itemOf(l);
    return FENCE.test(l) || HEAD.test(l) || RULE.test(l) || QUOTE.test(l) || isTable(lines, i) || !!(it && it.rest && (it.num == null || it.num === 1));
  }

  function table(lines, i, o, d) {
    const head = cells(lines[i]), n = head.length;
    const side = cells(lines[i + 1]).map(c => (/^:.*:$/.test(c) ? "center" : /:$/.test(c) ? "right" : null));
    const rows = [];
    for (i += 2; i < lines.length && !blank(lines[i]) && lines[i].includes("|"); i++) {
      let r = cells(lines[i]);
      if (r.length < n) { const p = cells(lines[i], true); if (p.length === n) r = p; }
      if (r.length > n) r = [...r.slice(0, n - 1), r.slice(n - 1).join(" | ")];  // never drop words
      while (r.length < n) r.push("");
      rows.push(r);
    }
    const cell = (tag) => (c, k) => h(tag, { dir: "auto", style: side[k] ? `text-align:${side[k]}` : null }, inline(c, o, d));
    const trs = [h("tr", head.map(cell("th"))), ...rows.map(r => h("tr", r.map(cell("td"))))];
    // a column of short words keeps them on one line; one of sentences keeps room to read (the box scrolls, not the page)
    for (let k = 0; k < n; k++) {
      const texts = trs.map(tr => tr.children[k].textContent);
      const most = texts.reduce((a, t) => Math.max(a, t.length), 0);
      const word = texts.reduce((a, t) => t.split(/[\s/-]+/).reduce((b, w) => Math.max(b, w.length), a), 0);
      // a word is only cut when it is longer than any word is (an address, a path)
      for (const tr of trs) tr.children[k].className = (most <= 14 ? "md-c1" : most <= 40 ? "md-c2" : "md-c3") + (word > 22 ? " md-cut" : "");
    }
    return [h("div.md-table", h("table", h("thead", trs[0]), h("tbody", trs.slice(1)))), i];
  }

  function list(lines, i, o, d) {
    const first = itemOf(lines[i]), base = first.ind, num = first.num != null;
    const items = [];
    const mate = (l) => { const m = itemOf(l); return m && (m.num != null) === num && m.ind <= base + 1 ? m : null; };
    let loose = false;
    for (let m; i < lines.length && (m = mate(lines[i]));) {
      const body = [m.rest];
      let cut = 0, inner = false;
      for (i++; i < lines.length;) {
        const l = lines[i];
        if (blank(l)) {
          let k = i; while (k < lines.length && blank(lines[k])) k++;
          if (k < lines.length && width(lines[k]) >= base + 2) { inner = true; while (i < k) { body.push(""); i++; } continue; }
          if (k < lines.length && mate(lines[k])) { loose = true; i = k; }
          break;
        }
        const w = width(l);
        if (w >= base + 2) { cut = cut || Math.min(m.off, w); body.push(dedent(l, cut)); i++; continue; }
        if (itemOf(l) || starts(lines, i)) break;
        body.push(l); i++;  // the item's sentence, wrapped without an indent
      }
      items.push({ body, inner });
    }
    const nodes = items.map(({ body, inner }) => {
      const box = /^\[([ xX])\](?:\s+|$)/.exec(body[0]);
      if (box) body[0] = body[0].slice(box[0].length);
      const kids = blocks(body, o, d + 1);
      if (!loose && !inner && kids[0] && kids[0].tagName === "P") kids.splice(0, 1, ...kids[0].childNodes);
      const tick = box ? h("input", { type: "checkbox", disabled: true, checked: box[1] !== " ", "aria-label": box[1] === " " ? "Not done" : "Done" }) : null;
      if (tick && kids[0] && kids[0].tagName === "P") { kids[0].prepend(tick); return h("li.md-task", { dir: "auto" }, kids); }
      return h("li" + (box ? ".md-task" : ""), { dir: "auto" }, tick, kids);
    });
    const from = num && first.num !== 1 ? first.num : null;
    return [h((num ? "ol" : "ul") + (loose ? ".md-loose" : ""), { start: from, style: from != null ? `--md-from:${from - 1}` : null }, nodes), i];
  }

  function blocks(lines, o, d) {
    const out = [];
    if (d > DEPTH) return [h("p", lines.join(o.breaks ? "\n" : " "))];
    for (let i = 0; i < lines.length;) {
      const l = lines[i];
      let m;
      if (blank(l)) { i++; continue; }
      if ((m = FENCE.exec(l))) {
        const body = [], ind = width(m[1]), end = new RegExp(`^\\s*\\${m[2][0]}{${m[2].length},}\\s*$`);
        for (i++; i < lines.length && !end.test(lines[i]); i++) body.push(ind ? lines[i].replace(new RegExp(`^[ \\t]{0,${ind}}`), "") : lines[i]);
        i++;
        out.push(h("pre", h("code", body.join("\n"))));
      } else if ((m = HEAD.exec(l))) {
        out.push(h("h" + Math.min(6, m[1].length + 2), { dir: "auto" }, inline(m[2].replace(/(^|\s+)#+\s*$/, ""), o)));
        i++;
      } else if (RULE.test(l)) { out.push(h("hr")); i++; }
      else if (QUOTE.test(l)) {
        const q = [];
        for (; i < lines.length && !blank(lines[i]); i++) {
          if (QUOTE.test(lines[i])) q.push(lines[i].replace(/^\s*> ?/, ""));
          else if (blank(q[q.length - 1]) || starts(lines, i)) break;
          else q.push(lines[i]);
        }
        out.push(h("blockquote", { dir: "auto" }, blocks(q, o, d + 1)));
      } else if (isTable(lines, i)) { const [n, j] = table(lines, i, o, d); out.push(n); i = j; }
      else if ((m = itemOf(l)) && (m.rest || itemOf(lines[i + 1] || ""))) { const [n, j] = list(lines, i, o, d); out.push(n); i = j; }
      else if (width(l) >= 4) {
        const body = [];
        for (; i < lines.length && (blank(lines[i]) || width(lines[i]) >= 4); i++) body.push(dedent(lines[i], 4));
        out.push(h("pre", h("code", body.join("\n").replace(/\s+$/, ""))));
      } else {
        const para = [l.replace(/^\s+/, "")];
        let title = false;
        for (i++; i < lines.length && !blank(lines[i]); i++) {
          if (/^ {0,3}={3,}\s*$/.test(lines[i])) { title = true; i++; break; }
          if (starts(lines, i)) break;
          para.push(o.breaks ? lines[i] : lines[i].replace(/^\s+/, ""));
        }
        const kids = inline(para.join("\n").replace(/\s+$/, ""), o);
        out.push(h(title ? "h3" : "p", { dir: "auto" }, kids));
      }
    }
    return out;
  }

  // ---- a reply still being written ----
  // Its end is often half a thing. A table's row waits for its last cell and a header for the line under it; a mark that
  // isn't closed yet is closed for now; a lone "-" or "##" waits for its words. So nothing raw shows and then jumps.
  function settle(text) {
    const lines = text.split("\n");
    let fence = null;
    for (const l of lines) {
      const m = FENCE.exec(l);
      if (!fence) { if (m) fence = m[2]; } else if (m && !m[3] && m[2][0] === fence[0] && m[2].length >= fence.length) fence = null;
    }
    let tail = lines.pop();
    if (fence) { if (!/^\s*[`~]{1,}$/.test(tail)) lines.push(tail); return lines.join("\n"); }
    let k = lines.length; while (k > 0 && !blank(lines[k - 1])) k--;
    let at = -1; for (let j = k; j + 1 < lines.length; j++) if (isTable(lines, j)) { at = j; break; }
    const last = lines[lines.length - 1] || "", inTable = at >= 0 && last.includes("|");
    if (inTable ? /^\s*\|/.test(tail) || !/^\s*\|/.test(lines[at]) : /^\s*\|/.test(tail)) {
      if (!inTable && lines.length > k && last.includes("|") && /^[\s|:-]*$/.test(tail)) lines.pop();
      return lines.join("\n");
    }
    if (!inTable && last.includes("|") && /^[\s:-]*$/.test(tail)) { lines.pop(); return lines.join("\n"); }
    if (/^\s*(?:[-*+]|\d{1,9}[.)]?|#{1,6}|>|`{1,2}|-{2,}|\*{2,}|_{1,})?\s*$/.test(tail)) return lines.join("\n");
    lines.push(close(tail));
    return lines.join("\n");
  }
  function close(line) {
    const lead = /^\s*(?:(?:>|[-*+]|\d{1,9}[.)]|#{1,6})\s+)*/.exec(line)[0];
    let s = line.slice(lead.length);
    s = s.replace(/\[image: [^\]]*$/, "").replace(/!?\[([^\]]*)(?:\]\([^)\s]*)?$/, "$1");
    const bare = s.replace(/(`+)(?!`)[\s\S]*?[^`]\1(?!`)/g, "");  // without its finished code
    if (/`/.test(bare)) return lead + (/`$/.test(s) ? s.replace(/`+$/, "") : s + /`+/.exec(bare)[0]);
    for (const m of ["**", "~~"]) {
      if ((bare.split(m).length - 1) % 2 === 0) continue;
      s = s.replace(/\s+$/, "");
      if (s.endsWith(m)) s = s.slice(0, -2);
      else s = (s.endsWith(m[0]) ? s.slice(0, -1) : s) + m;
      return lead + s;
    }
    if (/(^|[^*])\*$/.test(s) && (bare.match(/\*/g) || []).length % 2) return lead + s.slice(0, -1);
    const one = bare.replace(/\*\*/g, "");
    if (/(^|\s)\*[^\s*][^*]*$/.test(one)) return lead + s.replace(/\s+$/, "") + "*";
    return lead + s;
  }
  // the innermost last piece, where the caret blinks
  function tailOf(root) {
    let n = root;
    for (;;) {
      const e = n.lastElementChild;
      if (!e || !/^(P|UL|OL|LI|BLOCKQUOTE|PRE|H[3-6]|DIV|TABLE|TBODY|THEAD|TR|TD|TH)$/.test(e.tagName)) break;
      if (n.tagName === "LI" && n.lastChild !== e) break;
      n = e;
    }
    return n.tagName === "PRE" && n.firstElementChild ? n.firstElementChild : n;
  }

  V.md = function (text, opts) {
    const o = opts || {};
    let s = String(text == null ? "" : text).replace(/\r\n?/g, "\n");
    if (o.live) s = settle(s);
    const root = h("div.md" + (o.breaks ? ".md-breaks" : "") + (o.cls ? "." + o.cls : ""), blocks(s.split("\n"), o, 0));
    if (o.live) tailOf(root.childNodes.length ? root : (root.append(h("p", { dir: "auto" })), root)).append(h("span.chat-caret"));
    return root;
  };
  V.mdInline = (text, opts) => inline(String(text == null ? "" : text), opts || {});

  V.mdMorph = function morph(a, b) {
    if (a.isEqualNode(b)) return a;
    const same = a.nodeType === b.nodeType && a.nodeName === b.nodeName;
    if (!same) { a.replaceWith(b); return b; }
    if (a.nodeType !== 1) { a.data = b.data; return a; }
    for (const x of [...a.attributes]) if (!b.hasAttribute(x.name)) a.removeAttribute(x.name);
    for (const x of b.attributes) if (a.getAttribute(x.name) !== x.value) a.setAttribute(x.name, x.value);
    const from = [...a.childNodes], to = [...b.childNodes];
    to.forEach((n, i) => { if (i < from.length) morph(from[i], n); else a.append(n); });
    from.slice(to.length).forEach(n => n.remove());
    return a;
  };

  V.mdKeep = function (root, draw) {
    const boxes = () => [...root.querySelectorAll(".md-table, .md pre")];
    const at = new Map();
    for (const b of boxes()) if (b.scrollLeft) at.set(b.textContent, b.scrollLeft);
    draw();
    if (at.size) for (const b of boxes()) if (at.has(b.textContent)) b.scrollLeft = at.get(b.textContent);
  };
})();
