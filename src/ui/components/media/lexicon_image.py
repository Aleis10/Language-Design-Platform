import os
import uuid
from typing import Dict, List, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

try:
    from ui.components.shared.button_styles import set_role
except ImportError:
    from ..shared.button_styles import set_role

IMAGE_FOLDER = os.path.join("images", "raster")      # inside the project folder, so it travels in the .langarc
MAX_SIDE = 512                                       # saved copies are shrunk to this
FILE_FILTER = "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp);;All files (*)"
_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")
_PREFIX = "lex_"


def resolve_path(data_dir: str, stored: str) -> str:
    """Stored paths are relative to the project folder (an old absolute path still works)."""
    if not stored:
        return ""
    return stored if os.path.isabs(stored) else os.path.join(data_dir, stored)


def import_image(source_path: str, data_dir: str) -> str:
    """Copy a picture into the project (shrunk to MAX_SIDE, saved as PNG). Returns the stored path."""
    image = QImage(source_path)
    if image.isNull():
        raise ValueError("This file could not be read as a picture.")
    if max(image.width(), image.height()) > MAX_SIDE:
        image = image.scaled(MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    rel = os.path.join(IMAGE_FOLDER, f"{_PREFIX}{uuid.uuid4().hex}.png")
    target = os.path.join(data_dir, rel)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if not image.save(target, "PNG"):
        raise ValueError("The picture could not be saved in the project.")
    return rel.replace(os.sep, "/")


def delete_image_file(data_dir: str, stored: str) -> bool:
    """Remove a picture this feature made (never any other file). True if a file was removed."""
    if not stored or os.path.isabs(stored):
        return False
    path = os.path.join(data_dir, stored)
    folder = os.path.abspath(os.path.join(data_dir, IMAGE_FOLDER))
    if os.path.dirname(os.path.abspath(path)) != folder or not os.path.basename(path).startswith(_PREFIX):
        return False
    try:
        os.remove(path)
        return True
    except OSError:
        return False


_thumb_cache: Dict[tuple, QPixmap] = {}


def thumbnail(data_dir: str, stored: str, size: int) -> Optional[QPixmap]:
    """A small picture for the table (cached, because the table is rebuilt on every search keystroke)."""
    path = resolve_path(data_dir, stored)
    if not path or not os.path.exists(path):
        return None
    key = (path, os.path.getmtime(path), size)
    pix = _thumb_cache.get(key)
    if pix is None:
        full = QPixmap(path)
        if full.isNull():
            return None
        pix = full.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        _thumb_cache[key] = pix
    return pix


class ImagePicker(QWidget):
    """Picture box for the Add / Edit dialog: preview, Choose image, Remove, and drag a file onto it."""

    changed = Signal()

    def __init__(self, data_dir: str, stored: str = "", parent=None):
        super().__init__(parent)
        self.data_dir = data_dir
        self._stored = stored or ""
        self._imported: List[str] = []          # copies made in this dialog (removed again if it is cancelled)
        self.setAcceptDrops(True)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.preview = QLabel("No image\n(drop a picture here)")
        self.preview.setObjectName("LexImagePreview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(132, 100)
        self.preview.setStyleSheet("QLabel#LexImagePreview { border: 1px dashed #b8bec6; border-radius: 6px; "
                                   "background: #fafbfc; color: #8a9099; font-size: 11px; }")
        row.addWidget(self.preview)

        buttons = QVBoxLayout()
        buttons.setSpacing(6)
        self.btn_choose = QPushButton("Choose image...")
        set_role(self.btn_choose, "primary", small=True)
        self.btn_choose.clicked.connect(self._choose)
        self.btn_remove = QPushButton("Remove")
        set_role(self.btn_remove, "danger", small=True)
        self.btn_remove.clicked.connect(self.clear)
        buttons.addWidget(self.btn_choose)
        buttons.addWidget(self.btn_remove)
        buttons.addStretch(1)
        row.addLayout(buttons)
        row.addStretch(1)
        self._show()

    # ---------------------------------------------------------------- value
    def value(self) -> str:
        return self._stored

    def set_file(self, source_path: str) -> bool:
        """Use a picture file. Returns False (and shows nothing new) if it is not a readable picture."""
        try:
            stored = import_image(source_path, self.data_dir)
        except ValueError as exc:
            self.preview.setText(str(exc))
            return False
        self._imported.append(stored)
        self._stored = stored
        self._show()
        self.changed.emit()
        return True

    def clear(self) -> None:
        if self._stored:
            self._stored = ""
            self._show()
            self.changed.emit()

    def discard_new_files(self) -> None:
        """The dialog was cancelled: remove the copies made while it was open."""
        for stored in self._imported:
            delete_image_file(self.data_dir, stored)
        self._imported = []

    def new_files_not_used(self) -> List[str]:
        """Copies made in this dialog that are not the final choice (replaced by a later pick)."""
        return [s for s in self._imported if s != self._stored]

    # ---------------------------------------------------------------- ui
    def _show(self) -> None:
        pix = thumbnail(self.data_dir, self._stored, 96) if self._stored else None
        if pix is not None:
            self.preview.setPixmap(pix)
        else:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("No image\n(drop a picture here)")
        self.btn_remove.setEnabled(bool(self._stored))

    def _choose(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose an image", "", FILE_FILTER)
        if path:
            self.set_file(path)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(u.toLocalFile().lower().endswith(_EXTENSIONS)
                                              for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith(_EXTENSIONS) and self.set_file(path):
                event.acceptProposedAction()
                return


class ImagePreviewDialog(QDialog):
    """The full picture of a word."""

    def __init__(self, title: str, path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title or "Image")
        layout = QVBoxLayout(self)
        label = QLabel()
        pix = QPixmap(path)
        if not pix.isNull():
            pix = pix.scaled(QSize(640, 480), Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
            label.setPixmap(pix)
        else:
            label.setText("The picture file is missing.")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        close = QPushButton("Close")
        set_role(close, "neutral")
        close.clicked.connect(self.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
