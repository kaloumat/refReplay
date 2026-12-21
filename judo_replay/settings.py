"""Per-user preferences for the next recording, independent of clip export."""
from dataclasses import dataclass, replace

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLabel, QSpinBox, QVBoxLayout)

from .capture import JPEG, WEBP
from .video import H264, LOSSLESS, VIDEO_FORMATS

LABELS = {
    JPEG.codec: "JPEG  ·  Original",
    H264.codec: "FLV  ·  H.264 high quality",
    LOSSLESS.codec: "FLV  ·  H.264 RGB lossless",
    WEBP.codec: "WebP  ·  Compact",
}


@dataclass(frozen=True)
class RecordingPreferences:
    codec: str = JPEG.codec
    webp_quality: int = WEBP.quality
    delay: int = 0

    @property
    def recording_format(self):
        if self.codec == WEBP.codec:
            return replace(WEBP, quality=self.webp_quality)
        return VIDEO_FORMATS.get(self.codec, JPEG)

    @property
    def label(self):
        if self.codec == WEBP.codec:
            return f"WebP · Q{self.webp_quality}"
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
        return cls(codec if isinstance(codec, str) and codec in LABELS else JPEG.codec,
                   number("recording/webpQuality", cls.webp_quality, 1, 100),
                   delay)

    def save(self, settings):
        settings.setValue("recording/codec", self.codec)
        settings.setValue("recording/webpQuality", self.webp_quality)
        settings.setValue("recording/replayDelay", self.delay)
        settings.sync()


class SettingsDialog(QDialog):
    def __init__(self, parent, preferences):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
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
        note = QLabel("Applies to both angles on the next recording.\nLive monitors and export settings stay unchanged.")
        note.setObjectName("muted")
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.codec.currentIndexChanged.connect(self.update_format)
        self.update_format()

    def update_format(self):
        codec = self.codec.currentData()
        self.form.setRowVisible(self.quality, codec == WEBP.codec)
        descriptions = {
            JPEG.codec: f"Full camera resolution at quality {JPEG.quality}. Higher disk usage.",
            H264.codec: (f"Full resolution with efficient, lossy compression (CRF {H264.crf}). "
                         "One FLV video per camera."),
            LOSSLESS.codec: ("Preserves every captured pixel. One FLV video per camera. "
                             "Noisy scenes may use more space than JPEG."),
            WEBP.codec: f"Up to {WEBP.max_edge} px on the long side. Uses less disk space and more CPU.",
        }
        self.description.setText(descriptions[codec])
        self.adjustSize()

    def preferences(self):
        return RecordingPreferences(self.codec.currentData(), self.quality.value(), self.delay.value())
