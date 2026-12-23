"""opq_chat — the chat with Varys behind one small interface (#197), so the phone app and the dashboard never talk to a
model's own app, and the model behind Varys can change without them changing.

An adapter is:

  ready()          can a message be taken now (up, past starting)?
  send(text)       hand one message to Varys; False when it can't be taken now (the caller keeps it in the outbox)
  draft()          what is half-typed at the desk ('' none, None can't tell): a message never goes into a half-typed prompt
  lines(since)     the conversation as rows {id, role: you|godfather|queue|tool, text, at}, oldest first; with since (a
                   row id), only the rows after it
  state()          {"state": down|starting|idle|busy|…, "context": …}
  interrupt()      stop what Varys is doing now (the call's "stop"); the conversation stays
  live()           #312: the reply being written now, {mid, text (masked, so far), final, at, pieces}, or None
  stuck()          #453: {"waiting": {prompt, options, …}} when Varys is stopped on a dialog only the operator can pass,
                   {"working": {doing, secs}} when it has been busy a long while, else None
  answer(sig, n, key, call, ids)  press an option (or Enter / Esc) of that dialog, or Yes to the listed calls (ids): (ok, what / why not)
  background()     #453: move the step that is running to the background (Ctrl+B, as the screen's hint says): (ok, what / why not)

One implementation today, claude-code-tmux: Claude Code in the background session `varys`, read from its conversation file
(whole text blocks as they are written, not tokens). CHAT_ADAPTER picks it; an unknown name falls back to it.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime

import opq
import sessions  # noqa: E402  (the session tools' module: opq puts their folder on the path)

DEFAULT = "claude-code-tmux"

# ── a reply as it is written (#312) ─────────────────────────────────────────────────────────────
# Claude Code's `MessageDisplay` hook runs varys-live-hook with each batch of newly finished lines of an assistant
# message; it appends {mid, idx, final, delta, at} to the live file. live() joins the latest message's pieces in order.
LIVE_TAIL = 262144  # of the live file, the end is read: a reply is a few KB
LIVE_FRESH = 120    # seconds: a message whose last piece is older than this is not "being written" any more
_LIVE_CACHE: dict = {}


def live_path():
    """Where the hook writes (varys-live-hook has the same rule, standing alone): $XDG_RUNTIME_DIR/godfather/live.jsonl
    (memory, not disk), else the state folder's (a Mac)."""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{(os.getuid() if hasattr(os, "getuid") else 0)}"
    base = run if os.path.isdir(run) and sys.platform != "darwin" else str(opq.STATE_DIR)
    return os.path.join(base, "godfather", "live.jsonl")


def live_on(cfg: dict | None = None) -> bool:
    return str((cfg if cfg is not None else opq.config()).get("CHAT_LIVE") or "on").strip().lower() != "off"


def live_read(path: str | None = None, now: float | None = None) -> dict | None:
    """The latest message in the live file: {mid, text (masked), final, at, pieces}, or None (no file, nothing fresh).
    Its pieces go in idx order whatever order they arrived in (an async hook can finish out of order), from idx 0 and no
    further than the first one missing: a gap would be words in the wrong place, so the text waits for it. `final` only
    when the last piece is in and nothing before it is missing."""
    path = path or live_path()
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    hit = _LIVE_CACHE.get("k")
    if hit and hit[0] == key:
        got = hit[1]
    else:
        try:
            with open(path, "rb") as f:
                if st.st_size > LIVE_TAIL:
                    f.seek(st.st_size - LIVE_TAIL)
                    f.readline()  # the first line is cut: drop it
                raw = f.read()
        except OSError:
            return None
        msgs: dict = {}
        for line in raw.decode("utf-8", "replace").splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and isinstance(d.get("delta"), str) and d.get("mid"):
                m = msgs.setdefault(d["mid"], {"parts": {}, "at": 0.0, "order": len(msgs)})
                m["parts"][int(d.get("idx") or 0)] = (d["delta"], bool(d.get("final")))
                m["at"] = max(m["at"], float(d.get("at") or 0))
        got = None
        if msgs:
            mid, m = max(msgs.items(), key=lambda kv: (kv[1]["at"], kv[1]["order"]))
            out, n, final = [], 0, False
            while n in m["parts"]:
                text, fin = m["parts"][n]
                out.append(text)
                n += 1
                if fin:
                    final = True
                    break
            got = {"mid": mid, "text": opq.mask("".join(out)), "final": final, "at": m["at"], "pieces": n}
        _LIVE_CACHE["k"] = (key, got)
    if got is None or not got["text"].strip():
        return None
    if (time.time() if now is None else now) - got["at"] > LIVE_FRESH:
        return None
    return dict(got)


class ClaudeCodeTmux:
    name = DEFAULT

    def ready(self) -> bool:
        import opq_app
        return opq_app.godfather_ready()

    def send(self, text: str) -> bool:
        return opq.type_into(opq.GODFATHER, opq.chat_text(text))  # #80: a first "/" goes in tagged

    def draft(self) -> str | None:
        return opq.prompt_box(opq.GODFATHER)

    def lines(self, since: str | None = None, limit: int | None = 150) -> list[dict]:
        rows = opq.godfather_chat(None)
        if since:
            i = next((n for n in range(len(rows) - 1, -1, -1) if rows[n].get("id") == since), None)
            rows = rows[i + 1:] if i is not None else []
        return rows[-limit:] if limit else rows

    def state(self) -> dict:
        s = opq.claude_in(opq.GODFATHER)
        return {"state": "down" if not s else (s.get("status") or "starting"), "context": opq.godfather_context()}

    def live(self) -> dict | None:
        """#312: the reply being written now (None with CHAT_LIVE=off, no hook, or nothing fresh)."""
        return live_read() if live_on() else None

    def stuck(self, status: str | None = None) -> dict | None:
        import opq_stuck
        return opq_stuck.look(opq.GODFATHER, status=status)

    def answer(self, sig: str, n: int | None = None, key: str | None = None, call: str | None = None,
               ids: list | None = None) -> tuple[bool, str]:
        import opq_stuck
        return opq_stuck.answer_all(opq.GODFATHER, sig, ids) if ids else opq_stuck.answer(opq.GODFATHER, sig, n, key, call)

    def background(self) -> tuple[bool, str]:
        import opq_stuck
        return opq_stuck.to_background(opq.GODFATHER)

    def interrupt(self) -> bool:
        if opq.GODFATHER not in opq.open_sessions():
            return False
        return sessions.keys(opq.GODFATHER, "Escape")


# ── a reply (#297) ────────────────────────────────────────────────────────────────────────────
# A message
# that answers an earlier one carries it as one header line before the words, written here and nowhere else:
#
#   [replying to Varys 13:52: "the first 300 characters of it, on one line…"]
#   <the words>
#
# It is part of what is typed into the session, so the conversation file keeps it: every view draws it back as a quote
# above the words (godfather-common.js splitReply, the same pattern as REPLY_RE here), and Varys reads it as what is
# being answered (varys-CLAUDE.md). A task's box (one line on Varys's list) quotes less: REPLY_TASK_MAX.
REPLY_MAX = 300
REPLY_TASK_MAX = 120
# who said the quoted message, in the header's words: the operator is the one writing, so their own is "my message"
REPLY_WHO = {"you": "my message", "queue": "the queue", "office": "the back office", "worker": "the worker",
             "planner": "the planner", "brief": "the task's brief", "bot": "the bot"}
_WHEN = r"(?:[A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2} )?\d{1,2}:\d{2}"
# the header on its own line (what the chat sends), or followed by a space (a task's message, squashed onto one line)
REPLY_RE = re.compile(r'^\[replying to (?P<who>[^\n":\[\]]+?)(?: (?P<when>' + _WHEN + r'))?: "(?P<quote>[^\n]*)"\]\n')
REPLY_RE1 = re.compile(r'^\[replying to (?P<who>[^\n":\[\]]+?)(?: (?P<when>' + _WHEN + r'))?: "(?P<quote>[^\n]*?)"\](?:\s+|$)')
_TAGS = re.compile(r"^\s*\[(?:queue|voice(?: [a-z]{2})?)\]\s*")


def split_reply(text: str) -> tuple[dict | None, str]:
    """A message read back: ({who, when, text} of what it answers, the words), or (None, the text) when it answers nothing."""
    s = str(text or "")
    m = REPLY_RE.match(s) or REPLY_RE1.match(s)
    if not m:
        return None, s
    return {"who": m["who"], "when": m["when"] or "", "text": m["quote"]}, s[m.end():]


def _when(ts: float | None, now: float | None = None) -> str:
    if ts is None:
        return ""
    d, today = datetime.fromtimestamp(ts), datetime.fromtimestamp(time.time() if now is None else now)
    return f"{d:%H:%M}" if d.date() == today.date() else f"{d:%a} {d.day} {d:%b} {d:%H:%M}"


def reply_header(reply, limit: int = REPLY_MAX, cfg: dict | None = None, now: float | None = None) -> str:
    """The header line for a reply to {role, at (ISO or seconds), text, who (a person's name, role "person")}, or '' when
    there's nothing to quote. role: godfather (by its display name), you, queue, office, worker, planner, brief, bot, person.
    The quote is the message's own words (a quoted reply without its header, a poke without its tag), one line, masked,
    cut at limit characters with "…"."""
    if not isinstance(reply, dict):
        return ""
    role = str(reply.get("role") or "")
    if role == "godfather":
        who = ((cfg if cfg is not None else opq.config()).get("DISPLAY_NAME") or "Varys").strip() or "Varys"
    elif role == "person":
        who = " ".join(re.sub(r'[\[\]":\n]', " ", str(reply.get("who") or "")).split())[:40]
    else:
        who = REPLY_WHO.get(role, "")
    who = " ".join(re.sub(r'[\[\]":]', " ", who).split())
    words = split_reply(str(reply.get("text") or ""))[1]
    words = " ".join(_TAGS.sub("", words).split())
    if not who or not words:
        return ""
    words = opq.mask(words)
    if len(words) > limit:
        words = words[:limit - 1].rstrip() + "…"
    at = reply.get("at")
    ts = float(at) if isinstance(at, (int, float)) else opq.iso_to_ts(str(at)) if at else None
    when = _when(ts, now)
    return f'[replying to {who}{" " + when if when else ""}: "{words}"]'


def with_reply(text: str, reply, limit: int = REPLY_MAX, cfg: dict | None = None, now: float | None = None) -> str:
    """The words with the header of what they answer on the line before them (just the words when there's none)."""
    head = reply_header(reply, limit, cfg, now) if reply else ""
    return f"{head}\n{text}" if head else text


ADAPTERS = {DEFAULT: ClaudeCodeTmux}
METHODS = ("ready", "send", "draft", "lines", "state", "interrupt", "live", "stuck", "answer", "background")


def adapter(cfg: dict | None = None):
    name = ((cfg or opq.config()).get("CHAT_ADAPTER") or DEFAULT).strip()
    return ADAPTERS.get(name, ClaudeCodeTmux)()
