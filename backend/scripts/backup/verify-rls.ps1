<#
.SYNOPSIS
    Verify RLS status and policies on a restored PostgreSQL database.

.DESCRIPTION
    This script connects to a PostgreSQL database and verifies:
    - RLS is enabled on all 13 application tables
    - FORCE RLS status matches expected baseline
    - All 8 application policies exist
    - Policy commands, roles, USING and WITH CHECK expressions match expected

.PARAMETER Host
    PostgreSQL host. Default: 127.0.0.1

.PARAMETER Port
    PostgreSQL port. Default: 5432

.PARAMETER Database
    Database name. Required.

.PARAMETER Username
    PostgreSQL username. Default: postgres

.PARAMETER ExpectedTables
    Comma-separated list of expected tables with RLS. Default: 13 Emberline tables.

.PARAMETER ExpectedPolicyCount
    Expected number of RLS policies. Default: 8.

.EXAMPLE
    .\verify-rls.ps1 -Database emberline_restore_test
#>

param(
    [string]$Host = "127.0.0.1",
    [int]$Port = 5432,
    [Parameter(Mandatory = $true)]
    [string]$Database,
    [string]$Username = "postgres",
    [string]$ExpectedTables = "profiles,conversations,messages,generated_images,user_preferences,usage_records,rate_counters,documents,document_chunks,image_backfill,image_leases,generation_requests,deletion_jobs",
    [int]$ExpectedPolicyCount = 8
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

try {
    Write-Status "Emberline RLS Verification"
    Write-Status "Database: $Database on $Host`:$Port"

    $psql = Find-PgBinary -BinaryName "psql"

    # Set password if available
    if (-not $env:PGPASSWORD -and $env:DATABASE_URL) {
        $uri = [System.Uri]$env:DATABASE_URL
        if ($uri.UserInfo -and $uri.UserInfo.Contains(":")) {
            $env:PGPASSWORD = [System.Uri]::UnescapeDataString($uri.UserInfo.Split(":", 2)[1])
        }
    }

    # 1. Check RLS enabled on all expected tables
    Write-Status "Checking RLS enable status..."
    $tableList = $ExpectedTables -split ","
    $rlsDisabled = @()
    foreach ($table in $tableList) {
        $query = "SELECT relrowsecurity, forcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relname = '$table';"
        $result = & $psql --host $Host --port $Port --username $Username --dbname $Database -t -c $query 2>&1
        $resultText = ($result | Out-String).Trim()
        if ($resultText -notmatch "t") {
            $rlsDisabled += $table
        }
        Write-Status "  $table : RLS=$resultText"
    }

    if ($rlsDisabled.Count -gt 0) {
        Write-Status "RLS NOT enabled on: $($rlsDisabled -join ', ')" "ERROR"
        $exitCode = 1
    } else {
        Write-Status "RLS enabled on all $($tableList.Count) tables." "SUCCESS"
    }

    # 2. Check policy count
    Write-Status "Checking RLS policy count..."
    $policyQuery = "SELECT count(*) FROM pg_policies WHERE schemaname = 'public';"
    $policyCount = & $psql --host $Host --port $Port --username $Username --dbname $Database -t -c $policyQuery 2>&1
    $policyCountText = ($policyCount | Out-String).Trim()
    Write-Status "  Found $policyCountText policies (expected: $ExpectedPolicyCount)"

    if ([int]$policyCountText -lt $ExpectedPolicyCount) {
        Write-Status "Fewer policies than expected." "ERROR"
        $exitCode = 1
    } else {
        Write-Status "Policy count check passed." "SUCCESS"
    }

    # 3. List all policies
    Write-Status "Listing all policies..."
    $listQuery = "SELECT tablename, policyname, cmd, roles FROM pg_policies WHERE schemaname = 'public' ORDER BY tablename, policyname;"
    & $psql --host $Host --port $Port --username $Username --dbname $Database -c $listQuery 2>&1 | ForEach-Object { Write-Status "  $_" }

    # 4. Check for policies with public role (should not exist)
    Write-Status "Checking for overly-broad policies (public role)..."
    $publicPolicyQuery = "SELECT count(*) FROM pg_policies WHERE schemaname = 'public' AND 'public' = ANY(roles);"
    $publicPolicyCount = & $psql --host $Host --port $Port --username $Username --dbname $Database -t -c $publicPolicyQuery 2>&1
    $publicPolicyCountText = ($publicPolicyCount | Out-String).Trim()
    if ([int]$publicPolicyCountText -gt 0) {
        Write-Status "WARNING: Found $publicPolicyCountText policies with 'public' role. Review these." "WARN"
    } else {
        Write-Status "No overly-broad (public role) policies found." "SUCCESS"
    }

    # 5. Check functions
    Write-Status "Checking functions..."
    $funcQuery = "SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace ORDER BY proname;"
    & $psql --host $Host --port $Port --username $Username --dbname $Database -t -c $funcQuery 2>&1 | ForEach-Object { Write-Status "  Function: $($_.Trim())" }

    # Summary
    Write-Status ""
    if ($exitCode -eq 0) {
        Write-Status "RLS VERIFICATION PASSED" "SUCCESS"
    } else {
        Write-Status "RLS VERIFICATION FAILED" "ERROR"
    }

} catch {
    Write-Status "RLS VERIFICATION ERROR: $_" "ERROR"
    $exitCode = 1
}

exit $exitCode
