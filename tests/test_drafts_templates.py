"""Taslak (otomatik kayıt) ve şablon (.mstemplate) testleri.

v1.1.0'ın iki yeni özelliği burada doğrulanır:

* **Taslaklar**: kaydet → listede görünür → yeniden adlandır → çoğalt → sil.
  Küçük resim diske yazılır, silinince temizlenir. Bozuk indeks çökertmez.
* **Şablonlar**: dışa aktar/içe aktar; **uygulandığında METİN değişmez**;
  biçim imzası yanlış dosya reddedilir; gömülü görsel varsa kullanılır.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from muslim_studio.core import drafts, templates
from muslim_studio.core.models import VideoSpec, default_project


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    return tmp_path


def _thumb() -> bytes:
    # 1×1 PNG (küçük resim alanı dolduruldu mu kontrolü için yeterli)
    import cv2

    ok, buf = cv2.imencode(".png", np.zeros((2, 2, 3), np.uint8))
    assert ok
    return bytes(buf)


# --------------------------------------------------------------------------- #
# Taslaklar
# --------------------------------------------------------------------------- #
def test_draft_save_load_roundtrip(home):
    project = default_project()
    project.items[0].text.title = "İnşirah"
    info = drafts.save_project(project, None, thumb=_thumb())
    assert Path(info.path).is_file()
    assert Path(info.thumb_path).is_file()

    loaded = drafts.load_project(info.id)
    assert loaded is not None
    assert loaded.items[0].text.title == "İnşirah"

    index = drafts.load_index()
    assert [i.id for i in index] == [info.id]
    assert index[0].title == "İnşirah"


def test_draft_reuses_same_id_and_marks_done(home):
    project = default_project()
    first = drafts.save_project(project, None)
    second = drafts.save_project(project, first.id, done=True)
    assert second.id == first.id
    assert len(drafts.load_index()) == 1
    assert drafts.load_index()[0].done is True
    # tamamlanmış taslak "devam eden" sayılmaz
    assert drafts.find(first.id) is not None


def test_draft_rename_duplicate_delete(home):
    project = default_project()
    project.items[0].text.title = "Sabır"
    info = drafts.save_project(project, None)

    assert drafts.rename(info.id, "Yeni ad")
    assert drafts.find(info.id).title == "Yeni ad"
    assert drafts.load_project(info.id).items[0].text.title == "Yeni ad"

    copy = drafts.duplicate(info.id)
    assert copy is not None and copy.id != info.id
    assert len(drafts.load_index()) == 2
    assert "(kopya)" in copy.title

    # kopya bağımsız: birini silmek diğerini etkilemez
    assert drafts.delete(info.id) is True
    remaining = drafts.load_index()
    assert [i.id for i in remaining] == [copy.id]
    assert drafts.load_project(copy.id) is not None


def test_draft_delete_removes_thumbnail(home):
    info = drafts.save_project(default_project(), None, thumb=_thumb())
    thumb = Path(info.thumb_path)
    assert thumb.is_file()
    assert drafts.delete(info.id)
    assert not thumb.exists()
    assert drafts.load_index() == []


def test_draft_broken_index_is_tolerated(home):
    (home / "drafts").mkdir(parents=True, exist_ok=True)
    (home / "drafts" / "index.json").write_text("{bu json değil", encoding="utf-8")
    assert drafts.load_index() == []


def test_draft_missing_file_returns_none(home):
    assert drafts.load_project("yok-boyle-bir-sey") is None


def test_spec_summary_is_human_readable(home):
    project = default_project()
    project.items[0].duration = 17
    info = drafts.save_project(project, None)
    summary = info.summary
    assert "17" in summary
    assert ("prosedürel" in summary) or ("yapay" in summary) or ("görsel" in summary)


# --------------------------------------------------------------------------- #
# Şablonlar
# --------------------------------------------------------------------------- #
def test_template_roundtrip_preserves_view(home):
    project = default_project()
    project.items[0].text.offset_x = 0.31
    project.items[0].text.offset_y = 0.72
    project.items[0].music.maqam = "hicaz"
    project.items[0].motion.zoom_end = 1.09

    template = templates.from_project(project, "Deneme")
    path = template.save(home / "deneme.mstemplate")
    loaded = templates.Template.load(path)

    spec = VideoSpec()
    loaded.apply_to(spec)
    assert spec.text.offset_x == pytest.approx(0.31)
    assert spec.text.offset_y == pytest.approx(0.72)
    assert spec.music.maqam == "hicaz"
    assert spec.motion.zoom_end == pytest.approx(1.09)


def test_template_never_changes_text(home):
    template = templates.builtin_template()
    spec = VideoSpec()
    spec.text.title = "KORUNACAK BAŞLIK"
    spec.text.subtitle = "alt"
    spec.text.body = "gövde metni"
    spec.duration = 19.0
    spec.overlay.title = "yayın başlığı"
    template.apply_to(spec)
    assert spec.text.title == "KORUNACAK BAŞLIK"
    assert spec.text.subtitle == "alt"
    assert spec.text.body == "gövde metni"
    assert spec.duration == 19.0
    assert spec.overlay.title == "yayın başlığı"


def test_template_with_embedded_image(home, tmp_path):
    import cv2

    image_path = tmp_path / "arka.png"
    cv2.imwrite(str(image_path), np.full((64, 64, 3), 120, np.uint8))
    project = default_project()
    project.items[0].background.mode = "image"
    project.items[0].background.image_path = str(image_path)

    template = templates.from_project(project, "Görselli")
    assert template.image_data is not None
    path = template.save(home / "gorselli.mstemplate")
    loaded = templates.Template.load(path)
    assert loaded.image_data == template.image_data

    extracted = templates.install_template_image(loaded)
    assert extracted and Path(extracted).is_file()
    assert Path(extracted).read_bytes() == template.image_data


def test_template_rejects_foreign_file(home):
    bad = home / "baska.json"
    bad.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
    with pytest.raises(ValueError):
        templates.Template.load(bad)


def test_builtin_template_is_valid():
    template = templates.builtin_template()
    spec = VideoSpec()
    template.apply_to(spec)
    spec.validate()
    assert spec.music.mode == "builtin"
    assert spec.background.mode in ("procedural", "image", "ai")


def test_template_saved_with_extension(home):
    path = templates.builtin_template().save(home / "uzantisiz")
    assert path.suffix == ".mstemplate"
    assert path.is_file()
