"""repository.py 测试：JSON 读写（使用 tmp_path，不碰真实 data/）。"""
from __future__ import annotations

import json

import pytest

from src.models import Attempt, LearningReport, Paper, PointStat
from src.repository import load_attempts, load_questions, save_paper, save_report
from tests.conftest import make_question


def test_load_questions(tmp_path):
    items = [make_question("q-001").to_dict(), make_question("q-002", "二次函数-图像性质", 3).to_dict()]
    path = tmp_path / "questions.json"
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    questions = load_questions(path)
    assert [q.id for q in questions] == ["q-001", "q-002"]
    assert questions[1].knowledge_point == "二次函数-图像性质"


def test_load_questions_not_a_list(tmp_path):
    path = tmp_path / "questions.json"
    path.write_text(json.dumps({"id": "q-001"}), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON 数组"):
        load_questions(path)


def test_load_questions_missing_field(tmp_path):
    path = tmp_path / "questions.json"
    path.write_text(json.dumps([{"id": "q-001"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="缺少字段"):
        load_questions(path)


def test_save_paper_utf8_roundtrip(tmp_path):
    paper = Paper(title="期中数学卷", questions=[make_question("q-001")])
    out = tmp_path / "paper.json"
    save_paper(paper, out)

    text = out.read_text(encoding="utf-8")
    assert "期中数学卷" in text  # ensure_ascii=False，中文原样写出
    data = json.loads(text)
    assert data["title"] == "期中数学卷"
    assert data["questions"][0]["id"] == "q-001"


def test_load_attempts(tmp_path):
    items = [
        {
            "student_id": "s-001",
            "question_id": "q-001",
            "given_answer": "A",
            "correct": True,
            "timestamp": "2026-07-25T10:00:00",
        }
    ]
    path = tmp_path / "attempts.json"
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    attempts = load_attempts(path)
    assert len(attempts) == 1
    assert isinstance(attempts[0], Attempt)
    assert attempts[0].correct is True


def test_load_attempts_not_a_list(tmp_path):
    path = tmp_path / "attempts.json"
    path.write_text(json.dumps({"student_id": "s-001"}), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON 数组"):
        load_attempts(path)


def test_load_attempts_missing_field(tmp_path):
    path = tmp_path / "attempts.json"
    path.write_text(json.dumps([{"student_id": "s-001"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="缺少字段"):
        load_attempts(path)


def test_save_report_utf8_roundtrip(tmp_path):
    report = LearningReport(
        student_id="s-001",
        points=[PointStat("韦达定理", total=2, correct=1, mastery=0.5, level="薄弱")],
        weak_points=["韦达定理"],
        suggestions=["建议针对「韦达定理」加强练习"],
    )
    out = tmp_path / "report.json"
    save_report(report, out)

    text = out.read_text(encoding="utf-8")
    assert "韦达定理" in text
    data = json.loads(text)
    assert data["student_id"] == "s-001"
    assert data["points"][0]["mastery"] == 0.5
