from unittest.mock import Mock

import pytest

from mycinema_downloader import script_discovery as sd
from mycinema_downloader.controlled_fetch import Resource, ResourceLimitError

PAGE = "https://example.com/dir/index.html"


def setup_fetcher(monkeypatch, html, resources):
    fetcher = Mock()
    def fetch(url):
        if url == PAGE:
            return Resource(PAGE, "text/html", html.encode())
        value = resources[url]
        if isinstance(value, Exception):
            raise value
        kind, body = value
        return Resource(url, kind, body)
    fetcher.fetch.side_effect = fetch
    monkeypatch.setattr(sd, "ControlledFetcher", Mock(return_value=fetcher))
    monkeypatch.setattr(sd, "validate_public_http_url", lambda url: url)
    return fetcher


def test_external_scripts_are_read_not_executed(monkeypatch):
    fetcher = setup_fetcher(monkeypatch,
        '<script src="/app.js"></script><script src="/app.js#two"></script>'
        '<script src="https://other.example/x.js"></script>'
        '<script type="application/json" src="/data.json"></script>',
        {"https://example.com/app.js": ("application/javascript",
            b'const a = "video.mp4"; const b = "/stream.m3u8"; const c = "video.mp4"; '
            b'const d = "https://other.example/a.mp4"; throw Error("not executed");')})
    result = sd.discover_external_scripts(PAGE)
    assert [(x.url, x.kind) for x in result.candidates] == [
        ("https://example.com/dir/video.mp4", "File video"),
        ("https://example.com/stream.m3u8", "HLS"),
    ]
    assert result.inspected == 1
    assert result.skipped == 1
    assert [c.args[0] for c in fetcher.fetch.call_args_list] == [PAGE, "https://example.com/app.js"]


def test_failed_script_does_not_discard_success(monkeypatch):
    setup_fetcher(monkeypatch,
        '<script src="/bad.js"></script><script src="/good.js"></script><script src="/fake.js"></script>',
        {"https://example.com/bad.js": ResourceLimitError("budget"),
         "https://example.com/good.js": ("text/javascript", b'let v = "/movie.mpd";'),
         "https://example.com/fake.js": ("text/html", b'"/bad.mp4"')})
    result = sd.discover_external_scripts(PAGE)
    assert result.inspected == 1 and result.skipped == 2
    assert [c.kind for c in result.candidates] == ["DASH"]


def test_script_and_candidate_budgets(monkeypatch):
    monkeypatch.setattr(sd, "MAX_SCRIPTS", 2)
    monkeypatch.setattr(sd, "MAX_CANDIDATES", 1)
    fetcher = setup_fetcher(monkeypatch,
        '<script src="/one.js"></script><script src="/two.js"></script><script src="/three.js"></script>',
        {"https://example.com/one.js": ("text/javascript", b'"/a.mp4"; "/b.mp4"')})
    result = sd.discover_external_scripts(PAGE)
    assert result.truncated
    assert len(result.candidates) == 1
    assert fetcher.fetch.call_count == 2


def test_non_html_initial_response_is_rejected(monkeypatch):
    fetcher = Mock()
    fetcher.fetch.return_value = Resource(PAGE, "application/json", b"{}")
    monkeypatch.setattr(sd, "ControlledFetcher", Mock(return_value=fetcher))
    with pytest.raises(ResourceLimitError):
        sd.discover_external_scripts(PAGE)


def test_external_script_cancellation_stops_before_next_fetch(monkeypatch):
    from threading import Event
    cancel = Event()
    fetcher = setup_fetcher(monkeypatch, '<script src="/one.js"></script><script src="/two.js"></script>', {})
    def fetch(url):
        if url == PAGE:
            return Resource(PAGE, "text/html", b'<script src="/one.js"></script><script src="/two.js"></script>')
        cancel.set()
        return Resource(url, "text/javascript", b'"/movie.mp4"')
    fetcher.fetch.side_effect = fetch
    with pytest.raises(InterruptedError):
        sd.discover_external_scripts(PAGE, cancel_event=cancel)
    assert [c.args[0] for c in fetcher.fetch.call_args_list] == [PAGE, "https://example.com/one.js"]
