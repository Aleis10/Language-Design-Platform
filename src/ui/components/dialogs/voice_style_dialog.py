from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QPushButton, QSlider, QVBoxLayout,
)

from ui.components.media.sentence_audio import DEFAULT_VOICE
from ui.components.shared.check_style import check_style

# key, label, low, high, step, text
SLIDERS = (
    ("speed", "Speed", 0.5, 2.0, 0.05, "{:.2f}×"),
    ("pitch", "Pitch", -12, 12, 1, "{:+.0f}"),
    ("volume", "Volume", 0, 24, 1, "{:.0f} dB"),
    ("word_pause", "Word pause", 0.0, 1.0, 0.05, "{:.2f} s"),
    ("glyph_pause", "Glyph pause", 0.0, 0.3, 0.01, "{:.2f} s"),
)


class VoiceStyleDialog(QDialog):    # sentence sound settings
    def __init__(self, values, spelling, preview, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Voice Style")
        self.setMinimumWidth(440)
        self.setStyleSheet(check_style("#111111"))
        self._sliders = {}
        layout = QVBoxLayout(self)
        grid = QGridLayout()
        for row, (key, label, low, high, step, text) in enumerate(SLIDERS):
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(round(low / step), round(high / step))
            shown = QLabel()
            shown.setMinimumWidth(60)
            slider.valueChanged.connect(lambda v, s=shown, st=step, t=text: s.setText(t.format(v * st)))
            name = QLabel(label)
            for column, widget in enumerate((name, slider, shown)):
                grid.addWidget(widget, row, column)
                if key == "glyph_pause":
                    widget.setEnabled(spelling)
            self._sliders[key] = (slider, step)
        layout.addLayout(grid)
        self.check_trim = QCheckBox("Trim silence")
        self.check_even = QCheckBox("Even volume")
        layout.addWidget(self.check_trim)
        layout.addWidget(self.check_even)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        for label, action in (("Preview", lambda: preview(self.values())),
                              ("Reset", lambda: self.set_values(DEFAULT_VOICE))):
            button = QPushButton(label)
            buttons.addButton(button, QDialogButtonBox.ButtonRole.ResetRole)
            button.clicked.connect(action)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.set_values(values)

    def set_values(self, values):
        values = {**DEFAULT_VOICE, **values}
        for key, (slider, step) in self._sliders.items():
            slider.setValue(round(values[key] / step) + 1)    # forces label refresh
            slider.setValue(round(values[key] / step))
        self.check_trim.setChecked(bool(values["trim"]))
        self.check_even.setChecked(bool(values["even"]))

    def values(self):
        out = {key: round(slider.value() * step, 2) for key, (slider, step) in self._sliders.items()}
        out.update(trim=self.check_trim.isChecked(), even=self.check_even.isChecked())
        return out
