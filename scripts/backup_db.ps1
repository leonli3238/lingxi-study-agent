param(
    [int]$Keep = 30
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
Set-Location -LiteralPath $Root

& $Python -m src.cli backup `
    --db (Join-Path $Root "data\lingxi.db") `
    --out-dir (Join-Path $Root "backups") `
    --keep $Keep
exit $LASTEXITCODE
