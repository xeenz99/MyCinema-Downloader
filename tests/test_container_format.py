import pytest

from mycinema_downloader.container_format import detect_suffix


@pytest.mark.parametrize("prefix,expected", [
    (b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42", ".mp4"),
    (b"\x00\x00\x00\x10ftypqt  \x00\x00\x00\x00", ".mov"),
    (b"\x00\x00\x00\x10ftypavif\x00\x00\x00\x00", None),
    (b"\x00\x00\x00\x80ftypisom\x00\x00\x00\x00", None),
    (b"RIFF\x00\x00\x00\x00AVI ", ".avi"),
    (b"RIFF\x00\x00\x00\x00WAVE", None),
    ((b"\x47\x00\x00\x10" + b"\x00" * 184) * 5, ".ts"),
    ((b"\x47\x00\x00\x00" + b"\x00" * 184) * 5, None),
    (b"\x47" + b"\x00" * 200, None),
    (b"<html>not a video</html>", None),
    (b"\x1a\x45\xdf\xa3", None),
    (b"", None),
])
def test_conservative_container_hints(prefix, expected):
    assert detect_suffix(prefix) == expected
