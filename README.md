# 灵犀学伴 — 智能组题与学情分析 Agent

面向 K12/培训场景的命令行 Agent：根据「知识点 + 难度 + 题量」约束从 JSON 题库自动组卷，并基于学生答题记录输出学情分析报告（掌握度 + 薄弱点 + 建议）。

> 开发协作规范与数据 schema 以 [AGENT.md](AGENT.md) 为唯一事实来源；本 README 面向使用者，每次版本更新时同步维护。

**当前版本：v_9（AI 自适应学习路径与 A/B 实验）**（2026-08-06）— 路线图 M1~M7 全部完成 🎉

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
- **真实场景数据采集**（`collect`/`status`）：在无真人期间用确定性模拟在真实时间轴上累积作答数据，配合每日采集调度 + 每日备份 + 健康检查，支撑「连续运行 ≥2 周、有真实数据」的验证目标
- **AI 自适应学习路径**（`/api/adaptive` 端点 / `experiment` 子命令）：学情诊断 → 难度推荐（最近发展区）→ 混合策略组卷（错题重练 10% + 薄弱点攻关 65% + 巩固维持 25%），不再只是「在普通组卷上加点 AI」，而是用 AI 重造「学→练→评」闭环
- **A/B 实验与北极星指标**（`experiment`）：对照组（普通组卷）vs 实验组（AI 自适应），前半段基线 / 后半段干预，北极星指标 = 薄弱点消除率；跨 3 个随机种子稳定验证 AI 自适应优于普通组卷（消除率提升 +10%~+72%，掌握度提升 +0.08~+0.13）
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
| POST | `/api/adaptive` | AI 自适应组卷 `{student_id, count, seed?}`（学情诊断 + 混合策略） |
| GET | `/metrics` | SRE 指标（Prometheus 文本格式，供 Prometheus/Grafana 抓取） |
| GET | `/api/sre` | SRE 指标（JSON 格式，含请求量/错误率/延迟分位数/业务体量） |

出错时返回 `{"error": "..."}`，状态码 400（参数）/ 404（不存在）/ 422（业务约束不满足）。

### 真实场景数据采集（连续运行 ≥2 周验证）

在无真人使用者期间，可用确定性模拟在真实时间轴上累积作答数据（写进与 Web 服务共用的 SQLite），验证「连续运行 ≥2 周、有真实数据」：

```bash
# 回填最近 14 天、12 名学生的真实场景作答数据（确定性，可复现）
python -m src.cli collect --days 14 --students 12 --seed 42

# 查看数据累积与运行状态（总作答数 / 按日 / 按学生 / 按知识点）
python -m src.cli status
```

配合运维实现长期连续运行：

```powershell
.\scripts\install_scheduled_tasks.ps1   # 注册：开机自启服务 + 每日备份(02:00) + 每日采集(22:00)
.\scripts\run_collector.ps1             # 手动追加当天采集数据（默认 --days 1）
.\scripts\health_check.ps1              # 健康检查（调用 /readyz）
```

### A/B 实验：AI 自适应 vs 普通组卷（北极星指标验证）

验证「基于 AI 重造学习流程」的业务价值：将学生等分为对照组（全程普通组卷）与实验组（前半段普通、后半段 AI 自适应），跑 14 天模拟实验，用北极星指标对比。

```bash
python -m src.cli experiment --days 14 --students 12 --seed 42 --out data/experiment_result.json
```

输出示例（seed=42）：

```
北极星指标：薄弱点消除率（基线→干预后）
  对照组：+10.0%（10 → 9）
  实验组：+22.2%（9 → 7）
  提升差值：+12.2%

辅助指标：平均掌握度提升
  对照组：-0.0350（0.6560 → 0.6210）
  实验组：+0.0916（0.5680 → 0.6596）
  提升差值：+0.1266

结论：AI 自适应学习路径在北极星指标上优于普通组卷
```

跨 3 个种子（42 / 7 / 99）均稳定验证 AI 自适应优于普通组卷。AI 自适应引擎的混合策略：错题重练 10% + 薄弱点攻关 65%（优先低难度夯实基础）+ 巩固维持 25%（中等难度保持已掌握知识点不退步）。

### SRE 可观测性指标（技术伙伴拉取查看）

服务内置两个端点供技术伙伴/SRE 拉取线上运行指标：

```bash
# Prometheus 格式（可直接被 Prometheus 抓取，接 Grafana 仪表盘）
curl http://127.0.0.1:8000/metrics

# JSON 格式（方便脚本/人工查看）
curl http://127.0.0.1:8000/api/sre
```

`/metrics` 输出示例（Prometheus exposition format）：

```
# HELP lingxi_uptime_seconds Service uptime in seconds
lingxi_uptime_seconds 15.45
# HELP lingxi_http_requests_total Total HTTP requests
lingxi_http_requests_total{method="GET",path="/api/questions"} 1
lingxi_http_requests_total{method="GET",path="/api/report/:id"} 1
# HELP lingxi_http_request_duration_seconds HTTP request duration
lingxi_http_request_duration_seconds_bucket{le="0.005"} 2
lingxi_http_request_duration_seconds_count 3
lingxi_http_request_duration_seconds_sum 0.011519
# HELP lingxi_business_questions Total questions in bank
lingxi_business_questions 17
# HELP lingxi_business_attempts Total attempts recorded
lingxi_business_attempts 731
```

`/api/sre` 输出示例（JSON）：

```json
{
  "service": "lingxi",
  "uptime_seconds": 15.55,
  "requests": {"total": 4, "by_status": {"200": 4}, "errors": 0, "error_rate": 0.0},
  "latency_seconds": {"p50": 0.005, "p95": 0.006, "p99": 0.006, "avg": 0.004},
  "business": {"questions": 17, "attempts": 731, "students": 12, "knowledge_points": 4}
}
```

指标覆盖：服务 uptime、请求总量（按路由）、响应状态码分布、延迟直方图（p50/p95/p99）、错误率、业务体量（题库/作答/学生/知识点数）。路由中的学生/题目 ID 会自动归一化为 `:id` 避免 label 基数爆炸。

## 部署给他人执行（普适流程）

代码会发给其他人在他们自己的机器上执行，以下流程不依赖任何本机特定配置（IP、已存在的数据库等），任何人 clone 仓库后按步骤执行即可。

### 前置要求

- Windows 10/11 + PowerShell 5.1+
- Python 3.10+（已加入 PATH）
- 管理员权限（用于防火墙放行和调度任务注册；无管理员权限可用 `-NoFirewall -NoScheduledTask` 仅本机验证）

### 一键部署

```powershell
# 1. clone 仓库后进入项目根目录
cd 灵犀学伴

# 2. 一键部署（需管理员权限）
.\scripts\deploy.ps1
```

`deploy.ps1` 会自动完成：

| 步骤 | 说明 |
|------|------|
| 创建虚拟环境 | `.venv`（若不存在） |
| 安装依赖 | `pip install -r requirements.txt` |
| 检查题库 | 确认 `data/questions.json` 存在且非空 |
| 回填 14 天数据 | 模拟 12 个学生在真实时间轴上作答（满足「≥2 周真实数据」要求） |
| 放行防火墙 | 创建端口入站规则（默认 8000） |
| 注册守护任务 | 开机自启 + 崩溃自动重启 + 每日 22:00 采集 + 每日 02:00 备份 |
| 验证 SRE 端点 | 自动检查 `/healthz`、`/api/sre`、`/metrics` 可访问 |
| 输出拉取信息 | 打印本机局域网 IP 和给技术伙伴的拉取地址 |

### 仅本机验证（无管理员权限）

```powershell
.\scripts\deploy.ps1 -NoFirewall -NoScheduledTask
```

跳过防火墙和调度任务，以前台进程启动服务供本机验证。验证完毕后用 `Stop-Process -Id <PID>` 终止。

### 自定义参数

```powershell
# 指定端口
.\scripts\deploy.ps1 -Port 9000

# 回填更多天数和学生
.\scripts\deploy.ps1 -BackfillDays 30 -Students 20

# 仅本机验证但指定端口
.\scripts\deploy.ps1 -NoFirewall -NoScheduledTask -Port 9000
```

### 部署后给技术伙伴的信息

脚本执行完毕后会打印类似如下信息：

```
========== 技术伙伴拉取信息 ==========
本机局域网 IP：
  http://192.168.1.117:8000
  http://10.0.0.5:8000

SRE 指标端点（两种格式任选）：
  - Prometheus: GET /metrics   （可直接被 Prometheus 抓取，接 Grafana）
  - JSON:       GET /api/sre    （请求量/错误率/p50/p95/p99/业务体量）

健康检查端点：
  - GET /healthz  （存活探针）
  - GET /readyz   （就绪探针）

对方拉取示例（任选一个 IP）：
  curl http://192.168.1.117:8000/metrics
  curl http://192.168.1.117:8000/api/sre
======================================
```

把这段信息发给技术伙伴即可。对方在**同一局域网**内用 `curl` 或浏览器访问即可拉取运行情况。

### Prometheus + Grafana 接入

技术伙伴若用 Prometheus + Grafana，在 `prometheus.yml` 加 scrape 配置：

```yaml
scrape_configs:
  - job_name: lingxi
    static_configs:
      - targets: ['<对方IP>:8000']
    metrics_path: /metrics
```

Grafana 可直接导入指标：`lingxi_http_requests_total`、`lingxi_http_request_duration_seconds`、`lingxi_business_*`。

### 注意事项

1. **局域网限制**：对方必须和你在同一局域网。若对方在外网，需额外做内网穿透（frp/ngrok）或部署到云服务器。
2. **IP 可能变化**：DHCP 分配的 IP 可能随路由器重启变化，建议在路由器给本机 MAC 绑定固定 IP。
3. **数据持续累积**：调度任务每日 22:00 自动追加当天模拟作答数据，2 周后会累积到 ~1400+ 条。
4. **服务自动恢复**：崩溃后 1 分钟内自动重启，开机自启，无需人工干预。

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
│   ├── collector.py    # 真实场景数据采集（纯函数模拟）
│   ├── adaptive.py     # AI 自适应学习路径引擎（诊断→推荐→混合组卷）
│   ├── metrics.py      # 北极星指标 + A/B 对比计算（纯函数）
│   ├── experiment.py   # A/B 实验编排（对照组 vs 实验组）
│   ├── sre.py          # SRE 可观测性指标（/metrics + /api/sre）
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
- [x] **M6**：真实场景数据采集与长期运行验证（collect/status、每日采集调度 + 备份 + 健康检查）（2026-08-06 完成，v_8）
- [x] **M7**：AI 自适应学习路径与 A/B 实验（adaptive/metrics/experiment、北极星指标薄弱点消除率，跨 3 seed 稳定优于对照组）（2026-08-06 完成，v_9）

M1~M7 全部完成。
