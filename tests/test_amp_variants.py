from paywall_unlocker.strategies.amp import amp_variants
from paywall_unlocker.strategies.print_view import print_variants


def test_amp_variants_include_suffix_and_query():
    vs = amp_variants("https://www.example.com/news/article")
    assert "https://www.example.com/news/article/amp" in vs
    assert any("outputType=amp" in v for v in vs)
    assert any("amp=1" in v for v in vs)
    assert any(v.startswith("https://amp.example.com/") for v in vs)


def test_amp_variants_dedup():
    vs = amp_variants("https://example.com/foo")
    assert len(vs) == len(set(vs))


def test_amp_variants_does_not_double_suffix():
    vs = amp_variants("https://example.com/foo/amp")
    assert not any(v.endswith("/amp/amp") for v in vs)


def test_print_variants_include_suffix_and_query():
    vs = print_variants("https://example.com/story/123")
    assert "https://example.com/story/123/print" in vs
    assert any("print=1" in v for v in vs)
    assert any("output=print" in v for v in vs)


def test_print_variants_preserve_existing_query():
    vs = print_variants("https://example.com/a?utm=x")
    assert any(v == "https://example.com/a?utm=x&print=1" for v in vs)
