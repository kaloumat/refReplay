"""A scrollable list of the current session's saved ranges."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)


class ClipList(QTableWidget):
    NAME, CAMERA, START, LENGTH, STATUS = range(5)
    angleRequested = Signal(int, int)

    def __init__(self, angle_options):
        super().__init__(0, 5)
        self.setAccessibleName("Created clips")
        self.setHorizontalHeaderLabels(["Clips", "Camera", "In", "Length", "Status"])
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setAlternatingRowColors(True)
        self.setStyleSheet("""
            QTableWidget { background: #101820; alternate-background-color: #14202a;
                           border: 1px solid #304453; border-radius: 5px; }
            QTableWidget::item { padding: 0 6px; border: 0; }
            QTableWidget::item:selected { background: #21564e; color: white; }
            QHeaderView::section { border: 0; background: #243645; color: #bcd0df;
                                   padding: 5px 6px; font-weight: bold; }
        """)
        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        for column in (self.NAME, self.CAMERA):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column, sample in ((self.START, "00:00:00.000"), (self.LENGTH, "600.00 s"),
                               (self.STATUS, "Unavailable")):
            self.setColumnWidth(column, self.fontMetrics().horizontalAdvance(sample) + 22)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(28)
        self.setFixedHeight(header.sizeHint().height() + 3 * self.verticalHeader().defaultSectionSize() + 2)
        self.empty = QLabel("No clips in this session")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("muted")
        QVBoxLayout(self.viewport()).addWidget(self.empty)
        self._rows = {}
        self._states = ()
        self._active = None

        # Share one pair of buttons across the entire list, even for long sessions.
        self._angle_options = angle_options
        self._angle_row = -1
        self.picker = QFrame(self.viewport())
        self.picker.hide()
        self.picker.setStyleSheet("""
            QFrame { background: #21564e; border: 0; }
            QPushButton { color: #f3fbff; font-weight: 600; background: #193748;
                          padding: 1px 3px; border: 1px solid #6f9fa9; border-radius: 4px; }
            QPushButton:hover, QPushButton:pressed { background: #166951; border-color: #72ebc6; }
            QPushButton:disabled { background: #19242e; color: #788e9d; border-color: #3b5265; }
        """)
        layout = QHBoxLayout(self.picker)
        layout.setContentsMargins(5, 2, 6, 2)
        layout.setSpacing(5)
        self.angle_buttons = []
        for angle in range(2):
            button = QPushButton(f"▶  {angle + 1}")
            button.setFixedHeight(24)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda checked=False, i=angle: self.angleRequested.emit(self._angle_row, i))
            layout.addWidget(button, 1)
            self.angle_buttons.append(button)
        self.setMouseTracking(True)
        self.cellEntered.connect(self._show_angles)
        self.viewportEntered.connect(lambda: self._show_angles(-1))
        self.currentCellChanged.connect(self._focused_row)
        header.sectionResized.connect(self._position_picker)
        self.verticalScrollBar().valueChanged.connect(self._track_pointer)

    def _focused_row(self):
        if self.hasFocus():
            self._show_angles(self.currentRow())

    def focusInEvent(self, event):
        super().focusInEvent(event)
        # A click on a button focuses the table before the button is released.
        # Keep the picker on the hovered clip even if a different row is selected.
        if event.reason() != Qt.FocusReason.MouseFocusReason:
            self._focused_row()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._track_pointer()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._show_angles(self.currentRow() if self.hasFocus() else -1)

    def _track_pointer(self):
        if self.viewport().underMouse():
            point = self.viewport().mapFromGlobal(QCursor.pos())
            self._show_angles(self.rowAt(point.y()))
        else:
            self._show_angles(self.currentRow() if self.hasFocus() else -1)

    def _position_picker(self):
        if self._angle_row >= 0:
            self.picker.setGeometry(self.visualRect(self.model().index(self._angle_row, self.CAMERA)))

    def _show_angles(self, row):
        self._angle_row = row
        self.refresh_angles()

    def refresh_angles(self):
        options = self._angle_options(self._angle_row) if self._angle_row >= 0 else ()
        if not options:
            self.picker.hide()
            return
        for button, (name, available) in zip(self.angle_buttons, options):
            button.setToolTip(name if available else f"{name} · Unavailable for this clip")
            button.setAccessibleName(f"Play clip from {name}")
            button.setEnabled(available)
        self._position_picker()
        self.picker.show()

    def populate(self, clips, camera_name, clock, select_id=None):
        previous = self.currentRow()
        if select_id is None and previous >= 0:
            select_id = self.item(previous, self.NAME).data(Qt.ItemDataRole.UserRole)
        self.blockSignals(True)
        self._show_angles(-1)
        self.clearContents()
        self.setRowCount(len(clips))
        self.horizontalHeaderItem(self.NAME).setText(f"Clips ({len(clips)})")
        self.empty.setVisible(not clips)
        self._rows.clear()
        self._states = ()
        self._active = None
        for row, clip in enumerate(clips):
            self._rows[clip.id] = row
            values = [clip.name, camera_name(clip.angle), clock(clip.start),
                      f"{clip.end - clip.start:.2f} s", ""]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.setItem(row, col, item)
            self.item(row, self.NAME).setData(Qt.ItemDataRole.UserRole, clip.id)
        if clips:
            row = self._rows.get(select_id, max(0, min(previous, len(clips)-1)))
            self.setCurrentCell(row, self.NAME)
        self.blockSignals(False)
        self._track_pointer()

    def select_clip(self, clip):
        row = self._rows[clip.id]
        self.setCurrentCell(row, self.NAME)
        self.scrollToItem(self.item(row, self.NAME))

    def set_states(self, states, clip, playing):
        active = (clip.id, playing) if clip else None
        if states == self._states and active == self._active:
            return
        self._states, self._active = states, active
        self.refresh_angles()
        active_row = self._rows.get(clip.id) if clip else None
        for row, state in enumerate(states):
            if row == active_row:
                state = "▶ Playing" if playing else "Ⅱ Paused"
            item = self.item(row, self.STATUS)
            item.setText(state)
            color = {"Waiting": "#ffb078", "Unavailable": "#8fa4b6"}.get(state, "#61e0b4")
            item.setForeground(QColor(color))
