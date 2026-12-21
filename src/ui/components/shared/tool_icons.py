import logging
import os
from PySide6.QtGui import QIcon

# Loads icons from the project's assets/icons folder (the same folder the sidebar uses).
# The folder is found by walking up to the folder that has `assets` in it (see paths.py).
from .paths import PROJECT_ROOT, ICON_DIR

log = logging.getLogger(__name__)

BASE_DIR = PROJECT_ROOT


def icon_path(file_name: str) -> str:
    return os.path.join(ICON_DIR, file_name)


def asset_icon(file_name: str) -> QIcon:
    # a missing file gives an empty icon (and a message) instead of an error
    path = icon_path(file_name)
    if not os.path.exists(path):
        log.warning(f"missing icon file: {path}")
        return QIcon()
    return QIcon(path)
