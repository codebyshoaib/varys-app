"""opq_seats — one-year-token seats and the credential watch (#163).

Ported from the original seat_tokens.py (bead bd-i3u5y), with thanks to its author. The file format is the original's, so either tool reads the other's seats: the token lives in the
seat's own <config dir>/settings.json as env.CLAUDE_CODE_OAUTH_TOKEN (mode 600), and <config dir>/.oauth-token.json
records when it was made and when it ends (no token in it). An older <config dir>/.oauth-token (the bare token) still
counts as pinned.

What the original found, and why Varys needs it:
  - A /login keeps a refresh token with a hard end date (refreshTokenExpiresAt) about four weeks after signing in,
    and using the account does not move it. When it passes, the CLI blanks the login and the account reads "not
    logged in" (main, 15 Nov 2026 11:32; the tick noticed at 11:38, after the fact).
  - `claude setup-token` makes a one-year token (Pro, Max, Team, Enterprise). Pinned in a profile's settings.json env,
    every Claude process on that profile uses it, ahead of the /login. It is inference only: no Remote Control and
    no claude.ai connectors (Docs, Drive, claude.ai Slack), so a token seat runs planners and workers, never
    Varys, the back office or the publisher.
  - /api/oauth/usage answers such a token with 429 every time, and /api/oauth/profile with 403. The same 5-hour and
    weekly numbers ride on every /v1/messages reply as anthropic-ratelimit-unified-* headers, as fractions; a
    one-token request is the cheapest one that carries them, and a 429 still carries them (the seat is full).

Standard library only (the gate hook and the tick import it). Nothing here prints, logs or stores a token anywhere but
the seat's settings.json; the error texts never hold one.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import opq_platform as plat

ENV_KEY = "CLAUDE_CODE_OAUTH_TOKEN"
SETUP_TOKEN_PREFIX = "sk-ant-oat01-"
SETUP_TOKEN_DAYS = 365
TOKEN_LEN = 108                  # every sk-ant-oat01 token the original saw is 108 characters
META_FILE = ".oauth-token.json"  # when the pinned token was made, for whom, when it ends (never the token)
LEGACY_FILE = ".oauth-token"     # the original's older contract: the bare token in a file
DAY = 86400
DEFAULT_WARN_DAYS = (5, 1)
ALERTS_FILE = "credential-alerts.json"
PROBE_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_PROBE_MODELS = "claude-haiku-5-5,claude-haiku-4-5"
_READ = object()
_TOKEN_RE = re.compile(re.escape(SETUP_TOKEN_PREFIX) + r"[A-Za-z0-9_\-]+")


# ── small file helpers ───────────────────────────────────────────────────────────────────────

def _read_json(path):
    """dict, or None when the file is absent. Raises ValueError when it exists but is garbage: a caller that WRITES
    must never replace a file it could not read."""
    try:
        raw = Path(path).read_text()
    except FileNotFoundError:
        return None
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"{path} is not valid JSON ({e}): refusing to overwrite it")


def _write_private_json(path, data):
    """Atomic write, mode 600 (the file may hold a credential)."""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=d)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    os.chmod(path, 0o600)


def _iso(ts):
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).strftime("%Y-%m-%d %H:%MZ")


def day_text(ts) -> str:
    """'Mon 1 Dec', or 'Mon 1 Dec 2027' when it isn't this year."""
    d = _dt.datetime.fromtimestamp(ts)
    return d.strftime("%a %-d %b") + (d.strftime(" %Y") if d.year != _dt.date.today().year else "")


def settings_path(cfg_dir):
    return os.path.join(cfg_dir, "settings.json")


# ── pinning ──────────────────────────────────────────────────────────────────────────────────

def pinned_token(cfg_dir):
    """The token the CLI will use for this profile: settings.json env first (what every process sees), then the original's
    older <profile>/.oauth-token file. None when there is none."""
    try:
        s = _read_json(settings_path(cfg_dir)) or {}
    except (ValueError, OSError):
        s = {}
    tok = str(((s.get("env") or {}) if isinstance(s, dict) else {}).get(ENV_KEY) or "").strip()
    if tok:
        return tok
    try:
        v = Path(cfg_dir, LEGACY_FILE).read_text().strip()
        return v or None
    except OSError:
        return None


def is_token_seat(cfg_dir) -> bool:
    """A pinned token, or a Vampire seat's folder (#334: its token is leased per session, so most of the time there is none)."""
    return bool(cfg_dir) and (bool(pinned_token(os.path.expanduser(cfg_dir))) or os.path.exists(os.path.join(os.path.expanduser(cfg_dir), ".vampire-seat")))


def valid_token(token) -> str:
    """The token without whitespace, or ValueError when it isn't a `claude setup-token` token. The error never
    repeats what was given."""
    token = re.sub(r"\s+", "", token or "")
    if not token.startswith(SETUP_TOKEN_PREFIX) or not re.fullmatch(r"[A-Za-z0-9_\-]+", token):
        raise ValueError("that isn't a `claude setup-token` token (one starts sk-ant-oat01-)")
    return token


def pin(cfg_dir, token, email=None, org=None, verified=None, now=None, owner=None):
    """Put the token in the profile's settings.json env (merged, atomic, mode 600) and write the date record."""
    token = valid_token(token)
    s = _read_json(settings_path(cfg_dir))
    s = {} if s is None else s
    if not isinstance(s, dict):
        raise ValueError(f"{settings_path(cfg_dir)} is not a JSON object: refusing to overwrite it")
    env = dict(s.get("env") or {})
    env[ENV_KEY] = token
    s["env"] = env
    _write_private_json(settings_path(cfg_dir), s)
    now = time.time() if now is None else now
    exp = now + SETUP_TOKEN_DAYS * DAY
    meta = {"minted_at": now, "expires_at": exp, "minted": _iso(now), "expires": _iso(exp),
            "email": email, "org": org, "verified": verified, "source": "claude setup-token",
            "note": "token itself lives in settings.json env.CLAUDE_CODE_OAUTH_TOKEN (bd-i3u5y; Varys #163)"}
    if owner:
        meta["owner"] = owner
    _write_private_json(os.path.join(cfg_dir, META_FILE), meta)
    return meta


def unpin(cfg_dir):
    """Take the token out of the profile (settings.json env, the date record, the original's older file moved aside)."""
    changed = False
    s = _read_json(settings_path(cfg_dir))
    if isinstance(s, dict) and ENV_KEY in (s.get("env") or {}):
        env = dict(s["env"])
        env.pop(ENV_KEY)
        if env:
            s["env"] = env
        else:
            s.pop("env")
        _write_private_json(settings_path(cfg_dir), s)
        changed = True
    meta = os.path.join(cfg_dir, META_FILE)
    if os.path.exists(meta):
        os.remove(meta)
        changed = True
    legacy = os.path.join(cfg_dir, LEGACY_FILE)
    if os.path.exists(legacy):
        os.replace(legacy, legacy + ".unpinned-%d" % int(time.time()))
        changed = True
    return changed


def token_meta(cfg_dir) -> dict:
    try:
        return _read_json(os.path.join(cfg_dir, META_FILE)) or {}
    except (ValueError, OSError):
        return {}


# ── expiry ───────────────────────────────────────────────────────────────────────────────────

def login_blob(cfg_dir):
    """The /login credential as the original reads it ({"claudeAiOauth": {...}}), from the file or the macOS Keychain
    (opq_platform.oauth_credentials, which already skips a file holding only connector state); None when none."""
    o = plat.oauth_credentials(cfg_dir, Path.home())
    return {"claudeAiOauth": o} if o else None


def credential_expiry(cfg_dir, now=None, login_blob_=_READ):
    """When does this profile stop working without a person? -> {kind, expires_at, days_left, estimated, dead}.
    kind: "setup-token" | "login" | "none" (the original's words, kept so the alert state reads the same)."""
    now = time.time() if now is None else now
    if pinned_token(cfg_dir):
        exp, est = None, False
        try:
            exp = float(token_meta(cfg_dir).get("expires_at") or 0) or None
        except (TypeError, ValueError):
            exp = None
        if exp is None:
            # no date record (a token put in by hand): the file's date is the best guess
            src = os.path.join(cfg_dir, LEGACY_FILE)
            src = src if os.path.exists(src) else settings_path(cfg_dir)
            exp, est = os.path.getmtime(src) + SETUP_TOKEN_DAYS * DAY, True
        days = (exp - now) / DAY
        return {"kind": "setup-token", "expires_at": exp, "days_left": round(days, 2), "estimated": est, "dead": days <= 0}
    blob = login_blob(cfg_dir) if login_blob_ is _READ else login_blob_
    if not blob:
        return {"kind": "none", "expires_at": None, "days_left": None, "estimated": False, "dead": True}
    o = blob.get("claudeAiOauth") or {}
    rte = o.get("refreshTokenExpiresAt")
    exp = rte / 1000 if rte else None
    days = (exp - now) / DAY if exp else None
    # a record can keep its date with both tokens blanked: exactly a login whose refresh failed
    usable = bool(o.get("accessToken") or o.get("refreshToken"))
    return {"kind": "login", "expires_at": exp, "days_left": round(days, 2) if days is not None else None, "estimated": False,
            "dead": (not usable) or (days is not None and days <= 0)}


def kind_word(kind: str) -> str:
    return {"setup-token": "1-year token", "login": "sign-in", "none": "no sign-in"}.get(kind, kind)


# ── alerting (the original's, pure) ─────────────────────────────────────────────────────────────────

def alerts_due(expiries, state, warn_days=DEFAULT_WARN_DAYS, now=None):
    """-> (alerts, new_state). One alert per seat per level per credential; a credential with a new end date (a fresh
    sign-in, a new token) re-arms every level. Going straight past a level sends only the most urgent one."""
    thresholds = sorted({float(t) for t in warn_days}, reverse=True)
    new_state = {k: dict(v) for k, v in (state or {}).items()}
    alerts = []
    for seat, e in sorted(expiries.items()):
        if not e or e.get("unknown"):
            continue
        key = "%s:%d" % (e["kind"], int(e.get("expires_at") or 0))
        rec = new_state.get(seat)
        if not rec or rec.get("key") != key:
            rec = {"key": key, "sent": []}
        days = e.get("days_left")
        if e.get("dead"):
            level, covered = "dead", ["dead"] + ["warn%g" % t for t in thresholds]
        elif days is not None and thresholds and days <= thresholds[0]:
            t = min(t for t in thresholds if days <= t)
            level, covered = "warn%g" % t, ["warn%g" % x for x in thresholds if x >= t]
        else:
            new_state[seat] = rec
            continue
        if level not in rec["sent"]:
            alerts.append({"seat": seat, "level": level, "kind": e["kind"], "days_left": days,
                           "expires_at": e.get("expires_at"), "estimated": e.get("estimated"), "refused": e.get("refused")})
            rec["sent"] = sorted(set(rec["sent"]) | set(covered))
        new_state[seat] = rec
    return alerts, new_state


def left_text(days) -> str:
    if days is None:
        return "?"
    if days >= 1.5:
        return "%d days" % round(days)
    if days >= 0.95:
        return "1 day"
    return "%d hours" % max(1, round(days * 24))


# ── the setup-token flow ─────────────────────────────────────────────────────────────────────

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[()][A-Za-z0-9]")


def extract_setup_tokens(text):
    """Candidate tokens from a terminal's text of `claude setup-token`, likeliest first. Survives colour codes and a
    hard wrap (a continuation line of token characters only); never joins across a blank line."""
    clean = _ANSI.sub("", text or "").replace("\r", "")
    out = []
    for m in _TOKEN_RE.finditer(clean):
        cands, joined, rest = [m.group(0)], m.group(0), clean[m.end():]
        for _ in range(3):
            mm = re.match(r"\n[ \t]*([A-Za-z0-9_\-]+)[ \t]*(?=\n|$)", rest)
            if not mm:
                break
            joined += mm.group(1)
            cands.append(joined)
            rest = rest[mm.end():]
        out += sorted(cands, key=lambda c: (len(c) != TOKEN_LEN, -len(c)))
    seen, uniq = set(), []
    for c in out:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def clean_env(cfg_dir=None, token=None, home=None) -> dict:
    """The environment for a claude run on one profile: no other credential in it. The default ~/.claude runs with
    CLAUDE_CONFIG_DIR unset (set, Claude reads ~/.claude/.claude.json and starts as a fresh install)."""
    env = dict(os.environ)
    for k in (ENV_KEY, "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CONFIG_DIR",
              "OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
        env.pop(k, None)
    main = os.path.normpath(str(Path(home or Path.home()) / ".claude"))
    if cfg_dir and os.path.normpath(os.path.expanduser(cfg_dir)) != main:
        env["CLAUDE_CONFIG_DIR"] = cfg_dir
    if token:
        env[ENV_KEY] = token
    return env


def token_works(token, claude: str, cfg_dir=None, cwd=None, timeout=180):
    """A real one-word reply on the token. In a throwaway config folder unless cfg_dir is given (then it proves the
    SEAT's settings.json delivers the token). -> (ok, what it said, at most 200 characters, never the token)."""
    with tempfile.TemporaryDirectory() as d:
        env = clean_env(cfg_dir or d, None if cfg_dir else token)
        try:
            r = subprocess.run([claude, "-p", "reply with the single word: ok", "--max-turns", "1"],
                               capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd or d, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, type(e).__name__
    out = _TOKEN_RE.sub("sk-ant-oat01-•••", (r.stdout + r.stderr).strip())
    return (r.returncode == 0 and "ok" in r.stdout.lower()), out[-200:]


def auth_status(cfg_dir, claude: str) -> dict:
    """`claude auth status` on the profile, as JSON ({} when it can't say). A token seat answers authMethod oauth_token."""
    try:
        r = subprocess.run([claude, "auth", "status"], capture_output=True, text=True, timeout=60, env=clean_env(cfg_dir),
                           stdin=subprocess.DEVNULL)
        return json.loads(r.stdout[r.stdout.index("{"):])
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {}


def skip_first_run(cfg_dir, version: str | None = None) -> bool:
    """Fill in the profile's .claude.json so Claude's first-run screens (the text style, the welcome) don't appear
    for an unattended session. Only keys it lacks; never touches a file it can't read. True when written."""
    p = os.path.join(cfg_dir, ".claude.json")
    try:
        d = _read_json(p)
    except ValueError:
        return False
    d = {} if d is None else d
    want = {"hasCompletedOnboarding": True, "theme": "dark", "numStartups": 1}
    if version:
        want["lastOnboardingVersion"] = version
    add = {k: v for k, v in want.items() if k not in d}
    if not add:
        return False
    _write_private_json(p, {**d, **add})
    return True


# ── usage off the reply headers ──────────────────────────────────────────────────────────────

_RL = "anthropic-ratelimit-unified-"
_SCOPED_RE = re.compile("^" + re.escape(_RL) + r"7d_([a-z0-9]+)-utilization$")


class TokenRefused(Exception):
    """The token was refused (401 or 403): the seat is dead until a new one."""

    def __init__(self, code: int):
        super().__init__(f"the token was refused ({code})")
        self.code = code


def _reset_iso(v):
    try:
        return _dt.datetime.fromtimestamp(int(float(v)), _dt.timezone.utc).isoformat() if v else None
    except (TypeError, ValueError):
        return None


def usage_from_headers(headers) -> dict:
    """The usage reading carried by a /v1/messages reply, in opq.usage()'s shape: {ok, five_hour, seven_day (0–100),
    five_hour_resets, seven_day_resets (ISO), locked, status, scoped, overage}. ValueError when it carries none."""
    h = {k.lower(): v for k, v in dict(headers).items()}

    def g(k):
        return h.get(_RL + k)

    def pct(pre):
        u = g(pre + "-utilization")
        return None if u is None else round(float(u) * 100, 1)

    five, week = pct("5h"), pct("7d")
    if five is None and week is None:
        raise ValueError("the reply carried no usage headers")
    status = {k: g(k + "-status") for k in ("5h", "7d") if g(k + "-status")}
    out = {"ok": True, "five_hour": five or 0.0, "seven_day": week or 0.0,
           "five_hour_resets": _reset_iso(g("5h-reset")), "seven_day_resets": _reset_iso(g("7d-reset")),
           "locked": any(v == "rejected" for v in status.values()), "status": status, "via": "probe"}
    if week is None:
        out["no_week"] = True  # some seats have the 5-hour window only (the original: Global Access)
    scoped = []
    for k in sorted(h):
        m = _SCOPED_RE.match(k)
        if m:
            scoped.append({"code": m.group(1), "pct": round(float(h[k]) * 100, 1), "resets": _reset_iso(g(f"7d_{m.group(1)}-reset"))})
    if scoped:
        out["scoped"] = scoped
    if g("overage-status") is not None:
        out["overage"] = {"status": g("overage-status"), "reason": g("overage-disabled-reason")}
    return out


def _probe_headers(tok, model, url=None, timeout=30):
    """Headers of one 1-token request, or None when the reply carries no usage numbers. A 429 still carries them.
    TokenRefused on 401 or 403: another model won't help."""
    body = json.dumps({"model": model, "max_tokens": 1,
                       "system": "You are Claude Code, Anthropic's official CLI for Claude.",
                       "messages": [{"role": "user", "content": "."}]}).encode()
    req = urllib.request.Request(url or os.environ.get("OPQ_PROBE_URL") or PROBE_URL, data=body, method="POST",
                                 headers={"Authorization": "Bearer " + tok, "anthropic-beta": "oauth-2025-04-20",
                                          "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            h = r.headers
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise TokenRefused(e.code) from None
        h = e.headers
    return h if h is not None and h.get(_RL + "5h-utilization") is not None else None


def probe_models(cfg: dict | None = None) -> list[str]:
    raw = (cfg or {}).get("USAGE_PROBE_MODELS") or DEFAULT_PROBE_MODELS
    return [m.strip() for m in raw.split(",") if m.strip()]


def probe_usage(tok, models) -> dict:
    """One usage reading for a token seat: the first model whose reply carries the numbers."""
    tried = []
    for model in models:
        h = _probe_headers(tok, model)
        if h is not None:
            return {**usage_from_headers(h), "model": model}
        tried.append(model)
    raise ValueError("no probe model returned usage headers (" + ", ".join(tried) + ")")


# ── the watch, on every tick (#163 step 5) ───────────────────────────────────────────────────

def has_record(cfg_dir) -> bool:
    """Was this profile ever signed in? Its account record (oauthAccount) in its .claude.json (~/.claude keeps it at
    ~/.claude.json). The original's rule: a folder with no record and no token is not a seat, so nothing warns about it."""
    home = Path.home()
    d = os.path.normpath(os.path.expanduser(cfg_dir))
    p = home / ".claude.json" if d == os.path.normpath(str(home / ".claude")) else Path(d, ".claude.json")
    try:
        return bool((json.loads(p.read_text()) or {}).get("oauthAccount"))
    except (OSError, ValueError, AttributeError):
        return False


def watch_expiries(accounts, usage_by_acct=None, now=None) -> dict:
    """{name: credential_expiry} for every account, a refused token counting as dead (its usage says so). An account
    with no sign-in, no token and no account on record is left out: it was never a seat (the original's is_seat)."""
    out = {}
    for a in accounts:
        e = credential_expiry(a["dir"], now=now)
        if e["kind"] == "none" and not has_record(a["dir"]):
            out[a["name"]] = {**e, "dead": False, "unknown": True}
            continue
        u = (usage_by_acct or {}).get(a["name"]) or {}
        if e["kind"] == "setup-token" and u.get("auth") == "token-refused" and not e["dead"]:
            e = {**e, "dead": True, "refused": u.get("refused_at") or u.get("at") or time.time()}
        out[a["name"]] = e
    return out


def load_alerts(state_dir) -> dict:
    try:
        return json.loads(Path(state_dir, ALERTS_FILE).read_text())
    except (OSError, ValueError):
        return {}


def save_alerts(state_dir, state: dict):
    _write_private_json(str(Path(state_dir, ALERTS_FILE)), state)


def sent_levels(state_dir, name: str, e: dict) -> list[str]:
    """The levels already said for this account's current credential."""
    rec = load_alerts(state_dir).get(name) or {}
    return rec.get("sent") or [] if rec.get("key") == "%s:%d" % (e["kind"], int(e.get("expires_at") or 0)) else []


def level_of(e: dict, warn_days=DEFAULT_WARN_DAYS) -> str | None:
    """dead, warn1, warn5 … or None while there's time: what the account's row and Needs you show now."""
    if not e or e.get("unknown"):
        return None
    if e.get("dead"):
        return "dead"
    d = e.get("days_left")
    ts = sorted({float(t) for t in warn_days})
    hit = [t for t in ts if d is not None and d <= t]
    return "warn%g" % hit[0] if hit else None


def warn_days(cfg: dict) -> list[float]:
    return [float(x) for x in re.split(r"\s*,\s*", (cfg.get("CREDENTIAL_WARN_DAYS") or "5,1").strip())
            if re.match(r"^\d+(\.\d+)?$", x)] or list(DEFAULT_WARN_DAYS)


def alert_text(a: dict, cfg: dict) -> str:
    """The "for you" line for one alert: what ends when, what stops, and the one command that renews it."""
    name = a["seat"]
    when = day_text(a["expires_at"]) if a.get("expires_at") else None
    renew = f"q account renew {name}"
    if a["kind"] == "setup-token":
        if a["level"] == "dead":
            what = (f"{name}'s one-year token was refused at {time.strftime('%H:%M', time.localtime(a['refused']))} (it may have been revoked)"
                    if isinstance(a.get("refused"), (int, float)) else f"{name}'s one-year token has ended")
            return (f"{what}: nothing new starts on {name}; its running work carries on to its next step. A new token takes one "
                    f"browser trip as the seat's account: {renew}")
        return (f"{name}'s one-year token ends in {left_text(a['days_left'])}" + (f" ({when})" if when else "")
                + f". Nothing new starts there after it ends. A new token takes one browser trip as the seat's account: {renew}")
    if a["level"] == "dead":
        gf = name == cfg.get("GODFATHER_ACCOUNT")
        return (f"{name}'s sign-in has ended" + (f" ({when})" if when else "") + f": nothing new starts on {name}"
                + (", and Varys's chat runs there" if gf else "") + " (running work carries on). The operator signs in again "
                f"(one link, one code): {renew}")
    return (f"{name}'s sign-in ends in {left_text(a['days_left'])}" + (f" ({when})" if when else "")
            + ". Sign-ins end 4 weeks after signing in, however much they're used. Tell the operator; signing in again is one "
            f"link and one code: {renew}")


def run_watch(con, cfg: dict, usage_by_acct=None, now=None, dry: bool = False, log=print, state: dict | None = None) -> list[dict]:
    """One watch pass (the tick runs it every 3 minutes; q account watch --dry-run --at <date> shows what it would say):
    each account's sign-in or token, once per level per credential, 5 days, 1 day and dead: a "for you" line (urgent from
    the last level on) and an account event. Needs you and the account's row read opq.credential live. dry: say it,
    change nothing. state: a dict to read and update in place instead of the file (a dry run over several dates)."""
    import opq
    exps = watch_expiries(opq.accounts(), usage_by_acct, now=now)
    warn = warn_days(cfg)
    held = state
    state = load_alerts(opq.STATE_DIR) if held is None else held
    alerts, new_state = alerts_due(exps, state, warn, now)
    if held is not None:
        held.clear()
        held.update(new_state)
    for a in alerts:
        a["text"] = alert_text(a, cfg)
        urgent = a["level"] != "warn%g" % max(warn)
        a["urgent"] = urgent
        log(f"for you{' (urgent)' if urgent else ''}: {a['seat']}'s {kind_word(a['kind'])}: {a['level']}")
        if not dry:
            opq.front_add(con, a["text"], urgent=urgent, kind="credential")
            opq.event(con, None, "account", f"{a['seat']}: {kind_word(a['kind'])} "
                      + ("dead" if a["level"] == "dead" else f"ends in {left_text(a['days_left'])}"))
    if not dry and held is None and new_state != state:
        save_alerts(opq.STATE_DIR, new_state)
    return alerts
