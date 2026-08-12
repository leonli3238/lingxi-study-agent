"""experiment.py 测试：A/B 实验编排与北极星指标对比。"""
from __future__ import annotations

import random
from datetime import date

import pytest

from src.experiment import run_experiment
from tests.conftest import make_question


class TestRunExperiment:
    @pytest.fixture
    def exp_questions(self):
        """4 知识点 × 4 难度 × 3 题，足够 A/B 实验抽题与自适应选择。"""
        qs = []
        idx = 0
        for kp in ["kp-a", "kp-b", "kp-c", "kp-d"]:
            for d in [1, 2, 3, 4]:
                for _ in range(3):
                    idx += 1
                    qs.append(make_question(f"q-{idx:03d}", kp, d))
        return qs

    def test_returns_result(self, exp_questions):
        rng = random.Random(42)
        result = run_experiment(
            exp_questions, ["s-001", "s-002", "s-003", "s-004"],
            date(2026, 7, 24), 14, rng,
        )
        assert result.days == 14
        assert len(result.control_ids) == 2
        assert len(result.treatment_ids) == 2
        assert len(result.control_attempts) > 0
        assert len(result.treatment_attempts) > 0

    def test_comparison_structure(self, exp_questions):
        rng = random.Random(42)
        result = run_experiment(
            exp_questions, ["s-001", "s-002", "s-003", "s-004"],
            date(2026, 7, 24), 14, rng,
        )
        cmp = result.comparison
        assert "control" in cmp
        assert "treatment" in cmp
        assert "north_star_lift" in cmp
        assert "mastery_lift_delta" in cmp
        for group in ("control", "treatment"):
            assert "before" in cmp[group]
            assert "after" in cmp[group]
            assert "north_star" in cmp[group]
            assert "weak_points_total" in cmp[group]["before"]

    def test_treatment_better_on_mastery(self, exp_questions):
        """AI 自适应应在一周干预后提升平均掌握度（跨多 seed 验证鲁棒性）。"""
        deltas = []
        for seed in [42, 7, 99, 123]:
            rng = random.Random(seed)
            result = run_experiment(
                exp_questions, [f"s-{i:03d}" for i in range(1, 13)],
                date(2026, 7, 24), 14, rng,
            )
            deltas.append(result.comparison["mastery_lift_delta"])
        # 至少 3/4 的 seed 下 treatment 掌握度提升优于 control
        wins = sum(1 for d in deltas if d > 0)
        assert wins >= 3, f"mastery lift deltas: {deltas}"

    def test_deterministic(self, exp_questions):
        rng1 = random.Random(42)
        rng2 = random.Random(42)
        a = run_experiment(exp_questions, ["s-001", "s-002", "s-003", "s-004"],
                           date(2026, 7, 24), 14, rng1)
        b = run_experiment(exp_questions, ["s-001", "s-002", "s-003", "s-004"],
                           date(2026, 7, 24), 14, rng2)
        assert len(a.control_attempts) == len(b.control_attempts)
        assert len(a.treatment_attempts) == len(b.treatment_attempts)
        assert a.comparison == b.comparison

    def test_too_few_students(self, exp_questions):
        with pytest.raises(ValueError):
            run_experiment(exp_questions, ["s-001"], date(2026, 7, 24), 14, random.Random(1))

    def test_too_few_days(self, exp_questions):
        with pytest.raises(ValueError):
            run_experiment(exp_questions, ["s-001", "s-002"], date(2026, 7, 24), 1, random.Random(1))
