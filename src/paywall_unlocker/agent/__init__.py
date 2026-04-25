"""Ollama-backed agent. Invoked as a fallback when scripted strategies fail."""

from .loop import run_agent

__all__ = ["run_agent"]
