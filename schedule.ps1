[CmdletBinding()]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'JobPilot-India-Daily'
$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$owner = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($existing -and ($existing.Actions.Execute -ne $python -or $existing.Actions.Arguments -ne '-m jobpilot.daily tick')) {
    throw 'The existing task belongs to a different installation.'
}
if ($Remove) {
    if ($existing) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
    return
}
if (-not (Test-Path -LiteralPath $python)) { throw 'Run uv sync --locked first.' }
if ((Get-TimeZone).Id -ne 'India Standard Time') { throw 'This Windows trigger requires the India Standard Time system timezone.' }
$action = New-ScheduledTaskAction -Execute $python -Argument '-m jobpilot.daily tick' -WorkingDirectory $PSScriptRoot
$time = if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'private\aws.enabled')) { '09:20' } else { '09:00' }
$daily = New-ScheduledTaskTrigger -Daily -At $time
$login = New-ScheduledTaskTrigger -AtLogOn -User $owner
$principal = New-ScheduledTaskPrincipal -UserId $owner -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 45) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Description 'Check public India internship boards. Pause and resume in JobPilot.' -Action $action -Trigger @($daily,$login) -Principal $principal -Settings $settings -Force
