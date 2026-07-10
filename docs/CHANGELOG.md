# Changelog

## Unreleased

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
