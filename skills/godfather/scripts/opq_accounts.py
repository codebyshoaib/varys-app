"""opq_accounts — Varys adds, renames and removes a Claude account (#43, phase 5).

Adding one: the next config folder (~/.claude3 …) is made; Claude is opened with it in a background session
(CLAUDE_CONFIG_DIR) and walked through its first screens to the sign-in link, which goes to the operator (the
dashboard, or Varys's chat on the phone); the code they get back is typed in; the login is checked the way setup
finds accounts (has_login: <folder>/.credentials.json on Linux, the login Keychain on macOS). Then the account is set
up as setup would: the gate hook in its settings.json (and the bypass acceptance, when the other accounts have it),
the skill links, a place in ACCOUNTS with default sessions and its own colour. Every workspace folder is trusted on
it already (TRUST_DIRS holds for every account). Rename carries every setting and open task along; remove takes it
out of the queue (no new work there; running sessions finish) and never deletes its folder or login.

#163, token seats: `q account add <name> --token` runs `claude setup-token` the same way (in a background session, under a throwaway config
folder at mode 700, so it can never touch another account's sign-in): the link goes to the operator, the code comes back,
the one-year token is read off the screen, then the session and its scrollback go. The token is checked with a one-word
reply, pinned into the new folder's settings.json (mode 600, opq_seats.pin) and nowhere else; the first-run screens are
filled in; then finish() as for a sign-in. `--token-file` takes a token made elsewhere. `q account renew <name>` gives a
token seat a new token, or signs a sign-in account in again (/login in a session on it).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

import opq
import sessions  # noqa: E402  (the session tools' module: opq puts their folder on the path)

LOGIN_SESSION = "gf-login-{name}"
TOKEN_SESSION = "gf-token-{name}"
_URL = re.compile(r"https://claude\.ai/oauth/authorize\?\S+")
# the settings that name accounts: name=value lists, and the two that are one name
KV_KEYS = ("LAUNCH_CAP", "HARD_CAP", "LAUNCH_CAP_7D", "HARD_CAP_7D", "TARGET_PRESENT", "TARGET_AWAY", "ACCOUNT_COLOURS",
           "ACCOUNT_OWNERS", "ACCOUNT_MODES")
ONE_KEYS = ("GODFATHER_ACCOUNT", "PUBLISHER_ACCOUNT")


def _tilde(p: str) -> str:
    h = str(Path.home())
    return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p


def _names() -> list[str]:
    return [a["name"] for a in opq.accounts()]


def next_slot() -> tuple[str, str]:
    """The next free name (main, second, third …) and config folder (~/.claude2, ~/.claude3 …)."""
    import godfather_setup as gs
    used = set(_names())
    name = next((n for n in gs.ORDINALS if n not in used), f"acct{len(used) + 1}")
    dirs = {os.path.realpath(a["dir"]) for a in opq.accounts()}
    n = 2
    while (Path.home() / f".claude{n}").exists() or os.path.realpath(str(Path.home() / f".claude{n}")) in dirs:
        n += 1
    return name, str(Path.home() / f".claude{n}")


def _check_name(name: str, exclude: str | None = None):
    if not re.match(r"^[A-Za-z][A-Za-z0-9_-]{0,19}$", name or ""):
        raise ValueError("a name of letters, digits, - or _ (up to 20), starting with a letter")
    if name in _names() and name != exclude:
        raise ValueError(f"there is already an account called {name!r}")


def _pane(session: str) -> str:
    return sessions.read(session, join=True, history=200) or ""  # join: a wrapped line comes back whole (the link)


def start_login(name: str | None = None, folder: str | None = None) -> dict:
    """Make the folder, open Claude there in a background session, walk to the sign-in link. {name, dir, session, url, steps}."""
    dn, dd = next_slot()
    name, folder = (name or dn).strip(), os.path.abspath(os.path.expanduser(folder or dd))
    _check_name(name)
    real = os.path.realpath(folder)
    if any(os.path.realpath(a["dir"]) == real for a in opq.accounts()):
        raise ValueError(f"{_tilde(folder)} is already an account's folder")
    if not real.startswith(os.path.realpath(str(Path.home())) + "/"):
        raise ValueError("the folder goes in your home folder (like ~/.claude3)")
    if os.path.exists(folder) and os.listdir(folder) and not opq.plat.has_login(folder, Path.home()):
        if not (Path(folder) / "settings.json").exists() and not (Path(folder) / ".claude.json").exists():
            raise ValueError(f"{_tilde(folder)} exists and isn't a Claude folder: pick another")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    session = LOGIN_SESSION.format(name=name)
    sessions.close(session)
    cmd = f"CLAUDE_CONFIG_DIR={json.dumps(folder)} {json.dumps(opq.claude_bin())}"
    ok = sessions.start(session, cmd, cwd=str(opq.DATA_DIR) if opq.DATA_DIR.is_dir() else None, size=(220, 50))
    st = {"name": name, "dir": folder, "session": session, "url": None, "at": opq.now()}
    if not ok:
        st["steps"] = _steps(name, folder)
        return st
    url, answered = None, set()
    for _ in range(int(float(os.environ.get("OPQ_LOGIN_WAIT") or 40)) * 4):
        screen = _pane(session)
        m = _URL.search(screen)
        if m:
            url = m.group(0)
            break
        # its first screens: the text style, the login method (a Claude account), "press Enter to continue"
        for key, pat in (("style", r"text style|Dark mode"), ("method", r"Select login method|Claude account with subscription"),
                         ("enter", r"Press Enter to continue")):
            if key not in answered and re.search(pat, screen):
                sessions.keys(session, "Enter")
                answered.add(key)
                if key == "enter":
                    answered.discard("enter")
        time.sleep(0.25)
    st["url"] = url
    if not url:
        st["steps"] = _steps(name, folder)
    con = opq.db()
    opq.kv_set(con, "account_add", json.dumps(st))
    opq.event(con, None, "account", f"login started for {name} in {_tilde(folder)}")
    return st


def _check_new_folder(name: str, folder: str):
    _check_name(name)
    real = os.path.realpath(folder)
    if any(os.path.realpath(a["dir"]) == real for a in opq.accounts()):
        raise ValueError(f"{_tilde(folder)} is already an account's folder")
    if not real.startswith(os.path.realpath(str(Path.home())) + "/"):
        raise ValueError("the folder goes in your home folder (like ~/.claude3)")
    if os.path.exists(folder) and os.listdir(folder):
        raise ValueError(f"{_tilde(folder)} isn't empty: a token seat starts in a new folder (pick another)")


def _walk_to_link(session: str) -> str | None:
    """Answer Claude's first screens (the text style, the login method, Enter to continue) until it shows its sign-in
    link; the link, or None after OPQ_LOGIN_WAIT seconds."""
    answered = set()
    for _ in range(int(float(os.environ.get("OPQ_LOGIN_WAIT") or 40)) * 4):
        screen = _pane(session)
        m = _URL.search(screen)
        if m:
            return m.group(0)
        for key, pat in (("style", r"text style|Dark mode"), ("method", r"Select login method|Claude account with subscription"),
                         ("enter", r"Press Enter to continue")):
            if key not in answered and re.search(pat, screen):
                sessions.keys(session, "Enter")
                answered.add(key)
                if key == "enter":
                    answered.discard("enter")
        time.sleep(0.25)
    return None


def start_token(name: str | None = None, folder: str | None = None, owner: str | None = None, renew: str | None = None) -> dict:
    """#163: `claude setup-token` in a background session under a throwaway config folder (mode 700), walked to its sign-in link.
    renew: an existing token seat whose token this replaces. {name, dir, session, url, kind: token, …}"""
    if renew:
        name, folder = renew, opq.account_dir_or_none(renew)
        if not folder:
            raise ValueError(f"no account called {renew!r}")
    else:
        dn, dd = next_slot()
        name, folder = (name or dn).strip(), os.path.abspath(os.path.expanduser(folder or dd))
        _check_new_folder(name, folder)
    if pending():
        cancel()
    import tempfile
    opq.STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="gf-token-", dir=str(opq.STATE_DIR))
    os.chmod(tmp, 0o700)
    session = TOKEN_SESSION.format(name=name)
    sessions.close(session)
    # the pane stays after setup-token exits, so the token can be read; the session is killed as soon as it is
    cmd = (f"env -u CLAUDE_CODE_OAUTH_TOKEN -u ANTHROPIC_API_KEY CLAUDE_CONFIG_DIR={json.dumps(tmp)} "
           f"{json.dumps(opq.claude_bin())} setup-token; sleep 900")
    ok = sessions.start(session, cmd, cwd=tmp, size=(220, 50))
    st = {"name": name, "dir": folder, "session": session, "url": None, "at": opq.now(), "kind": "token", "tmp": tmp,
          "owner": (owner or "").strip() or None, "renew": bool(renew)}
    if ok:
        st["url"] = _walk_to_link(session)
    if not st["url"]:
        st["steps"] = [f"In a terminal: claude setup-token (signed in as the seat's account in the browser)",
                       f"Save the token it prints in a file only you can read, then: q account add {name} --token-file <file>",
                       "Delete the file afterwards"]
    con = opq.db()
    opq.kv_set(con, "account_add", json.dumps(st))
    opq.event(con, None, "account", f"token sign-in started for {name}" + (" (a new token)" if renew else f" in {_tilde(folder)}"))
    return st


def start_relogin(name: str) -> dict:
    """#163: sign a sign-in account in again: Claude on that account in a background session, /login typed in, walked to the link."""
    folder = opq.account_dir_or_none(name)
    if not folder:
        raise ValueError(f"no account called {name!r}")
    if pending():
        cancel()
    import opq_loginguard
    # #430: park first. A session already running holds the OLD login in memory and writes it back over the new one.
    opq_loginguard.hold(name, "signing in again")
    parked = opq_loginguard.park_account(opq.db(), name, f"login: signing {name} in again")
    others = opq_loginguard.other_claudes(folder, str(Path.home() / ".claude"))
    session = LOGIN_SESSION.format(name=name)
    sessions.close(session)
    env = (f"CLAUDE_CONFIG_DIR={json.dumps(folder)}" if opq.account_env(name).get("CLAUDE_CONFIG_DIR")
           else "env -u CLAUDE_CONFIG_DIR")
    cwd = str(opq.DATA_DIR) if opq.DATA_DIR.is_dir() else None
    ok = sessions.start(session, f"{env} {json.dumps(opq.claude_bin())} --model haiku", cwd=cwd, size=(220, 50))
    st = {"name": name, "dir": folder, "session": session, "url": None, "at": opq.now(), "kind": "relogin",
          "before": (opq._creds(folder) or {}).get("refreshTokenExpiresAt"), "parked": parked, "others": others}
    if ok:
        time.sleep(2)
        sessions.type(session, "/login")
        sessions.keys(session, "Enter")
        st["url"] = _walk_to_link(session)
    if not st["url"]:
        st["steps"] = [f"In a terminal: {'CLAUDE_CONFIG_DIR=' + _tilde(folder) + ' ' if opq.account_env(name).get('CLAUDE_CONFIG_DIR') else ''}claude",
                       "Type /login, pick a Claude account, open the link, sign in as this account's user",
                       "Paste the code it gives back, then /exit"]
    con = opq.db()
    opq.kv_set(con, "account_add", json.dumps(st))
    opq.event(con, None, "account", f"sign-in again started for {name}")
    return st


def renew(name: str) -> dict:
    """q account renew: a new token on a token seat; a new sign-in on any other account."""
    if name not in _names():
        raise ValueError(f"no account called {name!r}")
    import opq_seats
    return start_token(renew=name) if opq_seats.is_token_seat(opq.account_dir(name)) else start_relogin(name)


def _close_session(st: dict):
    """Close the flow's session, its scrollback first (it showed a token or a code), and the throwaway folder."""
    sessions.clear(st["session"])
    sessions.close(st["session"])
    tmp = st.get("tmp")
    if tmp and os.path.basename(tmp).startswith("gf-token-") and os.path.realpath(tmp).startswith(os.path.realpath(str(opq.STATE_DIR)) + "/"):
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def _read_token(session: str) -> list[str]:
    import opq_seats
    cands = opq_seats.extract_setup_tokens(sessions.read(session, join=True, history=400) or "")
    if not cands:  # unjoined, a wrapped token is two lines: the original's reader joins them
        cands = opq_seats.extract_setup_tokens(sessions.read(session, history=400) or "")
    return cands


def _working_token(cands: list[str]) -> tuple[str | None, str]:
    import opq_seats
    why = "no token on the screen"
    for c in cands[:4]:
        ok, why = opq_seats.token_works(c, opq.claude_bin(), cwd=str(opq.DATA_DIR) if opq.DATA_DIR.is_dir() else None)
        if ok:
            return c, ""
    return None, why


def _submit_token_code(st: dict, code: str) -> dict:
    sessions.type(st["session"], code)
    sessions.keys(st["session"], "Enter")
    cands = []
    for _ in range(int(float(os.environ.get("OPQ_LOGIN_WAIT") or 40)) * 4):
        cands = _read_token(st["session"])
        if cands:
            break
        time.sleep(0.25)
    if not cands:
        screen = _pane(st["session"])
        why = "the code was refused" if re.search(r"(?i)invalid|error", screen) else "no token showed yet"
        raise ValueError(f"no token ({why}): get a fresh code from the link and send it again (q account code <code>)")
    tok, why = _working_token(cands)
    _close_session(st)
    opq.kv_set(opq.db(), "account_add", "")
    if not tok:
        raise ValueError(f"the token it showed didn't work ({why}); nothing was pinned. Start again: q account "
                         + (f"renew {st['name']}" if st.get("renew") else f"add {st['name']} --token"))
    return {"ok": True, "lines": seat_from_token(st["name"], st["dir"], tok, owner=st.get("owner"), renewing=st.get("renew"))}


def _submit_relogin_code(st: dict, code: str) -> dict:
    sessions.type(st["session"], code)
    sessions.keys(st["session"], "Enter")
    for _ in range(int(float(os.environ.get("OPQ_LOGIN_WAIT") or 40)) * 4):
        rte = (opq._creds(st["dir"]) or {}).get("refreshTokenExpiresAt")
        if rte and rte != st.get("before") and rte / 1000 > time.time():
            sessions.type(st["session"], "/exit")
            sessions.keys(st["session"], "Enter")
            time.sleep(0.3)
            _close_session(st)
            opq.kv_set(opq.db(), "account_add", "")
            import opq_seats
            opq.set_login_state(st["dir"], None)
            (opq.STATE_DIR / f"usage-{Path(st['dir']).name}.json").unlink(missing_ok=True)
            import opq_loginguard
            opq_loginguard.note_login(st["name"], st["dir"])  # the new date is the one to compare with, so the tick doesn't park again
            opq_loginguard.release(st["name"])
            opq.event(opq.db(), None, "account", f"{st['name']} signed in again")
            return {"ok": True, "lines": [f"{st['name']} is signed in again: good until {opq_seats.day_text(rte / 1000)}",
                                          "The warnings start over (5 days and 1 day before it ends)"]}
        time.sleep(0.25)
    screen = _pane(st["session"])
    why = "the code was refused" if re.search(r"(?i)invalid|error", screen) else "no new sign-in landed yet"
    raise ValueError(f"didn't sign in ({why}): get a fresh code from the link and send it again (q account code <code>)")


def seat_from_token(name: str, folder: str, token: str, owner: str | None = None, renewing: bool = False) -> list[str]:
    """Pin a checked token into the seat's folder (new: made at mode 700; renewing: its token replaced), fill in the
    first-run screens, prove the seat itself uses it, then set it up as an account (finish). Lines say what was done;
    none of them holds the token."""
    import opq_seats
    folder = os.path.abspath(os.path.expanduser(folder))
    if not renewing:
        _check_new_folder(name, folder)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    meta = opq_seats.pin(folder, token, owner=owner)
    ver = None
    try:
        v = subprocess.run([opq.claude_bin(), "--version"], capture_output=True, text=True, timeout=30).stdout
        ver = (re.findall(r"\d+\.\d+\.\d+", v) or [None])[0]
    except (OSError, subprocess.TimeoutExpired):
        pass
    opq_seats.skip_first_run(folder, ver)
    st = opq_seats.auth_status(folder, opq.claude_bin())
    works, why = opq_seats.token_works(None, opq.claude_bin(), cfg_dir=folder, cwd=str(opq.DATA_DIR) if opq.DATA_DIR.is_dir() else None)
    lines = ["The token works (a one-word reply on it)",
             f"Kept in {_tilde(folder)}/settings.json, readable only by you; good until {opq_seats.day_text(meta['expires_at'])}"]
    if st.get("authMethod") and st.get("authMethod") != "oauth_token":
        lines.append(f"Careful: Claude on {_tilde(folder)} reports {st.get('authMethod')}, not the token")
    if not works:
        lines.append(f"Careful: a reply on the seat itself didn't come back ({why}); the queue reads its usage before using it")
    (opq.STATE_DIR / f"usage-{Path(folder).name}.json").unlink(missing_ok=True)
    if renewing:
        opq.set_login_state(folder, None)
        opq.event(opq.db(), None, "account", f"{name} has a new one-year token")
        return [f"{name} has a new one-year token"] + lines + ["The warnings start over (5 days and 1 day before it ends)"]
    return lines + finish(name, folder, owner=owner, token=True)


def add_token_file(name: str | None, path: str, folder: str | None = None, owner: str | None = None, renew_name: str | None = None) -> list[str]:
    """#163: a token made elsewhere (its owner ran claude setup-token), from a file only the operator can read."""
    import opq_seats
    p = Path(os.path.expanduser(path))
    try:
        text = p.read_text(errors="replace")
    except OSError as e:
        raise ValueError(f"can't read {path}: {e.strerror}")
    cands = opq_seats.extract_setup_tokens(text) or [re.sub(r"\s+", "", text)]
    tok = opq_seats.valid_token(cands[0])
    ok, why = _working_token([tok])
    if not ok:
        raise ValueError(f"the token in {path} didn't work ({why}); nothing was pinned")
    if renew_name:
        lines = seat_from_token(renew_name, opq.account_dir(renew_name), tok, renewing=True)
    else:
        dn, dd = next_slot()
        name, folder = (name or dn).strip(), os.path.abspath(os.path.expanduser(folder or dd))
        _check_new_folder(name, folder)
        lines = seat_from_token(name, folder, tok, owner=owner)
    return lines + [f"Delete the file now (the token is in the seat's settings.json): rm {path}"]


def add_vampire(name: str, seat: str, folder: str | None = None, owner: str | None = None) -> list[str]:
    """#334: a seat of the Vampire pool as an account. No token comes here: it is leased from the broker when a session
    starts and taken out when idle (opq_vampire). `folder` is where its sessions run (an existing seat's folder keeps its
    history; default ~/.config/varys/vampire/<seat>). Lines say what was done."""
    import godfather_setup as gs
    import opq_seats
    import opq_vampire
    _check_name(name)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", seat or ""):
        raise ValueError("a seat is the pool's name for it: lowercase letters, digits, - or _")
    folder = os.path.abspath(os.path.expanduser(folder)) if folder else opq_vampire.default_folder(seat)
    for a in opq.accounts():
        if a.get("seat") == seat:
            raise ValueError(f"{a['name']} is already the pool's seat {seat}")
    (opq.STATE_DIR / f"usage-vampire-{seat}.json").unlink(missing_ok=True)
    u = opq_vampire.usage(seat, max_age=0)
    if u.get("auth") == "vampire-down":
        raise ValueError(f"can't use {seat}: {u.get('error')} (is ~/.config/vampire/url and key set? `vampire status` says)")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    opq_vampire.prepare(seat, folder)
    opq_seats.skip_first_run(folder)
    gs.PLAN = False
    lines = [f"The pool has {seat}" + (f": 5-hour {u['five_hour']:.0f}%, week {u['seven_day']:.0f}%" if u.get("ok") else " (no usage reading yet)"),
             f"The gate hook in its settings.json: {gs.edit_hook(Path(folder) / 'settings.json', True)}"]
    s = gs._json(Path(folder) / "settings.json")
    if s.get("skipDangerousModePermissionPrompt") is not True:
        s["skipDangerousModePermissionPrompt"] = True
        gs.write_settings(Path(folder) / "settings.json", s)
    lines.append("Bypass mode accepted on it (unattended sessions need it)")
    try:
        gs.skill_links([(name, folder)])
        lines.append("The skills linked into it")
    except OSError as e:
        lines.append(f"The skills weren't linked: {e}")
    accts = opq.kv_list(opq.config()["ACCOUNTS"])
    accts[name] = f"vampire:{seat}" + (f"@{_tilde(folder)}" if folder != opq_vampire.default_folder(seat) else "")
    opq.set_config("ACCOUNTS", ",".join(f"{k}={v}" for k, v in accts.items()))
    if owner:
        set_owner(name, owner)
    con = opq.db()
    try:
        opq.set_limits(con, name, {"present": 1, "away": 2}, "godfather" if os.environ.get("OPQ_ROLE") == "godfather" else "operator")
    except ValueError:
        pass
    lines += ["Runs planners and workers; never Varys, the back office or pages (a leased token has no Remote Control and no claude.ai connectors)",
              "A lease is taken when a session starts there and given back after 10 idle minutes; the pool being down just skips it",
              f"Hand it to its owner's hours and share with: q account hand {name} --to \"<owner>\" --nights --reserve 35"]
    opq.event(con, None, "account", f"added {name} (the Vampire pool's {seat}, sessions in {_tilde(folder)})")
    return lines


def _steps(name: str, folder: str) -> list[str]:
    return [f"In a terminal: CLAUDE_CONFIG_DIR={_tilde(folder)} claude", "Pick a Claude account, open the link it shows, sign in",
            "Paste the code it gives back, then /exit", f"Then: q account finish {name}"]


def pending() -> dict | None:
    v = opq.kv_get(opq.db(), "account_add")
    return json.loads(v) if v else None


def submit_code(code: str) -> dict:
    """Type the code into the login session, wait for the login to land, then set the account up."""
    st = pending()
    if not st:
        raise ValueError("no login in progress: q account add first")
    code = (code or "").strip()
    if not code or len(code) > 400 or re.search(r"\s", code):
        raise ValueError("paste the code exactly as the sign-in page shows it")
    if st.get("kind") == "token":
        return _submit_token_code(st, code)
    if st.get("kind") == "relogin":
        return _submit_relogin_code(st, code)
    sessions.type(st["session"], code)
    sessions.keys(st["session"], "Enter")
    for _ in range(int(float(os.environ.get("OPQ_LOGIN_WAIT") or 40)) * 4):
        if opq.plat.has_login(st["dir"], Path.home()):
            return {"ok": True, "lines": finish(st["name"], st["dir"])}
        time.sleep(0.25)
    screen = _pane(st["session"])
    why = "the code was refused" if re.search(r"(?i)invalid|error", screen) else "no login landed yet"
    raise ValueError(f"didn't log in ({why}): get a fresh code from the link and send it again (q account code <code>)")


def finish(name: str, folder: str, owner: str | None = None, token: bool = False) -> list[str]:
    """Set a logged-in folder (or a token seat, #163) up as an account. Lines say what was done."""
    import godfather_setup as gs
    if not opq.plat.has_login(folder, Path.home()):
        raise ValueError(f"{_tilde(folder)} has no login yet")
    _check_name(name)
    con, lines = opq.db(), []
    gs.PLAN = False
    if not token:
        lines.append(f"Logged in: {name} ({_tilde(folder)})")
    lines.append(f"The gate hook in its settings.json: {gs.edit_hook(Path(folder) / 'settings.json', True)}")
    if any(gs._json(Path(a['dir']) / "settings.json").get("skipDangerousModePermissionPrompt") is True for a in opq.accounts()):
        s = gs._json(Path(folder) / "settings.json")
        if s.get("skipDangerousModePermissionPrompt") is not True:
            s["skipDangerousModePermissionPrompt"] = True
            gs.write_settings(Path(folder) / "settings.json", s)  # its mode kept (600 on a token seat)
        lines.append("Bypass mode accepted on it, as on your other accounts (unattended sessions need it)")
    try:
        gs.skill_links([(name, folder)])
        lines.append("The skills linked into it")
    except OSError as e:
        lines.append(f"The skills weren't linked: {e}")
    accts = opq.kv_list(opq.config()["ACCOUNTS"])
    accts[name] = _tilde(folder)
    opq.set_config("ACCOUNTS", ",".join(f"{k}={v}" for k, v in accts.items()))
    if owner:
        set_owner(name, owner)
    if token:
        lines.append("Runs planners and workers; never Varys, the back office or pages (a token has no Remote Control "
                     "and no claude.ai connectors)")
    try:
        opq.set_limits(con, name, {"present": 1, "away": 2}, "godfather" if os.environ.get("OPQ_ROLE") == "godfather" else "operator")
    except ValueError:
        pass
    lim = next((a for a in opq.limits() if a["name"] == name), None)
    lines.append(f"Added to the queue: no new work from {lim['five_hour']['launch']}%, paused at {lim['five_hour']['hard']}%; "
                 f"1 session while you're here, 2 while away; its colour {lim['colour']} (change them under Limits)" if lim else "Added to the queue")
    n = len(opq.workspaces(con)) if hasattr(opq, "workspaces") else 1
    lines.append(f"Every workspace folder ({n}) is trusted on it: TRUST_DIRS holds for every account")
    u = opq.usage(folder, max_age=0)
    lines.append(f"Usage reads: 5-hour {u['five_hour']:.0f}%, week {u['seven_day']:.0f}%" if u.get("ok")
                 else "Usage doesn't read yet (offline, or the token is new): the queue starts at most one session there until it does")
    st = pending()
    if st and st.get("name") == name:
        sessions.type(st["session"], "/exit")
        sessions.keys(st["session"], "Enter")
        time.sleep(0.3)
        _close_session(st)
        opq.kv_set(con, "account_add", "")
    opq.event(con, None, "account", f"added {name} ({_tilde(folder)}" + (", a one-year token" if token else "") + ")")
    return lines


_OWNER = re.compile(r"^[^,=\n]{1,40}$")


def set_owner(name: str, owner: str | None):
    """Whose seat it is (ACCOUNT_OWNERS; empty: nobody named). A label of up to 40 characters, no commas or '='."""
    owner = (owner or "").strip()
    if owner and not _OWNER.match(owner):
        raise ValueError("an owner is a short label (40 characters, no commas or '=')")
    d = opq.owners()
    if owner:
        d[name] = owner
    else:
        d.pop(name, None)
    opq.set_config("ACCOUNT_OWNERS", ",".join(f"{k}={v}" for k, v in d.items()))


def cancel() -> str:
    st = pending()
    if not st:
        return "no login in progress"
    _close_session(st)
    opq.kv_set(opq.db(), "account_add", "")
    if st.get("kind") == "relogin":
        import opq_loginguard
        opq_loginguard.release(st["name"])  # given up: its parked sessions resume on the login it had
    if st.get("kind") in ("token", "relogin"):
        return f"stopped the {'token' if st['kind'] == 'token' else 'sign-in'} for {st['name']}: nothing changed"
    return f"stopped the login for {st['name']} ({_tilde(st['dir'])} stays, empty or half set up)"


def rename(old: str, new: str) -> list[str]:
    if old not in _names():
        raise ValueError(f"no account called {old!r}")
    _check_name(new, exclude=old)
    cfg = opq.config()
    accts = opq.kv_list(cfg["ACCOUNTS"])
    opq.set_config("ACCOUNTS", ",".join(f"{new if k == old else k}={v}" for k, v in accts.items()))
    for key in KV_KEYS:
        d = opq.kv_list(cfg.get(key) or "")
        if old in d:
            opq.set_config(key, ",".join(f"{new if k == old else k}={v}" for k, v in d.items()))
    for key in ONE_KEYS:
        if (cfg.get(key) or "").strip() == old:
            opq.set_config(key, new)
    con = opq.db()
    n = con.execute("UPDATE tasks SET account=? WHERE account=? AND status NOT IN ('done','dropped')", (new, old)).rowcount
    try:
        con.execute("UPDATE workspaces SET account=? WHERE account=?", (new, old))
    except Exception:  # noqa: BLE001 — a queue without workspaces
        pass
    opq.event(con, None, "account", f"renamed {old} → {new}")
    return [f"renamed {old} → {new}" + (f"; {n} open task(s) that asked for it follow" if n else "")]


def remove(name: str) -> list[str]:
    accts = opq.accounts()
    if name not in [a["name"] for a in accts]:
        raise ValueError(f"no account called {name!r}")
    cfg = opq.config()
    if name == accts[0]["name"] or name == (cfg.get("GODFATHER_ACCOUNT") or "").strip():
        raise ValueError(f"{name} is your own account, where Varys runs: it stays")
    folder = next(a["dir"] for a in accts if a["name"] == name)
    # as written, so another account's `vampire:<seat>@<folder>` spec stays a spec (#384)
    opq.set_config("ACCOUNTS", ",".join(f"{k}={v}" for k, v in opq.kv_list(cfg["ACCOUNTS"]).items() if k != name))
    for key in KV_KEYS:
        d = opq.kv_list(cfg.get(key) or "")
        if name in d:
            opq.set_config(key, ",".join(f"{k}={v}" for k, v in d.items() if k != name))
    if (cfg.get("PUBLISHER_ACCOUNT") or "").strip() == name:
        opq.set_config("PUBLISHER_ACCOUNT", "")
    con = opq.db()
    n = con.execute("UPDATE tasks SET account=NULL WHERE account=? AND status NOT IN ('done','dropped')", (name,)).rowcount
    try:
        con.execute("UPDATE workspaces SET account=NULL WHERE account=?", (name,))
    except Exception:  # noqa: BLE001
        pass
    opq.event(con, None, "account", f"removed {name} from the queue ({_tilde(folder)} kept)")
    return [f"removed {name}: no new work starts there; sessions running there finish" + (f"; {n} open task(s) now run on any account" if n else ""),
            f"Its folder and login stay in {_tilde(folder)}. To forget it entirely (yours to run): rm -rf {_tilde(folder)}"]


# ── hand over and take back (#163 stage B) ───────────────────────────────────────────────────

def hand(name: str, to: str | None = None, nights: bool = False, reserve: int | None = None, who: str | None = None) -> list[str]:
    """Hand an account to its owner: nights (the queue fills it only in off-hours) or handed (it starts nothing there);
    reserve: the share of the week the owner keeps (its weekly caps: no new work at 100 - N - 5, paused at 100 - N).
    Lines say what changed."""
    accts = opq.accounts()
    if name not in [a["name"] for a in accts]:
        raise ValueError(f"no account called {name!r}")
    cfg = opq.config()
    if name == accts[0]["name"] or name == (cfg.get("GODFATHER_ACCOUNT") or "").strip():
        raise ValueError(f"{name} is your own account, where Varys runs: it isn't handed over")
    mode = "nights" if nights else "handed"
    if reserve is None and nights:
        reserve = DEFAULT_RESERVE
    if reserve is not None and not (isinstance(reserve, int) and 0 <= reserve <= 90):
        raise ValueError("--reserve is a whole number of percent from 0 to 90 (the share of the week its owner keeps)")
    lines = []
    if to is not None and to.strip():
        set_owner(name, to)
    owner = opq.owners().get(name)
    _set_mode(name, mode)
    con = opq.db()
    if reserve is not None:
        lines += opq.set_limits(con, name, {"seven_day": {"launch": 100 - reserve - 5, "hard": 100 - reserve}}, who)
    opq.event(con, None, "account", f"{name} handed over" + (f" to {owner}" if owner else "") + (", nights only" if nights else "")
              + (f", keeps {reserve}%" if reserve else ""), who)
    if nights:
        oh = opq.off_hours()
        whose = (owner + "'s") if owner else "handed over"
        head = (f"{name} is {whose} now: the queue uses it only in off-hours ({oh['label']})"
                + (f" and stops at {100 - reserve - 5}% of its week, pausing at {100 - reserve}% (they keep {reserve}%)" if reserve else
                   " and up to its weekly caps"))
    else:
        head = f"{name} is handed over" + (f" to {owner}" if owner else "") + ": the queue starts nothing there (its sign-in is still watched)"
    return [head] + lines + ["Running work there finishes its step first. Take it back: q account take " + name]


def take(name: str, who: str | None = None) -> list[str]:
    """Take an account back into the pool: any time, within its caps; the owner's weekly share goes."""
    if name not in [a["name"] for a in opq.accounts()]:
        raise ValueError(f"no account called {name!r}")
    cfg = opq.config()
    was = opq.account_mode(name, cfg)
    _set_mode(name, "pool")
    lines = []
    for key in ("LAUNCH_CAP_7D", "HARD_CAP_7D"):
        d = opq.kv_list(cfg.get(key) or "")
        if name in d and opq.owner_keeps(name, cfg) is not None:
            lines.append(f"{name} · week {'no new work' if key.startswith('LAUNCH') else 'pause'} {d.pop(name)}% → its 5-hour line")
            opq.set_config(key, ",".join(f"{k}={v}" for k, v in d.items()))
    con = opq.db()
    for ln in lines:
        opq.event(con, None, "limits", ln, who)
    opq.event(con, None, "account", f"{name} taken back into the pool (was {opq.MODE_WORDS[was]})", who)
    u = opq.usage(opq.account_dir(name))
    import opq_pickup
    sp = opq_pickup.spare(name, u, opq.config())
    tail = (f": {sp['spare']:.0f} points of its week are spare and it resets in {opq.when_text(opq.iso_to_ts(u.get('seven_day_resets')))}"
            if sp["spare"] is not None and u.get("seven_day_resets") else "")
    return [f"{name} is back in the pool{tail}"] + lines


DEFAULT_RESERVE = 35   # a nights-only seat's owner keeps this share of the week unless --reserve says otherwise


def _set_mode(name: str, mode: str):
    d = opq.kv_list(opq.config().get("ACCOUNT_MODES") or "")
    if mode == "pool":
        d.pop(name, None)
    else:
        d[name] = mode
    opq.set_config("ACCOUNT_MODES", ",".join(f"{k}={v}" for k, v in d.items()))
