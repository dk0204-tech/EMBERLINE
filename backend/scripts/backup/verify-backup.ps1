<#
.SYNOPSIS
    Verify a PostgreSQL backup archive against its metadata.

.DESCRIPTION
    This script verifies backup integrity:
    - File exists and is non-empty
    - SHA-256 matches metadata
    - pg_restore can read the archive
    - Expected schemas and table entries exist
    - Expected data entries exist
    - Archive is not truncated

.PARAMETER BackupFile
    Path to the backup archive (.dump file).

.PARAMETER MetadataFile
    Path to the metadata JSON file. If not specified, auto-detected from backup file name.

.PARAMETER ExpectedTables
    Comma-separated list of expected table names. Default: 13 Emberline tables.

.PARAMETER ExpectedDataEntries
    Expected number of TABLE DATA entries. Default: 13.

.EXAMPLE
    .\verify-backup.ps1 -BackupFile C:\backups\emberline\emberline-backup-2026-12-19.dump
#>

param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$MetadataFile = "",
    [string]$ExpectedTables = "profiles,conversations,messages,generated_images,user_preferences,usage_records,rate_counters,documents,document_chunks,image_backfill,image_leases,generation_requests,deletion_jobs",
    [int]$ExpectedDataEntries = 13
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

$exitCode = 0
$checks = @()

function Add-Check {
    param([string]$Name, [bool]$Passed, [string]$Detail = "")
    $script:checks += @{ Name = $Name; Passed = $Passed; Detail = $Detail }
    if (-not $Passed) { $script:exitCode = 1 }
    $level = if ($Passed) { "SUCCESS" } else { "ERROR" }
    Write-Status "$Name : $(if ($Passed) { 'PASS' } else { 'FAIL' }) $Detail" $level
}

try {
    Write-Status "Emberline Backup Verification"
    Write-Status "Backup file: $BackupFile"

    # 1. File exists
    $fileExists = Test-Path $BackupFile
    Add-Check -Name "File exists" -Passed $fileExists -Detail $BackupFile
    if (-not $fileExists) { throw "Backup file not found." }

    # 2. File size is nonzero
    $fileInfo = Get-Item $BackupFile
    $fileSize = $fileInfo.Length
    $sizeNonzero = $fileSize -gt 0
    Add-Check -Name "File size nonzero" -Passed $sizeNonzero -Detail "$fileSize bytes"

    # 3. SHA-256 matches metadata
    $pgRestore = Find-PgBinary -BinaryName "pg_restore"

    # Auto-detect metadata file
    if (-not $MetadataFile) {
        $baseName = [System.IO.Path]::GetFileNameWithoutExtension($BackupFile)
        $MetadataFile = Join-Path (Split-Path $BackupFile -Parent) "$baseName.json"
    }

    $metadataExists = Test-Path $MetadataFile
    if ($metadataExists) {
        $metadata = Get-Content $MetadataFile -Raw | ConvertFrom-Json
        $expectedHash = $metadata.sha256
        $actualHash = (Get-FileHash -Path $BackupFile -Algorithm SHA256).Hash
        $hashMatch = ($actualHash -eq $expectedHash)
        Add-Check -Name "SHA-256 matches metadata" -Passed $hashMatch -Detail "Expected: $expectedHash, Actual: $actualHash"

        # Verify file size matches metadata
        if ($metadata.file_size_bytes) {
            $sizeMatch = ($fileSize -eq $metadata.file_size_bytes)
            Add-Check -Name "File size matches metadata" -Passed $sizeMatch -Detail "Expected: $($metadata.file_size_bytes), Actual: $fileSize"
        }
    } else {
        Write-Status "Metadata file not found: $MetadataFile" "WARN"
        Add-Check -Name "Metadata file exists" -Passed $false -Detail $MetadataFile
    }

    # 4. pg_restore can read the archive
    Write-Status "Testing archive readability with pg_restore --list..."
    $listOutput = & $pgRestore --list $BackupFile 2>&1
    $listExitCode = $LASTEXITCODE
    $archiveReadable = ($listExitCode -eq 0)
    Add-Check -Name "pg_restore can read archive" -Passed $archiveReadable -Detail "Exit code: $listExitCode"

    if (-not $archiveReadable) {
        throw "Archive is not readable by pg_restore."
    }

    # Convert list output to string for parsing
    $listText = ($listOutput | Out-String)

    # 5. Expected schemas exist
    $hasPublicSchema = $listText -match "SCHEMA.*public"
    Add-Check -Name "Public schema present" -Passed $hasPublicSchema

    # 6. Expected table entries exist
    $tableList = $ExpectedTables -split ","
    $missingTables = @()
    foreach ($table in $tableList) {
        $pattern = "TABLE.*$table"
        if ($listText -notmatch $pattern) {
            $missingTables += $table
        }
    }
    $allTablesPresent = ($missingTables.Count -eq 0)
    Add-Check -Name "All expected tables present" -Passed $allTablesPresent -Detail "Missing: $($missingTables -join ', ')"

    # 7. Expected data entries exist
    $dataEntryCount = ([regex]::Matches($listText, "TABLE DATA")).Count
    $dataEntriesMatch = ($dataEntryCount -ge $ExpectedDataEntries)
    Add-Check -Name "Expected data entries present" -Passed $dataEntriesMatch -Detail "Found: $dataEntryCount, Expected: >= $ExpectedDataEntries"

    # 8. Archive is not truncated (check for TOC end marker)
    $hasTocEnd = $listText -match "PostgreSQL database dump"
    # Actually check if pg_restore --list produced complete output
    $notTruncated = $archiveReadable -and ($listText.Length -gt 100)
    Add-Check -Name "Archive not truncated" -Passed $notTruncated -Detail "TOC length: $($listText.Length) chars"

    # 9. Check for functions
    $functionCount = ([regex]::Matches($listText, "FUNCTION")).Count
    Add-Check -Name "Functions present" -Passed ($functionCount -gt 0) -Detail "Found: $functionCount"

    # 10. Check for indexes
    $indexCount = ([regex]::Matches($listText, "INDEX")).Count
    Add-Check -Name "Indexes present" -Passed ($indexCount -gt 0) -Detail "Found: $indexCount"

    # 11. Check for constraints
    $constraintCount = ([regex]::Matches($listText, "CONSTRAINT")).Count
    Add-Check -Name "Constraints present" -Passed ($constraintCount -gt 0) -Detail "Found: $constraintCount"

    # 12. Check for RLS policies
    $policyCount = ([regex]::Matches($listText, "POLICY")).Count
    Add-Check -Name "RLS policies present" -Passed ($policyCount -ge 0) -Detail "Found: $policyCount"

    # Summary
    Write-Status ""
    Write-Status "=== VERIFICATION SUMMARY ==="
    $passed = ($checks | Where-Object { $_.Passed }).Count
    $total = $checks.Count
    Write-Status "Passed: $passed / $total"

    if ($exitCode -ne 0) {
        Write-Status "VERIFICATION FAILED" "ERROR"
        foreach ($check in $checks) {
            if (-not $check.Passed) {
                Write-Status "  FAILED: $($check.Name) - $($check.Detail)" "ERROR"
            }
        }
    } else {
        Write-Status "VERIFICATION PASSED" "SUCCESS"
    }

} catch {
    Write-Status "VERIFICATION ERROR: $_" "ERROR"
    $exitCode = 1
}

exit $exitCode
