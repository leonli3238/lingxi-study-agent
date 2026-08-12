"""LLM 生成题目与自动标注知识点（M4；v_6 接入 DeepSeek；v_7 起供应商可配置）。

分层约定（AGENT.md 第 5 节）：
- prompt 构造与响应解析是**纯函数**，可离线单测
- 网络调用（call_llm / generate_questions / tag_knowledge_point）属 IO 层，
  client 通过参数注入，便于测试时 mock

供应商无关设计（v_7）：任何模型服务只要暴露 Anthropic 兼容或 OpenAI 兼容
（/chat/completions）两种协议之一即可接入，全部在 .env 中配置，换模型零代码改动：
    LLM_PROTOCOL  anthropic | openai（默认 anthropic）
    LLM_API_KEY   密钥
    LLM_MODEL     模型名
    LLM_BASE_URL  API 端点
已有同名环境变量优先于 .env；旧的 DEEPSEEK_* 变量仍被识别（向后兼容）。
"""
from __future__ import annotations

import json
import os
import re
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Protocol

from src.models import Question

FALLBACK_PROTOCOL = "anthropic"
FALLBACK_BASE_URL = "https://api.deepseek.com/anthropic"
FALLBACK_MODEL = "deepseek-v4-flash"
MAX_TOKENS = 2048
TIMEOUT_SECONDS = 300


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


def _config(name: str, fallback: str | None = None) -> str | None:
    """读取 LLM_<name>，缺失时依次回退 DEEPSEEK_<name>（兼容 v_6）、fallback。"""
    return os.environ.get(f"LLM_{name}") or os.environ.get(f"DEEPSEEK_{name}") or fallback


def default_model() -> str:
    """当前默认模型：.env/环境变量 LLM_MODEL（或旧名 DEEPSEEK_MODEL）。"""
    load_dotenv()
    return _config("MODEL", FALLBACK_MODEL)  # type: ignore[return-value]


DEFAULT_MODEL = default_model()


class LLMError(Exception):
    """LLM 调用失败或响应不符合约定格式。"""


class LLMClient(Protocol):
    """LLM 客户端协议：一个方法 complete(prompt, model) → 文本，便于 mock 与换供应商。"""

    def complete(self, prompt: str, model: str) -> str: ...


class AnthropicChatClient:
    """Anthropic 协议客户端（Anthropic 官方 API 及各家的 Anthropic 兼容端点）。"""

    def __init__(self, api_key: str, base_url: str):
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover
            raise LLMError("未安装 anthropic 库，请先 pip install -r requirements.txt") from exc
        try:
            self._client = anthropic.Anthropic(api_key=api_key, base_url=base_url)
        except Exception as exc:
            raise LLMError(f"创建 Anthropic 协议客户端失败：{exc}") from exc

    def complete(self, prompt: str, model: str) -> str:
        try:
            message = self._client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
            )
        except Exception as exc:
            raise LLMError(f"LLM 调用失败：{exc}") from exc
        parts = [
            block.text for block in message.content if getattr(block, "type", "") == "text"
        ]
        if not parts:
            raise LLMError("LLM 响应不含文本内容")
        return "".join(parts)


class OpenAIChatClient:
    """OpenAI 兼容协议客户端（/chat/completions；DeepSeek、通义、Kimi、GLM、Ollama 等通用）。

    用标准库 urllib 实现，不额外引入 openai 依赖（AGENT.md 第 4 节）。
    """

    def __init__(self, api_key: str, base_url: str):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")

    def complete(self, prompt: str, model: str) -> str:
        payload = json.dumps(
            {
                "model": model,
                "max_tokens": MAX_TOKENS,
                "messages": [{"role": "user", "content": prompt}],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self._base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
                # 部分中转端点挂在 Cloudflare 后，会拦截 Python-urllib 默认 UA（1010）
                "User-Agent": "lingxi-study-agent/1.0",
            },
            method="POST",
        )
        try:
            ctx = ssl.create_default_context()
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=ctx) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise LLMError(f"LLM 调用失败：HTTP {exc.code} {detail}") from exc
        except Exception as exc:
            raise LLMError(f"LLM 调用失败：{exc}") from exc
        return parse_openai_response(data)


def parse_openai_response(data: Any) -> str:
    """从 OpenAI 兼容响应中提取文本（纯函数）。"""
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"OpenAI 兼容响应格式异常：{str(data)[:300]}") from exc
    if not isinstance(content, str) or not content:
        raise LLMError("LLM 响应不含文本内容")
    return content


def make_client() -> LLMClient:
    """按 .env 配置创建 LLM 客户端（协议/密钥/端点均可配置，换模型零代码改动）。"""
    load_dotenv()
    api_key = _config("API_KEY")
    if not api_key:
        raise LLMError("未配置 LLM_API_KEY，请在项目根目录 .env 文件中填入")
    protocol = (_config("PROTOCOL", FALLBACK_PROTOCOL) or "").strip().lower()
    base_url = _config("BASE_URL", FALLBACK_BASE_URL)  # type: ignore[assignment]
    if protocol == "anthropic":
        return AnthropicChatClient(api_key, base_url)
    if protocol == "openai":
        return OpenAIChatClient(api_key, base_url)
    raise LLMError(f"不支持的 LLM_PROTOCOL：{protocol!r}（可选 anthropic / openai）")


def call_llm(client: LLMClient, prompt: str, model: str = DEFAULT_MODEL) -> str:
    """调用 LLM 返回纯文本（IO 层薄封装）。"""
    return client.complete(prompt, model)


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
