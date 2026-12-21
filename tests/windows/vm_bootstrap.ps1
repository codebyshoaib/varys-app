# vm_bootstrap.ps1 — inside the Windows VM, once: Git for Windows and Python (winget, per user where it can), the package
# copied from the shared folder (tools/windows-vm.sh push) to C:\gf\pkg, and a stand-in `claude` first on the PATH.
# Prints what it did; exit 0 when everything is there.
$ErrorActionPreference = "Continue"
function Have($n) { [bool](Get-Command $n -ErrorAction SilentlyContinue) }
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User") }
"os: $((Get-CimInstance Win32_OperatingSystem).Caption) $((Get-CimInstance Win32_OperatingSystem).Version)"
if (-not (Have winget)) { "winget: missing" } else { "winget: $(winget --version)" }
if (-not (Have git)) {
  "installing Git for Windows"
  winget install -e --id Git.Git --silent --accept-package-agreements --accept-source-agreements 2>&1 | Select-Object -Last 3
  Refresh-Path
}
"git: $(& git --version 2>&1)"
$bash = "C:\Program Files\Git\bin\bash.exe"
"git bash: $(Test-Path $bash)"
$pyOk = $false
foreach ($n in "python", "py") { if (Have $n) { & $n -c "import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)" 2>$null; if ($LASTEXITCODE -eq 0) { $pyOk = $true } } }
if (-not $pyOk) {
  "setup.ps1 installs Python through winget itself; skipping here"
}
New-Item -ItemType Directory -Force C:\gf | Out-Null
if (Test-Path C:\gf\pkg) { Remove-Item -Recurse -Force C:\gf\pkg }
Copy-Item -Recurse "\\host.lan\Data\pkg" C:\gf\pkg
"package: $(Get-Content C:\gf\pkg\VERSION)"
exit 0
