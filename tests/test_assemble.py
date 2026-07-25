"""assemble.py 测试：过滤、题量、知识点覆盖、确定性、异常。"""
from __future__ import annotations

import pytest

from src.assemble import InsufficientQuestionsError, assemble
from tests.conftest import make_question


class TestFiltering:
    def test_count_only(self, sample_questions):
        paper = assemble(sample_questions, count=5, seed=1)
        assert len(paper.questions) == 5
        # 无重复
        assert len({q.id for q in paper.questions}) == 5

    def test_filter_by_knowledge_point(self, sample_questions):
        paper = assemble(
            sample_questions, count=3, knowledge_points=["一元二次方程-韦达定理"], seed=1
        )
        assert all(q.knowledge_point == "一元二次方程-韦达定理" for q in paper.questions)

    def test_filter_by_difficulty(self, sample_questions):
        paper = assemble(sample_questions, count=3, difficulties=[2, 3], seed=1)
        assert all(q.difficulty in (2, 3) for q in paper.questions)

    def test_filter_combined(self, sample_questions):
        paper = assemble(
            sample_questions,
            count=2,
            knowledge_points=["一元二次方程-韦达定理", "二次函数-图像性质"],
            difficulties=[2, 3],
            seed=1,
        )
        assert len(paper.questions) == 2
        for q in paper.questions:
            assert q.knowledge_point in ("一元二次方程-韦达定理", "二次函数-图像性质")
            assert q.difficulty in (2, 3)


class TestCoverage:
    def test_every_knowledge_point_covered(self, sample_questions):
        kps = ["一元二次方程-韦达定理", "一元二次方程-求根公式", "二次函数-图像性质"]
        # 多个 seed 下均应保证覆盖
        for seed in range(10):
            paper = assemble(sample_questions, count=3, knowledge_points=kps, seed=seed)
            assert {q.knowledge_point for q in paper.questions} == set(kps)

    def test_duplicate_knowledge_points_deduplicated(self, sample_questions):
        paper = assemble(
            sample_questions,
            count=2,
            knowledge_points=["一元二次方程-韦达定理", "一元二次方程-韦达定理"],
            seed=1,
        )
        assert len(paper.questions) == 2


class TestDeterminism:
    def test_same_seed_same_result(self, sample_questions):
        p1 = assemble(sample_questions, count=5, seed=42)
        p2 = assemble(sample_questions, count=5, seed=42)
        assert [q.id for q in p1.questions] == [q.id for q in p2.questions]

    def test_different_seeds_differ(self, sample_questions):
        results = {
            tuple(q.id for q in assemble(sample_questions, count=5, seed=s).questions)
            for s in range(10)
        }
        assert len(results) > 1  # 10 个 seed 不可能全部相同

    def test_input_not_mutated(self, sample_questions):
        before = [q.id for q in sample_questions]
        assemble(sample_questions, count=5, seed=1)
        assert [q.id for q in sample_questions] == before


class TestErrors:
    def test_count_less_than_one(self, sample_questions):
        with pytest.raises(ValueError, match="count"):
            assemble(sample_questions, count=0)

    def test_invalid_difficulty(self, sample_questions):
        with pytest.raises(ValueError, match="1~5"):
            assemble(sample_questions, count=1, difficulties=[6])

    def test_count_less_than_knowledge_points(self, sample_questions):
        with pytest.raises(ValueError, match="知识点数"):
            assemble(
                sample_questions,
                count=1,
                knowledge_points=["一元二次方程-韦达定理", "二次函数-图像性质"],
            )

    def test_pool_insufficient(self, sample_questions):
        with pytest.raises(InsufficientQuestionsError, match="不足"):
            assemble(sample_questions, count=999)

    def test_knowledge_point_has_no_question(self, sample_questions):
        with pytest.raises(InsufficientQuestionsError, match="不存在的知识点"):
            assemble(sample_questions, count=1, knowledge_points=["不存在的知识点"])

    def test_knowledge_point_emptied_by_difficulty(self, sample_questions):
        # 韦达定理只有难度 2/3/4 的题，限定难度 5 后该知识点无题可用
        with pytest.raises(InsufficientQuestionsError, match="韦达定理"):
            assemble(
                sample_questions,
                count=1,
                knowledge_points=["一元二次方程-韦达定理"],
                difficulties=[5],
            )


class TestPaper:
    def test_title(self, sample_questions):
        paper = assemble(sample_questions, count=1, seed=1, title="周测卷")
        assert paper.title == "周测卷"

    def test_single_question_pool(self):
        only = [make_question("q-only")]
        paper = assemble(only, count=1, seed=1)
        assert [q.id for q in paper.questions] == ["q-only"]
