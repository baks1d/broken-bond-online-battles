# Join the host's battle VPN (Nebula player, virtual 192.168.100.<Index>),
# find available battles on the VPN subnet and print the play command.
# Run elevated (TUN interface): re-launches itself with UAC if needed.
#
#   ./scripts/vpn/join-battle-vpn.ps1 -PublicHost <host public IP> -Index 2 -Name Friend
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$PublicHost,
    [ValidateRange(2, 250)]
    [int]$Index = 2,
    [string]$Name = 'BattlePlayer',
    [int]$Port = 7777
)

$ErrorActionPreference = 'Stop'
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host 'Restarting elevated to create the Nebula TUN interface (approve the UAC prompt)...'
    $args = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath,
              '-PublicHost', $PublicHost, '-Index', $Index, '-Name', $Name, '-Port', $Port)
    Start-Process powershell -Verb RunAs -ArgumentList $args -Wait
    exit 0
}

$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$workspace = Split-Path -Parent $repo
$vpnDir = Join-Path $workspace 'battle-vpn'
$name = "player$Index"
$bundle = Join-Path $vpnDir $name
if (-not (Test-Path -LiteralPath (Join-Path $bundle 'config.yaml') -PathType Leaf)) {
    # First run on this PC: create this player's bundle locally against the host.
    & (Join-Path $PSScriptRoot 'setup-battle-vpn.ps1') -Role Player -PublicHost $PublicHost -Index $Index
}
$nebula = Join-Path $vpnDir 'bin/nebula.exe'
$proc = Start-Process -FilePath $nebula -ArgumentList @('-config', (Join-Path $bundle 'config.yaml')) `
    -WorkingDirectory $bundle -WindowStyle Minimized -PassThru
Set-Content -LiteralPath (Join-Path $vpnDir 'nebula.pid') -Value $proc.Id -Encoding ascii
Write-Host "Nebula joined as 192.168.100.$Index via lighthouse $PublicHost (PID $($proc.Id))"
Start-Sleep -Seconds 3
& (Join-Path $repo 'scripts/find-battles.ps1') -ScanSubnet '192.168.100' -Port $Port
Write-Host ''
Write-Host "Play: .\scripts\play-online-battle.ps1 -ServerHost 192.168.100.1 -Port $Port -Name $Name"
