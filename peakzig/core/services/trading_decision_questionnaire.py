"""Required evidence questions for the nine-dimension trading decision."""

from __future__ import annotations

from typing import Any


MANDATORY_DIMENSION_KEYS = ("technical", "fundamental", "money_flow", "sentiment")


QUESTION_BANK: dict[str, tuple[dict[str, Any], ...]] = {
    "technical": (
        {"key": "price_and_date", "question": "当前股价、涨跌幅和行情日期是什么？", "benchmark": "必须使用本次实时或最近交易日行情", "critical": True},
        {"key": "moving_averages", "question": "MA5、MA10、MA20、MA60分别是多少，价格位于均线什么位置？", "benchmark": "至少核验MA5、MA10和MA20", "critical": True},
        {"key": "macd", "question": "MACD的DIF、DEA、柱体方向和金叉死叉状态如何？", "benchmark": "必须说明当前方向及最近变化", "critical": True},
        {"key": "volume_turnover", "question": "成交量、量比和换手率是否支持当前走势？", "benchmark": "与近5日或近20日均值比较", "critical": True},
        {"key": "support_resistance", "question": "关键支撑、压力、缺口和形态失效位在哪里？", "benchmark": "至少给出一组可执行价格", "critical": True},
        {"key": "entry_trigger", "question": "买入原因对应的触发信号是什么，当前是否已经触发？", "benchmark": "必须是可观察且可复核的信号", "critical": True},
        {"key": "upside_stop", "question": "基准目标价、预期涨幅和建议止损价分别是多少？", "benchmark": "最低盈亏比服从交易纪律配置", "critical": True},
    ),
    "fundamental": (
        {"key": "earnings_growth", "question": "最近一期收入、归母净利润及同比增速如何？", "benchmark": "使用最新财报、业绩预告或快报", "critical": True},
        {"key": "roe_quality", "question": "ROE及其变化是否符合公司和行业标准？", "benchmark": "与历史趋势和行业可比公司比较", "critical": True},
        {"key": "cash_flow", "question": "经营现金流、自由现金流与利润是否匹配？", "benchmark": "识别利润含金量和现金流背离", "critical": True},
        {"key": "balance_sheet", "question": "负债、商誉、存货、应收和资本开支有什么风险？", "benchmark": "核验主要资产负债表风险项", "critical": False},
        {"key": "earnings_outlook", "question": "未来一至两个报告期的业绩趋势和一致预期如何？", "benchmark": "区分已披露事实和预测", "critical": True},
        {"key": "fundamental_red_flags", "question": "是否存在减持、质押、监管、诉讼或财务异常？", "benchmark": "重大红旗必须单独列示", "critical": True},
    ),
    "valuation": (
        {"key": "valuation_metrics", "question": "当前PE、PB、PS或适用估值指标是多少？", "benchmark": "选择与公司商业模式匹配的指标", "critical": True},
        {"key": "historical_percentile", "question": "估值位于自身历史什么分位？", "benchmark": "优先使用近3至5年分位", "critical": True},
        {"key": "peer_comparison", "question": "相对行业和核心可比公司的溢价或折价是多少？", "benchmark": "至少包含一个行业基准", "critical": True},
        {"key": "growth_pricing", "question": "当前估值隐含了怎样的盈利增长预期？", "benchmark": "说明增长是否足以消化估值", "critical": False},
        {"key": "margin_of_safety", "question": "在基准、乐观和保守情景下安全边际如何？", "benchmark": "不得只给单点目标价", "critical": True},
        {"key": "valuation_catalyst_sensitivity", "question": "业绩或催化变化对合理估值和目标价有多敏感？", "benchmark": "至少说明一个上修和下修条件", "critical": False},
    ),
    "money_flow": (
        {"key": "main_flow", "question": "主力资金、超大单和大单净流入情况如何？", "benchmark": "至少覆盖当日及近5日趋势", "critical": True},
        {"key": "institutional_flow", "question": "北向、机构、ETF或融资资金是否形成共振？", "benchmark": "按标的可获得的数据选择适用项", "critical": False},
        {"key": "turnover_structure", "question": "换手率和成交额处于什么水平，是否异常放量？", "benchmark": "与近5日和近20日均值比较", "critical": True},
        {"key": "price_volume", "question": "价格与量能是确认、背离还是衰竭？", "benchmark": "明确量价关系方向", "critical": True},
        {"key": "flow_sustainability", "question": "资金流入是否连续，还是单日事件驱动？", "benchmark": "至少判断连续性和可持续性", "critical": True},
        {"key": "holding_cost", "question": "筹码成本、获利盘和套牢盘分布是否利于继续上涨？", "benchmark": "结合成交密集区和关键成本位", "critical": False},
    ),
    "sentiment": (
        {"key": "sector_heat", "question": "所属板块当前热度、涨停扩散和相对强度如何？", "benchmark": "与大盘及近5日板块表现比较", "critical": True},
        {"key": "market_sentiment", "question": "整体市场情绪、风险偏好和赚钱效应如何？", "benchmark": "结合指数、成交和涨跌家数", "critical": True},
        {"key": "catalysts", "question": "当前有哪些可验证催化，发生时间和影响路径是什么？", "benchmark": "催化必须包含日期和来源", "critical": True},
        {"key": "priced_in", "question": "利好是否已经兑现，价格是否出现见光死或冲高回落？", "benchmark": "比较消息前后价格和成交反应", "critical": True},
        {"key": "market_divergence", "question": "多空是否存在明显分歧，分歧来自哪里？", "benchmark": "说明价格、资金、消息之间的冲突", "critical": True},
        {"key": "crowding", "question": "交易是否拥挤，追涨和情绪退潮风险多大？", "benchmark": "结合换手、连涨和板块拥挤度", "critical": False},
    ),
    "moat": (
        {"key": "competitive_advantage", "question": "公司的核心竞争优势和不可替代性是什么？", "benchmark": "优势必须能对应收入、成本或份额", "critical": True},
        {"key": "market_share", "question": "市场份额、行业地位和份额趋势如何？", "benchmark": "区分绝对份额和边际变化", "critical": True},
        {"key": "technology_brand_channel", "question": "技术、品牌、渠道、牌照或成本壁垒是否持续？", "benchmark": "至少核验一种主要壁垒", "critical": False},
        {"key": "customer_stickiness", "question": "客户粘性、转换成本和续约能力如何？", "benchmark": "结合客户集中度判断", "critical": False},
        {"key": "moat_risks", "question": "护城河可能被什么技术、竞争或政策变化削弱？", "benchmark": "至少列出一个可监控风险", "critical": True},
    ),
    "business_model": (
        {"key": "revenue_model", "question": "收入和利润主要来自哪些产品、地区和客户？", "benchmark": "说明核心收入与利润来源", "critical": True},
        {"key": "profit_driver", "question": "增长由销量、价格、份额还是成本驱动？", "benchmark": "区分一次性和可持续驱动", "critical": True},
        {"key": "cyclicality", "question": "商业模式的周期性和经营杠杆有多强？", "benchmark": "说明上行和下行阶段影响", "critical": False},
        {"key": "cash_conversion", "question": "现金转换、资本开支和营运资金占用如何？", "benchmark": "与利润增长相互验证", "critical": True},
        {"key": "scalability", "question": "业务能否扩张，边际利润率是否改善？", "benchmark": "说明规模效应或扩张约束", "critical": False},
        {"key": "pricing_power", "question": "公司是否具备提价和成本转嫁能力？", "benchmark": "结合毛利率、合同和竞争格局验证", "critical": False},
    ),
    "industry": (
        {"key": "industry_cycle", "question": "行业处于复苏、扩张、过热还是下行阶段？", "benchmark": "结合供需、价格和产能判断", "critical": True},
        {"key": "policy", "question": "近期政策、监管和产业扶持的方向与确定性如何？", "benchmark": "政策必须注明发布日期和来源", "critical": True},
        {"key": "relative_strength", "question": "板块相对大盘和同类板块强弱如何？", "benchmark": "至少比较近5日和近20日", "critical": True},
        {"key": "breadth", "question": "板块上涨广度、龙头带动和补涨结构如何？", "benchmark": "避免只看单一龙头", "critical": False},
        {"key": "global_linkage", "question": "海外股市同板块、商品或汇率变化是否会传导？", "benchmark": "明确关联标的、方向和时差", "critical": True},
        {"key": "industry_risks", "question": "行业供需、价格战、产能和政策的主要风险是什么？", "benchmark": "至少给出一个验证指标", "critical": True},
    ),
    "supply_chain": (
        {"key": "upstream", "question": "上游原料、设备、价格和供应约束如何？", "benchmark": "说明成本或交付影响", "critical": True},
        {"key": "downstream", "question": "下游需求、订单、库存和客户资本开支如何？", "benchmark": "区分真实订单和预期", "critical": True},
        {"key": "concentration", "question": "客户与供应商集中度带来什么风险？", "benchmark": "识别单一客户或供应依赖", "critical": False},
        {"key": "inventory_capacity", "question": "产业链库存和产能利用率处于什么位置？", "benchmark": "判断补库、去库或过剩", "critical": True},
        {"key": "external_restrictions", "question": "出口限制、关税、汇率和地缘因素有什么影响？", "benchmark": "说明影响路径和敏感环节", "critical": True},
        {"key": "chain_catalysts", "question": "产业链有哪些价格、订单或技术迭代催化？", "benchmark": "催化必须可跟踪和验证", "critical": False},
    ),
}


def questionnaire_for_prompt(dimensions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach the canonical questions to enabled template dimensions."""

    result: list[dict[str, Any]] = []
    for dimension in dimensions:
        key = str(dimension.get("key") or "")
        if key not in QUESTION_BANK:
            continue
        payload = dict(dimension)
        payload["mandatory"] = key in MANDATORY_DIMENSION_KEYS
        payload["required_questions"] = [
            {**item, "critical": True} if key in MANDATORY_DIMENSION_KEYS else dict(item)
            for item in QUESTION_BANK[key]
        ]
        result.append(payload)
    return result
