"""Build a standalone printable HTML file from an extracted Article.

The HTML has print-friendly CSS (serif body, 18rem measure, no sidebars). The
file lives under the user's cache dir and is deleted at process exit. We avoid
/tmp because snap-confined Firefox (the Ubuntu default) can't read from there.
"""

from __future__ import annotations

import atexit
import html
import os
import tempfile
from pathlib import Path

from .extractor import Article


def _render_dir() -> Path:
    """Pick a directory the user's browser can actually read.

    Snap Firefox (Ubuntu default) is confined: its `home` interface blocks
    hidden dirs like ~/.cache, and /tmp is invisible entirely. ~/snap/firefox/common
    is inside the snap's own writable area and is always readable by it. If that
    dir doesn't exist (no snap firefox), fall back to ~/.cache.
    """
    snap = Path(os.path.expanduser("~/snap/firefox/common"))
    if snap.is_dir():
        d = snap / "paywall-unlocker"
    else:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
        d = Path(base) / "paywall-unlocker"
    d.mkdir(parents=True, exist_ok=True)
    return d

_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{
    font-family: Georgia, 'Times New Roman', serif;
    max-width: 42rem;
    margin: 2rem auto;
    padding: 0 1.25rem;
    line-height: 1.6;
    color: #111;
    background: #fafafa;
  }}
  h1 {{ font-size: 1.9rem; line-height: 1.2; margin-bottom: 0.4rem; }}
  .meta {{ color: #555; font-size: 0.9rem; margin-bottom: 2rem; }}
  .meta a {{ color: #555; }}
  article p {{ margin: 1rem 0; }}
  article img {{ max-width: 100%; height: auto; }}
  article blockquote {{ border-left: 3px solid #ccc; padding-left: 1rem; color: #444; }}
  article a {{ color: #0645ad; }}
  @media print {{
    body {{ background: white; margin: 0; }}
    .no-print {{ display: none; }}
  }}
  .source-note {{ margin-top: 3rem; padding-top: 1rem; border-top: 1px solid #ddd; font-size: 0.85rem; color: #666; }}
</style>
</head>
<body>
  <h1>{title}</h1>
  <div class="meta">
    {byline}
    <a href="{source_url}">{source_url}</a>
  </div>
  <article>
    {body_html}
  </article>
  <p class="source-note no-print">
    Rendered by paywall-unlocker for one-time reading. This file will be deleted when the CLI exits.
  </p>
</body>
</html>
"""


def render_to_tempfile(article: Article, keep: bool = False) -> Path:
    """Write the article to a /tmp HTML file; schedule deletion unless `keep`."""
    byline_parts = []
    if article.author:
        byline_parts.append(html.escape(article.author))
    if article.date:
        byline_parts.append(html.escape(article.date))
    byline = (" · ".join(byline_parts) + " · ") if byline_parts else ""

    page = _TEMPLATE.format(
        title=html.escape(article.title),
        byline=byline,
        source_url=html.escape(article.source_url),
        body_html=article.body_html,  # trafilatura output is already clean HTML
    )

    tmp = tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".html",
        prefix="paywall-unlocker-",
        dir=_render_dir(),
        delete=False,
        encoding="utf-8",
    )
    tmp.write(page)
    tmp.close()
    path = Path(tmp.name)

    if not keep:
        atexit.register(_safe_unlink, path)
    return path


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
