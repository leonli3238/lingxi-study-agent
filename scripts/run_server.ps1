param(
    [string]$ListenHost = "127.0.0.1",
    [int]$Port = 8000,
    [int]$RestartDelaySeconds = 5
)

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$LogDir = Join-Path $Root "logs"
$SupervisorLog = Join-Path $LogDir "supervisor.log"

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python 虚拟环境不存在：$Python"
}
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
Set-Location -LiteralPath $Root

while ($true) {
    $started = Get-Date -Format "yyyy-MM-ddTHH:mm:ssK"
    Add-Content -LiteralPath $SupervisorLog -Encoding UTF8 -Value "$started starting server"

    & $Python -m src.cli serve `
        --host $ListenHost `
        --port $Port `
        --db (Join-Path $Root "data\lingxi.db") `
        --data (Join-Path $Root "data\questions.json") `
        --attempts (Join-Path $Root "data\attempts.json") `
        --log-dir $LogDir `
        --max-workers 32 `
        --request-timeout 15 `
        --max-body-bytes 65536

    $exitCode = $LASTEXITCODE
    $stopped = Get-Date -Format "yyyy-MM-ddTHH:mm:ssK"
    Add-Content -LiteralPath $SupervisorLog -Encoding UTF8 -Value "$stopped server exited code=$exitCode; restarting in ${RestartDelaySeconds}s"
    Start-Sleep -Seconds $RestartDelaySeconds
}
