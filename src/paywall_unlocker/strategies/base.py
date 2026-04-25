"""Strategy protocol. A strategy attempts to load a paywall-free version of `url`."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Protocol

from ..browser import Session
from ..rules import SiteRule


@dataclass
class StrategyResult:
    success: bool
    final_url: str
    html: str
    visible_text: str
    http_status: int
    reason: str


class Strategy(Protocol):
    name: str

    async def attempt(
        self, session: Session, url: str, rule: SiteRule | None
    ) -> StrategyResult:
        ...


async def _goto_and_capture(session: Session, url: str) -> tuple[str, str, int]:
    """Navigate, wait for network idle (with fallback), return (html, visible_text, status).

    When `UNLOCK_DEBUG` is set, log the navigation request's User-Agent to stderr —
    this is the only way to verify a UA swap actually reached the wire.
    """
    if os.environ.get("UNLOCK_DEBUG"):
        def _log_request(req):
            if req.is_navigation_request():
                ua = req.headers.get("user-agent", "<missing>")
                sys.stderr.write(f"[debug] {req.method} {req.url}  UA={ua!r}\n")
        session.page.once("request", _log_request)

    response = await session.page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    try:
        await session.page.wait_for_load_state("networkidle", timeout=8_000)
    except Exception:
        pass  # some sites never reach networkidle; DOM is enough
    html = await session.page.content()
    visible_text = await session.page.evaluate("() => document.body.innerText || ''")
    status = response.status if response else 0
    return html, visible_text, status
