"""analytics.py 测试：掌握度分级、按知识点聚合、报告排序与建议。"""
from __future__ import annotations

import pytest

from src.analytics import (
    LEVEL_MASTERED,
    LEVEL_NORMAL,
    LEVEL_WEAK,
    build_report,
    mastery_level,
)
from src.models import Attempt
from tests.conftest import make_question


def make_attempt(
    question_id: str,
    correct: bool,
    student_id: str = "s-001",
) -> Attempt:
    return Attempt(
        student_id=student_id,
        question_id=question_id,
        given_answer="A" if correct else "B",
        correct=correct,
        timestamp="2026-07-25T10:00:00",
    )


class TestMasteryLevel:
    def test_weak_below_060(self):
        assert mastery_level(0.0) == LEVEL_WEAK
        assert mastery_level(0.59) == LEVEL_WEAK

    def test_normal_060_to_080(self):
        assert mastery_level(0.6) == LEVEL_NORMAL
        assert mastery_level(0.79) == LEVEL_NORMAL

    def test_mastered_at_080_and_above(self):
        assert mastery_level(0.8) == LEVEL_MASTERED
        assert mastery_level(1.0) == LEVEL_MASTERED


class TestBuildReport:
    @pytest.fixture
    def questions(self):
        return [
            make_question("q-001", "韦达定理", 2),
            make_question("q-002", "韦达定理", 3),
            make_question("q-003", "求根公式", 2),
            make_question("q-004", "求根公式", 3),
            make_question("q-005", "图像性质", 2),
        ]

    def test_aggregates_by_knowledge_point(self, questions):
        attempts = [
            make_attempt("q-001", True),
            make_attempt("q-002", False),
            make_attempt("q-003", True),
        ]
        report = build_report(attempts, questions, "s-001")
        by_kp = {p.knowledge_point: p for p in report.points}
        assert by_kp["韦达定理"].total == 2
        assert by_kp["韦达定理"].correct == 1
        assert by_kp["韦达定理"].mastery == 0.5
        assert by_kp["韦达定理"].level == LEVEL_WEAK
        assert by_kp["求根公式"].mastery == 1.0
        assert by_kp["求根公式"].level == LEVEL_MASTERED

    def test_points_sorted_weakest_first(self, questions):
        attempts = [
            make_attempt("q-001", True),  # 韦达定理 100%
            make_attempt("q-003", False),  # 求根公式 0%
            make_attempt("q-005", True),
            make_attempt("q-005", False),  # 图像性质 50%
        ]
        report = build_report(attempts, questions, "s-001")
        masteries = [p.mastery for p in report.points]
        assert masteries == sorted(masteries)
        assert report.points[0].knowledge_point == "求根公式"

    def test_weak_points_and_suggestions(self, questions):
        attempts = [make_attempt("q-001", False), make_attempt("q-003", True)]
        report = build_report(attempts, questions, "s-001")
        assert report.weak_points == ["韦达定理"]
        assert report.suggestions == ["建议针对「韦达定理」加强练习"]

    def test_filters_by_student(self, questions):
        attempts = [
            make_attempt("q-001", True, student_id="s-001"),
            make_attempt("q-003", False, student_id="s-002"),
        ]
        report = build_report(attempts, questions, "s-001")
        assert [p.knowledge_point for p in report.points] == ["韦达定理"]

    def test_empty_report_for_unknown_student(self, questions):
        report = build_report([], questions, "s-999")
        assert report.student_id == "s-999"
        assert report.points == []
        assert report.weak_points == []
        assert report.suggestions == []

    def test_unknown_question_id_raises(self, questions):
        attempts = [make_attempt("q-404", True)]
        with pytest.raises(ValueError, match="q-404"):
            build_report(attempts, questions, "s-001")

    def test_other_students_bad_qid_ignored(self, questions):
        """只校验目标学生的记录，其他学生的脏数据不影响。"""
        attempts = [
            make_attempt("q-001", True, student_id="s-001"),
            make_attempt("q-404", True, student_id="s-002"),
        ]
        report = build_report(attempts, questions, "s-001")
        assert len(report.points) == 1
