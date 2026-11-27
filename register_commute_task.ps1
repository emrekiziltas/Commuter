# Hafta ici her gun $At saatinde commute_logger.py'yi baslatan zamanlanmis gorev olusturur.
# Script 07:40'a kadar bekler, 07:40-08:05 arasi dakikada bir olcer (pencere disinda baslarsa 1 canli olcum alip cikar).
# Calistirma: .\register_commute_task.ps1 -At 07:35     (kaldirmak icin: .\register_commute_task.ps1 -Remove)
param(
    [switch]$Remove,
    [string]$TaskName = "CommuteLogger",
    [string]$At = "07:35",
    [string]$ExtraArgs = ""
)

$taskName = $TaskName

if ($Remove) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "Gorev silindi: $taskName"
    exit 0
}

$py = "C:\Users\ek675\PycharmProjects\EK675\.venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $py)) { $py = (Get-Command python).Source }
$script = Join-Path $PSScriptRoot "commute_logger.py"

$action   = New-ScheduledTaskAction -Execute $py -Argument ("-u `"$script`" " + $ExtraArgs) -WorkingDirectory $PSScriptRoot
$trigger  = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $At
$settings = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host "Gorev olusturuldu: $taskName (Pzt-Cum $At)"
Write-Host "Test icin: Start-ScheduledTask -TaskName $taskName"
