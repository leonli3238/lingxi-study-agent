param(
    [string]$TaskName = "LingxiStudyAgent",
    [string]$BackupTaskName = "LingxiStudyAgentBackup",
    [string]$ListenHost = "0.0.0.0",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$RunScript = Join-Path $PSScriptRoot "run_server.ps1"
$BackupScript = Join-Path $PSScriptRoot "backup_db.ps1"
$PowerShell = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$CurrentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

$serverArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$RunScript`" -ListenHost `"$ListenHost`" -Port $Port"
$serverAction = New-ScheduledTaskAction -Execute $PowerShell -Argument $serverArgs -WorkingDirectory $Root
$serverTriggers = @(
    New-ScheduledTaskTrigger -AtStartup,
    New-ScheduledTaskTrigger -AtLogOn -User $CurrentUser
)
$serverSettings = New-ScheduledTaskSettingsSet `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $CurrentUser -LogonType S4U -RunLevel Highest
Register-ScheduledTask -TaskName $TaskName -Action $serverAction -Trigger $serverTriggers `
    -Settings $serverSettings -Principal $principal -Description "灵犀学伴 Web 服务守护进程" -Force | Out-Null

$backupArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$BackupScript`" -Keep 30"
$backupAction = New-ScheduledTaskAction -Execute $PowerShell -Argument $backupArgs -WorkingDirectory $Root
$backupTrigger = New-ScheduledTaskTrigger -Daily -At "02:00"
$backupSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName $BackupTaskName -Action $backupAction -Trigger $backupTrigger `
    -Settings $backupSettings -Principal $principal -Description "灵犀学伴 SQLite 每日在线备份" -Force | Out-Null

$CollectorTaskName = "$TaskName-Collector"
$CollectorScript = Join-Path $PSScriptRoot "run_collector.ps1"
$collectorArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$CollectorScript`" -Days 1 -Students 12 -Seed 42"
$collectorAction = New-ScheduledTaskAction -Execute $PowerShell -Argument $collectorArgs -WorkingDirectory $Root
$collectorTrigger = New-ScheduledTaskTrigger -Daily -At "22:00"
$collectorSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $CollectorTaskName -Action $collectorAction -Trigger $collectorTrigger `
    -Settings $collectorSettings -Principal $principal -Description "灵犀学伴 每日真实场景数据采集（追加当天作答）" -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName
Write-Output "已注册并启动任务：$TaskName"
Write-Output "已注册每日备份任务：$BackupTaskName"
Write-Output "已注册每日数据采集任务：$CollectorTaskName"

