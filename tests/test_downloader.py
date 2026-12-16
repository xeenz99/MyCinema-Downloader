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
    monkeypatch.setattr(downloader, "safe_opener", lambda *args: FakeOpener(response))

    target = tmp_path / "my-video"
    result = downloader.download_file("https://media.example/video", target)

    assert result == target
    assert target.read_bytes() == b"abcdef"
    assert not target.with_name(target.name + ".part").exists()


def test_cancelled_download_removes_partial_file(tmp_path, monkeypatch):
    response = FakeResponse([b"abc", b"def", b""])
    monkeypatch.setattr(downloader, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(downloader, "safe_opener", lambda *args: FakeOpener(response))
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
    monkeypatch.setattr(downloader, "safe_opener", lambda *args: FakeOpener(response))
    updates = []
    target = tmp_path / "progress.mp4"

    downloader.download_file(
        "https://media.example/video", target,
        progress=lambda received, total: updates.append((received, total)),
    )

    assert updates == [(3, 6), (6, 6)]

def test_incomplete_download_never_publishes_file(tmp_path, monkeypatch):
    response = FakeResponse([b"abc", b""])
    monkeypatch.setattr(downloader, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(downloader, "safe_opener", lambda *args: FakeOpener(response))
    target = tmp_path / "incomplete.mp4"
    with pytest.raises(ValueError, match="incompleto"):
        downloader.download_file("https://media.example/video", target)
    assert list(tmp_path.iterdir()) == []


def test_existing_download_and_foreign_partial_are_preserved(tmp_path, monkeypatch):
    response = FakeResponse([b"abc", b"def", b""])
    monkeypatch.setattr(downloader, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(downloader, "safe_opener", lambda *args: FakeOpener(response))
    target = tmp_path / "existing.mp4"
    target.write_bytes(b"old")
    foreign = tmp_path / "existing.mp4.part"
    foreign.write_bytes(b"foreign")
    with pytest.raises(FileExistsError):
        downloader.download_file("https://media.example/video", target)
    assert target.read_bytes() == b"old"
    assert foreign.read_bytes() == b"foreign"
    assert set(tmp_path.iterdir()) == {target, foreign}

@pytest.mark.parametrize("mime", ["text/html", "application/json", "application/problem+json",
                                  "application/xhtml+xml", "application/dash+xml"])
def test_direct_download_rejects_non_video_document(tmp_path, monkeypatch, mime):
    response = FakeResponse([b"abc", b"def", b""])
    response.headers.get_content_type = lambda: mime
    monkeypatch.setattr(downloader, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(downloader, "safe_opener", lambda *args: FakeOpener(response))
    with pytest.raises(ValueError, match="non ha restituito"):
        downloader.download_file("https://media.example/video", tmp_path / "video.mp4")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("status, content_range", [(206, None), (200, "bytes 0-5/100")])
def test_direct_download_rejects_partial_response(tmp_path, monkeypatch, status, content_range):
    response = FakeResponse([b"abc", b"def", b""])
    response.status = status
    if content_range is not None:
        response.headers["Content-Range"] = content_range
    monkeypatch.setattr(downloader, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(downloader, "safe_opener", lambda *args: FakeOpener(response))
    with pytest.raises(ValueError, match="parte del file"):
        downloader.download_file("https://media.example/video", tmp_path / "video.mp4")
    assert list(tmp_path.iterdir()) == []
