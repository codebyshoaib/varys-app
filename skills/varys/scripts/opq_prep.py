"""opq_prep — preparation (reading, sorting, drafting that only the operator sees) asks nobody, and has a usage limit of its own.

Every model call of the chief of staff goes through ask(). Anthropic reports an account's week in whole percents, too coarse to see
preparation in, so the limit counts what each call says it cost, as API prices (an estimate to compare by, not a bill). PREP_WEEK_USD is
the week's limit, a fifth of it is the most one day may take, and it also stops where the queue starts no new work on that account.
At the limit nothing is called; what was left out is counted, and the next brief says so.

  BULK    COS_READ_MODEL (haiku)    reading, sorting, spotting
  WRITE   COS_WRITE_MODEL (sonnet)  a meeting brief, a reply, a question worth asking
"""
from __future__ import annotations

import json
import subprocess
import time

import opq

BULK, WRITE = "COS_READ_MODEL", "COS_WRITE_MODEL"
WEEK = 7 * 86400
DAY_PART = 5              # one day may take a fifth of the week
TIMEOUT = 180
SCHEMA = """CREATE TABLE IF NOT EXISTS prep_calls (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, model TEXT NOT NULL, usd REAL NOT NULL, tokens INTEGER NOT NULL, ok INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS prep_calls_at ON prep_calls(at);
CREATE TABLE IF NOT EXISTS prep_skipped (day TEXT NOT NULL, kind TEXT NOT NULL, n INTEGER NOT NULL, why TEXT NOT NULL, PRIMARY KEY (day, kind));
"""


class Full(Exception):
    """Preparation is at its limit: nothing was called."""


def ensure(con):
    con.executescript(SCHEMA)


def setting(key: str, cfg: dict | None = None) -> str:
    v = (cfg or opq.config()).get(key)
    return str(opq.OTHER_KEYS[key] if v is None or v == "" else v).strip()


def limit(cfg: dict | None = None) -> float:
    try:
        return max(0.0, float(setting("PREP_WEEK_USD", cfg)))
    except ValueError:
        return float(opq.OTHER_KEYS["PREP_WEEK_USD"])


def spent(con, since: float) -> float:
    return float(con.execute("SELECT COALESCE(sum(usd),0) FROM prep_calls WHERE at>=?", (since,)).fetchone()[0])


def _midnight(ts: float) -> float:
    lt = time.localtime(ts)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def account(cfg: dict) -> str:
    return cfg.get("GODFATHER_ACCOUNT") or opq.accounts()[0]["name"]


def blocked(con, cfg: dict | None = None, usage=None) -> str:
    """Why nothing may be called now, or ''."""
    cfg = cfg or opq.config()
    ts, cap = opq.now(), limit(cfg)
    if spent(con, ts - WEEK) >= cap:
        return "this week's preparation limit is used up"
    if spent(con, _midnight(ts)) >= cap / DAY_PART:
        return "today's share of the preparation limit is used up"
    name = account(cfg)
    u = usage if usage is not None else opq.usage(opq.account_dir(name))
    pol = opq.usage_policy(name, u, cfg)
    return "" if pol["launch"] or pol.get("mode") == "nights" else pol["why"]


def skipped(con, kind: str, n: int, why: str):
    """n things were not read or written because of the limit: the newest count stands for the day."""
    con.execute("INSERT OR REPLACE INTO prep_skipped(day, kind, n, why) VALUES (?,?,?,?)", (time.strftime("%Y-%m-%d", time.localtime(opq.now())), kind, int(n), why))


def _claude(text: str, model: str, cfg: dict) -> dict:
    """One answer: no tools, no settings, no MCP servers, nothing saved."""
    r = subprocess.run([opq.claude_bin(cfg), "-p", "--model", model, "--tools", "", "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
                        "--no-session-persistence", "--output-format", "json"],
                       input=text, capture_output=True, text=True, timeout=TIMEOUT, cwd=str(opq.DATA_DIR), env=opq.claude_env(account(cfg), OPQ_ROLE="schedule"))
    if r.returncode != 0:
        raise OSError(f"claude exit {r.returncode}")
    d = json.loads(r.stdout)
    d = next((x for x in reversed(d) if x.get("type") == "result"), {}) if isinstance(d, list) else d
    if d.get("is_error") or "result" not in d:
        raise OSError("no answer")
    return d


def ask(con, kind: str, text: str, which: str = BULK, run=None) -> str:
    """The model's answer, counted. Full at the limit; OSError when the call failed."""
    cfg = opq.config()
    why = blocked(con, cfg, {"ok": True, "five_hour": 0, "seven_day": 0} if run else None)
    if why:
        raise Full(why)
    model = setting(which, cfg)
    usd, tokens, ok = 0.0, 0, 0
    try:
        d = run(text, model) if run else _claude(text, model, cfg)
        d = d if isinstance(d, dict) else {"result": d}
        u = d.get("usage") or {}
        usd = float(d.get("total_cost_usd") or 0)
        tokens = sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        ok = 1
        return str(d["result"])
    except (ValueError, KeyError, subprocess.SubprocessError) as e:
        raise OSError(f"{type(e).__name__}") from None
    finally:
        con.execute("INSERT INTO prep_calls(at, kind, model, usd, tokens, ok) VALUES (?,?,?,?,?,?)", (opq.now(), kind, model, usd, tokens, ok))


def tidy(con):
    con.execute("DELETE FROM prep_calls WHERE at<?", (opq.now() - 60 * 86400,))
    con.execute("DELETE FROM prep_skipped WHERE day<?", (time.strftime("%Y-%m-%d", time.localtime(opq.now() - 30 * 86400)),))


def view(con) -> dict:
    """{week, limit, pct, today, day_limit, kinds: [{kind, usd, calls}], blocked}"""
    ts, cap = opq.now(), limit()
    week = spent(con, ts - WEEK)
    return {"week": round(week, 4), "limit": cap, "pct": round(100 * week / cap) if cap else 100, "today": round(spent(con, _midnight(ts)), 4), "day_limit": round(cap / DAY_PART, 2),
            "kinds": [{"kind": r["kind"], "usd": round(r["u"], 4), "calls": r["n"]} for r in
                      con.execute("SELECT kind, sum(usd) AS u, count(*) AS n FROM prep_calls WHERE at>=? GROUP BY kind ORDER BY u DESC", (ts - WEEK,))]}


def not_read(con, since: float) -> str:
    """What the limit left out since then, in one line for a brief, or ''."""
    day = time.strftime("%Y-%m-%d", time.localtime(since))
    rows = con.execute("SELECT kind, n, why FROM prep_skipped WHERE day>=? AND n>0 ORDER BY day DESC", (day,)).fetchall()
    if not rows:
        return ""
    got: dict = {}
    for r in rows:
        got.setdefault(r["kind"], r["n"])
    return "Left out: " + ", ".join(f"{n} {k}" for k, n in got.items()) + f" ({rows[0]['why']})"
