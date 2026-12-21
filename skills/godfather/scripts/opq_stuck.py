"""opq_stuck — when Varys's own session is stuck on something only the operator can pass (#453).

Varys's
session had sat on a Claude Code permission dialog (a read asking the user first) and its chat looked silent on the
dashboard and the phone. The session's screen is the only place such a dialog exists, so it is read from there:

  look(session)     {"waiting": {...}}   a dialog is up: its words, the options as buttons, the keys it takes
                    {"working": {...}}   busy for a long while: what it is doing and for how long
                    None                 neither (or the session isn't up)
  answer(...)       press an option of the dialog that is on the screen now (the sig of what the reader saw has to
                    match, so a button never answers a different dialog than the one it was drawn for)
  waiting(session)  True while a dialog is up: nothing is typed into the session meanwhile (opq.type_into), because the
                    first characters of a message would answer the dialog

Nothing here is specific to a project: it reads Claude Code's own dialogs (a numbered list under a question, a footer
that says Esc / Enter) and its own status lines.
"""
from __future__ import annotations

import hashlib
import re
import time

import opq
import sessions  # noqa: E402  (the session tools' module: opq puts their folder on the path)

WORK_MIN = 3          # minutes busy before "working: …" shows (STUCK_WORK_MIN)
CACHE_SECS = 1.0      # a screen is read at most once a second per session (the chat polls every 2.5 s, from every tab)
PUSH_AFTER = 30       # seconds a dialog stands before the phone is told (STUCK_PUSH_AFTER): most are answered at the desk at once
_cache: dict = {}
_busy_since: dict = {}

_ANSI = re.compile(r"\x1b\[[0-9;:?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_BOX = "│┃|╭╮╰╯┌┐└┘"
_RULE = re.compile(r"^[\s─━═╌╍\-_]{10,}$|^[─━═]{3,}.*[─━═]{3,}$")
_OPT = re.compile(r"^\s*(?P<sel>[❯›>➤▶]\s*)?(?P<n>\d{1,2})[.)]\s+(?P<label>\S.*?)\s*$")
_FOOT = re.compile(r"(?:enter|esc|escape|return)\b[^\n]{0,24}\bto\b[^\n]{0,24}(?:select|confirm|cancel|exit|continue|submit|go back|choose)"
                   r"|press enter|esc to (?:cancel|exit|interrupt)", re.I)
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


def parse(screen: str | None) -> dict | None:
    """A dialog on this screen: {prompt, question, options: [{n, label, selected}], selected, hint, keys, sig}, or None.
    A dialog is a numbered list with the selection marker on one row (or a footer that names Enter / Esc) at the foot of the
    screen with no prompt box under it; a numbered list in a reply, or one typed into the prompt box, is not."""
    if not screen:
        return None
    lines = [_clean(ln) for ln in screen.splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    if not lines:
        return None
    # the last run of options numbered 1, 2, … in order (a description may sit between two of them, never a rule)
    hits = [(i, m) for i, ln in enumerate(lines) if (m := _OPT.match(ln))]
    best = None
    for end in range(len(hits) - 1, -1, -1):
        run = [hits[end]]
        for pos in range(end - 1, -1, -1):
            i, m = hits[pos]
            want = int(run[-1][1]["n"]) - 1
            gap = lines[i + 1:run[-1][0]]
            if int(m["n"]) != want or len(gap) > 4 or any(_is_rule(x) for x in gap):
                break
            run.append((i, m))
        run.reverse()
        if int(run[0][1]["n"]) == 1 and len(run) >= 2:
            best = run
            break
    if not best:
        return _parse_keys_only(lines)
    first, last = best[0][0], best[-1][0]
    tail = [ln for ln in lines[last + 1:] if ln]
    sel = [int(m["n"]) for _, m in best if m["sel"]]
    foot = " ".join(tail)
    # a prompt box under the list (a rule, then the status lines): a list typed into the prompt, not a dialog
    if tail and _is_rule(tail[0]) and first > 0 and _is_rule(lines[first - 1]) and not _FOOT.search(foot):
        return None
    if len(tail) > 3 or (_FOOT.search(foot) and not _FOOT.search(tail[-1])):
        return None  # more than a footer follows (output came after it): this is scrollback, not the dialog on screen
    if not sel and not _FOOT.search(foot):
        return None
    above = []
    for ln in reversed(lines[:first]):
        if _is_rule(ln):
            break
        above.append(ln)
        if len([x for x in above if x]) >= 14:
            break
    above = [x for x in reversed(above)]
    while above and not above[0]:
        above.pop(0)
    while above and not above[-1]:
        above.pop()
    prompt_lines = above[-10:]
    question = next((x for x in reversed(prompt_lines) if x.endswith("?")), prompt_lines[-1] if prompt_lines else "")
    options = []
    for _, m in best:
        label = re.sub(r"\s+", " ", m["label"]).strip()
        options.append({"n": int(m["n"]), "label": opq.mask(label)[:160], "selected": bool(m["sel"])})
    hint = opq.mask(" ".join(tail))[:200]
    keys = ["Escape"] if re.search(r"\besc", foot, re.I) or re.search(r"\(esc\)", " ".join(o["label"] for o in options), re.I) else []
    d = {"kind": "dialog", "prompt": opq.mask("\n".join(prompt_lines))[:1200], "question": opq.mask(question)[:300], "options": options,
         "selected": sel[0] if sel else None, "hint": hint, "keys": keys}
    d["sig"] = _sig(d)
    return d


def _parse_keys_only(lines: list[str]) -> dict | None:
    """A dialog with no numbered options (a confirm, a trust-this-folder question, a free-text answer): its footer names
    the keys. Only with the prompt box gone (the footer of the normal screen says "esc to interrupt" while it works)."""
    tail = [ln for ln in lines[-8:] if ln]
    foot = " ".join(tail)
    if not tail or not re.search(r"(?:enter|return)\b[^\n]{0,24}\bto\b|press enter", tail[-1], re.I):
        return None  # the footer is the last line of a dialog: words after it mean the dialog is behind us
    if not re.search(r"(?:enter|return)\b[^\n]{0,24}\bto\b[^\n]{0,24}(?:confirm|continue|select|submit)|press enter to", foot, re.I):
        return None
    if any(ln.lstrip().startswith("❯") and i and _is_rule(tail[i - 1]) for i, ln in enumerate(tail)):
        return None  # the prompt box is on screen
    body = []
    for ln in reversed(lines):
        if _is_rule(ln) and body:
            break
        if ln:
            body.append(ln)
        if len(body) >= 12:
            break
    body.reverse()
    foot_i = max((i for i, ln in enumerate(body) if _FOOT.search(ln) or re.search(r"press enter", ln, re.I)), default=len(body) - 1)
    prompt_lines = body[:foot_i]
    question = next((x for x in reversed(prompt_lines) if x.endswith("?")), prompt_lines[-1] if prompt_lines else foot)
    keys = ["Enter"] + (["Escape"] if re.search(r"\besc", foot, re.I) else [])
    d = {"kind": "keys", "prompt": opq.mask("\n".join(prompt_lines))[:1200], "question": opq.mask(question)[:300], "options": [],
         "selected": None, "hint": opq.mask(foot)[:200], "keys": keys}
    d["sig"] = _sig(d)
    return d


def _sig(d: dict) -> str:
    raw = d["question"] + "\x00" + "\x00".join(f"{o['n']}:{o['label']}" for o in d["options"]) + "\x00" + d["prompt"][-200:]
    return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:12]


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


def dialog(session: str = opq.GODFATHER) -> dict | None:
    """The dialog the session is on now, or None (also when it isn't up)."""
    if session not in opq.open_sessions():
        return None
    return parse(_screen(session))


def waiting(session: str = opq.GODFATHER) -> bool:
    try:
        return dialog(session) is not None
    except Exception:  # noqa: BLE001 — a screen that can't be read is no dialog
        return False


def look(session: str = opq.GODFATHER, status: str | None = None, cfg: dict | None = None, screen: str | None = None,
         now: float | None = None) -> dict | None:
    """What the chat should say about the session being stuck: {"waiting": dialog} (since: seconds it has stood), {"working":
    {doing, secs, tool_s, turn_s}} (past STUCK_WORK_MIN minutes), or None. status: the session's own ("busy", "idle" …),
    read when not given."""
    t = time.time() if now is None else now
    if screen is None:
        if session not in opq.open_sessions():
            _busy_since.pop(session, None)
            return None
        screen = _screen(session)
    d = parse(screen)
    if d:
        seen = _busy_since.setdefault(("dlg", session, d["sig"]), t)
        for k in [k for k in _busy_since if isinstance(k, tuple) and k[1] == session and k[2] != d["sig"]]:
            _busy_since.pop(k, None)
        return {"waiting": {**d, "since": max(0, int(t - seen))}}
    for k in [k for k in _busy_since if isinstance(k, tuple) and k[1] == session]:
        _busy_since.pop(k, None)
    if status is None:
        s = opq.claude_in(session)
        status = (s.get("status") if s else None) or ""
    if status != "busy":
        _busy_since.pop(session, None)
        return None
    since = _busy_since.setdefault(session, t)
    w = working(screen)
    secs = max(w["turn_s"], int(t - since))
    if secs < work_min(cfg) * 60 and w["tool_s"] < work_min(cfg) * 60:
        return None
    return {"working": {"doing": w["doing"], "secs": max(secs, w["tool_s"]), "tool_s": w["tool_s"], "turn_s": w["turn_s"]}}


def answer(session: str, sig: str, n: int | None = None, key: str | None = None) -> tuple[bool, str]:
    """Press an option (n) or a key (Enter / Escape) of the dialog on the screen now, if it is the one the reader saw (sig).
    (True, what was pressed) or (False, why not)."""
    forget(session)
    if session not in opq.open_sessions():
        return False, "Varys isn't running"
    d = parse(sessions.read(session, colours=False))
    if not d:
        return False, "Varys is no longer waiting on a prompt"
    if sig != d["sig"]:
        return False, "the prompt has changed: look at it again"
    if n is not None:
        if not any(o["n"] == int(n) for o in d["options"]):
            return False, f"the prompt has no option {n}"
        sessions.keys(session, str(int(n)))
        time.sleep(0.6)
        forget(session)
        d2 = parse(sessions.read(session, colours=False))
        if d2 and d2["sig"] == d["sig"]:  # the digit only moved the marker (a list that wants Enter): move it there and confirm
            at = d2["selected"] or int(n)
            step = int(n) - at
            for _ in range(abs(step)):
                sessions.keys(session, "Down" if step > 0 else "Up")
                time.sleep(0.05)
            sessions.keys(session, "Enter")
            time.sleep(0.3)
            forget(session)
        return True, f"option {n}: " + next(o["label"] for o in d["options"] if o["n"] == int(n))
    k = {"enter": "Enter", "escape": "Escape", "esc": "Escape"}.get((key or "").lower())
    if not k:
        return False, "nothing to press"
    if k == "Escape" and "Escape" not in d["keys"] and d["kind"] != "keys":
        return False, "this prompt doesn't take Esc"
    if k == "Enter" and d["kind"] != "keys":
        return False, "choose one of the options"
    sessions.keys(session, k)
    time.sleep(0.3)
    forget(session)
    return True, k


def span(secs: int | float) -> str:
    s = int(secs)
    return f"{s // 3600}h {s % 3600 // 60}m" if s >= 3600 else f"{s // 60}m" if s >= 120 else f"{s}s"
