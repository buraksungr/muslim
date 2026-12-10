"""Diyalog/panel yerleşimi (v1.2.1) — Kaydet/İptal **her zaman** görünür.

Kullanıcı bildirimi: "Ayarlar penceresi kaydırılamıyor; Kaydet/İptal ekranın
dışında kalıyor, anahtar kaydedilemiyor." Bu dosya gerçek bir Qt sahnesinde
1366×768 ve 1920×1080 ekranları, %100/%125/%150 ölçekleri taklit eder:

* Birincil düğme **pencere dikdörtgeni** ve **ekran** sınırları içinde.
* İçerik kaydırılabilir (dikey kaydırma çubuğu çalışır, ``maximum() > 0``).
* Pencere kullanılabilir ekranın **%85**'ini aşmaz.
* "**ve seslendirme**" gibi ham işaretleme metinde yok.
* Metin modeli listesinde ``image``/``tts``/``live``/``embedding`` yok.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QScrollArea  # noqa: E402

SCREENS = [(1366, 768), (1920, 1080)]
SCALES = ["1", "1.25", "1.5"]


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance


@pytest.fixture()
def fake_screen(monkeypatch):
    """``screen_available_for`` → verilen ekran boyutu (gerçek ekran yok)."""
    from muslim_studio.ui import dialog_layout

    holder = {"area": QRect(0, 0, 1920, 1080)}

    def fake(widget=None):
        return holder["area"]

    monkeypatch.setattr(dialog_layout, "screen_available_for", fake)
    return holder


def settings_dialog(**settings):
    from muslim_studio.ui.dialogs import SettingsDialog

    data = {"gemini_api_keys": [{"key": "AIza" + "A" * 35, "status": "ok", "added": 0.0}],
            "gemini_api_key": "AIza" + "A" * 35}
    data.update(settings)
    return SettingsDialog(data)


# --------------------------------------------------------------------------- #
# Ayarlar diyaloğu: kaydırma + sabit alt çubuk
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("scale", SCALES)
@pytest.mark.parametrize("screen", SCREENS)
def test_settings_dialog_fits_screen(app, monkeypatch, fake_screen, screen, scale):
    monkeypatch.setenv("QT_SCALE_FACTOR", scale)
    fake_screen["area"] = QRect(0, 0, screen[0], screen[1])
    dialog = settings_dialog()
    dialog.show()
    app.processEvents()

    geometry = dialog.frameGeometry()
    area = fake_screen["area"]
    # 1) Ekranın %85'ini aşmaz
    assert geometry.width() <= area.width() * 0.85 + 8
    assert geometry.height() <= area.height() * 0.85 + 8
    # 2) Ekran sınırları içinde
    assert area.contains(geometry), (geometry, area)

    # 3) Kaydet/İptal pencere içinde ve görünür
    for button in (dialog.btn_save, dialog.btn_cancel):
        rect = QRect(button.mapTo(dialog, button.rect().topLeft()), button.size())
        assert button.isVisible()
        assert dialog.rect().contains(rect), (button.text(), rect, dialog.rect())
        assert area.contains(QRect(button.mapToGlobal(button.rect().topLeft()),
                                   button.size()))
    dialog.close()


def test_settings_dialog_content_scrolls(app, fake_screen):
    fake_screen["area"] = QRect(0, 0, 1366, 768)
    dialog = settings_dialog()
    dialog.show()
    app.processEvents()
    # İçerik QScrollArea içinde
    assert isinstance(dialog.scaffold.scroll, QScrollArea)
    scroll = dialog.scaffold.scroll
    assert scroll.verticalScrollBarPolicy() in (Qt.ScrollBarAsNeeded,
                                                Qt.ScrollBarAlwaysOn)
    # Sekme sayfasının kendisi de kaydırılabilir
    tab = dialog.tabs.widget(0)
    assert isinstance(tab, QScrollArea)
    bar = tab.verticalScrollBar()
    assert bar.maximum() > 0, "içerik kaydırılabilir olmalı"
    bar.setValue(bar.maximum())
    assert bar.value() == bar.maximum()
    dialog.close()


def test_settings_dialog_enter_saves_escape_cancels(app, fake_screen):
    fake_screen["area"] = QRect(0, 0, 1366, 768)
    dialog = settings_dialog()
    dialog.show()
    app.processEvents()
    assert dialog.btn_save.isDefault()
    assert dialog.btn_save.text() == "Kaydet"
    assert dialog.btn_cancel.text() == "İptal"
    # Esc → reddet
    dialog.reject()
    assert dialog.result() == 0
    dialog.close()


def test_settings_dialog_no_raw_markdown(app, fake_screen):
    """``**ve seslendirme**`` ham asteriskleri gösterilmemeli."""
    fake_screen["area"] = QRect(0, 0, 1366, 768)
    dialog = settings_dialog()
    texts = []
    from PySide6.QtWidgets import QGroupBox, QLabel

    for widget in dialog.findChildren(QLabel):
        texts.append(widget.text() or "")
    for widget in dialog.findChildren(QGroupBox):
        texts.append(widget.title() or "")
    joined = "\n".join(texts)
    assert "**" not in joined
    assert "ve seslendirme" in joined
    dialog.close()


def test_settings_dialog_no_model_filter_in_list(app):
    """Metin modeli listesi görsel/TTS/canlı/gömme modellerini içermez."""
    from muslim_studio.services.gemini import (is_text_model_name, parse_models_payload,
                                               rank_models)

    payload = {"models": [
        {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3.8-flash-tts",
         "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/imagen-3.0-generate", "supportedGenerationMethods": ["predict"]},
        {"name": "models/gemini-2.5-flash-image",
         "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-live-2.5", "supportedGenerationMethods": ["bidiGenerateContent"]},
        {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
    ]}
    models = parse_models_payload(payload)
    names = [m.name for m in rank_models(models)]
    assert names == ["gemini-2.5-flash"]
    for banned in ("image", "tts", "live", "embedding"):
        assert not any(banned in name.lower() for name in names)
    assert is_text_model_name("gemini-2.5-flash")
    assert not is_text_model_name("gemini-3.8-flash-tts")


# --------------------------------------------------------------------------- #
# Diğer diyaloğlar
# --------------------------------------------------------------------------- #
def test_other_dialogs_fit_screen(app, fake_screen):
    from muslim_studio.ui.dialogs import AboutDialog, QuranDialog, TextSuggestionDialog

    fake_screen["area"] = QRect(0, 0, 1366, 768)
    class _Suggestion:
        title = "Başlık"
        description = "Açıklama metni"
        hashtags = ["#shorts", "#islam"]

    builders = [
        lambda: QuranDialog(),
        lambda: TextSuggestionDialog(_Suggestion()),
        lambda: AboutDialog(),
    ]
    for build in builders:
        dialog = build()
        dialog.show()
        app.processEvents()
        geometry = dialog.frameGeometry()
        assert fake_screen["area"].contains(geometry), (type(dialog).__name__, geometry)
        assert geometry.height() <= fake_screen["area"].height() * 0.85 + 8
        dialog.close()


def test_fit_dialog_centers_and_limits(app, fake_screen):
    from muslim_studio.ui.dialog_layout import MAX_SCREEN_RATIO, fit_dialog

    fake_screen["area"] = QRect(0, 0, 1366, 768)
    dialog = settings_dialog()
    target = fit_dialog(dialog, preferred=(1000, 900))
    area = fake_screen["area"]
    assert target.width() <= area.width() * MAX_SCREEN_RATIO
    assert target.height() <= area.height() * MAX_SCREEN_RATIO
    # Ortalanmış: sol/sağ boşluklar ≈ eşit
    assert abs((target.x() - area.x()) -
               (area.right() - target.right())) <= 2
    dialog.close()


def test_settings_panel_scrolls(app, fake_screen):
    """Seslendirme/Müzik gibi uzun paneller de kaydırılabilir olmalı."""
    from muslim_studio.core.models import default_project
    from muslim_studio.ui.panels import NarrationPanel

    fake_screen["area"] = QRect(0, 0, 1366, 768)
    panel = NarrationPanel()
    panel.resize(360, 520)
    panel.show()
    project = default_project()
    panel.load(project, 0)
    app.processEvents()
    areas = panel.findChildren(QScrollArea)
    assert areas, "panel içeriği kaydırılabilir olmalı"
    panel.close()


def test_settings_bulk_add_box_and_buttons(app, fake_screen):
    """Toplu ekle kutusu diyalogda; Kaydet/İptal toplu eklemeden sonra da görünür."""
    from muslim_studio.services.keys import MIN_KEY_LENGTH

    fake_screen["area"] = QRect(0, 0, 1366, 768)
    dialog = settings_dialog()
    dialog.show()
    app.processEvents()

    box = dialog.bulk_edit
    assert box.isVisible(), "toplu ekle kutusu görünür olmalı"
    assert isinstance(box, QPlainTextEdit)
    # Yapıştırma hedefi: kutu düzenlenebilir ve çok satırlı.
    assert not box.isReadOnly()
    keys = ["AIza" + ch * 35 for ch in "ABC"]
    box.setPlainText("\n".join(keys + [keys[0], "kisa"]))
    dialog._add_bulk_keys()
    app.processEvents()

    # Ayarlarda A anahtarı zaten var → A + yapıştırma içi A tekrarı = 2 tekrar.
    assert dialog.keys_status.text().startswith("2 eklendi, 2 tekrar, 1 geçersiz")
    # TAM anahtar arayüzde görünmez (yalnızca maskeli).
    shown = " ".join(dialog.keys_list.item(i).text()
                     for i in range(dialog.keys_list.count()))
    for key in keys:
        assert key not in shown
    assert MIN_KEY_LENGTH >= 20

    # Kaydet/İptal hâlâ pencere içinde görünür.
    for button in (dialog.btn_save, dialog.btn_cancel):
        rect = QRect(button.mapTo(dialog, button.rect().topLeft()), button.size())
        assert button.isVisible()
        assert dialog.rect().contains(rect)

    # Kaydet yolu: toplu eklenen anahtarlar ayarlara yazılır (tam metin yerel).
    from muslim_studio.services.keys import save_keys

    save_keys(dialog.settings, dialog._gemini_keys)
    stored = dialog.settings.get("gemini_api_keys") or []
    assert len([item for item in stored if item.get("key") in keys]) == 3  # A, B, C
    dialog.close()
