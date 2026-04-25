"""Agent tools. Each function returns a string the LLM will read back.

The tool set is intentionally narrow: no `fill`, `submit`, or form-interaction
tools — the agent must not attempt logins or purchases.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..browser import Session, prepare_session
from ..detect import PaywallState, detect
from ..rules import SiteRule, UserAgentName
from ..strategies.amp import amp_variants
from ..strategies.base import StrategyResult
from ..strategies.print_view import print_variants


@dataclass
class AgentContext:
    session: Session
    url: str
    rule: SiteRule | None
    last_html: str = ""
    last_text: str = ""
    last_status: int = 0
    visited: list[str] = field(default_factory=list)


async def _capture(ctx: AgentContext) -> None:
    ctx.last_html = await ctx.session.page.content()
    ctx.last_text = await ctx.session.page.evaluate("() => document.body.innerText || ''")


async def tool_navigate(ctx: AgentContext, url: str) -> str:
    try:
        response = await ctx.session.page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        ctx.last_status = response.status if response else 0
        ctx.visited.append(url)
        await _capture(ctx)
        return f"Navigated to {url}. HTTP {ctx.last_status}. Body has {len(ctx.last_text.split())} words."
    except Exception as e:
        return f"Navigate failed: {e}"


async def tool_set_user_agent(ctx: AgentContext, name: str) -> str:
    valid = ("googlebot", "bingbot", "facebookexternalhit", "default")
    if name not in valid:
        return f"Invalid UA '{name}'. Must be one of: {', '.join(valid)}."
    ua: UserAgentName = name  # type: ignore[assignment]
    # The current URL may differ from ctx.url if the agent has navigated to a
    # variant. Capture it before recreating the context (which discards page state).
    current = ctx.session.page.url if ctx.session.page.url not in ("", "about:blank") else ctx.url
    await prepare_session(ctx.session, ctx.rule, ua=ua)
    try:
        response = await ctx.session.page.goto(current, wait_until="domcontentloaded", timeout=30_000)
        ctx.last_status = response.status if response else 0
        await _capture(ctx)
        return f"User-agent set to {name} and {current} reloaded. HTTP {ctx.last_status}."
    except Exception as e:
        return f"Reload after UA change failed: {e}"


async def tool_click(ctx: AgentContext, selector: str) -> str:
    try:
        count = await ctx.session.page.locator(selector).count()
        if count == 0:
            return f"No element matches selector {selector!r}."
        await ctx.session.page.locator(selector).first.click(timeout=3_000)
        await _capture(ctx)
        return f"Clicked {selector!r} ({count} matched, first clicked)."
    except Exception as e:
        return f"Click failed: {e}"


async def tool_remove_element(ctx: AgentContext, selector: str) -> str:
    try:
        removed = await ctx.session.page.evaluate(
            "(sel) => document.querySelectorAll(sel).length && "
            "(document.querySelectorAll(sel).forEach(e => e.remove()), true)",
            selector,
        )
        await _capture(ctx)
        return f"Removed elements matching {selector!r}: {bool(removed)}."
    except Exception as e:
        return f"Remove failed: {e}"


async def tool_get_page_summary(ctx: AgentContext) -> str:
    await _capture(ctx)
    title = await ctx.session.page.title()
    snippet = ctx.last_text.strip()[:600]
    buttons = await ctx.session.page.evaluate(
        """() => Array.from(document.querySelectorAll('button, a[role=button]'))
             .map(b => (b.innerText || '').trim()).filter(Boolean).slice(0, 15)"""
    )
    return (
        f"Title: {title}\n"
        f"Visible text snippet: {snippet}\n"
        f"Prominent buttons/links: {buttons}\n"
        f"Word count: {len(ctx.last_text.split())}"
    )


async def tool_try_url_variants(ctx: AgentContext) -> str:
    variants = amp_variants(ctx.url) + print_variants(ctx.url)
    return "Candidate URL variants (pass to navigate):\n" + "\n".join(variants)


async def tool_check_paywall(ctx: AgentContext) -> str:
    await _capture(ctx)
    result = detect(ctx.last_text, http_status=ctx.last_status)
    return f"{result.state.value}: {result.reason} (words={result.visible_word_count})"


def build_result(ctx: AgentContext, reason: str, success: bool) -> StrategyResult:
    return StrategyResult(
        success=success,
        final_url=ctx.session.page.url,
        html=ctx.last_html,
        visible_text=ctx.last_text,
        http_status=ctx.last_status,
        reason=reason,
    )


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "navigate",
            "description": "Load a URL in the browser. Returns the HTTP status and a word-count summary.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "Full URL to load"}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_user_agent",
            "description": "Swap the user-agent and reload the current page. Useful for trying crawler UAs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "enum": ["googlebot", "bingbot", "facebookexternalhit", "default"],
                    }
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click",
            "description": "Click the first element matching a CSS selector. Use ONLY to dismiss cookie banners or close overlays — never for login or subscribe buttons.",
            "parameters": {
                "type": "object",
                "properties": {"selector": {"type": "string"}},
                "required": ["selector"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_element",
            "description": "Remove all DOM nodes matching a CSS selector. Use to strip paywall overlays.",
            "parameters": {
                "type": "object",
                "properties": {"selector": {"type": "string"}},
                "required": ["selector"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_page_summary",
            "description": "Get the page title, a visible-text snippet, and a list of prominent buttons/links.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "try_url_variants",
            "description": "Return a list of candidate AMP and print-view URLs derived from the original URL. Pass one to navigate().",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_paywall",
            "description": "Run the paywall detector on the current page. Returns 'clear', 'suspected', or 'confirmed' with a reason.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "done",
            "description": "End the agent loop. Call this when the page is readable OR when you're out of ideas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "success": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["success", "reason"],
            },
        },
    },
]


async def dispatch(ctx: AgentContext, name: str, args: dict) -> str:
    if name == "navigate":
        return await tool_navigate(ctx, args.get("url", ""))
    if name == "set_user_agent":
        return await tool_set_user_agent(ctx, args.get("name", ""))
    if name == "click":
        return await tool_click(ctx, args.get("selector", ""))
    if name == "remove_element":
        return await tool_remove_element(ctx, args.get("selector", ""))
    if name == "get_page_summary":
        return await tool_get_page_summary(ctx)
    if name == "try_url_variants":
        return await tool_try_url_variants(ctx)
    if name == "check_paywall":
        return await tool_check_paywall(ctx)
    return f"Unknown tool: {name}"
