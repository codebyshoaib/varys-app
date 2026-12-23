"""A stand-in for the Messages API (tests/prompts-real.sh): a prompt "RUN:<word>@<folder>" gets that word's tool calls; streams a scripted turn per prompt word, then "All done." once tool results come back."""
import json, sys, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
OUT = sys.argv[2] if len(sys.argv) > 2 else None
def tools_for(w, d):
    A = "mcp__pages__delete_page"
    T = {
      "bashdel": [("Bash", {"command": f"rm -rf {d}/junk", "description": "Delete the junk folder"})],
      "bash": [("Bash", {"command": f"touch {d}/made-by-test && curl -s http://127.0.0.1:9/x", "description": "Make a file"})],
      "write": [("Write", {"file_path": f"{d}/hello.txt", "content": "hello\nthere\n"})],
      "edit": [("Read", {"file_path": f"{d}/notes.txt"})],
      "one": [(A, {"slug": "0000cccc", "title": "Kitchen plan v04"})],
      "three": [(A, {"slug": "0000aaaa", "title": "Old and unused drafts"}), (A, {"slug": "0000bbbb", "title": "Community garden's rota 1"}), (A, {"slug": "0000cccc", "title": "Kitchen plan v04"})],
      "read": [("mcp__pages__read_page", {"slug": "0000cccc"})],
      "ask": [("AskUserQuestion", {"questions": [{"question": "Which account should the planner use?", "header": "Account", "multiSelect": False, "options": [{"label": "main", "description": "Most room this week"}, {"label": "second", "description": "Keeps the rest free"}]}]})],
      "multi": [("AskUserQuestion", {"questions": [{"question": "Which pages go?", "header": "Pages", "multiSelect": True, "options": [{"label": "Plan", "description": "the plan"}, {"label": "Status", "description": "the status"}]}, {"question": "When?", "header": "When", "multiSelect": False, "options": [{"label": "Now", "description": "at once"}, {"label": "Later", "description": "tomorrow"}]}]})],
      "plan": [("ExitPlanMode", {"plan": "# Plan\n1. Do a thing\n2. Check it"})],
      "fetch": [("WebFetch", {"url": "http://example.com/", "prompt": "what is it"})],
      "sleep": [("Bash", {"command": "sleep 60", "description": "Wait"})],
    }
    return T.get(w)
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def _j(self, o, code=200):
        b = json.dumps(o).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self._j({})
    def do_HEAD(self): self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if "/messages" not in self.path or "count_tokens" in self.path: return self._j({"input_tokens": 10})
        msgs = body.get("messages") or []
        k = max([i for i, m in enumerate(msgs) if m["role"] == "assistant"], default=-1)
        last = []
        for m in msgs[k + 1:]:
            c = m["content"]; last += [{"type": "text", "text": c}] if isinstance(c, str) else c
        res = isinstance(last, list) and any(c.get("type") == "tool_result" for c in last)
        texts = []
        for m in msgs:
            if m["role"] == "user":
                c = m["content"]
                texts += [c] if isinstance(c, str) else [x.get("text", "") for x in c if x.get("type") == "text"]
        uses = None
        flat = json.dumps(last)
        if res and "RUN:plan@" in json.dumps(texts):
            pm = re.search(r"no file at\\?n?\s*(/\S+?\.md)", flat)
            if pm: uses = [("Write", {"file_path": pm[1], "content": "# Plan\n\n1. Do a thing\n2. Check it\n"})]
            elif "\"Write\"" in json.dumps(msgs[k]["content"]): uses = [("ExitPlanMode", {})]
        if res and "RUN:edit@" in json.dumps(texts) and "a note" in flat:
            em = re.search(r"RUN:edit@([^\s\"]+)", json.dumps(texts)); uses = [("Edit", {"file_path": em[1] + "/notes.txt", "old_string": "a note", "new_string": "a better note"})]
        if body.get("tools") and not res:
            for t in reversed(texts):
                m = re.search(r"RUN:(\w+)@(\S+)", t)
                if m: uses = tools_for(m[1], m[2]); break
        if OUT:
            with open(OUT, "a") as f: f.write(json.dumps({"res": res, "last": last if res else str(last)[-300:], "tools": len(body.get("tools") or []), "uses": uses}) + "\n")
        blocks = [{"type": "tool_use", "id": f"toolu_{abs(hash((i, len(msgs), str(u)))):x}", "name": u[0], "input": u[1]} for i, u in enumerate(uses)] if uses else [{"type": "text", "text": "All done."}]
        msg = {"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"), "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}
        stop = "tool_use" if uses else "end_turn"
        if not body.get("stream"):
            return self._j({**msg, "content": blocks, "stop_reason": stop})
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Connection", "close"); self.end_headers()
        def ev(t, **k): self.wfile.write(f"event: {t}\ndata: {json.dumps({'type': t, **k})}\n\n".encode())
        ev("message_start", message=msg)
        for i, b in enumerate(blocks):
            if b["type"] == "text":
                ev("content_block_start", index=i, content_block={"type": "text", "text": ""}); ev("content_block_delta", index=i, delta={"type": "text_delta", "text": b["text"]})
            else:
                ev("content_block_start", index=i, content_block={**b, "input": {}}); ev("content_block_delta", index=i, delta={"type": "input_json_delta", "partial_json": json.dumps(b["input"])})
            ev("content_block_stop", index=i)
        ev("message_delta", delta={"stop_reason": stop, "stop_sequence": None}, usage={"output_tokens": 5}); ev("message_stop")
        self.close_connection = True
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
