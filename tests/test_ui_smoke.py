"""CI **duman testi**: her bölümde görünür **tüm** düğmelere bas.

v1.3.0'da "Kullan (kütüphaneye indir)" düğmesi ``TypeError: native Qt signal
instance 'request_music_use' is not callable`` ile çöküyordu çünkü sinyal
``.emit()`` yerine doğrudan çağrılıyordu. Bu test kullanıcının gördüğü yolu
taklit eder: her bölümü açar, görünür her ``QAbstractButton``'a basar ve
**yakalanmamış tek bir istisna** bile başarısızlık sayılır.

Qt slotlarındaki istisnalar çağırana yayılmaz (PySide6 ``sys.excepthook``'a
verir); bu yüzden test kancayı kurar ve orada biriken hataları denetler.

Ağ/API/render/dosya yolları sahtedir; modal iletişim kutuları kapatılır
(CI'da asılı kalmamak için).
"""
from __future__ import annotations

import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import (QAbstractButton, QApplication, QColorDialog,  # noqa: E402
                               QDialog, QFileDialog, QFontDialog, QInputDialog,
                               QMessageBox, QWidget)  # noqa: E402

from muslim_studio.ui import main_window as mw  # noqa: E402

SECTIONS = ("content", "look", "music", "narration", "drafts", "templates",
            "settings")


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application


@pytest.fixture()
def modals(monkeypatch):
    """Modal kutuları 'İptal' dönecek şekilde kapat (CI'da asılı kalmasın)."""
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: ("", "")), raising=False)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda *a, **k: ([], "")), raising=False)
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: ("", "")), raising=False)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: ""), raising=False)
    for name in ("information", "warning", "critical", "question", "about"):
        monkeypatch.setattr(QMessageBox, name,
                            staticmethod(lambda *a, **k: QMessageBox.No),
                            raising=False)
    monkeypatch.setattr(QMessageBox, "exec",
                        lambda self, *a, **k: QMessageBox.No, raising=False)
    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: QDialog.Rejected,
                        raising=False)
    monkeypatch.setattr(QInputDialog, "getText",
                        staticmethod(lambda *a, **k: ("", False)), raising=False)
    monkeypatch.setattr(QInputDialog, "getMultiLineText",
                        staticmethod(lambda *a, **k: ("", False)), raising=False)
    monkeypatch.setattr(QInputDialog, "getInt",
                        staticmethod(lambda *a, **k: (0, False)), raising=False)
    monkeypatch.setattr(QColorDialog, "getColor",
                        staticmethod(lambda *a, **k: _no_color()), raising=False)
    monkeypatch.setattr(QFontDialog, "getFont",
                        staticmethod(lambda *a, **k: (None, False)), raising=False)


def _no_color():
    from PySide6.QtGui import QColor

    return QColor(0, 0, 0)


@pytest.fixture()
def offline(monkeypatch, tmp_path):
    """Ağ/API yollarını sahte yapar; hiçbir gerçek istek gitmez.

    İş parçacıkları **çalışmaya bırakılır** ama işleri sahte olduğu için ağa
    çıkmaz; ``SysExcep`` kancası bu işçilerdeki hataları da toplar.
    """
    import muslim_studio.services.music_search as music_search
    monkeypatch.setattr(music_search, "search", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(music_search, "search_music", lambda *a, **k: [],
                        raising=False)

    import muslim_studio.services.gemini_tts as tts
    monkeypatch.setattr(tts.GeminiTtsClient, "list_voices", lambda self: [],
                        raising=False)
    monkeypatch.setattr(tts.GeminiTtsClient, "resolve_voice", lambda self: ("", ""),
                        raising=False)
    monkeypatch.setattr(tts, "synthesize_to_cache", lambda *a, **k: None,
                        raising=False)
    return []


@pytest.fixture()
def errors(monkeypatch):
    """Slot içindeki yakalanmamış istisnaları toplar."""
    collected: list[str] = []
    original = sys.excepthook

    def hook(kind, value, tb):
        import traceback

        collected.append("".join(traceback.format_exception(kind, value, tb)))

    sys.excepthook = hook
    monkeypatch.setattr(sys, "unraisablehook",
                        lambda item: collected.append(str(item)), raising=False)
    yield collected
    sys.excepthook = original


def _buttons(widget: QWidget) -> list[QAbstractButton]:
    return [b for b in widget.findChildren(QAbstractButton)
            if b.isVisible() and b.isEnabled()]


def _open_section(app, window, section: str) -> None:
    window.sidebar.buttons[section].click()
    for _ in range(3):
        app.processEvents()


def test_every_visible_button_in_every_section(app, modals, offline, errors,
                                               monkeypatch, tmp_path):
    """Her bölümde görünür tüm düğmelere bas; istisna olursa test düşer."""
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    window = mw.MainWindow()
    window.resize(1360, 900)
    window.show()
    app.processEvents()
    pressed = 0
    failures: list[str] = []
    try:
        for section in SECTIONS:
            _open_section(app, window, section)
            hosts = [window, *window._panels.values()]
            for host in hosts:
                for button in _buttons(host):
                    label = (button.objectName() or button.text().strip()
                             or type(button).__name__)
                    try:
                        button.click()      # programatik tık: tam sinyal yolu
                        app.processEvents()
                        pressed += 1
                    except Exception as exc:      # noqa: BLE001 — amaç yakalamak
                        failures.append(
                            f"{section}/{label}: {type(exc).__name__}: {exc}")
                        break
    finally:
        window.close()
        app.processEvents()

    assert pressed > 20, f"çok az düğme basıldı ({pressed}) — test etkisiz"
    assert not failures, "düğme tıklamalarında istisna:\n" + "\n".join(failures)
    assert not errors, "slot içinde yakalanmamış istisna:\n" + "\n".join(errors)


def test_music_use_signal_emits(app, modals, offline):
    """'Kullan (kütüphaneye indir)' sinyali **emit** eder, çağırmaz."""
    from muslim_studio.ui.panels import MusicPanel

    panel = MusicPanel()
    received: list[object] = []
    panel.request_music_use.connect(lambda *a: received.append(a))
    panel.request_music_use.emit()          # Signal() parametresiz
    assert received, "request_music_use sinyali alıcıya ulaşmadı"
    panel.deleteLater()


def test_panel_signals_are_bound_signal_instances(app, offline):
    """Panel **örneğindeki** sinyaller bağlı ``SignalInstance`` olmalı.

    Not: sınıf düzeyinde ``Signal`` nesnesi ``emit`` taşımaz; ``emit``/``connect``
    yalnızca örnek üzerinden erişilen bağlı sinyalde bulunur. Bu yüzden denetim
    örnek üzerinden yapılır (CI'da PySide6 bunu böyle davranıyor).
    """
    from muslim_studio.ui.panels import MusicPanel

    panel = MusicPanel()
    signals = [name for name in dir(panel)
               if type(getattr(panel, name, None)).__name__ == "SignalInstance"]
    assert signals, "panelde hiç sinyal bulunamadı — test etkisiz"
    for name in signals:
        bound = getattr(panel, name)
        assert hasattr(bound, "emit"), f"{name}.emit yok"
        assert hasattr(bound, "connect"), f"{name}.connect yok"
        # v1.3.0 hatası: sinyali doğrudan çağırmak TypeError vermeli.
        with pytest.raises(TypeError):
            bound()
    panel.deleteLater()


def test_signal_direct_call_raises_type_error(app, offline):
    """Sinyali doğrudan çağırmak ``TypeError`` verir → ``.emit()`` şart.

    v1.3.0'da düğme bu yüzden çöküyordu; bu sözleşme korunmalı.
    """
    from muslim_studio.ui.panels import MusicPanel

    panel = MusicPanel()
    with pytest.raises(TypeError):
        panel.request_music_use()
    panel.deleteLater()


@pytest.mark.parametrize("section", SECTIONS)
def test_section_opens_without_exception(app, modals, offline, errors, section,
                                         monkeypatch, tmp_path):
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    window = mw.MainWindow()
    window.resize(1360, 900)
    window.show()
    app.processEvents()
    try:
        _open_section(app, window, section)
        assert window.sidebar.buttons[section].isCheckable()
    finally:
        window.close()
        app.processEvents()
    assert not errors, "\n".join(errors)
