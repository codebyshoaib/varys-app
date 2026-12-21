"""opq_activity — what a Claude session is doing right now, for the chat's live line (#453).

The operator, 10 Dec: at the terminal he sees "Sending Ali a message" while a step runs, and it goes when the answer comes; on the
dashboard he saw only "Varys is working" and could not tell it from stuck. A step is a tool_use in the conversation file with no
tool_result yet, so the file says what is running and since when: no model, no hook. A new user message ends the turn, so a step
left open by an interrupt is not "running" for ever (the caller also asks only while the session is busy).

  current(path)   {label, name, secs, n}: the newest open step (n = how many are open: parallel calls), or None
  label(name, input)   the step in words: a shell command's own description, "Reading <file>", "Searching for <pattern>", an
                       MCP tool as "Send message (slack)" with its first short argument
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import opq

TAIL = 400_000          # bytes of the end of the file that are read: a step is a few lines long
_cache: dict = {}


def _short(s, n: int = 70) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _base(path) -> str:
    return os.path.basename(str(path or "").rstrip("/")) or str(path or "")


def label(name: str, inp: dict | None) -> str:
    """One step in words. Never the whole command or file: a short description a busy person reads at a glance."""
    inp = inp if isinstance(inp, dict) else {}
    name = str(name or "a tool")
    if name in ("Bash", "BashOutput", "KillShell"):
        d = inp.get("description") or str(inp.get("command") or "").strip().split("\n")[0]
        return _short(d) or "Running a command"
    if name == "Read":
        return "Reading " + _short(_base(inp.get("file_path")), 50)
    if name in ("Edit", "MultiEdit"):
        return "Editing " + _short(_base(inp.get("file_path")), 50)
    if name == "Write":
        return "Writing " + _short(_base(inp.get("file_path")), 50)
    if name == "NotebookEdit":
        return "Editing " + _short(_base(inp.get("notebook_path")), 50)
    if name in ("Grep", "Glob"):
        return "Searching for " + _short(inp.get("pattern"), 50)
    if name == "WebFetch":
        m = re.match(r"https?://([^/\s]+)", str(inp.get("url") or ""))
        return "Fetching " + (m.group(1) if m else "a page")
    if name == "WebSearch":
        return "Searching the web for " + _short(inp.get("query"), 50)
    if name in ("Agent", "Task"):
        return "Agent: " + (_short(inp.get("description") or inp.get("prompt"), 60) or "working")
    if name == "TodoWrite":
        return "Updating its to-do list"
    m = re.match(r"mcp__(.+?)__(.+)$", name)
    if m:
        server, tool = re.sub(r"^(?:plugin_)?(?:claude[-_]ai[-_])?", "", m.group(1)).replace("_", " "), m.group(2).replace("_", " ")
        arg = next((_short(v, 40) for k, v in inp.items() if isinstance(v, str) and v.strip() and k in
                    ("query", "channel", "title", "name", "slug", "text", "message", "url", "id", "sql")), "")
        return f"{tool[:1].upper()}{tool[1:]} ({server})" + (f": {arg}" if arg else "")
    return name.replace("_", " ")


def _scan(p: Path) -> list[dict]:
    """The open steps in the end of the file, oldest first: [{id, name, input, at}]."""
    st = p.stat()
    key = (st.st_size, st.st_mtime_ns, st.st_ino)
    hit = _cache.get(str(p))
    if hit and hit[0] == key:
        return hit[1]
    with open(p, "rb") as f:
        if st.st_size > TAIL:
            f.seek(st.st_size - TAIL)
            f.readline()  # the first line is cut
        raw = f.read()
    open_: dict = {}
    for line in raw.split(b"\n"):
        if b'"tool_use"' not in line and b'"tool_result"' not in line and b'"type":"user"' not in line and b'"type": "user"' not in line:
            continue
        try:
            d = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("isSidechain") or d.get("type") not in ("user", "assistant"):
            continue
        c = (d.get("message") or {}).get("content")
        blocks = [{"type": "text", "text": c}] if isinstance(c, str) else [b for b in c or [] if isinstance(b, dict)]
        if d["type"] == "assistant":
            for b in blocks:
                if b.get("type") == "tool_use" and b.get("id"):
                    open_[b["id"]] = {"id": b["id"], "name": b.get("name"), "input": b.get("input") or {}, "at": d.get("timestamp")}
        elif not d.get("isMeta"):
            results = [b.get("tool_use_id") for b in blocks if b.get("type") == "tool_result"]
            for t in results:
                open_.pop(t, None)
            if not results and any(b.get("type") == "text" and (b.get("text") or "").strip() for b in blocks):
                open_.clear()  # a new message: a new turn; what an interrupt left open is over
    out = list(open_.values())
    _cache[str(p)] = (key, out)
    while len(_cache) > 24:
        _cache.pop(next(iter(_cache)))
    return out


def current(p: Path | None, now: float | None = None) -> dict | None:
    """The step running now in this conversation file: {label, name, secs (since it began), n (steps open together)}, or None."""
    if not p:
        return None
    try:
        steps = _scan(Path(p))
    except OSError:
        return None
    if not steps:
        return None
    s = steps[-1]
    t0 = opq.iso_to_ts(s["at"]) if s.get("at") else None
    return {"label": opq.mask(label(s["name"], s["input"])), "name": s["name"], "n": len(steps),
            "secs": max(0, int((opq.now() if now is None else now) - t0)) if t0 else 0}
