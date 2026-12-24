"""Table tests for gate_rules. Run: tests/sandbox.sh python3 -m pytest -q tests/ (or tests/sandbox.sh python3 tests/test_gate.py).

Builds a throwaway repo with a linked worktree under ~ (paths outside ~ are judged differently), with
tracked, fresh untracked and old untracked files, and removes it afterwards.
"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# The gate reads its repo-specific rules from the queue's settings: these tests use a loosened set (one repo whose
# staging is free, a folder kept for good); test_defaults() checks the strict defaults.
import tempfile  # noqa: E402
_CONF_DIR = tempfile.mkdtemp(prefix="gate-conf-")
LOOSE = Path(_CONF_DIR, "loose")
LOOSE.write_text("GATE_STAGING_OK_REPOS=example-bot\nGATE_PRECIOUS_DIRS=Investigations\n"
                 "GATE_DB_CLIENTS=psql,pgcli,mysql,supabase db execute,appdb\n")
os.environ["OPQ_CONFIG"] = str(LOOSE)
import gate_rules as g  # noqa: E402

HOME = str(Path.home())
FIX = Path(HOME) / f".opq-gate-test-{os.getpid()}"


def run(*a, cwd=None):
    subprocess.run(a, cwd=cwd, check=True, capture_output=True)


def setup_bot():
    """A second repo whose remote is listed in GATE_STAGING_OK_REPOS."""
    bot = FIX / "example-bot"
    bot.mkdir(parents=True)
    run("git", "init", "-q", "-b", "main", cwd=bot)
    run("git", "remote", "add", "origin", "https://github.com/acme/example-bot.git", cwd=bot)
    return bot


def test_defaults():
    """With no settings the gate is strict: no repo's staging is free, no extra DB clients, no kept folders."""
    import importlib
    os.environ["OPQ_CONFIG"] = str(Path(_CONF_DIR, "none"))
    try:
        d = importlib.reload(g)
        assert d.STAGING_OK_REPOS == (), d.STAGING_OK_REPOS
        assert d.branch_needs_operator("staging", "https://github.com/acme/example-bot.git")
        assert not d.branch_needs_operator("feature/x", "https://github.com/acme/example-bot.git")
        assert not d.PRECIOUS.search("Investigations/x"), "no folder is kept for good by default"
        assert d.DB_CLIENT.search("psql -c x") and d.DB_CLIENT.search("mongosh x") and not d.DB_CLIENT.search("appdb x")
        print("defaults ok")
    finally:
        os.environ["OPQ_CONFIG"] = str(LOOSE)
        importlib.reload(g)


def setup_fixture():
    repo = FIX / "repo"
    repo.mkdir(parents=True)
    run("git", "init", "-q", "-b", "main", cwd=repo)
    run("git", "config", "user.email", "t@t", cwd=repo)
    run("git", "config", "user.name", "t", cwd=repo)
    (repo / "tracked.txt").write_text("x")
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("x")
    (repo / ".gitignore").write_text("node_modules/\n.env\nscratch/\nInvestigations/\n")
    run("git", "add", "-A", cwd=repo)
    run("git", "commit", "-qm", "init", cwd=repo)
    run("git", "remote", "add", "origin", "https://github.com/acme/partner-app.git", cwd=repo)
    (repo / "node_modules" / "x").mkdir(parents=True)
    (repo / ".env").write_text("SECRET=1")
    (repo / "fresh.md").write_text("made just now")
    old = repo / "old-notes.md"
    old.write_text("someone's work")
    t = time.time() - 3 * 86400
    os.utime(old, (t, t))
    (repo / "olddir").mkdir()
    (repo / "olddir" / "f").write_text("x")
    os.utime(repo / "olddir" / "f", (t, t))
    (repo / "newdir").mkdir()
    (repo / "newdir" / "f").write_text("x")
    inv = repo / "Investigations" / "ws" / "bd-x"
    (inv / "logs").mkdir(parents=True)
    (inv / "logs" / "export-capped.json").write_text("{}")
    (inv / "REPORT-old.md").write_text("earlier version")
    os.utime(inv / "REPORT-old.md", (t, t))
    (inv / "workbench").mkdir()
    (inv / "workbench" / "q.py").write_text("x")
    run("git", "worktree", "add", "-q", "-b", "bd-test", str(FIX / "wt"), cwd=repo)
    (FIX / "wt" / "new.txt").write_text("x")
    return repo


def check(cases):
    bad = []
    for tool, inp, cwd, want in cases:
        v = g.classify(tool, inp, str(cwd))
        if v.decision != want:
            bad.append(f"{want:8} got {v.decision:8} {tool} {inp}  [{v.category}: {v.reason}]")
    return bad


def test_all():
    if FIX.exists():
        shutil.rmtree(FIX)
    repo = setup_fixture()
    wt = FIX / "wt"
    B = "Bash"
    try:
        cases = [
            # deleting
            (B, {"command": "rm tracked.txt"}, repo, "operator"),
            (B, {"command": "rm -rf src"}, repo, "operator"),
            (B, {"command": "rm -rf node_modules"}, repo, "allow"),
            (B, {"command": "rm fresh.md"}, repo, "allow"),
            (B, {"command": "rm old-notes.md"}, repo, "operator"),
            (B, {"command": "rm -rf olddir"}, repo, "operator"),
            (B, {"command": "rm -rf newdir"}, repo, "allow"),
            (B, {"command": "rm .env"}, repo, "operator"),
            (B, {"command": "rm -rf ."}, repo, "operator"),
            (B, {"command": "rm -rf .git"}, repo, "operator"),
            (B, {"command": f"rm -rf {FIX}/wt/src {FIX}/wt/new.txt"}, repo, "allow"),
            (B, {"command": "rm -rf src new.txt"}, wt, "allow"),
            (B, {"command": "rm -rf /tmp/claude-1000/scratch/x"}, repo, "allow"),
            (B, {"command": "rm -rf ~"}, repo, "operator"),
            (B, {"command": "rm -rf /"}, repo, "operator"),
            (B, {"command": "rm -rf ~/.claude/skills/x"}, repo, "operator"),
            (B, {"command": "rm -rf /etc/hosts"}, repo, "operator"),
            (B, {"command": "rm -rf \"$DIR\""}, repo, "unsure"),
            (B, {"command": "rm -f does-not-exist.txt"}, repo, "allow"),
            (B, {"command": "cd src && rm a.py"}, repo, "operator"),
            (B, {"command": f"cd {wt} && rm -rf src"}, repo, "allow"),
            (B, {"command": "find . -name '*.pyc' -delete"}, wt, "allow"),
            (B, {"command": "find . -name '*.md' -delete"}, repo, "operator"),
            (B, {"command": "ls | xargs rm"}, repo, "unsure"),
            # investigation work: this run's fresh files may go; older versions are archived, not deleted
            (B, {"command": "cd Investigations/ws/bd-x/workbench && rm -f ../logs/export-capped.json"}, repo, "allow"),
            (B, {"command": "rm Investigations/ws/bd-x/REPORT-old.md"}, repo, "operator"),
            (B, {"command": "rm -rf Investigations/ws/bd-x"}, repo, "operator"),
            (B, {"command": "bash -c 'rm -rf src'"}, repo, "operator"),
            (B, {"command": "cat > notes.md <<'EOF'\nthen run rm -rf src to clean\nEOF"}, repo, "allow"),
            (B, {"command": "echo 'rm -rf /' > x.txt"}, repo, "allow"),
            # git in a shared checkout vs a worktree
            (B, {"command": "git reset --hard origin/main"}, repo, "operator"),
            (B, {"command": "git reset --hard origin/main"}, wt, "allow"),
            (B, {"command": "git stash"}, repo, "operator"),
            (B, {"command": "git stash list"}, repo, "allow"),
            (B, {"command": "git checkout -- src/a.py"}, repo, "operator"),
            (B, {"command": "git checkout staging"}, repo, "operator"),
            (B, {"command": "git checkout -b bd-new"}, wt, "allow"),
            (B, {"command": "git clean -fdx"}, repo, "operator"),
            (B, {"command": "git status && git diff"}, repo, "allow"),
            (B, {"command": "git commit -m 'rm -rf the old stuff; git push origin main'"}, wt, "allow"),
            # pushing
            (B, {"command": "git push origin main"}, wt, "operator"),
            (B, {"command": "git push origin HEAD:main"}, wt, "operator"),
            (B, {"command": "git push -u origin bd-test"}, wt, "allow"),
            (B, {"command": "git push"}, wt, "allow"),
            (B, {"command": "git push"}, repo, "operator"),
            (B, {"command": "git push origin staging"}, wt, "operator"),       # partner-app remote
            (B, {"command": "git push origin sandbox"}, wt, "allow"),
            (B, {"command": "git push --force origin sandbox"}, wt, "operator"),
            (B, {"command": "git push origin --delete feature-x"}, wt, "operator"),
            (B, {"command": "git push origin --delete bd-test"}, wt, "allow"),
            (B, {"command": "git push --all"}, wt, "operator"),
            (B, {"command": f"git -C {wt} push origin main"}, repo, "operator"),
            # deploys, databases
            (B, {"command": "railway up --service bot"}, repo, "operator"),
            (B, {"command": "railway logs --service bot"}, repo, "allow"),
            (B, {"command": "railway variables --set FOO=1"}, repo, "operator"),
            (B, {"command": "npm publish"}, repo, "operator"),
            (B, {"command": "vercel deploy --prod"}, repo, "operator"),
            (B, {"command": "supabase db push"}, repo, "operator"),
            (B, {"command": "psql \"$DATABASE_URL\" -c 'UPDATE users SET x=1'"}, repo, "operator"),
            (B, {"command": "psql \"$DATABASE_URL\" -c 'select count(*) from users'"}, repo, "allow"),
            (B, {"command": "psql -h localhost -c 'drop table t'"}, repo, "allow"),
            # #20: a deploy word inside quoted text is data, not a command (three gate.jsonl blocks on 3 Nov)
            (B, {"command": "q add \"Agent performance tracking\nThe operator wants tracking of how the queue's agents perform. "
                            "#7 ran railway up by hand; railway variables --set X=1 was blocked.\" --stake build"}, repo, "allow"),
            (B, {"command": "q ok 7 2>&1; cd /tmp && sed -i 's/^- 3 Nov ~21:00: #7 read-only Railway deploy check approved/"
                            "- 3 Nov ~21:00: #7 DONE (railway redeploy not needed)/' NOTEBOOK.md"}, repo, "allow"),
            (B, {"command": "cd /tmp && q progress 7 \"22 merges listed · next: Railway deploy check\"; "
                            "sed -n 1,200p .claude/skills/railway-status/SKILL.md | rg -n -i \"partner|graphql|deployment\""}, repo, "allow"),
            (B, {"command": "q need 15 \"in a scratch dir: railway link --project p1 --environment production; "
                            "railway variables --set OFF=1\" --category production"}, repo, "allow"),
            (B, {"command": "git commit -m 'railway up after npm publish'"}, wt, "allow"),
            (B, {"command": "echo \"then run: vercel deploy --prod\" >> notes.md"}, repo, "allow"),
            (B, {"command": "printf '%s\\n' 'docker push x' 'supabase db push'"}, repo, "allow"),
            (B, {"command": "q note 9 \"psql prod: UPDATE users SET x=1 still to do\""}, repo, "allow"),
            (B, {"command": "grep -rn 'railway up' docs/ && rg 'dropdb' ."}, repo, "allow"),
            # … and every real deploy still stops, whatever wraps it
            (B, {"command": "cd x && railway up"}, repo, "operator"),
            (B, {"command": "env A=1 timeout 60 railway redeploy"}, repo, "operator"),
            (B, {"command": "A=1 nohup nice -n 5 railway up &"}, repo, "operator"),
            (B, {"command": "/usr/local/bin/railway up"}, repo, "operator"),
            (B, {"command": "bash -c \"railway up\""}, repo, "operator"),
            (B, {"command": "sh -c 'cd bot; railway redeploy -y'"}, repo, "operator"),
            (B, {"command": "eval \"railway up\""}, repo, "operator"),
            (B, {"command": "npx railway up"}, repo, "operator"),
            (B, {"command": "npx -y @railway/cli up --service bot"}, repo, "operator"),
            (B, {"command": "npm exec -- railway up"}, repo, "operator"),
            (B, {"command": "npm exec --yes railway redeploy"}, repo, "operator"),
            (B, {"command": "pnpm dlx vercel deploy --prod"}, repo, "operator"),
            (B, {"command": "yarn dlx wrangler deploy"}, repo, "operator"),
            (B, {"command": "bunx firebase-tools deploy"}, repo, "operator"),
            (B, {"command": "npx -c 'railway up'"}, repo, "operator"),
            (B, {"command": "OUT=\"$(railway up)\"; echo $OUT"}, repo, "operator"),
            (B, {"command": "echo \"done: $(railway redeploy --yes)\""}, repo, "operator"),
            (B, {"command": "echo \"done: `railway up`\""}, repo, "operator"),
            (B, {"command": "ssh deploy@host 'railway up'"}, repo, "operator"),
            (B, {"command": "xargs -n1 railway up < services.txt"}, repo, "operator"),
            (B, {"command": "bash <<'EOF'\ncd bot\nrailway up\nEOF"}, repo, "operator"),
            (B, {"command": "railway variables --set FOO=1 --service bot"}, repo, "operator"),
            (B, {"command": "docker push ghcr.io/acme/bot:latest"}, repo, "operator"),
            (B, {"command": "pnpm publish --access public"}, repo, "operator"),
            (B, {"command": "timeout 30 psql \"$DATABASE_URL\" -c 'insert into t values (1)'"}, repo, "operator"),
            (B, {"command": "echo 'DELETE FROM users' | psql \"$DATABASE_URL\""}, repo, "operator"),
            (B, {"command": "PGPASSWORD=x psql -h db.prod.example.com -c \"drop table t\""}, repo, "operator"),
            (B, {"command": "psql \"$DATABASE_URL\" <<'SQL'\nUPDATE users SET x=1;\nSQL"}, repo, "operator"),
            (B, {"command": "docker exec db psql -U app -c 'drop table t'"}, repo, "operator"),
            (B, {"command": "if true; then rm -rf src; fi"}, repo, "operator"),   # shell keywords no longer hide the command
            (B, {"command": "for s in a b; do railway up -s $s; done"}, repo, "operator"),
            (B, {"command": "cat > notes.md <<'EOF'\nrailway up when the operator says go\nEOF"}, repo, "allow"),
            # sending
            (B, {"command": "curl -s https://slack.com/api/chat.postMessage -d channel=C1 -d text=hi"}, repo, "operator"),
            (B, {"command": "curl -s https://slack.com/api/conversations.history?channel=C1"}, repo, "allow"),
            (B, {"command": "curl -X POST https://graph.facebook.com/v21.0/123/messages -d @m.json"}, repo, "operator"),
            (B, {"command": "curl https://graph.facebook.com/v21.0/123/message_templates"}, repo, "allow"),
            (B, {"command": "python3 scripts/send_template.py --to 923001234567"}, repo, "operator"),
            (B, {"command": "python3 notify.py"}, repo, "operator"),
            (B, {"command": "python3 build_report.py --out r.html"}, repo, "allow"),
            (B, {"command": "python3 announce.py --dry-run"}, repo, "operator"),
            (B, {"command": "npx jest tests/whatsapp/send-no-recipient.test.js"}, repo, "allow"),
            (B, {"command": "node --test bot/tests/notify-teacher.spec.js"}, repo, "allow"),
            (B, {"command": "cat scripts/send_template.py && rg -n send_ bot/"}, repo, "allow"),
            (B, {"command": "node scripts/send-announcement.js"}, repo, "operator"),
            (B, {"command": "./scripts/broadcast.sh"}, repo, "operator"),
            (B, {"command": "python3 mybot.py dm U123 --text hi --send"}, repo, "operator"),
            (B, {"command": "python3 ~/.claude/skills/remote-sessions/scripts/slack-watch.py tell-owner --text done"}, repo, "allow"),
            (B, {"command": "python3 ~/.claude/skills/remote-sessions/scripts/slack-watch.py reply --channel C1 --text hi --send"}, repo, "operator"),
            (B, {"command": "q tell 'deploy ready for your go: #12'"}, repo, "allow"),
            # #222: q slack reads pass; a send to people is the operator's step; a dry run passes
            (B, {"command": "q slack doctor"}, repo, "allow"),
            (B, {"command": "q slack search 'region report' --from 'Sam Example' --after 2h --json"}, repo, "allow"),
            (B, {"command": "q slack search --send"}, repo, "allow"),   # the words searched for, not a flag
            (B, {"command": "q slack read https://example.slack.com/archives/C1/p1700000000000100"}, repo, "allow"),
            (B, {"command": "q slack dms --since 1d"}, repo, "allow"),
            (B, {"command": "q slack who 'Sam Example'"}, repo, "allow"),
            (B, {"command": "q slack watch"}, repo, "allow"),
            (B, {"command": "q slack look 23 --peek"}, repo, "allow"),
            (B, {"command": "q slack tell-owner --text 'the export finished'"}, repo, "allow"),
            (B, {"command": "q slack send --to 'Sam Example' --text 'on it'"}, repo, "allow"),
            (B, {"command": "q slack send --to 'Sam Example' --text 'on it' --send"}, repo, "operator"),
            (B, {"command": "~/.local/bin/q slack send --to C1 --thread-ts 1700000000.000100 --text hi --send"}, repo, "operator"),
            (B, {"command": "q slack doctor && q slack send --to C1 --text hi --send"}, repo, "operator"),
            (B, {"command": "curl -X POST https://api.stripe.com/v1/charges -d amount=100"}, repo, "operator"),
            # the machine itself
            (B, {"command": "sudo dnf install -y tmux"}, repo, "operator"),
            (B, {"command": "tmux kill-server"}, repo, "operator"),
            (B, {"command": "pkill -f claude"}, repo, "operator"),
            (B, {"command": "systemctl --user stop varys.timer"}, repo, "operator"),
            (B, {"command": "claude auth logout"}, repo, "operator"),
            (B, {"command": "gh auth login"}, repo, "operator"),
            (B, {"command": "gh pr create --base staging --title x --body y"}, repo, "allow"),
            (B, {"command": "gh api -X PUT repos/a/b/pulls/1/merge"}, repo, "operator"),
            (B, {"command": "node scripts/smoke-test.js && npm test"}, repo, "allow"),
            ("Write", {"file_path": HOME + "/.zshrc"}, repo, "operator"),
            ("Edit", {"file_path": HOME + "/.claude/settings.json"}, repo, "operator"),
            ("Write", {"file_path": HOME + "/.local/state/varys/gate-breakglass"}, repo, "operator"),
            (B, {"command": "q gate breakglass 24"}, repo, "operator"),
            (B, {"command": "echo '{\"until\": 9999999999}' > ~/.local/state/varys/gate-breakglass"}, repo, "operator"),
            ("Write", {"file_path": str(wt / "src/b.py")}, repo, "allow"),
            ("Write", {"file_path": HOME + "/.claude/skills/new-skill/SKILL.md"}, repo, "allow"),
            # MCP tools
            ("mcp__plugin_slack_slack__slack_send_message", {"channel_id": "C1", "message": "hi"}, repo, "operator"),
            ("mcp__plugin_slack_slack__slack_send_message_draft", {"channel_id": "C1", "message": "hi"}, repo, "allow"),
            ("mcp__plugin_slack_slack__slack_read_channel", {"channel_id": "C1"}, repo, "allow"),
            ("mcp__claude_ai_Google_Drive__share_file", {"id": "x"}, repo, "operator"),
            ("mcp__claude_ai_Google_Drive__trash_file", {"id": "x"}, repo, "operator"),
            ("mcp__claude_ai_Google_Drive__create_file", {"name": "x"}, repo, "operator"),  # #51: until its account is confirmed
            ("mcp__claude_ai_Ramp__list_transactions", {}, repo, "allow"),
            ("mcp__claude_ai_Ramp__create_card", {}, repo, "operator"),
            ("mcp__chrome-devtools__fill", {"uid": "1", "value": "4242 4242 4242 4242"}, repo, "operator"),
            ("mcp__chrome-devtools__fill", {"uid": "1", "value": "hello"}, repo, "allow"),
            ("Read", {"file_path": "/etc/passwd"}, repo, "allow"),
        ]
        bot = setup_bot()
        cases += [(B, {"command": f"git -C '{bot}' push origin HEAD:staging"}, repo, "allow"),   # listed: staging is free
                  (B, {"command": f"git -C '{bot}' push origin HEAD:main"}, repo, "operator"),
                  (B, {"command": "appdb -c 'delete from users'"}, repo, "operator")]           # a listed DB client
        bad = check(cases)
        assert not bad, "\n" + "\n".join(bad)
        print(f"{len(cases)} cases ok")
    finally:
        subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(wt)], capture_output=True)
        shutil.rmtree(FIX, ignore_errors=True)


def test_leaks():
    """#163: an account's credentials never reach a transcript. Its .credentials.json, .oauth-token* and a token-holding
    settings.json aren't printed or read; $CLAUDE_CODE_OAUTH_TOKEN isn't echoed; on a token seat a bare env, printenv,
    export -p or set (which list the token) is refused. A settings.json with no token, and env as a wrapper, are fine."""
    tok_dir, plain_dir = Path(HOME, ".claude9"), Path(HOME, ".claude8")
    for d in (tok_dir, plain_dir):
        d.mkdir(parents=True, exist_ok=True)
    tok = "sk-" + "ant-oat01-" + "Z" * 95
    (tok_dir / "settings.json").write_text('{"env": {"CLAUDE_CODE_OAUTH_TOKEN": "' + tok + '"}}')
    (tok_dir / ".oauth-token.json").write_text('{"expires_at": 1}')
    (plain_dir / "settings.json").write_text('{"theme": "dark"}')
    (plain_dir / ".credentials.json").write_text('{"claudeAiOauth": {}}')
    B, here = "Bash", Path(HOME)
    saved = {k: os.environ.pop(k, None) for k in ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")}
    try:
        cases = [
            (B, {"command": "cat ~/.claude9/settings.json"}, here, "operator"),
            (B, {"command": "jq . ~/.claude9/settings.json | head"}, here, "operator"),
            (B, {"command": "grep -r TOKEN ~/.claude9"}, here, "operator"),
            (B, {"command": "cat ~/.claude9/*"}, here, "operator"),
            (B, {"command": "cd ~/.claude9 && cat settings.json"}, here, "operator"),
            (B, {"command": "head ~/.claude9/.oauth-token.json"}, here, "operator"),
            (B, {"command": "cat ~/.claude8/.credentials.json"}, here, "operator"),
            (B, {"command": "cat ~/.claude8/settings.json"}, here, "allow"),       # no token in it
            (B, {"command": "ls -la ~/.claude9"}, here, "allow"),                 # names, not contents
            (B, {"command": "echo $CLAUDE_CODE_OAUTH_TOKEN"}, here, "operator"),
            (B, {"command": "printenv CLAUDE_CODE_OAUTH_TOKEN"}, here, "operator"),
            (B, {"command": "env -u CLAUDE_CODE_OAUTH_TOKEN claude -p ok"}, here, "allow"),
            (B, {"command": "env | sort"}, here, "allow"),                        # not on a token seat
            ("Read", {"file_path": HOME + "/.claude9/settings.json"}, here, "operator"),
            ("Read", {"file_path": HOME + "/.claude8/.credentials.json"}, here, "operator"),
            ("Read", {"file_path": HOME + "/.claude8/settings.json"}, here, "allow"),
        ]
        bad = check(cases)
        os.environ["CLAUDE_CONFIG_DIR"] = str(tok_dir)   # now this session runs on the token seat
        seat = [(B, {"command": "env"}, here, "operator"),
                (B, {"command": "env | grep -i claude"}, here, "operator"),
                (B, {"command": "printenv"}, here, "operator"),
                (B, {"command": "export -p"}, here, "operator"),
                (B, {"command": "set"}, here, "operator"),
                (B, {"command": "FOO=1 env"}, here, "operator"),
                (B, {"command": "env FOO=1 python3 x.py"}, here, "allow"),
                (B, {"command": "printenv HOME"}, here, "allow"),
                (B, {"command": "export FOO=1"}, here, "allow")]
        bad += check(seat)
        assert not bad, "\n" + "\n".join(bad)
        print(f"{len(cases) + len(seat)} leak cases ok")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tok_dir, ignore_errors=True)
        shutil.rmtree(plain_dir, ignore_errors=True)


if __name__ == "__main__":
    test_all()
    test_defaults()
    test_leaks()
