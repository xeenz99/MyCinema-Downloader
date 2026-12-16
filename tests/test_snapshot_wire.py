import json

import pytest

from mycinema_downloader.controlled_fetch import Resource
from mycinema_downloader.offline_snapshot import OfflineSnapshot, SnapshotScript
from mycinema_downloader import snapshot_wire as wire

BASE = "https://example.test/"
PAGE = Resource(BASE + "page", "text/html", b"<script src='a.js'></script>")
SCRIPT = SnapshotScript(BASE + "a.js", Resource(BASE + "final.js", "text/javascript", b"throw Error('inert');"))
SNAPSHOT = OfflineSnapshot(PAGE, (SCRIPT,), 1, True)


def test_round_trip_preserves_inert_bytes_and_redirect_metadata():
    data = wire.encode_snapshot(SNAPSHOT)
    assert wire.decode_snapshot(data) == SNAPSHOT
    assert b"throw Error" not in data


@pytest.mark.parametrize("change", [
    lambda root: root.update(version=True),
    lambda root: root.update(version=2),
    lambda root: root.update(extra="unknown"),
    lambda root: root.update(skipped=-1),
    lambda root: root.update(truncated=1),
    lambda root: root["page"].update(type="video/mp4"),
    lambda root: root["page"].update(body="@@@@"),
    lambda root: root["page"].update(body="YQ==="),
    lambda root: root["scripts"][0].update(requested_url="file:///secret"),
    lambda root: root["scripts"][0].update(requested_url="https://other.test/x.js"),
    lambda root: root["scripts"][0]["resource"].update(url=BASE+"final.js#fragment"),
    lambda root: root["scripts"][0]["resource"].update(type="text/html"),
    lambda root: root["scripts"].append(root["scripts"][0]),
    lambda root: root.update(skipped=8),
    lambda root: root["scripts"][0]["resource"].update(url=PAGE.url),
])
def test_invalid_snapshot_is_rejected(change):
    root = json.loads(wire.encode_snapshot(SNAPSHOT))
    change(root)
    with pytest.raises(ValueError):
        wire.decode_snapshot(json.dumps(root).encode())


def test_duplicate_json_keys_rejected():
    data = wire.encode_snapshot(SNAPSHOT).replace(b'"version":1', b'"version":1,"version":1')
    with pytest.raises(ValueError):
        wire.decode_snapshot(data)


def test_wire_size_limit(monkeypatch):
    data = wire.encode_snapshot(SNAPSHOT)
    monkeypatch.setattr(wire, "MAX_WIRE_BYTES", len(data) - 1)
    with pytest.raises(ValueError):
        wire.decode_snapshot(data)


def test_resource_and_total_limits(monkeypatch):
    data = wire.encode_snapshot(SNAPSHOT)
    monkeypatch.setattr(wire, "_MAX_RESOURCE", len(PAGE.body) - 1)
    with pytest.raises(ValueError):
        wire.decode_snapshot(data)
    with pytest.raises(ValueError):
        wire.encode_snapshot(SNAPSHOT)
    monkeypatch.setattr(wire, "_MAX_RESOURCE", 512_000)
    monkeypatch.setattr(wire, "_MAX_TOTAL", len(PAGE.body) + len(SCRIPT.resource.body) - 1)
    with pytest.raises(ValueError):
        wire.decode_snapshot(data)
    with pytest.raises(ValueError):
        wire.encode_snapshot(SNAPSHOT)


def test_deep_invalid_json_rejected():
    with pytest.raises(ValueError):
        wire.decode_snapshot(b"[" * 5000 + b"]" * 5000)
