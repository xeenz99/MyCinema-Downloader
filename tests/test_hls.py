from __future__ import annotations

import threading

import pytest

from mycinema_downloader import hls


class Headers(dict):
    pass


class Response:
    def __init__(self, body, url):
        self.body = body
        self.url = url
        self.headers = Headers({"Content-Type": "application/vnd.apple.mpegurl"})

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=-1):
        if size == -1:
            result, self.body = self.body, b""
            return result
        result, self.body = self.body[:size], self.body[size:]
        return result

    def geturl(self):
        return self.url


def test_hls_vod_downloads_init_and_segments_atomically(tmp_path, monkeypatch):
    playlist = b"""#EXTM3U
#EXT-X-VERSION:6
#EXT-X-MAP:URI="init.mp4"
#EXTINF:4.0,
seg1.m4s
#EXTINF:4.0,
seg2.m4s
#EXT-X-ENDLIST
"""
    bodies = {
        "https://cdn.example/list.m3u8": playlist,
        "https://cdn.example/init.mp4": b"INIT",
        "https://cdn.example/seg1.m4s": b"ONE",
        "https://cdn.example/seg2.m4s": b"TWO",
    }

    def fake_open(url, timeout):
        return Response(bodies[url], url)

    monkeypatch.setattr(hls, "_open", fake_open)
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    target = tmp_path / "movie.mp4"

    result = hls.download_hls("https://cdn.example/list.m3u8", target)

    assert result == target
    assert target.read_bytes() == b"INITONETWO"
    assert not (tmp_path / "movie.mp4.part").exists()


def test_hls_rejects_encrypted_playlist(tmp_path, monkeypatch):
    playlist = b"""#EXTM3U
#EXT-X-KEY:METHOD=AES-128,URI="key.bin"
#EXTINF:4,
seg.ts
#EXT-X-ENDLIST
"""
    monkeypatch.setattr(
        hls, "_open",
        lambda url, timeout: Response(playlist, "https://cdn.example/list.m3u8"),
    )
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)

    with pytest.raises(hls.UnsupportedHLSError, match="cifrati"):
        hls.download_hls("https://cdn.example/list.m3u8", tmp_path / "movie.ts")


def test_hls_rejects_live_playlist(tmp_path, monkeypatch):
    playlist = b"""#EXTM3U
#EXTINF:4,
seg.ts
"""
    monkeypatch.setattr(
        hls, "_open",
        lambda url, timeout: Response(playlist, "https://cdn.example/list.m3u8"),
    )
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)

    with pytest.raises(hls.UnsupportedHLSError, match="VOD"):
        hls.download_hls("https://cdn.example/list.m3u8", tmp_path / "movie.ts")


def test_hls_cancellation_removes_partial_file(tmp_path, monkeypatch):
    playlist = b"""#EXTM3U
#EXTINF:4,
seg.ts
#EXT-X-ENDLIST
"""
    def fake_open(url, timeout):
        if url.endswith(".m3u8"):
            return Response(playlist, url)
        return Response(b"segment", url)

    monkeypatch.setattr(hls, "_open", fake_open)
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    cancel = threading.Event()
    cancel.set()
    target = tmp_path / "cancelled.ts"

    with pytest.raises(InterruptedError, match="annullato"):
        hls.download_hls("https://cdn.example/list.m3u8", target, cancel_event=cancel)

    assert not target.exists()
    assert not (tmp_path / "cancelled.ts.part").exists()
