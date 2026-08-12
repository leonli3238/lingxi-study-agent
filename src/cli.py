"""命令行入口（只做参数解析与打印，不含业务逻辑）。

用法示例：
    python -m src.cli assemble --count 5
    python -m src.cli assemble --count 5 --knowledge-point 一元二次方程-韦达定理 \
        --difficulty 2 --difficulty 3 --seed 42 --out paper.json
    python -m src.cli report --student s-001
    python -m src.cli retry --student s-001
    python -m src.cli personalized --student s-001 --count 5
    python -m src.cli collect --days 14 --students 12 --seed 42   # 回填 2 周真实场景数据
    python -m src.cli status                                       # 查看数据累积状态
    python -m src.cli experiment --days 14 --students 12 --seed 42 # A/B 对比：普通组卷 vs AI 自适应
"""
from __future__ import annotations

import argparse
import random
import sys
from datetime import date, timedelta

from src import db
from src.analytics import build_report
from src.assemble import (
    InsufficientQuestionsError,
    assemble,
    assemble_personalized,
    assemble_retry,
)
from src.collector import make_cohort, simulate_days, summarize_attempts
from src.experiment import run_experiment
from src.llm import (
    DEFAULT_MODEL,
    LLMError,
    generate_questions,
    make_client,
    tag_knowledge_point,
)
from src.models import LearningReport, Paper
from src.repository import (
    load_attempts,
    load_questions,
    save_paper,
    save_questions,
    save_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli",
        description="智能组题与学情分析 Agent（CLI）",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_assemble = subparsers.add_parser("assemble", help="按约束从题库组卷")
    p_assemble.add_argument("--count", type=int, required=True, help="题量（≥1）")
    p_assemble.add_argument(
        "--knowledge-point",
        action="append",
        dest="knowledge_points",
        metavar="KP",
        help="限定知识点，可重复指定；每个指定知识点保证至少 1 题",
    )
    p_assemble.add_argument(
        "--difficulty",
        action="append",
        dest="difficulties",
        type=int,
        choices=range(1, 6),
        metavar="1..5",
        help="允许的难度，可重复指定；不指定则不限",
    )
    p_assemble.add_argument("--seed", type=int, default=None, help="随机种子（复现用）")
    p_assemble.add_argument("--data", default="data/questions.json", help="题库 JSON 路径")
    p_assemble.add_argument("--out", default=None, help="试卷 JSON 输出路径（可选）")
    p_assemble.add_argument("--title", default="自动组卷", help="试卷标题")

    p_report = subparsers.add_parser("report", help="生成某学生的学情分析报告")
    p_report.add_argument("--student", required=True, help="学生 ID（如 s-001）")
    p_report.add_argument("--data", default="data/questions.json", help="题库 JSON 路径")
    p_report.add_argument(
        "--attempts", default="data/attempts.json", help="答题记录 JSON 路径"
    )
    p_report.add_argument("--out", default=None, help="报告 JSON 输出路径（可选）")

    p_retry = subparsers.add_parser("retry", help="错题重练：抽取该学生做错的题组卷")
    p_retry.add_argument("--student", required=True, help="学生 ID（如 s-001）")
    p_retry.add_argument(
        "--count", type=int, default=None, help="题量（不指定则收录全部错题）"
    )
    p_retry.add_argument("--seed", type=int, default=None, help="随机种子（复现用）")
    p_retry.add_argument("--data", default="data/questions.json", help="题库 JSON 路径")
    p_retry.add_argument(
        "--attempts", default="data/attempts.json", help="答题记录 JSON 路径"
    )
    p_retry.add_argument("--out", default=None, help="试卷 JSON 输出路径（可选）")
    p_retry.add_argument("--title", default="错题重练", help="试卷标题")

    p_pers = subparsers.add_parser(
        "personalized", help="按薄弱点个性化组题（薄弱知识点优先）"
    )
    p_pers.add_argument("--student", required=True, help="学生 ID（如 s-001）")
    p_pers.add_argument("--count", type=int, required=True, help="题量（≥1）")
    p_pers.add_argument("--seed", type=int, default=None, help="随机种子（复现用）")
    p_pers.add_argument("--data", default="data/questions.json", help="题库 JSON 路径")
    p_pers.add_argument(
        "--attempts", default="data/attempts.json", help="答题记录 JSON 路径"
    )
    p_pers.add_argument("--out", default=None, help="试卷 JSON 输出路径（可选）")
    p_pers.add_argument("--title", default="个性化练习", help="试卷标题")

    p_gen = subparsers.add_parser(
        "generate", help="调用 LLM 生成选择题并追加到题库（需在 .env 配置 LLM_API_KEY）"
    )
    p_gen.add_argument("--knowledge-point", required=True, help="目标知识点")
    p_gen.add_argument(
        "--difficulty", type=int, required=True, choices=range(1, 6), metavar="1..5",
        help="难度（1 易 ~ 5 难）",
    )
    p_gen.add_argument("--count", type=int, default=1, help="生成题量，默认 1")
    p_gen.add_argument("--subject", default="math", help="学科，默认 math")
    p_gen.add_argument("--model", default=DEFAULT_MODEL, help=f"LLM 模型，默认 {DEFAULT_MODEL}")
    p_gen.add_argument("--data", default="data/questions.json", help="题库 JSON 路径")
    p_gen.add_argument(
        "--dry-run", action="store_true", help="只打印生成的题目，不写入题库"
    )

    p_tag = subparsers.add_parser(
        "tag", help="调用 LLM 为题干标注知识点（从题库现有知识点中选择）"
    )
    p_tag.add_argument("--stem", required=True, help="题干文字")
    p_tag.add_argument("--model", default=DEFAULT_MODEL, help=f"LLM 模型，默认 {DEFAULT_MODEL}")
    p_tag.add_argument("--data", default="data/questions.json", help="题库 JSON 路径")

    p_serve = subparsers.add_parser("serve", help="启动 Web API 与简单界面（SQLite 持久化）")
    p_serve.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000, help="端口，默认 8000")
    p_serve.add_argument("--db", default="data/lingxi.db", help="SQLite 数据库路径")
    p_serve.add_argument("--data", default="data/questions.json", help="题库 JSON 路径（首次导入）")
    p_serve.add_argument(
        "--attempts", default="data/attempts.json", help="答题记录 JSON 路径（仅空库导入）"
    )
    p_serve.add_argument("--log-dir", default="logs", help="轮转日志目录，默认 logs")
    p_serve.add_argument("--max-workers", type=int, default=32, help="最大并发请求数，默认 32")
    p_serve.add_argument(
        "--request-timeout", type=float, default=15.0, help="单连接超时秒数，默认 15"
    )
    p_serve.add_argument(
        "--max-body-bytes", type=int, default=65536, help="最大请求体字节数，默认 65536"
    )

    p_backup = subparsers.add_parser("backup", help="在线备份 SQLite 数据库并校验完整性")
    p_backup.add_argument("--db", default="data/lingxi.db", help="SQLite 数据库路径")
    p_backup.add_argument("--out-dir", default="backups", help="备份输出目录，默认 backups")
    p_backup.add_argument("--keep", type=int, default=30, help="保留最近备份数量，默认 30")

    p_collect = subparsers.add_parser(
        "collect", help="真实场景数据采集：模拟学生作答并写入 SQLite（用于 2 周真实运行验证）"
    )
    p_collect.add_argument("--db", default="data/lingxi.db", help="SQLite 数据库路径")
    p_collect.add_argument("--days", type=int, default=14, help="模拟天数（回填用），默认 14")
    p_collect.add_argument("--students", type=int, default=12, help="学生数量，默认 12")
    p_collect.add_argument("--seed", type=int, default=None, help="随机种子（复现用）")
    p_collect.add_argument("--data", default="data/questions.json", help="题库 JSON 路径（空库导入用）")
    p_collect.add_argument("--attempts", default="data/attempts.json", help="答题记录 JSON 路径（空库导入用）")

    p_status = subparsers.add_parser("status", help="查看 SQLite 中数据累积与运行状态")
    p_status.add_argument("--db", default="data/lingxi.db", help="SQLite 数据库路径")

    p_exp = subparsers.add_parser(
        "experiment",
        help="A/B 实验：普通组卷 vs AI 自适应学习路径，对比北极星指标（薄弱点消除率）",
    )
    p_exp.add_argument("--days", type=int, default=14, help="实验天数，默认 14")
    p_exp.add_argument("--students", type=int, default=12, help="学生数量，默认 12")
    p_exp.add_argument("--seed", type=int, default=42, help="随机种子（复现用），默认 42")
    p_exp.add_argument("--data", default="data/questions.json", help="题库 JSON 路径")
    p_exp.add_argument("--out", default=None, help="结果 JSON 输出路径（可选）")
    return parser


def format_paper(paper: Paper) -> str:
    """将试卷渲染为人类可读文本（题目 + 末尾答案表）。"""
    lines = [f"《{paper.title}》（共 {len(paper.questions)} 题）", ""]
    for i, q in enumerate(paper.questions, start=1):
        lines.append(f"{i}. [{q.knowledge_point} | 难度{q.difficulty}] {q.stem}")
        for opt in q.options:
            lines.append(f"   {opt}")
        lines.append("")
    lines.append("—— 答案 ——")
    for i, q in enumerate(paper.questions, start=1):
        lines.append(f"{i}. {q.answer}  ({q.id})")
    return "\n".join(lines)


def format_report(report: LearningReport) -> str:
    """将学情报告渲染为人类可读文本。"""
    lines = [f"学情报告：{report.student_id}", ""]
    if not report.points:
        lines.append("（该学生暂无答题记录）")
        return "\n".join(lines)
    lines.append(f"{'知识点':<20} 答题  正确  掌握度  分级")
    for p in report.points:
        lines.append(
            f"{p.knowledge_point:<20} {p.total:>4}  {p.correct:>4}  {p.mastery:>5.0%}  {p.level}"
        )
    lines.append("")
    if report.weak_points:
        lines.append("薄弱点：" + "、".join(report.weak_points))
        for s in report.suggestions:
            lines.append(f"- {s}")
    else:
        lines.append("无薄弱知识点，继续保持！")
    return "\n".join(lines)


def format_status(summary: dict) -> str:
    """将数据累积概览渲染为人类可读文本。"""
    lines = ["数据累积状态", ""]
    lines.append(f"总作答数：{summary['total_attempts']}")
    lines.append(f"学生数：{summary['distinct_students']}")
    if summary["total_attempts"]:
        lines.append(f"正确率：{summary['accuracy']:.1%}（{summary['correct_count']}/{summary['total_attempts']}）")
        span = summary["date_span"]
        lines.append(f"覆盖时间跨度：{span[0]} ~ {span[1]}")
    lines.append("")
    lines.append("按日作答量：")
    for day, count in summary["per_day"]:
        lines.append(f"  {day}  {count}")
    lines.append("")
    lines.append("按学生：")
    for sid, count in summary["students"]:
        lines.append(f"  {sid}  {count}")
    lines.append("")
    lines.append("按知识点：")
    for kp, count in summary["per_knowledge_point"]:
        lines.append(f"  {kp}  {count}")
    return "\n".join(lines)


def format_experiment(result) -> str:
    """将 A/B 实验结果渲染为人类可读文本。"""
    from src.experiment import ABResult

    cmp = result.comparison
    c = cmp["control"]
    t = cmp["treatment"]

    def pct(v: float) -> str:
        return f"{v:+.1%}" if v != 0 else "0.0%"

    lines = [
        "A/B 实验：普通组卷 vs AI 自适应学习路径",
        "",
        f"实验天数：{result.days} 天（前半段基线，后半段干预）",
        f"对照组（普通组卷）：{len(result.control_ids)} 人，{len(result.control_attempts)} 条作答",
        f"实验组（AI 自适应）：{len(result.treatment_ids)} 人，{len(result.treatment_attempts)} 条作答",
        "",
        "北极星指标：薄弱点消除率（基线→干预后）",
        f"  对照组：{pct(c['north_star'])}（{c['before']['weak_points_total']} → {c['after']['weak_points_total']}）",
        f"  实验组：{pct(t['north_star'])}（{t['before']['weak_points_total']} → {t['after']['weak_points_total']}）",
        f"  提升差值：{pct(cmp['north_star_lift'])}",
        "",
        "辅助指标：平均掌握度提升",
        f"  对照组：{c['mastery_lift']:+.4f}（{c['before']['avg_mastery']:.4f} → {c['after']['avg_mastery']:.4f}）",
        f"  实验组：{t['mastery_lift']:+.4f}（{t['before']['avg_mastery']:.4f} → {t['after']['avg_mastery']:.4f}）",
        f"  提升差值：{cmp['mastery_lift_delta']:+.4f}",
        "",
        "辅助指标：正确率提升",
        f"  对照组：{pct(c['accuracy_lift'])}（{c['before']['accuracy']:.1%} → {c['after']['accuracy']:.1%}）",
        f"  实验组：{pct(t['accuracy_lift'])}（{t['before']['accuracy']:.1%} → {t['after']['accuracy']:.1%}）",
        f"  提升差值：{cmp['accuracy_lift_delta']:+.4f}",
    ]

    verdict = (
        "AI 自适应学习路径在北极星指标上优于普通组卷"
        if cmp["north_star_lift"] > 0
        else "北极星指标未优于对照组，需调优策略"
    )
    lines += ["", f"结论：{verdict}"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    # Windows 下 stdout/stderr 输出到管道时默认 gbk，统一为 utf-8（与项目 JSON 约定一致）
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    args = build_parser().parse_args(argv)

    if args.command == "assemble":
        try:
            questions = load_questions(args.data)
            paper = assemble(
                questions,
                count=args.count,
                knowledge_points=args.knowledge_points,
                difficulties=args.difficulties,
                seed=args.seed,
                title=args.title,
            )
        except FileNotFoundError:
            print(f"错误：题库文件不存在：{args.data}", file=sys.stderr)
            return 1
        except (InsufficientQuestionsError, ValueError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 1

        print(format_paper(paper))
        if args.out:
            save_paper(paper, args.out)
            print(f"\n试卷已保存至 {args.out}")

    elif args.command == "report":
        try:
            questions = load_questions(args.data)
            attempts = load_attempts(args.attempts)
            report = build_report(attempts, questions, student_id=args.student)
        except FileNotFoundError as exc:
            print(f"错误：文件不存在：{exc.filename}", file=sys.stderr)
            return 1
        except ValueError as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 1

        print(format_report(report))
        if args.out:
            save_report(report, args.out)
            print(f"\n报告已保存至 {args.out}")

    elif args.command in ("retry", "personalized"):
        try:
            questions = load_questions(args.data)
            attempts = load_attempts(args.attempts)
            if args.command == "retry":
                paper = assemble_retry(
                    questions,
                    attempts,
                    student_id=args.student,
                    count=args.count,
                    seed=args.seed,
                    title=args.title,
                )
            else:
                paper = assemble_personalized(
                    questions,
                    attempts,
                    student_id=args.student,
                    count=args.count,
                    seed=args.seed,
                    title=args.title,
                )
        except FileNotFoundError as exc:
            print(f"错误：文件不存在：{exc.filename}", file=sys.stderr)
            return 1
        except (InsufficientQuestionsError, ValueError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 1

        if args.command == "retry" and not paper.questions:
            print(f"学生 {args.student} 当前没有错题，无需重练。")
            return 0
        print(format_paper(paper))
        if args.out:
            save_paper(paper, args.out)
            print(f"\n试卷已保存至 {args.out}")

    elif args.command == "generate":
        try:
            questions = load_questions(args.data)
            client = make_client()
            new_questions = generate_questions(
                client,
                existing=questions,
                subject=args.subject,
                knowledge_point=args.knowledge_point,
                difficulty=args.difficulty,
                count=args.count,
                model=args.model,
            )
        except FileNotFoundError as exc:
            print(f"错误：文件不存在：{exc.filename}", file=sys.stderr)
            return 1
        except (LLMError, ValueError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 1

        print(format_paper(Paper(title="LLM 生成题目", questions=new_questions)))
        if args.dry_run:
            print("\n（--dry-run：未写入题库）")
        else:
            save_questions(questions + new_questions, args.data)
            print(f"\n已追加 {len(new_questions)} 道题至 {args.data}")

    elif args.command == "tag":
        try:
            questions = load_questions(args.data)
            kps = list(dict.fromkeys(q.knowledge_point for q in questions))
            client = make_client()
            kp = tag_knowledge_point(client, args.stem, kps, model=args.model)
        except FileNotFoundError as exc:
            print(f"错误：文件不存在：{exc.filename}", file=sys.stderr)
            return 1
        except (LLMError, ValueError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 1

        print(kp)

    elif args.command == "backup":
        try:
            backup_path = db.backup_database(args.db, args.out_dir, keep=args.keep)
        except FileNotFoundError as exc:
            print(f"错误：数据库不存在：{exc.filename}", file=sys.stderr)
            return 1
        except (ValueError, OSError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 1
        print(f"备份已创建并通过完整性检查：{backup_path}")

    elif args.command == "collect":
        try:
            conn = db.connect(args.db)  # 确保表结构存在
            questions = db.fetch_questions(conn)
            if not questions:
                # 空库时从 JSON 初始化，行为与 serve 一致
                questions = load_questions(args.data)
                attempts = load_attempts(args.attempts)
                db.import_json(conn, questions, attempts)
            if not questions:
                raise ValueError("题库为空，无法采集真实场景数据")

            kps = list(dict.fromkeys(q.knowledge_point for q in questions))
            rng = random.Random(args.seed)
            today = date.today()
            start_date = today - timedelta(days=args.days - 1)
            student_ids = [f"s-{i:03d}" for i in range(1, args.students + 1)]
            cohort = make_cohort(student_ids, kps, rng)
            result = simulate_days(questions, cohort, start_date, args.days, rng)
            for attempt in result.attempts:
                db.insert_attempt(conn, attempt)
            conn.close()
        except FileNotFoundError as exc:
            print(f"错误：文件不存在：{exc.filename}", file=sys.stderr)
            return 1
        except (ValueError, OSError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 1

        total = len(result.attempts)
        print(f"已采集 {args.days} 天、{args.students} 名学生的作答记录，共 {total} 条。")
        for day, count in result.daily_counts:
            bar = "#" * min(count, 40)
            print(f"  {day}  {count:>3}  {bar}")
        print("用 `python -m src.cli status` 查看累积概览。")

    elif args.command == "status":
        try:
            conn = db.connect(args.db)
            questions = db.fetch_questions(conn)
            attempts = db.fetch_attempts(conn)
            conn.close()
        except FileNotFoundError as exc:
            print(f"错误：数据库不存在：{exc.filename}", file=sys.stderr)
            return 1
        except (ValueError, OSError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 1
        print(format_status(summarize_attempts(attempts, questions)))

    elif args.command == "experiment":
        try:
            questions = load_questions(args.data)
            if not questions:
                raise ValueError("题库为空，无法实验")
            rng = random.Random(args.seed)
            today = date.today()
            start_date = today - timedelta(days=args.days - 1)
            student_ids = [f"s-{i:03d}" for i in range(1, args.students + 1)]
            result = run_experiment(questions, student_ids, start_date, args.days, rng)
        except FileNotFoundError as exc:
            print(f"错误：文件不存在：{exc.filename}", file=sys.stderr)
            return 1
        except (ValueError, OSError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 1

        print(format_experiment(result))
        if args.out:
            import json
            from pathlib import Path

            Path(args.out).write_text(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(f"\nA/B 实验结果已保存至 {args.out}")

    elif args.command == "serve":
        from src.web import serve

        try:
            serve(
                host=args.host,
                port=args.port,
                db_path=args.db,
                questions_path=args.data,
                attempts_path=args.attempts,
                log_dir=args.log_dir,
                max_workers=args.max_workers,
                request_timeout=args.request_timeout,
                max_body_bytes=args.max_body_bytes,
            )
        except FileNotFoundError as exc:
            print(f"错误：文件不存在：{exc.filename}", file=sys.stderr)
            return 1
        except (OSError, ValueError) as exc:
            print(f"错误：启动服务失败：{exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

