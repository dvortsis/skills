#requires -Version 7.0
param([switch]$Schedule)
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'sync-skills.ps1'
& $script -Offline
if (!$Schedule) { return }

$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute (Get-Process -Id $PID).Path -Argument (
    '-WindowStyle Hidden -NonInteractive -NoProfile -File "{0}"' -f $script
)
$login = New-ScheduledTaskTrigger -AtLogOn -User $user
$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Hours 6)
$options = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 15) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'Dvortsis-Skills-Sync' -Action $action -Trigger $login,$repeat -Principal $principal -Settings $options -Force
