@echo off
rem Runs once, as the last step of the VM's unattended install (dockur/windows runs /oem/install.bat).
rem It makes runner.ps1 start at every sign-in, in the signed-in user's own session (so a screenshot sees the desktop).
schtasks /Create /TN GodfatherVmRunner /SC ONLOGON /RL HIGHEST /F /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File \\host.lan\Data\runner.ps1"
