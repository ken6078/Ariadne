"""Shared logging functions used by all modules."""

from __future__ import annotations


def _log(tag: str, msg: str) -> None:
    """Structured logging — ``[tag] message``."""
    print(f"--- [{tag}] --- {msg}", flush=True)


def _think(msg: str) -> None:
    """Emit an [Agent Thinking] line — the causal reasoning trace."""
    _log("Agent Thinking", msg)
