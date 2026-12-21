"""opq_doneword — Varys marks a task done on the operator's word (#440, loosened in #440b / 0.9.17).



Done stays the operator's call (#374): `q done-approve` is refused every session the queue starts, Varys included.
The one way through is `q done-approve N --on-their-word` from Varys, and it only works when the operator's own
latest message asks for that one task to be done. What counts as "the operator's own message" is not what Varys
says they wrote: the queue keeps it itself (kv operator_word), written only by the code paths that carry the operator's
real words in:

  - their chat (desk, phone, dashboard) — Varys's UserPromptSubmit hook (`q front --hook`); the queue's own lines
    ("[queue] …", "[Queue task …]", "[from the operator, via Varys] …") and any other "[tag] …" never count, and
    nor do slash commands. The one header that stays is "[replying to Varys 13:52: "…"]": a reply keeps its quote;
  - their Slack DM — the Slack watcher, as it passes the message on;
  - a task's box on the dashboard — `q say --task N` run as the operator (not as Varys, whose role is set).

`q say --source slack` typed by Varys, a heartbeat, the back office, a quote Varys pastes: none of them write
it. The latest word replaces the one before, is good for WORD_TTL, and approves one task once.

Several words, several tasks (0.10.6, the operator asked for it): the queue keeps their last WORDS_KEEP messages; any of them from the last hour that asks for task N
counts, once per task ("449 done", then "423 done" typed mid-turn: both stand). A message may name several tasks when EACH has its own
"done" ("447 done 377 done"); "mark 447 and 377 done" (one done for two) is refused for both. A newer message that holds the task back
("wait, hold #442") cancels an older ask for it. A plain yes is still only for the newest message, and only after exactly ONE Done? task.

Two ways a word asks for task N:
  1. It says so: a line (or sentence) naming #N asks for done ("449 done", "mark #449 done", "yes, #449 is done").
     Only the lines that name the task are read: another line about something else ("… it should not be that stringent.")
     is ignored. Holds ("not", "wait", "hold") are read on those lines too; so are a second task named with a done word
     (no bulk).
  2. It is a bare affirmative ("lgtm", "yes", "ok", "done", "go", "ship it", 👍) and Varys's last Done? message to them
     put exactly ONE task (`q done-ask N`, or `q front "Done? #N: …" --task N`, recorded in kv done_ask), before the word;
     or it is a reply whose quote is that one Done? line ("[replying to Varys: "Done? #449 …"]\\nlgtm").
"""
from __future__ import annotations

import json
import re

import opq

KV = "operator_words"      # the list; "operator_word" (one message) is what 0.10.2 and older kept
OLD_KV = "operator_word"
WORDS_KEEP = 12
ASK_KV = "done_ask"
WORD_TTL = 60 * 60       # seconds: an older message is not "the latest ask"
BATCH = 120              # seconds: Done? lines Varys sent this close together are one message
MAX_WORD = 2000          # characters kept
TAG = re.compile(r"^\s*\[[^\]\n]{1,60}\]")  # "[queue] …", "[Queue task #440 …]", "[from the operator, via Varys] …"

_DONE = re.compile(r"\b(done|finish(ed)?|complete[d]?|closed?)\b", re.I)
_NEG = re.compile(r"\b(not|never|no|don'?t|dont|do not|isn'?t|wait|hold|before|unless|until|undone|reopen|send back|not yet)\b", re.I)
_BULK = re.compile(r"\b(all|every|everything|each|both|bulk|those|these|the rest|them)\b", re.I)
_ASK = re.compile(r"\b(mark|set|approve|close|call|tick|accept|move|make|put|yes|yep|ok(ay)?|go ahead|please|can you|could you|"
                  r"would you|will you|you can|do it)\b|done-approve", re.I)
_QUESTION = re.compile(r"^\s*(is|are|was|were|did|does|do|has|have|had|what|why|when|how|which|who|where)\b", re.I)
_POLITE = re.compile(r"\b(can|could|would|will) you\b|\bplease\b", re.I)
_NUM = re.compile(r"(?<![\w/.:-])#?(\d{1,6})(?![\w.:/-]|\s*(?:am|pm|min|mins|minutes|hours?|h|%|st|nd|rd|th)\b)", re.I)
_NAMED = re.compile(r"(?:#|\b(?:task|tasks|number|no\.?|q)\s+#?)(\d{1,6})\b", re.I)
_SPLIT = re.compile(r"\n+|(?<=[.!?;])\s+")
# a bare affirmative: every word is one of these, and at least one is a "yes" (not just "please")
_YES = {"lgtm", "yes", "yep", "yeah", "yup", "ok", "okay", "k", "done", "approve", "approved", "go", "ship", "good", "sure",
        "correct", "perfect", "great", "agreed", "confirmed", "👍", "✅", "✔", "✔️", "👌", "🙌", "💯", "+1", ":+1:"}
_FILL = {"it", "ahead", "looks", "thanks", "thank", "you", "please", "mark", "as", "is", "that", "this", "so", "then", "yes", "and", "now"}


def clean(text: str) -> str:
    """The operator's words as they wrote them (the dashboard's "[chat] " tag off), or "" for anything that isn't theirs
    typed in chat: the queue's own lines, a pass-on to a worker, any other "[tag] …", a slash command. A reply's header
    ("[replying to …: "…"]") stays: it is what the words answer."""
    t = opq.untag_chat(text or "").strip()
    if t.startswith("/"):
        return ""
    if TAG.match(t):
        import opq_chat
        if opq_chat.split_reply(t)[0] is None or not opq_chat.split_reply(t)[1].strip() or opq_chat.split_reply(t)[1].lstrip().startswith("/"):
            return ""
    return t[:MAX_WORD]


def words(con) -> list[dict]:
    """The operator's last messages, oldest first: {text, via, at, used: [task ids already closed by it]}."""
    try:
        raw = json.loads(opq.kv_get(con, KV) or "null")
    except ValueError:
        raw = None
    if raw is None:  # a queue from before the list: its one message
        try:
            raw = [json.loads(opq.kv_get(con, OLD_KV) or "null")]
        except ValueError:
            raw = []
    out = []
    for d in raw if isinstance(raw, list) else []:
        if isinstance(d, dict) and d.get("text"):
            used = d.get("used")
            d["used"] = [int(x) for x in used] if isinstance(used, list) else ([] if not used else ["all"])  # old: True = spent
            out.append(d)
    return sorted(out, key=lambda d: float(d.get("at") or 0))


def _save(con, ws: list[dict]):
    opq.kv_set(con, KV, json.dumps(ws[-WORDS_KEEP:]))


def record(con, text: str, via: str, at: float | None = None):
    """The operator's own message, from a path that carries their real words. Never stops anything: a failure is swallowed."""
    try:
        t = clean(text)
        if not t:
            return
        _save(con, words(con) + [{"text": t, "via": via, "at": opq.now() if at is None else float(at), "used": []}])
    except Exception:  # noqa: BLE001 — recording never stops the operator's message
        pass


def latest(con) -> dict | None:
    ws = words(con)
    return ws[-1] if ws else None


def put_latest(con, d: dict):
    """Replace the newest message (tests and tools that adjust it)."""
    ws = words(con)
    _save(con, (ws[:-1] if ws else []) + [d])


# ── Varys's Done? lines ───────────────────────────────────────────────────────────────────

def asks(con) -> list[dict]:
    try:
        raw = json.loads(opq.kv_get(con, ASK_KV) or "[]")
    except ValueError:
        return []
    return [x for x in raw if isinstance(x, dict) and isinstance(x.get("task"), int) and isinstance(x.get("at"), (int, float))] if isinstance(raw, list) else []


def ask(con, tid: int, at: float | None = None):
    """Varys put a Done? line for task `tid` to the operator (q done-ask, or q front "Done? #N: …"). Only Varys's:
    the caller checks the role."""
    keep = asks(con)[-19:]
    keep.append({"task": int(tid), "at": opq.now() if at is None else float(at)})
    opq.kv_set(con, ASK_KV, json.dumps(keep))


def last_asked(con, before: float) -> set[int]:
    """The tasks of Varys's last Done? message before `before`: those sent within BATCH of the newest one (a message
    may be several q calls). Empty when there is none."""
    a = [x for x in asks(con) if x["at"] <= before]
    if not a:
        return set()
    top = max(x["at"] for x in a)
    batch = [x for x in a if x["at"] >= top - BATCH and not (x.get("spent_at") is not None and x["spent_at"] < top)]
    return {x["task"] for x in batch} if any(not x.get("spent") for x in batch) else set()  # all answered already: nothing is asked


def forget(con, tid: int, word_at: float):
    """The ask for `tid` is spent (it is closed, by the word at `word_at`). It stays on record, marked: the message it was
    part of is still that message, so a later plain yes can't pick the other task of a pair; but a Done? line sent after
    that word is a new message and isn't joined with it."""
    opq.kv_set(con, ASK_KV, json.dumps([{**x, "spent": True, "spent_at": word_at} if x["task"] == tid and not x.get("spent") else x
                                        for x in asks(con)]))


# ── reading a word ────────────────────────────────────────────────────────────────────────────

def numbers(text: str) -> set[int]:
    """The task numbers a text names: #N, "task N", "number N", "q N"; else every bare number in it."""
    named = {int(x) for x in _NAMED.findall(text)} | {int(x) for x in re.findall(r"#(\d{1,6})\b", text)}
    return named or {int(x) for x in _NUM.findall(text)}


def explicit(text: str) -> set[int]:
    return {int(x) for x in _NAMED.findall(text)} | {int(x) for x in re.findall(r"#(\d{1,6})\b", text)}


def clauses(text: str) -> list[str]:
    """Lines, and sentences within them: what one thought is said in."""
    return [c.strip() for c in _SPLIT.split(text) if c.strip()]


def bare_affirmative(text: str) -> bool:
    """A message that is only a yes: "lgtm", "ok done", "yes, ship it", 👍 — nothing about anything else."""
    t = " ".join(text.split()).lower()
    if not t or "?" in t or len(t) > 40 or _NEG.search(t):
        return False
    toks = [x for x in re.split(r"[\s,.!;:]+", t) if x]
    if not toks or len(toks) > 5:
        return False
    if _QUESTION.match(t):
        return False
    return all(x in _YES or x in _FILL for x in toks) and any(x in _YES for x in toks)


def _clause_why(c: str, tid: int) -> tuple[str | None, bool]:
    """(None when the clause asks for `tid` to be done, else why not; whether the reason is a hold)."""
    if _BULK.search(c):
        return "their message speaks of several tasks (no bulk)", False
    if _NEG.search(c):
        return "their message holds it back (not / wait / hold …)", True
    if not _DONE.search(c):
        return "their message doesn't ask for it to be done", False
    if "?" in c or _QUESTION.match(c):
        if not _POLITE.search(c):
            return "their message asks whether it is done; it doesn't tell Varys to mark it", False
    elif not _ASK.search(c) and not re.search(r"#?\d+\s+(is\s+)?(done|finished|complete[d]?)\b", c, re.I):
        return "their message doesn't ask for it to be done", False
    return None, False


_SEVERAL = "their message names several tasks in one go; give each its own 'done' (447 done 377 done), or one at a time"
_ANY_NUM = re.compile(r"(?:#|\b(?:task|tasks|number|no\.?|q)\s+#?)(\d{1,6})\b")


def segments(c: str) -> list[str]:
    """A clause that names several tasks cut at each task's number: "447 done 377 done" → ["447 done ", "377 done"]; what comes before
    the first number ("don't …") goes in front of every piece. One task: the clause itself."""
    spans = [m.start() for m in _ANY_NUM.finditer(c)] or [m.start() for m in _NUM.finditer(c)]
    if len(spans) < 2:
        return [c]
    pre = c[:spans[0]]
    return [pre + c[a:b] for a, b in zip(spans, spans[1:] + [len(c)])]


def asks_done(text: str, tid: int) -> str | None:
    """None when the message asks, in so many words, for task `tid` to be done; else why not (one short reason). Only the
    lines/sentences that name the task are read. Several tasks in one go are fine when each has its own "done"."""
    mine: list[str] = []
    for c in clauses(text):
        if tid not in numbers(c):
            continue
        segs = segments(c)
        if len(segs) > 1:
            if _BULK.search(c):
                return "their message speaks of several tasks (no bulk)"
            if not all(_DONE.search(sg) for sg in segs):
                return _SEVERAL
            segs = [sg for sg in segs if numbers(sg) == {tid}]
        elif len(numbers(c)) > 1:
            return _SEVERAL
        mine += segs
    if not mine:
        return f"their message doesn't name #{tid}"
    results = [_clause_why(c, tid) for c in mine]
    for why, hold in results:
        if hold:
            return why  # a hold on the task's own line stops it, whatever else is said
    for why, _ in results:
        if why is None:
            return None
    return results[0][0]


def holds(text: str, tid: int) -> bool:
    """Does this message hold task `tid` back ("wait, hold #442")? Then no older message's ask for it stands."""
    return asks_done(text, tid) == "their message holds it back (not / wait / hold …)"


def _quote_task(reply: dict | None) -> int | None:
    """The one task a reply's quote puts to the operator: the quote is Varys's own line ("Done? #449 …") and names one."""
    if not reply:
        return None
    who = (reply.get("who") or "").strip().lower()
    cfg = (opq.config().get("DISPLAY_NAME") or "").strip().lower()
    if who != "godfather" and (not cfg or who != cfg):
        return None
    q = reply.get("text") or ""
    if not re.search(r"\bdone\s*\?", q, re.I):
        return None
    n = explicit(q)
    return next(iter(n)) if len(n) == 1 else None


def judge(con, tid: int, d: dict, newest: bool = True) -> str | None:
    """None: this word asks for `tid` to be done; else the reason it doesn't. A plain yes counts only for the newest word."""
    import opq_chat
    reply, body = opq_chat.split_reply(d["text"])
    body = body.strip()
    why = asks_done(body, tid) if body else "their message is empty"
    if why is None:
        return None
    if newest and body and bare_affirmative(body):
        quoted = _quote_task(reply)
        if quoted is not None:
            return None if quoted == tid else f"their reply answers a Done? line about #{quoted}, not #{tid}"
        prior = last_asked(con, float(d.get("at") or 0))
        if prior == {tid}:
            return None
        if not prior:
            return (f"their message is a plain yes, but Varys's last Done? line to them isn't on record "
                    f"(put it as q done-ask {tid}); or they name #{tid}")
        return (f"their message is a plain yes, but Varys's last message put "
                + ("several tasks" if len(prior) > 1 else f"#{next(iter(prior))}") + f" to them, not just #{tid}")
    return why


def check_word(con, tid: int, at: float | None = None) -> tuple[bool, str, float | None]:
    """(ok, the quote to log | why not). Their messages of the last hour, newest first: the first that asks for this one task
    and hasn't closed it yet; a newer hold on the task stops the search."""
    ws = words(con)
    if not ws:
        return False, "the queue has no message of the operator's on record (their chat, Slack DM or a task's box)", None
    now = opq.now() if at is None else at
    fresh = [d for d in ws if now - float(d.get("at") or 0) <= WORD_TTL]
    if not fresh:
        return False, "their latest message is over an hour old; ask them again", None
    newest = fresh[-1]
    reasons = []
    spent = False
    for d in reversed(fresh):
        if "all" in d["used"] or tid in d["used"]:
            spent = True
            continue
        why = judge(con, tid, d, newest=d is newest)
        if why is None:
            return True, f"“{' '.join(d['text'].split())[:400]}” — the operator, via {d.get('via') or 'chat'}", float(d["at"])
        reasons.append(why)
        if why == "their message holds it back (not / wait / hold …)":
            break  # a newer word holds it: older asks for it don't stand
    if spent and not reasons:
        return False, "their latest message already approved this task (one word, one task)", None
    return False, reasons[0] if reasons else "their latest message already approved a task (one word, one task)", None


def check(con, tid: int, at: float | None = None) -> tuple[bool, str]:
    ok, why, _ = check_word(con, tid, at)
    return ok, why


def use(con, tid: int | None = None, word_at: float | None = None):
    """The word has closed task `tid`: that task can't be closed by it again (its other tasks, if it names several, still can)."""
    ws = words(con)
    hit = None
    for d in reversed(ws):
        if word_at is not None and abs(float(d.get("at") or 0) - float(word_at)) < 1e-6:
            hit = d
            break
    if hit is None and ws:
        hit = ws[-1]
    if hit is not None and tid is not None:
        hit["used"] = sorted(set(hit["used"]) | {int(tid)}, key=str)
        _save(con, ws)
    if tid is not None:
        forget(con, tid, float(hit["at"]) if hit else opq.now())
