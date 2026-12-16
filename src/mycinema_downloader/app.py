"""Minimal PySide6 desktop interface."""
from __future__ import annotations

import sys
import threading
import time
from http.client import HTTPException

from PySide6.QtCore import QProcess, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QProgressBar, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .analyzer import AnalysisStats, MediaCandidate, analysis_error_message, analysis_summary, analyze_url
from .downloader import download_file
from .dash import download_dash
from .hls import download_hls
from .script_discovery import discover_external_scripts
from .filenames import suggested_filename


class _AnalyzeWorker(QThread):
    completed = Signal(object, object)
    failed = Signal(str)

    def __init__(self, url: str, extended: bool = False):
        super().__init__()
        self.url = url
        self.extended = extended

    def run(self):
        try:
            stats = AnalysisStats()
            candidates = analyze_url(self.url, max_pages=15, max_depth=2, stats=stats)
            if self.extended and stats.script_pages:
                try:
                    extra = discover_external_scripts(self.url)
                    known = {candidate.url for candidate in candidates}
                    candidates.extend(candidate for candidate in extra.candidates if candidate.url not in known)
                    stats.extended_summary = f" Script esterni analizzati: {extra.inspected}; non analizzati: {extra.skipped}."
                    if extra.truncated:
                        stats.extended_summary += " Limite degli script o dei risultati raggiunto."
                except (OSError, HTTPException, ValueError):
                    stats.extended_summary = " Ricerca negli script esterni non disponibile per questa pagina."
            self.completed.emit(candidates, stats)
        except Exception as exc:
            self.failed.emit(analysis_error_message(exc))


class _DownloadWorker(QThread):
    progress = Signal(object, object)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, url: str, target: str, kind: str = "File video", max_height: int | None = None):
        super().__init__()
        self.url, self.target, self.kind = url, target, kind
        self.max_height = max_height
        self.cancel_event = threading.Event()
        self._last_progress = None

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            download = {"HLS": download_hls, "DASH": download_dash}.get(self.kind, download_file)
            options = {"max_height": self.max_height} if self.kind == "HLS" else {}
            path = download(
                self.url, self.target, self._progress, self.cancel_event, **options
            )
            self.completed.emit(str(path))
        except Exception as exc:
            self.failed.emit(str(exc))

    def _progress(self, received: int, total: int | None):
        now = time.monotonic()
        if self._last_progress is None or now - self._last_progress >= 0.15 or (total and received >= total):
            self._last_progress = now
            self.progress.emit(received, total)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MyCinema Downloader")
        self.resize(900, 580)
        self.candidates: list[MediaCandidate] = []
        self.analyzer: _AnalyzeWorker | None = None
        self.downloader: _DownloadWorker | None = None
        self._closing = False
        self._browser_timed_out = False
        self.browser_process = QProcess(self)
        self.browser_process.finished.connect(self._browser_finished)
        self.browser_process.errorOccurred.connect(self._browser_error)
        self.browser_timer = QTimer(self)
        self.browser_timer.setSingleShot(True)
        self.browser_timer.timeout.connect(self._browser_timeout)

        root = QWidget()
        layout = QVBoxLayout(root)
        row = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("Incolla un URL pubblico HTTP/HTTPS…")
        self.analyze_button = QPushButton("Analizza")
        self.analyze_button.clicked.connect(self.analyze)
        row.addWidget(self.url, 1)
        row.addWidget(self.analyze_button)
        layout.addLayout(row)
        self.extended_search = QCheckBox("Cerca anche negli script esterni (HTTPS, sperimentale)")
        self.extended_search.setToolTip("Legge riferimenti espliciti negli script della stessa origine; non esegue JavaScript. Può richiedere più tempo.")
        layout.addWidget(self.extended_search)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Tipo", "Indirizzo", "Dimensione"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._refresh_controls)
        layout.addWidget(self.table, 1)

        controls = QHBoxLayout()
        self.download_button = QPushButton("Scarica selezionato")
        self.download_button.clicked.connect(self.download_selected)
        self.download_button.setEnabled(False)
        self.cancel_button = QPushButton("Annulla")
        self.cancel_button.clicked.connect(self.cancel_download)
        self.cancel_button.setEnabled(False)
        self.quality = QComboBox()
        for label, height in [("Automatica", None), ("Fino a 2160p", 2160), ("Fino a 1080p", 1080), ("Fino a 720p", 720), ("Fino a 480p", 480), ("Fino a 360p", 360)]:
            self.quality.addItem(label, height)
        self.quality.setToolTip("Solo playlist master HLS: seleziona la migliore variante entro il limite. Nessuna conversione.")
        self.quality.setEnabled(False)
        controls.addWidget(QLabel("Qualità HLS:"))
        controls.addWidget(self.quality)
        controls.addWidget(self.download_button)
        controls.addWidget(self.cancel_button)
        layout.addLayout(controls)

        self.browser_check = QPushButton("Verifica browser (sperimentale)")
        self.browser_check.clicked.connect(self.check_browser)
        self.browser_status = QLabel("Browser: navigazione esterna non ancora disponibile.")
        self.browser_status.setWordWrap(True)
        layout.addWidget(self.browser_check)
        layout.addWidget(self.browser_status)

        self.status = QLabel("Pronto. Sono supportati URL pubblici senza login o DRM.")
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.download_details = QLabel("")
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addWidget(self.download_details)
        self.setCentralWidget(root)

    def _refresh_controls(self):
        # Qt selection changes during table construction can precede the buttons.
        if not hasattr(self, "download_button"):
            return
        analyzing = self.analyzer is not None and self.analyzer.isRunning()
        downloading = self.downloader is not None and self.downloader.isRunning()
        idle = not (self._closing or analyzing or downloading)
        self.analyze_button.setEnabled(idle)
        self.extended_search.setEnabled(idle)
        self.download_button.setEnabled(idle and 0 <= self.table.currentRow() < len(self.candidates))
        self.cancel_button.setEnabled(downloading and not self._closing)
        row = self.table.currentRow()
        self.quality.setEnabled(idle and 0 <= row < len(self.candidates) and self.candidates[row].kind == "HLS")

    def analyze(self):
        if self._closing or (self.analyzer and self.analyzer.isRunning()) or (self.downloader and self.downloader.isRunning()):
            return
        url = self.url.text().strip()
        if not url:
            QMessageBox.information(self, "URL mancante", "Inserisci un URL da analizzare.")
            return
        self.candidates = []
        self.table.setRowCount(0)
        self.analyze_button.setEnabled(False)
        self.download_button.setEnabled(False)
        self.status.setText("Analisi in corso…")
        self.extended_search.setEnabled(False)
        self.quality.setEnabled(False)
        self.analyzer = _AnalyzeWorker(url, self.extended_search.isChecked())
        self.analyzer.completed.connect(self.show_candidates)
        self.analyzer.failed.connect(self.show_error)
        self.analyzer.finished.connect(self._refresh_controls)
        self.analyzer.start()

    def show_candidates(self, candidates, stats):
        self.candidates = list(candidates)
        self.table.setRowCount(len(self.candidates))
        for row, item in enumerate(self.candidates):
            self.table.setItem(row, 0, QTableWidgetItem(item.kind))
            self.table.setItem(row, 1, QTableWidgetItem(item.url))
            self.table.setItem(row, 2, QTableWidgetItem(
                f"{item.size / 1024 / 1024:.1f} MB" if item.size is not None else "N/D"
            ))
        if self.candidates:
            self.table.selectRow(0)
        self.status.setText(analysis_summary(self.candidates, stats) + stats.extended_summary)

    def show_error(self, message: str):
        self.status.setText(f"Errore: {message}")

    def download_selected(self):
        if self._closing or (self.analyzer and self.analyzer.isRunning()) or (self.downloader and self.downloader.isRunning()):
            return
        row = self.table.currentRow()
        if row < 0 or row >= len(self.candidates):
            QMessageBox.information(self, "Selezione", "Seleziona prima un contenuto.")
            return
        item = self.candidates[row]
        suggested = suggested_filename(item)
        caption = "Salva video" if not suggested.endswith(".video") else "Salva video (estensione .video riconosciuta automaticamente se possibile)"
        target, _ = QFileDialog.getSaveFileName(self, caption, suggested)
        if not target:
            return
        self.download_button.setEnabled(False)
        self.analyze_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.progress.setRange(0, 0)
        self.download_details.setText("In attesa dei dati…")
        self.extended_search.setEnabled(False)
        self.quality.setEnabled(False)
        self.downloader = _DownloadWorker(item.url, target, item.kind, self.quality.currentData() if item.kind == "HLS" else None)
        self.downloader.progress.connect(self.update_download_progress)
        self.downloader.completed.connect(self.download_done)
        self.downloader.failed.connect(self.download_error)
        self.downloader.finished.connect(self.download_finished)
        self.status.setText("Download in corso…")
        self.downloader.start()

    def cancel_download(self):
        if self.downloader and self.downloader.isRunning():
            self.downloader.cancel()
            self.status.setText("Annullamento richiesto…")

    def update_download_progress(self, received: int, total: int | None):
        mib = received / (1024 * 1024)
        if total is not None and total > 0:
            self.progress.setRange(0, 100)
            # Completion is shown only once the temporary file is published.
            self.progress.setValue(min(99, max(0, received * 100 // total)))
            self.download_details.setText(f"{mib:.2f} / {total / (1024 * 1024):.2f} MiB ricevuti")
        else:
            self.progress.setRange(0, 0)
            self.download_details.setText(f"{mib:.2f} MiB ricevuti · dimensione totale sconosciuta")

    def download_done(self, path: str):
        self.status.setText(f"Download completato: {path}")
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.download_details.setText("File salvato.")

    def download_error(self, message: str):
        self.status.setText(f"Download non completato: {message}")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.download_details.setText("Download non completato.")

    def download_finished(self):
        self._refresh_controls()

    def check_browser(self):
        if self._closing or self.browser_process.state() != QProcess.ProcessState.NotRunning:
            return
        self._browser_timed_out = False
        self.browser_check.setEnabled(False)
        self.browser_status.setText("Browser: verifica JavaScript su pagina dimostrativa…")
        self.browser_timer.start(25000)
        args = ["--browser-check"] if getattr(sys, "frozen", False) else [
            "-m", "mycinema_downloader", "--browser-check"
        ]
        self.browser_process.start(sys.executable, args)

    def _browser_timeout(self):
        self._browser_timed_out = True
        self.browser_process.kill()

    def _browser_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.browser_timer.stop()
            self.browser_status.setText("Browser: impossibile avviare la verifica.")
            self.browser_check.setEnabled(not self._closing)

    def _browser_finished(self, exit_code, exit_status):
        self.browser_timer.stop()
        if self._browser_timed_out:
            message = "Browser: verifica scaduta."
        elif exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            message = "Browser: JavaScript verificato su pagina dimostrativa. Siti esterni non abilitati."
        else:
            message = "Browser: verifica non riuscita. Siti esterni non abilitati."
        self.browser_status.setText(message)
        self.browser_check.setEnabled(not self._closing)

    def closeEvent(self, event):
        if self.browser_process.state() != QProcess.ProcessState.NotRunning:
            self.browser_timer.stop()
            self.browser_process.kill()
            self.browser_process.waitForFinished(2000)

        active_workers = [
            worker for worker in (self.analyzer, self.downloader)
            if worker and worker.isRunning()
        ]
        if not active_workers:
            event.accept()
            return

        event.ignore()
        if self._closing:
            return
        self._closing = True
        if self.downloader and self.downloader.isRunning():
            self.downloader.cancel()
        for worker in active_workers:
            worker.finished.connect(self._close_when_workers_finish)

    def _close_when_workers_finish(self):
        if not any(
            worker and worker.isRunning()
            for worker in (self.analyzer, self.downloader)
        ):
            self.close()


def main() -> int:
    """Start the desktop application from either supported entry point."""
    if sys.argv[1:] == ["--browser-check"]:
        from .browser_probe import main as browser_main
        return browser_main()
    application = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow()
    window.show()
    if "--smoke-test" in sys.argv:
        if not window.isVisible():
            return 1
        QTimer.singleShot(100, application.quit)
    return application.exec()
