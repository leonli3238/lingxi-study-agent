AGENT.md — 智能组题与学情分析 Agent
本文件是 AI 助手参与本项目的唯一事实来源（Single Source of Truth）。AI 每次开始工作前必须先阅读本文件；任何与本文件冲突的实现都应先修正实现或更新本文件。
1. 项目定位
一个面向 K12/培训场景的命令行 Agent：根据约束条件自动组题（组卷），并基于学生答题记录输出学情分析报告。
当前处于早期阶段，优先把核心领域逻辑做扎实，工程化（数据库、Web、LLM）后置。
2. 领域术语表（统一用词）
术语	英文/代码命名	含义
题目	Question	一道可作答的题，包含题干、选项、答案、所属知识点、难度
知识点	KnowledgePoint	学科知识的最小组织单元（如"一元二次方程-求根公式"），树形结构
组题/组卷	assemble / Paper	按约束（知识点覆盖、难度分布、题量）从题库抽题生成试卷
答题记录	Attempt	某学生对某题的一次作答及正误
掌握度	mastery	0~1 数值，由答题记录按知识点聚合得出
学情报告	LearningReport	某学生的知识点掌握度总览 + 薄弱点 + 建议
3. 当前阶段范围（护栏）
要做
●JSON 文件作为题库与答题记录存储
●基于规则的组题：按「知识点 + 难度 + 题量」约束抽题；错题重练；薄弱点个性化组题
●学情分析：按知识点统计正确率 → 计算掌握度 → 分级（薄弱/一般/掌握）
●CLI 交互入口
●LLM 生成题目 / 自动标注知识点（M4，用户已明确要求）
●Web API 与简单界面、数据库持久化（M5，用户已明确要求）
●真实场景数据采集与长期运行验证（M6，用户已明确要求）：无真人期用确定性模拟在真实时间轴上累积作答数据，验证「连续运行 ≥2 周、有真实数据」
●AI 自适应学习路径与 A/B 实验（M7，用户已明确要求）：基于学情诊断动态调整难度与题型配比，用北极星指标（薄弱点消除率）+ A/B 对比验证「基于 AI 重造学习流程」的业务价值
明确不做（除非用户明确要求，否则不要实现）
●不做用户系统、权限、多租户
●不引入重型框架（Web 层用标准库或轻量框架）
4. 技术栈
●Python 3.11+
●数据模型：dataclasses（必要时可升级为 pydantic，但需先更新本文件）
●测试：pytest
●依赖管理：requirements.txt
●存储：JSON 文件（data/ 目录）
●LLM：供应商可配置（v_7 起，仅 generate/tag 命令需要）。llm.py 内置两种协议客户端：anthropic（anthropic SDK）与 openai 兼容（标准库 urllib 实现 /chat/completions，不引入 openai 依赖）。在项目根目录 .env 配置 LLM_PROTOCOL / LLM_API_KEY / LLM_MODEL / LLM_BASE_URL 即可换模型，零代码改动；旧 DEEPSEEK_* 变量名向后兼容。.env 不入库，模板见 .env.example。测试一律用 stub，不真实调用
●Web：标准库 http.server（M5；不引入 Web 框架）
●数据库：标准库 sqlite3（M5；无 ORM。CLI 命令仍用 JSON；serve 命令用 SQLite，启动时从 JSON 导入初始化）
5. 目录结构约定

.
├── AGENT.md            # 本文件
├── CLAUDE.md           # AI 入口引导（指向本文件，不重复内容）
├── README.md           # 面向使用者的项目说明（版本更新时必须同步，见第 9 节规则 6）
├── .gitignore
├── .env                # LLM API 配置（协议/密钥/模型/端点，不入库；模板见 .env.example）
├── .env.example        # .env 模板
├── requirements.txt    # 第三方依赖（pytest、anthropic）
├── pyproject.toml      # 仅 pytest 配置（testpaths/pythonpath），依赖仍归 requirements.txt
├── data/               # JSON 数据（题库 questions.json、答题记录 attempts.json）
├── src/
│   ├── models.py       # 数据模型（第 6 节的代码实现）
│   ├── repository.py   # JSON 读写（IO 层，不含业务逻辑）
│   ├── assemble.py     # 组题逻辑（纯函数）
│   ├── analytics.py    # 学情分析逻辑（纯函数）
│   ├── llm.py          # LLM 生成题目/标注知识点（prompt 构造与解析为纯函数，调用为 IO）
│   ├── db.py           # SQLite 持久化（IO 层，M5）
│   ├── collector.py    # 真实场景数据采集（纯函数模拟；写同一 SQLite，M6）
│   ├── adaptive.py     # AI 自适应学习路径引擎（学情诊断 → 难度推荐 → 混合策略组卷，M7）
│   ├── metrics.py      # 北极星指标 + A/B 对比计算（纯函数，M7）
│   ├── experiment.py   # A/B 实验编排（对照组 vs 实验组，基线→干预，M7）
│   ├── sre.py          # SRE 可观测性指标收集与导出（/metrics Prometheus + /api/sre JSON）
│   ├── web.py          # Web API 与简单界面（route() 可脱离 HTTP 单测，M5）
│   └── cli.py          # 命令行入口（只做参数解析与打印）
└── tests/              # pytest，目录结构与 src 对应

原则：业务逻辑（assemble/analytics）与 IO（repository/cli）严格分离，逻辑层必须是可单测的纯函数。
6. 核心数据模型（Schema 锚点）
Question

{
  "id": "q-001",
  "subject": "math",
  "stem": "方程 x^2 - 5x + 6 = 0 的两根之和是？",
  "options": ["A. 5", "B. -5", "C. 6", "D. -6"],
  "answer": "A",
  "knowledge_point": "一元二次方程-韦达定理",
  "difficulty": 2
}

●difficulty：1（易）~5（难）整数
●选择题先行，填空/简答后续迭代再扩展
Paper（组题输出）

{
  "title": "自动组卷",
  "questions": [ /* Question 对象数组 */ ]
}

Attempt

{
  "student_id": "s-001",
  "question_id": "q-001",
  "given_answer": "B",
  "correct": false,
  "timestamp": "2026-07-25T10:00:00"
}

LearningReport（输出）

{
  "student_id": "s-001",
  "points": [
    {"knowledge_point": "一元二次方程-韦达定理", "total": 4, "correct": 1, "mastery": 0.25, "level": "薄弱"}
  ],
  "weak_points": ["一元二次方程-韦达定理"],
  "suggestions": ["建议针对「一元二次方程-韦达定理」加强练习"]
}

●掌握度分级约定：mastery < 0.6 → 薄弱；0.6~0.8 → 一般；≥ 0.8 → 掌握
修改以上任何 schema 时，必须同步修改本节与 models.py 及对应测试。
7. 开发命令

python -m venv .venv && source .venv/bin/activate   # Windows Git Bash: source .venv/Scripts/activate
pip install -r requirements.txt
pytest -q                # 运行测试
python -m src.cli --help # CLI 入口
python -m src.cli assemble --count 5 --seed 42  # 组卷示例（--knowledge-point/--difficulty 可重复指定）
python -m src.cli report --student s-001        # 学情报告示例（--attempts/--out 可选）
python -m src.cli retry --student s-001         # 错题重练（--count 可选，默认全部错题）
python -m src.cli personalized --student s-001 --count 5  # 薄弱点个性化组题
python -m src.cli generate --knowledge-point 一元二次方程-韦达定理 --difficulty 3 --count 2  # LLM 生成题目（需 .env 配置 LLM_API_KEY）
python -m src.cli tag --stem "方程 x^2-5x+6=0 的两根之和是？"  # LLM 标注知识点
python -m src.cli serve --port 8000             # 启动 Web API 与界面（SQLite 持久化）
python -m src.cli collect --days 14 --students 12 --seed 42  # 回填 N 天真实场景数据
python -m src.cli status --db data\lingxi.db    # 查看数据累积与运行状态
python -m src.cli experiment --days 14 --students 12 --seed 42  # A/B 实验：普通组卷 vs AI 自适应，输出北极星指标对比
.\scripts\run_collector.ps1                     # 每日追加当天采集（调度任务调用）

8. 编码规范
●全部公开函数加类型注解
●业务逻辑写纯函数，不依赖文件系统/全局状态
●每个新功能必须附带 pytest 测试，先写或同时写测试
●命名统一使用第 2 节术语表的英文命名
●不引入本文件第 4 节未声明的第三方依赖；确需引入时先说明理由并更新本文件
9. 与 AI 的协作规则
1.开始任何任务前先读本文件，确认任务属于「当前阶段范围」
2.一次只完成一个小任务（一个函数/一个命令/一个测试集），不要顺手实现路线图后续阶段的功能
3.改动数据模型、目录结构、技术栈时，必须在同一次提交中更新本文件对应小节
4.拿不准的需求，先在回复中列出假设再继续，不要静默猜测
5.完成后简要说明：改了哪些文件、如何验证（命令）
6.每次更新版本（第 10 节里程碑状态变化、功能新增或用法变化）时，必须在同一次提交中同步更新 README.md（功能特性、用法示例、路线图状态）
7.版本发布规范：仓库为 https://github.com/leonli3238/lingxi-study-agent；每次版本更新推送后打 annotated tag，命名为 v_x（x 为第几版，递增整数，如 v_1、v_2），并 push 该 tag 到远程
10. 迭代路线图
●M1（已完成 2026-07-25）：题库 JSON 存储 + 规则组题 CLI（按知识点/难度/题量）
●M2（已完成 2026-07-26）：学情分析 CLI（读答题记录 → 输出 LearningReport）
●M3（已完成 2026-07-26）：组题策略升级（错题重练 retry、按学生薄弱点个性化出题 personalized）
●M4（已完成 2026-07-26）：接入 LLM 生成题目（generate）/ 自动标注知识点（tag）
●M5（已完成 2026-07-26）：Web API 与简单界面（serve）、SQLite 数据库持久化
●v_6（已完成 2026-07-26）：LLM 供应商切换为 DeepSeek（deepseek-v4-flash，密钥走 .env）
●v_7（已完成 2026-07-26）：LLM 供应商可配置（anthropic/openai 双协议，.env 切换零代码改动）
●M6（已完成 2026-08-06）：真实场景数据采集与长期运行验证（collect/status 子命令、每日采集调度、2 周真实时间序列数据累积）
●M7（已完成 2026-08-06）：AI 自适应学习路径与 A/B 实验（adaptive/metrics/experiment 三模块、experiment 子命令、/api/adaptive 端点；北极星指标「薄弱点消除率」跨 3 seed 稳定优于对照组 +12%~+72%）
路线图 M1~M7 已全部完成。后续新需求由用户提出后再纳入本节。
每完成一个里程碑，更新本节状态、在第 3 节调整范围护栏，并同步更新 README.md（第 9 节规则 6）。

