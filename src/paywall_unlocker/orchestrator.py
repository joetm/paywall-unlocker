"""Chains strategies, paywall-detects between attempts, falls back to the agent.

Before strategies run, we do a *baseline* load with default UA and no rule. This
gives us two things:

1. **Free-article short-circuit.** If the baseline detects as CLEAR with a
   long-enough body, the URL isn't paywalled at all — return baseline and skip
   the rest. No UA spoofing side effects on free articles.
2. **Diff signal.** Each strategy's visible-text word count is compared to the
   baseline. A strategy that "succeeds" but doesn't add content over baseline
   (e.g. removed a `.barrier` div on what was already a teaser) gets downgraded
   from CLEAR to SUSPECTED, so we keep trying other strategies.

The thresholds are deliberately generous — articles vary in length, ads rotate,
and we'd rather fall through to additional strategies than lock in a bad result.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable

from rich.console import Console

from .browser import Session, prepare_session
from .detect import DetectionResult, PaywallState, detect
from .rules import SiteRule, lookup
from .strategies import (
    AmpStrategy,
    BpcStrategy,
    GooglebotStrategy,
    PrintViewStrategy,
    Strategy,
    StrategyResult,
)
from .strategies.base import _goto_and_capture

# Tunables for the baseline-vs-strategy diff logic.
MIN_BASELINE_CLEAR_WORDS = 400  # don't trust baseline-as-clear on tiny pages
MIN_UNLOCK_DELTA_WORDS = 400    # strategy must add at least this many words
MIN_UNLOCK_RATIO = 1.8          # …or be this multiple of baseline word count


@dataclass
class OrchestratorOutcome:
    success: bool
    result: StrategyResult | None
    strategy_used: str
    attempts: list[tuple[str, PaywallState, str]]  # (strategy_name, detected_state, reason)


def _default_strategies() -> list[Strategy]:
    # Order matters: most targeted first, generic fallbacks last.
    return [BpcStrategy(), GooglebotStrategy(), AmpStrategy(), PrintViewStrategy()]


async def _default_baseline_loader(session: Session, url: str) -> StrategyResult:
    """Load the URL with default UA and no rule. Used to establish baseline word count."""
    await prepare_session(session, rule=None)
    try:
        html, text, status = await _goto_and_capture(session, url)
        return StrategyResult(
            success=status < 400,
            final_url=session.page.url,
            html=html,
            visible_text=text,
            http_status=status,
            reason="baseline (default UA, no rule)",
        )
    except Exception as e:
        return StrategyResult(
            success=False, final_url=url, html="", visible_text="",
            http_status=0, reason=f"baseline load failed: {e}",
        )


def _word_count(text: str) -> int:
    return len(text.split())


def _adjust_with_baseline(
    detection: DetectionResult, strat_wc: int, baseline_wc: int
) -> DetectionResult:
    """Downgrade a CLEAR result to SUSPECTED if it didn't add content over baseline.

    CONFIRMED and SUSPECTED detections pass through unchanged — the diff is only
    used to catch the false-positive "looks clean after stripping selectors" case.
    """
    if detection.state is not PaywallState.CLEAR:
        return detection
    delta = strat_wc - baseline_wc
    if delta >= MIN_UNLOCK_DELTA_WORDS:
        return detection
    if baseline_wc > 0 and strat_wc >= MIN_UNLOCK_RATIO * baseline_wc:
        return detection
    return DetectionResult(
        state=PaywallState.SUSPECTED,
        reason=f"no content gain over baseline (Δ={delta:+d} words)",
        visible_word_count=detection.visible_word_count,
    )


async def run(
    session: Session,
    url: str,
    rules: dict[str, SiteRule],
    agent_fn: Callable | None = None,
    console: Console | None = None,
    strategies: list[Strategy] | None = None,
    baseline: StrategyResult | None = None,
    baseline_loader: Callable[[Session, str], Awaitable[StrategyResult]] | None = None,
) -> OrchestratorOutcome:
    """Run baseline + strategies in order, applying the diff signal.

    `agent_fn` signature: `async (session, url, rule, best_so_far) -> StrategyResult | None`.
    `baseline` is for testing — pass a pre-built StrategyResult to skip the live load.
    `baseline_loader` is also for testing — replace the default Playwright loader.
    """
    rule = lookup(url, rules)
    strategies = strategies or _default_strategies()
    attempts: list[tuple[str, PaywallState, str]] = []
    if console:
        rule_msg = f"rule for {rule.domain}" if rule else "no rule for this domain"
        console.print(f"[cyan]→[/] {rule_msg}; will run {len(strategies)} strategies after baseline")

    # 1. Baseline load.
    if console:
        console.print("[cyan]→[/] loading baseline (default UA, no rule)…")
    if baseline is None:
        loader = baseline_loader or _default_baseline_loader
        baseline = await loader(session, url)
    baseline_wc = _word_count(baseline.visible_text)
    baseline_detect = detect(baseline.visible_text, http_status=baseline.http_status)
    attempts.append(("baseline", baseline_detect.state, baseline_detect.reason))
    if console:
        marker = {"clear": "[green]✓[/]", "suspected": "[yellow]?[/]", "confirmed": "[red]✗[/]"}[
            baseline_detect.state.value
        ]
        console.print(f"  {marker} baseline: {baseline_detect.reason} ({baseline_wc} words)")

    # 2. Free-article short-circuit: baseline already looks clean and substantial.
    # Skip the short-circuit if the domain has a rule in sites.yaml — the rule's
    # existence is an explicit "this domain is paywalled" signal that beats a
    # passing detector verdict (paywall pages can have >400 words of teaser +
    # pricing block that don't hit our marker phrases).
    if (
        rule is None
        and baseline.success
        and baseline_detect.state is PaywallState.CLEAR
        and baseline_wc >= MIN_BASELINE_CLEAR_WORDS
    ):
        if console:
            console.print("[green]→ baseline is clean; skipping strategies[/]")
        return OrchestratorOutcome(True, baseline, "baseline", attempts)

    # 3. Strategy loop with baseline-aware downgrade.
    best_suspected: StrategyResult | None = None
    for strat in strategies:
        if console:
            console.print(f"[cyan]→ trying strategy:[/] {strat.name}")
        try:
            result = await strat.attempt(session, url, rule)
        except Exception as e:
            attempts.append((strat.name, PaywallState.CONFIRMED, f"exception: {e}"))
            if console:
                console.print(f"[red]  ✗ {strat.name} raised:[/] {e}")
            continue

        if not result.success:
            status_note = f" (HTTP {result.http_status})" if result.http_status else ""
            full_reason = f"{result.reason}{status_note}"
            attempts.append((strat.name, PaywallState.CONFIRMED, full_reason))
            if console:
                console.print(f"[red]  ✗ {strat.name}:[/] {full_reason}")
            continue

        strat_wc = _word_count(result.visible_text)
        detection = detect(result.visible_text, http_status=result.http_status)
        detection = _adjust_with_baseline(detection, strat_wc, baseline_wc)
        attempts.append((strat.name, detection.state, detection.reason))
        if console:
            marker = {"clear": "[green]✓[/]", "suspected": "[yellow]?[/]", "confirmed": "[red]✗[/]"}[
                detection.state.value
            ]
            delta = strat_wc - baseline_wc
            console.print(
                f"  {marker} {strat.name}: {detection.reason} ({strat_wc} words, Δ={delta:+d})"
            )

        if detection.state is PaywallState.CLEAR:
            return OrchestratorOutcome(True, result, strat.name, attempts)

        if detection.state is PaywallState.SUSPECTED:
            if best_suspected is None or len(result.visible_text) > len(
                best_suspected.visible_text
            ):
                best_suspected = result

    # 4. Agent fallback.
    if agent_fn is not None:
        if console:
            console.print("[cyan]→ scripted strategies exhausted, invoking agent[/]")
        agent_result = await agent_fn(session, url, rule, best_suspected)
        if agent_result is not None:
            agent_wc = _word_count(agent_result.visible_text)
            detection = detect(agent_result.visible_text, http_status=agent_result.http_status)
            detection = _adjust_with_baseline(detection, agent_wc, baseline_wc)
            attempts.append(("agent", detection.state, detection.reason))
            if detection.state is not PaywallState.CONFIRMED:
                return OrchestratorOutcome(True, agent_result, "agent", attempts)

    if best_suspected is not None:
        return OrchestratorOutcome(
            True, best_suspected, "best-suspected (fallback)", attempts
        )

    return OrchestratorOutcome(False, None, "", attempts)
