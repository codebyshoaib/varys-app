# runner.ps1 — runs inside the Windows VM, at sign-in (tools/windows-vm.sh makes it start). It watches the shared folder
# (\\host.lan\Data, which is ~/.local/share/godfather-vm/shared on the PC) for jobs, so the Linux side can run PowerShell
# in the VM without anyone at its screen:
#   inbox\<id>.ps1  → run it → outbox\<id>.out (everything it printed) and outbox\<id>.rc (its exit code)
#   inbox\<id>.png  is not a job: a job named shot-<id>.ps1 takes a screenshot to outbox\<id>.png (see windows-vm.sh shot)
$share = "\\host.lan\Data"
foreach ($d in "inbox", "outbox", "work") { New-Item -ItemType Directory -Force -Path (Join-Path $share $d) | Out-Null }
"runner up $(Get-Date -Format s) as $env:USERNAME" | Set-Content (Join-Path $share "outbox\runner.up")
while ($true) {
  foreach ($job in (Get-ChildItem (Join-Path $share "inbox\*.ps1") -ErrorAction SilentlyContinue | Sort-Object Name)) {
    $id = $job.BaseName
    $work = Join-Path $share "work\$id.ps1"
    Move-Item $job.FullName $work -Force
    $out = Join-Path $share "outbox\$id.out"
    try {
      & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $work *> $out
      $rc = $LASTEXITCODE
    } catch { "runner: $_" | Add-Content $out; $rc = 99 }
    "$rc" | Set-Content (Join-Path $share "outbox\$id.rc")
  }
  Start-Sleep -Seconds 2
}
