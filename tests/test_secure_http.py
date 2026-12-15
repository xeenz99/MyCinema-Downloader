import socket
from unittest.mock import patch

import pytest

from mycinema_downloader.secure_http import (
    _PinnedHTTPConnection,
    _public_ip_for_host,
)
from mycinema_downloader.security import UnsafeURLError


def _record(ip):
    return (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))


def test_dns_resolution_returns_the_validated_ip():
    with patch("mycinema_downloader.secure_http.socket.getaddrinfo", return_value=[_record("93.184.216.34")]):
        assert _public_ip_for_host("example.com", 443) == "93.184.216.34"


def test_dns_resolution_rejects_mixed_public_and_private_answers():
    with patch("mycinema_downloader.secure_http.socket.getaddrinfo",
               return_value=[_record("93.184.216.34"), _record("127.0.0.1")]):
        with pytest.raises(UnsafeURLError):
            _public_ip_for_host("example.com", 443)


def test_http_connection_uses_pinned_ip_not_hostname_resolution():
    connection = _PinnedHTTPConnection("example.com", 80, pinned_ip="93.184.216.34")
    class FakeSocket:\n        def close(self):\n            pass\n\n    fake_socket = FakeSocket()
    with patch("mycinema_downloader.secure_http.socket.create_connection", return_value=fake_socket) as connect:
        connection.connect()
    assert connect.call_args.args[0] == ("93.184.216.34", 80)
    assert connection.sock is fake_socket
    connection.close()
