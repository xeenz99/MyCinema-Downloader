import threading

import pytest

from mycinema_downloader.file_output import atomic_download


def test_destination_created_during_download_is_preserved(tmp_path):
    target = tmp_path / "video.mp4"
    with pytest.raises(FileExistsError):
        with atomic_download(target) as output:
            output.write(b"new")
            target.write_bytes(b"other")
    assert target.read_bytes() == b"other"
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_output_cleanup_after_failure(tmp_path):
    target = tmp_path / "video.mp4"
    with pytest.raises(RuntimeError):
        with atomic_download(target) as output:
            output.write(b"partial")
            raise RuntimeError("failure")
    assert list(tmp_path.iterdir()) == []


def test_cancellation_before_publication(tmp_path):
    target = tmp_path / "video.mp4"
    cancel = threading.Event()
    with pytest.raises(InterruptedError):
        with atomic_download(target, cancel) as output:
            output.write(b"data")
            cancel.set()
    assert list(tmp_path.iterdir()) == []
