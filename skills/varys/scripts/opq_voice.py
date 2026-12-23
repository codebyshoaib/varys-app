"""opq_voice — the call's ears and voice (#307), through this computer.

The phone app's call (#197) used the phone's own recogniser and voices. ("Howards" for "how's", "plot codes" for "Claude Code's"). Here the phone
sends a clip of what you said, and this computer has it heard by Groq's Whisper (its free tier is enough). Varys's replies
are read by the phone's own voice, as before (the operator asked for it, and
"Under a dollar pls"), or by Piper, a free voice on this computer, if you pick it. No paid voice. Varys (Claude Code)
stays the brain: only a clip leaves the computer at a time, never the conversation.

  Ears     groq   Whisper large-v3-turbo ($0.04 an hour, 10 s minimum a clip), with a vocabulary prompt: Varys's name,
                  Claude Code, the open tasks' titles, the knowledge base's names. "Both" languages: Groq says which.
           phone  the phone's own recogniser, as before
  Voice    phone  the phone's own voice (the default), English and Urdu
           piper  a voice on this computer for English (free, about half a second a sentence); `q call setup` installs it.
                  Urdu stays the phone's (Piper has no Urdu voice)
  Keys     GROQ_API_KEY in ~/.config/varys/voice.env (OPQ_VOICE_ENV). Refused unless only its owner can read it
           (600); a key is never printed, logged or sent anywhere but Groq.
  Settings CALL_EARS (groq), CALL_VOICE (phone, or piper), CALL_VOICE_NAME (the Piper voice; empty: en_US-lessac-medium),
           CALL_WEEK_USD (1). A ledger estimates the week's spend from the seconds heard (Groq's list price, though its free
           tier bills nothing); at the cap the phone hears until Monday (a fail-closed budget, as in production voice
           lines).
  Failures Any turn that fails says so in one line and that turn uses the phone's engine. The call never drops.

  The chat's mic (#36) on a phone, and on this computer with CHAT_EARS=whisper: hear_here(), Whisper "small" on this
  computer (`q call setup --whisper`). The clip goes nowhere else, and no other engine takes over when it fails.

Audio you speak is never stored: the clip is sent and dropped. Piper's sentences are kept by a hash of (voice, text) for a
day, so a repeated "Next?" is instant the second time.

  q call doctor            the key file, each engine, this week's spend; then one round trip (speak a sentence, hear it
                           back) with its timings
  q call setup --whisper   put Whisper on this computer for the chat's mic (its own Python environment, about 300 MB; the
                           model, 484 MB, is downloaded only when it isn't here yet)
  q call setup [--voice V] put the Piper voice on this computer (its own Python environment, about 270 MB)
  q call spend [--json]    this week's estimate, by engine
"""
from __future__ import annotations

import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from pathlib import Path

import opq

KEY_NAMES = ("GROQ_API_KEY",)
DEFAULT_KEY_FILE = "~/.config/varys/voice.env"
EARS = {"groq": "Groq (Whisper)", "phone": "The phone"}
VOICES = {"phone": "The phone", "piper": "Piper, on this computer"}
VOICE_LANGS = {"piper": ("en",), "phone": ("en", "ur")}
DEFAULT_NAMES = {("piper", "en"): "en_US-lessac-medium"}
# Groq's list price, 27 Nov 2026 (the comparison on #307). An estimate only: its free tier bills nothing; its console is the bill.
PRICE = {"groq_ears_hour": 0.04, "groq_ears_min_s": 10.0}
SETTING_DEFAULTS = {"CALL_EARS": "groq", "CALL_VOICE": "phone", "CALL_VOICE_NAME": "", "CALL_WEEK_USD": "1"}
MAX_CLIP_BYTES = 2 * 1024 * 1024
MAX_SAY_CHARS = 600
CACHE_SECONDS = 86400
WHISPER_MODEL = "whisper-large-v3-turbo"
PIPER_VERSION = "1.8.0"
FASTER_WHISPER_VERSION = "1.2.1"
PYAV_VERSION = "18.0.0"   # faster-whisper 1.2.1 takes any PyAV, but fails on 19 ("metadata_errors")
LOCAL_WHISPER = "small"
WHISPER_IDLE_S = 300     # the model (about 760 MB) is let go after this long without a clip
PIPER_VOICES = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"
USER_AGENT = "godfather-call/1.0"
_lock = threading.Lock()


class VoiceError(Exception):
    """Why a turn can't go through this computer. `code`: no_key, key_open, cap, bad_audio, too_long, engine, not_ready;
    `status`: the HTTP status the dashboard answers with. Every one means: use the phone's engine for this turn."""

    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(message)
        self.code, self.status = code, status


def _home(p) -> str:
    s, h = str(p), str(Path.home())
    return "~" + s[len(h):] if s.startswith(h + "/") else s


# ── keys ──
def key_file() -> Path:
    return Path(os.path.expanduser(os.environ.get("OPQ_VOICE_ENV") or opq.config().get("VOICE_ENV_FILE") or DEFAULT_KEY_FILE))


def read_keys(path: Path | None = None) -> tuple[dict, str]:
    """({name: key} for the three names, the file's state: "ok", "missing" or "open" (others can read it: refused))."""
    path = path or key_file()
    try:
        st = path.stat()
    except OSError:
        return {}, "missing"
    if st.st_mode & 0o077:
        return {}, "open"
    out = {}
    try:
        text = path.read_text()
    except OSError:
        return {}, "missing"
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith("export "):
            ln = ln[7:].lstrip()
        k, sep, v = ln.partition("=")
        k, v = k.strip(), v.strip()
        if not sep or k not in KEY_NAMES:
            continue
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        if v:
            out[k] = v
    return out, "ok"


def _key(name: str) -> str:
    keys, state = read_keys()
    if state == "open":
        raise VoiceError("key_open", f"{_home(key_file())} can be read by other users of this computer: chmod 600 it "
                                     "(until then it isn't used)", 409)
    if not keys.get(name):
        raise VoiceError("no_key", f"no {name} in {_home(key_file())}", 409)
    return keys[name]


def key_view() -> dict:
    """What the settings show: the file, its state, which keys are in it. Never a key."""
    keys, state = read_keys()
    return {"file": _home(key_file()), "state": state, "groq": bool(keys.get("GROQ_API_KEY"))}


# ── settings ──
def settings(cfg: dict | None = None) -> dict:
    cfg = cfg or opq.config()
    g = lambda k: (cfg.get(k) or SETTING_DEFAULTS[k]).strip()  # noqa: E731
    ears = g("CALL_EARS").lower()
    en = g("CALL_VOICE").lower()
    try:
        cap = max(0.0, float(g("CALL_WEEK_USD")))
    except ValueError:
        cap = 1.0
    return {"ears": ears if ears in EARS else "groq",
            "voice": {"en": en if en in VOICES else "phone", "ur": "phone"},  # no Urdu voice but the phone's
            "name": {"en": (cfg.get("CALL_VOICE_NAME") or "").strip(), "ur": ""},
            "week_usd": cap}


PIPER_NAME = re.compile(r"^([a-z]{2})_([A-Z]{2})-([a-z0-9_]+)-(x_low|low|medium|high)$")


def voice_name(engine: str, lang: str, s: dict) -> str:
    """The Piper voice: CALL_VOICE_NAME when it is a Piper voice's name (it becomes a file name), else the default."""
    n = s["name"].get(lang) or ""
    return n if PIPER_NAME.match(n) else DEFAULT_NAMES.get((engine, lang), "")


def ready(kind: str, engine: str, keys: dict | None = None, state: str | None = None) -> tuple[bool, str]:
    """(usable now, why not). kind: "ears" or "voice"."""
    if engine == "phone":
        return True, ""
    if keys is None:
        keys, state = read_keys()
    if engine == "piper":
        return (True, "") if piper_installed() else (False, "not on this computer yet: q call setup")
    if state == "open":
        return False, f"{_home(key_file())} is readable by others: chmod 600 it"
    if not keys.get("GROQ_API_KEY"):
        return False, f"no GROQ_API_KEY in {_home(key_file())}"
    return True, ""


def plan(con=None, cfg: dict | None = None) -> dict:
    """What a call uses now, for the phone (/api/call/status and the app's hello): each engine as picked, or "phone" with
    the reason when it can't be used (no key, not installed, the week's cap)."""
    cfg = cfg or opq.config()
    s = settings(cfg)
    keys, state = read_keys()
    sp = spend(con) if con is not None else {"usd": 0.0}
    capped = s["week_usd"] <= 0 or sp["usd"] >= s["week_usd"]
    out = {"picked": {"ears": s["ears"], "voice": dict(s["voice"])}, "ears": "phone", "voice": {}, "why": {},
           "capped": capped, "spend": round(sp["usd"], 4), "cap": s["week_usd"], "keys": key_view(),
           "piper": piper_installed()}
    ok, why = ready("ears", s["ears"], keys, state)
    if capped and s["ears"] != "phone":
        ok, why = False, "this week's call budget is used"
    out["ears"] = s["ears"] if ok else "phone"
    if why:
        out["why"]["ears"] = why
    for lang in ("en", "ur"):
        eng = s["voice"][lang]
        ok, why = ready("voice", eng, keys, state)  # Piper is free: the cap never stops it
        out["voice"][lang] = eng if ok else "phone"
        if why:
            out["why"][lang] = why
    return out


# ── the ledger: an estimate of the week's spend ──
def _week(t: float | None = None) -> str:
    y, w, _ = datetime.date.fromtimestamp(t or time.time()).isocalendar()
    return f"{y}-W{w:02d}"


def spend(con, week: str | None = None) -> dict:
    raw = opq.kv_get(con, "call_spend:" + (week or _week()))
    try:
        d = json.loads(raw) if raw else {}
    except ValueError:
        d = {}
    return {"usd": float(d.get("usd") or 0), "heard_s": float(d.get("heard_s") or 0), "spoken_s": float(d.get("spoken_s") or 0),
            "chars": int(d.get("chars") or 0), "turns": int(d.get("turns") or 0), "cached": int(d.get("cached") or 0),
            "by": d.get("by") or {}, "week": week or _week()}


def charge(con, engine: str, usd: float, **n):
    with _lock:
        d = spend(con)
        d["usd"] += usd
        d["by"][engine] = round(float(d["by"].get(engine) or 0) + usd, 6)
        for k, v in n.items():
            d[k] = d.get(k, 0) + v
        week = d.pop("week")
        opq.kv_set(con, "call_spend:" + week, json.dumps({k: (round(v, 6) if isinstance(v, float) else v) for k, v in d.items()}))
        con.commit()


def _check_cap(con, s: dict):
    if s["week_usd"] <= 0 or spend(con)["usd"] >= s["week_usd"]:
        raise VoiceError("cap", f"this week's call budget (${s['week_usd']:g}) is used: the phone hears until Monday", 429)


# ── HTTP ──
def _http(url: str, data: bytes, headers: dict, timeout: float = 20.0):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, **headers}, method="POST")
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        try:
            body = e.read(400).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            body = ""
        msg = body
        try:
            j = json.loads(body)
            msg = (j.get("error") or {}).get("message") if isinstance(j.get("error"), dict) else (j.get("error_message") or j.get("error") or body)
        except ValueError:
            pass
        raise VoiceError("engine", f"{urllib.parse.urlsplit(url).hostname} said {e.code}: {str(msg or '')[:160]}", 502 if e.code >= 500 else 409)
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise VoiceError("engine", f"couldn't reach {urllib.parse.urlsplit(url).hostname}: {getattr(e, 'reason', e)}", 502)



def _multipart(fields: dict, file_field: str, filename: str, data: bytes, ctype: str) -> tuple[bytes, str]:
    b = "----gf" + uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    out.append(f'--{b}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
               + data + b"\r\n")
    out.append(f"--{b}--\r\n".encode())
    return b"".join(out), "multipart/form-data; boundary=" + b


# ── ears ──
def wav_info(data: bytes) -> tuple[int, float]:
    """(sample rate, seconds) of a WAV, or VoiceError."""
    if len(data) > MAX_CLIP_BYTES:
        raise VoiceError("too_long", f"a clip is at most {MAX_CLIP_BYTES // (1024 * 1024)} MB", 413)
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise VoiceError("bad_audio", "not a WAV clip", 400)
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getframerate(), w.getnframes() / float(w.getframerate() or 1)
    except (wave.Error, EOFError) as e:
        raise VoiceError("bad_audio", f"not a WAV clip: {e}", 400)


def vocabulary(con, cfg: dict | None = None, limit: int = 600) -> str:
    """The words a call should hear right (Whisper's prompt, at most 224 tokens: ~600 characters): Varys's name, Claude
    Code, what you call each other, the open tasks' titles, the knowledge base's page names."""
    cfg = cfg or opq.config()
    words = [cfg.get("DISPLAY_NAME") or "Varys", "Varys", "Claude Code", (cfg.get("CALL_USER") or "").strip()]
    try:
        for r in con.execute("SELECT title FROM tasks WHERE status IN ('running','planning','plan_ready','parked','ready','inbox') "
                             "ORDER BY updated_at DESC LIMIT 25"):
            words.append(re.sub(r"\s+", " ", r["title"] or "")[:80])
    except Exception:  # noqa: BLE001 — a vocabulary is a nicety
        pass
    try:
        for r in con.execute("SELECT name FROM kb_pages WHERE archived=0 ORDER BY updated_at DESC LIMIT 40"):
            words.append(r["name"] or "")
    except Exception:  # noqa: BLE001
        pass
    out, seen = "", set()
    for w in words:
        w = (w or "").strip().strip(".")
        if not w or w.lower() in seen or w.lower() == "the operator":
            continue
        nxt = (out + ", " if out else "") + w
        if len(nxt) > limit:
            break
        out, seen = nxt, seen | {w.lower()}
    return out + "." if out else ""


HALLUCINATIONS = {"thank you", "thanks for watching", "thank you for watching", "you", "bye", "okay", "شکریہ", "."}
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_ARABIC = re.compile(r"[؀-ۿ]")


def _groq_hear(data: bytes, lang: str | None, prompt: str) -> dict:
    base = (os.environ.get("OPQ_GROQ_API") or "https://api.groq.com/openai/v1").rstrip("/")
    fields = {"model": WHISPER_MODEL, "response_format": "verbose_json", "temperature": "0"}
    if lang:
        fields["language"] = lang
    if prompt:
        fields["prompt"] = prompt
    body, ctype = _multipart(fields, "file", "clip.wav", data, "audio/wav")
    with _http(base + "/audio/transcriptions", body, {"Authorization": "Bearer " + _key("GROQ_API_KEY"), "Content-Type": ctype}, 30) as r:
        try:
            return json.loads(r.read())
        except ValueError:
            raise VoiceError("engine", "Groq's answer wasn't JSON", 502)


def _repeats(text: str) -> bool:
    """Whisper on noise loops: "a model of a model of a model of …", "1-year-old 1-year-old 2-year-old …"."""
    w = re.findall(r"[\w'’-]+", text.lower())
    if len(w) >= 8 and len(set(w)) / len(w) < 0.4:
        return True
    for n in (1, 2, 3, 4):
        run = best = 1
        for i in range(n, len(w) - n + 1, n):
            run = run + 1 if w[i:i + n] == w[i - n:i] else 1
            best = max(best, run)
        if best >= {1: 8, 2: 4}.get(n, 3):
            return True
    return False


def _junk(j: dict, prompt: str) -> tuple[str, str]:
    """(the words worth sending, "" or why they were dropped). Groq's verbose_json says how sure Whisper was of each segment:
    one that is probably silence (no_speech_prob high with a poor log-probability), a very poor one, or one that loops
    (compression_ratio over 2.4: Whisper's own rule) is background noise made into words (30 Nov: "Suzy's iPhone 1-year-old
    1-year-old …" was sent to Varys as the operator's words). Words that loop, or that are mostly the vocabulary prompt
    played back on a doubtful segment, are dropped too."""
    text = (j.get("text") or "").strip()
    segs = [x for x in (j.get("segments") or []) if isinstance(x, dict)]
    if not text:
        return "", ""
    doubtful = False
    if segs:
        keep, bad = [], 0
        for x in segs:
            nsp, lp, cr = float(x.get("no_speech_prob") or 0), float(x.get("avg_logprob") or 0), float(x.get("compression_ratio") or 0)
            if (nsp > 0.6 and lp < -0.8) or lp < -1.5 or cr > 2.4:
                bad += 1
                continue
            keep.append(x)
        if not keep:
            return "", "noise"
        if bad:
            text = " ".join((x.get("text") or "").strip() for x in keep).strip()
        doubtful = any(float(x.get("no_speech_prob") or 0) > 0.3 or float(x.get("avg_logprob") or 0) < -0.8 for x in keep)
    if _repeats(text):
        return "", "loop"
    if doubtful:
        pw = set(re.findall(r"[\w'’-]+", (prompt or "").lower()))
        tw = re.findall(r"[\w'’-]+", text.lower())
        if len(tw) >= 3 and sum(1 for x in tw if x in pw) / len(tw) >= 0.8:
            return "", "prompt"
    return text, ""


def hear(con, data: bytes, lang: str = "en", cfg: dict | None = None) -> dict:
    """What a clip says: {text, lang ("en"/"ur"), ms, seconds, engine}. lang: "en", "ur" or "auto" (Both). The clip is
    never kept."""
    cfg = cfg or opq.config()
    s = settings(cfg)
    if s["ears"] != "groq":
        raise VoiceError("not_ready", "the call hears through the phone (CALL_EARS)", 409)
    _, secs = wav_info(data)
    _check_cap(con, s)
    lang = lang if lang in ("en", "ur", "auto") else "en"
    t0 = time.time()
    prompt = vocabulary(con, cfg)
    j = _groq_hear(data, None if lang == "auto" else lang, prompt)
    calls = 1
    text, said = (j.get("text") or "").strip(), (j.get("language") or "").lower()
    got = "ur" if lang == "ur" or said in ("urdu", "ur") else "en"
    if lang == "auto" and (said in ("hindi", "hi") or _DEVANAGARI.search(text)):
        # Whisper often calls spoken Urdu Hindi and writes it in Devanagari: ask again, as Urdu
        j = _groq_hear(data, "ur", prompt)
        calls += 1
        text, got = (j.get("text") or "").strip(), "ur"
    if lang == "auto" and _ARABIC.search(text):
        got = "ur"
    charge(con, "groq-ears", calls * max(PRICE["groq_ears_min_s"], secs) / 3600 * PRICE["groq_ears_hour"], heard_s=secs, turns=1)
    text, dropped = _junk({**j, "text": text}, prompt)
    if secs < 2.5 and re.sub(r"[^\w\s]", "", text.lower()).strip() in HALLUCINATIONS:
        text, dropped = "", dropped or "room"  # what Whisper says to a cough or the room
    out = {"text": text, "lang": got, "ms": int((time.time() - t0) * 1000), "seconds": round(secs, 2), "engine": "groq"}
    if dropped:
        out["dropped"] = dropped  # not speech: nothing is sent to Varys
    return out


# ── voice ──
def _cache_dir() -> Path:
    return opq.DATA_DIR / "call-voice-cache"


def _cache_path(engine: str, name: str, lang: str, text: str) -> Path:
    h = hashlib.sha256(f"{engine}|{name}|{lang}|{text}".encode()).hexdigest()[:40]
    return _cache_dir() / f"{h}.pcm"


def _cache_put(p: Path, rate: int, pcm: bytes):
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(rate.to_bytes(4, "little") + pcm)
        tmp.replace(p)
        cut = time.time() - CACHE_SECONDS
        for old in p.parent.glob("*.pcm"):
            if old.stat().st_mtime < cut:
                old.unlink(missing_ok=True)
    except OSError:
        pass


def _cache_get(p: Path) -> tuple[int, bytes] | None:
    try:
        if time.time() - p.stat().st_mtime > CACHE_SECONDS:
            return None
        b = p.read_bytes()
        return int.from_bytes(b[:4], "little"), b[4:]
    except OSError:
        return None


def say(con, text: str, lang: str = "en", cfg: dict | None = None):
    """Speech for one sentence from Piper: (sample rate, an iterator of 16-bit mono PCM chunks, the engine). Kept for a day
    by hash. Free: nothing is charged."""
    cfg = cfg or opq.config()
    s = settings(cfg)
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        raise VoiceError("bad_text", "nothing to say", 400)
    if len(text) > MAX_SAY_CHARS:
        raise VoiceError("too_long", f"one sentence at a time (at most {MAX_SAY_CHARS} characters)", 413)
    lang = "ur" if lang == "ur" else "en"
    engine = s["voice"][lang]
    if engine != "piper":
        raise VoiceError("not_ready", "the phone speaks this (CALL_VOICE)", 409)
    name = voice_name(engine, lang, s)
    p = _cache_path(engine, name, lang, text)
    hit = _cache_get(p)
    if hit:
        charge(con, engine, 0.0, cached=1)
        return hit[0], iter([hit[1]]), engine
    rate, chunks = piper_say(text, name)

    def tee():
        got = []
        for c in chunks:
            got.append(c)
            yield c
        pcm = b"".join(got)
        secs = len(pcm) / 2 / rate
        if secs < 0.15:
            return  # nothing usable: never kept
        charge(con, engine, 0.0, spoken_s=secs, chars=len(text))
        _cache_put(p, rate, pcm)
    return rate, tee(), engine


# ── Piper, on this computer ──
def voice_dir() -> Path:
    return opq.DATA_DIR / "voice"


def piper_python() -> Path:
    return voice_dir() / "piper-env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def piper_model(name: str = DEFAULT_NAMES[("piper", "en")]) -> Path:
    return voice_dir() / "piper" / f"{name}.onnx"


def piper_installed(name: str | None = None) -> bool:
    if os.environ.get("OPQ_PIPER_CMD"):  # the tests' stand-in
        return True
    return piper_python().exists() and piper_model(name or DEFAULT_NAMES[("piper", "en")]).exists()


class _Piper:
    """One helper process (opq_voice_piper.py in the voice environment), kept warm: the model loads once (~1 s)."""

    def __init__(self):
        self.proc, self.name, self.lock = None, None, threading.Lock()

    def _start(self, name: str):
        cmd = os.environ.get("OPQ_PIPER_CMD")
        argv = cmd.split() + [name] if cmd else [str(piper_python()), str(Path(__file__).with_name("opq_voice_piper.py")), str(piper_model(name))]
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.name = name

    def say(self, text: str, name: str) -> tuple[int, bytes]:
        with self.lock:
            for attempt in (1, 2):
                if not self.proc or self.proc.poll() is not None or self.name != name:
                    if self.proc and self.proc.poll() is None:
                        self.proc.kill()
                    if not piper_installed(name):
                        raise VoiceError("not_ready", f"the Piper voice {name} isn't on this computer: q call setup", 409)
                    self._start(name)
                try:
                    self.proc.stdin.write((json.dumps({"text": text}) + "\n").encode())
                    self.proc.stdin.flush()
                    head = json.loads(self.proc.stdout.readline() or b"{}")
                    if not head.get("ok"):
                        raise VoiceError("engine", "Piper: " + str(head.get("error") or "no answer")[:160], 502)
                    pcm = self.proc.stdout.read(int(head["bytes"]))
                    return int(head["rate"]), pcm
                except (BrokenPipeError, OSError, ValueError, KeyError):
                    self.proc = None
                    if attempt == 2:
                        raise VoiceError("engine", "the Piper helper stopped", 502)
        raise VoiceError("engine", "the Piper helper stopped", 502)

    def warm(self, name: str):
        try:
            self.say("Ready.", name)
        except VoiceError:
            pass


PIPER = _Piper()


def piper_say(text: str, name: str):
    rate, pcm = PIPER.say(text, name)
    return rate, iter([pcm])


def warm(cfg: dict | None = None):
    """A call is starting: load the Piper voice now, in the background, so the first sentence doesn't wait for it."""
    s = settings(cfg)
    if s["voice"]["en"] == "piper" and piper_installed():
        threading.Thread(target=PIPER.warm, args=(voice_name("piper", "en", s),), daemon=True).start()


# ── Whisper on this computer (#36) ──
def whisper_python() -> Path:
    return voice_dir() / "whisper-env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def whisper_installed() -> bool:
    return bool(os.environ.get("OPQ_WHISPER_CMD")) or whisper_python().exists()


class _Whisper:
    """One helper process (opq_voice_whisper.py), started on the first clip and ended after WHISPER_IDLE_S without one."""

    def __init__(self):
        self.proc, self.lock, self.used, self.timer = None, threading.Lock(), 0.0, None

    def _idle_s(self) -> float:
        return float(os.environ.get("OPQ_WHISPER_IDLE") or WHISPER_IDLE_S)

    def _start(self):
        if self.proc and self.proc.poll() is None:
            return
        cmd = os.environ.get("OPQ_WHISPER_CMD")
        argv = cmd.split() if cmd else [str(whisper_python()), str(Path(__file__).with_name("opq_voice_whisper.py")), LOCAL_WHISPER]
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def _touch(self):
        self.used = time.time()
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(self._idle_s(), self._rest)
        self.timer.daemon = True
        self.timer.start()

    def _rest(self):
        with self.lock:
            if time.time() - self.used >= self._idle_s() - 0.05:
                self.stop()

    def stop(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.kill()
            p.wait()

    def warm(self):
        """The page is about to send a clip: load the model while you speak."""
        with self.lock:
            try:
                self._start()
                self._touch()
            except OSError:
                pass

    def hear(self, data: bytes, lang: str | None, prompt: str) -> dict:
        with self.lock:
            for attempt in (1, 2):
                try:
                    self._start()
                    self.proc.stdin.write((json.dumps({"bytes": len(data), "lang": lang, "prompt": prompt}) + "\n").encode() + data)
                    self.proc.stdin.flush()
                    j = json.loads(self.proc.stdout.readline() or b"")
                    break
                except (BrokenPipeError, OSError, ValueError):
                    self.stop()
                    if attempt == 2:
                        raise VoiceError("engine", "Whisper on this computer stopped", 502)
            self._touch()
        if not j.get("ok"):
            raise VoiceError("engine", "Whisper: " + str(j.get("error") or "no answer")[:160], 502)
        return j


WHISPER = _Whisper()


def warm_whisper():
    if whisper_installed():
        threading.Thread(target=WHISPER.warm, daemon=True).start()


def hear_here(con, data: bytes, lang: str = "en", cfg: dict | None = None) -> dict:
    """What a clip says, heard by Whisper on this computer: {text, lang, ms, seconds, engine}. Nothing leaves the computer,
    nothing is kept, nothing is charged; a failure is a failure (no other engine takes over)."""
    if not whisper_installed():
        raise VoiceError("not_ready", "Whisper isn’t on this computer yet (q call setup --whisper)", 409)
    _, secs = wav_info(data)
    lang = lang if lang in ("en", "ur", "auto") else "en"
    t0 = time.time()
    prompt = vocabulary(con, cfg or opq.config())
    j = WHISPER.hear(data, None if lang == "auto" else lang, prompt)
    text, got = (j.get("text") or "").strip(), "ur" if lang == "ur" or j.get("language") == "ur" else "en"
    if lang == "auto" and (j.get("language") == "hi" or _DEVANAGARI.search(text)):  # spoken Urdu, called Hindi: again, as Urdu
        j = WHISPER.hear(data, "ur", prompt)
        text, got = (j.get("text") or "").strip(), "ur"
    text, dropped = _junk({**j, "text": text}, prompt)
    if secs < 2.5 and re.sub(r"[^\w\s]", "", text.lower()).strip() in HALLUCINATIONS:
        text, dropped = "", dropped or "room"
    out = {"text": text, "lang": got, "ms": int((time.time() - t0) * 1000), "seconds": round(secs, 2), "engine": "whisper"}
    if dropped:
        out["dropped"] = dropped
    return out


def setup_whisper(out=print) -> int:
    """Install faster-whisper in its own Python environment under the data dir, and the model unless it is here."""
    env = voice_dir() / "whisper-env"
    if not whisper_python().exists():
        out(f"Making a Python environment for Whisper in {_home(env)} …")
        r = subprocess.run([sys.executable, "-m", "venv", str(env)], capture_output=True, text=True)
        if r.returncode:
            out("couldn't make it: " + (r.stderr or r.stdout).strip()[-300:])
            return 1
    out(f"Installing faster-whisper {FASTER_WHISPER_VERSION} (about 300 MB) …")
    r = subprocess.run([str(whisper_python()), "-m", "pip", "install", "-q", "--disable-pip-version-check",
                        f"faster-whisper=={FASTER_WHISPER_VERSION}", f"av=={PYAV_VERSION}"], capture_output=True, text=True)
    if r.returncode:
        out("pip failed: " + (r.stderr or r.stdout).strip()[-400:])
        return 1
    out(f"The model ({LOCAL_WHISPER}, 484 MB): downloaded if it isn't here yet …")
    r = subprocess.run([str(whisper_python()), "-c", "import sys; from faster_whisper import download_model as d\n"
                        "try: d(sys.argv[1], local_files_only=True)\nexcept Exception: d(sys.argv[1])", LOCAL_WHISPER],
                       capture_output=True, text=True)
    if r.returncode:
        out("couldn't get the model: " + (r.stderr or r.stdout).strip()[-300:])
        return 1
    t0 = time.time()
    try:
        WHISPER.hear(_wav(16000, b"\0\0" * 16000), "en", "")
    except VoiceError as e:
        out(f"installed, but the test clip failed: {e}")
        return 1
    finally:
        WHISPER.stop()
    out(f"Whisper is ready: loaded and a test clip in {time.time() - t0:.1f} s.")
    return 0


def setup(name: str = DEFAULT_NAMES[("piper", "en")], out=print) -> int:
    """Install Piper in its own Python environment under the data dir, and download one voice (pinned)."""
    env = voice_dir() / "piper-env"
    if not piper_python().exists():
        out(f"Making a Python environment for Piper in {_home(env)} …")
        r = subprocess.run([sys.executable, "-m", "venv", str(env)], capture_output=True, text=True)
        if r.returncode:
            out("couldn't make it: " + (r.stderr or r.stdout).strip()[-300:])
            return 1
    out(f"Installing piper-tts {PIPER_VERSION} (with onnxruntime: about 270 MB with the voice) …")
    r = subprocess.run([str(piper_python()), "-m", "pip", "install", "-q", "--disable-pip-version-check", f"piper-tts=={PIPER_VERSION}"],
                       capture_output=True, text=True)
    if r.returncode:
        out("pip failed: " + (r.stderr or r.stdout).strip()[-400:])
        return 1
    m = PIPER_NAME.match(name)
    if not m:
        out(f"{name}: a Piper voice name looks like en_US-lessac-medium")
        return 1
    lang, region, who, q = m.groups()
    base = f"{PIPER_VOICES}/{lang}/{lang}_{region}/{who}/{q}/{name}"
    dest = piper_model(name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    for suffix in (".onnx.json", ".onnx"):
        target = dest.with_name(name + suffix)
        if target.exists() and target.stat().st_size > 0:
            continue
        out(f"Downloading the voice {name}{suffix} …")
        try:
            req = urllib.request.Request(base + suffix, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=120) as r, open(str(target) + ".part", "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            os.replace(str(target) + ".part", target)
        except (urllib.error.URLError, OSError) as e:
            out(f"couldn't download it: {e}")
            return 1
    t0 = time.time()
    try:
        rate, pcm = PIPER.say("Varys here. The call voice is ready.", name)
    except VoiceError as e:
        out(f"installed, but the test sentence failed: {e}")
        return 1
    out(f"Piper is ready: {name}, a test sentence in {time.time() - t0:.1f} s ({len(pcm) / 2 / rate:.1f} s of speech).")
    return 0


# ── q call ──
def _wav(rate: int, pcm: bytes) -> bytes:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return b.getvalue()


def doctor(con, out=print) -> int:
    cfg = opq.config()
    s = settings(cfg)
    kv = key_view()
    bad = 0
    st = {"ok": "found, only you can read it", "missing": "not there yet", "open": "REFUSED: others can read it (chmod 600 it)"}[kv["state"]]
    out(f"Key file  {kv['file']}: {st}")
    if kv["state"] == "open":
        bad += 1
    out(f"Key       GROQ_API_KEY {'found' if kv['groq'] else 'missing'}")
    p = plan(con, cfg)
    out(f"Ears      {EARS[s['ears']]}" + ("" if p["ears"] == s["ears"] else f" → the phone ({p['why'].get('ears')})"))
    for lang, word in (("en", "English"), ("ur", "Urdu")):
        e = s["voice"][lang]
        out(f"{word:<9} {VOICES[e]}" + (f" ({voice_name(e, lang, s)})" if e != "phone" else "")
            + ("" if p["voice"][lang] == e else f" → the phone ({p['why'].get(lang)})"))
    sp = spend(con)
    out(f"Spend     ${sp['usd']:.3f} of ${s['week_usd']:g} this week ({sp['week']}): {sp['turns']} heard, "
        f"{sp['spoken_s']:.0f} s spoken, {sp['cached']} from the cache")
    if not piper_installed() and p["ears"] == "phone":
        out("Round trip: nothing to try (both are the phone's).")
        return 1 if bad else 0
    sample = "Varys here. Claude Code finished task three hundred and seven."
    rate = pcm = None
    if piper_installed():  # Piper speaks the sample even when the call uses the phone's voice
        t0 = time.time()
        try:
            rate, chunks, eng = say(con, sample, "en", {**cfg, "CALL_VOICE": "piper"})
            first = None
            got = []
            for c in chunks:
                first = first or time.time() - t0
                got.append(c)
            pcm = b"".join(got)
            out(f"Voice     {eng}: first sound after {first or 0:.2f} s, all of it after {time.time() - t0:.2f} s "
                f"({len(pcm) / 2 / rate:.1f} s of speech)")
        except VoiceError as e:
            bad += 1
            out(f"Voice     FAILED: {e}")
    if p["ears"] == "groq":
        if pcm is None:  # no Piper to speak it: a second of silence still checks the key and the route
            rate, pcm = 16000, b"\0\0" * 16000
        t0 = time.time()
        try:
            h = hear(con, _wav(rate, pcm), "en", cfg)
            out(f"Ears      groq heard in {h['ms'] / 1000:.2f} s: \"{h['text']}\"")
        except VoiceError as e:
            bad += 1
            out(f"Ears      FAILED: {e}")
    out("Green." if not bad else f"{bad} problem{'s' if bad > 1 else ''}: those turns use the phone's engines until fixed.")
    return 1 if bad else 0


def main(argv: list[str], con=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="q call", description="The call's ears and voice through this computer (#307).")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("doctor")
    s = sub.add_parser("setup")
    s.add_argument("--voice", default=DEFAULT_NAMES[("piper", "en")])
    s.add_argument("--whisper", action="store_true", help="Whisper on this computer, for the chat's mic")
    s = sub.add_parser("spend")
    s.add_argument("--json", action="store_true")
    a = ap.parse_args(argv or ["doctor"])
    if a.cmd == "setup":
        return setup_whisper() if a.whisper else setup(a.voice)
    con = con or opq.db()
    if a.cmd == "spend":
        sp, cap = spend(con), settings()["week_usd"]
        if a.json:
            print(json.dumps({**sp, "cap": cap}))
        else:
            print(f"${sp['usd']:.3f} of ${cap:g} this week ({sp['week']})" + "".join(f"\n  {k}: ${v:.3f}" for k, v in sorted(sp["by"].items())))
        return 0
    return doctor(con)
