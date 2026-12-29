"""opq_rules — the rules card: the operator's standing rules, one line each, in every planner's and worker's brief.

OPERATOR.md holds the rules in full and only Varys and the back office load it, so a planner or a worker knew a rule only
when Varys remembered to write it into the task. The card is the short form every session gets, apart from the knowledge
base's 25 lines. At most CARD_MAX rules, each naming the passage of OPERATOR.md it stands for:

  - Every report also gets a designed page [Reports come back as visual pages]

A draft (Varys writes it) reaches no session. It goes live when the operator approves it: at the keyboard, or Varys with
their own words (--said). Both live in the queue's kv table, so editing a file changes nothing by itself.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import opq

CARD_MAX = 10             # rules on the card
RULE_MAX = 160            # characters in one, its source left out
LIVE, DRAFT = "rules_card", "rules_card_draft"
_LINE = re.compile(r"^- (?P<rule>.+?) \[(?P<src>[^\[\]]{4,})\]$")


class Refused(ValueError):
    """A card that can't be kept (too long, no source, a secret), or someone who may not change it."""


def source_file() -> Path:
    return opq.GODFATHER_DIR / "OPERATOR.md"


def _flat(s: str) -> str:
    return " ".join(s.replace("*", "").split()).lower()


def parse(text: str) -> list[str]:
    """The card's lines, checked. Raises Refused saying which line and why."""
    import opq_kb
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise Refused("the card is empty")
    if len(lines) > CARD_MAX:
        raise Refused(f"{len(lines)} rules: {CARD_MAX} at most")
    try:
        full = _flat(source_file().read_text(errors="replace"))
    except OSError:
        raise Refused(f"can't read {source_file()}, which holds the rules in full")
    for i, ln in enumerate(lines, 1):
        m = _LINE.match(ln)
        if not m:
            raise Refused(f"line {i} isn't \"- <the rule> [<words from OPERATOR.md where it stands in full>]\"")
        if len(m["rule"]) > RULE_MAX:
            raise Refused(f"line {i} is {len(m['rule'])} characters: {RULE_MAX} at most")
        if _flat(m["src"]) not in full:
            raise Refused(f"line {i}: OPERATOR.md doesn't say \"{m['src']}\"")
    try:
        opq_kb.check_text(*lines)
    except opq_kb.Refused as e:
        raise Refused(str(e))
    return lines


def _get(con, key: str) -> dict | None:
    v = opq.kv_get(con, key)
    return json.loads(v) if v else None


def live(con) -> dict | None:
    return _get(con, LIVE)


def waiting(con) -> dict | None:
    return _get(con, DRAFT)


def _only(roles: tuple, what: str) -> str:
    role = os.environ.get("OPQ_ROLE") or ""
    if role not in roles:
        raise Refused(f"only {what} (this is a {role} session)")
    return role


def draft(con, text: str) -> list[str]:
    _only(("", "godfather"), "the operator or Varys drafts the card")
    lines = parse(text)
    opq.kv_set(con, DRAFT, json.dumps({"lines": lines, "at": opq.now(), "by": opq.actor()}))
    opq.event(con, None, "rules", f"drafted a rules card of {len(lines)}")
    return lines


def approve(con, said: str | None = None) -> list[str]:
    role = _only(("", "godfather"), "the operator approves the card, or Varys on their word")
    said = " ".join((said or "").split())
    if role == "godfather" and not said:
        raise Refused("quote the operator's yes: --said \"<their words>\"")
    d = waiting(con)
    if not d:
        raise Refused("no draft is waiting")
    lines = parse("\n".join(d["lines"]))  # OPERATOR.md may have changed since
    opq.kv_set(con, LIVE, json.dumps({"lines": lines, "at": opq.now(), "by": opq.actor(), "said": said or None}))
    con.execute("DELETE FROM kv WHERE k=?", (DRAFT,))
    opq.event(con, None, "rules", f"approved a rules card of {len(lines)}" + (f": \"{said[:300]}\"" if said else ""))
    return lines


def brief_block(con) -> str:
    """What a planner's or worker's brief carries: the approved card, or nothing."""
    c = live(con)
    if not c:
        return ""
    return "\n".join([f"THE OPERATOR'S STANDING RULES (they apply to this task; the words in [ ] find each one in full in {source_file()})",
                      *c["lines"]])


def cli(con, args: list[str], said: str | None = None):
    act = args[0] if args else "show"
    try:
        if act == "draft" and len(args) == 2:
            try:
                text = Path(args[1]).read_text()
            except OSError as e:
                raise Refused(f"can't read {args[1]}: {e.strerror}")
            print(f"Drafted {len(draft(con, text))} rules. No session gets them until the operator approves: q rules approve")
        elif act == "approve" and len(args) == 1:
            print(f"Approved: these {len(approve(con, said))} rules are in every brief from now on.")
        elif act == "show" and len(args) <= 1:
            c, d = live(con), waiting(con)
            print("\n".join(["in every brief:", *c["lines"]]) if c else "no rules card in force")
            if d:
                print("\n".join(["", "drafted, waiting for the operator (q rules approve):", *d["lines"]]))
        else:
            raise Refused("use: q rules · q rules draft <file> · q rules approve [--said \"<the operator's words>\"]")
    except Refused as e:
        raise SystemExit(f"q rules: {e}")
