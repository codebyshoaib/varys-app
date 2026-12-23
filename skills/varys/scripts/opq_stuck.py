"""opq_stuck — when a session is stopped on something only the operator can pass (#453, #43).

And 24 Dec, after
eleven delete prompts nobody saw: "when varys need my approval it should come on the app here". A Claude Code prompt exists
in two places only: the session's screen, and `"status": "waiting"` in its session file. Both are read here, for Varys, the
workers, the planners and the back office:

  look(session)     {"waiting": {...}}   a prompt is up: what it wants in plain words (text), the options as buttons, the
                                         calls of the same tool that wait behind it (batch, more); kind "unknown" when the
                                         session waits and its screen can't be read as a prompt: its masked last lines
                    {"working": {...}}   busy for a long while: what it is doing and for how long
                    None                 neither (or the session isn't up)
  prompts(con)      every session of ours on a prompt now, with its task (the Docket, the task's page, the phone)
  answer(...)       press an option of the prompt that is on the screen now. The sig of what the reader saw has to match, so a
                    late tap never answers the next prompt. The marker is moved with the arrow keys and the marked line read
                    back before Enter: "No" may come first, and a digit does nothing in the lists without numbers
  answer_all(...)   Yes to the listed calls of one tool, one prompt at a time; anything else that comes up stops it
  waiting(session)  True while a prompt is up: nothing is typed into the session meanwhile (opq.type_into), because Enter
                    would answer the prompt

Only the operator's own tap or words get here (varys-ui); the gate keeps every session from calling it (gate_rules).
Nothing here is specific to a project: it reads Claude Code's own prompts and its own status lines. Tested on real screens:
tests/screens-2.1.357/.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

import opq
import sessions  # noqa: E402  (the session tools' module: opq puts their folder on the path)

WORK_MIN = 3          # minutes busy before "working: …" shows (STUCK_WORK_MIN)
CACHE_SECS = 1.0      # a screen is read at most once a second per session (the chat polls every 2.5 s, from every tab)
PUSH_AFTER = 0        # seconds a dialog stands before the phone is told (STUCK_PUSH_AFTER); #43: at once, when it isn't on their screen
STILL = 20.0          # seconds a screen with no prompt box stands still before it counts as "waiting on something" (#43)
STILL_WAITING = 2.0   # … when the session itself says it waits: only as long as a redraw takes
PROMPTS_TTL = 2.0     # prompts() looks at the sessions at most this often, however many pages ask
_cache: dict = {}
_busy_since: dict = {}

_ANSI = re.compile(r"\x1b\[[0-9;:?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_BOX = "│┃|╭╮╰╯┌┐└┘"
_SOLID = re.compile(r"^[─━═]{10,}(?: [^─━═]{1,80} [─━═]+)?$")  # a dialog's top edge, and the line under it (with a session's name in it)
_RULE = re.compile(r"^[\s─━═╌╍\-_]{10,}$|^[─━═]{3,}.*[─━═]{3,}$")
_MARK = "❯›➤▶"
_OPT = re.compile(rf"^(?P<pre>\s*(?:[{_MARK}>]\s*)?)(?P<n>\d{{1,2}})(?P<dot>[.)]\s+)(?P<label>\S.*?)\s*$")
_MARKED = re.compile(rf"^(?P<pre>\s*[{_MARK}]\s+(?:[✔✓]\s+)?)(?P<label>\S.*?)\s*$")
_BOXED = re.compile(r"^\[(?P<on>.)\]\s")  # a list with boxes to tick
_FOOT = re.compile(r"(?:enter|esc|escape|return|space)\b[^\n]{0,24}\bto\b[^\n]{0,24}(?:select|confirm|cancel|exit|continue|submit|go back|choose|reject|toggle)"
                   r"|press enter|esc to (?:cancel|exit)", re.I)
# an option that stops the asking from then on: never offered in the app (the operator, #43: "never a permanent 'don't ask again'")
_FOREVER = re.compile(r"don.?t ask again|always (?:allow|approve)|all future|switch to (?:auto|accept|bypass)|for this session|for all\b", re.I)
_YES = re.compile(r"^(?:yes|allow|approve|proceed|accept|use this mcp server)\b", re.I)
_NO = re.compile(r"^(?:no|deny|decline|reject|cancel|don.?t|continue without)\b", re.I)
_SPIN = re.compile(r"^\s*[✻✽✶✳✢·*✦⏺●◐◑◒◓]?\s*\S.*?[…]\s*\((?:(?P<h>\d+)h\s*)?(?:(?P<m>\d+)m\s*)?(?P<s>\d+)s\b")
_TOOL = re.compile(r"^\s*[●⏺]\s+(?P<what>\S.*?)(?:\s+·\s+(?P<t>(?:\d+h\s*)?(?:\d+m\s*)?\d+s))?\s*$")
_TOOL_NOW = re.compile(r"…\s*$|·\s+(?:\d+h\s*)?(?:\d+m\s*)?\d+s\s*$")


def _clean(s: str) -> str:
    s = _ANSI.sub("", s).replace(" ", " ").rstrip()
    t = s.strip()
    while t and t[0] in _BOX:
        t = t[1:].lstrip()
    while t and t[-1] in _BOX:
        t = t[:-1].rstrip()
    return t


def _secs(txt: str | None) -> int:
    if not txt:
        return 0
    n = 0
    for v, u in re.findall(r"(\d+)\s*([hms])", txt):
        n += int(v) * {"h": 3600, "m": 60, "s": 1}[u]
    return n


def _is_rule(s: str) -> bool:
    s = s.strip()
    return bool(s) and (bool(_RULE.match(s)) or bool(opq._RULE.fullmatch(s)))  # opq's: a rule with a session's name in it


def _rows(screen: str) -> list[str]:
    """The screen's lines without colours, with their indentation (a box's edge counts as a space), blank ends cut."""
    out = []
    for ln in screen.splitlines():
        t = _ANSI.sub("", ln).replace("\u00a0", " ").expandtabs(8).rstrip()
        m = re.match(rf"^([\s{_BOX}]*)(.*)$", t)
        t = " " * len(m[1]) + m[2] if m[2] else ""
        while t and t[-1] in _BOX:
            t = t[:-1].rstrip()
        out.append(t)
    while out and not out[-1]:
        out.pop()
    return out


def _col(s: str) -> int:
    return len(s) - len(s.lstrip())


def _solid(s: str) -> bool:
    return bool(_SOLID.match(s.strip()))


def _prompt_box(rows: list[str]) -> bool:
    """The ordinary prompt is on this screen (a ❯ right under a full rule): the session can be typed to, so nothing is asked."""
    return any(rows[i].lstrip().startswith("❯") and _solid(rows[i - 1]) for i in range(max(1, len(rows) - 40), len(rows)))


def _numbered(rows: list[str]) -> list[dict] | None:
    """The last run of options numbered 1, 2, … in order (a description or the rest of a long label may sit between two)."""
    hits = [(i, m) for i, ln in enumerate(rows) if (m := _OPT.match(ln))]
    for end in range(len(hits) - 1, -1, -1):
        run = [hits[end]]
        for pos in range(end - 1, -1, -1):
            i, m = hits[pos]
            gap = rows[i + 1:run[-1][0]]
            if int(m["n"]) != int(run[-1][1]["n"]) - 1 or len(gap) > 8 or any(_is_rule(x) for x in gap):
                break
            run.append((i, m))
        run.reverse()
        if int(run[0][1]["n"]) == 1 and len(run) >= 2:
            return [{"at": i, "col": m.start("label"), "label": m["label"], "selected": any(c in m["pre"] for c in _MARK + ">")} for i, m in run]
    return None


def _unnumbered(rows: list[str], width: int) -> list[dict] | None:
    """A list without numbers: the marked row, and the rows above and below it whose words start in the same column. The
    footer that names the keys has to be the screen's last words, or this is only a line that starts with ❯."""
    if not rows or not _FOOT.search(rows[-1]):
        return None
    at = next((i for i in range(len(rows) - 1, 0, -1) if _MARKED.match(rows[i])), None)
    if at is None or _solid(rows[at - 1]):
        return None
    m = _MARKED.match(rows[at])
    col = m.start("label")

    def option(i, label, sel):
        return {"at": i, "col": col, "label": label, "selected": sel}
    out = [option(at, m["label"], True)]
    for way in (-1, 1):
        i = at + way
        while 0 <= i < len(rows) and rows[i] and _col(rows[i]) >= col and not _is_rule(rows[i]):
            if _col(rows[i]) == col and not _runs_on(rows[i - 1], rows[i], width):
                out.append(option(i, rows[i].strip(), False))
            i += way
    out.sort(key=lambda o: o["at"])
    return out if len(out) >= 2 else None


def _runs_on(above: str, line: str, width: int) -> bool:
    """`line` is the rest of `above`: its first word wouldn't have fitted there."""
    first = (line.split() or [""])[0]
    return bool(above.strip()) and len(above) + 1 + len(first) > width


def parse(screen: str | None) -> dict | None:
    """A prompt on this screen: {heading, prompt, question, options: [{n, label, desc, selected, role, forever, box}], selected,
    hint, keys, sig}, or None. n counts the options from the top, whether or not the screen numbers them. A prompt is a list
    with a marker (or a footer that names Enter / Esc) at the foot of the screen, with no prompt box; a list in a reply, or
    one typed into the prompt box, is not."""
    if not screen:
        return None
    rows = _rows(screen)
    if not rows or _prompt_box(rows):
        return None
    width = max([len(r) for r in rows if _is_rule(r)] or [max(len(r) for r in rows)])
    while rows and (not rows[-1] or _solid(rows[-1])):  # #43: a named session has a rule with its name under the footer
        rows.pop()
    if not rows:
        return None
    opts = _numbered(rows)
    if opts:  # the list has to be what the screen ends with: words after it mean it is scrollback
        tail = [r for r in rows[opts[-1]["at"] + 1:] if r]
        foot = " ".join(x.strip() for x in tail)
        ends = bool(tail and _FOOT.search(tail[-1]))
        if (len(tail) > 3 and not ends) or (_FOOT.search(foot) and not ends) or len(tail) > 14 or not (ends or any(o["selected"] for o in opts)):
            opts = None
        elif not ends and _solid(rows[opts[0]["at"] - 1] if opts[0]["at"] else ""):
            opts = None
    opts = opts or _unnumbered(rows, width)
    if not opts:
        return _parse_keys_only([r.strip() for r in rows])
    # what stands under an option: the rest of its label, its description, or (a list with boxes) the button that goes on
    ticks = any(_BOXED.match(o["label"]) for o in opts)
    extra = None
    end = opts[-1]["at"]
    for k, o in enumerate(opts):
        stop = opts[k + 1]["at"] if k + 1 < len(opts) else len(rows)
        desc, prev = [], rows[o["at"]]
        for i in range(o["at"] + 1, stop):
            r = rows[i]
            if not r or _is_rule(r):
                break
            m = _MARKED.match(r)
            if m and ticks:
                extra = {"at": i, "col": o["col"], "label": m["label"], "selected": True}
                break
            if _col(r) < o["col"]:
                break
            if ticks and k + 1 == len(opts) and _col(r) == o["col"] and not _runs_on(prev, r, width):
                extra = {"at": i, "col": o["col"], "label": r.strip(), "selected": False}
                break
            if not desc and _runs_on(prev, r, width):
                o["label"] += " " + r.strip()
            else:
                desc.append(r.strip())
            prev, end = r, i
        o["desc"] = " ".join(desc)
    if extra:
        opts.append({**extra, "desc": ""})
        end = extra["at"]
    # from the prompt's top edge down to the options
    region = []
    first = opts[0]["at"]
    for r in reversed(rows[:first]):
        if _solid(r):
            break
        region.append(r.strip())
        if len(region) >= 60:
            break
    else:  # no top edge on the screen: the last lines before the options
        full = [x for x in region if x]
        region = region[:region.index(full[13]) + 1] if len(full) > 14 else region
    region.reverse()
    foot = " ".join(r.strip() for r in rows[end + 1:] if r and not _is_rule(r))
    return _built("dialog", region, opts, foot)


def _built(kind: str, region: list[str], opts: list[dict], foot: str) -> dict:
    words = [x for x in region if x and not _is_rule(x)]
    options = []
    for n, o in enumerate(opts, 1):
        label = re.sub(r"\s+", " ", o["label"]).strip()
        forever = bool(_FOREVER.search(label))
        box = _BOXED.match(label)
        options.append({"n": n, "label": opq.mask(label)[:200], "desc": opq.mask(o.get("desc") or "")[:200], "selected": bool(o["selected"]),
                        "forever": forever, "box": None if not box else box["on"] not in " _",
                        "role": None if forever or box else "yes" if _YES.match(label) else "no" if _NO.match(label) else None})
    question = next((x for x in reversed(words) if x.endswith("?")), "Send these answers?" if options and options[0]["label"] == "Submit answers"
                    else words[0] if words else "")
    keys = ["Escape"] if re.search(r"\besc", foot, re.I) or any(re.search(r"\(esc\)", o["label"], re.I) for o in options) else []
    sel = next((o["n"] for o in options if o["selected"]), None)
    d = {"kind": kind, "heading": opq.mask(words[0])[:120] if words else "", "prompt": opq.mask("\n".join(words))[-1600:], "question": opq.mask(question)[:300],
         "options": options, "selected": sel, "hint": opq.mask(foot)[:200], "keys": keys}
    # everything the prompt says, so two deletes in a row differ by their page's name (#43); not the marker, not the key hints
    raw = "\x00".join([question, *words, *(f"{o['n']}:{o['label']}" for o in options)])
    d["sig"] = hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:12]
    d["_text"] = "\n".join(words)  # unmasked, to find the call it is about (_about takes it out again)
    return d


def _parse_keys_only(lines: list[str]) -> dict | None:
    """A prompt with no options (a confirm, a free-text answer): its footer names the keys."""
    tail = [ln for ln in lines[-8:] if ln]
    if not tail or not re.search(r"(?:enter|return)\b[^\n]{0,24}\bto\b[^\n]{0,24}(?:confirm|continue|select|submit)|press enter", tail[-1], re.I):
        return None  # the footer is the last line of a prompt: words after it mean the prompt is behind us
    body = []
    for ln in reversed(lines[:-1]):
        if _is_rule(ln) and body:
            break
        if ln:
            body.append(ln)
        if len(body) >= 12:
            break
    body.reverse()
    d = _built("keys", body, [], tail[-1])
    d["question"] = d["question"] or opq.mask(tail[-1])[:300]
    d["keys"] = ["Enter", *d["keys"]]
    return d


def working(screen: str | None) -> dict:
    """What the busy session is doing, from its screen: {doing, tool_s, turn_s}. The spinner line's "(7m 7s · …)" is the
    turn; a tool line's "· 8s" is that tool. Either may be missing (0 / '')."""
    out = {"doing": "", "tool_s": 0, "turn_s": 0}
    if not screen:
        return out
    lines = [_clean(ln) for ln in screen.splitlines()][-60:]
    for ln in reversed(lines):
        m = _SPIN.match(ln)
        if m and not out["turn_s"]:
            out["turn_s"] = int(m["h"] or 0) * 3600 + int(m["m"] or 0) * 60 + int(m["s"] or 0)
            break
    for ln in reversed(lines):
        m = _TOOL.match(ln)
        if m and _TOOL_NOW.search(ln):
            out["doing"] = opq.mask(re.sub(r"\s*[…]+\s*$", "", m["what"]).strip())[:120]
            out["tool_s"] = _secs(m["t"])
            break
    if not out["doing"]:
        for ln in reversed(lines):
            if ln.startswith("⎿") and "$ " in ln:  # the command a shell tool is running
                out["doing"] = "running " + opq.mask(ln.split("$ ", 1)[1].strip())[:90]
                break
    return out


_BG = re.compile(r"ctrl\+b(?P<twice>\s+ctrl\+b)?(?P<tail>[^\n]{0,24}?)\bto run in (?:the )?background", re.I)


def background_hint(screen: str | None) -> int | None:
    """#453: a step that can be moved to the background says so on the screen ("ctrl+b to run in background"; in tmux
    "ctrl+b ctrl+b (twice) to run in background"). How many times Ctrl+B is pressed for it (1 or 2), or None when no step shows it."""
    if not screen:
        return None
    for ln in reversed([_clean(x) for x in screen.splitlines()][-40:]):
        m = _BG.search(ln)
        if m:
            return 2 if m["twice"] or "twice" in (m["tail"] or "").lower() else 1
    return None


def to_background(session: str = opq.GODFATHER) -> tuple[bool, str]:
    """Press Ctrl+B (as many times as the screen's hint says) to move the step that is running to the background: the session
    carries on, the step keeps running. Only while the screen offers it: with no such hint nothing is pressed."""
    forget(session)
    if session not in opq.open_sessions():
        return False, "Varys isn't running"
    scr = sessions.read(session, colours=False)
    if parse(scr):
        return False, "Varys is waiting on a prompt: answer that first"
    n = background_hint(scr)
    if not n:
        return False, "nothing that is running can be moved to the background right now"
    for i in range(n):
        sessions.keys(session, "C-b")
        if i + 1 < n:
            time.sleep(0.15)
    time.sleep(0.3)
    forget(session)
    return True, "moved to the background"


def _screen(session: str) -> str | None:
    hit = _cache.get(session)
    if hit and time.time() - hit[0] < CACHE_SECS:
        return hit[1]
    scr = sessions.read(session, colours=False)
    _cache[session] = (time.time(), scr)
    return scr


def forget(session: str | None = None):
    """The cached screen goes (after a key was pressed)."""
    if session:
        _cache.pop(session, None)
    else:
        _cache.clear()


def work_min(cfg: dict | None = None) -> float:
    try:
        return float((cfg if cfg is not None else opq.config()).get("STUCK_WORK_MIN") or WORK_MIN)
    except (TypeError, ValueError):
        return float(WORK_MIN)


# ── what a prompt is about ────────────────────────────────────────────────────────────────────
# The screen shows a tool's raw name and arguments; the conversation file has the same call as data, and every other call
# of the batch it came in. So the words come from there, and "10 more like this" is a count, not a guess.
_NAMES = ("artifact_title", "title", "name", "subject", "summary", "file_path", "path", "channel", "query", "slug", "url", "id")
_GONE = re.compile(r"^(?:delete|purge|destroy|drop|erase|wipe)", re.I)


def _short(s, n: int = 90) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def plain(name: str, inp: dict | None) -> str:
    """A tool call as one sentence a busy person reads at a glance: "Delete the page “Plan” from claude.ai. Can't be undone.\""""
    inp = inp if isinstance(inp, dict) else {}
    name = str(name or "")

    def base(k):
        return _short(str(inp.get(k) or "").rstrip("/").rsplit("/", 1)[-1], 60)
    if name in ("Bash", "PowerShell", "Monitor"):
        out = "Run a command: " + (_short(inp.get("description")) or _short(str(inp.get("command") or "").strip().split("\n")[0]))
    elif name == "Write":
        out = "Write the file " + base("file_path")
    elif name in ("Edit", "MultiEdit"):
        out = "Change the file " + base("file_path")
    elif name == "NotebookEdit":
        out = "Change the notebook " + base("notebook_path")
    elif name == "Read":
        out = "Read the file " + base("file_path")
    elif name == "WebFetch":
        m = re.match(r"https?://([^/\s]+)", str(inp.get("url") or ""))
        out = "Open a page on " + (m[1] if m else "the web")
    elif name == "AskUserQuestion":
        qs = inp.get("questions")
        out = _short(qs[0].get("question"), 200) if isinstance(qs, list) and qs and isinstance(qs[0], dict) else "A question"
    elif name == "ExitPlanMode":
        out = "Start on the plan it wrote"
    elif name.startswith("mcp__"):
        server, _, tool = name[5:].rpartition("__")
        server = re.sub(r"^(?:plugin_)?(?:claude[-_]ai[-_])?", "", server).replace("_", " ").strip() or "a tool"
        words = re.sub(r"[_\-]+", " ", tool).strip()
        what = next((_short(inp[k], 80) for k in _NAMES if isinstance(inp.get(k), (str, int)) and str(inp[k]).strip()), "")
        if tool == "delete_artifact":
            out = f"Delete the page “{what}” from claude.ai" if what else "Delete a page from claude.ai"
        else:
            verb, _, noun = words.partition(" ")
            if noun and _GONE.match(verb):
                out = f"{verb.capitalize()} the {noun}" + (f" “{what}”" if what else "") + f" from {server}"
            else:
                out = words[:1].upper() + words[1:] + (f" “{what}”" if what else "") + f" ({server})"
        if _GONE.match(tool):
            out += ". Can't be undone."
    else:
        out = "Use the tool " + name.replace("_", " ") if name else ""
    return opq.mask(out)


def _conversation(rec: dict | None) -> Path | None:
    """The conversation file of a session, from its session file."""
    if not rec or not rec.get("sessionId") or not rec.get("cwd") or not rec.get("account"):
        return None
    p = Path(opq.account_dir(rec["account"]), "projects", re.sub(r"[^A-Za-z0-9]", "-", rec["cwd"]), rec["sessionId"] + ".jsonl")
    return p if p.exists() else None


def _calls(rec: dict | None, text: str) -> list[dict]:
    """The call this prompt is about, then the calls of the same tool that come after it: [{id, name, input}]. The call is the
    first open one whose own words are all on the prompt; with one call open, that one."""
    p = _conversation(rec)
    if not p:
        return []
    import opq_activity
    try:
        steps = opq_activity._scan(p)
    except OSError:
        return []

    def squeeze(v):
        return re.sub(r"[\s│]+", "", str(v))
    seen = squeeze(text)
    at = None
    for i, st in enumerate(steps):
        vals = [squeeze(v) for v in st["input"].values() if isinstance(v, (str, int)) and 2 < len(str(v)) <= 160]
        if vals and all(v in seen for v in vals):
            at = i
            break
    if at is None and len(steps) == 1:
        at = 0
    if at is None:
        return []
    return [steps[at]] + [x for x in steps[at + 1:] if x["name"] == steps[at]["name"]]


def _about(d: dict, rec: dict | None) -> dict:
    """The prompt with what it is about: text (plain words), code (a command, word for word), call (its id), batch ([{id, text}],
    this one first), more (how many wait behind it)."""
    text = d.pop("_text", "") or d.get("prompt") or ""
    calls = _calls(rec, text) if d["kind"] != "unknown" else []
    d["batch"] = [{"id": c["id"], "text": plain(c["name"], c["input"])} for c in calls[:60]]
    d["more"] = max(0, len(calls) - 1)
    d["call"] = calls[0]["id"] if calls else None
    d["tool"] = calls[0]["name"] if calls else None
    d["text"] = d["batch"][0]["text"] if calls and d["tool"] != "AskUserQuestion" else d["question"]
    cmd = calls[0]["input"].get("command") if calls else None
    d["code"] = opq.mask(str(cmd))[:1200] if cmd else None
    return d


# ── yes and no in the operator's own words ───────────────────────────────────────────────────
_YES_WORDS = {"yes", "y", "yeah", "yep", "yup", "ya", "ok", "okay", "sure", "yes please", "please do", "go ahead", "do it", "approve", "approved", "allow",
              "allow it", "yes do it", "yes go ahead", "haan", "han", "ji", "jee", "👍"}
_NO_WORDS = {"no", "n", "nope", "nah", "no thanks", "dont", "do not", "dont do it", "deny", "denied", "reject", "cancel", "stop", "skip", "nahi", "👎"}


def typed(text: str) -> str | None:
    """'yes' or 'no' when a message is that and nothing else, else None ("yes but keep the last one" is a message)."""
    t = re.sub(r"[.!,\s]+", " ", re.sub(r"['’]", "", str(text or "").lower())).strip()
    return "yes" if t in _YES_WORDS else "no" if t in _NO_WORDS else None


def choice(w: dict | None, word: str) -> int | None:
    """The one option a typed yes / no means, or None when it isn't clear which."""
    if not w or w.get("kind") != "dialog":
        return None
    hits = [o["n"] for o in w["options"] if o["role"] == word]
    return hits[0] if len(hits) == 1 and all(any(o["role"] == r for o in w["options"]) for r in ("yes", "no")) else None


# ── looking ──────────────────────────────────────────────────────────────────────────────────

def dialog(session: str = opq.GODFATHER) -> dict | None:
    """The prompt the session is on now, or None (also when it isn't up)."""
    if session not in opq.open_sessions():
        return None
    d = parse(_screen(session))
    if d:
        d.pop("_text", None)
    return d


def waiting(session: str = opq.GODFATHER) -> bool:
    """A prompt is up, or the session says it waits on one (its screen may be in a shape nobody knows yet)."""
    try:
        if dialog(session) is not None:
            return True
        return ((opq.claude_in(session) or {}).get("status")) == "waiting"
    except Exception:  # noqa: BLE001 — a screen that can't be read is no dialog
        return False


_still: dict = {}


def _unknown(session: str, screen: str | None, status: str, t: float) -> dict | None:
    """#43: the screen can't be read as a prompt, but the session stands on something: it says so itself, or there is no
    prompt box and nothing has moved for STILL seconds. What the operator sees is its last lines, masked."""
    rows = [r for r in _rows(screen or "") if r.strip()]
    if not rows or _prompt_box(_rows(screen or "")) and status != "waiting":
        _still.pop(session, None)
        return None
    h = hashlib.sha1("\n".join(rows).encode("utf-8", "replace")).hexdigest()[:12]
    was = _still.get(session)
    if not was or was[0] != h:
        _still[session] = was = (h, t)
    if t - was[1] < (STILL_WAITING if status == "waiting" else STILL):
        return None
    last = [r.strip() for r in rows if not _is_rule(r)][-12:]
    return {"kind": "unknown", "heading": "", "prompt": opq.mask("\n".join(last))[-1200:], "question": "It is waiting on something in the terminal",
            "options": [], "selected": None, "hint": "", "keys": [], "sig": h}


def look(session: str = opq.GODFATHER, status: str | None = None, cfg: dict | None = None, screen: str | None = None,
         now: float | None = None) -> dict | None:
    """What the chat should say about the session being stuck: {"waiting": prompt} (since: seconds it has stood), {"working":
    {doing, secs, tool_s, turn_s}} (past STUCK_WORK_MIN minutes), or None. status: the session's own ("busy", "idle" …),
    read when not given."""
    t = time.time() if now is None else now
    rec = None
    if screen is None:
        if session not in opq.open_sessions():
            _busy_since.pop(session, None)
            _still.pop(session, None)
            return None
        screen = _screen(session)
        rec = opq.claude_in(session)
        status = (rec or {}).get("status") or status
    elif status is None:
        status = (opq.claude_in(session) or {}).get("status")
    status = status or ""
    d = parse(screen) or _unknown(session, screen, status, t)
    if d:
        if d["kind"] != "unknown":
            _still.pop(session, None)
        seen = _busy_since.setdefault(("dlg", session, d["sig"]), t)
        for k in [k for k in _busy_since if isinstance(k, tuple) and k[1] == session and k[2] != d["sig"]]:
            _busy_since.pop(k, None)
        since = max(0, int(t - seen))
        at = ((rec or {}).get("statusUpdatedAt") or 0) / 1000
        if status == "waiting" and 0 < at <= t:  # the session's own clock: right also after the dashboard restarts
            since = max(since, int(t - at))
        return {"waiting": {**_about(d, rec), "since": since}}
    for k in [k for k in _busy_since if isinstance(k, tuple) and k[1] == session]:
        _busy_since.pop(k, None)
    if status != "busy":
        _busy_since.pop(session, None)
        return None
    since = _busy_since.setdefault(session, t)
    w = working(screen)
    secs = max(w["turn_s"], int(t - since))
    if secs < work_min(cfg) * 60 and w["tool_s"] < work_min(cfg) * 60:
        return None
    return {"working": {"doing": w["doing"], "secs": max(secs, w["tool_s"]), "tool_s": w["tool_s"], "turn_s": w["turn_s"]}}


def _held(session: str) -> Path:
    return opq.STATE_DIR / "held" / re.sub(r"[^\w.-]", "_", session)


def hold(session: str):
    """A message was typed into this session as a prompt came up: its Enter waits (opq.type_into)."""
    _held(session).parent.mkdir(parents=True, exist_ok=True)
    _held(session).write_text(str(time.time()))


def send_held(session: str) -> bool:
    """The Enter of such a message, once no prompt is up. The caller holds type.lock and has seen that none is."""
    f = _held(session)
    if not f.exists():
        return False
    fresh = time.time() - f.stat().st_mtime < 6 * 3600
    f.unlink(missing_ok=True)
    if not fresh or not opq.prompt_box(session):  # the session started again, or somebody sent it
        return False
    sessions.keys(session, "C-m")
    time.sleep(0.3)
    return True


def _held_ones(up, out: list[dict]):
    d = opq.STATE_DIR / "held"
    for f in (d.iterdir() if d.is_dir() else ()):
        name = next((n for n in up if _held(n) == f), None)
        if not name:
            f.unlink(missing_ok=True)
        elif not any(x["session"] == name for x in out):
            with opq.portable.locked(opq.STATE_DIR / "type.lock"):
                if not waiting(name):
                    send_held(name)


_prompts: dict = {"at": 0.0, "rows": []}
_prompts_lock = threading.Lock()


def prompts(con=None, fresh: bool = False) -> list[dict]:
    """#43: every session of ours that is on a prompt now: [{session, role, task, title, …the prompt as look() gives it}]. Varys,
    the running workers and planners, the back office and the publisher; a session of the operator's own is theirs to see.
    Cheap: a busy session's screen isn't read."""
    with _prompts_lock:
        if not fresh and time.time() - _prompts["at"] < PROMPTS_TTL:
            return _prompts["rows"]
        con = con or opq.db()
        up = opq.open_sessions()
        who = {n: None for n in (opq.GODFATHER, opq.BACKOFFICE, opq.PUBLISHER) if n in up}
        for r in con.execute("SELECT id, title, session FROM tasks WHERE session IS NOT NULL AND status IN ('running','planning') ORDER BY id"):
            if r["session"] in up:
                who[r["session"]] = r
        out = []
        for name, task in who.items():
            try:
                if (opq.claude_in(name) or {}).get("status") == "busy":
                    _still.pop(name, None)
                    continue
                w = (look(name) or {}).get("waiting")
            except Exception:  # noqa: BLE001 — one unreadable session never hides the others
                continue
            if w:
                out.append({"session": name, "role": opq.session_role(name), "task": task["id"] if task else None,
                            "title": task["title"] if task else "", **w})
        _held_ones(up, out)
        _prompts.update(at=time.time(), rows=out)
        return out


def prompts_sig() -> str:
    """Changes when a prompt comes up or goes (for the pages' stream); what prompts() last saw, never a look of its own."""
    return ",".join(f"{r['session']}:{r['sig']}" for r in _prompts["rows"])


def watched(session: str) -> bool:
    """A session the app may answer for: Varys, its back office, or a queue task's."""
    return session in (opq.GODFATHER, opq.BACKOFFICE, opq.PUBLISHER) or bool(re.match(r"^[pq]\d+-", session))


# ── answering ────────────────────────────────────────────────────────────────────────────────

def _read(session: str) -> dict | None:
    forget(session)
    d = parse(sessions.read(session, colours=False))
    if d:
        d.pop("_text", None)
    return d


def _until(session: str, ok, secs: float) -> tuple[bool, dict | None]:
    """The prompt on the screen, read until ok(prompt) or the time is up."""
    end = time.time() + secs
    while True:
        d = _read(session)
        if ok(d):
            return True, d
        if time.time() >= end:
            return False, d
        time.sleep(0.05)


def _press(session: str, sig: str, n: int, key: str = "Enter") -> tuple[bool, str]:
    """Move the marker to option n and press it. Enter only goes when the line read back from the screen is marked and is
    the option meant, on the same prompt; anything else and nothing is pressed. Claude Code drops a key that lands while a
    prompt is still being drawn (seen live on 2.1.357, the second of a batch), so a key that did nothing goes once more, and
    an Enter only while the very same call is asked: two prompts that read alike never share one tap."""
    call = ((look(session) or {}).get("waiting") or {}).get("call")
    d, dropped = _read(session), 0
    for _ in range(2 * len((d or {}).get("options") or []) + 2):
        if not d or d["sig"] != sig:
            return False, "the prompt has changed: look at it again"
        if d["selected"] == n:
            break
        at, size = d["selected"] or 1, len(d["options"])
        down = (n - at) % size
        was = d["selected"]
        sessions.keys(session, "Down" if down <= size - down else "Up")  # the lists wrap at their ends
        _, d = _until(session, lambda x: not x or x["sig"] != sig or x["selected"] != was, 1.5)
        if d and d["sig"] == sig and d["selected"] == was:
            dropped += 1
            if dropped < 3:
                continue
            return False, "the prompt didn't move to that option: nothing was pressed"
    else:
        return False, "the prompt didn't move to that option: nothing was pressed"
    label = d["options"][n - 1]["label"]

    def next_call():
        forget(session)
        w = (look(session) or {}).get("waiting") or {}
        return bool(call and w.get("call") and w["call"] != call)
    for last in (False, False, True):
        sessions.keys(session, key)
        gone, d = _until(session, lambda x: not x or x["sig"] != sig, 3 if last else 1.5)
        gone = gone or next_call()
        if gone or last or not call or key != "Enter" or not d or d["selected"] != n:
            break
    forget(session)
    if not gone:
        return False, "it was pressed, and the prompt is still there: try again, or answer it in the terminal"
    return True, label


def _say_no(session: str, words: str, more: int):
    """Claude Code ends the turn on a No (and doesn't run the rest of the batch): the session is told what was refused, so
    it carries on with the rest of its work instead of sitting there until somebody nudges it."""
    text = (f"[queue] The operator said No to: {words}" + (f" The {more} like it that waited behind it didn't run either." if more else "")
            + " Don't try it again or reach the same effect another way. Carry on with whatever doesn't need it"
            + (", and finish as your brief says." if re.match(r"^[pq]\d+-", session) else ", and say in one line what is left."))

    sid = (opq.claude_in(session) or {}).get("sessionId")

    def go():
        for _ in range(40):
            time.sleep(0.5)
            try:
                forget(session)
                if (opq.claude_in(session) or {}).get("sessionId") != sid:
                    return  # another conversation has this session's name by now
                if opq.prompt_box(session) is not None and opq.type_into(session, text):
                    return
            except Exception:  # noqa: BLE001 — it is only a courtesy; the idle nudge still comes
                return
    threading.Thread(target=go, daemon=True, name="say-no").start()


def answer(session: str, sig: str, n: int | None = None, key: str | None = None, call: str | None = None) -> tuple[bool, str]:
    """Press an option (n) or a key (Enter / Escape) of the prompt on the screen now, if it is the one the reader saw (sig, and
    the call it was about when they saw one). (True, what was pressed) or (False, why not)."""
    forget(session)
    if session not in opq.open_sessions():
        return False, "Varys isn't running" if session == opq.GODFATHER else "that session isn't running any more"
    with opq.portable.locked(opq.STATE_DIR / "type.lock"):  # a message being typed into the session finishes first
        w = (look(session) or {}).get("waiting")
        if not w or w["kind"] == "unknown":
            return False, ("Varys is" if session == opq.GODFATHER else "It is") + " no longer waiting on a prompt" if not w else "this one can only be answered in the terminal"
        if sig != w["sig"] or (call and w["call"] and call != w["call"]):
            return False, "the prompt has changed: look at it again"
        if n is not None:
            o = next((o for o in w["options"] if o["n"] == int(n)), None)
            if not o:
                return False, f"the prompt has no option {n}"
            if o["forever"]:
                return False, "that would stop it asking for good: choose Yes or No for this one"
            ok, why = _press(session, sig, int(n), "Space" if o["box"] is not None else "Enter")
        else:
            k = {"enter": "Enter", "escape": "Escape", "esc": "Escape"}.get((key or "").lower())
            if not k:
                return False, "nothing to press"
            if k == "Escape" and "Escape" not in w["keys"]:
                return False, "this prompt doesn't take Esc"
            if k == "Enter" and w["kind"] != "keys":
                return False, "choose one of the options"
            o = {"role": "no"} if k == "Escape" else {"role": None}
            sessions.keys(session, k)
            ok, _ = _until(session, lambda x: not x or x["sig"] != sig, 3)
            why = k if ok else "it was pressed, and the prompt is still there"
        forget(session)
    _prompts["at"] = 0.0
    if ok and o["role"] == "no" and w["call"]:
        _say_no(session, w["text"], w["more"])
    return ok, (f"{why}: {w['text']}" if ok and w.get("text") else why)


_batches: dict = {}


def batch(session: str) -> dict | None:
    """The allow-all running in this session: {left, of}, or None."""
    b = _batches.get(session)
    return {"left": len(b["ids"]), "of": b["of"]} if b else None


def answer_all(session: str, sig: str, ids: list[str], secs: float = 300) -> tuple[bool, str]:
    """Yes to these calls (the ones the reader was shown, by id), each on its own prompt as it comes up: the first now, the
    others in the background. Only calls of the tool on the screen; any other prompt that comes up is left for the operator."""
    w = (look(session) or {}).get("waiting") if session in opq.open_sessions() else None
    if not w or sig != w["sig"]:
        return False, "the prompt has changed: look at it again"
    known = {b["id"] for b in w["batch"]}
    ids = [i for i in ids if i in known]
    yes = choice(w, "yes")
    if not yes or w["call"] not in ids or session in _batches:
        return False, "it is already going" if session in _batches else "these can't be allowed together: answer them one by one"
    tool, b = w["tool"], {"ids": set(ids), "of": len(ids)}
    _batches[session] = b
    ok, why = answer(session, sig, yes, call=w["call"])
    b["ids"].discard(w["call"])
    if not ok or not b["ids"]:
        _batches.pop(session, None)
        return ok, why

    def go():
        end = time.time() + secs
        try:
            while b["ids"] and time.time() < end:
                time.sleep(0.25)
                forget(session)
                x = (look(session) or {}).get("waiting")
                if not x:
                    if session not in opq.open_sessions() or (opq.claude_in(session) or {}).get("status") == "idle":
                        return  # the turn ended: whatever is left never asked
                    continue
                if x["kind"] == "unknown" or not x["call"]:
                    continue
                if x["tool"] != tool or x["call"] not in b["ids"]:
                    if x["tool"] == tool and x["call"] in known - b["ids"]:
                        continue  # the one just answered, still being drawn away
                    return
                y = choice(x, "yes")
                if not y or not answer(session, x["sig"], y, call=x["call"])[0]:
                    return
                b["ids"].discard(x["call"])
        except Exception:  # noqa: BLE001 — what is left simply asks again in the app
            pass
        finally:
            _batches.pop(session, None)
            _prompts["at"] = 0.0
    threading.Thread(target=go, daemon=True, name="allow-all").start()
    return True, f"Yes to all {len(ids)}"


def span(secs: int | float) -> str:
    s = int(secs)
    return f"{s // 3600}h {s % 3600 // 60}m" if s >= 3600 else f"{s // 60}m" if s >= 120 else f"{s}s"
