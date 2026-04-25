"""Ollama tool-use loop. Capped at 8 turns."""

from __future__ import annotations

from typing import Any

from rich.console import Console

from ..browser import Session
from ..rules import SiteRule
from ..strategies.base import StrategyResult
from .tools import TOOL_SCHEMAS, AgentContext, build_result, dispatch

MAX_TURNS = 8

SYSTEM_PROMPT = """You are a paywall-bypass helper running inside a personal-use research tool.

Your ONE job: make the article body readable in the browser.

Hard rules:
- NEVER click login, sign-in, subscribe, purchase, or "continue with email" buttons.
- NEVER fill any form fields (you have no tool for that, and requesting it will be refused).
- NEVER create accounts or use credentials.
- If getting the article requires payment or login, call done(success=False, reason="needs credentials").

Approach:
1. Call get_page_summary to see what's on the page.
2. If a cookie/GDPR banner blocks the view, identify its "accept" or "close" button from the summary and click it.
3. If a paywall overlay is visible, call remove_element with a specific selector for it.
4. If the current UA isn't a crawler, try set_user_agent("googlebot") and re-check.
5. Try try_url_variants to get AMP/print URLs, then navigate to one.
6. Between actions, call check_paywall to see if the page is readable.
7. Call done(success=True, reason=...) as soon as check_paywall returns 'clear' or 'suspected' with a reasonable word count.
8. Give up after a few attempts rather than looping forever. You have at most 8 turns.
"""


async def run_agent(
    session: Session,
    url: str,
    rule: SiteRule | None,
    best_so_far: StrategyResult | None,
    model: str = "qwen2.5:7b",
    console: Console | None = None,
) -> StrategyResult | None:
    """Run the Ollama agent loop. Returns the final page result, or None on failure."""
    try:
        import ollama
    except ImportError:
        if console:
            console.log("[red]ollama python SDK not installed; skipping agent fallback[/]")
        return None

    ctx = AgentContext(session=session, url=url, rule=rule)

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"URL: {url}\n"
                f"Scripted strategies (BPC rule, googlebot, AMP, print) all failed to clear the paywall.\n"
                f"Start by calling get_page_summary, then decide what to do. "
                f"Remember: no logins, no purchases, max 8 turns, end with done()."
            ),
        },
    ]

    client = ollama.AsyncClient()

    for turn in range(MAX_TURNS):
        if console:
            console.log(f"[cyan]agent turn {turn + 1}/{MAX_TURNS}[/]")
        try:
            response = await client.chat(
                model=model,
                messages=messages,
                tools=TOOL_SCHEMAS,
                options={"temperature": 0.0},
            )
        except Exception as e:
            if console:
                console.log(f"[red]  ollama.chat failed:[/] {e}")
            return None

        msg = response["message"]
        messages.append(msg)
        tool_calls = msg.get("tool_calls") or []

        if not tool_calls:
            # Model answered without a tool call; treat as implicit give-up.
            if console:
                console.log("[yellow]  agent returned no tool calls; stopping[/]")
            break

        for call in tool_calls:
            fn = call["function"]["name"]
            args = call["function"].get("arguments") or {}
            if isinstance(args, str):
                import json
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}

            if console:
                console.log(f"  [magenta]tool:[/] {fn}({args})")

            if fn == "done":
                await _capture_into_ctx(ctx)
                success = bool(args.get("success", False))
                reason = str(args.get("reason", "agent called done()"))
                if console:
                    console.log(f"  [green]done:[/] success={success} reason={reason}")
                return build_result(ctx, reason=reason, success=success) if success else (
                    build_result(ctx, reason=reason, success=False) if best_so_far is None else best_so_far
                )

            output = await dispatch(ctx, fn, args)
            messages.append(
                {
                    "role": "tool",
                    "content": output,
                    "name": fn,
                }
            )

    # Exhausted turns without calling done(). Return whatever state the page is in.
    await _capture_into_ctx(ctx)
    return build_result(ctx, reason="agent hit turn limit", success=False)


async def _capture_into_ctx(ctx: AgentContext) -> None:
    try:
        ctx.last_html = await ctx.session.page.content()
        ctx.last_text = await ctx.session.page.evaluate("() => document.body.innerText || ''")
    except Exception:
        pass
