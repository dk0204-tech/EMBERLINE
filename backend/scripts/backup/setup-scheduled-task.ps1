<#
.SYNOPSIS
    Set up Windows Task Scheduler for daily Emberline backups.

.DESCRIPTION
    This script creates a scheduled task for daily database backups.
    By default, it runs in dry-run mode and only shows what would be done.
    Use -Execute to actually create the task.

.PARAMETER Execute
    Actually create the scheduled task. Without this flag, only shows the plan.

.PARAMETER TaskName
    Name of the scheduled task. Default: "Emberline-Daily-Backup"

.PARAMETER BackupTime
    Time of day to run the backup. Default: "02:00"

.PARAMETER OutputDir
    Backup output directory. Default: C:\Users\<username>\Emberline-Backups

.EXAMPLE
    .\setup-scheduled-task.ps1                    # Dry run
    .\setup-scheduled-task.ps1 -Execute            # Create the task
    .\setup-scheduled-task.ps1 -Execute -BackupTime "03:00"
#>

param(
    [switch]$Execute,
    [string]$TaskName = "Emberline-Daily-Backup",
    [string]$BackupTime = "02:00",
    [string]$OutputDir = "$env:USERPROFILE\Emberline-Backups"
)

$ErrorActionPreference = "Stop"

function Write-Status {
    param([string]$Message, [string]$Level = "INFO")
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $color = switch ($Level) {
        "ERROR"   { "Red" }
        "WARN"    { "Yellow" }
        "SUCCESS" { "Green" }
        default   { "White" }
    }
    Write-Host "[$timestamp] [$Level] $Message" -ForegroundColor $color
}

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$backupScript = Join-Path $scriptDir "backup-postgres.ps1"

Write-Status "Emberline Scheduled Task Setup"
Write-Status "Task name: $TaskName"
Write-Status "Backup time: $BackupTime daily"
Write-Status "Backup script: $backupScript"
Write-Status "Output directory: $OutputDir"

if (-not (Test-Path $backupScript)) {
    Write-Status "Backup script not found: $backupScript" "ERROR"
    exit 1
}

# Build the action
$psExe = (Get-Command powershell.exe).Source
$actionArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$backupScript`" -OutputDir `"$OutputDir`""
$action = New-ScheduledTaskAction -Execute $psExe -Argument $actionArgs

# Build the trigger
$trigger = New-ScheduledTaskTrigger -Daily -At $BackupTime

# Build settings
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RunOnlyIfNetworkAvailable

# Build principal (run as current user)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

if ($Execute) {
    Write-Status "Creating scheduled task..." "WARN"
    try {
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force
        Write-Status "Scheduled task '$TaskName' created successfully." "SUCCESS"
        Write-Status "The task will run daily at $BackupTime."
        Write-Status "To verify: Open Task Scheduler and look for '$TaskName'."
    } catch {
        Write-Status "Failed to create scheduled task: $_" "ERROR"
        exit 1
    }
} else {
    Write-Status ""
    Write-Status "=== DRY RUN ===" "WARN"
    Write-Status "No task was created. Use -Execute to create the scheduled task."
    Write-Status ""
    Write-Status "Task details:"
    Write-Status "  Name: $TaskName"
    Write-Status "  Action: $psExe $actionArgs"
    Write-Status "  Trigger: Daily at $BackupTime"
    Write-Status "  User: $env:USERDOMAIN\$env:USERNAME"
    Write-Status "  Settings: Allow on battery, start when available, require network"
    Write-Status ""
    Write-Status "To create the task, run:"
    Write-Status "  .\setup-scheduled-task.ps1 -Execute"
}
