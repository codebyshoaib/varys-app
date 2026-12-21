"""sessions_bg — the sessions API on Claude Code's own background sessions (`claude --bg`), for native Windows (#263 step 2).
Standard library only; pyte (the screen reader) is imported when a screen is read, and lives in Varys's own venv.

sessions.py hands every public call to this module when SESSIONS_BACKEND=bg (the default on Windows). Same verbs, same
returns as the other backend; what differs is what a session is: Claude itself, kept by Claude Code's background service
(there is no terminal multiplexer on Windows, and no console host to build). What the spike on 2.1.341 found (10 Dec):

  start     `claude --bg [flags] [prompt]` prints "backgrounded · <id> · <name>"; --name/-n, --remote-control, --model,
            --effort, --settings and --permission-mode pass through, and hooks fire. The folder must be trusted already.
  list      `claude agents --json [--all]`: {pid, id, cwd, kind, startedAt (ms), sessionId, name, status, state}. A session of
            ours is a kind "background" one with this exact name; --all adds the finished ones (exited()).
  type      the bytes of `printf … | claude attach <id>` reach the session as keystrokes; attach ends when its input does.
  read      `claude attach <id>` opens with one full redraw of the screen: the bytes go through pyte and come back as rows
            (colours as SGR runs, faint text as ESC[2m, which the prompt-box reader looks for). `claude logs` is only the
            tail of the raw stream (diffs), so it is the fallback for a screen that won't draw.
  close     `claude stop <id>`, then `claude rm <id>`, then the process itself if it is still there.

Not carried over: size (the service picks the terminal), keep_on_exit (a finished session stays listed until rm),
own_scope (no scope to put it in), history above what the redraw shows (the conversation is in the session's file).
Caps become a Job Object on the session's process (winjob.py), on Windows only.
"""
from __future__ import annotations

import codecs
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time

import portable
import winjob

TIMEOUT = 20
LAST_ERROR = ""  # why the last start() failed, in Claude's words
COLS, ROWS = 200, 50  # what the redraw is read at: Claude Code's own default for a background session
_claude_exe: str | None = None  # the claude start() was given (a test's stand-in, a full path); else the one on PATH


def claude() -> str:
    """The claude program every call here runs."""
    return _claude_exe or os.environ.get("SESSIONS_CLAUDE") or shutil.which("claude") or "claude"


def _run(args: list[str], timeout: int = TIMEOUT, env: dict | None = None, cwd: str | None = None) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run([claude(), *args], capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd,
                              encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None


def _ok(r) -> bool:
    return r is not None and r.returncode == 0


# ── what is running ──────────────────────────────────────────────────────────────────────────

def _agents(everything: bool = False) -> list[dict]:
    """Every background session `claude agents --json` lists (--all: the finished ones too), as dicts."""
    r = _run(["agents", "--json", *(["--all"] if everything else [])])
    if not _ok(r):
        return []
    try:
        rows = json.loads(r.stdout)
    except ValueError:
        return []
    return [a for a in rows if isinstance(a, dict) and a.get("kind") == "background" and a.get("id")]


def _find(name: str, everything: bool = False) -> dict | None:
    """The session called exactly this (the newest, if an old one with the name is still listed)."""
    hits = [a for a in _agents(everything) if a.get("name") == name]
    return max(hits, key=lambda a: a.get("startedAt") or 0) if hits else None


def all_panes() -> list[tuple[str, str]]:
    """(session name, process pid) of every session."""
    return [(a["name"], str(a["pid"])) for a in _agents() if a.get("name") and a.get("pid")]


def panes() -> dict:
    """{session name: the pid of its Claude process} for every session ({} when none, or no backend)."""
    out = {}
    for name, pid in all_panes():
        out.setdefault(name, pid)
    return out


def names() -> list[str]:
    return [a["name"] for a in _agents() if a.get("name")]


def alive(name: str) -> bool:
    return _find(name) is not None


def pid(name: str) -> str | None:
    a = _find(name)
    return str(a["pid"]) if a and a.get("pid") else None


def created(name: str) -> int | None:
    a = _find(name)
    return int(a["startedAt"]) // 1000 if a and a.get("startedAt") else None


def cwd(name: str) -> str | None:
    a = _find(name)
    return a.get("cwd") or None if a else None


def exited(name: str) -> bool:
    """It has ended but is still listed (until rm), so its last screen can be read."""
    return _find(name) is None and _find(name, everything=True) is not None


# ── typing ───────────────────────────────────────────────────────────────────────────────────

KEYS = {"enter": "\r", "c-m": "\r", "return": "\r", "escape": "\x1b", "esc": "\x1b", "tab": "\t", "btab": "\x1b[Z", "space": " ",
        "bspace": "\x7f", "backspace": "\x7f", "up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C", "left": "\x1b[D",
        "home": "\x1b[H", "end": "\x1b[F", "pageup": "\x1b[5~", "ppage": "\x1b[5~", "pagedown": "\x1b[6~", "npage": "\x1b[6~",
        "dc": "\x1b[3~", "delete": "\x1b[3~"}


def key_bytes(key: str) -> str:
    """One key as the bytes a terminal sends for it: Enter, C-m, Escape, Up, Down, C-c, M-b, F5, a single character y …"""
    low = key.lower()
    if low in KEYS:
        return KEYS[low]
    if re.fullmatch(r"c-[a-z]", low):  # Ctrl-letter: 1-26
        return chr(ord(low[2]) - 96)
    if re.fullmatch(r"c-[\[\\\]^_]", low):
        return chr(ord(low[2]) & 0x1f)
    if re.fullmatch(r"m-.", key, re.I):  # Alt: an escape before it
        return "\x1b" + key[2:]
    m = re.fullmatch(r"f([1-9]|1[0-2])", low)
    if m:
        return {1: "\x1bOP", 2: "\x1bOQ", 3: "\x1bOR", 4: "\x1bOS"}.get(int(m.group(1))) or \
            "\x1b[" + {5: "15", 6: "17", 7: "18", 8: "19", 9: "20", 10: "21", 11: "23", 12: "24"}[int(m.group(1))] + "~"
    return key  # a single character, or text, goes as it is


def _send(name: str, data: str) -> bool:
    """The bytes into the session, as `claude attach` takes them on its input. Held open a moment: attach forwards what it
    has read when it sees the end of its input, but a close the same instant has been seen to drop it."""
    a = _find(name)
    if not a:
        return False
    try:
        p = subprocess.Popen([claude(), "attach", a["id"]], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    except OSError:
        return False
    try:
        p.stdin.write(data.encode("utf-8"))
        p.stdin.flush()
        time.sleep(0.4)
        p.stdin.close()
        p.wait(timeout=10)
    except (OSError, subprocess.SubprocessError):
        _stop(p)
        return False
    return True


def _stop(p: subprocess.Popen):
    try:
        p.kill()
        p.wait(timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def type(name: str, text: str, paste: bool = False) -> bool:  # noqa: A001 (the interface's verb)
    """Type text into the session as it is, without pressing Enter. paste: as one bracketed paste, so newlines stay
    inside one message instead of sending it line by line."""
    return _send(name, f"\x1b[200~{text}\x1b[201~" if paste else text)


def keys(name: str, *keys: str) -> bool:  # noqa: A002
    """Press keys by name: Enter (or C-m), Escape, Up, Down, C-c, or a single character such as y."""
    return _send(name, "".join(key_bytes(k) for k in keys))


# ── reading ──────────────────────────────────────────────────────────────────────────────────

def _capture(sid: str, quiet: float = 0.5, limit: float = 8.0) -> bytes | None:
    """What `claude attach` prints on its way in (the full redraw), read until it goes quiet; None when nothing came."""
    try:
        p = subprocess.Popen([claude(), "attach", sid], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return None
    buf = bytearray()
    last = [0.0]

    def pump():
        while True:
            chunk = p.stdout.read1(65536) if hasattr(p.stdout, "read1") else p.stdout.read(4096)
            if not chunk:
                return
            buf.extend(chunk)
            last[0] = time.time()

    t = threading.Thread(target=pump, daemon=True)
    t.start()
    start = time.time()
    # "Attaching…" comes first; the redraw (ESC[2J) after it is the screen. Done once it has come and nothing follows for `quiet`.
    while time.time() - start < limit:
        time.sleep(0.05)
        if buf.count(b"\x1b[2J") >= 2 and last[0] and time.time() - last[0] >= quiet:
            break
        if p.poll() is not None and not t.is_alive():
            break
    try:
        p.stdin.close()
    except OSError:
        pass
    try:
        p.wait(timeout=3)
    except subprocess.SubprocessError:
        _stop(p)
    t.join(timeout=1)
    return bytes(buf) or None


# Sequences pyte can't read and would print as text: the keyboard-protocol ones (ESC[<u, ESC[?u, ESC[>4m, ESC[>0q) that
# attach writes around the screen. Left in, the two ESC[<u at its end showed up as "uu" in the prompt box (live check, 10 Dec).
_UNREADABLE = re.compile(r"\x1b\[[<=>][0-9;:]*[A-Za-z~]|\x1b\[\?[0-9;:]*u")


def _pyte():
    """pyte, or an ImportError that says what to install (it is not a dependency anywhere but Varys's Windows venv)."""
    import pyte
    return pyte


def _screen_class(pyte):
    class Screen(pyte.HistoryScreen):
        """pyte has no faint text (SGR 2), and a prompt box's placeholder is told apart by it. Faint rides on blink, which
        Claude Code never uses: 2 → 5, and 22/0 clear it again."""

        def select_graphic_rendition(self, *attrs):
            out, it = [], iter(attrs)
            for a in it:
                if a in (38, 48):  # its parameters (5;n or 2;r;g;b) are numbers, not attributes
                    n = next(it, None)
                    out += [a] + ([n] if n is not None else [])
                    out += [next(it, 0) for _ in range(3 if n == 2 else 1 if n == 5 else 0)]
                elif a == 2:
                    out.append(5)
                elif a == 22:
                    out += [22, 25]
                else:
                    out.append(a)
            super().select_graphic_rendition(*out)
    return Screen


NAMED = {"black": 0, "red": 1, "green": 2, "brown": 3, "yellow": 3, "blue": 4, "magenta": 5, "cyan": 6, "white": 7}


def _sgr(ch, default) -> str:
    """The escape code that makes the next characters look like ch ("" for plain)."""
    if (ch.fg, ch.bg, ch.bold, ch.italics, ch.underscore, ch.strikethrough, ch.reverse, ch.blink) == default:
        return ""
    codes = []
    if ch.blink:
        codes.append("2")  # faint (see _screen_class)
    if ch.bold:
        codes.append("1")
    if ch.italics:
        codes.append("3")
    if ch.underscore:
        codes.append("4")
    if ch.reverse:
        codes.append("7")
    if ch.strikethrough:
        codes.append("9")
    for color, base in ((ch.fg, 30), (ch.bg, 40)):
        if color == "default":
            continue
        if color in NAMED:
            codes.append(str(base + NAMED[color]))
        elif color.startswith("bright") and color[6:] in NAMED:
            codes.append(str(base + 60 + NAMED[color[6:]]))
        elif re.fullmatch(r"[0-9a-f]{6}", color):
            codes.append(f"{base + 8};2;{int(color[:2], 16)};{int(color[2:4], 16)};{int(color[4:], 16)}")
    return "\x1b[" + ";".join(codes) + "m" if codes else ""


def _row(line: dict, columns: int, default_char, colours: bool) -> str:
    """One screen line as text (colours: with its SGR runs, reset before the line ends), trailing blanks dropped."""
    cells = [line[x] for x in range(columns)]
    default = (default_char.fg, default_char.bg, default_char.bold, default_char.italics, default_char.underscore,
               default_char.strikethrough, default_char.reverse, default_char.blink)
    while cells and cells[-1].data in (" ", "") and (cells[-1].fg, cells[-1].bg, cells[-1].bold, cells[-1].italics,
                                                     cells[-1].underscore, cells[-1].strikethrough, cells[-1].reverse,
                                                     cells[-1].blink) == default:
        cells.pop()
    if not colours:
        return "".join(c.data for c in cells)
    out, cur = [], ""
    for c in cells:
        want = _sgr(c, default)
        if want != cur:
            out.append("\x1b[0m" if cur else "")
            out.append(want)
            cur = want
        out.append(c.data)
    if cur:
        out.append("\x1b[0m")
    return "".join(out)


def render(data: bytes, colours: bool = False, history: int | str = 0, join: bool = False,
           columns: int = COLS, rows: int = ROWS) -> str:
    """The screen a stream of terminal bytes leaves (plus history lines of what scrolled off above it), as text."""
    pyte = _pyte()
    screen = _screen_class(pyte)(columns, rows, history=100000)
    stream = pyte.Stream(screen)
    stream.feed(_UNREADABLE.sub("", codecs.getincrementaldecoder("utf-8")("replace").decode(data)))
    lines = []
    if history:
        above = list(screen.history.top)
        lines += above if history == "all" else above[-int(history):]
    lines += [screen.buffer[y] for y in range(screen.lines)]
    text = [_row(ln, screen.columns, screen.default_char, colours) for ln in lines]
    if join:  # a line the screen wrapped (full to its last column) goes on in the next one
        merged, wrap = [], False
        for ln, src in zip(text, lines):
            if merged and wrap:
                merged[-1] += ln
            else:
                merged.append(ln)
            wrap = src[screen.columns - 1].data not in (" ", "")
        text = merged
    while text and not text[-1].strip():
        text.pop()
    return "\n".join(text) + "\n" if text else ""


def read(name: str, colours: bool = False, history: int | str = 0, join: bool = False) -> str | None:
    """The session's screen as text, None when it can't be read. colours: keep the escape codes (a prompt box's faint
    placeholder is told apart by them). history: the lines that scrolled off during the redraw too (what is above that is
    in the conversation's file). join: a line the screen wrapped comes back whole."""
    a = _find(name)
    if not a:
        return None
    data = _capture(a["id"])
    if data is None:
        return None
    try:
        return render(data, colours=colours, history=history, join=join)
    except ImportError:
        r = _run(["logs", a["id"]])  # no pyte: the raw tail of the stream, so a caller sees something rather than nothing
        return r.stdout if _ok(r) else None


# ── starting and stopping ────────────────────────────────────────────────────────────────────

def _words(argv: list[str] | str) -> list[str]:
    """The command as words. A shell wrapper ([shell, "-ic", "claude --flag 'a b'"], what rc.py gives the other backend)
    is looked through: the inner command line is split as that shell would."""
    if isinstance(argv, str):
        return shlex.split(argv, posix=os.name != "nt")
    words = list(argv)
    if len(words) == 3 and re.fullmatch(r"-[a-z]*c[a-z]*", words[1]) and os.path.basename(words[0]) in ("bash", "zsh", "sh", "dash", "fish"):
        return shlex.split(words[2])
    return words


def _is_claude(word: str) -> bool:
    return re.sub(r"\.(exe|cmd|bat)$", "", os.path.basename(word.replace("\\", "/")), flags=re.I).lower() == "claude"


def start(name: str, argv: list[str] | str, cwd: str | None = None, env: dict | None = None,
          size: tuple[int, int] | None = None, keep_on_exit: bool = False, caps: dict | None = None,
          own_scope: bool = False) -> bool:
    """Start a background session running claude (argv: its program and flags, optionally a last word that is the first
    message) in cwd. env: None keeps the caller's environment; a dict is the session's whole environment. Anything but
    claude is refused: this backend is Claude Code's own. caps: {slice, high, max, swap[, cpu_weight, cpu_quota]} become a
    Job Object on Windows and are skipped, with a line on stderr, elsewhere. True when it started."""
    global LAST_ERROR, _claude_exe
    LAST_ERROR = ""
    try:
        words = _words(argv)
    except ValueError as e:
        LAST_ERROR = f"couldn't read the command: {e}"
        return False
    if not words or not _is_claude(words[0]):
        LAST_ERROR = "the bg backend runs claude only"
        return False
    if _find(name):
        LAST_ERROR = f"duplicate session: {name}"
        return False
    _claude_exe = words[0] if os.path.isabs(words[0]) else None
    flags = words[1:]
    if not any(f in ("-n", "--name") or f.startswith("--name=") for f in flags):
        flags = ["--name", name, *flags]  # how this module finds it again
    if env is not None:
        env = dict(env)
    r = None
    try:
        r = subprocess.run([claude(), "--bg", *flags], capture_output=True, text=True, timeout=90, env=env, cwd=cwd,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        LAST_ERROR = f"{type(e).__name__}: {e}"
        return False
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if r.returncode != 0 or "backgrounded" not in out:
        LAST_ERROR = out or f"claude --bg exited {r.returncode}"
        return False
    deadline = time.time() + 10  # listed before this returns, so alive() is true the moment start() is
    while time.time() < deadline and not _find(name):
        time.sleep(0.2)
    if caps:
        _apply_caps(name, caps)
    return True


def _apply_caps(name: str, caps: dict):
    p = pid(name)
    ok, why = winjob.apply(name, p, caps) if p else (False, "no process yet")
    if not ok:
        print(f"rc-new: memory caps skipped for '{name}' ({why})", file=sys.stderr)


def close(name: str) -> bool:
    """End the session and everything in it at once (no /exit: callers that want Claude to end cleanly type it first)."""
    a = _find(name, everything=True)
    if not a:
        return False
    stopped = _ok(_run(["stop", a["id"]]))
    removed = _ok(_run(["rm", a["id"]]))
    p = a.get("pid")
    if p and portable.pid_alive(p):  # left standing: end the process and what it started
        end = time.time() + 3
        while time.time() < end and portable.pid_alive(p):
            time.sleep(0.2)
        if portable.pid_alive(p):
            _kill_tree(int(p))
    return stopped or removed


def _kill_tree(pid_: int):
    try:
        if portable.WINDOWS:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid_)], capture_output=True, timeout=20)
        else:
            import signal
            os.kill(pid_, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError):
        pass


def clear(name: str) -> bool:
    """Forget the session's scrollback: a screen read shows only what is on the screen now, so nothing is kept to forget."""
    return alive(name)


def keep_on_exit(name: str, on: bool = True) -> bool:
    """A finished session stays listed until rm, so there is nothing to switch on; True while it is there."""
    return _find(name, everything=True) is not None


def wait_gone(name: str, secs: float = 10) -> bool:
    end = time.time() + secs
    while time.time() < end:
        if not alive(name):
            return True
        time.sleep(0.5)
    return not alive(name)


# ── a person at the keyboard ─────────────────────────────────────────────────────────────────

def attach(name: str, hint: str | None = None):
    """Replace this process with a view of the session in this terminal. hint: a line shown first. Returns only when it
    couldn't attach."""
    a = _find(name)
    if not a:
        return
    if hint:
        print(hint, file=sys.stderr, flush=True)
    sys.stdout.flush()
    if os.name == "nt":  # no exec on Windows: run it here and come back when the person leaves
        subprocess.call([claude(), "attach", a["id"]])
        return
    os.execvp(claude(), [claude(), "attach", a["id"]])


def attach_hint(name: str) -> str:
    """The command a person types to watch the session live."""
    return f"claude attach {name}"


def detach_hint() -> str:
    """How to leave a session running after attaching to it."""
    return "← at an empty prompt (back to `claude agents`)"


def missing() -> list[tuple[str, str]]:
    """What this backend needs that isn't installed: [(program, what it is for)]."""
    lack = [] if shutil.which(claude()) else [("claude", "Claude Code itself keeps each session running in the background")]
    try:
        _pyte()
    except ImportError:
        lack.append(("pyte", "reads each session's screen (a Python package, in Varys's own venv)"))
    return lack


def version() -> str:
    """The backend and its version, e.g. "claude 2.1.341" ("" when it isn't installed)."""
    r = _run(["--version"])
    m = re.match(r"\s*(\S+)", r.stdout) if _ok(r) else None
    return f"claude {m.group(1)}" if m else ""


def default_terminal() -> str:
    """What a session's terminal says it is (TERM)."""
    return "xterm-256color"
