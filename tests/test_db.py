"""db.py 测试（M5）：SQLite 读写与 JSON 导入。"""
from __future__ import annotations

import pytest

from src import db
from src.models import Attempt
from tests.conftest import make_question


def make_attempt(question_id: str = "q-001", correct: bool = True) -> Attempt:
    return Attempt(
        student_id="s-001",
        question_id=question_id,
        given_answer="A" if correct else "B",
        correct=correct,
        timestamp="2026-07-26T10:00:00",
    )


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.db")
    yield c
    c.close()


def test_questions_roundtrip(conn):
    qs = [make_question("q-001"), make_question("q-002", "求根公式", 3)]
    db.upsert_questions(conn, qs)
    loaded = db.fetch_questions(conn)
    assert [q.id for q in loaded] == ["q-001", "q-002"]
    assert loaded[0].options == ["A. 1", "B. 2", "C. 3", "D. 4"]
    assert loaded[1].knowledge_point == "求根公式"


def test_upsert_overwrites_same_id(conn):
    db.upsert_questions(conn, [make_question("q-001", difficulty=2)])
    db.upsert_questions(conn, [make_question("q-001", difficulty=5)])
    loaded = db.fetch_questions(conn)
    assert len(loaded) == 1
    assert loaded[0].difficulty == 5


def test_attempts_roundtrip_preserves_order(conn):
    db.insert_attempt(conn, make_attempt("q-001", False))
    db.insert_attempt(conn, make_attempt("q-001", True))  # 后写入 = 更近一次
    loaded = db.fetch_attempts(conn)
    assert [a.correct for a in loaded] == [False, True]
    assert loaded[0].student_id == "s-001"


def test_import_json_attempts_only_when_empty(conn):
    qs = [make_question("q-001")]
    db.import_json(conn, qs, [make_attempt()])
    assert len(db.fetch_attempts(conn)) == 1
    # 再次导入不重复
    db.import_json(conn, qs, [make_attempt()])
    assert len(db.fetch_attempts(conn)) == 1


def test_chinese_roundtrip(conn):
    q = make_question("q-001", "一元二次方程-韦达定理")
    db.upsert_questions(conn, [q])
    assert db.fetch_questions(conn)[0].knowledge_point == "一元二次方程-韦达定理"
