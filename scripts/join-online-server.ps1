# Join an ONLINE relay hosted elsewhere (no local server is started):
# launches the game client(s) against -ServerHost:-Port via run-roam-network.ps1 -NoServer.
#
#   ./scripts/join-online-server.ps1 -ServerHost 203.0.113.10 -Name Naruto
#   ./scripts/join-online-server.ps1 -ServerHost 192.168.0.192 -Port 7778 -Players 2 -Automated
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$ServerHost,
    [ValidateRange(1, 65535)]
    [int]$Port = 7777,
    [ValidateRange(1, 4)]
    [int]$Players = 1,
    [string]$Name = 'Player',
    [switch]$Automated,
    [switch]$Trace
)

$ErrorActionPreference = 'Stop'
$join = Join-Path $PSScriptRoot 'run-roam-network.ps1'
# run-roam-network.ps1 names clients Player1..PlayerN from -Players; -Name is
# documentation for the user: the in-game net_name follows that scheme.
Write-Host "Joining relay $ServerHost`:$Port as $Name (Player1..Player$Players in game)"
$arguments = @{ Players = $Players; NetHost = $ServerHost; Port = $Port; NoServer = $true }
if ($Automated) { $arguments['Automated'] = $true }
if ($Trace) { $arguments['Trace'] = $true }
& $join @arguments
