"""gate_windows — the gate for Windows' own shells (#263, Varys 1.0 step 2). Standard library only.

On Windows, Claude Code has a PowerShell tool beside Bash (on by default for claude.ai accounts), and a command can
reach cmd.exe. Before this, the gate let any tool it didn't know through (gate_rules.classify), so a PowerShell
Remove-Item or a git push from it went unchecked. Here, PowerShell and cmd are held to the same categories as Bash:

  delete       Remove-Item and its aliases (rm, del, erase, rd, rmdir, ri), cmd's rd /s and del /s: the Bash rules for rm
               decide, on the same paths (~\\src is ~/src)
  production   git and gh, through the Bash rules (a push to main, a merge, a deploy CLI …)
  machine      what changes Windows itself: execution policy, services, scheduled tasks, the registry, installers
               (winget, choco, Install-Module, msiexec), disks, the firewall, restarts, killing every claude or node
  send         Send-MailMessage; Invoke-RestMethod / Invoke-WebRequest posting to a messaging API (SEND_URLS)
  credentials  reading an account's credentials, printing $env:CLAUDE_CODE_OAUTH_TOKEN
  operator     -EncodedCommand (what runs can't be read) and Invoke-Expression / iex (what runs is built at run time),
               always

cmd /c "…", powershell -c "…" and pwsh -Command "…" are looked inside; Start-Process of one of those too. Anything else
a statement runs (npm, railway, psql …) goes through the Bash rules as it is: those programs are the same on Windows.
"""
from __future__ import annotations

import os
import re

import gate_rules as g

ALWAYS = [
    (re.compile(r"(^|\s)-encodedcommand\b|\b(powershell|pwsh)(\.exe)?\b[^;|\n]*\s-(e|ec|en|enc|enco|encod|encode|encoded)\b", re.I),
     "-EncodedCommand runs a command nobody can read first"),
    (re.compile(r"\b(invoke-expression|iex)\b", re.I), "Invoke-Expression (iex) runs a command built while it runs"),
    (re.compile(r"\[scriptblock\]::create", re.I), "a script block built while it runs"),
]
DELETE = {"remove-item", "rm", "del", "erase", "rd", "rmdir", "ri"}
MACHINE = {
    "set-executionpolicy": "changing PowerShell's execution policy",
    "stop-computer": "shutting the computer down", "restart-computer": "restarting the computer",
    "new-service": "a Windows service", "set-service": "a Windows service", "stop-service": "stopping a Windows service",
    "remove-service": "a Windows service", "start-service": "starting a Windows service", "sc": "a Windows service",
    "sc.exe": "a Windows service",
    "register-scheduledtask": "a scheduled task", "unregister-scheduledtask": "a scheduled task",
    "set-scheduledtask": "a scheduled task", "schtasks": "a scheduled task", "schtasks.exe": "a scheduled task",
    "install-module": "installing a PowerShell module", "install-package": "installing a package",
    "uninstall-package": "removing a package", "winget": "installing or removing software",
    "choco": "installing or removing software", "msiexec": "installing or removing software", "scoop": "installing software",
    "reg": "the registry", "reg.exe": "the registry", "set-mppreference": "Windows Defender",
    "add-mppreference": "Windows Defender", "netsh": "the network or the firewall",
    "new-netfirewallrule": "the firewall", "set-netfirewallrule": "the firewall", "remove-netfirewallrule": "the firewall",
    "enable-windowsoptionalfeature": "a Windows feature", "disable-windowsoptionalfeature": "a Windows feature",
    "bcdedit": "the boot settings", "format": "formatting a disk", "format-volume": "formatting a disk",
    "clear-disk": "wiping a disk", "diskpart": "the disks", "initialize-disk": "the disks",
    "set-localuser": "a Windows account", "new-localuser": "a Windows account", "remove-localuser": "a Windows account",
    "add-localgroupmember": "a Windows account's rights", "takeown": "taking ownership of files", "icacls": "file permissions",
    "shutdown": "shutting the computer down", "shutdown.exe": "shutting the computer down",
}
REGISTRY_WRITE = {"set-itemproperty", "new-itemproperty", "remove-itemproperty", "new-item", "remove-item", "set-item"}
SEND_CMDLETS = {"send-mailmessage": "sending email"}
WEB = {"invoke-restmethod", "irm", "invoke-webrequest", "iwr", "curl", "curl.exe", "wget"}
READERS = {"get-content", "gc", "cat", "type", "select-string", "sls", "copy-item", "cp", "copy"}
SHELLS = {"powershell", "powershell.exe", "pwsh", "pwsh.exe"}
CMD = {"cmd", "cmd.exe"}


def _norm(p: str) -> str:
    """A Windows path as the Bash rules read it: \\ as /, ~ and $HOME / $env:USERPROFILE as the home folder."""
    p = p.strip().strip("'\"")
    p = re.sub(r"^(\$(env:)?(USERPROFILE|HOME)\b|%(USERPROFILE|HOME)%)", "~", p, flags=re.I)
    return p.replace("\\", "/")


def statements(cmd: str) -> list[str]:
    """PowerShell statements: split at ; | && || and new lines, outside quotes (gate_rules.blank_quotes)."""
    blanked = g.blank_quotes(cmd)
    out, start = [], 0
    for m in re.finditer(r"\|\||&&|[;|\n]", blanked):
        out.append(cmd[start:m.start()])
        start = m.end()
    out.append(cmd[start:])
    return [s.strip() for s in out if s.strip()]


def _words(st: str) -> list[str]:
    """Its words; a \ is part of a Windows path here, never an escape (PowerShell escapes with a backtick)."""
    st = st.replace("`", "").replace("\\", "/")
    try:
        return g.words(st)
    except ValueError:
        return st.split()


def _inner(w: list[str], flags: tuple) -> str | None:
    """The command a shell is given: what follows -c / -Command / /c (the rest of the line)."""
    for i, a in enumerate(w[1:], 1):
        if a.lower() in flags:
            return " ".join(w[i + 1:]).strip().strip("'\"") or None
    return None


def powershell_rule(cmd: str, cwd: str, depth: int = 0) -> g.Verdict:
    if depth > 3:
        return g.Verdict("unsure", "shell", "deeply nested shell")
    for pat, why in ALWAYS:
        if pat.search(g.blank_quotes(cmd)):
            return g.op("operator-only", why)
    if re.search(r"\$\{?env:" + g.TOKEN_VAR + r"\b", cmd, re.I):
        return g.op("credentials", f"printing $env:{g.TOKEN_VAR} would put this account's token in the transcript")
    flat = " ".join(cmd.split())
    for pat, why in g.SEND_URLS:  # a post to a messaging API, however it is spelled
        if re.search(pat, flat, re.I) and ("slack" in pat or re.search(r"-method\s+['\"]?(post|put|patch|delete)|-body\b", flat, re.I)
                                           or g.is_post(flat)):
            return g.op("send", why)
    verdicts = []
    d = cwd
    for st in statements(cmd):
        w = _words(st)
        if not w:
            continue
        if w[0] in ("&", "."):
            w = w[1:] or w
        exe = os.path.basename(_norm(w[0])).lower()
        if exe in ("cd", "set-location", "sl", "chdir", "pushd") and len(w) > 1:
            d = g.resolve(os.path.expanduser(_norm(w[1])), d)
            continue
        v = statement_rule(exe, w, st, d, depth)
        if v.decision == "operator":
            return v
        verdicts.append(v)
    return next((v for v in verdicts if v.decision == "unsure"), g.ALLOW)


def statement_rule(exe: str, w: list[str], st: str, cwd: str, depth: int) -> g.Verdict:
    low = [a.lower() for a in w]
    if exe in SHELLS:
        inner = _inner(w, ("-c", "-command", "/c"))
        if inner:
            return powershell_rule(inner, cwd, depth + 1)
        return g.ALLOW
    if exe in CMD:
        inner = _inner(w, ("/c", "/k", "/r", "//c", "//k", "//r"))  # //c: Git Bash's spelling of /c
        return cmd_rule(inner, cwd, depth + 1) if inner else g.ALLOW
    if exe in ("start-process", "saps", "start"):
        target = next((a for a in w[1:] if not a.startswith("-")), "")
        rest = " ".join(a for a in w[1:] if a.lower() not in ("-filepath", "-argumentlist", "-wait", "-nonewwindow"))
        if os.path.basename(_norm(target)).lower() in SHELLS | CMD:
            return (cmd_rule if os.path.basename(_norm(target)).lower() in CMD else powershell_rule)(
                rest.split(None, 1)[1] if " " in rest else "", cwd, depth + 1)
        return g.ALLOW
    if exe in DELETE and not any(x.startswith(("hklm:", "hkcu:", "registry::")) for x in low[1:]):
        return _delete(w, cwd)
    if exe in REGISTRY_WRITE and any(x.startswith(("hklm:", "hkcu:", "registry::")) for x in low[1:]):
        return g.op("machine", f"{w[0]} changes the registry")
    if exe in MACHINE:
        if exe in ("winget", "choco", "scoop") and len(low) > 1 and low[1] in ("list", "search", "show", "info", "--version", "-v"):
            return g.ALLOW
        if exe in ("sc", "sc.exe") and len(low) > 1 and low[1] in ("query", "queryex", "qc"):
            return g.ALLOW
        if exe in ("schtasks", "schtasks.exe") and "/query" in low:
            return g.ALLOW
        if exe in ("reg", "reg.exe") and len(low) > 1 and low[1] in ("query", "export"):
            return g.ALLOW
        if exe == "netsh" and not re.search(r"\b(add|set|delete|reset)\b", st, re.I):
            return g.ALLOW
        return g.op("machine", f"{w[0]}: {MACHINE[exe]}")
    if exe in ("stop-process", "kill", "spps", "taskkill", "taskkill.exe"):
        if re.search(r"\b(claude|node|pwsh|powershell|python)\b", st, re.I) and re.search(r"-name|/im\b", st, re.I):
            return g.op("machine", f"{w[0]} by name would stop every such process, the operator's sessions included")
        return g.ALLOW
    if exe in SEND_CMDLETS:
        return g.op("send", SEND_CMDLETS[exe])
    if exe in READERS:
        for a in w[1:]:
            if not a.startswith("-") and g.secret_file(g.resolve(os.path.expanduser(_norm(a)), cwd)):
                return g.op("credentials", f"reading {a} would put an account's credentials in the transcript")
        return g.ALLOW
    if exe in WEB:
        return g.ALLOW  # its sends were caught above, by address
    if re.match(r"^[a-z]+-[a-z]+$", exe):  # any other cmdlet (Get-ChildItem, Select-Object …): reads or local changes
        return g.ALLOW
    # a program (git, gh, npm, railway, psql …): the Bash rules, as they are
    line = " ".join([os.path.basename(_norm(w[0])).removesuffix(".exe"), *w[1:]])
    return g.bash_rule(line, cwd, depth + 1)


def _delete(w: list[str], cwd: str) -> g.Verdict:
    """Remove-Item and its aliases: the Bash rules for rm decide, on the same paths."""
    low = [a.lower() for a in w]
    recurse = any(a in ("-recurse", "-r", "-rec", "-recu", "-recur", "-recurs") for a in low) or os.path.basename(low[0]) in ("rd", "rmdir")
    paths, i = [], 1
    while i < len(w):
        a = w[i]
        if a.lower() in ("-path", "-literalpath", "-lp", "-pspath"):
            if i + 1 < len(w):
                paths += [x for x in w[i + 1].split(",") if x]
            i += 2
            continue
        if a.lower() in ("-include", "-exclude", "-filter"):
            i += 2
            continue
        if not a.startswith("-"):
            paths += [x for x in a.split(",") if x]
        i += 1
    if not paths:
        return g.Verdict("unsure", "delete", f"{w[0]} with no path the gate can read")
    paths = [_norm(p) for p in paths]
    if any("$" in p or "%" in p or "*" in p and recurse for p in paths):
        return g.Verdict("unsure", "delete", f"{w[0]} of a path built while it runs")
    t, u = g.rm_targets((["-r"] if recurse else []) + [os.path.expanduser(p) for p in paths], cwd)
    return g.judge_targets(t, u, w[0])


def cmd_rule(cmd: str, cwd: str, depth: int = 0) -> g.Verdict:
    """cmd.exe's line: rd /s and del /s by the rm rules; PowerShell and cmd inside it looked into; the rest as Bash."""
    if depth > 3:
        return g.Verdict("unsure", "shell", "deeply nested shell")
    verdicts = []
    for part in re.split(r"\s*(?:&&|\|\||&|\|)\s*", cmd):
        w = _words(part)
        if not w:
            continue
        exe = os.path.basename(_norm(w[0])).lower()
        low = [a.lower() for a in w]
        if exe in ("rd", "rmdir", "del", "erase"):
            recurse = "/s" in low
            paths = [_norm(a) for a in w[1:] if not re.match(r"^/[a-z]$", a, re.I)]  # /s /q /f are its switches
            if any("$" in p or "%" in p for p in paths):
                paths = []
            if not paths:
                v = g.Verdict("unsure", "delete", f"{w[0]} with no path the gate can read")
            else:
                t, u = g.rm_targets((["-r"] if recurse else []) + [os.path.expanduser(_norm(p)) for p in paths], cwd)
                v = g.judge_targets(t, u, w[0])
        else:
            v = statement_rule(exe, w, part, cwd, depth)
        if v.decision == "operator":
            return v
        verdicts.append(v)
    return next((v for v in verdicts if v.decision == "unsure"), g.ALLOW)
