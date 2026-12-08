"""Şablonlar (``.mstemplate``): görünümü tek dosyada taşı.

Amaç: API kotası bittiğinde başka bir yapay zekâdan alınan görseli ve hazır
ayarları (yazı stili/konumu, hareket, müzik, efektler) tek dosyayla başka bir
projeye uygulamak.

Bir şablon **metni değiştirmez**: başlık/alt başlık/metin ve yayın metni
uygulanmaz. Yalnızca görünüm + isteğe bağlı arka plan görseli taşınır.

Dosya biçimi (JSON, sürüm 1)::

    {
      "format": "muslimstudio.template",
      "version": 1,
      "name": "Sıcak kemer · Hicaz",
      "created": "2026-..",
      "applied": {"text": {...}, "motion": {...}, "music": {...},
                  "background": {...}, "overlay": {...}},
      "image": {"filename": "arka-plan.png", "data": "<base64>"}   # opsiyonel
    }
"""
from __future__ import annotations

import base64
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .models import Project, VideoSpec

FORMAT = "muslimstudio.template"
VERSION = 1

#: Şablona giren / girmeyen alanlar
TEXT_KEYS = ("color", "accent_color", "title_size", "subtitle_size", "body_size",
             "position", "align", "offset_x", "offset_y", "font_family", "font_weight",
             "line_spacing", "cursor", "panel", "panel_strength", "ornament", "shadow",
             "safe_area")
MOTION_KEYS = ("enabled", "zoom_start", "zoom_end", "pan_x", "pan_y", "ease",
               "glow_strength", "particles", "particle_strength", "vignette", "grain")
MUSIC_KEYS = ("mode", "maqam", "base_note", "mood", "volume", "percussion",
              "fade_in", "fade_out")
BACKGROUND_KEYS = ("mode", "procedural_preset", "fit_mode", "prompt", "seed")
OVERLAY_KEYS = ("show_title", "show_description", "show_hashtags")


def templates_dir() -> Path:
    from muslim_studio.config import app_home

    path = app_home() / "templates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _pick(obj, keys) -> dict:
    result = {}
    for key in keys:
        if hasattr(obj, key):
            result[key] = getattr(obj, key)
    return result


@dataclass
class Template:
    name: str = "Şablon"
    created: str = ""
    text: dict = field(default_factory=dict)
    motion: dict = field(default_factory=dict)
    music: dict = field(default_factory=dict)
    background: dict = field(default_factory=dict)
    overlay: dict = field(default_factory=dict)
    image_name: str = ""
    image_data: bytes | None = None
    path: Path | None = None

    # ------------------------------------------------------------------ #
    def to_dict(self) -> dict:
        payload = {
            "format": FORMAT,
            "version": VERSION,
            "name": self.name,
            "created": self.created or time.strftime("%Y-%m-%d %H:%M"),
            "applied": {"text": self.text, "motion": self.motion, "music": self.music,
                        "background": self.background, "overlay": self.overlay},
        }
        if self.image_data:
            payload["image"] = {"filename": self.image_name or "arka-plan.png",
                                "data": base64.b64encode(self.image_data).decode("ascii")}
        return payload

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        if path.suffix.lower() != ".mstemplate":
            path = path.with_suffix(".mstemplate")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1),
                        encoding="utf-8")
        self.path = path
        return path

    @classmethod
    def load(cls, path: str | Path) -> "Template":
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Şablon dosyası okunamadı (biçim hatalı).")
        if data.get("format") != FORMAT:
            raise ValueError("Bu dosya bir Muslim Studio şablonu değil "
                             "(“muslimstudio.template” bekleniyordu).")
        applied = data.get("applied") or {}
        image = data.get("image") or {}
        image_data = None
        if isinstance(image, dict) and image.get("data"):
            try:
                image_data = base64.b64decode(image["data"])
            except (ValueError, TypeError):
                image_data = None
        return cls(
            name=str(data.get("name") or path.stem)[:80],
            created=str(data.get("created") or ""),
            text=dict(applied.get("text") or {}),
            motion=dict(applied.get("motion") or {}),
            music=dict(applied.get("music") or {}),
            background=dict(applied.get("background") or {}),
            overlay=dict(applied.get("overlay") or {}),
            image_name=str(image.get("filename") or "") if isinstance(image, dict) else "",
            image_data=image_data,
            path=path,
        )

    # ------------------------------------------------------------------ #
    def apply_to(self, spec: VideoSpec) -> VideoSpec:
        """Şablonu bir videoya uygular (METİN değişmez)."""
        for key, value in self.text.items():
            if hasattr(spec.text, key):
                setattr(spec.text, key, value)
        for key, value in self.motion.items():
            if hasattr(spec.motion, key):
                setattr(spec.motion, key, value)
        for key, value in self.music.items():
            if hasattr(spec.music, key):
                setattr(spec.music, key, value)
        for key, value in self.overlay.items():
            if hasattr(spec.overlay, key):
                setattr(spec.overlay, key, value)
        # Arka plan: görsel varsa saklanır ve kullanılır; yoksa yalnızca sahne tipi
        for key, value in self.background.items():
            if key in ("mode", "procedural_preset", "fit_mode") and hasattr(spec.background, key):
                setattr(spec.background, key, value)
        spec.validate()
        return spec

    def image_bytes(self) -> bytes | None:
        return self.image_data


# --------------------------------------------------------------------------- #
# Hazır (yerleşik) şablon
# --------------------------------------------------------------------------- #
def builtin_template() -> Template:
    """Varsayılan yerleşik şablon: sıcak kemer, Hicaz, çok hafif hareket."""
    spec = VideoSpec()
    spec.text.panel_strength = 0.55
    spec.text.position = "right"
    spec.text.align = "center"
    spec.text.offset_x = -1.0
    spec.text.offset_y = 0.5
    spec.motion.zoom_end = 1.05
    spec.motion.particles = 24
    spec.music.mode = "builtin"
    spec.music.maqam = "hicaz"
    spec.music.mood = "sakin"
    spec.music.volume = 0.22
    spec.background.mode = "procedural"
    spec.background.procedural_preset = "archway"
    return Template(
        name="Varsayılan · Sıcak kemer (Hicaz)",
        created="yerleşik",
        text=_pick(spec.text, TEXT_KEYS),
        motion=_pick(spec.motion, MOTION_KEYS),
        music=_pick(spec.music, MUSIC_KEYS),
        background=_pick(spec.background, BACKGROUND_KEYS),
        overlay=_pick(spec.overlay, OVERLAY_KEYS),
    )


def from_project(project: Project, name: str = "") -> Template:
    """Mevcut görünümden şablon üretir (ilk videonun ayarları)."""
    spec = project.items[0] if project.items else VideoSpec()
    image_data = None
    image_name = ""
    path = spec.background.image_path
    if path and Path(path).is_file() and spec.background.mode in ("image", "ai"):
        try:
            data = Path(path).read_bytes()
            if len(data) <= 12 * 1024 * 1024:      # 12 MB sınırı
                image_data = data
                image_name = Path(path).name
        except OSError:
            image_data = None
    return Template(
        name=(name or project.name or "Şablon")[:80],
        created=time.strftime("%Y-%m-%d %H:%M"),
        text=_pick(spec.text, TEXT_KEYS),
        motion=_pick(spec.motion, MOTION_KEYS),
        music=_pick(spec.music, MUSIC_KEYS),
        background=_pick(spec.background, BACKGROUND_KEYS),
        overlay=_pick(spec.overlay, OVERLAY_KEYS),
        image_name=image_name,
        image_data=image_data,
    )


def install_template_image(template: Template) -> str:
    """Şablonun gömülü görselini diske çıkarır, yolunu döndürür.

    Görsel **kütüphaneye kaydedilmez** (her şablon uygulamasında kütüphane
    şişmesin); geçici bir klasöre yazılır ve arka plan olarak kullanılır.
    """
    if not template.image_data:
        return ""
    name = template.image_name or f"sablon-{uuid.uuid4().hex[:6]}.png"
    suffix = Path(name).suffix.lower() or ".png"
    from muslim_studio.config import app_home

    target_dir = app_home() / "templates" / "images"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{Path(name).stem[:40]}-{uuid.uuid4().hex[:6]}{suffix}"
    target.write_bytes(template.image_data)
    return str(target)


def list_local_templates() -> list[Path]:
    return sorted(templates_dir().glob("*.mstemplate"),
                  key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)


__all__ = ["Template", "FORMAT", "VERSION", "builtin_template", "from_project",
           "templates_dir", "install_template_image", "list_local_templates",
           "TEXT_KEYS", "MOTION_KEYS", "MUSIC_KEYS", "BACKGROUND_KEYS", "OVERLAY_KEYS"]
