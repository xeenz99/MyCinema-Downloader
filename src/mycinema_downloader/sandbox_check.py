"""Manual Windows Sandbox diagnostic, never an isolation attestation."""
from __future__ import annotations

from dataclasses import dataclass
import errno
import os
from pathlib import Path
import socket
import tempfile

# Fixed public endpoint, no application data is sent. A negative result alone
# may be caused by a firewall, outage or missing network rather than isolation.
PUBLIC_ENDPOINT = ("1.1.1.1", 443)


@dataclass(frozen=True)
class SandboxChecks:
    mapping: str
    network: str
    browser: str

    @property
    def expected(self) -> bool:
        return (self.mapping, self.network, self.browser) == (
            "read-only", "unreachable", "passed")


def check_mapping(folder: Path) -> str:
    if not folder.is_dir():
        return "unknown"
    name = None
    try:
        # Exclusive empty temporary file, never overwrite a preexisting file.
        with tempfile.NamedTemporaryFile(prefix=".sandbox-probe-", dir=folder,
                                         delete=False) as handle:
            name = Path(handle.name)
    except OSError as exc:
        if exc.errno in {errno.EACCES, errno.EPERM, errno.EROFS}:
            return "read-only"
        return "unknown"
    finally:
        if name is not None:
            try:
                name.unlink()
            except OSError:
                # A writable mapping is a failed check even if cleanup fails.
                pass
    return "writable"


def check_network() -> str:
    try:
        with socket.create_connection(PUBLIC_ENDPOINT, timeout=3):
            return "reachable"
    except (TimeoutError, ConnectionError):
        return "unreachable"
    except OSError as exc:
        if exc.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH,
                         errno.ECONNREFUSED, errno.ETIMEDOUT} or getattr(
                             exc, "winerror", None) in {10051, 10060, 10061, 10065}:
            return "unreachable"
        return "unknown"


def run_checks(folder: Path, browser_check) -> SandboxChecks:
    mapping = check_mapping(folder)
    network = check_network()
    # Do not execute even the synthetic browser fixture if the preliminary
    # expected offline conditions are absent or indeterminate.
    browser = "skipped"
    if mapping == "read-only" and network == "unreachable":
        try:
            browser = "passed" if browser_check() == 0 else "failed"
        except (OSError, ValueError):
            browser = "failed"
    return SandboxChecks(mapping, network, browser)


def main() -> int:
    import sys

    if os.name != "nt":
        return 2
    from PySide6.QtWidgets import QApplication, QMessageBox

    application = QApplication.instance() or QApplication([])
    folder = Path(r"C:\BrowserProbe")
    if not folder.is_dir():
        QMessageBox.warning(None, "Collaudo offline",
                            "Apri il pacchetto nella Windows Sandbox configurata. "
                            "La cartella C:\\BrowserProbe non è disponibile.")
        return 2
    answer = QMessageBox.question(
        None, "Collaudo offline",
        "Esegui soltanto nella Windows Sandbox offline. Confermi di averla avviata "
        "con il profilo browser-offline.wsb e di aver verificato la raggiungibilità "
        "di 1.1.1.1:443 dall'host? Il controllo tenta una connessione TCP e la "
        "creazione di un file vuoto temporaneo nella cartella di prova.")
    if answer != QMessageBox.StandardButton.Yes:
        return 2

    import subprocess

    def browser():
        args = [sys.executable]
        if not getattr(sys, "frozen", False):
            args.extend(["-m", "mycinema_downloader"])
        args.append("--browser-check")
        try:
            return subprocess.run(args, timeout=45, check=False).returncode
        except subprocess.TimeoutExpired:
            return 1

    report = run_checks(folder, browser)
    labels = {
        "read-only": "scrittura rifiutata", "writable": "scrittura possibile",
        "unreachable": "connessione non riuscita", "reachable": "connessione riuscita",
        "unknown": "indeterminato", "passed": "superata", "failed": "fallita",
        "skipped": "non eseguita",
    }
    message = (
        f"Cartella mappata: {labels[report.mapping]}\n"
        f"TCP pubblico: {labels[report.network]}\n"
        f"Fixture browser: {labels[report.browser]}\n\n"
        "Il risultato è diagnostico, NON dimostra l'isolamento dell'hypervisor, "
        "della rete locale, DNS o altri canali. Non abilita pagine esterne."
    )
    if report.expected:
        QMessageBox.information(None, "Condizioni attese osservate", message)
    else:
        QMessageBox.warning(None, "Collaudo non conclusivo o fallito", message)
    return 0 if report.expected else 1
