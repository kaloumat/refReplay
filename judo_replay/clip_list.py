"""A scrollable list of the current session's saved ranges."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QLabel, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)


class ClipList(QTableWidget):
    NAME, CAMERA, START, LENGTH, STATUS = range(5)

    def __init__(self):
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

    def populate(self, clips, camera_name, clock, select_id=None):
        previous = self.currentRow()
        if select_id is None and previous >= 0:
            select_id = self.item(previous, self.NAME).data(Qt.ItemDataRole.UserRole)
        self.blockSignals(True)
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

    def select_clip(self, clip):
        row = self._rows[clip.id]
        self.setCurrentCell(row, self.NAME)
        self.scrollToItem(self.item(row, self.NAME))

    def set_states(self, states, clip, playing):
        active = (clip.id, playing) if clip else None
        if states == self._states and active == self._active:
            return
        self._states, self._active = states, active
        active_row = self._rows.get(clip.id) if clip else None
        for row, state in enumerate(states):
            if row == active_row:
                state = "▶ Playing" if playing else "Ⅱ Paused"
            item = self.item(row, self.STATUS)
            item.setText(state)
            color = {"Waiting": "#ffb078", "Unavailable": "#8fa4b6"}.get(state, "#61e0b4")
            item.setForeground(QColor(color))
