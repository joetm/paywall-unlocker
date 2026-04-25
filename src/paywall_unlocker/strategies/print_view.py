"""Try print-view URL variants. Some CMSes expose `?print=1` or `/print`."""

from __future__ import annotations

from urllib.parse import urlparse, urlunparse

from ..browser import Session, prepare_session
from ..rules import SiteRule
from .base import Strategy, StrategyResult, _goto_and_capture


def print_variants(url: str) -> list[str]:
    p = urlparse(url)
    path = p.path.rstrip("/")
    variants: list[str] = []
    # Suffix-style
    variants.append(urlunparse(p._replace(path=path + "/print")))
    variants.append(urlunparse(p._replace(path=path + "/printer")))
    # Query-style
    for kv in ("print=1", "output=print", "view=print", "format=print"):
        variants.append(urlunparse(p._replace(query=_add_query(p.query, kv))))
    # Dedup preserving order
    seen: set[str] = set()
    out: list[str] = []
    for v in variants:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


def _add_query(existing: str, kv: str) -> str:
    return f"{existing}&{kv}" if existing else kv


class PrintViewStrategy(Strategy):
    name = "print_view"

    async def attempt(
        self, session: Session, url: str, rule: SiteRule | None
    ) -> StrategyResult:
        await prepare_session(session, rule)
        last_status = 0
        last_variant = url
        for variant in print_variants(url):
            try:
                html, text, status = await _goto_and_capture(session, variant)
            except Exception:
                last_variant = variant
                continue
            last_status = status
            last_variant = variant
            if status < 400 and len(text.split()) > 150:
                return StrategyResult(
                    success=True,
                    final_url=session.page.url,
                    html=html,
                    visible_text=text,
                    http_status=status,
                    reason=f"print variant loaded: {variant}",
                )
        return StrategyResult(
            success=False,
            final_url=last_variant,
            html="",
            visible_text="",
            http_status=last_status,
            reason="no print variant returned a readable page",
        )
