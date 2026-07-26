"""assemble_retry / assemble_personalized 测试（M3）。"""
from __future__ import annotations

import pytest

from src.assemble import (
    InsufficientQuestionsError,
    assemble_personalized,
    assemble_retry,
)
from src.models import Attempt
from tests.conftest import make_question


def make_attempt(
    question_id: str,
    correct: bool,
    student_id: str = "s-001",
    timestamp: str = "2026-07-25T10:00:00",
) -> Attempt:
    return Attempt(
        student_id=student_id,
        question_id=question_id,
        given_answer="A" if correct else "B",
        correct=correct,
        timestamp=timestamp,
    )


@pytest.fixture
def questions():
    return [
        make_question("q-001", "韦达定理", 2),
        make_question("q-002", "韦达定理", 3),
        make_question("q-003", "求根公式", 2),
        make_question("q-004", "求根公式", 3),
        make_question("q-005", "图像性质", 2),
        make_question("q-006", "图像性质", 3),
    ]


class TestAssembleRetry:
    def test_collects_wrong_questions(self, questions):
        attempts = [
            make_attempt("q-001", False),
            make_attempt("q-003", True),
            make_attempt("q-005", False),
        ]
        paper = assemble_retry(questions, attempts, "s-001")
        assert [q.id for q in paper.questions] == ["q-001", "q-005"]
        assert paper.title == "错题重练"

    def test_latest_attempt_wins(self, questions):
        """先错后对 → 不算错题；先对后错 → 算错题。"""
        attempts = [
            make_attempt("q-001", False),
            make_attempt("q-001", True),  # 订正对了
            make_attempt("q-003", True),
            make_attempt("q-003", False),  # 复做又错了
        ]
        paper = assemble_retry(questions, attempts, "s-001")
        assert [q.id for q in paper.questions] == ["q-003"]

    def test_filters_by_student(self, questions):
        attempts = [
            make_attempt("q-001", False, student_id="s-002"),
            make_attempt("q-003", False, student_id="s-001"),
        ]
        paper = assemble_retry(questions, attempts, "s-001")
        assert [q.id for q in paper.questions] == ["q-003"]

    def test_no_wrong_questions_returns_empty_paper(self, questions):
        attempts = [make_attempt("q-001", True)]
        paper = assemble_retry(questions, attempts, "s-001")
        assert paper.questions == []

    def test_count_samples_subset(self, questions):
        attempts = [make_attempt(f"q-00{i}", False) for i in range(1, 6)]
        paper = assemble_retry(questions, attempts, "s-001", count=2, seed=42)
        assert len(paper.questions) == 2
        p2 = assemble_retry(questions, attempts, "s-001", count=2, seed=42)
        assert [q.id for q in paper.questions] == [q.id for q in p2.questions]

    def test_count_exceeds_wrong_raises(self, questions):
        attempts = [make_attempt("q-001", False)]
        with pytest.raises(InsufficientQuestionsError, match="错题仅 1 道"):
            assemble_retry(questions, attempts, "s-001", count=3)

    def test_count_less_than_one_raises(self, questions):
        with pytest.raises(ValueError, match="count"):
            assemble_retry(questions, [make_attempt("q-001", False)], "s-001", count=0)


class TestAssemblePersonalized:
    def test_weak_points_prioritized(self, questions):
        # 韦达定理全错（薄弱），求根公式全对（掌握）
        attempts = [
            make_attempt("q-001", False),
            make_attempt("q-002", False),
            make_attempt("q-003", True),
            make_attempt("q-004", True),
        ]
        paper = assemble_personalized(questions, attempts, "s-001", count=2, seed=1)
        assert all(q.knowledge_point == "韦达定理" for q in paper.questions)

    def test_weakest_point_first(self, questions):
        # 韦达定理 0%（更薄弱），图像性质 50%（薄弱）；count=2 应优先出满韦达定理
        attempts = [
            make_attempt("q-001", False),
            make_attempt("q-002", False),
            make_attempt("q-005", True),
            make_attempt("q-006", False),
        ]
        paper = assemble_personalized(questions, attempts, "s-001", count=2, seed=1)
        assert {q.knowledge_point for q in paper.questions} == {"韦达定理"}

    def test_fills_from_rest_when_weak_insufficient(self, questions):
        # 只有韦达定理薄弱（2 道题），count=4 需要从其余补 2 道
        attempts = [
            make_attempt("q-001", False),
            make_attempt("q-003", True),
        ]
        paper = assemble_personalized(questions, attempts, "s-001", count=4, seed=1)
        assert len(paper.questions) == 4
        kps = [q.knowledge_point for q in paper.questions]
        assert kps.count("韦达定理") == 2  # 薄弱知识点的题全部收录

    def test_no_attempts_raises(self, questions):
        with pytest.raises(ValueError, match="无答题记录"):
            assemble_personalized(questions, [], "s-999", count=2)

    def test_deterministic_with_seed(self, questions):
        attempts = [make_attempt("q-001", False)]
        p1 = assemble_personalized(questions, attempts, "s-001", count=3, seed=7)
        p2 = assemble_personalized(questions, attempts, "s-001", count=3, seed=7)
        assert [q.id for q in p1.questions] == [q.id for q in p2.questions]

    def test_count_exceeds_bank_raises(self, questions):
        attempts = [make_attempt("q-001", False)]
        with pytest.raises(InsufficientQuestionsError, match="不足"):
            assemble_personalized(questions, attempts, "s-001", count=99)

    def test_no_duplicates(self, questions):
        attempts = [
            make_attempt("q-001", False),
            make_attempt("q-003", False),
            make_attempt("q-005", False),
        ]
        paper = assemble_personalized(questions, attempts, "s-001", count=6, seed=3)
        ids = [q.id for q in paper.questions]
        assert len(ids) == len(set(ids)) == 6
