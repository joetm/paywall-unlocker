# paywall-unlocker

## Purpose

Personal-use CLI that takes a paywalled article URL, renders a readable version in the user's default browser, and lets the user print it to PDF. Built for the repo owner's research workflow — they need access to articles behind paywalls of publications they have legitimate interest in, without manually copy-pasting into Reader view every time.

## Hard rules (do not violate)

- **No archiving.** Article content is never written to disk in any persistent form.
- **No caching.** Every invocation fetches fresh. There is no cache directory, no database, no key-value store.
- **Temp files are transient.** The rendered HTML is deleted via `atexit` after the browser opens it. Location is picked by `render._render_dir()`: if `~/snap/firefox/common/` exists (snap Firefox, Ubuntu default), the file goes there because snap-confined Firefox can't read `/tmp` and its `home` interface blocks hidden dirs like `~/.cache`. Otherwise it falls back to `$XDG_CACHE_HOME/paywall-unlocker/` (default `~/.cache/paywall-unlocker/`).
- **One URL at a time.** No batch mode, no queue, no watchlist. If a future change proposes a "process N URLs" feature, push back — it contradicts the one-time-read model.
- **No login or payment actions.** The agent's system prompt explicitly forbids logging in, creating accounts, or completing purchase flows. If a bypass requires credentials, the tool fails cleanly rather than scripting the login.

## Architecture at a glance

```
cli.py → orchestrator.py
              ├── baseline load              (default UA, no rule — establishes word-count floor)
              ├── strategies/bpc.py          (site-specific rule from rules/sites.yaml)
              ├── strategies/googlebot.py    (UA swap + referer)
              ├── strategies/amp.py          (AMP URL variants)
              ├── strategies/print_view.py   (print URL variants)
              └── agent/loop.py              (Ollama fallback, max 8 turns)
                     ↓
              extractor.py (trafilatura)
                     ↓
              render.py (printable HTML template)
                     ↓
              webbrowser.open() → user prints → atexit deletes temp file
```

**Baseline-vs-strategy diff signal.** The orchestrator does a default-UA load *before* any strategy runs and uses its visible-text word count as a floor. If baseline is already CLEAR with ≥`MIN_BASELINE_CLEAR_WORDS` words (free article), strategies are skipped entirely. Otherwise each strategy's CLEAR result is downgraded to SUSPECTED unless it adds ≥`MIN_UNLOCK_DELTA_WORDS` words or hits ≥`MIN_UNLOCK_RATIO`× baseline. This blocks the false-positive where stripping `.barrier` selectors produces a clean-looking but content-free teaser. Tunables live at the top of `orchestrator.py`.

**Fallback-only agent.** Scripted strategies run first because they're fast and deterministic. The Ollama agent is only invoked when none of them clears the detector (after baseline-aware downgrade). This keeps the common case snappy and saves tokens.

## UA wiring (do not regress)

Playwright's `BrowserContext.user_agent` is a **construction-time** parameter — there is no `set_user_agent`. Setting `User-Agent` via `page.set_extra_http_headers` is fragile across versions, and patching `navigator.userAgent` via `add_init_script` only affects what client-side JS sees, *not* the HTTP `User-Agent` header that paywalls actually inspect.

The single supported way to swap UAs is `browser.prepare_session(session, rule, ua=...)`, which closes the current context and builds a new one with `user_agent=...` and `extra_http_headers={"Referer": ...}` set at construction. All strategies and the agent's `set_user_agent` tool go through it. Don't reintroduce a `configure_for`-style header-swap shortcut — it silently breaks FT and similar sites that decide what HTML to serve based on the first request's UA.

When debugging, set `UNLOCK_DEBUG=1` (or pass `--debug`) to log the navigation request's outbound `User-Agent` from `strategies/base.py:_goto_and_capture`. That's the ground truth.

## Rule file schema (`rules/sites.yaml`)

```yaml
<domain>:
  user_agent: googlebot | bingbot | facebookexternalhit | default
  referer: <url>                      # optional
  clear_cookies: true | false         # clear cookies for this domain before load
  remove_selectors:                   # CSS selectors to strip after load
    - "#paywall-gate"
  url_rewrites:                       # optional regex rewrites
    - from: "^https://example.com/(.+)$"
      to:   "https://example.com/$1?amp=1"
  block_patterns:                     # request URLs to block
    - "*/paywall.js"
```

### Adding a new site

1. Reproduce the paywall: `unlock --debug <url>` and observe the per-strategy `Δ=±N` deltas in the log. A strategy that prints `Δ=+0` is doing nothing useful — the diff signal is the source of truth, not the strategy's "success" reason.
2. Try a workaround manually (swap UA with curl, try `/amp`, etc.). Once something works, encode it as a rule.
3. Add the domain to `rules/sites.yaml`, test again with `unlock --debug <url>`, confirm `bpc` produces a positive Δ over baseline.
4. Keep the rule file minimal — only domains the user actually uses.

## Agent invocation policy

- Invoked only when all scripted strategies fail to clear the paywall detector.
- Hard cap: 8 tool-call turns.
- Allowed tools: navigate, set_user_agent, click (for cookie banners), remove_element, get_page_summary, try_url_variants, check_paywall, done.
- **Disallowed**: filling form fields, submitting logins, clicking "subscribe" / "purchase" / "continue with email" elements. The system prompt enforces this and the tool set does not expose `fill` or `submit`.
- Model: `qwen2.5:7b` default (good tool-calling, 7B fits on most laptops). `llama3.1:8b` alternative. Override with `--model`.

## Legal / ethical framing

This is a tool for the repo owner to read articles they have legitimate research interest in. It does not redistribute content, does not defeat DRM, and does not archive anything. Using it to mass-download content, share extractions, or circumvent subscriptions for commercial purposes is out of scope for the project and unsupported.

## Dev commands

```
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
playwright install chromium

pytest                       # unit tests (no network)
unlock --debug <url>         # manual e2e
ruff check src tests         # lint
```

## What not to add

- Persistent cache of extracted articles.
- Batch processing (`unlock --file urls.txt`, `unlock --watch-rss`, etc.).
- Browser extension or bookmarklet.
- Archive.ph / 12ft.io lookups — these return a mirrored copy, not the live article, and the user explicitly excluded them.
- Auto-login or credential storage.
- A "share" or "export to X" feature.

If one of these seems necessary, it almost certainly means the scope has drifted. Ask before building.
