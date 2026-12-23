"""opq_dictate — the chat's mic on this computer (#36): Claude Code's own dictation, in a small session that only listens.

Dictation has no API, so a Claude session of its own, `varys-ears`,
is started on the first tap: Space starts and stops it (tap mode), its screen shows the words as they are heard, and its one
hook (opq_ears_hook) saves the final text and blocks the prompt, so nothing goes to a model from there. The page then sends
the text to Varys through the normal chat. The live Varys session and the operator's Claude settings are never touched.

  The audio    goes to Anthropic on the main account, as with /voice. Nothing here records, stores or logs sound or words,
               and the conversation file Claude Code writes for the listening session goes when the session closes.
  The session  Claude Code with a settings file of its own (EARS_DIR/settings.json) and none of the user's
               (--setting-sources ""), no tools, no MCP servers. Closed after 10 idle minutes. The queue never sees it:
               opq.open_sessions and opq.live_sessions leave it out, so it isn't counted, tidied or typed into.
  The mic      one recording at a time, this computer's page only (varys-ui refuses a phone). It stops when the page says
               so, when the page hasn't asked for PAGE_GONE_S (closed, crashed), and at MAX_S. After every recording the
               system's list of recordings is checked (pactl); if the session still holds the mic, it is closed.

A recording (Rec) is starting → listening → text → done, or failed (with the words so far, never sent by themselves) or
cancelled. One thread runs it and is the only one that presses keys; the routes only set what is wanted and wait.

  EARS.start(id) · status(id) · stop(id) · cancel(id) · close() · sweep()

OPQ_EARS_CMD replaces the claude command (the tests' stand-in, tests/fake_ears.py); OPQ_EARS_TIMES="gone=1,max=3,idle=2"
shortens the limits there.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import opq
import sessions  # the session tools' module: opq puts their folder on the path

NAME = opq.EARS
MODEL = "haiku"          # never asked anything: the hook blocks every prompt
READY_S = 20.0           # a cold start takes about 2 s
FINAL_S = 8.0            # the last words after the second tap: about 0.3 s
STEP_S = 0.12            # how often the screen is read while recording
LIMITS = {"gone": 10.0, "max": 300.0, "idle": 600.0}
ID = re.compile(r"^[A-Za-z0-9_-]{6,64}$")

LEVEL = "▁▂▃▄▅▆▇█"        # the prompt's cursor is the mic's level while it records
RULE = re.compile(r"^\s*─{10,}")
SAID = re.compile(r"(No audio detected|No speech detected|Dictation error|dictation stopped|Voice (?:mode|input|connection|stream)|"
                  r"Microphone access|/voice (?:needs|isn))[^\n]*", re.I)


def limits() -> dict:
    out = dict(LIMITS)
    for kv in (os.environ.get("OPQ_EARS_TIMES") or "").split(","):
        k, _, v = kv.partition("=")
        if k.strip() in out:
            out[k.strip()] = float(v)
    return out


# ── the session's screen ──────────────────────────────────────────────────────────────────────

def parse(screen: str | None) -> dict | None:
    """What the listening session's screen says: {ready, trust, rec, busy, prompt, note}; None for no screen. The prompt is
    between the last two rules; "● REC" and "Transcribing…" are on the lines just above it, a failure there or below."""
    if screen is None:
        return None
    lines = screen.splitlines()
    rules = [i for i, ln in enumerate(lines) if RULE.match(ln)]
    out = {"ready": False, "trust": "Yes, I trust this folder" in screen, "rec": False, "busy": False, "prompt": "", "note": ""}
    if len(rules) < 2 or not (rules[-1] - rules[-2] > 1 and lines[rules[-2] + 1].lstrip().startswith("❯")):
        return out
    top, bot = rules[-2], rules[-1]
    above = [ln for ln in lines[max(0, top - 4):top] if ln.strip()]
    words = " ".join(ln.strip() for ln in lines[top + 1:bot]).strip()
    words = words.removeprefix("❯").replace("\u00a0", " ").strip().rstrip(LEVEL).strip()
    if re.match(r'^Try "', words):  # the hint an empty prompt shows
        words = ""
    said = SAID.search("\n".join(above[-2:] + lines[bot + 1:]))
    out.update(ready=True, rec=any("● REC" in ln for ln in above), busy=any(ln.strip().startswith("Transcribing") for ln in above),
               prompt=words, note=re.sub(r"\s+", " ", said.group(0)).strip() if said else "")
    return out


NOTHING = "Heard nothing"


def plain(note: str) -> str:
    """Claude Code's own words for a failure, as the chat says it."""
    n = note.lower()
    if not n or "no audio" in n or "no speech" in n:
        return NOTHING
    if "microphone" in n or "sox" in n or "recorder" in n:
        return "No mic to listen with"
    if "policy" in n or "account" in n or "subscription" in n or "/voice" in n:
        return "Claude’s dictation is not available on this account"
    if "paused" in n:
        return "Dictation failed a few times and is resting for 10 seconds"
    if "no new words" in n:
        return "It stopped after a minute without words"
    if "10m" in n:
        return "It stopped at its 10-minute limit"
    if "connect" in n or "websocket" in n or "stream" in n:
        return "Dictation lost its connection"
    return "Dictation stopped by itself"


def mic_held(pids) -> bool | None:
    """Does one of these processes record now, by the system's own list (PipeWire / PulseAudio)? None: can't tell."""
    exe = shutil.which("pactl")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "-f", "json", "list", "source-outputs"], capture_output=True, text=True, timeout=4)
        rows = json.loads(r.stdout or "[]") if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if rows is None:
        return None
    want = {str(p) for p in pids}
    return any(str((x.get("properties") or {}).get("application.process.id")) in want for x in rows)


# ── one recording ─────────────────────────────────────────────────────────────────────────────

class Rec:
    def __init__(self, id_: str):
        self.id, self.state, self.text, self.error = id_, "starting", "", ""
        self.want = ""                       # "", "stop", "cancel"
        self.t0 = None                       # when it began to listen
        self.seen = time.time()              # the page's last word
        self.over = threading.Event()

    @property
    def active(self) -> bool:
        return not self.over.is_set()

    def end(self, state: str, text: str | None = None, error: str = ""):
        if self.over.is_set():
            return
        self.text = self.text if text is None else text
        self.error, self.state = error, state
        self.over.set()

    def view(self) -> dict:
        return {"id": self.id, "state": self.state, "text": self.text, "error": self.error,
                "secs": round(time.time() - self.t0, 1) if self.t0 else 0}


class Ears:
    def __init__(self):
        self.lock = threading.Lock()   # self.rec
        self.work = threading.Lock()   # the session: one thread at a time presses its keys
        self.rec: Rec | None = None
        self.used = time.time()
        self.tending = False

    # ── what the routes call ──
    def start(self, id_: str) -> dict:
        if not ID.match(id_ or ""):
            return {"error": "bad id", "code": 400}
        with self.lock:
            r = self.rec
            if r and r.active and not (r.want == "cancel" and r.id != id_):  # one being cancelled: this waits its turn (work)
                return r.view() if r.id == id_ else {"error": "Another tab is listening", "code": 409}
            r = self.rec = Rec(id_)
        threading.Thread(target=self._run, args=(r,), daemon=True).start()
        return r.view()

    def _mine(self, id_: str) -> Rec | None:
        r = self.rec
        return r if r and r.id == id_ else None

    def status(self, id_: str) -> dict:
        r = self._mine(id_)
        if not r:
            return {"error": "no such recording", "code": 404}
        r.seen = time.time()
        return r.view()

    def stop(self, id_: str) -> dict:
        """The second tap: the final words."""
        r = self._mine(id_)
        if not r:
            return {"error": "no such recording", "code": 404}
        r.seen = time.time()
        if r.active and not r.want:
            r.want = "stop"
        r.over.wait(FINAL_S + 4)
        return r.view()

    def cancel(self, id_: str) -> dict:
        r = self._mine(id_)
        if not r:
            return {"error": "no such recording", "code": 404}
        r.want = "cancel"
        r.over.wait(6)
        return r.view()

    def close(self):
        """Close the session (it is idle, or the dashboard is starting and an old one is left)."""
        with self.work:
            self._shut()

    def sweep(self):
        """The dashboard starts: a session left by the last one (it may still be recording) goes."""
        try:
            if sessions.alive(NAME):
                self.close()
        except Exception as e:  # noqa: BLE001 — never stops the dashboard
            self._log(f"sweep: {type(e).__name__}: {e}")

    # ── the session ──
    @staticmethod
    def _log(line: str):
        print(f"ears: {line}", file=sys.stderr, flush=True)  # never the words

    @staticmethod
    def folder() -> Path:
        return opq.DATA_DIR / "ears"

    def _heard_dir(self) -> Path:
        return self.folder() / "heard"

    def _write_settings(self) -> Path:
        d = self._heard_dir()
        d.mkdir(parents=True, exist_ok=True)
        for p in (self.folder(), d):
            os.chmod(p, 0o700)
        hook = [sys.executable or "python3", "-I", str(Path(__file__).resolve().with_name("opq_ears_hook.py")), str(d)]
        f = self.folder() / "settings.json"
        f.write_text(json.dumps({"voice": {"enabled": True, "mode": "tap"},
                                 "hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": shlex.join(hook), "timeout": 10}]}]}}, indent=1))
        return f

    def _argv(self) -> list[str]:
        stand_in = os.environ.get("OPQ_EARS_CMD")
        head = shlex.split(stand_in) if stand_in else [shutil.which("claude") or str(Path.home() / ".local/bin/claude")]
        return [*head, "--settings", str(self._write_settings()), "--setting-sources", "", "--strict-mcp-config",
                "--disable-slash-commands", "--tools", "", "--model", MODEL, "-n", NAME]

    @staticmethod
    def _env(cfg: dict) -> dict:
        e = os.environ
        uid = os.getuid() if hasattr(os, "getuid") else 0
        user = e.get("USER") or e.get("LOGNAME") or ""
        out = {"HOME": str(Path.home()), "USER": user, "LOGNAME": user, "SHELL": e.get("SHELL") or "/bin/sh",
               "PATH": e.get("PATH", ""), "LANG": e.get("LANG") or "C.UTF-8",
               "XDG_RUNTIME_DIR": e.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}",
               "DBUS_SESSION_BUS_ADDRESS": e.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path=/run/user/{uid}/bus",
               "TERM": sessions.default_terminal(), "COLORTERM": "truecolor", "DISABLE_AUTOUPDATER": "1"}
        for k in ("PULSE_SOURCE", "PULSE_SERVER", "TMPDIR"):
            if e.get(k):
                out[k] = e[k]
        out.update({k: v for k, v in e.items() if k.startswith("FAKE_EARS")})
        d = opq.account_dir(cfg["GODFATHER_ACCOUNT"])
        if os.path.normpath(d) != os.path.normpath(str(Path.home() / ".claude")):  # never set to ~/.claude itself (rc.start_session)
            out["CLAUDE_CONFIG_DIR"] = d
        return out

    def _screen(self) -> dict | None:
        return parse(sessions.read(NAME))

    def _pids(self) -> list[str]:
        p = sessions.pid(NAME)
        return opq.descendants(p) if p else []

    def _shut(self):
        pids = self._pids()
        sessions.close(NAME)
        end = time.time() + 3
        while time.time() < end and any(opq.pid_alive(p) for p in pids):
            time.sleep(0.1)
        for p in pids:
            if opq.pid_alive(p):
                opq.portable.terminate(p, force=True)
        # Claude Code keeps a conversation file with the blocked prompts: this folder holds only this session's
        try:
            own = Path(opq.account_dir(opq.config()["GODFATHER_ACCOUNT"]), "projects", re.sub(r"[^A-Za-z0-9]", "-", str(self.folder())))
            if own.name.endswith("-ears"):
                for f in own.glob("*.jsonl"):
                    f.unlink(missing_ok=True)
        except (OSError, SystemExit):
            pass

    def _up(self, r: Rec) -> str:
        """The session is up and its prompt is free. "" or why not."""
        if not sessions.alive(NAME):
            cfg = opq.config()
            if not sessions.start(NAME, self._argv(), cwd=str(self.folder()), env=self._env(cfg), size=(200, 50)):
                self._log(f"start: {sessions.LAST_ERROR}")
                return "The listening session didn’t start"
            self.used = time.time()
            self._tend()
        end = time.time() + READY_S
        while time.time() < end:
            if r.want == "cancel" or time.time() - r.seen > limits()["gone"]:
                return "cancelled"
            s = self._screen()
            if s and s["ready"]:
                return "" if self._clear() else "The listening session is stuck"
            if s and s["trust"]:  # its own folder, made above: answered once, then Claude Code remembers
                on_yes = "❯ Yes, I trust this folder" in (sessions.read(NAME) or "")
                sessions.keys(NAME, "C-m" if on_yes else "Down")
                time.sleep(0.5)
            if s is None and not sessions.alive(NAME):
                break
            time.sleep(0.15)
        self._shut()
        return "The listening session didn’t start"

    def _clear(self) -> bool:
        """Nothing recording and nothing in the prompt: a blocked prompt comes back into it, and dictation doesn't start
        over one."""
        for _ in range(12):
            s = self._screen()
            if s is None:
                return False
            if s["rec"] or s["busy"]:
                sessions.keys(NAME, "Escape")
            elif s["prompt"]:
                sessions.keys(NAME, "C-u")
            else:
                return True
            time.sleep(0.12)
        return False

    def _heard(self) -> str:
        """The words the hook saved, read once and deleted."""
        out = []
        for f in sorted(self._heard_dir().glob("*.heard")):
            try:
                out.append(f.read_text(encoding="utf-8").strip())
                f.unlink()
            except OSError:
                pass
        return " ".join(x for x in out if x)

    # ── a recording, start to end ──
    def _run(self, r: Rec):
        with self.work:
            try:
                why = self._up(r)
                if why:
                    r.end(*(("cancelled", "") if why == "cancelled" else ("failed", "", why)))
                    return
                self._heard()  # nothing old
                why = self._begin()
                if why:
                    r.end("failed", "", why)
                    return
                r.t0 = time.time()
                r.state = "listening"
                self._listen(r)
            except Exception as e:  # noqa: BLE001 — said on the button, and the mic is let go below
                self._log(f"{type(e).__name__}: {e}")
                r.end("failed", None, "Dictation broke")
            finally:
                try:
                    self._release()
                except Exception as e:  # noqa: BLE001
                    self._log(f"release: {type(e).__name__}: {e}")
                self.used = time.time()
                r.end("failed", None, "Dictation broke")  # nothing when it already ended

    def _begin(self) -> str:
        """Press Space until it records. "" or why not."""
        note = ""
        for _ in range(2):
            sessions.keys(NAME, "Space")
            end = time.time() + 2.5
            while time.time() < end:
                s = self._screen()
                if s and s["rec"]:
                    return ""
                note = (s or {}).get("note") or note
                time.sleep(0.05)
            if not self._clear():
                break
        return plain(note) if note else "Dictation didn’t start"

    def _listen(self, r: Rec):
        lim, off, blind = limits(), 0, 0
        while True:
            s = self._screen()
            if s is None or not s["ready"]:
                blind += 1
                if blind > 8:
                    return r.end("failed", None, "The listening session closed")
                time.sleep(STEP_S)
                continue
            blind = 0
            if s["rec"] or s["busy"]:
                off = 0
                r.text = s["prompt"]
            else:
                off += 1
            now = time.time()
            if r.want == "cancel" or now - r.seen > lim["gone"]:
                self._release()
                return r.end("cancelled", "")
            if off >= 3:  # it stopped by itself: the words are kept, never sent
                return self._final(r, s["note"], by_itself=True)
            if r.want == "stop" and s["rec"]:
                r.state = "text"
                sessions.keys(NAME, "Space")
                return self._final(r)
            if now - r.t0 > lim["max"] and s["rec"]:
                sessions.keys(NAME, "Space")
                return self._final(r, by_itself=True, why=f"It stopped at the {round(lim['max'] / 60) or 1}-minute limit")
            time.sleep(STEP_S)

    def _final(self, r: Rec, note: str = "", by_itself: bool = False, why: str = ""):
        """The recording was stopped: the final words, from the hook (three words or more) or the prompt (fewer)."""
        end, still, left = time.time() + FINAL_S, 0, ""
        text = ""
        while time.time() < end:
            text = self._heard()
            if text:
                break
            if r.want == "cancel":
                self._release()
                return r.end("cancelled", "")
            s = self._screen()
            if s and s["ready"]:
                if s["rec"] or s["busy"]:
                    still = 0
                else:
                    still, left, note = still + 1, s["prompt"], s["note"] or note
                    if still >= 5:
                        break
            time.sleep(0.06)
        text = text or self._heard() or left
        if by_itself:
            return r.end("failed", text or r.text, why or (plain(note) if note else "Dictation stopped by itself"))
        if text:
            return r.end("done", text)
        if time.time() >= end:
            return r.end("failed", None, "Turning it into text took too long")
        return r.end("failed", None, plain(note))

    def _release(self):
        """The mic is let go and the prompt is empty, checked; a session that won't is closed."""
        if not sessions.alive(NAME):
            return
        pids = self._pids()
        if self._clear():
            end = time.time() + 2
            while time.time() < end:
                if not mic_held(pids):  # False, or None: this system can't tell, and the screen says it stopped
                    return
                time.sleep(0.15)
        self._log("the mic was still open: the listening session is closed")
        self._shut()

    def _tend(self):
        """Close the session once nobody has spoken for a while."""
        if self.tending:
            return
        self.tending = True

        def loop():
            try:
                while True:
                    time.sleep(1.0)
                    if time.time() - self.used > limits()["idle"] and self.work.acquire(blocking=False):
                        try:
                            if not (self.rec and self.rec.active):
                                if sessions.alive(NAME):
                                    self._shut()
                                self.tending = False  # under the lock: the next start begins a new watch
                                return
                        finally:
                            self.work.release()
            except Exception as e:  # noqa: BLE001
                self.tending = False
                self._log(f"idle: {type(e).__name__}: {e}")
        threading.Thread(target=loop, daemon=True).start()


EARS = Ears()
