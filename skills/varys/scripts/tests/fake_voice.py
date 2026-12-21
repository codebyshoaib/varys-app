#!/usr/bin/env python3
"""fake_voice.py — a stand-in for Groq's speech-to-text on localhost, for opq_voice's tests (#307), like fake_slack.py.

  python3 fake_voice.py <port> <dir>

Groq   POST /openai/v1/audio/transcriptions   multipart (model, language, prompt, response_format, file): answers the next
                                              line of <dir>/hear.json (a list of {"text", "language", "segments"?}), else "what's the status"
Every request is a line in <dir>/log.jsonl: the path, the Authorization header's last 4 characters, the form fields, and
the clip's size, rate, seconds and peak. <dir>/fail.json ({"hear": 500}) makes it fail.
"""
import io
import json
import os
import struct
import sys
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, DIR = int(sys.argv[1]), sys.argv[2]


def read_json(name, default):
    try:
        with open(os.path.join(DIR, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def log(d):
    with open(os.path.join(DIR, "log.jsonl"), "a") as f:
        f.write(json.dumps(d) + "\n")


def multipart(body: bytes, ctype: str) -> tuple[dict, bytes]:
    b = ctype.split("boundary=", 1)[1].encode()
    fields, data = {}, b""
    for part in body.split(b"--" + b)[1:]:
        if part.startswith(b"--"):
            break
        head, _, val = part.partition(b"\r\n\r\n")
        val = val[:-2] if val.endswith(b"\r\n") else val
        name = head.split(b'name="', 1)[1].split(b'"', 1)[0].decode()
        if b"filename=" in head:
            data = val
        else:
            fields[name] = val.decode()
    return fields, data


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _out(self, code, body: bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        auth = (self.headers.get("Authorization") or "")[-4:]
        fail = read_json("fail.json", {})
        if self.path == "/openai/v1/audio/transcriptions":
            fields, clip = multipart(body, self.headers.get("Content-Type") or "")
            try:
                with wave.open(io.BytesIO(clip)) as w:
                    rate, secs = w.getframerate(), w.getnframes() / w.getframerate()
                    pcm = w.readframes(w.getnframes())
                peak = max((abs(x) for x in struct.unpack(f"<{len(pcm) // 2}h", pcm)), default=0)
            except Exception:  # noqa: BLE001
                rate, secs, peak = 0, 0, 0
            log({"path": self.path, "auth": auth, "fields": fields, "bytes": len(clip), "rate": rate, "seconds": round(secs, 2), "peak": peak})
            if fail.get("hear"):
                return self._out(fail["hear"], json.dumps({"error": {"message": "the stand-in is down"}}).encode())
            q = read_json("hear.json", [])
            nxt = q.pop(0) if q else {"text": "what's the status", "language": "english"}
            if nxt.get("then_ur"):  # asked again as Urdu: this answer next
                q.insert(0, {"text": nxt["then_ur"], "language": "urdu"})
            with open(os.path.join(DIR, "hear.json"), "w") as f:
                json.dump(q, f)
            out = {"text": nxt["text"], "language": nxt.get("language", "english"), "duration": secs}
            if nxt.get("segments"):  # verbose_json's segments: how sure Whisper was of each
                out["segments"] = nxt["segments"]
            return self._out(200, json.dumps(out).encode())
        self._out(404, b'{"error": "not found"}')


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
