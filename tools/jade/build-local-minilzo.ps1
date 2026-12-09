# Build official miniLZO in this project's ignored scratch directory.
# No system install, permanent environment change, or game-file access.
$ErrorActionPreference = 'Stop'
$vswhere = [Environment]::GetFolderPath('ProgramFilesX86') + '\Microsoft Visual Studio\Installer\vswhere.exe'
$vs = & $vswhere -version '[17.0,18.0)' -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if ($LASTEXITCODE -ne 0 -or -not $vs) { throw 'Visual Studio 2022 x64 C++ Build Tools were not found.' }
$vcvars = Join-Path $vs 'VC\Auxiliary\Build\vcvars64.bat'
if (-not (Test-Path -LiteralPath $vcvars -PathType Leaf)) { throw 'vcvars64.bat was not found.' }

$scratch = Join-Path $PSScriptRoot '.lzo-local'
New-Item -ItemType Directory -Force -Path $scratch | Out-Null
$archive = Join-Path $scratch 'lzo-2.10.tar.gz'
if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
    Invoke-WebRequest -UseBasicParsing -Uri 'https://deb.debian.org/debian/pool/main/l/lzo2/lzo2_2.10.orig.tar.gz' -OutFile $archive
}
$expected = 'c0f892943208266f9b6543b3ae308fab6284c5c90e627931446fb49b4221a072'
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ine $expected) {
    throw 'LZO SHA-256 mismatch; refusing extraction.'
}

& "$env:SystemRoot\System32\tar.exe" -xzf $archive -C $scratch 'lzo-2.10/minilzo/minilzo.c' 'lzo-2.10/minilzo/minilzo.h' 'lzo-2.10/include/lzo/lzoconf.h' 'lzo-2.10/include/lzo/lzodefs.h' 'lzo-2.10/COPYING'
if ($LASTEXITCODE -ne 0) { throw "Extracting selected LZO sources failed: $LASTEXITCODE" }

@'
#include "minilzo.h"
__declspec(dllexport) int jade_lzo_init(void) { return lzo_init(); }
'@ | Set-Content -LiteralPath (Join-Path $scratch 'jade_lzo_init.c') -Encoding ascii

$batch = Join-Path $scratch 'build-minilzo.cmd'
@'
@echo off
setlocal
call "%JADE_VCVARS64%" >nul
if errorlevel 1 exit /b 1
pushd "%~dp0"
cl /nologo /O2 /MT /LD /I"lzo-2.10\include\lzo" /I"lzo-2.10\minilzo" "lzo-2.10\minilzo\minilzo.c" jade_lzo_init.c /link /OUT:minilzo.dll /EXPORT:lzo1x_decompress_safe /EXPORT:lzo_version
set "rc=%errorlevel%"
popd
exit /b %rc%
'@ | Set-Content -LiteralPath $batch -Encoding ascii

$prior = $env:JADE_VCVARS64
try {
    $env:JADE_VCVARS64 = $vcvars
    & $batch
    if ($LASTEXITCODE -ne 0) { throw "Building miniLZO failed: $LASTEXITCODE" }
} finally {
    $env:JADE_VCVARS64 = $prior
}
Get-Item -LiteralPath (Join-Path $scratch 'minilzo.dll') | Select-Object -ExpandProperty FullName
