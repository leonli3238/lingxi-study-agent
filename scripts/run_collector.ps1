param(
    [int]$Days = 1,
    [int]$Students = 12,
    [int]$Seed = 42
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$LogDir = Join-Path $Root "logs"
$CollectorLog = Join-Path $LogDir "collector.log"

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python 虚拟环境不存在：$Python"
}
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
Set-Location -LiteralPath $Root

# 追加当天真实场景数据（默认 --days 1）；日志带时间戳追加，供 2 周运行审计
Add-Content -LiteralPath $CollectorLog -Encoding UTF8 -Value "$(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK') collect start days=$Days students=$Students seed=$Seed"

& $Python -m src.cli collect `
    --days $Days `
    --students $Students `
    --seed $Seed `
    --db (Join-Path $Root "data\lingxi.db") *>> $CollectorLog

$exitCode = $LASTEXITCODE
Add-Content -LiteralPath $CollectorLog -Encoding UTF8 -Value "$(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK') collect exit=$exitCode"
exit $exitCode
