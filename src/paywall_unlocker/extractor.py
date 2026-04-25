"""Trafilatura-based article extraction.

Takes the final HTML of a successful strategy and returns the clean article
body (title, byline, date, main text) as structured data.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Article:
    title: str
    author: str | None
    date: str | None
    body_html: str
    source_url: str


def extract(html: str, source_url: str) -> Article | None:
    """Return an Article or None if extraction fails."""
    import trafilatura
    from trafilatura.settings import use_config

    config = use_config()
    config.set("DEFAULT", "EXTRACTION_TIMEOUT", "20")

    extracted = trafilatura.extract(
        html,
        output_format="xml",
        with_metadata=True,
        include_links=True,
        include_images=False,
        favor_recall=True,
        url=source_url,
        config=config,
    )
    if not extracted:
        return None

    metadata = trafilatura.extract_metadata(html, default_url=source_url)
    body_html = trafilatura.extract(
        html,
        output_format="html",
        include_links=True,
        include_images=False,
        favor_recall=True,
        url=source_url,
        config=config,
    ) or ""

    return Article(
        title=(metadata.title if metadata and metadata.title else "Untitled"),
        author=(metadata.author if metadata and metadata.author else None),
        date=(metadata.date if metadata and metadata.date else None),
        body_html=body_html,
        source_url=source_url,
    )
