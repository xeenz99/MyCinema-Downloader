from __future__ import annotations

import pytest

from mycinema_downloader import analyzer


class FakeHeaders(dict):
    def get_content_type(self):
        return self.get("Content-Type", "text/html").split(";", 1)[0].strip().lower()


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


def test_analyzer_crawls_bounded_same_origin_pages(monkeypatch):
    pages = {
        "https://site.example/": b'<a href="/catalog">catalog</a><a href="https://other.example/page">external</a>',
        "https://site.example/catalog": b'<video src="/media/episode.mp4"></video><a href="/next">next</a>',
        "https://site.example/next": b'<source src="/media/bonus.webm">',
    }

    class PageResponse(FakeResponse):
        def __init__(self, url):
            self.url = url
            self.headers = FakeHeaders({"Content-Length": "10"})

        def geturl(self):
            return self.url

        def read(self, size=-1):
            return pages[self.url]

    class PagesOpener:
        def open(self, request, timeout=0):
            return PageResponse(request.full_url)

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: PagesOpener())

    candidates = analyzer.analyze_url("https://site.example/", max_pages=10, max_depth=2)

    assert [item.url for item in candidates] == [
        "https://site.example/media/episode.mp4",
        "https://site.example/media/bonus.webm",
    ]


def test_analyzer_respects_page_limit(monkeypatch):
    visited = []

    class PagesOpener:
        def open(self, request, timeout=0):
            visited.append(request.full_url)
            return type("Response", (FakeResponse,), {
                "read": lambda self, size=-1: b'<a href="/two">two</a><video src="/v.mp4"></video>'
            })()

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: PagesOpener())

    analyzer.analyze_url("https://site.example/one", max_pages=1, max_depth=2)

    assert visited == ["https://site.example/one"]

def test_analyzer_extracts_explicit_media_urls_from_inline_script(monkeypatch):
    class ScriptResponse(FakeResponse):
        def read(self, size=-1):
            return (
                b'<script>window.player = {"file": "https:\\/\\/cdn.example\\/video.mp4?token=abc", '
                b'"fallback": "/media/backup.webm"};</script>'
            )

    class ScriptOpener:
        def open(self, request, timeout=0):
            return ScriptResponse()

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: ScriptOpener())
    candidates = analyzer.analyze_url("https://site.example/watch")
    assert [item.url for item in candidates] == [
        "https://cdn.example/video.mp4?token=abc",
        "https://site.example/media/backup.webm",
    ]


def test_analyzer_extracts_iframe_and_data_video_attributes(monkeypatch):
    pages = {
        "https://site.example/watch": b'<iframe src="/embed/player"></iframe><div data-hls="/streams/live.m3u8"></div>',
        "https://site.example/embed/player": b'<video src="/media/embedded.mp4"></video>',
    }
    class PageResponse(FakeResponse):
        def __init__(self, url):
            self.url = url
            self.headers = FakeHeaders({"Content-Length": "10"})
        def geturl(self):
            return self.url
        def read(self, size=-1):
            return pages[self.url]
    class PagesOpener:
        def open(self, request, timeout=0):
            return PageResponse(request.full_url)
    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: PagesOpener())
    candidates = analyzer.analyze_url("https://site.example/watch", max_pages=5)
    assert [item.url for item in candidates] == [
        "https://site.example/streams/live.m3u8",
        "https://site.example/media/embedded.mp4",
    ]


def test_analyzer_extracts_explicit_video_urls_from_inline_scripts_without_execution(monkeypatch):
    class ScriptResponse(FakeResponse):
        def read(self, size=-1):
            return (
                b'<html><script type="application/json">'
                b'{"sources":[{"file":"https:\\/\\/cdn.example\\/movie.mp4?token=abc"},'
                b'{"file":"/media/episode.webm"}]}'
                b'</script><script>const poster = "/img/poster.jpg";</script></html>'
            )

    class ScriptOpener:
        def open(self, request, timeout=0):
            return ScriptResponse()

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: ScriptOpener())

    candidates = analyzer.analyze_url("https://site.example/watch")

    assert [item.url for item in candidates] == [
        "https://cdn.example/movie.mp4?token=abc",
        "https://site.example/media/episode.webm",
    ]


def test_static_media_ignores_non_video_attributes_and_handles_relative_json(monkeypatch):
    class Response(FakeResponse):
        def read(self, size=-1):
            return (
                b'<img data-src="/poster.jpg"><div data-url="/details"></div>'
                b'<a href="http://[broken">bad</a>'
                b'<script type="application/json">{"file":"media\\u002fclip.mp4?a=1\\u0026b=2"}</script>'
                b"<script>const source = '/extra.webm';</script>"
                b'<video src="/extra.webm"></video>'
            )

    class Opener:
        def open(self, request, timeout=0):
            return Response()

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    assert [item.url for item in analyzer.analyze_url("https://site.example/watch")] == [
        "https://site.example/extra.webm",
        "https://site.example/media/clip.mp4?a=1&b=2",
    ]


def test_secondary_page_failure_preserves_other_results(monkeypatch):
    from urllib.error import URLError
    pages = {
        "https://site.example/": b'<video src="/first.mp4"></video><a href="/broken">bad</a><a href="/valid">good</a>',
        "https://site.example/valid": b'<video src="/second.mp4"></video>',
    }

    class Response(FakeResponse):
        def __init__(self, url):
            self.url = url

        def geturl(self):
            return self.url

        def read(self, size=-1):
            return pages[self.url]

    class Opener:
        def open(self, request, timeout=0):
            if request.full_url.endswith("/broken"):
                raise URLError("unavailable")
            return Response(request.full_url)

    warnings = []
    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    result = analyzer.analyze_url("https://site.example/", max_pages=3, on_warning=warnings.append)
    assert [item.url for item in result] == [
        "https://site.example/first.mp4",
        "https://site.example/second.mp4",
    ]
    assert len(warnings) == 1


def test_initial_page_failure_is_not_hidden(monkeypatch):
    import pytest
    from urllib.error import URLError

    class Opener:
        def open(self, request, timeout=0):
            raise URLError("unavailable")

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    with pytest.raises(URLError):
        analyzer.analyze_url("https://site.example/", max_pages=3)

def test_analysis_reports_dynamic_page_without_claiming_support(monkeypatch):
    class Response(FakeResponse):
        def read(self, size=-1):
            return b'<script src="/app.js"></script><div id="player"></div>'

    class Opener:
        def open(self, request, timeout=0):
            assert request.get_header("Range") is None
            return Response()

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    stats = analyzer.AnalysisStats()
    candidates = analyzer.analyze_url("https://site.example/watch", stats=stats)
    assert candidates == []
    assert (stats.attempted, stats.inspected, stats.script_pages) == (1, 1, 1)
    assert "non esegue script" in analyzer.analysis_summary(candidates, stats)


def test_analysis_limits_and_deduplicates_pending_pages(monkeypatch):
    class Response(FakeResponse):
        def __init__(self, url):
            self.url = url

        def geturl(self):
            return self.url

        def read(self, size=-1):
            if self.url.endswith("/watch"):
                return b'<a href="/one">1</a><a href="/one#again">1</a><a href="/two">2</a><a href="/three">3</a>'
            return b'<video src="/licensed.mp4"></video>'

    calls = []

    class Opener:
        def open(self, request, timeout=0):
            calls.append(request.full_url)
            return Response(request.full_url)

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    stats = analyzer.AnalysisStats()
    result = analyzer.analyze_url("https://site.example/watch", max_pages=3, stats=stats)
    assert calls == ["https://site.example/watch", "https://site.example/one", "https://site.example/two"]
    assert stats.page_limit_reached
    assert (stats.attempted, stats.inspected) == (3, 3)
    assert len(result) == 1


def test_error_message_does_not_expose_sensitive_query():
    from urllib.error import HTTPError
    error = HTTPError("https://site.example/?secret=abc", 403, "Forbidden", {}, None)
    message = analyzer.analysis_error_message(error)
    assert "403" in message
    assert "secret" not in message
    assert "abc" not in message


@pytest.mark.parametrize("suffix", ["mp4", "m3u8", "mpd"])
def test_html_response_with_media_suffix_is_inspected(monkeypatch, suffix):
    url = "https://site.example/page." + suffix

    class Response(FakeResponse):
        headers = FakeHeaders({"Content-Type": "text/html"})

        def geturl(self):
            return url

        def read(self, size=-1):
            return b'<video src="/real.mp4"></video>'

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: type("Opener", (), {
        "open": lambda self, request, timeout=0: Response()
    })())
    assert [item.url for item in analyzer.analyze_url(url)] == ["https://site.example/real.mp4"]


@pytest.mark.parametrize("name,mime,expected", [
    ("fake.mp4", "application/json", None),
    ("fake.m3u8", "text/plain", None),
    ("fake.mpd", "application/xml", None),
    ("fake.mp4", "image/png", None),
    ("stream", "audio/x-mpegurl", "HLS"),
    ("stream.mp4", "application/dash+xml", "DASH"),
    ("stream.m3u8", "video/mp4", "File video"),
    ("stream", "video/webm", "File video"),
    ("movie.ts", "application/octet-stream", "File video"),
    ("movie.mpd", "application/octet-stream", "DASH"),
    ("movie.mp4", None, "File video"),
])
def test_response_type_takes_precedence_over_filename(monkeypatch, name, mime, expected):
    url = "https://site.example/" + name

    class Headers(FakeHeaders):
        def get_content_type(self):
            return mime or "text/plain"

    class Response(FakeResponse):
        headers = Headers({"Content-Type": mime} if mime else {})

        def geturl(self):
            return url

        def read(self, size=-1):
            raise AssertionError("non-HTML body should not be read")

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: type("Opener", (), {
        "open": lambda self, request, timeout=0: Response()
    })())
    results = analyzer.analyze_url(url)
    assert [item.kind for item in results] == ([expected] if expected else [])


def test_cancelled_analysis_does_not_open_network(monkeypatch):
    from threading import Event
    cancel = Event()
    cancel.set()
    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: pytest.fail("unexpected DNS"))
    with pytest.raises(InterruptedError):
        analyzer.analyze_url("https://site.example/watch", cancel_event=cancel)


def test_analysis_cancellation_after_read_stops_crawl(monkeypatch):
    from threading import Event
    cancel = Event()
    calls = []

    class Response(FakeResponse):
        def read(self, size=-1):
            cancel.set()
            return b'<a href="/next">next</a><video src="/video.mp4">'

    class Opener:
        def open(self, request, timeout=0):
            calls.append(request.full_url)
            return Response()

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    stats = analyzer.AnalysisStats()
    with pytest.raises(InterruptedError):
        analyzer.analyze_url("https://site.example/watch", max_pages=5, stats=stats, cancel_event=cancel)
    assert len(calls) == 1
    assert stats.failed == 0


@pytest.mark.parametrize("html,expected", [
    ('<script type="application/ld+json">{"@type":"VideoObject","contentUrl":"https://cdn.example/asset/42","encodingFormat":"video/mp4","embedUrl":"https://cdn.example/player"}</script>',
     [("https://cdn.example/asset/42", "File video", "video/mp4")]),
    ('<script type="application/ld+json">{"@graph":[{"@type":["Thing","VideoObject"],"contentUrl":"/asset/7"}]}</script>',
     [("https://site.example/asset/7", "File video", "")]),
    ('<video><source src="/manifest" type="application/vnd.apple.mpegurl"></video>',
     [("https://site.example/manifest", "HLS", "application/vnd.apple.mpegurl")]),
    ('<script type="application/json">{"sources":[{"file":"/stream","type":"application/dash+xml"}]}</script>',
     [("https://site.example/stream", "DASH", "application/dash+xml")]),
    ('<link rel="preload" href="/stream" type="video/webm"><object data="/video" type="video/mp4"></object>',
     [("https://site.example/stream", "File video", "video/webm"), ("https://site.example/video", "File video", "video/mp4")]),
    ('<script type="application/json">{"api":"/api","src":"/image","type":"image/png"}</script>',
     []),
    ('<script type="application/ld+json">{"@type":"VideoObject","embedUrl":"/player","thumbnailUrl":"/poster.jpg"}</script>',
     []),
])
def test_structured_media_discovery(monkeypatch, html, expected):
    class Response(FakeResponse):
        def read(self, size=-1):
            return html.encode()
    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: type("Opener", (), {
        "open": lambda self, request, timeout=0: Response()
    })())
    assert [(item.url, item.kind, item.content_type) for item in analyzer.analyze_url("https://site.example/watch")] == expected


@pytest.mark.parametrize("enabled", [False, True])
def test_explicit_external_iframe_opt_in(monkeypatch, enabled):
    pages = {
        "https://site.example/watch": b'<a href="https://other.example/unrelated">Other</a><iframe data-src="https://player.example/embed"></iframe>',
        "https://player.example/embed": b'<a href="https://player.example/catalog">Catalog</a><iframe src="https://nested.example/player"></iframe><video src="/licensed.mp4"></video>',
        "https://nested.example/player": b'<video src="/extra.webm"></video>',
    }
    calls = []

    class Response(FakeResponse):
        def __init__(self, url):
            self.url = url
        def geturl(self):
            return self.url
        def read(self, size=-1):
            return pages[self.url]

    class Opener:
        def open(self, request, timeout=0):
            calls.append(request.full_url)
            return Response(request.full_url)

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    stats = analyzer.AnalysisStats()
    results = analyzer.analyze_url("https://site.example/watch", max_pages=5,
                                   external_embeds=enabled, stats=stats)
    assert calls == (list(pages) if enabled else ["https://site.example/watch"])
    assert [item.url for item in results] == ([
        "https://player.example/licensed.mp4", "https://nested.example/extra.webm"
    ] if enabled else [])
    assert stats.external_embeds == (2 if enabled else 0)


def test_external_iframe_shares_budget_and_rejects_private_destination(monkeypatch):
    calls = []

    class Response(FakeResponse):
        def __init__(self, url):
            self.url = url
        def geturl(self):
            return self.url
        def read(self, size=-1):
            if self.url.endswith("/watch"):
                return b'<iframe src="http://127.0.0.1/local"></iframe><iframe src="https://player.example/one"></iframe><iframe src="https://player.example/two"></iframe>'
            return b'<video src="/licensed.mp4"></video>'

    class Opener:
        def open(self, request, timeout=0):
            calls.append(request.full_url)
            return Response(request.full_url)

    def validate(url):
        if "127.0.0.1" in url:
            raise ValueError("private destination")
        return url

    monkeypatch.setattr(analyzer, "validate_public_http_url", validate)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    stats = analyzer.AnalysisStats()
    results = analyzer.analyze_url("https://site.example/watch", max_pages=2,
                                   external_embeds=True, stats=stats)
    assert calls == ["https://site.example/watch", "https://player.example/one"]
    assert [item.url for item in results] == ["https://player.example/licensed.mp4"]
    assert stats.external_embeds == 1
    assert stats.page_limit_reached


@pytest.mark.parametrize("max_pages,max_depth,count", [(30, 2, 30), (1000, 5, 100), (30, 0, 1)])
def test_configurable_page_budget(monkeypatch, max_pages, max_depth, count):
    calls = []

    class Response(FakeResponse):
        def __init__(self, url):
            self.url = url

        def geturl(self):
            return self.url

        def read(self, size=-1):
            if self.url.endswith("/watch"):
                return "".join(f'<a href="/page{i}">Page</a>' for i in range(120)).encode()
            return b'<video src="/sample.mp4"></video>'

    class Opener:
        def open(self, request, timeout=0):
            calls.append(request.full_url)
            return Response(request.full_url)

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    stats = analyzer.AnalysisStats()
    analyzer.analyze_url("https://site.example/watch", max_pages=max_pages, max_depth=max_depth, stats=stats)
    assert len(calls) == count
    assert stats.inspected == count
    assert stats.page_limit_reached == (max_depth > 0)


@pytest.mark.parametrize("depth,count", [(2, 3), (4, 5), (99, 6)])
def test_configurable_depth_budget(monkeypatch, depth, count):
    calls = []

    class Response(FakeResponse):
        def __init__(self, url):
            self.url = url

        def geturl(self):
            return self.url

        def read(self, size=-1):
            number = int(self.url.rsplit("/", 1)[1])
            return f'<a href="/{number+1}">Next</a>'.encode()

    class Opener:
        def open(self, request, timeout=0):
            calls.append(request.full_url)
            return Response(request.full_url)

    monkeypatch.setattr(analyzer, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(analyzer, "_opener", lambda: Opener())
    analyzer.analyze_url("https://site.example/0", max_pages=20, max_depth=depth)
    assert len(calls) == count
