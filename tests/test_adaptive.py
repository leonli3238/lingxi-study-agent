"""adaptive.py 测试：诊断、难度推荐、自适应组卷策略。"""
from __future__ import annotations

import random

import pytest

from src.adaptive import diagnose, recommend_difficulty, recommend_path
from src.analytics import build_report
from src.assemble import InsufficientQuestionsError
from src.models import Attempt
from tests.conftest import make_question


def make_attempt(student: str, qid: str, correct: bool, ts: str = "2026-08-01T09:00:00") -> Attempt:
    return Attempt(student_id=student, question_id=qid, given_answer="A" if correct else "B",
                   correct=correct, timestamp=ts)


class TestRecommendDifficulty:
    def test_weak_gets_easy(self):
        assert recommend_difficulty(0.3) == 1
        assert recommend_difficulty(0.5) == 1

    def test_mastered_gets_harder(self):
        assert recommend_difficulty(0.85) == 4

    def test_middle(self):
        assert recommend_difficulty(0.7) == 2


class TestDiagnose:
    def test_weak_points_identified(self, sample_questions):
        attempts = [
            make_attempt("s-001", "q-001", False),
            make_attempt("s-001", "q-002", False),
            make_attempt("s-001", "q-004", True),
            make_attempt("s-001", "q-005", True),
        ]
        report = build_report(attempts, sample_questions, "s-001")
        diag = diagnose(report)
        assert "一元二次方程-韦达定理" in diag["weak_points"]
        assert diag["has_history"] is True

    def test_no_history(self):
        from src.models import LearningReport

        report = LearningReport(student_id="s-empty")
        diag = diagnose(report)
        assert diag["has_history"] is False
        assert diag["weak_points"] == []


class TestRecommendPath:
    def test_cold_start_no_history(self, sample_questions):
        paper = recommend_path(sample_questions, [], "s-001", 3, seed=42)
        assert len(paper.questions) == 3
        # 冷启动应选偏易的题
        assert all(q.difficulty <= 3 for q in paper.questions)

    def test_count_respected(self, sample_questions):
        attempts = [
            make_attempt("s-001", "q-001", False),
            make_attempt("s-001", "q-004", True),
        ]
        paper = recommend_path(sample_questions, attempts, "s-001", 5, seed=1)
        assert len(paper.questions) == 5

    def test_weak_points_prioritized(self, sample_questions):
        """薄弱知识点应在试卷中占比更高。"""
        attempts = [
            make_attempt("s-001", "q-001", False),
            make_attempt("s-001", "q-002", False),
            make_attempt("s-001", "q-004", True),
            make_attempt("s-001", "q-005", True),
            make_attempt("s-001", "q-007", True),
            make_attempt("s-001", "q-008", True),
        ]
        paper = recommend_path(sample_questions, attempts, "s-001", 6, seed=10)
        kps = [q.knowledge_point for q in paper.questions]
        # 韦达定理是薄弱点，应在试卷中出现
        assert "一元二次方程-韦达定理" in kps

    def test_no_duplicates(self, sample_questions):
        attempts = [make_attempt("s-001", "q-001", False)]
        paper = recommend_path(sample_questions, attempts, "s-001", 5, seed=3)
        ids = [q.id for q in paper.questions]
        assert len(ids) == len(set(ids))

    def test_count_too_large_raises(self, sample_questions):
        with pytest.raises(InsufficientQuestionsError):
            recommend_path(sample_questions, [], "s-001", 100)

    def test_invalid_count(self, sample_questions):
        with pytest.raises(ValueError):
            recommend_path(sample_questions, [], "s-001", 0)

    def test_deterministic(self, sample_questions):
        attempts = [make_attempt("s-001", "q-001", False), make_attempt("s-001", "q-004", True)]
        a = recommend_path(sample_questions, attempts, "s-001", 4, seed=7)
        b = recommend_path(sample_questions, attempts, "s-001", 4, seed=7)
        assert [q.id for q in a.questions] == [q.id for q in b.questions]
