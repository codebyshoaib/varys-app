"""cc_rows.py — rows of a Claude Code conversation file (.jsonl), shaped like the ones Claude Code 2.1.319 writes
(Varys's own transcript, 9 Nov 2026), with the text replaced. The chat tests build fake transcripts from these,
so a change to Claude Code's format shows up as a failing test once these copies are refreshed from a real file.

Used by test_chat_delivery.py and by chat_send_ui.mjs's stand-in Varys (fake_godfather.py)."""
from __future__ import annotations

import json
import time
import uuid as _uuid

SID = "S1"
VERSION = "2.1.319"
PASTE = '<pasted_content id="8994">\n{}\n</pasted_content id="8994">'   # how Claude Code sometimes wraps a paste


def iso(t: float | None = None) -> str:
    t = time.time() if t is None else t
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t * 1000) % 1000:03d}Z"


def wrap(text: str) -> str:
    return PASTE.format(text)


def _base(at, cwd, **extra):
    return {"parentUuid": None, "isSidechain": False, "uuid": str(_uuid.uuid4()), "timestamp": iso(at), "userType": "external",
            "entrypoint": "cli", "cwd": cwd, "sessionId": SID, "version": VERSION, "gitBranch": "HEAD", **extra}


def user_turn(text, at=None, cwd="/srv/gf"):
    """A message read as a new turn (Varys was idle, or its turn ended first)."""
    return {**_base(at, cwd), "promptId": str(_uuid.uuid4()), "type": "user", "message": {"role": "user", "content": text},
            "permissionMode": "bypassPermissions", "origin": {"kind": "human"}, "promptSource": "typed", "turnOrigin": "human"}


def tool_use(command, at=None, cwd="/srv/gf", name="Bash"):
    tid = "toolu_" + _uuid.uuid4().hex[:24]
    return {**_base(at, cwd), "type": "assistant", "message": {
        "model": "claude-opus-5-5", "id": "msg_" + _uuid.uuid4().hex[:24], "type": "message", "role": "assistant",
        "content": [{"type": "tool_use", "id": tid, "name": name, "input": {"command": command, "description": "x"}, "caller": {"type": "direct"}}],
        "stop_reason": "tool_use"}}


def tool_result(text, at=None, cwd="/srv/gf"):
    return {**_base(at, cwd), "promptId": str(_uuid.uuid4()), "type": "user", "message": {"role": "user", "content": [
        {"tool_use_id": "toolu_x", "type": "tool_result", "content": text, "is_error": False}]},
        "toolUseResult": {"stdout": text, "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}}


def said(text, at=None, cwd="/srv/gf"):
    return {**_base(at, cwd), "type": "assistant", "message": {
        "model": "claude-opus-5-5", "id": "msg_" + _uuid.uuid4().hex[:24], "type": "message", "role": "assistant",
        "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}}


def queue_op(operation, content=None, at=None, **extra):
    """enqueue (the moment Claude Code accepts a message: with its text), dequeue (read as a new turn: no text),
    remove (read mid-turn: reason absorbed_mid_turn), popAll (taken back into the prompt box)."""
    row = {"type": "queue-operation", "operation": operation, "timestamp": iso(at), "sessionId": SID}
    if content is not None:
        row["content"] = content
    if operation == "remove":
        row.update({"reason": "absorbed_mid_turn", "commandUuid": str(_uuid.uuid4()), "deliveryId": str(_uuid.uuid4())})
    row.update(extra)
    return row


def local_command(name, args="", at=None, cwd="/srv/gf"):
    """#80: a command Claude Code ran itself (typed at the desk or in the Claude app: /feedback, /rename …), as
    2.1.319 writes it: a system row naming it, then (local_output) one with what it printed. Varys never reads it."""
    return {**_base(at, cwd), "type": "system", "subtype": "local_command", "level": "info", "isMeta": False,
            "content": f"<command-name>/{name}</command-name>\n            <command-message>{name}</command-message>\n"
                       f"            <command-args>{args}</command-args>"}


def local_output(text, name="x", args="", at=None, cwd="/srv/gf"):
    return {**_base(at, cwd), "type": "system", "subtype": "local_command", "level": "info", "isMeta": False,
            "content": f"<local-command-stdout>{text}</local-command-stdout>", "commandRun": {"command": name, "args": args}}


def user_command(name, args="", at=None, cwd="/srv/gf"):
    """The same, as some commands write it (/login, /exit, a skill): a user row with the command's tags."""
    return {**_base(at, cwd), "type": "user", "message": {"role": "user", "content":
            f"<command-name>/{name}</command-name>\n            <command-message>{name}</command-message>\n"
            f"            <command-args>{args}</command-args>"}}


def user_output(text, at=None, cwd="/srv/gf"):
    return {**_base(at, cwd), "type": "user", "message": {"role": "user", "content": f"<local-command-stdout>{text}</local-command-stdout>"}}


def queued_command(prompt, at=None, cwd="/srv/gf", mode="prompt"):
    """A message read in the middle of a turn: written after the tool result where Varys picked it up,
    stamped with the time it was sent."""
    origin = {"kind": "human"} if mode == "prompt" else {"kind": "task-notification", "producer": "session-task"}
    att = {"type": "queued_command", "prompt": prompt, "source_uuid": str(_uuid.uuid4()), "delivery_id": str(_uuid.uuid4()),
           "commandMode": mode, "origin": origin, "timestamp": iso(at)}
    if mode == "prompt":
        att["humanTurn"] = True
    return {**_base(at, cwd), "attachment": att, "type": "attachment", "renderedRole": "system",
            "rendered": [{"content": "<system-reminder>\nThe user sent a new message while you were working:\n" + str(prompt)
                          + "\n\nThis is how Claude Code surfaces messages the user sends mid-turn.\n</system-reminder>"}]}


def append(path, *rows):
    """Add rows to a transcript in one write, as a reader polling it would meet them."""
    with open(path, "a") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))
