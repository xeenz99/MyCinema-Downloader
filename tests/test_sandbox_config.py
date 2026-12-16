"""Check the offline sandbox configuration, not the hypervisor runtime."""
from pathlib import Path
from xml.etree import ElementTree


def test_sandbox_config_has_no_network_or_writable_host_share():
    path = Path(__file__).resolve().parents[1] / "scripts" / "browser-offline.wsb"
    root = ElementTree.parse(path).getroot()
    assert root.tag == "Configuration"
    expected = {
        "VGpu": "Disable",
        "Networking": "Disable",
        "AudioInput": "Disable",
        "VideoInput": "Disable",
        "ProtectedClient": "Enable",
        "PrinterRedirection": "Disable",
        "ClipboardRedirection": "Disable",
        "MemoryInMB": "4096",
    }
    assert len(root) == len(expected) + 1
    assert {node.tag: node.text for node in root if node.tag != "MappedFolders"} == expected
    mappings = root.findall("MappedFolders/MappedFolder")
    assert len(mappings) == 1
    assert len(mappings[0]) == 3
    assert {node.tag: node.text for node in mappings[0]} == {
        "HostFolder": r"C:\MyCinemaDownloaderSandbox",
        "SandboxFolder": r"C:\BrowserProbe",
        "ReadOnly": "true",
    }
    assert root.find("LogonCommand") is None
