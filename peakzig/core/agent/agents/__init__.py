# -*- coding: utf-8 -*-
"""
Specialised agents for the multi-agent pipeline.

Each agent class inherits from :class:`BaseAgent` and implements
a focused analysis scope (technical, intelligence, decision, risk).
"""

from peakzig.core.agent.agents.base_agent import BaseAgent
from peakzig.core.agent.agents.technical_agent import TechnicalAgent
from peakzig.core.agent.agents.intel_agent import IntelAgent
from peakzig.core.agent.agents.decision_agent import DecisionAgent
from peakzig.core.agent.agents.risk_agent import RiskAgent
from peakzig.core.agent.agents.portfolio_agent import PortfolioAgent

__all__ = [
    "BaseAgent",
    "TechnicalAgent",
    "IntelAgent",
    "DecisionAgent",
    "RiskAgent",
    "PortfolioAgent",
]
