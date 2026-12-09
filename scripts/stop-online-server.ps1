# Stop the online relay started by scripts/start-online-server.ps1.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$workspace = Split-Path -Parent $repo
$stateFile = Join-Path $workspace 'online-server/server.json'
if (-not (Test-Path -LiteralPath $stateFile -PathType Leaf)) {
    [pscustomobject]@{ Stopped = $false; Reason = 'no server.json state file' } | ConvertTo-Json -Compress
    exit 0
}
$state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
$proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($state.pid)" -ErrorAction SilentlyContinue
if (-not $proc) {
    Remove-Item -LiteralPath $stateFile -Force
    [pscustomobject]@{ Stopped = $false; Reason = 'process already gone'; PID = $state.pid } | ConvertTo-Json -Compress
    exit 0
}
if ($proc.CommandLine -notmatch 'roam_server\.py') {
    throw "PID $($state.pid) is not a roam_server.py process ($($proc.Name)); refusing to kill it."
}
Stop-Process -Id $state.pid -Force
Remove-Item -LiteralPath $stateFile -Force
[pscustomobject]@{ Stopped = $true; PID = $state.pid; Port = $state.port } | ConvertTo-Json -Compress
