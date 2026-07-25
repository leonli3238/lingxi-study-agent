"""JSON 读写（IO 层，不含业务逻辑）。

所有读写显式 utf-8；写出使用 ensure_ascii=False，保证中文可读。
"""
from __future__ import annotations

import json
from pathlib import Path

from src.models import Paper, Question


def load_questions(path: str | Path) -> list[Question]:
    """从 JSON 文件读取题库。文件内容应为 Question 对象数组。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"题库文件 {path} 应为 JSON 数组，实际为 {type(raw).__name__}")
    return [Question.from_dict(item) for item in raw]


def save_paper(paper: Paper, path: str | Path) -> None:
    """将试卷写为 JSON 文件。"""
    text = json.dumps(paper.to_dict(), ensure_ascii=False, indent=2)
    Path(path).write_text(text + "\n", encoding="utf-8")
