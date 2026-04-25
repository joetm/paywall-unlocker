"""Generic Googlebot user-agent + Referer: google.com strategy.

Works on any site that serves full content to search crawlers without
requiring a site-specific rule.
"""

from __future__ import annotations

from ..browser import Session, prepare_session
from ..rules import SiteRule
from .base import Strategy, StrategyResult, _goto_and_capture


class GooglebotStrategy(Strategy):
    name = "googlebot"

    async def attempt(
        self, session: Session, url: str, rule: SiteRule | None
    ) -> StrategyResult:
        synthetic = SiteRule(
            domain="*",
            user_agent="googlebot",
            referer="https://www.google.com/",
            clear_cookies=True,
        )
        await prepare_session(session, synthetic)
        html, text, status = await _goto_and_capture(session, url)
        return StrategyResult(
            success=status < 400,
            final_url=session.page.url,
            html=html,
            visible_text=text,
            http_status=status,
            reason="UA=Googlebot, Referer=google.com, cookies cleared",
        )
