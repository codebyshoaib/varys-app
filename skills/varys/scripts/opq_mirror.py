#!/usr/bin/env python3
"""Task #31: mirror the main Claude seat (~/.claude) into another seat (a token seat such as ~/.claude2), so a queue
session routed there has the same skills, plugins, hooks and MCP servers.

What it does, every step idempotent (run it again after main changes):
  - links: each of main's skills (skills/<name>; the skills claude.ai syncs into skills/synced/<bucket>/ are linked one
    by one, never the bucket itself, which each account's sync owns), plugins/{installed_plugins.json,
    known_marketplaces.json, marketplaces, cache, data}, agents/, commands/, output-styles/, CLAUDE.md. A link goes
    straight to what main's entry points at. A name the seat already has (Varys' own skill links, a file of its own)
    is left alone; a link of ours whose target went away is removed.
  - settings.json: main's hooks (by command, the seat's own kept and first), enabledPlugins, extraKnownMarketplaces,
    env (only names that don't look like a secret; the seat's own values win), permissions.allow/deny/ask (union), and
    every other user preference the seat doesn't set itself. Never a credential: apiKeyHelper and the other helpers
    that mint one are skipped. Written in place, its mode kept (600 on a token seat), no backup copy beside it (a
    backup would be a second copy of the seat's token).
  - .claude.json: main's mcpServers (from ~/.claude.json) the seat doesn't have.

What it never does: read or copy main's .credentials.json or oauthAccount, print a setting's value, or touch main.
claude.ai connectors (Gmail, Drive, Slack …) and the plugins claude.ai syncs come with a claude.ai login: a token seat
can't have them, and this says so.

  python3 opq_mirror.py --to ~/.claude2 [--from ~/.claude] [--main-json ~/.claude.json] [--dry-run]
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

PLUGIN_ENTRIES = ("installed_plugins.json", "known_marketplaces.json", "marketplaces", "cache", "data")
TOP_ENTRIES = ("agents", "commands", "output-styles", "CLAUDE.md")
# settings keys merged on their own, or never copied (they hold or make a credential, or are this seat's own)
MERGED = {"hooks", "env", "permissions", "enabledPlugins", "extraKnownMarketplaces"}
NEVER = {"apiKeyHelper", "awsAuthRefresh", "awsCredentialExport", "otelHeadersHelper", "forceLoginMethod",
         "forceLoginOrgUUID", "primaryApiKey"}
SECRET_NAME = re.compile(r"(?i)token|secret|passw|api_?key|credential|auth|private|session_?key|cookie|^key$|_key$")


def _tilde(p) -> str:
    p, h = str(p), os.path.expanduser("~")
    return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p


def _read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None


def _write_json(path: Path, data, default_mode=0o600):
    """Atomic, mode kept (a new file gets default_mode)."""
    mode = (os.stat(path).st_mode & 0o777) if path.exists() else default_mode
    tmp = path.with_name(path.name + ".mirror-tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=2) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def is_secret_name(name: str) -> bool:
    return bool(SECRET_NAME.search(name or ""))


# ---------- links ----------

def _target(entry: Path) -> str:
    """Where a link for main's entry should point: what main's own link points at (resolved), else the entry."""
    return os.path.realpath(entry) if entry.is_symlink() else str(entry)


def _ours(link: Path, main: Path) -> bool:
    """A link this mirror made: it points into main's folder or at what one of main's links points at."""
    if not link.is_symlink():
        return False
    t = os.readlink(link)
    return t.startswith(str(main) + "/") or t == str(main)


def link_plan(main: Path, seat: Path) -> list[tuple[Path, str]]:
    """[(link in the seat, its target)] for everything mirrored by a link."""
    plan = []
    sk = main / "skills"
    if sk.is_dir():
        for e in sorted(sk.iterdir()):
            if e.name.startswith(".") or e.name == "synced":
                continue
            if e.is_dir() or e.is_symlink():
                plan.append((seat / "skills" / e.name, _target(e)))
        synced = sk / "synced"
        if synced.is_dir():
            for bucket in sorted(synced.iterdir()):
                if not bucket.is_dir():
                    continue
                for e in sorted(bucket.iterdir()):
                    if e.is_dir() and not e.name.startswith(".") and (e / "SKILL.md").exists():
                        plan.append((seat / "skills" / e.name, str(e)))
    for n in PLUGIN_ENTRIES:
        if (main / "plugins" / n).exists():
            plan.append((seat / "plugins" / n, str(main / "plugins" / n)))
    for n in TOP_ENTRIES:
        if (main / n).exists():
            plan.append((seat / n, _target(main / n)))
    # first one wins on a name clash (a top-level skill before a synced one of the same name)
    seen, out = set(), []
    for link, t in plan:
        if link not in seen:
            seen.add(link)
            out.append((link, t))
    return out


def mirror_links(main: Path, seat: Path, dry: bool) -> dict:
    made, kept, same, gone = [], [], [], []
    plan = link_plan(main, seat)
    for link, t in plan:
        if link.is_symlink() and os.path.realpath(link) == os.path.realpath(t):
            same.append(link)
            continue
        if link.exists() or link.is_symlink():
            if _ours(link, main) or (link.is_symlink() and not link.exists()):
                if not dry:
                    link.unlink()
            else:
                kept.append(link)  # the seat's own (Varys' skill links, a file it keeps): left alone
                continue
        if not dry:
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(t)
        made.append(link)
    wanted = {link for link, _ in plan}
    for d in (seat / "skills", seat / "plugins", seat):
        if not d.is_dir():
            continue
        for e in d.iterdir():
            if e.is_symlink() and e not in wanted and _ours(e, main) and not e.exists():
                if not dry:
                    e.unlink()
                gone.append(e)
    return {"made": made, "kept": kept, "same": same, "gone": gone}


# ---------- settings.json ----------

def _hook_cmds(groups) -> set:
    return {h.get("command") for g in groups or [] for h in (g.get("hooks") or []) if isinstance(h, dict)}


def merge_hooks(seat_h: dict, main_h: dict) -> tuple[dict, int]:
    """The seat's hooks, then each of main's whose command the seat doesn't run for that event yet."""
    out, added = json.loads(json.dumps(seat_h or {})), 0
    for event, groups in (main_h or {}).items():
        have = _hook_cmds(out.get(event))
        for g in groups or []:
            hs = [h for h in (g.get("hooks") or []) if isinstance(h, dict) and h.get("command") not in have]
            if not hs:
                continue
            ng = {k: v for k, v in g.items() if k != "hooks"}
            ng["hooks"] = json.loads(json.dumps(hs))
            out.setdefault(event, []).append(ng)
            have |= {h.get("command") for h in hs}
            added += len(hs)
    return out, added


def merge_settings(seat_s: dict, main_s: dict) -> tuple[dict, list[str]]:
    """The seat's settings with main's merged in. Lines name what came over (keys only, never a value)."""
    s, notes = json.loads(json.dumps(seat_s or {})), []
    h, n = merge_hooks(s.get("hooks"), main_s.get("hooks"))
    if n:
        s["hooks"] = h
        notes.append(f"hooks: {n} of main's added")
    for k in ("enabledPlugins", "extraKnownMarketplaces"):
        m = main_s.get(k) or {}
        new = [x for x in m if x not in (s.get(k) or {})]
        if new:
            s[k] = {**(s.get(k) or {}), **{x: m[x] for x in new}}
            notes.append(f"{k}: " + ", ".join(new))
    env, skipped = dict(s.get("env") or {}), []
    for k, v in (main_s.get("env") or {}).items():
        if is_secret_name(k):
            skipped.append(k)
        elif k not in env:
            env[k] = v
            notes.append(f"env: {k}")
    if env != (s.get("env") or {}):
        s["env"] = env
    if skipped:
        notes.append("env left out (looks like a secret): " + ", ".join(skipped))
    mp, sp = main_s.get("permissions") or {}, dict(s.get("permissions") or {})
    for k in ("allow", "deny", "ask", "additionalDirectories"):
        add = [x for x in mp.get(k) or [] if x not in (sp.get(k) or [])]
        if add:
            sp[k] = list(sp.get(k) or []) + add
            notes.append(f"permissions.{k}: +{len(add)}")
    for k, v in mp.items():
        if k not in sp:
            sp[k] = v
            notes.append(f"permissions.{k}")
    if sp != (s.get("permissions") or {}):
        s["permissions"] = sp
    for k, v in main_s.items():
        if k in MERGED or k in NEVER or k.startswith("_") or k in s:
            continue
        s[k] = v
        notes.append(k)
    return s, notes


# ---------- .claude.json ----------

def merge_mcp(seat_j: dict, main_j: dict) -> tuple[dict, list[str]]:
    j = dict(seat_j or {})
    have, new = dict(j.get("mcpServers") or {}), []
    for k, v in (main_j.get("mcpServers") or {}).items():
        if k not in have:
            have[k] = v
            new.append(k)
    if new:
        j["mcpServers"] = have
    return j, new


# ---------- all of it ----------

def mirror(main: Path, seat: Path, main_json: Path, dry: bool = False) -> list[str]:
    main, seat = Path(os.path.realpath(main)), Path(os.path.abspath(seat))
    if os.path.realpath(seat) == str(main):
        raise ValueError("the seat is main itself")
    if not seat.is_dir():
        raise ValueError(f"{_tilde(seat)} isn't a folder (add the seat first)")
    lines = []
    r = mirror_links(main, seat, dry)
    lines.append(f"Links: {len(r['made'])} made, {len(r['same'])} already there, {len(r['kept'])} of the seat's own kept"
                 + (f", {len(r['gone'])} stale removed" if r["gone"] else ""))
    lines += [f"  + {_tilde(p)}" for p in r["made"]]
    lines += [f"  = kept {_tilde(p)} (the seat's own)" for p in r["kept"]]
    lines += [f"  - {_tilde(p)}" for p in r["gone"]]

    sp = seat / "settings.json"
    main_s = _read_json(main / "settings.json") or {}
    seat_s = _read_json(sp) or {}
    if not isinstance(seat_s, dict) or not isinstance(main_s, dict):
        raise ValueError("a settings.json isn't a JSON object: nothing merged")
    merged, notes = merge_settings(seat_s, main_s)
    if merged != seat_s:
        if not dry:
            _write_json(sp, merged)
        lines.append("settings.json: " + "; ".join(notes))
    else:
        lines.append("settings.json: nothing new" + (" (" + "; ".join(notes) + ")" if notes else ""))

    cj = seat / ".claude.json"
    seat_j = _read_json(cj) or {}
    main_j = _read_json(main_json) or {}
    j, new = merge_mcp(seat_j, main_j)
    if new:
        if not dry:
            _write_json(cj, j)
        lines.append("MCP servers: " + ", ".join(new))
    else:
        lines.append("MCP servers: nothing new")
    lines.append("Not mirrored: claude.ai connectors and the plugins claude.ai syncs (they come with a claude.ai login; "
                 "a token seat has none); main's login.")
    if dry:
        lines.append("(a dry run: nothing changed)")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Mirror the main Claude seat into another seat")
    ap.add_argument("--to", required=True, help="the seat's config folder, e.g. ~/.claude2")
    ap.add_argument("--from", dest="src", default="~/.claude", help="main's config folder")
    ap.add_argument("--main-json", default=None, help="main's .claude.json (default: ~/.claude.json for ~/.claude)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    src = Path(os.path.expanduser(a.src))
    mj = Path(os.path.expanduser(a.main_json)) if a.main_json else (
        Path(os.path.expanduser("~/.claude.json")) if os.path.realpath(src) == os.path.realpath(os.path.expanduser("~/.claude"))
        else src / ".claude.json")
    try:
        print("\n".join(mirror(src, Path(os.path.expanduser(a.to)), mj, a.dry_run)))
    except ValueError as e:
        print(f"opq_mirror: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
