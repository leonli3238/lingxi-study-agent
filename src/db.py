"""SQLite 持久化（IO 层，M5）。

- 标准库 sqlite3，无 ORM（AGENT.md 第 4 节）
- 与 JSON 存储并存：CLI 继续用 JSON；Web 服务用 SQLite，可从 JSON 导入初始化
- options 列以 JSON 字符串存储（ensure_ascii=False）
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from src.models import Attempt, Question

_SCHEMA = """
CREATE TABLE IF NOT EXISTS questions (
    id              TEXT PRIMARY KEY,
    subject         TEXT NOT NULL,
    stem            TEXT NOT NULL,
    options         TEXT NOT NULL,  -- JSON 数组字符串
    answer          TEXT NOT NULL,
    knowledge_point TEXT NOT NULL,
    difficulty      INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id   TEXT NOT NULL,
    question_id  TEXT NOT NULL,
    given_answer TEXT NOT NULL,
    correct      INTEGER NOT NULL,
    timestamp    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_student ON attempts(student_id);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    """打开数据库连接并确保表结构存在。"""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def upsert_questions(conn: sqlite3.Connection, questions: list[Question]) -> None:
    """写入题目（同 id 覆盖）。"""
    conn.executemany(
        "INSERT OR REPLACE INTO questions VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (
                q.id,
                q.subject,
                q.stem,
                json.dumps(q.options, ensure_ascii=False),
                q.answer,
                q.knowledge_point,
                q.difficulty,
            )
            for q in questions
        ],
    )
    conn.commit()


def fetch_questions(conn: sqlite3.Connection) -> list[Question]:
    """读取全部题目（按 id 排序）。"""
    rows = conn.execute("SELECT * FROM questions ORDER BY id").fetchall()
    return [
        Question(
            id=r["id"],
            subject=r["subject"],
            stem=r["stem"],
            options=json.loads(r["options"]),
            answer=r["answer"],
            knowledge_point=r["knowledge_point"],
            difficulty=r["difficulty"],
        )
        for r in rows
    ]


def insert_attempt(conn: sqlite3.Connection, attempt: Attempt) -> None:
    """追加一条答题记录。"""
    conn.execute(
        "INSERT INTO attempts (student_id, question_id, given_answer, correct, timestamp)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            attempt.student_id,
            attempt.question_id,
            attempt.given_answer,
            int(attempt.correct),
            attempt.timestamp,
        ),
    )
    conn.commit()


def fetch_attempts(conn: sqlite3.Connection) -> list[Attempt]:
    """读取全部答题记录（按写入顺序，后写入的视为更近一次作答）。"""
    rows = conn.execute("SELECT * FROM attempts ORDER BY seq").fetchall()
    return [
        Attempt(
            student_id=r["student_id"],
            question_id=r["question_id"],
            given_answer=r["given_answer"],
            correct=bool(r["correct"]),
            timestamp=r["timestamp"],
        )
        for r in rows
    ]


def import_json(
    conn: sqlite3.Connection,
    questions: list[Question],
    attempts: list[Attempt] | None = None,
) -> None:
    """从 JSON 数据导入（题目 upsert；答题记录仅在表为空时导入，避免重复）。"""
    upsert_questions(conn, questions)
    if attempts:
        (count,) = conn.execute("SELECT COUNT(*) FROM attempts").fetchone()
        if count == 0:
            for a in attempts:
                insert_attempt(conn, a)
