# Installs the libretro emulator cores into cores\ :
#   mgba_libretro.dll        Game Boy Advance games
#   melondsds_libretro.dll   Nintendo DS games (melonDS DS)
# Game Boy / Game Boy Color games need no core (PyBoy comes with the Python packages).
#
#   powershell -ExecutionPolicy Bypass -File build\get_cores.ps1 [-Force] [-Source <url or folder>]
#
# -Force   replaces the cores already there.
# -Source  where the <core>.zip files are: the libretro buildbot by default, or a folder of your own.
param(
    [switch]$Force,
    [string]$Source = 'https://buildbot.libretro.com/nightly/windows/x86_64/latest'
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$root = Split-Path $PSScriptRoot -Parent
$cores = Join-Path $root 'cores'
New-Item -ItemType Directory -Force $cores, (Join-Path $cores 'system') | Out-Null
$work = Join-Path ([IO.Path]::GetTempPath()) ("claude-watcheur-cores-" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $work | Out-Null
try {
    foreach ($name in 'mgba_libretro.dll', 'melondsds_libretro.dll') {
        $dll = Join-Path $cores $name
        if ((Test-Path $dll) -and -not $Force) { "${name}: already in cores\ (use -Force to replace it)"; continue }
        $zip = Join-Path $work "$name.zip"
        if ($Source -match '^https?://') {
            "${name}: downloading from $Source"
            Invoke-WebRequest "$Source/$name.zip" -OutFile $zip -UseBasicParsing
        } else {
            Copy-Item (Join-Path $Source "$name.zip") $zip
        }
        $dir = Join-Path $work $name
        Expand-Archive $zip -DestinationPath $dir -Force
        $found = Get-ChildItem $dir -Recurse -Filter $name | Select-Object -First 1
        if (-not $found) { throw "$name is not in $name.zip" }
        Copy-Item $found.FullName $dll -Force
        "${name}: installed ($([int]((Get-Item $dll).Length / 1KB)) KB)"
    }
} finally {
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
}
''
'Nintendo DS console files (optional, your own dumps) go in cores\system\ : bios7.bin, bios9.bin, firmware.bin'
'Without them the core uses its built-in replacements.'
