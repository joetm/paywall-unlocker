"""Scripted paywall-bypass strategies. Tried in order by the orchestrator."""

from .amp import AmpStrategy
from .base import Strategy, StrategyResult
from .bpc import BpcStrategy
from .googlebot import GooglebotStrategy
from .print_view import PrintViewStrategy

__all__ = [
    "AmpStrategy",
    "BpcStrategy",
    "GooglebotStrategy",
    "PrintViewStrategy",
    "Strategy",
    "StrategyResult",
]
