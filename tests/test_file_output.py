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

def test_neutral_name_is_detected_before_publication(tmp_path):
    target = tmp_path / "movie.video"
    published = []
    with atomic_download(target, published=published) as output:
        output.write(b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42")
    assert published == [tmp_path / "movie.mp4"]
    assert list(tmp_path.iterdir()) == published


def test_detected_name_collision_preserves_existing_file(tmp_path):
    target = tmp_path / "movie.video"
    existing = target.with_suffix(".mp4")
    existing.write_bytes(b"existing")
    published = []
    with atomic_download(target, published=published) as output:
        output.write(b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42")
    assert existing.read_bytes() == b"existing"
    assert published == [target]
    assert target.exists()


@pytest.mark.parametrize("filename,body", [
    ("movie.custom", b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42"),
    ("movie.video", b"unknown container"),
])
def test_explicit_or_unrecognized_suffix_preserved(tmp_path, filename, body):
    target = tmp_path / filename
    published = []
    with atomic_download(target, published=published) as output:
        output.write(body)
    assert published == [target]
    assert target.read_bytes() == body
