#!/usr/bin/env python3
"""#307: the call's ears and voice through this computer (opq_voice), against stand-ins on localhost: Groq (tests/fake_voice.py)
and Piper (tests/fake_piper.py). The key file (600 or refused; only GROQ_API_KEY read; the key never printed or in an
error), what a call uses and why (plan: the phone's voice by default, the operator's word; no paid voice anywhere),
hearing a clip (the multipart Groq gets: model, language, the vocabulary prompt with the open tasks; Both and Whisper's
"Hindi"; a cough dropped; the 10 s minimum estimated), Piper speaking a sentence when picked (free; kept a day by hash),
the weekly cap ($1; the ears fail closed to the phone, Piper goes on), a failing Groq (fallback), the dashboard's
/api/call/* routes behind its token, and `q call doctor`.
Run: tests/sandbox.sh python3 tests/test_voice.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp())


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


FPORT, UPORT = free_port(), free_port()
FDIR = TMP / "fake"
FDIR.mkdir()
fake = subprocess.Popen([sys.executable, str(TESTS / "fake_voice.py"), str(FPORT), str(FDIR)])
for d in ("main", "home/.config/varys"):
    (TMP / d).mkdir(parents=True, exist_ok=True)
CFG = TMP / "config"
CFG.write_text(f"UI_PORT={UPORT}\nACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\n")
KEYS = TMP / "home/.config/varys/voice.env"   # the default place: no OPQ_VOICE_ENV
GROQ_KEY, OTHER_KEY = "gsk_test_groq_key_9QX1", "soniox-test-key-7RT2"
PIPER_LOG = TMP / "piper.jsonl"
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": str(CFG), "OPQ_DATA": str(TMP),
       "OPQ_NO_KICK": "1", "OPQ_NO_PUSH": "1", "HOME": f"{TMP}/home",
       "OPQ_GROQ_API": f"http://127.0.0.1:{FPORT}/openai/v1", "FAKE_PIPER_LOG": str(PIPER_LOG)}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "OPQ_VOICE_ENV", "OPQ_PIPER_CMD"):
    ENV.pop(k, None)
os.environ.clear()
os.environ.update(ENV)
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_voice as V  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


def log() -> list:
    p = FDIR / "log.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def set_cfg(**kv):
    lines = [ln for ln in CFG.read_text().splitlines() if ln.split("=", 1)[0] not in kv]
    CFG.write_text("\n".join(lines + [f"{k}={v}" for k, v in kv.items()]) + "\n")


def clip(secs=1.5, rate=16000, loud=True) -> bytes:
    import math
    import struct
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int((9000 if loud else 0) * math.sin(i / 7))) for i in range(int(rate * secs))))
    return b.getvalue()


def no_keys_in(*texts) -> bool:
    return not any(k in str(t) for t in texts for k in (GROQ_KEY, OTHER_KEY))


for _ in range(40):  # the stand-in is up
    try:
        socket.create_connection(("127.0.0.1", FPORT), 0.2).close()
        break
    except OSError:
        time.sleep(0.1)

con = opq.db()
t = time.time()
con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at) VALUES ('Weekly usage chart', 'x', 'running', ?, ?)", (t, t))
con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at) VALUES ('Old closed thing', 'x', 'done', ?, ?)", (t, t))
con.commit()

# ── keys: none yet; then a file others can read (refused); then 600 ─────────────────────────────────────────────
check("no key file: the state says so", V.key_view()["state"], "missing")
p = V.plan(con)
check("no keys: the call hears through the phone, and says why", (p["ears"], "no GROQ_API_KEY" in p["why"]["ears"]), ("phone", True))
check("… the phone's own voice reads, English and Urdu, by default (the operator's word), nothing to explain", (p["picked"]["voice"], p["voice"], "en" in p["why"]),
      ({"en": "phone", "ur": "phone"}, {"en": "phone", "ur": "phone"}, False))
check("… the weekly cap is $1 by default", p["cap"], 1.0)
KEYS.write_text(f"# a comment\nOTHER_KEY=keep-out\nexport GROQ_API_KEY=\"{GROQ_KEY}\"\nSONIOX_API_KEY='{OTHER_KEY}'\n")
KEYS.chmod(0o644)
check("a key file others can read is refused", V.key_view()["state"], "open")
try:
    V.hear(con, clip())
    check("… and hearing through it fails", False)
except V.VoiceError as e:
    check("… and hearing through it fails (key_open, 409), the key not in the words", (e.code, e.status, no_keys_in(str(e))), ("key_open", 409, True))
check("… nothing reached Groq", log(), [])
KEYS.chmod(0o600)
kv = V.key_view()
check("600: the Groq key is found (its name only, never the key)", (kv["state"], kv["groq"], no_keys_in(json.dumps(kv))), ("ok", True, True))
check("only GROQ_API_KEY is read (no paid voice's key)", sorted(V.read_keys()[0]), ["GROQ_API_KEY"])

# ── hearing ──────────────────────────────────────────────────────────────────────────────────────────────────────
(FDIR / "hear.json").write_text(json.dumps([{"text": "How's Claude Code doing on the weekly chart?", "language": "english"}]))
h = V.hear(con, clip(1.5), "en")
g = log()[-1]
check("a clip is heard: its words and language", (h["text"], h["lang"], h["engine"]), ("How's Claude Code doing on the weekly chart?", "en", "groq"))
check("… Groq gets whisper-large-v3-turbo, English, verbose JSON, temperature 0, with the key", (g["fields"]["model"], g["fields"]["language"],
      g["fields"]["response_format"], g["fields"]["temperature"], g["auth"]), ("whisper-large-v3-turbo", "en", "verbose_json", "0", GROQ_KEY[-4:]))
pr = g["fields"].get("prompt", "")
check("… a vocabulary prompt: Varys, Claude Code and the open tasks (not the closed ones)",
      ("Varys" in pr, "Claude Code" in pr, "Weekly usage chart" in pr, "Old closed thing" in pr, len(pr) <= 601), (True, True, True, False, True))
check("… the clip arrives whole (16 kHz, 1.5 s)", (g["rate"], g["seconds"]), (16000, 1.5))
sp = V.spend(con)
check("… charged at Groq's 10 s minimum ($0.04 an hour)", (round(sp["usd"], 6), sp["turns"]), (round(10 / 3600 * 0.04, 6), 1))
check("audio is never kept: nothing new under the data dir but the database", sorted(x.name for x in TMP.iterdir() if x.suffix in (".wav", ".pcm")), [])

(FDIR / "hear.json").write_text(json.dumps([{"text": "आपके लिए दो काम", "language": "hindi", "then_ur": "آپ کے لیے دو کام"}]))
n0 = len(log())
h = V.hear(con, clip(), "auto")
L = log()[n0:]
check("Both: Whisper says Hindi in Devanagari → asked again as Urdu, in Urdu script", (h["text"], h["lang"], len(L), L[0]["fields"].get("language"),
      L[1]["fields"].get("language")), ("آپ کے لیے دو کام", "ur", 2, None, "ur"))
(FDIR / "hear.json").write_text(json.dumps([{"text": "Thank you.", "language": "english"}]))
check("a cough heard as \"Thank you.\" in a short clip is dropped", V.hear(con, clip(0.8))["text"], "")
# noise made into words (30 Nov): Whisper's own doubt, loops, and the vocabulary played back are dropped; real words stay
seg = lambda text, nsp=0.0, lp=-0.2, cr=1.2: {"text": text, "no_speech_prob": nsp, "avg_logprob": lp, "compression_ratio": cr}
def heard_as(text, segments=None, secs=3.0):
    (FDIR / "hear.json").write_text(json.dumps([{"text": text, "language": "english", **({"segments": segments} if segments else {})}]))
    return V.hear(con, clip(secs))
r = heard_as("Suzy's iPhone one year old", [seg("Suzy's iPhone one year old", 0.8, -1.3)])
check("a segment that is probably silence (no_speech_prob 0.8, poor log-probability) is dropped, and says why", (r["text"], r.get("dropped")), ("", "noise"))
r = heard_as("Bóthest", [seg("Bóthest", 0.1, -1.8)])
check("… a very poor segment too", (r["text"], r.get("dropped")), ("", "noise"))
r = heard_as("1 year old, 1 year old", [seg("1 year old, 1 year old", 0.1, -0.5, 3.1)])
check("… a looping one (compression ratio over 2.4)", (r["text"], r.get("dropped")), ("", "noise"))
r = heard_as("a model of a model of a model of a model of a model of that model")
check("… words that loop, even with no segments", (r["text"], r.get("dropped")), ("", "loop"))
r = heard_as("Weekly usage chart, Claude Code", [seg("Weekly usage chart, Claude Code", 0.45, -0.9)])
check("… the vocabulary played back on a doubtful segment (task titles and names from the prompt)", (r["text"], r.get("dropped")), ("", "prompt"))
r = heard_as("What's the status of Claude Code?", [seg("What's the status of Claude Code?", 0.02, -0.25)])
check("real words (sure segment) stay, nothing dropped", (r["text"], r.get("dropped")), ("What's the status of Claude Code?", None))
r = heard_as("No, no, no, no, no, no, I just want you to look at this", [seg("No, no, no, no, no, no, I just want you to look at this", 0.03, -0.3, 1.4)])
check("… you saying \"no\" six times is you", r["text"], "No, no, no, no, no, no, I just want you to look at this")
r = heard_as("Mm. How is the backup?", [seg("Mm.", 0.9, -1.4), seg("How is the backup?", 0.02, -0.2)])
check("a bad segment beside a good one: only the good one goes on", (r["text"], r.get("dropped")), ("How is the backup?", None))
for bad, code in ((b"not a wav", "bad_audio"), (b"RIFF" + b"\0" * (2 * 1024 * 1024 + 10), "too_long")):
    try:
        V.hear(con, bad)
        check(f"{code} refused", False)
    except V.VoiceError as e:
        check(f"{code} refused before Groq", e.code, code)

# ── speaking: the phone's voice by default (say refuses: the phone speaks); Piper when picked ───────────────────────────
try:
    V.say(con, "Approve staging for 212. Yes?", "en")
    check("the default voice is the phone's: say refuses", False)
except V.VoiceError as e:
    check("the default voice is the phone's: /say says the phone speaks it (409)", (e.code, e.status), ("not_ready", 409))
os.environ["OPQ_PIPER_CMD"] = f"{sys.executable} {TESTS / 'fake_piper.py'}"
set_cfg(CALL_VOICE="piper")
p = V.plan(con)
check("Piper picked (and there): Groq hears, Piper speaks English, Urdu stays the phone's", (p["ears"], p["voice"]), ("groq", {"en": "piper", "ur": "phone"}))
usd0 = V.spend(con)["usd"]
rate, chunks, eng = V.say(con, "Approve staging for 212. Yes?", "en")
pcm = b"".join(chunks)
check("Piper speaks English: 22050 Hz PCM", (eng, rate, len(pcm) > 10000), ("piper", 22050, True))
check("… with its default voice", json.loads(PIPER_LOG.read_text().splitlines()[-1])["voice"], "en_US-lessac-medium")
check("… free: nothing charged", V.spend(con)["usd"], usd0)
n0 = len(PIPER_LOG.read_text().splitlines())
rate, chunks, eng = V.say(con, "Approve staging for 212. Yes?", "en")
check("the same sentence again: from the cache, Piper not asked", (len(PIPER_LOG.read_text().splitlines()) - n0, len(b"".join(chunks)) > 0, V.spend(con)["cached"]), (0, True, 1))
try:
    V.say(con, "آپ کے لیے دو کام", "ur")
    check("Urdu refused", False)
except V.VoiceError as e:
    check("an Urdu sentence: the phone speaks it (409), no paid voice", e.code, "not_ready")
set_cfg(CALL_VOICE_NAME="en_GB-alba-medium")
V.say(con, "Three tasks are running.", "en")
check("CALL_VOICE_NAME picks the Piper voice", json.loads(PIPER_LOG.read_text().splitlines()[-1])["voice"], "en_GB-alba-medium")
set_cfg(CALL_VOICE_NAME="../../etc/passwd")
V.say(con, "A sentence for a bad name.", "en")
check("a CALL_VOICE_NAME that isn't a Piper voice's name: the default (never a path)", json.loads(PIPER_LOG.read_text().splitlines()[-1])["voice"], "en_US-lessac-medium")
set_cfg(CALL_VOICE_NAME="")
try:
    V.say(con, "x" * 700)
    check("a long text refused", False)
except V.VoiceError as e:
    check("one sentence at a time: 700 characters refused", e.code, "too_long")
for old_voice in ("soniox", "xai", "groq"):
    set_cfg(CALL_VOICE=old_voice)
    check(f"CALL_VOICE={old_voice} (a paid voice) is not a voice here: the phone's", V.settings()["voice"]["en"], "phone")
set_cfg(CALL_VOICE="piper")
r = subprocess.run([sys.executable, str(HERE / "q"), "settings", "CALL_VOICE=soniox"], capture_output=True, text=True, timeout=30, env={**os.environ})
check("q settings refuses CALL_VOICE=soniox", (r.returncode != 0, "phone" in (r.stdout + r.stderr) and "piper" in (r.stdout + r.stderr)), (True, True))

# ── a failing service: the error says so (no key in it), and the phone takes that turn ───────────────────────────────
(FDIR / "fail.json").write_text(json.dumps({"hear": 503}))
try:
    V.hear(con, clip())
    check("a failing Groq fails", False)
except V.VoiceError as e:
    check("a failing Groq is an engine error (502), the key not in it", (e.code, e.status, no_keys_in(str(e))), ("engine", 502, True))
(FDIR / "fail.json").write_text("{}")
try:
    V.say(con, "PIPER_FAIL here", "en")
    check("Piper failing", False)
except V.VoiceError as e:
    check("Piper failing: an engine error", e.code, "engine")
check("… and the helper still speaks the next one", V.say(con, "After the failure.", "en")[2], "piper")

# ── the weekly cap: fails closed to the phone; Piper (free) still speaks ──────────────────────────────────────────────
set_cfg(CALL_WEEK_USD="0")
p = V.plan(con)
check("cap 0: the plan says the phone hears, why: the budget", (p["capped"], p["ears"], "budget" in p["why"]["ears"]), (True, "phone", True))
check("… Piper is free, so it keeps speaking", p["voice"]["en"], "piper")
try:
    V.hear(con, clip())
    check("capped hear", False)
except V.VoiceError as e:
    check("… hearing at the cap: 429, cap, before Groq", (e.code, e.status), ("cap", 429))
set_cfg(CALL_WEEK_USD="1")

# ── the dashboard's routes: behind its token, the same answers, streamed speech ────────────────────────────────────────
ui = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env={**os.environ}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = f"http://127.0.0.1:{UPORT}"
for _ in range(80):
    try:
        urllib.request.urlopen(base + "/api/health", timeout=1)
        break
    except Exception:  # noqa: BLE001
        time.sleep(0.25)
tok = (TMP / "home/.config/varys/ui-token") if (TMP / "home/.config/varys/ui-token").exists() else Path(str(CFG.parent / "ui-token"))
TOKEN = tok.read_text().strip()


def post(path, data, ctype, token=TOKEN):
    req = urllib.request.Request(base + path, data=data, headers={"Content-Type": ctype, "X-Varys-Token": token}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


st = json.loads(urllib.request.urlopen(base + "/api/call/status", timeout=5).read())
check("/api/call/status: what a call uses, the key found (not the key), the cap", (st["ears"], st["voice"], st["keys"]["groq"], st["cap"],
      no_keys_in(json.dumps(st))), ("groq", {"en": "piper", "ur": "phone"}, True, 1.0, True))
hello = json.loads(urllib.request.urlopen(base + "/api/m/hello", timeout=5).read())
check("the app's hello carries the same plan", hello["call"]["engines"]["ears"], "groq")
code, _, body = post("/api/call/hear?lang=en", clip(), "audio/wav", token="wrong")
check("/api/call/hear without the token: 403", code, 403)
(FDIR / "hear.json").write_text(json.dumps([{"text": "approve the staging one", "language": "english"}]))
code, _, body = post("/api/call/hear?lang=en", clip(), "audio/wav")
j = json.loads(body)
check("/api/call/hear: the words", (code, j["ok"], j["text"], j["lang"]), (200, True, "approve the staging one", "en"))
code, hd, body = post("/api/call/say", json.dumps({"text": "Varys here, a brand new sentence.", "lang": "en"}).encode(), "application/json")
check("/api/call/say: PCM with its rate and engine", (code, hd.get("X-Audio-Rate"), hd.get("X-Voice-Engine"), hd.get("Content-Type", "").startswith("audio/L16"),
      len(body) > 10000), (200, "22050", "piper", True, True))
set_cfg(CALL_VOICE="phone")
code, _, body = post("/api/call/say", json.dumps({"text": "Another sentence.", "lang": "en"}).encode(), "application/json")
check("/api/call/say with the phone's voice picked: 409, fallback", (code, json.loads(body)["fallback"]), (409, True))
code, hd, body = post("/api/call/say", json.dumps({"text": "Another sentence.", "lang": "en", "test": True}).encode(), "application/json")
check("… Settings' Test plays Piper all the same", (code, hd.get("X-Voice-Engine")), (200, "piper"))
set_cfg(CALL_VOICE="piper")
(FDIR / "fail.json").write_text(json.dumps({"hear": 500}))
code, _, body = post("/api/call/hear?lang=en", clip(), "audio/wav")
j = json.loads(body)
check("/api/call/hear with Groq down: 502, fallback, a reason (no key)", (code, j["ok"], j["fallback"], no_keys_in(body.decode())), (502, False, True, True))
(FDIR / "fail.json").write_text("{}")
code, _, body = post("/api/call/hear?lang=en", b"RIFF" + b"\0" * (2 * 1024 * 1024 + 100), "audio/wav")
check("/api/call/hear: over 2 MB is 413", (code, json.loads(body)["code"]), (413, "too_long"))
ui.terminate()

# ── q call doctor and spend ───────────────────────────────────────────────────────────────────────────────────────────
r = subprocess.run([sys.executable, str(HERE / "q"), "call", "doctor"], capture_output=True, text=True, timeout=60, env={**os.environ})
check("q call doctor: green, with each engine and the round trip's timings", (r.returncode, "Green." in r.stdout, "first sound after" in r.stdout,
      "groq heard in" in r.stdout, "only you can read it" in r.stdout), (0, True, True, True, True))
check("… never prints a key", no_keys_in(r.stdout, r.stderr), True)
KEYS.chmod(0o640)
r = subprocess.run([sys.executable, str(HERE / "q"), "call", "doctor"], capture_output=True, text=True, timeout=60, env={**os.environ})
check("q call doctor with the file readable by others: says so, not green", (r.returncode, "REFUSED" in r.stdout, "Green." in r.stdout), (1, True, False))
KEYS.chmod(0o600)
r = subprocess.run([sys.executable, str(HERE / "q"), "call", "spend", "--json"], capture_output=True, text=True, timeout=30, env={**os.environ})
j = json.loads(r.stdout)
check("q call spend --json: the week, by engine, with the cap", (j["cap"], "groq-ears" in j["by"], j["usd"] > 0, j["usd"] < 0.01), (1.0, True, True, True))

fake.terminate()
print(f"voice: {fails} failure(s)" if fails else "voice ok")
sys.exit(1 if fails else 0)
