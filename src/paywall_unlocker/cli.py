"""CLI entry point for `unlock`."""

from __future__ import annotations

import asyncio
import os
import sys
import webbrowser
from functools import partial

import typer
from rich.console import Console

from .agent import run_agent
from .browser import launch_session
from .extractor import extract
from .orchestrator import run
from .render import render_to_tempfile
from .rules import load_rules

app = typer.Typer(add_completion=False, help="Read a paywalled article for one-time PDF print.")


@app.command()
def unlock(
    url: str = typer.Argument(..., help="Paywalled article URL"),
    model: str = typer.Option("qwen2.5:7b", help="Ollama model for the agent fallback"),
    no_agent: bool = typer.Option(False, "--no-agent", help="Disable the Ollama agent fallback"),
    keep_open: bool = typer.Option(False, "--keep-open", help="Don't delete the temp HTML on exit"),
    debug: bool = typer.Option(False, "--debug", help="Verbose strategy and agent trace"),
    headed: bool = typer.Option(False, "--headed", help="Run Chromium in headed mode (for debugging)"),
):
    """Fetch URL, render clean HTML, open in browser."""
    console = Console(stderr=True)
    if debug:
        os.environ["UNLOCK_DEBUG"] = "1"
    rules = load_rules()
    console.print(f"[cyan]unlock[/] {url}")
    console.print("[dim]launching headless Chromium…[/]")

    outcome = asyncio.run(
        _pipeline(
            url=url,
            rules=rules,
            model=model,
            use_agent=not no_agent,
            debug=debug,
            headless=not headed,
            console=console,
        )
    )

    _print_strategy_chain(console, outcome["attempts"], outcome.get("strategy_used"))

    if not outcome["success"]:
        console.print("[red]Failed to produce a readable page.[/]")
        raise typer.Exit(code=1)

    path = outcome["path"]
    console.print(f"[green]✓[/] rendered: {path}")
    console.print("Opening in browser — use File > Print (Ctrl/Cmd+P) to save as PDF.")
    webbrowser.open(path.as_uri())

    if keep_open:
        console.print(f"[yellow]--keep-open set; file will NOT be deleted:[/] {path}")
        return

    # webbrowser.open() returns before the browser has actually loaded the file
    # (especially with an already-running Firefox, where the open is dispatched
    # via remote command). Block here so atexit doesn't delete the temp file
    # out from under the browser.
    try:
        input("Press Enter when done to delete the temp file… ")
    except (EOFError, KeyboardInterrupt):
        pass


async def _pipeline(*, url, rules, model, use_agent, debug, headless, console):
    agent_fn = None
    if use_agent:
        agent_fn = partial(_agent_adapter, model=model, console=console)

    async with launch_session(headless=headless) as session:
        outcome = await run(
            session=session,
            url=url,
            rules=rules,
            agent_fn=agent_fn,
            console=console,
        )
        if not outcome.success or outcome.result is None:
            return {
                "success": False,
                "attempts": outcome.attempts,
                "strategy_used": outcome.strategy_used,
            }

        article = extract(outcome.result.html, source_url=outcome.result.final_url)
        if article is None:
            return {
                "success": False,
                "attempts": outcome.attempts,
                "strategy_used": outcome.strategy_used,
            }

    path = render_to_tempfile(article, keep=False)  # unlinked at atexit
    return {
        "success": True,
        "path": path,
        "attempts": outcome.attempts,
        "strategy_used": outcome.strategy_used,
    }


def _print_strategy_chain(console, attempts, strategy_used):
    """Always-visible summary of what was tried and what won."""
    state_marker = {"clear": "[green]✓[/]", "suspected": "[yellow]?[/]", "confirmed": "[red]✗[/]"}
    console.print("[cyan]strategies tried:[/]")
    for name, state, reason in attempts:
        console.print(f"  {state_marker[state.value]} {name}: {reason}")
    if strategy_used:
        console.print(f"[cyan]used:[/] {strategy_used}")


async def _agent_adapter(session, url, rule, best, *, model, console):
    return await run_agent(
        session=session, url=url, rule=rule, best_so_far=best, model=model, console=console
    )


def main() -> None:
    """setuptools entry point."""
    try:
        app()
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
