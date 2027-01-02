"""A stand-in Slack Web API on localhost for the tests (#222): enough of search.messages, users, conversations and
chat.postMessage to drive opq_slack. Made-up people and ids only; tokens are built at run time, never written whole in
a source file (tools/scrub_check.py refuses token and member-id shapes).

  fs = FakeSlack(); fs.start()          # fs.base is the address to put in OPQ_SLACK_API
  fs.user_token / fs.bot_token          # the two tokens it accepts
  fs.post(channel, user, text, ts, thread_ts=None)   # a message in a channel, a DM, a thread
  fs.log                                # [(method, "user" | "bot" | "?", params)] for every request
"""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

XO = "xo" + "x"   # the token prefix, never written whole


class FakeSlack:
    def __init__(self):
        self.user_token = XO + "p-" + "1111-2222-fake-user-token"
        self.bot_token = XO + "b-" + "3333-4444-fake-bot-token"
        self.user_scopes = ["search:read", "channels:history", "channels:read", "users:read", "files:write", "reactions:write"]
        self.bot_scopes = ["chat:write", "im:read", "im:history", "channels:read", "channels:history", "users:read",
                           "users:read.email"]
        self.me = "UOPERATOR1"          # the operator
        self.bot = "UBOTEXAMPL"         # the bot user
        self.team, self.url = "Example Team", "https://example.slack.com/"
        self.users = {
            "UOPERATOR1": {"real_name": "Pat Operator", "name": "pat", "email": "pat@example.com"},
            "UEXAMPLE01": {"real_name": "Sam Example", "name": "sam.example", "email": "sam@example.com"},
            "UEXAMPLE02": {"real_name": "Kim Example", "name": "kim", "email": "kim@example.com"},
            "UEXAMPLE03": {"real_name": "Sam Other", "name": "sam.other", "email": "samo@example.com"},
            "UBOTEXAMPL": {"real_name": "Helper Bot", "name": "helper", "is_bot": True},
        }
        # channels: id → {name, im, members (for the bot's view), user_reads (the user token may read its history)}
        self.channels = {
            "CGENERAL01": {"name": "general", "im": False, "bot_in": True},
            "CPROJECT01": {"name": "project", "im": False, "bot_in": False},
            "DOPSAM0001": {"name": "UEXAMPLE01", "im": True, "bot_in": False},   # the operator's DM with Sam
            "DBOTPAT001": {"name": "UOPERATOR1", "im": True, "bot_in": True},    # the bot's DM with the operator
            "DBOTKIM001": {"name": "UEXAMPLE02", "im": True, "bot_in": True},    # the bot's DM with Kim
        }
        self.messages: list[dict] = []
        self.posted: list[dict] = []
        self.log: list[tuple] = []
        self.fail: dict = {}             # method → error word, for the next calls
        self.page_size_cap = 100
        self.lock = threading.Lock()

    # ── data ──
    def post(self, channel: str, user: str, text: str, ts: float, thread_ts: str | None = None) -> str:
        t = f"{ts:.6f}"
        m = {"channel": channel, "user": user, "text": text, "ts": t, "type": "message"}
        if thread_ts:
            m["thread_ts"] = thread_ts
            parent = next((x for x in self.messages if x["ts"] == thread_ts and x["channel"] == channel), None)
            if parent:
                parent["thread_ts"] = thread_ts
                parent["reply_count"] = parent.get("reply_count", 0) + 1
                parent["latest_reply"] = max(float(parent.get("latest_reply") or 0), ts)
                parent["latest_reply"] = f"{parent['latest_reply']:.6f}"
        self.messages.append(m)
        return t

    def permalink(self, m: dict) -> str:
        link = f"{self.url}archives/{m['channel']}/p{m['ts'].replace('.', '')}"
        if m.get("thread_ts") and m["thread_ts"] != m["ts"]:
            link += f"?thread_ts={m['thread_ts']}&cid={m['channel']}"
        return link

    def _match(self, m: dict) -> dict:
        ch = self.channels[m["channel"]]
        return {"type": "message", "user": m["user"], "username": self.users.get(m["user"], {}).get("name", ""), "ts": m["ts"],
                "text": m["text"], "permalink": self.permalink(m),
                "channel": {"id": m["channel"], "name": ch["name"], "is_im": ch["im"], "is_mpim": False, "is_channel": not ch["im"]}}

    # ── the server ──
    def start(self):
        fs = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, body: dict, headers: dict | None = None, code: int = 200):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _do(self, params: dict):
                method = self.path.split("?", 1)[0].strip("/").split("/")[-1]
                auth = self.headers.get("Authorization", "")
                who = "user" if auth == f"Bearer {fs.user_token}" else "bot" if auth == f"Bearer {fs.bot_token}" else "?"
                with fs.lock:
                    fs.log.append((method, who, params))
                if who == "?":
                    return self._answer({"ok": False, "error": "invalid_auth"})
                if method in fs.fail:
                    return self._answer({"ok": False, "error": fs.fail[method]})
                scopes = fs.user_scopes if who == "user" else fs.bot_scopes
                body = fs.handle(method, who, scopes, params)
                hdr = {"x-oauth-scopes": ",".join(scopes)} if method == "auth.test" else None
                return self._answer(body, hdr)

            def do_GET(self):
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
                self._do({k: v[0] for k, v in q.items()})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b"{}"
                try:
                    params = json.loads(raw)
                except ValueError:
                    params = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode()).items()}
                self._do(params)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}/api"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.srv.shutdown()

    def calls(self, method: str | None = None, who: str | None = None) -> list:
        return [x for x in self.log if (method is None or x[0] == method) and (who is None or x[1] == who)]

    # ── the methods ──
    def handle(self, method: str, who: str, scopes: list, p: dict) -> dict:
        def need(scope):
            return None if scope in scopes else {"ok": False, "error": "missing_scope", "needed": scope}

        if method == "auth.test":
            uid = self.me if who == "user" else self.bot
            return {"ok": True, "url": self.url, "team": self.team, "user": self.users[uid]["name"], "user_id": uid}
        if method == "search.messages":
            if need("search:read"):
                return need("search:read")
            return self.search(p)
        if method == "users.info":
            u = self.users.get(p.get("user"))
            return {"ok": True, "user": self._user(p["user"])} if u else {"ok": False, "error": "user_not_found"}
        if method == "users.list":
            return {"ok": True, "members": [self._user(i) for i in self.users], "response_metadata": {"next_cursor": ""}}
        if method == "users.lookupByEmail":
            for i, u in self.users.items():
                if u.get("email") == p.get("email"):
                    return {"ok": True, "user": self._user(i)}
            return {"ok": False, "error": "users_not_found"}
        if method == "users.conversations":
            types = p.get("types", "")
            out = [{"id": c, "name": ch["name"]} for c, ch in self.channels.items() if ch["bot_in"]
                   and (("im" in types.split(",")) == ch["im"])]
            return {"ok": True, "channels": out, "response_metadata": {"next_cursor": ""}}
        if method in ("conversations.history", "conversations.replies", "conversations.info"):
            c = p.get("channel")
            ch = self.channels.get(c)
            if not ch:
                return {"ok": False, "error": "channel_not_found"}
            if who == "user":
                miss = need("im:history" if ch["im"] else "channels:history")
                if miss and method != "conversations.info":
                    return miss
            elif not ch["bot_in"]:
                return {"ok": False, "error": "not_in_channel" if not ch["im"] else "channel_not_found"}
            if method == "conversations.info":
                return {"ok": True, "channel": {"id": c, "name": ch["name"], "is_im": ch["im"], "is_mpim": False}}
            oldest = float(p.get("oldest") or 0)
            ms = [m for m in self.messages if m["channel"] == c and float(m["ts"]) > oldest]
            if method == "conversations.history":
                ms = [m for m in ms if not m.get("thread_ts") or m["thread_ts"] == m["ts"]]
            else:
                ms = [m for m in self.messages if m["channel"] == c and (m["ts"] == p.get("ts") or m.get("thread_ts") == p.get("ts"))]
                ms = [m for m in ms if m["ts"] == p.get("ts") or float(m["ts"]) > oldest]
            return {"ok": True, "messages": sorted([dict(m) for m in ms], key=lambda m: -float(m["ts"]) if method == "conversations.history" else float(m["ts"]))}
        if method == "chat.postMessage":
            if who != "bot":
                return {"ok": False, "error": "not_allowed_token_type"}
            ts = f"{time.time():.6f}"
            self.posted.append({**p, "ts": ts})
            return {"ok": True, "ts": ts, "channel": p.get("channel")}
        return {"ok": False, "error": "unknown_method"}

    def _user(self, uid: str) -> dict:
        u = self.users[uid]
        return {"id": uid, "name": u["name"], "real_name": u["real_name"], "is_bot": bool(u.get("is_bot")), "deleted": False,
                "profile": {"real_name": u["real_name"], "display_name": u["name"], "email": u.get("email", "")}}

    def search(self, p: dict) -> dict:
        q = p.get("query") or ""
        froms, after, words, is_dm, before = [], None, [], False, None
        for part in q.split():
            if part.startswith("from:<@") and part.endswith(">"):
                froms.append(part[7:-1])
            elif part.startswith("after:"):
                after = time.mktime(time.strptime(part[6:], "%Y-%m-%d")) + 86400   # Slack: after the whole day
            elif part.startswith("before:"):
                before = time.mktime(time.strptime(part[7:], "%Y-%m-%d"))   # Slack: before that day begins
            elif part == "is:dm":
                is_dm = True
            else:
                words.append(part.lower())
        hits = [m for m in self.messages
                if (not froms or m["user"] in froms) and (after is None or float(m["ts"]) >= after) and (before is None or float(m["ts"]) < before)
                and (not is_dm or self.channels[m["channel"]]["im"]) and all(w in m["text"].lower() for w in words)
                and (m["channel"] in ("CGENERAL01", "CPROJECT01", "DOPSAM0001") or self.channels[m["channel"]].get("seen"))]   # what the operator can see
        hits.sort(key=lambda m: -float(m["ts"]))
        count = min(int(p.get("count") or 20), self.page_size_cap)
        page = int(p.get("page") or 1)
        pages = max(1, -(-len(hits) // count))
        chunk = hits[(page - 1) * count: page * count]
        return {"ok": True, "query": q, "messages": {"total": len(hits), "matches": [self._match(m) for m in chunk],
                                                    "paging": {"count": count, "total": len(hits), "page": page, "pages": pages}}}
