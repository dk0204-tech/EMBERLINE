<#
.SYNOPSIS
    Restore a PostgreSQL backup into a disposable local test database.

.DESCRIPTION
    This script restores a PostgreSQL custom-format backup into a explicitly
    configured disposable local test database. It has multiple safety guards:

    - Requires an explicit test database name
    - Rejects production hostnames
    - Rejects Supabase production project references
    - Rejects remote hosts unless explicit safe test mode is set
    - Requires confirmation before dropping an existing test database
    - Never silently overwrites an existing database
    - Verifies PostgreSQL major-version compatibility
    - Captures all restore output and exit codes
    - Generates detailed failure reports

.PARAMETER BackupFile
    Path to the backup archive (.dump file).

.PARAMETER TestDatabase
    Name of the disposable test database to restore into.
    Must contain 'test' or 'restore' in the name.

.PARAMETER Host
    PostgreSQL host. Default: 127.0.0.1

.PARAMETER Port
    PostgreSQL port. Default: 5432

.PARAMETER Username
    PostgreSQL username. Default: postgres

.PARAMETER Force
    Skip confirmation prompt before dropping an existing database.

.PARAMETER SafeTestMode
    Allow remote hosts (for dedicated test servers only). Requires explicit opt-in.

.EXAMPLE
    .\restore-postgres.ps1 -BackupFile backup.dump -TestDatabase emberline_restore_test
    .\restore-postgres.ps1 -BackupFile backup.dump -TestDatabase emberline_restore_test -Force
#>

param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [Parameter(Mandatory = $true)]
    [string]$TestDatabase,
    [string]$Host = "127.0.0.1",
    [int]$Port = 5432,
    [string]$Username = "postgres",
    [switch]$Force,
    [switch]$SafeTestMode
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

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

function Find-PgBinary {
    param([string]$BinaryName)
    if ($env:PG_BIN_DIR -and (Test-Path (Join-Path $env:PG_BIN_DIR "$BinaryName.exe"))) {
        return Join-Path $env:PG_BIN_DIR "$BinaryName.exe"
    }
    $found = Get-Command "$BinaryName.exe" -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    $commonPaths = @(
        "C:\Program Files\PostgreSQL\17\bin",
        "C:\Program Files\PostgreSQL\16\bin",
        "C:\Program Files\PostgreSQL\15\bin"
    )
    foreach ($p in $commonPaths) {
        $fullPath = Join-Path $p "$BinaryName.exe"
        if (Test-Path $fullPath) { return $fullPath }
    }
    throw "Cannot find $BinaryName.exe."
}

# ---------------------------------------------------------------------------
# Safety checks
# ---------------------------------------------------------------------------

function Test-SafeRestoreTarget {
    param([string]$DbName, [string]$HostName, [bool]$IsSafeTestMode)

    $errors = @()

    # Reject production hostnames
    $productionHosts = @("supabase.co", "supabase.com", "pooler.supabase.com", "render.com", "vercel.app")
    foreach ($ph in $productionHosts) {
        if ($HostName -like "*$ph*") {
            $errors += "REJECTED: Host '$HostName' matches production hostname pattern '$ph'."
        }
    }

    # Reject Supabase project references in database name
    if ($DbName -match "prod" -or $DbName -match "production") {
        $errors += "REJECTED: Database name '$DbName' contains 'prod' or 'production'."
    }

    # Require test/restore in database name
    if ($DbName -notmatch "test" -and $DbName -notmatch "restore" -and $DbName -notmatch "disposable") {
        $errors += "REJECTED: Database name '$TestDatabase' must contain 'test', 'restore', or 'disposable'."
    }

    # Reject remote hosts unless safe test mode
    $localHosts = @("127.0.0.1", "localhost", "::1")
    if ($HostName -notin $localHosts -and -not $IsSafeTestMode) {
        $errors += "REJECTED: Remote host '$HostName' requires -SafeTestMode flag."
    }

    # Reject known Supabase project references
    $supabaseProjectPatterns = @("rencjjddyidjotnrwole")
    foreach ($pattern in $supabaseProjectPatterns) {
        if ($DbName -match $pattern -or $HostName -match $pattern) {
            $errors += "REJECTED: Supabase project reference detected: $pattern"
        }
    }

    if ($errors.Count -gt 0) {
        foreach ($err in $errors) {
            Write-Status $err "ERROR"
        }
        throw "Restore target validation failed. Aborting."
    }

    Write-Status "Restore target validation passed." "SUCCESS"
}

# ---------------------------------------------------------------------------
# Main restore logic
# ---------------------------------------------------------------------------

$reportDir = Join-Path (Split-Path $BackupFile -Parent) "restore-reports"
$reportFile = Join-Path $reportDir "restore-$(Get-Date -Format 'yyyyMMddHHmmss').json"

try {
    Write-Status "Emberline PostgreSQL Restore Script"
    Write-Status "Backup file: $BackupFile"
    Write-Status "Target database: $TestDatabase"
    Write-Status "Host: $Host : $Port"

    # Validate backup file exists
    if (-not (Test-Path $BackupFile)) {
        throw "Backup file not found: $BackupFile"
    }

    # Safety checks
    Test-SafeRestoreTarget -DbName $TestDatabase -HostName $Host -IsSafeTestMode $SafeTestMode.IsPresent

    # Find binaries
    $pgRestore = Find-PgBinary -BinaryName "pg_restore"
    $psql = Find-PgBinary -BinaryName "psql"
    $pgDump = Find-PgBinary -BinaryName "pg_dump"
    Write-Status "pg_restore: $pgRestore"
    Write-Status "psql: $psql"

    # Get PostgreSQL version
    $serverVersion = & $psql --host $Host --port $Port --username $Username --dbname postgres -t -c "SELECT version();" 2>&1
    $serverVersionText = ($serverVersion | Out-String).Trim()
    Write-Status "Server version: $serverVersionText"

    # Check major version compatibility
    if ($serverVersionText -match "PostgreSQL (\d+)") {
        $serverMajor = [int]$Matches[1]
        if ($serverMajor -lt 17) {
            Write-Status "WARNING: Server major version ($serverMajor) is less than 17. Some features may not be compatible." "WARN"
        }
    }

    # Set password
    if ($env:PGPASSWORD) {
        # Use existing
    } elseif ($env:DATABASE_URL) {
        $uri = [System.Uri]$env:DATABASE_URL
        if ($uri.UserInfo -and $uri.UserInfo.Contains(":")) {
            $env:PGPASSWORD = [System.Uri]::UnescapeDataString($uri.UserInfo.Split(":", 2)[1])
        }
    }

    # Check if database exists
    $dbExistsQuery = "SELECT 1 FROM pg_database WHERE datname = '$TestDatabase';"
    $dbExists = & $psql --host $Host --port $Port --username $Username --dbname postgres -t -c $dbExistsQuery 2>&1
    $dbExistsBool = ($dbExists | Out-String).Trim() -eq "1"

    if ($dbExistsBool) {
        Write-Status "Database '$TestDatabase' already exists." "WARN"
        if (-not $Force) {
            $confirmation = Read-Host "Drop existing database '$TestDatabase'? (yes/no)"
            if ($confirmation -ne "yes") {
                throw "Restore cancelled by user. Existing database not dropped."
            }
        }
        Write-Status "Dropping existing database '$TestDatabase'..."
        & $psql --host $Host --port $Port --username $Username --dbname postgres -c "DROP DATABASE IF EXISTS $TestDatabase;" 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to drop existing database. Exit code: $LASTEXITCODE"
        }
        Write-Status "Database dropped." "SUCCESS"
    }

    # Create test database
    Write-Status "Creating database '$TestDatabase'..."
    & $psql --host $Host --port $Port --username $Username --dbname postgres -c "CREATE DATABASE $TestDatabase;" 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create database. Exit code: $LASTEXITCODE"
    }
    Write-Status "Database created." "SUCCESS"

    # Create restore report directory
    if (-not (Test-Path $reportDir)) {
        New-Item -ItemType Directory -Path $reportDir -Force | Out-Null
    }

    # Run pg_restore
    Write-Status "Starting restore..."
    $restoreLogFile = Join-Path $reportDir "restore-$(Get-Date -Format 'yyyyMMddHHmmss').log"
    $startTime = Get-Date

    $restoreArgs = @(
        "--host", $Host,
        "--port", $Port.ToString(),
        "--username", $Username,
        "--dbname", $TestDatabase,
        "--no-owner",
        "--no-privileges",
        "--verbose",
        $BackupFile
    )

    $process = Start-Process -FilePath $pgRestore -ArgumentList $restoreArgs -Wait -PassThru -NoNewWindow -RedirectStandardOutput $restoreLogFile -RedirectStandardError (Join-Path $reportDir "restore_stderr.log")
    $restoreExitCode = $process.ExitCode
    $duration = (Get-Date) - $startTime

    $stderr = ""
    if (Test-Path (Join-Path $reportDir "restore_stderr.log")) {
        $stderr = Get-Content (Join-Path $reportDir "restore_stderr.log") -Raw
    }

    Write-Status "Restore completed in $($duration.TotalSeconds) seconds. Exit code: $restoreExitCode"

    # pg_restore exit code 0 = success, 1 = warnings (some objects already exist), 2+ = errors
    $restoreSuccess = ($restoreExitCode -eq 0) -or ($restoreExitCode -eq 1)

    if ($restoreExitCode -ge 2) {
        Write-Status "Restore failed with exit code $restoreExitCode" "ERROR"
        if ($stderr) { Write-Status "Error output: $stderr" "ERROR" }
    } elseif ($restoreExitCode -eq 1) {
        Write-Status "Restore completed with warnings (exit code 1). Some objects may already exist." "WARN"
    } else {
        Write-Status "Restore completed successfully." "SUCCESS"
    }

    # Generate restore report
    $restoreReport = @{
        backup_file       = $BackupFile
        target_database   = $TestDatabase
        host              = $Host
        port              = $Port
        restore_exit_code = $restoreExitCode
        restore_success   = $restoreSuccess
        duration_seconds  = [math]::Round($duration.TotalSeconds, 2)
        restore_log       = $restoreLogFile
        stderr_log        = (Join-Path $reportDir "restore_stderr.log")
        timestamp         = (Get-Date -Format "yyyy-MM-ddTHH:mm:ssZ")
        warnings          = if ($restoreExitCode -eq 1) { "Some objects may already exist (warnings)" } else { $null }
    }

    $restoreReport | ConvertTo-Json -Depth 3 | Set-Content -Path $reportFile -Encoding UTF8
    Write-Status "Restore report: $reportFile"

    # Post-restore verification hints
    Write-Status ""
    Write-Status "=== POST-RESTORE VERIFICATION ==="
    Write-Status "Run these queries to verify the restore:"
    Write-Status "  SELECT count(*) FROM information_schema.tables WHERE table_schema='public';"
    Write-Status "  SELECT schemaname, tablename, rowsecurity FROM pg_tables WHERE schemaname='public';"
    Write-Status "  SELECT tablename, policyname FROM pg_policies WHERE schemaname='public';"

    if (-not $restoreSuccess) {
        exit 2
    }

} catch {
    Write-Status "RESTORE FAILED: $_" "ERROR"
    exit 1
} finally {
    # Clear password
    # (Keep PGPASSWORD if it was set by user)
}
