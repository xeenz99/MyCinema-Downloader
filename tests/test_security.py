import pytest

from mycinema_downloader.security import UnsafeURLError, validate_public_http_url


@pytest.mark.parametrize("url", [
    "file:///C:/secret.txt",
    "ftp://example.com/video.mp4",
    "http://localhost/video.mp4",
    "http://127.0.0.1/video.mp4",
    "http://192.168.1.10/video.mp4",
    "http://[::1]/video.mp4",
    "https://user:pass@example.com/video.mp4",
])
def test_rejects_unsafe_urls(url):
    with pytest.raises(UnsafeURLError):
        validate_public_http_url(url)


def test_rejects_missing_scheme():
    with pytest.raises(UnsafeURLError):
        validate_public_http_url("example.com/video.mp4")
