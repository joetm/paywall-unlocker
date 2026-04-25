from pathlib import Path

import pytest

from paywall_unlocker.rules import load_rules, lookup


def write_rules(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "sites.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_loads_shipped_rules():
    rules = load_rules()
    assert "ft.com" in rules
    assert rules["ft.com"].user_agent == "googlebot"
    assert rules["ft.com"].clear_cookies is True


def test_lookup_walks_subdomains():
    rules = load_rules()
    assert lookup("https://www.ft.com/content/x", rules) is not None
    assert lookup("https://markets.ft.com/data/x", rules) is not None
    assert lookup("https://example.invalid/x", rules) is None


def test_rejects_unknown_user_agent(tmp_path):
    p = write_rules(tmp_path, "example.com:\n  user_agent: pretendbot\n")
    with pytest.raises(ValueError, match="pretendbot"):
        load_rules(p)


def test_rejects_malformed_url_rewrite(tmp_path):
    p = write_rules(
        tmp_path,
        "example.com:\n  url_rewrites:\n    - notadict\n",
    )
    with pytest.raises(ValueError, match="url_rewrites"):
        load_rules(p)


def test_normalizes_www_prefix(tmp_path):
    p = write_rules(tmp_path, "www.example.com:\n  user_agent: googlebot\n")
    rules = load_rules(p)
    assert "example.com" in rules
    assert "www.example.com" not in rules
