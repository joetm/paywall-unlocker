"""Orchestrator tests with mocked strategies and baseline (no real Playwright)."""

from __future__ import annotations

import pytest

from paywall_unlocker.orchestrator import run
from paywall_unlocker.strategies.base import StrategyResult


class FakeStrategy:
    def __init__(self, name: str, result: StrategyResult):
        self.name = name
        self._result = result

    async def attempt(self, session, url, rule):
        return self._result


def _result(text: str, *, name="x", success=True, status=200, final="https://example.com/x"):
    return StrategyResult(
        success=success,
        final_url=final,
        html=f"<html>{text}</html>",
        visible_text=text,
        http_status=status,
        reason=f"{name} synthetic",
    )


def teaser_baseline():
    """A short paywall teaser: long enough to dodge wc<120 (SUSPECTED), short of 400 (no short-circuit)."""
    return _result(("lorem " * 200).strip(), name="baseline")


def full_article(name="strat"):
    """A long unlocked article: well above baseline + 400 words."""
    return _result(("ipsum " * 1500).strip(), name=name)


def paywalled_result(name="paywall"):
    return _result("Subscribe to continue reading. " + "x " * 200, name=name)


def failing_result(name="fail"):
    return StrategyResult(
        success=False, final_url="https://example.com/fail", html="",
        visible_text="", http_status=500, reason=f"{name} network error",
    )


@pytest.mark.asyncio
async def test_returns_first_clear_strategy():
    strategies = [
        FakeStrategy("bpc", paywalled_result("bpc")),
        FakeStrategy("googlebot", full_article("googlebot")),
        FakeStrategy("amp", full_article("amp")),  # should not be reached
    ]
    outcome = await run(
        session=None, url="https://example.com/a", rules={}, agent_fn=None,
        strategies=strategies, baseline=teaser_baseline(),
    )
    assert outcome.success
    assert outcome.strategy_used == "googlebot"


@pytest.mark.asyncio
async def test_all_paywalled_invokes_agent():
    calls = []

    async def fake_agent(session, url, rule, best):
        calls.append(url)
        return full_article("agent")

    strategies = [FakeStrategy("bpc", paywalled_result()), FakeStrategy("amp", paywalled_result())]
    outcome = await run(
        session=None, url="https://example.com/a", rules={}, agent_fn=fake_agent,
        strategies=strategies, baseline=teaser_baseline(),
    )
    assert outcome.success
    assert outcome.strategy_used == "agent"
    assert calls == ["https://example.com/a"]


@pytest.mark.asyncio
async def test_no_agent_all_fail_returns_failure():
    strategies = [FakeStrategy("bpc", failing_result()), FakeStrategy("amp", failing_result())]
    outcome = await run(
        session=None, url="https://example.com/a", rules={}, agent_fn=None,
        strategies=strategies, baseline=teaser_baseline(),
    )
    assert not outcome.success
    assert outcome.result is None


@pytest.mark.asyncio
async def test_strategy_exception_is_recorded_not_fatal():
    class Boom:
        name = "boom"
        async def attempt(self, *_):
            raise RuntimeError("kapow")

    strategies = [Boom(), FakeStrategy("ok", full_article())]
    outcome = await run(
        session=None, url="https://example.com/a", rules={}, agent_fn=None,
        strategies=strategies, baseline=teaser_baseline(),
    )
    assert outcome.success
    assert outcome.strategy_used == "ok"
    names = [a[0] for a in outcome.attempts]
    assert "boom" in names


@pytest.mark.asyncio
async def test_no_short_circuit_when_rule_exists_for_domain():
    """A domain with a rule in sites.yaml is known-paywalled; baseline must not short-circuit.

    This is the FT failure mode: baseline returns 414 words of teaser+pricing,
    none of the marker phrases match, detector says CLEAR — but the rule's
    existence is an explicit override saying "this domain IS paywalled,
    always run strategies."
    """
    from paywall_unlocker.rules import SiteRule
    rules = {"example.com": SiteRule(domain="example.com", user_agent="googlebot")}

    # Baseline looks "clean" (414 words, no markers) but it's actually a paywalled teaser.
    deceptive_baseline = _result(("teaser " * 414).strip(), name="baseline")
    real_unlock = full_article("bpc")

    strategies = [FakeStrategy("bpc", real_unlock)]
    outcome = await run(
        session=None, url="https://example.com/article", rules=rules, agent_fn=None,
        strategies=strategies, baseline=deceptive_baseline,
    )
    assert outcome.success
    # Strategy ran; baseline did NOT short-circuit despite looking clean
    assert outcome.strategy_used == "bpc"
    names = [a[0] for a in outcome.attempts]
    assert "bpc" in names


@pytest.mark.asyncio
async def test_baseline_short_circuit_for_free_article():
    """If baseline is already CLEAR and long enough, skip strategies entirely."""
    free = _result(("ipsum " * 800).strip(), name="baseline-free")  # >400 words, no markers

    called = []

    class Tracker:
        name = "tracker"
        async def attempt(self, *_):
            called.append(True)
            return paywalled_result()

    outcome = await run(
        session=None, url="https://example.com/a", rules={}, agent_fn=None,
        strategies=[Tracker()], baseline=free,
    )
    assert outcome.success
    assert outcome.strategy_used == "baseline"
    assert called == []


@pytest.mark.asyncio
async def test_clear_strategy_with_no_content_gain_is_downgraded():
    """A strategy that 'looks clean' but doesn't add words over baseline → SUSPECTED, keep going.

    This is the FT teaser-as-CLEAR failure mode the diff signal exists to catch.
    Baseline is a 200-word teaser. The first strategy 'unlocks' to a 220-word
    teaser (Δ=+20, way under MIN_UNLOCK_DELTA_WORDS=400) — should NOT be accepted
    as CLEAR. The second strategy returns a real full article and wins.
    """
    baseline = _result(("teaser " * 200).strip(), name="baseline")
    teaser_pretending_to_unlock = _result(("teaser " * 220).strip(), name="bpc")
    real_unlock = full_article("googlebot")

    strategies = [
        FakeStrategy("bpc", teaser_pretending_to_unlock),
        FakeStrategy("googlebot", real_unlock),
    ]
    outcome = await run(
        session=None, url="https://example.com/a", rules={}, agent_fn=None,
        strategies=strategies, baseline=baseline,
    )
    assert outcome.success
    assert outcome.strategy_used == "googlebot"

    # bpc was attempted but downgraded
    bpc_attempt = next(a for a in outcome.attempts if a[0] == "bpc")
    assert bpc_attempt[1].value == "suspected"
    assert "no content gain over baseline" in bpc_attempt[2]
