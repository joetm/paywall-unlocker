from paywall_unlocker.detect import PaywallState, detect


def test_clear_on_long_open_article():
    text = "lorem ipsum " * 200
    assert detect(text).state is PaywallState.CLEAR


def test_confirmed_on_marker():
    text = "lorem " * 200 + " Subscribe to continue reading this article."
    r = detect(text)
    assert r.state is PaywallState.CONFIRMED
    assert "subscribe" in r.reason.lower()


def test_confirmed_on_403():
    r = detect("whatever", http_status=403)
    assert r.state is PaywallState.CONFIRMED


def test_suspected_on_short_body():
    r = detect("short article")
    assert r.state is PaywallState.SUSPECTED
    assert r.visible_word_count == 2


def test_marker_case_insensitive():
    text = "ALREADY A SUBSCRIBER? Sign in."
    assert detect(text).state is PaywallState.CONFIRMED
