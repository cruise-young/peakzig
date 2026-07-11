# Changelog

## Unreleased

- [新功能] 九维研究矩阵升级为 54 项必答问题合同，覆盖价格均线、MACD、量价换手、业绩 ROE、估值、资金、情绪、催化兑现、海外联动、护城河、商业模式和产业链。
- [改进] 九维问题逐项记录答案、量化值、判断标准、推导逻辑、证据、来源和不可得原因；问题或关键证据未核验时阻断可执行买入。
- [新功能] 风控报告使用一张九维决策主表展示全部问题，并增加问题证据覆盖率和未核验数量。
- [新功能] 用户可填写买入时间、买入仓位、最终买入原因和自定止盈止损，执行计划会固化完整矩阵与用户确认快照。
- [新功能] 交易风控请求独立留痕并按每页 10 条展示，支持查看进度、决策来源和服务重启后的中断状态。
- [新功能] 风控报告支持导出完整 Markdown 文档和 PNG 图片，并可将精简 Markdown 通知发送到飞书。
- [修复] 从请求记录打开历史报告时自动定位到导出操作栏，避免保留旧滚动位置后看不到文档和图片入口。
- [新功能] 风险报告模板新增飞书通知字段开关与标题配置，完整审计报告和外发摘要使用不同输出范围。
- [修复] 页面刷新后会恢复仍在执行的风控请求；中断和完成并发时不再由迟到结果覆盖中断状态。
- [修复] Agent 顶层及嵌套输出的 `decision_matrix` 均会进入九维融合，避免结构化结果被兼容层丢弃。
- [修复] 最新新闻现在于 Agent 执行前检索并注入本次分析上下文，检索结果不再只用于事后持久化。
- [修复] 交易风控的强制刷新现在会真正刷新日线数据；本轮复用本地 K 线时，责任链也会按分析输入证据显示日线可用。
- [改进] 日线未进入分析输入时触发硬闸门，禁止形成可执行买入结论；技术摘要可从已载入的 MA5/MA10/MA20 回填。
- [改进] 公共搜索实例限流或不可用时，A 股消息面自动回退到 AkShare 个股新闻源，并记录来源与调用结果。
- [新功能] 交易风控新增九维研究矩阵，覆盖技术、基本面、估值、资金、情绪、护城河、商业模式、行业和产业链。
- [新功能] 风险报告模板新增牛市、震荡、熊市三套维度权重和最低证据覆盖率配置。
- [改进] 新增确定性多维融合层，统一处理缺失数据、置信度折扣、多空冲突、风险交叉验证和三情景计划。
- [修复] 修复交易风控模板只传入 AnalysisService 但未进入最终 Agent Prompt 的问题。
- [文档] 新增 ai-investment-analysis 项目学习、差异、整合设计、公式、流程和验证说明。
- [测试] 新增动态权重、覆盖率、冲突阻断、风险确认和 Prompt 白名单回归测试。
- [新功能] 新增交易纪律风险报告，聚合实时行情、技术指标、最新消息、Agent 决策、情绪约束与确定性纪律裁决。
- [新功能] 新增版本化风险报告模板，可配置章节、Agent 填充要求、评分权重和买入/观察分数线。
- [改进] 交易风控评分新增 A 股交易时点判断，区分早盘、午后、盘前盘后及大涨大跌场景，并受入场信号和禁止亏损摊平规则约束。
- [改进] 左侧核心导航统一为“策略选股”“智能问股”“交易风控”，交易风控主表单仅保留四项用户输入。
- [新功能] 设置页新增可配置的数据源管理与脱敏调用结果历史，支持按数据源、数据类型和结果筛选。
- [改进] 数据源成功、失败、空结果、耗时和降级链路通过后台队列持久化到 SQLite。

## 2026-07-10

- Added a versioned personal trading-discipline profile with account risk, position, exposure, frequency, loss, and drawdown controls.
- Added deterministic trade-contract evaluation, plan state transitions, cooldown-aware rule updates, and append-only audit events.
- Added an independent pre-trade discipline workspace with a visual responsibility chain, rule settings, and contract history.
- Added a normalized trade-intent adapter and provenance snapshot contract for future Trading Agent decisions.
