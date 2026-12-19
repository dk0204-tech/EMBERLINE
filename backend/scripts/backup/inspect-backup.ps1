<#
.SYNOPSIS
    Inspect a PostgreSQL backup archive and generate an object inventory.

.DESCRIPTION
    This script generates a comprehensive inventory of objects in a backup archive:
    - Archive object inventory
    - Table list
    - Data-entry list
    - Functions
    - Indexes
    - Constraints
    - RLS policies
    - Sequences
    - Extensions
    - Triggers
    - Comments
    - Ownership and privilege information

.PARAMETER BackupFile
    Path to the backup archive (.dump file).

.PARAMETER OutputFile
    Optional path to write the inventory as JSON. If not specified, prints to console.

.EXAMPLE
    .\inspect-backup.ps1 -BackupFile C:\backups\emberline\emberline-backup-2026-12-19.dump
    .\inspect-backup.ps1 -BackupFile backup.dump -OutputFile inventory.json
#>

param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$OutputFile = ""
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

try {
    Write-Status "Emberline Backup Inspection"
    Write-Status "Backup file: $BackupFile"

    if (-not (Test-Path $BackupFile)) {
        throw "Backup file not found: $BackupFile"
    }

    $pgRestore = Find-PgBinary -BinaryName "pg_restore"

    # Get TOC listing
    Write-Status "Reading archive TOC..."
    $listOutput = & $pgRestore --list $BackupFile 2>&1
    $listExitCode = $LASTEXITCODE
    if ($listExitCode -ne 0) {
        throw "Cannot read archive. pg_restore --list exit code: $listExitCode"
    }

    $listText = ($listOutput | Out-String)
    $lines = $listText -split "`n"

    # Parse TOC entries
    $tables = @()
    $dataEntries = @()
    $functions = @()
    $indexes = @()
    $constraints = @()
    $policies = @()
    $sequences = @()
    $extensions = @()
    $triggers = @()
    $comments = @()

    foreach ($line in $lines) {
        $trimmed = $line.Trim()
        if ($trimmed -match "TABLE\s+(\S+)") {
            $name = $Matches[1]
            if ($name -notmatch "DATA" -and $name -notmatch "SCHEMA") {
                $tables += $name
            }
        }
        if ($trimmed -match "TABLE DATA\s+(\S+)") {
            $dataEntries += $Matches[1]
        }
        if ($trimmed -match "FUNCTION\s+(.+)") {
            $functions += $Matches[1].Trim()
        }
        if ($trimmed -match "INDEX\s+(\S+)") {
            $indexes += $Matches[1]
        }
        if ($trimmed -match "CONSTRAINT\s+(.+)") {
            $constraints += $Matches[1].Trim()
        }
        if ($trimmed -match "POLICY\s+(.+)") {
            $policies += $Matches[1].Trim()
        }
        if ($trimmed -match "SEQUENCE\s+(\S+)") {
            $sequences += $Matches[1]
        }
        if ($trimmed -match "EXTENSION\s+(\S+)") {
            $extensions += $Matches[1]
        }
        if ($trimmed -match "TRIGGER\s+(.+)") {
            $triggers += $Matches[1].Trim()
        }
        if ($trimmed -match "COMMENT\s+(.+)") {
            $comments += $Matches[1].Trim()
        }
    }

    # Deduplicate
    $tables = $tables | Sort-Object -Unique
    $dataEntries = $dataEntries | Sort-Object -Unique
    $functions = $functions | Sort-Object -Unique
    $indexes = $indexes | Sort-Object -Unique
    $constraints = $constraints | Sort-Object -Unique
    $policies = $policies | Sort-Object -Unique
    $sequences = $sequences | Sort-Object -Unique
    $extensions = $extensions | Sort-Object -Unique
    $triggers = $triggers | Sort-Object -Unique
    $comments = $comments | Sort-Object -Unique

    # Build inventory object
    $inventory = @{
        backup_file   = $BackupFile
        inspected_at  = (Get-Date -Format "yyyy-MM-ddTHH:mm:ssZ")
        total_toc_lines = $lines.Count
        objects = @{
            tables        = $tables
            table_count   = $tables.Count
            data_entries  = $dataEntries
            data_count    = $dataEntries.Count
            functions     = $functions
            function_count = $functions.Count
            indexes       = $indexes
            index_count   = $indexes.Count
            constraints   = $constraints
            constraint_count = $constraints.Count
            policies      = $policies
            policy_count  = $policies.Count
            sequences     = $sequences
            sequence_count = $sequences.Count
            extensions    = $extensions
            extension_count = $extensions.Count
            triggers      = $triggers
            trigger_count = $triggers.Count
            comments      = $comments
            comment_count = $comments.Count
        }
    }

    # Print summary
    Write-Status ""
    Write-Status "=== ARCHIVE INVENTORY ==="
    Write-Status "Tables: $($tables.Count)"
    foreach ($t in $tables) { Write-Status "  - $t" }
    Write-Status "Data entries: $($dataEntries.Count)"
    foreach ($d in $dataEntries) { Write-Status "  - $d" }
    Write-Status "Functions: $($functions.Count)"
    foreach ($f in $functions) { Write-Status "  - $f" }
    Write-Status "Indexes: $($indexes.Count)"
    foreach ($i in $indexes) { Write-Status "  - $i" }
    Write-Status "Constraints: $($constraints.Count)"
    foreach ($c in $constraints) { Write-Status "  - $c" }
    Write-Status "RLS Policies: $($policies.Count)"
    foreach ($p in $policies) { Write-Status "  - $p" }
    Write-Status "Sequences: $($sequences.Count)"
    foreach ($s in $sequences) { Write-Status "  - $s" }
    Write-Status "Extensions: $($extensions.Count)"
    foreach ($e in $extensions) { Write-Status "  - $e" }
    Write-Status "Triggers: $($triggers.Count)"
    foreach ($t in $triggers) { Write-Status "  - $t" }
    Write-Status "Comments: $($comments.Count)"

    # Write output file if specified
    if ($OutputFile) {
        $inventory | ConvertTo-Json -Depth 5 | Set-Content -Path $OutputFile -Encoding UTF8
        Write-Status "Inventory written to: $OutputFile" "SUCCESS"
    }

    Write-Status ""
    Write-Status "Inspection complete." "SUCCESS"

} catch {
    Write-Status "INSPECTION FAILED: $_" "ERROR"
    exit 1
}
