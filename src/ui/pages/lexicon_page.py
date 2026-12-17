import os
import uuid
from typing import Optional
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox,
    QAbstractItemView, QDialog, QFormLayout, QDialogButtonBox, QComboBox, QLabel,
    QPlainTextEdit, QListWidget, QListWidgetItem, QInputDialog,
)
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from digital_keyboard import apply_conlang_to_fields, install_conlang_delegate, track_conlang_widget

try:
    from database.lexicon_db import LexiconRepository
    from ui.components.media.glyph_audio import GlyphAudioWidget
except ImportError:
    from ..database.lexicon_db import LexiconRepository
    from ..components.media.glyph_audio import GlyphAudioWidget

try:
    from ui.components.shared.button_styles import set_role
    from ui.components.media.lexicon_image import (
        ImagePicker, ImagePreviewDialog, delete_image_file, resolve_path, thumbnail,
    )
    from ui.components.shared.table_utils import make_columns_resizable
except ImportError:
    from ..components.shared.button_styles import set_role
    from ..components.media.lexicon_image import (
        ImagePicker, ImagePreviewDialog, delete_image_file, resolve_path, thumbnail,
    )
    from ..components.shared.table_utils import make_columns_resizable

# table columns
COL_HEADWORD, COL_IMAGE, COL_IPA, COL_POS, COL_MEANING, COL_ENGLISH, COL_AUDIO, COL_DESCRIPTION, COL_ID = range(9)
THUMB_SIZE = 48
ROW_WITH_IMAGE = 56

POS_OPTIONS = ["", "NOUN", "VERB", "ADJ", "ADV", "PRON", "PREP", "CONJ", "DET", "PART", "INTERJ", "NUM"]

class _EntryDialog(QDialog):

    def __init__(self, parent=None, data: Optional[dict] = None, base_audio_dir: str = "", data_dir: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Edit Entry" if data else "Add Entry")
        self.setMinimumWidth(520)
        self.base_audio_dir = base_audio_dir
        self.data_dir = data_dir
        self.available_audio = list(data.get("audio_variants", [])) if data else []
        self._is_edit = bool(data)

        form = QFormLayout(self)

        self.input_headword = QLineEdit()
        self.input_headword.setPlaceholderText("Citation form (e.g. katana)")
        if data_dir:
            try:
                from digital_keyboard import apply_conlang_font
                apply_conlang_font(self.input_headword, data_dir, point_size=12)
            except Exception:
                pass
        form.addRow("Headword:", self.input_headword)

        self.input_ipa = QLineEdit()
        self.input_ipa.setPlaceholderText("e.g. /ka.ta.na/")
        form.addRow("Primary IPA:", self.input_ipa)

        self.input_pos = QComboBox()
        self.input_pos.setEditable(True)
        self.input_pos.addItems(POS_OPTIONS)
        form.addRow("Part of Speech:", self.input_pos)

        self.input_meaning = QLineEdit()
        self.input_meaning.setPlaceholderText("Native gloss / citation meaning")
        form.addRow("Meaning:", self.input_meaning)

        self.input_english = QLineEdit()
        self.input_english.setPlaceholderText("Direct English translation")
        form.addRow("English Translation:", self.input_english)

        self.input_description = QPlainTextEdit()
        self.input_description.setPlaceholderText("Multi-line description / usage notes...")
        self.input_description.setFixedHeight(80)
        form.addRow("Description:", self.input_description)

        self.image_picker = ImagePicker(data_dir, (data or {}).get("image_path") or "")
        form.addRow("Image:", self.image_picker)

        lbl_audio = QLabel("Pronunciation Audio Variants")
        lbl_audio.setStyleSheet("font-weight: bold;")
        form.addRow(lbl_audio)

        self.audio_list = QListWidget()
        self.audio_list.setObjectName("LexAudioList")
        self.audio_list.setMaximumHeight(120)
        self.audio_list.itemSelectionChanged.connect(self._on_audio_select)
        form.addRow(self.audio_list)

        self.audio_widget = GlyphAudioWidget(base_audio_dir=base_audio_dir)
        self.audio_widget.set_glyph(str(uuid.uuid4()))
        form.addRow("Record :", self.audio_widget)

        self.input_variant_label = QLineEdit()
        self.input_variant_label.setPlaceholderText("e.g. Slow, Fast, Female, Formal...")
        form.addRow("Variant label:", self.input_variant_label)

        self.input_audio_ipa = QLineEdit()
        self.input_audio_ipa.setPlaceholderText("IPA for this recording")
        form.addRow("Variant IPA:", self.input_audio_ipa)

        audio_btns = QHBoxLayout()
        btn_add_audio = QPushButton("Add Variant")
        set_role(btn_add_audio, "primary", small=True)
        btn_add_audio.setObjectName("LexAudioBtn")
        btn_add_audio.clicked.connect(self._add_variant)
        btn_update_audio = QPushButton("Update Selected")
        set_role(btn_update_audio, "success", small=True)
        btn_update_audio.setObjectName("LexAudioBtn")
        btn_update_audio.clicked.connect(self._update_variant)
        btn_remove_audio = QPushButton("Remove Selected")
        set_role(btn_remove_audio, "danger", small=True)
        btn_remove_audio.setObjectName("LexAudioBtnRemove")
        btn_remove_audio.clicked.connect(self._remove_variant)
        audio_btns.addWidget(btn_add_audio)
        audio_btns.addWidget(btn_update_audio)
        audio_btns.addWidget(btn_remove_audio)
        audio_btns.addStretch()
        form.addRow(audio_btns)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._validate)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

        # Every text input that can receive OSK / physical-key glyphs gets the conlang
        # font (UI font as per-character fallback), tracked across font rebuilds.
        try:
            from digital_keyboard import (
                apply_conlang_to_fields, install_conlang_delegate, register_language_font,
            )
            if data_dir:
                register_language_font(data_dir)
            apply_conlang_to_fields(self, 12)
            install_conlang_delegate(self.audio_list, 14)
        except Exception as exc:
            print(f"[font] lexicon dialog: {exc}")

        self.input_ipa.clearFocus()

        if data:
            self.input_headword.setText(data.get("headword", ""))
            self.input_ipa.setText(data.get("ipa_reading", ""))
            pos_val = data.get("part_of_speech", "")
            idx = self.input_pos.findText(pos_val)
            if idx >= 0:
                self.input_pos.setCurrentIndex(idx)
            else:
                self.input_pos.setEditText(pos_val)
            self.input_meaning.setText(data.get("meaning", ""))
            self.input_english.setText(data.get("english_translation", ""))
            self.input_description.setPlainText(data.get("description", ""))
            for audio in self.available_audio:
                self._append_audio_item(audio)

    def _append_audio_item(self, audio: dict):
        ipa = audio.get("ipa_reading", "")
        label = audio.get("variant_label", "")
        path = audio.get("audio_path", "")
        tag = " / ".join(x for x in [label, ipa] if x)
        item = QListWidgetItem(tag or os.path.basename(path or "(new recording)"))
        item.setData(Qt.ItemDataRole.UserRole, dict(audio))
        self.audio_list.addItem(item)

    def _current_audio_row_data(self) -> Optional[dict]:
        item = self.audio_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _on_audio_select(self):
        audio = self._current_audio_row_data()
        if not audio:
            return
        self.input_variant_label.setText(audio.get("variant_label", ""))
        self.input_audio_ipa.setText(audio.get("ipa_reading", ""))

    def _add_variant(self):
        rel_path = self.audio_widget.current_audio_rel
        audio_data = {
            "id": None,  # new, will get an id on save
            "variant_label": self.input_variant_label.text().strip(),
            "ipa_reading": self.input_audio_ipa.text().strip(),
            "audio_path": rel_path,
        }
        tag = " / ".join(x for x in [audio_data["variant_label"], audio_data["ipa_reading"]] if x)
        item = QListWidgetItem(tag or os.path.basename(rel_path or "(new recording)"))
        item.setData(Qt.ItemDataRole.UserRole, audio_data)
        self.audio_list.addItem(item)
        self.audio_widget.set_glyph(str(uuid.uuid4()))
        self.input_variant_label.clear()
        self.input_audio_ipa.clear()
        self._mark_changed()

    def _update_variant(self):
        audio = self._current_audio_row_data()
        if not audio:
            QMessageBox.information(self, "No selection", "Select an audio variant to update.")
            return
        rel_path = self.audio_widget.current_audio_rel or audio.get("audio_path", "")
        audio_data = {
            "id": audio.get("id"),
            "variant_label": self.input_variant_label.text().strip(),
            "ipa_reading": self.input_audio_ipa.text().strip(),
            "audio_path": rel_path,
        }
        item = self.audio_list.currentItem()
        tag = " / ".join(x for x in [audio_data["variant_label"], audio_data["ipa_reading"]] if x)
        item.setText(tag or os.path.basename(rel_path or "(no file)"))
        item.setData(Qt.ItemDataRole.UserRole, audio_data)
        self._mark_changed()

    def _remove_variant(self):
        item = self.audio_list.currentItem()
        if not item:
            QMessageBox.information(self, "No selection", "Select an audio variant to remove.")
            return
        idx = self.audio_list.row(item)
        self.audio_list.takeItem(idx)
        self._mark_changed()

    def _mark_changed(self):
        if not hasattr(self, "_variants_dirty"):
            self._variants_dirty = True

    def _get_variants(self) -> list:
        variants = []
        for i in range(self.audio_list.count()):
            item = self.audio_list.item(i)
            variants.append(item.data(Qt.ItemDataRole.UserRole) or {})
        return variants

    def reject(self):
        self.image_picker.discard_new_files()        # a picture added in this dialog is not kept
        super().reject()

    def finish_images(self):
        """Call after the dialog was accepted: remove pictures that were picked and then replaced."""
        for stored in self.image_picker.new_files_not_used():
            delete_image_file(self.data_dir, stored)

    def _validate(self):
        if not self.input_headword.text().strip():
            QMessageBox.warning(self, "Missing", "Headword is required.")
            return
        if not self.input_meaning.text().strip():
            QMessageBox.warning(self, "Missing", "Meaning is required.")
            return
        self.accept()

    def get_data(self) -> dict:
        return {
            "headword": self.input_headword.text().strip(),
            "ipa_reading": self.input_ipa.text().strip(),
            "part_of_speech": self.input_pos.currentText().strip(),
            "meaning": self.input_meaning.text().strip(),
            "english_translation": self.input_english.text().strip(),
            "description": self.input_description.toPlainText().strip(),
            "image_path": self.image_picker.value(),
            "audio_variants": self._get_variants(),
        }

def add_entry_via_dialog(parent, lexicon_repo, language_id: str, audio_dir: str, data_dir: str,
                         english: str = "") -> bool:
    """Open the Add Entry dialog and save the result. `english` pre-fills the English field.
    Returns True if an entry was added. Also used by the Transcribe page."""
    dlg = _EntryDialog(parent, base_audio_dir=audio_dir, data_dir=data_dir)
    if english:
        dlg.input_english.setText(english)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    data = dlg.get_data()
    entry_id = lexicon_repo.add_entry(
        language_id=language_id,
        headword=data["headword"],
        meaning=data["meaning"],
        ipa_reading=data["ipa_reading"],
        part_of_speech=data["part_of_speech"],
        english_translation=data.get("english_translation", ""),
        description=data.get("description", ""),
        image_path=data.get("image_path", ""),
    )
    dlg.finish_images()
    for variant in data.get("audio_variants", []):
        if variant.get("audio_path"):
            lexicon_repo.add_entry_audio(
                entry_id,
                audio_path=variant["audio_path"],
                ipa_reading=variant.get("ipa_reading", ""),
                variant_label=variant.get("variant_label", ""),
            )
    return True


class LexiconPage(QWidget):
    def __init__(self, lexicon_repo: LexiconRepository, language_id: str, session_dir: str = "", parent=None):
        super().__init__(parent)
        self.lexicon_repo = lexicon_repo
        self.language_id = language_id
        self._current_query = ""

        self.session_dir = session_dir
        self.data_dir = session_dir or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
            "data",
        )
        self.audio_dir = os.path.join(self.data_dir, "audio", "lexicon")
        os.makedirs(self.audio_dir, exist_ok=True)

        self._build_ui()
        self._load_stylesheet()
        self.refresh_table()
        try:
            apply_conlang_to_fields(self, 12)
        except Exception as exc:
            print(f"[font] lexicon page: {exc}")

    def _load_stylesheet(self):
        style_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "style", "lexicon_page.qss")
        if os.path.exists(style_path):
            with open(style_path, "r", encoding="utf-8") as f:
                self.setStyleSheet(f.read())

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top_bar = QWidget()
        top_bar.setObjectName("LexTopBar")
        top = QHBoxLayout(top_bar)
        top.setContentsMargins(20, 12, 20, 12)
        top.setSpacing(12)

        lbl = QLabel("Lexicon")
        lbl.setObjectName("LexTitle")
        top.addWidget(lbl)
        top.addSpacing(12)

        btn_add = QPushButton("+ Add Entry")
        set_role(btn_add, "primary")
        btn_add.clicked.connect(self._add_entry)
        top.addWidget(btn_add)

        btn_edit = QPushButton("Edit")
        set_role(btn_edit, "primary")
        btn_edit.clicked.connect(self._edit_entry)
        top.addWidget(btn_edit)

        btn_delete = QPushButton("Delete")
        set_role(btn_delete, "danger")
        btn_delete.setObjectName("LexDelete")
        btn_delete.clicked.connect(self._delete_entry)
        top.addWidget(btn_delete)

        top.addStretch()

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search headword, meaning, IPA...")
        self.search_input.setFixedWidth(260)
        self.search_input.textChanged.connect(self._on_search)
        top.addWidget(self.search_input)
        root.addWidget(top_bar)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(20, 16, 20, 16)
        body_layout.setSpacing(12)
        self.table = QTableWidget()
        try:
            install_conlang_delegate(self.table, 16)
        except Exception as exc:
            print(f"[font] lexicon table: {exc}")
        self.table.setObjectName("LexTable")
        self.table.setColumnCount(9)
        self.table.setHorizontalHeaderLabels(
            ["Headword", "Image", "IPA", "POS", "Meaning", "English", "Audio", "Description", "ID"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setColumnHidden(COL_ID, True)
        self.table.setWordWrap(True)
        self.table.setIconSize(QSize(THUMB_SIZE, THUMB_SIZE))
        # every column can be dragged to any width; the last one (Description) fills what is left
        make_columns_resizable(self.table, widths=[120, 64, 100, 80, 160, 160, 130, 140, 0])
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.cellClicked.connect(self._on_cell_clicked)
        body_layout.addWidget(self.table, stretch=1)

        self.lbl_count = QLabel("0 entries")
        self.lbl_count.setObjectName("LexCount")
        body_layout.addWidget(self.lbl_count)
        root.addWidget(body, stretch=1)

    def refresh_table(self):
        entries = (
            self.lexicon_repo.search(self.language_id, self._current_query)
            if self._current_query
            else self.lexicon_repo.get_all_entries(self.language_id)
        )
        self.table.setRowCount(len(entries))
        any_image = False
        for row, entry in enumerate(entries):
            self.table.setItem(row, COL_HEADWORD, QTableWidgetItem(entry.get("headword", "")))
            image_item = QTableWidgetItem()
            image_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            pix = thumbnail(self.data_dir, entry.get("image_path") or "", THUMB_SIZE)
            if pix is not None:
                image_item.setData(Qt.ItemDataRole.UserRole, resolve_path(self.data_dir, entry.get("image_path") or ""))
                image_item.setIcon(QIcon(pix))
                image_item.setToolTip("Click to enlarge")
                any_image = True
            self.table.setItem(row, COL_IMAGE, image_item)
            self.table.setItem(row, COL_IPA, QTableWidgetItem(entry.get("ipa_reading", "")))
            self.table.setItem(row, COL_POS, QTableWidgetItem(entry.get("part_of_speech", "")))
            self.table.setItem(row, COL_MEANING, QTableWidgetItem(entry.get("meaning", "")))
            self.table.setItem(row, COL_ENGLISH, QTableWidgetItem(entry.get("english_translation", "")))

            variants = entry.get("audio_variants", [])
            variant_text = f"{len(variants)} recording(s)"
            if variants:
                ipas = [v.get("ipa_reading", "") for v in variants if v.get("ipa_reading")]
                if ipas:
                    variant_text += ": " + " \u00b7 ".join(ipas)
            self.table.setItem(row, COL_AUDIO, QTableWidgetItem(variant_text))

            self.table.setItem(row, COL_DESCRIPTION, QTableWidgetItem(entry.get("description", "")))
            self.table.setItem(row, COL_ID, QTableWidgetItem(entry.get("id", "")))
        # rows are taller only when there are pictures to show
        self.table.verticalHeader().setDefaultSectionSize(ROW_WITH_IMAGE if any_image else 30)
        for row in range(len(entries)):
            self.table.setRowHeight(row, ROW_WITH_IMAGE if any_image else 30)
        self.lbl_count.setText(f"{len(entries)} entries")

    def _on_search(self, text: str):
        self._current_query = text
        self.refresh_table()

    def _selected_id(self) -> Optional[str]:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.table.item(rows[0].row(), COL_ID).text()

    def _selected_entry(self) -> Optional[dict]:
        entry_id = self._selected_id()
        if not entry_id:
            return None
        entries = self.lexicon_repo.get_all_entries(self.language_id)
        for e in entries:
            if e["id"] == entry_id:
                return e
        return None

    def _on_double_click(self, row: int, column: int):
        if column == COL_IMAGE and self._image_path_of_row(row):
            return                                   # the picture opens on the single click
        self.table.selectRow(row)
        self._edit_entry()

    def _on_cell_clicked(self, row: int, column: int):
        if column != COL_IMAGE:
            return
        path = self._image_path_of_row(row)
        if path:
            head = self.table.item(row, COL_HEADWORD).text()
            ImagePreviewDialog(head, path, self).exec()

    def _image_path_of_row(self, row: int) -> str:
        item = self.table.item(row, COL_IMAGE)
        path = item.data(Qt.ItemDataRole.UserRole) if item is not None else ""
        return path if path and os.path.exists(path) else ""

    def _add_entry(self):
        if add_entry_via_dialog(self, self.lexicon_repo, self.language_id, self.audio_dir, self.data_dir):
            self.refresh_table()

    def _edit_entry(self):
        entry = self._selected_entry()
        if not entry:
            QMessageBox.information(self, "No selection", "Select a row to edit.")
            return
        dlg = _EntryDialog(self, data=entry, base_audio_dir=self.audio_dir, data_dir=self.data_dir)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            self.lexicon_repo.update_entry(
                entry["id"],
                headword=data["headword"],
                meaning=data["meaning"],
                ipa_reading=data["ipa_reading"],
                part_of_speech=data["part_of_speech"],
                english_translation=data.get("english_translation", ""),
                description=data.get("description", ""),
                image_path=data.get("image_path", ""),
            )
            dlg.finish_images()
            if (entry.get("image_path") or "") != data.get("image_path", ""):
                delete_image_file(self.data_dir, entry.get("image_path") or "")       # the old picture is replaced
            existing = {v["id"]: v for v in entry.get("audio_variants", []) if v.get("id")}
            kept_ids = set()
            for variant in data.get("audio_variants", []):
                vid = variant.get("id")
                if vid and vid in existing:
                    self.lexicon_repo.update_entry_audio(
                        vid,
                        variant_label=variant.get("variant_label", ""),
                        ipa_reading=variant.get("ipa_reading", ""),
                        audio_path=variant.get("audio_path", ""),
                    )
                    kept_ids.add(vid)
                else:
                    self.lexicon_repo.add_entry_audio(
                        entry["id"],
                        audio_path=variant.get("audio_path", ""),
                        ipa_reading=variant.get("ipa_reading", ""),
                        variant_label=variant.get("variant_label", ""),
                    )
            for vid in existing:
                if vid not in kept_ids:
                    self.lexicon_repo.delete_entry_audio(vid)
            self.refresh_table()

    def _delete_entry(self):
        entry_id = self._selected_id()
        if not entry_id:
            QMessageBox.information(self, "No selection", "Select a row to delete.")
            return
        res = QMessageBox.question(
            self, "Confirm Delete",
            "Delete this lexicon entry? This also removes all its audio.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if res == QMessageBox.StandardButton.Yes:
            entry = self._selected_entry()
            self.lexicon_repo.delete_entry(entry_id)
            if entry:
                delete_image_file(self.data_dir, entry.get("image_path") or "")
            self.refresh_table()
