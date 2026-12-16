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
        self.headers = Headers({"Content-Type": "application/vnd.apple.mpegurl" if url.endswith(".m3u8") else "application/octet-stream"})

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


def test_master_selects_highest_compatible_variant(monkeypatch):
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    master = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=640x360
low/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=4200000,AVERAGE-BANDWIDTH=3800000,RESOLUTION=1920x1080
high/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=60000000,RESOLUTION=7680x4320
huge/index.m3u8
"""
    selected = hls._select_master_variant(master, "https://cdn.example/master.m3u8")
    assert selected == "https://cdn.example/high/index.m3u8"


def test_master_rejects_external_audio_rendition():
    master = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1280x720,AUDIO="audio"
video.m3u8
"""
    with pytest.raises(hls.UnsupportedHLSError, match="tracce audio"):
        hls._select_master_variant(master, "https://cdn.example/master.m3u8")


def test_master_downloads_selected_variant(tmp_path, monkeypatch):
    master = b"""#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360
low.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1920x1080
high.m3u8
"""
    media = b"""#EXTM3U
#EXTINF:4,
segment.ts
#EXT-X-ENDLIST
"""
    bodies = {
        "https://cdn.example/master.m3u8": master,
        "https://cdn.example/high.m3u8": media,
        "https://cdn.example/segment.ts": b"HD-VIDEO",
    }
    calls = []

    def fake_open(url, timeout):
        calls.append(url)
        return Response(bodies[url], url)

    monkeypatch.setattr(hls, "_open", fake_open)
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    target = tmp_path / "master-output.ts"
    hls.download_hls("https://cdn.example/master.m3u8", target)

    assert target.read_bytes() == b"HD-VIDEO"
    assert "https://cdn.example/high.m3u8" in calls
    assert "https://cdn.example/low.m3u8" not in calls


def test_master_rejects_nested_master(tmp_path, monkeypatch):
    master = b"""#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=1000000,RESOLUTION=640x360
nested.m3u8
"""
    nested = b"""#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=500000,RESOLUTION=320x180
media.m3u8
"""
    bodies = {
        "https://cdn.example/master.m3u8": master,
        "https://cdn.example/nested.m3u8": nested,
    }
    monkeypatch.setattr(hls, "_open", lambda url, timeout: Response(bodies[url], url))
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    with pytest.raises(hls.UnsupportedHLSError, match="annidata"):
        hls.download_hls("https://cdn.example/master.m3u8", tmp_path / "nested.ts")


def test_hls_rejects_advanced_variable_directives(tmp_path, monkeypatch):
    playlist = b"""#EXTM3U
#EXT-X-DEFINE:NAME="segment",VALUE="seg.ts"
#EXTINF:4,
{$segment}
#EXT-X-ENDLIST
"""
    monkeypatch.setattr(
        hls, "_open",
        lambda url, timeout: Response(playlist, "https://cdn.example/list.m3u8"),
    )
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)

    with pytest.raises(hls.UnsupportedHLSError, match="direttive HLS avanzate"):
        hls.download_hls("https://cdn.example/list.m3u8", tmp_path / "variable.ts")


def test_hls_enforces_total_download_size_and_cleans_partial(tmp_path, monkeypatch):
    playlist = b"""#EXTM3U
#EXTINF:4,
one.ts
#EXTINF:4,
two.ts
#EXT-X-ENDLIST
"""
    bodies = {
        "https://cdn.example/list.m3u8": playlist,
        "https://cdn.example/one.ts": b"123",
        "https://cdn.example/two.ts": b"456",
    }
    monkeypatch.setattr(hls, "_open", lambda url, timeout: Response(bodies[url], url))
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    monkeypatch.setattr(hls, "MAX_TOTAL_BYTES", 5)
    target = tmp_path / "limited.ts"

    with pytest.raises(hls.UnsupportedHLSError, match="limite totale"):
        hls.download_hls("https://cdn.example/list.m3u8", target)

    assert not target.exists()
    assert not (tmp_path / "limited.ts.part").exists()

@pytest.mark.parametrize("ceiling,expected", [(None, "high"), (1080, "high"), (720, "low")])
def test_master_quality_ceiling(monkeypatch, ceiling, expected):
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    master = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=1280x720
low.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1920x1080
high.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=4000000
unknown.m3u8
"""
    assert hls._select_master_variant(master, "https://cdn.example/master.m3u8", ceiling) == "https://cdn.example/" + expected + ".m3u8"
    with pytest.raises(hls.UnsupportedHLSError, match="risoluzione richiesta"):
        hls._select_master_variant(master, "https://cdn.example/master.m3u8", 480)


def test_hls_download_honors_quality_ceiling(tmp_path, monkeypatch):
    master = b"""#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=1280x720
low.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1920x1080
high.m3u8
"""
    media = b"#EXTM3U\n#EXTINF:4,\nlow.ts\n#EXT-X-ENDLIST\n"
    bodies = {"https://cdn.example/master.m3u8": master,
              "https://cdn.example/low.m3u8": media,
              "https://cdn.example/low.ts": b"LOW"}
    monkeypatch.setattr(hls, "_open", lambda url, timeout: Response(bodies[url], url))
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    target = tmp_path / "low.ts"
    hls.download_hls("https://cdn.example/master.m3u8", target, max_height=720)
    assert target.read_bytes() == b"LOW"


def test_media_playlist_with_unknown_resolution_requires_automatic(tmp_path, monkeypatch):
    media = b"#EXTM3U\n#EXTINF:4,\nseg.ts\n#EXT-X-ENDLIST\n"
    monkeypatch.setattr(hls, "_open", lambda url, timeout: Response(media, url))
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    with pytest.raises(hls.UnsupportedHLSError, match="qualità automatica"):
        hls.download_hls("https://cdn.example/media.m3u8", tmp_path / "video.ts", max_height=720)
    assert list(tmp_path.iterdir()) == []


def test_master_accepts_in_band_audio_and_skips_external_group(monkeypatch):
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    master = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="embedded",NAME="Italiano",DEFAULT=YES
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="external",NAME="English",URI="audio.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=4000000,RESOLUTION=1920x1080,AUDIO="external"
high.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1280x720,AUDIO="embedded"
low.m3u8
"""
    assert hls._select_master_variant(master, "https://cdn.example/master.m3u8") == "https://cdn.example/low.m3u8"


def test_master_mixed_audio_group_not_silently_discarded():
    master = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="mix",NAME="Italiano"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="mix",NAME="English",URI="audio.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1280x720,AUDIO="mix"
video.m3u8
"""
    with pytest.raises(hls.UnsupportedHLSError, match="tracce audio"):
        hls._select_master_variant(master, "https://cdn.example/master.m3u8")


@pytest.mark.parametrize("directive", [
    '#EXT-X-KEY:METHOD=AES-128,URI="METHOD=NONE"',
    '#EXT-X-KEY:METHOD=NONE,URI="key.bin"',
    '#EXT-X-KEY:METHOD=NONE,METHOD=AES-128',
    '#EXT-X-SESSION-KEY:METHOD=NONE',
    '#EXT-X-MAP:URI="init.mp4",BYTERANGE="100@0"',
    '#EXT-X-DISCONTINUITY',
    '#EXT-X-GAP',
])
def test_unsupported_directives_never_open_segments(monkeypatch, directive):
    def unexpected(url):
        pytest.fail("segment should not be validated before directive rejection")
    # MAP is checked before any URL validation; all other directives precede parsing.
    monkeypatch.setattr(hls, "validate_public_http_url", unexpected)
    text = "#EXTM3U\n" + directive + "\n#EXTINF:4,\nseg.ts\n#EXT-X-ENDLIST\n"
    with pytest.raises(hls.UnsupportedHLSError):
        hls._resolve_media_playlist(text, "https://cdn.example/list.m3u8")


@pytest.mark.parametrize("first,second", [
    ('#EXT-X-MAP:URI="init.mp4"\n', '#EXT-X-MAP:URI="other.mp4"\n'),
    ('', '#EXT-X-MAP:URI="init.mp4"\n'),
])
def test_changed_or_late_initialization_rejected(monkeypatch, first, second):
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    text = "#EXTM3U\n" + first + "#EXTINF:4,\na.m4s\n" + second + "#EXTINF:4,\nb.m4s\n#EXT-X-ENDLIST\n"
    with pytest.raises(hls.UnsupportedHLSError, match="inizializzazione"):
        hls._resolve_media_playlist(text, "https://cdn.example/list.m3u8")


def test_repeated_same_map_and_clear_method(monkeypatch):
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    text = """#EXTM3U
#EXT-X-KEY:METHOD=NONE
#EXT-X-MAP:URI="init.mp4"
#EXTINF:4,
a.m4s
#EXT-X-MAP:URI="./init.mp4"
#EXTINF:4,
b.m4s
#EXT-X-ENDLIST
"""
    urls, _ = hls._resolve_media_playlist(text, "https://cdn.example/list.m3u8")
    assert urls == ["https://cdn.example/init.mp4", "https://cdn.example/a.m4s", "https://cdn.example/b.m4s"]


def _separate_audio_fixture(tmp_path, monkeypatch, *, audio_playlist=None):
    base = "https://cdn.example/"
    master = b"""#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="Italiano",DEFAULT=YES,URI="it.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="English",DEFAULT=NO,URI="en.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1280x720,AUDIO="audio"
video.m3u8
"""
    bodies = {
        base + "master.m3u8": master,
        base + "video.m3u8": b"#EXTM3U\n#EXTINF:4,\nv.ts\n#EXT-X-ENDLIST\n",
        base + "it.m3u8": audio_playlist or b"#EXTM3U\n#EXTINF:4,\na.ts\n#EXT-X-ENDLIST\n",
        base + "v.ts": b"VIDEO",
        base + "a.ts": b"AUDIO",
    }
    calls = []
    def open_resource(url, timeout):
        calls.append(url)
        return Response(bodies[url], url)
    monkeypatch.setattr(hls, "_open", open_resource)
    monkeypatch.setattr(hls, "validate_public_http_url", lambda value: value)
    executable = tmp_path / "ffmpeg.exe"
    executable.touch()
    return base, executable, calls


def test_separate_audio_uses_default_and_local_mux(tmp_path, monkeypatch):
    base, executable, calls = _separate_audio_fixture(tmp_path, monkeypatch)
    target = tmp_path / "movie.video"
    progress = []
    def mux(ffmpeg, video, audio, destination, cancel_event):
        assert ffmpeg == executable
        assert video.read_bytes() == b"VIDEO"
        assert audio.read_bytes() == b"AUDIO"
        assert destination == target.with_suffix(".mkv")
        destination.write_bytes(b"merged")
        return destination
    monkeypatch.setattr(hls, "mux_local_tracks", mux)
    result = hls.download_hls(base + "master.m3u8", target, ffmpeg=executable,
                              progress=lambda count, total: progress.append(count))
    assert result == target.with_suffix(".mkv")
    assert result.read_bytes() == b"merged"
    assert calls == [base + part for part in ("master.m3u8", "video.m3u8", "it.m3u8", "v.ts", "a.ts")]
    assert progress == [5, 10]
    assert not list(tmp_path.glob(".mycinema-*"))


def test_encrypted_audio_rejected_before_segment_download(tmp_path, monkeypatch):
    base, executable, calls = _separate_audio_fixture(tmp_path, monkeypatch,
        audio_playlist=b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key"\n#EXTINF:4,\na.ts\n#EXT-X-ENDLIST\n')
    with pytest.raises(hls.UnsupportedHLSError, match="cifrati"):
        hls.download_hls(base + "master.m3u8", tmp_path / "movie.video", ffmpeg=executable)
    assert calls == [base + part for part in ("master.m3u8", "video.m3u8", "it.m3u8")]
    assert not list(tmp_path.glob("movie*"))


def test_separate_audio_combined_size_limit(tmp_path, monkeypatch):
    base, executable, calls = _separate_audio_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(hls, "MAX_TOTAL_BYTES", 9)
    monkeypatch.setattr(hls, "mux_local_tracks", lambda *args: pytest.fail("unexpected mux"))
    with pytest.raises(hls.UnsupportedHLSError, match="limite totale"):
        hls.download_hls(base + "master.m3u8", tmp_path / "movie.video", ffmpeg=executable)
    assert not list(tmp_path.glob(".mycinema-*"))


def test_separate_audio_mux_failure_cleans_tracks(tmp_path, monkeypatch):
    base, executable, calls = _separate_audio_fixture(tmp_path, monkeypatch)
    def mux(*args):
        raise ValueError("mux failed")
    monkeypatch.setattr(hls, "mux_local_tracks", mux)
    with pytest.raises(ValueError, match="mux failed"):
        hls.download_hls(base + "master.m3u8", tmp_path / "movie.video", ffmpeg=executable)
    assert not list(tmp_path.glob(".mycinema-*"))
    assert not list(tmp_path.glob("movie*"))


def test_separate_audio_without_explicit_ffmpeg_rejected(tmp_path, monkeypatch):
    base, executable, calls = _separate_audio_fixture(tmp_path, monkeypatch)
    with pytest.raises(hls.UnsupportedHLSError, match="tracce audio"):
        hls.download_hls(base + "master.m3u8", tmp_path / "movie.video")
    assert calls == [base + "master.m3u8"]


def test_existing_mux_destination_preserved(tmp_path, monkeypatch):
    base, executable, calls = _separate_audio_fixture(tmp_path, monkeypatch)
    existing = tmp_path / "movie.mkv"
    existing.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        hls.download_hls(base + "master.m3u8", tmp_path / "movie.video", ffmpeg=executable)
    assert existing.read_bytes() == b"existing"
    assert not any(url.endswith(".ts") for url in calls)
