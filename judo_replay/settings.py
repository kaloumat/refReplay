"""Per-user preferences for the next recording, independent of clip export."""
from dataclasses import dataclass, replace

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLabel, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from .capture import JPEG, WEBP
from .shortcuts import DEFAULT_KEYS, ShortcutEditor
from .video import ENCODERS, H264, LOSSLESS, VIDEO_FORMATS

LABELS = {
    JPEG.codec: "JPEG  ·  Original",
    H264.codec: "FLV  ·  H.264 high quality",
    LOSSLESS.codec: "FLV  ·  H.264 RGB lossless",
    WEBP.codec: "WebP  ·  Adjustable resolution",
}
# Zero in QSettings and the dropdown means no resizing.
WEBP_LIMITS = (0, 1920, 1280, 960, WEBP.max_edge)


@dataclass(frozen=True)
class RecordingPreferences:
    codec: str = JPEG.codec
    webp_quality: int = WEBP.quality
    delay: int = 0
    webp_max_edge: int | None = WEBP.max_edge
    warning_minutes: int = 15
    encoder: str = "auto"

    @property
    def recording_format(self):
        if self.codec == WEBP.codec:
            return replace(WEBP, quality=self.webp_quality, max_edge=self.webp_max_edge)
        if self.codec == H264.codec:
            return replace(H264, encoder=self.encoder)
        return VIDEO_FORMATS.get(self.codec, JPEG)

    @property
    def label(self):
        if self.codec == WEBP.codec:
            size = f"≤{self.webp_max_edge} px" if self.webp_max_edge else "Original"
            return f"WebP · {size} · Q{self.webp_quality}"
        return LABELS[self.codec]

    @classmethod
    def load(cls, settings):
        def number(key, default, low, high):
            try:
                value = int(settings.value(key, default))
            except (TypeError, ValueError, OverflowError):
                return default
            return value if low <= value <= high else default

        # Earlier versions saved 2 s even if the user never touched the control.
        # Keep other legacy delays, and distinguish an explicit 2 s going forward.
        legacy = number("recording/webpDelay", 0, 0, 30)
        webp_delay = number("recording/manualWebpDelay", 0 if legacy == 2 else legacy, 0, 30)
        codec = settings.value("recording/codec")
        # A dormant WebP preference shouldn't delay an existing JPEG or FLV setup.
        delay = number("recording/replayDelay", webp_delay if codec == WEBP.codec else 0, 0, 30)
        limit = number("recording/webpMaxEdge", WEBP.max_edge, 0, max(WEBP_LIMITS))
        if limit not in WEBP_LIMITS:
            limit = WEBP.max_edge
        encoder = settings.value("recording/encoder", cls.encoder)
        if not isinstance(encoder, str) or encoder not in ENCODERS:
            encoder = cls.encoder
        return cls(codec if isinstance(codec, str) and codec in LABELS else JPEG.codec,
                   number("recording/webpQuality", cls.webp_quality, 1, 100),
                   delay, limit or None, number("recording/warningMinutes", cls.warning_minutes, 0, 180),
                   encoder)

    def save(self, settings):
        settings.setValue("recording/codec", self.codec)
        settings.setValue("recording/webpQuality", self.webp_quality)
        settings.setValue("recording/webpMaxEdge", self.webp_max_edge or 0)
        settings.setValue("recording/replayDelay", self.delay)
        settings.setValue("recording/warningMinutes", self.warning_minutes)
        settings.setValue("recording/encoder", self.encoder)
        settings.sync()


class SettingsDialog(QDialog):
    def __init__(self, parent, preferences, keys=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        recording = QWidget()
        self.tabs.addTab(recording, "Recording")
        self.shortcuts = ShortcutEditor(keys or DEFAULT_KEYS)
        self.tabs.addTab(self.shortcuts, "Keyboard shortcuts")
        layout = QVBoxLayout(recording)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)
        layout.addWidget(QLabel("RECORDING FORMAT"))
        self.codec = QComboBox()
        for codec, label in LABELS.items():
            self.codec.addItem(label, codec)
        self.codec.setCurrentIndex(self.codec.findData(preferences.codec))
        layout.addWidget(self.codec)
        self.description = QLabel()
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        self.form = QFormLayout()
        layout.addLayout(self.form)
        self.encoder = QComboBox()
        for key, name in ENCODERS.items():
            self.encoder.addItem(name, key)
        self.encoder.setCurrentIndex(self.encoder.findData(preferences.encoder))
        self.form.addRow("H.264 encoder", self.encoder)
        self.resolution = QComboBox()
        for limit in WEBP_LIMITS:
            self.resolution.addItem(f"Up to {limit} px" if limit else "Original", limit)
        self.resolution.setCurrentIndex(self.resolution.findData(preferences.webp_max_edge or 0))
        self.form.addRow("WebP resolution  ·  long side", self.resolution)
        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        self.quality.setValue(preferences.webp_quality)
        self.form.addRow("WebP quality  ·  lower saves space", self.quality)
        self.delay = QSpinBox()
        self.delay.setRange(0, 30)
        self.delay.setValue(preferences.delay)
        self.delay.setSuffix(" s")
        self.delay.setSpecialValueText("Off")
        self.form.addRow("Optional replay delay", self.delay)
        self.warning = QSpinBox()
        self.warning.setRange(0, 180)
        self.warning.setValue(preferences.warning_minutes)
        self.warning.setSuffix(" min")
        self.warning.setSpecialValueText("Off")
        self.form.addRow("Warn when time left falls below", self.warning)
        note = QLabel("Applies to both angles on the next recording.\nLive monitors and export settings stay unchanged.")
        note.setObjectName("muted")
        layout.addWidget(note)
        layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        for field in self.shortcuts.fields.values():
            field.keySequenceChanged.connect(self.shortcuts.validate)
        self.codec.currentIndexChanged.connect(self.update_format)
        self.update_format()

    def accept(self):
        if not self.shortcuts.validate():
            self.tabs.setCurrentWidget(self.shortcuts)
            return
        super().accept()

    def update_format(self):
        codec = self.codec.currentData()
        self.form.setRowVisible(self.encoder, codec == H264.codec)
        self.form.setRowVisible(self.resolution, codec == WEBP.codec)
        self.form.setRowVisible(self.quality, codec == WEBP.codec)
        descriptions = {
            JPEG.codec: f"Full camera resolution at quality {JPEG.quality}. Higher disk usage.",
            H264.codec: ("Full resolution, lossy compression. One FLV video per camera. "
                         "If the GPU cannot provide immediate replay for all inputs, "
                         "recording falls back to CPU (x264, CRF 17)."),
            LOSSLESS.codec: ("Preserves every captured pixel. One FLV video per camera. "
                             "Noisy scenes may use more space than JPEG."),
            WEBP.codec: ("Original keeps the camera resolution, just like JPEG. "
                         "Larger frames use more CPU and disk space."),
        }
        self.description.setText(descriptions[codec])
        self.adjustSize()

    def preferences(self):
        return RecordingPreferences(self.codec.currentData(), self.quality.value(),
                                    self.delay.value(), self.resolution.currentData() or None,
                                    self.warning.value(), self.encoder.currentData())
