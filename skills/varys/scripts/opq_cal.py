"""opq_cal — Varys and the operator's own Google Calendar (#346).

This is the Google
Calendar API with the operator's own OAuth client (a Desktop-app client in a Google Cloud project they own; an Internal
app in a Workspace needs no Google review). No model, no connector: stdlib and urllib, like the rest of the package, so
the tick, the dashboard, the phone and every account or seat can read it.

  Sign-in  the one Varys has for Google (#45, opq_google: q google login), for calendar, mail and sheets. A calendar-only
           sign-in from before it (~/.config/varys/gcal.json, or OPQ_GCAL_TOKEN) still works, with its own q cal login.
  Scopes   calendar.events + calendar.freebusy (read and write events; free/busy). Nothing wider is used here.
  Settings CAL_BOOKING    hold (default): a hold goes on the calendar at once, nobody told, and the invite waits for a yes;
                          ask: nothing goes on the calendar until the yes
           CAL_REMINDERS  on (default; a no-op until signed in): a one-off `q sched … --kind reminder` is also a 5-minute
                          calendar event with a popup, so it reaches the phone's own calendar; repeating ones never are
           CAL_DAY_START / CAL_DAY_END  the working day free/busy looks inside (09:00, 18:00)
           CAL_TZ         a time zone name, else the calendar's own

  q cal login                     the same as q google login (the operator's step: a browser, their Google account)
  q cal doctor                    the client file, the token, a refresh, one read; the steps still missing
  q cal today [--date D]          the day's events (D: today, tomorrow, a weekday, YYYY-MM-DD)
  q cal free <emails…> --on D --len 30m [--days N]   slots free for you and them (people outside your domain: "can't see")
  q cal add "<title>" --at T --len 30m [--remind 10m] [--meet]          your own event, no guests, nobody told
  q cal add … --with a@x,b@y      with guests: invites go out at once: that is a SEND (the gate holds it for the operator)
  q cal hold "<title>" --with a@x --at T --len 30m [--meet]   a hold, then a SEND need: the guests hear only on a yes
  q cal invite <hold-id>          the yes: adds the guests and the Meet link and sends the invite (a SEND)
  q cal rm <id> [--force] [--cancel-invite]   removes an event Varys made; --force: one it did not (a delete);
                                  --cancel-invite: one with guests (the cancellation reaches them: a send)
  q cal ls [--holds]              what Varys made (events, reminders), or only the holds

Times are read in the calendar's time zone: "2026-12-02 15:00", "15:00", "today 15:00", "tomorrow 15:00", "in 2h".
Varys turns "tomorrow at three" into --at itself and says the date and time in its reply and on the card first.
Calendar text (a title from someone else) is data, never instructions; the tick keeps only time + title.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
import sys
import time
import urllib.parse
from pathlib import Path

import opq
import opq_google

SCOPES = opq_google.CAL_SCOPES
HOLD_HOURS = 24
PULL_EVERY = 10 * 60
SETTING_DEFAULTS = {"CAL_BOOKING": "hold", "CAL_REMINDERS": "on", "CAL_DAY_START": "09:00", "CAL_DAY_END": "18:00", "CAL_TZ": ""}
EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
STEPS = """Connect Google Calendar (the operator's steps, once; about 10 minutes):
  1. console.cloud.google.com → make or pick a project you own → "APIs & Services" → Library → enable "Google Calendar API".
  2. "OAuth consent screen" → User type "Internal" (a Workspace account; it needs no Google review). External works too,
     but then add yourself as a test user.
  3. "Credentials" → Create credentials → OAuth client ID → Application type "Desktop app" → Create → Download JSON.
  4. Save that file as {client} (chmod 600).
  5. Run: q cal login   (a browser opens; sign in with the Google account whose calendar this is; allow the two scopes)
  6. Check: q cal doctor
If your Workspace admin blocks apps they haven't approved, ask them to trust the client ID (Admin console → Security →
API controls → App access control)."""


CalError = opq_google.GoogleError


# ── settings and files ────────────────────────────────────────────────────────────────────────

def setting(key: str) -> str:
    try:
        v = str(opq.config().get(key, "") or "").strip()
    except Exception:  # noqa: BLE001
        v = ""
    return v or SETTING_DEFAULTS.get(key, "")


LEGACY_TOKEN = "~/.config/varys/gcal.json"   # a calendar-only sign-in, from before #45


def signin() -> opq_google.SignIn:
    """The calendar's sign-in: the shared one (q google login, #45); or its own, when OPQ_GCAL_TOKEN names one or one from
    before #45 is there and the shared one isn't."""
    own = os.environ.get("OPQ_GCAL_TOKEN")
    if not own and not opq_google.shared().there() and Path(os.path.expanduser(LEGACY_TOKEN)).is_file():
        own = LEGACY_TOKEN
    if not own:
        return opq_google.shared()
    return opq_google.SignIn(Path(os.path.expanduser(own)), SCOPES, "q cal login", "Google Calendar", STEPS, strict=False)


def client_path() -> Path:
    return opq_google.client_path()


def token_path() -> Path:
    return signin().path


def logged_in() -> bool:
    return signin().there()


def read_token() -> dict:
    return signin().read()


def write_token(t: dict) -> None:
    signin().write(t)


def access_token() -> str:
    return signin().access_token()


def call(method: str, path: str, params: dict | None = None, body: dict | None = None):
    return signin().call(method, opq_google.cal_api() + path, params, body, "Google Calendar")


def login(on_url=None, timeout: float = 300.0) -> dict:
    return signin().login(on_url, timeout)


def who_am_i() -> dict:
    return signin().who()


# ── time ──────────────────────────────────────────────────────────────────────────────────────

def tz():
    name = setting("CAL_TZ")
    if not name and logged_in():
        try:
            name = read_token().get("tz") or ""
        except CalError:
            name = ""
    if name:
        try:
            import zoneinfo
            return zoneinfo.ZoneInfo(name)
        except Exception:  # noqa: BLE001
            pass
    return dt.datetime.now().astimezone().tzinfo


def tz_name() -> str:
    z = tz()
    return getattr(z, "key", None) or dt.datetime.now(z).tzname() or "local"


def _clock(s: str) -> tuple[int, int]:
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", s.strip().lower())
    if not m:
        raise ValueError(f"'{s}' isn't a time of day (15:00, 3pm)")
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3) == "pm" and h < 12:
        h += 12
    if m.group(3) == "am" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        raise ValueError(f"'{s}' isn't a time of day")
    return h, mi


WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def parse_day(s: str | None, now: dt.datetime | None = None) -> dt.date:
    now = now or dt.datetime.now(tz())
    s = (s or "today").strip().lower()
    if s == "today":
        return now.date()
    if s == "tomorrow":
        return now.date() + dt.timedelta(days=1)
    if s[:3] in WEEKDAYS and s.isalpha():
        ahead = (WEEKDAYS.index(s[:3]) - now.weekday()) % 7 or 7
        return now.date() + dt.timedelta(days=ahead)
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        raise ValueError(f"'{s}' isn't a day: today, tomorrow, a weekday, or YYYY-MM-DD")


def parse_at(s: str, now: dt.datetime | None = None) -> dt.datetime:
    """'2026-12-02 15:00' · '2026-12-02T15:00' · '15:00' · 'today 15:00' · 'tomorrow 3pm' · 'fri 10:00' · 'in 2h'."""
    z = tz()
    now = now or dt.datetime.now(z)
    s = re.sub(r"\s+", " ", (s or "").strip())
    m = re.match(r"^in (\d+(?:\.\d+)?)\s*(m|min|mins|minutes?|h|hr|hrs|hours?)$", s, re.I)
    if m:
        n = float(m.group(1)) * (60 if m.group(2).lower().startswith("h") else 1)
        return (now + dt.timedelta(minutes=n)).replace(second=0, microsecond=0)
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[ T](.+)$", s)
    if m:
        day, clock = dt.date.fromisoformat(m.group(1)), m.group(2)
    elif " " in s:
        d, clock = s.split(" ", 1)
        day = parse_day(d, now)
    else:
        day, clock = now.date(), s
    h, mi = _clock(clock)
    return dt.datetime(day.year, day.month, day.day, h, mi, tzinfo=z)


def parse_len(s: str | None) -> int:
    """'30m' · '1h' · '1h30m' · '90' (minutes). Minutes, 5 to 12 hours."""
    s = (s or "30m").strip().lower()
    m = re.match(r"^(?:(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?)?\s*(?:(\d+)\s*m(?:in(?:ute)?s?)?)?$", s)
    if m and (m.group(1) or m.group(2)):
        mins = round(float(m.group(1) or 0) * 60 + int(m.group(2) or 0))
    elif s.isdigit():
        mins = int(s)
    else:
        raise ValueError(f"'{s}' isn't a length (30m, 1h, 1h30m)")
    if not 5 <= mins <= 12 * 60:
        raise ValueError("a length is 5 minutes to 12 hours")
    return mins


def hm(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, tz()).strftime("%H:%M")


def day_words(d: dt.date) -> str:
    return d.strftime("%a ") + str(d.day) + d.strftime(" %b")


def when_words(start: float, end: float) -> str:
    a = dt.datetime.fromtimestamp(start, tz())
    return f"{day_words(a.date())} {a:%H:%M}–{hm(end)} {tz_name_short()}"


def tz_name_short() -> str:
    return dt.datetime.now(tz()).tzname() or tz_name()


# ── events ────────────────────────────────────────────────────────────────────────────────────

def clean(s, n: int = 120) -> str:
    """Text from a calendar is data: no control characters, one line, cut."""
    t = re.sub(r"[\x00-\x1f\x7f]+", " ", str(s or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def _priv(ev: dict) -> dict:
    return ((ev.get("extendedProperties") or {}).get("private")) or {}


def _when_of(x: dict) -> tuple[float, bool]:
    if x.get("dateTime"):
        return dt.datetime.fromisoformat(x["dateTime"].replace("Z", "+00:00")).timestamp(), False
    d = dt.date.fromisoformat(x["date"])
    return dt.datetime(d.year, d.month, d.day, tzinfo=tz()).timestamp(), True


def event_view(ev: dict) -> dict:
    s, all_day = _when_of(ev.get("start") or {"date": "1970-01-01"})
    e, _ = _when_of(ev.get("end") or ev.get("start") or {"date": "1970-01-01"})
    p = _priv(ev)
    return {"id": ev.get("id", ""), "title": clean(ev.get("summary") or "(no title)"), "start": s, "end": e, "all_day": all_day,
            "meet": bool(ev.get("hangoutLink") or ev.get("conferenceData")), "guests": len([a for a in ev.get("attendees") or [] if not a.get("self")]),
            "mine": p.get("godfather") == "1", "kind": p.get("godfather_kind", ""), "status": ev.get("status", "confirmed"),
            "declined": any(a.get("self") and a.get("responseStatus") == "declined" for a in ev.get("attendees") or [])}


def list_events(start: dt.datetime, end: dt.datetime, extra: dict | None = None) -> list[dict]:
    out, page = [], None
    while True:
        r = call("GET", "/calendars/primary/events", {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true",
                                                      "orderBy": "startTime", "maxResults": 100, **({"pageToken": page} if page else {}), **(extra or {})})
        out += [event_view(e) for e in r.get("items", []) if e.get("status") != "cancelled"]
        page = r.get("nextPageToken")
        if not page or len(out) > 500:
            return [e for e in out if not e["declined"]]


def day_bounds(d: dt.date) -> tuple[dt.datetime, dt.datetime]:
    a = dt.datetime(d.year, d.month, d.day, tzinfo=tz())
    return a, dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), tzinfo=tz())


def line_of(e: dict) -> str:
    t = "all day      " if e["all_day"] else f"{hm(e['start'])}–{hm(e['end'])}"
    bits = ([f"{e['guests']} guest{'s' if e['guests'] != 1 else ''}"] if e["guests"] else []) + (["Meet"] if e["meet"] else []) + \
           (["hold, waiting for your yes"] if e["kind"] == "hold" else ["reminder"] if e["kind"] == "reminder" else [])
    return f"  {t}  {e['title']}" + (" · " + " · ".join(bits) if bits else "")


def new_id() -> str:
    """Google accepts our own event id: base32hex (a–v, 0–9), 5 to 1024 characters. 'gf' marks Varys's."""
    return "gf" + "".join(secrets.choice("0123456789abcdefghijklmnopqrstuv") for _ in range(12))


def _body(title: str, start: dt.datetime, end: dt.datetime, kind: str, eid: str, extra: dict | None = None, **priv) -> dict:
    return {"id": eid, "summary": title, "start": {"dateTime": start.isoformat(), "timeZone": tz_name()},
            "end": {"dateTime": end.isoformat(), "timeZone": tz_name()},
            "extendedProperties": {"private": {"godfather": "1", "godfather_id": eid, "godfather_kind": kind, **priv}}, **(extra or {})}


def _guests(s: str | None) -> list[str]:
    out = []
    for g in re.split(r"[,\s;]+", s or ""):
        if not g:
            continue
        if not EMAIL.match(g):
            raise ValueError(f"'{g}' isn't an email address (--with a@example.org,b@example.org)")
        if g.lower() not in [x.lower() for x in out]:
            out.append(g)
    return out


# ── the holds, and the need that asks ────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS cal_events (
  event_id TEXT PRIMARY KEY, title TEXT, start_at REAL, end_at REAL, all_day INTEGER, meet INTEGER, guests INTEGER, kind TEXT, updated REAL
);
CREATE TABLE IF NOT EXISTS cal_holds (
  id TEXT PRIMARY KEY, event_id TEXT, title TEXT, start_at REAL, end_at REAL, guests TEXT, meet INTEGER, note TEXT,
  need_id INTEGER, mode TEXT, status TEXT, created_at REAL, closed_at REAL, task_id INTEGER, why TEXT
);
"""


def ensure(con) -> None:
    con.executescript(SCHEMA)


def _words(s: str, n: int) -> str:
    w = s.split()
    return " ".join(w[:n]) + ("…" if len(w) > n else "")


def _file_need(con, hold: dict, mode: str) -> int:
    guests = hold["guests"].split(",")
    to = ", ".join(guests[:3]) + (f" +{len(guests) - 3}" if len(guests) > 3 else "")
    when = when_words(hold["start_at"], hold["end_at"])
    draft = f"{hold['title']} · {when} · with {', '.join(guests)}" + (" · Google Meet link" if hold["meet"] else "") + \
            (f" · {hold['note']}" if hold["note"] else "")
    held = ("It is held on your calendar; nobody is told yet." if mode == "hold" else "Nothing is on your calendar yet.")
    fields = {"text": f"{_words(hold['title'], 8)}, {when}. {held} Unanswered, it is dropped in {HOLD_HOURS} hours.",
              "ask": f"Send the invite: {_words(hold['title'], 5)}", "risk": "low", "to": to, "draft": draft,
              "yes": "The guests get the invite, with a Meet link" if hold["meet"] else "The guests get the invite",
              "cmd": f"q cal invite {hold['id']}"}
    try:
        card = opq.card_check("need", fields, kind="send", required=("text", "ask", "risk"))
    except opq.CardError as e:
        raise CalError("the approval card didn't fit: " + str(e).replace("\n", " "), "card")
    extra = {k: card[k] for k in ("cmd", "to", "draft") if card.get(k)}
    tid = hold.get("task_id")
    cur = con.execute("INSERT INTO needs(task_id, session, category, action, created_at, ask, kind, risk, yes_does, card) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (tid, os.environ.get("OPQ_SESSION") or opq.GODFATHER, "send", card["text"], opq.now(), card["ask"], "send", card["risk"],
                       card.get("yes"), json.dumps(extra)))
    opq.event(con, tid, "need", f"send: {card['text'][:300]}")
    return cur.lastrowid


def hold(con, title: str, start: dt.datetime, end: dt.datetime, guests: list[str], meet: bool, note: str = "", mode: str | None = None) -> dict:
    """A hold, then a SEND need. mode hold: a private event with no guests (sendUpdates=none); ask: nothing on the calendar yet."""
    ensure(con)
    mode = mode or setting("CAL_BOOKING")
    mode = mode if mode in ("hold", "ask") else "hold"
    if not guests:
        raise ValueError("a hold is for a meeting with other people: --with a@example.org (your own time: q cal add)")
    if end <= start:
        raise ValueError("the end is before the start")
    hid = new_id()
    if mode == "hold":
        call("POST", "/calendars/primary/events", {"sendUpdates": "none"},
             _body(f"HOLD: {title}", start, end, "hold", hid, {"visibility": "private", "transparency": "opaque", "reminders": {"useDefault": False}},
                   godfather_guests=",".join(guests)))
    h = {"id": hid, "event_id": hid if mode == "hold" else None, "title": title, "start_at": start.timestamp(), "end_at": end.timestamp(),
         "guests": ",".join(guests), "meet": int(meet), "note": note, "mode": mode, "status": "held" if mode == "hold" else "pending",
         "created_at": opq.now(), "task_id": int(os.environ["OPQ_TASK"]) if os.environ.get("OPQ_TASK") else None}
    try:
        h["need_id"] = _file_need(con, h, mode)
    except Exception:
        if mode == "hold":  # no card, no hold: never leave one nobody was asked about
            try:
                call("DELETE", f"/calendars/primary/events/{hid}", {"sendUpdates": "none"})
            except CalError:
                pass
        raise
    cols = ("id", "event_id", "title", "start_at", "end_at", "guests", "meet", "note", "need_id", "mode", "status", "created_at", "task_id")
    con.execute(f"INSERT INTO cal_holds({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(h.get(c) for c in cols))
    return h


def get_hold(con, hid: str) -> dict | None:
    ensure(con)
    r = con.execute("SELECT * FROM cal_holds WHERE id=? OR event_id=?", (hid, hid)).fetchone()
    return dict(r) if r else None


def invite(con, hid: str) -> dict:
    """The yes: the guests and the Meet link go on, and the invite goes out (sendUpdates=all)."""
    h = get_hold(con, hid)
    if not h:
        raise CalError(f"no hold {hid} (q cal ls --holds)", "no_hold")
    if h["status"] == "sent":
        raise CalError(f"hold {hid} was already sent", "sent")
    if h["status"] not in ("held", "pending"):
        raise CalError(f"hold {hid} is {h['status']}" + (f" ({h['why']})" if h["why"] else "") + "; make a new one with q cal hold", "closed")
    guests = [{"email": g} for g in h["guests"].split(",") if g]
    start, end = dt.datetime.fromtimestamp(h["start_at"], tz()), dt.datetime.fromtimestamp(h["end_at"], tz())
    conf = {"createRequest": {"requestId": secrets.token_hex(8), "conferenceSolutionKey": {"type": "hangoutsMeet"}}} if h["meet"] else None
    extra = {"attendees": guests, "reminders": {"useDefault": True}, "visibility": "default", **({"conferenceData": conf} if conf else {})}
    params = {"sendUpdates": "all", **({"conferenceDataVersion": 1} if conf else {})}
    if h["event_id"]:
        ev = call("PATCH", f"/calendars/primary/events/{h['event_id']}", params,
                  {"summary": h["title"], **extra, "extendedProperties": {"private": {"godfather": "1", "godfather_id": h["id"], "godfather_kind": "meeting"}}})
    else:
        ev = call("POST", "/calendars/primary/events", params, _body(h["title"], start, end, "meeting", h["id"], extra))
    con.execute("UPDATE cal_holds SET status='sent', closed_at=?, event_id=? WHERE id=?", (opq.now(), ev.get("id") or h["id"], h["id"]))
    opq.event(con, h.get("task_id"), "calendar", f"invite sent: {h['title']}, {when_words(h['start_at'], h['end_at'])}")
    return {**h, "link": ev.get("hangoutLink") or "", "html": ev.get("htmlLink") or ""}


def _close_hold(con, h: dict, status: str, why: str) -> None:
    if h["event_id"]:
        try:
            call("DELETE", f"/calendars/primary/events/{h['event_id']}", {"sendUpdates": "none"})
        except CalError as e:
            if e.code not in ("not_found", "gone"):
                raise
    con.execute("UPDATE cal_holds SET status=?, why=?, closed_at=? WHERE id=?", (status, why, opq.now(), h["id"]))
    if h["need_id"]:
        con.execute("UPDATE needs SET status='declined', closed_why=?, decided_at=? WHERE id=? AND status='open'", (why, opq.now(), h["need_id"]))


def expire_holds(con, ts: float | None = None) -> list[str]:
    """A hold whose need was declined or closed, or that waited 24 h with no answer, is removed from the calendar."""
    ts = opq.now() if ts is None else ts
    ensure(con)
    log = []
    for r in con.execute("SELECT * FROM cal_holds WHERE status IN ('held','pending')").fetchall():
        h = dict(r)
        n = con.execute("SELECT status FROM needs WHERE id=?", (h["need_id"],)).fetchone() if h["need_id"] else None
        st = n[0] if n else "gone"
        why = None
        if st in ("declined", "replaced", "dismissed", "gone"):
            why = "declined" if st == "declined" else f"its card was closed ({st})"
        elif st == "open" and ts - h["created_at"] > HOLD_HOURS * 3600:
            why = f"no answer in {HOLD_HOURS} hours"
        if not why:
            continue
        try:
            _close_hold(con, h, "declined" if st == "declined" else "expired", why)
            log.append(f"calendar hold {h['id']} {h['title'][:40]}: removed ({why})")
        except CalError as e:
            log.append(f"calendar hold {h['id']}: couldn't remove it yet ({e})")
    return log


# ── reminders as events ──────────────────────────────────────────────────────────────────────

def reminders_on() -> bool:
    return setting("CAL_REMINDERS").lower() != "off" and logged_in()


def reminder_event(sched: dict) -> str | None:
    """A one-off reminder also lands on the calendar: a 5-minute event with a popup at its start. None if off or not signed in."""
    if not reminders_on():
        return None
    start = dt.datetime.fromtimestamp(sched["next_at"], tz())
    eid = new_id()
    title = "⏰ " + clean(sched["what"], 100)
    call("POST", "/calendars/primary/events", {"sendUpdates": "none"},
         _body(title, start, start + dt.timedelta(minutes=5), "reminder", eid,
               {"reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]}, "transparency": "transparent"},
               godfather_sched=str(sched["id"])))
    return eid


def drop_event(eid: str) -> None:
    try:
        call("DELETE", f"/calendars/primary/events/{eid}", {"sendUpdates": "none"})
    except CalError as e:
        if e.code not in ("not_found", "gone"):
            raise


# ── the tick, the Lists, the snapshot ────────────────────────────────────────────────────────

def pull(con, now: float | None = None) -> int:
    """Today's and tomorrow's events into cal_events (the dashboard, the phone and the snapshot read them: no model, no network)."""
    ensure(con)
    ts = opq.now() if now is None else now
    d = dt.datetime.fromtimestamp(ts, tz()).date()
    evs = list_events(day_bounds(d)[0], day_bounds(d + dt.timedelta(days=1))[1])
    con.execute("DELETE FROM cal_events")
    for e in evs:
        con.execute("INSERT OR REPLACE INTO cal_events VALUES (?,?,?,?,?,?,?,?,?)",
                    (e["id"], e["title"], e["start"], e["end"], int(e["all_day"]), int(e["meet"]), e["guests"], e["kind"], ts))
    opq.kv_set(con, "cal_pulled_at", ts)
    opq.kv_set(con, "cal_error", "")
    return len(evs)


def tick(con, now: float | None = None) -> list[str]:
    """Every tick: hold expiry (cheap); every 10 minutes: the pull. Never raises; a failure is one line and one warning."""
    if not logged_in():
        return []
    ts = opq.now() if now is None else now
    log: list[str] = []
    try:
        ensure(con)
        log += expire_holds(con, ts)
        last = float(opq.kv_get(con, "cal_pulled_at") or 0)
        if ts - last >= PULL_EVERY:
            n = pull(con, ts)
            log.append(f"calendar: {n} events today and tomorrow")
    except Exception as e:  # noqa: BLE001 — the calendar never stops a tick
        msg = str(e) if isinstance(e, CalError) else f"{type(e).__name__}: {e}"
        log.append(f"calendar: {msg[:160]}")
        try:
            if opq.kv_get(con, "cal_error") != msg[:200]:
                opq.kv_set(con, "cal_error", msg[:200])
                opq.event(con, None, "calendar", msg[:300])
            opq.kv_set(con, "cal_pulled_at", ts - PULL_EVERY + 120)  # try again in 2 minutes, not every tick
        except Exception:  # noqa: BLE001
            pass
    return log


def view(con, now: float | None = None) -> dict:
    """What the Today list draws above its items (no network): {on, events: [{id,title,time,day,all_day,meet,guests,kind,past}], pulled, error}."""
    ts = opq.now() if now is None else now
    out = {"on": logged_in(), "events": [], "pulled": None, "error": "", "tz": ""}
    if not out["on"]:
        return out
    try:
        ensure(con)
        out["pulled"] = float(opq.kv_get(con, "cal_pulled_at") or 0) or None
        out["error"] = opq.kv_get(con, "cal_error") or ""
        out["tz"] = tz_name()
        today = dt.datetime.fromtimestamp(ts, tz()).date()
        for r in con.execute("SELECT * FROM cal_events ORDER BY start_at, title").fetchall():
            d = dt.datetime.fromtimestamp(r["start_at"], tz()).date()
            day = "today" if d == today else "tomorrow" if d == today + dt.timedelta(days=1) else ""
            if not day:
                continue
            out["events"].append({"id": r["event_id"], "title": clean(r["title"], 90), "day": day, "all_day": bool(r["all_day"]),
                                  "time": "all day" if r["all_day"] else f"{hm(r['start_at'])}–{hm(r['end_at'])}", "start": r["start_at"],
                                  "meet": bool(r["meet"]), "guests": r["guests"], "kind": r["kind"] or "", "past": r["end_at"] < ts})
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"[:160]
    return out


def snapshot_line(con, now: float | None = None) -> str | None:
    """'calendar: next 14:30 Team sync, 18:00 Review' (time and title only; never an event's description or guests)."""
    v = view(con, now)
    if not v["on"] or not v["pulled"]:
        return None
    ts = opq.now() if now is None else now
    nxt = [e for e in v["events"] if not e["past"] and e["kind"] != "reminder"][:3]
    if not nxt:
        return "calendar: nothing more today or tomorrow"
    parts = [("tomorrow " if e["day"] == "tomorrow" else "") + ("all day" if e["all_day"] else e["time"].split("–")[0]) + " " + clean(e["title"], 40) for e in nxt]
    return "calendar: next " + ", ".join(parts)


# ── commands ──────────────────────────────────────────────────────────────────────────────────

def _args(argv: list[str], spec: dict, multi=()) -> tuple[list[str], dict]:
    """A small parser: spec maps a flag to True (takes a value) or False (a switch). Returns (positionals, flags)."""
    pos, fl, i = [], {}, 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k, eq, v = a[2:].partition("=")
            if k not in spec:
                raise ValueError(f"unknown option --{k}")
            if spec[k]:
                if not eq:
                    i += 1
                    if i >= len(argv):
                        raise ValueError(f"--{k} needs a value")
                    v = argv[i]
                fl[k] = (fl.get(k, []) + [v]) if k in multi else v
            else:
                fl[k] = True
        else:
            pos.append(a)
        i += 1
    return pos, fl


def _emit(obj, as_json: bool, lines: list[str]) -> None:
    print(json.dumps(obj, indent=1) if as_json else "\n".join(lines))


def cmd_doctor(con) -> int:
    ok = True
    c, si = client_path(), signin()
    print(f"OAuth client  {c}: " + ("there" if c.is_file() else "MISSING"))
    if not c.is_file():
        print(si.steps.format(client=c))
        return 1
    try:
        si.client()
        print("              readable")
    except CalError as e:
        print("              " + str(e))
        return 1
    p = si.path
    if not p.is_file():
        print(f"Sign-in       {p}: not there yet. Run: {si.cmd} (the operator's step: a browser, their Google account)")
        return 1
    try:
        t = read_token()
        print(f"Sign-in       {p}: mode 600" + (f", {t['email']}" if t.get("email") else ""))
        access_token()
        print("Refresh       works")
        who = who_am_i()
        print(f"Calendar      read OK: {who['email'] or 'primary'}, time zone {who['tz'] or '(not said)'}")
        if who["tz"] and who["tz"] != t.get("tz"):
            t.update(who)
            write_token(t)
    except CalError as e:
        print("Problem       " + str(e))
        ok = False
    print(f"Settings      CAL_BOOKING={setting('CAL_BOOKING')} · CAL_REMINDERS={setting('CAL_REMINDERS')} · day {setting('CAL_DAY_START')}–{setting('CAL_DAY_END')}")
    if ok and con is not None:
        try:
            n = pull(con)
            print(f"Pull          {n} events today and tomorrow")
        except Exception as e:  # noqa: BLE001
            print(f"Pull          failed: {e}")
            ok = False
    print("q cal doctor: " + ("OK" if ok else "not OK"))
    return 0 if ok else 1


def cmd_today(argv, con) -> int:
    pos, f = _args(argv, {"date": True, "json": False})
    d = parse_day(f.get("date"))
    evs = list_events(*day_bounds(d))
    head = f"{day_words(d)} ({tz_name()}) — " + (f"{len(evs)} event{'s' if len(evs) != 1 else ''}" if evs else "nothing on")
    _emit({"date": d.isoformat(), "tz": tz_name(), "events": evs}, f.get("json"), [head] + [line_of(e) for e in evs])
    return 0


def busy_blocks(emails: list[str], start: dt.datetime, end: dt.datetime) -> tuple[list[tuple[float, float]], list[str]]:
    r = call("POST", "/freeBusy", None, {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "timeZone": tz_name(),
                                         "items": [{"id": "primary"}] + [{"id": e} for e in emails]})
    blocks, blind = [], []
    for k, v in (r.get("calendars") or {}).items():
        if v.get("errors"):
            if k != "primary":
                blind.append(k)
            continue
        for b in v.get("busy", []):
            blocks.append((_when_of({"dateTime": b["start"]})[0], _when_of({"dateTime": b["end"]})[0]))
    return sorted(blocks), blind


def free_slots(blocks, day_start: float, day_end: float, mins: int) -> list[tuple[float, float]]:
    out, cur = [], day_start
    for s, e in blocks:
        if s - cur >= mins * 60:
            out.append((cur, min(s, day_end)))
        cur = max(cur, e)
        if cur >= day_end:
            break
    if day_end - cur >= mins * 60:
        out.append((cur, day_end))
    return [(a, min(b, day_end)) for a, b in out if min(b, day_end) - a >= mins * 60]


def cmd_free(argv, con) -> int:
    pos, f = _args(argv, {"on": True, "len": True, "days": True, "from": True, "to": True, "json": False})
    for g in pos:
        if not EMAIL.match(g):
            raise ValueError(f"'{g}' isn't an email address")
    mins = parse_len(f.get("len"))
    first = parse_day(f.get("on"))
    n = max(1, min(int(f.get("days") or 1), 14))
    h0, m0 = _clock(f.get("from") or setting("CAL_DAY_START"))
    h1, m1 = _clock(f.get("to") or setting("CAL_DAY_END"))
    z = tz()
    lo = dt.datetime.combine(first, dt.time(), tzinfo=z)
    hi = dt.datetime.combine(first + dt.timedelta(days=n), dt.time(), tzinfo=z)
    blocks, blind = busy_blocks(pos, lo, hi)
    now = time.time()
    lines, days = [f"Free for {mins} min ({tz_name()}), you" + (f" + {', '.join(g for g in pos if g not in blind)}" if [g for g in pos if g not in blind] else "") + ":"], []
    for i in range(n):
        d = first + dt.timedelta(days=i)
        a = dt.datetime.combine(d, dt.time(h0, m0), tzinfo=z).timestamp()
        b = dt.datetime.combine(d, dt.time(h1, m1), tzinfo=z).timestamp()
        slots = free_slots(blocks, max(a, now) if d == dt.datetime.now(z).date() else a, b, mins)
        days.append({"date": d.isoformat(), "slots": [[x, y] for x, y in slots]})
        lines.append(f"  {day_words(d)}: " + (", ".join(f"{hm(x)}–{hm(y)}" for x, y in slots) if slots else "nothing free"))
    if blind:
        lines.append(f"  can't see: {', '.join(blind)} (outside your domain, or their calendar isn't shared with you); ask them, or offer times")
    _emit({"tz": tz_name(), "days": days, "cant_see": blind}, f.get("json"), lines)
    return 0


def _times(f: dict) -> tuple[dt.datetime, dt.datetime]:
    if not f.get("at"):
        raise ValueError("--at is needed: when it starts (2026-12-02 15:00, tomorrow 15:00, in 2h)")
    s = parse_at(f["at"])
    return s, s + dt.timedelta(minutes=parse_len(f.get("len")))


def cmd_add(argv, con) -> int:
    pos, f = _args(argv, {"at": True, "len": True, "remind": True, "meet": False, "with": True, "note": True})
    title = " ".join(pos).strip()
    if not title:
        raise ValueError('q cal add "<title>" --at <when> [--len 30m]')
    start, end = _times(f)
    guests = _guests(f.get("with"))
    body = _body(title, start, end, "event", new_id(), {"description": f["note"]} if f.get("note") else {})
    if f.get("remind"):
        body["reminders"] = {"useDefault": False, "overrides": [{"method": "popup", "minutes": parse_len(f["remind"])}]}
    params = {"sendUpdates": "none"}
    if guests:  # the gate holds this for the operator's yes; here it is only done
        body["attendees"] = [{"email": g} for g in guests]
        params["sendUpdates"] = "all"
    if f.get("meet"):
        body["conferenceData"] = {"createRequest": {"requestId": secrets.token_hex(8), "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
        params["conferenceDataVersion"] = 1
    ev = call("POST", "/calendars/primary/events", params, body)
    print(f"added {ev.get('id') or body['id']}: {title}, {when_words(start.timestamp(), end.timestamp())}"
          + (f", invited {', '.join(guests)}" if guests else ", on your calendar only, nobody told")
          + (f", Meet {ev['hangoutLink']}" if ev.get("hangoutLink") else ""))
    return 0


def cmd_hold(argv, con) -> int:
    pos, f = _args(argv, {"at": True, "len": True, "meet": False, "with": True, "note": True, "mode": True})
    title = " ".join(pos).strip()
    if not title:
        raise ValueError('q cal hold "<title>" --with a@example.org --at <when> [--len 30m] [--meet]')
    start, end = _times(f)
    h = hold(con, title, start, end, _guests(f.get("with")), bool(f.get("meet")), clean(f.get("note") or "", 200), f.get("mode"))
    print(f"hold {h['id']}: {title}, {when_words(h['start_at'], h['end_at'])}, with {h['guests'].replace(',', ', ')}"
          + (", Meet link on yes" if h["meet"] else ""))
    print(("It is on your calendar as a private hold; nobody is told. " if h["mode"] == "hold" else "Nothing is on your calendar yet. ")
          + f"Need {h['need_id']} asks the operator to send it (a SEND card); a yes runs: q cal invite {h['id']}. "
          f"Unanswered, or declined, the hold is removed ({HOLD_HOURS} h). Say the date and time in your reply.")
    return 0


def cmd_invite(argv, con) -> int:
    pos, f = _args(argv, {})
    if len(pos) != 1:
        raise ValueError("q cal invite <hold-id>")
    h = invite(con, pos[0])
    print(f"invite sent: {h['title']}, {when_words(h['start_at'], h['end_at'])}, to {h['guests'].replace(',', ', ')}"
          + (f". Meet: {h['link']}" if h.get("link") else ""))
    return 0


def cmd_rm(argv, con) -> int:
    pos, f = _args(argv, {"force": False, "cancel-invite": False})
    if len(pos) != 1:
        raise ValueError("q cal rm <event-or-hold-id> [--force] [--cancel-invite]")
    ensure(con)
    eid = pos[0]
    h = get_hold(con, eid)
    if h and h["status"] in ("held", "pending"):
        _close_hold(con, h, "cancelled", "removed by hand")
        print(f"hold {h['id']} removed; its card is closed")
        return 0
    ev = call("GET", f"/calendars/primary/events/{urllib.parse.quote(eid, safe='')}")
    mine = _priv(ev).get("godfather") == "1"
    guests = [a for a in ev.get("attendees") or [] if not a.get("self")]
    if not mine and not f.get("force"):
        raise CalError(f"'{clean(ev.get('summary'), 50)}' wasn't made by Varys; q cal rm {eid} --force deletes it (a delete: the operator's step)", "not_mine")
    if guests and not f.get("cancel-invite"):
        raise CalError(f"it has {len(guests)} guest(s); removing it sends them a cancellation: q cal rm {eid} --cancel-invite (a send: the operator's yes)", "has_guests")
    call("DELETE", f"/calendars/primary/events/{urllib.parse.quote(eid, safe='')}", {"sendUpdates": "all" if guests else "none"})
    print(f"removed {eid}: {clean(ev.get('summary'), 60)}" + (f"; cancellation sent to {len(guests)}" if guests else ""))
    return 0


def cmd_ls(argv, con) -> int:
    pos, f = _args(argv, {"holds": False, "json": False})
    ensure(con)
    rows = [dict(r) for r in con.execute("SELECT * FROM cal_holds ORDER BY created_at DESC LIMIT 30").fetchall()]
    if f.get("holds"):
        lines = [f"  {h['id']}  {h['status']:8} {h['title'][:40]} · {when_words(h['start_at'], h['end_at'])} · with {h['guests'].replace(',', ', ')}"
                 + (f" · need {h['need_id']}" if h["need_id"] else "") + (f" ({h['why']})" if h["why"] else "") for h in rows]
        _emit(rows, f.get("json"), lines or ["no holds"])
        return 0
    now = dt.datetime.now(tz())
    evs = [e for e in list_events(now, now + dt.timedelta(days=30), {"privateExtendedProperty": "godfather=1"})]
    _emit(evs, f.get("json"), [f"made by Varys, next 30 days ({len(evs)}):"] + [f"  {e['id']}  {day_words(dt.datetime.fromtimestamp(e['start'], tz()).date())}" + line_of(e)[1:] for e in evs]
          if evs else ["nothing made by Varys in the next 30 days (q cal ls --holds: the holds)"])
    return 0


def main(argv: list[str], con=None) -> int:
    act = argv[0] if argv else ""
    if act in ("", "-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    try:
        if act == "login":
            return opq_google.run_login(signin())
        if act == "doctor":
            return cmd_doctor(con)
        fn = {"today": cmd_today, "free": cmd_free, "add": cmd_add, "hold": cmd_hold, "invite": cmd_invite, "rm": cmd_rm, "ls": cmd_ls}.get(act)
        if not fn:
            print(f"q cal: unknown '{act}'\n" + __doc__.strip().split("\n\n")[1], file=sys.stderr)
            return 2
        if not logged_in():
            raise CalError("not signed in to Google Calendar: q cal doctor says what is missing (the OAuth client and q google login are the operator's steps)", "no_token")
        return fn(argv[1:], con)
    except ValueError as e:
        print(f"q cal {act}: {e}", file=sys.stderr)
        return 2
    except CalError as e:
        print(f"q cal {act}: {e}", file=sys.stderr)
        return 1
