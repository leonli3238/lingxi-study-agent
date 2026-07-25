"""测试共享 fixtures。"""
from __future__ import annotations

import pytest

from src.models import Question


def make_question(
    id: str = "q-test",
    knowledge_point: str = "一元二次方程-韦达定理",
    difficulty: int = 2,
) -> Question:
    return Question(
        id=id,
        subject="math",
        stem=f"测试题干 {id}",
        options=["A. 1", "B. 2", "C. 3", "D. 4"],
        answer="A",
        knowledge_point=knowledge_point,
        difficulty=difficulty,
    )


@pytest.fixture
def sample_questions() -> list[Question]:
    """3 个知识点 × 多难度的小题库，供组题测试使用。"""
    return [
        make_question("q-001", "一元二次方程-韦达定理", 2),
        make_question("q-002", "一元二次方程-韦达定理", 3),
        make_question("q-003", "一元二次方程-韦达定理", 4),
        make_question("q-004", "一元二次方程-求根公式", 1),
        make_question("q-005", "一元二次方程-求根公式", 2),
        make_question("q-006", "一元二次方程-求根公式", 5),
        make_question("q-007", "二次函数-图像性质", 2),
        make_question("q-008", "二次函数-图像性质", 3),
    ]
