#!/usr/bin/env python3
"""fake_piper.py — a stand-in for opq_voice_piper.py (#307): the same line protocol, a 0.4 s tone at 22050 Hz per sentence,
and a line in $FAKE_PIPER_LOG per sentence ($FAKE_PIPER_SECS: another length). "PIPER_FAIL" (or PIPERFAIL) in a sentence answers {"ok": false}."""
import json
import math
import os
import struct
import sys

out = sys.stdout.buffer
for line in sys.stdin.buffer:
    text = json.loads(line).get("text", "")
    if os.environ.get("FAKE_PIPER_LOG"):
        with open(os.environ["FAKE_PIPER_LOG"], "a") as f:
            f.write(json.dumps({"text": text, "voice": sys.argv[-1]}) + "\n")
    if "PIPER_FAIL" in text or "PIPERFAIL" in text:
        out.write(b'{"ok": false, "error": "stand-in failure"}\n')
    else:
        pcm = b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * 330 * i / 22050))) for i in range(int(22050 * float(os.environ.get("FAKE_PIPER_SECS") or 0.4))))
        out.write((json.dumps({"ok": True, "rate": 22050, "bytes": len(pcm)}) + "\n").encode() + pcm)
    out.flush()
