# Network free-roam session: the UDP relay and one game client per player,
# all in the same open world (Konoha demo substituted for the prologue;
# --roam_network in the native host). No fights: presence only.
#
#   ./scripts/run-roam-network.ps1                 # relay + 2 playable clients
#   ./scripts/run-roam-network.ps1 -Automated      # clients driven through
#                                                  # their controller.txt mailboxes
#   ./scripts/run-roam-network.ps1 -Players 1 -Trace
#   ./scripts/run-roam-network.ps1 -Players 1 -HudTrace  # log the HUD filter
#
# Human clients need real input (controller or keyboard): at the title,
# start a new game; the prologue transition opens the free-roam world
# instead. Automated clients are driven with tools/postgame/live_probe.py
# (send) and their latest frame read back with (frame). Each client prints
# one JSON line: profile folder, process id, mailbox (automated only).
# Online-mode commands (chat/trade/shop, tools/network/net_cmd.py) go to the
# per-client net_commands.txt; server replies land in net_log.txt.
[CmdletBinding()]
param(
    [ValidateRange(1, 4)]
    [int]$Players = 2,
    [string]$NetHost = '127.0.0.1',
    [int]$Port = 7777,
    [switch]$Automated,
    [switch]$Trace,
    [switch]$HudTrace,
    [switch]$NoServer
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$workspace = Split-Path -Parent $repo
$binary = Join-Path $repo 'build/native/broken_bond.exe'
$game = Join-Path $repo 'game'
$serverScript = Join-Path $repo 'tools/network/roam_server.py'
if (-not (Test-Path -LiteralPath $binary -PathType Leaf) -or
    -not (Test-Path -LiteralPath (Join-Path $game 'default.xex') -PathType Leaf)) {
    throw 'The native build (scripts/build-game-native.ps1) and the extracted original game are required.'
}
if (Get-Process -Name 'broken_bond' -ErrorAction SilentlyContinue) {
    throw 'A Broken Bond process is already running; close it before starting a session.'
}

$python = (Get-Command python -ErrorAction Stop).Source
if (-not $NoServer) {
    $server = Start-Process -FilePath $python `
        -ArgumentList @($serverScript, '--bind', $NetHost, '--port', $Port, '-v') `
        -WindowStyle Minimized -PassThru
    Start-Sleep -Milliseconds 600
    if ($server.HasExited) {
        Write-Warning "Relay did not start (port $Port already in use?): assuming one is running."
    } else {
        [pscustomobject]@{ RelayPID = $server.Id; Port = $Port } | ConvertTo-Json -Compress
    }
}

# These process-local overrides affect only the children started below.
$keys = @('REX_NATIVE_INPUT_REPLAY', 'REX_NATIVE_INPUT_RECORD', 'REX_NATIVE_FRAME_DIR',
          'REX_NATIVE_TRANSITION_CAPTURES', 'REX_NATIVE_STATE_INTERPOLATION')
$saved = @{}
foreach ($key in $keys) { $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
try {
    [Environment]::SetEnvironmentVariable('REX_NATIVE_INPUT_REPLAY', $null, 'Process')
    [Environment]::SetEnvironmentVariable('REX_NATIVE_INPUT_RECORD', $null, 'Process')
    # The transforms the network reads exist only in the gated mode.
    $env:REX_NATIVE_STATE_INTERPOLATION = '1'
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmssfff'
    for ($i = 1; $i -le $Players; $i++) {
        if ($Automated) {
            $profile = Join-Path $workspace "roam-live-$stamp-$i"
            $frames = Join-Path $profile 'frames'
            New-Item -ItemType Directory -Path $frames -Force | Out-Null
            $env:REX_NATIVE_FRAME_DIR = $frames
            $env:REX_NATIVE_TRANSITION_CAPTURES = '15'
        } else {
            $profile = Join-Path $workspace "roam-net-$stamp-p$i"
            New-Item -ItemType Directory -Path $profile -Force | Out-Null
            $env:REX_NATIVE_FRAME_DIR = $null
            $env:REX_NATIVE_TRANSITION_CAPTURES = $null
        }
        $arguments = @(
            '--data_root="' + $profile + '"'
            '--user_data_root="' + (Join-Path $profile 'user') + '"'
            '--cache_root="' + (Join-Path $profile 'cache') + '"'
            '--game_data_root="' + $game + '"'
            '--net_command_file="' + (Join-Path $profile 'net_commands.txt') + '"'
            '--net_log_file="' + (Join-Path $profile 'net_log.txt') + '"'
            '--show_startup_menu=false'
            '--free_roam_trace=true'
            '--crash_reporting=false'
            '--skip_intro_videos=true'
            '--frame_rate=60'
            '--roam_network=true'
            '--xlive_relay=true'
            "--net_host=$NetHost"
            "--net_port=$Port"
            "--net_name=Player$i"
            "--net_trace_objects=$($Trace.IsPresent.ToString().ToLower())"
            "--roam_hud_trace=$($HudTrace.IsPresent.ToString().ToLower())"
        )
        if ($Automated) { $arguments += '--roam_live_probe=true' }
        $style = if ($Automated) { 'Minimized' } else { 'Normal' }
        $child = Start-Process -FilePath $binary -ArgumentList $arguments `
            -WorkingDirectory (Split-Path -Parent $binary) -WindowStyle $style -PassThru
        $info = [ordered]@{ Player = $i; Profile = $profile; PID = $child.Id;
                             CommandFile = (Join-Path $profile 'net_commands.txt');
                             NetLog = (Join-Path $profile 'net_log.txt') }
        if ($Automated) { $info['Mailbox'] = Join-Path $profile 'controller.txt' }
        [pscustomobject]$info | ConvertTo-Json -Compress
        Start-Sleep -Milliseconds 400
    }
} finally {
    foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key, $saved[$key], 'Process') }
}
