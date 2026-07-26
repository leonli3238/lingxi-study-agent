"""LLM 生成题目与自动标注知识点（M4；v_6 起接入 DeepSeek）。

分层约定（AGENT.md 第 5 节）：
- prompt 构造与响应解析是**纯函数**，可离线单测
- 网络调用（call_llm / generate_questions / tag_knowledge_point）属 IO 层，
  client 通过参数注入，便于测试时 mock

密钥与模型配置从项目根目录 .env 文件读取（DEEPSEEK_API_KEY / DEEPSEEK_MODEL /
DEEPSEEK_BASE_URL），已有同名环境变量优先。DeepSeek 提供 Anthropic 兼容端点，
因此仍使用 anthropic SDK，仅更换 base_url 与密钥。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Protocol

from src.models import Question

DEFAULT_BASE_URL = "https://api.deepseek.com/anthropic"
FALLBACK_MODEL = "deepseek-v4-flash"
MAX_TOKENS = 2048


def parse_dotenv(text: str) -> dict[str, str]:
    """解析 .env 文本为键值对（纯函数）。

    支持 KEY=VALUE、空行与 # 注释；VALUE 两侧引号会被去掉。
    """
    result: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        if key:
            result[key] = value
    return result


def load_dotenv(path: str | Path = ".env") -> None:
    """将 .env 中的键值写入环境变量（已存在的环境变量优先，不覆盖）。"""
    p = Path(path)
    if not p.is_file():
        return
    for key, value in parse_dotenv(p.read_text(encoding="utf-8")).items():
        os.environ.setdefault(key, value)


def default_model() -> str:
    """当前默认模型：.env/环境变量 DEEPSEEK_MODEL，缺省 deepseek-v4-flash。"""
    load_dotenv()
    return os.environ.get("DEEPSEEK_MODEL", FALLBACK_MODEL)


DEFAULT_MODEL = default_model()


class LLMError(Exception):
    """LLM 调用失败或响应不符合约定格式。"""


class LLMClient(Protocol):
    """LLM 客户端协议：仅依赖 messages.create（与 anthropic SDK 对齐，便于 mock）。"""

    messages: Any


def make_client() -> Any:
    """创建 DeepSeek 客户端（Anthropic 兼容端点，密钥读 .env 的 DEEPSEEK_API_KEY）。

    延迟导入：仅在真正调用 LLM 的命令中才需要安装 anthropic / 配置密钥。
    """
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover
        raise LLMError("未安装 anthropic 库，请先 pip install -r requirements.txt") from exc
    load_dotenv()
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise LLMError("未配置 DEEPSEEK_API_KEY，请在项目根目录 .env 文件中填入")
    base_url = os.environ.get("DEEPSEEK_BASE_URL", DEFAULT_BASE_URL)
    try:
        return anthropic.Anthropic(api_key=api_key, base_url=base_url)
    except Exception as exc:
        raise LLMError(f"创建 DeepSeek 客户端失败：{exc}") from exc


def call_llm(client: LLMClient, prompt: str, model: str = DEFAULT_MODEL) -> str:
    """调用 LLM 返回纯文本（IO 层薄封装）。"""
    try:
        message = client.messages.create(
            model=model,
            max_tokens=MAX_TOKENS,
            messages=[{"role": "user", "content": prompt}],
        )
    except Exception as exc:
        raise LLMError(f"LLM 调用失败：{exc}") from exc
    parts = [block.text for block in message.content if getattr(block, "type", "") == "text"]
    if not parts:
        raise LLMError("LLM 响应不含文本内容")
    return "".join(parts)


# ---------- 生成题目：prompt 构造与解析（纯函数） ----------

def build_generate_prompt(
    subject: str, knowledge_point: str, difficulty: int, count: int
) -> str:
    """构造生成选择题的 prompt，要求输出严格 JSON 数组。"""
    return f"""你是一位资深 K12 教研老师。请为学科「{subject}」的知识点「{knowledge_point}」\
出 {count} 道难度为 {difficulty}（1 易 ~ 5 难）的四选一选择题。

严格按以下 JSON 数组格式输出，不要输出任何其他文字、注释或 markdown 代码块标记：
[
  {{
    "stem": "题干文字",
    "options": ["A. 选项一", "B. 选项二", "C. 选项三", "D. 选项四"],
    "answer": "A"
  }}
]

要求：
- 恰好 {count} 道题；每题恰好 4 个选项，前缀依次为 A. B. C. D.
- answer 只能是 A/B/C/D 之一，且必须是唯一正确答案
- 题目内容科学准确、表述清晰、难度符合 {difficulty} 级
- 不与常见教材例题雷同"""


def _strip_code_fence(text: str) -> str:
    """去掉可能包裹 JSON 的 markdown 代码块标记。"""
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    return m.group(1) if m else text.strip()


def next_question_id(existing_ids: list[str]) -> str:
    """生成下一个 q-XXX 形式的 id（取现有最大序号 + 1）。"""
    max_n = 0
    for qid in existing_ids:
        m = re.fullmatch(r"q-(\d+)", qid)
        if m:
            max_n = max(max_n, int(m.group(1)))
    return f"q-{max_n + 1:03d}"


def parse_generated_questions(
    text: str,
    existing_ids: list[str],
    subject: str,
    knowledge_point: str,
    difficulty: int,
    count: int,
) -> list[Question]:
    """将 LLM 输出解析为 Question 列表并校验（纯函数）。

    校验：JSON 数组、题量、4 个选项且前缀 A.~D.、answer ∈ {A,B,C,D}。
    id 由本函数按 existing_ids 顺延分配，不信任 LLM 生成的 id。
    """
    try:
        raw = json.loads(_strip_code_fence(text))
    except json.JSONDecodeError as exc:
        raise LLMError(f"LLM 输出不是合法 JSON：{exc}") from exc
    if not isinstance(raw, list):
        raise LLMError(f"LLM 输出应为 JSON 数组，实际为 {type(raw).__name__}")
    if len(raw) != count:
        raise LLMError(f"要求生成 {count} 道题，实际返回 {len(raw)} 道")

    ids = list(existing_ids)
    questions: list[Question] = []
    for i, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise LLMError(f"第 {i} 题不是 JSON 对象")
        stem = item.get("stem")
        options = item.get("options")
        answer = item.get("answer")
        if not isinstance(stem, str) or not stem.strip():
            raise LLMError(f"第 {i} 题缺少题干")
        if (
            not isinstance(options, list)
            or len(options) != 4
            or any(not isinstance(o, str) for o in options)
        ):
            raise LLMError(f"第 {i} 题选项必须为 4 个字符串")
        prefixes = [o[:2] for o in options]
        if prefixes != ["A.", "B.", "C.", "D."]:
            raise LLMError(f"第 {i} 题选项前缀必须依次为 A. B. C. D.，实际 {prefixes}")
        if answer not in ("A", "B", "C", "D"):
            raise LLMError(f"第 {i} 题 answer 必须是 A/B/C/D，实际 {answer!r}")

        qid = next_question_id(ids)
        ids.append(qid)
        questions.append(
            Question(
                id=qid,
                subject=subject,
                stem=stem.strip(),
                options=options,
                answer=answer,
                knowledge_point=knowledge_point,
                difficulty=difficulty,
            )
        )
    return questions


# ---------- 标注知识点：prompt 构造与解析（纯函数） ----------

def build_tag_prompt(stem: str, knowledge_points: list[str]) -> str:
    """构造知识点标注 prompt：只允许从给定列表中选一个。"""
    numbered = "\n".join(f"{i}. {kp}" for i, kp in enumerate(knowledge_points, start=1))
    return f"""请判断下面这道题考查的知识点，从候选列表中选择**最匹配的一个**。

题目：{stem}

候选知识点：
{numbered}

只输出所选知识点的编号（一个数字），不要输出任何其他文字。"""


def parse_tag_response(text: str, knowledge_points: list[str]) -> str:
    """解析标注响应：提取编号并映射回知识点名（纯函数）。"""
    m = re.search(r"\d+", text)
    if not m:
        raise LLMError(f"标注响应中未找到编号：{text!r}")
    n = int(m.group())
    if not 1 <= n <= len(knowledge_points):
        raise LLMError(f"编号 {n} 超出候选范围 1~{len(knowledge_points)}")
    return knowledge_points[n - 1]


# ---------- IO 层组合 ----------

def generate_questions(
    client: LLMClient,
    existing: list[Question],
    subject: str,
    knowledge_point: str,
    difficulty: int,
    count: int,
    model: str = DEFAULT_MODEL,
) -> list[Question]:
    """调用 LLM 生成题目并解析校验，返回可入库的 Question 列表。"""
    prompt = build_generate_prompt(subject, knowledge_point, difficulty, count)
    text = call_llm(client, prompt, model=model)
    return parse_generated_questions(
        text,
        existing_ids=[q.id for q in existing],
        subject=subject,
        knowledge_point=knowledge_point,
        difficulty=difficulty,
        count=count,
    )


def tag_knowledge_point(
    client: LLMClient,
    stem: str,
    knowledge_points: list[str],
    model: str = DEFAULT_MODEL,
) -> str:
    """调用 LLM 为题干标注知识点（从现有知识点集合中选择）。"""
    if not knowledge_points:
        raise ValueError("候选知识点列表为空，无法标注")
    prompt = build_tag_prompt(stem, knowledge_points)
    text = call_llm(client, prompt, model=model)
    return parse_tag_response(text, knowledge_points)
