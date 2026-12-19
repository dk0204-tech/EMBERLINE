<#
.SYNOPSIS
    Verify data integrity in a restored PostgreSQL database.

.DESCRIPTION
    This script compares row counts in a restored database against a recorded baseline.
    It can also generate per-table checksums for deterministic data comparison.

.PARAMETER Host
    PostgreSQL host. Default: 127.0.0.1

.PARAMETER Port
    PostgreSQL port. Default: 5432

.PARAMETER Database
    Database name. Required.

.PARAMETER Username
    PostgreSQL username. Default: postgres

.PARAMETER BaselineFile
    Path to a JSON file with expected row counts. If not provided, uses built-in baseline.

.EXAMPLE
    .\verify-data.ps1 -Database emberline_restore_test
    .\verify-data.ps1 -Database emberline_restore_test -BaselineFile baseline.json
#>

param(
    [string]$Host = "127.0.0.1",
    [int]$Port = 5432,
    [Parameter(Mandatory = $true)]
    [string]$Database,
    [string]$Username = "postgres",
    [string]$BaselineFile = ""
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

# Built-in baseline (as of 2026-12-19)
$defaultBaseline = @{
    "conversations"        = 6
    "deletion_jobs"        = 0
    "document_chunks"      = 0
    "documents"            = 0
    "generated_images"     = 0
    "generation_requests"  = 17
    "image_backfill"       = 0
    "image_leases"         = 0
    "messages"             = 32
    "profiles"             = 2
    "rate_counters"        = 1
    "usage_records"        = 16
    "user_preferences"     = 0
}

$exitCode = 0
$totalExpected = 0
$totalActual = 0

try {
    Write-Status "Emberline Data Verification"
    Write-Status "Database: $Database on $Host`:$Port"

    $psql = Find-PgBinary -BinaryName "psql"

    if (-not $env:PGPASSWORD -and $env:DATABASE_URL) {
        $uri = [System.Uri]$env:DATABASE_URL
        if ($uri.UserInfo -and $uri.UserInfo.Contains(":")) {
            $env:PGPASSWORD = [System.Uri]::UnescapeDataString($uri.UserInfo.Split(":", 2)[1])
        }
    }

    # Load baseline
    $baseline = $defaultBaseline
    if ($BaselineFile -and (Test-Path $BaselineFile)) {
        $baseline = Get-Content $BaselineFile -Raw | ConvertFrom-Json
        Write-Status "Loaded baseline from: $BaselineFile"
    } else {
        Write-Status "Using built-in baseline (2026-12-19)"
    }

    Write-Status ""
    Write-Status "=== ROW COUNT VERIFICATION ==="

    $allMatch = $true
    foreach ($table in $baseline.Keys | Sort-Object) {
        $query = "SELECT count(*) FROM public.$table;"
        $result = & $psql --host $Host --port $Port --username $Username --dbname $Database -t -c $query 2>&1
        $actual = ($result | Out-String).Trim()
        $expected = $baseline[$table]
        $match = ([int]$actual -eq [int]$expected)
        if (-not $match) { $allMatch = $false; $exitCode = 1 }

        $status = if ($match) { "OK" } else { "MISMATCH" }
        $level = if ($match) { "SUCCESS" } else { "ERROR" }
        Write-Status "  $table : expected=$expected, actual=$actual [$status]" $level

        $totalExpected += [int]$expected
        $totalActual += [int]$actual
    }

    Write-Status ""
    Write-Status "Total: expected=$totalExpected, actual=$totalActual"
    if ($totalExpected -eq $totalActual) {
        Write-Status "TOTAL ROW COUNT MATCHES." "SUCCESS"
    } else {
        Write-Status "TOTAL ROW COUNT MISMATCH." "ERROR"
        $exitCode = 1
    }

    # Generate checksums for deterministic comparison
    Write-Status ""
    Write-Status "=== TABLE CHECKSUMS ==="
    foreach ($table in $baseline.Keys | Sort-Object) {
        $checksumQuery = "SELECT md5(string_agg(t::text, ',' ORDER BY 1)) FROM (SELECT * FROM public.$table) t;"
        $checksum = & $psql --host $Host --port $Port --username $Username --dbname $Database -t -c $checksumQuery 2>&1
        $checksumText = ($checksum | Out-String).Trim()
        Write-Status "  $table : $checksumText"
    }

    Write-Status ""
    if ($exitCode -eq 0) {
        Write-Status "DATA VERIFICATION PASSED" "SUCCESS"
    } else {
        Write-Status "DATA VERIFICATION FAILED" "ERROR"
    }

} catch {
    Write-Status "DATA VERIFICATION ERROR: $_" "ERROR"
    $exitCode = 1
}

exit $exitCode
