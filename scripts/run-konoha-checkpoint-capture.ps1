# Capture a genuinely completed campaign in a separate development profile.
# This launches the ORIGINAL Story mode, not a finished Free Roam mode.
[CmdletBinding()]
param([string]$ResumeCapture)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$workspace = Split-Path -Parent $repo
$binary = Join-Path $repo 'build/native/broken_bond.exe'
$game = Join-Path $repo 'game'
if (-not (Test-Path -LiteralPath $binary -PathType Leaf)) {
    throw 'Build the native Windows version first. Expected build/native/broken_bond.exe.'
}
if (-not (Test-Path -LiteralPath (Join-Path $game 'default.xex') -PathType Leaf)) {
    throw 'No verified extracted game at game/default.xex.'
}
if (Get-Process -Name 'broken_bond' -ErrorAction SilentlyContinue) {
    throw 'Close the existing game normally before starting an isolated checkpoint capture.'
}
if ($env:REX_NATIVE_INPUT_REPLAY) {
    throw 'Disable developer input replay before starting a manual capture.'
}
if ($ResumeCapture) {
    if ($ResumeCapture -notmatch '^roam-checkpoint-capture-[0-9]{8}-[0-9]{9}$') {
        throw 'Pass only the exact capture folder name created by this script, not a path or a personal profile.'
    }
    $profile = Join-Path $workspace $ResumeCapture
    $existing = Get-Item -LiteralPath $profile -Force
    if (-not $existing.PSIsContainer -or ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'The dedicated capture directory must be a real local folder.'
    }
} else {
    $profile = Join-Path $workspace ('roam-checkpoint-capture-' + (Get-Date -Format 'yyyyMMdd-HHmmssfff'))
    if (Test-Path -LiteralPath $profile) { throw 'Scratch profile path already exists; refusing to reuse it.' }
    New-Item -ItemType Directory -Path $profile | Out-Null
}
$userRoot = Join-Path $profile 'user'
if (Test-Path -LiteralPath $userRoot) {
    $userRootItem = Get-Item -LiteralPath $userRoot -Force
    if (-not $userRootItem.PSIsContainer -or ($userRootItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'The capture save directory must be a real local folder.'
    }
}
Write-Host "Dedicated capture profile, separate from normal saves: $profile"
Write-Host 'Complete the original Story. In postgame return to Konoha, verify walking/camera and unlocked routes, then save normally.'
$arguments = @(
    '--data_root="' + $profile + '"'
    '--user_data_root="' + $userRoot + '"'
    '--game_data_root="' + $game + '"'
    '--show_startup_menu=false'
    '--free_roam_trace=true'
    '--crash_reporting=false'
)
Start-Process -FilePath $binary -ArgumentList $arguments -WorkingDirectory (Split-Path -Parent $binary)
