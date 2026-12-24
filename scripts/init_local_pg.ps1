param(
    [ValidateSet("init", "start", "stop", "status")][string]$Action = "start",
    [string]$SubstDrive = "P"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Runtime = Join-Path $Root "runtime"
$Drive = $SubstDrive.TrimEnd(":").ToUpper()
if ($Drive -notmatch "^[A-Z]$") { throw "Invalid SubstDrive: $SubstDrive" }
$DriveRoot = "${Drive}:"

function Get-SubstTarget {
    param([string]$DriveLetter)
    if (-not ("DosDeviceHelper" -as [type])) {
        Add-Type -TypeDefinition @"
using System.Runtime.InteropServices;
using System.Text;
public static class DosDeviceHelper {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern uint QueryDosDeviceW(string lpDeviceName, StringBuilder lpTargetPath, int ucchMax);
}
"@
    }
    $sb = New-Object System.Text.StringBuilder 4096
    $res = [DosDeviceHelper]::QueryDosDeviceW($DriveLetter, $sb, $sb.Capacity)
    if ($res -eq 0) { return $null }
    return $sb.ToString()
}

function Normalize-Dir {
    param([string]$PathValue)
    return [System.IO.Path]::GetFullPath($PathValue).TrimEnd('\')
}

function Ensure-Subst {
    param([switch]$CreateIfMissing = $true)
    $expected = Normalize-Dir $Runtime
    $dosTarget = Get-SubstTarget $DriveRoot
    if ($dosTarget) {
        if ($dosTarget.StartsWith("\??\")) {
            $mapped = Normalize-Dir $dosTarget.Substring(4)
            if ($mapped -ieq $expected) { return $true }
            throw "$DriveRoot is already mapped to '$mapped' (expected '$expected'). Pass -SubstDrive <free letter>."
        }
        throw "$DriveRoot is already in use by device '$dosTarget'. Pass -SubstDrive <free letter>."
    }
    if (-not $CreateIfMissing) { return $false }
    subst $DriveRoot $Runtime
    if ($LASTEXITCODE -ne 0) { throw "subst $DriveRoot '$Runtime' failed ($LASTEXITCODE)" }
    return $true
}

function Invoke-Checked {
    param([string]$Exe, [string[]]$ArgsList, [string]$Label)
    & $Exe @ArgsList
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed with exit code $LASTEXITCODE"
    }
}

function Wait-PgReady {
    param([string]$PgIsReady)
    for ($i = 0; $i -lt 20; $i++) {
        & $PgIsReady -h 127.0.0.1 -p 5432 -U postgres | Out-Null
        if ($LASTEXITCODE -eq 0) { return }
        Start-Sleep -Milliseconds 500
    }
    throw "PostgreSQL did not become ready on 127.0.0.1:5432 within 10s"
}

$shouldCreate = ($Action -in @("init", "start"))
$mapped = Ensure-Subst -CreateIfMissing:$shouldCreate
if (-not $mapped) {
    if ($Action -eq "status") {
        Write-Host "PostgreSQL drive $DriveRoot is not mapped (stopped)."
        exit 3
    }
    if ($Action -eq "stop") {
        Write-Host "PostgreSQL drive $DriveRoot is not mapped; nothing to stop."
        exit 0
    }
    throw "Failed to map drive $DriveRoot to $Runtime"
}
$PgBin = "$DriveRoot\pgsql\bin"
$PgData = "$DriveRoot\pgdata"
$PgLog = "$DriveRoot\pgdata.log"
$PgCtl = Join-Path $PgBin "pg_ctl.exe"
$Psql = Join-Path $PgBin "psql.exe"
$PgIsReady = Join-Path $PgBin "pg_isready.exe"

if ($Action -eq "init") {
    if (!(Test-Path $PgData)) {
        Invoke-Checked (Join-Path $PgBin "initdb.exe") @(
            "-D", $PgData, "-U", "postgres", "-E", "UTF8", "--locale=C", "-A", "trust"
        ) "initdb"
    }
    & $PgCtl -D $PgData status | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Invoke-Checked $PgCtl @(
            "-D", $PgData, "-l", $PgLog, "-o", "-p 5432 -c listen_addresses=127.0.0.1", "start"
        ) "pg_ctl start"
    }
    Wait-PgReady $PgIsReady
    Invoke-Checked $Psql @(
        "-h", "127.0.0.1", "-p", "5432", "-U", "postgres",
        "-c", "ALTER USER postgres WITH PASSWORD 'ev_verify_dev';"
    ) "ALTER USER"
    $exists = (& $Psql -h 127.0.0.1 -p 5432 -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname='evidence_verify';" | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { throw "psql db check failed with exit code $LASTEXITCODE" }
    if ($exists -ne "1") {
        Invoke-Checked (Join-Path $PgBin "createdb.exe") @(
            "-h", "127.0.0.1", "-p", "5432", "-U", "postgres", "-E", "UTF8", "evidence_verify"
        ) "createdb evidence_verify"
    }
    $testExists = (& $Psql -h 127.0.0.1 -p 5432 -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname='evidence_verify_test';" | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { throw "psql test db check failed with exit code $LASTEXITCODE" }
    if ($testExists -ne "1") {
        Invoke-Checked (Join-Path $PgBin "createdb.exe") @(
            "-h", "127.0.0.1", "-p", "5432", "-U", "postgres", "-E", "UTF8", "evidence_verify_test"
        ) "createdb evidence_verify_test"
    }
    Write-Host "PostgreSQL initialized and running on 127.0.0.1:5432 (evidence_verify + evidence_verify_test)"
} elseif ($Action -eq "start") {
    & $PgCtl -D $PgData status | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Invoke-Checked $PgCtl @(
            "-D", $PgData, "-l", $PgLog, "-o", "-p 5432 -c listen_addresses=127.0.0.1", "start"
        ) "pg_ctl start"
    }
    Wait-PgReady $PgIsReady
} elseif ($Action -eq "stop") {
    if (-not $mapped) {
        Write-Host "PostgreSQL drive $DriveRoot is not mapped; nothing to stop."
        exit 0
    }
    if (Test-Path $PgData) {
        & $PgCtl -D $PgData status | Out-Null
        if ($LASTEXITCODE -eq 0) {
            Invoke-Checked $PgCtl @("-D", $PgData, "stop") "pg_ctl stop"
        }
    }
    subst $DriveRoot /d | Out-Null
} elseif ($Action -eq "status") {
    if (-not $mapped) {
        Write-Host "PostgreSQL drive $DriveRoot is not mapped (stopped)."
        exit 3
    }
    & $PgCtl -D $PgData status
    exit $LASTEXITCODE
}