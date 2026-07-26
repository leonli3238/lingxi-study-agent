"""Web API 与简单界面（M5，标准库 http.server，无重型框架）。

分层：
- route() 负责路由分发与业务编排，返回 (status, payload)，可脱离 HTTP 直接单测
- _Handler 只做 HTTP 收发（读 body、写 JSON/HTML 响应）
- 存储用 SQLite（src.db）；服务启动时若库为空则从 JSON 导入初始化
"""
from __future__ import annotations

import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from src import db
from src.analytics import build_report
from src.assemble import (
    InsufficientQuestionsError,
    assemble,
    assemble_personalized,
    assemble_retry,
)
from src.models import Attempt

INDEX_HTML = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<title>灵犀学伴</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 720px; margin: 2rem auto; padding: 0 1rem; }
  h1 { font-size: 1.4rem; }
  fieldset { margin-bottom: 1rem; border: 1px solid #ccc; border-radius: 6px; }
  label { display: inline-block; margin: 0.2rem 0.6rem 0.2rem 0; }
  input { width: 6rem; }
  input[type=text] { width: 10rem; }
  button { margin-top: 0.4rem; }
  pre { background: #f6f6f6; padding: 1rem; border-radius: 6px; white-space: pre-wrap; }
</style>
</head>
<body>
<h1>灵犀学伴 — 智能组题与学情分析</h1>

<fieldset>
  <legend>组卷</legend>
  <label>题量 <input id="as-count" type="number" value="5" min="1"></label>
  <label>种子 <input id="as-seed" type="number" placeholder="可空"></label>
  <button onclick="assemblePaper()">组卷</button>
</fieldset>

<fieldset>
  <legend>提交作答</legend>
  <label>学生 <input id="at-student" type="text" value="s-001"></label>
  <label>题目 ID <input id="at-qid" type="text" placeholder="q-001"></label>
  <label>答案 <input id="at-answer" type="text" placeholder="A" maxlength="1"></label>
  <button onclick="submitAttempt()">提交</button>
</fieldset>

<fieldset>
  <legend>学情 / 练习</legend>
  <label>学生 <input id="rp-student" type="text" value="s-001"></label>
  <button onclick="getReport()">学情报告</button>
  <button onclick="getRetry()">错题重练</button>
  <label>题量 <input id="ps-count" type="number" value="5" min="1"></label>
  <button onclick="getPersonalized()">个性化组题</button>
</fieldset>

<pre id="output">结果将显示在这里</pre>

<script>
const out = document.getElementById('output');
function show(data) { out.textContent = JSON.stringify(data, null, 2); }
async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  });
  show(await res.json());
}
function assemblePaper() {
  const seed = document.getElementById('as-seed').value;
  api('POST', '/api/assemble', {
    count: Number(document.getElementById('as-count').value),
    seed: seed === '' ? null : Number(seed),
  });
}
function submitAttempt() {
  api('POST', '/api/attempts', {
    student_id: document.getElementById('at-student').value,
    question_id: document.getElementById('at-qid').value,
    given_answer: document.getElementById('at-answer').value.toUpperCase(),
  });
}
function getReport() {
  api('GET', '/api/report/' + encodeURIComponent(document.getElementById('rp-student').value));
}
function getRetry() {
  api('POST', '/api/retry', { student_id: document.getElementById('rp-student').value });
}
function getPersonalized() {
  api('POST', '/api/personalized', {
    student_id: document.getElementById('rp-student').value,
    count: Number(document.getElementById('ps-count').value),
  });
}
</script>
</body>
</html>
"""


def _error(status: int, message: str) -> tuple[int, dict[str, Any]]:
    return status, {"error": message}


def route(
    conn: sqlite3.Connection, method: str, path: str, body: dict[str, Any] | None
) -> tuple[int, dict[str, Any]]:
    """路由分发：返回 (HTTP 状态码, JSON 可序列化 payload)。

    业务逻辑全部复用纯函数层（assemble/analytics），本函数只做编排与参数校验。
    """
    body = body or {}

    if method == "GET" and path == "/api/questions":
        return 200, {"questions": [q.to_dict() for q in db.fetch_questions(conn)]}

    if method == "POST" and path == "/api/assemble":
        count = body.get("count")
        if not isinstance(count, int) or count < 1:
            return _error(400, "count 必须为 ≥1 的整数")
        try:
            paper = assemble(
                db.fetch_questions(conn),
                count=count,
                knowledge_points=body.get("knowledge_points"),
                difficulties=body.get("difficulties"),
                seed=body.get("seed"),
            )
        except (InsufficientQuestionsError, ValueError) as exc:
            return _error(422, str(exc))
        return 200, paper.to_dict()

    if method == "POST" and path == "/api/attempts":
        student_id = body.get("student_id")
        question_id = body.get("question_id")
        given_answer = body.get("given_answer")
        timestamp = body.get("timestamp", "")
        if not all(isinstance(v, str) and v for v in (student_id, question_id, given_answer)):
            return _error(400, "student_id / question_id / given_answer 均必填")
        question = next(
            (q for q in db.fetch_questions(conn) if q.id == question_id), None
        )
        if question is None:
            return _error(404, f"题目不存在：{question_id}")
        attempt = Attempt(
            student_id=student_id,
            question_id=question_id,
            given_answer=given_answer,
            correct=(given_answer == question.answer),
            timestamp=timestamp,
        )
        db.insert_attempt(conn, attempt)
        return 201, attempt.to_dict()

    if method == "GET" and path.startswith("/api/report/"):
        student_id = path.removeprefix("/api/report/")
        if not student_id:
            return _error(400, "缺少学生 ID")
        try:
            report = build_report(
                db.fetch_attempts(conn), db.fetch_questions(conn), student_id
            )
        except ValueError as exc:
            return _error(422, str(exc))
        return 200, report.to_dict()

    if method == "POST" and path == "/api/retry":
        student_id = body.get("student_id")
        if not isinstance(student_id, str) or not student_id:
            return _error(400, "student_id 必填")
        try:
            paper = assemble_retry(
                db.fetch_questions(conn),
                db.fetch_attempts(conn),
                student_id=student_id,
                count=body.get("count"),
                seed=body.get("seed"),
            )
        except (InsufficientQuestionsError, ValueError) as exc:
            return _error(422, str(exc))
        return 200, paper.to_dict()

    if method == "POST" and path == "/api/personalized":
        student_id = body.get("student_id")
        count = body.get("count")
        if not isinstance(student_id, str) or not student_id:
            return _error(400, "student_id 必填")
        if not isinstance(count, int) or count < 1:
            return _error(400, "count 必须为 ≥1 的整数")
        try:
            paper = assemble_personalized(
                db.fetch_questions(conn),
                db.fetch_attempts(conn),
                student_id=student_id,
                count=count,
                seed=body.get("seed"),
            )
        except InsufficientQuestionsError as exc:
            return _error(422, str(exc))
        except ValueError as exc:
            return _error(422, str(exc))
        return 200, paper.to_dict()

    return _error(404, f"未知路径：{method} {path}")


def make_server(
    host: str, port: int, db_path: str | Path
) -> ThreadingHTTPServer:
    """构建 HTTP 服务器。每个请求独立开 SQLite 连接（线程安全的简单做法）。"""

    class _Handler(BaseHTTPRequestHandler):
        def _respond_json(self, status: int, payload: dict[str, Any]) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _handle(self, method: str) -> None:
            if method == "GET" and self.path in ("/", "/index.html"):
                data = INDEX_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            body: dict[str, Any] | None = None
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                try:
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                except json.JSONDecodeError:
                    self._respond_json(400, {"error": "请求体不是合法 JSON"})
                    return

            conn = db.connect(db_path)
            try:
                status, payload = route(conn, method, self.path, body)
            finally:
                conn.close()
            self._respond_json(status, payload)

        def do_GET(self) -> None:  # noqa: N802（BaseHTTPRequestHandler 约定）
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[web] {self.address_string()} {format % args}")

    return ThreadingHTTPServer((host, port), _Handler)


def init_db_from_json(
    db_path: str | Path, questions_path: str | Path, attempts_path: str | Path
) -> None:
    """用 JSON 数据初始化/更新 SQLite（题目 upsert；答题记录仅空表时导入）。"""
    from src.repository import load_attempts, load_questions

    questions = load_questions(questions_path)
    attempts: list[Attempt] = []
    if Path(attempts_path).exists():
        attempts = load_attempts(attempts_path)
    conn = db.connect(db_path)
    try:
        db.import_json(conn, questions, attempts)
    finally:
        conn.close()


def serve(
    host: str,
    port: int,
    db_path: str | Path,
    questions_path: str | Path = "data/questions.json",
    attempts_path: str | Path = "data/attempts.json",
) -> None:
    """初始化数据库并启动 Web 服务（阻塞）。"""
    init_db_from_json(db_path, questions_path, attempts_path)
    server = make_server(host, port, db_path)
    print(f"灵犀学伴 Web 服务已启动：http://{host}:{port}/ （Ctrl+C 停止）")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
