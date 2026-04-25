"""Applies the full per-site rule from rules/sites.yaml.

This is the highest-leverage strategy for sites with known rules — it bundles
UA swap, referer, cookie clearing, URL rewrites, and selector removal.
"""

from __future__ import annotations

import re

from ..browser import Session, prepare_session, strip_selectors
from ..rules import SiteRule
from .base import Strategy, StrategyResult, _goto_and_capture


class BpcStrategy(Strategy):
    name = "bpc"

    async def attempt(
        self, session: Session, url: str, rule: SiteRule | None
    ) -> StrategyResult:
        if rule is None:
            return StrategyResult(
                success=False,
                final_url=url,
                html="",
                visible_text="",
                http_status=0,
                reason="no rule for this domain",
            )

        target = _apply_rewrites(url, rule)
        await prepare_session(session, rule)

        html, text, status = await _goto_and_capture(session, target)
        await strip_selectors(session, rule.remove_selectors)
        if rule.remove_selectors:
            html = await session.page.content()
            text = await session.page.evaluate("() => document.body.innerText || ''")

        return StrategyResult(
            success=status < 400,
            final_url=session.page.url,
            html=html,
            visible_text=text,
            http_status=status,
            reason=f"applied rule for {rule.domain}",
        )


def _apply_rewrites(url: str, rule: SiteRule) -> str:
    for rw in rule.url_rewrites:
        new = re.sub(rw.pattern, rw.replacement, url)
        if new != url:
            return new
    return url
