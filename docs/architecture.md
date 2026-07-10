# peakzig 架构

## 目标边界

peakzig 聚焦策略选股、智能问股与交易风控，并保留支撑这些工作流的页面设置能力。迁移保留原有策略行为和 UI 视觉，重构重点放在命名空间、启动生命周期与路由边界。

```mermaid
flowchart LR
  UI[React UI] --> ASK[/api/v1/agent]
  UI --> SCREEN[/api/v1/alphasift]
  UI --> CONTEXT[/api/v1/opportunity-radar]
  UI --> SETTINGS[/api/v1/system]
  UI --> DS[/api/v1/data-sources]
  UI --> RISK[/api/v1/discipline]
  ASK --> AGENT[Ask-stock Agent]
  SCREEN --> SVC[Screening Service]
  SVC --> AGENT
  AGENT --> PROVIDERS[Market and news providers]
  SVC --> PROVIDERS
  AGENT --> LLM[Codex CLI or LiteLLM]
  SETTINGS --> LLM
  SETTINGS --> NOTICE[Notification channels]
  DS --> PROVIDERS
  DS --> DB
  RISK --> AGENT
  RISK --> RULES[Deterministic discipline rules]
  RISK --> DB
  SVC --> DB[(SQLite)]
  AGENT --> DB
```

## 分层

| 层 | 目录 | 职责 |
| --- | --- | --- |
| 应用入口 | `peakzig/app.py` | 生命周期、CORS、中间件、静态 UI |
| 路由边界 | `peakzig/routes.py` | 暴露问股、选股、交易风控和必要支撑接口 |
| API | `peakzig/api/` | HTTP schema、鉴权、参数与响应契约 |
| 业务内核 | `peakzig/core/` | Agent、选股编排、LLM、存储和研究逻辑 |
| 数据源 | `peakzig/providers/` | 行情、资金、新闻等多源 fallback |
| 数据源观测 | `peakzig/core/services/provider_call_history.py` | 异步持久化脱敏的调用结果、耗时与 fallback 链路 |
| 前端 | `web/` | 延续原 UI 视觉，承载选股、问股、交易风控与设置路由 |
| 通知适配 | `peakzig/bot/` | 问股手动通知所需的消息协议与平台适配 |

## 数据源配置与调用历史

设置页的数据源分类统一维护行情、新闻搜索、优先级、缓存和调用历史保留策略。每次已埋点的数据源调用会记录成功、失败或空结果、耗时、记录数、缓存命中及降级方向；错误信息在进入 SQLite 前再次脱敏，API 不返回任何 Token 或 API Key。

调用历史由有界后台队列写入 SQLite。队列或数据库异常不会阻塞选股和问股主流程，服务停止时会先关闭任务入口，再尽量排空待写记录。

## 交易风控与报告模板

交易风控页面只接收股票代码、板块题材、持有周期和当前情绪状态。`POST /api/v1/discipline/analyze` 强制进入 Agent 分析链路并关闭通知，复用行情、K 线、技术指标、资讯搜索与风险 Agent；当前版本的报告模板通过上下文注入 Decision Agent，要求它按启用章节填充标准决策字段。

Agent 结果不会直接成为交易结论。`TradingRiskAnalysisService` 将其归一为入场、止损、止盈和仓位候选，结合 A 股早盘/午后/盘前盘后及当日涨跌幅生成时点动作，再交给确定性纪律服务检查账户风险、盈亏比、组合暴露、交易频率、回撤和用户情绪。最终评分按模板中启用章节及权重计算，只有模型买入、入场信号确认、交易时点允许、纪律未阻断、允许仓位大于零且达到买入分数线时，报告才会给出“可以买”。

`GET/PUT /api/v1/discipline/risk-template` 管理版本化模板。每次分析和交易计划保留模板版本与报告总分，便于复盘和审计。

## 后续重构顺序

1. 将 `core/services/alphasift_service.py` 按候选获取、策略复核、问股复核和结果组装继续拆分。
2. 将 Agent 工具的数据源访问收敛为 provider protocol，减少工具对全局 Config 的直接依赖。
3. 将筛选历史从通用分析历史表迁移为独立 repository，并提供显式 schema migration。
4. 对问股与选股共用的单股研究结果建立统一领域模型，消除前端字段兼容分支。
