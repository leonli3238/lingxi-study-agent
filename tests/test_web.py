"""web.py 测试（M5）：route() 层脱离 HTTP 直接测试。"""
from __future__ import annotations

import pytest

from src import db
from src.web import route
from tests.conftest import make_question
from tests.test_db import make_attempt


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "web.db")
    db.upsert_questions(
        c,
        [
            make_question("q-001", "韦达定理", 2),
            make_question("q-002", "韦达定理", 3),
            make_question("q-003", "求根公式", 2),
        ],
    )
    yield c
    c.close()


class TestQuestions:
    def test_list(self, conn):
        status, payload = route(conn, "GET", "/api/questions", None)
        assert status == 200
        assert len(payload["questions"]) == 3


class TestAssemble:
    def test_ok(self, conn):
        status, payload = route(conn, "POST", "/api/assemble", {"count": 2, "seed": 1})
        assert status == 200
        assert len(payload["questions"]) == 2

    def test_missing_count(self, conn):
        status, payload = route(conn, "POST", "/api/assemble", {})
        assert status == 400
        assert "count" in payload["error"]

    def test_insufficient(self, conn):
        status, payload = route(conn, "POST", "/api/assemble", {"count": 99})
        assert status == 422


class TestAttempts:
    def test_correct_judged_server_side(self, conn):
        body = {"student_id": "s-001", "question_id": "q-001", "given_answer": "A"}
        status, payload = route(conn, "POST", "/api/attempts", body)
        assert status == 201
        assert payload["correct"] is True  # conftest 题目答案为 A
        assert len(db.fetch_attempts(conn)) == 1

    def test_wrong_answer(self, conn):
        body = {"student_id": "s-001", "question_id": "q-001", "given_answer": "B"}
        _, payload = route(conn, "POST", "/api/attempts", body)
        assert payload["correct"] is False

    def test_unknown_question_404(self, conn):
        body = {"student_id": "s-001", "question_id": "q-404", "given_answer": "A"}
        status, payload = route(conn, "POST", "/api/attempts", body)
        assert status == 404

    def test_missing_fields_400(self, conn):
        status, _ = route(conn, "POST", "/api/attempts", {"student_id": "s-001"})
        assert status == 400


class TestReport:
    def test_report_after_attempts(self, conn):
        db.insert_attempt(conn, make_attempt("q-001", False))
        db.insert_attempt(conn, make_attempt("q-003", True))
        status, payload = route(conn, "GET", "/api/report/s-001", None)
        assert status == 200
        assert payload["student_id"] == "s-001"
        assert payload["weak_points"] == ["韦达定理"]

    def test_empty_student(self, conn):
        status, payload = route(conn, "GET", "/api/report/s-999", None)
        assert status == 200
        assert payload["points"] == []


class TestRetryAndPersonalized:
    def test_retry(self, conn):
        db.insert_attempt(conn, make_attempt("q-001", False))
        status, payload = route(conn, "POST", "/api/retry", {"student_id": "s-001"})
        assert status == 200
        assert [q["id"] for q in payload["questions"]] == ["q-001"]

    def test_personalized(self, conn):
        db.insert_attempt(conn, make_attempt("q-001", False))
        status, payload = route(
            conn, "POST", "/api/personalized", {"student_id": "s-001", "count": 2, "seed": 1}
        )
        assert status == 200
        assert len(payload["questions"]) == 2

    def test_personalized_no_attempts_422(self, conn):
        status, payload = route(
            conn, "POST", "/api/personalized", {"student_id": "s-999", "count": 2}
        )
        assert status == 422
        assert "无答题记录" in payload["error"]


def test_unknown_path_404(conn):
    status, payload = route(conn, "GET", "/api/nope", None)
    assert status == 404
