# Start the free-roam relay as an ONLINE server (bind 0.0.0.0, UDP).
# Remote players join with scripts/join-online-server.ps1 -ServerHost <this IP> -Port <port>
# Router: forward UDP <port> to this PC's LAN address for internet play.
# State (pid/json/log) lives in <workspace>/online-server/ (outside the repo).
#
#   ./scripts/start-online-server.ps1                       # 0.0.0.0:7777
#   ./scripts/start-online-server.ps1 -Port 7778 -Name NarutoRoam
#   ./scripts/start-online-server.ps1 -NoFirewall           # skip the firewall rule
[CmdletBinding()]
param(
    [string]$Bind = '0.0.0.0',
    [ValidateRange(1, 65535)]
    [int]$Port = 7777,
    [ValidateRange(1, 1024)]
    [int]$MaxPlayers = 32,
    [string]$Name = 'NarutoRoam',
    [switch]$NoFirewall
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$workspace = Split-Path -Parent $repo
$serverScript = Join-Path $repo 'tools/network/roam_server.py'
$stateDir = Join-Path $workspace 'online-server'
$stateFile = Join-Path $stateDir 'server.json'
$logFile = Join-Path $stateDir 'server.log'
$errFile = Join-Path $stateDir 'server.err.log'
$economyFile = Join-Path $stateDir 'state.json'
New-Item -ItemType Directory -Path $stateDir -Force | Out-Null

function Get-RunningServer {
    if (-not (Test-Path -LiteralPath $stateFile -PathType Leaf)) { return $null }
    try { $state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json } catch { return $null }
    $proc = Get-Process -Id $state.pid -ErrorAction SilentlyContinue
    if (-not $proc) { return $null }
    return [pscustomobject]@{ State = $state; Process = $proc }
}

$running = Get-RunningServer
if ($running) {
    [pscustomobject]@{ Online = $true; AlreadyRunning = $true; PID = $running.State.pid;
                       Bind = $running.State.bind; Port = $running.State.port;
                       Name = $running.State.name; Log = $logFile } | ConvertTo-Json -Compress
    exit 0
}

$python = (Get-Command python -ErrorAction Stop).Source

if (-not $NoFirewall) {
    $ruleName = "Naruto Roam Server UDP $Port"
    try {
        if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow `
                -Protocol UDP -LocalPort $Port -Profile Any | Out-Null
        }
    } catch {
        Write-Warning "Could not create firewall rule '$ruleName' (run PowerShell as Administrator, or add UDP $Port inbound manually): $($_.Exception.Message)"
    }
}

$server = Start-Process -FilePath $python `
    -ArgumentList @($serverScript, '--bind', $Bind, '--port', $Port,
                    '--max-players', $MaxPlayers, '--name', $Name,
                    '--state-file', $economyFile, '-v') `
    -WorkingDirectory $repo -WindowStyle Hidden `
    -RedirectStandardOutput $logFile -RedirectStandardError $errFile -PassThru
Start-Sleep -Milliseconds 800
if ($server.HasExited) {
    $tail = if (Test-Path -LiteralPath $errFile) { (Get-Content -LiteralPath $errFile -Tail 5) -join ' ' } else { '' }
    throw "Relay exited immediately (port $Port already in use?). $tail"
}

[ordered]@{ pid = $server.Id; bind = $Bind; port = $Port; name = $Name;
            max_players = $MaxPlayers; started_at = (Get-Date -Format 'o') } |
    ConvertTo-Json | Set-Content -LiteralPath $stateFile -Encoding utf8

$lan = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' } |
    Select-Object -ExpandProperty IPAddress)
$publicIp = $null
try {
    $publicIp = (Invoke-RestMethod -Uri 'https://api.ipify.org?format=text' -TimeoutSec 3).ToString().Trim()
} catch { $publicIp = $null }

[pscustomobject]@{ Online = $true; PID = $server.Id; Bind = $Bind; Port = $Port; Name = $Name;
                   LanAddresses = $lan; PublicIpOrNull = $publicIp; Log = $logFile;
                   JoinExample = ".\scripts\join-online-server.ps1 -ServerHost <host-ip> -Port $Port -Name Player1" } |
    ConvertTo-Json -Compress
