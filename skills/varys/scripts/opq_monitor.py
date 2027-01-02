"""opq_monitor — monitors (#125): a named source, a query, how often, what normal is, and where it shows.

The tick runs each monitor that is due as a plain query, with no model: an Axiom APL query, read-only Postgres SQL, a
web address (is it up, or a number or a list out of its JSON), a command (through the gate), a Slack search or channel,
a Google Sheet (its CSV export). Every reading is kept, so a number is judged against the same hour over the last 7
days (its learned normal: the median and the range of those readings), plus fixed lines and "silent" rules (nothing for
3 hours between 08:00 and 20:00). The first 7 days are "learning": only fixed lines and silent rules apply. Red only
after `confirm` readings in a row (2 for anything read more often than daily); a silent rule is red at once, it already
spans hours. Red goes on Varys's "for you" list once per red spell, urgent; a small model may add one line of why
(MONITOR_EXPLAIN_MAX a day, default 6). A normal reading never reaches a model.

Two kinds: a NUMBER monitor (a tile: the value, a sparkline, normal / high / low / red / silent / learning) and an INBOX
monitor (new items: reports, messages; open one, make it a task, dismiss it). The dashboard's Home page shows both; one
plain morning line (MONITOR_MORNING, default 09:30) sums them up for the "for you" list, with no model.

A monitor can be back office (`--visible no`, #389): it is read and kept like any other and Varys can read it (`q mon
ls|show|item|seen <id>`, its snapshot), but the operator sees nothing of it: no for-you line, nothing on Home, no lamp, no
count in the header or the phone's chip, no line in the morning summary, no Schedules row. Settings › Monitors lists it, greyed.
A new item on one (or a red spell) wakes Varys instead (#495): opq_act's kind f, on the heartbeat's "for you to act on" line.

A monitor starts as a draft (`q mon add … --try` runs it once and shows the tile); `q mon approve` starts it. Three
failed readings in a row pause it and say so once. Credentials are stored only as "env file + key name"
(MONITOR_ENV, default ~/.config/varys/monitors.env): the value is read at run time, passed to the source in a
header or an environment variable (never on a command line), masked out of any error, and never printed or kept.
Postgres runs read-only: one SELECT/WITH statement, inside BEGIN READ ONLY with default_transaction_read_only and a
15-second statement timeout; a read-only database role is still the real guard.

Standard library only (psql for Postgres), like the rest of the queue.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import opq

KINDS = ("number", "inbox")
SOURCES = ("axiom", "postgres", "url", "command", "slack", "sheet")
SOURCE_WORDS = {"axiom": "Axiom", "postgres": "Postgres", "url": "a web address", "command": "a command", "slack": "Slack",
                "sheet": "a Google Sheet"}
TELLS = ("red", "new", "never")           # red: on red, urgent (numbers); new: a line for new items (inbox); never
TELL_WORDS = {"red": "only on red", "new": "when something new comes in", "never": "never; it shows on Home"}
TELL_WORDS_BO = {"red": "never; back office", "new": "never; back office", "never": "never; back office"}  # #389
YES_WORDS = ("yes", "y", "on", "true", "1", "visible", "shown", "show", "home")
NO_WORDS = ("no", "n", "off", "false", "0", "hidden", "hide", "back office", "back-office", "backoffice", "back_office")
STATUSES = ("draft", "on", "paused", "removed")
BAD = ("up", "down", "both")
LEARN_DAYS = 7            # same hour, last 7 days
LEARN_MIN = 4             # same-hour readings it needs, besides 7 days of history, before the learned normal applies
FAILS_PAUSE = 3
SPARK_SUB = 24            # readings a sub-daily tile draws
SPARK_DAILY = 14
ITEM_TEXT = 600
ITEM_TITLE = 120
INBOX_SHOW = 60           # new items Home lists at most
TIMEOUTS = {"axiom": 30, "postgres": 15, "url": 20, "command": 60, "slack": 20, "sheet": 20}
DEFAULT_KEY = {"axiom": "AXIOM_TOKEN", "slack": "SLACK_TOKEN"}

MONITORS = """
CREATE TABLE IF NOT EXISTS monitors (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  grp TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'number',
  source TEXT NOT NULL,
  query TEXT NOT NULL,
  opts TEXT NOT NULL DEFAULT '{}',
  rule TEXT NOT NULL DEFAULT '{}',
  about TEXT,
  unit TEXT,
  every_min INTEGER, at_time TEXT, days TEXT, next_at REAL,
  tell TEXT NOT NULL DEFAULT 'red',
  visible INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'draft',
  fails INTEGER NOT NULL DEFAULT 0,
  last_at REAL, last_value REAL, last_state TEXT, last_level TEXT, last_note TEXT,
  red_since REAL, red_told_at REAL, nonzero_at REAL, quiet_until REAL,
  task_id INTEGER,
  created_at REAL NOT NULL, created_by TEXT, approved_at REAL
);
CREATE TABLE IF NOT EXISTS monitor_readings (
  id INTEGER PRIMARY KEY,
  monitor_id INTEGER NOT NULL,
  at REAL NOT NULL,
  value REAL,
  ok INTEGER NOT NULL DEFAULT 1,
  level TEXT,
  state TEXT,
  lo REAL, hi REAL, med REAL,
  note TEXT,
  why TEXT,
  ms INTEGER,
  try INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS monitor_readings_m ON monitor_readings(monitor_id, at);
CREATE TABLE IF NOT EXISTS monitor_items (
  id INTEGER PRIMARY KEY,
  monitor_id INTEGER NOT NULL,
  key TEXT NOT NULL,
  at REAL NOT NULL,
  found_at REAL NOT NULL,
  title TEXT, text TEXT, who TEXT, url TEXT,
  status TEXT NOT NULL DEFAULT 'new',
  done_at REAL,
  task_id INTEGER,
  UNIQUE(monitor_id, key)
);
CREATE INDEX IF NOT EXISTS monitor_items_new ON monitor_items(status, monitor_id);
"""


class MonitorError(Exception):
    """A reading that failed: what went wrong, already masked."""


COLUMNS = {"visible": "INTEGER NOT NULL DEFAULT 1"}  # #389: columns a queue from before lacks (every monitor it has stays shown)


def migrate(con):
    """After MONITORS: add the columns an older queue's monitors table doesn't have yet."""
    have = {r[1] for r in con.execute("PRAGMA table_info(monitors)")}
    for col, decl in COLUMNS.items():
        if col not in have:
            con.execute(f"ALTER TABLE monitors ADD COLUMN {col} {decl}")


def ensure(con):
    con.executescript(MONITORS)
    migrate(con)


def back_office(m: dict) -> bool:
    """#389: a monitor the operator never sees (Varys reads it)."""
    v = m.get("visible")
    return v is not None and not v


def tell_words(m: dict) -> str:
    return (TELL_WORDS_BO if back_office(m) else TELL_WORDS).get(m["tell"], m["tell"])


def _event(con, m: dict, kind: str, text: str, who: str | None = None):
    """The monitor's line on its task's timeline and the dashboard's feed; a back-office monitor's is kind monitor-bo, which the feed leaves out (#389)."""
    opq.event(con, m.get("task_id"), "monitor-bo" if back_office(m) else kind, text, who)


def parse_visible(v) -> int:
    """yes / no, or the words for them ("back office"): 1 shown, 0 back office. ValueError says the words."""
    if isinstance(v, bool):
        return int(v)
    w = re.sub(r"\s+", " ", str(v if v is not None else "").strip().lower())
    if w in YES_WORDS:
        return 1
    if w in NO_WORDS:
        return 0
    raise ValueError("visible is yes or no (no: back office, Varys reads it and you never see it)")


# ── settings ──────────────────────────────────────────────────────────────────────────────────

def env_path(m: dict | None = None, cfg: dict | None = None) -> Path:
    o = _opts(m) if m else {}
    p = o.get("env_file") or (cfg or opq.config()).get("MONITOR_ENV") or "~/.config/varys/monitors.env"
    return Path(os.path.expanduser(p))


def read_env(path: Path) -> dict:
    """KEY=VALUE lines (an optional `export `, quotes stripped, # comments). Values never leave this module's callers."""
    out = {}
    try:
        text = path.read_text()
    except OSError:
        return out
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        if ln.startswith("export "):
            ln = ln[7:].lstrip()
        k, sep, v = ln.partition("=")
        if not sep or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k.strip()):
            continue
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        out[k.strip()] = v
    return out


def env_note(path: Path) -> str | None:
    """A word on the env file: missing, or readable by others (it should be 600)."""
    try:
        st = path.stat()
    except OSError:
        return f"{_home(path)} doesn't exist yet"
    if st.st_mode & 0o077:
        return f"{_home(path)} can be read by other users (chmod 600 it)"
    return None


def _home(p) -> str:
    s = str(p)
    h = str(Path.home())
    return "~" + s[len(h):] if s.startswith(h) else s


class Ctx:
    """One reading's context: the window it covers, the env file (read once, lazily), the secrets to mask."""

    def __init__(self, m: dict, at: float, cfg: dict | None = None):
        self.m, self.at, self.cfg = m, at, cfg or opq.config()
        self.opts = _opts(m)
        self.start, self.end = window_of(m, at)
        self._env = None
        self.secrets: list[str] = []

    @property
    def env(self) -> dict:
        if self._env is None:
            self._env = read_env(env_path(self.m, self.cfg))
        return self._env

    def secret(self, key: str) -> str:
        v = self.env.get(key)
        if not v:
            raise MonitorError(f"no {key} in {_home(env_path(self.m, self.cfg))}")
        self.secrets.append(v)
        return v

    def expand(self, text: str) -> str:
        """${NAME} from the env file (a header, a URL); the value is masked out of anything shown."""
        return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", lambda mm: self.secret(mm.group(1)), text or "")

    def times(self, text: str) -> str:
        """{start} and {end}: the reading's window, ISO 8601 in UTC."""
        return (text or "").replace("{start}", iso(self.start)).replace("{end}", iso(self.end))

    def scrub(self, text) -> str:
        s = str(text or "")
        for v in sorted(set(self.secrets), key=len, reverse=True):
            if len(v) >= 4:
                s = s.replace(v, "•••")
        return opq.mask(s)

    def fail(self, text) -> MonitorError:
        return MonitorError(self.scrub(text)[:300])


def iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _opts(m) -> dict:
    try:
        return json.loads(m["opts"] or "{}") if m else {}
    except (ValueError, TypeError, KeyError):
        return {}


def _rule(m) -> dict:
    try:
        return json.loads(m["rule"] or "{}")
    except (ValueError, TypeError, KeyError):
        return {}


_DUR = re.compile(r"^(\d+(?:\.\d+)?)\s*(m|min|mins|minutes?|h|hr|hrs|hours?|d|days?)$", re.I)


def parse_minutes(s: str) -> float:
    m = _DUR.match((s or "").strip())
    if not m:
        raise ValueError(f"{s!r}: say 30m, 3h or 1d")
    n, u = float(m.group(1)), m.group(2).lower()
    return n * (1440 if u.startswith("d") else 60 if u.startswith("h") else 1)


def _midnight(ts: float, days: int = 0) -> float:
    lt = time.localtime(ts)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + days, 0, 0, 0, 0, 0, -1))


def window_of(m, at: float) -> tuple[float, float]:
    """The span a reading covers, ending at `at`: --window 1h / 30m / 1d, "today", "yesterday"; by default the cadence
    (every 1 h: the last hour) or, for a daily monitor, yesterday."""
    w = (_opts(m).get("window") or "").strip().lower()
    if not w:
        w = "yesterday" if (m["days"] if m else None) else f"{(m['every_min'] if m else None) or 60}m"
    if w == "yesterday":
        return _midnight(at, -1), _midnight(at)
    if w == "today":
        return _midnight(at), at
    return at - parse_minutes(w) * 60, at


def window_words(m) -> str:
    w = (_opts(m).get("window") or "").strip().lower()
    if not w:
        return "yesterday" if m["days"] else _mins_words(m["every_min"] or 60, "the last")
    if w in ("yesterday", "today"):
        return w
    return _mins_words(parse_minutes(w), "the last")


def _mins_words(mins: float, pre: str = "") -> str:
    mins = int(mins)
    if mins % 1440 == 0:
        n, u = mins // 1440, "day"
    elif mins % 60 == 0:
        n, u = mins // 60, "hour"
    else:
        n, u = mins, "minute"
    return f"{pre} {u}".strip() if n == 1 else f"{pre} {n} {u}s".strip()


# ── reading a source ──────────────────────────────────────────────────────────────────────────

def _http(ctx: Ctx, url: str, data: bytes | None = None, headers: dict | None = None, method: str | None = None,
          raw_status: bool = False) -> tuple[int, bytes, float]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=ctx.opts.get("timeout") or TIMEOUTS[ctx.m["source"]]) as r:
            return r.status, r.read(4_000_000), (time.monotonic() - t0) * 1000
    except urllib.error.HTTPError as e:
        body = e.read(2000) if hasattr(e, "read") else b""
        if raw_status:
            return e.code, body, (time.monotonic() - t0) * 1000
        raise ctx.fail(f"HTTP {e.code}: {body.decode('utf-8', 'replace').strip()[:160]}")
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        if raw_status:
            return 0, b"", (time.monotonic() - t0) * 1000
        raise ctx.fail(f"couldn't reach it: {getattr(e, 'reason', e)}")


def _rows_number(rows: list[dict], pick: str | None) -> float:
    """A number out of rows: the `pick` column of the first row; one row with one number in it: that number; else how
    many rows there are."""
    if pick:
        if not rows:
            return 0.0
        if pick not in rows[0]:
            raise MonitorError(f"no column {pick!r} (there are: {', '.join(list(rows[0])[:8])})")
        return _num(rows[0][pick])
    if len(rows) == 1:
        nums = [v for v in rows[0].values() if _is_num(v)]
        if len(nums) == 1:
            return _num(nums[0])
        for k in ("value", "count", "count_", "n", "total"):
            if k in rows[0] and _is_num(rows[0][k]):
                return _num(rows[0][k])
    return float(len(rows))


def _is_num(v) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return True
    try:
        float(str(v).replace(",", ""))
        return True
    except ValueError:
        return False


def _num(v) -> float:
    if v is None or v == "":
        return 0.0
    try:
        return float(str(v).replace(",", "")) if not isinstance(v, (int, float)) else float(v)
    except ValueError:
        raise MonitorError(f"not a number: {str(v)[:40]!r}")


def read_axiom(ctx: Ctx):
    """POST /v1/datasets/_apl?format=tabular with the reading's window as startTime / endTime."""
    o = ctx.opts
    tok = ctx.secret(o.get("key") or DEFAULT_KEY["axiom"])
    headers = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "Accept": "application/json"}
    if o.get("org_key"):
        headers["X-Axiom-Org-Id"] = ctx.secret(o["org_key"])
    body = json.dumps({"apl": ctx.times(ctx.m["query"]), "startTime": iso(ctx.start), "endTime": iso(ctx.end)}).encode()
    base = (o.get("base") or "https://api.axiom.co").rstrip("/")
    _, raw, _ = _http(ctx, f"{base}/v1/datasets/_apl?format=tabular", data=body, headers=headers, method="POST")
    try:
        res = json.loads(raw)
        tables = res.get("tables") or []
        rows = []
        if tables:
            t = tables[0]
            cols = [f["name"] for f in t.get("fields") or []]
            rows = [dict(zip(cols, r)) for r in zip(*t["columns"])] if t.get("columns") else []
    except (ValueError, KeyError, TypeError) as e:
        raise ctx.fail(f"Axiom's answer wasn't the table it should be ({type(e).__name__})")
    return rows


SQL_START = re.compile(r"^\s*(?:--[^\n]*\n\s*|/\*.*?\*/\s*)*(select|with|values|table)\b", re.I | re.S)


def check_sql(sql: str) -> str:
    """One read statement: starts with SELECT / WITH / VALUES / TABLE, no second statement. The text, trimmed."""
    s = (sql or "").strip().rstrip(";").strip()
    if not SQL_START.match(s):
        raise ValueError("a Postgres monitor runs one SELECT (or WITH … SELECT) and nothing else")
    bare = re.sub(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|--[^\n]*|/\*.*?\*/", "", s, flags=re.S)
    if ";" in bare:
        raise ValueError("one statement only: no ';' inside the query")
    if re.search(r"\b(insert|update|delete|merge|truncate|drop|alter|create|grant|revoke|copy|call|do|vacuum|refresh|"
                 r"set\s+(session|transaction|role|local)|reset|lock|listen|notify|prepare|execute|commit|rollback|begin|"
                 r"pg_terminate_backend|pg_cancel_backend|set_config|dblink\w*|lo_import|lo_export|pg_read_\w+|pg_reload_conf|"
                 r"pg_sleep\w*)\b", bare, re.I):
        raise ValueError("that query has a word that writes or changes settings; a monitor only reads")
    return s


def pg_env(dsn: str) -> dict:
    """A connection string as libpq's environment, so the password never sits on a command line."""
    env = {}
    if re.match(r"^postgres(ql)?://", dsn):
        u = urllib.parse.urlsplit(dsn)
        if u.hostname:
            env["PGHOST"] = u.hostname
        if u.port:
            env["PGPORT"] = str(u.port)
        if u.username:
            env["PGUSER"] = urllib.parse.unquote(u.username)
        if u.password:
            env["PGPASSWORD"] = urllib.parse.unquote(u.password)
        if u.path.strip("/"):
            env["PGDATABASE"] = urllib.parse.unquote(u.path.strip("/"))
        for k, v in urllib.parse.parse_qsl(u.query):
            if k in ("sslmode", "sslrootcert", "application_name", "connect_timeout", "options"):
                env["PG" + {"application_name": "APPNAME", "connect_timeout": "CONNECT_TIMEOUT"}.get(k, k.upper())] = v
    else:
        names = {"host": "PGHOST", "port": "PGPORT", "user": "PGUSER", "password": "PGPASSWORD", "dbname": "PGDATABASE",
                 "sslmode": "PGSSLMODE"}
        for k, v in re.findall(r"(\w+)\s*=\s*('(?:[^'\\]|\\.)*'|\S+)", dsn):
            if k in names:
                env[names[k]] = v.strip("'")
    if not env.get("PGHOST") and not env.get("PGDATABASE"):
        raise MonitorError("that connection string has no host or database")
    return env


def read_postgres(ctx: Ctx):
    sql = check_sql(ctx.times(ctx.m["query"]))
    if not ctx.opts.get("key"):
        raise MonitorError("say which key in the env file holds the connection string (--key)")
    dsn = ctx.secret(ctx.opts["key"])
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update(pg_env(dsn))
    if env.get("PGPASSWORD"):
        ctx.secrets.append(env["PGPASSWORD"])
    to = int(ctx.opts.get("timeout") or TIMEOUTS["postgres"])
    env.update(PGCONNECT_TIMEOUT="10", PGAPPNAME=env.get("PGAPPNAME") or "godfather-monitor")
    psql = ctx.opts.get("psql") or "psql"
    # One session: a read-only transaction with its own statement timeout (SET LOCAL, so a pooler in transaction mode
    # takes it), the query, then ROLLBACK. The query is one statement, so it can't end the transaction.
    cmd = [psql, "-X", "-q", "--csv", "-v", "ON_ERROR_STOP=1", "-c", "BEGIN READ ONLY",
           "-c", f"SET LOCAL statement_timeout = {to * 1000}", "-c", sql, "-c", "ROLLBACK"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=to + 15, env=env)
    except FileNotFoundError:
        raise MonitorError("psql isn't installed on this computer")
    except subprocess.TimeoutExpired:
        raise MonitorError(f"the query took over {to + 15} s")
    if r.returncode != 0:
        lines = [ln.strip() for ln in (r.stderr or "").splitlines() if ln.strip()]
        why = next((ln for ln in lines if re.search(r"ERROR|FATAL|failed|denied|timeout", ln)), lines[-1] if lines else f"psql exit {r.returncode}")
        raise ctx.fail(re.sub(r"^psql:(\S+:)?\s*", "", why))
    return list(csv.DictReader(io.StringIO(r.stdout)))


def _json_path(obj, path: str):
    for part in [p for p in re.split(r"\.|\[(\d+)\]", path or "") if p]:
        if isinstance(obj, list):
            obj = obj[int(part)] if part.lstrip("-").isdigit() and abs(int(part)) < len(obj) + 1 else None
        elif isinstance(obj, dict):
            obj = obj.get(part)
        else:
            return None
    return obj


def _headers(ctx: Ctx) -> dict:
    out = {"User-Agent": "godfather-monitor"}
    for h in ctx.opts.get("headers") or []:
        k, _, v = h.partition(":")
        if k.strip():
            out[k.strip()] = ctx.expand(v.strip())
    return out


def read_url(ctx: Ctx):
    """A web address. pick: up (1 or 0, the default), status, ms, count (a JSON list's length), json:<path>; an inbox
    monitor's items are the JSON list (or the list at --items <path>)."""
    url = ctx.expand(ctx.times(ctx.m["query"]))
    pick = (ctx.opts.get("pick") or ("" if ctx.m["kind"] == "inbox" else "up")).strip()
    raw_status = pick in ("up", "status", "ms")
    code, body, ms = _http(ctx, url, headers=_headers(ctx), raw_status=raw_status)
    if pick == "up":
        return 1.0 if 200 <= code < 400 else 0.0
    if pick == "status":
        return float(code)
    if pick == "ms":
        return round(ms) if code else MonitorError("no answer")
    try:
        data = json.loads(body)
    except ValueError:
        raise ctx.fail("the answer isn't JSON")
    if ctx.m["kind"] == "inbox":
        lst = _json_path(data, ctx.opts["items"]) if ctx.opts.get("items") else data
        if not isinstance(lst, list):
            raise MonitorError("no list of items in the answer (--items <path> says where it is)")
        return [x if isinstance(x, dict) else {"text": x} for x in lst]
    if pick == "count":
        lst = _json_path(data, ctx.opts["items"]) if ctx.opts.get("items") else data
        return float(len(lst)) if isinstance(lst, list) else MonitorError("no list to count")
    if pick.startswith("json:"):
        v = _json_path(data, pick[5:])
        if v is None:
            raise MonitorError(f"nothing at {pick[5:]!r} in the answer")
        return _num(v)
    raise MonitorError(f"pick is up, status, ms, count or json:<path>, not {pick!r}")


def read_command(ctx: Ctx):
    """A command, through the gate (checked again at every run): a number monitor reads the first number on its last
    line; an inbox monitor reads a JSON list, or one JSON object a line. Keys named with --key reach it as
    environment variables, never on its command line."""
    ok, why = opq._gate_ok(ctx.m["query"], str(opq.DATA_DIR))
    if not ok:
        raise MonitorError(why)
    env = {**os.environ, "OPQ_UNATTENDED": "1", "OPQ_ROLE": "monitor", "MONITOR_START": iso(ctx.start), "MONITOR_END": iso(ctx.end)}
    for k in [x.strip() for x in str(ctx.opts.get("key") or "").split(",") if x.strip()]:
        env[k] = ctx.secret(k)
    to = int(ctx.opts.get("timeout") or TIMEOUTS["command"])
    try:
        r = subprocess.run(["bash", "-lc", ctx.m["query"]], capture_output=True, text=True, timeout=to, cwd=str(opq.DATA_DIR), env=env)
    except subprocess.TimeoutExpired:
        raise MonitorError(f"the command took over {to} s")
    out = (r.stdout or "").strip()
    if r.returncode != 0:
        tail = ((r.stderr or "") + "\n" + out).strip().splitlines()
        raise ctx.fail(f"exit {r.returncode}" + (f": {tail[-1]}" if tail else ""))
    if ctx.m["kind"] == "inbox":
        try:
            data = json.loads(out) if out.startswith("[") else [json.loads(ln) for ln in out.splitlines() if ln.strip()]
        except ValueError:
            raise MonitorError("an inbox command prints a JSON list, or one JSON object a line")
        return [x if isinstance(x, dict) else {"text": x} for x in data]
    lines = [ln for ln in out.splitlines() if ln.strip()]
    mm = re.search(r"-?\d[\d,]*(?:\.\d+)?", lines[-1]) if lines else None
    if not mm:
        raise ctx.fail("no number in what it printed" + (f": {lines[-1][:80]}" if lines else ""))
    return _num(mm.group(0))


def read_slack(ctx: Ctx):
    """channel:<id> reads that channel's history since the window's start (a bot token in it works); anything else is a
    search (search.messages: a user token with search:read). A number monitor counts the messages. #222: with no --key
    and no SLACK_TOKEN in the monitors' env file, the Slack key file `q slack` uses (opq_slack) is read instead."""
    if not ctx.opts.get("key") and not ctx.env.get(DEFAULT_KEY["slack"]):
        return read_slack_key(ctx)
    tok = ctx.secret(ctx.opts.get("key") or DEFAULT_KEY["slack"])
    hdr = {"Authorization": f"Bearer {tok}"}
    base = (ctx.opts.get("base") or "https://slack.com/api").rstrip("/")
    q = ctx.m["query"].strip()
    if q.startswith("channel:"):
        ch = q.split(":", 1)[1].strip()
        url = f"{base}/conversations.history?" + urllib.parse.urlencode({"channel": ch, "oldest": f"{ctx.start:.6f}", "limit": 200})
    else:
        url = f"{base}/search.messages?" + urllib.parse.urlencode({"query": ctx.times(q), "count": 50, "sort": "timestamp"})
    _, raw, _ = _http(ctx, url, headers=hdr)
    try:
        res = json.loads(raw)
    except ValueError:
        raise MonitorError("Slack's answer wasn't JSON")
    if not res.get("ok"):
        raise MonitorError(f"Slack said: {res.get('error') or 'not ok'}")
    if q.startswith("channel:"):
        msgs = [{"key": f"{ch}:{x.get('ts')}", "at": x.get("ts"), "text": x.get("text"), "who": x.get("user") or x.get("username") or "",
                 "url": None} for x in res.get("messages") or [] if x.get("type") == "message" and not x.get("subtype")]
        total = len(msgs)
    else:
        mx = res.get("messages") or {}
        msgs = [{"key": f"{(x.get('channel') or {}).get('id', '')}:{x.get('ts')}", "at": x.get("ts"), "text": x.get("text"),
                 "who": x.get("username") or "", "title": "#" + ((x.get("channel") or {}).get("name") or ""), "url": x.get("permalink")}
                for x in mx.get("matches") or []]
        total = mx.get("total") or (mx.get("paging") or {}).get("total") or len(msgs)
    if ctx.m["kind"] == "inbox":
        return msgs
    return float(total if isinstance(total, (int, float)) else len(msgs))


def read_slack_key(ctx: Ctx):
    """#222: the same reading through opq_slack's key file: a search as the operator's user token (read-only), every
    page; channel:<id> as the user token, else the bot. The tokens are masked out of anything shown."""
    import opq_slack
    c = opq_slack.Client(base=ctx.opts.get("base"))
    try:
        ctx.secrets += [v for v in c.keys.values() if v]
        q = ctx.m["query"].strip()
        if q.startswith("channel:"):
            ch = q.split(":", 1)[1].strip()
            got = [m for m in c.history(ch, ctx.start, 200) if float(m["ts"]) > ctx.start]
        else:
            got = c.search(ctx.times(q), after=ctx.start)
    except opq_slack.SlackError as e:
        raise ctx.fail(f"Slack: {e}")
    msgs = [{"key": m["key"], "at": m["ts"], "text": m["text"], "who": m["who"], "title": m["where"], "url": m["link"] or None}
            for m in got]
    return msgs if ctx.m["kind"] == "inbox" else float(len(msgs))


_SHEET = re.compile(r"docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)")
_CELL = re.compile(r"^([A-Za-z]+)(\d+)$")


def sheet_csv_url(url: str) -> str:
    m = _SHEET.search(url or "")
    if not m:
        return url
    gid = re.search(r"[#&?]gid=(\d+)", url)
    return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv" + (f"&gid={gid.group(1)}" if gid else "")


def _col(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_sheet(ctx: Ctx):
    """A Google Sheet through its CSV export (shared by link, or a header with a token). pick: a cell (B2), count (rows
    under the header), sum:<column>, last:<column>; an inbox monitor's items are its rows (the first row names them)."""
    _, raw, _ = _http(ctx, ctx.expand(sheet_csv_url(ctx.m["query"])), headers=_headers(ctx))
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8", "replace"))))
    if ctx.m["kind"] == "inbox":
        if not rows:
            return []
        head = [h.strip().lower() or f"c{i}" for i, h in enumerate(rows[0])]
        return [dict(zip(head, r)) for r in rows[1:] if any(c.strip() for c in r)]
    pick = (ctx.opts.get("pick") or "count").strip()
    if pick == "count":
        return float(max(0, len([r for r in rows if any(c.strip() for c in r)]) - 1))
    m = _CELL.match(pick)
    if m:
        r, c = int(m.group(2)) - 1, _col(m.group(1))
        try:
            return _num(rows[r][c])
        except IndexError:
            raise MonitorError(f"no cell {pick} in the sheet")
    kind, _, letters = pick.partition(":")
    if kind in ("sum", "last") and letters.isalpha():
        c = _col(letters)
        vals = [r[c] for r in rows[1:] if len(r) > c and r[c].strip() and _is_num(r[c])]
        if not vals:
            return 0.0
        return float(sum(_num(v) for v in vals)) if kind == "sum" else _num(vals[-1])
    raise MonitorError(f"pick is a cell (B2), count, sum:<column> or last:<column>, not {pick!r}")


READERS = {"axiom": read_axiom, "postgres": read_postgres, "url": read_url, "command": read_command, "slack": read_slack,
           "sheet": read_sheet}


def read(m: dict, at: float, runners: dict | None = None, cfg: dict | None = None):
    """One reading: a number (number monitors) or a list of items (inbox). MonitorError says why not."""
    ctx = Ctx(m, at, cfg)
    fn = (runners or {}).get(m["source"]) or READERS[m["source"]]
    try:
        res = fn(ctx)
    except MonitorError as e:
        raise MonitorError(ctx.scrub(e))
    except ValueError as e:
        raise MonitorError(ctx.scrub(e))
    if isinstance(res, MonitorError):
        raise res
    if m["kind"] == "inbox":
        if not isinstance(res, list):
            raise MonitorError("an inbox monitor's source gave no list of items")
        return [x if isinstance(x, dict) else {"text": x} for x in res]
    if isinstance(res, list):  # rows (Axiom, Postgres)
        return _rows_number(res, _opts(m).get("pick"))
    return float(res)


# ── items (inbox monitors) ────────────────────────────────────────────────────────────────────

KEY_COLS = ("key", "id", "uuid", "_rowid", "ts")
AT_COLS = ("at", "created_at", "_time", "time", "timestamp", "ts", "date", "submitted_at", "inserted_at")
TEXT_COLS = ("text", "body", "message", "description", "summary", "feedback", "comment", "content", "transcript")
TITLE_COLS = ("title", "subject", "topic", "category", "type", "kind")
WHO_COLS = ("who", "role", "from", "region", "source")
URL_COLS = ("url", "link", "permalink", "href")
_PHONE = re.compile(r"(?<![\w/])\+?\d[\d \-().]{7,}\d(?!\w)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


def clean(text, n: int) -> str:
    """Teacher- or colleague-written text as Home shows it: phone numbers and e-mails masked, secrets masked, cut."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    s = _EMAIL.sub("[e-mail]", s)
    s = _PHONE.sub(lambda mm: mm.group(0) if len(re.sub(r"\D", "", mm.group(0))) < 9 else "[phone]", s)
    s = opq.mask(s)
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def to_ts(v, default: float) -> float:
    if v is None or v == "":
        return default
    if isinstance(v, (int, float)) or re.match(r"^\d+(\.\d+)?$", str(v)):
        x = float(v)
        return x / 1000 if x > 1e11 else x
    s = str(v).strip().replace(" ", "T", 1)
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    s = re.sub(r"(\.\d{6})\d+", r"\1", s)
    s = re.sub(r"([+-]\d{2})$", r"\1:00", s)
    try:
        import datetime as dt
        d = dt.datetime.fromisoformat(s)
        return d.timestamp() if d.tzinfo else time.mktime(d.timetuple())
    except ValueError:
        return default


def _first(row: dict, cols) -> tuple[str | None, object]:
    low = {str(k).lower(): k for k in row}
    for c in cols:
        if c in low and row[low[c]] not in (None, ""):
            return low[c], row[low[c]]
    return None, None


def item_of(row: dict, found: float) -> dict:
    kc, key = _first(row, KEY_COLS)
    _, at = _first(row, AT_COLS)
    tc, text = _first(row, TEXT_COLS)
    hc, title = _first(row, TITLE_COLS)
    _, who = _first(row, WHO_COLS)
    _, url = _first(row, URL_COLS)
    if text is None:  # the rest of the row, as words
        used = {kc, hc}
        text = " · ".join(f"{k}: {v}" for k, v in row.items() if k not in used and v not in (None, "") and str(k).lower() not in AT_COLS + URL_COLS + WHO_COLS)
    if key is None:
        key = hashlib.sha1(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()[:20]
    u = str(url) if url and re.match(r"^https?://", str(url)) else None
    return {"key": str(key)[:200], "at": to_ts(at, found), "title": clean(title, ITEM_TITLE) if title is not None else None,
            "text": clean(text, ITEM_TEXT), "who": clean(who, 60) if who is not None else None, "url": u}


def store_items(con, m: dict, rows: list[dict], found: float) -> list[dict]:
    """Keep what is new; returns the new items. On a monitor's first run items from before the day it was approved
    count as already seen, so a backlog doesn't flood Home."""
    new = []
    since = (m.get("approved_at") or found) - 86400
    for row in rows:
        it = item_of(row, found)
        old = con.execute("SELECT 1 FROM monitor_items WHERE monitor_id=? AND key=?", (m["id"], it["key"])).fetchone()
        if old:
            continue
        status = "new" if it["at"] >= since else "seen"
        cur = con.execute("INSERT INTO monitor_items(monitor_id, key, at, found_at, title, text, who, url, status, done_at) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?)", (m["id"], it["key"], it["at"], found, it["title"], it["text"], it["who"],
                                                           it["url"], status, None if status == "new" else found))
        if status == "new":
            new.append({**it, "id": cur.lastrowid})
    return new


# ── judging a number ──────────────────────────────────────────────────────────────────────────

def same_hour(con, mid: int, at: float, every_min: int | None) -> list[float]:
    """The reading nearest the same time of day on each of the last 7 days (within half the cadence, 30 min at least)."""
    tol = max(30, (every_min or 60) / 2) * 60 if every_min else 12 * 3600 - 60  # daily: that day's reading, whenever it came
    out = []
    for k in range(1, LEARN_DAYS + 1):
        c = at - k * 86400
        r = con.execute("SELECT value FROM monitor_readings WHERE monitor_id=? AND ok=1 AND value IS NOT NULL AND at BETWEEN ? AND ? "
                        "ORDER BY abs(at-?) LIMIT 1", (mid, c - tol, c + tol, c)).fetchone()
        if r:
            out.append(float(r[0]))
    return out


def _in_window(ts: float, win: str | None) -> tuple[bool, float]:
    """Whether ts is inside a daily HH:MM-HH:MM window, and when the window opened (for a window that crosses midnight,
    the previous evening)."""
    if not win:
        return True, _midnight(ts)
    a, b = opq.parse_window(win)
    lt = time.localtime(ts)
    mins = lt.tm_hour * 60 + lt.tm_min
    if a == b:
        return True, _midnight(ts)
    inside = a <= mins < b if a < b else (mins >= a or mins < b)
    opened = _midnight(ts) + a * 60 if mins >= a else _midnight(ts, -1) + a * 60
    return inside, opened


def judge(value: float, at: float, samples: list[float], rule: dict, learned: bool, prev_levels: list[str],
          quiet_since: float | None = None, daily: bool = False) -> dict:
    """The verdict on one reading. level: normal | high | low | red-high | red-low | silent | learning (the raw call);
    state: what the tile says after the confirm rule (red only after `confirm` red-level readings in a row; silent at
    once); band: the usual range when learned. Pure: everything it needs comes in."""
    bad = rule.get("bad") or "both"
    up, down = bad in ("up", "both"), bad in ("down", "both")
    x = float(rule.get("x") or 2)
    floor = float(rule.get("floor") or 0)
    lo = hi = med = None
    level, why = "normal", ""
    if learned and samples:
        med = statistics.median(samples)
        lo, hi = min(samples), max(samples)
        margin = max(0.05 * abs(med), 1e-9)
        if up and value > hi + margin:
            level, why = "high", f"above the usual {fmt(lo)}–{fmt(hi)}"
            if value >= x * max(med, 0) and value >= floor and value > 0:
                level, why = "red-high", f"{fmt(value / med, 1) if med else 'far'}× the usual" + ("" if daily else " for this hour")
        elif down and value < lo - margin:
            level, why = "low", f"under the usual {fmt(lo)}–{fmt(hi)}"
            if med > 0 and value <= med / x:
                level, why = "red-low", f"under {fmt(100 / x)}% of the usual" + ("" if daily else " for this hour")
    elif not learned:
        level = "learning"
    # fixed lines: they apply from the first reading
    for k, lvl, test, words in (("red_above", "red-high", lambda v, n: v > n, "over the line"),
                                ("red_below", "red-low", lambda v, n: v < n, "under the line"),
                                ("amber_above", "high", lambda v, n: v > n, "over the amber line"),
                                ("amber_below", "low", lambda v, n: v < n, "under the amber line")):
        n = rule.get(k)
        if n is None or not test(value, float(n)):
            continue
        rank = {"normal": 0, "learning": 0, "high": 1, "low": 1, "red-high": 2, "red-low": 2}
        if rank[lvl] > rank.get(level, 0):
            level, why = lvl, f"{words} ({fmt(float(n))})"
    if quiet_since is not None:  # the silent rule: red at once, it already spans hours
        h = (at - quiet_since) / 3600
        return {"level": "silent", "state": f"silent {fmt_hours(h)}", "red": True, "lo": lo, "hi": hi, "med": med,
                "why": f"nothing for {fmt_hours(h)}"}
    confirm = int(rule.get("confirm") or (1 if daily else 2))
    if level.startswith("red"):
        run = 1
        for p in prev_levels:
            if p and p.startswith("red"):
                run += 1
            else:
                break
        if run >= confirm:
            return {"level": level, "state": "very high" if level == "red-high" else "very low", "red": True, "lo": lo, "hi": hi,
                    "med": med, "why": why}
        return {"level": level, "state": ("high" if level == "red-high" else "low") + " · red if it stays", "red": False,
                "lo": lo, "hi": hi, "med": med, "why": why}
    state = {"normal": "normal", "high": "high", "low": "low", "learning": "learning"}[level]
    return {"level": level, "state": state, "red": False, "lo": lo, "hi": hi, "med": med, "why": why}


def silent_since(m: dict, rule: dict, value: float, at: float) -> float | None:
    """When the silent rule fires: the source has been at or under silent_max for silent_h hours, counted inside its
    window (08:00-20:00) only. Returns since when, or None."""
    h = rule.get("silent_h")
    if not h:
        return None
    if value > float(rule.get("silent_max") or 0):
        return None
    inside, opened = _in_window(at, rule.get("silent_window"))
    if not inside:
        return None
    since = max(x for x in (m.get("nonzero_at"), opened, m.get("approved_at") or m.get("created_at")) if x)
    return since if at - since >= float(h) * 3600 else None


# ── a run ─────────────────────────────────────────────────────────────────────────────────────

def get(con, mid) -> dict:
    ensure(con)
    r = con.execute("SELECT * FROM monitors WHERE id=?", (int(str(mid).lstrip("#")),)).fetchone()
    if not r:
        raise ValueError(f"no monitor {mid}")
    return dict(r)


def learning_day(con, m: dict, at: float) -> tuple[bool, int]:
    first = con.execute("SELECT min(at) FROM monitor_readings WHERE monitor_id=? AND ok=1", (m["id"],)).fetchone()[0]
    if first is None:
        return False, 1
    days = (at - first) / 86400
    return days >= LEARN_DAYS - 1 / 24, min(LEARN_DAYS, int(days) + 1)


def run_once(con, m: dict, at: float | None = None, runners: dict | None = None, tell=None, explain=None, try_: bool = False,
             cfg: dict | None = None) -> dict:
    """Read once, keep the reading, judge it, tell on red. Returns the reading as a dict (with `line`, the log line)."""
    at = opq.now() if at is None else at
    cfg = cfg or opq.config()
    t0 = time.monotonic()
    try:
        res = read(m, at, runners, cfg)
        err = None
    except MonitorError as e:
        res, err = None, str(e) or "failed"
    except Exception as e:  # noqa: BLE001 — one monitor never stops a tick
        res, err = None, opq.mask(f"{type(e).__name__}: {e}")[:300]
    ms = int((time.monotonic() - t0) * 1000)
    if err is not None:
        return _failed(con, m, at, err, ms, try_, tell)
    if m["kind"] == "inbox":
        if try_ and m["status"] == "draft":  # a draft's try shows what it finds and keeps nothing: approving starts it afresh
            new = [item_of(r, at) for r in res]
            n_new, state = len(new), f"{len(new)} found"
        else:
            new = store_items(con, m, res, at)
            n_new = con.execute("SELECT count(*) FROM monitor_items WHERE monitor_id=? AND status='new'", (m["id"],)).fetchone()[0]
            state = f"{n_new} new" if n_new else "nothing new"
        rid = con.execute("INSERT INTO monitor_readings(monitor_id, at, value, ok, level, state, ms, try) VALUES (?,?,?,?,?,?,?,?)",
                          (m["id"], at, float(len(new)), 1, "inbox", state, ms, int(try_))).lastrowid
        con.execute("UPDATE monitors SET fails=0, last_at=?, last_value=?, last_state=?, last_level='inbox', last_note=NULL WHERE id=?",
                    (at, float(n_new), state, m["id"]))
        if new and not try_ and m["status"] == "on" and m["tell"] == "new" and not _quiet(m, at) and not back_office(m):
            first = new[0]
            opq.front_add(con, f"tell the operator in one line: {len(new)} new in {m['name']}"
                          + (f" (Home): {first.get('title') or ''} {first['text'][:120]}".rstrip() if first.get("text") else " (Home)"),
                          source=f"monitor #{m['id']}", kind="monitor")
        return {"id": rid, "value": len(new), "state": state, "level": "inbox", "items": new, "ms": ms,
                "line": f"monitor #{m['id']} {m['name']}: {len(new)} new item(s) ({n_new} unseen) · no model"}
    value = float(res)
    rule = _rule(m)
    learned, day = learning_day(con, m, at)
    if rule.get("learn") is False:
        learned = True
    samples = same_hour(con, m["id"], at, m["every_min"]) if learned and rule.get("learn") is not False else []
    if learned and rule.get("learn") is not False and len(samples) < LEARN_MIN:
        learned = False
    prev = [r[0] for r in con.execute("SELECT level FROM monitor_readings WHERE monitor_id=? AND ok=1 AND try=0 ORDER BY at DESC, id DESC LIMIT 6",
                                      (m["id"],))]
    nonzero = m.get("nonzero_at")
    if value > float(rule.get("silent_max") or 0):
        nonzero = at
    quiet = silent_since({**m, "nonzero_at": nonzero}, rule, value, at)
    v = judge(value, at, samples, rule, learned, prev, quiet_since=quiet, daily=bool(m["days"]))
    state = v["state"]
    if m.get("unit") == "up":  # a health check: up or down
        state = "up" if value >= 1 else ("down" if v["red"] else "down · red if it stays")
    elif v["level"] == "learning" or (not learned and v["level"] == "normal"):
        state = f"learning · day {day} of {LEARN_DAYS}"
    rid = con.execute("INSERT INTO monitor_readings(monitor_id, at, value, ok, level, state, lo, hi, med, note, ms, try) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (m["id"], at, value, 1, v["level"], state, v["lo"], v["hi"], v["med"], v["why"] or None, ms, int(try_))).lastrowid
    fields = {"fails": 0, "last_at": at, "last_value": value, "last_state": state, "last_level": "red" if v["red"] else v["level"],
              "last_note": v["why"] or None, "nonzero_at": nonzero}
    line = f"monitor #{m['id']} {m['name']}: {fmt(value)} ({state}) · no model"
    if not try_ and m["status"] == "on":
        if v["red"] and not m.get("red_since"):
            fields["red_since"] = at
            if back_office(m):
                line += " · red (back office: not told)"
            elif m["tell"] != "never" and not _quiet(m, at):
                fields["red_told_at"] = at
                text = red_text(m, value, v, at)
                fid = opq.front_add(con, f"tell the operator in one line, urgent: {text}", urgent=True, source=f"monitor #{m['id']}",
                                    kind="monitor")
                con.execute("UPDATE messages SET ref=? WHERE id=?", (f"monitor:{m['id']}:{rid}", fid))
                _event(con, m, "monitor-red", f"#{m['id']} {m['name']}: {text}"[:300], "dispatcher")
                why_note = ask_why(con, m, rid, explain, cfg)
                line = f"monitor #{m['id']} {m['name']}: {fmt(value)} ({state}) · RED, on the for-you list" + (f" · {why_note}" if why_note else " · no model")
            else:
                line += " · red (quiet: not told)"
        elif not v["red"] and m.get("red_since"):
            fields["red_since"] = None
            _event(con, m, "monitor-clear", f"#{m['id']} {m['name']}: back to {state} after "
                      f"{fmt_hours((at - m['red_since']) / 3600)} red", "dispatcher")
            line += " · red spell over"
    con.execute(f"UPDATE monitors SET {', '.join(k + '=?' for k in fields)} WHERE id=?", (*fields.values(), m["id"]))
    return {"id": rid, "value": value, "state": state, "level": v["level"], "red": v["red"], "lo": v["lo"], "hi": v["hi"],
            "med": v["med"], "why": v["why"], "ms": ms, "line": line}


def _failed(con, m, at, err, ms, try_, tell) -> dict:
    rid = con.execute("INSERT INTO monitor_readings(monitor_id, at, value, ok, level, state, note, ms, try) VALUES (?,?,?,?,?,?,?,?,?)",
                      (m["id"], at, None, 0, "error", "couldn't read", err, ms, int(try_))).lastrowid
    line = f"monitor #{m['id']} {m['name']}: couldn't read ({err[:120]})"
    if try_:
        if m["status"] == "draft":
            con.execute("UPDATE monitors SET last_at=?, last_note=?, last_state=? WHERE id=?", (at, err, "couldn't read", m["id"]))
        return {"id": rid, "error": err, "state": "couldn't read", "level": "error", "line": line}
    n = (m.get("fails") or 0) + 1
    con.execute("UPDATE monitors SET fails=?, last_at=?, last_note=? WHERE id=?", (n, at, err, m["id"]))
    if n >= FAILS_PAUSE and m["status"] == "on":
        con.execute("UPDATE monitors SET status='paused' WHERE id=?", (m["id"],))
        _event(con, m, "monitor-paused", f"#{m['id']} {m['name']}: failed {n} times in a row: {err[:200]}", "dispatcher")
        if not back_office(m):  # #389: a back-office monitor's failures are Varys's to find (its snapshot says it is paused)
            opq.front_add(con, f"tell the operator in one line: the monitor \"{m['name']}\" (#{m['id']}) is paused: it couldn't read "
                          f"{n} times in a row ({opq._cut(err, 120)}). q mon resume {m['id']} once it's fixed.",
                          source=f"monitor #{m['id']}", kind="monitor")
        line += f" · paused after {n} failures"
    return {"id": rid, "error": err, "state": "couldn't read", "level": "error", "fails": n, "line": line}


def _quiet(m: dict, at: float) -> bool:
    return bool(m.get("quiet_until") and at < m["quiet_until"])


def red_text(m: dict, value: float, v: dict, at: float) -> str:
    where = f"{m['grp']} · " if m.get("grp") else ""
    if v["level"] == "silent":
        since = at - _hours_of(v["state"]) * 3600
        return f"RED · {where}{m['name']}: {v['state']} (since {time.strftime('%H:%M', time.localtime(since))})" + _usual(v, m)
    return f"RED · {where}{m['name']}: {fmt(value)}{(' ' + m['unit']) if m.get('unit') and m['unit'] != 'up' else ''}, {v['state']}" \
           + (f": {v['why']}" if v.get("why") else "") + _usual(v, m)


def red_card_text(m: dict, t: dict) -> str:
    """Home's red card: what, how far off, since when, and the usual."""
    if t["state"].startswith("silent"):
        since = (m["last_at"] or opq.now()) - _hours_of(t["state"]) * 3600
        text = f"{_gname(m)}: {t['state']} (since {time.strftime('%H:%M', time.localtime(since))})"
    else:
        text = f"{_gname(m)}: {t['value']}, {t['state']}" + (f": {t['note']}" if t.get("note") else "")
    return text + (f"; {t['usual']}" if t.get("usual") else "")


def _usual(v: dict, m: dict) -> str:
    if v.get("lo") is None:
        return ""
    return f"; usually {fmt(v['lo'])}–{fmt(v['hi'])}" + (" at this hour" if not m.get("days") else "")


def _hours_of(state: str) -> float:
    mm = re.search(r"(\d+(?:\.\d+)?)\s*h(?:\s*(\d+)\s*min)?", state or "")
    if mm:
        return float(mm.group(1)) + (int(mm.group(2)) / 60 if mm.group(2) else 0)
    mm = re.search(r"(\d+)\s*min", state or "")
    return int(mm.group(1)) / 60 if mm else 0


# ── the small model: one line of why, on red only, capped ────────────────────────────────────

def explain_budget(con, cfg: dict | None = None, ts: float | None = None) -> tuple[int, int]:
    """(used today, the day's cap)."""
    cap = int(float((cfg or opq.config()).get("MONITOR_EXPLAIN_MAX") or 6))
    day = time.strftime("%Y-%m-%d", time.localtime(ts or opq.now()))
    try:
        d = json.loads(opq.kv_get(con, "mon_explain") or "{}")
    except ValueError:
        d = {}
    return (d.get("n", 0) if d.get("day") == day else 0), cap


def _spend(con, ts: float | None = None):
    day = time.strftime("%Y-%m-%d", time.localtime(ts or opq.now()))
    used, _ = explain_budget(con, ts=ts)
    opq.kv_set(con, "mon_explain", json.dumps({"day": day, "n": used + 1}))


def ask_why(con, m: dict, rid: int, explain=None, cfg: dict | None = None) -> str | None:
    """On red: start a small model on one line of why (in the background), within the day's cap. Returns a log note."""
    used, cap = explain_budget(con, cfg)
    if cap <= 0 or used >= cap:
        return f"no why line: {used} of {cap} today used" if cap > 0 else None
    _spend(con)
    if explain is not None:
        explain(m["id"], rid)
    else:
        q = Path(opq.__file__).resolve().parent / "q"
        env = {k: v for k, v in os.environ.items() if k not in ("OPQ_TASK",)}
        subprocess.Popen([sys.executable, str(q), "mon", "explain", str(m["id"]), str(rid)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, env=env)
    return f"a small model writes one line of why ({used + 1} of {cap} today)"


def why_prompt(con, m: dict, rid: int) -> str:
    r = dict(con.execute("SELECT * FROM monitor_readings WHERE id=?", (rid,)).fetchone())
    hist = con.execute("SELECT at, value, state FROM monitor_readings WHERE monitor_id=? AND ok=1 AND at<=? ORDER BY at DESC LIMIT 24",
                       (m["id"], r["at"])).fetchall()
    others = con.execute("SELECT name, last_value, last_state FROM monitors WHERE status='on' AND grp=? AND id<>?", (m["grp"], m["id"])).fetchall()
    lines = [f"A monitor's reading is off. Say in ONE short line (30 words at most, plain words, no preamble) the most likely "
             f"reason, from these numbers only. If the numbers don't show it, say what to check first.",
             f"Monitor: {m['name']}" + (f" (group {m['grp']})" if m["grp"] else "") + f"; it counts: {m['about'] or window_words(m)}; source: {SOURCE_WORDS[m['source']]}.",
             f"This reading: {fmt(r['value'])} at {time.strftime('%a %H:%M', time.localtime(r['at']))}: {r['state']}"
             + (f" ({r['note']})" if r["note"] else "") + (f"; usual at this hour {fmt(r['lo'])}–{fmt(r['hi'])}, median {fmt(r['med'])}" if r["lo"] is not None else ""),
             "Recent readings, newest first: " + ", ".join(f"{time.strftime('%H:%M', time.localtime(h['at']))} {fmt(h['value'])}" for h in hist)]
    if others:
        lines.append("Other monitors in the group now: " + "; ".join(f"{o['name']} {fmt(o['last_value'])} ({o['last_state']})" for o in others))
    return "\n".join(lines)


def explain_now(con, mid, rid, run=None) -> str:
    """`q mon explain`: the small model's line, kept on the reading and added to the for-you item if it hasn't gone out."""
    m = get(con, mid)
    prompt = why_prompt(con, m, int(rid))
    if run is None:
        cfg = opq.config()
        env = opq.claude_env(cfg.get("GODFATHER_ACCOUNT") or opq.accounts()[0]["name"], OPQ_ROLE="monitor")
        try:
            r = subprocess.run([opq.claude_bin(cfg), "-p", prompt, "--model", cfg.get("MONITOR_EXPLAIN_MODEL") or "haiku"],
                               capture_output=True, text=True, timeout=180, cwd=str(opq.DATA_DIR), env=env)
            out = (r.stdout or "").strip().splitlines()
            why = out[0].strip() if r.returncode == 0 and out else ""
        except (OSError, subprocess.TimeoutExpired):
            why = ""
    else:
        why = run(prompt)
    why = clean(why, 300)
    if not why:
        return ""
    con.execute("UPDATE monitor_readings SET why=? WHERE id=?", (why, int(rid)))
    f = con.execute("SELECT id, text FROM messages WHERE ref=? AND delivered_at IS NULL", (f"monitor:{m['id']}:{rid}",)).fetchone()
    if f:
        con.execute("UPDATE messages SET text=? WHERE id=?", (f"{f['text']} Why, as far as the numbers show: {why}", f["id"]))
    _event(con, m, "monitor-why", f"#{m['id']} {m['name']}: {why}"[:300], "monitor")
    return why


# ── the tick ──────────────────────────────────────────────────────────────────────────────────

def next_at(m: dict, ts: float) -> float:
    if m["every_min"]:
        step = m["every_min"] * 60
        n = (m["next_at"] or ts) + step
        while n <= ts:
            n += step
        return n
    hh, mm = map(int, (m["at_time"] or "07:00").split(":"))
    return opq._next_daily(hh, mm, ts, m["days"] == "weekdays")


def tick(con, now: float | None = None, runners: dict | None = None, tell=None, explain=None, max_runs: int | None = None,
         budget: float = 75.0) -> list[str]:
    """The tick's part, no model: run the monitors that are due (at most MONITOR_MAX_PER_TICK, within a time budget),
    then the morning line once a day."""
    ensure(con)
    ts = opq.now() if now is None else now
    cfg = opq.config()
    max_runs = max_runs if max_runs is not None else int(float(cfg.get("MONITOR_MAX_PER_TICK") or 4))
    out, n, t0 = [], 0, time.monotonic()
    for row in con.execute("SELECT * FROM monitors WHERE status='on' AND next_at IS NOT NULL AND next_at<=? ORDER BY next_at", (ts,)).fetchall():
        if n >= max_runs or time.monotonic() - t0 > budget:
            out.append("monitors: more are due; the next tick runs them")
            break
        m = dict(row)
        n += 1
        con.execute("UPDATE monitors SET next_at=? WHERE id=?", (next_at(m, ts), m["id"]))
        r = run_once(con, m, at=ts, runners=runners, tell=tell, explain=explain, cfg=cfg)
        out.append(r["line"])
    line = morning(con, ts, cfg)
    if line:
        out.append(line)
    return out


# ── the morning line ──────────────────────────────────────────────────────────────────────────

def morning_due(con, ts: float, cfg: dict) -> bool:
    at = (cfg.get("MONITOR_MORNING") or "09:30").strip().lower()
    if at in ("off", "none", ""):
        return False
    try:
        hh, mm = map(int, at.split(":"))
    except ValueError:
        return False
    day = time.strftime("%Y-%m-%d", time.localtime(ts))
    try:
        last = json.loads(opq.kv_get(con, "mon_morning") or "{}")
    except ValueError:
        last = {}
    if last.get("day") == day:
        return False
    due = _midnight(ts) + (hh * 60 + mm) * 60
    return due <= ts < due + 6 * 3600 and bool(con.execute("SELECT 1 FROM monitors WHERE status='on' AND visible=1 LIMIT 1").fetchone())


def morning_text(con, ts: float) -> str:
    """One plain line, no model: what is red now, what went red and came back in the last 24 h, what is high or low,
    what's new in the inboxes, and yesterday's daily numbers against the day before."""
    ms = [dict(r) for r in con.execute("SELECT * FROM monitors WHERE status='on' AND visible=1 ORDER BY grp, id")]
    parts = []
    red = [m for m in ms if m["last_level"] in ("red",) and m["kind"] == "number"]
    if red:
        parts.append("Red now: " + "; ".join(f"{_gname(m)}: {m['last_state']}" for m in red[:4]) + ".")
    spells = []
    for m in ms:
        if m in red or m["kind"] != "number":
            continue
        rr = con.execute("SELECT min(at), max(at) FROM monitor_readings WHERE monitor_id=? AND at>=? AND try=0 AND "
                         "(level='silent' OR state IN ('very high','very low'))", (m["id"], ts - 86400)).fetchone()
        if rr and rr[0]:
            spells.append(f"{_gname(m)}: red {time.strftime('%H:%M', time.localtime(rr[0]))}–{time.strftime('%H:%M', time.localtime(rr[1]))}")
    if spells:
        parts.append("In the last 24 h: " + "; ".join(spells[:4]) + ", now back to normal.")
    amber = [m for m in ms if m["kind"] == "number" and m["last_level"] in ("high", "low", "red-high", "red-low") and m not in red]
    if amber:
        parts.append("; ".join(f"{_gname(m)}: {fmt(m['last_value'])}, {m['last_state'].split(' ·')[0]}" for m in amber[:4]) + ".")
    inbox = [(m, con.execute("SELECT count(*) FROM monitor_items WHERE monitor_id=? AND status='new'", (m["id"],)).fetchone()[0])
             for m in ms if m["kind"] == "inbox"]
    inbox = [(m, n) for m, n in inbox if n]
    if inbox:
        parts.append(", ".join(f"{n} new in {m['name']}" for m, n in inbox) + ".")
    daily = []
    for m in ms:
        if m["kind"] != "number" or not m["days"]:
            continue
        rs = con.execute("SELECT value FROM monitor_readings WHERE monitor_id=? AND ok=1 AND try=0 ORDER BY at DESC LIMIT 2", (m["id"],)).fetchall()
        if not rs:
            continue
        d = f" ({'+' if rs[0][0] - rs[1][0] >= 0 else '−'}{fmt(abs(rs[0][0] - rs[1][0]))})" if len(rs) > 1 and rs[0][0] != rs[1][0] else ""
        daily.append(f"{_gname(m)}: {fmt(rs[0][0])}{d}")
    if daily:
        parts.append("Daily: " + "; ".join(daily[:8]) + ".")
    nums = [m for m in ms if m["kind"] == "number"]
    if nums and not red and not spells and not amber:
        parts.insert(0, f"All {len(nums)} monitor{'s' if len(nums) != 1 else ''} normal.")
    text = " ".join(parts) or "Nothing to report from the monitors."
    return text if len(text) <= 700 else text[:699] + "…"


def _gname(m: dict) -> str:
    return f"{m['grp']} · {m['name']}" if m.get("grp") else m["name"]


def morning(con, ts: float, cfg: dict) -> str | None:
    if not morning_due(con, ts, cfg):
        return None
    text = morning_text(con, ts)
    day = time.strftime("%Y-%m-%d", time.localtime(ts))
    opq.kv_set(con, "mon_morning", json.dumps({"day": day, "at": ts, "text": text}))
    import opq_brief
    if opq_brief.holding(ts, cfg):
        return "monitors: the morning line is in the morning brief"
    opq.front_add(con, f"the monitors' morning line; tell the operator in one line, as it is: {text}", source="monitors", kind="morning")
    return f"monitors: the morning line is on the for-you list ({len(text)} characters, no model)"


# ── making and changing one ───────────────────────────────────────────────────────────────────

RULE_KEYS = ("bad", "x", "floor", "red_above", "red_below", "amber_above", "amber_below", "silent_h", "silent_window", "silent_max",
             "confirm", "learn")
OPT_KEYS = ("env_file", "key", "org_key", "base", "window", "pick", "headers", "items", "timeout", "psql")


def _clean_fields(f: dict) -> dict:
    """Check and normalise what `add` and `change` were given. ValueError says what's wrong."""
    out = dict(f)
    if "kind" in out and out["kind"] not in KINDS:
        raise ValueError(f"the kind is {' or '.join(KINDS)}")
    if "source" in out and out["source"] not in SOURCES:
        raise ValueError(f"the source is one of {', '.join(SOURCES)}")
    if "tell" in out and out["tell"] not in TELLS:
        raise ValueError(f"tell is one of {', '.join(TELLS)}")
    if out.get("visible") is not None:
        out["visible"] = parse_visible(out["visible"])
    rule = out.get("rule") or {}
    if rule.get("bad") and rule["bad"] not in BAD:
        raise ValueError("bad is up (high is bad), down (low is bad) or both")
    for k in ("x", "floor", "red_above", "red_below", "amber_above", "amber_below", "silent_max"):
        if rule.get(k) is not None:
            try:
                rule[k] = float(rule[k])
            except (TypeError, ValueError):
                raise ValueError(f"{k.replace('_', '-')} is a number")
    if rule.get("x") is not None and rule["x"] <= 1:
        raise ValueError("--x is how many times the usual counts as red: more than 1")
    if rule.get("silent_h") is not None:
        rule["silent_h"] = parse_minutes(str(rule["silent_h"]) if not _is_num(rule["silent_h"]) else f"{rule['silent_h']}h") / 60
    if rule.get("silent_window"):
        opq.parse_window(rule["silent_window"].replace("–", "-"))
        rule["silent_window"] = rule["silent_window"].replace("–", "-")
    if rule.get("confirm") is not None:
        rule["confirm"] = max(1, min(12, int(rule["confirm"])))
    opts = out.get("opts") or {}
    if opts.get("timeout") is not None:
        try:
            opts["timeout"] = max(1, min(300, int(float(opts["timeout"]))))
        except (TypeError, ValueError):
            raise ValueError("--timeout is a number of seconds")
    if opts.get("window") and opts["window"] not in ("today", "yesterday"):
        parse_minutes(opts["window"])
    for h in opts.get("headers") or []:
        if ":" not in h:
            raise ValueError(f"a header is 'Name: value' (a key as ${{NAME}}), not {h!r}")
    for k in ("key", "org_key"):
        if opts.get(k) and not re.match(r"^[A-Za-z_][A-Za-z0-9_]*(,[A-Za-z_][A-Za-z0-9_]*)*$", opts[k]):
            raise ValueError(f"--{k.replace('_', '-')} is the NAME of a key in the env file, not its value")
    return out


def _check_query(source: str, kind: str, query: str, opts: dict):
    q = (query or "").strip()
    if not q:
        raise ValueError("say what to read (--query)")
    if source == "postgres":
        check_sql(q)
        if not opts.get("key"):
            raise ValueError("a Postgres monitor needs --key: the NAME of the env-file key holding the connection string")
    if source == "command":
        ok, why = opq._gate_ok(q, str(opq.DATA_DIR))
        if not ok:
            raise ValueError(why)
    if source in ("url", "sheet") and not re.match(r"^(https?://|\$\{[A-Za-z_][A-Za-z0-9_]*\}/)", q):
        raise ValueError("the query of a web-address or sheet monitor is its https:// address (or ${KEY}/… with the base in the env file)")
    if source == "url" and kind == "number" and opts.get("pick") and not re.match(r"^(up|status|ms|count|json:.+)$", opts["pick"]):
        raise ValueError("pick is up, status, ms, count or json:<path>")
    if re.search(r"(?i)(bearer\s+[A-Za-z0-9._-]{16,}|xox[abpr]-|sk-ant-|postgres(ql)?://[^:/\s]+:[^@\s]+@)", q + " " + " ".join(opts.get("headers") or [])):
        raise ValueError("that holds a credential; put it in the env file and name its key (--key NAME, or ${NAME} in a header)")


def add(con, name: str, source: str, query: str, kind: str = "number", group: str = "", when: str | None = None,
        rule: dict | None = None, opts: dict | None = None, about: str | None = None, unit: str | None = None,
        tell: str | None = None, task: int | None = None, who: str | None = None, visible=None) -> dict:
    """A new monitor, as a draft: nothing runs it until `approve`. visible=no: back office (#389)."""
    ensure(con)
    name = re.sub(r"\s+", " ", (name or "").strip())
    if not name:
        raise ValueError("give it a name, a few words (\"Errors, last hour\")")
    f = _clean_fields({"kind": kind or "number", "source": source, "tell": tell or ("red" if (kind or "number") == "number" else "never"),
                       "visible": 1 if visible in (None, "") else visible,
                       "rule": {k: v for k, v in (rule or {}).items() if v is not None and k in RULE_KEYS},
                       "opts": {k: v for k, v in (opts or {}).items() if v not in (None, "", []) and k in OPT_KEYS}})
    if f["source"] == "url" and f["kind"] == "number" and (f["opts"].get("pick") or "up") == "up":
        f["rule"].setdefault("red_below", 1)
        f["rule"].setdefault("learn", False)
        unit = unit or "up"
    _check_query(f["source"], f["kind"], query, f["opts"])
    w = opq.parse_sched_when(when or "every 1h")
    if w["once"]:
        raise ValueError("a monitor runs again and again: every 15m, every 1h, daily 07:00 or weekdays 09:00")
    if task is not None:
        opq.get_task(con, task)
    cur = con.execute("INSERT INTO monitors(name, grp, kind, source, query, opts, rule, about, unit, every_min, at_time, days, next_at, tell, "
                      "status, task_id, created_at, created_by, visible) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (name, (group or "").strip(), f["kind"], f["source"], query.strip(), json.dumps(f["opts"]), json.dumps(f["rule"]),
                       (about or "").strip() or None, (unit or "").strip() or None, w["every_min"], w["at_time"], w["days"], None,
                       f["tell"], "draft", task, opq.now(), who or opq.actor(), f["visible"]))
    _event(con, {"task_id": task, "visible": f["visible"]}, "monitor", f"#{cur.lastrowid} {name}: drafted ({SOURCE_WORDS[f['source']]}, {opq.when_words({**w})}"
              + ("; back office" if not f["visible"] else "") + ")", who)
    return get(con, cur.lastrowid)


def change(con, mid, who: str | None = None, **fields) -> dict:
    """Change a monitor (the tile's Change, through Varys): name, group, query, when, rule and opts keys, about, unit,
    tell, visible (#389: no = back office; it runs on as it was). Readings are kept; a change to what it reads goes back to draft
    unless it is a draft already."""
    m = get(con, mid)
    sets, rule, opts = {}, _rule(m), _opts(m)
    for k in RULE_KEYS:
        if k in fields:
            if fields[k] in (None, "", "none", "off"):
                rule.pop(k, None)
            else:
                rule[k] = fields[k]
    for k in OPT_KEYS:
        if k in fields:
            if fields[k] in (None, "", [], "none"):
                opts.pop(k, None)
            else:
                opts[k] = fields[k]
    f = _clean_fields({"rule": rule, "opts": opts, **{k: fields[k] for k in ("kind", "source", "tell") if fields.get(k)},
                       **({"visible": fields["visible"]} if fields.get("visible") not in (None, "") else {})})
    if "visible" in f:
        sets["visible"] = f["visible"]
    for k in ("name", "about", "unit", "kind", "source", "tell", "query"):
        if fields.get(k) not in (None, ""):
            sets[k] = fields[k].strip() if isinstance(fields[k], str) else fields[k]
    if fields.get("group") is not None:
        sets["grp"] = fields["group"].strip()
    if fields.get("when"):
        w = opq.parse_sched_when(fields["when"])
        if w["once"]:
            raise ValueError("a monitor runs again and again: every 15m, every 1h, daily 07:00 or weekdays 09:00")
        sets.update(every_min=w["every_min"], at_time=w["at_time"], days=w["days"])
        if m["status"] == "on":
            sets["next_at"] = w["next_at"]
    _check_query(sets.get("source", m["source"]), sets.get("kind", m["kind"]), sets.get("query", m["query"]), f["opts"])
    sets["rule"], sets["opts"] = json.dumps(f["rule"]), json.dumps(f["opts"])
    reads = any(k in sets and sets[k] != m[k] for k in ("source", "query", "kind")) or f["opts"] != _opts(m)
    if reads and m["status"] == "on":
        sets["status"], sets["next_at"] = "draft", None
    con.execute(f"UPDATE monitors SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), m["id"]))
    _event(con, {**m, "visible": sets.get("visible", m["visible"])}, "monitor", f"#{m['id']} {m['name']}: changed ({', '.join(sorted(set(fields)))})"
              + ("; back to a draft until approved" if sets.get("status") == "draft" else "")
              + (("; now back office" if not sets["visible"] else "; now on Home again") if "visible" in sets and sets["visible"] != m["visible"] else ""), who)
    return get(con, m["id"])


def set_status(con, mid, status: str, who: str | None = None) -> dict:
    m = get(con, mid)
    if status not in STATUSES:
        raise ValueError(f"status is one of {', '.join(STATUSES)}")
    fields = {"status": status}
    if status == "on":
        fields.update(fails=0, next_at=opq.now() if m["status"] == "draft" or not m["next_at"] or m["next_at"] < opq.now() else m["next_at"])
        if m["status"] == "draft":
            fields["approved_at"] = opq.now()
    if status in ("paused", "removed"):
        fields["red_since"] = None
    con.execute(f"UPDATE monitors SET {', '.join(k + '=?' for k in fields)} WHERE id=?", (*fields.values(), m["id"]))
    words = {"on": "approved: it runs on the timer" if m["status"] == "draft" else "on again", "paused": "paused", "removed": "removed",
             "draft": "back to a draft"}[status]
    _event(con, m, "monitor", f"#{m['id']} {m['name']}: {words}", who)
    return get(con, m["id"])


def quiet_today(con, mid, who: str | None = None) -> dict:
    m = get(con, mid)
    until = _midnight(opq.now(), 1)
    con.execute("UPDATE monitors SET quiet_until=? WHERE id=?", (until, m["id"]))
    _event(con, m, "monitor", f"#{m['id']} {m['name']}: quiet until midnight (it still shows on Home)", who)
    return get(con, m["id"])


def items(con, mid=None, status: str = "new", limit: int = INBOX_SHOW) -> list[dict]:
    """New (or `status`) items, newest first. Without a monitor, only those of monitors the operator sees (#389: a back-office
    monitor's items come only when it is asked for by its id)."""
    ensure(con)
    q = ("SELECT i.*, m.name AS monitor, m.grp AS grp FROM monitor_items i JOIN monitors m ON m.id=i.monitor_id "
         "WHERE m.status IN ('on','paused','draft')" + ("" if mid else " AND m.visible=1")
         + (" AND i.status=?" if status else "") + (" AND i.monitor_id=?" if mid else "")
         + " ORDER BY i.at DESC, i.id DESC LIMIT ?")
    args = ([status] if status else []) + ([int(mid)] if mid else []) + [limit]
    return [dict(r) for r in con.execute(q, args)]


def inbox_blocks(con, limit: int = INBOX_SHOW) -> list[dict]:
    """Home's new items, one block per monitor (#225): its id, name and group, the exact count of its new items, and its
    newest `limit` of them. The monitor with the newest item comes first. Each block has its own cap, so a busy inbox
    never pushes a quiet one off Home."""
    ensure(con)
    out = []
    for m in con.execute("SELECT m.id, m.name, m.grp, count(*) AS n, max(i.at) AS last, max(i.id) AS last_id FROM monitor_items i "
                         "JOIN monitors m ON m.id=i.monitor_id WHERE i.status='new' AND m.status IN ('on','paused','draft') AND m.visible=1 "
                         "GROUP BY m.id ORDER BY last DESC, last_id DESC").fetchall():
        its = items(con, m["id"], limit=limit)
        for it in its:
            it["at_text"] = opq._when(it["at"])
        out.append({"id": m["id"], "name": m["name"], "group": m["grp"] or "", "count": m["n"], "items": its})
    return out


def get_item(con, iid) -> dict:
    ensure(con)
    r = con.execute("SELECT i.*, m.name AS monitor, m.grp AS grp FROM monitor_items i JOIN monitors m ON m.id=i.monitor_id WHERE i.id=?",
                    (int(str(iid).lstrip("#")),)).fetchone()
    if not r:
        raise ValueError(f"no item {iid}")
    return dict(r)


def set_item(con, iid, status: str, task_id: int | None = None, who: str | None = None) -> dict:
    it = get_item(con, iid)
    con.execute("UPDATE monitor_items SET status=?, done_at=?, task_id=COALESCE(?, task_id) WHERE id=?", (status, opq.now(), task_id, it["id"]))
    return get_item(con, it["id"])


def mark_seen(con, mid=None) -> int:
    ensure(con)
    q = ("UPDATE monitor_items SET status='seen', done_at=? WHERE status='new'"  # #389: "all" is all the operator sees
         + (" AND monitor_id=?" if mid else " AND monitor_id IN (SELECT id FROM monitors WHERE visible=1)"))
    return con.execute(q, (opq.now(), *([int(str(mid).lstrip("#"))] if mid else []))).rowcount


def item_task_text(it: dict) -> str:
    title = f"{it['monitor']}: " + (it["title"] + " · " if it.get("title") else "") + (it["text"] or "")
    title = title if len(title) <= 100 else title[:99] + "…"
    body = [title, "", f"From the monitor \"{it['monitor']}\"" + (f" ({it['grp']})" if it.get("grp") else "")
            + f", item {it['id']}, {time.strftime('%d %b %H:%M', time.localtime(it['at']))}" + (f", from {it['who']}" if it.get("who") else "") + ":",
            it["text"] or ""]
    if it.get("url"):
        body.append(it["url"])
    return "\n".join(body)


def red_task_text(con, m: dict) -> str:
    r = con.execute("SELECT * FROM monitor_readings WHERE monitor_id=? AND ok=1 ORDER BY at DESC LIMIT 1", (m["id"],)).fetchone()
    head = f"Monitor red: {_gname(m)}: {m['last_state']}"
    lines = [head, "", f"The monitor \"{m['name']}\" (#{m['id']}" + (f", {m['grp']}" if m["grp"] else "") + f") reads {fmt(m['last_value'])}: "
             f"{m['last_state']}" + (f" ({m['last_note']})" if m.get("last_note") else "") + "."]
    if r and r["lo"] is not None:
        lines.append(f"Usual at this hour: {fmt(r['lo'])}–{fmt(r['hi'])}.")
    if r and r["why"]:
        lines.append(f"A small model's guess at why: {r['why']}")
    lines.append(f"It reads: {m['about'] or SOURCE_WORDS[m['source']]}. Find out why, and fix it or say who should.")
    return "\n".join(lines)


# ── words ─────────────────────────────────────────────────────────────────────────────────────

def fmt(v, nd: int | None = None) -> str:
    if v is None:
        return "–"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if nd is not None:
        s = f"{x:,.{nd}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s
    if x == int(x) and abs(x) < 1e15:
        return f"{int(x):,}"
    return f"{x:,.1f}" if abs(x) < 100 else f"{x:,.0f}"


def fmt_hours(h: float) -> str:
    mins = int(round(h * 60))
    if mins < 60:
        return f"{mins} min"
    return f"{mins // 60} h" + (f" {mins % 60} min" if mins % 60 else "")


def value_text(m: dict, v) -> str:
    if v is None:
        return "–"
    if m.get("unit") == "up":
        return "up" if float(v) >= 1 else "down"
    return fmt(v) + (f" {m['unit']}" if m.get("unit") and m["unit"] not in ("up",) and len(m["unit"]) <= 3 else "")


def rule_words(m: dict) -> str:
    """When it turns red, in words: the tile's hover and `q mon show`."""
    r = _rule(m)
    parts = []
    daily = bool(m.get("days"))
    if r.get("learn") is not False and not (m.get("unit") == "up"):
        x = r.get("x") or 2
        bad = r.get("bad") or "both"
        hi = f"{fmt(x)}× the usual for this {'day' if daily else 'hour'}" + (f" and {fmt(r['floor'])} at least" if r.get("floor") else "")
        lo = f"under 1/{fmt(x)} of the usual"
        parts.append(hi if bad == "up" else lo if bad == "down" else f"{hi}, or {lo}")
        conf = int(r.get("confirm") or (1 if daily else 2))
        if conf > 1:
            parts[-1] += f", {conf} readings in a row"
    if m.get("unit") == "up":
        parts.append("down" + (f", {int(r.get('confirm') or 2)} readings in a row" if int(r.get("confirm") or 2) > 1 else ""))
    else:
        for k, w in (("red_above", "above"), ("red_below", "below")):
            if r.get(k) is not None:
                parts.append(f"{w} {fmt(r[k])}")
    if r.get("silent_h"):
        parts.append(f"silent {fmt_hours(r['silent_h'])}" + (f" between {r['silent_window'].replace('-', ' and ')}" if r.get("silent_window") else ""))
    return "; ".join(parts) or "never (no rule)"


def when_text(m: dict) -> str:
    return opq.when_words(m)


def source_text(m: dict) -> str:
    o = _opts(m)
    bits = [SOURCE_WORDS[m["source"]]]
    if m["source"] in ("axiom", "postgres", "command", "slack"):
        bits.append(f"window {window_words(m)}")
    if o.get("key"):
        bits.append(f"key {o['key']} from {_home(env_path(m))}")
    if o.get("pick"):
        bits.append(f"reads {o['pick']}")
    return ", ".join(bits)


# ── views: Home, q mon ls / show, the schedules list, Varys's snapshot ─────────────────────

LEVEL_CLASS = {"normal": "normal", "high": "amber", "low": "amber", "red-high": "amber", "red-low": "amber", "red": "red", "silent": "red",
               "learning": "learning", "inbox": "inbox", "error": "error"}


def spark(con, m: dict, n: int | None = None) -> list:
    n = n or (SPARK_DAILY if m.get("days") else SPARK_SUB)
    rows = con.execute("SELECT value FROM monitor_readings WHERE monitor_id=? AND ok=1 AND value IS NOT NULL ORDER BY at DESC LIMIT ?",
                       (m["id"], n)).fetchall()
    return [r[0] for r in reversed(rows)]


def short_num(v) -> str:
    """A number short enough for a lamp on the scene's console (#139): 99.5 · 1,450 · 12.3k · 2.4M."""
    x = float(v)
    if abs(x) < 1e4:
        return fmt(x)
    for div, suffix in ((1e3, "k"), (1e6, "M"), (1e9, "B"), (1e12, "T")):
        n = x / div
        s = f"{n:.1f}".rstrip("0").rstrip(".") if abs(n) < 99.95 else f"{n:.0f}"
        if abs(float(s)) < 1000 or suffix == "T":
            return s + suffix
    return fmt(x)


def _face(m: dict, last: dict | None, n_new: int) -> dict:
    """What a monitor shows, the same on Home's tile and the scene's lamp: its class, value, state and usual."""
    if m["status"] == "draft":
        cls = "draft"
    elif m["status"] == "paused":
        cls = "paused"
    elif m["fails"] and last and not last["ok"]:
        cls = "error"
    else:
        cls = LEVEL_CLASS.get(m["last_level"] or "", "learning" if not m["last_at"] else "normal")
    if m["kind"] == "inbox":
        val = f"{n_new} new" if n_new else "0 new"
        if m["status"] == "on" and cls not in ("error",):
            cls = "inbox"
            m = {**m, "last_state": "inbox" + (f" · read {opq._when(m['last_at']).split(' ', 3)[-1]}" if m["last_at"] else "")}
    else:
        val = value_text(m, m["last_value"]) if m["last_at"] else "–"
    state = m["last_state"] or ("not read yet" if m["status"] != "draft" else "draft · not running yet")
    if cls == "error":
        state = f"couldn't read · {m['fails']} {'try' if m['fails'] == 1 else 'tries'}"
    if m["status"] == "paused":
        state = "paused" + (f" · {m['fails']} failures" if m["fails"] >= FAILS_PAUSE else "")
    usual = ""
    if last and last.get("lo") is not None and m["kind"] == "number":
        usual = (f"usually {fmt(last['lo'])}–{fmt(last['hi'])} now" if not m["days"] else f"usual {fmt(last['lo'])}–{fmt(last['hi'])}")
    elif m["kind"] == "number" and (m["last_state"] or "").startswith("learning"):
        usual = "fixed lines only for now"
    if cls == "error":
        usual = m["last_note"] or ""
    return {"cls": cls, "value": val, "state": state, "usual": usual}


def tile(con, m: dict, ts: float | None = None) -> dict:
    ts = ts or opq.now()
    last = con.execute("SELECT * FROM monitor_readings WHERE monitor_id=? ORDER BY at DESC, id DESC LIMIT 1", (m["id"],)).fetchone()
    last = dict(last) if last else None
    n_new = con.execute("SELECT count(*) FROM monitor_items WHERE monitor_id=? AND status='new'", (m["id"],)).fetchone()[0] \
        if m["kind"] == "inbox" else 0
    f = _face(m, last, n_new)
    return {"id": m["id"], "name": m["name"], "group": m["grp"] or "", "kind": m["kind"], "status": m["status"], "cls": f["cls"],
            "value": f["value"], "raw": m["last_value"], "state": f["state"], "usual": f["usual"], "about": m["about"] or "",
            "rule": rule_words(m) if m["kind"] == "number" else f"new items; tells you {tell_words(m)}",
            "when": when_text(m), "source": source_text(m), "tell": tell_words(m), "back_office": back_office(m), "spark": spark(con, m) if m["kind"] == "number" else [],
            "last_at": m["last_at"], "next_at": m["next_at"] if m["status"] == "on" else None, "note": m["last_note"] or "",
            "red_since": m["red_since"], "quiet": _quiet(m, ts), "unit": m["unit"] or "",
            "why": (last or {}).get("why") if m["red_since"] else None}


def _group_sum(tiles: list[dict]) -> str:
    red = sum(t["cls"] == "red" for t in tiles)
    amber = [t for t in tiles if t["cls"] == "amber"]
    bits = [f"{len(tiles)} monitor{'s' if len(tiles) != 1 else ''}"]
    if red:
        bits.append(f"{red} red")
    for w in ("high", "low"):
        n = sum(t["state"].startswith(w) for t in amber)
        if n:
            bits.append(f"{n} {w}")
    errs = sum(t["cls"] in ("error",) for t in tiles)
    if errs:
        bits.append(f"{errs} not reading")
    drafts = sum(t["cls"] == "draft" for t in tiles)
    if drafts:
        bits.append(f"{drafts} draft{'s' if drafts > 1 else ''}")
    new = sum(int(t["value"].split()[0]) for t in tiles if t["kind"] == "inbox" and t["value"].split()[0].isdigit())
    if any(t["kind"] == "inbox" for t in tiles):
        bits.append(f"{new} new")
    nums = [t for t in tiles if t["kind"] == "number"]
    if len(bits) == 1 or (nums and len(bits) == 2 and any(t["kind"] == "inbox" for t in tiles)):
        if nums and all(t["cls"] in ("normal", "learning") for t in nums):
            bits.append("all normal" if any(t["cls"] == "normal" for t in nums) else "learning")
    return " · ".join(bits)


def home_view(con, ts: float | None = None) -> dict:
    """What the dashboard's Home page shows: the morning line, the red cards, the inbox (flat, and by monitor), the tiles by group."""
    ensure(con)
    ts = ts or opq.now()
    ms = [dict(r) for r in con.execute(SHOWN)]
    tiles = [tile(con, m, ts) for m in ms]
    try:
        mor = json.loads(opq.kv_get(con, "mon_morning") or "null")
    except ValueError:
        mor = None
    red = [t for t in tiles if t["cls"] == "red" and t["status"] == "on"]
    for t in red:
        t["red_text"] = red_card_text(next(m for m in ms if m["id"] == t["id"]), t)
    inbox = items(con)
    for it in inbox:
        it["at_text"] = opq._when(it["at"])
    cfg = opq.config()
    return {"now": ts, "morning": mor, "morning_at": (cfg.get("MONITOR_MORNING") or "09:30"),
            "red": red, "inbox": inbox, "inbox_count": con.execute("SELECT count(*) FROM monitor_items i JOIN monitors m ON m.id=i.monitor_id "
                                                                    "WHERE i.status='new' AND m.status IN ('on','paused','draft') AND m.visible=1").fetchone()[0],
            "inbox_blocks": inbox_blocks(con),  # #225: the same, one block per monitor
            "groups":[{"name": g, "sum": _group_sum(ts_), "tiles": ts_} for g, ts_ in _by_group(tiles)],
            "counts": counts(con), "home_first": (cfg.get("HOME_FIRST") or "phone")}


SHOWN = "SELECT * FROM monitors WHERE status IN ('on','paused','draft') AND visible=1 ORDER BY grp='', grp, id"  # #389: not back office


def _by_group(tiles: list[dict]) -> list[tuple[str, list[dict]]]:
    """Home's groups: in the order their first monitor was made (that order is the operator's), unnamed ones ("Other") last."""
    groups: dict[str, list[dict]] = {}
    for t in tiles:
        groups.setdefault(t["group"] or "Other", []).append(t)
    return sorted(groups.items(), key=lambda g: (g[0] == "Other", min(t["id"] for t in g[1])))


def lamps(con, ts: float | None = None) -> list[dict]:
    """The scene's console (#139): one lamp per monitor Home shows, in Home's order, each with what its tile shows (class,
    value, state, usual; an inbox's new count), the short number under the lamp, and for the hover why it is red and when
    the operator was told. No sparklines, three queries in all: /api/state carries it every 5 seconds."""
    ensure(con)
    ts = ts or opq.now()
    ms = [dict(r) for r in con.execute(SHOWN)]
    if not ms:
        return []
    last = {r["monitor_id"]: dict(r) for r in con.execute(
        "SELECT r.* FROM monitors m JOIN monitor_readings r ON r.id = (SELECT id FROM monitor_readings WHERE monitor_id=m.id "
        "ORDER BY at DESC, id DESC LIMIT 1) WHERE m.status IN ('on','paused','draft') AND m.visible=1")}
    new = dict(con.execute("SELECT monitor_id, count(*) FROM monitor_items WHERE status='new' GROUP BY monitor_id").fetchall())
    out = []
    for m in ms:
        lr, n_new = last.get(m["id"]), new.get(m["id"], 0)
        f = _face(m, lr, n_new)
        if f["cls"] in ("draft", "paused"):
            short = f["cls"]
        elif f["cls"] == "error":
            short = "failed"
        elif m["kind"] == "inbox":
            short = str(n_new)
        elif not m["last_at"] or m["last_value"] is None:
            short = "–"
        elif m.get("unit") == "up":
            short = f["value"]
        else:
            short = short_num(m["last_value"])
        out.append({"id": m["id"], "name": m["name"], "group": m["grp"] or "", "kind": m["kind"], "status": m["status"], **f,
                    "short": short, "new": n_new if m["kind"] == "inbox" else None, "quiet": _quiet(m, ts),
                    "red_since": m["red_since"], "told_at": m["red_told_at"],
                    "why": (lr or {}).get("why") if m["red_since"] else None})
    return [{**t, "group": g} for g, ts_ in _by_group(out) for t in ts_]


def counts(con) -> dict:
    """The header's line: how many monitors, red, high or low, drafts, new items. Cheap: /api/state carries it."""
    ensure(con)
    c = {"on": 0, "red": 0, "amber": 0, "draft": 0, "paused": 0, "new": 0}
    for r in con.execute("SELECT status, last_level, kind FROM monitors WHERE status IN ('on','paused','draft') AND visible=1"):
        if r["status"] == "on":
            c["on"] += 1
            if r["last_level"] in ("red",):
                c["red"] += 1
            elif r["last_level"] in ("high", "low", "red-high", "red-low"):
                c["amber"] += 1
        elif r["status"] == "draft":
            c["draft"] += 1
        else:
            c["paused"] += 1
    c["new"] = con.execute("SELECT count(*) FROM monitor_items i JOIN monitors m ON m.id=i.monitor_id "
                           "WHERE i.status='new' AND m.status='on' AND m.visible=1").fetchone()[0]
    return c


def timed_rows(con) -> list[dict]:
    """The monitors as rows of the Schedules page (opq.timed)."""
    try:
        ensure(con)
        rows = con.execute("SELECT * FROM monitors WHERE status IN ('on','paused','draft') AND visible=1 ORDER BY status, next_at").fetchall()
    except Exception:  # noqa: BLE001 — the Schedules page opens without them
        return []
    return [{"source": "monitor", "id": m["id"], "task": m["task_id"], "what": f"{m['grp'] + ' · ' if m['grp'] else ''}{m['name']}", "kind": "monitor",
             "kind_words": f"monitor ({SOURCE_WORDS[m['source']]}, no model)", "when": when_text(dict(m)), "status": m["status"],
             "tell": m["tell"], "tell_words": TELL_WORDS.get(m["tell"], m["tell"]), "next_at": m["next_at"],
             "last_result": (f"{value_text(dict(m), m['last_value'])} · {m['last_state']}" if m["last_at"] and m["kind"] == "number"
                             else m["last_state"]), "until_kind": "never", "until_at": None} for m in rows]


def snapshot_lines(con) -> list[str]:
    """Varys's snapshot: what is red, what waits for the operator's approve (drafts). Back-office monitors (#389) come last and
    apart: the operator never sees them, so nothing about them is for the operator unless they ask or the monitor's own about says."""
    try:
        ensure(con)
        c = counts(con)
        bo = [dict(r) for r in con.execute("SELECT * FROM monitors WHERE status IN ('on','paused','draft') AND visible=0 ORDER BY id")]
    except Exception:  # noqa: BLE001
        return []
    if not any(c.values()) and not bo:
        return []
    out = []
    if any(c.values()):
        out.append(f"MONITORS: {c['on']} on · {c['red']} red · {c['amber']} high or low · {c['new']} new item(s) · {c['draft']} draft(s) · Home on the dashboard")
    for m in con.execute("SELECT * FROM monitors WHERE status='on' AND last_level='red' AND visible=1 ORDER BY red_since LIMIT 4"):
        out.append(f"  red  #{m['id']} {_gname(dict(m))}: {m['last_state']} since {time.strftime('%H:%M', time.localtime(m['red_since'] or m['last_at']))}")
    for m in con.execute("SELECT * FROM monitors WHERE status='draft' AND visible=1 ORDER BY id LIMIT 4"):
        out.append(f"  draft #{m['id']} {_gname(dict(m))}: waits for the operator's approve (q mon approve {m['id']})")
    if bo:
        out.append(f"BACK-OFFICE MONITORS ({len(bo)}): the operator never sees these (not on Home, no lamp, no for-you line); you read them with q mon show <id>. "
                   "New items and red spells come to you on the heartbeat's act line (#495); say nothing to the operator unless they ask or the monitor's own about says to")
        for m in bo[:8]:
            n = con.execute("SELECT count(*) FROM monitor_items WHERE monitor_id=? AND status='new'", (m["id"],)).fetchone()[0]
            bits = [m["status"]]
            if m["kind"] == "inbox":
                bits.append(f"{n} new item(s)" if n else "nothing new")
            else:
                bits.append("red" if m["last_level"] == "red" else (m["last_state"] or "not read yet"))
            if m["status"] == "paused":
                bits.append(f"failing: q mon resume {m['id']} once fixed")
            out.append(f"  back office #{m['id']} {_gname(m)}: {' · '.join(bits)}")
    return out


def monitor_list(con) -> list[dict]:
    """Settings › Monitors: every monitor still in use, shown or back office (#389), with what to say about it. The one place the operator
    sees a back-office monitor; the dashboard's state carries it under its own key, away from Home's counts."""
    try:
        ensure(con)
        rows = [dict(r) for r in con.execute("SELECT * FROM monitors WHERE status IN ('on','paused','draft') ORDER BY visible DESC, grp, id")]
        new = dict(con.execute("SELECT monitor_id, count(*) FROM monitor_items WHERE status='new' GROUP BY monitor_id").fetchall())
    except Exception:  # noqa: BLE001 — Settings opens without it
        return []
    return [{"id": m["id"], "name": m["name"], "group": m["grp"] or "", "kind": m["kind"], "status": m["status"],
             "back_office": back_office(m), "new": new.get(m["id"], 0) if m["kind"] == "inbox" else None,
             "when": when_text(m), "source": source_text(m), "tell": tell_words(m),
             "state": m["last_state"] or ("draft · not running yet" if m["status"] == "draft" else "not read yet")} for m in rows]


def detail(con, mid, ts: float | None = None) -> dict:
    """One tile opened: the tile, its last readings (newest first) and, for an inbox, its recent items."""
    m = get(con, mid)
    t = tile(con, m, ts)
    rs = [dict(r) for r in con.execute("SELECT id, at, value, ok, level, state, lo, hi, med, note, why, ms, try FROM monitor_readings "
                                       "WHERE monitor_id=? ORDER BY at DESC, id DESC LIMIT 48", (m["id"],))]
    for r in rs:
        r["value_text"] = value_text(m, r["value"]) if r["ok"] else "–"
        r["at_text"] = opq._when(r["at"])
    its = items(con, m["id"], status=None, limit=30) if m["kind"] == "inbox" else []
    for it in its:
        it["at_text"] = opq._when(it["at"])
    return {"tile": t, "readings": rs, "items": its, "query": m["query"], "kind": m["kind"], "group": m["grp"]}
