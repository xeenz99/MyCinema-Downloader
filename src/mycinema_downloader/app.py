"""Minimal PySide6 desktop interface."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from http.client import HTTPException

from PySide6.QtCore import QProcess, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QProgressBar, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QSpinBox,
)

from .analyzer import AnalysisStats, MediaCandidate, analysis_error_message, analysis_summary, analyze_url, check_cancelled
from .analyzer import DEFAULT_SEARCH_PAGES, DEFAULT_SEARCH_DEPTH, MAX_SEARCH_PAGES, MAX_SEARCH_DEPTH
from .downloader import download_file
from .dash import download_dash
from .hls import download_hls
from .script_discovery import discover_external_scripts
from .filenames import suggested_filename
from .download_queue import DownloadQueue, MAX_JOBS


class _AnalyzeWorker(QThread):
    completed = Signal(object, object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, url: str, extended: bool = False, external_embeds: bool = False,
                 max_pages: int = DEFAULT_SEARCH_PAGES, max_depth: int = DEFAULT_SEARCH_DEPTH):
        super().__init__()
        self.url = url
        self.extended = extended
        self.external_embeds = external_embeds
        self.max_pages = max_pages
        self.max_depth = max_depth
        self.cancel_event = threading.Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            stats = AnalysisStats()
            candidates = analyze_url(self.url, max_pages=self.max_pages, max_depth=self.max_depth, stats=stats,
                                     cancel_event=self.cancel_event, external_embeds=self.external_embeds)
            check_cancelled(self.cancel_event)
            if self.extended and stats.script_pages:
                try:
                    extra = discover_external_scripts(self.url, cancel_event=self.cancel_event)
                    known = {candidate.url for candidate in candidates}
                    candidates.extend(candidate for candidate in extra.candidates if candidate.url not in known)
                    stats.extended_summary = f" Script esterni analizzati: {extra.inspected}; non analizzati: {extra.skipped}."
                    if extra.truncated:
                        stats.extended_summary += " Limite degli script o dei risultati raggiunto."
                except InterruptedError:
                    raise
                except (OSError, HTTPException, ValueError):
                    stats.extended_summary = " Ricerca negli script esterni non disponibile per questa pagina."
            check_cancelled(self.cancel_event)
            self.completed.emit(candidates, stats)
        except InterruptedError:
            self.cancelled.emit()
        except Exception as exc:
            if self.cancel_event.is_set():
                self.cancelled.emit()
            else:
                self.failed.emit(analysis_error_message(exc))


class _DownloadWorker(QThread):
    progress = Signal(object, object)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, url: str, target: str, kind: str = "File video", max_height: int | None = None,
                 ffmpeg: str | None = None):
        super().__init__()
        self.url, self.target, self.kind = url, target, kind
        self.max_height = max_height
        self.ffmpeg = ffmpeg
        self.cancel_event = threading.Event()
        self._last_progress = None
        self.outcome = ("failed", "Worker terminato senza esito.")

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            download = {"HLS": download_hls, "DASH": download_dash}.get(self.kind, download_file)
            options = {"max_height": self.max_height} if self.kind == "HLS" else {}
            if self.kind == "HLS" and self.ffmpeg is not None:
                options["ffmpeg"] = self.ffmpeg
            path = download(
                self.url, self.target, self._progress, self.cancel_event, **options
            )
            self.outcome = ("completed", str(path))
            self.completed.emit(str(path))
        except InterruptedError as exc:
            self.outcome = ("cancelled" if self.cancel_event.is_set() else "failed", str(exc))
            self.failed.emit(str(exc))
        except Exception as exc:
            self.outcome = ("failed", str(exc))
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
        self.resize(1000, 750)
        self.candidates: list[MediaCandidate] = []
        self.analyzer: _AnalyzeWorker | None = None
        self.downloader: _DownloadWorker | None = None
        self.queue = DownloadQueue()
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
        self.external_players = QCheckBox("Analizza anche i player incorporati su altri domini")
        self.external_players.setToolTip("Legge gli iframe pubblici esplicitamente incorporati, entro i limiti di ricerca. Non esegue JavaScript e non segue link esterni generici.")
        layout.addWidget(self.external_players)

        search_limits = QHBoxLayout()
        self.search_pages = QSpinBox()
        self.search_pages.setRange(1, MAX_SEARCH_PAGES)
        self.search_pages.setValue(DEFAULT_SEARCH_PAGES)
        self.search_pages.setToolTip("Numero massimo di pagine e player analizzati nella stessa ricerca.")
        self.search_depth = QSpinBox()
        self.search_depth.setRange(0, MAX_SEARCH_DEPTH)
        self.search_depth.setValue(DEFAULT_SEARCH_DEPTH)
        self.search_depth.setToolTip("Profondità dei collegamenti: 0 analizza solo la pagina iniziale.")
        search_limits.addWidget(QLabel("Pagine massime:"))
        search_limits.addWidget(self.search_pages)
        search_limits.addWidget(QLabel("Profondità:"))
        search_limits.addWidget(self.search_depth)
        search_limits.addStretch(1)
        layout.addLayout(search_limits)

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
        self.enqueue_button = QPushButton("Aggiungi alla coda")
        self.enqueue_button.clicked.connect(self.enqueue_selected)
        self.enqueue_button.setEnabled(False)
        controls.addWidget(self.enqueue_button)
        controls.addWidget(self.cancel_button)
        layout.addLayout(controls)

        audio_row = QHBoxLayout()
        self.separate_audio = QCheckBox("Audio separato HLS (sperimentale)")
        self.separate_audio.setEnabled(False)
        self.separate_audio.setToolTip("Seleziona la traccia unica o predefinita e uniscila in MKV senza ricodifica. Richiede FFmpeg locale affidabile.")
        self.ffmpeg_path = QLineEdit()
        self.ffmpeg_path.setReadOnly(True)
        self.ffmpeg_path.setPlaceholderText("FFmpeg non selezionato")
        self.ffmpeg_path.setEnabled(False)
        self.ffmpeg_button = QPushButton("Scegli FFmpeg…")
        self.ffmpeg_button.setEnabled(False)
        self.ffmpeg_button.clicked.connect(self.choose_ffmpeg)
        audio_row.addWidget(self.separate_audio)
        audio_row.addWidget(self.ffmpeg_path, 1)
        audio_row.addWidget(self.ffmpeg_button)
        layout.addLayout(audio_row)
        self.separate_audio.toggled.connect(self._refresh_controls)

        layout.addWidget(QLabel("Coda download (sequenziale)"))
        self.queue_table = QTableWidget(0, 4)
        self.queue_table.setHorizontalHeaderLabels(["File", "Stato", "Dati ricevuti", "Esito"])
        self.queue_table.horizontalHeader().setStretchLastSection(True)
        self.queue_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.queue_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.queue_table, 1)
        self.remove_button = QPushButton("Rimuovi dalla coda")
        self.remove_button.setEnabled(False)
        self.remove_button.clicked.connect(self.remove_selected_job)
        self.queue_table.itemSelectionChanged.connect(self._refresh_controls)
        layout.addWidget(self.remove_button)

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
        if not hasattr(self, "remove_button"):
            return
        analyzing = self.analyzer is not None and self.analyzer.isRunning()
        downloading = self.queue.active is not None
        idle = not (self._closing or analyzing or downloading)
        row = self.table.currentRow()
        selected = 0 <= row < len(self.candidates)
        can_add = not (self._closing or analyzing) and selected and len(self.queue.jobs) < MAX_JOBS
        self.analyze_button.setEnabled(idle)
        self.extended_search.setEnabled(idle)
        self.external_players.setEnabled(idle)
        self.search_pages.setEnabled(idle)
        self.search_depth.setEnabled(idle)
        self.download_button.setEnabled(idle and can_add)
        self.enqueue_button.setEnabled(can_add)
        can_cancel_analysis = analyzing and not self.analyzer.cancel_event.is_set()
        self.cancel_button.setEnabled(not self._closing and (can_cancel_analysis or (downloading and self.queue.active.state == "running")))
        self.cancel_button.setText("Annulla analisi" if analyzing else "Annulla download")
        hls_selected = can_add and self.candidates[row].kind == "HLS"
        self.quality.setEnabled(hls_selected)
        self.separate_audio.setEnabled(hls_selected)
        self.ffmpeg_path.setEnabled(hls_selected and self.separate_audio.isChecked())
        self.ffmpeg_button.setEnabled(hls_selected and self.separate_audio.isChecked())
        job = self._selected_job()
        self.remove_button.setEnabled(not self._closing and job is not None and job.state not in {"running", "cancelling"})

    def _selected_job(self):
        row = self.queue_table.currentRow()
        jobs = self.queue.jobs
        return jobs[row] if 0 <= row < len(jobs) else None

    def _render_queue(self):
        selected = self._selected_job()
        jobs = self.queue.jobs
        states = {"pending": "In attesa", "running": "In corso", "cancelling": "Annullamento",
                  "completed": "Completato", "failed": "Errore", "cancelled": "Annullato"}
        self.queue_table.blockSignals(True)
        try:
            self.queue_table.setRowCount(len(jobs))
            for row, job in enumerate(jobs):
                result = Path(job.result).name if job.state == "completed" else (
                    "Download non completato" if job.state == "failed" else "")
                values = (Path(job.target).name, states[job.state], f"{job.received / 1048576:.2f} MiB", result)
                for col, value in enumerate(values):
                    self.queue_table.setItem(row, col, QTableWidgetItem(value))
                if selected is not None and job.id == selected.id:
                    self.queue_table.selectRow(row)
        finally:
            self.queue_table.blockSignals(False)
        self._refresh_controls()

    def remove_selected_job(self):
        job = self._selected_job()
        if self._closing or job is None or job.state in {"running", "cancelling"}:
            return
        self.queue.remove(job.id)
        self.queue_table.clearSelection()
        self.queue_table.setCurrentCell(-1, -1)
        self._render_queue()

    def analyze(self):
        if self._closing or (self.analyzer and self.analyzer.isRunning()) or self.queue.active is not None:
            return
        url = self.url.text().strip()
        if not url:
            QMessageBox.information(self, "URL mancante", "Inserisci un URL da analizzare.")
            return
        self.candidates = []
        self.table.setRowCount(0)
        self.analyze_button.setEnabled(False)
        self.download_button.setEnabled(False)
        self.enqueue_button.setEnabled(False)
        self.status.setText("Analisi in corso…")
        self.extended_search.setEnabled(False)
        self.quality.setEnabled(False)
        self.analyzer = _AnalyzeWorker(url, self.extended_search.isChecked(), self.external_players.isChecked(),
                                       self.search_pages.value(), self.search_depth.value())
        self.analyzer.completed.connect(self.show_candidates)
        self.analyzer.failed.connect(self.show_error)
        self.analyzer.cancelled.connect(self.analysis_cancelled)
        self.analyzer.finished.connect(self._refresh_controls)
        self.analyzer.start()
        self._refresh_controls()

    def analysis_cancelled(self):
        self.status.setText("Analisi annullata.")

    def show_candidates(self, candidates, stats):
        if self._closing or (self.analyzer is not None and self.analyzer.cancel_event.is_set()):
            self.analysis_cancelled()
            return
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

    def choose_ffmpeg(self):
        path, _ = QFileDialog.getOpenFileName(self, "Scegli un FFmpeg locale affidabile",
                                              "", "FFmpeg (ffmpeg.exe ffmpeg);;Tutti i file (*)")
        if not path:
            return
        candidate = Path(path)
        if not candidate.is_absolute() or not candidate.is_file() or candidate.name.lower() not in {"ffmpeg.exe", "ffmpeg"}:
            QMessageBox.information(self, "FFmpeg", "Seleziona un eseguibile FFmpeg locale affidabile.")
            return
        self.ffmpeg_path.setText(str(candidate.resolve()))

    def download_selected(self):
        if self.queue.active is None:
            self.enqueue_selected()

    def enqueue_selected(self):
        if self._closing or (self.analyzer and self.analyzer.isRunning()):
            return
        row = self.table.currentRow()
        if row < 0 or row >= len(self.candidates):
            QMessageBox.information(self, "Selezione", "Seleziona prima un contenuto.")
            return
        item = self.candidates[row]
        suggested = suggested_filename(item)
        caption = "Salva video" if not suggested.endswith(".video") else "Salva video (estensione .video riconosciuta automaticamente se possibile)"
        height = self.quality.currentData() if item.kind == "HLS" else None
        ffmpeg = None
        if item.kind == "HLS" and self.separate_audio.isChecked():
            selected = Path(self.ffmpeg_path.text())
            if not selected.is_absolute() or not selected.is_file():
                QMessageBox.information(self, "FFmpeg", "Scegli prima un FFmpeg locale affidabile.")
                return
            ffmpeg = str(selected)
            caption = "Salva video (formato automatico .video; MKV se audio separato)"
        target, _ = QFileDialog.getSaveFileName(self, caption, suggested)
        if not target or self._closing:
            return
        try:
            self.queue.add(item.url, target, item.kind, height, ffmpeg=ffmpeg)
        except ValueError as exc:
            QMessageBox.information(self, "Coda download", str(exc))
            return
        self._render_queue()
        self._start_next_download()

    def _start_next_download(self):
        if self._closing or (self.downloader is not None and self.downloader.isRunning()):
            return
        job = self.queue.start_next()
        if job is None:
            self._refresh_controls()
            return
        self.progress.setRange(0, 0)
        self.download_details.setText("In attesa dei dati…")
        self.downloader = _DownloadWorker(job.url, job.target, job.kind, job.max_height, job.ffmpeg)
        self.downloader.progress.connect(self.update_download_progress)
        self.downloader.completed.connect(self.download_done)
        self.downloader.failed.connect(self.download_error)
        self.downloader.finished.connect(self.download_finished)
        self.status.setText("Download in corso…")
        self.downloader.start()
        self._render_queue()

    def cancel_download(self):
        if self.analyzer is not None and self.analyzer.isRunning():
            self.analyzer.cancel()
            self.status.setText("Annullamento analisi richiesto…")
            self._refresh_controls()
            return
        job = self.queue.active
        if job is not None and self.downloader and self.queue.request_cancel(job.id):
            self.downloader.cancel()
            self.status.setText("Annullamento richiesto…")
            self._render_queue()

    def update_download_progress(self, received: int, total: int | None):
        job = self.queue.active
        if job is not None:
            self.queue.update_progress(job.id, received, total)
            self._render_queue()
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
        job = self.queue.active
        worker = self.downloader
        if job is not None and worker is not None:
            state, result = worker.outcome
            self.queue.finish(job.id, state, result)
            if state == "cancelled":
                self.status.setText("Download annullato.")
        self._render_queue()
        if not self._closing:
            self._start_next_download()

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
        was_closing = self._closing
        self._closing = True
        for job in self.queue.jobs:
            if job.state == "pending":
                self.queue.request_cancel(job.id)
        self._render_queue()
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
        if was_closing:
            return
        if self.analyzer and self.analyzer.isRunning():
            self.analyzer.cancel()
        if self.downloader and self.downloader.isRunning():
            self.cancel_download()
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
    if sys.argv[1:] == ["--sandbox-check"]:
        from .sandbox_check import main as sandbox_main
        return sandbox_main()
    application = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow()
    window.show()
    if "--smoke-test" in sys.argv:
        if not window.isVisible():
            return 1
        QTimer.singleShot(100, application.quit)
    return application.exec()
