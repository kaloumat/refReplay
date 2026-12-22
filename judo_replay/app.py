import argparse
from dataclasses import asdict, dataclass
from pathlib import Path
import sys
import time
import cv2
from PySide6.QtCore import QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QFileDialog,
    QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QProgressBar, QPushButton, QSizePolicy, QSlider, QSpinBox, QSplitter,
    QVBoxLayout, QWidget)
from .capture import CaptureSettings, CaptureWorker, Job, discover_cameras
from .clips import ClipBook, centered_clip, range_clip
from .export import ExportJob, TrackSnapshot
from .hardware_dialog import HardwareDialog
from .playback import Transport
from .settings import RecordingPreferences, SettingsDialog
from .space import estimate, remaining_text, size_text
from .storage import create_session_tracks, open_session_tracks

RETRY_SECONDS = 2.


@dataclass
class Reconnect:
    angle: int
    expected_shape: tuple | None
    retry_at: float | None


STYLE = """
QMainWindow, QWidget { background: #101820; color: #e4edf5; font-family: 'Segoe UI', 'DejaVu Sans'; font-size: 12px; }
QLabel#title { font-size: 25px; font-weight: 700; }
QLabel#muted { color: #8fa4b6; }
QLabel#badge { color: #61e0b4; font-weight: 700; }
QLabel#video { background: #080d12; border: 1px solid #293b49; border-radius: 6px; }
QFrame#panel { background: #17232e; border: 1px solid #293b49; border-radius: 8px; }
QPushButton, QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox { background: #243645; border: 1px solid #3b5265; border-radius: 5px; padding: 7px 9px; }
QPushButton:hover { background: #314b60; }
QPushButton:checked { background: #166951; border-color: #48cda5; color: white; }
QWidget#fullscreenPicture QPushButton { padding: 7px 6px; }
QPushButton:disabled { color: #60717e; background: #19242e; border-color: #293b49; }
QPushButton#record { background: #b73f4d; border-color: #dc6876; font-weight: 700; }
QPushButton#live { background: #166951; border-color: #328c70; font-weight: 700; }
QSlider::groove:horizontal { background: #304453; height: 7px; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #48cda5; }
QSlider::handle:horizontal { background: #e7fff7; width: 15px; margin: -5px 0; border-radius: 7px; }
QProgressBar { border: 1px solid #304453; text-align: center; }
QProgressBar::chunk { background: #166951; }
QStatusBar { color: #91a8ba; }
QToolTip { background: #243645; color: white; border: 1px solid #60717e; }
"""


def clock(seconds):
    ms = max(0, round(seconds*1000))
    minutes, rest = divmod(ms, 60000)
    sec, milli = divmod(rest,1000)
    return f"{minutes//60:02d}:{minutes%60:02d}:{sec:02d}.{milli:03d}"


def load_bundle(directory):
    stores = open_session_tracks(directory)
    try:
        book = ClipBook.load(directory)
        book.finalize(stores)
        return stores, book
    except Exception:
        for store in stores:
            store.close()
        raise


class VideoView(QLabel):
    doubleClicked = Signal()
    rightClicked = Signal()

    def __init__(self, text):
        super().__init__(text)
        self.setObjectName("video")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(240,100)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._original = None
        self.zoom = 1
        self._center = (.5, .5)
        self._drag = None

    def set_frame(self, frame):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = QImage(rgb.data,rgb.shape[1],rgb.shape[0],rgb.strides[0],QImage.Format.Format_RGB888).copy()
        self._original = QPixmap.fromImage(image)
        self._scale()

    def clear_frame(self, text):
        self._original = None
        self.clear()
        self.setText(text)

    def _scale(self):
        image = self._original
        if image is None:
            return
        if self.zoom > 1:
            # Crop before scaling so even 4× zoom needs only a screen-sized pixmap.
            # Normalized coordinates keep the focus point across frame size changes.
            def crop(length, center):
                visible = max(1, round(length / self.zoom))
                start = round(center * length - visible / 2)
                return max(0, min(start, length - visible)), visible

            x, width = crop(image.width(), self._center[0])
            y, height = crop(image.height(), self._center[1])
            image = image.copy(x, y, width, height)
        self.setPixmap(image.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation))

    def set_zoom(self, zoom):
        self.zoom = zoom
        self._drag = None
        if zoom == 1:
            self._center = (.5, .5)
            self.unsetCursor()
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._scale()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.rightClicked.emit()
            event.accept()
        elif self.zoom > 1 and event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is None or self._original is None:
            return super().mouseMoveEvent(event)
        delta = event.position() - self._drag
        self._drag = event.position()
        margin = .5 / self.zoom

        def pan(center, distance, length):
            target = center - distance / (max(1, length) * self.zoom)
            return max(margin, min(target, 1 - margin))

        x, y = self._center
        size = self.pixmap().size()
        self._center = pan(x, delta.x(), size.width()), pan(y, delta.y(), size.height())
        self._scale()
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._drag is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._scale()

    def mouseDoubleClickEvent(self,event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.doubleClicked.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, recording_root, settings=None):
        super().__init__()
        QApplication.setWindowIcon(QIcon(str(Path(__file__).with_name("tatami-replay.ico"))))
        self.setWindowTitle("Tatami Replay · Judo referee workstation")
        self.resize(1440,960)
        self.setMinimumSize(1100,860)
        self.root = Path(recording_root)
        self.settings = settings if settings is not None else QSettings("Tatami Replay", "Tatami Replay")
        self.preferences = RecordingPreferences.load(self.settings)
        self.workers, self.stores = [], []
        self.store = self.book = self.session_path = None
        self.transport = Transport()
        self.recording = False
        self._reconnect = None
        self._storage_warning = False
        self._next_storage_update = 0.
        self.scan_job = self.load_job = self.export_job = None
        self.hardware_dialog = None
        self._load_path = None
        self._last_revision = [-1,-1]
        self._last_review = -1
        self._shutdown = self._stopping = False
        self._shortcuts = []
        self._clip_signature = None
        self._selected_clip_id = None
        self._fullscreen_page = None
        self.mark_in = self.mark_out = None
        self._build()
        self._keys()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(20)
        self.scan()

    @property
    def worker(self):
        return self.workers[0] if self.workers else None

    def button(self,text,fn,name=None):
        b = QPushButton(text)
        b.clicked.connect(fn)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if name:
            b.setObjectName(name)
        return b

    def _build(self):
        center = QWidget()
        self.setCentralWidget(center)
        layout = QVBoxLayout(center)
        layout.setContentsMargins(20,16,20,12)
        layout.setSpacing(10)
        row = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(QSize(32, 32), self.devicePixelRatioF()))
        row.addWidget(logo)
        title = QLabel("TATAMI / REPLAY")
        title.setObjectName("title")
        row.addWidget(title)
        row.addStretch()
        self.format_label = QLabel()
        self.format_label.setObjectName("muted")
        row.addWidget(self.format_label)
        self.settings_button = self.button("Settings", self.open_settings)
        row.addWidget(self.settings_button)
        self.hardware_button = self.button("Hardware Check", self.check_hardware)
        self.hardware_button.setToolTip("Benchmark the recording formats and estimate storage per hour")
        row.addWidget(self.hardware_button)
        row.addSpacing(12)
        self.show_format()
        self.record_badge = QLabel("● NOT RECORDING")
        self.record_badge.setMinimumWidth(145)
        self.record_badge.setObjectName("badge")
        row.addWidget(self.record_badge)
        layout.addLayout(row)
        subtitle = QLabel("JUDO REFEREE WORKSTATION   /   Two angles. Every frame. Clips ready to share.")
        subtitle.setObjectName("muted")
        layout.addWidget(subtitle)
        self.sources, self.sources2 = QComboBox(), QComboBox()
        self.populate_sources([])
        row = QHBoxLayout()
        row.addWidget(QLabel("INPUT 1"))
        row.addWidget(self.sources,1)
        self.scan_button = self.button("Scan cameras",self.scan)
        self.index_button = self.button("Add index…",self.add_index)
        self.connect_button = self.button("Connect cameras",self.connect_camera)
        self.record_button = self.button("● Start recording",self.toggle_recording,"record")
        for b in (self.scan_button,self.index_button,self.connect_button,self.record_button):
            row.addWidget(b)
        layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("INPUT 2"))
        row.addWidget(self.sources2,1)
        self.open_button = self.button("Open saved session…",self.open_saved)
        self.folder_button = self.button("Recording location…",self.choose_root)
        row.addWidget(self.open_button)
        row.addWidget(self.folder_button)
        layout.addLayout(row)

        split = QSplitter(Qt.Orientation.Horizontal)
        panel = QFrame()
        panel.setObjectName("panel")
        p = QVBoxLayout(panel)
        row = QHBoxLayout()
        self.mode = QLabel("REVIEW / READY")
        self.mode.setObjectName("badge")
        row.addWidget(self.mode)
        row.addStretch()
        self.angles = QComboBox()
        self.angles.currentIndexChanged.connect(self.switch_angle)
        self.angles.setToolTip("Switch angle at the same replay time (keys 1 / 2)")
        row.addWidget(self.angles)
        self.fullscreen_button = self.button("Fullscreen [F11]",self.toggle_picture_fullscreen)
        self.fullscreen_button.setToolTip("Fullscreen replay picture · double-click or F11 to toggle · Esc to exit")
        row.addWidget(self.fullscreen_button)
        self.frame_label = QLabel("Frame —")
        row.addWidget(self.frame_label)
        p.addLayout(row)
        self.review_view = VideoView("Connect a camera and start recording\nor open a saved session")
        self.review_view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.review_view.doubleClicked.connect(self.toggle_picture_fullscreen)
        self.review_view.rightClicked.connect(self.toggle_controls)
        self.review_view.setToolTip("Double-click or press F11 for fullscreen replay. Esc returns to the controls.")
        p.addWidget(self.review_view,1)
        self.review_layout = p
        split.addWidget(panel)
        side = QWidget()
        p = QVBoxLayout(side)
        p.setContentsMargins(10,0,0,0)
        p.setSpacing(5)
        self.live_views, self.camera_infos = [], []
        for angle in (1,2):
            p.addWidget(QLabel(f"ANGLE {angle} / LIVE MONITOR"))
            view = VideoView("Camera disconnected")
            p.addWidget(view,1)
            info = QLabel("No input connected")
            info.setObjectName("muted")
            p.addWidget(info)
            self.live_views.append(view)
            self.camera_infos.append(info)
        help_text = QLabel("1 / 2  Angle · ← / →  Frame\nSpace  Play/pause · L  Live\nI / O  Mark In/Out · C  Centered clip\nF11  Fullscreen · Z  Zoom · Esc  Return")
        help_text.setObjectName("muted")
        p.addWidget(help_text)
        self.path_label = QLabel("Folder: "+self.root.name)
        self.path_label.setToolTip(str(self.root))
        self.path_label.setFixedHeight(18)
        p.addWidget(self.path_label)
        split.addWidget(side)
        split.setSizes([1040,340])
        layout.addWidget(split,1)
        # Move this entire panel with the picture so both modes share one
        # timeline, playback speed, set of signals and enabled states.
        self.replay_controls = QWidget()
        layout.addWidget(self.replay_controls)
        controls = QVBoxLayout(self.replay_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(8)
        self.timeline = QSlider(Qt.Orientation.Horizontal)
        self.timeline.setRange(0,0)
        self.timeline.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.timeline.sliderPressed.connect(self.pause)
        self.timeline.valueChanged.connect(self.seek)
        controls.addWidget(self.timeline)
        row = QHBoxLayout()
        self.time_label = QLabel("00:00:00.000 / 00:00:00.000")
        self.delay_label = QLabel("No recording loaded")
        row.addWidget(self.time_label)
        row.addStretch()
        row.addWidget(self.delay_label)
        self.fullscreen_actions = self.build_fullscreen_actions()
        row.addWidget(self.fullscreen_actions)
        controls.addLayout(row)
        self.sync_label = QLabel("Angle timing will appear here")
        self.sync_label.setObjectName("muted")
        row = QHBoxLayout()
        row.addWidget(self.sync_label, 1)
        self.space_label = QLabel()
        self.space_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.space_label.setToolTip("Estimated from up to 30 seconds of recording. Reserves 200 MiB.")
        self.space_label.hide()
        row.addWidget(self.space_label)
        controls.addLayout(row)
        row = QHBoxLayout()
        self.review_buttons = []
        for text,fn in [("|◀ First",lambda:self.seek(0)),("−5 s",lambda:self.jump(-5)),
                        ("◀ Frame",lambda:self.step(-1)),("▶ Play",self.toggle_play),
                        ("Frame ▶",lambda:self.step(1)),("+5 s",lambda:self.jump(5))]:
            b = self.button(text,fn)
            self.review_buttons.append(b)
            row.addWidget(b)
        self.play_button = self.review_buttons[3]
        row.addStretch()
        row.addWidget(QLabel("SPEED"))
        self.speed = QComboBox()
        for speed in (-2,-1,-.5,.25,.5,1,2):
            self.speed.addItem(f"{speed:g}×",speed)
        self.speed.setCurrentIndex(5)
        self.speed.currentIndexChanged.connect(self.change_speed)
        row.addWidget(self.speed)
        self.delay_button = self.button("Delay", self.go_delayed)
        self.delay_button.setToolTip("Follow the recording with the configured delay [D]")
        row.addWidget(self.delay_button)
        self.live_button = self.button("● LIVE",self.go_live,"live")
        row.addWidget(self.live_button)
        controls.addLayout(row)

        clips_panel = QFrame()
        clips_panel.setObjectName("panel")
        cp = QVBoxLayout(clips_panel)
        cp.setSpacing(7)
        row = QHBoxLayout()
        self.in_button = self.button("Set In [I]",self.set_in)
        self.out_button = self.button("Set Out [O]",self.set_out)
        row.addWidget(self.in_button)
        row.addWidget(self.out_button)
        self.mark_label = QLabel("In —   Out —")
        self.mark_label.setMinimumWidth(250)
        row.addWidget(self.mark_label)
        row.addStretch()
        self.clip_name = QLineEdit()
        self.clip_name.setPlaceholderText("Clip name (optional)")
        self.clip_name.setMaximumWidth(190)
        self.clip_name.setMaxLength(100)
        row.addWidget(self.clip_name)
        self.create_button = self.button("Create marked clip",self.create_marked)
        row.addWidget(self.create_button)
        row.addWidget(QLabel("Length"))
        self.short_duration = QDoubleSpinBox()
        self.short_duration.setRange(.2,600)
        self.short_duration.setDecimals(1)
        self.short_duration.setValue(10)
        self.short_duration.setSuffix(" s")
        self.short_duration.setToolTip("Total centered clip length: half before and half after the replay point")
        row.addWidget(self.short_duration)
        self.center_button = self.button("Centered clip [C]",self.create_centered)
        row.addWidget(self.center_button)
        cp.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("CLIPS"))
        self.clip_list = QComboBox()
        self.clip_list.setMinimumWidth(200)
        self.clip_list.currentIndexChanged.connect(self.clip_selected)
        row.addWidget(self.clip_list,1)
        self.preview_button = self.button("Review",self.review_clip)
        self.delete_button = self.button("Delete",self.delete_clip)
        row.addWidget(self.preview_button)
        row.addWidget(self.delete_button)
        self.export_angles = QComboBox()
        self.export_angles.setMinimumWidth(145)
        row.addWidget(self.export_angles)
        self.export_format = QComboBox()
        self.export_format.setMinimumWidth(110)
        self.export_format.addItem("MP4", "mp4")
        self.export_format.addItem("AVI / MJPEG", "avi")
        row.addWidget(self.export_format)
        self.export_fps = QSpinBox()
        self.export_fps.setRange(1,120)
        self.export_fps.setValue(30)
        self.export_fps.setSuffix(" fps")
        row.addWidget(self.export_fps)
        self.export_button = self.button("Export clip…",self.export_selected,"live")
        row.addWidget(self.export_button)
        cp.addLayout(row)
        self.clip_info = QLabel("Clips are saved with the session. Centered clips wait for future footage while recording.")
        self.clip_info.setObjectName("muted")
        cp.addWidget(self.clip_info)
        row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0,100)
        self.progress.setValue(0)
        self.progress.setMaximumHeight(16)
        row.addWidget(self.progress,1)
        self.cancel_button = self.button("Cancel export",self.cancel_export)
        row.addWidget(self.cancel_button)
        cp.addLayout(row)
        layout.addWidget(clips_panel)
        self.statusBar().showMessage("Choose one or two camera inputs, or try the demo angles.")
        self.update_enabled()

    def build_fullscreen_actions(self):
        actions = QWidget()
        row = QHBoxLayout(actions)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.angle_buttons = []
        for i in range(2):
            angle = self.button(f"Angle {i+1}", lambda checked=False, i=i: self.select_angle(i))
            angle.setCheckable(True)
            angle.setAutoExclusive(True)
            self.angle_buttons.append(angle)
            row.addWidget(angle)
        self.zoom_button = self.button("Zoom 1× [Z]", self.cycle_zoom)
        self.hide_controls_button = self.button("Hide [H]", self.toggle_controls)
        self.hide_controls_button.setToolTip("Show or hide controls with H or a right-click on the picture")
        self.exit_button = self.button("Exit [Esc]", self.exit_picture_fullscreen)
        for button in (self.zoom_button, self.hide_controls_button, self.exit_button):
            row.addWidget(button)
        actions.hide()
        return actions

    def show_format(self):
        label = self.preferences.label
        if self.preferences.delay:
            label += f" · {self.preferences.delay} s delay"
        self.format_label.setText(label)
        self.format_label.setToolTip("Recording format for the next session")

    def open_settings(self):
        if self.recording:
            return
        dialog = SettingsDialog(self, self.preferences)
        if dialog.exec():
            self.apply_preferences(dialog.preferences())
        dialog.deleteLater()

    def apply_preferences(self, preferences):
        self.preferences = preferences
        self.preferences.save(self.settings)
        self.show_format()
        if self.settings.status() != QSettings.Status.NoError:
            self.report("Settings applied for this run but could not be saved.")

    def check_hardware(self):
        if not self.hardware_button.isEnabled() or self.hardware_dialog is not None:
            return
        count = len(self.workers) or (1 if self.sources2.currentData() is None else 2)
        dialog = HardwareDialog(self, self.root, self.workers, count, self.preferences)
        self.hardware_dialog = dialog
        self.update_enabled()

        def finished(accepted):
            self.hardware_dialog = None
            if accepted and dialog.recommended is not None and not self._shutdown:
                self.apply_preferences(dialog.recommended)
            dialog.deleteLater()
            self.update_enabled()

        dialog.finished.connect(finished)
        dialog.open()

    def _keys(self):
        for key,fn in [("Space",self.toggle_play),("Left",lambda:self.step(-1)),
                       ("Right",lambda:self.step(1)),("Shift+Left",lambda:self.jump(-5)),
                       ("Shift+Right",lambda:self.jump(5)),("Home",lambda:self.seek(0)),
                       ("End",self.go_end),("L",self.go_live),("D",self.go_delayed),("1",lambda:self.select_angle(0)),
                       ("2",lambda:self.select_angle(1)),("I",self.set_in),("O",self.set_out),
                       ("C",self.create_centered)]:
            shortcut = QShortcut(QKeySequence(key),self)
            # Do not intercept typing names or changing numeric fields.
            def invoke(fn=fn):
                if not isinstance(QApplication.focusWidget(), (QLineEdit,QSpinBox,QDoubleSpinBox)):
                    fn()
            shortcut.activated.connect(invoke)
            self._shortcuts.append(shortcut)
        QApplication.instance().focusChanged.connect(self.focus_changed)
        # These remain active while editing a name or number. In fullscreen,
        # the same main window owns all replay shortcuts and the video widget.
        self.fullscreen_shortcut = QShortcut(QKeySequence("F11"),self)
        self.fullscreen_shortcut.setAutoRepeat(False)
        self.fullscreen_shortcut.activated.connect(self.toggle_picture_fullscreen)
        self.exit_fullscreen_shortcut = QShortcut(QKeySequence("Escape"),self)
        self.exit_fullscreen_shortcut.setAutoRepeat(False)
        self.exit_fullscreen_shortcut.activated.connect(self.exit_picture_fullscreen)

    def toggle_picture_fullscreen(self):
        if self._fullscreen_page is not None:
            self.exit_picture_fullscreen()
            return
        if self._shutdown:
            return
        self._window_geometry = self.saveGeometry()
        self._window_state = self.windowState()
        self._window_minimum = self.minimumSize()
        self._status_was_visible = self.statusBar().isVisible()
        self._review_style = self.review_view.styleSheet()
        self._review_index = self.review_layout.indexOf(self.review_view)
        self._normal_page = self.takeCentralWidget()
        self._normal_page.hide()
        self._controls_index = self._normal_page.layout().indexOf(self.replay_controls)
        page = QWidget()
        page.setObjectName("fullscreenPicture")
        page.setStyleSheet("QWidget#fullscreenPicture { background: black; }")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(0)
        self.review_view.setStyleSheet("QLabel#video { background: black; border: none; border-radius: 0px; }")
        layout.addWidget(self.review_view, 1)
        layout.addWidget(self.replay_controls)
        self.replay_controls.setContentsMargins(12, 4, 12, 10)
        self.sync_label.hide()
        self.fullscreen_actions.show()
        self._fullscreen_page = page
        self.update_enabled()
        self._review_tooltip = self.review_view.toolTip()
        self.review_view.setToolTip("")
        for key, action in [("Z", self.cycle_zoom), ("H", self.toggle_controls)]:
            shortcut = QShortcut(QKeySequence(key), page)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(action)
        self.picture_hint = QLabel(page)
        self.picture_hint.setStyleSheet("background: #17232e; color: #e4edf5; border-radius: 6px; padding: 8px 12px;")
        self.picture_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.picture_hint.move(18, 18)
        self.picture_hint.hide()
        self.hint_timer = QTimer(page)
        self.hint_timer.setSingleShot(True)
        self.hint_timer.timeout.connect(self.picture_hint.hide)
        self.setCentralWidget(page)
        self.statusBar().hide()
        # The controls' normal minimum size must not crop the fullscreen image
        # on laptops whose screens are smaller than the normal window.
        self.setMinimumSize(0,0)
        self.showFullScreen()
        self.review_view.setFocus()

    def show_picture_hint(self, text):
        self.picture_hint.setText(text)
        self.picture_hint.adjustSize()
        self.picture_hint.show()
        self.picture_hint.raise_()
        self.hint_timer.start(1600)

    def toggle_controls(self):
        if self._fullscreen_page is None:
            return
        if self.replay_controls.isVisible():
            self.replay_controls.hide()
            self.show_picture_hint("Controls hidden  ·  Press H or right-click to show")
        else:
            self.picture_hint.hide()
            self.replay_controls.show()
        self.review_view.setFocus()

    def cycle_zoom(self):
        if self._fullscreen_page is None or self.review_view._original is None:
            return
        zoom = self.review_view.zoom
        self.review_view.set_zoom(1 if zoom == 4 else zoom * 2)
        zoom = self.review_view.zoom
        self.zoom_button.setText(f"Zoom {zoom}× [Z]")
        self.show_picture_hint(f"{zoom}×  ·  Drag to pan" if zoom > 1 else "1×  ·  Full picture")

    def exit_picture_fullscreen(self):
        if self._fullscreen_page is None:
            return
        page = self.takeCentralWidget()
        page.layout().removeWidget(self.review_view)
        self.review_view.set_zoom(1)
        self.zoom_button.setText("Zoom 1× [Z]")
        self.fullscreen_actions.hide()
        self.sync_label.show()
        self.replay_controls.setContentsMargins(0, 0, 0, 0)
        self._normal_page.layout().insertWidget(self._controls_index, self.replay_controls)
        self.replay_controls.show()
        self.review_view.setToolTip(self._review_tooltip)
        self.review_view.setStyleSheet(self._review_style)
        self.review_layout.insertWidget(self._review_index,self.review_view,1)
        self.setCentralWidget(self._normal_page)
        self._normal_page.show()
        self.review_view.show()
        self._fullscreen_page = None
        page.deleteLater()
        self.setMinimumSize(self._window_minimum)
        self.setWindowState(self._window_state)
        self.restoreGeometry(self._window_geometry)
        self.statusBar().setVisible(self._status_was_visible)
        self.show()
        self.review_view.setFocus()

    def focus_changed(self, old, new):
        typing = isinstance(new, (QLineEdit,QSpinBox,QDoubleSpinBox))
        for shortcut in self._shortcuts:
            shortcut.setEnabled(not typing)

    def populate_sources(self,found):
        for combo in (self.sources,self.sources2):
            combo.clear()
            if combo is self.sources2:
                combo.addItem("Disabled · single-camera recording",None)
            combo.addItem("Demo angle 1 · synthetic footage","demo")
            combo.addItem("Demo angle 2 · synthetic footage","demo-2")
            for index,label in found:
                combo.addItem(label,index)
        if found:
            self.sources.setCurrentIndex(2)

    def cameras_ready(self):
        return bool(self.workers) and self._reconnect is None and not self._stopping and all(
            w is not None and w.ready.is_set() and not w.finished.is_set() for w in self.workers)

    def update_enabled(self):
        busy = self.load_job is not None or self._shutdown or self.hardware_dialog is not None
        exporting = self.export_job is not None
        connected, scanning = bool(self.workers), self.scan_job is not None
        ready = self.cameras_ready()
        for widget in (self.sources,self.sources2,self.scan_button,self.index_button):
            widget.setEnabled(not connected and not busy and not scanning)
        self.connect_button.setEnabled(not busy and not scanning and not self._stopping)
        self.connect_button.setText("Disconnect cameras" if connected else "Connect cameras")
        self.record_button.setEnabled(self.recording or (ready and not busy and not exporting))
        self.record_button.setText("■ Stop recording" if self.recording else "● Start recording")
        self.open_button.setEnabled(not self.recording and not busy and not exporting)
        self.folder_button.setEnabled(not self.recording and not busy)
        self.settings_button.setEnabled(not self.recording and not busy)
        self.hardware_button.setEnabled(not (self.recording or busy or exporting or scanning or self._stopping)
                                        and (not connected or ready))
        has_frames = self.store is not None and len(self.store)>0 and not busy
        any_frames = not busy and any(len(s) for s in self.stores)
        for b in self.review_buttons:
            b.setEnabled(has_frames)
        self.play_button.setEnabled(any_frames)
        self.timeline.setEnabled(has_frames)
        self.speed.setEnabled(any_frames)
        self.live_button.setEnabled(any_frames)
        self.delay_button.setVisible(self.recording and self.preferences.delay > 0)
        self.delay_button.setEnabled(any_frames)
        self.angles.setEnabled(len(self.stores)>1 and not busy)
        self.fullscreen_button.setEnabled(not busy)
        if self._fullscreen_page is not None:
            self.zoom_button.setEnabled(self.review_view._original is not None)
            for i, button in enumerate(self.angle_buttons):
                button.setEnabled(i < len(self.stores) and not busy)
                button.setChecked(i == self.angles.currentIndex())
        for b in (self.in_button,self.out_button,self.center_button):
            b.setEnabled(has_frames and self.book is not None)
        self.create_button.setEnabled(has_frames and self.mark_in is not None and self.mark_out is not None and self.mark_out>self.mark_in)
        clip = self.selected_clip()
        for b in (self.preview_button,self.delete_button):
            b.setEnabled(clip is not None and not busy and not exporting)
        self.export_button.setEnabled(clip is not None and clip.status(self.stores,self.recording)=="Ready" and not busy and not exporting)
        self.cancel_button.setEnabled(exporting and not self.export_job.cancel.is_set() if exporting else False)
        for w in (self.export_angles,self.export_format,self.export_fps):
            w.setEnabled(not exporting and bool(self.stores) and not busy)
        self.mark_label.setText(f"In {clock(self.mark_in) if self.mark_in is not None else '—'}   Out {clock(self.mark_out) if self.mark_out is not None else '—'}")

    def scan(self):
        if self.workers or self.scan_job is not None:
            return
        self.scan_job = Job(discover_cameras)
        self.statusBar().showMessage("Scanning camera indices 0–9…")
        self.update_enabled()

    def add_index(self):
        index,ok = QInputDialog.getInt(self,"Camera index","OpenCV camera index:",0,0,255)
        if ok:
            for combo in (self.sources,self.sources2):
                if combo.findData(index)<0:
                    combo.addItem(f"Camera {index} · manual index",index)
            self.statusBar().showMessage(f"Camera {index} added to both input menus.")

    def connect_camera(self):
        if self.workers:
            if self.recording:
                self.stop_recording()
            self._stop_cameras()
        else:
            sources = [self.sources.currentData()]
            if self.sources2.currentData() is not None:
                sources.append(self.sources2.currentData())
            if len(set(sources)) != len(sources):
                self.report("Choose two different cameras, or disable Input 2.")
                return
            self._last_revision = [-1,-1]
            self.workers = [CaptureWorker(source) for source in sources]
            for i,w in enumerate(self.workers):
                self.live_views[i].clear_frame("Opening camera…")
                self.camera_infos[i].setStyleSheet("")
                self.camera_infos[i].setText("Connecting…")
                w.start()
            if len(sources)==1:
                self.live_views[1].clear_frame("Second camera disabled")
                self.camera_infos[1].setText("No second input selected")
        self.update_enabled()

    def _stop_cameras(self):
        self._stopping = bool(self.workers)
        self._reconnect = None
        for w in self.workers:
            if w is not None:
                w.stop_event.set()

    def _begin_reconnect(self, i, worker):
        worker.stop_recording()
        _, frame = worker.snapshot()
        shape = frame.shape if frame is not None and self.stores[i].avc_config is not None else None
        self._reconnect = Reconnect(i, shape, time.monotonic() + RETRY_SECONDS)
        self.live_views[i].clear_frame(f"Angle {i+1} offline")
        self.camera_infos[i].setStyleSheet("color: #ffb078;")
        self.camera_infos[i].setText("Reconnecting…")
        message = f"Angle {i+1} offline. Recording continues on angle {2-i}."
        try:
            self.stores[i].mark_disconnect(i)
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            message += f" Could not save the gap marker: {exc}"
        self.statusBar().showMessage(message)
        if self._fullscreen_page is not None:
            self.show_picture_hint(message)
        if self.transport.live and self.angles.currentIndex() == i:
            self.select_angle(1-i)

    def _poll_reconnect(self, retry, worker):
        """Only open a replacement after the old thread has released its device."""
        i = retry.angle
        if worker.finished.is_set():
            if retry.retry_at is None:
                retry.retry_at = time.monotonic() + RETRY_SECONDS
            if time.monotonic() >= retry.retry_at:
                self.workers[i] = CaptureWorker(worker.source, worker.settings)
                self._last_revision[i] = -1
                retry.retry_at = None
                self.workers[i].start()
            return
        if not worker.ready.is_set() or worker.stop_event.is_set():
            return
        if self.recording:
            if retry.expected_shape and worker.snapshot()[1].shape != retry.expected_shape:
                self.camera_infos[i].setText("Resolution changed · Retrying…")
                worker.stop_event.set()
                return
            try:
                worker.start_recording(self.stores[i], self._record_origin, self.preferences.recording_format)
            except RuntimeError:
                # The device disappeared again between readiness and attachment.
                worker.stop_event.set()
                return
        self._reconnect = None
        self.camera_infos[i].setStyleSheet("")
        self.statusBar().showMessage(f"Angle {i+1} reconnected.", 5000)

    def _release_stores(self):
        errors = []
        for store in self.stores:
            try:
                store.close()
            except OSError as exc:
                errors.append(str(exc))
        self.stores = []
        self.store = self.book = None
        self.transport = Transport()
        self.transport.speed = self.speed.currentData()
        self.mark_in = self.mark_out = None
        self._last_review = -1
        if errors:
            self.report("Could not close all tracks: "+"; ".join(errors))

    def _attach(self,path,stores,book,live=False):
        self._release_stores()
        self.session_path,self.stores,self.book = Path(path),stores,book
        self.store = stores[0]
        self.transport.attach(self.store, live=live, tracks=stores,
                              live_delay=self.preferences.delay if live else 0)
        self.delay_button.setText(f"Delay {self.preferences.delay} s [D]")
        self.angles.blockSignals(True)
        self.angles.clear()
        self.export_angles.clear()
        for i in range(len(stores)):
            self.angles.addItem(f"Angle {i+1}  [{i+1}]")
            self.export_angles.addItem(f"Export angle {i+1}",[i])
        if len(stores)>1:
            self.export_angles.addItem("Both angles",list(range(len(stores))))
        self.angles.setCurrentIndex(0)
        self.angles.blockSignals(False)
        self.review_view.clear_frame("Waiting for recorded frames…")
        self._clip_signature = None
        self._selected_clip_id = None
        self.refresh_clips()

    def select_angle(self,index):
        if 0<=index<len(self.stores) and self.load_job is None:
            self.angles.setCurrentIndex(index)

    def switch_angle(self,index):
        if 0<=index<len(self.stores):
            self.store = self.stores[index]
            self.transport.switch_store(self.store,time.monotonic())
            self._last_review = -1
            self.review_view.clear_frame("Waiting for frames from this angle…")
            self.tick_review()

    def toggle_recording(self):
        if self.hardware_dialog is not None:
            return
        if self.recording:
            self.stop_recording()
            return
        if self.export_job is not None or not self.cameras_ready():
            return
        stores = []
        try:
            names = [self.sources.currentText()]
            if len(self.workers)>1:
                names.append(self.sources2.currentText())
            fmt = self.preferences.recording_format
            fmt.check_support()
            path,stores = create_session_tracks(self.root, names, recording=asdict(fmt))
            self._record_origin = time.monotonic()+.1
            for w,store in zip(self.workers,stores):
                w.start_recording(store, self._record_origin, fmt)
            self._attach(path,stores,ClipBook(path),live=True)
            self.recording = True
            self._next_storage_update = 0.
            self.update_storage()
            self.space_label.show()
            self.statusBar().showMessage(f"Recording {len(stores)} angle(s) to {path}")
        except Exception as exc:
            for w in self.workers:
                if w is not None:
                    w.stop_recording()
            for store in stores:
                store.close()
            self.report(str(exc))
        self.update_enabled()

    def stop_recording(self):
        for w in self.workers:
            if w is not None:
                w.stop_recording()
        if self.transport.live and self.transport.live_delay:
            self.pause()  # Keep the displayed point, including on an early stop.
        self.transport.live_delay = 0
        self.recording = False
        self.space_label.hide()
        self._storage_warning = False
        errors = []
        for store in self.stores:
            try:
                store.finish()
            except OSError as exc:
                errors.append(str(exc))
        try:
            if self.book is not None:
                self.book.finalize(self.stores)
        except Exception as exc:
            errors.append("Clip metadata: "+str(exc))
        if errors:
            self.report("Could not finalize all session data: "+"; ".join(errors)+". Keep the session folder for recovery.")
        else:
            self.statusBar().showMessage(f"Recording saved: {self.session_path}")
        self.refresh_clips()
        self.update_enabled()

    def choose_root(self):
        selected = QFileDialog.getExistingDirectory(self,"Recording location",str(self.root))
        if selected:
            self.root = Path(selected)
            self.path_label.setText("Folder: "+self.root.name)
            self.path_label.setToolTip(str(self.root))

    def update_storage(self):
        now = time.monotonic()
        if not self.recording or now < self._next_storage_update:
            return
        self._next_storage_update = now + 1
        readings = [w.meter.reading for i, w in enumerate(self.workers)
                    if w and (self._reconnect is None or i != self._reconnect.angle)]
        usage = estimate(readings, now, CaptureSettings.minimum_free_bytes)
        if usage is None:
            self.space_label.setText("Measuring recording rate…")
            self.space_label.setStyleSheet("color: #8fa4b6;")
            return
        threshold = self.preferences.warning_minutes * 60
        warn = 0 < threshold and usage.seconds_left <= threshold
        remaining = remaining_text(usage.seconds_left)
        label = f"{size_text(usage.free)} free  ·  {size_text(usage.bytes_per_second * 3600)}/h  ·  ≈ {remaining} left"
        self.space_label.setText(("LOW SPACE  ·  " if warn else "") + label)
        self.space_label.setStyleSheet("color: #ffb078; font-weight: bold;" if warn else "color: #61e0b4;")
        if warn and not self._storage_warning:
            message = f"Low disk space · Approximately {remaining} of recording left"
            self.statusBar().showMessage(message, 10000)
            if self._fullscreen_page is not None:
                self.show_picture_hint(message)
        self._storage_warning = warn

    def open_saved(self):
        if self.recording or self.load_job is not None or self.export_job is not None:
            return
        selected = QFileDialog.getExistingDirectory(self,"Session folder containing session.json",str(self.root))
        if selected:
            self.pause()
            self._load_path = Path(selected)
            self.load_job = Job(lambda:load_bundle(Path(selected)))
            self.statusBar().showMessage("Indexing saved frames and loading clips…")
            self.update_enabled()

    def pause(self):
        self.transport.pause(time.monotonic())

    def seek(self,index):
        self.transport.seek(index)

    def step(self,delta):
        self.transport.step(delta)

    def jump(self,seconds):
        self.transport.tick(time.monotonic())
        self.transport.seek_time(self.transport.position+seconds)

    def go_end(self):
        if self.store is not None:
            self.seek(len(self.store)-1)

    def go_live(self):
        if self.recording and self._reconnect is not None:
            self.select_angle(1-self._reconnect.angle)
        self.transport.live_delay = 0
        self.transport.live,self.transport.playing = True,False

    def go_delayed(self):
        if self.recording and self.preferences.delay:
            self.go_live()
            self.transport.live_delay = self.preferences.delay

    def toggle_play(self):
        if self.transport.live or self.transport.playing:
            self.pause()
        else:
            self.transport.play(time.monotonic())

    def change_speed(self):
        playing = self.transport.playing
        self.transport.tick(time.monotonic())
        self.transport.speed = self.speed.currentData()
        if playing:
            self.transport.play(time.monotonic())

    def set_in(self):
        if self.store is not None and len(self.store):
            self.transport.tick(time.monotonic())
            self.mark_in = self.transport.position
            self.update_enabled()

    def set_out(self):
        if self.store is not None and len(self.store):
            self.transport.tick(time.monotonic())
            self.mark_out = self.transport.position
            self.update_enabled()

    def selected_clip(self):
        index = self.clip_list.currentIndex()
        return self.book.clips[index] if self.book is not None and 0<=index<len(self.book.clips) else None

    def _new_clip(self,centered):
        if self.book is None or self.store is None or not len(self.store):
            return
        try:
            self.transport.tick(time.monotonic())
            bounds = (self.store.timestamp(0),self.store.timestamp(len(self.store)-1))
            name = self.clip_name.text().strip() or f"Clip {len(self.book.clips)+1:03d}"
            angle = self.angles.currentIndex()
            if centered:
                clip = centered_clip(name,self.transport.position,self.short_duration.value(),angle,bounds,self.recording)
            else:
                if self.mark_in is None or self.mark_out is None:
                    raise ValueError("Set both In and Out first.")
                clip = range_clip(name,self.mark_in,self.mark_out,angle,bounds)
            self.book.add(clip)
            self.refresh_clips(select_id=clip.id)
            self.clip_name.clear()
            self.review_view.setFocus()
            self.statusBar().showMessage(f"Created {clip.name}: {clip.status(self.stores,self.recording)}. "+clip.note)
        except Exception as exc:
            self.report(str(exc))
        self.update_enabled()

    def create_marked(self):
        self._new_clip(False)

    def create_centered(self):
        self._new_clip(True)

    def refresh_clips(self,select_id=None):
        clips = self.book.clips if self.book is not None else []
        signature = tuple((c.id,c.name,c.start,c.end,c.note,c.status(self.stores,self.recording)) for c in clips)
        if signature != self._clip_signature or select_id:
            old = self.clip_list.currentData()
            self.clip_list.blockSignals(True)
            self.clip_list.clear()
            for c in clips:
                self.clip_list.addItem(f"{c.name} · {c.end-c.start:.2f} s · {c.status(self.stores,self.recording)}",c.id)
            index = self.clip_list.findData(select_id or old)
            if index>=0:
                self.clip_list.setCurrentIndex(index)
            self.clip_list.blockSignals(False)
            self._clip_signature = signature
        self.clip_selected()

    def clip_selected(self):
        clip = self.selected_clip()
        if clip is not None:
            if clip.id != self._selected_clip_id:
                self.export_angles.setCurrentIndex(clip.angle)
                self._selected_clip_id = clip.id
            state = clip.status(self.stores,self.recording)
            detail = "Waiting for footage after the replay point" if state=="Waiting" else clip.note
            self.clip_info.setText(f"{clock(clip.start)} → {clock(clip.end)} · {state} · Created on angle {clip.angle+1}"+(" · "+detail if detail else ""))
            self.clip_info.setToolTip(self.clip_info.text())
        else:
            self.clip_info.setText("Clips are saved with the session. Centered clips wait for future footage while recording.")

    def review_clip(self):
        clip = self.selected_clip()
        if clip is not None:
            self.select_angle(clip.angle)
            self.mark_in,self.mark_out = clip.start,clip.end
            self.transport.seek_time(clip.start)
            self.tick_review()

    def delete_clip(self):
        clip = self.selected_clip()
        if clip is None or self.export_job is not None:
            return
        try:
            self.book.remove(clip.id)
            self.refresh_clips()
        except Exception as exc:
            self.report(str(exc))

    def export_selected(self):
        clip = self.selected_clip()
        if clip is None or self.export_job is not None:
            return
        if clip.status(self.stores,self.recording)!="Ready":
            self.report("Wait until the clip's Out point has been recorded before exporting.")
            return
        directory = QFileDialog.getExistingDirectory(self,"Export destination folder",str(self.session_path))
        if not directory:
            return
        try:
            tracks = [TrackSnapshot.capture(self.stores[i],i) for i in self.export_angles.currentData()]
            self.export_job = ExportJob(clip,tracks,Path(directory),self.export_fps.value(),self.export_format.currentData())
            self.export_job.start()
            self.progress.setValue(0)
            self.statusBar().showMessage("Exporting clip in the background; recording and replay continue.")
        except Exception as exc:
            self.export_job = None
            self.report(str(exc))
        self.update_enabled()

    def cancel_export(self):
        if self.export_job is not None:
            self.export_job.cancel.set()

    def report(self,message):
        self.statusBar().showMessage(message)
        QMessageBox.warning(self,"Tatami Replay",message)

    def tick(self):
        if self.scan_job is not None and self.scan_job.done.is_set():
            job,self.scan_job = self.scan_job,None
            if job.error:
                self.statusBar().showMessage("Camera scan failed: "+job.error)
            else:
                self.populate_sources(job.result)
                self.statusBar().showMessage(f"Found {len(job.result)} camera(s). Choose inputs, then connect.")
        if self.load_job is not None and self.load_job.done.is_set():
            job,self.load_job = self.load_job,None
            if job.error:
                self.report(job.error)
            else:
                stores,book = job.result
                self._attach(self._load_path,stores,book)
                recovered = [str(i+1) for i,s in enumerate(stores) if s.recovered_tail]
                message = f"Loaded {len(stores)} angle(s), {sum(len(s) for s in stores):,} frames and {len(book.clips)} clip(s)."
                if recovered:
                    message += " Incomplete final frame ignored in angle(s) "+", ".join(recovered)
                self.statusBar().showMessage(message)
        errors = []
        for i,w in enumerate(self.workers):
            if w is None:
                continue
            if self._reconnect is not None and self._reconnect.angle == i:
                self._poll_reconnect(self._reconnect, w)
                continue
            rev,frame = w.snapshot()
            if frame is not None and rev!=self._last_revision[i]:
                self.live_views[i].set_frame(frame)
                self._last_revision[i] = rev
                self.camera_infos[i].setText(f"{frame.shape[1]} × {frame.shape[0]} / {w.measured_fps:.1f} fps measured")
            if w.finished.is_set():
                if (self.recording and not self._stopping and not w.write_failed
                        and self._reconnect is None and len(self.workers) == 2
                        and not self.workers[1-i].finished.is_set()):
                    self._begin_reconnect(i, w)
                    continue
                if self.recording:
                    self.stop_recording()
                if not self._stopping:
                    errors.append(f"Angle {i+1}: {w.error or 'Camera disconnected.'}")
                    self._stop_cameras()
                self.workers[i] = None
                self.camera_infos[i].setStyleSheet("")
                self.camera_infos[i].setText("Disconnected · last preview")
        if self.workers and all(w is None for w in self.workers):
            self.workers = []
            self._stopping = False
        if errors:
            self.report("\n".join(errors))
        self.update_storage()
        self.tick_review()
        self.refresh_clips()
        if self.export_job is not None:
            job = self.export_job
            self.progress.setValue(job.progress)
            if job.done.is_set():
                self.export_job = None
                if job.error:
                    self.report("Export failed: "+job.error)
                elif job.cancelled:
                    self.statusBar().showMessage("Export cancelled; unfinished output files removed.")
                else:
                    trimmed = any(d["trimmed"] for d in job.details)
                    self.statusBar().showMessage(f"Exported {len(job.outputs)} video(s) to {job.directory}."+(" Some angles trimmed to available footage; see export metadata." if trimmed else ""))
        self.play_button.setText("Ⅱ Pause" if self.transport.live or self.transport.playing else "▶ Play")
        self.record_badge.setText("● RECORDING" if self.recording else "● NOT RECORDING")
        if self.recording and self._reconnect is not None:
            self.record_badge.setText(f"● REC · ANGLE {2-self._reconnect.angle} ONLY")
        self.record_badge.setStyleSheet("color: #ff7c8b" if self.recording else "color: #8fa4b6")
        self.update_enabled()
        if (self._shutdown and not self.workers and self.load_job is None
                and self.export_job is None and self.hardware_dialog is None):
            self.close()

    def tick_review(self):
        if self.store is None:
            return
        index = self.transport.tick(time.monotonic())
        count = len(self.store)
        angle = self.angles.currentIndex()+1
        if count and self.store.in_gap(index, self.transport.position):
            self._last_review = -1
            self.review_view.clear_frame(f"Angle {angle} offline at this time")
            self.frame_label.setText("Frame —")
            self.sync_label.setText(f"Angle {angle} · Camera disconnected")
        elif count:
            if index!=self._last_review:
                try:
                    frame = self.store.read_frame(index)
                    self.review_view.set_frame(frame)
                    self._last_review = index
                except Exception as exc:
                    self.pause()
                    self._last_review = index
                    self.report(f"Cannot display angle {angle}, frame {index+1}: {exc}")
            current = self.store.timestamp(index)
            outside = self.transport.position<self.store.timestamp(0) or self.transport.position>self.store.timestamp(count-1)
            suffix = " · outside this angle's recorded range" if outside else ""
            self.frame_label.setText(f"Frame {index+1:,} / {count:,}")
            self.sync_label.setText(f"Angle {angle} frame: {clock(current)} · offset {(current-self.transport.position)*1000:+.0f} ms{suffix}")
        else:
            self.review_view.clear_frame("No recorded frames available for this angle")
            self.frame_label.setText("Frame —")
            self.sync_label.setText(f"Angle {angle}: no frames recorded")
        self.timeline.blockSignals(True)
        self.timeline.setMaximum(max(0,count-1))
        if not self.timeline.isSliderDown():
            self.timeline.setValue(index)
        self.timeline.blockSignals(False)
        bounds = self.transport.bounds()
        end = bounds[1] if bounds else 0.
        self.time_label.setText(f"{clock(self.transport.position)} / {clock(end)}")
        behind = max(0, end - self.transport.position)
        if self._fullscreen_page is not None:
            offset = "LIVE" if self.transport.live and not self.transport.live_delay else f"−{behind:.2f} s"
            self.delay_label.setText(f'<b style="color:#ff7c8b">● REC</b>  ·  {offset}' if self.recording else "REVIEW")
        else:
            self.delay_label.setText(f"{behind:.2f} s behind session live")
        state = ("LIVE / RECORDING" if self.recording else "REVIEW / LAST FRAME") if self.transport.live else ("REVIEW / PLAYING" if self.transport.playing else "REVIEW / PAUSED")
        if self.transport.live and self.transport.live_delay:
            state = f"DELAY {self.transport.live_delay} s / RECORDING"
        self.mode.setText(f"ANGLE {angle} / {state}")

    def closeEvent(self,event):
        self.exit_picture_fullscreen()
        if self.recording:
            self.stop_recording()
        if (self.workers or self.load_job is not None or self.export_job is not None
                or self.hardware_dialog is not None):
            self._shutdown = True
            if self.hardware_dialog is not None:
                self.hardware_dialog.reject()
            self._stop_cameras()
            self.cancel_export()
            self.statusBar().showMessage("Finishing background work before closing…")
            event.ignore()
            return
        self.timer.stop()
        self._release_stores()
        event.accept()


def main():
    parser = argparse.ArgumentParser(description="Tatami Replay — dual-camera judo replay, clips and export")
    parser.add_argument("--recordings",type=Path,default=Path.home()/"JudoReplay"/"recordings")
    args = parser.parse_args()
    if sys.platform == "win32":
        # Give the taskbar its own application identity instead of pythonw.exe.
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TatamiReplay.Desktop")
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = MainWindow(args.recordings.expanduser().resolve())
    window.show()
    sys.exit(app.exec())
