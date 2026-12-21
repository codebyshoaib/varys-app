<#
.SYNOPSIS
  Install, update or remove Varys on Windows 11, natively (no WSL). EXPERIMENTAL in 0.10.

.DESCRIPTION
  A thin front for the same Python setup the other systems run: it finds Python 3.9+ (installing it with winget when
  there is none), keeps Varys's own virtual environment (the screen reader for Claude Code's sessions, `pyte`, lives
  there and nowhere else), then runs skills\godfather\scripts\godfather_setup.py in it.

  .\setup.ps1 -Plan             say what it would do; change nothing (installs nothing, not even Python)
  .\setup.ps1                   install or update (asks a few questions)
  .\setup.ps1 -Answers FILE     the same, answers from FILE (KEY=value lines)
  .\setup.ps1 -Node             make this PC a node of another Varys
  .\setup.ps1 -Status | -Uninstall

  It is not code-signed, so run it as:  powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Plan
  (Windows may ask once about a file from the internet: Unblock-File .\setup.ps1 clears that.)
  Needs: Windows 11, Git for Windows (Claude Code runs its commands in Git Bash) and Claude Code signed in with a
  claude.ai account. Its scheduled tasks run while you are signed in.
#>
[CmdletBinding()]
param(
  [switch]$Plan, [switch]$Node, [switch]$Uninstall, [switch]$Status, [switch]$Preflight, [switch]$Yes,
  [string]$Answers = ""
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $here "skills\godfather\scripts\godfather_setup.py"
$venvDir = Join-Path $env:LOCALAPPDATA "Varys\venv"
$venvPy = Join-Path $venvDir "Scripts\python.exe"
$env:PYTHONUTF8 = "1"   # the setup prints arrows and dots

function Say($t) { Write-Host "`n• $t" }
function Note($t) { Write-Host "    $t" }

function Find-Python {
  # a Python that is 3.9 or newer, not the Microsoft Store's stand-in (it opens the Store instead of running)
  $cands = @()
  foreach ($n in @("py", "python", "python3")) {
    $c = Get-Command $n -ErrorAction SilentlyContinue
    if ($c -and $c.Source -notmatch "WindowsApps") { $cands += ,@($c.Source, $(if ($n -eq "py") { @("-3") } else { @() })) }
  }
  foreach ($d in (Get-ChildItem "$env:LOCALAPPDATA\Programs\Python" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
    $p = Join-Path $d.FullName "python.exe"; if (Test-Path $p) { $cands += ,@($p, @()) }
  }
  foreach ($c in $cands) {
    try {
      & $c[0] @($c[1]) -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" 2>$null
      if ($LASTEXITCODE -eq 0) { return $c }
    } catch { }
  }
  return $null
}

$py = Find-Python
if (-not $py) {
  Say "Python 3.9 or newer"
  if ($Plan) {
    Note "not found: it would run  winget install -e --id Python.Python.3.12  (a plan installs nothing, so the Python setup below can't run here)"
    exit 0
  }
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Write-Error "Python 3.9+ isn't installed and winget isn't here to install it. Get Python from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this again."
  }
  Note "installing Python 3.12 with winget (a per-user install, no administrator needed)"
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  $py = Find-Python
  if (-not $py) { Write-Error "Python was installed but isn't found yet: open a new PowerShell window and run this again." }
}

$runPy = $py
if ($Plan -or $Status -or $Preflight) {
  # reading only: no venv made. The venv's Python is used when it is there, so it sees the same modules the install will.
  if (Test-Path $venvPy) { $runPy = @($venvPy, @()) }
} elseif ($Uninstall) {
  if (Test-Path $venvPy) { $runPy = @($venvPy, @()) }
} else {
  Say "Varys's own Python environment: $venvDir"
  if (-not (Test-Path $venvPy)) {
    Note "creating it"
    & $py[0] @($py[1]) -m venv $venvDir
  } else { Note "already there" }
  Note "pyte (reads Claude Code's screen; LGPL-3, installed from PyPI, not bundled)"
  & $venvPy -m pip install --quiet --disable-pip-version-check pyte
  if ($LASTEXITCODE -ne 0) { Write-Error "pip couldn't install pyte (offline? a proxy?). Fix that and run this again." }
  $runPy = @($venvPy, @())
}

$args2 = @($script)
if ($Plan) { $args2 += "--plan" }
if ($Node) { $args2 += "--node" }
if ($Uninstall) { $args2 += "--uninstall" }
if ($Status) { $args2 += "--status" }
if ($Preflight) { $args2 += "--preflight" }
if ($Yes) { $args2 += "--yes" }
if ($Answers) { $args2 += @("--answers", $Answers) }
& $runPy[0] @($runPy[1]) @args2
$code = $LASTEXITCODE

if ($Uninstall -and $code -eq 0 -and -not $Plan -and (Test-Path (Join-Path $env:LOCALAPPDATA "Varys"))) {
  Say "Varys's own Python environment: remove"
  Remove-Item -Recurse -Force (Join-Path $env:LOCALAPPDATA "Varys") -ErrorAction SilentlyContinue
}
exit $code
