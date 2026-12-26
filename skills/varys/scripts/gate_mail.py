"""gate_mail — Varys never sends mail (#51). 

Google has no draft-only permission: the one drafts need can also send. So the block is ours, and it is not a step anyone
approves: q-gate checks it before any approval, and no --need, OPQ_ROLE, setting or break-glass opens it. It covers

  the Gmail API, at any of its addresses: in a command, in inline code, in a script file the command runs
  SMTP, sendmail and its like, and the mail services (Resend, SendGrid …)
  every tool of a Gmail connector, and send, reply and forward in any other mail connector
  opening Gmail in a browser, and page scripts that name it
  the files that hold a Google sign-in, read or copied by any command or tool

Only what a command RUNS counts, not text it handles: grep, git commit -m, a heredoc written to a file all pass. It can't see
a click on Send in a Gmail tab that is already open, a module that a script imports, or code written to hide what it does.
Slack and calendar invites keep gate_rules' own rules. Standard library only; pure but for reading the scripts it is shown.
"""
from __future__ import annotations

import ast
import fnmatch
import glob
import os
import re
import urllib.parse

import gate_rules as g

CATEGORY = "mail-send"
CONNECTOR = "connector"
WHY_GMAIL, WHY_SMTP, WHY_SERVICE = "it calls the Gmail API directly", "it sends mail over SMTP", "it sends mail through a mail service"
WHY_WEB, WHY_TOKEN, WHY_OURS = "it opens Gmail in a browser", "it reads or copies a Google sign-in, which could send", "it uses Varys's Google sign-in outside q"

GMAIL_API = re.compile(r"[\w.-]*gmail[\w.-]*\.googleapis\.com|googleapis\.com/(?:(?:upload|resumable|batch)/)*gmail\b|googleapis\.com/batch\b"
                       r"|\busers(?:\(\))?\s*\.\s*(?:messages|drafts)(?:\(\))?\s*\.\s*send\b|\b(?:GmailApp|MailApp)\b", re.I)
GMAIL_WEB = re.compile(r"\b(?:mail|inbox)\.google\.com\b|https?://(?:www\.)?(?:gmail|googlemail)\.com\b|\bgoogle\.com/(?:mail|gmail)\b", re.I)
GMAIL_URL = re.compile(r"^\s*(?:www\.)?(?:gmail|googlemail)\.com(?:[/:?#]|\s*$)", re.I)
PORTS = r"(?:25|465|587|2525)"
SMTP = re.compile(r"\b(?:smtplib|aiosmtplib|nodemailer|yagmail|PHPMailer)\b|\bNet::SMTP\b|\bsmtps?://(?!localhost\b|127\.|\[::1\])|/dev/tcp/[^/\s]+/" + PORTS + r"\b", re.I)
SERVICE_HOST = re.compile(r"\bapi(?:\.eu)?\.(?:resend|sendgrid|mailgun|postmarkapp|brevo|sendinblue|mailjet|sparkpost|mailersend)\.(?:com|net)\b|\bmandrillapp\.com\b"
                          r"|\bemail\.[\w-]+\.amazonaws\.com\b", re.I)
SERVICE_CALL = re.compile(r"\bemails\.send\s*\(|\bsgMail\.send\b|\bSendGridAPIClient\b|\b(?:boto3|ses|SESClient)\b[\s\S]{0,400}\b(?:send_email|send_raw_email|SendEmailCommand)\b", re.I)
POSTS = re.compile(r"\.post\s*\(|\bmethod\W{1,6}POST\b|\bdata\s*=|\s-T\s", re.I)
OURS = re.compile(r"\b(?:import|from)\s+(?:[\w, ]+,\s*)?opq_(?:google|mail|sheet|draft|edit|jobs)\b|\bopq_cal\b[^\n]*\b(?:access_token|read_token|signin|call)\b"
                  r"|\b(?:import_module|__import__)\(\W*opq_(?:google|mail|sheet|draft|edit|jobs|cal)\b")
_TOKEN = r"(?:google|gcal)(?:-(?!client)[\w-]+)?\.json"
TOKEN_IN_CODE = re.compile(r"varys[\W_]{1,12}" + _TOKEN + r"|secrets[\W_]{1,12}google\b[\s\S]{0,200}\btoken[\w-]*\.json", re.I)
OLDER = os.path.join(".config", "secrets", "google")  # where a sign-in made before Varys's own is kept (its token*.json)
TOKEN_NAME = re.compile(r"^" + _TOKEN + r"(?:\..*)?$", re.I)

MAILERS = {"sendmail", "mail", "mailx", "s-nail", "nail", "mutt", "neomutt", "msmtp", "ssmtp", "esmtp", "swaks", "sendemail", "smtp-cli", "mailsend",
           "exim", "exim4", "himalaya", "sendgrid", "resend"}
LOOK_ONLY = {"ls", "stat", "test", "[", "[[", "chmod", "chown", "echo", "printf", "basename", "dirname", "realpath", "readlink", "file", "rm", "shred", "unlink"}
COPIERS = {"cp", "mv", "scp", "rsync", "ln", "install"}
PACKERS = {"tar", "zip", "7z", "bsdtar", "cpio"}
PROJECT_RUNNERS = {"uv", "poetry", "pipenv", "pdm", "rye", "hatch"}
WRAP_VALUE_OPTS = {"xargs": {"-I", "-n", "-P", "-L", "-d", "-a", "-s", "-E"}, "sudo": {"-u", "-g", "-h", "-p"}, "doas": {"-u"}, "watch": {"-n"},
                   "parallel": {"-j"}, "strace": {"-e", "-o", "-p"}, "busybox": set(), "ionice": {"-c", "-n"}, "sandbox.sh": set()}
SYSTEM = ("/usr/", "/bin/", "/sbin/", "/opt/", "/lib", "/snap/")
OWN = {"q", "vq", "q-dispatch", "q-gate", "varys", "varys-ui", "varys_setup.py", "varys_setup_win.py", "setup.sh"}
SCRIPT_MAX = 2 * 1048576
BROWSERS = re.compile(r"chrome|browser|playwright|puppeteer|devtools|webkit|computer", re.I)
MAIL_SERVER = re.compile(r"mail|outlook|microsoft|office365|m365|exchange|superhuman|resend|sendgrid|postmark|brevo|mandrill", re.I)


def block(why: str) -> g.Verdict:
    return g.op(CATEGORY, why)


# ── the sign-in files ─────────────────────────────────────────────────────────────────────────

def token_dir() -> str:
    return os.path.join(g.HOME, ".config", "varys")


def is_token(path: str) -> bool:
    """A file holding a Google sign-in: ~/.config/varys/google*.json or gcal.json, ~/.config/secrets/google/token*.json (never an
    OAuth client file), under any link."""
    own = {os.path.normpath(os.path.expanduser(v)) for v in (os.environ.get("OPQ_GOOGLE_TOKEN"), os.environ.get("OPQ_GCAL_TOKEN")) if v}
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError):  # a link nobody here may read (/proc/1/exe), a stray NUL
        real = path
    for p in {os.path.normpath(path), real}:
        if os.path.dirname(p) == os.path.join(g.HOME, OLDER) and os.path.basename(p).startswith("token"):
            return True
        if p in own or (os.path.dirname(p) in (token_dir(), os.path.realpath(token_dir())) and TOKEN_NAME.match(os.path.basename(p))):
            return True
    return False


def _paths(word: str, cwd: str) -> list[str]:
    """The files a shell word may name: after a redirect sign, an @ or an =, with ~ and $HOME read, globs expanded."""
    out = []
    word = re.sub(r"\$\{?HOME\}?(?=/|$)", lambda m: g.HOME, word)
    for w in dict.fromkeys((word, word.partition("=")[2])):
        w = re.sub(r"^(?:\d*[<>]+|@)+", "", w)
        w = re.sub(r"^file://(?:localhost)?", "", w)
        if not w or "\n" in w or "\0" in w or len(w) > 4096 or g.has_var(w):
            continue
        p = g.resolve(w, cwd)
        out += glob.glob(p)[:2000] if any(c in w for c in "*?[") and "**" not in w else [p]
    return out


def _above_token(p: str) -> bool:
    return any((d + os.sep).startswith(p.rstrip(os.sep) + os.sep) for d in (token_dir(), os.path.join(g.HOME, OLDER)))


def token_rule(uw: list[str], w: list[str], cwd: str) -> bool:
    """Does this simple command read or copy a sign-in file?"""
    exe = os.path.basename(uw[0]) if uw else ""
    if exe in LOOK_ONLY and not any("<" in x for x in w):
        return False
    if any(is_token(p) for x in w for p in _paths(x, cwd)):
        return True
    args = [a for a in uw[1:] if not a.startswith("-")]
    dirs = lambda xs: [p for x in xs for p in _paths(x, cwd) if os.path.isdir(p)]  # noqa: E731
    if any(a.startswith("--exclude") and ("google" in a or "varys" in a) for a in uw):
        return False
    if exe in COPIERS:
        return any(_above_token(p) for p in dirs(args[:-1]))
    if exe in PACKERS and not (exe != "zip" and re.match(r"-?\w*[xt]", uw[1] if len(uw) > 1 else "") and not re.match(r"-?\w*c", uw[1])):
        return any(_above_token(p) for p in dirs(args))
    if exe in ("rg", "ag") or exe.endswith("grep") and any(re.match(r"-\w*[rR]|--recursive|--dereference-recursive", a) for a in uw[1:]):
        if any(re.match(r"-[a-zA-Z]*l|--files-with", a) for a in uw[1:]):
            return False  # names only
        return any(_above_token(p) and p != g.HOME and p != "/" for p in dirs(args[1:]))
    if exe == "find" and any(a in ("-exec", "-execdir", "-ok") for a in uw):
        name = next((uw[i + 1] for i, a in enumerate(uw[:-1]) if a in ("-name", "-iname")), None)
        run = next((uw[i + 1] for i, a in enumerate(uw[:-1]) if a in ("-exec", "-execdir", "-ok")), "")
        start = [a for a in uw[1:] if not a.startswith("-")][:1]
        named = name is not None and any(fnmatch.fnmatch(n, name) for n in ("google.json", "google-personal.json", "gcal.json"))
        return os.path.basename(run) not in LOOK_ONLY and any(_above_token(p) and (named or name is None) for p in dirs(start))
    return False


# ── code ──────────────────────────────────────────────────────────────────────────────────────

def code_hit(text: str) -> str:
    """Why this code (or this command's own words) could send mail; '' when nothing says so."""
    t = urllib.parse.unquote(text) if "%" in text else text
    if GMAIL_API.search(t):
        return WHY_GMAIL
    if SMTP.search(t):
        return WHY_SMTP
    if SERVICE_CALL.search(t) or SERVICE_HOST.search(t) and (g.is_post(t) or POSTS.search(t)):
        return WHY_SERVICE
    if GMAIL_WEB.search(t):
        return WHY_WEB
    if TOKEN_IN_CODE.search(t):
        return WHY_TOKEN
    return WHY_OURS if OURS.search(t) else ""


MAIL_MODULES = {"smtplib", "aiosmtplib", "yagmail"}
OUR_MODULES = {"opq_google", "opq_mail", "opq_sheet", "opq_draft", "opq_edit", "opq_jobs"}
RUNS_TEXT = re.compile(r"(?<![\w.])(?:exec|eval)\s*\(|\bos\.(?:system|popen|exec\w+|spawn\w+)\b|\bsubprocess\b")


def python_hit(text: str) -> str:
    """code_hit for Python, by what it does: a module it imports, an address or a file it names in a short string. A longer text it
    only carries (an edit to a file that mentions smtplib, say) doesn't count, unless the code also runs text as commands."""
    try:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return code_hit(text)
    mods, attrs, strings = set(), set(), []
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            mods.add((n.module or "").split(".")[0])
            attrs |= {a.name for a in n.names}
        elif isinstance(n, ast.Attribute):
            attrs.add(n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            strings.append((n.lineno, n.col_offset, n.value))
    strings = [x for _, _, x in sorted(strings)]  # as written: `Path.home() / "varys" / "google.json"` reads as a path again
    runs = bool(RUNS_TEXT.search(text))
    if "import_module" in attrs or "__import__" in text:
        mods |= set(strings)
    if mods & MAIL_MODULES:
        return WHY_SMTP
    if mods & OUR_MODULES or "opq_cal" in mods and attrs & {"access_token", "read_token", "signin", "call"}:
        return WHY_OURS
    if runs:
        return code_hit(text)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | attrs
    if {"users", "send"} <= attrs and attrs & {"messages", "drafts"} or names & {"GmailApp", "MailApp"}:
        return WHY_GMAIL
    short = " ".join(x for x in strings if "\n" not in x.strip() and len(x) < 400)
    service = {"resend", "sendgrid", "boto3"} & mods and attrs & {"send", "send_email", "send_raw_email"}
    if service or SERVICE_HOST.search(short) and attrs & {"post", "urlopen", "request"}:
        return WHY_SERVICE
    return next((why for rx, why in ((GMAIL_API, WHY_GMAIL), (SMTP, WHY_SMTP), (GMAIL_WEB, WHY_WEB), (TOKEN_IN_CODE, WHY_TOKEN)) if rx.search(short)), "")


def _own(path: str) -> bool:
    """One of Varys's own programs (q, the dispatcher, the dashboard, setup), in its own folder."""
    d = os.path.dirname(path)
    return os.path.basename(path) in OWN and any(os.path.exists(os.path.join(d, *x, "opq_google.py")) for x in ((), ("skills", "varys", "scripts")))


CODE_EXT = (".py", ".sh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php")
_NEW: dict[str, str] = {}  # files this very command writes (a heredoc, echo, printf): not on disk yet when the gate looks


def _writes(cmd: str, cwd: str) -> dict[str, str]:
    """{path: text} of the files a command writes with words of its own, so running one in the same command is seen (#51)."""
    dirs, out, body = [cwd], {}, g.strip_heredocs(cmd)
    for seg in g.segments(body):
        uw = g.unwrap(g.words(seg))
        if uw[:1] == ["cd"] and len(uw) > 1:
            dirs.append(g.resolve(re.sub(r"^\$\{?HOME\}?", lambda m: g.HOME, uw[1]), dirs[-1]))
    said = [seg for seg in g.segments(body) if g.unwrap(g.words(seg))[:1] in (["echo"], ["printf"])]
    for head, text in g.heredocs(cmd) + [(s, " ".join(g.unwrap(g.words(s))[1:]).replace("\\n", "\n")) for s in said]:
        for f in re.findall(r"(?:>>?\|?|\btee\b(?:\s+-\w+)*)\s*[\"']?([^\s\"'<>|;&]+)", head):
            for d in dirs:
                k = g.resolve(re.sub(r"^\$\{?HOME\}?", lambda m: g.HOME, f), d)
                out[k] = out.get(k, "") + text + "\n"
    return out


def script_hit(path: str, cwd: str, depth: int, sandboxed: bool = False) -> str:
    """The same of a script file a command runs. A test of Varys's own run in its sandbox (a fake home, a stand-in for Google) passes."""
    if _own(path) or sandboxed and re.search(r"/tests/(?:unit/)?(?:test_\w+\.(?:py|sh)|\w+\.mjs)$", path):
        return ""
    if path in _NEW and depth <= 4:
        why = _text_hit(path, _NEW[path], cwd, depth)
        if why:
            return why
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > SCRIPT_MAX:
            return ""
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return ""
    if b"\0" in raw[:4096]:
        return ""
    return _text_hit(path, raw.decode("utf-8", "replace"), cwd, depth)


def _text_hit(path: str, text: str, cwd: str, depth: int) -> str:
    first = text.split("\n", 1)[0]
    if path.endswith((".sh", ".bash", ".zsh")) or re.match(r"#!.*\b(?:ba|z|da)?sh\b", first):
        return shell_hit(text, cwd, depth + 1)
    if path.endswith(".py") or re.match(r"#!.*\bpython", first):
        return python_hit(text)
    return code_hit("\n".join(x for x in text.split("\n") if not re.match(r"\s*(?:#|//)", x)))


# ── shell ─────────────────────────────────────────────────────────────────────────────────────

def _interpreter(exe: str) -> bool:
    return exe in g.INTERPRETERS or exe == "php" or bool(re.match(r"python\d?(?:\.\d+)?$", exe))


def _skip_opts(w: list[str], valued: set) -> list[str]:
    while w and w[0].startswith("-"):
        if w[0] == "--":
            return w[1:]
        w = w[2:] if w[0] in valued else w[1:]
    return w


def _from_stdin(uw: list[str]) -> bool:
    """An interpreter given no script and no inline code: it runs what comes in."""
    if not uw or not _interpreter(os.path.basename(uw[0])):
        return False
    return not [a for a in g.strip_redirects(uw[1:]) if a != "-" and (not a.startswith("-") or a in ("-c", "-e", "-m", "-p", "-r", "--eval", "--version", "-V", "-v", "--help"))]


def run_hit(uw: list[str], seg: str, cwd: str, depth: int, sandboxed: bool = False) -> str:
    """Why the program this simple command runs could send mail."""
    if not uw or depth > 4:
        return ""
    uw, inner = g.strip_runner(uw)
    if inner is not None:
        return shell_hit(inner, cwd, depth + 1)
    if not uw:
        return ""
    exe, args = os.path.basename(uw[0]), uw[1:]
    again = lambda rest, sb=sandboxed: run_hit(g.unwrap(rest), seg, cwd, depth + 1, sb)  # noqa: E731
    if exe in MAILERS or exe == "git" and "send-email" in args[:4]:
        return f"{exe} sends mail"
    if exe in ("gog", "gws", "gam", "gcloud", "aws") and re.search(r"\bgmail\b|\bsendemail\b|\bses(?:v2)?\s+send", " ".join(args), re.I):
        return WHY_SERVICE
    if exe in ("nc", "ncat", "netcat", "telnet", "socat", "openssl") and not re.search(r"\blocalhost\b|\b127\.", seg) and (
            re.search(r"[\s:]" + PORTS + r"\b", seg) or re.search(r"-starttls\s+smtp\b", seg)):
        return WHY_SMTP
    ours = args if exe in ("q", "vq") else [a for a in args if not a.startswith("-")][1:] if _interpreter(exe) and any(
        os.path.basename(a) in ("q", "vq") for a in [a for a in args if not a.startswith("-")][:1]) else None
    if ours is not None:
        return "q mail never sends" if ours[:2] == ["mail", "send"] or ours[:3] == ["mail", "draft", "send"] else ""
    if exe in WRAP_VALUE_OPTS:
        return again(_skip_opts(args, WRAP_VALUE_OPTS[exe]), sandboxed or exe == "sandbox.sh")
    if exe in PROJECT_RUNNERS and "run" in args[:3]:
        rest = _skip_opts(args[args.index("run") + 1:], {"--with", "--python", "-p", "--project", "--group", "--extra", "--env-file"})
        return again(["python3", *rest] if rest and rest[0].endswith(".py") else rest)
    if exe == "find":
        i = next((i for i, a in enumerate(uw) if a in ("-exec", "-execdir", "-ok")), None)
        return again(uw[i + 1:]) if i is not None else ""
    if exe == "ssh":
        return shell_hit(g.ssh_command(uw), cwd, depth + 1)
    if exe == "eval":
        return shell_hit(" ".join(args), cwd, depth + 1)
    if exe in g.SHELLS and any(re.fullmatch(r"-\w*c", a) for a in args):
        i = next(i for i, a in enumerate(args) if re.fullmatch(r"-\w*c", a))
        return shell_hit(args[i + 1], cwd, depth + 1) if i + 1 < len(args) else ""
    if exe in (".", "source"):
        return script_hit(g.resolve(args[0], cwd), cwd, depth) if args else ""
    if exe == "php" and re.search(r"\bmail\s*\(", seg):
        return "php's mail() sends mail"
    if _interpreter(exe):
        if "-m" not in args and not any(a in ("-c", "-e", "--eval", "-r") for a in args):
            f = next((p for p in (g.resolve(a, cwd) for a in g.strip_redirects(args) if not a.startswith("-") and not g.has_var(a)) if p in _NEW or p.endswith(CODE_EXT) or os.path.isfile(p)), None)
            why = script_hit(f, cwd, depth, sandboxed) if f else ""
            if why or f and (sandboxed or _own(f)):
                return why
        if exe.startswith("python") and "-c" in args:
            return python_hit(" ".join(args[args.index("-c") + 1:][:1]))
        return code_hit(seg)
    if "/" in uw[0] and not g.has_var(uw[0]):
        p = g.resolve(uw[0], cwd)
        why = script_hit(p, cwd, depth, sandboxed) if not p.startswith(SYSTEM) else ""
        if why:
            return why
    if (exe in g.TEXT_CMDS or exe in LOOK_ONLY) and not (exe in ("export", "declare", "typeset", "local") and "=" in seg):
        return WHY_SMTP if re.search(r"/dev/tcp/[^/\s]+/" + PORTS + r"\b", g.blank_quotes(seg)) else ""
    return code_hit(seg)


def shell_hit(cmd: str, cwd: str, depth: int = 0) -> str:
    """Why this shell command could send mail (or hand over a sign-in that can); '' when it doesn't."""
    if depth > 4 or not cmd:
        return ""
    if depth == 0:
        _NEW.clear()
        _NEW.update(_writes(cmd, cwd))
    body = g.strip_heredocs(cmd)
    d = cwd
    for line in g.segments(body, "\n;&()"):  # one pipeline at a time
        feeds = []
        for seg in g.segments(line):
            w = g.words(seg)
            uw = g.unwrap(w)
            if uw[:1] == ["cd"] and len(uw) > 1:
                home = re.sub(r"^\$\{?HOME\}?", lambda m: g.HOME, uw[1])
                d = d if g.has_var(home) else g.resolve(home, d)
                continue
            if token_rule(uw, w, d):
                return WHY_TOKEN
            why = run_hit(uw, seg, d, depth) if uw else code_hit(seg)
            if why:
                return why
            feeds.append(seg)
            if _from_stdin(uw) and "<<" not in seg:  # `echo '…' | bash`, `cat x.py | python3`, `python3 < x.py`
                files = {p for s in feeds for x in g.words(s) for p in _paths(x, d) if not p.startswith(SYSTEM)}
                why = code_hit(" ".join(feeds)) or next(filter(None, (script_hit(p, d, depth) for p in files)), "")
                if why:
                    return why
    for head, text in g.heredocs(cmd):
        exes = [os.path.basename(u[0]) for u in (g.unwrap(g.words(s)) for s in g.segments(head)) if u]
        why = shell_hit(text, d, depth + 1) if g.heredoc_script(head) or any(e in g.SHELLS for e in exes) else ""
        why = why or (python_hit(text) if any(e.startswith("python") for e in exes) else code_hit(text) if any(map(_interpreter, exes)) else "")
        if why:
            return why
    for inner in g.substitutions(body):
        why = shell_hit(inner, d, depth + 1)
        if why:
            return why
    return ""


def powershell_hit(cmd: str, cwd: str) -> str:
    import gate_windows
    if re.search(r"\bsend-(?:mailmessage|mgusermail)\b|\bOutlook\.Application\b|\bNet\.Mail\b", cmd, re.I):
        return WHY_SMTP
    for st in gate_windows.statements(cmd):
        if any(is_token(g.resolve(gate_windows._norm(x), cwd)) for x in st.split()):
            return WHY_TOKEN
        exe = os.path.basename(gate_windows._norm(st.split()[0])).lower()
        why = "" if exe in g.TEXT_CMDS or exe in ("select-string", "sls", "set-content", "add-content", "write-output", "write-host") else code_hit(st)
        if why or exe.removesuffix(".exe") in MAILERS:
            return why or f"{exe} sends mail"
    return ""


# ── tools ─────────────────────────────────────────────────────────────────────────────────────

def _strings(v, key: str = ""):
    if isinstance(v, str):
        yield key, v
    elif isinstance(v, dict):
        for k, x in v.items():
            yield from _strings(x, str(k))
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _strings(x, key)


def mcp_hit(tool: str, inp: dict) -> str:
    server, _, name = tool[5:].rpartition("__")
    s, n = server.lower(), name.lower()
    if "gmail" in s:
        return "that connector is another person's mailbox, and Varys uses q mail"
    if re.search(r"send_?\w*mail|mail\w*_send|gmail\w*_(?:send|reply|forward)|(?:reply|forward)\w*_?e?mail", n):
        return "it sends mail"
    if MAIL_SERVER.search(s) and re.search(r"(?:^|_)(?:send|reply|forward)", n) and not re.search(r"chat|channel|teams", n):
        return "it sends mail"
    for k, v in _strings(inp):
        if re.fullmatch(r"\s*\w*gmail\w*_(?:send|reply|forward)\w*\s*", v, re.I):
            return "it sends mail"
        if BROWSERS.search(s):
            t = urllib.parse.unquote(urllib.parse.unquote(v))
            if GMAIL_WEB.search(t) or GMAIL_API.search(t) or k.lower() in ("url", "uri", "href") and GMAIL_URL.search(t):
                return WHY_WEB
    return ""


def rule(tool: str, inp: dict, cwd: str) -> g.Verdict:
    """The block's verdict on a tool call: refused (category mail-send, or connector), or ALLOW: gate_rules' other rules decide."""
    why = ""
    if tool == "PowerShell":
        why = powershell_hit(inp.get("command") or "", cwd)
    elif isinstance(inp.get("command"), str) and tool not in g.NOT_A_SHELL and not tool.startswith("mcp__"):
        why = shell_hit(inp["command"], cwd)
    else:
        if tool != "Glob" and any(is_token(p) for _, v in _strings(inp) if len(v) < 4096 and "\n" not in v for p in _paths(urllib.parse.unquote(v), cwd)):
            why = WHY_TOKEN
        elif tool == "Grep" and _above_token(g.resolve(inp.get("path") or ".", cwd)) and g.resolve(inp.get("path") or ".", cwd) not in (g.HOME, "/"):
            why = WHY_TOKEN
        elif tool.startswith("mcp__"):
            why = mcp_hit(tool, inp)
    if why:
        return block(why)
    m = re.match(r"mcp__(?:\w*_)?(google_?(?:drive|sheets))__", tool, re.I)
    if m and m.group(1).lower().replace("_", "") not in {x.lower().replace("_", "") for x in g._settings().get("GATE_CONNECTORS_OK", "").split(",")}:
        return g.op(CONNECTOR, f"whose account the {m.group(1).replace('_', ' ')} connector is on isn't confirmed; q sheet and q doc use the operator's own")
    return g.ALLOW
