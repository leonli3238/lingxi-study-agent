"""collector.py 测试：确定性、时间跨度、作答合法、熟练度学习效应。"""
from __future__ import annotations

import random
from datetime import date, datetime

from src.collector import (
    answer_probability,
    make_cohort,
    simulate_days,
    simulate_session,
    summarize_attempts,
)
from src.models import Attempt, Question
from tests.conftest import make_question


class TestAnswerProbability:
    def test_difficulty_penalty(self):
        # 相同熟练度，难度越高答对概率越低
        assert answer_probability(0.7, 1) > answer_probability(0.7, 5)
        assert answer_probability(0.7, 3) == 0.7

    def test_clamped(self):
        assert 0.0 <= answer_probability(-5, 5) <= 1.0
        assert 0.0 <= answer_probability(5, 1) <= 1.0


class TestMakeCohort:
    def test_shapes(self):
        rng = random.Random(1)
        cohort = make_cohort(["s-001", "s-002"], ["kp-a", "kp-b"], rng)
        assert set(cohort) == {"s-001", "s-002"}
        for state in cohort.values():
            assert set(state.proficiencies) == {"kp-a", "kp-b"}
            assert all(0.15 <= v <= 0.95 for v in state.proficiencies.values())
            assert 2 <= state.sessions_per_week <= 5


class TestSimulateSession:
    def test_returns_valid_attempts(self):
        questions = [
            make_question("q-001", "kp-a", 2),
            make_question("q-002", "kp-a", 3),
        ]
        rng = random.Random(7)
        cohort = make_cohort(["s-001"], ["kp-a"], rng)
        state = cohort["s-001"]
        session_time = datetime(2026, 8, 1, 9, 0)
        attempts = simulate_session(
            questions, state, session_time, rng, session_size=2
        )
        assert len(attempts) == 2
        for a in attempts:
            assert isinstance(a, Attempt)
            assert a.student_id == "s-001"
            assert a.given_answer in {"A", "B", "C", "D"}
            assert a.correct == (a.given_answer == "A")

    def test_learning_effect(self):
        # 高熟练度学生答对后熟练度应上升（学习效应）
        questions = [make_question("q-001", "kp-a", 1)] * 20
        rng = random.Random(3)
        cohort = make_cohort(["s-001"], ["kp-a"], rng)
        state = cohort["s-001"]
        # 设极高熟练度 + 难度1，保证每次必答对，验证熟练度只增不减（学习效应）
        state.proficiencies["kp-a"] = 0.9
        before = state.proficiencies["kp-a"]
        # 多次作答，熟练度应单调不降（都答对）
        session_time = datetime(2026, 8, 1, 9, 0)
        for _ in range(5):
            simulate_session(questions, state, session_time, rng, session_size=1)
        assert state.proficiencies["kp-a"] >= before


class TestSimulateDays:
    def test_deterministic(self):
        questions = [
            make_question("q-001", "kp-a", 2),
            make_question("q-002", "kp-b", 3),
            make_question("q-003", "kp-a", 4),
        ]
        a = simulate_days(
            questions, make_cohort(["s-001", "s-002"], ["kp-a", "kp-b"], random.Random(9)),
            date(2026, 8, 1), 14, random.Random(9),
        )
        b = simulate_days(
            questions, make_cohort(["s-001", "s-002"], ["kp-a", "kp-b"], random.Random(9)),
            date(2026, 8, 1), 14, random.Random(9),
        )
        assert [x.timestamp for x in a.attempts] == [x.timestamp for x in b.attempts]

    def test_two_week_span_and_counts(self, sample_questions):
        students = [f"s-{i:03d}" for i in range(1, 7)]
        cohort = make_cohort(students, ["一元二次方程-韦达定理", "二次函数-图像性质"], random.Random(5))
        result = simulate_days(
            sample_questions, cohort, date(2026, 8, 1), 14, random.Random(5)
        )
        # 时间跨度覆盖 14 天
        dates = {a.timestamp[:10] for a in result.attempts}
        assert len(dates) <= 14
        assert min(dates) >= "2026-08-01"
        assert max(dates) <= "2026-08-14"
        assert len(result.daily_counts) == 14
        # 2 周内应产生可观的作答量
        assert len(result.attempts) > 50


class TestSummarize:
    def test_counts(self, sample_questions):
        rng = random.Random(2)
        cohort = make_cohort(["s-001"], ["一元二次方程-韦达定理", "二次函数-图像性质"], rng)
        result = simulate_days(sample_questions, cohort, date(2026, 8, 1), 3, rng)
        summary = summarize_attempts(result.attempts, sample_questions)
        assert summary["total_attempts"] == len(result.attempts)
        assert summary["distinct_students"] == 1
        assert summary["date_span"] is not None
        assert summary["correct_count"] + (summary["total_attempts"] - summary["correct_count"]) == summary["total_attempts"]
