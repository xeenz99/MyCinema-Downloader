import json

import pytest

from mycinema_downloader import dom_results as dom
from mycinema_downloader.security import UnsafeURLError

PAGE = "https://example.test/dir/page.html"


def test_decode_relative_absolute_and_duplicate_references():
    payload = json.dumps([
        "movie.mp4?token=abc#part", "./movie.mp4?token=abc",
        "/stream.m3u8", "https://example.test/manifest.mpd",
        "https://example.test/other.webm",
    ])
    assert dom.decode_dom_urls(payload, PAGE) == (
        "https://example.test/dir/movie.mp4?token=abc",
        "https://example.test/stream.m3u8",
        "https://example.test/manifest.mpd",
        "https://example.test/other.webm",
    )


def test_decode_rejects_non_media_and_untrusted_origins():
    payload = json.dumps([
        "http://example.test/movie.mp4", "//other.test/movie.mp4",
        "https://127.0.0.1/movie.mp4", "https://example.test:444/movie.mp4",
        "https://user@example.test/movie.mp4", "file:///tmp/movie.mp4",
        "blob:https://example.test/movie.mp4", "data:video/mp4,abc",
        "https://example.test/a.html", "/a.mp4\n", "/a\\b.mp4",
        "/a" + "x" * 4096 + ".mp4", None, {}, 3,
    ])
    assert dom.decode_dom_urls(payload, PAGE) == ()


@pytest.mark.parametrize("payload", [
    "{}", "null", "not-json", json.dumps(["/x.mp4"] * 51),
    " " * 256001, "[" * 10000 + "]" * 10000,
])
def test_decode_rejects_malformed_or_oversized_results(payload):
    with pytest.raises(ValueError):
        dom.decode_dom_urls(payload, PAGE)


def test_candidates_validate_only_original_origin(monkeypatch):
    calls = []
    monkeypatch.setattr(dom, "validate_public_http_url", lambda url: calls.append(url) or url)
    result = dom.validated_dom_candidates(json.dumps(["/a.mp4", "/b.m3u8", "/c.mpd", "//other.test/d.mp4"]), PAGE)
    assert calls == [PAGE]
    assert [item.kind for item in result] == ["File video", "HLS", "DASH"]


def test_private_origin_failure_prevents_all_candidates(monkeypatch):
    def reject(url):
        raise UnsafeURLError("private")
    monkeypatch.setattr(dom, "validate_public_http_url", reject)
    with pytest.raises(UnsafeURLError):
        dom.validated_dom_candidates('["/a.mp4"]', PAGE)


def test_no_results_do_not_trigger_dns(monkeypatch):
    def unexpected(url):
        raise AssertionError("no DNS expected")
    monkeypatch.setattr(dom, "validate_public_http_url", unexpected)
    assert dom.validated_dom_candidates('["//other.test/a.mp4"]', PAGE) == ()
