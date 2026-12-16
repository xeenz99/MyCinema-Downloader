from email.message import Message
from io import BytesIO
from unittest.mock import Mock

import pytest
from urllib.error import HTTPError

from mycinema_downloader import controlled_fetch as cf
from mycinema_downloader.security import UnsafeURLError


URL = "https://example.com/page"


class Response(BytesIO):
    def __init__(self, body=b"ok", kind="text/html", url=URL, **headers):
        super().__init__(body)
        self.url = url
        self.status = 200
        self.headers = Message()
        self.headers["Content-Type"] = kind
        for key, value in headers.items():
            self.headers[key.replace("_", "-")] = value

    def geturl(self):
        return self.url


@pytest.fixture
def client(monkeypatch):
    opener = Mock()
    factory = Mock(return_value=opener)
    validator = Mock(side_effect=lambda url: url)
    monkeypatch.setattr(cf, "safe_opener", factory)
    monkeypatch.setattr(cf, "validate_public_http_url", validator)
    fetcher = cf.ControlledFetcher(URL)
    assert isinstance(factory.call_args.args[0], cf._NoRedirect)
    return fetcher, opener, validator


def redirect(location):
    headers = Message()
    headers["Location"] = location
    return HTTPError(URL, 302, "Found", headers, BytesIO())


def test_no_automatic_redirect():
    assert cf._NoRedirect().redirect_request(None, None, 302, "", {}, URL) is None


def test_get_has_no_credentials_and_reads_bounded_body(client):
    fetcher, opener, _ = client
    opener.open.return_value = Response(Content_Length="2")
    result = fetcher.fetch(URL)
    assert result.body == b"ok"
    assert result.content_type == "text/html"
    assert fetcher.bytes_read == 2 and fetcher.requests == 1
    request = opener.open.call_args.args[0]
    assert request.get_method() == "GET"
    assert not ({"cookie", "authorization", "referer"} & {k.lower() for k, _ in request.header_items()})
    assert opener.open.call_args.kwargs["timeout"] == 8


@pytest.mark.parametrize("target", [
    "http://example.com/page", "https://evil.example/page",
    "https://example.com:444/page", "https://user@example.com/page",
    "https://@example.com/page", "https://example.com\\@evil.example/page",
    "https://example.com/\npage", "file:///test", "https://127.0.0.1/",
    "https://example.com%2e/",
])
def test_outside_or_ambiguous_urls_rejected_before_dns(client, target):
    fetcher, opener, validator = client
    with pytest.raises(UnsafeURLError):
        fetcher.fetch(target)
    validator.assert_not_called()
    opener.open.assert_not_called()


def test_same_origin_redirect_is_rechecked(client):
    fetcher, opener, validator = client
    target = "https://example.com/next"
    opener.open.side_effect = [redirect("/next"), Response(url=target)]
    assert fetcher.fetch(URL).url == target
    assert [c.args[0].full_url for c in opener.open.call_args_list] == [URL, target]
    assert [c.args[0] for c in validator.call_args_list] == [URL, target, target]
    assert fetcher.requests == 2


def test_cross_origin_redirect_never_requested(client):
    fetcher, opener, validator = client
    opener.open.side_effect = redirect("https://evil.example/")
    with pytest.raises(UnsafeURLError):
        fetcher.fetch(URL)
    assert opener.open.call_count == 1
    validator.assert_called_once_with(URL)


def test_dns_rejection_prevents_request(client):
    fetcher, opener, validator = client
    validator.side_effect = UnsafeURLError("private")
    with pytest.raises(UnsafeURLError):
        fetcher.fetch(URL)
    opener.open.assert_not_called()


def test_redirect_budget(client):
    fetcher, opener, _ = client
    opener.open.side_effect = [redirect("/page") for _ in range(4)]
    with pytest.raises(cf.ResourceLimitError):
        fetcher.fetch(URL)
    assert opener.open.call_count == 4


@pytest.mark.parametrize("response", [
    lambda: Response(kind="video/mp4"),
    lambda: Response(Content_Encoding="gzip"),
    lambda: Response(Content_Length="9999999"),
    lambda: Response(Content_Length="3"),
    lambda: Response(Content_Length="-1"),
    lambda: Response(body=b"x" * 512001),
])
def test_disallowed_responses(client, response):
    fetcher, opener, _ = client
    opener.open.return_value = response()
    with pytest.raises(cf.ResourceLimitError):
        fetcher.fetch(URL)


def test_budget_counts_failed_attempts_and_redirects(client):
    fetcher, opener, _ = client
    opener.open.side_effect = [HTTPError(URL, 403, "Denied", Message(), BytesIO()) for _ in range(12)]
    for _ in range(12):
        with pytest.raises(HTTPError):
            fetcher.fetch(URL)
    with pytest.raises(cf.ResourceLimitError):
        fetcher.fetch(URL)
    assert opener.open.call_count == 12


def test_aggregate_byte_budget(client):
    fetcher, opener, _ = client
    opener.open.side_effect = [Response(body=b"x" * 500000) for _ in range(4)]
    for _ in range(4):
        fetcher.fetch(URL)
    assert fetcher.bytes_read == 2000000
    with pytest.raises(cf.ResourceLimitError):
        fetcher.fetch(URL)
    assert opener.open.call_count == 4
