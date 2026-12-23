#!/usr/bin/env python3
"""#36: the chat's mic. Against a stand-in listening session in a tmux pane (fake_ears.py, the real one's screens) and a
stand-in pactl: the words live and final, fewer than three, silence, a failure's words kept, Escape, a page that goes away,
the longest recording, a session that won't let go of the mic (closed), one recording at a time, the trust question, the idle
close, what a dashboard left behind; that the queue never sees the session and a line it types never meets the words; the
routes (this computer only: a phone and another site are refused); and Whisper on this computer (hear_here, fake_whisper.py).
Run: tests/sandbox.sh python3 tests/test_dictate.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import io
import json
import os
import secrets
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
CTL, BIN, WH = TMP / "ctl", TMP / "bin", TMP / "wh"
for d in (CTL, BIN, WH, TMP / "main/sessions"):
    d.mkdir(parents=True)
s_ = socket.socket(); s_.bind(("127.0.0.1", 0)); PORT = s_.getsockname()[1]; s_.close()
(TMP / "config").write_text(f"UI_PORT={PORT}\nPRESET=engineer\nACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\nREMOTE=tailscale\n"
                            "REMOTE_HOST=my-pc.tail1234.ts.net\nREMOTE_USER=op@example.com\n")
(BIN / "pactl").write_text(f"""#!/bin/sh
if [ -e {CTL}/mic ]; then echo '[{{"index":1,"properties":{{"application.process.id":"'$(cat {CTL}/mic)'"}}}}]'; else echo '[]'; fi
""")
(BIN / "pactl").chmod(0o755)
os.environ.update(OPQ_DB=str(TMP / "q.db"), OPQ_STATE=str(TMP / "state"), OPQ_CONFIG=str(TMP / "config"), OPQ_DATA=str(TMP), OPQ_NO_KICK="1", OPQ_NO_PUSH="1",
                  SESSIONS_BACKEND="tmux", OPQ_EARS_CMD=f"{sys.executable} {TESTS}/fake_ears.py {CTL}", PATH=f"{BIN}:{os.environ['PATH']}",
                  OPQ_WHISPER_CMD=f"{sys.executable} {TESTS}/fake_whisper.py", FAKE_WHISPER_DIR=str(WH), OPQ_EARS_TIMES="gone=1.2,max=60,idle=600")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION"):
    os.environ.pop(k, None)
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_dictate as d  # noqa: E402
import opq_voice  # noqa: E402
import sessions  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


def until(fn, secs=6.0):
    end = time.time() + secs
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.03)
    return False


E = d.EARS
mic_on = lambda: (CTL / "mic").exists()  # noqa: E731


def say(**job):
    (CTL / "say.json").write_text(json.dumps(job))


def begin() -> str:
    i = secrets.token_hex(8)
    E.start(i)
    until(lambda: E.status(i)["state"] != "starting", 20)
    return i


def hear(i, secs):  # the page asks all the while
    end = time.time() + secs
    while time.time() < end:
        r = E.status(i)
        time.sleep(0.05)
    return r


# ── the screen ──
W = 200
scr = lambda above, prompt, below="  ⏵⏵ auto mode on": "\n".join(["old ● REC line in the history", "", "", "", above.rjust(W), "─" * W, prompt, "─" * W, below])  # noqa: E731
check("screen: recording", {k: d.parse(scr("● REC · tap to send", "❯ Move the▆"))[k] for k in ("ready", "rec", "busy", "prompt")}, {"ready": True, "rec": True, "busy": False, "prompt": "Move the"})
check("screen: a level bar alone is no words", d.parse(scr("● REC · tap to send", "❯ ▁"))["prompt"], "")
check("screen: words over two lines", d.parse(scr("● REC · tap to send", "❯ Move the task\n  to the top█"))["prompt"], "Move the task to the top")
check("screen: turning into text", d.parse(scr("Transcribing…", "❯ Move the"))["busy"])
check("screen: an empty prompt's hint is no words", d.parse(scr("", '❯ Try "write a test for <filepath>"'))["prompt"], "")
check("screen: REC in the history doesn't count", d.parse(scr("", "❯"))["rec"], False)
check("screen: starting up", d.parse("$ claude\n")["ready"], False)
check("screen: none", d.parse(None), None)
for said, want in (("No audio detected from microphone. Check …", "Heard nothing"), ("Voice connection failed", "Dictation lost its connection"),
                   ("dictation stopped after 1m with no new words", "It stopped after a minute without words"),
                   ("Voice mode is disabled by your organization's policy", "Claude’s dictation is not available on this account"),
                   ("Voice mode needs a microphone, and SoX couldn't open one", "No mic to listen with")):
    check(f"failure: {said[:32]}", d.plain(d.parse(scr(said, "❯"))["note"]), want)

# ── a recording ──
(CTL / "trust").touch()
say(live=["Move", "Move the", "Move the dashboard task"], final="Move the dashboard task to the top.")
i = begin()
check("first tap: the trust question is answered and it listens", E.status(i)["state"], "listening")
argv = json.loads((CTL / "argv.json").read_text())
check("the session: no tools, no MCP, none of the user's settings", [argv[argv.index("--tools") + 1], "--strict-mcp-config" in argv, argv[argv.index("--setting-sources") + 1]], ["", True, ""])
check("the mic is open", mic_on())
check("the words show as they are heard", until(lambda: E.status(i)["text"] == "Move the dashboard task"))
other = secrets.token_hex(8)
check("a second tab is refused", E.start(other), {"error": "Another tab is listening", "code": 409})
check("… and can't stop this one", E.stop(other)["code"], 404)
check("the queue doesn't see the session", [d.NAME in opq.open_sessions(), d.NAME in sessions.panes()], [False, True])
r = E.stop(i)
check("second tap: the final words", [r["state"], r["text"], r["error"]], ["done", "Move the dashboard task to the top.", ""])
check("the mic is released", until(lambda: not mic_on(), 2))
with E.work:
    pass
check("the words are deleted once read", list((TMP / "ears/heard").iterdir()), [])
check("the prompt is empty again", d.parse(sessions.read(d.NAME))["prompt"], "")
check("its folder is private", oct((TMP / "ears").stat().st_mode & 0o777), "0o700")

say(live=["hello", "hello there"])
i = begin(); hear(i, 0.6); r = E.stop(i)
check("fewer than three words come back too", [r["state"], r["text"]], ["done", "hello there"])
i = begin(); hear(i, 0.3); r = E.stop(i)
check("silence", [r["state"], r["text"], r["error"]], ["failed", "", "Heard nothing"])
say(live=["Move the", "Move the dashboard"], note="Dictation error: WebSocket error: closed", ends=True)
i = begin(); until(lambda: E.status(i)["state"] == "failed"); r = E.status(i)
check("it broke halfway: the words are kept and why is said", [r["state"], r["text"], r["error"]], ["failed", "Move the dashboard", "Dictation lost its connection"])

say(live=["never send this please"])
i = begin(); hear(i, 0.4); r = E.cancel(i)
check("cancel: no words, and the mic is released", [r["state"], r["text"], mic_on()], ["cancelled", "", False])
say(live=["one more"])
i = begin(); E.rec.want = "cancel"
j = secrets.token_hex(8)
check("a tap right after a cancel waits its turn, it isn't another tab", [E.start(j).get("state"), until(lambda: E.status(j)["state"] == "listening", 5)], ["starting", True])
E.cancel(j)
say(live=["page is gone now"])
i = begin(); t = time.time(); rec = E.rec; rec.over.wait(5)
check("the page went away: cancelled, the mic released", [rec.state, rec.text, mic_on(), 1.0 < time.time() - t < 3.5], ["cancelled", "", False, True])

# the queue's lines: they go to Varys's own session, never here
subprocess.run(["tmux", "new-session", "-d", "-s", "varys", "cat"], check=True)
say(live=["Write the", "Write the report"], final="Write the report today.")
i = begin(); hear(i, 0.2)
opq.sessions.type("varys", "[queue] #5 is done"); opq.sessions.keys("varys", "Enter")
hear(i, 0.3); r = E.stop(i)
check("a queue line during a recording never meets the words", [r["text"], "[queue] #5 is done" in (sessions.read("varys") or ""), "[queue]" in (sessions.read(d.NAME) or "")],
      ["Write the report today.", True, False])
sessions.close("varys")

os.environ["OPQ_EARS_TIMES"] = "gone=5,max=0.8,idle=600"
say(live=["one two three four"])
i = begin(); until(lambda: E.status(i)["state"] == "failed", 5); r = E.status(i)
check("the longest recording: it stops, the words are kept", [r["state"], r["text"], "limit" in r["error"], mic_on()], ["failed", "one two three four", True, False])
os.environ["OPQ_EARS_TIMES"] = "gone=5,max=60,idle=600"

say(deaf=True)
i = begin()
check("Space did nothing the first time: pressed again", E.status(i)["state"], "listening")
E.cancel(i)
say(live=["stuck words here"], stuck=True)
i = begin(); hear(i, 0.3); E.cancel(i)
with E.work:
    pass
check("a session that won't let go of the mic is closed", sessions.alive(d.NAME), False)
(CTL / "mic").unlink(missing_ok=True)  # the process is gone, and its recording with it
say(live=["and it comes back"])
i = begin()
check("… and the next tap starts a new one", E.status(i)["state"], "listening")
hear(i, 0.4); check("… that hears", E.stop(i)["text"], "and it comes back")
with E.work:
    pass
E.sweep()
check("a dashboard that starts closes what the last one left", sessions.alive(d.NAME), False)
os.environ["OPQ_EARS_TIMES"] = "gone=5,max=60,idle=0.6"
E.cancel(begin())
check("idle: it closes by itself", until(lambda: not sessions.alive(d.NAME), 6))
check("a bad id", E.start("x y")["code"], 400)

# ── Whisper on this computer ──
def clip(secs=1.0):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\x01\x02" * int(16000 * secs))
    return b.getvalue()


con = opq.db()
wlog = lambda: [json.loads(x) for x in (WH / "log.jsonl").read_text().splitlines()]  # noqa: E731
r = opq_voice.hear_here(con, clip(3), "en")
check("whisper: the words", [r["text"], r["engine"], r["lang"]], ["tell me what is stuck", "whisper", "en"])
check("whisper: it got a WAV, English and the names to know", [wlog()[-1]["riff"], wlog()[-1]["lang"], "Varys" in (wlog()[-1]["prompt"] or "")], [True, "en", True])
(WH / "hear.json").write_text(json.dumps([{"text": "नमस्ते", "language": "hi"}, {"text": "کام دکھاؤ", "language": "ur"}]))
check("whisper: spoken Urdu called Hindi is asked again as Urdu", opq_voice.hear_here(con, clip(3), "auto")["text"], "کام دکھاؤ")
(WH / "hear.json").write_text(json.dumps([{"text": "Thank you."}]))
check("whisper: what it makes of a cough is dropped", opq_voice.hear_here(con, clip(1), "en")["text"], "")
(WH / "hear.json").write_text(json.dumps([{"die": True}, {"text": "back again now"}]))
check("whisper: a helper that died is started again", opq_voice.hear_here(con, clip(3), "en")["text"], "back again now")
check("whisper: nothing is charged", opq_voice.spend(con)["usd"], 0.0)
os.environ["OPQ_WHISPER_IDLE"] = "0.3"
opq_voice.hear_here(con, clip(3), "en")
check("whisper: the model is let go when idle", until(lambda: opq_voice.WHISPER.proc is None, 3))
cmd = os.environ.pop("OPQ_WHISPER_CMD")
try:
    opq_voice.hear_here(con, clip(3), "en"); why = None
except opq_voice.VoiceError as e:
    why = (e.code, e.status)
check("whisper: not installed says so", why, ("not_ready", 409))
os.environ["OPQ_WHISPER_CMD"] = cmd

# ── the routes ──
os.environ["OPQ_EARS_TIMES"] = "gone=5,max=60,idle=600"
srv = subprocess.Popen([sys.executable, str(HERE / "varys-ui")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
TOKEN = opq.sessions and None


def call(path, body=None, **head):
    data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
    rq = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data, headers={"X-Varys-Token": TOKEN or "", **head})
    try:
        with urllib.request.urlopen(rq, timeout=20) as x:
            return x.status, json.loads(x.read() or b"{}"), x.headers
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, json.loads(raw or b"{}") if raw[:1] == b"{" else {}, e.headers


try:
    def up():
        try:
            return call("/api/health")[0] == 200
        except OSError:
            return False
    until(up, 15)
    page = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/").read().decode()
    TOKEN = page.split('token: "', 1)[1].split('"', 1)[0]
    check("the page loads the mic", "/v/chat-mic.js" in page)
    check("this computer: Claude's dictation", {k: call("/api/mic")[1][k] for k in ("engine", "here", "whisper")}, {"engine": "claude", "here": True, "whisper": True})
    say(live=["show me", "show me the docket"])
    i = secrets.token_hex(8)
    check("start", call("/api/dictate/start", {"id": i})[1]["state"], "starting")
    check("status: the live words", until(lambda: call(f"/api/dictate?id={i}")[1].get("text") == "show me the docket", 10))
    check("start needs the token", call("/api/dictate/start", {"id": i}, **{"X-Varys-Token": "no"})[0], 403)
    check("another site is refused", call("/api/dictate/start", {"id": i}, Origin="https://evil.example")[0], 403)
    check("another tab: 409", call("/api/dictate/start", {"id": secrets.token_hex(8)})[0], 409)
    PH = {"Host": "my-pc.tail1234.ts.net", "Tailscale-User-Login": "op@example.com"}
    rq = urllib.request.Request(f"http://127.0.0.1:{PORT}/", headers=PH)
    x = urllib.request.urlopen(rq)
    ph_tok = x.read().decode().split('token: "', 1)[1].split('"', 1)[0]
    PH.update({"Cookie": x.headers["Set-Cookie"].split(";")[0], "X-Varys-Token": ph_tok})
    check("a phone can't open this computer's mic", [call("/api/dictate/" + a, {"id": i}, **PH)[0] for a in ("start", "stop", "cancel")], [403, 403, 403])
    check("… nor read the words", call(f"/api/dictate?id={i}", **PH)[0], 403)
    check("a phone: Whisper on this computer", call("/api/mic", **PH)[1]["engine"], "whisper")
    st, j, _ = call("/api/call/hear?for=chat&lang=en", clip(3), **{**PH, "Content-Type": "audio/wav"})
    check("a phone's clip is heard here", [st, j.get("engine"), j.get("text")], [200, "whisper", "tell me what is stuck"])
    check("stop", call("/api/dictate/stop", {"id": i})[1]["text"], "show me the docket")
    with open(TMP / "config", "a") as f:
        f.write("CHAT_EARS=whisper\n")
    check("CHAT_EARS=whisper: this computer uses Whisper too", call("/api/mic")[1]["engine"], "whisper")
finally:
    srv.terminate()
    srv.wait(10)
    sessions.close(d.NAME)

print(f"dictate: {'FAIL ' + str(fails) if fails else 'ok'}")
sys.exit(1 if fails else 0)
