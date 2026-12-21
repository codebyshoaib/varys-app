"""opq_vampire — Vampire seats as Varys accounts (#334).

Vampire (companion-repo's `vampire` skill) is a small hosted broker holding a pool of one-year `claude setup-token`
tokens, each with an owner, a reserve, hours and a lease limit. This module lets Varys lease from it:

    ACCOUNTS=main=~/.claude,second=~/.claude2,acme28=vampire:acme28@~/.claude3

`vampire:<seat>` is a seat of the pool; `@<folder>` is the config folder its sessions run in (their transcripts and
settings; default ~/.config/varys/vampire/<seat>). Everything else in Varys sees an ordinary token seat:
  - usage comes from the broker's /status (no probe here, and no token needed to read it);
  - a LEASE is taken when a session is about to start on it (opq_vampire.ensure, from q-dispatch's launch). Design B (#385): the
    seat's token never reaches this computer. The lease answer is a lease key (vl_…); it goes into the folder's settings.json env
    (mode 600) as ANTHROPIC_BASE_URL=<broker>/relay + ANTHROPIC_AUTH_TOKEN=<key>, so Claude Code talks to the broker's relay, which
    adds the token. The tick renews the lease while sessions run there (tend); when none has run for IDLE seconds it is released and
    the two variables taken out again. The key is worth nothing once its lease ends, and `vampire lease revoke` cuts it at once;
  - broker down, or the seat paused or dead there: the account is skipped (usage auth "vampire-down" / "token-refused");
    running sessions carry on, `main` and `second` are untouched, nothing else changes.

The broker enforces its own lines (owner reserve, hours, 5-hour line) beside Varys's (HARD_CAP_7D, ACCOUNT_MODES); both
are the same numbers from the same rule. Standard library only; a key is never printed, logged or put in an argument, and
a seat token is never written anywhere (an old-design broker that answers with one is refused).
"""
from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

PREFIX = "vampire:"
MARKER = ".vampire-seat"
RENEW_EVERY = 20 * 60     # a lease lasts two hours at the broker; the tick renews it this often while sessions run
IDLE = 10 * 60            # no session this long: release the lease and take the token out
USAGE_TTL = 120


def parse(value: str):
    """'vampire:acme28' or 'vampire:acme28@~/.claude3' -> (seat, folder); None for an ordinary account value."""
    v = (value or "").strip()
    if not v.startswith(PREFIX):
        return None
    seat, _, folder = v[len(PREFIX):].partition("@")
    seat = seat.strip()
    if not seat:
        return None
    return seat, os.path.expanduser(folder.strip()) if folder.strip() else default_folder(seat)


def default_folder(seat: str) -> str:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return str(base / "varys" / "vampire" / seat)


def prepare(seat: str, folder: str) -> None:
    """The folder exists, says whose it is (the marker the low-level checks read), and a fresh one skips the first-run
    questions. Idempotent and cheap: it runs on every accounts() call."""
    m = Path(folder, MARKER)
    try:
        if m.read_text().strip() == seat:
            return
    except OSError:
        pass
    try:
        Path(folder).mkdir(parents=True, exist_ok=True)
        m.write_text(seat + "\n")
        s = Path(folder, "settings.json")
        if not s.exists():
            s.write_text(json.dumps({"skipDangerousModePermissionPrompt": True}))
            os.chmod(s, 0o600)
        c = Path(folder, ".claude.json")
        if not c.exists():
            c.write_text(json.dumps({"hasCompletedOnboarding": True}))
    except OSError:
        pass


def seat_of_dir(folder) -> str | None:
    """The seat a config folder belongs to, from its marker; None for any other folder."""
    try:
        return Path(os.path.expanduser(str(folder)), MARKER).read_text().strip() or None
    except OSError:
        return None


# ── the broker ───────────────────────────────────────────────────────────────────────────────

def _conf(env: str, fname: str) -> str:
    v = (os.environ.get(env) or "").strip()
    if v:
        return v
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "vampire"
    try:
        return (base / fname).read_text().strip()
    except OSError:
        return ""


def call(method: str, path: str, body=None, timeout: int = 15):
    """(status, json). OSError when the broker can't be reached (or isn't configured)."""
    url, key = _conf("VAMPIRE_URL", "url").rstrip("/"), _conf("VAMPIRE_KEY", "key")
    if not url or not key:
        raise OSError("no Vampire broker address or client key on this computer")
    req = urllib.request.Request(url + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"content-type": "application/json", "authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {"ok": False, "reason": f"HTTP {e.code}"}
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise OSError(type(e).__name__) from None


def _state_file(name: str) -> Path:
    import opq
    return opq.STATE_DIR / f"vampire-{name}.json"


def _load(name: str) -> dict:
    try:
        return json.loads(_state_file(name).read_text())
    except (OSError, ValueError):
        return {}


def _save(name: str, st: dict | None):
    f = _state_file(name)
    if st:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(st))
    else:
        try:
            f.unlink()
        except OSError:
            pass


def usage(seat: str, max_age: int = USAGE_TTL, now: float | None = None) -> dict:
    """The seat's usage in opq.usage()'s shape, from the broker's /status. Unreachable, missing or paused at the broker:
    ok False with auth "vampire-down" (nothing starts there, no login is attempted); dead there: auth "token-refused"."""
    import opq
    now = time.time() if now is None else now
    cache = opq.STATE_DIR / f"usage-vampire-{seat}.json"
    try:
        c = json.loads(cache.read_text())
        if now - c.get("at", 0) < min(max_age, c.get("ttl", USAGE_TTL)):
            return c
    except (OSError, ValueError):
        pass
    out = {"ok": False, "at": now, "via": "vampire", "kind": "token", "ttl": USAGE_TTL}
    try:
        st, d = call("GET", "/status")
        row = next((s for s in (d.get("seats") or []) if s.get("name") == seat), None) if st == 200 else None
        if st != 200:
            out.update(auth="vampire-down", error=f"the Vampire broker said {st}", ttl=60)
        elif row is None:
            out.update(auth="vampire-down", error=f"the Vampire pool has no seat called {seat}", ttl=60)
        elif row.get("state") == "dead":
            out.update(auth="token-refused", error="the pool says this seat's token was refused (dead)", refused_at=now)
        elif row.get("state") != "active":
            out.update(auth="vampire-down", error=f"the pool has {seat} {row.get('state')}", ttl=60)
        elif not row.get("usage_ok"):
            out["error"] = "the pool has no usage reading for this seat yet"
        else:
            out.update(ok=True, five_hour=row.get("five_hour") or 0.0, seven_day=row.get("seven_day") or 0.0,
                       five_hour_resets=row.get("five_hour_resets"), seven_day_resets=row.get("seven_day_resets"),
                       locked=bool(row.get("locked")), owner_window=row.get("window"), in_window=row.get("in_window"))
    except OSError as e:
        out.update(auth="vampire-down", error=f"the Vampire broker isn't answering ({e})", ttl=60)
    try:
        opq.STATE_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(out))
    except OSError:
        pass
    return out


# ── leases ───────────────────────────────────────────────────────────────────────────────────

def _session_id(name: str) -> str:
    return f"godfather-{socket.gethostname()}-{name}"


BASE_VAR, KEY_VAR = "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN"
LEGACY_VARS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")   # a seat token left by design A would win over the lease key


def _settings(folder: str) -> dict:
    try:
        d = json.loads(Path(folder, "settings.json").read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _write_settings(folder: str, d: dict):
    p = Path(folder, "settings.json")
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d))
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def pinned_key(folder: str):
    """The lease key in the folder's settings.json env (ANTHROPIC_AUTH_TOKEN, vl_…), or None."""
    k = str(((_settings(folder).get("env") or {}) if isinstance(_settings(folder).get("env"), dict) else {}).get(KEY_VAR) or "").strip()
    return k if k.startswith("vl_") else None


def _pin(folder: str, key: str, seat: str):
    """Point the folder's sessions at the broker's relay with the lease key. Removes any seat token design A left there."""
    if not str(key).startswith("vl_"):
        raise ValueError("not a lease key")
    s = _settings(folder)
    env = dict(s.get("env") or {})
    for v in LEGACY_VARS:
        env.pop(v, None)
    env[BASE_VAR] = _conf("VAMPIRE_URL", "url").rstrip("/") + "/relay"
    env[KEY_VAR] = key
    s["env"] = env
    _write_settings(folder, s)
    try:
        import opq_seats
        opq_seats.unpin(folder)   # the date record and the original's older file of a token that is gone
    except (OSError, ValueError, ImportError):
        pass


def _unpin(folder: str):
    """Take the gateway pin out (only a lease key and the relay address: another ANTHROPIC_* setting of the folder's stays)."""
    s = _settings(folder)
    env = dict(s.get("env") or {})
    if str(env.get(KEY_VAR) or "").startswith("vl_"):
        env.pop(KEY_VAR)
        if str(env.get(BASE_VAR) or "").endswith("/relay"):
            env.pop(BASE_VAR)
        if env:
            s["env"] = env
        else:
            s.pop("env", None)
        try:
            _write_settings(folder, s)
        except OSError:
            pass
    try:
        import opq_seats
        opq_seats.unpin(folder)
    except (OSError, ValueError, ImportError):
        pass


def ensure(name: str, folder: str, seat: str, now: float | None = None, force: bool = False):
    """Hold a lease on the seat and have its lease key (and the relay address) in the folder. -> (ok, why). Refused or unreachable:
    the key is taken out (only one this module put there), so nothing new starts there; running sessions keep the key they started
    with until their lease ends. The broker never sends a seat token; an old-design one that does is refused."""
    now = time.time() if now is None else now
    st = _load(name)
    if not force and st.get("lease") and now - st.get("renewed", 0) < RENEW_EVERY and pinned_key(folder):
        st["busy"] = now
        _save(name, st)
        return True, "leased"
    try:
        code, r = call("POST", "/lease", {"session": _session_id(name), "purpose": f"godfather {name}", "seat": seat})
    except OSError as e:
        if st.get("lease"):  # a token this module put there goes; one it has no record of (a seat being moved here) stays
            _unpin(folder)
            _save(name, None)
        return False, f"the Vampire broker isn't answering ({e}): {name} is skipped"
    if code != 200 or not r.get("ok"):
        if st.get("lease"):
            _unpin(folder)
            _save(name, None)
        return False, f"the Vampire pool won't lease {seat}: {r.get('reason') or code}"[:300]
    if not str(r.get("key") or "").startswith("vl_"):   # design A answered with a token: don't write it anywhere
        return False, "the Vampire broker still hands out raw tokens: deploy its relay build (design B) first"
    _pin(folder, r["key"], seat)
    _save(name, {"lease": r["lease"], "seat": r["seat"], "renewed": now, "busy": now, "since": st.get("since") or now})
    return True, "leased"


def release(name: str, folder: str):
    st = _load(name)
    if st.get("lease"):
        try:
            call("POST", f"/lease/{st['lease']}/release", {})
        except OSError:
            pass  # it expires at the broker
    _unpin(folder)
    _save(name, None)


def tend(accounts, now: float | None = None) -> list[str]:
    """Each tick, for every Vampire account: sessions running there -> keep the lease alive; none for IDLE seconds -> release."""
    import opq
    now = time.time() if now is None else now
    lines = []
    for a in accounts:
        seat = a.get("seat")
        if not seat:
            continue
        name, folder = a["name"], a["dir"]
        st = _load(name)
        if opq.live_sessions(folder):
            if st.get("lease") and now - st.get("renewed", 0) >= RENEW_EVERY:
                ok, why = ensure(name, folder, seat, now, force=True)
                lines.append(f"vampire: {name} lease renewed" if ok else f"vampire: {name}: {why}; running sessions finish on their token")
            elif st.get("lease"):
                st["busy"] = now
                _save(name, st)
        elif st.get("lease") and now - st.get("busy", now) >= IDLE:
            release(name, folder)
            lines.append(f"vampire: {name} idle, lease released and the token taken out")
    return lines
