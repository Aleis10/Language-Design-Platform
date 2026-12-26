from PySide6.QtWidgets import QPushButton
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtCore import QSize


def _white_icon(path):    # visible on navy
    pixmap = QIcon(path).pixmap(QSize(48, 48))
    if pixmap.isNull():
        return QIcon()
    painter = QPainter(pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor("#ffffff"))
    painter.end()
    return QIcon(pixmap)

class nav_button(QPushButton):
    
    def __init__(self,icon_path:str,text:str):
        super().__init__()

        self.full_text = text

        self.setIcon(_white_icon(icon_path))
        self.setIconSize(QSize(24, 24))

        self.setFlat(True)
        self.setCheckable(True)
        self.set_collapsed(False)

        self.setStyleSheet("""
            QPushButton {
                text-align: left;
                padding: 10px 14px;
                font-size: 14px;
                border: none;
                border-radius: 6px;
                color: #c9cfdd;
            }
            QPushButton:hover {
                background-color: #2f3d5f;
            }
            QPushButton:checked {
                background-color: #3f51b5;
                color: white;
                font-weight: bold;
            }
        """)

    def set_collapsed(self,collapsed:bool):
        if collapsed:
            self.setText("")
            self.setToolTip(self.full_text)
        else:
            self.setText(f"{self.full_text}")
            self.setToolTip("")
