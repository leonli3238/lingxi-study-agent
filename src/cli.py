"""命令行入口（只做参数解析与打印，不含业务逻辑）。

用法示例：
    python -m src.cli assemble --count 5
    python -m src.cli assemble --count 5 --knowledge-point 一元二次方程-韦达定理 \
        --difficulty 2 --difficulty 3 --seed 42 --out paper.json
"""
from __future__ import annotations

import argparse
import sys

from src.assemble import InsufficientQuestionsError, assemble
from src.models import Paper
from src.repository import load_questions, save_paper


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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
