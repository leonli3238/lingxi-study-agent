"""llm.py 测试（M4）：prompt 构造与响应解析均为纯函数，离线可测；LLM 调用用 stub。"""
from __future__ import annotations

import pytest

from src.llm import (
    AnthropicChatClient,
    LLMError,
    OpenAIChatClient,
    build_generate_prompt,
    build_tag_prompt,
    call_llm,
    generate_questions,
    make_client,
    next_question_id,
    parse_dotenv,
    parse_generated_questions,
    parse_openai_response,
    parse_tag_response,
    tag_knowledge_point,
)
from tests.conftest import make_question

VALID_ITEM = {
    "stem": "方程 x^2 - 1 = 0 的根是？",
    "options": ["A. x=±1", "B. x=1", "C. x=-1", "D. 无实根"],
    "answer": "A",
}


# ---------- stub 客户端（实现 LLMClient 协议 complete(prompt, model)） ----------

class StubClient:
    def __init__(self, reply: str):
        self.reply = reply
        self.calls: list[dict] = []

    def complete(self, prompt: str, model: str) -> str:
        self.calls.append({"prompt": prompt, "model": model})
        return self.reply


class TestDotenvAndClient:
    def test_parse_dotenv_basic(self):
        env = parse_dotenv(
            "# 注释\nLLM_API_KEY=sk-test\n\nLLM_MODEL='deepseek-v4-flash'\nBAD_LINE\n"
        )
        assert env == {
            "LLM_API_KEY": "sk-test",
            "LLM_MODEL": "deepseek-v4-flash",
        }

    def _clear_llm_env(self, monkeypatch):
        for name in ("API_KEY", "MODEL", "BASE_URL", "PROTOCOL"):
            monkeypatch.delenv(f"LLM_{name}", raising=False)
            monkeypatch.delenv(f"DEEPSEEK_{name}", raising=False)

    def test_make_client_without_key_raises(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)  # 无 .env 的目录
        self._clear_llm_env(monkeypatch)
        with pytest.raises(LLMError, match="LLM_API_KEY"):
            make_client()

    def test_make_client_reads_dotenv_anthropic(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        self._clear_llm_env(monkeypatch)
        (tmp_path / ".env").write_text(
            "LLM_API_KEY=sk-from-dotenv\n", encoding="utf-8"
        )
        client = make_client()
        assert isinstance(client, AnthropicChatClient)  # 默认 anthropic 协议

    def test_make_client_openai_protocol(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        self._clear_llm_env(monkeypatch)
        (tmp_path / ".env").write_text(
            "LLM_PROTOCOL=openai\nLLM_API_KEY=sk-x\nLLM_BASE_URL=https://api.deepseek.com/v1\n",
            encoding="utf-8",
        )
        client = make_client()
        assert isinstance(client, OpenAIChatClient)

    def test_make_client_legacy_deepseek_vars(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        self._clear_llm_env(monkeypatch)
        (tmp_path / ".env").write_text(
            "DEEPSEEK_API_KEY=sk-legacy\n", encoding="utf-8"
        )
        client = make_client()  # 旧变量名向后兼容
        assert isinstance(client, AnthropicChatClient)

    def test_make_client_unknown_protocol_raises(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        self._clear_llm_env(monkeypatch)
        (tmp_path / ".env").write_text(
            "LLM_PROTOCOL=grpc\nLLM_API_KEY=sk-x\n", encoding="utf-8"
        )
        with pytest.raises(LLMError, match="LLM_PROTOCOL"):
            make_client()


class TestParseOpenAIResponse:
    def test_valid(self):
        data = {"choices": [{"message": {"content": "hello"}}]}
        assert parse_openai_response(data) == "hello"

    def test_missing_choices_raises(self):
        with pytest.raises(LLMError, match="格式异常"):
            parse_openai_response({"error": "oops"})

    def test_empty_content_raises(self):
        with pytest.raises(LLMError, match="文本内容"):
            parse_openai_response({"choices": [{"message": {"content": ""}}]})


class TestNextQuestionId:
    def test_empty(self):
        assert next_question_id([]) == "q-001"

    def test_increments_max(self):
        assert next_question_id(["q-001", "q-013", "q-007"]) == "q-014"

    def test_ignores_nonstandard_ids(self):
        assert next_question_id(["custom-9", "q-002"]) == "q-003"


class TestBuildPrompts:
    def test_generate_prompt_contains_constraints(self):
        p = build_generate_prompt("math", "韦达定理", 3, 2)
        assert "韦达定理" in p and "2 道" in p and "难度为 3" in p and "JSON" in p

    def test_tag_prompt_numbers_candidates(self):
        p = build_tag_prompt("题干", ["韦达定理", "求根公式"])
        assert "1. 韦达定理" in p and "2. 求根公式" in p


class TestParseGeneratedQuestions:
    def _parse(self, text: str, count: int = 1, existing: list[str] | None = None):
        return parse_generated_questions(
            text,
            existing_ids=existing or ["q-001"],
            subject="math",
            knowledge_point="韦达定理",
            difficulty=3,
            count=count,
        )

    def test_valid(self):
        import json

        qs = self._parse(json.dumps([VALID_ITEM], ensure_ascii=False))
        assert len(qs) == 1
        q = qs[0]
        assert q.id == "q-002"  # 顺延分配，不信任 LLM
        assert q.knowledge_point == "韦达定理"
        assert q.difficulty == 3
        assert q.answer == "A"

    def test_strips_markdown_fence(self):
        import json

        text = "```json\n" + json.dumps([VALID_ITEM], ensure_ascii=False) + "\n```"
        assert len(self._parse(text)) == 1

    def test_sequential_ids_for_batch(self):
        import json

        qs = self._parse(json.dumps([VALID_ITEM, VALID_ITEM], ensure_ascii=False), count=2)
        assert [q.id for q in qs] == ["q-002", "q-003"]

    def test_not_json_raises(self):
        with pytest.raises(LLMError, match="合法 JSON"):
            self._parse("这不是 JSON")

    def test_wrong_count_raises(self):
        import json

        with pytest.raises(LLMError, match="实际返回"):
            self._parse(json.dumps([VALID_ITEM]), count=2)

    def test_bad_options_raises(self):
        import json

        bad = dict(VALID_ITEM, options=["A. 1", "B. 2", "C. 3"])
        with pytest.raises(LLMError, match="4 个"):
            self._parse(json.dumps([bad], ensure_ascii=False))

    def test_bad_prefix_raises(self):
        import json

        bad = dict(VALID_ITEM, options=["1. x", "2. y", "3. z", "4. w"])
        with pytest.raises(LLMError, match="前缀"):
            self._parse(json.dumps([bad], ensure_ascii=False))

    def test_bad_answer_raises(self):
        import json

        bad = dict(VALID_ITEM, answer="E")
        with pytest.raises(LLMError, match="A/B/C/D"):
            self._parse(json.dumps([bad], ensure_ascii=False))


class TestParseTagResponse:
    def test_plain_number(self):
        assert parse_tag_response("2", ["a", "b", "c"]) == "b"

    def test_number_in_sentence(self):
        assert parse_tag_response("最匹配的是 3。", ["a", "b", "c"]) == "c"

    def test_no_number_raises(self):
        with pytest.raises(LLMError, match="编号"):
            parse_tag_response("不知道", ["a"])

    def test_out_of_range_raises(self):
        with pytest.raises(LLMError, match="超出"):
            parse_tag_response("5", ["a", "b"])


class TestIOWithStub:
    def test_call_llm_passes_prompt(self):
        client = StubClient("hello")
        assert call_llm(client, "hi") == "hello"
        assert client.calls[0]["prompt"] == "hi"

    def test_generate_questions_end_to_end(self):
        import json

        client = StubClient(json.dumps([VALID_ITEM], ensure_ascii=False))
        existing = [make_question("q-005")]
        qs = generate_questions(
            client, existing, subject="math",
            knowledge_point="韦达定理", difficulty=2, count=1,
        )
        assert qs[0].id == "q-006"

    def test_tag_knowledge_point_end_to_end(self):
        client = StubClient("1")
        kp = tag_knowledge_point(client, "题干", ["韦达定理", "求根公式"])
        assert kp == "韦达定理"

    def test_tag_empty_candidates_raises(self):
        with pytest.raises(ValueError, match="为空"):
            tag_knowledge_point(StubClient("1"), "题干", [])
