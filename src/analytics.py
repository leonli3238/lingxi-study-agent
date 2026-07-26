"""学情分析逻辑（纯函数，不依赖文件系统/全局状态）。

读答题记录 → 按知识点聚合正确率 → 掌握度分级 → LearningReport（AGENT.md 第 3 节 M2）。
掌握度分级约定（AGENT.md 第 6 节）：mastery < 0.6 → 薄弱；0.6~0.8 → 一般；≥ 0.8 → 掌握。
"""
from __future__ import annotations

from src.models import Attempt, LearningReport, PointStat, Question

WEAK_THRESHOLD = 0.6
MASTERED_THRESHOLD = 0.8

LEVEL_WEAK = "薄弱"
LEVEL_NORMAL = "一般"
LEVEL_MASTERED = "掌握"


def mastery_level(mastery: float) -> str:
    """按 AGENT.md 第 6 节约定将掌握度映射为分级。"""
    if mastery < WEAK_THRESHOLD:
        return LEVEL_WEAK
    if mastery < MASTERED_THRESHOLD:
        return LEVEL_NORMAL
    return LEVEL_MASTERED


def build_report(
    attempts: list[Attempt],
    questions: list[Question],
    student_id: str,
) -> LearningReport:
    """根据某学生的答题记录与题库生成学情报告。

    - 只统计 student_id 的记录；该学生无记录时返回空报告（points 为空）
    - 答题记录引用了题库不存在的 question_id 视为数据错误，抛 ValueError
    - points 按掌握度升序排列（最薄弱的排最前）
    """
    kp_by_qid = {q.id: q.knowledge_point for q in questions}

    own = [a for a in attempts if a.student_id == student_id]
    unknown = sorted({a.question_id for a in own if a.question_id not in kp_by_qid})
    if unknown:
        raise ValueError(f"答题记录引用了题库不存在的题目：{unknown}")

    totals: dict[str, int] = {}
    corrects: dict[str, int] = {}
    for a in own:
        kp = kp_by_qid[a.question_id]
        totals[kp] = totals.get(kp, 0) + 1
        if a.correct:
            corrects[kp] = corrects.get(kp, 0) + 1

    points = [
        PointStat(
            knowledge_point=kp,
            total=total,
            correct=corrects.get(kp, 0),
            mastery=round(corrects.get(kp, 0) / total, 4),
            level=mastery_level(corrects.get(kp, 0) / total),
        )
        for kp, total in totals.items()
    ]
    points.sort(key=lambda p: (p.mastery, p.knowledge_point))

    weak_points = [p.knowledge_point for p in points if p.level == LEVEL_WEAK]
    suggestions = [f"建议针对「{kp}」加强练习" for kp in weak_points]

    return LearningReport(
        student_id=student_id,
        points=points,
        weak_points=weak_points,
        suggestions=suggestions,
    )
