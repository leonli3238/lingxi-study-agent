# CLAUDE.md

本项目的唯一事实来源是 **[AGENT.md](AGENT.md)**。任何任务开始前必须先完整阅读 AGENT.md，并确认任务属于其第 3 节「当前阶段范围」。本文件只做入口引导，不重复其内容。

## 关键规则（详见 AGENT.md 第 9 节）

1. 一次只完成一个小任务，不要顺手实现路线图后续阶段的功能
2. 改动数据模型 / 目录结构 / 技术栈时，必须在同一次提交中同步更新 AGENT.md 对应小节
3. 不引入 AGENT.md 第 4 节未声明的第三方依赖
4. 业务逻辑（assemble / analytics）必须是纯函数，与 IO（repository / cli）严格分离
5. 每个新功能必须附带 pytest 测试
6. 拿不准的需求，先列出假设再继续，不要静默猜测

## 常用命令

```bash
source .venv/Scripts/activate    # Windows Git Bash（Linux/macOS: source .venv/bin/activate）
pip install -r requirements.txt
pytest -q                        # 运行全部测试
python -m src.cli --help         # CLI 入口
```

## 注意事项

- 本机为 Windows：所有文件读写显式 `encoding="utf-8"`，JSON 写出用 `ensure_ascii=False`
- 数据文件位于 `data/`（题库 questions.json）；schema 以 AGENT.md 第 6 节为准
