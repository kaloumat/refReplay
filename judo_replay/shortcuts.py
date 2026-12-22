"""One editable key combination per workstation action."""
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QFormLayout, QHBoxLayout, QKeySequenceEdit, QLabel,
                               QPushButton, QVBoxLayout, QWidget)


# Stable IDs keep preferences independent of button text or translated key names.
ACTIONS = {
    "play": ("Play / pause", "Space"),
    "previous": ("Previous frame", "Left"),
    "next": ("Next frame", "Right"),
    "back": ("Back 5 seconds", "Shift+Left"),
    "forward": ("Forward 5 seconds", "Shift+Right"),
    "first": ("First frame", "Home"),
    "last": ("Last frame", "End"),
    "live": ("Live", "L"),
    "delay": ("Delayed follow", "D"),
    "record": ("Start / stop recording", ""),
    "angle1": ("Select angle 1", "1"),
    "angle2": ("Select angle 2", "2"),
    "split": ("Side by side", "S"),
    "markIn": ("Set In", "I"),
    "markOut": ("Set Out", "O"),
    "center": ("Centered clip", "C"),
    "fullscreen": ("Toggle fullscreen", "F11"),
    "zoom": ("Fullscreen zoom", "Z"),
    "hide": ("Hide / show controls", "H"),
    "exit": ("Exit fullscreen", "Esc"),
}
DEFAULT_KEYS = {name: key for name, (_, key) in ACTIONS.items()}


def load_keys(settings):
    keys = {}
    for name, default in DEFAULT_KEYS.items():
        raw = settings.value(f"shortcuts/{name}", default)
        if not isinstance(raw, str):
            return DEFAULT_KEYS.copy()
        sequence = QKeySequence.fromString(raw)
        key = sequence.toString()
        if raw and (not key or sequence.count() != 1 or key in keys.values()):
            return DEFAULT_KEYS.copy()
        keys[name] = key
    return keys


class ShortcutEditor(QWidget):
    def __init__(self, keys):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Select a field and press a key combination. Clear it to leave the action unassigned."))
        columns = QHBoxLayout()
        layout.addLayout(columns)
        self.fields = {}
        for i, (name, (label, _)) in enumerate(ACTIONS.items()):
            if i % 10 == 0:
                form = QFormLayout()
                columns.addLayout(form)
            field = QKeySequenceEdit(QKeySequence(keys[name]))
            field.setMaximumSequenceLength(1)
            field.setClearButtonEnabled(True)
            field.setMinimumWidth(132)
            form.addRow(label, field)
            self.fields[name] = field
        row = QHBoxLayout()
        layout.addLayout(row)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #ffb078;")
        row.addWidget(self.message, 1)
        restore = QPushButton("Restore default keys")
        restore.clicked.connect(self.restore)
        row.addWidget(restore)

    def restore(self):
        for name, field in self.fields.items():
            field.setKeySequence(QKeySequence(DEFAULT_KEYS[name]))

    def values(self):
        return {name: field.keySequence().toString() for name, field in self.fields.items()}

    def validate(self):
        seen = {}
        for name, key in self.values().items():
            if not key:
                continue
            if key in seen:
                self.message.setText(f"{key} is assigned to both {seen[key]} and {ACTIONS[name][0]}.")
                return False
            seen[key] = ACTIONS[name][0]
        self.message.clear()
        return True
