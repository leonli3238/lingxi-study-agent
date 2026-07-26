"""组题逻辑（纯函数，不依赖文件系统/全局状态）。

- 按「知识点 + 难度 + 题量」约束从题库抽题生成试卷（AGENT.md 第 3 节 M1）
- 错题重练、按薄弱点个性化组题（M3）
"""
from __future__ import annotations

import random

from src.analytics import build_report
from src.models import Attempt, Paper, Question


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


def assemble_retry(
    questions: list[Question],
    attempts: list[Attempt],
    student_id: str,
    count: int | None = None,
    seed: int | None = None,
    title: str = "错题重练",
) -> Paper:
    """错题重练：抽取该学生做错过的题组卷（M3）。

    - 「错题」= 该学生对某题的**最近一次**作答为错（按记录顺序，后出现的视为更近）
    - count 为 None 时收录全部错题；指定 count 则随机抽取 count 道
    - 学生没有错题时返回空试卷（questions 为空）
    """
    latest: dict[str, bool] = {}
    for a in attempts:
        if a.student_id == student_id:
            latest[a.question_id] = a.correct

    wrong_ids = {qid for qid, correct in latest.items() if not correct}
    wrong_questions = [q for q in questions if q.id in wrong_ids]

    if count is not None:
        if count < 1:
            raise ValueError(f"count 必须 ≥ 1，实际为 {count}")
        if len(wrong_questions) < count:
            raise InsufficientQuestionsError(
                f"错题仅 {len(wrong_questions)} 道，不足 count={count}"
            )
        rng = random.Random(seed)
        wrong_questions = rng.sample(wrong_questions, count)

    # 按题库原顺序稳定输出，避免无谓抖动
    order = {q.id: i for i, q in enumerate(questions)}
    wrong_questions.sort(key=lambda q: order[q.id])
    return Paper(title=title, questions=wrong_questions)


def assemble_personalized(
    questions: list[Question],
    attempts: list[Attempt],
    student_id: str,
    count: int,
    seed: int | None = None,
    title: str = "个性化练习",
) -> Paper:
    """按薄弱点个性化组题：优先从该学生的薄弱知识点抽题（M3）。

    - 薄弱点判定复用 analytics.build_report（mastery < 0.6）
    - 抽题优先级：薄弱知识点的题（掌握度最低的知识点优先）→ 不足时用其余题补足
    - 该学生无答题记录（无法判定薄弱点）时抛 ValueError，提示改用 assemble
    """
    if count < 1:
        raise ValueError(f"count 必须 ≥ 1，实际为 {count}")
    if len(questions) < count:
        raise InsufficientQuestionsError(
            f"题库仅 {len(questions)} 道，不足 count={count}"
        )

    report = build_report(attempts, questions, student_id)
    if not report.points:
        raise ValueError(
            f"学生 {student_id} 无答题记录，无法判定薄弱点；请改用普通组卷（assemble）"
        )

    rng = random.Random(seed)
    selected: list[Question] = []
    picked_ids: set[str] = set()

    # 1. 按掌握度从低到高遍历薄弱知识点，依次抽题（report.points 已升序）
    for kp in report.weak_points:
        if len(selected) >= count:
            break
        candidates = [
            q for q in questions if q.knowledge_point == kp and q.id not in picked_ids
        ]
        rng.shuffle(candidates)
        for q in candidates[: count - len(selected)]:
            selected.append(q)
            picked_ids.add(q.id)

    # 2. 不足时从其余题目随机补足
    if len(selected) < count:
        rest = [q for q in questions if q.id not in picked_ids]
        selected.extend(rng.sample(rest, count - len(selected)))

    rng.shuffle(selected)
    return Paper(title=title, questions=selected)
