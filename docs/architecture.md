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
  RISK --> FUSION[Multi-dimension fusion]
  AGENT --> FUSION
  FUSION --> RULES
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

交易风控页面只接收股票代码、板块题材、持有周期和当前情绪状态。页面提交异步风控请求后展示阶段进度和中断入口，请求、状态、结果及来源快照独立持久化并按每页 10 条查询。服务重启后，缺少运行时任务的未完成记录会归档为 `interrupted`；中断状态优先于迟到的 Agent 完成结果。

分析链路复用行情、K 线、技术指标、资讯搜索与风险 Agent。最新资讯在 Agent 启动前检索，并作为 `news_context` 注入本次输入；事后持久化复用同一批检索结果，避免“报告有历史资讯但本次决策未使用”的歧义。报告模板通过上下文注入 Decision Agent，要求它按启用章节填充标准决策字段。

Agent 结果不会直接成为交易结论。`TradingRiskAnalysisService` 将其归一为入场、止损、止盈和仓位候选，结合 A 股早盘/午后/盘前盘后及当日涨跌幅生成时点动作，再交给确定性纪律服务检查账户风险、盈亏比、组合暴露、交易频率、回撤和用户情绪。最终评分按模板中启用章节及权重计算，只有模型买入、入场信号确认、交易时点允许、纪律未阻断、允许仓位大于零且达到买入分数线时，报告才会给出“可以买”。

`GET/PUT /api/v1/discipline/risk-template` 管理版本化模板。每次分析和交易计划保留模板版本与报告总分，便于复盘和审计。完整报告可通过请求记录导出 Markdown 或在浏览器生成 PNG；飞书通知由独立字段清单生成精简 Markdown，字段启用状态和显示标题均由同一版本化模板管理。

### 多维研究融合

交易风控 Agent 额外输出技术面、基本面、估值、资金面、市场情绪、护城河、商业模式、行业景气和产业链九维 `decision_matrix`。模板为每个维度配置牛市、震荡和熊市权重，以及最低证据覆盖率。

`TradingDecisionFusionService` 不接受模型直接给出的最终仓位或最终许可。它将缺失维度固定在 50 分、0 置信，按数据状态折扣有效分，重新计算权重、覆盖率、严重冲突和风险确认状态。交易风控总分与九维研究分取较谨慎值，再进入时点和纪律闸门。

九个维度共享一份固定问题合同，共 54 项。技术面负责当前价、均线、MACD、量价换手、支撑压力、入场信号和目标止损；基本面负责收入利润、ROE、现金流、资产负债和业绩展望；其余问题覆盖估值、资金持续性、板块热度、催化兑现与市场分歧、护城河、商业模式、行业周期与海外联动、上下游供需及外部限制。Agent 必须为每个问题输出答案、数值、比较标准、推导逻辑、证据、来源和状态。无法取得数据时保留问题并记录不可得原因，不允许用常识补数；任一必答问题或关键证据未核验都会进入研究闸门原因。

页面以单张九维决策表作为报告主体。用户最终只补充买入时间、执行仓位、最终买入原因和自定止盈止损。创建执行计划时，`decision_matrix_snapshot`、最终决策和 `user_execution` 一起进入交易计划 `metadata.source_payload`，随后再由版本化纪律规则计算价格结构、盈亏比、风险预算和组合额度。研究闸门未通过的计划以低数据质量留痕并被阻断，不会变成可确认买入计划。

日线 K 线是交易风控的必需输入。风控请求会把强制刷新传到行情流水线；若复用本地持久化 K 线，则责任链从分析输入块恢复其可用状态。日线缺失或抓取失败会触发 `daily_data_required` 硬闸门。新闻搜索保留配置化搜索源优先级，并在 A 股搜索源全部失败时回退到 AkShare 个股新闻。

完整学习、差异和公式见 [ai-investment-analysis 整合说明](./ai-investment-analysis-integration.md)。

## 后续重构顺序

1. 将 `core/services/alphasift_service.py` 按候选获取、策略复核、问股复核和结果组装继续拆分。
2. 将 Agent 工具的数据源访问收敛为 provider protocol，减少工具对全局 Config 的直接依赖。
3. 将筛选历史从通用分析历史表迁移为独立 repository，并提供显式 schema migration。
4. 对问股与选股共用的单股研究结果建立统一领域模型，消除前端字段兼容分支。
