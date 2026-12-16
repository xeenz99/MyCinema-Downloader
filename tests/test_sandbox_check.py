import errno
import socket

import pytest

from mycinema_downloader import sandbox_check as sc


def test_writable_mapping_is_detected_and_probe_removed(tmp_path):
    existing = tmp_path / "existing.txt"
    existing.write_text("unchanged")
    assert sc.check_mapping(tmp_path) == "writable"
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_text() == "unchanged"


def test_read_only_mapping_and_missing_mapping(monkeypatch, tmp_path):
    def denied(**kwargs):
        raise PermissionError(errno.EACCES, "denied")
    monkeypatch.setattr(sc.tempfile, "NamedTemporaryFile", denied)
    assert sc.check_mapping(tmp_path) == "read-only"
    assert sc.check_mapping(tmp_path / "absent") == "unknown"


@pytest.mark.parametrize("error,expected", [
    (TimeoutError(), "unreachable"),
    (OSError(errno.ENETUNREACH, "no network"), "unreachable"),
    (OSError(errno.EINVAL, "invalid"), "unknown"),
])
def test_network_outcomes(monkeypatch, error, expected):
    def connect(address, timeout):
        assert address == sc.PUBLIC_ENDPOINT
        assert timeout == 3
        raise error
    monkeypatch.setattr(socket, "create_connection", connect)
    assert sc.check_network() == expected


def test_network_reachable(monkeypatch):
    class Connection:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
    monkeypatch.setattr(socket, "create_connection", lambda *args, **kwargs: Connection())
    assert sc.check_network() == "reachable"


@pytest.mark.parametrize("mapping,network,expected", [
    ("read-only", "unreachable", True),
    ("writable", "unreachable", False),
    ("read-only", "reachable", False),
    ("unknown", "unreachable", False),
    ("read-only", "unknown", False),
])
def test_browser_runs_only_after_expected_prechecks(monkeypatch, tmp_path, mapping, network, expected):
    monkeypatch.setattr(sc, "check_mapping", lambda folder: mapping)
    monkeypatch.setattr(sc, "check_network", lambda: network)
    calls = []
    def browser():
        calls.append(True)
        return 0
    report = sc.run_checks(tmp_path, browser)
    assert report.expected is expected
    assert bool(calls) is expected
    assert report.browser == ("passed" if expected else "skipped")


def test_failed_browser_is_not_success(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, "check_mapping", lambda folder: "read-only")
    monkeypatch.setattr(sc, "check_network", lambda: "unreachable")
    assert not sc.run_checks(tmp_path, lambda: 1).expected
