# Optional: the two translation models (Helsinki-NLP Opus-MT "tc-big", CC-BY 4.0, about 450 MB each) into models\ .
# With them the live feed has a "traduction" switch: what Claude writes is translated on this PC (CPU only,
# nothing is sent anywhere), English -> French or French -> English. Without them the window simply has no switch.
#
#   powershell -ExecutionPolicy Bypass -File build\get_models.ps1 [-Force] [-Source <url or folder>]
param(
    [switch]$Force,
    [string]$Source = 'https://huggingface.co/Helsinki-NLP'
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$ProgressPreference = 'SilentlyContinue'   # (Invoke-WebRequest is many times slower with its progress bar)
$root = Split-Path $PSScriptRoot -Parent
foreach ($model in 'opus-mt-tc-big-en-fr', 'opus-mt-tc-big-fr-en') {
    $dir = Join-Path $root "models\$model"
    New-Item -ItemType Directory -Force $dir | Out-Null
    foreach ($file in 'config.json', 'vocab.json', 'source.spm', 'target.spm', 'model.safetensors') {
        $to = Join-Path $dir $file
        if ((Test-Path $to) -and -not $Force) { "$model\${file}: already there"; continue }
        $part = "$to.part"
        if ($Source -match '^https?://') {
            "$model\${file}: downloading"
            Invoke-WebRequest "$Source/$model/resolve/main/$file" -OutFile $part -UseBasicParsing
        } else {
            Copy-Item (Join-Path $Source "$model\$file") $part
        }
        Move-Item $part $to -Force
        "$model\${file}: installed ($([int]((Get-Item $to).Length / 1KB)) KB)"
    }
}
