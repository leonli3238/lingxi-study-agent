# 灵犀学伴 — 智能组题与学情分析 Agent

面向 K12/培训场景的命令行 Agent：根据「知识点 + 难度 + 题量」约束从 JSON 题库自动组卷；后续将基于学生答题记录输出学情分析报告。

> 开发协作规范与数据 schema 以 [AGENT.md](AGENT.md) 为唯一事实来源；本 README 面向使用者，每次版本更新时同步维护。

**当前版本：M1（规则组题）已完成**（2026-07-25）

## 功能特性

- JSON 文件题库（[data/questions.json](data/questions.json)），零数据库依赖
- 按约束组卷：
  - 题量 `--count`
  - 知识点 `--knowledge-point`（可多选，**每个指定知识点保证至少出 1 题**）
  - 难度白名单 `--difficulty`（1 易 ~ 5 难，可多选）
- `--seed` 随机种子：同 seed 组卷结果完全一致，可复现、可测试
- 默认打印人类可读试卷（含末尾答案表）；`--out` 可另存为试卷 JSON
- 约束不可满足时友好报错（指明缺哪个知识点、共缺几题），exit code 为 1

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
├── data/               # JSON 题库
├── src/
│   ├── models.py       # 数据模型（dataclasses）
│   ├── repository.py   # JSON 读写（IO 层）
│   ├── assemble.py     # 组题逻辑（纯函数）
│   └── cli.py          # 命令行入口
└── tests/              # pytest 测试（31 个用例）
```

## 开发

```bash
pytest -q        # 运行全部测试
```

- 业务逻辑（assemble）为纯函数，与 IO（repository/cli）严格分离
- 每个新功能必须附带 pytest 测试
- 修改 schema / 目录结构 / 技术栈须同步更新 AGENT.md（详见其第 8、9 节）

## 路线图

- [x] **M1**：题库 JSON 存储 + 规则组题 CLI（2026-07-25 完成）
- [ ] **M2**（当前）：学情分析 CLI（读答题记录 → 输出掌握度报告）
- [ ] **M3**：组题策略升级（错题重练、按薄弱点个性化出题）
- [ ] **M4**：接入 LLM 生成题目 / 自动标注知识点
- [ ] **M5**：Web API 与简单界面、数据库持久化
