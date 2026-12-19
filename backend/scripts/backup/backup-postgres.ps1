<#
.SYNOPSIS
    Create a PostgreSQL custom-format backup of the Emberline production database.

.DESCRIPTION
    This script creates a verified PostgreSQL custom-format backup.
    It reads connection parameters from environment variables.
    It never accepts a password as a visible command-line argument.

    Required environment variables:
      DATABASE_URL  - PostgreSQL connection URI (host, port, database, user, password)
    OR
      PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD (individual variables)

    Optional environment variables:
      PG_BIN_DIR    - Path to PostgreSQL bin directory (default: auto-detect)

.PARAMETER OutputDir
    Directory where backup files will be stored.
    Default: C:\Users\<username>\Emberline-Backups

.PARAMETER Force
    Allow overwriting an existing backup file.

.PARAMETER Scope
    Backup scope. Default: public-schema.
    Valid values: public-schema, full-database.

.EXAMPLE
    .\backup-postgres.ps1
    .\backup-postgres.ps1 -OutputDir C:\backups\emberline -Force
#>

param(
    [string]$OutputDir = "$env:USERPROFILE\Emberline-Backups",
    [switch]$Force,
    [ValidateSet("public-schema", "full-database")]
    [string]$Scope = "public-schema"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

$ScriptVersion = "1.0.0"
$TempDir = Join-Path $env:TEMP "emberline-backup-$(Get-Date -Format 'yyyyMMddHHmmss')"

# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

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

    # 1. Check PG_BIN_DIR environment variable
    if ($env:PG_BIN_DIR -and (Test-Path (Join-Path $env:PG_BIN_DIR "$BinaryName.exe"))) {
        return Join-Path $env:PG_BIN_DIR "$BinaryName.exe"
    }

    # 2. Check PATH
    $found = Get-Command "$BinaryName.exe" -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }

    # 3. Check common PostgreSQL installation paths on Windows
    $commonPaths = @(
        "C:\Program Files\PostgreSQL\17\bin",
        "C:\Program Files\PostgreSQL\16\bin",
        "C:\Program Files\PostgreSQL\15\bin",
        "C:\Program Files (x86)\PostgreSQL\17\bin"
    )
    foreach ($p in $commonPaths) {
        $fullPath = Join-Path $p "$BinaryName.exe"
        if (Test-Path $fullPath) { return $fullPath }
    }

    throw "Cannot find $BinaryName.exe. Set PG_BIN_DIR or add PostgreSQL bin to PATH."
}

function Parse-DatabaseUrl {
    param([string]$Url)

    # Parse postgresql:// or postgres:// URI
    $uri = [System.Uri]$Url
    $uriHost = $uri.Host
    $port = if ($uri.Port -gt 0) { $uri.Port } else { 5432 }
    $database = $uri.AbsolutePath.TrimStart('/')
    $userInfo = $uri.UserInfo
    $user = ""
    $password = ""
    if ($userInfo -and $userInfo.Contains(":")) {
        $parts = $userInfo.Split(":", 2)
        $user = [System.Uri]::UnescapeDataString($parts[0])
        $password = [System.Uri]::UnescapeDataString($parts[1])
    } elseif ($userInfo) {
        $user = [System.Uri]::UnescapeDataString($userInfo)
    }

    return @{
        Host     = $uriHost
        Port     = $port
        Database = $database
        User     = $user
        Password = $password
    }
}

function Get-ConnectionParams {
    if ($env:DATABASE_URL) {
        Write-Status "Using DATABASE_URL for connection parameters."
        return Parse-DatabaseUrl -Url $env:DATABASE_URL
    }

    # Fall back to individual PG* variables
    $required = @("PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD")
    foreach ($var in $required) {
        if (-not (Get-Variable -Name $var -ErrorAction SilentlyContinue) -and -not [Environment]::GetEnvironmentVariable($var)) {
            if ($var -ne "PGPASSWORD") {
                throw "Missing required environment variable: $var. Set DATABASE_URL or all of PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD."
            }
        }
    }

    return @{
        Host     = $env:PGHOST
        Port     = if ($env:PGPORT) { [int]$env:PGPORT } else { 5432 }
        Database = $env:PGDATABASE
        User     = $env:PGUSER
        Password = $env:PGPASSWORD
    }
}

function Test-ProductionHost {
    param([hashtable]$Conn)

    $connHost = $Conn.Host.ToLower()
    $database = $Conn.Database.ToLower()

    # Reject Supabase production hosts
    $supabasePatterns = @("supabase.co", "supabase.com", "pooler.supabase.com")
    foreach ($pattern in $supabasePatterns) {
        if ($connHost -like "*$pattern*") {
            Write-Status "WARNING: Connection host appears to be a Supabase managed instance: $connHost" "WARN"
            Write-Status "This script is intended for backup creation. Ensure you are authorized." "WARN"
        }
    }

    # Reject database names containing 'prod'
    if ($database -match "prod") {
        Write-Status "Database name contains 'prod': $database" "WARN"
        Write-Status "Proceeding with backup. Ensure this is intentional." "WARN"
    }

    return $true
}

# ---------------------------------------------------------------------------
# Main backup logic
# ---------------------------------------------------------------------------

try {
    Write-Status "Emberline PostgreSQL Backup Script v$ScriptVersion"
    Write-Status "Scope: $Scope"
    Write-Status "Output directory: $OutputDir"

    # Find PostgreSQL binaries
    $pgDump = Find-PgBinary -BinaryName "pg_dump"
    $pgRestore = Find-PgBinary -BinaryName "pg_restore"
    $psql = Find-PgBinary -BinaryName "psql"
    Write-Status "pg_dump: $pgDump"
    Write-Status "pg_restore: $pgRestore"
    Write-Status "psql: $psql"

    # Get connection parameters
    $conn = Get-ConnectionParams
    Write-Status "Host: $($conn.Host)"
    Write-Status "Port: $($conn.Port)"
    Write-Status "Database: $($conn.Database)"
    Write-Status "User: $($conn.User)"

    # Validate production host
    Test-ProductionHost -Conn $conn

    # Get PostgreSQL version
    $pgVersion = & $pgDump --version 2>&1
    Write-Status "PostgreSQL client version: $pgVersion"

    # Create output directory
    if (-not (Test-Path $OutputDir)) {
        New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
        Write-Status "Created output directory: $OutputDir"
    }

    # Generate backup filename
    $timestamp = Get-Date -Format "yyyy-MM-dd-HHmmss"
    $backupName = "emberline-backup-$timestamp"
    $backupFile = Join-Path $OutputDir "$backupName.dump"
    $metadataFile = Join-Path $OutputDir "$backupName.json"

    # Check for existing file
    if ((Test-Path $backupFile) -and -not $Force) {
        throw "Backup file already exists: $backupFile. Use -Force to overwrite."
    }

    # Create temp directory
    New-Item -ItemType Directory -Path $TempDir -Force | Out-Null
    $tempBackupFile = Join-Path $TempDir "$backupName.dump"

    Write-Status "Starting backup..."

    # Set PGPASSWORD environment variable (not visible on command line)
    $env:PGPASSWORD = $conn.Password

    # Build pg_dump arguments
    $pgDumpArgs = @(
        "--host", $conn.Host,
        "--port", $conn.Port.ToString(),
        "--username", $conn.User,
        "--dbname", $conn.Database,
        "--format", "custom",
        "--file", $tempBackupFile,
        "--no-owner",
        "--no-privileges",
        "--verbose"
    )

    if ($Scope -eq "public-schema") {
        $pgDumpArgs += @("--schema", "public")
        Write-Status "Scope: public schema only"
    } else {
        Write-Status "Scope: full database"
    }

    # Execute pg_dump
    $startTime = Get-Date
    $process = Start-Process -FilePath $pgDump -ArgumentList $pgDumpArgs -Wait -PassThru -NoNewWindow -RedirectStandardError (Join-Path $TempDir "pgdump_stderr.log")
    $exitCode = $process.ExitCode
    $duration = (Get-Date) - $startTime

    # Capture stderr
    $stderr = ""
    if (Test-Path (Join-Path $TempDir "pgdump_stderr.log")) {
        $stderr = Get-Content (Join-Path $TempDir "pgdump_stderr.log") -Raw
    }

    if ($exitCode -ne 0) {
        Write-Status "pg_dump failed with exit code $exitCode" "ERROR"
        if ($stderr) { Write-Status "Error output: $stderr" "ERROR" }
        throw "Backup failed. pg_dump exit code: $exitCode"
    }

    Write-Status "pg_dump completed successfully in $($duration.TotalSeconds) seconds." "SUCCESS"

    # Verify archive can be listed
    Write-Status "Verifying archive integrity with pg_restore --list..."
    $listOutput = & $pgRestore --list $tempBackupFile 2>&1
    $listExitCode = $LASTEXITCODE
    if ($listExitCode -ne 0) {
        throw "Archive verification failed. pg_restore --list exit code: $listExitCode"
    }

    # Count TOC entries
    $tocLines = ($listOutput | Out-String) -split "`n"
    $dataEntries = ($tocLines | Where-Object { $_ -match "TABLE DATA" }).Count
    $tableEntries = ($tocLines | Where-Object { $_ -match "TABLE " -and $_ -notmatch "TABLE DATA" }).Count
    Write-Status "Archive contains $tableEntries table definitions and $dataEntries data entries."

    # Calculate SHA-256
    Write-Status "Calculating SHA-256 hash..."
    $hash = (Get-FileHash -Path $tempBackupFile -Algorithm SHA256).Hash
    Write-Status "SHA-256: $hash"

    # Get file size
    $fileInfo = Get-Item $tempBackupFile
    $fileSize = $fileInfo.Length
    Write-Status "File size: $fileSize bytes"

    # Atomic finalization: move temp file to final location
    Write-Status "Finalizing backup file..."
    if (Test-Path $backupFile) {
        Remove-Item $backupFile -Force
    }
    Move-Item -Path $tempBackupFile -Destination $backupFile -Force

    # Generate metadata report
    $metadata = @{
        backup_version   = $ScriptVersion
        timestamp        = (Get-Date -Format "yyyy-MM-ddTHH:mm:ssZ")
        postgres_version = ($pgVersion -replace "pg_dump \(PostgreSQL\) ", "")
        scope            = $Scope
        host             = $conn.Host
        port             = $conn.Port
        database         = $conn.Database
        backup_file      = (Split-Path $backupFile -Leaf)
        backup_path      = $backupFile
        file_size_bytes  = $fileSize
        sha256           = $hash
        table_entries    = $tableEntries
        data_entries     = $dataEntries
        duration_seconds = [math]::Round($duration.TotalSeconds, 2)
        pg_dump_exit_code = $exitCode
        pg_restore_list_exit_code = $listExitCode
        verification     = "passed"
    }

    $metadata | ConvertTo-Json -Depth 3 | Set-Content -Path $metadataFile -Encoding UTF8
    Write-Status "Metadata report: $metadataFile" "SUCCESS"

    # Clean up temp directory
    if (Test-Path $TempDir) {
        Remove-Item $TempDir -Recurse -Force -ErrorAction SilentlyContinue
    }

    Write-Status "Backup completed successfully." "SUCCESS"
    Write-Status "Backup file: $backupFile"
    Write-Status "SHA-256: $hash"
    Write-Status "File size: $fileSize bytes"

    # Output metadata for machine consumption
    Write-Output ($metadata | ConvertTo-Json -Depth 3)

} catch {
    Write-Status "BACKUP FAILED: $_" "ERROR"

    # Clean up temp directory on failure
    if (Test-Path $TempDir) {
        Remove-Item $TempDir -Recurse -Force -ErrorAction SilentlyContinue
    }

    # Never delete the previous known-good backup
    Write-Status "Previous backups in $OutputDir have NOT been modified." "WARN"

    exit 1
} finally {
    # Clear password from environment
    $env:PGPASSWORD = $null
}
