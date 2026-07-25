"""数据模型（AGENT.md 第 6 节的代码实现）。

schema 变更时必须同步修改 AGENT.md 第 6 节与本文件及对应测试。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Question:
    """一道可作答的题（当前仅选择题）。"""

    id: str
    subject: str
    stem: str
    options: list[str]
    answer: str
    knowledge_point: str
    difficulty: int  # 1（易）~ 5（难）整数

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Question":
        missing = [f for f in ("id", "subject", "stem", "options", "answer", "knowledge_point", "difficulty") if f not in data]
        if missing:
            raise ValueError(f"Question 缺少字段 {missing}: {data!r}")
        return cls(
            id=data["id"],
            subject=data["subject"],
            stem=data["stem"],
            options=list(data["options"]),
            answer=data["answer"],
            knowledge_point=data["knowledge_point"],
            difficulty=int(data["difficulty"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "subject": self.subject,
            "stem": self.stem,
            "options": list(self.options),
            "answer": self.answer,
            "knowledge_point": self.knowledge_point,
            "difficulty": self.difficulty,
        }


@dataclass
class Paper:
    """组题输出：一份试卷。"""

    title: str
    questions: list[Question] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "questions": [q.to_dict() for q in self.questions],
        }


@dataclass
class Attempt:
    """某学生对某题的一次作答及正误（M2 学情分析使用）。"""

    student_id: str
    question_id: str
    given_answer: str
    correct: bool
    timestamp: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Attempt":
        missing = [f for f in ("student_id", "question_id", "given_answer", "correct", "timestamp") if f not in data]
        if missing:
            raise ValueError(f"Attempt 缺少字段 {missing}: {data!r}")
        return cls(
            student_id=data["student_id"],
            question_id=data["question_id"],
            given_answer=data["given_answer"],
            correct=bool(data["correct"]),
            timestamp=data["timestamp"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "student_id": self.student_id,
            "question_id": self.question_id,
            "given_answer": self.given_answer,
            "correct": self.correct,
            "timestamp": self.timestamp,
        }


@dataclass
class PointStat:
    """单个知识点的掌握度统计（LearningReport 的组成部分，M2 使用）。"""

    knowledge_point: str
    total: int
    correct: int
    mastery: float  # 0~1
    level: str  # 薄弱 / 一般 / 掌握

    def to_dict(self) -> dict[str, Any]:
        return {
            "knowledge_point": self.knowledge_point,
            "total": self.total,
            "correct": self.correct,
            "mastery": self.mastery,
            "level": self.level,
        }


@dataclass
class LearningReport:
    """某学生的知识点掌握度总览 + 薄弱点 + 建议（M2 使用）。"""

    student_id: str
    points: list[PointStat] = field(default_factory=list)
    weak_points: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "student_id": self.student_id,
            "points": [p.to_dict() for p in self.points],
            "weak_points": list(self.weak_points),
            "suggestions": list(self.suggestions),
        }
