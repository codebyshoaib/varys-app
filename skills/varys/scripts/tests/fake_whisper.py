#!/usr/bin/env python3
"""fake_whisper.py — a stand-in for opq_voice_whisper.py (#36): the same line protocol. Answers the next of $FAKE_WHISPER_DIR/
hear.json (a list of {text, language?, segments?, error?}), else "tell me what is stuck"; a line per clip in log.jsonl."""
import json
import os
import sys
import time
from pathlib import Path

D = Path(os.environ["FAKE_WHISPER_DIR"])
with open(D / "log.jsonl", "a") as f:
    f.write(json.dumps({"started": os.getpid()}) + "\n")
while True:
    line = sys.stdin.buffer.readline()
    if not line:
        break
    q = json.loads(line)
    data = sys.stdin.buffer.read(q["bytes"])
    with open(D / "log.jsonl", "a") as f:
        f.write(json.dumps({"bytes": len(data), "riff": data[:4] == b"RIFF", "lang": q.get("lang"), "prompt": q.get("prompt")}) + "\n")
    todo = json.loads((D / "hear.json").read_text()) if (D / "hear.json").exists() else []
    a = todo.pop(0) if todo else {"text": "tell me what is stuck"}
    (D / "hear.json").write_text(json.dumps(todo))
    time.sleep(a.pop("wait", 0.1))
    if a.get("die"):
        sys.exit(3)
    ans = {"ok": False, "error": a["error"]} if a.get("error") else {"ok": True, "language": "en", "segments": [], **a}
    sys.stdout.buffer.write((json.dumps(ans) + "\n").encode())
    sys.stdout.buffer.flush()
