from __future__ import annotations

from mycinema_downloader import analyzer


class FakeHeaders(dict):
    def get_content_type(self):
        return "text/html"


class FakeResponse:
    headers = FakeHeaders({"Content-Length": "120"})

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return "https://site.example/watch"

    def read(self, size=-1):
        return b"""
        <html><video src="/media/movie.mp4"></video>
        <source src="https://cdn.example/clip.webm">
        <a href="/files/stream.m3u8">stream</a>
        <a href="/page">page</a></html>
        """


class FakeOpener:
    def open(self, request, timeout=0):
        return FakeResponse()


def test_analyzer_finds_explicit_media_urls_and_resolves_relative_paths(monkeypatch):
    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: FakeOpener())

    candidates = analyzer.analyze_url("https://site.example/watch")

    assert [(item.kind, item.url) for item in candidates] == [
        ("File video", "https://site.example/media/movie.mp4"),
        ("File video", "https://cdn.example/clip.webm"),
        ("HLS", "https://site.example/files/stream.m3u8"),
    ]


def test_analyzer_classifies_direct_hls_manifest(monkeypatch):
    class HLSResponse(FakeResponse):
        headers = FakeHeaders({"Content-Length": "50", "Content-Type": "application/vnd.apple.mpegurl"})

        def geturl(self):
            return "https://media.example/live.m3u8"

    class HLSOpener:
        def open(self, request, timeout=0):
            return HLSResponse()

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: HLSOpener())

    candidates = analyzer.analyze_url("https://media.example/live.m3u8")

    assert len(candidates) == 1
    assert candidates[0].kind == "HLS"
    assert candidates[0].url == "https://media.example/live.m3u8"


def test_analyzer_finds_lazy_video_sources_and_video_metadata(monkeypatch):
    class LazyResponse(FakeResponse):
        def read(self, size=-1):
            return (
                b"<html><video data-src=\"/lazy/movie.mp4\"></video>"
                b"<source data-video-src=\"https://cdn.example/hidden.webm\">"
                b"<meta property=\"og:video:secure_url\" content=\"https://cdn.example/meta.mp4\">"
                b"<meta name=\"description\" content=\"not a video\">"
                b"<a href=\"/archive/movie.avi\">download</a></html>"
            )

    class LazyOpener:
        def open(self, request, timeout=0):
            return LazyResponse()

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: LazyOpener())

    candidates = analyzer.analyze_url("https://site.example/watch")

    assert [item.url for item in candidates] == [
        "https://site.example/lazy/movie.mp4",
        "https://cdn.example/hidden.webm",
        "https://cdn.example/meta.mp4",
        "https://site.example/archive/movie.avi",
    ]