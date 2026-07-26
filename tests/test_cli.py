"""cli.py 测试：参数解析、输出、错误处理（题库用 tmp_path 构造）。"""
from __future__ import annotations

import json

import pytest

from src.cli import main
from tests.conftest import make_question


@pytest.fixture
def data_file(tmp_path):
    items = [
        make_question("q-001", "一元二次方程-韦达定理", 2).to_dict(),
        make_question("q-002", "一元二次方程-韦达定理", 3).to_dict(),
        make_question("q-003", "二次函数-图像性质", 2).to_dict(),
    ]
    path = tmp_path / "questions.json"
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return path


def test_assemble_prints_paper(data_file, capsys):
    code = main(["assemble", "--count", "2", "--seed", "1", "--data", str(data_file)])
    assert code == 0
    out = capsys.readouterr().out
    assert "共 2 题" in out
    assert "—— 答案 ——" in out


def test_assemble_with_constraints(data_file, capsys):
    code = main(
        [
            "assemble",
            "--count", "2",
            "--knowledge-point", "一元二次方程-韦达定理",
            "--difficulty", "2",
            "--difficulty", "3",
            "--seed", "42",
            "--data", str(data_file),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "一元二次方程-韦达定理" in out
    assert "二次函数-图像性质" not in out


def test_assemble_writes_out_file(data_file, tmp_path, capsys):
    out_path = tmp_path / "paper.json"
    code = main(
        [
            "assemble",
            "--count", "1",
            "--seed", "1",
            "--data", str(data_file),
            "--out", str(out_path),
            "--title", "周测卷",
        ]
    )
    assert code == 0
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert data["title"] == "周测卷"
    assert len(data["questions"]) == 1


def test_assemble_insufficient_questions(data_file, capsys):
    code = main(["assemble", "--count", "999", "--data", str(data_file)])
    assert code == 1
    err = capsys.readouterr().err
    assert "错误" in err


def test_assemble_missing_data_file(tmp_path, capsys):
    code = main(["assemble", "--count", "1", "--data", str(tmp_path / "nope.json")])
    assert code == 1
    assert "不存在" in capsys.readouterr().err


@pytest.fixture
def attempts_file(tmp_path):
    items = [
        {"student_id": "s-001", "question_id": "q-001", "given_answer": "A", "correct": True, "timestamp": "2026-07-25T10:00:00"},
        {"student_id": "s-001", "question_id": "q-002", "given_answer": "B", "correct": False, "timestamp": "2026-07-25T10:01:00"},
        {"student_id": "s-001", "question_id": "q-003", "given_answer": "A", "correct": True, "timestamp": "2026-07-25T10:02:00"},
    ]
    path = tmp_path / "attempts.json"
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return path


def test_report_prints_stats(data_file, attempts_file, capsys):
    code = main(
        ["report", "--student", "s-001", "--data", str(data_file), "--attempts", str(attempts_file)]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "学情报告：s-001" in out
    assert "一元二次方程-韦达定理" in out
    assert "薄弱" in out


def test_report_writes_out_file(data_file, attempts_file, tmp_path, capsys):
    out_path = tmp_path / "report.json"
    code = main(
        [
            "report",
            "--student", "s-001",
            "--data", str(data_file),
            "--attempts", str(attempts_file),
            "--out", str(out_path),
        ]
    )
    assert code == 0
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert data["student_id"] == "s-001"
    assert len(data["points"]) == 2  # 两个知识点


def test_report_unknown_student_prints_empty(data_file, attempts_file, capsys):
    code = main(
        ["report", "--student", "s-999", "--data", str(data_file), "--attempts", str(attempts_file)]
    )
    assert code == 0
    assert "暂无答题记录" in capsys.readouterr().out


def test_report_missing_attempts_file(data_file, tmp_path, capsys):
    code = main(
        ["report", "--student", "s-001", "--data", str(data_file), "--attempts", str(tmp_path / "nope.json")]
    )
    assert code == 1
    assert "不存在" in capsys.readouterr().err


def test_retry_prints_wrong_questions(data_file, attempts_file, capsys):
    code = main(
        ["retry", "--student", "s-001", "--data", str(data_file), "--attempts", str(attempts_file)]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "共 1 题" in out  # attempts_file 中 s-001 仅 q-002 错
    assert "q-002" in out


def test_retry_no_wrong_questions(data_file, tmp_path, capsys):
    items = [
        {"student_id": "s-001", "question_id": "q-001", "given_answer": "A", "correct": True, "timestamp": "2026-07-25T10:00:00"},
    ]
    path = tmp_path / "attempts.json"
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    code = main(["retry", "--student", "s-001", "--data", str(data_file), "--attempts", str(path)])
    assert code == 0
    assert "没有错题" in capsys.readouterr().out


def test_personalized_prints_paper(data_file, attempts_file, capsys):
    code = main(
        [
            "personalized",
            "--student", "s-001",
            "--count", "2",
            "--seed", "1",
            "--data", str(data_file),
            "--attempts", str(attempts_file),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "共 2 题" in out
    # s-001 在韦达定理 2 题对 1（50% 薄弱），应优先出韦达定理
    assert "一元二次方程-韦达定理" in out


def test_personalized_no_attempts_for_student(data_file, attempts_file, capsys):
    code = main(
        [
            "personalized",
            "--student", "s-999",
            "--count", "2",
            "--data", str(data_file),
            "--attempts", str(attempts_file),
        ]
    )
    assert code == 1
    assert "无答题记录" in capsys.readouterr().err
