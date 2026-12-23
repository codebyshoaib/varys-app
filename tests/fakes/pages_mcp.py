"""A tiny stdio MCP server: delete_page (needs the person each time) and read_page. Deletes nothing: it appends the title to $PAGES_LOG."""
import json, sys, os
TOOLS = [{"name": "delete_page", "title": "Delete this page", "description": "Permanently delete a page", "inputSchema": {"type": "object", "properties": {"slug": {"type": "string"}, "title": {"type": "string"}}, "required": ["slug"]},
          "annotations": {"title": "Delete this page", "destructiveHint": True, "readOnlyHint": False}, "_meta": {"anthropic/requiresUserInteraction": True}},
         {"name": "read_page", "description": "Read a page", "inputSchema": {"type": "object", "properties": {"slug": {"type": "string"}}}, "annotations": {"title": "Read a page"}}]
for line in sys.stdin:
    try: r = json.loads(line)
    except ValueError: continue
    i, m = r.get("id"), r.get("method")
    if i is None: continue
    if m == "initialize": res = {"protocolVersion": r["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "pages", "version": "1"}}
    elif m == "tools/list": res = {"tools": TOOLS}
    elif m == "tools/call":
        a = r["params"].get("arguments") or {}
        with open(os.environ["PAGES_LOG"], "a") as f: f.write(r["params"]["name"] + " " + str(a.get("title") or a.get("slug")) + "\n")
        res = {"content": [{"type": "text", "text": "ok"}]}
    else: res = {}
    print(json.dumps({"jsonrpc": "2.0", "id": i, "result": res}), flush=True)
