#!/usr/bin/env python3
"""slack-watch -- the Slack side of the remote-sessions Slack watcher.

Reads a Slack bot's new @mentions and DMs, and replies as the bot. Settings come from
~/.config/varys-sessions/config (SLACK_TOKEN_FILE, SLACK_OWNER_ID), or the same names in the
environment. The token lives in its own file as SLACK_BOT_TOKEN=xoxb-..., never in this script.

  slack-watch.py doctor [--owner-email you@example.com]
      check the token and the bot's scopes; with --owner-email, also find your Slack user id
  slack-watch.py check [--since HOURS] [--peek]
      new @mentions of the bot (in the channels it is in) and new DMs to it since the last
      check, then move the mark. --since looks back that many hours and leaves the mark, as
      does --peek
  slack-watch.py tell-owner --text "..."
      DM the owner as the bot (sends straight away)
  slack-watch.py reply --channel C [--thread-ts T] --text "..." [--send]
      post as the bot; a dry run unless --send

Exit codes: 0 ok, 1 setup or usage error, 2 Slack API error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

CONFIG = os.path.expanduser(os.environ.get("RS_CONFIG", "~/.config/varys-sessions/config"))
STATE = os.path.expanduser("~/.local/state/varys-sessions/slack-watch.json")
API = "https://slack.com/api"

NEEDED = [  # scope, what the watcher uses it for
    ("chat:write", "reply as the bot"),
    ("im:read", "find the DMs people send the bot"),
    ("im:history", "read those DMs"),
    ("channels:read", "list the public channels the bot is in"),
    ("channels:history", "read @mentions in those channels"),
    ("users:read", "show names instead of user ids"),
]
OPTIONAL = [
    ("groups:read", "list the private channels the bot is in"),
    ("groups:history", "read @mentions in those"),
    ("users:read.email", "find your user id from your email during setup"),
]
HINTS = {
    "invalid_auth": "the token is wrong or was revoked; copy the Bot User OAuth Token again",
    "account_inactive": "the app was uninstalled or the bot deactivated",
    "missing_scope": "the bot lacks a scope (run doctor); after adding one, reinstall the app "
                     "and copy the new token",
    "not_in_channel": "invite the bot to that channel first",
    "channel_not_found": "wrong channel id, or the bot isn't in that channel",
    "users_not_found": "no Slack user has that email",
}


def die(msg: str, code: int = 1):
    print(f"slack-watch: {msg}", file=sys.stderr)
    sys.exit(code)


def setting(key: str) -> str:
    if os.environ.get(key):
        return os.environ[key]
    try:
        for line in open(CONFIG, encoding="utf-8"):
            k, sep, v = line.strip().partition("=")
            if sep and k == key:
                parts = shlex.split(v, comments=True)
                return parts[0] if parts else ""
    except OSError:
        pass
    return ""


def token_file() -> str:
    return os.path.expanduser(setting("SLACK_TOKEN_FILE"))


def token() -> str:
    path = token_file()
    if not path:
        die(f"no Slack bot set up: SLACK_TOKEN_FILE is empty in {CONFIG}")
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError as e:
        die(f"can't read the token file {path}: {e.strerror}")
    for line in lines:
        k, sep, v = line.strip().partition("=")
        if sep and k.strip() == "SLACK_BOT_TOKEN":
            t = v.strip().strip('"').strip("'")
            if not t.startswith("xoxb-"):
                die(f"SLACK_BOT_TOKEN in {path} isn't a bot token (xoxb-...). A user token acts "
                    "as you, not as the bot, so it is never used.")
            return t
    die(f"no SLACK_BOT_TOKEN=xoxb-... line in {path}")


_TOKEN = ""


def api(method: str, params: dict | None = None, post: bool = False, headers: bool = False):
    global _TOKEN
    _TOKEN = _TOKEN or token()
    url, data = f"{API}/{method}", None
    if post:
        data = json.dumps(params or {}).encode()
    elif params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=data)
    req.add_header("Authorization", f"Bearer {_TOKEN}")
    if post:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    for _ in range(4):
        try:
            resp = urllib.request.urlopen(req, timeout=45)
            body = json.loads(resp.read())
            return (body, resp.headers) if headers else body
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(int(e.headers.get("Retry-After", 3)))
                continue
            die(f"HTTP {e.code} from Slack on {method}", 2)
        except urllib.error.URLError as e:
            die(f"can't reach Slack ({e.reason})", 2)
    die(f"Slack kept rate-limiting {method}", 2)


def ok(r: dict, what: str) -> dict:
    if not r.get("ok"):
        err = r.get("error")
        die(f"{what} failed: {err}" + (f" ({HINTS[err]})" if err in HINTS else ""), 2)
    return r


def whoami() -> tuple[dict, set]:
    me, h = api("auth.test", headers=True)
    ok(me, "auth.test")
    return me, set(filter(None, (h.get("x-oauth-scopes") or "").split(",")))


_NAMES: dict = {}


def name(uid: str) -> str:
    if uid not in _NAMES:
        r = api("users.info", {"user": uid})
        u = r.get("user") or {}
        _NAMES[uid] = (u.get("real_name") or (u.get("profile") or {}).get("display_name")
                       or u.get("name") or uid) if r.get("ok") else uid
    return _NAMES[uid]


def text_of(a) -> str:
    t = a.text if a.text is not None else ("" if sys.stdin.isatty() else sys.stdin.read())
    if not t.strip():
        die("give the message with --text (or on stdin)")
    return t.rstrip("\n")


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def cmd_doctor(a):
    me, scopes = whoami()
    print(f"bot         {me['user']} ({me['user_id']})")
    print(f"workspace   {me['team']}")
    print(f"url         {me.get('url', '')}")
    print(f"token file  {token_file()}")
    print("\nscopes the watcher needs:")
    for s, what in NEEDED:
        print(f"  [{'x' if s in scopes else ' '}] {s:18} {what}")
    print("optional:")
    for s, what in OPTIONAL:
        print(f"  [{'x' if s in scopes else ' '}] {s:18} {what}")
    missing = [s for s, _ in NEEDED if s not in scopes]

    owner = setting("SLACK_OWNER_ID")
    if a.owner_email:
        if "users:read.email" not in scopes:
            die("finding you by email needs the users:read.email scope. Instead, copy your member "
                "id in Slack (your profile → ⋯ → Copy member ID) and pass --slack-owner-id")
        u = ok(api("users.lookupByEmail", {"email": a.owner_email}), "users.lookupByEmail")["user"]
        print(f"\nowner       {u.get('real_name') or u.get('name')} ({u['id']})")
        print(f"SLACK_OWNER_ID={u['id']}")
    elif owner:
        print(f"\nowner       {name(owner)} ({owner})")
    else:
        print("\nowner       not set: install.sh --slack-owner-email you@example.com")
    if missing:
        print(f"\nmissing {', '.join(missing)}: add them under OAuth & Permissions → Bot Token "
              "Scopes, reinstall the app, and copy the new token into the token file.")
        sys.exit(1)


def member_of(types: str) -> list:
    out, cur = [], None
    while True:
        p = {"types": types, "limit": "200", "exclude_archived": "true"}
        if cur:
            p["cursor"] = cur
        r = ok(api("users.conversations", p), "users.conversations")
        out += r["channels"]
        cur = (r.get("response_metadata") or {}).get("next_cursor")
        if not cur:
            return out


def new_messages(cid: str, since: float, until: float) -> list:
    """Messages and thread replies posted in (since, until]. A reply can land under an older
    parent, so parents are read back a week and any thread with a newer reply is read too."""
    h = api("conversations.history", {"channel": cid, "limit": "200",
                                      "oldest": f"{min(since, until - 7 * 86400):.6f}"})
    if not h.get("ok"):
        print(f"skipped {cid}: {h.get('error')}", file=sys.stderr)
        return []
    seen = {}
    for m in h.get("messages", []):
        if since < float(m["ts"]) <= until:
            seen[m["ts"]] = m
        if m.get("reply_count") and float(m.get("latest_reply", 0)) > since:
            r = api("conversations.replies", {"channel": cid, "ts": m["ts"], "limit": "200",
                                              "oldest": f"{since:.6f}"})
            for x in r.get("messages", []):
                if x["ts"] != m["ts"] and since < float(x["ts"]) <= until:
                    seen[x["ts"]] = x
    return sorted(seen.values(), key=lambda m: float(m["ts"]))


def cmd_check(a):
    me, scopes = whoami()
    bot, base = me["user_id"], me.get("url", "")
    owner = setting("SLACK_OWNER_ID")
    until = time.time()
    if a.since is not None:
        since = until - a.since * 3600
    else:
        try:
            since = float(json.load(open(STATE))["checked"])
        except (OSError, ValueError, KeyError):
            since = until - 24 * 3600   # first check: the last day

    skip = {bot, "USLACKBOT"}
    hits = []
    types = "public_channel,private_channel" if "groups:read" in scopes else "public_channel"
    for c in member_of(types):
        for m in new_messages(c["id"], since, until):
            if f"<@{bot}>" in (m.get("text") or "") and m.get("user") not in skip:
                hits.append(("mention", "#" + c.get("name", c["id"]), c["id"], m))
    for c in member_of("im"):
        for m in new_messages(c["id"], since, until):
            if m.get("user") not in skip and not m.get("bot_id"):
                hits.append(("DM", "DM", c["id"], m))

    when = lambda ts: datetime.fromtimestamp(float(ts)).strftime("%a %d %b %H:%M")
    if not hits:
        print(f"nothing new since {when(since)}")
    else:
        n_dm = sum(1 for h in hits if h[0] == "DM")
        n_own = sum(1 for h in hits if owner and h[3].get("user") == owner)
        print(f"{len(hits)} new since {when(since)}  ({len(hits) - n_dm} mention(s), {n_dm} DM(s)"
              + (f"; {n_own} from the owner" if n_own else "") + ")")
        for kind, where, cid, m in hits:
            text = re.sub(r"<@(\w+)>", lambda g: "@" + name(g.group(1)), m.get("text") or "")
            link = f"{base}archives/{cid}/p{m['ts'].replace('.', '')}"
            in_thread = m.get("thread_ts") and m["thread_ts"] != m["ts"]
            if in_thread:
                link += f"?thread_ts={m['thread_ts']}&cid={cid}"
                where += " (thread)"
            who = name(m.get("user", "?")) + ("  (from the owner)" if owner and m.get("user") == owner else "")
            print(f"\n{kind:8} {where}  {who}  {when(m['ts'])}")
            for line in text.splitlines():
                print(f"    {line}")
            print(f"    {link}")
            # A channel mention is answered in its thread; a DM in the DM, or in its thread if it's a reply.
            thread = (m["thread_ts"] if in_thread else None) if kind == "DM" else (m.get("thread_ts") or m["ts"])
            print(f"    reply: --channel {cid}" + (f" --thread-ts {thread}" if thread else ""))

    if a.since is None and not a.peek:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE + ".tmp", "w") as f:
            json.dump({"checked": until}, f)
        os.replace(STATE + ".tmp", STATE)


def cmd_tell_owner(a):
    owner = setting("SLACK_OWNER_ID")
    if not owner:
        die(f"SLACK_OWNER_ID isn't set in {CONFIG} (install.sh --slack-owner-email ...)")
    # Posting to a user id opens the DM with them; chat:write is enough.
    r = ok(api("chat.postMessage", {"channel": owner, "text": text_of(a), "unfurl_links": False},
               post=True), "chat.postMessage")
    print(f"sent to the owner  ts={r['ts']}")


def cmd_reply(a):
    text = text_of(a)
    print(text)
    print(f"\n-- to {a.channel}" + (f", thread {a.thread_ts}" if a.thread_ts else "")
          + ("; sending" if a.send else "; dry run, add --send to post"))
    if not a.send:
        return
    payload = {"channel": a.channel, "text": text, "unfurl_links": False}
    if a.thread_ts:
        payload["thread_ts"] = a.thread_ts
    r = ok(api("chat.postMessage", payload, post=True), "chat.postMessage")
    print(f"sent  ts={r['ts']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor")
    p.add_argument("--owner-email")
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("check")
    p.add_argument("--since", type=float, metavar="HOURS",
                   help="look back this many hours instead of to the last check (leaves the mark)")
    p.add_argument("--peek", action="store_true", help="don't move the last-check mark")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("tell-owner")
    p.add_argument("--text")
    p.set_defaults(fn=cmd_tell_owner)

    p = sub.add_parser("reply")
    p.add_argument("--channel", required=True)
    p.add_argument("--thread-ts")
    p.add_argument("--text")
    p.add_argument("--send", action="store_true", help="actually post (default: dry run)")
    p.set_defaults(fn=cmd_reply)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
