"""Non-blocking recording benchmark and storage comparison."""
from dataclasses import replace
from threading import Event

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QProgressBar, QPushButton, QVBoxLayout)

from .capture import Job
from .hardware import MAX_LOAD, RESERVE, run_check
from .settings import LABELS
from .space import size_text
from .video import ENCODERS


def time_text(hours):
    if hours < 1 / 60:
        return "<1 min"
    if hours < 1:
        return f"{int(hours * 60)} min"
    return f"{hours:.1f} h"


class HardwareDialog(QDialog):
    def __init__(self, parent, root, workers, count, preferences):
        super().__init__(parent)
        self.setWindowTitle("Hardware Check")
        self.setMinimumWidth(740)
        self.root, self.workers, self.count = root, tuple(workers), count
        self.options = {key: replace(preferences, codec=key) for key in LABELS}
        self.job = self.recommended = None
        self.cancel = Event()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)
        title = QLabel("Hardware Check")
        title.setObjectName("title")
        layout.addWidget(title)
        self.inputs = QLabel()
        self.inputs.setObjectName("badge")
        self.inputs.setWordWrap(True)
        layout.addWidget(self.inputs)
        self.input_summary = "   /   ".join(
            f"Angle {i+1} · {'Demo' if w.source in ('demo', 'demo-2') else 'Camera'}"
            for i, w in enumerate(workers)) if workers else (
            f"Disconnected · {count} demo {'input' if count == 1 else 'inputs'} at 1280 × 720 and 30 fps")
        self.inputs.setText(self.input_summary)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setText("The check writes and removes short samples in your recording folder. " +
                          ("Demo footage can greatly underestimate file sizes. Use real cameras for a venue estimate."
                           if not workers or any(w.source in ("demo", "demo-2") for w in workers) else
                           "Include typical movement in the shot. Static scenes can underestimate file sizes."))
        layout.addWidget(self.note)

        panel = QFrame()
        panel.setObjectName("panel")
        grid = QGridLayout(panel)
        grid.setContentsMargins(14, 14, 14, 14)
        grid.setSpacing(12)
        headers = ["Recording format", "Time used"]
        if count == 2:
            headers.extend(["Angle 1 / h", "Angle 2 / h"])
        headers.extend(["Total / h", "Time left"])
        self.rows = {}
        for row, key in enumerate([None, *self.options]):
            cells = []
            for col, header in enumerate(headers):
                cell = QLabel(header if not row else "—")
                cell.setStyleSheet("background: transparent;")
                if not row:
                    cell.setObjectName("muted")
                if col:
                    cell.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                grid.addWidget(cell, row, col)
                cells.append(cell)
            if row:
                cells[0].setText(self.options[key].label)
                self.rows[key] = cells
        grid.setColumnStretch(0, 1)
        layout.addWidget(panel)
        legend = QLabel("Time used shows how much of each frame interval the busiest angle needs to encode "
                        f"and write. The check allows up to {MAX_LOAD:.0%} and sets aside {RESERVE // 1024**2} MiB of disk space.")
        legend.setObjectName("muted")
        legend.setWordWrap(True)
        layout.addWidget(legend)
        self.status = QLabel("Ready to compare recording formats")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setObjectName("badge")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        self.detail.setText(f"Recording folder  ·  {root}")
        layout.addWidget(self.detail)
        self.progress = QProgressBar()
        self.progress.setRange(0, len(self.options) + 1)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        row = QHBoxLayout()
        self.run_button = QPushButton("Run check" if workers else "Run demo check")
        self.run_button.clicked.connect(self.start)
        row.addWidget(self.run_button)
        row.addStretch()
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        row.addWidget(self.close_button)
        self.apply_button = QPushButton("Use recommendation")
        self.apply_button.setStyleSheet("QPushButton:enabled { background: #166951; border-color: #328c70; font-weight: bold; }")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.accept)
        row.addWidget(self.apply_button)
        layout.addLayout(row)

    def start(self):
        if self.job is not None:
            return
        self.cancel.clear()
        self.recommended = None
        self.run_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.close_button.setText("Cancel")
        self.progress.setValue(0)
        self.inputs.setText(self.input_summary)
        self.detail.setText(f"Recording folder  ·  {self.root}")
        for key, cells in self.rows.items():
            cells[0].setText(self.options[key].label)
            for cell in cells:
                cell.setStyleSheet("background: transparent;")
            for cell in cells[1:]:
                cell.setText("—")
        self.stage = "Preparing samples…"
        self.status.setText(self.stage)
        profiles = [p.recording_format for p in self.options.values()]
        self.job = Job(lambda: run_check(self.root, self.workers, self.count, profiles,
                                         self.cancel, self.set_stage))
        self.timer.start(60)

    def set_stage(self, stage):
        self.stage = stage  # The worker does not access Qt widgets.

    def poll(self):
        stage = self.stage
        if not self.job.done.is_set():
            if self.cancel.is_set():
                self.status.setText("Removing temporary recordings…")
            elif stage in self.options:
                self.progress.setValue(list(self.options).index(stage) + 1)
                self.status.setText(f"Testing {self.options[stage].label}…")
            else:
                self.status.setText(stage)
            return
        self.timer.stop()
        job, self.job = self.job, None
        if self.cancel.is_set():
            super().reject()
            return
        self.run_button.setEnabled(True)
        self.close_button.setText("Close")
        if job.error is not None:
            self.status.setText("Check failed")
            self.detail.setText(job.error or "Could not complete the recording tests.")
            return
        self.progress.setValue(self.progress.maximum())
        self.show_results(job.result)

    def show_results(self, report):
        self.inputs.setText("   /   ".join(
            f"Angle {i+1} · {'Demo' if demo else 'Camera'} · {w} × {h} · {fps:.1f} fps"
            for i, ((w, h), fps, demo) in enumerate(report.inputs)))
        best = report.recommendation
        details = [f"{size_text(report.available)} usable  ·  {self.root}"]
        for trial in report.trials:
            cells = self.rows[trial.codec]
            if trial.encoder:
                cells[0].setText(f"{self.options[trial.codec].label}  ·  {ENCODERS[trial.encoder]}")
            if trial.error:
                cells[1].setText("Failed")
                details.append(f"{cells[0].text()} — {trial.error}")
                continue
            cells[1].setText(f"{trial.load:.0%}")
            if trial.load > MAX_LOAD:
                cells[1].setStyleSheet("background: transparent; color: #ffb078;")
            if self.count == 2:
                for cell, value in zip(cells[2:4], trial.hourly_bytes):
                    cell.setText(size_text(value))
            cells[-2].setText(size_text(trial.total))
            cells[-1].setText(time_text(report.available / trial.total))
            if trial is best:
                for cell in cells:
                    cell.setStyleSheet("background: transparent; color: #61e0b4; font-weight: bold;")
        if best:
            self.recommended = self.options[best.codec]
            self.status.setText(f"Recommended  ·  {self.recommended.label}  ·  about {size_text(best.total)} per hour")
            details.append("The check favors an hour of capacity, then full resolution, then the smallest files.")
            if best.total > report.available:
                details.append("Less than an hour fits. Free space or change the recording folder.")
            if not best.full_size:
                details.append("This choice reduces the recorded resolution.")
            self.apply_button.setEnabled(True)
        else:
            self.status.setText(f"No format passed with {1 - MAX_LOAD:.0%} headroom. Try a smaller WebP size or fewer inputs.")
        self.detail.setText("\n".join(details))

    def reject(self):
        if self.job is not None:
            self.cancel.set()
            self.close_button.setEnabled(False)
        else:
            super().reject()
