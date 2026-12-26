"""Transcribe & Translate page.

    speak or type English  ->  (Whisper)  ->  English text  ->  translation engine  ->  conlang words

* Speech to text needs `pip install faster-whisper`; typing always works.
* The word table shows what each English word matched and how it was inflected. Double-click an
  ambiguous word to pick another entry; double-click an unknown word to add it to the lexicon.
* Words currently come out in English word order (word order is a later engine step).
"""
import os
import tempfile
import time
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QApplication,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from database.glyph_db import GlyphRepository
from database.transcribe_db import DEFAULTS
from digital_keyboard import install_conlang_delegate, load_font_mapping, track_conlang_widget
from translation import TranslationEngine
from translation.speech import WhisperBackend
from ui.components.dialogs.voice_style_dialog import VoiceStyleDialog
from ui.components.media.sentence_audio import (
    DEFAULT_VOICE, SentencePlayer, build_playlist, render_sentence,
)
from ui.components.shared.check_style import check_style
from ui.components.shared.tool_icons import asset_icon

from .lexicon_page import add_entry_via_dialog

from ui.components.shared.button_styles import set_role
from ui.components.shared.table_utils import make_columns_resizable
from ui.components.shared.styles import apply_page_style

UNKNOWN_CHOICES = [("Show as [word]", "bracket"), ("Keep the English word", "keep"), ("Leave it out", "skip")]

# Whisper model used for speech to text (downloaded on first use, then works offline)
WHISPER_MODEL = "base.en"


class MicRecorder(QObject):
    """Records the microphone to a temporary WAV file (same Qt classes as the glyph audio widget)."""

    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._path = ""
        self._active = False
        self.recorder = None
        self.reason = ""
        try:
            from PySide6.QtMultimedia import QAudioInput, QMediaCaptureSession, QMediaFormat, QMediaRecorder
            self._session = QMediaCaptureSession(self)
            self._input = QAudioInput(self)
            self._session.setAudioInput(self._input)
            self.recorder = QMediaRecorder(self)
            self._session.setRecorder(self.recorder)
            fmt = QMediaFormat()
            fmt.setFileFormat(QMediaFormat.FileFormat.Wave)
            fmt.setAudioCodec(QMediaFormat.AudioCodec.Wave)
            self.recorder.setMediaFormat(fmt)
            self.recorder.recorderStateChanged.connect(self._on_state)
            self.recorder.errorOccurred.connect(self._on_error)
        except Exception as exc:                       # no multimedia backend
            self.recorder = None
            self.reason = str(exc)

    def available(self) -> bool:
        if self.recorder is None:
            return False
        try:
            from PySide6.QtMultimedia import QMediaDevices
            return bool(QMediaDevices.audioInputs())
        except Exception:
            return False

    def start(self) -> None:
        self._path = os.path.join(tempfile.gettempdir(), f"transcribe_{int(time.time())}.wav")
        self.recorder.setOutputLocation(QUrl.fromLocalFile(self._path))
        self._active = True
        self.recorder.record()

    def stop(self) -> None:
        if self.recorder is not None:
            self.recorder.stop()

    def _on_state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaRecorder
        if state == QMediaRecorder.RecorderState.StoppedState and self._active:
            self._active = False
            self.finished.emit(self._path)

    def _on_error(self, _error, message: str) -> None:
        self._active = False
        self.failed.emit(message or "Recording failed.")


class _SpeechWorker(QThread):
    """Runs Whisper off the UI thread."""

    done = Signal(str)
    failed = Signal(str)

    def __init__(self, backend, path: str, model: str, delete_after: bool, parent=None):
        super().__init__(parent)
        self.backend, self.path, self.model, self.delete_after = backend, path, model, delete_after

    def run(self) -> None:
        try:
            self.done.emit(self.backend.transcribe(self.path, self.model))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if self.delete_after:
                try:
                    os.remove(self.path)
                except OSError:
                    pass


class _ChooseEntryDialog(QDialog):
    def __init__(self, english: str, candidates, current_entry, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Choose a word for \u201c{english}\u201d")
        self.setMinimumWidth(480)
        self._candidates = list(candidates)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Several lexicon entries match. Pick the one you mean:"))
        self.list = QListWidget()
        install_conlang_delegate(self.list, 16)
        for c in self._candidates:
            e = c.entry
            tag = "   (current)" if e is current_entry else ""
            pos = f"  [{e.get('part_of_speech')}]" if e.get("part_of_speech") else ""
            item = QListWidgetItem(f"{e.get('headword', '')}{pos}   {e.get('meaning', '')}{tag}")
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        layout.addWidget(self.list)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("Cancel")
        set_role(cancel, "neutral")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Use this word")
        set_role(ok, "success")
        ok.setObjectName("TrPrimary")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        layout.addLayout(row)

    def selected(self):
        row = self.list.currentRow()
        return self._candidates[row] if 0 <= row < len(self._candidates) else None


class _SettingsDialog(QDialog):
    def __init__(self, settings: Dict[str, Any], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Transcribe settings")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.ignore = QLineEdit(", ".join(settings.get("ignore_words", [])))
        self.ignore.setPlaceholderText("the, a, an")
        form.addRow("Skip English words:", self.ignore)
        hint = QLabel("Words your language does not have. They are dropped unless the lexicon has an entry for them.")
        hint.setObjectName("TrHint")
        hint.setWordWrap(True)
        form.addRow("", hint)

        self.unknown = QComboBox()
        for label, value in UNKNOWN_CHOICES:
            self.unknown.addItem(label, value)
        self.unknown.setCurrentIndex(max(0, self.unknown.findData(settings.get("unknown", "bracket"))))
        form.addRow("Words not in lexicon:", self.unknown)

        layout.addLayout(form)

        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("Cancel")
        set_role(cancel, "neutral")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        set_role(save, "success")
        save.setObjectName("TrPrimary")
        save.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(save)
        layout.addLayout(row)

    def values(self) -> Dict[str, Any]:
        words = [w.strip() for w in self.ignore.text().replace(";", ",").split(",") if w.strip()]
        return {
            "ignore_words": words,
            "unknown": self.unknown.currentData(),
        }


class TranscribePage(QWidget):
    COLUMNS = ["English", "Conlang", "Gloss", "Via", "Status"]

    def __init__(self, lexicon_repo, grammar_repo, settings_repo, language_id: str,
                 session_dir: str = "", parent=None):
        super().__init__(parent)
        self.lexicon_repo = lexicon_repo
        self.grammar_repo = grammar_repo
        self.settings_repo = settings_repo
        self.language_id = language_id
        self.data_dir = session_dir or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "data")
        self.audio_dir = os.path.join(self.data_dir, "audio", "lexicon")

        self._engine: Optional[TranslationEngine] = None
        self.last_translation = None
        self._row_to_word: List[int] = []
        self._player = SentencePlayer(self)
        self._player.word_started.connect(self._highlight_word)
        self._player.finished.connect(self._on_playback_finished)

        self.speech = WhisperBackend()
        self._mic: Optional[MicRecorder] = None
        self._worker: Optional[_SpeechWorker] = None
        self._recording = False
        self._rec_started = 0.0
        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(500)
        self._rec_timer.timeout.connect(self._tick_recording)

        self._build_ui()
        apply_page_style(self, __file__, "transcribe_page.qss")
        self._refresh_info()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top_bar = QWidget()
        top_bar.setObjectName("TrTopBar")
        top = QHBoxLayout(top_bar)
        top.setContentsMargins(20, 12, 20, 12)
        top.setSpacing(12)
        title = QLabel("Transcribe & Translate")
        title.setObjectName("TrTitle")
        top.addWidget(title)
        top.addSpacing(12)
        self.btn_record = QPushButton()
        self.btn_record.setObjectName("TrRecord")
        self.btn_record.setIcon(asset_icon("record.svg"))
        self.btn_record.setIconSize(QSize(22, 22))
        self.btn_record.setFixedSize(36, 36)
        self.btn_record.setToolTip("Record speech (English). Click again to stop.")
        self.btn_record.setProperty("recording", False)
        self.btn_record.clicked.connect(self._toggle_record)
        top.addWidget(self.btn_record)
        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("TrStatus")
        top.addWidget(self.lbl_status, stretch=1)
        btn_settings = QPushButton("Settings")
        set_role(btn_settings, "neutral")
        btn_settings.clicked.connect(self._open_settings)
        top.addWidget(btn_settings)
        root.addWidget(top_bar)

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)

        lay.addWidget(self._section("English"))
        self.input_text = QPlainTextEdit()
        self.input_text.setPlaceholderText("Type English here, or press the record button and speak.   Ctrl+Enter translates.")
        self.input_text.setFixedHeight(84)
        track_conlang_widget(self.input_text, 12)    # glyph font
        lay.addWidget(self.input_text)
        QShortcut(QKeySequence("Ctrl+Return"), self.input_text, activated=self._on_translate_clicked)
        QShortcut(QKeySequence("Ctrl+Enter"), self.input_text, activated=self._on_translate_clicked)

        row = QHBoxLayout()
        self.btn_translate = QPushButton("Translate")
        set_role(self.btn_translate, "primary")
        self.btn_translate.setObjectName("TrPrimary")
        self.btn_translate.clicked.connect(self._on_translate_clicked)
        row.addWidget(self.btn_translate)
        btn_clear = QPushButton("Clear")
        set_role(btn_clear, "neutral")
        btn_clear.clicked.connect(self._clear)
        row.addWidget(btn_clear)
        row.addStretch()
        self.lbl_info = QLabel("")
        self.lbl_info.setObjectName("TrHint")
        row.addWidget(self.lbl_info)
        lay.addLayout(row)

        lay.addWidget(self._section("Conlang"))
        self.output_text = QPlainTextEdit()
        self.output_text.setReadOnly(True)
        self.output_text.setFixedHeight(84)
        track_conlang_widget(self.output_text, 20)
        lay.addWidget(self.output_text)
        self.lbl_gloss = QLabel("")
        self.lbl_gloss.setObjectName("TrGloss")
        self.lbl_gloss.setWordWrap(True)
        self.lbl_gloss.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.lbl_gloss)

        copy_row = QHBoxLayout()
        self.btn_play = QPushButton("Play")
        set_role(self.btn_play, "primary")
        self.btn_play.clicked.connect(self._toggle_play)
        copy_row.addWidget(self.btn_play)
        btn_voice = QPushButton("Voice Style")
        set_role(btn_voice, "neutral")
        btn_voice.clicked.connect(self._open_voice_style)
        copy_row.addWidget(btn_voice)
        self.check_spelling = QCheckBox("Glyph spelling")
        self.check_spelling.setStyleSheet(check_style("#ffffff"))
        self.check_spelling.setChecked(bool(self._voice_setting("glyph_spelling", True)))
        self.check_spelling.toggled.connect(lambda on: self._save_voice_setting("glyph_spelling", on))
        copy_row.addWidget(self.check_spelling)
        btn_copy = QPushButton("Copy conlang text")
        set_role(btn_copy, "neutral")
        btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.output_text.toPlainText()))
        copy_row.addWidget(btn_copy)
        btn_copy_gloss = QPushButton("Copy gloss")
        set_role(btn_copy_gloss, "neutral")
        btn_copy_gloss.clicked.connect(lambda: QApplication.clipboard().setText(self.lbl_gloss.text()))
        copy_row.addWidget(btn_copy_gloss)
        copy_row.addStretch()
        lay.addLayout(copy_row)

        lay.addWidget(self._section("Word by word"))
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setObjectName("TrTable")
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        make_columns_resizable(self.table, widths=[190, 190, 230, 150, 140])     # every column can be dragged
        install_conlang_delegate(self.table, 16)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._act_on_row(r))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)
        lay.addWidget(self.table, stretch=1)

        hint = QLabel("Double-click an ambiguous word to choose another entry, or an unknown word to add it to the lexicon.")
        hint.setObjectName("TrHint")
        lay.addWidget(hint)
        root.addWidget(body, stretch=1)

    def _section(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("TrSection")
        return lbl

    # ------------------------------------------------------------ helpers
    def _set_status(self, text: str) -> None:
        self.lbl_status.setText(text)

    def _settings(self) -> Dict[str, Any]:
        if self.settings_repo is None:
            return {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
        return self.settings_repo.get_all(self.language_id)

    def _make_engine(self) -> TranslationEngine:
        s = self._settings()
        return TranslationEngine.from_repos(
            self.lexicon_repo, self.grammar_repo, self.language_id,
            unknown=s.get("unknown", "bracket"), ignore=s.get("ignore_words", []),
        )

    def _refresh_info(self) -> None:
        try:
            n_words = len(self.lexicon_repo.get_all_entries(self.language_id))
            n_rules = len(self.grammar_repo.get_rules(self.language_id))
            n_grids = len(self.grammar_repo.get_paradigms(self.language_id))
        except Exception:
            self.lbl_info.setText("")
            return
        self.lbl_info.setText(f"{n_words} lexicon entries \u00B7 {n_rules} rules \u00B7 {n_grids} grids")
        if n_words == 0:
            self._set_status("Your lexicon is empty. Add words on the Lexicon page first.")

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_info()

    # ---------------------------------------------------------- translate
    def _on_translate_clicked(self) -> None:
        self.translate_text(self.input_text.toPlainText())

    def translate_text(self, text: str):
        text = (text or "").strip()
        if not text:
            self._clear_output()
            return None
        try:
            self._engine = self._make_engine()
            self.last_translation = self._engine.translate(text)
        except Exception as exc:
            QMessageBox.warning(self, "Translation failed", str(exc))
            return None
        self._render()
        return self.last_translation

    def _clear(self) -> None:
        self.input_text.clear()
        self._clear_output()

    def _clear_output(self) -> None:
        self._player.stop()
        self.last_translation = None
        self._row_to_word = []
        self.output_text.setPlainText("")
        self.lbl_gloss.setText("")
        self.table.setRowCount(0)

    def _voice_setting(self, key, default):
        if self.settings_repo is None:
            return default
        return self.settings_repo.get_all(self.language_id).get(key, default)

    def _save_voice_setting(self, key, value) -> None:
        self._player.stop()
        if self.settings_repo is not None:
            self.settings_repo.set_many(self.language_id, {key: value})

    def _toggle_play(self) -> None:
        if self._player.playing:
            self._player.stop()
            return
        self._play_sentence(self._voice_setting("voice", DEFAULT_VOICE))

    def _play_sentence(self, voice) -> None:
        self._player.stop()
        if self.last_translation is None and self.translate_text(self.input_text.toPlainText()) is None:
            return
        glyphs = GlyphRepository(self.lexicon_repo.db_manager).get_all_glyphs(self.language_id)
        clips, missing = build_playlist(self.last_translation.words, self.lexicon_repo, glyphs,
                                        load_font_mapping(self.data_dir), self.data_dir,
                                        self.check_spelling.isChecked())
        self.lbl_status.setText("No sound for: " + ", ".join(dict.fromkeys(missing)) if missing else "")
        try:
            path, starts = render_sentence(clips, voice)
        except ImportError:
            self.lbl_status.setText("Install pedalboard to play audio.")
            return
        except Exception as exc:    # bad audio file
            self.lbl_status.setText(f"Could not play audio: {exc}")
            return
        if path:
            self.btn_play.setText("Stop")
            self._player.play(path, starts)

    def _open_voice_style(self) -> None:
        dialog = VoiceStyleDialog(self._voice_setting("voice", DEFAULT_VOICE),
                                  self.check_spelling.isChecked(), self._play_sentence, self)
        accepted = dialog.exec()
        self._player.stop()
        if accepted:
            self._save_voice_setting("voice", dialog.values())

    def _highlight_word(self, index: int) -> None:    # mark spoken word
        text = self.output_text.toPlainText()
        end = 0
        for i, w in enumerate(self.last_translation.words[:index + 1]):
            if not w.form or w.status == "dropped":
                continue
            start = text.find(w.form, end)
            if start < 0:
                return
            end = start + len(w.form)
        mark = QTextEdit.ExtraSelection()
        mark.format = QTextCharFormat()
        mark.format.setBackground(QColor("#ffe08a"))
        mark.cursor = QTextCursor(self.output_text.document())
        mark.cursor.setPosition(start)
        mark.cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.output_text.setExtraSelections([mark])

    def _on_playback_finished(self) -> None:
        self.btn_play.setText("Play")
        self.output_text.setExtraSelections([])

    def hideEvent(self, event) -> None:    # stop when leaving
        self._player.stop()
        super().hideEvent(event)

    @staticmethod
    def _via(word) -> str:
        if word.source == "stem":
            return ""
        kind, _, name = word.source.partition(":")
        return f"grid: {name}" if kind == "grid" else name

    @staticmethod
    def _status(word) -> str:
        if word.status == "unknown":
            return "not in lexicon"
        if word.status == "dropped":
            return "skipped"
        parts = []
        if word.status == "ambiguous":
            parts.append(f"ambiguous ({len(word.alternatives) + 1})")
        elif word.alternatives:
            parts.append("other entries")
        if word.missing:
            parts.append("no rule for " + ", ".join(word.missing))
        return "; ".join(parts)

    def _render(self) -> None:
        self._player.stop()
        t = self.last_translation
        self.output_text.setPlainText(t.conlang_text)
        self.lbl_gloss.setText(t.gloss_text)
        self._row_to_word = [i for i, w in enumerate(t.words) if w.status not in ("punct", "number")]
        self.table.setRowCount(len(self._row_to_word))
        for row, wi in enumerate(self._row_to_word):
            w = t.words[wi]
            cells = [w.english, w.form or "\u2014", w.gloss, self._via(w), self._status(w)]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if w.status == "ambiguous" or w.missing:
                    item.setBackground(QBrush(QColor("#fff4d6")))
                elif w.status == "unknown":
                    item.setBackground(QBrush(QColor("#fde2e1")))
                elif w.status == "dropped":
                    item.setForeground(QBrush(QColor("#999999")))
                if w.notes:
                    item.setToolTip("\n".join(w.notes))
                self.table.setItem(row, col, item)
        self._refresh_info()

    # ---------------------------------------------------- word actions
    def _word_at_row(self, row: int):
        if self.last_translation is None or not (0 <= row < len(self._row_to_word)):
            return None, -1
        wi = self._row_to_word[row]
        return self.last_translation.words[wi], wi

    def _act_on_row(self, row: int) -> None:
        w, wi = self._word_at_row(row)
        if w is None:
            return
        if w.status == "unknown":
            self.add_to_lexicon(wi)
        elif w.entry is not None and w.alternatives:
            self.choose_entry(wi)

    def _row_menu(self, pos) -> None:
        w, wi = self._word_at_row(self.table.rowAt(pos.y()))
        if w is None:
            return
        menu = QMenu(self)
        if w.entry is not None and w.alternatives:
            menu.addAction("Choose another entry\u2026", lambda: self.choose_entry(wi))
        if w.status == "unknown":
            menu.addAction("Add to lexicon\u2026", lambda: self.add_to_lexicon(wi))
        if not menu.isEmpty():
            menu.exec(self.table.viewport().mapToGlobal(pos))

    def choose_entry(self, word_index: int, candidate=None) -> None:
        """Re-do one word with a different lexicon entry (asks the user unless `candidate` is given)."""
        w = self.last_translation.words[word_index]
        if candidate is None:
            cands = ([w.chosen] if w.chosen else []) + list(w.alternatives)
            dlg = _ChooseEntryDialog(w.english, cands, w.entry, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            candidate = dlg.selected()
        if candidate is None or candidate.entry is w.entry:
            return
        self.last_translation = self._engine.with_choice(self.last_translation, word_index, candidate)
        self._render()

    def add_to_lexicon(self, word_index: int) -> None:
        w = self.last_translation.words[word_index]
        if add_entry_via_dialog(self, self.lexicon_repo, self.language_id, self.audio_dir, self.data_dir,
                                english=w.english.lower()):
            self.translate_text(self.input_text.toPlainText())

    # ------------------------------------------------------------ settings
    def _open_settings(self) -> None:
        if self.settings_repo is None:
            return
        dlg = _SettingsDialog(self._settings(), self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.settings_repo.set_many(self.language_id, dlg.values())
            if self.last_translation is not None:
                self.translate_text(self.input_text.toPlainText())

    # --------------------------------------------------------------- speech
    def _need_speech(self) -> bool:
        if self.speech.available():
            return True
        QMessageBox.information(
            self, "Speech to text not installed",
            "Speech to text uses Whisper through faster-whisper.\n\nInstall it with:\n\n    pip install faster-whisper\n\n"
            "You can still type English and translate it.")
        return False

    def _busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _set_record_button(self, recording: bool) -> None:
        self.btn_record.setIcon(asset_icon("record_stop.svg" if recording else "record.svg"))
        self.btn_record.setProperty("recording", recording)
        self.btn_record.setToolTip("Stop recording" if recording else "Record speech (English). Click again to stop.")
        self.btn_record.style().unpolish(self.btn_record)   # re-apply the stylesheet for the new property
        self.btn_record.style().polish(self.btn_record)

    def _toggle_record(self) -> None:
        if self._recording:
            self._mic.stop()
            self.btn_record.setEnabled(False)
            self._set_status("Finishing recording\u2026")
            return
        if not self._need_speech() or self._busy():
            return
        if self._mic is None:
            self._mic = MicRecorder(self)
            self._mic.finished.connect(self._on_recording_finished)
            self._mic.failed.connect(self._on_recording_failed)
        if not self._mic.available():
            QMessageBox.warning(self, "No microphone", "No microphone or audio backend was found." +
                                (f"\n\n{self._mic.reason}" if self._mic.reason else ""))
            return
        self._mic.start()
        self._recording = True
        self._rec_started = time.time()
        self._set_record_button(True)
        self._rec_timer.start()
        self._tick_recording()

    def _tick_recording(self) -> None:
        secs = int(time.time() - self._rec_started)
        self._set_status(f"Recording\u2026 {secs // 60}:{secs % 60:02d}   (click the red button to stop)")

    def _reset_record_button(self) -> None:
        self._recording = False
        self._rec_timer.stop()
        self._set_record_button(False)
        self.btn_record.setEnabled(True)

    def _on_recording_finished(self, path: str) -> None:
        self._reset_record_button()
        self._start_transcription(path)

    def _on_recording_failed(self, message: str) -> None:
        self._reset_record_button()
        self._set_status("")
        QMessageBox.warning(self, "Recording failed", message)

    def _start_transcription(self, path: str) -> None:
        self._set_status(f"Transcribing with {WHISPER_MODEL}\u2026 (the first run downloads the model)")
        self.btn_record.setEnabled(False)
        self._worker = _SpeechWorker(self.speech, path, WHISPER_MODEL, True, self)
        self._worker.done.connect(self._on_transcribed)
        self._worker.failed.connect(self._on_transcribe_failed)
        self._worker.finished.connect(lambda: self.btn_record.setEnabled(True))
        self._worker.start()

    def _on_transcribed(self, text: str) -> None:
        text = text.strip()
        if not text:
            self._set_status("No speech was detected.")
            return
        existing = self.input_text.toPlainText().strip()
        full = f"{existing} {text}" if existing else text      # add to what is already typed
        self.input_text.setPlainText(full)
        self.translate_text(full)
        self._set_status("Transcribed and translated. Check the English if a word looks wrong.")

    def _on_transcribe_failed(self, message: str) -> None:
        self._set_status("")
        QMessageBox.warning(self, "Transcription failed", message)

    def shutdown(self) -> None:
        # stop background work; call before the page is destroyed
        if self._recording and self._mic is not None:
            self._mic.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(5000)
