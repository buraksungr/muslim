"""Model / JSON / slug testleri (ağ ve GUI gerektirmez)."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from muslim_studio.core.models import (  # noqa: E402
    DEFAULT_BACKGROUND_PROMPT, Project, TextSpec, VideoSpec, default_project, slugify,
)


def test_slugify_turkish() -> None:
    assert slugify("İnşirah Suresi") == "insirah-suresi"
    assert slugify("Şüphesiz güçlükle beraber") == "suphesiz-guclukle-beraber"
    assert slugify("ÇĞİÖŞÜ âîû") == "cgiosu-aiu"
    assert slugify("   ") == "video"
    assert slugify("a" * 200).__len__() <= 60


def test_default_spec_valid() -> None:
    spec = VideoSpec()
    spec.validate()
    assert spec.width == 1080 and spec.height == 1920 and spec.fps == 30
    assert 15 <= spec.duration <= 20
    assert spec.background.prompt == DEFAULT_BACKGROUND_PROMPT
    assert spec.text.title == "İnşirah Suresi"


def test_spec_clamping() -> None:
    spec = VideoSpec()
    spec.duration = 999
    spec.text.body_size = 5
    spec.motion.pan_x = 5.0
    spec.background.mode = "bilinmeyen"
    spec.background.glow_points = [[0.5, 0.5], [2.0, -1.0], "bozuk", [0.1]]
    spec.text.color = "kırmızı"
    spec.validate()
    assert spec.duration == 60.0
    assert spec.text.body_size == 20
    assert abs(spec.motion.pan_x) <= 0.03
    assert spec.background.mode == "procedural"
    assert spec.background.glow_points == [[0.5, 0.5], [1.0, 0.0]]
    assert spec.text.color == "#F3E4C2"


def test_text_lines_strip() -> None:
    spec = TextSpec(body="  bir  \n\n iki \r\n")
    assert spec.lines() == ["bir", "iki"]


def test_roundtrip_project() -> None:
    project = default_project()
    project.items.append(project.items[0].clone())
    project.items[1].text.title = "Duhâ Suresi"
    project.items[1].background.mode = "ai"
    assert project.items[0].id != project.items[1].id
    with tempfile.TemporaryDirectory() as tmp:
        path = project.save(Path(tmp) / "proje")
        assert path.suffix == ".json"
        data = json.loads(path.read_text(encoding="utf-8"))
        # v1.0.3: şema 2 — VideoSpec'e "music" alanı eklendi
        assert data["schema"] == 2
        assert data["items"][0]["music"]["mode"] == "builtin"
        loaded = Project.load(path)
        assert len(loaded.items) == 2
        assert loaded.items[1].text.title == "Duhâ Suresi"
        assert loaded.items[1].background.mode == "ai"


def test_load_legacy_list_format() -> None:
    legacy = [VideoSpec().to_dict()]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "legacy.json"
        path.write_text(json.dumps(legacy), encoding="utf-8")
        project = Project.load(path)
        assert len(project.items) == 1
        assert project.name == "legacy"


def test_unknown_fields_ignored() -> None:
    data = VideoSpec().to_dict()
    data["gelecek_alan"] = 123
    data["text"]["bilinmeyen"] = "x"
    spec = VideoSpec.from_dict(data)
    assert isinstance(spec, VideoSpec)


def test_file_stem_uniqueish() -> None:
    a, b = VideoSpec(), VideoSpec()
    assert a.file_stem != b.file_stem
    a.output_name = "Özel İsim.mp4"
    assert a.file_stem.startswith("ozel-isim-")


def test_overlay_text() -> None:
    spec = VideoSpec()
    spec.overlay.title = "Başlık"
    spec.overlay.description = "Açıklama"
    spec.overlay.hashtags = ["shorts", "#ayet", ""]
    spec.validate()
    text = spec.overlay.as_text()
    assert "Başlık" in text and "Açıklama" in text
    assert "#shorts" in text and "#ayet" in text


# --------------------------------------------------------------------------- #
# v1.1.0: marka değişikliği — eski veri klasörünün taşınması
# --------------------------------------------------------------------------- #
def test_legacy_shorts_studio_data_is_copied(tmp_path, monkeypatch) -> None:
    """%APPDATA%\\ShortsStudio → %APPDATA%\\MuslimStudio (anahtarlar kaybolmasın)."""
    from muslim_studio.logging_setup import migrate_legacy_data

    old = tmp_path / "ShortsStudio"
    (old / "backgrounds").mkdir(parents=True)
    (old / "config.json").write_text('{"gemini_api_key": "abc"}', encoding="utf-8")
    (old / "backgrounds" / "bir.png").write_bytes(b"png")
    new = tmp_path / "MuslimStudio"

    assert migrate_legacy_data(new) is True
    assert (new / "config.json").read_text(encoding="utf-8") == '{"gemini_api_key": "abc"}'
    assert (new / "backgrounds" / "bir.png").read_bytes() == b"png"
    assert (new / "migrated_from.json").exists()
    # ikinci kez çalışmaz
    assert migrate_legacy_data(new) is False


def test_migration_does_not_overwrite_existing_settings(tmp_path) -> None:
    from muslim_studio.logging_setup import migrate_legacy_data

    old = tmp_path / "ShortsStudio"
    old.mkdir()
    (old / "config.json").write_text('{"gemini_api_key": "ESKI"}', encoding="utf-8")
    new = tmp_path / "MuslimStudio"
    new.mkdir()
    (new / "config.json").write_text('{"gemini_api_key": "YENI"}', encoding="utf-8")

    assert migrate_legacy_data(new) is False
    assert "YENI" in (new / "config.json").read_text(encoding="utf-8")


def test_migration_without_legacy_folder_is_noop(tmp_path) -> None:
    from muslim_studio.logging_setup import migrate_legacy_data

    assert migrate_legacy_data(tmp_path / "MuslimStudio") is False
