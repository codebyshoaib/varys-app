"""opq_voice_whisper — Whisper on this computer for the chat's mic (#36), run by opq_voice in a Python environment of its own
(q call setup --whisper).

  <whisper-env>/bin/python opq_voice_whisper.py <model>          the model's name (small)

One request: a line on stdin, {"bytes": N, "lang": "en" | null, "prompt": "…"}, then N bytes of a WAV clip. One answer, a line:
{"ok": true, "text", "language", "segments": [{text, no_speech_prob, avg_logprob, compression_ratio}]} (or {"ok": false,
"error"}). The model loads once (about 1.6 s, 760 MB), from the disk only: it never asks the network for anything, and a clip
is never written down.
"""
import io
import json
import os
import sys

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"


def main() -> int:
    out, model, err = sys.stdout.buffer, None, ""
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel(sys.argv[1], device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True)
    except Exception as e:  # noqa: BLE001 — said on the first request
        err = f"{type(e).__name__}: {e}"
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return 0
        try:
            q = json.loads(line)
            data = sys.stdin.buffer.read(int(q["bytes"]))
            if model is None:
                raise RuntimeError(err)
            segs, info = model.transcribe(io.BytesIO(data), beam_size=1, language=q.get("lang") or None, initial_prompt=q.get("prompt") or None)
            segs = [{"text": s.text, "no_speech_prob": s.no_speech_prob, "avg_logprob": s.avg_logprob,
                     "compression_ratio": s.compression_ratio} for s in segs]
            ans = {"ok": True, "text": " ".join(s["text"].strip() for s in segs).strip(), "language": info.language, "segments": segs}
        except Exception as e:  # noqa: BLE001 — one bad clip never ends the helper
            ans = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
        out.write((json.dumps(ans) + "\n").encode())
        out.flush()


if __name__ == "__main__":
    sys.exit(main())
