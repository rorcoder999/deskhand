<#
Registers (or with -Uninstall removes) a Task Scheduler entry that starts
Deskhand when you log on to Windows. Runs as you, no admin rights needed.

  powershell -ExecutionPolicy Bypass -File install_autostart.ps1
  powershell -ExecutionPolicy Bypass -File install_autostart.ps1 -Uninstall
#>
param([switch]$Uninstall)

$TaskName = 'Deskhand'
$Root = $PSScriptRoot

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed the $TaskName autostart task."
    return
}

$action = New-ScheduledTaskAction -Execute (Join-Path $Root '.venv\Scripts\pythonw.exe') `
    -Argument '-m app.main' -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Deskhand: control this laptop from Telegram' -Force | Out-Null
Write-Output "Registered ${TaskName}: starts at logon. Start it now with: Start-ScheduledTask $TaskName"
