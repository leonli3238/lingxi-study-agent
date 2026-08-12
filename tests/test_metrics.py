"""metrics.py 测试：北极星指标与 A/B 对比计算。"""
from __future__ import annotations

from src.metrics import (
    accuracy,
    avg_mastery,
    compare_groups,
    compute_group_metrics,
    lift,
    north_star,
    weak_points_total,
)
from src.models import Attempt
from tests.conftest import make_question


def att(student: str, qid: str, correct: bool, ts: str = "2026-08-01T09:00:00") -> Attempt:
    return Attempt(student_id=student, question_id=qid, given_answer="A" if correct else "B",
                   correct=correct, timestamp=ts)


class TestWeakPointsTotal:
    def test_no_attempts(self, sample_questions):
        assert weak_points_total([], sample_questions, ["s-001"]) == 0

    def test_all_weak(self, sample_questions):
        attempts = [att("s-001", "q-001", False), att("s-001", "q-004", False)]
        # 2 个不同知识点都薄弱
        assert weak_points_total(attempts, sample_questions, ["s-001"]) == 2

    def test_multi_student(self, sample_questions):
        attempts = [
            att("s-001", "q-001", False),
            att("s-002", "q-004", False),
        ]
        # 每人 1 个薄弱点
        assert weak_points_total(attempts, sample_questions, ["s-001", "s-002"]) == 2


class TestAvgMastery:
    def test_empty(self, sample_questions):
        assert avg_mastery([], sample_questions, ["s-001"]) == 0.0

    def test_all_correct(self, sample_questions):
        attempts = [att("s-001", "q-001", True), att("s-001", "q-004", True)]
        assert avg_mastery(attempts, sample_questions, ["s-001"]) == 1.0


class TestAccuracy:
    def test_empty(self):
        assert accuracy([]) == 0.0

    def test_half(self):
        attempts = [att("s-001", "q-001", True), att("s-001", "q-002", False)]
        assert accuracy(attempts) == 0.5


class TestNorthStar:
    def test_elimination(self):
        before = {"weak_points_total": 10}
        after = {"weak_points_total": 6}
        assert north_star(before, after) == 0.4

    def test_zero_baseline(self):
        before = {"weak_points_total": 0}
        after = {"weak_points_total": 0}
        assert north_star(before, after) == 0.0

    def test_regression(self):
        before = {"weak_points_total": 5}
        after = {"weak_points_total": 8}
        assert north_star(before, after) == -0.6


class TestLift:
    def test_positive(self):
        assert lift({"x": 0.5}, {"x": 0.7}, "x") == 0.2

    def test_negative(self):
        assert lift({"x": 0.7}, {"x": 0.5}, "x") == round(0.5 - 0.7, 4)


class TestCompareGroups:
    def test_treatment_better(self):
        control = {
            "before": {"weak_points_total": 10, "avg_mastery": 0.5, "accuracy": 0.6},
            "after": {"weak_points_total": 8, "avg_mastery": 0.55, "accuracy": 0.62},
        }
        treatment = {
            "before": {"weak_points_total": 10, "avg_mastery": 0.5, "accuracy": 0.6},
            "after": {"weak_points_total": 4, "avg_mastery": 0.7, "accuracy": 0.75},
        }
        cmp = compare_groups(control, treatment)
        assert cmp["north_star_lift"] > 0
        assert cmp["mastery_lift_delta"] > 0
        assert cmp["accuracy_lift_delta"] > 0

    def test_control_better(self):
        control = {
            "before": {"weak_points_total": 10, "avg_mastery": 0.5, "accuracy": 0.6},
            "after": {"weak_points_total": 2, "avg_mastery": 0.8, "accuracy": 0.8},
        }
        treatment = {
            "before": {"weak_points_total": 10, "avg_mastery": 0.5, "accuracy": 0.6},
            "after": {"weak_points_total": 9, "avg_mastery": 0.52, "accuracy": 0.61},
        }
        cmp = compare_groups(control, treatment)
        assert cmp["north_star_lift"] < 0


class TestComputeGroupMetrics:
    def test_shapes(self, sample_questions):
        attempts = [att("s-001", "q-001", True), att("s-001", "q-002", False)]
        m = compute_group_metrics(attempts, sample_questions, ["s-001"])
        assert m["students"] == 1
        assert m["attempts"] == 2
        assert m["accuracy"] == 0.5
        assert "avg_mastery" in m
        assert "weak_points_total" in m
