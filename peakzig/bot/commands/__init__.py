# -*- coding: utf-8 -*-
"""
===================================
命令处理器模块
===================================

包含所有机器人命令的实现。
"""

from peakzig.bot.commands.base import BotCommand
from peakzig.bot.commands.help import HelpCommand
from peakzig.bot.commands.status import StatusCommand
from peakzig.bot.commands.analyze import AnalyzeCommand
from peakzig.bot.commands.market import MarketCommand
from peakzig.bot.commands.batch import BatchCommand
from peakzig.bot.commands.ask import AskCommand
from peakzig.bot.commands.chat import ChatCommand
from peakzig.bot.commands.research import ResearchCommand
from peakzig.bot.commands.strategies import StrategiesCommand
from peakzig.bot.commands.history import HistoryCommand

# All available commands (for auto-registration)
ALL_COMMANDS = [
    HelpCommand,
    StatusCommand,
    AnalyzeCommand,
    MarketCommand,
    BatchCommand,
    AskCommand,
    ChatCommand,
    ResearchCommand,
    StrategiesCommand,
    HistoryCommand,
]

__all__ = [
    'BotCommand',
    'HelpCommand',
    'StatusCommand',
    'AnalyzeCommand',
    'MarketCommand',
    'BatchCommand',
    'AskCommand',
    'ChatCommand',
    'ResearchCommand',
    'StrategiesCommand',
    'HistoryCommand',
    'ALL_COMMANDS',
]
