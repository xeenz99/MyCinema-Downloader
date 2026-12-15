from __future__ import annotations

import threading
from pathlib import Path

import pytest

from mycinema_downloader import downloader


class FakeHeaders(dict):
    def get_content_type(self):
        return "video/mp4"


class FakeResponse:
    def __init__(self, chunks, url="https://media.example/video"):
        self.chunks = iter(chunks)
        self.url = url
        self.headers = FakeHeaders({"Content-Length": "6"})

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self.url

    def read(self, size=-1):
        return next(self.chunks, b"")


class FakeOpener:
    def __init__(self, response):
        self.response = response

    def open(self, request, timeout=0):
        return self.response


def test_download_supports_destination_without_extension(tmp_path, monkeypatch):
    response = FakeResponse([b"abc", b"def", b""])
    monkeypatch.setattr(downloader, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(downloader, "build_opener", lambda *args: FakeOpener(response))

    target = tmp_path / "my-video"
    result = downloader.download_file("https://media.example/video", target)

    assert result == target
    assert target.read_bytes() == b"abcdef"
    assert not target.with_name(target.name + ".part").exists()


def test_cancelled_download_removes_partial_file(tmp_path, monkeypatch):
    response = FakeResponse([b"abc", b"def", b""])
    monkeypatch.setattr(downloader, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(downloader, "build_opener", lambda *args: FakeOpener(response))
    cancel = threading.Event()
    cancel.set()
    target = tmp_path / "cancelled.mp4"

    with pytest.raises(InterruptedError, match="annullato"):
        downloader.download_file("https://media.example/video", target, cancel_event=cancel)

    assert not target.exists()
    assert not target.with_name(target.name + ".part").exists()


def test_download_reports_progress(tmp_path, monkeypatch):
    response = FakeResponse([b"abc", b"def", b""])
    monkeypatch.setattr(downloader, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(downloader, "build_opener", lambda *args: FakeOpener(response))
    updates = []
    target = tmp_path / "progress.mp4"

    downloader.download_file(
        "https://media.example/video", target,
        progress=lambda received, total: updates.append((received, total)),
    )

    assert updates == [(3, 6), (6, 6)]
