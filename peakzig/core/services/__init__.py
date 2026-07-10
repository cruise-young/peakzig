# -*- coding: utf-8 -*-
"""
===================================
服务层模块初始化
===================================

职责：
1. 声明可导出的服务类（延迟导入，避免启动时拉入 LLM 等重依赖）

使用方式：
    直接从子模块导入，例如:
    from peakzig.core.services.history_service import HistoryService
"""


def __getattr__(name: str):
    """延迟导入：仅在通过 peakzig.core.services.X 访问时才加载对应子模块。"""
    _lazy_map = {
        "AnalysisService": "peakzig.core.services.analysis_service",
        "BacktestService": "peakzig.core.services.backtest_service",
        "HistoryService": "peakzig.core.services.history_service",
        "StockService": "peakzig.core.services.stock_service",
        "TaskService": "peakzig.core.services.task_service",
        "get_task_service": "peakzig.core.services.task_service",
    }
    if name in _lazy_map:
        import importlib
        module = importlib.import_module(_lazy_map[name])
        return getattr(module, name)
    raise AttributeError(f"module 'peakzig.core.services' has no attribute {name!r}")


__all__ = [
    "AnalysisService",
    "BacktestService",
    "HistoryService",
    "StockService",
    "TaskService",
    "get_task_service",
]
