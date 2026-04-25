"""Try AMP URL variants. Many publishers serve an AMP page without a paywall."""

from __future__ import annotations

from urllib.parse import urlparse, urlunparse

from ..browser import Session, prepare_session
from ..rules import SiteRule
from .base import Strategy, StrategyResult, _goto_and_capture


def amp_variants(url: str) -> list[str]:
    """Return candidate AMP URLs ordered from most to least likely."""
    p = urlparse(url)
    path = p.path.rstrip("/")
    variants: list[str] = []

    # /amp suffix
    if not path.endswith("/amp"):
        variants.append(urlunparse(p._replace(path=path + "/amp")))

    # /amp/ prefix after first segment (e.g. /news/foo -> /amp/news/foo)
    if path:
        variants.append(urlunparse(p._replace(path="/amp" + path)))

    # query param
    variants.append(urlunparse(p._replace(query=_add_query(p.query, "outputType=amp"))))
    variants.append(urlunparse(p._replace(query=_add_query(p.query, "amp=1"))))

    # amp. subdomain
    if p.hostname and not p.hostname.startswith("amp."):
        amp_host = "amp." + p.hostname.removeprefix("www.")
        variants.append(urlunparse(p._replace(netloc=amp_host)))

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


class AmpStrategy(Strategy):
    name = "amp"

    async def attempt(
        self, session: Session, url: str, rule: SiteRule | None
    ) -> StrategyResult:
        await prepare_session(session, rule)  # keep rule's UA/referer if any
        last_status = 0
        last_variant = url
        for variant in amp_variants(url):
            try:
                html, text, status = await _goto_and_capture(session, variant)
            except Exception as e:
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
                    reason=f"AMP variant loaded: {variant}",
                )
        return StrategyResult(
            success=False,
            final_url=last_variant,
            html="",
            visible_text="",
            http_status=last_status,
            reason="no AMP variant returned a readable page",
        )
