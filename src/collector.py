"""真实场景数据采集器（用于「连续运行 ≥2 周、积累真实数据」的验证目标）。

定位：
- 面向无真人使用的场景，模拟一组学生在真实时间轴上使用系统（组卷 → 作答 →
  学习 → 进步/退步），持续把作答记录写入与 Web 服务共用的 SQLite，从而在数周
  内累积出真实的「时间序列 + 学情变化」数据，验证全链路（assemble → attempt →
  report）能长期稳定运行。
- 模拟逻辑是**纯函数**（不碰文件/网络），确定性可用 seed 复现；IO（写库、读取）
  由调用方（cli.py）编排。

现实性假设：
- 每个学生每个知识点有一个潜在熟练度（0~1）；答对概率随熟练度和题目难度变化。
- 答对后该知识点熟练度小幅上升（学习），答错后小幅下降（遗忘）。
- 学生按「每周活跃次数」在一天内以工作日更密集的规律作答，作答时间落在白天。
"""
from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from src.assemble import assemble
from src.models import Attempt, Paper, Question

LOCAL_TZ = timezone(timedelta(hours=8))  # 生成本地时间戳，与 README 示例一致

# 可插拔组卷策略：根据题库、学生状态、题量、rng 生成试卷
# 默认 None → 用 assemble 按随机知识点组卷；实验中可传入 adaptive 闭包
PaperFn = Any  # Callable[[list[Question], StudentState, int, random.Random], Paper]


@dataclass
class StudentState:
    """某个学生在模拟过程中的可变状态（每知识点熟练度）。"""

    student_id: str
    proficiencies: dict[str, float]  # kp -> 熟练度 0~1
    sessions_per_week: int = 3  # 每周活跃作答次数


@dataclass
class SimulationResult:
    """一次模拟的输出：作答记录 + 分日统计。"""

    attempts: list[Attempt] = field(default_factory=list)
    daily_counts: list[tuple[str, int]] = field(default_factory=list)  # (YYYY-MM-DD, 次数)


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def make_cohort(
    student_ids: list[str],
    knowledge_points: list[str],
    rng: random.Random,
    *,
    base_mu: float = 0.55,
    base_spread: float = 0.22,
) -> dict[str, StudentState]:
    """初始化一组学生：为每个知识点抽取初始熟练度（正态分布并截断）。"""
    cohort: dict[str, StudentState] = {}
    for sid in student_ids:
        profs = {}
        for kp in knowledge_points:
            profs[kp] = _clamp(
                rng.gauss(base_mu, base_spread), 0.15, 0.95
            )
        cohort[sid] = StudentState(
            student_id=sid,
            proficiencies=profs,
            sessions_per_week=rng.randint(2, 5),
        )
    return cohort


def answer_probability(proficiency: float, difficulty: int) -> float:
    """某学生答对一道题的概率：熟练度越高越易答对，题越难越易答错。"""
    return _clamp(proficiency - (difficulty - 3) * 0.10)


def _wrong_option(question: Question, rng: random.Random) -> str:
    """随机选一个错误选项（用于答错时生成 given_answer）。"""
    return rng.choice([o[:1] for o in question.options if o[:1] != question.answer])


def simulate_session(
    questions: list[Question],
    state: StudentState,
    session_time: datetime,
    rng: random.Random,
    *,
    session_size: int,
    paper_fn: PaperFn = None,
) -> list[Attempt]:
    """模拟学生一次作答会话：组一张小卷并逐题作答，更新熟练度后返回记录。

    paper_fn 为 None 时用默认 assemble 策略；否则用 paper_fn(questions, state, session_size, rng) 组卷，
    便于 A/B 实验切换 AI 自适应策略。
    """
    if paper_fn is None:
        kps = list(dict.fromkeys(q.knowledge_point for q in questions))
        if not kps:
            return []
        sample_kps = rng.sample(kps, k=min(len(kps), rng.randint(1, 3)))
        # 会话题量不超过所选知识点在当前题库下的可用题目数，避免组卷不满足约束
        available = sum(1 for q in questions if q.knowledge_point in sample_kps)
        if available == 0:
            return []
        session_size = min(session_size, available)
        paper = assemble(
            questions, count=session_size, knowledge_points=sample_kps, seed=rng.randrange(1 << 30)
        )
    else:
        paper = paper_fn(questions, state, session_size, rng)
        if not paper.questions:
            return []
        session_size = len(paper.questions)

    attempts: list[Attempt] = []
    for i, q in enumerate(paper.questions, start=1):
        prof = state.proficiencies.get(q.knowledge_point, 0.5)
        prob = answer_probability(prof, q.difficulty)
        correct = rng.random() < prob
        given_answer = q.answer if correct else _wrong_option(q, rng)
        # 学习/遗忘：答对小幅进步，答错小幅退步
        if correct:
            state.proficiencies[q.knowledge_point] = _clamp(prof + 0.03)
        else:
            state.proficiencies[q.knowledge_point] = _clamp(prof - 0.015)

        timestamp = (session_time + timedelta(minutes=i)).isoformat()
        attempts.append(
            Attempt(
                student_id=state.student_id,
                question_id=q.id,
                given_answer=given_answer,
                correct=correct,
                timestamp=timestamp,
            )
        )
    return attempts


def _weekday_factor(day: date) -> float:
    """工作日作答更密集（周六略降，周日更少）。"""
    weekday = day.weekday()  # Mon=0 ... Sun=6
    if weekday < 5:
        return 1.0
    if weekday == 5:
        return 0.7
    return 0.4


def simulate_day(
    questions: list[Question],
    cohort: dict[str, StudentState],
    day: date,
    rng: random.Random,
    *,
    session_size_range: tuple[int, int] = (3, 6),
    paper_fn: PaperFn = None,
) -> list[Attempt]:
    """模拟单日所有活跃学生的作答，返回当天 attempts（供实验按天推进用）。"""
    factor = _weekday_factor(day)
    attempts: list[Attempt] = []
    for state in cohort.values():
        daily_prob = (state.sessions_per_week / 7.0) * factor
        if rng.random() >= daily_prob:
            continue
        hour = rng.randint(8, 21)
        minute = rng.randint(0, 59)
        session_time = datetime(
            day.year, day.month, day.day, hour, minute, tzinfo=LOCAL_TZ
        )
        size = rng.randint(*session_size_range)
        attempts.extend(
            simulate_session(questions, state, session_time, rng, session_size=size, paper_fn=paper_fn)
        )
    return attempts


def simulate_days(
    questions: list[Question],
    cohort: dict[str, StudentState],
    start_date: date,
    days: int,
    rng: random.Random,
    *,
    session_size_range: tuple[int, int] = (3, 6),
    paper_fn: PaperFn = None,
) -> SimulationResult:
    """从 start_date 起模拟 days 天，返回全部作答记录与分日统计。

    学生每天是否活跃由其每周会话数、工作日因子共同决定；活跃则生成一个会话。
    paper_fn 可插拔组卷策略（None 用默认 assemble）。
    """
    attempts: list[Attempt] = []
    daily_counts: list[tuple[str, int]] = []

    for offset in range(days):
        day = start_date + timedelta(days=offset)
        day_attempts = simulate_day(
            questions, cohort, day, rng,
            session_size_range=session_size_range, paper_fn=paper_fn,
        )
        attempts.extend(day_attempts)
        daily_counts.append((day.isoformat(), len(day_attempts)))

    return SimulationResult(attempts=attempts, daily_counts=daily_counts)


def summarize_attempts(
    attempts: list[Attempt], questions: list[Question]
) -> dict[str, Any]:
    """对作答记录做概览统计，供 status 命令展示累积情况（纯函数）。"""
    by_student: Counter[str] = Counter(a.student_id for a in attempts)
    by_day: Counter[str] = Counter(a.timestamp[:10] for a in attempts)
    by_kp: Counter[str] = Counter(
        _kp_of(questions, a.question_id) for a in attempts
    )
    correct = sum(1 for a in attempts if a.correct)
    total = len(attempts)
    return {
        "total_attempts": total,
        "distinct_students": len(by_student),
        "students": sorted(by_student.items()),
        "per_day": sorted(by_day.items()),
        "per_knowledge_point": sorted(by_kp.items()),
        "correct_count": correct,
        "accuracy": (correct / total) if total else 0.0,
        "date_span": (min(by_day), max(by_day)) if by_day else None,
    }


def _kp_of(questions: list[Question], question_id: str) -> str:
    for q in questions:
        if q.id == question_id:
            return q.knowledge_point
    return "(未知)"
