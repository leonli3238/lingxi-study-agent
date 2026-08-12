"""AI 自适应学习路径引擎（纯函数，M7）。

定位：不是在「组卷」流程上打 AI 补丁，而是用 AI 重造学习闭环——
诊断薄弱点与错因 → 自适应难度 → 错题重练 + 薄弱点攻关 + 巩固拔高，
形成「诊断-干预-反馈」的自适应学习路径，与普通组卷(assemble)形成对照。

与 assemble_personalized 的区别：
- personalized 仅按薄弱知识点抽题，难度随机；
- adaptive 先诊断（薄弱点 + 各点建议难度），再用混合策略组卷：
  错题重练（订正最近错题）+ 薄弱点攻关（按建议难度抽新题）+ 巩固拔高
  （已掌握知识点的高难度题维持），并保证比例可配。
"""
from __future__ import annotations

import random
from typing import Any

from src.analytics import build_report
from src.assemble import InsufficientQuestionsError
from src.models import Attempt, LearningReport, Paper, Question

# 混合策略默认比例：错题重练 / 薄弱点攻关 / 巩固维持
# 重练比例低：薄弱学生重做错题易再次答错（-0.015），反而拖累掌握度
# 巩固用中等难度而非难题，避免已掌握知识点因答错而退化为薄弱
DEFAULT_RATIOS = (0.10, 0.65, 0.25)


def recommend_difficulty(mastery: float) -> int:
    """掌握度 → 建议难度（最近发展区：略高于当前水平，但薄弱时优先夯实基础）。

    mastery < 0.6 → 难度 1（夯实基础，提高答对率以累积正向学习反馈）
    0.6 ~ 0.8    → 难度 2
    >= 0.8       → 难度 4（拔高维持）
    """
    if mastery < 0.6:
        return 1
    if mastery < 0.8:
        return 2
    return 4


def diagnose(report: LearningReport) -> dict[str, Any]:
    """诊断学情：薄弱点 + 各知识点建议难度 + 错因概览。"""
    point_advice = [
        {
            "knowledge_point": p.knowledge_point,
            "mastery": p.mastery,
            "level": p.level,
            "recommended_difficulty": recommend_difficulty(p.mastery),
        }
        for p in report.points
    ]
    point_advice.sort(key=lambda x: (x["mastery"], x["knowledge_point"]))
    return {
        "student_id": report.student_id,
        "weak_points": list(report.weak_points),
        "point_advice": point_advice,
        "has_history": bool(report.points),
    }


def _latest_wrong_ids(attempts: list[Attempt], student_id: str) -> set[str]:
    """该学生最近一次作答为错的题目 id（与 assemble_retry 口径一致）。"""
    latest: dict[str, bool] = {}
    for a in attempts:
        if a.student_id == student_id:
            latest[a.question_id] = a.correct
    return {qid for qid, correct in latest.items() if not correct}


def recommend_path(
    questions: list[Question],
    attempts: list[Attempt],
    student_id: str,
    count: int,
    *,
    seed: int | None = None,
    ratios: tuple[float, float, float] = DEFAULT_RATIOS,
) -> Paper:
    """AI 自适应组卷：诊断 → 混合策略（错题重练 + 薄弱点攻关 + 巩固拔高）。

    - 无答题记录时退化为按难度 2 的普通抽题（冷启动）
    - 各桶题量按 ratios 分配并向下取整，不足则从剩余池补足
    - 题量不足时抛 InsufficientQuestionsError
    """
    if count < 1:
        raise ValueError(f"count 必须 ≥ 1，实际为 {count}")
    if len(questions) < count:
        raise InsufficientQuestionsError(
            f"题库仅 {len(questions)} 道，不足 count={count}"
        )
    if len(ratios) != 3 or any(r < 0 for r in ratios) or sum(ratios) <= 0:
        raise ValueError("ratios 必须为 3 个非负数且不全为 0")

    rng = random.Random(seed)
    report = build_report(attempts, questions, student_id)

    # 冷启动：无历史，按难度 ≤2 抽题
    if not report.points:
        easy = [q for q in questions if q.difficulty <= 2] or list(questions)
        picked = rng.sample(easy, k=min(count, len(easy)))
        if len(picked) < count:
            rest = [q for q in questions if q.id not in {x.id for x in picked}]
            picked += rng.sample(rest, count - len(picked))
        rng.shuffle(picked)
        return Paper(title="AI 自适应练习（冷启动）", questions=picked)

    diag = diagnose(report)
    advice = {p["knowledge_point"]: p["recommended_difficulty"] for p in diag["point_advice"]}
    wrong_ids = _latest_wrong_ids(attempts, student_id)

    # 配额分配（向下取整，余量留给攻关/补足）
    r_retry, r_attack, r_consolidate = ratios
    total_r = r_retry + r_attack + r_consolidate
    n_retry = min(len(wrong_ids), int(count * r_retry / total_r))
    n_attack = int(count * r_attack / total_r)
    n_consolidate = count - n_retry - n_attack

    picked: list[Question] = []
    picked_ids: set[str] = set()

    # 1. 错题重练：最近做错的题
    wrong_pool = [q for q in questions if q.id in wrong_ids and q.id not in picked_ids]
    rng.shuffle(wrong_pool)
    for q in wrong_pool[:n_retry]:
        picked.append(q)
        picked_ids.add(q.id)

    # 2. 薄弱点攻关：按建议难度从薄弱/一般知识点抽新题
    weak_kps = list(report.weak_points) or [p.knowledge_point for p in report.points]
    weak_kps.sort(key=lambda kp: next(
        (p.mastery for p in report.points if p.knowledge_point == kp), 1.0
    ))
    for kp in weak_kps:
        if len(picked) - n_retry >= n_attack:
            break
        target_diff = advice.get(kp, 2)
        # 优先目标难度，不足则放宽到 ±1
        candidates = [
            q for q in questions
            if q.knowledge_point == kp and q.id not in picked_ids
        ]
        by_diff = sorted(candidates, key=lambda q: abs(q.difficulty - target_diff))
        for q in by_diff[: max(0, n_attack - (len(picked) - n_retry))]:
            picked.append(q)
            picked_ids.add(q.id)

    # 3. 巩固维持：已掌握知识点的中等难度题（保持正向反馈，避免因难题答错退化为薄弱）
    mastered_kps = [p.knowledge_point for p in report.points if p.level == "掌握"]
    consolidate_pool = [
        q for q in questions
        if q.knowledge_point in mastered_kps and q.id not in picked_ids
    ]
    # 优先难度 2，其次 3，避免难度 4~5 导致答错退步
    consolidate_pool.sort(key=lambda q: abs(q.difficulty - 2))
    for q in consolidate_pool[:n_consolidate]:
        picked.append(q)
        picked_ids.add(q.id)

    # 4. 不足时从剩余题库随机补足（保证总量 = count）
    if len(picked) < count:
        rest = [q for q in questions if q.id not in picked_ids]
        if len(rest) < count - len(picked):
            raise InsufficientQuestionsError(
                f"候选题目不足：已选 {len(picked)}，需 {count}，剩余仅 {len(rest)}"
            )
        picked += rng.sample(rest, count - len(picked))

    rng.shuffle(picked)
    return Paper(title="AI 自适应学习路径", questions=picked[:count])
