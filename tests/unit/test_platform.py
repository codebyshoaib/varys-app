#!/usr/bin/env python3
"""opq_platform on both systems. Linux: against this machine (/proc). macOS: OPQ_PLATFORM=darwin with stand-in
sysctl / vm_stat / ps / pgrep / ioreg / security / launchctl / caffeinate on the PATH, printing what a Mac prints.
(The macOS CI job runs the same file on a real Mac, where the stand-ins aren't used.)"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills/varys/scripts"
fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


def probe(platform: str, code: str, path: str | None = None) -> dict:
    env = {**os.environ, "OPQ_PLATFORM": platform}
    if path:
        env["PATH"] = f"{path}:{env['PATH']}"
    r = subprocess.run([sys.executable, "-c", f"import sys, json; sys.path.insert(0, {str(SCRIPTS)!r}); import opq_platform as p\n{code}"],
                       capture_output=True, text=True, env=env, timeout=60)
    if r.returncode:
        print(r.stderr)
    return json.loads(r.stdout or "null")


real_darwin = sys.platform == "darwin"

# ── this machine (Linux, or the CI's Mac) ──
here = probe("darwin" if real_darwin else "linux", "print(json.dumps({'mem': p.meminfo(), 'kids': p.children(str(__import__('os').getppid())), "
             "'rss': p.rss_kb(str(__import__('os').getpid())), 'press': p.pressure()}))")
check("memory: a total and what's available", here["mem"].get("MemTotal", 0) > 0 and 0 <= here["mem"].get("MemAvailable", -1) <= here["mem"]["MemTotal"], True)
check("a process has children (the probe is one)", len(here["kids"]) >= 1, True)
check("resident memory of a process", here["rss"] > 0, True)

if not real_darwin:
    # ── macOS, with stand-ins ──
    T = Path(tempfile.mkdtemp(prefix="plat-"))
    tools = {
        "sysctl": """case "$*" in
  "-n hw.memsize") echo 17179869184 ;;
  "-n vm.swapusage") echo "total = 2048.00M  used = 512.00M  free = 1536.00M  (encrypted)" ;;
  "-n kern.memorystatus_vm_pressure_level") cat "$(dirname "$0")/level" ;;
esac""",
        "vm_stat": """cat <<'X'
Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               65536.
Pages active:                            300000.
Pages inactive:                          131072.
Pages speculative:                        32768.
Pages purgeable:                           8192.
X""",
        "ps": """case "$*" in
  "-o rss= -p "*) echo " 204800" ;;
  "-o tty= -p "*) echo "ttys004" ;;
  "-o comm= -p "*) echo "/usr/bin/caffeinate" ;;
  "-A -o pid= -o ppid=") printf '  111     1\n  222     1\n  333   111\n' ;;
esac""",
        "ioreg": """echo '    | |   "HIDIdleTime" = 4200000000000'""",
        "security": """[ "$3" = "Claude Code-credentials" ] && echo '{"claudeAiOauth": {"accessToken": "kc-token", "expiresAt": 1}}' || exit 44""",
        "launchctl": """[ "$2" = local.varys.dispatch ] && echo '{ "Label" = "local.varys.dispatch"; }'; exit 0""",
        "caffeinate": "exec sleep 30",
    }
    for name, body in tools.items():
        f = T / name
        f.write_text("#!/usr/bin/env bash\n" + body + "\n")
        f.chmod(0o755)
    (T / "level").write_text("1\n")
    home = T / "home"
    (home / ".claude").mkdir(parents=True)
    mac = probe("darwin", f"""from pathlib import Path
st = Path({str(T)!r}) / 'state'
out = {{'mem': p.meminfo(), 'press': p.pressure({{'PSI_LAUNCH': '10', 'PSI_CRITICAL': '25'}}), 'kids': p.children('1'),
       'rss': p.rss_kb('1'), 'tty': p.tty_of('1'), 'idle': p.idle_seconds(), 'lock': p.screen_locked('x'),
       'creds': p.oauth_credentials({str(home / '.claude')!r}, Path({str(home)!r})),
       'creds2': p.oauth_credentials({str(home / '.claude2')!r}, Path({str(home)!r})),
       'svc': p.service_state('timer'), 'svc2': p.service_state('dashboard'), 'guards': p.machine_guards(),
       'kc2': p.keychain_service({str(home / '.claude2')!r}, Path({str(home)!r}))}}
p.awake_start(st)
out['awake_on'] = p.awake_active(st)
p.awake_stop(st)
out['awake_off'] = p.awake_active(st)
print(json.dumps(out))""", str(T))
    check("mac: total memory from hw.memsize (16 GiB)", round(mac["mem"]["MemTotal"], 1), 16.0)
    check("mac: available = free + inactive + speculative + purgeable pages", round(mac["mem"]["MemAvailable"], 3),
          round((65536 + 131072 + 32768 + 8192) * 16384 / 1024 ** 3, 3))
    check("mac: swap from vm.swapusage", (mac["mem"]["SwapTotal"], mac["mem"]["SwapFree"]), (2.0, 1.5))
    check("mac: normal pressure reads as none", mac["press"]["some"]["avg60"], 0.0)
    (T / "level").write_text("2\n")
    warn = probe("darwin", "print(json.dumps(p.pressure({'PSI_LAUNCH': '10', 'PSI_CRITICAL': '25'})))", str(T))
    check("mac: warn pressure reaches the launch line", (warn["some"]["avg60"], warn["full"]["avg10"]), (10.0, 0.0))
    (T / "level").write_text("4\n")
    crit = probe("darwin", "print(json.dumps(p.pressure({'PSI_LAUNCH': '10', 'PSI_CRITICAL': '25'})))", str(T))
    check("mac: critical pressure reaches the pause line", crit["full"]["avg10"], 25.0)
    check("mac: children from ps (pid, ppid)", mac["kids"], ["111", "222"])
    check("mac: rss from ps", mac["rss"], 204800)
    check("mac: tty from ps", mac["tty"], "/dev/ttys004")
    check("mac: idle from ioreg (70 min)", mac["idle"], 4200.0)
    check("mac: no lock signal", mac["lock"], None)
    check("mac: the default account's login from the Keychain", mac["creds"].get("accessToken"), "kc-token")
    check("mac: another account's Keychain item carries a hash of its folder", mac["kc2"].startswith("Claude Code-credentials-") and len(mac["kc2"]) == 32, True)
    check("mac: no item, no login", mac["creds2"], {})
    check("mac: launchd agent loaded → active", (mac["svc"], mac["svc2"]), ("active", "inactive"))
    check("mac: no Linux machine guards", mac["guards"], {"watchdog": None, "earlyoom": None, "oomd": None})
    check("mac: caffeinate holds sleep off, then lets go", (mac["awake_on"], mac["awake_off"]), (True, False))

    # opq on a Mac: presence by idle time; usage reads the Keychain login
    os.environ.update(OPQ_PLATFORM="darwin", PATH=f"{T}:{os.environ['PATH']}")
    r = subprocess.run([sys.executable, "-c", f"""import sys; sys.path.insert(0, {str(SCRIPTS)!r})
import os; os.environ['OPQ_CONFIG'] = {str(T / 'config')!r}; os.environ['OPQ_STATE'] = {str(T / 'st')!r}
import opq
print(opq.presence()[1])
print(opq.resources()['mem_total_gb'])"""], capture_output=True, text=True, env={**os.environ, "HOME": str(home)})
    lines = r.stdout.splitlines()
    check("mac: away after 70 idle minutes", bool(lines) and "no keyboard or mouse for 70 min" in lines[0], True)
    check("mac: opq.resources reads the Mac's memory", lines[1:2], ["16.0"])

# ── #57: can this computer cap a session's memory? (systemd user manager + the memory controller delegated) ──
if not real_darwin:
    mac_caps = probe("darwin", "print(json.dumps(p.cgroup_caps()))", str(T))
    check("mac: no session caps (no cgroups), and why", (mac_caps["available"], "macOS" in mac_caps["why"]), (False, True))
    check("mac: swap is on disk", probe("darwin", "print(json.dumps(p.swap_kind()))", str(T)), "disk")
    CG = Path(tempfile.mkdtemp(prefix="cg-"))
    um = CG / f"user.slice/user-{os.getuid()}.slice/user@{os.getuid()}.service"
    um.mkdir(parents=True)
    (um / "cgroup.subtree_control").write_text("cpu io pids\n")
    run = Path(tempfile.mkdtemp(prefix="run-"))
    (run / "systemd").mkdir()
    (run / "systemd" / "private").write_text("")
    env_code = f"import os; os.environ.update(OPQ_CGROUP_ROOT={str(CG)!r}, XDG_RUNTIME_DIR={str(run)!r})\n"
    nomem = probe("linux", env_code + "print(json.dumps(p.cgroup_caps()))")
    check("linux without the memory controller delegated: no caps, and why", (nomem["available"], "memory" in nomem["why"]), (False, True))
    (um / "cgroup.subtree_control").write_text("cpu io memory pids\n")
    yes = probe("linux", env_code + "print(json.dumps(p.cgroup_caps()))")
    check("linux with a user manager and memory delegated: caps", yes["available"], True)
    (run / "systemd" / "private").unlink()
    nouser = probe("linux", env_code + "print(json.dumps(p.cgroup_caps()))")
    check("linux without a systemd user manager: no caps, and why", (nouser["available"], "user manager" in nouser["why"]), (False, True))
    check("OPQ_CAPS=off forces none", probe("linux", "import os; os.environ['OPQ_CAPS']='off'\nprint(json.dumps(p.cgroup_caps()['available']))"), False)
    # #70: the queue slice's own stalls, so the guard can leave out what the queue's caps cause
    sl = um / "varys.slice" / "varys-queue.slice"
    sl.mkdir(parents=True)
    (sl / "memory.current").write_text("1000\n")
    (sl / "memory.pressure").write_text("some avg10=12.00 avg60=50.50 avg300=17.60 total=1\nfull avg10=29.00 avg60=20.00 avg300=6.00 total=1\n")
    (sl / "memory.events").write_text("low 0\nhigh 659983\nmax 0\noom 0\noom_kill 0\n")
    rel = "/" + str(sl.relative_to(CG))
    got = probe("linux", env_code + f"print(json.dumps(p.read_cgroup({rel!r})))")
    check("linux: a slice's own memory pressure (some / full, 10 s and 60 s)",
          (got or {}).get("pressure", {}).get("full", {}).get("avg10"), 29.0)
    check("… its 60 s share", (got or {}).get("pressure", {}).get("some", {}).get("avg60"), 50.5)
    check("… and how often its slow line held it back", (got or {}).get("events", {}).get("high"), 659983)
    (sl / "memory.pressure").unlink()
    got = probe("linux", env_code + f"print(json.dumps(p.read_cgroup({rel!r})))")
    check("linux: a cgroup without memory.pressure reads as none", (got or {}).get("pressure"), {})
    psi = Path(tempfile.mkdtemp(prefix="psi-")) / "memory"
    psi.write_text("some avg10=40.00 avg60=52.50 avg300=16.00 total=1\nfull avg10=30.00 avg60=21.00 avg300=6.00 total=1\n")
    got = probe("linux", f"import os; os.environ['OPQ_PSI']={str(psi)!r}\nprint(json.dumps(p.pressure()))")
    check("linux: OPQ_PSI stands in for /proc/pressure/memory (tests)", ((got or {}).get("some", {}).get("avg60"), (got or {}).get("full", {}).get("avg10")), (52.5, 30.0))
    sw = Path(tempfile.mkdtemp(prefix="sw-")) / "swaps"
    sw.write_text("Filename\tType\tSize\tUsed\tPriority\n/dev/zram0  partition\t8388604\t0\t100\n")
    check("linux: zram swap is RAM", probe("linux", f"print(json.dumps(p.swap_kind({str(sw)!r})))"), "zram")
    sw.write_text("Filename\tType\tSize\tUsed\tPriority\n/swapfile  file\t8388604\t0\t-2\n")
    check("linux: a swap file is disk", probe("linux", f"print(json.dumps(p.swap_kind({str(sw)!r})))"), "disk")
    sw.write_text("Filename\tType\tSize\tUsed\tPriority\n")
    check("linux: no swap", probe("linux", f"print(json.dumps(p.swap_kind({str(sw)!r})))"), "")
    got = probe("linux", f"import os; os.environ['PATH']='/nonexistent'; from pathlib import Path; st=Path({str(sw.parent)!r})\n"
                "p.awake_start(st); on=p.awake_active(st); p.awake_stop(st); print(json.dumps(on))")
    check("linux: without systemd, keep-awake does nothing and breaks nothing", got, False)

print(f"{fails} failure(s)" if fails else "platform ok")
sys.exit(1 if fails else 0)
