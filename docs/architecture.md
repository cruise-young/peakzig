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

多维情报的七类检索最多三路并发。公共 SearXNG 实例失败后进入短期负缓存，避免同一请求反复等待已知不可用实例。交易风控首轮日线请求直接覆盖 Agent 所需历史窗口；强制维度仍有证据缺口时，只复用首轮报告、技术数据、情报和来源执行一次 60 秒轻量结构化补充，不再重新进入股票分析流水线。轻量补充只能填写缺失问题，不能覆盖已有结论或直接改变纪律许可。

Agent 结果不会直接成为交易结论。`TradingRiskAnalysisService` 将其归一为入场、止损、止盈和仓位候选，结合 A 股早盘/午后/盘前盘后及当日涨跌幅生成时点动作，再交给确定性纪律服务检查账户风险、盈亏比、组合暴露、交易频率、回撤和用户情绪。最终评分按模板中启用章节及权重计算，只有模型买入、入场信号确认、交易时点允许、纪律未阻断、允许仓位大于零且达到买入分数线时，报告才会给出“可以买”。

`GET/PUT /api/v1/discipline/risk-template` 管理版本化模板。每次分析和交易计划保留模板版本与报告总分，便于复盘和审计。完整报告可通过请求记录导出 Markdown 或在浏览器生成 PNG；飞书通知由独立字段清单生成精简 Markdown，字段启用状态和显示标题均由同一版本化模板管理。

每次风控结果在 `performance` 中记录准备、首轮分析、初次融合、轻量补充和纪律报告阶段耗时，并在决策来源中保留首轮 LLM 耗时。请求列表使用持久化的开始与完成时间展示端到端耗时。

### 多维研究融合

交易风控 Agent 额外输出技术面、基本面、估值、资金面、市场情绪、护城河、商业模式、行业景气和产业链九维 `decision_matrix`。模板为每个维度配置牛市、震荡和熊市权重，以及最低证据覆盖率。

`TradingDecisionFusionService` 不接受模型直接给出的最终仓位或最终许可。它将缺失维度固定在 50 分、0 置信，按数据状态折扣有效分，重新计算权重、覆盖率、严重冲突和风险确认状态。交易风控总分与九维研究分取较谨慎值，再进入时点和纪律闸门。

九个维度按技术面、基本面、资金面、市场情绪、估值、护城河、商业模式、行业和产业链排列，共享一份 54 项固定问题合同。技术面负责当前价、均线、MACD、量价换手、支撑压力、入场信号和目标止损；基本面负责收入利润、ROE、现金流、资产负债和业绩展望；其余问题覆盖估值、资金持续性、板块热度、催化兑现与市场分歧、护城河、商业模式、行业周期与海外联动、上下游供需及外部限制。Agent 必须为每个问题输出答案、数值、比较标准、推导逻辑、证据、来源和状态。

前四个维度是强制完整区，其中所有问题均按关键必填项处理。Agent 首轮会注入最新消息、机构分析、风险排查、公告、业绩和行业等多维联网结果；融合后若前四维仍出现“本次数据源或 Agent 输出未提供该项证据”或 `unknown`，`TradingRiskAnalysisService` 会自动发起一次 `trading_risk_matrix_enrichment` 联网 Agent 请求，只携带缺失问题清单，并将有来源的补充答案合并后重新融合。补充失败或仍不可得时保留问题和不可得原因，研究闸门继续阻断，不允许用常识补数。

财经社区情报作为独立证据层，定向检索淘股吧、雪球、东方财富股吧和开盘啦公开内容。搜索结果连同平台、标题、摘要、发布时间和原文 URL 进入本次 Agent 输入、情报持久化与风控来源表；社区证据只用于市场情绪、拥挤度和多空分歧，不能替代行情、公告或财务事实。设置页可选配置雪球 Token、淘股吧 Cookie、东方财富股吧 Cookie 和开盘啦 Token，凭据按敏感字段脱敏保存，仅向匹配域名发送，并且只执行只读正文补充。

页面以单张九维决策表作为报告主体，将问题答案、量化值、推导逻辑、证据和来源合并展示。资金面与市场情绪始终逐题返回明确结论；检索无结果时输出保守答案并保留部分证据状态。估值、护城河、商业模式、行业景气和产业链没有可验证数据时不展开空子问题。报告不再重复展示矩阵已经覆盖的消息、技术、仓位、评分和来源章节，只保留冲突仲裁、交叉风险、情景、执行确认与责任链。用户最终补充买入时间、按手计算的买入数量和最终买入原因；买入价默认当前价，止盈止损默认报告建议值，并可继续修改。创建执行计划时，`decision_matrix_snapshot`、最终决策和包含申请股数的 `user_execution` 一起进入交易计划 `metadata.source_payload`，纪律规则取申请股数与风险预算允许股数的较小值，再计算价格结构、盈亏比和组合额度。研究闸门未通过的计划以低数据质量留痕并被阻断，不会变成可确认买入计划。

日线 K 线是交易风控的必需输入。风控请求会把强制刷新传到行情流水线；若复用本地持久化 K 线，则责任链从分析输入块恢复其可用状态。日线缺失或抓取失败会触发 `daily_data_required` 硬闸门。新闻搜索保留配置化搜索源优先级，并在 A 股搜索源全部失败时回退到 AkShare 个股新闻。

完整学习、差异和公式见 [ai-investment-analysis 整合说明](./ai-investment-analysis-integration.md)。

## 后续重构顺序

1. 将 `core/services/alphasift_service.py` 按候选获取、策略复核、问股复核和结果组装继续拆分。
2. 将 Agent 工具的数据源访问收敛为 provider protocol，减少工具对全局 Config 的直接依赖。
3. 将筛选历史从通用分析历史表迁移为独立 repository，并提供显式 schema migration。
4. 对问股与选股共用的单股研究结果建立统一领域模型，消除前端字段兼容分支。
