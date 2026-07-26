# 灵犀学伴 — 智能组题与学情分析 Agent

面向 K12/培训场景的命令行 Agent：根据「知识点 + 难度 + 题量」约束从 JSON 题库自动组卷，并基于学生答题记录输出学情分析报告（掌握度 + 薄弱点 + 建议）。

> 开发协作规范与数据 schema 以 [AGENT.md](AGENT.md) 为唯一事实来源；本 README 面向使用者，每次版本更新时同步维护。

**当前版本：v_7（LLM 供应商可配置）**（2026-07-26）— 路线图 M1~M5 全部完成 🎉

## 功能特性

- JSON 文件题库（[data/questions.json](data/questions.json)）与答题记录（[data/attempts.json](data/attempts.json)）；Web 服务使用 SQLite 持久化（启动时自动从 JSON 导入）
- 按约束组卷：
  - 题量 `--count`
  - 知识点 `--knowledge-point`（可多选，**每个指定知识点保证至少出 1 题**）
  - 难度白名单 `--difficulty`（1 易 ~ 5 难，可多选）
- `--seed` 随机种子：同 seed 组卷结果完全一致，可复现、可测试
- 学情分析报告：按知识点统计正确率 → 掌握度（0~1）→ 分级（薄弱 < 0.6 ≤ 一般 < 0.8 ≤ 掌握），并输出薄弱点与练习建议
- **错题重练**（`retry`）：抽取学生做错的题组卷（以每题最近一次作答为准，订正对了不再算错题）
- **个性化组题**（`personalized`）：掌握度最低的薄弱知识点优先出题，不足时自动补足
- **LLM 生成题目**（`generate`）：按知识点/难度生成选择题，校验格式后追加进题库；**供应商可配置**（DeepSeek/Claude/Ollama 等，改 `.env` 即可切换）
- **LLM 标注知识点**（`tag`）：给一段题干，从题库现有知识点中选出最匹配的一个
- **Web API 与界面**（`serve`）：浏览器里组卷、在线作答（服务端判分）、查看学情报告、错题重练、个性化组题
- 默认打印人类可读文本；`--out` 可另存为 JSON
- 约束不可满足 / 文件缺失时友好报错，exit code 为 1

## 快速开始

### 环境要求

Python 3.11+

### 安装

```bash
python -m venv .venv
source .venv/Scripts/activate      # Windows Git Bash；Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

### 组一张卷子

```bash
python -m src.cli assemble --count 5 --seed 42
```

带完整约束的示例：

```bash
python -m src.cli assemble --count 5 \
  --knowledge-point 一元二次方程-韦达定理 \
  --knowledge-point 一元二次方程-求根公式 \
  --difficulty 2 --difficulty 3 \
  --seed 42 --out paper.json
```

输出示例（节选）：

```
《自动组卷》（共 5 题）

1. [一元二次方程-韦达定理 | 难度2] 方程 x^2 - 5x + 6 = 0 的两根之积是？
   A. -6
   B. 6
   C. 5
   D. -5
...

—— 答案 ——
1. B  (q-002)
...
```

### CLI 参数（assemble 子命令）

| 参数 | 必填 | 说明 |
|---|---|---|
| `--count` | 是 | 题量（≥1；指定多个知识点时须 ≥ 知识点数） |
| `--knowledge-point` | 否 | 限定知识点，可重复指定；每个指定知识点至少 1 题 |
| `--difficulty` | 否 | 允许的难度（1~5），可重复指定；不指定则不限 |
| `--seed` | 否 | 随机种子，用于复现 |
| `--data` | 否 | 题库 JSON 路径，默认 `data/questions.json` |
| `--out` | 否 | 试卷 JSON 输出路径（可选） |
| `--title` | 否 | 试卷标题，默认「自动组卷」 |

### 生成学情报告

```bash
python -m src.cli report --student s-001
```

输出示例：

```
学情报告：s-001

知识点                 答题  正确  掌握度  分级
一元二次方程-韦达定理     4     1    25%  薄弱
二次函数-图像性质         3     2    67%  一般
一元二次方程-求根公式     3     3   100%  掌握

薄弱点：一元二次方程-韦达定理
- 建议针对「一元二次方程-韦达定理」加强练习
```

### CLI 参数（report 子命令）

| 参数 | 必填 | 说明 |
|---|---|---|
| `--student` | 是 | 学生 ID（如 `s-001`） |
| `--data` | 否 | 题库 JSON 路径，默认 `data/questions.json` |
| `--attempts` | 否 | 答题记录 JSON 路径，默认 `data/attempts.json` |
| `--out` | 否 | 报告 JSON 输出路径（可选） |

### 错题重练

```bash
python -m src.cli retry --student s-001              # 全部错题
python -m src.cli retry --student s-001 --count 3 --seed 42   # 随机抽 3 道
```

- 「错题」以**每题最近一次作答**为准：先错后订正对了 → 不算错题；先对后复做错了 → 算错题
- 学生没有错题时提示「没有错题，无需重练」

### 个性化组题（薄弱点优先）

```bash
python -m src.cli personalized --student s-001 --count 5 --seed 42
```

- 复用学情分析判定薄弱点（掌握度 < 0.6），**掌握度最低的知识点优先出题**
- 薄弱知识点题量不足时，从其余题目随机补足
- 学生无答题记录时报错并提示改用 `assemble`

两个子命令共有参数：`--data` / `--attempts` / `--out` / `--title` / `--seed`（含义同上）。

### LLM 生成题目 / 标注知识点

需先在项目根目录创建 `.env` 并填入 LLM API 配置（仅这两个命令需要；模板见 [.env.example](.env.example)）：

```bash
cp .env.example .env   # 然后在 .env 中填入 LLM_API_KEY
```

**供应商无关**：支持 `anthropic` 与 `openai` 两种协议，覆盖 DeepSeek、Claude、通义、Kimi、GLM、本地 Ollama 等主流服务。换模型只改 `.env` 四行配置，零代码改动：

```ini
LLM_PROTOCOL=anthropic                            # anthropic 或 openai
LLM_API_KEY=sk-xxx
LLM_MODEL=deepseek-v4-flash
LLM_BASE_URL=https://api.deepseek.com/anthropic
```

```bash
python -m src.cli generate --knowledge-point 一元二次方程-韦达定理 --difficulty 3 --count 2
python -m src.cli generate --knowledge-point 二次函数-图像性质 --difficulty 2 --dry-run   # 只预览不入库
python -m src.cli tag --stem "方程 x^2 - 5x + 6 = 0 的两根之和是？"
```

- `generate`：生成的题目经过严格校验（4 个选项、A.~D. 前缀、答案合法）后追加进题库；id 由本地按 `q-XXX` 顺延分配，不信任 LLM
- `tag`：只从题库现有知识点中选择，输出知识点名称
- 模型默认取 `.env` 中 `LLM_MODEL`，也可用 `--model` 临时覆盖

### Web API 与简单界面

```bash
python -m src.cli serve                # http://127.0.0.1:8000/
python -m src.cli serve --port 9000 --db data/lingxi.db
```

启动时将 JSON 题库导入 SQLite（题目按 id 覆盖更新；答题记录仅在空库时导入一次），之后所有读写走数据库。浏览器打开首页即可组卷、作答、看报告。

REST API：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/questions` | 全部题目 |
| POST | `/api/assemble` | 组卷 `{count, knowledge_points?, difficulties?, seed?}` |
| POST | `/api/attempts` | 提交作答 `{student_id, question_id, given_answer}`（**服务端判分**） |
| GET | `/api/report/<student_id>` | 学情报告 |
| POST | `/api/retry` | 错题重练 `{student_id, count?, seed?}` |
| POST | `/api/personalized` | 个性化组题 `{student_id, count, seed?}` |

出错时返回 `{"error": "..."}`，状态码 400（参数）/ 404（不存在）/ 422（业务约束不满足）。

## 题库格式

`data/questions.json` 为 Question 对象数组（当前内置 13 道数学选择题，覆盖 3 个知识点、难度 1~5）：

```json
{
  "id": "q-001",
  "subject": "math",
  "stem": "方程 x^2 - 5x + 6 = 0 的两根之和是？",
  "options": ["A. 5", "B. -5", "C. 6", "D. -6"],
  "answer": "A",
  "knowledge_point": "一元二次方程-韦达定理",
  "difficulty": 2
}
```

完整 schema（含 Paper / Attempt / LearningReport）见 [AGENT.md](AGENT.md) 第 6 节。

## 项目结构

```
├── AGENT.md            # 开发协作规范与 schema（唯一事实来源）
├── CLAUDE.md           # AI 入口引导
├── README.md           # 本文件（面向使用者）
├── data/               # JSON 题库与答题记录（serve 生成的 *.db 不入库）
├── src/
│   ├── models.py       # 数据模型（dataclasses）
│   ├── repository.py   # JSON 读写（IO 层）
│   ├── assemble.py     # 组题逻辑（纯函数）
│   ├── analytics.py    # 学情分析逻辑（纯函数）
│   ├── llm.py          # LLM 生成/标注（prompt 与解析为纯函数）
│   ├── db.py           # SQLite 持久化（IO 层）
│   ├── web.py          # Web API 与简单界面
│   └── cli.py          # 命令行入口
└── tests/              # pytest 测试
```

## 开发

```bash
pytest -q        # 运行全部测试
```

- 业务逻辑（assemble/analytics）为纯函数，与 IO（repository/cli）严格分离
- 每个新功能必须附带 pytest 测试
- 修改 schema / 目录结构 / 技术栈须同步更新 AGENT.md（详见其第 8、9 节）

## 路线图

- [x] **M1**：题库 JSON 存储 + 规则组题 CLI（2026-07-25 完成，v_1）
- [x] **M2**：学情分析 CLI（读答题记录 → 输出掌握度报告）（2026-07-26 完成，v_2）
- [x] **M3**：组题策略升级（错题重练、按薄弱点个性化出题）（2026-07-26 完成，v_3）
- [x] **M4**：接入 LLM 生成题目 / 自动标注知识点（2026-07-26 完成，v_4）
- [x] **M5**：Web API 与简单界面、SQLite 数据库持久化（2026-07-26 完成，v_5）
- [x] **v_6**：LLM 供应商切换为 DeepSeek（deepseek-v4-flash，密钥走 `.env`）（2026-07-26 完成）
- [x] **v_7**：LLM 供应商可配置（anthropic/openai 双协议，改 `.env` 零代码换模型）（2026-07-26 完成）

M1~M5 全部完成。
