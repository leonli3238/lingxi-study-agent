"""Web API 与简单界面（M5，标准库 http.server，无重型框架）。

分层：
- route() 负责路由分发与业务编排，返回 (status, payload)，可脱离 HTTP 直接单测
- _Handler 只做 HTTP 收发（读 body、写 JSON/HTML 响应）
- 存储用 SQLite（src.db）；服务启动时若库为空则从 JSON 导入初始化
"""
from __future__ import annotations

import json
import logging
import signal
import socket
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from src import db
from src.analytics import build_report
from src.adaptive import recommend_path
from src.assemble import (
    InsufficientQuestionsError,
    assemble,
    assemble_personalized,
    assemble_retry,
)
from src.models import Attempt
from src.sre import Metrics

INDEX_HTML = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>灵犀学伴</title>
<style>
  :root {
    color-scheme: light;
    --page: #f6f7f9; --surface: #ffffff; --surface-2: #fbfbfd;
    --border: rgba(15,23,42,0.08); --hairline: #eceef2;
    --ink: #0f172a; --ink-2: #475569; --muted: #94a3b8;
    --accent: #4f46e5; --accent-2: #6366f1; --accent-ink: #ffffff;
    --good: #10b981; --good-bg: rgba(16,185,129,0.10); --warn: #f59e0b; --crit: #ef4444; --crit-bg: rgba(239,68,68,0.10);
    --shadow: 0 1px 3px rgba(15,23,42,0.06), 0 1px 2px rgba(15,23,42,0.04);
    --shadow-lg: 0 10px 30px rgba(15,23,42,0.08), 0 4px 12px rgba(15,23,42,0.05);
    --radius: 14px;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      color-scheme: dark;
      --page: #0b1120; --surface: #131c31; --surface-2: #182238;
      --border: rgba(255,255,255,0.08); --hairline: #243049;
      --ink: #f1f5f9; --ink-2: #cbd5e1; --muted: #64748b;
      --accent: #818cf8; --accent-2: #6366f1;
      --good-bg: rgba(16,185,129,0.16); --crit-bg: rgba(239,68,68,0.16);
      --shadow: 0 1px 3px rgba(0,0,0,0.3); --shadow-lg: 0 10px 30px rgba(0,0,0,0.35);
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--page); color: var(--ink);
    font-family: system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    font-size: 15px; line-height: 1.65; -webkit-font-smoothing: antialiased;
  }
  .wrap { max-width: 820px; margin: 0 auto; padding: 1.5rem 1rem 4rem; }

  /* Header */
  header { margin-bottom: 1.5rem; }
  header h1 {
    font-size: 1.5rem; margin: 0; font-weight: 700; letter-spacing: -0.02em;
    background: linear-gradient(135deg, var(--accent), var(--accent-2));
    -webkit-background-clip: text; background-clip: text; color: transparent;
  }
  header p { color: var(--ink-2); margin: 0.3rem 0 0; font-size: 0.9rem; }
  .stats-bar { display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 0.9rem; }
  .stat-pill {
    display: inline-flex; align-items: center; gap: 0.35rem;
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 99px; padding: 0.3rem 0.75rem;
    font-size: 0.8rem; color: var(--ink-2); box-shadow: var(--shadow);
  }
  .stat-pill b { color: var(--ink); font-variant-numeric: tabular-nums; }
  .stat-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--good); }
  .stat-dot.live { animation: pulse 2s ease-in-out infinite; }
  @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.4} }

  /* Cards */
  .card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 1.1rem 1.2rem; margin-bottom: 1rem;
    box-shadow: var(--shadow);
  }

  /* Toolbar */
  .toolbar { display: flex; flex-wrap: wrap; gap: 0.7rem 0.6rem; align-items: end; }
  .field { display: flex; flex-direction: column; gap: 0.2rem; }
  .field span { font-size: 0.74rem; color: var(--muted); font-weight: 500; }
  input {
    background: var(--surface-2); color: var(--ink);
    border: 1px solid var(--border); border-radius: 9px;
    padding: 0.5rem 0.7rem; font: inherit; width: 8rem; transition: border-color 0.15s, box-shadow 0.15s;
  }
  input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px rgba(79,70,229,0.12); }
  .btn-group { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; }
  button {
    font: inherit; border-radius: 9px; padding: 0.5rem 1rem;
    border: 1px solid var(--border); background: var(--surface); color: var(--ink);
    cursor: pointer; transition: all 0.15s; font-weight: 500;
  }
  button:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); transform: translateY(-1px); }
  button:active:not(:disabled) { transform: translateY(0); }
  button.primary { background: linear-gradient(135deg, var(--accent), var(--accent-2)); border-color: transparent; color: var(--accent-ink); box-shadow: 0 2px 8px rgba(79,70,229,0.25); }
  button.primary:hover:not(:disabled) { filter: brightness(1.08); color: var(--accent-ink); transform: translateY(-1px); }
  button:disabled { opacity: 0.5; cursor: default; }
  .divider { width: 1px; height: 1.6rem; background: var(--hairline); margin: 0 0.2rem; }

  /* Progress */
  .paper-head { display: flex; align-items: center; justify-content: space-between; gap: 1rem; margin-bottom: 0.5rem; }
  .progress-track { flex: 1; height: 6px; background: var(--hairline); border-radius: 99px; overflow: hidden; min-width: 80px; }
  .progress-fill { height: 100%; background: linear-gradient(90deg, var(--accent), var(--good)); border-radius: 99px; transition: width 0.4s ease; }

  /* Question cards */
  .q-card { border-top: 1px solid var(--hairline); padding: 1rem 0 0.3rem; margin-top: 1rem; }
  .q-card:first-child { border-top: none; margin-top: 0.4rem; }
  .q-meta { display: flex; align-items: center; gap: 0.5rem; font-size: 0.78rem; color: var(--muted); margin-bottom: 0.4rem; }
  .q-num {
    display: inline-flex; align-items: center; justify-content: center;
    width: 22px; height: 22px; border-radius: 7px; font-size: 0.75rem; font-weight: 700;
    background: var(--accent); color: var(--accent-ink);
  }
  .chip {
    display: inline-block; font-size: 0.72rem; border-radius: 6px;
    padding: 0.1rem 0.5rem; border: 1px solid; font-weight: 500;
  }
  .chip.kp { color: var(--accent); border-color: rgba(79,70,229,0.3); background: rgba(79,70,229,0.06); }
  .chip.d { color: var(--ink-2); border-color: var(--border); background: var(--surface-2); }
  .chip.weak { color: var(--crit); border-color: var(--crit); }
  .chip.mid  { color: var(--warn); border-color: var(--warn); }
  .chip.done { color: var(--good); border-color: var(--good); }
  .stars { color: var(--warn); letter-spacing: 1px; font-size: 0.75rem; }
  .q-stem { font-weight: 600; margin-bottom: 0.7rem; line-height: 1.5; }
  .opts { display: grid; gap: 0.45rem; }
  .opt {
    text-align: left; padding: 0.6rem 0.85rem; border-radius: 9px;
    border: 1px solid var(--hairline); background: var(--surface-2); color: var(--ink);
    transition: all 0.15s; font-weight: 500;
  }
  .opt:hover:not(:disabled) { border-color: var(--accent); background: rgba(79,70,229,0.04); transform: translateX(2px); }
  .opt.right { border-color: var(--good); background: var(--good-bg); color: var(--ink); }
  .opt.wrong { border-color: var(--crit); background: var(--crit-bg); color: var(--ink); }
  .opt.show-answer { border-color: var(--good); background: var(--good-bg); }
  .verdict { font-size: 0.85rem; margin-top: 0.5rem; display: flex; align-items: center; gap: 0.3rem; }
  .verdict.ok { color: var(--good); }
  .verdict.no { color: var(--crit); }

  /* Report */
  .report-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.6rem; }
  .ring { position: relative; width: 64px; height: 64px; }
  .ring svg { transform: rotate(-90deg); }
  .ring .label { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; font-size: 0.85rem; font-weight: 700; }
  table { width: 100%; border-collapse: collapse; margin-top: 0.6rem; }
  th, td { text-align: left; padding: 0.5rem 0.5rem; border-bottom: 1px solid var(--hairline); }
  th { font-size: 0.76rem; color: var(--muted); font-weight: 600; }
  td.num { font-variant-numeric: tabular-nums; }
  .bar { background: var(--hairline); border-radius: 4px; height: 7px; min-width: 90px; overflow: hidden; }
  .bar i { display: block; height: 100%; border-radius: 4px; transition: width 0.5s ease; }
  .bar i.lo { background: var(--crit); } .bar i.mid { background: var(--warn); } .bar i.hi { background: var(--good); }
  .tips { color: var(--ink-2); font-size: 0.88rem; margin-top: 0.8rem; padding-top: 0.7rem; border-top: 1px solid var(--hairline); }
  .tips li { margin: 0.25rem 0; }

  .empty { color: var(--muted); padding: 1rem 0; text-align: center; }
  .error { color: var(--crit); font-size: 0.9rem; }
  #status { min-height: 1.2rem; font-size: 0.83rem; color: var(--muted); margin: 0.3rem 0 0.6rem; display: flex; align-items: center; gap: 0.4rem; }
  .spinner { width: 14px; height: 14px; border: 2px solid var(--hairline); border-top-color: var(--accent); border-radius: 50%; animation: spin 0.7s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .fade-in { animation: fadeIn 0.3s ease; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: translateY(0); } }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>灵犀学伴</h1>
    <p>AI 自适应学习路径 · 学情诊断 · 薄弱点攻关</p>
    <div class="stats-bar" id="statsBar"></div>
  </header>

  <div class="card">
    <div class="toolbar">
      <label class="field"><span>学生 ID</span><input id="student" value="s-001"></label>
      <label class="field"><span>题量</span><input id="count" type="number" value="5" min="1"></label>
      <label class="field"><span>种子（可空）</span><input id="seed" type="number" placeholder="42"></label>
    </div>
    <div class="toolbar" style="margin-top:0.8rem">
      <div class="btn-group">
        <button class="primary" onclick="assemblePaper()">组卷</button>
        <button onclick="getRetry()">错题重练</button>
        <button onclick="getPersonalized()">个性化组题</button>
        <button onclick="getAdaptive()">AI 自适应</button>
        <div class="divider"></div>
        <button onclick="getReport()">学情报告</button>
      </div>
    </div>
  </div>

  <div id="status"></div>
  <div id="main"></div>
</div>

<script>
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const student = () => $('student').value.trim();

async function api(method, path, body) {
  $('status').innerHTML = '<span class="spinner"></span>请求中…';
  try {
    const res = await fetch(path, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json();
    $('status').textContent = '';
    if (!res.ok) { showError(data.error || ('HTTP ' + res.status)); return null; }
    return data;
  } catch (e) {
    $('status').textContent = '';
    showError('网络错误：' + e.message);
    return null;
  }
}
function showError(msg) { $('main').innerHTML = '<div class="card error fade-in">' + esc(msg) + '</div>'; }
function seedOrNull() { const v = $('seed').value; return v === '' ? null : Number(v); }
function stars(d) { return '★'.repeat(d) + '☆'.repeat(5 - d); }

async function assemblePaper() {
  const data = await api('POST', '/api/assemble', { count: Number($('count').value), seed: seedOrNull() });
  if (data) renderPaper(data);
}
async function getRetry() {
  const data = await api('POST', '/api/retry', { student_id: student() });
  if (data) {
    if (!data.questions.length) {
      $('main').innerHTML = '<div class="card empty fade-in">当前没有错题，无需重练 🎉</div>';
      return;
    }
    renderPaper(data);
  }
}
async function getPersonalized() {
  const data = await api('POST', '/api/personalized',
    { student_id: student(), count: Number($('count').value), seed: seedOrNull() });
  if (data) renderPaper(data);
}
async function getAdaptive() {
  const data = await api('POST', '/api/adaptive',
    { student_id: student(), count: Number($('count').value), seed: seedOrNull() });
  if (data) renderPaper(data);
}

function renderPaper(paper) {
  window.__answered = 0;
  window.__total = paper.questions.length;
  const qs = paper.questions.map((q, i) => `
    <div class="q-card fade-in" data-qid="${esc(q.id)}">
      <div class="q-meta">
        <span class="q-num">${i + 1}</span>
        <span class="chip kp">${esc(q.knowledge_point)}</span>
        <span class="stars" title="难度 ${q.difficulty}">${stars(q.difficulty)}</span>
        <span class="chip d">${esc(q.id)}</span>
      </div>
      <div class="q-stem">${esc(q.stem)}</div>
      <div class="opts">
        ${q.options.map(o => `<button class="opt" onclick="answer(this, '${esc(q.id)}', '${esc(o[0])}')">${esc(o)}</button>`).join('')}
      </div>
      <div class="verdict"></div>
    </div>`).join('');
  $('main').innerHTML = `
    <div class="card fade-in">
      <div class="paper-head">
        <div><strong>《${esc(paper.title)}》</strong>
        <span style="color:var(--muted); font-size:0.82rem">点选项即提交作答</span></div>
        <div style="display:flex; align-items:center; gap:0.6rem;">
          <span id="progressText" style="font-size:0.8rem; color:var(--muted); font-variant-numeric:tabular-nums;">0 / ${paper.questions.length}</span>
          <div class="progress-track"><div class="progress-fill" id="progressFill" style="width:0%"></div></div>
        </div>
      </div>
      ${qs}
    </div>`;
}

function updateProgress() {
  window.__answered++;
  const pct = (window.__answered / window.__total) * 100;
  const fill = $('progressFill'); const txt = $('progressText');
  if (fill) fill.style.width = pct + '%';
  if (txt) txt.textContent = window.__answered + ' / ' + window.__total;
}

async function answer(btn, qid, choice) {
  const card = btn.closest('.q-card');
  card.querySelectorAll('.opt').forEach(b => b.disabled = true);
  const data = await api('POST', '/api/attempts',
    { student_id: student(), question_id: qid, given_answer: choice });
  if (!data) { card.querySelectorAll('.opt').forEach(b => b.disabled = false); return; }
  const verdict = card.querySelector('.verdict');
  if (data.correct) {
    btn.classList.add('right');
    verdict.innerHTML = '✓ 回答正确';
    verdict.className = 'verdict ok';
  } else {
    btn.classList.add('wrong');
    const rightOpt = Array.from(card.querySelectorAll('.opt')).find(b => b.textContent.trim().startsWith(data.correct_answer));
    if (rightOpt) rightOpt.classList.add('show-answer');
    verdict.innerHTML = '✗ 回答错误，正确答案：' + esc(data.correct_answer);
    verdict.className = 'verdict no';
  }
  updateProgress();
}

async function getReport() {
  const data = await api('GET', '/api/report/' + encodeURIComponent(student()));
  if (!data) return;
  if (!data.points.length) {
    $('main').innerHTML = '<div class="card empty fade-in">该学生暂无答题记录，先组一张卷做几题吧。</div>';
    return;
  }
  const chip = lv => lv === '薄弱' ? 'weak' : (lv === '一般' ? 'mid' : 'done');
  const barCls = m => m < 0.6 ? 'lo' : (m < 0.8 ? 'mid' : 'hi');
  const avgMastery = data.points.reduce((s, p) => s + p.mastery, 0) / data.points.length;
  const ringPct = Math.round(avgMastery * 100);
  const circ = 2 * Math.PI * 26;
  const ring = `
    <div class="ring" title="平均掌握度">
      <svg width="64" height="64"><circle cx="32" cy="32" r="26" stroke="var(--hairline)" stroke-width="6" fill="none"/>
      <circle cx="32" cy="32" r="26" stroke="${ringPct < 60 ? 'var(--crit)' : (ringPct < 80 ? 'var(--warn)' : 'var(--good)')}" stroke-width="6" fill="none"
        stroke-dasharray="${circ}" stroke-dashoffset="${circ * (1 - avgMastery)}" stroke-linecap="round"/></svg>
      <div class="label">${ringPct}%</div>
    </div>`;
  const rows = data.points.map(p => `
    <tr>
      <td>${esc(p.knowledge_point)}</td>
      <td class="num">${p.correct}/${p.total}</td>
      <td><div class="bar"><i class="${barCls(p.mastery)}" style="width:${(p.mastery * 100).toFixed(0)}%"></i></div></td>
      <td class="num">${(p.mastery * 100).toFixed(0)}%</td>
      <td><span class="chip ${chip(p.level)}">${esc(p.level)}</span></td>
    </tr>`).join('');
  const tips = data.suggestions.map(s => '<li>' + esc(s) + '</li>').join('');
  $('main').innerHTML = `
    <div class="card fade-in">
      <div class="report-head">
        <div><strong>学情报告 · ${esc(data.student_id)}</strong>
        <div style="font-size:0.8rem; color:var(--muted); margin-top:0.2rem">薄弱点 ${data.weak_points.length} 个 · 覆盖 ${data.points.length} 个知识点</div></div>
        ${ring}
      </div>
      <table>
        <thead><tr><th>知识点</th><th>正确/答题</th><th>掌握度</th><th></th><th>分级</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
      ${data.weak_points.length
        ? '<div class="tips"><strong style="color:var(--ink)">学习建议</strong><ul style="margin:0.4rem 0 0 1.2rem; padding:0">' + tips + '</ul></div>'
        : '<div class="tips" style="color:var(--good)">✓ 无薄弱知识点，继续保持！</div>'}
    </div>`;
}

/* 概览状态栏：页面加载时拉取题库规模与服务状态 */
async function loadStats() {
  try {
    const [qRes, sreRes] = await Promise.all([
      fetch('/api/questions').then(r => r.json()).catch(() => null),
      fetch('/api/sre').then(r => r.json()).catch(() => null),
    ]);
    const pills = [];
    if (sreRes) {
      pills.push('<span class="stat-pill"><span class="stat-dot live"></span>服务运行中</span>');
      pills.push('<span class="stat-pill">作答 <b>' + (sreRes.business.attempts || 0) + '</b></span>');
      pills.push('<span class="stat-pill">学生 <b>' + (sreRes.business.students || 0) + '</b></span>');
    }
    if (qRes && qRes.questions) {
      const kps = new Set(qRes.questions.map(q => q.knowledge_point));
      pills.push('<span class="stat-pill">题库 <b>' + qRes.questions.length + '</b> 题 / <b>' + kps.size + '</b> 知识点</span>');
    }
    $('statsBar').innerHTML = pills.join('');
  } catch (e) { /* 静默失败，不影响主功能 */ }
}
loadStats();
</script>
</body>
</html>
"""


def _error(status: int, message: str) -> tuple[int, dict[str, Any]]:
    return status, {"error": message}


def _public_question(question: Any) -> dict[str, Any]:
    """返回可发送给学生端的题目字段，明确排除标准答案。"""
    return {
        "id": question.id,
        "subject": question.subject,
        "stem": question.stem,
        "options": list(question.options),
        "knowledge_point": question.knowledge_point,
        "difficulty": question.difficulty,
    }


def _public_paper(paper: Any) -> dict[str, Any]:
    return {
        "title": paper.title,
        "questions": [_public_question(question) for question in paper.questions],
    }


def _valid_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_seed(body: dict[str, Any]) -> str | None:
    seed = body.get("seed")
    if seed is not None and not _valid_int(seed):
        return "seed 必须为整数或 null"
    return None


def route(
    conn: sqlite3.Connection, method: str, path: str, body: dict[str, Any] | None
) -> tuple[int, dict[str, Any]]:
    """路由分发：返回 HTTP 状态码和 JSON payload。

    业务逻辑复用纯函数层；本函数只做编排、参数校验与公开 DTO 转换。
    """
    body = body or {}

    if method == "GET" and path == "/healthz":
        return 200, {"status": "ok"}

    if method == "GET" and path == "/readyz":
        readiness = db.readiness(conn)
        status = 200 if readiness["questions"] else 503
        return status, {"status": "ready" if status == 200 else "not_ready", **readiness}

    if method == "GET" and path == "/api/questions":
        return 200, {"questions": [_public_question(q) for q in db.fetch_questions(conn)]}

    if method == "POST" and path == "/api/assemble":
        count = body.get("count")
        if not _valid_int(count) or count < 1:
            return _error(400, "count 必须为 ≥1 的整数")
        seed_error = _validate_seed(body)
        if seed_error:
            return _error(400, seed_error)
        knowledge_points = body.get("knowledge_points")
        if knowledge_points is not None and (
            not isinstance(knowledge_points, list)
            or any(not isinstance(item, str) or not item for item in knowledge_points)
        ):
            return _error(400, "knowledge_points 必须为非空字符串数组")
        difficulties = body.get("difficulties")
        if difficulties is not None and (
            not isinstance(difficulties, list)
            or any(not _valid_int(item) for item in difficulties)
        ):
            return _error(400, "difficulties 必须为整数数组")
        try:
            paper = assemble(
                db.fetch_questions(conn),
                count=count,
                knowledge_points=knowledge_points,
                difficulties=difficulties,
                seed=body.get("seed"),
            )
        except (InsufficientQuestionsError, ValueError) as exc:
            return _error(422, str(exc))
        return 200, _public_paper(paper)

    if method == "POST" and path == "/api/attempts":
        student_id = body.get("student_id")
        question_id = body.get("question_id")
        given_answer = body.get("given_answer")
        if not all(isinstance(value, str) and value.strip() for value in (student_id, question_id, given_answer)):
            return _error(400, "student_id / question_id / given_answer 均必填")
        student_id = student_id.strip()
        question_id = question_id.strip()
        given_answer = given_answer.strip().upper()
        if len(student_id) > 128 or len(question_id) > 128:
            return _error(400, "student_id / question_id 长度不能超过 128")
        if given_answer not in {"A", "B", "C", "D"}:
            return _error(400, "given_answer 必须为 A/B/C/D")
        question = db.fetch_question(conn, question_id)
        if question is None:
            return _error(404, f"题目不存在：{question_id}")
        attempt = Attempt(
            student_id=student_id,
            question_id=question_id,
            given_answer=given_answer,
            correct=(given_answer == question.answer),
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        db.insert_attempt(conn, attempt)
        return 201, attempt.to_dict()

    if method == "GET" and path.startswith("/api/report/"):
        student_id = unquote(path.removeprefix("/api/report/")).strip()
        if not student_id:
            return _error(400, "缺少学生 ID")
        if len(student_id) > 128:
            return _error(400, "学生 ID 长度不能超过 128")
        try:
            report = build_report(
                db.fetch_attempts(conn, student_id), db.fetch_questions(conn), student_id
            )
        except ValueError as exc:
            return _error(422, str(exc))
        return 200, report.to_dict()

    if method == "POST" and path == "/api/retry":
        student_id = body.get("student_id")
        if not isinstance(student_id, str) or not student_id.strip():
            return _error(400, "student_id 必填")
        student_id = student_id.strip()
        count = body.get("count")
        if count is not None and (not _valid_int(count) or count < 1):
            return _error(400, "count 必须为 ≥1 的整数或 null")
        seed_error = _validate_seed(body)
        if seed_error:
            return _error(400, seed_error)
        try:
            paper = assemble_retry(
                db.fetch_questions(conn),
                db.fetch_attempts(conn, student_id),
                student_id=student_id,
                count=count,
                seed=body.get("seed"),
            )
        except (InsufficientQuestionsError, ValueError) as exc:
            return _error(422, str(exc))
        return 200, _public_paper(paper)

    if method == "POST" and path == "/api/personalized":
        student_id = body.get("student_id")
        count = body.get("count")
        if not isinstance(student_id, str) or not student_id.strip():
            return _error(400, "student_id 必填")
        student_id = student_id.strip()
        if not _valid_int(count) or count < 1:
            return _error(400, "count 必须为 ≥1 的整数")
        seed_error = _validate_seed(body)
        if seed_error:
            return _error(400, seed_error)
        try:
            paper = assemble_personalized(
                db.fetch_questions(conn),
                db.fetch_attempts(conn, student_id),
                student_id=student_id,
                count=count,
                seed=body.get("seed"),
            )
        except (InsufficientQuestionsError, ValueError) as exc:
            return _error(422, str(exc))
        return 200, _public_paper(paper)

    if method == "POST" and path == "/api/adaptive":
        student_id = body.get("student_id")
        count = body.get("count")
        if not isinstance(student_id, str) or not student_id.strip():
            return _error(400, "student_id 必填")
        student_id = student_id.strip()
        if not _valid_int(count) or count < 1:
            return _error(400, "count 必须为 ≥1 的整数")
        seed_error = _validate_seed(body)
        if seed_error:
            return _error(400, seed_error)
        try:
            paper = recommend_path(
                db.fetch_questions(conn),
                db.fetch_attempts(conn, student_id),
                student_id=student_id,
                count=count,
                seed=body.get("seed"),
            )
        except (InsufficientQuestionsError, ValueError) as exc:
            return _error(422, str(exc))
        return 200, _public_paper(paper)

    return _error(404, f"未知路径：{method} {path}")


class LimitedThreadingHTTPServer(ThreadingHTTPServer):
    """带并发上限、Socket 超时和可快速关闭能力的标准库 HTTP Server。"""

    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[BaseHTTPRequestHandler],
        *,
        max_workers: int,
        request_timeout: float,
    ):
        if max_workers < 1:
            raise ValueError("max_workers 必须 ≥ 1")
        if request_timeout <= 0:
            raise ValueError("request_timeout 必须 > 0")
        self._request_slots = threading.BoundedSemaphore(max_workers)
        self.request_timeout = request_timeout
        super().__init__(server_address, handler_class)

    def get_request(self) -> tuple[socket.socket, Any]:
        request, client_address = super().get_request()
        request.settimeout(self.request_timeout)
        return request, client_address

    def process_request(self, request: socket.socket, client_address: Any) -> None:
        self._request_slots.acquire()
        try:
            super().process_request(request, client_address)
        except Exception:
            self._request_slots.release()
            raise

    def process_request_thread(self, request: socket.socket, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()


def configure_logging(log_dir: str | Path = "logs") -> logging.Logger:
    """配置控制台日志和按天轮转文件日志（保留 30 天）。"""
    logger = logging.getLogger("lingxi.web")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s %(message)s", "%Y-%m-%dT%H:%M:%S%z"
    )
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)

    directory = Path(log_dir)
    directory.mkdir(parents=True, exist_ok=True)
    rotating = TimedRotatingFileHandler(
        directory / "lingxi-web.log",
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
    )
    rotating.setFormatter(formatter)
    logger.addHandler(rotating)
    return logger


def make_server(
    host: str,
    port: int,
    db_path: str | Path,
    *,
    max_workers: int = 32,
    request_timeout: float = 15.0,
    max_body_bytes: int = 65_536,
    logger: logging.Logger | None = None,
) -> LimitedThreadingHTTPServer:
    """构建加固后的 HTTP 服务；每个请求使用独立 SQLite 连接。"""
    if max_body_bytes < 1:
        raise ValueError("max_body_bytes 必须 ≥ 1")
    db.initialize(db_path)
    app_logger = logger or logging.getLogger("lingxi.web")
    if not app_logger.handlers:
        app_logger.addHandler(logging.NullHandler())

    sre_metrics = Metrics()

    class _Handler(BaseHTTPRequestHandler):
        server_version = "LingxiHTTP/1.0"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def _common_headers(self, content_type: str, length: int) -> None:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Request-ID", self._request_id)
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'",
            )

        def _respond_json(self, status: int, payload: dict[str, Any]) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._status_code = status
            self.send_response(status)
            self._common_headers("application/json; charset=utf-8", len(data))
            self.end_headers()
            self.wfile.write(data)

        def _respond_html(self, status: int, html: str) -> None:
            data = html.encode("utf-8")
            self._status_code = status
            self.send_response(status)
            self._common_headers("text/html; charset=utf-8", len(data))
            self.end_headers()
            self.wfile.write(data)

        def _respond_text(self, status: int, text: str, content_type: str = "text/plain; charset=utf-8") -> None:
            data = text.encode("utf-8")
            self._status_code = status
            self.send_response(status)
            self._common_headers(content_type, len(data))
            self.end_headers()
            self.wfile.write(data)

        def _try_error(self, status: int, message: str) -> None:
            if self.wfile.closed:
                return
            try:
                self.close_connection = True
                self._respond_json(status, {"error": message, "request_id": self._request_id})
            except (BrokenPipeError, ConnectionResetError, socket.timeout):
                pass

        def _handle_inner(self, method: str) -> None:
            path = urlsplit(self.path).path
            if method == "GET" and path in ("/", "/index.html"):
                self._respond_html(200, INDEX_HTML)
                return
            if method == "GET" and path == "/healthz":
                self._respond_json(200, {"status": "ok"})
                return
            if method == "GET" and path == "/metrics":
                conn = db.connect(db_path, initialize_schema=False)
                try:
                    biz = db.business_metrics(conn)
                finally:
                    conn.close()
                self._respond_text(
                    200, sre_metrics.render_prometheus(business=biz),
                    content_type="text/plain; version=0.0.4; charset=utf-8",
                )
                return
            if method == "GET" and path == "/api/sre":
                conn = db.connect(db_path, initialize_schema=False)
                try:
                    biz = db.business_metrics(conn)
                finally:
                    conn.close()
                self._respond_json(200, sre_metrics.render_json(business=biz))
                return

            body: dict[str, Any] | None = None
            raw_length = self.headers.get("Content-Length")
            if raw_length:
                try:
                    length = int(raw_length)
                except ValueError:
                    self._respond_json(400, {"error": "Content-Length 必须为整数"})
                    return
                if length < 0:
                    self._respond_json(400, {"error": "Content-Length 不能为负数"})
                    return
                if length > max_body_bytes:
                    self.close_connection = True
                    self._respond_json(413, {"error": f"请求体不能超过 {max_body_bytes} 字节"})
                    return
                if length:
                    try:
                        raw_body = self.rfile.read(length).decode("utf-8")
                        parsed = json.loads(raw_body)
                    except UnicodeDecodeError:
                        self._respond_json(400, {"error": "请求体必须使用 UTF-8 编码"})
                        return
                    except json.JSONDecodeError:
                        self._respond_json(400, {"error": "请求体不是合法 JSON"})
                        return
                    if not isinstance(parsed, dict):
                        self._respond_json(400, {"error": "请求体必须为 JSON 对象"})
                        return
                    body = parsed

            conn = db.connect(db_path, initialize_schema=False)
            try:
                status, payload = route(conn, method, path, body)
            finally:
                conn.close()
            self._respond_json(status, payload)

        def _handle(self, method: str) -> None:
            self._request_id = uuid.uuid4().hex
            self._status_code = 500
            started = time.perf_counter()
            try:
                self._handle_inner(method)
            except socket.timeout:
                self._try_error(408, "请求超时")
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                    app_logger.warning("request_id=%s database_busy error=%s", self._request_id, exc)
                    self._try_error(503, "数据库繁忙，请稍后重试")
                else:
                    app_logger.exception("request_id=%s sqlite_error", self._request_id)
                    self._try_error(500, "内部数据库错误")
            except (BrokenPipeError, ConnectionResetError):
                app_logger.warning("request_id=%s client_disconnected", self._request_id)
            except Exception:
                app_logger.exception("request_id=%s unhandled_request_error", self._request_id)
                self._try_error(500, "内部服务器错误")
            finally:
                elapsed_ms = (time.perf_counter() - started) * 1000
                sre_metrics.observe(
                    method, urlsplit(self.path).path, self._status_code, elapsed_ms / 1000
                )
                app_logger.info(
                    "request_id=%s client=%s method=%s path=%s status=%s elapsed_ms=%.1f",
                    self._request_id,
                    self.client_address[0],
                    method,
                    urlsplit(self.path).path,
                    self._status_code,
                    elapsed_ms,
                )

        def do_GET(self) -> None:  # noqa: N802（BaseHTTPRequestHandler 约定）
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
            return

        def log_message(self, format: str, *args: Any) -> None:
            return

    return LimitedThreadingHTTPServer(
        (host, port),
        _Handler,
        max_workers=max_workers,
        request_timeout=request_timeout,
    )


def init_db_from_json(
    db_path: str | Path, questions_path: str | Path, attempts_path: str | Path
) -> None:
    """用 JSON 数据初始化/更新 SQLite（题目 upsert；答题记录仅空表时导入）。"""
    from src.repository import load_attempts, load_questions

    questions = load_questions(questions_path)
    attempts: list[Attempt] = []
    if Path(attempts_path).exists():
        attempts = load_attempts(attempts_path)
    db.initialize(db_path)
    conn = db.connect(db_path, initialize_schema=False)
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
    *,
    log_dir: str | Path = "logs",
    max_workers: int = 32,
    request_timeout: float = 15.0,
    max_body_bytes: int = 65_536,
) -> None:
    """初始化数据库并启动可长期运行的 Web 服务（阻塞）。"""
    logger = configure_logging(log_dir)
    init_db_from_json(db_path, questions_path, attempts_path)
    server = make_server(
        host,
        port,
        db_path,
        max_workers=max_workers,
        request_timeout=request_timeout,
        max_body_bytes=max_body_bytes,
        logger=logger,
    )
    stop_requested = threading.Event()

    def request_stop(signum: int, _frame: Any) -> None:
        if stop_requested.is_set():
            return
        stop_requested.set()
        logger.info("received_signal=%s shutting_down=true", signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    previous_handlers: dict[signal.Signals, Any] = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            previous_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, request_stop)
        except (ValueError, OSError):
            pass

    logger.info(
        "service_started url=http://%s:%s/ db=%s max_workers=%s request_timeout=%s max_body_bytes=%s",
        host,
        port,
        Path(db_path).resolve(),
        max_workers,
        request_timeout,
        max_body_bytes,
    )
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        request_stop(int(signal.SIGINT), None)
    finally:
        server.server_close()
        for sig, previous in previous_handlers.items():
            try:
                signal.signal(sig, previous)
            except (ValueError, OSError):
                pass
        logger.info("service_stopped")

