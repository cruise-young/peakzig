# peakzig

peakzig 是从 plutus 中抽取出的本地投研项目，聚焦两条工作流：

- **选股**：AlphaSift 初筛、策略复核、逐股问股决策、仓位与止盈止损建议、历史与复盘。
- **问股**：本地 Codex CLI 或 API Key 驱动的 Agent，调用行情、K 线、新闻、基本面和技术分析工具。
- **设置**：在页面内管理 AI 模型、通知渠道、系统参数和 Agent 运行方式。

UI 延续 plutus 当前的视觉系统、个股详情弹窗和交互方式，导航保留选股、问股和设置三个入口。

## 目录

```text
peakzig/
  peakzig/
    api/          # 已迁移的 FastAPI endpoint 与 schema
    core/         # Agent、选股、存储、LLM 与研究服务
    providers/    # 行情与资讯数据源适配器
    app.py        # 聚焦问股/选股的应用工厂
    routes.py     # 最小 API 路由聚合
  web/            # React + TypeScript + Vite UI
  strategies/     # 问股技能定义
  tests/          # 后端回归测试
```

## 本地启动

```bash
cd peakzig
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
npm --prefix web ci
npm --prefix web run build
.venv/bin/python server.py
```

默认地址：`http://127.0.0.1:8001`

本地 Codex CLI 模式要求 `codex` 命令可执行并已登录。API Key 模式可在 `.env` 中配置 DeepSeek 或 OpenAI。

## 架构原则

- peakzig 不导入原 plutus 工作区，迁移后的代码与数据目录均独立。
- 只注册问股、选股、设置及其必要支撑接口；持仓、回测页面、告警和定时大盘复盘不进入应用路由。
- 业务内核先保持行为兼容，再按 `api -> application/core -> providers` 边界继续拆小服务。
- `.env`、数据库、日志和构建产物不进入 Git。
