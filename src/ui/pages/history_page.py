import html
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ui.components.shared.button_styles import set_role
from ui.components.shared.table_utils import make_columns_resizable
from database.version_manager import STAT_TABLES, VersionError, VersionManager
from ui.components.shared.styles import apply_page_style

COL_WHEN, COL_NAME, COL_EDITOR, COL_CHANGES = range(4)
_KEEP = object()        # refresh(): keep the selected row
_NEWEST = object()      # refresh(): select the newest saved version
KIND_TAGS = {"auto": ("Auto", "#e4e7eb", "#444444"),
             "safety": ("Auto", "#e4e7eb", "#444444")}
STAT_LABELS = {"words": "words", "glyphs": "glyphs", "rules": "rules", "exceptions": "exceptions"}


class VersionDialog(QDialog):
    # version details dialog

    def __init__(self, title: str, name: str = "", note: str = "", button_text: str = "Save", parent=None,
                 edited_by: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        form = QFormLayout(self)
        self.input_name = QLineEdit(name)
        self.input_name.setPlaceholderText("Added symbol")
        self.input_editor = QLineEdit(edited_by)
        self.input_note = QPlainTextEdit(note)
        self.input_note.setPlaceholderText("Optional")
        self.input_note.setFixedHeight(80)
        self.input_note.setStyleSheet(      # white note box
            "QPlainTextEdit { background-color: #ffffff; color: #111111;"
            " border: 1px solid #c8c8c8; border-radius: 4px; }"
            "QPlainTextEdit:focus { border: 1px solid #2a82da; }")
        palette = self.input_note.palette()      # grey hint text
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#888888"))
        self.input_note.setPalette(palette)
        form.addRow("Name:", self.input_name)
        form.addRow("Edited by:", self.input_editor)
        form.addRow("Note:", self.input_note)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.btn_cancel = QPushButton("Cancel")
        set_role(self.btn_cancel, "neutral")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok = QPushButton(button_text)
        set_role(self.btn_ok, "success")
        self.btn_ok.clicked.connect(self.accept)
        buttons.addWidget(self.btn_cancel)
        buttons.addWidget(self.btn_ok)
        form.addRow(buttons)
        self.input_name.setFocus()

    def values(self) -> Tuple[str, str, str]:
        return (self.input_name.text().strip(), self.input_editor.text().strip(),
                self.input_note.toPlainText().strip())


class HistoryPage(QWidget):
    """Saved versions of the project: save one, look at the list, restore, rename or delete."""

    def __init__(self, manager: VersionManager, prepare: Optional[Callable[[], None]] = None,
                 on_restored: Optional[Callable[[Dict[str, Any]], None]] = None, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.prepare = prepare                  # called before a version is saved or restored (saves page edits)
        self.on_restored = on_restored          # called after a restore, so the window can reload its pages
        self._rows: List[Dict[str, Any]] = []   # row 0 is the current project, then the versions, newest first
        self._build_ui()
        apply_page_style(self, __file__, "history_page.qss")
        self.refresh()

    # ------------------------------------------------------------------ build
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("HiTopBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(20, 8, 20, 8)
        title = QLabel("History")
        title.setObjectName("HiTitle")
        bl.addWidget(title)
        bl.addStretch(1)
        self.btn_save = QPushButton("+ Save Version")
        set_role(self.btn_save, "primary")
        self.btn_save.clicked.connect(self.save_version_dialog)
        bl.addWidget(self.btn_save)
        root.addWidget(bar)

        self.lbl_disabled = QLabel("Versions need a project opened from a .langarc file.")
        self.lbl_disabled.setObjectName("HiDisabled")
        self.lbl_disabled.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.lbl_disabled)

        self.body = QWidget()
        self.body.setObjectName("HiBody")
        body = QHBoxLayout(self.body)
        body.setContentsMargins(20, 16, 20, 20)
        body.setSpacing(16)

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("HiTable")
        self.table.setHorizontalHeaderLabels(["WHEN", "NAME", "EDITED BY", "CHANGES"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        make_columns_resizable(self.table, widths=[115, 235, 110, 190])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        body.addWidget(self.table, 1)

        side = QFrame()
        side.setObjectName("HiSide")
        side.setFixedWidth(320)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(18, 18, 18, 18)
        sl.setSpacing(12)
        self.lbl_name = QLabel("")
        self.lbl_name.setObjectName("HiName")
        self.lbl_name.setWordWrap(True)
        self.lbl_when = QLabel("")
        self.lbl_when.setObjectName("HiSub")
        self.lbl_editor = QLabel("")
        self.lbl_editor.setObjectName("HiSub")
        self.lbl_editor.setWordWrap(True)
        self.lbl_note = QLabel("")
        self.lbl_note.setObjectName("HiSub")
        self.lbl_note.setWordWrap(True)
        sl.addWidget(self.lbl_name)
        sl.addWidget(self.lbl_when)
        sl.addWidget(self.lbl_editor)
        sl.addWidget(self.lbl_note)

        grid = QGridLayout()
        grid.setSpacing(8)
        self._stat_values: Dict[str, QLabel] = {}
        for i, key in enumerate(STAT_TABLES):
            cell = QFrame()
            cell.setObjectName("HiStat")
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(0)
            number = QLabel("0")
            number.setObjectName("HiStatNumber")
            caption = QLabel(STAT_LABELS[key])
            caption.setObjectName("HiSub")
            cl.addWidget(number)
            cl.addWidget(caption)
            grid.addWidget(cell, i // 2, i % 2)
            self._stat_values[key] = number
        sl.addLayout(grid)

        self.btn_restore = QPushButton("Restore this version")
        set_role(self.btn_restore, "primary")
        self.btn_restore.clicked.connect(self.restore_selected)
        sl.addWidget(self.btn_restore)
        self.lbl_restore_hint = QLabel("Your current work is saved as a new version first, so a restore can always be undone.")
        self.lbl_restore_hint.setObjectName("HiSub")
        self.lbl_restore_hint.setWordWrap(True)
        sl.addWidget(self.lbl_restore_hint)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_rename = QPushButton("Rename")
        set_role(self.btn_rename, "neutral")
        self.btn_rename.clicked.connect(self.rename_selected)
        self.btn_delete = QPushButton("Delete")
        set_role(self.btn_delete, "danger")
        self.btn_delete.clicked.connect(self.delete_selected)
        row.addWidget(self.btn_rename)
        row.addWidget(self.btn_delete)
        row.addStretch(1)
        self._action_row = QWidget()
        self._action_row.setLayout(row)
        sl.addWidget(self._action_row)
        sl.addStretch(1)
        body.addWidget(side)
        root.addWidget(self.body, 1)

    # ------------------------------------------------------------------ data
    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self, select_id: Any = _KEEP) -> None:
        enabled = self.manager.enabled
        self.lbl_disabled.setVisible(not enabled)
        self.body.setVisible(enabled)
        self.btn_save.setEnabled(enabled)
        if not enabled:
            self._rows = []
            return
        if select_id is _KEEP:
            select_id = self.selected_id() if self._rows else _NEWEST
        current = self.manager.current_summary()
        versions = self.manager.list_versions()
        self._rows = [{"id": None, "current": True, **current}] + versions

        self.table.blockSignals(True)
        self.table.setRowCount(len(self._rows))
        for row, entry in enumerate(self._rows):
            self._fill_row(row, entry)
        self.table.blockSignals(False)

        wanted = versions[0]["id"] if (select_id is _NEWEST and versions) else select_id
        target = 0
        for i, entry in enumerate(self._rows):
            if wanted is not None and entry["id"] == wanted:
                target = i
        self.table.selectRow(target)
        self._on_selection_changed()

    def _fill_row(self, row: int, entry: Dict[str, Any]) -> None:
        if entry.get("current"):
            when, editor, changes = "Now", "", entry.get("change", "")
            name_html = "<b>Current project</b>"
        else:
            when, editor, changes = entry.get("when", ""), entry.get("edited_by", ""), entry.get("change", "")
            name = html.escape(entry.get("name", ""))
            if entry.get("kind") == "named":
                name = f"<b>{name}</b>"
            name_html = name
            tag = KIND_TAGS.get(entry.get("kind"))
            if tag:
                label, background, colour = tag
                name_html += (f" &nbsp;<span style='background-color:{background}; color:{colour}; "
                              f"font-size:11px;'>&nbsp;{label}&nbsp;</span>")
        self.table.setItem(row, COL_WHEN, QTableWidgetItem(when))
        name_label = QLabel(name_html)
        name_label.setObjectName("HiNameCell")
        name_label.setTextFormat(Qt.TextFormat.RichText)
        name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.table.setCellWidget(row, COL_NAME, name_label)
        self.table.setItem(row, COL_NAME, QTableWidgetItem(""))
        for col, text in ((COL_EDITOR, editor), (COL_CHANGES, changes)):
            item = QTableWidgetItem(text)
            item.setForeground(QColor("#666666"))
            self.table.setItem(row, col, item)

    def selected_id(self) -> Optional[str]:
        entry = self.selected_entry()
        return entry["id"] if entry else None

    def selected_entry(self) -> Optional[Dict[str, Any]]:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if rows and 0 <= rows[0].row() < len(self._rows):
            return self._rows[rows[0].row()]
        return None

    def _on_selection_changed(self) -> None:
        entry = self.selected_entry()
        if entry is None:
            return
        is_current = bool(entry.get("current"))
        stats = entry.get("stats", {})
        for key, label in self._stat_values.items():
            label.setText(str(stats.get(key, 0)))
        if is_current:
            self.lbl_name.setText("Current project")
            self.lbl_when.setText("Your project as it is now")
            self.lbl_note.setText(entry.get("change", ""))
        else:
            self.lbl_name.setText(entry.get("name", ""))
            kind = "saved by you" if entry.get("kind") == "named" else "saved automatically"
            self.lbl_when.setText(f"{entry.get('when', '')} - {kind}")
            self.lbl_note.setText(entry.get("note", ""))
        editor = "" if is_current else entry.get("edited_by", "")
        self.lbl_editor.setText(f"Edited by: {editor}" if editor else "")
        self.lbl_editor.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_editor.setVisible(bool(editor))
        self.lbl_note.setVisible(bool(self.lbl_note.text()))
        for widget in (self.btn_restore, self.lbl_restore_hint, self._action_row):
            widget.setVisible(not is_current)

    # ------------------------------------------------------------------ actions
    def _ask_version_details(self, title: str, name: str = "", note: str = "",
                             button_text: str = "Save", edited_by: str = "") -> Optional[Tuple[str, str, str]]:
        dlg = VersionDialog(title, name, note, button_text, self, edited_by)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.values()
        return None

    def _confirm(self, title: str, text: str) -> bool:
        answer = QMessageBox.question(self, title, text,
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def _error(self, text: str) -> None:
        QMessageBox.warning(self, "History", text)

    def _prepare(self) -> None:
        if callable(self.prepare):
            self.prepare()

    def save_version_dialog(self) -> Optional[Dict[str, Any]]:
        if not self.manager.enabled:
            return None
        details = self._ask_version_details("Save Version", button_text="Save")
        if details is None:
            return None
        name, editor, note = details
        self._prepare()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            version = self.manager.create_version(name, note, edited_by=editor)
        except VersionError as exc:
            self._error(str(exc))
            return None
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh(select_id=version["id"])
        return version

    def rename_selected(self) -> None:
        entry = self.selected_entry()
        if not entry or entry.get("current"):
            return
        details = self._ask_version_details("Rename Version", entry.get("name", ""), entry.get("note", ""), "Save",
                                            entry.get("edited_by", ""))
        if details is None:
            return
        try:
            self.manager.rename_version(entry["id"], name=details[0], edited_by=details[1], note=details[2])
        except VersionError as exc:
            self._error(str(exc))
        self.refresh(select_id=entry["id"])

    def delete_selected(self) -> None:
        entry = self.selected_entry()
        if not entry or entry.get("current"):
            return
        if not self._confirm("Delete Version", f'Delete "{entry.get("name", "")}"?\nThis cannot be undone.'):
            return
        try:
            self.manager.delete_version(entry["id"])
        except VersionError as exc:
            self._error(str(exc))
        self.refresh(select_id=_NEWEST)

    def restore_selected(self) -> None:
        entry = self.selected_entry()
        if not entry or entry.get("current"):
            return
        if not self._confirm(
                "Restore Version",
                f'Restore "{entry.get("name", "")}" ({entry.get("when", "")})?\n\n'
                "Your current work is saved as a new version first, so you can come back to it."):
            return
        self._prepare()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            safety = self.manager.restore_version(entry["id"])
        except VersionError as exc:
            QApplication.restoreOverrideCursor()
            self._error(str(exc))
            self.refresh()
            return
        QApplication.restoreOverrideCursor()
        if callable(self.on_restored):
            self.on_restored(safety)            # the window reloads its pages (this page is replaced too)
        else:
            self.refresh()
