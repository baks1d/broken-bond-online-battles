# Prepare the battle VPN (Nebula, open-source Hamachi alternative):
# downloads nebula/nebula-cert, creates the CA and node certificates and
# a config for this machine. No admin rights needed for this step.
#
#   # Host (this PC becomes the lighthouse at virtual 192.168.100.1):
#   ./scripts/vpn/setup-battle-vpn.ps1 -Role Host
#   # Each friend (gets a playerN bundle to copy to their PC):
#   ./scripts/vpn/setup-battle-vpn.ps1 -Role Player -PublicHost <host reachable IP> -Index 2
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('Host', 'Player')]
    [string]$Role,
    [string]$PublicHost = '',
    [ValidateRange(2, 250)]
    [int]$Index = 2,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$workspace = Split-Path -Parent $repo
$vpnDir = Join-Path $workspace 'battle-vpn'
$binDir = Join-Path $vpnDir 'bin'
New-Item -ItemType Directory -Path $vpnDir, $binDir -Force | Out-Null
$nebula = Join-Path $binDir 'nebula.exe'
$nebulaCert = Join-Path $binDir 'nebula-cert.exe'

if (-not (Test-Path -LiteralPath $nebula -PathType Leaf) -and
    -not (Test-Path -LiteralPath $nebulaCert -PathType Leaf)) {
    $release = Invoke-RestMethod -Uri 'https://api.github.com/repos/slackhq/nebula/releases/latest' `
        -Headers @{ 'User-Agent' = 'naruto-battle-vpn-setup' }
    $asset = $release.assets | Where-Object { $_.name -eq 'nebula-windows-amd64.zip' } | Select-Object -First 1
    if (-not $asset) { throw "nebula-windows-amd64.zip not found in release $($release.tag_name)" }
    $zip = Join-Path $vpnDir "nebula-$($release.tag_name).zip"
    Write-Host "Downloading Nebula $($release.tag_name) ..."
    Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip
    Expand-Archive -LiteralPath $zip -DestinationPath $binDir -Force
    Write-Host "Nebula ready in $binDir"
}
# Nebula loads wintun.dll from next to the exe on Windows.
$wintunSrc = Join-Path $binDir 'dist/windows/wintun/bin/amd64/wintun.dll'
$wintunDst = Join-Path $binDir 'wintun.dll'
if ((Test-Path -LiteralPath $wintunSrc -PathType Leaf) -and
    -not (Test-Path -LiteralPath $wintunDst -PathType Leaf)) {
    Copy-Item -LiteralPath $wintunSrc -Destination $wintunDst
}

Push-Location $vpnDir
try {
    if ($Force -or -not (Test-Path -LiteralPath 'ca.crt' -PathType Leaf)) {
        & $nebulaCert ca -name 'NarutoBattleVPN'
        if ($LASTEXITCODE -ne 0) { throw 'nebula-cert ca failed' }
    }
    if ($Role -eq 'Host') {
        if ($Force -or -not (Test-Path -LiteralPath 'host.crt' -PathType Leaf)) {
            & $nebulaCert sign -name host -networks '192.168.100.1/24'
            if ($LASTEXITCODE -ne 0) { throw 'nebula-cert sign (host) failed' }
        }
        $config = @'
pki:
  ca: ca.crt
  cert: host.crt
  key: host.key
lighthouse:
  am_lighthouse: true
  hosts: []
listen:
  host: 0.0.0.0
  port: 4242
punchy: true
tun:
  dev: nebula-battle
firewall:
  outbound:
    - port: any
      proto: any
      host: any
  inbound:
    - port: any
      proto: any
      host: any
'@
        Set-Content -LiteralPath (Join-Path $vpnDir 'host.yaml') -Value $config -Encoding ascii
        [pscustomobject]@{ Role = 'Host'; VirtualIp = '192.168.100.1'; Dir = $vpnDir;
                           Config = (Join-Path $vpnDir 'host.yaml') } | ConvertTo-Json -Compress
    } else {
        if (-not $PublicHost) { throw '-PublicHost (host reachable IP/hostname, UDP 4242) is required for a player bundle' }
        $name = "player$Index"
        if ($Force -or -not (Test-Path -LiteralPath "$name.crt" -PathType Leaf)) {
            & $nebulaCert sign -name $name -networks "192.168.100.$Index/24"
            if ($LASTEXITCODE -ne 0) { throw "nebula-cert sign ($name) failed" }
        }
        $bundle = Join-Path $vpnDir $name
        New-Item -ItemType Directory -Path $bundle -Force | Out-Null
        Copy-Item -LiteralPath (Join-Path $vpnDir 'ca.crt'), (Join-Path $vpnDir "$name.crt"), (Join-Path $vpnDir "$name.key") -Destination $bundle -Force
        $config = @"
pki:
  ca: ca.crt
  cert: $name.crt
  key: $name.key
static_host_map:
  "192.168.100.1": ["$PublicHost`:4242"]
lighthouse:
  am_lighthouse: false
  hosts:
    - "192.168.100.1"
listen:
  host: 0.0.0.0
  port: 4242
punchy: true
tun:
  dev: nebula-battle
firewall:
  outbound:
    - port: any
      proto: any
      host: any
  inbound:
    - port: any
      proto: any
      host: any
"@
        Set-Content -LiteralPath (Join-Path $bundle 'config.yaml') -Value $config -Encoding ascii
        [pscustomobject]@{ Role = 'Player'; Name = $name; VirtualIp = "192.168.100.$Index";
                           Lighthouse = '192.168.100.1'; BundleToCopy = $bundle } | ConvertTo-Json -Compress
    }
} finally {
    Pop-Location
}
