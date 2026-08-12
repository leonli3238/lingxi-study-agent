"""SRE 可观测性指标收集与导出（/metrics + /api/sre）。

定位：
- 线程安全地累计 HTTP 请求指标（总量、按状态、错误率、延迟分位数），
  供技术伙伴通过 Prometheus /metrics 或 JSON /api/sre 拉取查看线上运行状况。
- 业务指标（题库规模、作答数、学生数、知识点数）从 SQLite 实时查询，反映业务体量。
- 纯函数导出（render_prometheus / render_json），可单测、不依赖 HTTP 层。
"""
from __future__ import annotations

import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

# Prometheus 直方图桶边界（秒），覆盖毫秒到秒级延迟
LATENCY_BUCKETS: tuple[float, ...] = (
    0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0,
)
# 滑动窗口大小：最近 N 个请求用于计算分位数
SAMPLE_WINDOW = 1024


@dataclass
class _Counters:
    """线程安全的请求计数与延迟样本。"""

    total: int = 0
    by_status: Counter = field(default_factory=Counter)
    by_route: Counter = field(default_factory=Counter)  # method|path → count
    latency_samples: deque = field(default_factory=lambda: deque(maxlen=SAMPLE_WINDOW))
    latency_sum: float = 0.0  # 全部请求的累计延迟（秒），用于平均值
    started_at: float = field(default_factory=time.time)  # monotonic 启动时刻


class Metrics:
    """进程内 SRE 指标收集器（线程安全）。

    用法：在 HTTP 服务启动时创建一个实例，每个请求结束时调用 observe()，
    然后用 render_prometheus() / render_json() 导出。
    """

    def __init__(self, *, now_monotonic: float | None = None,
                 now_wall: datetime | None = None) -> None:
        self._lock = threading.Lock()
        self._c = _Counters()
        if now_monotonic is not None:
            self._c.started_at = now_monotonic
        self._start_wall = now_wall or datetime.now(timezone.utc)

    def observe(self, method: str, path: str, status: int, elapsed_seconds: float) -> None:
        """记录一次请求。elapsed_seconds 为该请求耗时（秒）。"""
        with self._lock:
            self._c.total += 1
            self._c.by_status[str(status)] += 1
            # 路径归一化：去掉数字型路径段（如 /api/report/s-001 → /api/report/:id）
            route = _normalize_route(path)
            self._c.by_route[f"{method}|{route}"] += 1
            self._c.latency_samples.append(elapsed_seconds)
            self._c.latency_sum += elapsed_seconds

    def snapshot(self) -> dict:
        """返回当前指标快照（dict），供 render_* 使用。"""
        with self._lock:
            samples = list(self._c.latency_samples)
            return {
                "total": self._c.total,
                "by_status": dict(self._c.by_status),
                "by_route": dict(self._c.by_route),
                "latency_samples": samples,
                "latency_sum": self._c.latency_sum,
                "uptime_seconds": time.time() - self._c.started_at,
                "started_at_wall": self._start_wall.isoformat(),
            }

    def render_prometheus(self, *, business: dict | None = None) -> str:
        """导出 Prometheus exposition format 文本。"""
        snap = self.snapshot()
        lines: list[str] = []

        # uptime
        lines.append("# HELP lingxi_uptime_seconds Service uptime in seconds")
        lines.append("# TYPE lingxi_uptime_seconds gauge")
        lines.append(f"lingxi_uptime_seconds {snap['uptime_seconds']:.4f}")

        # 请求总数
        lines.append("# HELP lingxi_http_requests_total Total HTTP requests")
        lines.append("# TYPE lingxi_http_requests_total counter")
        for route, count in sorted(snap["by_route"].items()):
            method, path = route.split("|", 1)
            lines.append(
                f'lingxi_http_requests_total{{method="{method}",path="{path}"}} {count}'
            )
        if not snap["by_route"]:
            lines.append(f'lingxi_http_requests_total {snap["total"]}')

        # 按状态码
        lines.append("# HELP lingxi_http_responses_by_status HTTP responses by status code")
        lines.append("# TYPE lingxi_http_responses_by_status counter")
        for status, count in sorted(snap["by_status"].items()):
            lines.append(f'lingxi_http_responses_by_status{{status="{status}"}} {count}')

        # 延迟直方图
        lines.append("# HELP lingxi_http_request_duration_seconds HTTP request duration")
        lines.append("# TYPE lingxi_http_request_duration_seconds histogram")
        samples = snap["latency_samples"]
        bucket_counts = []
        for bound in LATENCY_BUCKETS:
            cnt = sum(1 for s in samples if s <= bound)
            bucket_counts.append(cnt)
            lines.append(f'lingxi_http_request_duration_seconds_bucket{{le="{bound}"}} {cnt}')
        lines.append(
            f'lingxi_http_request_duration_seconds_bucket{{le="+Inf"}} {len(samples)}'
        )
        lines.append(f"lingxi_http_request_duration_seconds_count {len(samples)}")
        lines.append(f"lingxi_http_request_duration_seconds_sum {snap['latency_sum']:.6f}")

        # 业务指标（gauge）
        if business:
            lines.append("# HELP lingxi_business_questions Total questions in bank")
            lines.append("# TYPE lingxi_business_questions gauge")
            lines.append(f"lingxi_business_questions {business.get('questions', 0)}")
            lines.append("# HELP lingxi_business_attempts Total attempts recorded")
            lines.append("# TYPE lingxi_business_attempts gauge")
            lines.append(f"lingxi_business_attempts {business.get('attempts', 0)}")
            lines.append("# HELP lingxi_business_students Total distinct students")
            lines.append("# TYPE lingxi_business_students gauge")
            lines.append(f"lingxi_business_students {business.get('students', 0)}")
            lines.append("# HELP lingxi_business_knowledge_points Total knowledge points")
            lines.append("# TYPE lingxi_business_knowledge_points gauge")
            lines.append(
                f"lingxi_business_knowledge_points {business.get('knowledge_points', 0)}"
            )

        lines.append("")  # 末尾换行
        return "\n".join(lines)

    def render_json(self, *, business: dict | None = None) -> dict:
        """导出 JSON 友好的指标快照。"""
        snap = self.snapshot()
        samples = snap["latency_samples"]
        errors = sum(
            cnt for status, cnt in snap["by_status"].items()
            if status.startswith(("4", "5"))
        )
        total = snap["total"]
        return {
            "service": "lingxi",
            "started_at": snap["started_at_wall"],
            "uptime_seconds": round(snap["uptime_seconds"], 2),
            "requests": {
                "total": total,
                "by_status": snap["by_status"],
                "by_route": snap["by_route"],
                "errors": errors,
                "error_rate": round(errors / total, 4) if total else 0.0,
            },
            "latency_seconds": {
                "sample_count": len(samples),
                "p50": _percentile(samples, 0.50),
                "p95": _percentile(samples, 0.95),
                "p99": _percentile(samples, 0.99),
                "avg": round(snap["latency_sum"] / total, 6) if total else 0.0,
            },
            "business": business or {},
        }


def _normalize_route(path: str) -> str:
    """将路径中的数字/ID 段归一化为 :id，减少 label 基数爆炸。

    /api/report/s-001 → /api/report/:id
    /api/questions    → /api/questions
    """
    parts = path.split("/")
    normalized: list[str] = []
    for part in parts:
        if not part:
            normalized.append("")
            continue
        # 形如 s-001 / q-002 / 纯数字 → 归一化
        if "-" in part and part.split("-")[0].isalpha() and part.split("-", 1)[1].replace("-", "").isdigit():
            normalized.append(":id")
        elif part.isdigit():
            normalized.append(":id")
        else:
            normalized.append(part)
    return "/".join(normalized)


def _percentile(samples: list[float], q: float) -> float:
    """计算分位数（最近邻插值）；样本不足时返回 0。"""
    if not samples:
        return 0.0
    s = sorted(samples)
    if len(s) == 1:
        return round(s[0], 6)
    k = (len(s) - 1) * q
    f = int(k)
    c = min(f + 1, len(s) - 1)
    if f == c:
        return round(s[f], 6)
    return round(s[f] + (s[c] - s[f]) * (k - f), 6)
