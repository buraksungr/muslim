"""Veri modelleri ve JSON (proje) serileştirmesi.

Proje dosyaları okunabilir JSON'dur; şema sürümü ``schema`` alanında tutulur.
Bilinmeyen/eksik alanlar uygulamayı bozmaz (ileri/geri uyumluluk).
"""
from __future__ import annotations

import copy
import re
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:                      # yalnızca tür denetimi için
    from ..services.narration_model import NarrationSpec
    from .music_model import MusicSpec

SCHEMA_VERSION = 2


def _music_spec_class():
    """``MusicSpec`` sınıfını tembel yükler (import döngüsü olmadan)."""
    from .music_model import MusicSpec

    return MusicSpec


def _narration_spec_class():
    """``NarrationSpec`` sınıfını tembel yükler."""
    from ..services.narration_model import NarrationSpec

    return NarrationSpec

VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
FPS = 30

BACKGROUND_MODES = {
    "ai": "Yapay zekâ (Cloudflare Workers AI)",
    "image": "Kendi görselim",
    "procedural": "Prosedürel (internetsiz)",
}
TEXT_POSITIONS = {
    "right": "Sağ orta",
    "center": "Orta",
    "left": "Sol orta",
}
FONT_FAMILIES = {
    "EB Garamond": "EB Garamond",
    "Cormorant Garamond": "Cormorant Garamond",
}
FONT_WEIGHTS = {
    "regular": "Normal",
    "medium": "Medium",
    "semibold": "Yarı kalın",
    "italic": "İtalik",
}
#: Metin açığa çıkarma biçimleri (v1.2.1: imleç/daktilo yok)
REVEAL_MODES = {
    "flow": "Akıcı",           # soldan sağa yumuşak maske + hafif yukarı kayma
    "word": "Kelime kelime",   # her kelime 250 ms'de belirir
}

DEFAULT_BACKGROUND_PROMPT = (
    "cinematic warm amber lit ancient stone archway with an open wooden studded door, "
    "glowing hanging brass lanterns, soft sunlight rays from the doorway, dust particles, "
    "empty space on the right for text, vertical composition, no text, no people"
)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _coerce(cls, data: Any):
    """dict → dataclass, bilinmeyen alanları yok sayarak."""
    if isinstance(data, cls):
        return data
    obj = cls()
    if not isinstance(data, dict):
        return obj
    known = {f.name for f in fields(cls)}
    for key, value in data.items():
        if key not in known:
            continue
        current = getattr(obj, key)
        try:
            if isinstance(current, bool):
                setattr(obj, key, bool(value))
            elif isinstance(current, int) and not isinstance(current, bool):
                setattr(obj, key, int(value))
            elif isinstance(current, float):
                setattr(obj, key, float(value))
            elif isinstance(current, tuple):
                setattr(obj, key, tuple(value))
            elif hasattr(current, "__dataclass_fields__"):
                setattr(obj, key, _coerce(type(current), value))
            elif isinstance(current, list):
                setattr(obj, key, list(value))
            else:
                setattr(obj, key, value)
        except (TypeError, ValueError):
            continue
    obj.validate()
    return obj


def slugify(text: str, max_length: int = 60) -> str:
    """Dosya adı için güvenli, Türkçe karakterleri sadeleştiren slug."""
    text = text.strip().lower()
    pairs = [
        ("ı", "i"), ("İ", "i"), ("ş", "s"), ("Ş", "s"), ("ğ", "g"), ("Ğ", "g"),
        ("ü", "u"), ("Ü", "u"), ("ö", "o"), ("Ö", "o"), ("ç", "c"), ("Ç", "c"),
        ("â", "a"), ("Â", "a"), ("î", "i"), ("Î", "i"), ("û", "u"), ("Û", "u"),
        ("’", "-"), ("'", "-"), ("&", "-"),
    ]
    mapping = {ord(a): b for a, b in pairs}
    text = text.translate(mapping)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:max_length] or "video"


# --------------------------------------------------------------------------- #
@dataclass
class BackgroundSpec:
    mode: str = "procedural"          # ai | image | procedural
    image_path: str = ""              # image modu veya seçilmiş arka plan
    prompt: str = DEFAULT_BACKGROUND_PROMPT
    procedural_preset: str = "archway"  # archway | lanterns | night
    #: Kare/yatay görseller için: "fill" (kırp, konumlandır) | "blur" (blur'lı genişlet)
    fit_mode: str = "fill"
    #: "fill" modunda görselin odak noktası (0..1, varsayılan ortada)
    focus_x: float = 0.5
    focus_y: float = 0.5
    glow_points: list = field(default_factory=list)  # [[x, y], ...] normalize 0..1
    seed: int = 0

    def validate(self) -> None:
        if self.mode not in BACKGROUND_MODES:
            self.mode = "procedural"
        if self.procedural_preset not in {"archway", "lanterns", "night"}:
            self.procedural_preset = "archway"
        if self.fit_mode not in {"fill", "blur"}:
            self.fit_mode = "fill"
        self.focus_x = _clamp(self.focus_x, 0.0, 1.0)
        self.focus_y = _clamp(self.focus_y, 0.0, 1.0)
        cleaned = []
        for point in self.glow_points or []:
            try:
                x, y = float(point[0]), float(point[1])
            except (TypeError, ValueError, IndexError):
                continue
            cleaned.append([_clamp(x, 0.0, 1.0), _clamp(y, 0.0, 1.0)])
        self.glow_points = cleaned[:24]


@dataclass
class MotionSpec:
    enabled: bool = True
    zoom_start: float = 1.0
    zoom_end: float = 1.07
    pan_x: float = 0.006        # görüntü genişliğinin oranı (çok hafif)
    pan_y: float = -0.010
    ease: str = "inout"        # linear | inout | out
    particles: int = 26
    particle_strength: float = 1.0
    glow_strength: float = 1.0
    vignette: float = 0.55
    grain: float = 0.05

    def validate(self) -> None:
        self.zoom_start = _clamp(self.zoom_start, 1.0, 1.4)
        self.zoom_end = _clamp(self.zoom_end, 1.0, 1.4)
        self.pan_x = _clamp(self.pan_x, -0.03, 0.03)
        self.pan_y = _clamp(self.pan_y, -0.03, 0.03)
        self.particles = int(_clamp(self.particles, 0, 120))
        self.particle_strength = _clamp(self.particle_strength, 0.0, 2.0)
        self.glow_strength = _clamp(self.glow_strength, 0.0, 2.0)
        self.vignette = _clamp(self.vignette, 0.0, 1.0)
        self.grain = _clamp(self.grain, 0.0, 0.2)
        if self.ease not in {"linear", "inout", "out"}:
            self.ease = "inout"


@dataclass
class TextSpec:
    title: str = "İnşirah Suresi"
    subtitle: str = "(94. Sure)"
    body: str = (
        "Rabbin seni terk etmedi ve sana darılmadı.\n"
        "Gerçekten güçlükle beraber bir kolaylık vardır.\n"
        "Muhakkak güçlükle beraber bir kolaylık vardır.\n"
        "Öyleyse boş kaldığın vakit yine yorul.\n"
        "Ve yalnız Rabbine yönel."
    )
    color: str = "#F3E4C2"          # mermer/kehribar
    accent_color: str = "#C9A227"   # altın süs
    #: Telefonda okunur varsayılanlar (1080×1920). Düzen bunların altına inmez.
    title_size: int = 88
    subtitle_size: int = 46
    body_size: int = 56
    position: str = "right"         # right | center | left (hızlı ön ayar)
    align: str = "center"           # left | center | right
    #: Serbest konum (0..1). Boşsa ``position`` ön ayarı kullanılır. Kaydırınca dolar.
    offset_x: float = -1.0          # -1 → kullanılmıyor (ön ayar)
    offset_y: float = 0.5           # dikey merkez (0..1)
    safe_area: bool = False         # YouTube Shorts arayüz taşma alanı göstergesi
    font_family: str = "EB Garamond"
    font_weight: str = "regular"
    line_spacing: float = 1.35
    #: Metin açığa çıkarma biçimi: ``flow`` (Akıcı — maske) veya ``word`` (Kelime kelime).
    #: v1.2.1: imleç ve harf harf daktilo **kaldırıldı** (kullanıcı isteği).
    reveal_mode: str = "flow"
    panel: bool = True
    #: Metnin arkasına yumuşak gradyan karartma (okunabilirlik; panelden bağımsız)
    scrim: bool = True
    panel_strength: float = 0.55
    ornament: bool = True
    shadow: bool = True
    body_start_ratio: float = 0.06   # vücut metni başlangıcı (video süresine oran)
    done_ratio: float = 0.75         # yazının biteceği an
    fade_out: float = 1.0            # son saniye kararma
    #: Satırlar arası boşluk (sn) — "Kelime kelime"de kelimeler arası ek pay
    line_pause: float = 0.10

    def validate(self) -> None:
        if self.position not in TEXT_POSITIONS:
            self.position = "right"
        if self.align not in {"left", "center", "right"}:
            self.align = "center"
        if self.font_family not in FONT_FAMILIES:
            self.font_family = "EB Garamond"
        if self.font_weight not in FONT_WEIGHTS:
            self.font_weight = "regular"
        self.title_size = int(_clamp(self.title_size, 20, 200))
        self.subtitle_size = int(_clamp(self.subtitle_size, 16, 120))
        self.body_size = int(_clamp(self.body_size, 20, 140))
        self.line_spacing = _clamp(self.line_spacing, 1.0, 2.2)
        self.panel_strength = _clamp(self.panel_strength, 0.0, 0.95)
        self.offset_x = _clamp(self.offset_x, -1.0, 1.0)
        self.offset_y = _clamp(self.offset_y, 0.0, 1.0)
        self.done_ratio = _clamp(self.done_ratio, 0.3, 0.95)
        if self.reveal_mode not in REVEAL_MODES:
            self.reveal_mode = "flow"
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", self.color or ""):
            self.color = "#F3E4C2"
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", self.accent_color or ""):
            self.accent_color = "#C9A227"

    def lines(self) -> list[str]:
        raw = (self.body or "").replace("\r\n", "\n").replace("\r", "\n")
        return [ln.strip() for ln in raw.split("\n") if ln.strip()]


@dataclass
class AudioSpec:
    path: str = ""
    volume: float = 0.45        # 0..1
    fade_in: float = 1.0
    fade_out: float = 1.0
    loop: bool = True

    def validate(self) -> None:
        self.volume = _clamp(self.volume, 0.0, 1.0)
        self.fade_in = _clamp(self.fade_in, 0.0, 5.0)
        self.fade_out = _clamp(self.fade_out, 0.0, 5.0)


# Not: MusicSpec ``core/music_model.py`` içinde tanımlıdır (makam/perde bilgisiyle
# birlikte). VideoSpec'e alan olarak eklenir; JSON'da "music" anahtarı olur.


@dataclass
class OverlaySpec:
    """Videonun yanına yazılacak .txt içeriği (YouTube başlık/açıklama)."""
    title: str = ""
    description: str = ""
    hashtags: list = field(default_factory=list)

    def validate(self) -> None:
        if isinstance(self.hashtags, str):
            self.hashtags = [h for h in re.split(r"[\s,]+", self.hashtags) if h]
        tags = []
        for tag in self.hashtags or []:
            tag = str(tag).strip()
            if not tag:
                continue
            tags.append(tag if tag.startswith("#") else f"#{tag.lstrip('#')}")
        self.hashtags = tags[:30]

    def as_text(self, fallback_title: str = "") -> str:
        title = (self.title or fallback_title or "").strip()
        parts = []
        if title:
            parts.append(title)
        desc = (self.description or "").strip()
        if desc:
            parts.append(desc)
        if self.hashtags:
            parts.append(" ".join(self.hashtags))
        return "\n\n".join(parts).strip() + "\n"


@dataclass
class VideoSpec:
    """Kuyruktaki tek bir video."""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    name: str = ""
    duration: float = 17.0
    width: int = VIDEO_WIDTH
    height: int = VIDEO_HEIGHT
    fps: int = FPS
    background: BackgroundSpec = field(default_factory=BackgroundSpec)
    motion: MotionSpec = field(default_factory=MotionSpec)
    text: TextSpec = field(default_factory=TextSpec)
    audio: AudioSpec = field(default_factory=AudioSpec)
    #: Arka plan müziği (telifsiz arama / yerleşik / Lyria / kütüphane / yok)
    music: MusicSpec = field(default_factory=lambda: _music_spec_class()())
    #: Seslendirme (Gemini 3.8 Flash TTS · yalnızca Fola)
    narration: NarrationSpec = field(default_factory=lambda: _narration_spec_class()())
    overlay: OverlaySpec = field(default_factory=OverlaySpec)
    output_name: str = ""

    def validate(self) -> None:
        self.duration = float(_clamp(float(self.duration or 17), 3.0, 60.0))
        self.fps = int(_clamp(int(self.fps or 30), 12, 60))
        self.background.validate()
        self.motion.validate()
        self.text.validate()
        self.audio.validate()
        self.music.validate()
        self.narration.validate()
        self.overlay.validate()
        if not self.name.strip():
            self.name = self.text.title.strip() or "Video"

    @property
    def display_name(self) -> str:
        if self.name.strip():
            return self.name.strip()
        return self.output_name or self.text.title or "Video"

    @property
    def file_stem(self) -> str:
        if self.output_name.strip():
            stem = slugify(Path(self.output_name).stem)
        else:
            stem = slugify(self.text.title or "video")
        return f"{stem}-{self.id[:6]}"

    def copy(self) -> "VideoSpec":
        """Aynı ``id`` ile derin kopya (render/önizleme için: dosya adı değişmez)."""
        return _coerce(VideoSpec, copy.deepcopy(asdict(self)))

    def clone(self) -> "VideoSpec":
        """Yeni ``id`` ile kopya (kuyruğa ayrı video olarak eklemek için)."""
        clone = self.copy()
        clone.id = uuid.uuid4().hex[:10]
        clone.output_name = ""
        return clone

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> "VideoSpec":
        return _coerce(cls, data)


@dataclass
class Project:
    name: str = "Yeni Proje"
    items: list = field(default_factory=list)   # list[VideoSpec]

    def validate(self) -> None:
        if not self.name.strip():
            self.name = "Yeni Proje"
        self.items = [VideoSpec.from_dict(item) for item in self.items]

    def to_dict(self) -> dict:
        return {
            "schema": SCHEMA_VERSION,
            "name": self.name,
            "items": [item.to_dict() for item in self.items],
        }

    def save(self, path: str | Path) -> Path:
        """Projeyi JSON olarak yazar; .json uzantısını kendisi ekler."""
        path = Path(path)
        if path.suffix.lower() != ".json":
            path = path.with_suffix(".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        import json

        path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    @classmethod
    def from_dict(cls, data: dict | list | None) -> "Project":
        """Sözlükten/JSON'dan proje kurar (şema toleranslı)."""
        if isinstance(data, list):
            data = {"name": "Proje", "items": data}
        data = data or {}
        project = cls(name=str(data.get("name", "Proje")),
                      items=list(data.get("items") or []))
        project.validate()
        return project

    @classmethod
    def load(cls, path: str | Path) -> "Project":
        import json

        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, list):  # eski/hafif biçim: doğrudan video listesi
            data = {"name": Path(path).stem, "items": data}
        project = cls(name=str(data.get("name", "Proje")), items=data.get("items", []))
        project.validate()
        return project


def default_project() -> Project:
    project = Project(name="İnşirah Suresi")
    project.items = [VideoSpec()]
    project.validate()
    return project
