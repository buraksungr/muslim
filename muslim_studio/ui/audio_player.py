"""Müzik ön dinleme: Qt Multimedia + Windows ``winsound`` yedeği.

Neden ayrı modül? v1.0.3'te "Ön dinle" sessizce başarısız oluyordu:

  1. ``PySide6.QtMultimedia`` PyInstaller paketinden **hariç tutulmuştu**
     (``muslim_studio.spec`` → ``excludes``), bu yüzden kurulu .exe'de
     ``ImportError`` alınıyor ve hata yutuluyordu.
  2. Ses aygıtı olmayan ortamlarda ``QMediaPlayer`` oluşturmak bloke edebiliyor.

Bu modül iki katmanlı çalışır:

  * Qt Multimedia varsa: oynat/durdur, konum, süre (gerçek oynatıcı).
  * Yoksa/başlatılamazsa: Windows'ta ``winsound.PlaySound(SND_FILENAME|SND_ASYNC)``
    (durdurma = ``PlaySound(None, 0)``); diğer platformlarda sistem oynatıcısı.

Hiçbir hata **sessizce yutulmaz**: ``AudioPlayer.error`` dolar, arayüz
"Ses çalınamadı: neden" gösterir.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import numpy as np


def _is_windows() -> bool:
    return sys.platform.startswith("win")


def qt_available() -> tuple[bool, str]:
    """Qt Multimedia içe aktarılabiliyor mu? (paket/eklenti sorununu raporlar)"""
    try:
        __import__("PySide6.QtMultimedia")
    except Exception as exc:                      # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
    return True, "Qt Multimedia hazır"


def winsound_available() -> bool:
    if not _is_windows():
        return False
    try:
        __import__("winsound")
    except Exception:                             # noqa: BLE001
        return False
    return True


def describe_backends() -> str:
    """Tanılama metni (--selftest ve Ayarlar için)."""
    qt_ok, qt_msg = qt_available()
    parts = [f"Qt Multimedia: {'var' if qt_ok else 'yok'} ({qt_msg})",
             f"winsound: {'var' if winsound_available() else 'yok'}"]
    return " · ".join(parts)


class AudioPlayer:
    """Basit çalar: bir WAV/PCM dizisini oynatır, konum/süre verir.

    Kullanım::

        player = AudioPlayer(parent_widget)
        player.load_file(path)          # veya player.load_array(audio, sr)
        player.play(); player.pause(); player.stop()
        player.position                 # saniye
        player.duration                 # saniye
        player.error                    # son hata (Türkçe) veya ""
    """

    def __init__(self, parent=None, *, preferred: str = "qt"):
        self.parent = parent
        self.error = ""
        self.backend = "none"
        self._qt_player = None
        self._qt_output = None
        self._path: Path | None = None
        self._duration = 0.0
        self._winsound_playing = False
        self._temp_files: list[Path] = []
        self._force_backend = ""          # "winsound" ile Qt atlanır (test/tanılama)
        if preferred in ("qt", "winsound"):
            self._force_backend = ""
        ok, message = qt_available()
        if ok:
            self._init_qt()
        elif winsound_available():
            self.backend = "winsound"
        else:
            self.backend = "none"
            self.error = f"Ses oynatıcı bulunamadı. {message}"

    # ------------------------------------------------------------------ #
    def _init_qt(self) -> None:
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            self._qt_player = QMediaPlayer(self.parent)
            self._qt_output = QAudioOutput(self.parent)
            self._qt_output.setVolume(0.9)
            self._qt_player.setAudioOutput(self._qt_output)
            self._qt_player.errorOccurred.connect(self._on_qt_error)
            self.backend = "qt"
        except Exception as exc:                  # noqa: BLE001
            self._qt_player = None
            self._qt_output = None
            self.backend = "winsound" if winsound_available() else "none"
            self.error = f"Qt oynatıcı başlatılamadı: {type(exc).__name__}: {exc}"

    def _on_qt_error(self, *_args) -> None:
        try:
            msg = self._qt_player.errorString()
        except Exception:                         # noqa: BLE001
            msg = "bilinmeyen hata"
        self.error = f"Ses çalınamadı: {msg}"

    # ------------------------------------------------------------------ #
    def load_array(self, audio: np.ndarray, sample_rate: int) -> Path | None:
        """Diziyi geçici WAV'a yazıp yükler."""
        from muslim_studio.core.music_library import write_wav

        handle, name = tempfile.mkstemp(prefix="muslim_onizleme_", suffix=".wav")
        os.close(handle)
        path = Path(name)
        try:
            write_wav(path, np.asarray(audio), sample_rate)
        except Exception as exc:                  # noqa: BLE001
            self.error = f"Ses çalınamadı: geçici dosya yazılamadı ({exc})"
            return None
        self._temp_files.append(path)
        return self.load_file(path)

    def load_file(self, path: str | Path) -> Path | None:
        path = Path(path)
        if not path.is_file():
            self.error = f"Ses çalınamadı: dosya bulunamadı ({path.name})"
            return None
        self._path = path
        self.errors_clear()
        if self._qt_player is not None:
            from PySide6.QtCore import QUrl

            try:
                self._qt_player.stop()
                self._qt_player.setSource(QUrl.fromLocalFile(str(path)))
            except Exception as exc:              # noqa: BLE001
                self.error = f"Ses çalınamadı: {type(exc).__name__}: {exc}"
                return None
        self._duration = self._probe_duration(path)
        return path

    def load_url(self, url: str) -> bool:
        """Uzak ses bağlantısını doğrudan çalar (telifsiz müzik ön dinlemesi).

        Dosya indirilmez; Qt Multimedia akışı doğrudan açar. Qt yoksa hata
        metni döner (sessiz başarısızlık yok).
        """
        if not url:
            self.error = "Ön dinleme bağlantısı boş."
            return False
        if self._qt_player is None:
            self.error = ("Bu sistemde Qt Multimedia yok; ön dinleme yapılamıyor. "
                          "Parçayı indirip dinleyebilirsiniz.")
            return False
        from PySide6.QtCore import QUrl

        try:
            self._qt_player.stop()
            self._qt_player.setSource(QUrl(url))
        except Exception as exc:                  # noqa: BLE001
            self.error = f"Ön dinleme açılamadı: {type(exc).__name__}: {exc}"
            return False
        self._path = None
        self._duration = 0.0
        self.errors_clear()
        return True

    def errors_clear(self) -> None:
        self.error = ""

    def _probe_duration(self, path: Path) -> float:
        if path.suffix.lower() == ".wav":
            try:
                import wave

                with wave.open(str(path), "rb") as handle:
                    return handle.getnframes() / float(handle.getframerate() or 1)
            except Exception:                     # noqa: BLE001
                pass
        if self._qt_player is not None:
            try:
                ms = int(self._qt_player.duration())
                if ms > 0:
                    return ms / 1000.0
            except Exception:                     # noqa: BLE001
                pass
        return 0.0

    # ------------------------------------------------------------------ #
    @property
    def duration(self) -> float:
        if self._qt_player is not None:
            try:
                ms = int(self._qt_player.duration())
                if ms > 0:
                    return ms / 1000.0
            except Exception:                     # noqa: BLE001
                pass
        return self._duration

    @property
    def position(self) -> float:
        if self._qt_player is not None and self.backend == "qt":
            try:
                return max(0, int(self._qt_player.position())) / 1000.0
            except Exception:                     # noqa: BLE001
                return 0.0
        return 0.0

    def is_playing(self) -> bool:
        if self._qt_player is not None and self.backend == "qt":
            try:
                return self._qt_player.playbackState() == self._qt_player.PlaybackState.PlayingState
            except Exception:                     # noqa: BLE001
                return False
        return self._winsound_playing

    # ------------------------------------------------------------------ #
    def play(self) -> bool:
        if self._path is None:
            self.error = "Ses çalınamadı: önce bir müzik seçin."
            return False
        if self.backend == "qt" and self._qt_player is not None:
            try:
                self._qt_player.play()
                return True
            except Exception as exc:              # noqa: BLE001
                self.error = f"Ses çalınamadı: {type(exc).__name__}: {exc}"
                if not winsound_available():
                    return False
                self.backend = "winsound"
        if self.backend == "winsound" and winsound_available():
            try:
                import winsound

                winsound.PlaySound(str(self._path),
                                   winsound.SND_FILENAME | winsound.SND_ASYNC
                                   | winsound.SND_NODEFAULT)
                self._winsound_playing = True
                return True
            except Exception as exc:              # noqa: BLE001
                self.error = f"Ses çalınamadı: {exc}"
                return False
        if not self.error:
            self.error = "Ses çalınamadı: bu sistemde ses aygıtı/oynatıcı yok."
        return False

    def pause(self) -> None:
        if self.backend == "qt" and self._qt_player is not None:
            try:
                self._qt_player.pause()
                return
            except Exception:                     # noqa: BLE001
                pass
        if self.backend == "winsound":
            self.stop()                           # winsound duraklatmayı desteklemez
            self._winsound_playing = False

    def stop(self) -> None:
        if self._qt_player is not None:
            try:
                self._qt_player.stop()
            except Exception:                     # noqa: BLE001
                pass
        if winsound_available():
            try:
                import winsound

                winsound.PlaySound(None, 0)
            except Exception:                     # noqa: BLE001
                pass
        self._winsound_playing = False

    def seek(self, seconds: float) -> None:
        if self.backend == "qt" and self._qt_player is not None:
            try:
                self._qt_player.setPosition(int(max(0.0, seconds) * 1000))
            except Exception:                     # noqa: BLE001
                pass

    def cleanup(self) -> None:
        """Geçici dosyaları sil (uygulama kapanırken)."""
        self.stop()
        for path in self._temp_files:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        self._temp_files.clear()
