"""lock_sample — the lock-screen mockup's sample data (#52) as a dashboard state, for the QML test's picture and the
README. Invented, neutral: task numbers only matter here; every title is made up."""
import time

NOW = time.time()


def _t(i, status, size, acct=None, prio=2, fin=None, upd=None):
    return {"id": i, "title": f"Sample task {i}", "status": status, "size": size, "prio": prio, "account": acct,
            "session_account": acct, "finished_at": fin, "updated_at": upd or NOW - 7200}


SAMPLE = {
    "persona": {"name": "Varys"},
    "paused": False,
    "off_hours": {"on": True, "always": True, "start": "00:00", "end": "00:00"},
    "godfather": {"session": {"state": "busy"}},
    "sessions": [{"role": "worker", "claude": True}, {"role": "worker", "claude": True}, {"role": "planner", "claude": True}],
    "accounts": [{"name": "main", "colour": "#4fb6ee", "usage": {"ok": True, "five_hour": 52, "seven_day": 61},
                  "caps": {"five_hour": {"hard": 90}, "seven_day": {"hard": 95}}},
                 {"name": "second", "colour": "#b48cff", "usage": {"ok": True, "five_hour": 34, "seven_day": 78},
                  "caps": {"five_hour": {"hard": 90}, "seven_day": {"hard": 95}}}],
    "machine": {"level": "ok", "load1": 2.1, "cores": 8, "mem_avail_gb": 6.7, "mem_total_gb": 15.3},
    "tasks": [_t(61, "inbox", "S"), _t(62, "inbox", "M"), _t(58, "planning", "M"), _t(60, "planning", "S"),
              _t(54, "plan_ready", "M", upd=NOW - 600), _t(57, "plan_ready", "L"), _t(55, "ready", "S"), _t(56, "ready", "M"),
              _t(59, "ready", "L"), _t(63, "ready", "S"), _t(47, "running", "L", "main"), _t(51, "running", "M", "second"),
              _t(53, "running", "S", "main"), _t(49, "parked", "M"),
              _t(44, "done", "M", fin=NOW - 3000), _t(45, "done", "S", fin=NOW - 2000), _t(46, "done", "M", fin=NOW - 1000)],
    "archive": {"today": 7, "week": 20, "earlier": 8},
    "needs_view": {"rows": [{}, {}]},
}
SINCE = NOW - 72 * 60
