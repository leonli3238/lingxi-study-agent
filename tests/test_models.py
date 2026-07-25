"""models.py 测试：from_dict/to_dict 往返与字段校验。"""
from __future__ import annotations

import pytest

from src.models import Attempt, Paper, Question

QUESTION_DICT = {
    "id": "q-001",
    "subject": "math",
    "stem": "方程 x^2 - 5x + 6 = 0 的两根之和是？",
    "options": ["A. 5", "B. -5", "C. 6", "D. -6"],
    "answer": "A",
    "knowledge_point": "一元二次方程-韦达定理",
    "difficulty": 2,
}


class TestQuestion:
    def test_from_dict_roundtrip(self):
        q = Question.from_dict(QUESTION_DICT)
        assert q.id == "q-001"
        assert q.knowledge_point == "一元二次方程-韦达定理"
        assert q.difficulty == 2
        assert q.to_dict() == QUESTION_DICT

    def test_from_dict_missing_field(self):
        bad = dict(QUESTION_DICT)
        del bad["answer"]
        with pytest.raises(ValueError, match="answer"):
            Question.from_dict(bad)


class TestPaper:
    def test_to_dict(self):
        q = Question.from_dict(QUESTION_DICT)
        paper = Paper(title="测试卷", questions=[q])
        d = paper.to_dict()
        assert d["title"] == "测试卷"
        assert d["questions"] == [QUESTION_DICT]


class TestAttempt:
    def test_from_dict_roundtrip(self):
        data = {
            "student_id": "s-001",
            "question_id": "q-001",
            "given_answer": "B",
            "correct": False,
            "timestamp": "2026-07-25T10:00:00",
        }
        a = Attempt.from_dict(data)
        assert a.correct is False
        assert a.to_dict() == data

    def test_from_dict_missing_field(self):
        with pytest.raises(ValueError, match="student_id"):
            Attempt.from_dict({"question_id": "q-001"})
