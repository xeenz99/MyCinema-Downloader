"""Versioned, bounded inert snapshot interchange; no network or execution."""
from __future__ import annotations

import base64
import binascii
import json
from urllib.parse import urlsplit

from .controlled_fetch import Resource, _origin, _MAX_RESOURCE, _MAX_TOTAL
from .offline_snapshot import OfflineSnapshot, SnapshotScript, _HTML_TYPES
from .script_discovery import MAX_SCRIPTS, _JS_TYPES

MAX_WIRE_BYTES = 3_000_000


def _invalid():
    return ValueError("Istantanea browser non valida o fuori limite.")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _invalid()
        result[key] = value
    return result


def _fields(value, expected):
    if not isinstance(value, dict) or set(value) != expected:
        raise _invalid()


def _address(value, origin=None):
    current = _origin(value)
    if "#" in value or urlsplit(value).fragment or (origin is not None and current != origin):
        raise _invalid()
    return current


def _resource(value, types, origin, remaining):
    _fields(value, {"url", "type", "body"})
    _address(value["url"], origin)
    if not isinstance(value["type"], str) or value["type"] not in types:
        raise _invalid()
    encoded = value["body"]
    limit = min(_MAX_RESOURCE, remaining)
    if not isinstance(encoded, str) or len(encoded) > 4 * ((limit + 2) // 3):
        raise _invalid()
    try:
        body = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise _invalid() from None
    if len(body) > limit or base64.b64encode(body).decode("ascii") != encoded:
        raise _invalid()
    return Resource(value["url"], value["type"], body)


def decode_snapshot(payload: bytes) -> OfflineSnapshot:
    """Accept only the defined schema and resource budgets, without DNS.

    Structural validation is not authorization or an OS isolation guarantee.
    The returned bytes remain untrusted. No script is ever executed here.
    """
    if not isinstance(payload, bytes) or len(payload) > MAX_WIRE_BYTES:
        raise _invalid()
    try:
        root = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_pairs)
        _fields(root, {"version", "page", "scripts", "skipped", "truncated"})
        if type(root["version"]) is not int or root["version"] != 1:
            raise _invalid()
        if type(root["skipped"]) is not int or not 0 <= root["skipped"] <= MAX_SCRIPTS:
            raise _invalid()
        if type(root["truncated"]) is not bool:
            raise _invalid()
        scripts = root["scripts"]
        if not isinstance(scripts, list) or len(scripts) + root["skipped"] > MAX_SCRIPTS:
            raise _invalid()
        _fields(root["page"], {"url", "type", "body"})
        origin = _address(root["page"]["url"])
        page = _resource(root["page"], _HTML_TYPES, origin, _MAX_TOTAL)
        remaining = _MAX_TOTAL - len(page.body)
        seen = {page.url}
        parsed = []
        for script in scripts:
            _fields(script, {"requested_url", "resource"})
            requested = script["requested_url"]
            _address(requested, origin)
            if requested in seen:
                raise _invalid()
            seen.add(requested)
            resource = _resource(script["resource"], _JS_TYPES, origin, remaining)
            if resource.url == page.url:
                raise _invalid()
            remaining -= len(resource.body)
            parsed.append(SnapshotScript(requested, resource))
        return OfflineSnapshot(page, tuple(parsed), root["skipped"], root["truncated"])
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise _invalid() from None


def encode_snapshot(snapshot: OfflineSnapshot) -> bytes:
    """Encode and validate the same wire contract as the receiving process."""
    if not isinstance(snapshot, OfflineSnapshot) or len(snapshot.scripts) > MAX_SCRIPTS:
        raise _invalid()
    resources = [snapshot.page, *(script.resource for script in snapshot.scripts)]
    if any(not isinstance(r.body, bytes) or len(r.body) > _MAX_RESOURCE for r in resources):
        raise _invalid()
    if sum(len(r.body) for r in resources) > _MAX_TOTAL:
        raise _invalid()

    def pack(resource):
        return {"url": resource.url, "type": resource.content_type,
                "body": base64.b64encode(resource.body).decode("ascii")}

    payload = json.dumps({
        "version": 1,
        "page": pack(snapshot.page),
        "scripts": [{"requested_url": s.requested_url, "resource": pack(s.resource)}
                    for s in snapshot.scripts],
        "skipped": snapshot.skipped, "truncated": snapshot.truncated,
    }, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    decode_snapshot(payload)
    return payload
