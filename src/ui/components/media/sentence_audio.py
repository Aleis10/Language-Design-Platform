import os
from dataclasses import dataclass
from typing import List

from PySide6.QtCore import QObject, QTimer, QUrl, Signal

WORD_PAUSE_MS = 250
GLYPH_PAUSE_MS = 40


@dataclass
class Clip:
    path: str
    word: int          # index in translation
    pause: int = WORD_PAUSE_MS


def _resolve(data_dir, kind, path):    # existing file only
    if not path:
        return ""
    full = path if os.path.isabs(path) else os.path.join(data_dir, "audio", kind, path)
    return full if os.path.isfile(full) else ""


def build_playlist(words, lexicon_repo, glyphs, mapping, data_dir):    # recordings, then glyphs
    by_id = {g["id"]: _resolve(data_dir, "glyphs", g.get("audio_path")) for g in glyphs}
    by_char = {chr(code): by_id.get(gid, "") for gid, code in mapping.items()}
    clips: List[Clip] = []
    missing: List[str] = []

    for index, w in enumerate(words):
        if w.status in ("punct", "number", "dropped") or not w.form:
            continue
        entry = w.entry or {}
        unchanged = bool(entry) and w.form == w.stem
        if unchanged:
            paths = [_resolve(data_dir, "lexicon", a.get("audio_path"))
                     for a in lexicon_repo.get_entry_audio(entry["id"])]
            recording = next((p for p in paths if p), "")
            if recording:
                clips.append(Clip(recording, index))
                continue

        sounds = [by_char.get(c, "") for c in w.form if not c.isspace()]
        found = [p for p in sounds if p]
        complete = bool(sounds) and len(found) == len(sounds)
        if not found and unchanged and by_id.get(entry.get("glyph_id")):
            found, complete = [by_id[entry["glyph_id"]]], True
        clips.extend(Clip(p, index, GLYPH_PAUSE_MS) for p in found)
        if found:
            clips[-1].pause = WORD_PAUSE_MS
        if not complete:
            missing.append(w.english)
    return clips, missing


class SentencePlayer(QObject):    # plays clips in order
    word_started = Signal(int)
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._clips: List[Clip] = []
        self._pos = 0
        self._player = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._next)

    @property
    def playing(self):
        return bool(self._clips)

    def _ensure_player(self):
        if self._player is None:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            self._player = QMediaPlayer(self)
            self._output = QAudioOutput(self)
            self._player.setAudioOutput(self._output)
            self._player.mediaStatusChanged.connect(self._on_status)
            self._player.errorOccurred.connect(lambda *_: self._advance())

    def play(self, clips):
        self.stop()
        self._ensure_player()
        self._clips, self._pos = list(clips), 0
        self._next()

    def stop(self):
        was_playing, self._clips = self.playing, []
        self._timer.stop()
        if self._player is not None:
            self._player.stop()
        if was_playing:
            self.finished.emit()

    def _next(self):
        if not self._clips:
            return
        if self._pos >= len(self._clips):
            self.stop()
            return
        clip = self._clips[self._pos]
        self.word_started.emit(clip.word)
        self._player.setSource(QUrl())    # allows repeated clips
        self._player.setSource(QUrl.fromLocalFile(clip.path))
        self._player.play()

    def _on_status(self, status):
        from PySide6.QtMultimedia import QMediaPlayer
        if status in (QMediaPlayer.MediaStatus.EndOfMedia, QMediaPlayer.MediaStatus.InvalidMedia):
            self._advance()

    def _advance(self):
        if self._clips and not self._timer.isActive():
            pause = self._clips[self._pos].pause
            self._pos += 1
            self._timer.start(pause)
