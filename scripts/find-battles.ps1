# Find available battle servers and battles (Hamachi-style discovery):
# probes NRDISCOVER1 by broadcast on every interface, explicit hosts and
# optionally a whole VPN subnet (Nebula/Tailscale/Hamachi virtual /24).
#
#   ./scripts/find-battles.ps1
#   ./scripts/find-battles.ps1 -ScanSubnet 192.168.100 -Port 7777
#   ./scripts/find-battles.ps1 -HostAddress 192.168.100.1
#
# Then join the battle server with play-online-battle.ps1 -ServerHost <addr>.
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 7777,
    [string[]]$HostAddress = @(),
    [string[]]$ScanSubnet = @(),
    [double]$TimeoutSeconds = 3,
    [switch]$NoBroadcast
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$discover = Join-Path $repo 'tools/network/discover.py'
$python = (Get-Command python -ErrorAction Stop).Source

$arguments = @($discover, '--port', $Port, '--timeout', $TimeoutSeconds)
foreach ($h in $HostAddress) { $arguments += @('--host', $h) }
foreach ($s in $ScanSubnet) { $arguments += @('--scan', $s.TrimEnd('.')) }
if ($NoBroadcast) { $arguments += '--no-broadcast' }
$json = & $python @arguments
$found = $json | ConvertFrom-Json
if (-not $found.servers -or $found.servers.Count -eq 0) {
    Write-Host "No battle servers answered on UDP $Port (probed $($found.probed) targets)."
    Write-Host 'Host side: .\scripts\host-online-battle.ps1  |  same VPN/LAN: .\scripts\host-battle-vpn.ps1'
    exit 0
}
foreach ($server in $found.servers) {
    Write-Host ""
    Write-Host "Server $($server.name) at $($server.addr) - $($server.players) player(s) online"
    if ($server.battles.Count -eq 0) {
        Write-Host '  (no battle sessions yet - host makes one with: battle Arena)'
    }
    foreach ($b in $server.battles) {
        Write-Host ("  battle #{0} '{1}' host={2} players={3} state={4}" -f $b.id, $b.name, $b.host, $b.players, $b.state)
    }
    $ip = ($server.addr -split ':')[0]
    Write-Host "  join: .\scripts\play-online-battle.ps1 -ServerHost $ip -Port $Port -Name <your name>"
}
