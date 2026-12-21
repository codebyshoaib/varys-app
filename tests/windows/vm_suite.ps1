# vm_suite.ps1 — the Windows checks of #263 step 2, run inside the VM by tools/windows-vm.sh run. One line each: PASS or FAIL.
# A throwaway profile (a fresh user folder via USERPROFILE/HOME/APPDATA), never the VM's own; a stand-in claude (the fake
# in tests/fakes) so nothing signs in. Real Claude Code and Remote Control are checked by hand after one sign-in.
$ErrorActionPreference = "Continue"
$script:fails = 0
function Check($name, $ok, $detail = "") { if ($ok) { "PASS  $name" } else { $script:fails++; "FAIL  $name  $detail" } }
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User") }
Refresh-Path
$pkg = "C:\gf\pkg"
$prof = "C:\gf\profile"
if (Test-Path $prof) { Remove-Item -Recurse -Force $prof }
New-Item -ItemType Directory -Force $prof, "$prof\.claude", "$prof\src", "$prof\AppData\Roaming", "$prof\AppData\Local" | Out-Null
$env:USERPROFILE = $prof; $env:HOME = $prof; $env:APPDATA = "$prof\AppData\Roaming"; $env:LOCALAPPDATA = "$prof\AppData\Local"
'{"claudeAiOauth": {"accessToken": "fake", "refreshToken": "fake", "expiresAt": 9999999999999}}' | Set-Content "$prof\.claude\.credentials.json"
'{"oauthAccount": {"emailAddress": "tester@example.com"}}' | Set-Content "$prof\.claude.json"
New-Item -ItemType Directory -Force C:\gf\fakebin | Out-Null
"@echo off`r`npython `"$pkg\tests\fakes\claude`" %*`r`n" | Set-Content -Encoding ascii C:\gf\fakebin\claude.cmd
$env:Path = "C:\gf\fakebin;$env:Path"
"@@@ answers"
"NAME=Sam`nACCOUNTS=main=~/.claude`nPROJECTS=~/src`nSTART=off`nREMOTE=off`nAPP_ICON=on`nAPP_AUTOSTART=off`nLOCKSCREEN=off" | Set-Content "$prof\answers"

"@@@ setup.ps1 -Plan"
$plan = & powershell -NoProfile -ExecutionPolicy Bypass -File "$pkg\setup.ps1" -Plan -Answers "$prof\answers" -Yes 2>&1 | Out-String
$plan
Check "plan runs" ($LASTEXITCODE -eq 0 -or $plan -match "nothing changed")

"@@@ setup.ps1 (install)"
$out = & powershell -NoProfile -ExecutionPolicy Bypass -File "$pkg\setup.ps1" -Answers "$prof\answers" -Yes 2>&1 | Out-String
$out
Check "install exits 0" ($LASTEXITCODE -eq 0)
$py = "$env:LOCALAPPDATA\Varys\venv\Scripts\python.exe"
Check "venv has pyte" ((Test-Path $py) -and ((& $py -c "import pyte; print('ok')" 2>&1) -match "ok"))
Check "launchers are there" ((Test-Path "$prof\.local\bin\q.cmd") -and (Test-Path "$prof\.local\bin\rc-new.cmd"))
Check "current is a junction" ((Get-Item "$prof\.local\share\godfather\app\current").LinkType -eq "Junction")
$t = & schtasks /Query /TN "\Varys\Dispatch" /FO LIST /V 2>&1 | Out-String
$t
Check "Dispatch task registered, Ready" ($t -match "Status:\s+Ready")
$d = & schtasks /Query /TN "\Varys\Dashboard" /FO LIST /V 2>&1 | Out-String
Check "Dashboard task registered" ($d -match "Dashboard")

"@@@ the tick from Task Scheduler"
& schtasks /Run /TN "\Varys\Dispatch" | Out-Null
Start-Sleep -Seconds 20
$t2 = & schtasks /Query /TN "\Varys\Dispatch" /FO LIST /V 2>&1 | Out-String
Check "Dispatch ran (last result 0)" ($t2 -match "Last Result:\s+0")

"@@@ the gate refuses (Windows' own commands)"
$gate = "$prof\.local\share\godfather\app\current\skills\godfather\scripts\gate_rules.py"
foreach ($c in @('Remove-Item -Recurse -Force ~\src', 'cmd /c rd /s /q C:\Users\x\src', 'powershell -EncodedCommand SQBFAFgA')) {
  $j = (@{ tool_name = "PowerShell"; tool_input = @{ command = $c } } | ConvertTo-Json -Compress)
  $r = $j | & $py "$prof\.local\share\godfather\app\current\skills\godfather\scripts\q-gate" pretool 2>&1 | Out-String
  Check "gate does not allow: $c" ($r -match "deny|ask|block|operator" -or $LASTEXITCODE -ne 0) $r
}

"@@@ sessions through the bg backend (the stand-in claude)"
$env:SESSIONS_BACKEND = "bg"
$s = & $py "$pkg\skills\session-tools\scripts\sessions.py" version 2>&1 | Out-String
$s
"@@@ done"
if ($script:fails -eq 0) { "ALL PASS" } else { "$($script:fails) FAILED" }
exit $script:fails
