<#
.SYNOPSIS
    灵犀学伴 一键部署脚本（普适版，任何人 clone 后执行即可）。
.DESCRIPTION
    完成从零启动到对方可拉取的全部步骤：
      1. 创建 Python 虚拟环境
      2. 安装依赖
      3. 检查题库
      4. 回填 14 天真实场景数据（模拟学生在真实时间轴上作答）
      5. 放行防火墙端口
      6. 注册开机自启 + 每日采集 + 每日备份任务
      7. 验证 SRE 端点可访问
    执行后服务持续运行，技术伙伴可通过本机局域网 IP 拉取 /metrics 和 /api/sre。
.PARAMETER Port
    服务监听端口，默认 8000。
.PARAMETER NoFirewall
    跳过防火墙规则创建（无管理员权限时使用，需手动放行）。
.PARAMETER NoScheduledTask
    跳过调度任务注册（不注册开机自启/每日采集/备份，仅启动服务）。
.PARAMETER BackfillDays
    初始回填天数，默认 14（满足「至少 2 周真实数据」要求）。
.PARAMETER Students
    模拟学生数量，默认 12。
.EXAMPLE
    .\scripts\deploy.ps1
    完整部署（需管理员权限）
.EXAMPLE
    .\scripts\deploy.ps1 -NoFirewall -NoScheduledTask
    仅本机验证（无需管理员权限，服务前台运行）
#>
param(
    [int]$Port = 8000,
    [switch]$NoFirewall,
    [switch]$NoScheduledTask,
    [int]$BackfillDays = 14,
    [int]$Students = 12
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

function Write-Step([string]$msg) { Write-Host "`n[步骤] $msg" -ForegroundColor Cyan }
function Write-Ok([string]$msg)   { Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-Warn2([string]$msg){ Write-Host "  [!]  $msg" -ForegroundColor Yellow }
function Die([string]$msg)        { Write-Host "  [X] $msg" -ForegroundColor Red; exit 1 }

# ---------- 1. 检查 Python ----------
Write-Step "检查 Python"
$pythonExe = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $pythonExe) {
    Die "未找到 python，请先安装 Python 3.10+ 并加入 PATH。"
}
$pyVersion = (& python --version 2>&1)
Write-Ok "Python 已安装：$pyVersion"

# ---------- 2. 创建虚拟环境 ----------
Write-Step "创建虚拟环境"
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
    & python -m venv .venv
    if ($LASTEXITCODE -ne 0) { Die "创建虚拟环境失败" }
    Write-Ok "虚拟环境已创建：.venv"
} else {
    Write-Ok "虚拟环境已存在，跳过"
}

# ---------- 3. 安装依赖 ----------
Write-Step "安装依赖"
& $VenvPython -m pip install -q -r requirements.txt
if ($LASTEXITCODE -ne 0) { Die "依赖安装失败，请检查 requirements.txt" }
Write-Ok "依赖已安装"

# ---------- 4. 检查题库 ----------
Write-Step "检查题库"
$QuestionsFile = Join-Path $Root "data\questions.json"
if (-not (Test-Path -LiteralPath $QuestionsFile -PathType Leaf)) {
    Die "题库文件缺失：$QuestionsFile（请确认仓库完整）"
}
Write-Ok "题库文件就绪"

# ---------- 5. 回填 14 天真实场景数据 ----------
Write-Step "回填 $BackfillDays 天真实场景数据"
$DbPath = Join-Path $Root "data\lingxi.db"
$needBackfill = $true
if (Test-Path -LiteralPath $DbPath -PathType Leaf) {
    $statusOutput = & $VenvPython -m src.cli status 2>&1 | Out-String
    if ($statusOutput -match "作答数[：:]\s*(\d+)") {
        $existingAttempts = [int]$Matches[1]
        if ($existingAttempts -gt 0) {
            Write-Ok "数据库已存在 $existingAttempts 条作答，跳过回填"
            $needBackfill = $false
        }
    }
}
if ($needBackfill) {
    & $VenvPython -m src.cli collect --days $BackfillDays --students $Students --seed 42 --db $DbPath
    if ($LASTEXITCODE -ne 0) { Die "数据回填失败" }
    Write-Ok "已回填 $BackfillDays 天数据"
}

# ---------- 6. 防火墙放行 ----------
if (-not $NoFirewall) {
    Write-Step "放行防火墙端口 $Port"
    $existingRule = Get-NetFirewallRule -DisplayName "灵犀学伴 Web 服务" -ErrorAction SilentlyContinue
    if ($existingRule) {
        Write-Ok "防火墙规则已存在，跳过"
    } else {
        try {
            New-NetFirewallRule -DisplayName "灵犀学伴 Web 服务" -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port | Out-Null
            Write-Ok "防火墙规则已创建（端口 $Port）"
        } catch {
            Write-Warn2 "防火墙规则创建失败（需管理员权限）"
            Write-Warn2 "请在管理员 PowerShell 中手动执行："
            Write-Warn2 "  New-NetFirewallRule -DisplayName '灵犀学伴 Web 服务' -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port"
        }
    }
} else {
    Write-Step "跳过防火墙规则（-NoFirewall）"
}

# ---------- 7. 注册守护任务 ----------
$serviceStarted = $false
if (-not $NoScheduledTask) {
    Write-Step "注册守护任务（开机自启 + 每日采集 + 每日备份）"
    try {
        & (Join-Path $PSScriptRoot "install_scheduled_tasks.ps1") -ListenHost "0.0.0.0" -Port $Port
        if ($LASTEXITCODE -ne 0) { throw "install_scheduled_tasks 退出码非 0" }
        Write-Ok "守护任务已注册并启动"
        $serviceStarted = $true
    } catch {
        Write-Warn2 "调度任务注册失败（需管理员权限）"
        Write-Warn2 "将以前台模式启动服务供本机验证"
    }
} else {
    Write-Step "跳过调度任务注册（-NoScheduledTask）"
}

# ---------- 8. 本机验证 ----------
Write-Step "验证 SRE 端点"
$proc = $null
if (-not $serviceStarted) {
    $proc = Start-Process -FilePath $VenvPython -ArgumentList "-m","src.cli","serve","--host","127.0.0.1","--port",$Port -WorkingDirectory $Root -PassThru -WindowStyle Hidden
    Start-Sleep -Seconds 2
}

$verifyUrl = "http://127.0.0.1:$Port"
try {
    $healthz = Invoke-RestMethod -Uri "$verifyUrl/healthz" -TimeoutSec 5
    Write-Ok "健康检查通过：$($healthz.status)"
} catch {
    Die "健康检查失败：$($_.Exception.Message)"
}

try {
    $sre = Invoke-RestMethod -Uri "$verifyUrl/api/sre" -TimeoutSec 5
    $biz = $sre.business
    Write-Ok "SRE 端点可访问：请求量=$($sre.requests.total) 业务体量={题库:$($biz.questions), 作答:$($biz.attempts), 学生:$($biz.students)}"
} catch {
    Die "SRE 端点访问失败：$($_.Exception.Message)"
}

try {
    $metrics = Invoke-WebRequest -UseBasicParsing -Uri "$verifyUrl/metrics" -TimeoutSec 5
    Write-Ok "Prometheus /metrics 端点可访问（$($metrics.Content.Length) 字节）"
} catch {
    Write-Warn2 "/metrics 端点访问失败：$($_.Exception.Message)"
}

# ---------- 9. 输出对方拉取信息 ----------
Write-Step "部署完成"
$localIps = Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
    $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.PrefixOrigin -ne 'WellKnown'
} | Select-Object -ExpandProperty IPAddress

Write-Host ""
Write-Host "========== 技术伙伴拉取信息 ==========" -ForegroundColor Green
Write-Host "本机局域网 IP：" -ForegroundColor Green
foreach ($ip in $localIps) {
    Write-Host "  http://${ip}:$Port" -ForegroundColor Green
}
Write-Host ""
Write-Host "SRE 指标端点（两种格式任选）：" -ForegroundColor Green
Write-Host "  - Prometheus: GET /metrics   （可直接被 Prometheus 抓取，接 Grafana）" -ForegroundColor Green
Write-Host "  - JSON:       GET /api/sre    （请求量/错误率/p50/p95/p99/业务体量）" -ForegroundColor Green
Write-Host ""
Write-Host "健康检查端点：" -ForegroundColor Green
Write-Host "  - GET /healthz  （存活探针）" -ForegroundColor Green
Write-Host "  - GET /readyz   （就绪探针）" -ForegroundColor Green
Write-Host ""
Write-Host "对方拉取示例（任选一个 IP）：" -ForegroundColor Green
foreach ($ip in $localIps) {
    Write-Host "  curl http://${ip}:$Port/metrics" -ForegroundColor Green
    Write-Host "  curl http://${ip}:$Port/api/sre" -ForegroundColor Green
    break
}
Write-Host "======================================" -ForegroundColor Green

if ($proc) {
    Write-Host ""
    Write-Warn2 "服务以前台进程方式启动（PID=$($proc.Id)），关闭终端会停止。"
    Write-Warn2 "生产环境请用管理员权限执行本脚本（不加 -NoScheduledTask）以注册开机自启。"
    $procId = $proc.Id
    Write-Warn2 "验证完毕后可终止本进程：Stop-Process -Id $procId"
}
