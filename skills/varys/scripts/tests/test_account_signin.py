#!/usr/bin/env python3
"""#75: `q account renew main` printed nothing and got no link (27 Dec): Claude opened on its folder-trust question ("No, exit" is
the marked answer), a blind /login + Enter ended it, and the wait then read a session that was gone. Here, against a stand-in that
draws the real screens key by key (tests/fakes/claude-signin), on tmux and on herdr: the link comes through the trust question and a
slow start; a line says at once what is happening; a failure names its cause (never a code or token) and the way by hand; a failure
or Ctrl+C leaves no hold, no pending sign-in, no session. The same for `account add` and for one-year tokens.
Run: tests/sandbox.sh python3 tests/test_account_signin.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
RS = HERE.parent.parent / "session-tools" / "scripts"
FAKE = HERE.parent.parent.parent / "tests" / "fakes" / "claude-signin"
SB = Path(os.environ["SANDBOX"])
LINK = "https://claude.ai/oauth/authorize?z-FakeLink_" + "x" * 32
fails, lock = 0, threading.Lock()


def check(name, ok, got=None):
    global fails
    if not ok:
        with lock:
            fails += 1
            print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""), flush=True)


def running(pid):
    """An ended process that nobody reaps (a container, the sandbox's namespace: no init) stays a zombie: not running."""
    try:
        return "(zombie)" not in Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return False


class Case:
    """A home, a queue and a session backend of its own, so the cases can run side by side."""

    def __init__(self, tag, backend):
        self.tag = f"[{backend}] {tag}"
        self.home = SB / f"h{abs(hash((tag, backend))) % 9999}"   # short: herdr's socket path has 108 bytes
        self.data, self.state = self.home / "data", self.home / "state"
        for d in (".claude", ".claude2", "data", "state", "tmux"):
            (self.home / d).mkdir(parents=True)
        (self.home / ".zshrc").write_text("# sandbox\n")
        for d in (".claude", ".claude2"):
            (self.home / d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
                "accessToken": "x", "refreshToken": "y", "expiresAt": 9999999999999, "refreshTokenExpiresAt": int(time.time() + 86400) * 1000}}))
        (self.home / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "projects": {}}))
        (self.home / ".claude2" / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "projects": {}}))
        (self.home / "config").write_text(f"ACCOUNTS=main={self.home}/.claude,second={self.home}/.claude2\nCLAUDE_BIN={FAKE}\nTRUST_DIRS={self.home}/work\n")
        self.env = {**os.environ, "HOME": str(self.home), "OPQ_DB": str(self.home / "q.db"), "OPQ_STATE": str(self.state), "OPQ_CONFIG": str(self.home / "config"),
                    "OPQ_DATA": str(self.data), "OPQ_NO_KICK": "1", "OPQ_LOGIN_WAIT": "15", "SESSIONS_BACKEND": backend, "TMUX_TMPDIR": str(self.home / "tmux"),
                    "XDG_RUNTIME_DIR": str(self.home / "tmux"), "OPQ_USAGE_URL": "http://127.0.0.1:9/usage", "OPQ_PROBE_URL": "http://127.0.0.1:9/m"}
        for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR", "XDG_STATE_HOME"):
            self.env.pop(k, None)

    def check(self, name, ok, got=None):
        check(f"{self.tag}: {name}", ok, got)

    def q(self, *a, **env):
        t = time.time()
        r = subprocess.run([sys.executable, str(HERE / "q"), *a], capture_output=True, text=True, env={**self.env, **env}, timeout=90, cwd=self.home)
        r.out, r.secs = r.stdout + r.stderr, time.time() - t
        return r

    def py(self, code):
        r = subprocess.run([sys.executable, "-c", f"import sys; sys.path[:0]=[{str(HERE)!r},{str(RS)!r}]\n{code}"], capture_output=True, text=True, env=self.env, timeout=60)
        return (r.stdout + r.stderr).strip()

    def sessions(self):
        return [n for n in self.py("import sessions; print(' '.join(sessions.names()))").split() if n.startswith("gf-")]

    def log(self):
        p = self.home / ".fake-signin.log"
        return p.read_text() if p.exists() else ""

    def nothing_left(self, name="main"):
        self.check("nothing left: no session", self.sessions() == [], self.sessions())
        self.check("… no hold on the account", not (self.state / f"login-hold-{name}.json").exists())
        self.check("… no pending sign-in", "no login in progress" in self.q("account", "status").out, self.q("account", "status").out)
        self.check("… no throwaway folder", list(self.state.glob("gf-token-*")) == [], list(self.state.glob("gf-token-*")))
        pids = {ln.split()[0] for ln in self.log().splitlines()}
        end = time.time() + 5
        while time.time() < end and any(running(p) for p in pids):
            time.sleep(0.1)
        self.check("… no Claude still running", not any(running(p) for p in pids), [p for p in pids if running(p)])

    def end(self):
        if self.env["SESSIONS_BACKEND"] == "herdr":
            subprocess.run(["herdr", "--session", "varys", "server", "stop"], env=self.env, capture_output=True, timeout=20)
        else:
            subprocess.run(["tmux", "kill-server"], env=self.env, capture_output=True, timeout=20)


def untrusted_folder(c):
    """The operator's case: main's Claude doesn't know the folder the sign-in opens in."""
    before = (c.home / ".claude.json").read_text()
    r = c.q("account", "renew", "main")
    c.check("renew gets the whole link", r.returncode == 0 and LINK in r.out, (r.out, c.log()))
    c.check("… and whose account to sign in as", "sign in as main's user" in r.out, r.out)
    first = r.stdout.splitlines()[0] if r.stdout else ""
    c.check("… and says first what it does and how long it can take", "main" in first and "minute" in first and "http" not in first, first)
    c.check("… and holds the account until the code comes", (c.state / "login-hold-main.json").exists())
    new = json.loads((c.home / ".claude.json").read_text())["projects"]
    c.check("… it trusted one small folder of its own, not the queue's whole data folder", list(new) == [str(c.data / "sign-in")], (before, new))
    r = c.q("account", "code", "FAKE-CODE-1")
    c.check("… and the code signs it in", r.returncode == 0 and "signed in again" in r.out, r.out)
    c.nothing_left()


def slow_start(c):
    """Plugins and MCP servers: keys typed before Claude is up are lost, so /login waits for the prompt. From inside a Claude session
    (Varys runs q), its markers don't reach the new one."""
    r = c.q("account", "renew", "second", FAKE_SLOW="5", CLAUDECODE="1", OPQ_ROLE="godfather")
    c.check("a slow start still gets the link", r.returncode == 0 and LINK in r.out, (r.out, c.log()))
    c.check("… the caller's session markers stay out", "CLAUDECODE=None OPQ_ROLE=None" in c.log(), c.log())
    r = c.q("account", "cancel")
    c.check("… cancel", r.returncode == 0, r.out)
    c.nothing_left("second")


def dies(c):
    r = c.q("account", "renew", "main", FAKE_DIES="1")
    c.check("Claude dying is an error, at once, not after the whole wait", r.returncode != 0 and r.secs < 12, (r.returncode, r.secs, r.out))
    c.check("… with the cause from its screen", "no space left on device" in r.out, r.out)
    c.check("… never a token", "TTTTTT" not in r.out, r.out)
    c.check("… and the way that works: varys, /login", "`varys`" in r.out and "/login" in r.out, r.out)
    c.nothing_left()
    ev = c.py("import opq; print([e['text'] for e in opq.db().execute(\"SELECT text FROM events WHERE kind='account'\")])")
    c.check("… noted in the queue's log, without the screen", "no link" in ev and "TTTTTT" not in ev and "device" not in ev, ev)
    r = c.q("account", "renew", "second", FAKE_DIES="1")
    c.check("another account's way by hand is on its own folder, not Varys's", "CLAUDE_CONFIG_DIR=~/.claude2" in r.out and "`varys`" not in r.out, r.out)


def no_link(c):
    r = c.q("account", "renew", "main", FAKE_NOLINK="1", OPQ_LOGIN_WAIT="10")
    c.check("no link in time is an error that says so", r.returncode != 0 and "10 seconds" in r.out, r.out)
    c.check("… with what is on the screen, its long strings and addresses hidden", "Connecting to" in r.out and "Abc123def456" not in r.out
            and "someone@" not in r.out, r.out)
    c.nothing_left()


def wont_start(c):
    """sessions.start refusing was swallowed: its own words are the cause now."""
    out = c.py("import sessions, opq_accounts as oa\n"
               "def no(*a, **k):\n    sessions.LAST_ERROR = 'the server did not start'; return False\n"
               "sessions.start = no\n"
               "for f in (lambda: oa.renew('main'), lambda: oa.start_login('third'), lambda: oa.start_token('fourth')):\n"
               "    try:\n        f(); print('NO ERROR')\n    except ValueError as e:\n        print('ERR', e)")
    c.check("a session that doesn't start says why, for all three", out.count("the server did not start") == 3 and "NO ERROR" not in out, out)
    c.check("… the folder made for the new account is gone again", not (c.home / ".claude3").exists())
    c.nothing_left()


def words(c):
    """What a screen may say in an error, on the screens herdr and tmux really gave."""
    shell = "me@pc:~/data/sign-in$  unset HISTFILE; exec /bin/sh /home/me/.local/state/varys/herdr/gf-login-main.sh"
    out = c.py(f"import opq_accounts as oa\nshell = {shell!r}\nerr = 'Error: cannot start'\n"
               "print(oa._screen_words(shell + chr(10) + err) == err, oa._screen_words(err + chr(10) + shell) == err)\n"
               f"print(oa._screen_words('go to {LINK} me@x.org code Abc-123_def456Abc123def456#st4te sk-' + 'ant-oat01-short'))")
    c.check("the shell's own line goes, the error stays, above it or below", out.splitlines()[:1] == ["True True"], out)
    c.check("… links lose their query; codes, tokens, addresses go", out.splitlines()[-1] == "go to https://claude.ai/oauth/authorize … code … …", out)


def ctrl_c(c):
    for args, name in ((("account", "renew", "main"), "main"), (("account", "add", "third"), "third"), (("account", "add", "fourth", "--token"), "fourth")):
        n = c.log().count("start [")
        p = subprocess.Popen([sys.executable, str(HERE / "q"), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=c.home,
                             env={**c.env, "FAKE_NOLINK": "1", "OPQ_LOGIN_WAIT": "40"}, start_new_session=True)
        end = time.time() + 20
        while time.time() < end and c.log().count("start [") == n:
            time.sleep(0.1)
        time.sleep(1)
        # the terminal sends it to everything in the foreground; a closed terminal sends HUP
        os.killpg(p.pid, signal.SIGHUP if name == "third" else signal.SIGINT)
        out, err = p.communicate(timeout=30)
        c.check(f"{' '.join(args)}: Ctrl+C stops it in plain words", p.returncode == 130 and "Traceback" not in err and "topped" in out + err, (p.returncode, out, err))
        c.nothing_left(name)
        c.check("… and no folder", not (c.home / ".claude3").exists())


def add(c):
    r = c.q("account", "add")
    c.check("add walks the first screens to the link", r.returncode == 0 and LINK in r.out and "third" in r.out, (r.out, c.log()))
    c.check("… after a line that says how long", "minute" in (r.stdout.splitlines() or [""])[0], r.out)
    r = c.q("account", "code", "FAKE-CODE-1")
    c.check("… and the code adds it", r.returncode == 0 and "Logged in" in r.out, r.out)
    c.nothing_left("third")
    r = c.q("account", "add", "fourth", FAKE_DIES="1")
    c.check("add failing names the cause, the way by hand, and leaves no folder", r.returncode != 0 and "no space left" in r.out and "q account finish fourth --dir ~/.claude4" in r.out
            and not (c.home / ".claude4").exists(), r.out)
    c.nothing_left("fourth")
    shutil.copytree(c.home / ".claude2", c.home / ".claude4")  # they signed in by hand
    r = c.q("account", "finish", "fourth", "--dir", str(c.home / ".claude4"))
    c.check("… and the way by hand ends well", r.returncode == 0 and "Logged in: fourth" in r.out, r.out)


def token(c):
    r = c.q("account", "add", "fourth", "--token")
    c.check("a token seat gets its link", r.returncode == 0 and LINK in r.out and "minute" in r.stdout.splitlines()[0], (r.out, c.log()))
    r = c.q("account", "code", "FAKE-CODE-1")
    c.check("… and the code its token, never shown", r.returncode == 0 and "The token works" in r.out and "TTTTTT" not in r.out, r.out)
    c.nothing_left("fourth")
    r = c.q("account", "renew", "fourth", FAKE_DIES="1")
    c.check("a token renewal failing says why at once, keeps the token it had", r.returncode != 0 and r.secs < 12 and "no space left" in r.out and "TTTTTT" not in r.out
            and "claude setup-token" in r.out, (r.secs, r.out))
    c.nothing_left("fourth")


CASES = (untrusted_folder, slow_start, dies, no_link, wont_start, words, ctrl_c, add, token)
want = [w for w in sys.argv[1:]]
jobs = [(f, b) for b in ("tmux", "herdr") for f in CASES if b == "tmux" or shutil.which("herdr") if not want or any(w in f"{b}:{f.__name__}" for w in want)]


def run(job):
    f, backend = job
    c = Case(f.__name__, backend)
    t = time.time()
    try:
        f(c)
    except Exception:  # noqa: BLE001
        c.check("ran to the end", False, traceback.format_exc()[-1500:])
    finally:
        c.end()
    print(f"  {backend}:{f.__name__} {time.time() - t:.0f}s", flush=True)


with ThreadPoolExecutor(6) as ex:
    list(ex.map(run, jobs))
if not shutil.which("herdr"):
    print("  (herdr isn't installed: its half was skipped)")
print("account sign-in: all passed" if not fails else f"account sign-in: {fails} FAILED")
sys.exit(1 if fails else 0)
