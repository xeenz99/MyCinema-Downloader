import pytest

from mycinema_downloader.analyzer import MediaCandidate
from mycinema_downloader.filenames import suggested_filename


@pytest.mark.parametrize("url,kind,mime,expected", [
    ("https://example.test/Film%20uno.MP4?secret=x#part", "File video", "", "Film uno.mp4"),
    ("https://example.test/", "File video", "video/webm", "video.webm"),
    ("https://example.test/watch?id=8", "File video", "", "watch.video"),
    ("https://example.test/master.m3u8", "HLS", "", "master.video"),
    ("https://example.test/movie.mpd", "DASH", "", "movie.video"),
    ("https://example.test/CON.mp4", "File video", "", "_CON.mp4"),
    ("https://example.test/COM1.other.mp4", "File video", "", "_COM1.other.mp4"),
    ("https://example.test/%2F..%5Cmovie.mp4", "File video", "", "_.._movie.mp4"),
    ("https://example.test/film%00.mp4", "File video", "", "film_.mp4"),
])
def test_filename_suggestions(url, kind, mime, expected):
    assert suggested_filename(MediaCandidate(url, kind, mime)) == expected


def test_filename_length_is_bounded():
    assert len(suggested_filename(MediaCandidate("https://example.test/" + "a" * 300 + ".mp4", "File video"))) <= 124
