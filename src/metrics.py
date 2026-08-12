"""北极星指标与 A/B 对比计算（纯函数，M7）。

北极星指标：薄弱点消除率
    = (基线薄弱知识点总数 - 干预后薄弱知识点总数) / 基线薄弱知识点总数
    衡量 AI 自适应学习路径相对普通组卷，能否真正消除学生的薄弱知识点。

辅助指标：
- 平均掌握度提升：干预后平均掌握度 - 基线平均掌握度
- 正确率提升：干预后正确率 - 基线正确率
- 人均作答量：参与度参考

所有指标均基于可观测的作答记录（attempts）计算，不依赖模拟器内部状态。
"""
from __future__ import annotations

from typing import Any

from src.analytics import LEVEL_WEAK, build_report
from src.models import Attempt, Question


def weak_points_total(
    attempts: list[Attempt], questions: list[Question], student_ids: list[str]
) -> int:
    """一组学生在当前作答记录下的薄弱知识点总数（按学生×知识点计）。"""
    total = 0
    for sid in student_ids:
        report = build_report(attempts, questions, sid)
        total += len(report.weak_points)
    return total


def avg_mastery(
    attempts: list[Attempt], questions: list[Question], student_ids: list[str]
) -> float:
    """一组学生所有已学知识点的平均掌握度；无记录时为 0。"""
    acc = 0.0
    n = 0
    for sid in student_ids:
        report = build_report(attempts, questions, sid)
        for p in report.points:
            acc += p.mastery
            n += 1
    return acc / n if n else 0.0


def accuracy(attempts: list[Attempt], student_ids: list[str] | None = None) -> float:
    """一组学生的作答正确率；无记录时为 0。"""
    if student_ids is not None:
        ids = set(student_ids)
        attempts = [a for a in attempts if a.student_id in ids]
    if not attempts:
        return 0.0
    return sum(1 for a in attempts if a.correct) / len(attempts)


def compute_group_metrics(
    attempts: list[Attempt],
    questions: list[Question],
    student_ids: list[str],
) -> dict[str, Any]:
    """计算一组学生在当前作答记录下的全部指标。"""
    return {
        "students": len(student_ids),
        "attempts": len(attempts),
        "weak_points_total": weak_points_total(attempts, questions, student_ids),
        "avg_mastery": round(avg_mastery(attempts, questions, student_ids), 4),
        "accuracy": round(accuracy(attempts, student_ids), 4),
    }


def north_star(before: dict[str, Any], after: dict[str, Any]) -> float:
    """薄弱点消除率 = (before - after) / before；before 为 0 时返回 0。"""
    base = before["weak_points_total"]
    if base == 0:
        return 0.0
    return round((base - after["weak_points_total"]) / base, 4)


def lift(before: dict[str, Any], after: dict[str, Any], key: str) -> float:
    """某指标的绝对提升量（after - before）。"""
    return round(after[key] - before[key], 4)


def compare_groups(
    control: dict[str, dict[str, Any]],
    treatment: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """对比对照组与实验组的基线→干预指标变化。

    control/treatment 形如 {"before": {...}, "after": {...}}（compute_group_metrics 输出）。
    返回北极星指标（薄弱点消除率）与辅助指标的组间对比。
    """
    c_ns = north_star(control["before"], control["after"])
    t_ns = north_star(treatment["before"], treatment["after"])
    return {
        "control": {
            "north_star": c_ns,
            "mastery_lift": lift(control["before"], control["after"], "avg_mastery"),
            "accuracy_lift": lift(control["before"], control["after"], "accuracy"),
            "before": control["before"],
            "after": control["after"],
        },
        "treatment": {
            "north_star": t_ns,
            "mastery_lift": lift(treatment["before"], treatment["after"], "avg_mastery"),
            "accuracy_lift": lift(treatment["before"], treatment["after"], "accuracy"),
            "before": treatment["before"],
            "after": treatment["after"],
        },
        "north_star_lift": round(t_ns - c_ns, 4),
        "mastery_lift_delta": round(
            lift(treatment["before"], treatment["after"], "avg_mastery")
            - lift(control["before"], control["after"], "avg_mastery"),
            4,
        ),
        "accuracy_lift_delta": round(
            lift(treatment["before"], treatment["after"], "accuracy")
            - lift(control["before"], control["after"], "accuracy"),
            4,
        ),
    }
