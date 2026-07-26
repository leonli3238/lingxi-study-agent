# 功能执行过程说明（HOW_IT_WORKS）

> 面向演示与学习：逐个功能讲清「一条命令从输入到输出，内部经过了哪些步骤、哪些文件」。
> 数据 schema 与协作规范以 [AGENT.md](AGENT.md) 为准；使用方法速查见 [README.md](README.md)。

## 0. 总体架构

```
                 ┌─────────────── 纯函数层（可离线单测，不碰文件/网络）───────────────┐
                 │  assemble.py   组题：约束抽卷 / 错题重练 / 个性化组题                │
                 │  analytics.py  学情：聚合正确率 → 掌握度 → 分级 → 建议               │
                 │  llm.py(部分)  prompt 构造、响应解析与严格校验                       │
                 └──────────────────────────▲───────────────────────────────────┘
                                            │ 传入内存对象（Question/Attempt）
┌── 入口层 ──┐   ┌────────────── IO 层 ─────┴────────────┐
│  cli.py    │──▶│  repository.py  JSON 读写（CLI 用）     │
│  web.py    │──▶│  db.py          SQLite 读写（Web 用）   │
│ (route)    │   │  llm.py(部分)   DeepSeek API 调用       │
└────────────┘   └───────────────────────────────────────┘
```

核心原则：**业务逻辑是纯函数**（输入列表、输出对象，不读文件不发网络请求），
入口层只做「读数据 → 调纯函数 → 打印/写出」的编排。所以每个功能的执行过程都是同一个模式：

> 解析参数 → IO 层加载数据 → 纯函数计算 → 格式化输出（可选写文件）

数据模型（[src/models.py](src/models.py)）：`Question` 题目、`Paper` 试卷、`Attempt` 答题记录、
`LearningReport`/`PointStat` 学情报告。

---

## 1. 规则组卷 `assemble`

```bash
python -m src.cli assemble --count 5 --knowledge-point 一元二次方程-韦达定理 --difficulty 2 --difficulty 3 --seed 42
```

执行过程（[cli.py](src/cli.py) → [repository.py](src/repository.py) → [assemble.py](src/assemble.py)）：

1. **解析参数**：`--knowledge-point`/`--difficulty` 可重复出现，收集为列表
2. **加载题库**：`load_questions()` 读 `data/questions.json`，逐条转成 `Question` 对象（缺字段直接报错）
3. **纯函数 `assemble()` 抽题**，规则依次为：
   1. 校验 `count ≥ 1`；指定了知识点时 `count ≥ 知识点数`（每个知识点至少要放得下 1 题）
   2. 按「知识点白名单 + 难度白名单」过滤候选题
   3. **保底轮**：每个指定的知识点先随机抽 1 题（保证覆盖）；某知识点无题则抛 `InsufficientQuestionsError`，报错信息指明缺哪个知识点
   4. **补足轮**：从剩余候选中随机抽满 `count` 道
   5. 打乱顺序，装入 `Paper`
   - 所有随机操作都用 `random.Random(seed)`：**同 seed 结果完全一致**（可复现、可测试）
4. **输出**：`format_paper()` 渲染为「题目列表 + 末尾答案表」；`--out` 时另存 JSON

## 2. 学情报告 `report`

```bash
python -m src.cli report --student s-001
```

执行过程（[cli.py](src/cli.py) → [repository.py](src/repository.py) → [analytics.py](src/analytics.py)）：

1. **加载**：题库 + 答题记录 `data/attempts.json`（每条含 student_id / question_id / correct）
2. **纯函数 `build_report()` 计算**：
   1. 过滤出该学生的记录；引用了题库不存在的题目 → 数据错误，抛 `ValueError`
   2. 通过 `question_id → knowledge_point` 映射，把每条记录归到知识点，累计「答题数 / 正确数」
   3. 每个知识点算 **掌握度 mastery = 正确数 ÷ 答题数**
   4. 分级（AGENT.md 第 6 节约定）：`< 0.6 薄弱`、`0.6 ~ 0.8 一般`、`≥ 0.8 掌握`
   5. 按掌握度**升序**排列（最薄弱的排最前），薄弱知识点生成建议语句
3. **输出**：表格形式打印；学生无记录时提示「暂无答题记录」而非报错

## 3. 错题重练 `retry`

```bash
python -m src.cli retry --student s-001            # 全部错题
python -m src.cli retry --student s-001 --count 3 --seed 42
```

执行过程（核心在 [assemble.py](src/assemble.py) 的 `assemble_retry()`）：

1. 加载题库 + 答题记录
2. **判定错题**：遍历该学生的记录，对每道题只保留**最近一次**作答结果
   （后出现的记录视为更近）——所以「先做错、后订正对了」不算错题；「先对后又做错」算错题
3. 最近一次为错的题目集合即错题；不指定 `--count` 时全部收录，指定则随机抽取（不足报错）
4. 按题库原顺序稳定输出（避免无谓抖动），装入《错题重练》试卷
5. 学生没有错题时打印「没有错题，无需重练」正常退出（exit 0）

## 4. 个性化组题 `personalized`

```bash
python -m src.cli personalized --student s-001 --count 5 --seed 42
```

执行过程（`assemble_personalized()`，**复用**学情分析结果）：

1. 加载题库 + 答题记录
2. 先调 `build_report()` 拿到该学生的知识点掌握度排名——这就是「组题策略与学情分析打通」的地方
3. 学生无任何记录 → 无法判定薄弱点，报错并提示改用普通 `assemble`
4. **抽题优先级**：
   1. 按掌握度**从低到高**遍历薄弱知识点（< 0.6），每个知识点内随机抽题，直到抽满
   2. 薄弱知识点题量不够时，从其余题目随机补足
5. 打乱顺序输出《个性化练习》

## 5. LLM 生成题目 `generate`（供应商可配置）

```bash
python -m src.cli generate --knowledge-point 一元二次方程-韦达定理 --difficulty 3 --count 2
python -m src.cli generate --knowledge-point 二次函数-图像性质 --difficulty 2 --dry-run   # 只预览
```

执行过程（[llm.py](src/llm.py)，prompt/解析是纯函数，网络调用是 IO）：

1. **读配置**：`load_dotenv()` 读项目根目录 `.env`（`LLM_PROTOCOL` / `LLM_API_KEY` /
   `LLM_MODEL` / `LLM_BASE_URL`，已有同名环境变量优先，旧 `DEEPSEEK_*` 变量名兼容）
2. **按协议创建客户端**（`make_client()`）——**换模型零代码改动**的关键：
   - `LLM_PROTOCOL=anthropic` → `AnthropicChatClient`（anthropic SDK，适配 Anthropic 官方及各家兼容端点）
   - `LLM_PROTOCOL=openai` → `OpenAIChatClient`（标准库 urllib 调 `/chat/completions`，
     不引入 openai 依赖；DeepSeek 官方、通义、Kimi、GLM、本地 Ollama 等通用）
   - 两者实现同一个 `LLMClient` 协议（唯一方法 `complete(prompt, model) → 文本`），
     下游代码对供应商无感知
3. **构造 prompt**（`build_generate_prompt()`，纯函数）：要求按学科/知识点/难度出题，
   **只输出严格 JSON 数组**（stem / options / answer 三字段）
4. **调用 API**（`call_llm()` → `client.complete()`）
5. **解析与严格校验**（`parse_generated_questions()`，纯函数）——**不信任 LLM 输出**：
   - 剥掉可能包裹的 ```json 代码块标记 → `json.loads`
   - 校验：是数组、题数正好等于 `--count`、每题恰好 4 个选项、前缀依次是 `A.` `B.` `C.` `D.`、answer ∈ {A,B,C,D}
   - 任何一条不满足 → 抛 `LLMError`，**整批拒收**，不会把脏数据写进题库
   - **id 由本地分配**：`next_question_id()` 取题库现有最大 `q-XXX` 序号 + 1 顺延，不用 LLM 给的 id
6. **入库**：打印生成的题目；无 `--dry-run` 时 `save_questions()` 整体写回 `data/questions.json`

## 6. LLM 标注知识点 `tag`

```bash
python -m src.cli tag --stem "已知抛物线 y = 2x^2 - 4x + 1，求其对称轴"
```

执行过程：

1. 从题库提取现有知识点去重列表（**候选集封闭**：LLM 只能从中选，不能发明新知识点）
2. `build_tag_prompt()`：候选知识点编号列出，要求 LLM **只回一个编号数字**
3. 调用 API → `parse_tag_response()` 用正则提取第一个数字，校验在候选范围内，映射回知识点名
4. 打印知识点名称。回编号而不是回名称，是为了避免 LLM 复述名称时出现错别字/变体

## 7. Web 服务 `serve`（界面 + REST API + SQLite）

```bash
python -m src.cli serve --port 8000    # 打开 http://127.0.0.1:8000/
```

**启动过程**（[web.py](src/web.py) + [db.py](src/db.py)）：

1. `init_db_from_json()`：连接（不存在则创建）SQLite 库 `data/lingxi.db`，建表后从 JSON 导入——
   题目按 id **覆盖更新**（upsert）；答题记录**仅在空表时导入一次**（避免每次启动重复导入）
2. 启动标准库 `ThreadingHTTPServer`（无 Web 框架），阻塞监听；之后所有读写走 SQLite

**请求处理过程**（每个请求）：

```
浏览器/curl → _Handler（只做 HTTP 收发：读 body、写 JSON 响应）
            → route(conn, method, path, body)   ← 可脱离 HTTP 直接单测的编排层
            → db.py 读数据 → assemble/analytics 纯函数 → 返回 (状态码, payload)
```

各端点做的事：

| 端点 | 过程 |
|---|---|
| `GET /` | 返回内嵌的单页界面（表单 + fetch 调 API） |
| `GET /api/questions` | 读全部题目 |
| `POST /api/assemble` | 校验 count → 调 `assemble()` 纯函数（与 CLI 同一份逻辑） |
| `POST /api/attempts` | **服务端判分**：按 question_id 查标准答案，比对 given_answer 得出 correct 后落库——客户端只提交答案，无法伪造对错 |
| `GET /api/report/<sid>` | 读全部记录 → `build_report()` |
| `POST /api/retry` | `assemble_retry()`（含刚才在网页上做错的题——因为记录已实时入库） |
| `POST /api/personalized` | `assemble_personalized()` |

错误处理约定：参数问题 400、资源不存在 404、业务约束不满足（如题量不足）422，均返回 `{"error": "..."}`。

## 8. 测试如何覆盖这一切

```bash
pytest -q    # 114 个用例，全部离线，约 1 秒
```

- 纯函数层直接喂内存对象断言输出（组题约束、掌握度分级、错题判定、LLM 解析校验的各种坏输入）
- CLI 层调 `main([...])` 断言 stdout/stderr 与 exit code；题库/记录用 `tmp_path` 临时文件构造
- LLM 层用 **stub 客户端**（模拟 anthropic SDK 的 `messages.create` 最小接口）注入，**从不真实调用 API**
- Web 层绕过 HTTP 直接测 `route()`；DB 层用临时 SQLite 文件测读写与导入幂等性

## 9. 演示动线建议（5 分钟）

1. `assemble --count 5 --seed 42` —— 展示约束组卷与可复现性（跑两次结果一样）
2. `report --student s-001` —— 展示掌握度分级与薄弱点
3. `retry` / `personalized` —— 展示数据驱动的针对性练习
4. `generate --dry-run` + `tag` —— 展示 LLM 出题与标注（供应商可配置，改 `.env` 即可换模型；中转端点约需 1 分钟，可提前跑好）
5. `serve` 开浏览器 —— 组卷 → 故意答错 2 题 → 看报告变化 → 错题重练闭环
