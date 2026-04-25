"""Loader for rules/sites.yaml.

Rules are user-editable data, not code. This module loads, validates, and looks
up rules by URL. Invalid entries raise on load so typos surface immediately.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import yaml

UserAgentName = Literal["googlebot", "bingbot", "facebookexternalhit", "default"]

VALID_UA_NAMES = {"googlebot", "bingbot", "facebookexternalhit", "default"}


@dataclass(frozen=True)
class UrlRewrite:
    pattern: str
    replacement: str


@dataclass(frozen=True)
class SiteRule:
    domain: str
    user_agent: UserAgentName = "default"
    referer: str | None = None
    clear_cookies: bool = False
    remove_selectors: tuple[str, ...] = ()
    url_rewrites: tuple[UrlRewrite, ...] = ()
    block_patterns: tuple[str, ...] = ()


def _normalize_domain(host: str) -> str:
    """Strip leading 'www.' so ft.com and www.ft.com share a rule."""
    host = host.lower().strip()
    if host.startswith("www."):
        host = host[4:]
    return host


def _parse_rule(domain: str, data: dict) -> SiteRule:
    ua = data.get("user_agent", "default")
    if ua not in VALID_UA_NAMES:
        raise ValueError(
            f"rules/sites.yaml [{domain}]: user_agent '{ua}' not in {sorted(VALID_UA_NAMES)}"
        )

    rewrites_raw = data.get("url_rewrites") or []
    rewrites: list[UrlRewrite] = []
    for i, rw in enumerate(rewrites_raw):
        if not isinstance(rw, dict) or "from" not in rw or "to" not in rw:
            raise ValueError(
                f"rules/sites.yaml [{domain}] url_rewrites[{i}]: expected {{from, to}}"
            )
        rewrites.append(UrlRewrite(pattern=rw["from"], replacement=rw["to"]))

    return SiteRule(
        domain=domain,
        user_agent=ua,
        referer=data.get("referer"),
        clear_cookies=bool(data.get("clear_cookies", False)),
        remove_selectors=tuple(data.get("remove_selectors") or ()),
        url_rewrites=tuple(rewrites),
        block_patterns=tuple(data.get("block_patterns") or ()),
    )


def load_rules(path: Path | None = None) -> dict[str, SiteRule]:
    """Load and validate the rules file. Raises ValueError on malformed entries."""
    if path is None:
        path = Path(__file__).resolve().parent.parent.parent / "rules" / "sites.yaml"
    with path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: top-level must be a mapping of domain -> rule")
    return {
        _normalize_domain(domain): _parse_rule(_normalize_domain(domain), body)
        for domain, body in raw.items()
    }


def lookup(url: str, rules: dict[str, SiteRule]) -> SiteRule | None:
    """Return the rule for url's host, walking up subdomains (a.b.ft.com -> b.ft.com -> ft.com)."""
    host = _normalize_domain(urlparse(url).hostname or "")
    if not host:
        return None
    parts = host.split(".")
    for i in range(len(parts) - 1):
        candidate = ".".join(parts[i:])
        if candidate in rules:
            return rules[candidate]
    return None
