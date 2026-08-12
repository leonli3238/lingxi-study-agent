"""SQLite 持久化（IO 层，M5）。

- 标准库 sqlite3，无 ORM（AGENT.md 第 4 节）
- 与 JSON 存储并存：CLI 继续用 JSON；Web 服务用 SQLite，可从 JSON 导入初始化
- Web 长期运行加固：WAL、busy timeout、写入串行化/重试、按学生查询、在线备份
- options 列以 JSON 字符串存储（ensure_ascii=False）
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TypeVar

from src.models import Attempt, Question

BUSY_TIMEOUT_MS = 10_000
WRITE_RETRIES = 3
WRITE_RETRY_BASE_SECONDS = 0.05

_SCHEMA = """
CREATE TABLE IF NOT EXISTS questions (
    id              TEXT PRIMARY KEY,
    subject         TEXT NOT NULL,
    stem            TEXT NOT NULL,
    options         TEXT NOT NULL,  -- JSON 数组字符串
    answer          TEXT NOT NULL,
    knowledge_point TEXT NOT NULL,
    difficulty      INTEGER NOT NULL CHECK (difficulty BETWEEN 1 AND 5)
);
CREATE TABLE IF NOT EXISTS attempts (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id   TEXT NOT NULL,
    question_id  TEXT NOT NULL,
    given_answer TEXT NOT NULL,
    correct      INTEGER NOT NULL CHECK (correct IN (0, 1)),
    timestamp    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_student_seq
    ON attempts(student_id, seq);
CREATE INDEX IF NOT EXISTS idx_attempts_student_question_seq
    ON attempts(student_id, question_id, seq DESC);
"""

_T = TypeVar("_T")
# 当前 Web 服务是单进程多线程；串行化短写事务可避免同一进程内大量写竞争。
_WRITE_LOCK = threading.Lock()


def _configure_connection(conn: sqlite3.Connection) -> None:
    """配置每个连接都需要的 PRAGMA。"""
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")


def connect(path: str | Path, *, initialize_schema: bool = True) -> sqlite3.Connection:
    """打开数据库连接。

    ``initialize_schema`` 默认保持原有测试/CLI 行为；Web 服务启动后每个请求会传 False，
    避免每次请求重复执行 DDL。
    """
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000)
    _configure_connection(conn)
    if initialize_schema:
        conn.executescript(_SCHEMA)
    return conn


def initialize(path: str | Path) -> None:
    """初始化数据库结构并持久启用 WAL；应在服务启动时调用一次。"""
    conn = connect(path, initialize_schema=False)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(_SCHEMA)
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    finally:
        conn.close()


def _is_locked_error(exc: sqlite3.OperationalError) -> bool:
    text = str(exc).lower()
    return "locked" in text or "busy" in text


def _write_with_retry(conn: sqlite3.Connection, operation: Callable[[], _T]) -> _T:
    """在进程内串行化写事务，并对外部锁竞争做有限退避重试。"""
    with _WRITE_LOCK:
        for attempt_no in range(WRITE_RETRIES + 1):
            try:
                result = operation()
                conn.commit()
                return result
            except sqlite3.OperationalError as exc:
                conn.rollback()
                if not _is_locked_error(exc) or attempt_no >= WRITE_RETRIES:
                    raise
                time.sleep(WRITE_RETRY_BASE_SECONDS * (2**attempt_no))
            except Exception:
                conn.rollback()
                raise
    raise RuntimeError("数据库写入重试流程异常结束")  # pragma: no cover


def upsert_questions(conn: sqlite3.Connection, questions: list[Question]) -> None:
    """写入题目（同 id 更新，不使用会先删除旧行的 REPLACE）。"""
    rows = [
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
    ]

    def operation() -> None:
        conn.executemany(
            """
            INSERT INTO questions
                (id, subject, stem, options, answer, knowledge_point, difficulty)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                subject = excluded.subject,
                stem = excluded.stem,
                options = excluded.options,
                answer = excluded.answer,
                knowledge_point = excluded.knowledge_point,
                difficulty = excluded.difficulty
            """,
            rows,
        )

    _write_with_retry(conn, operation)


def _question_from_row(row: sqlite3.Row) -> Question:
    return Question(
        id=row["id"],
        subject=row["subject"],
        stem=row["stem"],
        options=json.loads(row["options"]),
        answer=row["answer"],
        knowledge_point=row["knowledge_point"],
        difficulty=row["difficulty"],
    )


def fetch_questions(conn: sqlite3.Connection) -> list[Question]:
    """读取全部题目（按 id 排序）。"""
    rows = conn.execute("SELECT * FROM questions ORDER BY id").fetchall()
    return [_question_from_row(row) for row in rows]


def fetch_question(conn: sqlite3.Connection, question_id: str) -> Question | None:
    """按主键读取单道题，避免提交作答时扫描整个题库。"""
    row = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
    return _question_from_row(row) if row is not None else None


def insert_attempt(conn: sqlite3.Connection, attempt: Attempt) -> None:
    """追加一条答题记录；短事务写入会串行化并自动重试锁冲突。"""

    def operation() -> None:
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

    _write_with_retry(conn, operation)


def fetch_attempts(
    conn: sqlite3.Connection, student_id: str | None = None
) -> list[Attempt]:
    """读取答题记录；指定学生时只读取该学生数据，避免全表加载。"""
    if student_id is None:
        rows = conn.execute("SELECT * FROM attempts ORDER BY seq").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM attempts WHERE student_id = ? ORDER BY seq", (student_id,)
        ).fetchall()
    return [
        Attempt(
            student_id=row["student_id"],
            question_id=row["question_id"],
            given_answer=row["given_answer"],
            correct=bool(row["correct"]),
            timestamp=row["timestamp"],
        )
        for row in rows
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
            rows = [
                (
                    a.student_id,
                    a.question_id,
                    a.given_answer,
                    int(a.correct),
                    a.timestamp,
                )
                for a in attempts
            ]

            def operation() -> None:
                conn.executemany(
                    "INSERT INTO attempts "
                    "(student_id, question_id, given_answer, correct, timestamp) "
                    "VALUES (?, ?, ?, ?, ?)",
                    rows,
                )

            _write_with_retry(conn, operation)


def readiness(conn: sqlite3.Connection) -> dict[str, int | str]:
    """执行轻量数据库就绪检查，供 /readyz 和运维脚本使用。"""
    conn.execute("SELECT 1").fetchone()
    question_count = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    attempt_count = conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    return {
        "database": "ok",
        "questions": int(question_count),
        "attempts": int(attempt_count),
    }


def business_metrics(conn: sqlite3.Connection) -> dict[str, int]:
    """查询业务体量指标，供 /metrics 和 /api/sre 导出。"""
    questions = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    attempts = conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    students = conn.execute(
        "SELECT COUNT(DISTINCT student_id) FROM attempts"
    ).fetchone()[0]
    knowledge_points = conn.execute(
        "SELECT COUNT(DISTINCT knowledge_point) FROM questions"
    ).fetchone()[0]
    return {
        "questions": int(questions),
        "attempts": int(attempts),
        "students": int(students),
        "knowledge_points": int(knowledge_points),
    }


def backup_database(
    source_path: str | Path,
    backup_dir: str | Path,
    *,
    keep: int = 30,
    now: datetime | None = None,
) -> Path:
    """使用 SQLite Online Backup API 创建一致性备份并保留最近 ``keep`` 份。"""
    source = Path(source_path)
    if not source.is_file():
        raise FileNotFoundError(source)
    if keep < 1:
        raise ValueError(f"keep 必须 ≥ 1，实际为 {keep}")

    destination_dir = Path(backup_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    destination = destination_dir / f"{source.stem}-{stamp}.db"

    source_conn = sqlite3.connect(str(source), timeout=BUSY_TIMEOUT_MS / 1000)
    destination_conn = sqlite3.connect(str(destination))
    try:
        source_conn.backup(destination_conn)
        result = destination_conn.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise sqlite3.DatabaseError(f"备份完整性检查失败：{result}")
    finally:
        destination_conn.close()
        source_conn.close()

    backups = sorted(
        destination_dir.glob(f"{source.stem}-????????T??????Z.db"),
        key=lambda item: item.name,
        reverse=True,
    )
    for old in backups[keep:]:
        old.unlink()
    return destination
