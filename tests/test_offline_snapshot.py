import pytest

from mycinema_downloader import offline_snapshot as snapshot
from mycinema_downloader.controlled_fetch import Resource, ResourceLimitError


ORIGIN = "https://example.test"
PAGE = ORIGIN + "/dir/index.html"


def install_fetcher(monkeypatch, html, resources):
    calls = []

    class Fetcher:
        def __init__(self, url):
            assert url == PAGE

        def fetch(self, url):
            calls.append(url)
            if url == PAGE:
                return Resource(PAGE, "text/html", html)
            result = resources[url]
            if isinstance(result, Exception):
                raise result
            return result

    monkeypatch.setattr(snapshot, "ControlledFetcher", Fetcher)
    return calls


def test_snapshot_collects_inert_bytes_and_deduplicates(monkeypatch):
    address = ORIGIN + "/dir/player.js"
    body = b"throw new Error('must never execute on host');"
    calls = install_fetcher(monkeypatch,
        b'<script src="player.js"></script><script src="./player.js#same"></script>'
        b'<script src="https://other.test/x.js"></script>'
        b'<script src="file:///tmp/x.js"></script>'
        b'<script type="application/json" src="data.json"></script>',
        {address: Resource(address, "application/javascript", body)})
    result = snapshot.prepare_snapshot(PAGE)
    assert calls == [PAGE, address]
    assert len(result.scripts) == 1
    assert result.scripts[0].resource.body == body
    assert result.scripts[0].requested_url == address
    assert result.skipped == 2


def test_snapshot_preserves_valid_scripts_after_failed_resources(monkeypatch):
    bad = ORIGIN + "/dir/bad.js"
    large = ORIGIN + "/dir/large.js"
    good = ORIGIN + "/dir/good.js"
    calls = install_fetcher(monkeypatch,
        b'<script src="bad.js"></script><script src="large.js"></script>'
        b'<script src="good.js"></script>',
        {bad: Resource(bad, "text/html", b"error"),
         large: ResourceLimitError("limit"),
         good: Resource(good, "text/javascript", b"const x = 1;")})
    result = snapshot.prepare_snapshot(PAGE)
    assert calls == [PAGE, bad, large, good]
    assert result.skipped == 2
    assert result.truncated
    assert result.scripts[0].resource.url == good


def test_snapshot_keeps_requested_and_final_script_url(monkeypatch):
    request = ORIGIN + "/dir/player.js"
    final = ORIGIN + "/assets/player.js"
    install_fetcher(monkeypatch, b'<script src="player.js"></script>',
                    {request: Resource(final, "text/javascript", b"x")})
    result = snapshot.prepare_snapshot(PAGE)
    assert result.scripts[0].requested_url == request
    assert result.scripts[0].resource.url == final


def test_snapshot_respects_script_count(monkeypatch):
    addresses = [ORIGIN + f"/dir/{i}.js" for i in range(12)]
    html = "".join(f'<script src="{i}.js"></script>' for i in range(12)).encode()
    calls = install_fetcher(monkeypatch, html,
        {url: Resource(url, "text/javascript", b"x") for url in addresses})
    result = snapshot.prepare_snapshot(PAGE)
    assert calls == [PAGE] + addresses[:8]
    assert len(result.scripts) == 8
    assert result.truncated


def test_snapshot_rejects_non_html(monkeypatch):
    class Fetcher:
        def __init__(self, url):
            pass

        def fetch(self, url):
            return Resource(url, "application/json", b"{}")

    monkeypatch.setattr(snapshot, "ControlledFetcher", Fetcher)
    with pytest.raises(ResourceLimitError):
        snapshot.prepare_snapshot(PAGE)
