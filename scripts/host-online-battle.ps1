# Host the online battle relay for other players (same launcher build).
# Marks the server NarutoBattleLive, binds 0.0.0.0:7777/UDP by default and
# prints the LAN/public address to share with the other player.
#
#   ./scripts/host-online-battle.ps1                  # you host: 0.0.0.0:7777
#   ./scripts/host-online-battle.ps1 -Port 7778
#
# The other player joins with the same launcher:
#   ./scripts/play-online-battle.ps1 -ServerHost <your-ip> -Name Friend
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 7777,
    [ValidateRange(1, 1024)]
    [int]$MaxPlayers = 32,
    [switch]$NoFirewall
)

$ErrorActionPreference = 'Stop'
$start = Join-Path $PSScriptRoot 'start-online-server.ps1'
$arguments = @{ Port = $Port; MaxPlayers = $MaxPlayers; Name = 'NarutoBattleLive' }
if ($NoFirewall) { $arguments['NoFirewall'] = $true }
& $start @arguments
Write-Host 'Share this IP with the other player, then both of you run:'
Write-Host "  .\scripts\play-online-battle.ps1 -ServerHost <ip> -Port $Port -Name <your name>"
Write-Host 'In game, lobby commands go to net_commands.txt (see net_log.txt for replies):'
Write-Host '  battle Arena        (host creates a battle session)'
Write-Host '  battles             (list sessions)   join <id>   ready   startbattle'
Write-Host '  hit <target_id> 25  (during the fight; HP is server-tracked, KO ends it)'
