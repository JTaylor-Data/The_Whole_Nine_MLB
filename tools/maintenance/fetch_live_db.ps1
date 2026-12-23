# Keeps ONE local copy of the live database, replaced each run (never duplicated).
#   powershell -File tools/maintenance/fetch_live_db.ps1
# 1. SQLite's own backup on the Fly machine writes a consistent copy next to the live file.
# 2. The copy is downloaded beside the local one, and only a complete download replaces it.
# 3. The temporary copy on the volume is deleted.
# Read-only for the live data; run early on a Sunday, after the 4 AM pull. Needs about 9 GB free here while it runs.
$ErrorActionPreference = "Stop"
$app = "thewholenine"
$local = Join-Path (Split-Path $PSScriptRoot -Parent | Split-Path -Parent | Split-Path -Parent) "mlb_data_live_copy\mlb_data.db"
New-Item -ItemType Directory -Force (Split-Path $local) | Out-Null
$part = "$local.part"
Remove-Item $part -ErrorAction SilentlyContinue

try {
    fly ssh console -a $app -C "python -c `"import sqlite3;s=sqlite3.connect('file:/data/mlb_data.db?mode=ro',uri=True);d=sqlite3.connect('/data/live_copy.tmp');s.backup(d);d.close()`""
    if ($LASTEXITCODE) { throw "the backup on the machine failed" }
    fly ssh sftp get /data/live_copy.tmp $part -a $app
    if ($LASTEXITCODE -or -not (Test-Path $part)) { throw "the download failed" }
    $size = (Get-Item $part).Length
    if ($size -lt 3GB) { throw "the download is only $size bytes, keeping the old copy" }
    Move-Item $part $local -Force
    Write-Host "Updated $local ($([math]::Round($size / 1GB, 2)) GB)"
} finally {
    Remove-Item $part -ErrorAction SilentlyContinue
    fly ssh console -a $app -C "rm -f /data/live_copy.tmp"
}
