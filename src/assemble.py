"""组题逻辑（纯函数，不依赖文件系统/全局状态）。

按「知识点 + 难度 + 题量」约束从题库抽题生成试卷（AGENT.md 第 3 节 M1）。
"""
from __future__ import annotations

import random

from src.models import Paper, Question


class InsufficientQuestionsError(Exception):
    """候选题目不足以满足组题约束。"""


def assemble(
    questions: list[Question],
    count: int,
    knowledge_points: list[str] | None = None,
    difficulties: list[int] | None = None,
    seed: int | None = None,
    title: str = "自动组卷",
) -> Paper:
    """按约束从题库抽题生成试卷。

    - knowledge_points：指定后，只从这些知识点抽题，且保证每个知识点至少 1 题
    - difficulties：允许的难度集合（1~5），None 表示不限
    - seed：随机种子，相同 seed 结果确定（便于测试与复现）
    """
    if count < 1:
        raise ValueError(f"count 必须 ≥ 1，实际为 {count}")
    if difficulties is not None:
        invalid = [d for d in difficulties if d < 1 or d > 5]
        if invalid:
            raise ValueError(f"difficulty 必须为 1~5 整数，非法值 {invalid}")

    kps = list(dict.fromkeys(knowledge_points)) if knowledge_points else None
    if kps is not None and count < len(kps):
        raise ValueError(
            f"count={count} 小于指定知识点数 {len(kps)}，无法保证每个知识点至少 1 题"
        )

    # 1. 过滤候选池
    pool = [
        q
        for q in questions
        if (kps is None or q.knowledge_point in kps)
        and (difficulties is None or q.difficulty in difficulties)
    ]

    # 2. 校验知识点覆盖可行性
    if kps is not None:
        missing = [kp for kp in kps if not any(q.knowledge_point == kp for q in pool)]
        if missing:
            raise InsufficientQuestionsError(
                f"以下知识点在当前约束下无可用题目：{missing}"
            )
    if len(pool) < count:
        raise InsufficientQuestionsError(
            f"候选题目仅 {len(pool)} 道，不足 count={count}"
        )

    # 3. 抽题：先保证每个指定知识点 1 题，再从剩余池随机补足
    rng = random.Random(seed)
    selected: list[Question] = []
    remaining = list(pool)
    if kps is not None:
        for kp in kps:
            candidates = [q for q in remaining if q.knowledge_point == kp]
            picked = rng.choice(candidates)
            selected.append(picked)
            remaining.remove(picked)
    selected.extend(rng.sample(remaining, count - len(selected)))

    # 4. 打乱题目顺序
    rng.shuffle(selected)
    return Paper(title=title, questions=selected)
