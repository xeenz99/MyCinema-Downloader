from io import BytesIO

import pytest

from mycinema_downloader import hls, dash


class Response(BytesIO):
    def __init__(self, body, url, headers=None, status=200):
        super().__init__(body)
        self.url = url
        self.headers = headers or {}
        self.status = status

    def geturl(self):
        return self.url


@pytest.mark.parametrize("module,manifest,playlist", [
    (hls, "list.m3u8", b"#EXTM3U\n#EXTINF:4,\none.m4s\n#EXTINF:4,\ntwo.m4s\n#EXT-X-ENDLIST\n"),
    (dash, "list.mpd", b'<MPD type="static"><Period><AdaptationSet contentType="video"><Representation id="v1"><SegmentList><SegmentURL media="one.m4s"/><SegmentURL media="two.m4s"/></SegmentList></Representation></AdaptationSet></Period></MPD>'),
])
@pytest.mark.parametrize("body,headers,status", [
    (b"", {}, 200),
    (b"abc", {"Content-Length": "10"}, 200),
    (b"<html>error</html>", {"Content-Type": "text/html"}, 200),
    (b"abc", {"Content-Range": "bytes 0-2/9"}, 206),
    (b"abc", {"Content-Encoding": "gzip"}, 200),
])
def test_bad_second_segment_never_publishes_output(tmp_path, monkeypatch, module, manifest, playlist, body, headers, status):
    def fake_open(url, timeout):
        if url.endswith(manifest):
            return Response(playlist, url)
        if url.endswith("one.m4s"):
            return Response(b"first", url, {"Content-Length": "5"})
        assert url.endswith("two.m4s")
        return Response(body, url, headers, status)

    monkeypatch.setattr(module, "_open", fake_open)
    monkeypatch.setattr(module, "validate_public_http_url", lambda url: url)
    target = tmp_path / "output.mp4"
    download = module.download_hls if module is hls else module.download_dash
    with pytest.raises(ValueError):
        download("https://cdn.example/" + manifest, target)
    assert list(tmp_path.iterdir()) == []


def test_dash_total_size_limit(tmp_path, monkeypatch):
    manifest = b'<MPD type="static"><Period><AdaptationSet contentType="video"><Representation id="v1"><SegmentList><SegmentURL media="one.m4s"/><SegmentURL media="two.m4s"/></SegmentList></Representation></AdaptationSet></Period></MPD>'
    monkeypatch.setattr(dash, "_open", lambda url, timeout: Response(manifest if url.endswith(".mpd") else b"abc", url))
    monkeypatch.setattr(dash, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(dash, "MAX_TOTAL_BYTES", 5)
    with pytest.raises(dash.UnsupportedDASHError, match="limite totale"):
        dash.download_dash("https://cdn.example/list.mpd", tmp_path / "output.mp4")
    assert list(tmp_path.iterdir()) == []
