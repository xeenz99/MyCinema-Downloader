"""URL validation and public-network destination checks."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit


class UnsafeURLError(ValueError):
    """Raised when a URL is not safe to request."""


def validate_public_http_url(url: str) -> str:
    """Validate an HTTP(S) URL and reject local/private destinations.

    DNS is resolved before use. The network client also revalidates redirects.
    """
    value = url.strip()
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError("URL non valida.") from exc

    if parts.scheme.lower() not in {"http", "https"}:
        raise UnsafeURLError("Sono consentiti soltanto URL HTTP e HTTPS.")
    if not parts.hostname or parts.username or parts.password:
        raise UnsafeURLError("URL senza host valido o con credenziali incorporate.")
    if port is not None and not (1 <= port <= 65535):
        raise UnsafeURLError("Porta non valida.")

    host = parts.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        raise UnsafeURLError("Gli indirizzi locali non sono consentiti.")

    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            records = socket.getaddrinfo(host, port or (443 if parts.scheme == "https" else 80),
                                         type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise UnsafeURLError("Impossibile risolvere il nome host.") from exc
        addresses = {ipaddress.ip_address(record[4][0].split("%")[0]) for record in records}

    if not addresses:
        raise UnsafeURLError("Host senza indirizzi IP validi.")
    for address in addresses:
        if (not address.is_global or address.is_private or address.is_loopback
                or address.is_link_local or address.is_multicast or address.is_reserved
                or address.is_unspecified):
            raise UnsafeURLError("Sono consentiti soltanto host pubblici.")

    return value
