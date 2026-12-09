# Host one battle VPN (Nebula lighthouse at 192.168.100.1) + the battle
# relay on it. Run elevated (creates the TUN interface): the script
# re-launches itself with UAC if needed. Forward UDP 4242 on the router
# to this PC (or use a VPS) so friends can reach the lighthouse.
#
#   ./scripts/vpn/host-battle-vpn.ps1
#   friend bundle (once): ./scripts/vpn/setup-battle-vpn.ps1 -Role Player -PublicHost <your public IP> -Index 2
[CmdletBinding()]
param([int]$Port = 7777)

$ErrorActionPreference = 'Stop'
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host 'Restarting elevated to create the Nebula TUN interface (approve the UAC prompt)...'
    $args = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Port', $Port)
    Start-Process powershell -Verb RunAs -ArgumentList $args -Wait
    exit 0
}

$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$workspace = Split-Path -Parent $repo
$vpnDir = Join-Path $workspace 'battle-vpn'
& (Join-Path $PSScriptRoot 'setup-battle-vpn.ps1') -Role Host

$nebula = Join-Path $vpnDir 'bin/nebula.exe'
$pidFile = Join-Path $vpnDir 'nebula.pid'
if (Test-Path -LiteralPath $pidFile -PathType Leaf) {
    $old = Get-Content -LiteralPath $pidFile -ErrorAction SilentlyContinue
    if ($old -and (Get-Process -Id $old -ErrorAction SilentlyContinue)) {
        Write-Host "Nebula already running (PID $old)"
    } else {
        $proc = Start-Process -FilePath $nebula -ArgumentList @('-config', (Join-Path $vpnDir 'host.yaml')) `
            -WorkingDirectory $vpnDir -WindowStyle Minimized -PassThru
        Set-Content -LiteralPath $pidFile -Value $proc.Id -Encoding ascii
        Write-Host "Nebula lighthouse started (PID $($proc.Id)) at virtual 192.168.100.1"
    }
} else {
    $proc = Start-Process -FilePath $nebula -ArgumentList @('-config', (Join-Path $vpnDir 'host.yaml')) `
        -WorkingDirectory $vpnDir -WindowStyle Minimized -PassThru
    Set-Content -LiteralPath $pidFile -Value $proc.Id -Encoding ascii
    Write-Host "Nebula lighthouse started (PID $($proc.Id)) at virtual 192.168.100.1"
}
Start-Sleep -Seconds 2
& (Join-Path $repo 'scripts/host-online-battle.ps1') -Port $Port
Write-Host ''
Write-Host 'Friends: copy battle-vpn/playerN to their PC, run join-battle-vpn.ps1 there.'
Write-Host 'Both sides can list battles any time with:'
Write-Host '  .\scripts\find-battles.ps1 -ScanSubnet 192.168.100'
