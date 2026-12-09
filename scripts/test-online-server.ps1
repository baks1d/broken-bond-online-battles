# Test an online relay with a synthetic player (no game launch):
# sends NRSTATUS1 + HELLO/STATE, prints one JSON line (welcome id, status, others seen).
#
#   ./scripts/test-online-server.ps1                              # 127.0.0.1:7777 status check
#   ./scripts/test-online-server.ps1 -ServerHost 192.168.0.192 -Port 7778
#   ./scripts/test-online-server.ps1 -ExpectOther -TimeoutSeconds 120 -Name Agent1
[CmdletBinding()]
param(
    [string]$ServerHost = '127.0.0.1',
    [ValidateRange(1, 65535)]
    [int]$Port = 7777,
    [string]$Name = 'Probe1',
    [string]$Token = 'a1110001',
    [double]$Seconds = 4,
    [double]$TimeoutSeconds = 30,
    [switch]$ExpectOther
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$probe = Join-Path $repo 'tools/network/probe_server.py'
$python = (Get-Command python -ErrorAction Stop).Source
$arguments = @($probe, '--host', $ServerHost, '--port', $Port, '--name', $Name,
               '--token', $Token, '--seconds', $Seconds, '--timeout', $TimeoutSeconds, '--status')
if ($ExpectOther) { $arguments += '--expect-other' }
& $python @arguments
exit $LASTEXITCODE
