"""Playwright context factory. One browser session per `unlock` invocation.

The Playwright `BrowserContext` user-agent is a *construction-time* parameter —
once a context is built, you can't change its UA. So `prepare_session` rebuilds
the context (and page) with the right UA whenever a strategy needs a different
one. This is the only way to get the right `User-Agent` header on the initial
navigation request, which is what paywalled sites actually look at.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .rules import SiteRule, UserAgentName

if TYPE_CHECKING:
    from playwright.async_api import Browser, BrowserContext, Page


UA_STRINGS: dict[UserAgentName, str] = {
    "googlebot": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "bingbot": "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
    "facebookexternalhit": (
        "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"
    ),
    "default": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
}


@dataclass
class Session:
    """Holds the live Playwright objects for one unlock invocation.

    `context` and `page` are replaced by `prepare_session` between strategies.
    """

    browser: "Browser"
    context: "BrowserContext"
    page: "Page"


@asynccontextmanager
async def launch_session(headless: bool = True):
    """Create a browser + initial default-UA context + page; tear down on exit."""
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=headless)
        context = await browser.new_context(user_agent=UA_STRINGS["default"])
        page = await context.new_page()
        session = Session(browser=browser, context=context, page=page)
        try:
            yield session
        finally:
            try:
                await session.context.close()
            except Exception:
                pass
            await browser.close()


async def prepare_session(
    session: Session, rule: SiteRule | None, ua: UserAgentName | None = None
) -> None:
    """Replace the session's context and page so the next navigation uses `ua`.

    `ua` overrides `rule.user_agent` if given (used by the agent to swap UAs
    mid-flight). Headers (User-Agent + Referer) are set at context construction;
    `block_patterns` are wired up via `page.route` on the new page.
    """
    effective_ua: UserAgentName = ua or (rule.user_agent if rule else "default")
    referer = rule.referer if rule and rule.referer else None

    context_kwargs: dict = {"user_agent": UA_STRINGS[effective_ua]}
    if referer:
        # extra_http_headers on the context applies to every request the page makes.
        context_kwargs["extra_http_headers"] = {"Referer": referer}

    # Close the previous context (and its pages) before opening a new one — keeps
    # us from accumulating orphaned contexts across strategies.
    try:
        await session.context.close()
    except Exception:
        pass

    new_context = await session.browser.new_context(**context_kwargs)
    new_page = await new_context.new_page()

    if rule and rule.block_patterns:
        patterns = rule.block_patterns

        async def _route(route):
            url = route.request.url
            if any(_glob_match(p, url) for p in patterns):
                await route.abort()
            else:
                await route.continue_()

        await new_page.route("**/*", _route)

    session.context = new_context
    session.page = new_page


def _glob_match(pattern: str, url: str) -> bool:
    """Minimal glob: '*' matches any substring."""
    import fnmatch

    return fnmatch.fnmatch(url, pattern)


async def strip_selectors(session: Session, selectors: tuple[str, ...]) -> None:
    """Remove nodes matching each selector from the live page."""
    if not selectors:
        return
    js = """
    (selectors) => {
      for (const sel of selectors) {
        document.querySelectorAll(sel).forEach(el => el.remove());
      }
    }
    """
    await session.page.evaluate(js, list(selectors))
