"""A/B 实验编排（M7）：普通组卷 vs AI 自适应学习路径，2 周对比北极星指标。

实验设计：
- 学生等分为对照组 / 实验组（确定性分流，保证可复现）
- 分两阶段：前半段为基线期（两组都用普通组卷 assemble），后半段为干预期
  （对照组继续 assemble，实验组切换为 AI 自适应 recommend_path）
- 在阶段交界处与实验结束处分别计算北极星指标（薄弱点消除率）与辅助指标
- 全程基于可观测作答记录度量，不读取模拟器内部潜变量

这样既保留了「连续运行 2 周、真实时间序列数据」的验证，又能产出
「AI 重造流程 vs 单点流程」的 A/B 对比证据。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from src.adaptive import recommend_path
from src.assemble import assemble
from src.collector import (
    LOCAL_TZ,
    StudentState,
    make_cohort,
    simulate_day,
)
from src.metrics import compare_groups, compute_group_metrics
from src.models import Attempt, Paper, Question


@dataclass
class ABResult:
    """A/B 实验结果。"""

    days: int
    control_ids: list[str]
    treatment_ids: list[str]
    control_attempts: list[Attempt] = field(default_factory=list)
    treatment_attempts: list[Attempt] = field(default_factory=list)
    comparison: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "days": self.days,
            "control_ids": list(self.control_ids),
            "treatment_ids": list(self.treatment_ids),
            "control_attempts": len(self.control_attempts),
            "treatment_attempts": len(self.treatment_attempts),
            "comparison": self.comparison,
        }


def _split_groups(student_ids: list[str]) -> tuple[list[str], list[str]]:
    """确定性等分：奇偶交错分流，保证可复现且两组规模接近。"""
    control = student_ids[0::2]
    treatment = student_ids[1::2]
    return control, treatment


def _make_paper_fn(
    history: dict[str, list[Attempt]],
    questions: list[Question],
    *,
    adaptive: bool,
):
    """构造组卷策略闭包。

    adaptive=False → 普通组卷（与基线一致）；
    adaptive=True  → AI 自适应（基于该学生已累积的真实作答记录诊断并组卷）。
    """

    def paper_fn(
        qs: list[Question], state: StudentState, size: int, rng: random.Random
    ) -> Paper:
        if adaptive:
            hist = history.get(state.student_id, [])
            if hist:
                # 按建议题量组卷；adaptive 内部会冷启动处理无历史情况
                return recommend_path(qs, hist, state.student_id, size, seed=rng.randrange(1 << 30))
        return assemble(qs, count=size, seed=rng.randrange(1 << 30))

    return paper_fn


def run_experiment(
    questions: list[Question],
    student_ids: list[str],
    start_date: date,
    days: int,
    rng: random.Random,
    *,
    session_size_range: tuple[int, int] = (3, 6),
) -> ABResult:
    """运行 A/B 实验，返回对照组 vs 实验组的指标对比。

    - days 为偶数时基线/干预各半；为奇数时干预期多一天
    - 两组使用各自独立的 cohort 副本与 rng 派生流，避免互相污染
    """
    if days < 2:
        raise ValueError("实验天数需 ≥ 2")
    if len(student_ids) < 2:
        raise ValueError("学生数需 ≥ 2 才能分流")
    if not questions:
        raise ValueError("题库为空，无法实验")

    control_ids, treatment_ids = _split_groups(student_ids)
    kps = list(dict.fromkeys(q.knowledge_point for q in questions))

    mid = days // 2  # 基线期天数

    # 两组用相同种子初始化 cohort，保证基线掌握度/活跃度分布一致、可比
    cohort_seed = rng.randrange(1 << 30)
    control_cohort = make_cohort(control_ids, kps, random.Random(cohort_seed))
    treatment_cohort = make_cohort(treatment_ids, kps, random.Random(cohort_seed))
    # 但用各自独立的 rng 派生流推进模拟，避免日间随机互相污染
    control_rng = random.Random(rng.randrange(1 << 30))
    treatment_rng = random.Random(rng.randrange(1 << 30))

    control_history: dict[str, list[Attempt]] = {sid: [] for sid in control_ids}
    treatment_history: dict[str, list[Attempt]] = {sid: [] for sid in treatment_ids}

    control_all: list[Attempt] = []
    treatment_all: list[Attempt] = []

    for offset in range(days):
        day = start_date + timedelta(days=offset)
        is_intervention = offset >= mid

        # 对照组：全程普通组卷
        c_fn = _make_paper_fn(control_history, questions, adaptive=False)
        c_day = simulate_day(
            questions, control_cohort, day, control_rng,
            session_size_range=session_size_range, paper_fn=c_fn,
        )
        control_all.extend(c_day)
        for a in c_day:
            control_history[a.student_id].append(a)

        # 实验组：基线期普通，干预期 AI 自适应
        t_fn = _make_paper_fn(treatment_history, questions, adaptive=is_intervention)
        t_day = simulate_day(
            questions, treatment_cohort, day, treatment_rng,
            session_size_range=session_size_range, paper_fn=t_fn,
        )
        treatment_all.extend(t_day)
        for a in t_day:
            treatment_history[a.student_id].append(a)

    # 阶段切片：基线期 = mid 天，干预期 = 剩余
    control_before = control_all[: _count_first_phase(control_all, start_date, mid)]
    control_after = control_all
    treatment_before = treatment_all[: _count_first_phase(treatment_all, start_date, mid)]
    treatment_after = treatment_all

    comparison = compare_groups(
        control={
            "before": compute_group_metrics(control_before, questions, control_ids),
            "after": compute_group_metrics(control_after, questions, control_ids),
        },
        treatment={
            "before": compute_group_metrics(treatment_before, questions, treatment_ids),
            "after": compute_group_metrics(treatment_after, questions, treatment_ids),
        },
    )

    return ABResult(
        days=days,
        control_ids=control_ids,
        treatment_ids=treatment_ids,
        control_attempts=control_all,
        treatment_attempts=treatment_all,
        comparison=comparison,
    )


def _count_first_phase(attempts: list[Attempt], start_date: date, mid: int) -> int:
    """返回前 mid 天（基线期）的 attempts 数量（按 timestamp 日期判定）。"""
    cutoff = (start_date + timedelta(days=mid)).isoformat()
    n = 0
    for a in attempts:
        if (a.timestamp or "")[:10] < cutoff:
            n += 1
        else:
            break
    return n
