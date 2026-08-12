"""sre.py 测试：指标收集、Prometheus 导出、JSON 导出、路由归一化。"""
from __future__ import annotations

import time

from src.sre import LATENCY_BUCKETS, Metrics, _normalize_route, _percentile


class TestNormalizeRoute:
    def test_static(self):
        assert _normalize_route("/api/questions") == "/api/questions"
        assert _normalize_route("/healthz") == "/healthz"

    def test_student_id(self):
        assert _normalize_route("/api/report/s-001") == "/api/report/:id"

    def test_question_id(self):
        assert _normalize_route("/api/questions/q-002") == "/api/questions/:id"

    def test_pure_digit(self):
        assert _normalize_route("/api/123") == "/api/:id"

    def test_root(self):
        assert _normalize_route("/") == "/"


class TestPercentile:
    def test_empty(self):
        assert _percentile([], 0.5) == 0.0

    def test_single(self):
        assert _percentile([0.1], 0.5) == 0.1

    def test_median(self):
        assert _percentile([1, 2, 3, 4, 5], 0.5) == 3

    def test_p95(self):
        samples = list(range(1, 101))
        p95 = _percentile(samples, 0.95)
        assert 94 <= p95 <= 96

    def test_sorted_input_unchanged(self):
        s = [3, 1, 2]
        _percentile(s, 0.5)
        assert s == [3, 1, 2]  # 不修改原列表


class TestMetricsObserve:
    def test_total_counter(self):
        m = Metrics()
        m.observe("GET", "/healthz", 200, 0.001)
        m.observe("GET", "/healthz", 200, 0.002)
        snap = m.snapshot()
        assert snap["total"] == 2
        assert snap["by_status"]["200"] == 2

    def test_route_normalization(self):
        m = Metrics()
        m.observe("GET", "/api/report/s-001", 200, 0.01)
        m.observe("GET", "/api/report/s-002", 200, 0.02)
        snap = m.snapshot()
        # 两个不同学生 ID 应归一化到同一路由
        assert snap["by_route"]["GET|/api/report/:id"] == 2

    def test_error_status(self):
        m = Metrics()
        m.observe("POST", "/api/assemble", 422, 0.005)
        m.observe("GET", "/api/questions", 500, 0.01)
        snap = m.snapshot()
        assert snap["by_status"]["422"] == 1
        assert snap["by_status"]["500"] == 1


class TestRenderPrometheus:
    def test_has_help_and_type(self):
        m = Metrics()
        m.observe("GET", "/healthz", 200, 0.01)
        text = m.render_prometheus()
        assert "# HELP lingxi_uptime_seconds" in text
        assert "# TYPE lingxi_uptime_seconds gauge" in text
        assert "# HELP lingxi_http_requests_total" in text
        assert "# TYPE lingxi_http_requests_total counter" in text

    def test_request_counter_with_labels(self):
        m = Metrics()
        m.observe("GET", "/healthz", 200, 0.01)
        text = m.render_prometheus()
        assert 'lingxi_http_requests_total{method="GET",path="/healthz"} 1' in text

    def test_histogram_buckets(self):
        m = Metrics()
        m.observe("GET", "/healthz", 200, 0.003)
        m.observe("GET", "/healthz", 200, 0.02)
        text = m.render_prometheus()
        assert "lingxi_http_request_duration_seconds_bucket" in text
        assert "lingxi_http_request_duration_seconds_count 2" in text
        # 0.003 落入 le=0.005 桶
        assert 'le="0.005"} 1' in text

    def test_business_metrics(self):
        m = Metrics()
        biz = {"questions": 13, "attempts": 731, "students": 12, "knowledge_points": 4}
        text = m.render_prometheus(business=biz)
        assert "lingxi_business_questions 13" in text
        assert "lingxi_business_attempts 731" in text
        assert "lingxi_business_students 12" in text
        assert "lingxi_business_knowledge_points 4" in text

    def test_no_requests(self):
        m = Metrics()
        text = m.render_prometheus()
        assert "lingxi_uptime_seconds" in text
        assert "lingxi_http_request_duration_seconds_count 0" in text


class TestRenderJson:
    def test_structure(self):
        m = Metrics()
        m.observe("GET", "/healthz", 200, 0.01)
        m.observe("POST", "/api/assemble", 422, 0.02)
        data = m.render_json()
        assert data["service"] == "lingxi"
        assert "uptime_seconds" in data
        assert data["requests"]["total"] == 2
        assert data["requests"]["errors"] == 1
        assert data["requests"]["error_rate"] == 0.5

    def test_latency_percentiles(self):
        m = Metrics()
        for i in range(100):
            m.observe("GET", "/healthz", 200, 0.001 * (i + 1))
        data = m.render_json()
        assert data["latency_seconds"]["sample_count"] == 100
        assert data["latency_seconds"]["p50"] > 0
        assert data["latency_seconds"]["p95"] >= data["latency_seconds"]["p50"]

    def test_business_included(self):
        m = Metrics()
        biz = {"questions": 13, "attempts": 731, "students": 12, "knowledge_points": 4}
        data = m.render_json(business=biz)
        assert data["business"]["questions"] == 13
        assert data["business"]["attempts"] == 731

    def test_empty_error_rate(self):
        m = Metrics()
        data = m.render_json()
        assert data["requests"]["error_rate"] == 0.0
        assert data["requests"]["total"] == 0


class TestThreadSafety:
    def test_concurrent_observe(self):
        import threading

        m = Metrics()

        def worker():
            for _ in range(100):
                m.observe("GET", "/healthz", 200, 0.001)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        snap = m.snapshot()
        assert snap["total"] == 400
