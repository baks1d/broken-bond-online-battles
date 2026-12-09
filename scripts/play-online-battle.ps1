# Join a hosted online battle relay and launch this PC's game client(s).
# Same launcher/scripts as the host - clone the fork, build, extract the
# game, then point this at the host's IP.
#
#   ./scripts/play-online-battle.ps1 -ServerHost 203.0.113.10 -Name Naruto
#   ./scripts/play-online-battle.ps1 -ServerHost 192.168.0.192 -Port 7777 -Automated
#
# Battle flow in net_commands.txt (replies in net_log.txt):
#   battles            list sessions        join <id>
#   ready              mark ready           leave
#   hit <target_id> 25 damage code: commands are translated by the client;
#   the host creates with: battle Arena     then: startbattle
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$ServerHost,
    [ValidateRange(1, 65535)]
    [int]$Port = 7777,
    [string]$Name = 'BattlePlayer',
    [ValidateRange(1, 4)]
    [int]$Players = 1,
    [switch]$Automated,
    [switch]$Trace
)

$ErrorActionPreference = 'Stop'
Write-Host "Joining battle relay $ServerHost`:$Port as $Name"
Write-Host 'Commands (net_commands.txt -> net_log.txt): battles | join <id> | ready |'
Write-Host 'battle <name> (host) | startbattle (host) | hit <target_id> [dmg] | leave'
$join = Join-Path $PSScriptRoot 'join-online-server.ps1'
$arguments = @{ ServerHost = $ServerHost; Port = $Port; Name = $Name; Players = $Players }
if ($Automated) { $arguments['Automated'] = $true }
if ($Trace) { $arguments['Trace'] = $true }
& $join @arguments
