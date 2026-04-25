"""Heuristic paywall detection.

Runs on the already-loaded page's HTML + a visible-text sample. Cheap and
deterministic; the Ollama agent has its own `check_paywall` tool that wraps
this so the LLM sees the same signal.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

# Marker phrases that strongly suggest a paywall is active. Keep the list tight —
# false positives are worse than false negatives here (we'd invoke the agent
# unnecessarily for articles that legitimately talk about subscriptions).
PAYWALL_MARKERS = (
    "subscribe to continue reading",
    "subscribe to read",
    "already a subscriber",
    "sign in to continue",
    "create a free account to continue",
    "you've reached your article limit",
    "you have reached your article limit",
    "to continue reading this article",
    "this article is for subscribers",
    "subscribe now to keep reading",
)


class PaywallState(str, Enum):
    CLEAR = "clear"
    SUSPECTED = "suspected"
    CONFIRMED = "confirmed"


@dataclass
class DetectionResult:
    state: PaywallState
    reason: str
    visible_word_count: int


def detect(visible_text: str, http_status: int = 200) -> DetectionResult:
    """Classify the page's paywall state from visible text + HTTP status."""
    lowered = visible_text.lower()
    words = visible_text.split()
    wc = len(words)

    if http_status in (401, 402, 403):
        return DetectionResult(
            PaywallState.CONFIRMED, f"HTTP {http_status} response", wc
        )

    for marker in PAYWALL_MARKERS:
        if marker in lowered:
            return DetectionResult(
                PaywallState.CONFIRMED, f"marker text: {marker!r}", wc
            )

    if wc < 120:
        return DetectionResult(
            PaywallState.SUSPECTED, f"article body too short ({wc} words)", wc
        )

    return DetectionResult(PaywallState.CLEAR, "no paywall markers found", wc)
