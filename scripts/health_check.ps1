param(
    [string]$Url = "http://127.0.0.1:8000/readyz",
    [int]$TimeoutSeconds = 5
)

$ErrorActionPreference = "Stop"
try {
    $response = Invoke-RestMethod -Uri $Url -TimeoutSec $TimeoutSeconds
    if ($response.status -ne "ready" -or $response.database -ne "ok") {
        throw "服务未就绪：$($response | ConvertTo-Json -Compress)"
    }
    Write-Output "healthy questions=$($response.questions) attempts=$($response.attempts)"
    exit 0
}
catch {
    Write-Error "健康检查失败：$($_.Exception.Message)"
    exit 1
}
