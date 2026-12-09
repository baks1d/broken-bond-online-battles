# A local game-only test session. No Windows input injection or listener.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$workspace = Split-Path -Parent $repo
$binary = Join-Path $repo 'build/native/broken_bond.exe'
$game = Join-Path $repo 'game'
if (-not (Test-Path -LiteralPath $binary -PathType Leaf) -or
    -not (Test-Path -LiteralPath (Join-Path $game 'default.xex') -PathType Leaf)) {
    throw 'The verified native build and extracted original game are required.'
}
if (Get-Process -Name 'broken_bond' -ErrorAction SilentlyContinue) {
    throw 'An existing Broken Bond process is running. It will not be disturbed.'
}
$profile = Join-Path $workspace ('roam-live-' + (Get-Date -Format 'yyyyMMdd-HHmmssfff'))
if (Test-Path -LiteralPath $profile) { throw 'Refusing to reuse a live profile.' }
New-Item -ItemType Directory -Path $profile | Out-Null
$frames = Join-Path $profile 'frames'
New-Item -ItemType Directory -Path $frames | Out-Null
# These process-local overrides affect only the test child.
$keys = @('REX_NATIVE_INPUT_REPLAY', 'REX_NATIVE_INPUT_RECORD', 'REX_NATIVE_FRAME_DIR', 'REX_NATIVE_TRANSITION_CAPTURES')
$environment = @{}
foreach ($key in $keys) { $environment[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
try {
    [Environment]::SetEnvironmentVariable('REX_NATIVE_INPUT_REPLAY', $null, 'Process')
    [Environment]::SetEnvironmentVariable('REX_NATIVE_INPUT_RECORD', $null, 'Process')
    $env:REX_NATIVE_FRAME_DIR = $frames
    $env:REX_NATIVE_TRANSITION_CAPTURES = '25'
    $arguments = @(
        '--data_root="' + $profile + '"'
        '--user_data_root="' + (Join-Path $profile 'user') + '"'
        '--cache_root="' + (Join-Path $profile 'cache') + '"'
        '--game_data_root="' + $game + '"'
        '--show_startup_menu=false'
        '--free_roam_trace=true'
        '--roam_live_probe=true'
        '--crash_reporting=false'
        '--skip_intro_videos=true'
    )
    $child = Start-Process -FilePath $binary -ArgumentList $arguments -WorkingDirectory (Split-Path -Parent $binary) -WindowStyle Minimized -PassThru
    [pscustomobject]@{ Profile = $profile; BootstrapPID = $child.Id } | ConvertTo-Json -Compress
} finally {
    foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key, $environment[$key], 'Process') }
}
