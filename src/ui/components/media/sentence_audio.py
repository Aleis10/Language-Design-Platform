import os
import tempfile
from dataclasses import dataclass
from typing import List

from PySide6.QtCore import QObject, QTimer, QUrl, Signal

RATE = 44100
DEFAULT_VOICE = {"speed": 1.0, "pitch": 0, "volume": 0, "word_pause": 0.15, "glyph_pause": 0.04,
                 "trim": True, "even": True}


@dataclass
class Clip:
    path: str
    word: int          # index in translation
    joined: bool = False    # same word follows


def _resolve(data_dir, kind, path):    # existing file only
    if not path:
        return ""
    full = path if os.path.isabs(path) else os.path.join(data_dir, "audio", kind, path)
    return full if os.path.isfile(full) else ""


def build_playlist(words, lexicon_repo, glyphs, mapping, data_dir, spelling=True):    # choose clips
    by_id = {g["id"]: _resolve(data_dir, "glyphs", g.get("audio_path")) for g in glyphs}
    by_char = {chr(code): by_id.get(gid, "") for gid, code in mapping.items()}
    clips: List[Clip] = []
    missing: List[str] = []

    for index, w in enumerate(words):
        if w.status in ("punct", "number", "dropped") or not w.form:
            continue
        entry = w.entry or {}
        unchanged = bool(entry) and w.form == w.stem
        if unchanged or (entry and not spelling):
            paths = [_resolve(data_dir, "lexicon", a.get("audio_path"))
                     for a in lexicon_repo.get_entry_audio(entry["id"])]
            recording = next((p for p in paths if p), "")
            if recording:
                clips.append(Clip(recording, index))
                continue

        if not spelling:
            missing.append(w.english)
            continue

        sounds = [by_char.get(c, "") for c in w.form if not c.isspace()]
        found = [p for p in sounds if p]
        complete = bool(sounds) and len(found) == len(sounds)
        if not found and unchanged and by_id.get(entry.get("glyph_id")):
            found, complete = [by_id[entry["glyph_id"]]], True
        clips.extend(Clip(p, index, True) for p in found)
        if found:
            clips[-1].joined = False
        if not complete:
            missing.append(w.english)
    return clips, missing


def _trim(x):    # cut quiet edges
    import numpy as np
    size = RATE // 50
    if len(x) < size * 3:
        return x
    level = np.array([x[i:i + size].std() for i in range(0, len(x) - size + 1, size)])
    loud = np.nonzero(level > max(np.percentile(level, 10) * 3, level.max() * 0.1))[0]
    if not len(loud):
        return x
    return x[max(0, loud[0] * size - size):(loud[-1] + 2) * size]


def _load(path, voice):    # clean mono clip
    import numpy as np
    from pedalboard import HighpassFilter, Pedalboard
    from pedalboard.io import AudioFile
    with AudioFile(path).resampled_to(RATE) as f:
        x = f.read(int(f.duration * RATE) + RATE).mean(axis=0)
    if not len(x):
        return x
    x = Pedalboard([HighpassFilter(70)])((x - x.mean()).astype(np.float32), RATE)
    if voice["trim"]:
        x = _trim(x)
    if voice["even"] and len(x):
        rms, peak = float(np.sqrt(np.mean(x ** 2))), float(np.abs(x).max())
        if peak > 0:
            x = x * min(0.1 / rms, 0.95 / peak, 40.0)
    fade = min(len(x) // 2, RATE // 200)
    if fade:    # avoids joint clicks
        ramp = np.linspace(0, 1, fade, dtype=np.float32)
        x[:fade] *= ramp
        x[-fade:] *= ramp[::-1]
    return x


def render_sentence(clips, voice):    # join and style
    import numpy as np
    from pedalboard import time_stretch
    from pedalboard.io import AudioFile
    voice = {**DEFAULT_VOICE, **voice}
    parts, starts, length = [], [], 0
    for clip in clips:
        x = _load(clip.path, voice)
        if not len(x):
            continue
        starts.append((length / RATE, clip.word))
        gap = np.zeros(int(RATE * voice["glyph_pause" if clip.joined else "word_pause"]), dtype=np.float32)
        parts += [x, gap]
        length += len(x) + len(gap)
    if not parts:
        return "", []
    audio = np.concatenate(parts).astype(np.float32)
    speed, pitch = float(voice["speed"]), float(voice["pitch"])
    if speed != 1.0 or pitch:
        audio = time_stretch(audio, RATE, stretch_factor=speed, pitch_shift_in_semitones=pitch).reshape(-1)
    audio = audio * 10 ** (voice["volume"] / 20)
    loud = np.abs(audio) > 0.9    # soft limit peaks
    audio[loud] = np.sign(audio[loud]) * (0.9 + 0.1 * np.tanh((np.abs(audio[loud]) - 0.9) / 0.1))
    handle, path = tempfile.mkstemp(suffix=".wav", prefix="sentence_")
    os.close(handle)
    with AudioFile(path, "w", RATE, 1) as f:
        f.write(audio.astype(np.float32))
    return path, [(t / speed, word) for t, word in starts]


class SentencePlayer(QObject):    # plays joined sentence
    word_started = Signal(int)
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.playing = False
        self._player = None
        self._path, self._starts, self._word = "", [], None

    def _ensure_player(self):
        if self._player is None:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            self._player = QMediaPlayer(self)
            self._output = QAudioOutput(self)
            self._player.setAudioOutput(self._output)
            self._player.positionChanged.connect(self._on_position)
            self._player.mediaStatusChanged.connect(self._on_status)
            self._player.errorOccurred.connect(lambda *_: self.stop())

    def play(self, path, starts):
        self.stop()
        self._ensure_player()
        self._path, self._starts, self._word, self.playing = path, starts, None, True
        self._player.setSource(QUrl.fromLocalFile(path))
        self._player.play()

    def stop(self):
        if not self.playing:
            return
        self.playing = False
        self._player.stop()
        self._player.setSource(QUrl())
        if os.path.isfile(self._path):
            os.remove(self._path)
        self.finished.emit()

    def _on_position(self, ms):
        current = [word for start, word in self._starts if start <= ms / 1000]
        if self.playing and current and current[-1] != self._word:
            self._word = current[-1]
            self.word_started.emit(self._word)

    def _on_status(self, status):
        from PySide6.QtMultimedia import QMediaPlayer
        if status in (QMediaPlayer.MediaStatus.EndOfMedia, QMediaPlayer.MediaStatus.InvalidMedia):
            QTimer.singleShot(0, self.stop)
