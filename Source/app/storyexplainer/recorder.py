"""Microphone recording to a WAV file, with a live level meter."""
from __future__ import annotations

import array
import logging
import os
import sys
import wave

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger(__name__)

try:
    from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
    try:  # Qt 6.7+ renamed the namespace; the old QAudio enums no longer compare equal
        from PySide6.QtMultimedia import QtAudio as QAudio
    except ImportError:  # pragma: no cover
        from PySide6.QtMultimedia import QAudio
    HAVE_MM = True
except Exception:  # pragma: no cover
    HAVE_MM = False


def input_devices() -> list[tuple[bytes, str, bool]]:
    """(id, description, is_default) for every microphone Windows reports."""
    if not HAVE_MM:
        return []
    try:
        default = QMediaDevices.defaultAudioInput()
        return [(bytes(d.id()), d.description(), d.id() == default.id()) for d in QMediaDevices.audioInputs()]
    except Exception:
        log.exception("Listing microphones failed")
        return []


def to_int16(data: bytes, fmt_name: str) -> bytes:
    """Convert raw samples to signed 16-bit little-endian."""
    if fmt_name == "Int16":
        return data
    if fmt_name == "Float":
        a = array.array("f")
        a.frombytes(data[: len(data) - len(data) % 4])
        out = array.array("h", (int(max(-1.0, min(1.0, v)) * 32767) for v in a))
        return out.tobytes()
    if fmt_name == "Int32":
        a = array.array("i")
        a.frombytes(data[: len(data) - len(data) % 4])
        return array.array("h", (v >> 16 for v in a)).tobytes()
    if fmt_name == "UInt8":
        return array.array("h", ((b - 128) << 8 for b in data)).tobytes()
    return data


def peak_level(int16_bytes: bytes) -> float:
    a = array.array("h")
    a.frombytes(int16_bytes[: len(int16_bytes) - len(int16_bytes) % 2])
    if sys.byteorder == "big":  # pragma: no cover
        a.byteswap()
    if not a:
        return 0.0
    return min(1.0, max(max(a), -min(a)) / 32768.0)


class NarrationRecorder(QObject):
    level = Signal(float)
    elapsed = Signal(float)
    failed = Signal(str)       # no_device | open_failed | access | write
    finished = Signal(str)     # path

    def __init__(self, parent=None):
        super().__init__(parent)
        self.source = None
        self.io = None
        self.wav: wave.Wave_write | None = None
        self.path = ""
        self.frames = 0
        self.rate = 48000
        self.channels = 1
        self.fmt_name = "Int16"
        self.recording = False
        self.peak_seen = 0.0
        # stateChanged carries an enum PySide 6.12 cannot convert (QAudio -> QtAudio rename), so poll instead
        self._watch = QTimer(self)
        self._watch.setInterval(250)
        self._watch.timeout.connect(self._state)

    def start(self, device_id: bytes | None, path: str) -> bool:
        if not HAVE_MM:
            self.failed.emit("no_device")
            return False
        dev = None
        for d in QMediaDevices.audioInputs():
            if device_id and bytes(d.id()) == device_id:
                dev = d
                break
        if dev is None:
            dev = QMediaDevices.defaultAudioInput()
        if dev is None or dev.isNull():
            self.failed.emit("no_device")
            return False
        fmt = QAudioFormat()
        fmt.setSampleRate(48000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not dev.isFormatSupported(fmt):
            fmt = dev.preferredFormat()
        self.rate = fmt.sampleRate()
        self.channels = max(1, fmt.channelCount())
        self.fmt_name = fmt.sampleFormat().name
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self.wav = wave.open(path, "wb")
            self.wav.setnchannels(self.channels)
            self.wav.setsampwidth(2)
            self.wav.setframerate(self.rate)
        except OSError as e:
            log.warning("Cannot create recording %s: %s", path, e)
            self.failed.emit("write")
            return False
        self.path = path
        self.frames = 0
        self.peak_seen = 0.0
        self.source = QAudioSource(dev, fmt, self)
        self.source.setBufferSize(int(self.rate * self.channels * 2 * 0.2))
        self.io = self.source.start()
        if self.io is None or self.source.error() != QAudio.Error.NoError:
            err = self.source.error()
            self._close_file()
            self._discard()
            self.failed.emit("access" if err == QAudio.Error.OpenError else "open_failed")
            return False
        self.io.readyRead.connect(self._read)
        self.recording = True
        self._watch.start()
        log.info("Recording from %s at %d Hz, %d ch, %s", dev.description(), self.rate, self.channels, self.fmt_name)
        return True

    def feed(self, raw: bytes):
        """Process captured bytes (also used by tests)."""
        if not self.wav:
            return
        pcm = to_int16(raw, self.fmt_name)
        try:
            self.wav.writeframesraw(pcm)
        except OSError:
            self.failed.emit("write")
            self.stop(keep=False)
            return
        self.frames += len(pcm) // (2 * self.channels)
        lvl = peak_level(pcm)
        self.peak_seen = max(self.peak_seen, lvl)
        self.level.emit(lvl)
        self.elapsed.emit(self.frames / float(self.rate))

    def _read(self):
        if self.io is None:
            return
        data = bytes(self.io.readAll().data())
        if data:
            self.feed(data)

    def _state(self):
        if self.source is not None and self.source.error() not in (QAudio.Error.NoError, QAudio.Error.UnderrunError) and self.recording:
            log.warning("Recording stopped with error %s", self.source.error())
            self.stop(keep=self.frames > 0)
            self.failed.emit("open_failed")

    def stop(self, keep: bool = True) -> str:
        if not self.recording:
            return ""
        self.recording = False
        self._watch.stop()
        if self.source is not None:
            try:
                self._read()
                self.source.stop()
            except Exception:  # pragma: no cover
                pass
        self._close_file()
        if keep and self.frames > 0:
            self.finished.emit(self.path)
            return self.path
        self._discard()
        return ""

    def _close_file(self):
        if self.wav is not None:
            try:
                self.wav.close()
            except OSError:
                pass
            self.wav = None

    def _discard(self):
        if self.path and os.path.isfile(self.path):
            try:
                os.unlink(self.path)
            except OSError:
                pass
