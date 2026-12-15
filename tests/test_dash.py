from __future__ import annotations

import threading

import pytest

from mycinema_downloader import dash


class Response:
    def __init__(self, body, url):
        self.body = body
        self.url = url
        self.headers = {}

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


def test_dash_template_downloads_initialization_and_segments(tmp_path, monkeypatch):
    mpd = b"""<MPD type="static" mediaPresentationDuration="PT8S">
      <Period duration="PT8S">
        <AdaptationSet contentType="video" mimeType="video/mp4">
          <Representation id="v1" bandwidth="1000">
            <SegmentTemplate timescale="1" duration="4" startNumber="1"
              initialization="init-$RepresentationID$.mp4"
              media="chunk-$Number%03d$.m4s" />
          </Representation>
        </AdaptationSet>
      </Period>
    </MPD>"""
    bodies = {
        "https://cdn.example/manifest.mpd": mpd,
        "https://cdn.example/init-v1.mp4": b"INIT",
        "https://cdn.example/chunk-001.m4s": b"ONE",
        "https://cdn.example/chunk-002.m4s": b"TWO",
    }
    monkeypatch.setattr(dash, "_open", lambda url, timeout: Response(bodies[url], url))
    monkeypatch.setattr(dash, "validate_public_http_url", lambda value: value)
    target = tmp_path / "video.mp4"

    result = dash.download_dash("https://cdn.example/manifest.mpd", target)

    assert result == target
    assert target.read_bytes() == b"INITONETWO"
    assert not (tmp_path / "video.mp4.part").exists()


def test_dash_segment_timeline_and_base_url_are_resolved(monkeypatch):
    mpd = b"""<MPD type="static"><Period duration="PT8S"><BaseURL>assets/</BaseURL>
      <AdaptationSet contentType="video" mimeType="video/mp4">
        <SegmentTemplate timescale="1" media="s-$Time$.m4s">
          <SegmentTimeline><S t="0" d="4" r="1"/></SegmentTimeline>
        </SegmentTemplate>
        <Representation id="v1" bandwidth="1000"/>
      </AdaptationSet></Period></MPD>"""
    monkeypatch.setattr(dash, "validate_public_http_url", lambda value: value)
    urls = dash._parse_mpd(mpd, "https://cdn.example/manifest.mpd")
    assert urls == [
        "https://cdn.example/assets/s-0.m4s",
        "https://cdn.example/assets/s-4.m4s",
    ]


def test_dash_rejects_drm_and_dynamic_manifests():
    drm = b"""<MPD type="static"><Period><AdaptationSet contentType="video">
      <ContentProtection schemeIdUri="urn:mpeg:dash:mp4protection:2011"/>
      <Representation id="v1"><SegmentList><SegmentURL media="a.m4s"/></SegmentList></Representation>
    </AdaptationSet></Period></MPD>"""
    dynamic = b"""<MPD type="dynamic"><Period><AdaptationSet contentType="video">
      <Representation id="v1"><SegmentList><SegmentURL media="a.m4s"/></SegmentList></Representation>
    </AdaptationSet></Period></MPD>"""
    with pytest.raises(dash.UnsupportedDASHError, match="DRM"):
        dash._parse_mpd(drm, "https://cdn.example/manifest.mpd")
    with pytest.raises(dash.UnsupportedDASHError, match="statici"):
        dash._parse_mpd(dynamic, "https://cdn.example/manifest.mpd")


def test_dash_cancellation_removes_partial_file(tmp_path, monkeypatch):
    mpd = b"""<MPD type="static"><Period><AdaptationSet contentType="video">
      <Representation id="v1"><SegmentList><SegmentURL media="a.m4s"/></SegmentList></Representation>
    </AdaptationSet></Period></MPD>"""
    def fake_open(url, timeout):
        return Response(mpd if url.endswith(".mpd") else b"segment", url)
    monkeypatch.setattr(dash, "_open", fake_open)
    monkeypatch.setattr(dash, "validate_public_http_url", lambda value: value)
    cancel = threading.Event()
    cancel.set()
    target = tmp_path / "cancelled.mp4"

    with pytest.raises(InterruptedError, match="annullato"):
        dash.download_dash("https://cdn.example/manifest.mpd", target, cancel_event=cancel)

    assert not target.exists()
    assert not (tmp_path / "cancelled.mp4.part").exists()


def test_dash_inherits_segment_template_attributes_from_period(monkeypatch):
    mpd = b"""<MPD type="static" mediaPresentationDuration="PT4S">
      <Period duration="PT4S">
        <SegmentTemplate timescale="1" duration="4" initialization="init.mp4" media="parent-$Number$.m4s"/>
        <AdaptationSet contentType="video" mimeType="video/mp4">
          <SegmentTemplate media="child-$Number$.m4s"/>
          <Representation id="v1" bandwidth="1000"/>
        </AdaptationSet>
      </Period>
    </MPD>"""
    monkeypatch.setattr(dash, "validate_public_http_url", lambda value: value)

    urls = dash._parse_mpd(mpd, "https://cdn.example/manifest.mpd")

    assert urls == [
        "https://cdn.example/init.mp4",
        "https://cdn.example/child-1.m4s",
    ]