"""HTTP handlers that pin validated DNS answers to the actual socket."""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urlsplit
from urllib.request import HTTPHandler, HTTPSHandler, ProxyHandler, build_opener

from .security import UnsafeURLError, validate_public_http_url


def _public_ip_for_host(host: str, port: int) -> str:
    """Resolve once, reject the whole answer set if any address is non-public."""
    try:
        records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeURLError("Impossibile risolvere il nome host.") from exc
    addresses = []
    for record in records:
        address = ipaddress.ip_address(record[4][0].split("%")[0])
        if not address.is_global or address.is_private or address.is_loopback or address.is_link_local or address.is_multicast or address.is_reserved or address.is_unspecified:
            raise UnsafeURLError("Sono consentiti soltanto host pubblici.")
        if str(address) not in addresses:
            addresses.append(str(address))
    if not addresses:
        raise UnsafeURLError("Host senza indirizzi IP validi.")
    return addresses[0]


def _host_port(authority: str, default_port: int) -> tuple[str, int]:
    parts = urlsplit("//" + authority)
    if not parts.hostname:
        raise UnsafeURLError("Host non valido.")
    return parts.hostname, parts.port or default_port


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, *args, pinned_ip: str, **kwargs):
        super().__init__(host, *args, **kwargs)
        self._pinned_ip = pinned_ip

    def connect(self):
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, *args, pinned_ip: str, context=None, **kwargs):
        super().__init__(host, *args, context=context, **kwargs)
        self._pinned_ip = pinned_ip

    def connect(self):
        raw = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


class _PinnedHTTPHandler(HTTPHandler):
    def http_open(self, req):
        validate_public_http_url(req.full_url)
        host, port = _host_port(req.host, 80)
        pinned = _public_ip_for_host(host, port)
        return self.do_open(lambda _host, **kw: _PinnedHTTPConnection(_host, pinned_ip=pinned, **kw), req)


class _PinnedHTTPSHandler(HTTPSHandler):
    def https_open(self, req):
        validate_public_http_url(req.full_url)
        host, port = _host_port(req.host, 443)
        pinned = _public_ip_for_host(host, port)
        return self.do_open(lambda _host, **kw: _PinnedHTTPSConnection(
            _host, pinned_ip=pinned, context=self._context, **kw
        ), req)


def safe_opener(*handlers):
    """Build an opener without environment proxies and with DNS-pinned sockets."""
    return build_opener(ProxyHandler({}), _PinnedHTTPHandler(), _PinnedHTTPSHandler(), *handlers)
