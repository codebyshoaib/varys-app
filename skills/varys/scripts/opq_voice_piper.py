"""opq_voice_piper — the call's Piper voice (#307), run by opq_voice in Piper's own Python environment (q call setup).

  <piper-env>/bin/python opq_voice_piper.py <voice.onnx>

One request a line on stdin, {"text": "…"}; each answer is a line, {"ok": true, "rate": 22050, "bytes": N}, then N bytes of
16-bit mono PCM (or {"ok": false, "error": "…"}). The model loads once, so a sentence takes about 0.3 s.
"""
import json
import sys


def main() -> int:
    out = sys.stdout.buffer
    try:
        from piper import PiperVoice
        voice = PiperVoice.load(sys.argv[1])
    except Exception as e:  # noqa: BLE001 — said on the first request
        voice, err = None, f"{type(e).__name__}: {e}"
    for line in sys.stdin.buffer:
        try:
            text = str(json.loads(line).get("text") or "").strip()
            if voice is None:
                raise RuntimeError(err)
            pcm, rate = b"", voice.config.sample_rate
            for chunk in voice.synthesize(text):
                pcm += chunk.audio_int16_bytes
                rate = chunk.sample_rate
            out.write((json.dumps({"ok": True, "rate": rate, "bytes": len(pcm)}) + "\n").encode())
            out.write(pcm)
        except Exception as e:  # noqa: BLE001 — one bad sentence never ends the helper
            out.write((json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}) + "\n").encode())
        out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
